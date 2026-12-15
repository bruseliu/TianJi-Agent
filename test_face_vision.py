import base64
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import face_vision
import wechat_bot
from chat import new_history, respond
from physiognomy import REVISION, get_face_section, list_face_sections
from sessions import Sessions
from wechat_bot import handle, parse_face_trigger


class PhysiognomyKBTests(unittest.TestCase):
    def test_list_and_get_face_section(self):
        sections = list_face_sections()
        self.assertEqual(
            sections,
            [
                "一、面部三停",
                "二、五官（五岳）",
                "三、十二宫",
                "四、气色看法",
                "五、面相基本格局",
                "六、女性面相特点",
                "七、男性面相特点",
            ],
        )
        self.assertEqual(list_face_sections("五官"), ["二、五官（五岳）"])
        result = get_face_section("一、面部三停")
        self.assertEqual(result["书名"], "面相参考规则")
        self.assertEqual(result["章节"], "一、面部三停")
        self.assertIn("上停", result["内容"])
        self.assertTrue(
            result["出处"].startswith(
                f"https://github.com/tenpai-ai/kanxiang/blob/{REVISION}/"
                "skills/tenpai-kanxiang/references/mianxiang.md#L"
            )
        )

    def test_chat_respond_with_face_tool(self):
        replies = iter([
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_face_1",
                    "type": "function",
                    "function": {
                        "name": "get_face_section",
                        "arguments": json.dumps({"section": "一、面部三停"}, ensure_ascii=False),
                    },
                }],
            },
            {"role": "assistant", "content": "三停匀称，精气神足。"},
        ])
        answer = respond(new_history(), "面相三停怎么看？", send=lambda _msgs: next(replies))
        self.assertIn("三停匀称", answer)
        self.assertIn("面相参考规则[一、面部三停]", answer)


class FaceVisionTests(unittest.TestCase):
    def test_trigger_matching(self):
        self.assertEqual(parse_face_trigger("看面相"), (True, ""))
        self.assertEqual(parse_face_trigger("/看面相"), (True, ""))
        self.assertEqual(parse_face_trigger("@天机 看面相"), (True, ""))
        self.assertEqual(parse_face_trigger("@天机\u2005看面相 事业"), (True, "事业"))
        self.assertEqual(parse_face_trigger("看面相：感情"), (True, "感情"))
        self.assertEqual(parse_face_trigger("看面相里的三停是什么意思？"), (False, ""))

    def test_prepare_face_image_validation(self):
        with TemporaryDirectory() as tmpdir:
            bad = Path(tmpdir) / "bad.bin"
            bad.write_bytes(b"not-an-image")
            with self.assertRaises(ValueError):
                face_vision.prepare_face_image(bad)

            good = Path(tmpdir) / "face.png"
            try:
                import cv2
                import numpy as np
            except ImportError:
                png = base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
                )
                good.write_bytes(png)
                url, meta = face_vision.prepare_face_image(good)
            else:
                img = np.full((240, 240, 3), 180, dtype=np.uint8)
                cv2.circle(img, (120, 120), 70, (90, 90, 90), 3)
                cv2.line(img, (90, 100), (110, 100), (40, 40, 40), 3)
                cv2.line(img, (130, 100), (150, 100), (40, 40, 40), 3)
                cv2.imwrite(str(good), img)
                with patch.object(face_vision, "_detect_face_mediapipe", return_value=None), \
                     patch.object(face_vision, "_detect_face_haar", return_value=None):
                    url, meta = face_vision.prepare_face_image(good)
            self.assertTrue(url.startswith("data:image/"))
            self.assertIn("已定位人脸", meta)


class WeChatFaceFlowTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.db"
        self.sent = []
        self.media_calls = []
        self.seen = []
        self.face_calls = []
        self.history_items = []

        def fake_vision_respond(history, prompt, *, image_url=None, stored_question=None):
            self.face_calls.append((prompt, image_url, stored_question))
            history.extend([
                {"role": "user", "content": stored_question or prompt},
                {"role": "assistant", "content": "面相总批：眉目清朗，主见强。"},
            ])
            return "面相总批：眉目清朗，主见强。"

        self.sessions = Sessions(
            self.path,
            respond=lambda history, q: ["文字回复 " + q],
            palm_respond=fake_vision_respond,
            classify=lambda q, records, active: {"action": "continue", "title": "面相"},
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
            Path(args[out_idx]).write_bytes(b"fake-face-bytes")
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

    def test_group_quoted_and_two_step_face_flow(self):
        room = "g1@chatroom"
        # 引用照片一步看面相
        self.history_items = [{"id": "face-local-88", "serverId": "srv-face-88", "type": 3}]
        with patch.object(
            wechat_bot, "prepare_face_image",
            return_value=("data:image/jpeg;base64,FACE1", {"已定位人脸": True, "几何测量": "脸型长宽匀称"}),
        ):
            self.incoming(
                room, sender="bob", body="@天机 看面相 感情",
                mention=True, kind=49, app_type=57,
                quote={"type": 3, "serverId": "srv-face-88"},
            )
        self.assertEqual(self.media_calls[-1][2:4], (room, "face-local-88"))
        self.assertEqual(self.sent[-1], (room, "面相总批：眉目清朗，主见强。"))
        self.assertIn("感情", self.face_calls[0][0])

        # 两步触发：先 @天机 看面相，再发图
        self.incoming(room, sender="carol", body="@天机 看面相", mention=True, kind=1)
        self.assertIn("正面照片", self.sent[-1][1])
        self.assertTrue(self.sessions.has_pending_face(room, "carol"))
        with patch.object(
            wechat_bot, "prepare_face_image",
            return_value=("data:image/jpeg;base64,FACE2", {"已定位人脸": True, "几何测量": ""}),
        ):
            self.incoming(room, sender="carol", kind=3)
        self.assertEqual(self.sent[-1], (room, "面相总批：眉目清朗，主见强。"))
        self.assertFalse(self.sessions.has_pending_face(room, "carol"))

    def test_private_face_persist_and_switch_from_palm(self):
        # 先触发看手相，再改为看面相，应覆盖旧等待态
        self.incoming(body="看手相", kind=1)
        self.assertTrue(self.sessions.has_pending_palm("alice", "alice"))
        self.incoming(body="看面相 事业", kind=1)
        self.assertFalse(self.sessions.has_pending_palm("alice", "alice"))
        self.assertTrue(self.sessions.has_pending_face("alice", "alice"))

        with patch.object(
            wechat_bot, "prepare_face_image",
            return_value=("data:image/jpeg;base64,FACE3", {"已定位人脸": True, "几何测量": ""}),
        ):
            self.incoming(kind=3)
        self.assertEqual(self.sent[-1][1], "面相总批：眉目清朗，主见强。")
        self.incoming(body="解读列表", kind=1)
        self.assertIn("事业", self.sent[-1][1])
        stored = json.dumps(self.sessions.history("alice", 1), ensure_ascii=False)
        self.assertNotIn("base64", stored)

    def test_oracle_combines_prior_face_and_palm_readings(self):
        captured_system = []

        def fake_text_answers(history, question):
            captured_system.append(history[0]["content"])
            history.extend([
                {"role": "user", "content": question},
                {"role": "assistant", "content": "已结合手相面相解卦。"},
            ])
            return ["已结合手相面相解卦。"]

        self.sessions.respond = fake_text_answers
        # 先做面相，再做手相
        self.incoming(body="看面相", kind=1)
        with patch.object(
            wechat_bot, "prepare_face_image",
            return_value=("data:image/jpeg;base64,F1", {"已定位人脸": True, "几何测量": ""}),
        ):
            self.incoming(kind=3)

        self.incoming(body="看手相", kind=1)
        with patch.object(
            wechat_bot, "prepare_palm_image",
            return_value=("data:image/jpeg;base64,P1", {"手别": "右手", "已定位手掌": True, "几何测量": ""}),
        ):
            self.incoming(kind=3)

        # 再起卦要求结合前面结果
        self.incoming(body="起卦 结合前面的手相和面相看看这次合作", kind=1)
        self.assertTrue(captured_system)
        self.assertIn("此前手相解读", captured_system[-1])
        self.assertIn("此前面相解读", captured_system[-1])
        self.assertIn("眉目清朗", captured_system[-1])
