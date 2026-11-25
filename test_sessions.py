import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sessions import Sessions


class SessionsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.db"
        self.now = 0
        self.decision = {}
        self.open()

    def open(self):
        def answer(history, question):
            history.append({"role": "user", "content": question})
            if "排盘" in question:
                chart = {"四柱": {"年柱": question}}
                history.append({"role": "tool", "content": json.dumps(chart)})
            if question.startswith("/起卦"):
                history.append({"role": "assistant", "content": "固定测试卦"})
                yield "固定测试卦"
            yield str([m["content"] for m in history[1:]])

        self.s = Sessions(self.path, respond=answer, classify=lambda *_: self.decision,
                          clock=lambda: self.now)
        self.addCleanup(self.s.db.close)

    def ask(self, question, action="continue", subject="", room="alice", sender="alice"):
        self.decision = dict(action=action, subject=subject, title=question)
        return list(self.s.replies(room, sender, question))[-1]

    def test_group_expiry_and_isolation(self):
        room = "group@chatroom"
        self.ask("第一句", room=room)
        self.now += 86399
        self.assertIn("第一句", self.ask("第二句", room=room))
        self.assertNotIn("第一句", self.ask("另外的人", room=room, sender="bob"))
        self.now += 86400
        self.assertNotIn("第一句", self.ask("第三句", room=room))
        self.assertFalse(self.s.db.execute("SELECT * FROM contacts").fetchall())

    def test_subject_profile_and_switch(self):
        self.assertIn("自己", self.ask("生日资料", "chart"))
        self.assertIn("生日资料", self.ask("给本人排盘", subject="本人"))
        self.assertIn("已保存", self.ask("保存为我的命盘"))
        self.assertNotIn("生日资料", self.ask("给朋友排盘", "chart", "朋友"))
        self.assertIn("朋友排盘", self.ask("那明年呢"))
        self.assertNotIn("已保存", self.ask("保存为我的命盘"))
        self.assertNotIn("朋友排盘", self.ask("那我自己呢"))
        self.assertIn("给本人排盘", self.ask("用我的命盘"))
        self.ask("删除我的命盘")
        self.assertIn("还没有", self.ask("查看我的命盘"))

    def test_restart_and_owner_scope(self):
        self.ask("/起卦 工作")
        self.ask("/起卦 旅行")
        self.s.db.close()
        self.open()
        self.assertIn("#1", self.ask("解读列表"))
        self.assertIn("工作", self.ask("切换解读 1"))
        reply = self.ask("接着说")
        self.assertIn("固定测试卦", reply)
        self.assertNotIn("旅行", reply)
        self.assertNotIn("工作", self.ask("切换解读 1", room="bob", sender="bob"))
