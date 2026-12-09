import sqlite3
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import private_memory as mem
from sessions import Sessions


class PrivateMemoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state"
        self.key = ("alice", 1)
        # 构造旧版数据库，故意不记录时间。
        old = sqlite3.connect(self.path)
        old.execute("""CREATE TABLE readings(owner TEXT,id INTEGER,kind TEXT,subject TEXT,
                        title TEXT,history TEXT,PRIMARY KEY(owner,id))""")
        messages = [{"role":"system","content":"旧提示"}]
        for n in range(1,11):
            messages.extend([{"role":"user","content":f"问题{n}"},
                             {"role":"assistant","content":f"回复{n}"}])
        old.execute("INSERT INTO readings VALUES('alice',1,'chart','本人','事业',?)", (mem.dump(messages),))
        old.commit()
        old.close()
        self.s = Sessions(self.path)
        self.db = self.s.db
        self.worker = mem.connect(self.path)
        self.addCleanup(self.db.close)
        self.addCleanup(self.worker.close)
        self.now = int(time.time())

    def test_concurrent_turn_and_cas(self):
        def slow_summary(previous, batch):
            self.assertEqual(len(batch), 4)
            self.assertFalse(self.worker.in_transaction)
            with self.db:
                mem.append(self.db, self.key, [{"role":"user","content":"第十一轮"}], self.now)
            self.assertTrue(mem.compact(self.db,self.key,self.now,lambda *_:"先提交的摘要"))
            return "过时的摘要"
        self.assertFalse(mem.compact(self.worker,self.key,self.now,slow_summary))
        output = mem.dump(self.s.history(*self.key))
        self.assertIn("先提交的摘要",output)
        self.assertIn("第十一轮",output)
        self.assertNotIn("过时的摘要",output)
        self.assertNotIn("回复3",output)
        self.assertEqual(self.db.execute("SELECT count(*) FROM turns").fetchone()[0],11)
        self.assertIsNone(self.db.execute("SELECT history FROM readings").fetchone()[0])
        mem.install(self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM turns").fetchone()[0],11)

    def test_retention_after_failure_and_retry(self):
        future = self.now+31*mem.DAY
        def fail(*_):
            raise ValueError("模型不可用")
        with self.assertRaises(ValueError):
            mem.compact(self.worker,self.key,future,fail)
        mem.expire(self.db,future)
        self.assertEqual(self.db.execute("SELECT count(*) FROM turns").fetchone()[0],10)
        while mem.compact(self.worker,self.key,future,lambda *_:"事业摘要"):
            pass
        mem.expire(self.db,future)
        self.assertEqual(self.db.execute("SELECT count(*) FROM turns").fetchone()[0],0)
        self.assertIn("事业摘要",mem.dump(self.s.history(*self.key)))

    def test_artifacts_after_pruning(self):
        with self.db:
            mem.append(self.db,self.key,[{"role":"user","content":"/起卦 工作"},
                       {"role":"assistant","content":"原始卦盘"},
                       {"role":"tool","content":mem.dump({"四柱":{"年柱":"庚申"}})},
                       {"role":"tool","content":mem.dump({"章节":"论用神","出处":"link","内容":"整篇正文"})}],self.now)
        future = self.now+31*mem.DAY
        while mem.compact(self.worker,self.key,future,lambda *_:"旧问题"):
            pass
        mem.expire(self.db,future)
        history = mem.dump(self.s.history(*self.key))
        for value in ("庚申","原始卦盘","论用神","link"):
            self.assertIn(value,history)
        self.assertNotIn("整篇正文",history)
