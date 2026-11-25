"""微信短期群聊与按联系人隔离的私聊解读。"""

import json
import sqlite3
import time
from pathlib import Path

from chat import answers, completion, new_history


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def route(question, records, active):
    instructions = (
        "你只做私聊话题分流。输入是 JSON 数据。输出 JSON 对象，字段 action, id, subject, title。"
        "action 可选 continue（当前话题追问或补充资料）, chart（新排盘）, "
        "oracle（明确要求另起一卦）, resume（回到指定旧记录）, choose（多个旧记录匹配）, "
        "self（切回本人命盘）。普通聊天用 continue。id 仅在 resume 时填写整数编号。"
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
        "continue", "chart", "oracle", "resume", "choose", "self"
    }:
        raise ValueError("无法判断解读话题")
    return decision


class Sessions:
    def __init__(self, path, *, respond=answers, classify=route, clock=time.monotonic):
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS readings (
                owner TEXT, id INTEGER, kind TEXT, subject TEXT, title TEXT, history TEXT,
                PRIMARY KEY(owner, id));
            CREATE TABLE IF NOT EXISTS welcomed (
                room TEXT, sender TEXT, PRIMARY KEY(room, sender));
            CREATE TABLE IF NOT EXISTS contacts (
                owner TEXT PRIMARY KEY, active INTEGER, profile TEXT);
        """)
        self.groups = {}
        self.respond = respond
        self.classify = classify
        self.clock = clock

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
            yield "已结束这段群聊。下次提问会重新开始。"
            return
        entry = self.groups.get(key)
        history = entry[1] if entry else new_history()
        self.groups[key] = (now, history)
        yield from self.respond(history, question)

    def private(self, owner, question):
        db = self.db
        with db:
            db.execute("INSERT OR IGNORE INTO contacts(owner) VALUES (?)", (owner,))
        contact = db.execute("SELECT * FROM contacts WHERE owner=?", (owner,)).fetchone()
        records = [dict(row) for row in db.execute(
            "SELECT id,kind,subject,title FROM readings WHERE owner=? ORDER BY id DESC", (owner,))]
        by_id = {r["id"]: r for r in records}
        listing = "\n".join(f'#{r["id"]} {r["subject"]} {r["title"]}'.strip() for r in records)
        active = contact["active"]
        record = by_id.get(active)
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
                for msg in reversed(self.history(owner, active)):
                    if msg["role"] == "tool":
                        result = json.loads(msg["content"])
                        if "四柱" in result:
                            chart = result
                            break
            if chart:
                with db:
                    db.execute("UPDATE contacts SET profile=? WHERE owner=?", (encode(chart), owner))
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
        fresh = record is None or action in ("chart", "oracle")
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
        if kind == "oracle" and fresh and not question.startswith("/起卦"):
            question = "/起卦 " + question

        def persist():
            with db:
                db.execute("INSERT OR REPLACE INTO readings VALUES (?,?,?,?,?,?)",
                           (owner, active, kind, subject, title, encode(history)))
                db.execute("UPDATE contacts SET active=? WHERE owner=?", (active, owner))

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
        row = self.db.execute("SELECT history FROM readings WHERE owner=? AND id=?", (owner, rid)).fetchone()
        return json.loads(row["history"])
