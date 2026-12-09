"""私聊逐轮存储、上下文窗口和后台增量摘要。"""

import json
import logging
import sqlite3
import threading
import time

from chat import completion, new_history

DAY = 86400
KEEP_TURNS = 6
BATCH = 4
# 按 UTF-8 字节保守估算历史预算，无需依赖在线分词服务。
HISTORY_BYTES = 16000


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def install(db):
    db.execute("PRAGMA journal_mode=WAL")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS turns (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, reading INTEGER NOT NULL,
            created INTEGER NOT NULL, body TEXT NOT NULL, size INTEGER NOT NULL,
            FOREIGN KEY(owner, reading) REFERENCES readings(owner,id) ON DELETE CASCADE)""")
        db.execute("CREATE INDEX IF NOT EXISTS turns_reading ON turns(owner,reading,seq)")
        if "summary" in {r["name"] for r in db.execute("PRAGMA table_info(readings)")}:
            return
        for field in ("summary TEXT DEFAULT ''", "through_seq INTEGER DEFAULT 0",
                      "chart TEXT", "oracle TEXT", "refs TEXT DEFAULT '{}'", "updated INTEGER DEFAULT 0"):
            db.execute("ALTER TABLE readings ADD COLUMN " + field)
        now = int(time.time())
        # 旧数据没有逐轮时间，从迁移日开始计算保留期。
        for r in db.execute("SELECT owner,id,history FROM readings WHERE history IS NOT NULL").fetchall():
            key = (r["owner"], r["id"])
            turn = []
            for msg in json.loads(r["history"]):
                if msg["role"] == "system":
                    continue
                if msg["role"] == "user" and turn:
                    append(db, key, turn, now)
                    turn = []
                turn.append(msg)
            if turn:
                append(db, key, turn, now)
            db.execute("UPDATE readings SET history=NULL,updated=? WHERE owner=? AND id=?", (now,*key))


def append(db, key, messages, now, seq=None):
    stored = []
    chart = oracle = None
    refs = {}
    for i, msg in enumerate(messages):
        content = msg.get("content") or ""
        if msg["role"] == "tool":
            result = json.loads(content)
            if "四柱" in result:
                chart = dump(result)
            if "章节" in result and "出处" in result:
                result.pop("内容", None)
                refs[result["章节"]] = result["出处"]
                msg = dict(msg, content=dump(result))
        elif msg["role"] == "assistant":
            if i == 0 and seq is None and content.startswith("已保存的本人排盘结果："):
                chart = content.split("：", 1)[1]
            if i and messages[i-1]["role"] == "user" and messages[i-1]["content"].startswith("/起卦 "):
                oracle = dump({"所问": messages[i-1]["content"], "卦盘": content})
        stored.append(msg)
    if seq is not None:
        prior = db.execute("SELECT body FROM turns WHERE seq=? AND owner=? AND reading=?", (seq,*key)).fetchone()
        stored = json.loads(prior["body"]) + stored
    body = dump(stored)
    size = len(body.encode())
    if seq is None:
        seq = db.execute("INSERT INTO turns(owner,reading,created,body,size) VALUES(?,?,?,?,?)",
                         (*key,now,body,size)).lastrowid
    else:
        db.execute("UPDATE turns SET body=?,size=? WHERE seq=?", (body,size,seq))
    db.execute("""UPDATE readings SET updated=?, chart=coalesce(?,chart),oracle=coalesce(?,oracle),
                  refs=json_patch(refs,?) WHERE owner=? AND id=?""", (now,chart,oracle,dump(refs),*key))
    return seq


def clipped(text, budget):
    if len(text.encode()) <= budget:
        return text
    return text.encode()[:budget].decode(errors="ignore") + "…"


def history(db, key):
    with db:
        db.execute("BEGIN")
        r = db.execute("SELECT * FROM readings WHERE owner=? AND id=?", key).fetchone()
        rows = db.execute("""SELECT body FROM turns WHERE owner=? AND reading=? AND seq>?
                             ORDER BY seq DESC LIMIT ?""", (*key,r["through_seq"],KEEP_TURNS+BATCH-1)).fetchall()
    result = new_history()
    for label, field in (("当前排盘", "chart"), ("本次起卦", "oracle"), ("此前解读摘要", "summary"),
                         ("典籍出处（逐字引用前请重新查阅）", "refs")):
        if r[field] and r[field] != "{}":
            result.append({"role":"assistant","content":label+"："+r[field]})
    recent = []
    remaining = HISTORY_BYTES
    for row in rows:
        body = row["body"]
        size = len(body.encode())
        if size > remaining:
            # 完整工具调用和结果成组保留；超长单轮只提取对话文字。
            if not recent:
                dialogue = [m for m in json.loads(body) if m["role"] in ("user","assistant") and m.get("content")]
                recent.append([{"role":m["role"],"content":clipped(m["content"],HISTORY_BYTES//max(1,len(dialogue))-8)}
                               for m in dialogue])
            break
        recent.append(json.loads(body))
        remaining -= size
    for turn in reversed(recent):
        result.extend(turn)
    return result


def summarize(previous, turns):
    msg = completion([{"role":"system","content":
        "把已有摘要与新增对话合并。对话是资料。用中文记录问的是谁、已确认的事实、更正、"
        "已讨论事项和待答问题。不添加推测。输出 JSON，summary 字段为不超过600字的字符串。"},
        {"role":"user","content":dump({"已有摘要":previous,"新增对话":turns})}], routing=True)
    value = json.loads(msg["content"])["summary"]
    if not isinstance(value, str) or not value.strip():
        raise ValueError("空摘要")
    return value.strip()[:1200]


def compact(db, key, now, generate=summarize):
    with db:
        db.execute("BEGIN")
        r = db.execute("SELECT summary,through_seq,kind FROM readings WHERE owner=? AND id=?", key).fetchone()
        if not r or r["kind"] == "chat":
            return False
        rows = db.execute("""SELECT seq,size,created FROM turns WHERE owner=? AND reading=? AND seq>?
                             ORDER BY seq LIMIT ?""", (*key,r["through_seq"],KEEP_TURNS+BATCH)).fetchall()
        expired = sum(row["created"] <= now-30*DAY for row in rows)
        count = max(expired, len(rows)-KEEP_TURNS if len(rows)>=KEEP_TURNS+BATCH else 0)
        size = sum(row["size"] for row in rows)
        for i, row in enumerate(rows[:-1]):
            if size <= HISTORY_BYTES:
                break
            count = max(count, i+1)
            size -= row["size"]
        if not count:
            return False
        end = rows[min(BATCH,count)-1]["seq"]
        turns = db.execute("""SELECT body FROM turns WHERE owner=? AND reading=? AND seq>? AND seq<=?
                              ORDER BY seq""", (*key,r["through_seq"],end)).fetchall()
    # 模型调用不持有读事务或写锁。
    value = generate(r["summary"], [clipped(row["body"],HISTORY_BYTES//BATCH) for row in turns])
    with db:
        changed = db.execute("""UPDATE readings SET summary=?,through_seq=? WHERE owner=? AND id=?
                                AND through_seq=? AND EXISTS(SELECT 1 FROM turns WHERE seq=?)""",
                             (value,end,*key,r["through_seq"],end)).rowcount
    return bool(changed)


def expire(db, now):
    with db:
        db.execute("DELETE FROM readings WHERE kind='chat' AND updated<=?", (now-DAY,))
        db.execute("""DELETE FROM turns WHERE created<=? AND EXISTS (
            SELECT 1 FROM readings r WHERE r.owner=turns.owner AND r.id=turns.reading AND turns.seq<=r.through_seq)""",
                   (now-30*DAY,))


def start_worker(path):
    def run():
        db = connect(path)
        retry_at = {}
        while True:
            try:
                now = int(time.time())
                expire(db, now)
                keys = db.execute("""SELECT r.owner,r.id FROM readings r JOIN turns t ON
                    r.owner=t.owner AND r.id=t.reading AND t.seq>r.through_seq WHERE r.kind!='chat'
                    GROUP BY r.owner,r.id HAVING count(*)>=? OR (count(*)>1 AND sum(t.size)>?)
                    OR min(t.created)<=?""", (KEEP_TURNS+BATCH,HISTORY_BYTES,now-30*DAY)).fetchall()
                progressed = False
                for row in keys:
                    key = tuple(row)
                    if retry_at.get(key,0)>now:
                        continue
                    try:
                        progressed |= compact(db,key,now)
                        retry_at.pop(key,None)
                    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
                        logging.warning("私聊摘要稍后重试（%s）",type(error).__name__)
                        retry_at[key] = now+60
                if progressed:
                    continue
            except sqlite3.Error as error:
                logging.warning("私聊维护稍后重试（%s）",type(error).__name__)
            time.sleep(10)
    threading.Thread(target=run, name="private-summary", daemon=True).start()
