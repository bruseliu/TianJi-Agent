"""微信短期群聊与按联系人隔离的私聊解读。"""

import json
import private_memory as memory
import time
from pathlib import Path

from chat import answers, completion, face_prompt, new_history, palm_prompt, respond as chat_respond

PALM_WAIT_SECONDS = 600


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def route(question, records, active):
    instructions = (
        "你只做私聊话题分流。输入是 JSON 数据。输出 JSON 对象，字段 action, id, subject, title。"
        "action 可选 continue（当前话题追问或补充资料）, chart（新排盘）, "
        "oracle（明确要求另起一卦）, resume（回到指定旧记录）, choose（多个旧记录匹配）, "
        "self（切回本人命盘）。与当前解读无关的闲聊用 chat，已有闲聊继续用 continue。id 仅在 resume 时填写整数编号。"
        "subject 仅指新排盘当事人，明确是本人填 本人，明确替人排盘填关系如 朋友，否则留空。"
        "title 是不超过20字的主题，勿含出生资料。换人、提供另一人的生日、要求重新排盘都用 chart，"
        "补全当前排盘的信息或更正同一生日用 continue。首次只提供出生信息用 chart。"
        "当前是别人的命盘，用户说那我自己呢用 self。要求回到某一卦用 resume，勿重新起卦。"
        "此前待确认当事人的记录，用户说明自己或关系时用 continue 并填写 subject。"
        "当前非排盘话题而用户开始提供生日时用 chart。不要将问事中提及的人当作排盘请求。"
    )
    request = {"问题": question, "当前编号": active, "记录": records}
    msg = completion([{"role": "system", "content": instructions},
                      {"role": "user", "content": encode(request)}], routing=True)
    decision = json.loads(msg["content"])
    if not isinstance(decision, dict) or decision.get("action") not in {
        "continue", "chart", "oracle", "resume", "choose", "self", "chat"
    }:
        raise ValueError("无法判断解读话题")
    return decision


class Sessions:
    def __init__(self, path, *, respond=answers, palm_respond=chat_respond, classify=route, clock=time.monotonic):
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600, exist_ok=True)
        self.db = memory.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS readings (
                owner TEXT, id INTEGER, kind TEXT, subject TEXT, title TEXT, history TEXT,
                PRIMARY KEY(owner, id));
            CREATE TABLE IF NOT EXISTS welcomed (
                room TEXT, sender TEXT, PRIMARY KEY(room, sender));
            CREATE TABLE IF NOT EXISTS contacts (
                owner TEXT PRIMARY KEY, active INTEGER, profile TEXT);
        """)
        memory.install(self.db)
        self.groups = {}
        self.pending_palm = {}
        self.pending_face = {}
        self.respond = respond
        self.palm_respond = palm_respond
        self.classify = classify
        self.clock = clock

    def _prior_context(self, owner, question, records, *, exclude_id=None, profile=None):
        """当用户要求结合此前手相/面相/命盘结果时，提取该用户最近一次已完成解读的文字结论。"""
        cross_words = ("结合", "综合", "前面", "刚才", "之前", "上面", "刚刚", "一起看", "合参")
        wants_all = any(w in question for w in cross_words)
        wanted = []
        if wants_all or "手相" in question:
            wanted.append(("palm", "此前手相解读"))
        if wants_all or "面相" in question:
            wanted.append(("face", "此前面相解读"))
        if not wanted and not (profile and ("八字" in question or "命盘" in question)):
            return ""
        parts = []
        for kind, label in wanted:
            rec = next((r for r in records if r["kind"] == kind and r["id"] != exclude_id), None)
            if not rec:
                continue
            hist = self.history(owner, rec["id"])
            text = next(
                (m["content"].strip() for m in reversed(hist)
                 if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip()),
                "",
            )
            if text:
                parts.append(f"【{label}】{text[:900]}")
        if profile and (wants_all or "八字" in question or "命盘" in question):
            parts.append(f"【已保存本人命盘】{profile[:400]}")
        if not parts:
            return ""
        return (
            "\n\n以下为该用户此前已完成的解读记录，请直接结合这些结论作答，不要再索要照片：\n"
            + "\n".join(parts)
        )

    def _prune_pending_palm(self):
        now = self.clock()
        for store in (self.pending_palm, self.pending_face):
            for key, (expires, _) in list(store.items()):
                if now >= expires:
                    del store[key]

    def start_palm(self, room, sender, note=""):
        self._prune_pending_palm()
        self.pending_face.pop((room, sender), None)
        self.pending_palm[(room, sender)] = (self.clock() + PALM_WAIT_SECONDS, note.strip())
        return ("请直接发一张清晰的手掌照片（自然光下摊平手掌、正对掌心，10 分钟内发送即可）。"
                "照片仅用于本次分析，处理后不会保留原图。")

    def has_pending_palm(self, room, sender):
        self._prune_pending_palm()
        return (room, sender) in self.pending_palm

    def pop_pending_palm(self, room, sender):
        self._prune_pending_palm()
        entry = self.pending_palm.pop((room, sender), None)
        return entry[1] if entry else None

    def start_face(self, room, sender, note=""):
        self._prune_pending_palm()
        self.pending_palm.pop((room, sender), None)
        self.pending_face[(room, sender)] = (self.clock() + PALM_WAIT_SECONDS, note.strip())
        return ("请直接发一张自然光下的清晰正面照片（尽量不戴墨镜、少美颜，10 分钟内发送即可）。"
                "照片仅用于本次分析，处理后不会保留原图。")

    def has_pending_face(self, room, sender):
        self._prune_pending_palm()
        return (room, sender) in self.pending_face

    def pop_pending_face(self, room, sender):
        self._prune_pending_palm()
        entry = self.pending_face.pop((room, sender), None)
        return entry[1] if entry else None

    def _vision_replies(self, room, sender, image_url, prompt, stored, *, kind, default_title, note=""):
        now = self.clock()
        for key, (last, _) in list(self.groups.items()):
            if now - last >= 86400:
                del self.groups[key]
        if room.endswith("@chatroom"):
            key = (room, sender)
            entry = self.groups.get(key)
            history = entry[1] if entry else new_history()
            self.groups[key] = (now, history)
            yield self.palm_respond(history, prompt, image_url=image_url, stored_question=stored)
            return
        db = self.db
        owner = sender
        with db:
            db.execute("INSERT OR IGNORE INTO contacts(owner) VALUES (?)", (owner,))
        ids = [row["id"] for row in db.execute("SELECT id FROM readings WHERE owner=?", (owner,))]
        active = max(ids, default=0) + 1
        title = (note.strip() or default_title)[:40]
        history = new_history()
        reply = self.palm_respond(history, prompt, image_url=image_url, stored_question=stored)
        delta = history[1:]
        if delta:
            with db:
                db.execute("""INSERT INTO readings(owner,id,kind,subject,title) VALUES(?,?,?,?,?)
                              ON CONFLICT(owner,id) DO UPDATE SET subject=excluded.subject""",
                           (owner, active, kind, "", title))
                memory.append(db, (owner, active), delta, int(time.time()))
                db.execute("UPDATE contacts SET active=? WHERE owner=?", (active, owner))
        yield reply

    def palm_replies(self, room, sender, image_url, meta=None, note=""):
        prompt, stored = palm_prompt(note, meta)
        yield from self._vision_replies(
            room, sender, image_url, prompt, stored,
            kind="palm", default_title="手相解读", note=note,
        )

    def face_replies(self, room, sender, image_url, meta=None, note=""):
        prompt, stored = face_prompt(note, meta)
        yield from self._vision_replies(
            room, sender, image_url, prompt, stored,
            kind="face", default_title="面相解读", note=note,
        )

    def replies(self, room, sender, question):
        now = self.clock()
        for key, (last, _) in list(self.groups.items()):
            if now - last >= 86400:
                del self.groups[key]
        if not room.endswith("@chatroom"):
            yield from self.private(sender, question)
            return
        key = (room, sender)
        if question in ("结束会话", "重新开始"):
            self.groups.pop(key, None)
            self.pending_palm.pop(key, None)
            self.pending_face.pop(key, None)
            yield "已结束这段群聊。下次提问会重新开始。"
            return
        entry = self.groups.get(key)
        history = entry[1] if entry else new_history()
        self.groups[key] = (now, history)
        yield from self.respond(history, question)

    def private(self, owner, question):
        db = self.db
        with db:
            db.execute("DELETE FROM readings WHERE owner=? AND kind='chat' AND updated<=?",
                       (owner, int(time.time())-memory.DAY))
            db.execute("INSERT OR IGNORE INTO contacts(owner) VALUES (?)", (owner,))
        contact = db.execute("SELECT * FROM contacts WHERE owner=?", (owner,)).fetchone()
        records = [dict(row) for row in db.execute(
            "SELECT id,kind,subject,title FROM readings WHERE owner=? ORDER BY id DESC", (owner,))]
        by_id = {r["id"]: r for r in records}
        listing = "\n".join(f'#{r["id"]} {r["subject"]} {r["title"]}'.strip() for r in records)
        active = contact["active"]
        record = by_id.get(active)
        if question.startswith("删除解读"):
            raw = question.removeprefix("删除解读").strip().lstrip("#")
            target = next((i for i in by_id if str(i) == raw), None)
            if target is None:
                yield "请发“删除解读 编号”，可以先发“解读列表”查看。"
                return
            with db:
                db.execute("DELETE FROM readings WHERE owner=? AND id=?", (owner,target))
                db.execute("UPDATE contacts SET active=NULL WHERE owner=? AND active=?", (owner,target))
            yield f"已删除解读 #{target}。"
            return
        if question in ("解读列表", "我的解读"):
            yield listing or "还没有解读记录。"
            return
        if question in ("删除我的命盘", "查看我的命盘"):
            profile = contact["profile"]
            if question.startswith("删除"):
                with db:
                    db.execute("UPDATE contacts SET profile=NULL WHERE owner=?", (owner,))
                yield "已清除保存的本人命盘。已有解读仍可通过解读列表查看。"
            else:
                yield ("已保存的本人四柱：" + " ".join(json.loads(profile)["四柱"].values())
                       if profile else "还没有保存本人命盘。")
            return
        if question == "保存为我的命盘":
            chart = None
            if record and record["kind"] == "chart" and record["subject"] == "本人":
                chart = db.execute("SELECT chart FROM readings WHERE owner=? AND id=?",
                                   (owner,active)).fetchone()["chart"]
            if chart:
                with db:
                    db.execute("UPDATE contacts SET profile=? WHERE owner=?", (chart, owner))
                yield "已保存为你的本人命盘。"
            else:
                yield "请先打开或完成一条明确给你本人排盘的解读，再发送“保存为我的命盘”。"
            return

        if question.startswith("切换解读"):
            raw = question.removeprefix("切换解读").strip().lstrip("#")
            decision = {"action": "resume", "id": int(raw) if raw.isdecimal() else None}
        elif question.startswith("/起卦"):
            if not question.removeprefix("/起卦").strip():
                yield "请输入 /起卦 加所问事项。"
                return
            decision = {"action": "oracle", "title": question[3:].split("|")[0].strip()}
        elif question in ("那我自己呢", "那我自己呢？", "用我的命盘"):
            decision = {"action": "self"}
        else:
            decision = self.classify(question, records, active)
        action = decision["action"]
        subject = str(decision.get("subject") or "")[:24]
        title = str(decision.get("title") or "对话")[:40]
        if action in ("resume", "choose"):
            target = decision.get("id")
            if action == "choose" or type(target) is not int or target not in by_id:
                yield "请发“切换解读 编号”选择记录。\n" + (listing or "还没有记录。")
                return
            with db:
                db.execute("UPDATE contacts SET active=? WHERE owner=?", (target, owner))
            yield f'已回到 #{target} {by_id[target]["title"]}，可以继续追问。'
            return
        if action == "self":
            record = next((r for r in records if r["kind"] == "chart" and r["subject"] == "本人"), None)
            if question == "用我的命盘" and contact["profile"]:
                record = None
            action = "continue" if record else "chart"
            subject, title = "本人", "本人命盘"
        fresh = record is None or action in ("chart", "oracle", "chat")
        if fresh:
            active = max(by_id, default=0) + 1
            kind = action if action in ("chart", "oracle") else "chat"
            subject = subject if kind == "chart" else ""
            history = new_history()
            if decision["action"] == "self" and contact["profile"]:
                history.append({"role": "assistant", "content": "已保存的本人排盘结果：" + contact["profile"]})
        else:
            active, kind, title = record["id"], record["kind"], record["title"]
            subject = record["subject"] or (subject if kind == "chart" else "")
            history = self.history(owner, active)
        history[0] = new_history()[0]
        if kind == "chart":
            history[0]["content"] += "本次排盘的当事人：" + (subject or "待确认") + "。"
        prior = self._prior_context(
            owner, question, records,
            exclude_id=None if fresh else active,
            profile=contact["profile"] if kind != "chart" else None,
        )
        if prior:
            history[0]["content"] += prior
        if kind == "oracle" and fresh and not question.startswith("/起卦"):
            question = "/起卦 " + question

        offset = 1 if fresh else len(history)
        seq = None

        def persist():
            nonlocal offset, seq
            delta = history[offset:]
            if not delta:
                return
            with db:
                db.execute("""INSERT INTO readings(owner,id,kind,subject,title) VALUES(?,?,?,?,?)
                              ON CONFLICT(owner,id) DO UPDATE SET subject=excluded.subject""",
                           (owner, active, kind, subject, title))
                seq = memory.append(db, (owner,active), delta, int(time.time()), seq)
                if kind == "chat":
                    db.execute("""DELETE FROM turns WHERE owner=? AND reading=? AND seq NOT IN
                                  (SELECT seq FROM turns WHERE owner=? AND reading=? ORDER BY seq DESC LIMIT 6)""",
                               (owner,active,owner,active))
                db.execute("UPDATE contacts SET active=? WHERE owner=?", (active, owner))
            offset = len(history)

        if kind == "chart" and not subject:
            reply = "这次是给你自己看，还是帮别人看？"
            history.extend([{"role": "user", "content": question}, {"role": "assistant", "content": reply}])
            persist()
            yield reply
            return
        for reply in self.respond(history, question):
            persist()
            yield reply

    def history(self, owner, rid):
        return memory.history(self.db, (owner,rid))
