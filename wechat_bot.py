"""通过 agent-wechat 的 wx CLI 回复微信私聊和群里的直接提及。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import deque

from chat import answers, new_history


def handle(event, rooms, sessions, seen, wx):
    data = event.get("data", {})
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
    sender = message.get("senderId")
    if (message.get("id") != mid or message.get("threadId") != room
            or message.get("direction") != "incoming" or message.get("type") != 1
            or not sender):
        return
    body = (message.get("body") or "").strip()
    if group:
        if mentions.get("self") is not True or mentions.get("all") is True:
            return
        question = re.sub(r"^@[^\u2005]+\u2005\s*|^@\S+\s*", "", body, count=1).strip()
    else:
        if sender != room:
            return
        thread = json.loads(wx("chats", "get", room))
        peer = thread.get("classification") or {}
        if (thread.get("id") != room or thread.get("kind") != "direct"
                or peer.get("namespace") != "wechat" or peer.get("category") != "unknown"):
            return
        question = body
    if not question:
        return
    if question.startswith("起卦"):
        question = "/起卦 " + question[2:].strip()
    seen.append((room, mid))
    key = (room, sender)
    if key not in sessions:
        sessions[key] = new_history()
    for index, reply in enumerate(answers(sessions[key], question)):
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

    sessions, seen = {}, deque(maxlen=4096)
    with subprocess.Popen([args.wx, "--json", "events", "watch"], text=True,
                          stdout=subprocess.PIPE) as watcher:
        try:
            for line in watcher.stdout:
                try:
                    handle(json.loads(line), rooms, sessions, seen, wx)
                except (ValueError, OSError, subprocess.SubprocessError) as error:
                    print(f"微信消息处理失败（{type(error).__name__}）", file=sys.stderr)
            if watcher.wait():
                raise SystemExit("wx 事件监听已中断，请检查微信连接")
        finally:
            watcher.terminate()


if __name__ == "__main__":
    main()
