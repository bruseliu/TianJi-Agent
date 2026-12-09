import base64
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import palm_vision
import wechat_bot
from chat import new_history, respond
from sessions import Sessions
from wechat_bot import handle, parse_palm_trigger


class PalmVisionUnitTests(unittest.TestCase):
    def test_prepare_palm_image_fallback_and_validation(self):
        with TemporaryDirectory() as tmpdir:
            bad = Path(tmpdir) / "bad.bin"
            bad.write_bytes(b"not-an-image")
            with self.assertRaises(ValueError):
                palm_vision.prepare_palm_image(bad)

            good = Path(tmpdir) / "hand.png"
            try:
                import cv2
                import numpy as np
            except ImportError:
                png = base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
                )
                good.write_bytes(png)
                url, meta = palm_vision.prepare_palm_image(good)
            else:
                img = np.full((240, 240, 3), 180, dtype=np.uint8)
                cv2.line(img, (40, 60), (200, 120), (60, 60, 60), 3)
                cv2.line(img, (50, 140), (190, 180), (40, 40, 40), 3)
                cv2.imwrite(str(good), img)
                with patch.object(palm_vision, "_detect_hand", return_value=None):
                    url, meta = palm_vision.prepare_palm_image(good)
            self.assertTrue(url.startswith("data:image/"))
            self.assertIn("已定位手掌", meta)


class PalmTriggerTests(unittest.TestCase):
    def test_trigger_matching(self):
        self.assertEqual(parse_palm_trigger("看手相"), (True, ""))
        self.assertEqual(parse_palm_trigger("/看手相"), (True, ""))
        self.assertEqual(parse_palm_trigger("@天机 看手相"), (True, ""))
        self.assertEqual(parse_palm_trigger("@天机\u2005看手相 帮我看事业"), (True, "帮我看事业"))
        self.assertEqual(parse_palm_trigger("看手相：感情"), (True, "感情"))
        self.assertEqual(parse_palm_trigger("看手相里的生命线是什么意思？"), (False, ""))
        self.assertEqual(parse_palm_trigger("你好"), (False, ""))


class PalmMultimodalChatTests(unittest.TestCase):
    def test_respond_sends_image_and_strips_base64_from_history(self):
        captured = []

        def fake_send(messages):
            captured.append(json.loads(json.dumps(messages, ensure_ascii=False)))
            return {"role": "assistant", "content": "主线清晰，整体精力充沛。"}

        history = new_history()
        fake_url = "data:image/jpeg;base64,AAAA"
        answer = respond(
            history,
            "请解读手相",
            send=fake_send,
            image_url=fake_url,
            stored_question="[手掌照片] 请解读这张手相。",
        )
        self.assertEqual(answer, "主线清晰，整体精力充沛。")
        sent_user = captured[0][-1]
        self.assertIsInstance(sent_user["content"], list)
        self.assertEqual(sent_user["content"][1]["image_url"]["url"], fake_url)
        # 历史记录里不应保留 Base64 图片数据
        self.assertEqual(history[-2]["content"], "[手掌照片] 请解读这张手相。")
        self.assertNotIn("base64", json.dumps(history, ensure_ascii=False))


class WeChatPalmFlowTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.db"
        self.sent = []
        self.media_calls = []
        self.seen = []
        self.palm_calls = []
        self.history_items = []

        def fake_palm_respond(history, prompt, *, image_url=None, stored_question=None):
            self.palm_calls.append((prompt, image_url, stored_question))
            history.extend([
                {"role": "user", "content": stored_question or prompt},
                {"role": "assistant", "content": "手相解读完成：生命线清晰。"},
            ])
            return "手相解读完成：生命线清晰。"

        self.sessions = Sessions(
            self.path,
            respond=lambda history, q: ["文字回复 " + q],
            palm_respond=fake_palm_respond,
            classify=lambda q, records, active: {"action": "continue", "title": "手相"},
        )
        self.addCleanup(self.sessions.db.close)

    def wx(self, *args):
        if args[:2] == ("messages", "send"):
            self.sent.append((args[2], args[4]))
            return "{}"
        if args[:2] == ("messages", "get"):
            return json.dumps(self.message)
        if args[:2] == ("messages", "media"):
            self.media_calls.append(args)
            out_idx = args.index("--output") + 1
            Path(args[out_idx]).write_bytes(b"fake-image-bytes")
            return "{}"
        if args[:2] == ("messages", "list"):
            return json.dumps({"items": self.history_items})
        if args[:2] == ("chats", "get"):
            return json.dumps(dict(id=args[2], kind="direct", classification={
                "namespace": "wechat", "category": "unknown"}))
        self.fail(str(args))

    def incoming(self, room="alice", sender="alice", body="", mention=False, kind=1, app_type=None, quote=None):
        mid = str(len(self.sent) + len(self.seen) + len(self.media_calls))
        self.message = dict(
            id=mid, threadId=room, direction="incoming", type=kind,
            appMessageType=app_type, quote=quote,
            senderId=sender, body=body, mentions={"self": mention},
        )
        handle(
            dict(kind="message.committed", data=dict(threadId=room, messageId=mid, origin="live")),
            None, self.sessions, self.seen, self.wx,
        )

    def test_group_quoted_image_palm_flow(self):
        room = "g1@chatroom"
        self.history_items = [{"id": "img-local-125", "serverId": "srv-999", "type": 3}]
        with patch.object(
            wechat_bot, "prepare_palm_image",
            return_value=("data:image/jpeg;base64,QUOTED", {"手别": "左手", "宽": 512, "高": 512, "已定位手掌": False}),
        ):
            self.incoming(
                room,
                sender="bob",
                body="@天机不可泄露\u2005看手相 事业",
                mention=True,
                kind=49,
                app_type=57,
                quote={"type": 3, "serverId": "srv-999"},
            )
        self.assertEqual(len(self.media_calls), 1)
        self.assertEqual(self.media_calls[0][2:4], (room, "img-local-125"))
        self.assertEqual(self.sent[-1], (room, "手相解读完成：生命线清晰。"))
        self.assertIn("事业", self.palm_calls[0][0])

    def test_group_palm_flow(self):
        room = "g1@chatroom"
        # 未触发前，群里普通图片不响应
        self.incoming(room, sender="bob", kind=3)
        self.assertFalse(self.sent)

        # @天机 看手相 触发等待发图
        self.incoming(room, sender="bob", body="@天机 看手相 事业", mention=True, kind=1)
        # 第一条是欢迎语，第二条是请发图提示
        self.assertEqual(len(self.sent), 2)
        self.assertIn("手掌照片", self.sent[-1][1])

        # 其他群成员发图不会消耗 bob 的等待状态
        self.incoming(room, sender="carol", kind=3)
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(self.sessions.has_pending_palm(room, "bob"))

        # bob 发图（群里图片消息无 @mention）
        with patch.object(
            wechat_bot, "prepare_palm_image",
            return_value=("data:image/jpeg;base64,XYZ", {"手别": "右手", "宽": 512, "高": 512, "已定位手掌": True}),
        ):
            self.incoming(room, sender="bob", kind=3)

        self.assertEqual(len(self.media_calls), 1)
        self.assertEqual(self.sent[-1], (room, "手相解读完成：生命线清晰。"))
        self.assertFalse(self.sessions.has_pending_palm(room, "bob"))
        self.assertIn("事业", self.palm_calls[0][0])
        self.assertIn("右手", self.palm_calls[0][0])

    def test_private_palm_retry_and_persist(self):
        # 私聊支持 @天机 看手相 触发
        self.incoming(body="@天机 看手相", kind=1)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("手掌照片", self.sent[-1][1])

        # 第一次发模糊图：提示重拍，保留等待状态
        with patch.object(wechat_bot, "prepare_palm_image", side_effect=ValueError("照片偏模糊，请重拍")):
            self.incoming(kind=3)
        self.assertEqual(self.sent[-1][1], "照片偏模糊，请重拍")
        self.assertTrue(self.sessions.has_pending_palm("alice", "alice"))

        # 第二次发清晰图：解读并写入私聊 SQLite 记录
        with patch.object(
            wechat_bot, "prepare_palm_image",
            return_value=("data:image/jpeg;base64,OK", {"手别": "左手", "宽": 600, "高": 600, "已定位手掌": True}),
        ):
            self.incoming(kind=3)
        self.assertEqual(self.sent[-1][1], "手相解读完成：生命线清晰。")
        self.assertFalse(self.sessions.has_pending_palm("alice", "alice"))

        # 私聊解读列表包含手相记录，且历史中不含 Base64
        self.incoming(body="解读列表", kind=1)
        self.assertIn("#1", self.sent[-1][1])
        self.assertIn("手相解读", self.sent[-1][1])
        stored_history = json.dumps(self.sessions.history("alice", 1), ensure_ascii=False)
        self.assertIn("手相解读完成", stored_history)
        self.assertNotIn("base64", stored_history)
