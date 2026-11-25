import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sessions import Sessions
from wechat_bot import handle


class WelcomeTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.db"
        self.sent = []
        self.seen = []
        self.member = False
        self.open()

    def open(self):
        self.sessions = Sessions(self.path)
        self.sessions.replies = lambda room, sender, question: ["回答 " + question]
        self.addCleanup(self.sessions.db.close)

    def wx(self, *args):
        if args[:2] == ("messages", "send"):
            self.sent.append(args[4])
        elif args[:2] == ("messages", "get"):
            return json.dumps(self.message)
        elif args[:2] == ("chats", "get"):
            return json.dumps(dict(id=args[2], kind="direct", classification={
                "namespace": "wechat", "category": "unknown"}))
        elif args[:3] == ("contacts", "requests", "get"):
            return json.dumps(dict(id=args[3], isContact=self.member, peerId="alice"))
        else:
            self.fail(str(args))

    def incoming(self, room="alice", sender="alice", body="你好", mention=False, kind=1):
        mid = str(len(self.sent) + len(self.seen))
        self.message = dict(id=mid, threadId=room, direction="incoming", type=kind,
                            senderId=sender, body=body, mentions={"self": mention})
        self.event("message.committed", dict(threadId=room, messageId=mid, origin="live"))

    def event(self, kind, data):
        handle(dict(kind=kind, data=data), None, self.sessions, self.seen, self.wx)

    def test_group_scope(self):
        room = "r@chatroom"
        self.incoming(room)
        self.assertFalse(self.sent)
        self.incoming(room, body="@天机", mention=True)
        self.incoming(room, body="@天机 你好", mention=True)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[-1], "回答 你好")
        self.incoming(room, sender="bob", body="@天机", mention=True)
        self.incoming()
        self.assertEqual(len(self.sent), 5)

    def test_friend_sync_and_restart(self):
        data = dict(source="contact_sync", requestId="req")
        self.event("friend_request.updated", data)
        self.assertFalse(self.sent)
        self.member = True
        self.event("friend_request.updated", data)
        self.sessions.db.close()
        self.open()
        self.event("friend_request.updated", dict(action="accept_request", contactId="alice"))
        self.incoming()
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[-1], "回答 你好")

    def test_first_private_question(self):
        self.incoming()
        self.assertEqual(len(self.sent), 2)
        self.assertIn("起卦", self.sent[0])
        self.assertEqual(self.sent[1], "回答 你好")

    def test_system_notice(self):
        self.incoming(kind=10000, sender=None, body="你已添加了对方，现在可以开始聊天了")
        self.incoming(kind=3)
        self.assertEqual(len(self.sent), 1)
