"""通过 agent-wechat 的 wx CLI 回复微信私聊和群里的直接提及。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import sqlite3
import tempfile
from collections import deque
from pathlib import Path

from face_vision import prepare_face_image
from palm_vision import prepare_palm_image
from private_memory import start_worker
from sessions import Sessions


def parse_palm_trigger(text):
    cleaned = re.sub(r"^@[^\u2005]+\u2005\s*|^@\S+\s+", "", text.strip(), count=1).strip()
    match = re.match(r"^/?看手相(?:[\s：:，,]+(.*))?$", cleaned)
    if not match:
        return False, ""
    return True, (match.group(1) or "").strip()


def parse_face_trigger(text):
    cleaned = re.sub(r"^@[^\u2005]+\u2005\s*|^@\S+\s+", "", text.strip(), count=1).strip()
    match = re.match(r"^/?看面相(?:[\s：:，,]+(.*))?$", cleaned)
    if not match:
        return False, ""
    return True, (match.group(1) or "").strip()


def resolve_quoted_image_id(room, quote, wx):
    if not isinstance(quote, dict) or quote.get("type") != 3:
        return None
    if quote.get("id"):
        return quote["id"]
    server_id = quote.get("serverId")
    if not server_id:
        return None
    listing = json.loads(wx("messages", "list", room, "--limit", "30"))
    for item in listing.get("items") or []:
        if item.get("serverId") == server_id and item.get("type") == 3 and item.get("id"):
            return item["id"]
    return None


def handle_vision_image(kind, room, sender, trigger_mid, media_mid, note, sessions, wx, *, consume_pending):
    prepare = prepare_palm_image if kind == "palm" else prepare_face_image
    with tempfile.TemporaryDirectory(prefix=f"tianji-{kind}-") as tmpdir:
        image_path = Path(tmpdir) / f"{kind}.img"
        wx("messages", "media", room, media_mid, "--quality", "best", "--output", str(image_path))
        try:
            image_url, meta = prepare(image_path)
        except ValueError as error:
            replies = [str(error)]
        else:
            if consume_pending:
                pop = sessions.pop_pending_palm if kind == "palm" else sessions.pop_pending_face
                note = pop(room, sender) or ""
            reply_fn = sessions.palm_replies if kind == "palm" else sessions.face_replies
            replies = reply_fn(room, sender, image_url, meta, note)
        for index, reply in enumerate(replies):
            token = hashlib.sha256(f"{room}:{trigger_mid}:{index}".encode()).hexdigest()
            wx("messages", "send", room, "--text", reply, "--idempotency-key", token)


def welcome(room, sender, sessions, wx):
    key = (room, sender)
    if sessions.db.execute("SELECT 1 FROM welcomed WHERE room=? AND sender=?", key).fetchone():
        return
    group = room.endswith("@chatroom")
    intro = "群里 @我，再发下面任意一句就能玩。" if group else "你好，我是天机。直接发下面任意一句就能玩。"
    guide = (intro + "\n① 问卦：起卦 这次出游要留意什么？"
             "\n② 排八字：帮我看八字，我是公历1995年6月3日上午9点在北京出生的，女。"
             "\n③ 问典籍：《子平真诠》里的“大运”是什么意思？"
             "\n④ 看相：发“看手相”或“看面相”（群里 @我），再发清晰照片，或直接引用照片 @我。")
    guide += ("\n想接着问，在群里再 @我就行。出生资料也可以私聊发。"
              if group else "\n可以直接追问；发“解读列表”能找回以前的排盘和卦。")
    token = hashlib.sha256(json.dumps(["welcome", *key]).encode()).hexdigest()
    wx("messages", "send", room, "--text", guide, "--idempotency-key", token)
    with sessions.db:
        sessions.db.execute("INSERT OR IGNORE INTO welcomed VALUES (?,?)", key)


def friend_added(data, sessions, wx):
    if data.get("action") == "accept_request":
        peer = data.get("contactId")
    elif data.get("source") in ("remote_sync", "contact_sync") and data.get("requestId"):
        request = json.loads(wx("contacts", "requests", "get", data["requestId"]))
        if request.get("id") != data["requestId"] or request.get("isContact") is not True:
            return
        peer = request.get("peerId")
    else:
        return
    if (isinstance(peer, str) and peer and peer != "filehelper"
            and not peer.startswith("gh_") and not peer.endswith("@chatroom")):
        welcome(peer, peer, sessions, wx)


def handle(event, rooms, sessions, seen, wx):
    data = event.get("data", {})
    if event.get("kind") == "friend_request.updated":
        friend_added(data, sessions, wx)
        return
    room = data.get("threadId")
    if (event.get("kind") != "message.committed" or data.get("origin") != "live"
            or not isinstance(room, str) or not room or data.get("direction") == "outgoing"):
        return
    group = room.endswith("@chatroom")
    if group and rooms is not None and room not in rooms:
        return
    if not group and (room.startswith("gh_") or room == "filehelper"):
        return
    mid = data.get("messageId")
    if not mid or (room, mid) in seen:
        return
    message = json.loads(wx("messages", "get", room, mid))
    mentions = message.get("mentions") or {}
    sender = room if not group and message.get("type") == 10000 else message.get("senderId")
    if (message.get("id") != mid or message.get("threadId") != room
            or message.get("direction") != "incoming"
            or not sender):
        return
    body = (message.get("body") or "").strip()
    msg_type = message.get("type")
    pending_kind = None
    if msg_type == 3:
        if sessions.has_pending_palm(room, sender):
            pending_kind = "palm"
        elif sessions.has_pending_face(room, sender):
            pending_kind = "face"
    if group:
        if not pending_kind:
            if mentions.get("self") is not True or mentions.get("all") is True:
                return
            question = re.sub(r"^@[^\u2005]+\u2005\s*|^@\S+\s*", "", body, count=1).strip()
        else:
            question = ""
    else:
        if sender != room:
            return
        thread = json.loads(wx("chats", "get", room))
        peer = thread.get("classification") or {}
        if (thread.get("id") != room or thread.get("kind") != "direct"
                or peer.get("namespace") != "wechat" or peer.get("category") != "unknown"):
            return
        question = body
    if not group and msg_type == 10000:
        if not any(phrase in body for phrase in ("现在可以开始聊天", "现在我们可以开始聊天", "通过了你的朋友验证")):
            return
    elif msg_type not in (1, 3, 34, 42, 43, 47, 48, 49, 62):
        return
    is_text_like = msg_type == 1 or (msg_type == 49 and message.get("appMessageType") == 57)
    try:
        welcome(room, sender, sessions, wx)
    except (OSError, subprocess.SubprocessError):
        if (not question or not is_text_like) and not pending_kind:
            raise
        print("玩法发送未完成，将在下次互动时重试", file=sys.stderr)
    if pending_kind:
        seen.append((room, mid))
        handle_vision_image(pending_kind, room, sender, mid, mid, "", sessions, wx, consume_pending=True)
        return
    if not question or not is_text_like or (not group and body.rstrip("。！!") in (
            "我通过了你的朋友验证请求，现在我们可以开始聊天了",
            "你已添加了我，现在可以开始聊天了")):
        return
    is_palm, palm_note = parse_palm_trigger(question)
    is_face, face_note = (False, "") if is_palm else parse_face_trigger(question)
    if is_palm or is_face:
        kind = "palm" if is_palm else "face"
        note = palm_note if is_palm else face_note
        seen.append((room, mid))
        quoted_image_mid = resolve_quoted_image_id(room, message.get("quote"), wx)
        if quoted_image_mid:
            handle_vision_image(kind, room, sender, mid, quoted_image_mid, note, sessions, wx, consume_pending=False)
            return
        reply = sessions.start_palm(room, sender, note) if is_palm else sessions.start_face(room, sender, note)
        token = hashlib.sha256(f"{room}:{mid}:0".encode()).hexdigest()
        wx("messages", "send", room, "--text", reply, "--idempotency-key", token)
        return
    if question.startswith("起卦"):
        question = "/起卦 " + question[2:].strip()
    seen.append((room, mid))
    for index, reply in enumerate(sessions.replies(room, sender, question)):
        token = hashlib.sha256(f"{room}:{mid}:{index}".encode()).hexdigest()
        wx("messages", "send", room, "--text", reply,
           "--idempotency-key", token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rooms", nargs="*", help="一个或多个群 ID，以空格分隔")
    parser.add_argument("--all-groups", action="store_true", help="监听当前账号所在的所有群")
    parser.add_argument("--wx", default="wx", help="wx 可执行文件路径")
    args = parser.parse_args()
    if args.all_groups == bool(args.rooms):
        parser.error("请选择 --all-groups 或提供指定群 ID")
    if not all(room.endswith("@chatroom") for room in args.rooms):
        parser.error("群 ID 应以 @chatroom 结尾")
    if not os.getenv("DEEPSEEK_API_KEY"):
        parser.error("请设置 DEEPSEEK_API_KEY")
    rooms = None if args.all_groups else set(args.rooms)

    def wx(*arguments):
        return subprocess.check_output([args.wx, "--json", *arguments], text=True, timeout=60)

    account = os.environ.get("AGENT_WECHAT_ACCOUNT") or "default"
    account_key = hashlib.sha256(account.encode()).hexdigest()[:24]
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = state / "tianji-agent" / account_key / "readings.sqlite3"
    sessions = Sessions(path)
    start_worker(path)
    seen = deque(maxlen=4096)
    with subprocess.Popen([args.wx, "--json", "events", "watch"], text=True,
                          stdout=subprocess.PIPE) as watcher:
        try:
            for line in watcher.stdout:
                try:
                    handle(json.loads(line), rooms, sessions, seen, wx)
                except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
                    print(f"微信消息处理失败（{type(error).__name__}）", file=sys.stderr)
            if watcher.wait():
                raise SystemExit("wx 事件监听已中断，请检查微信连接")
        finally:
            watcher.terminate()


if __name__ == "__main__":
    main()
