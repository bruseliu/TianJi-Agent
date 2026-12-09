import json
import unittest

from chat import new_history, respond
from palmistry import REVISION, get_palm_section, list_sections


class PalmistryTests(unittest.TestCase):
    def test_list_sections(self):
        sections = list_sections()
        self.assertEqual(
            sections,
            [
                "一、手掌基本类型",
                "二、掌线解析",
                "三、指形与指节",
                "四、手掌区域（丘）",
                "五、手型与性格",
                "六、特殊纹路",
                "七、手相看健康",
                "八、左右手差异",
                "九、看手相步骤",
            ],
        )
        self.assertEqual(list_sections("掌线"), ["二、掌线解析"])

    def test_get_palm_section(self):
        result = get_palm_section("二、掌线解析")
        self.assertEqual(result["书名"], "手相参考规则")
        self.assertEqual(result["章节"], "二、掌线解析")
        self.assertEqual(result["分节"], "二、掌线解析")
        self.assertIn("生命线", result["内容"])
        self.assertIn("智慧线", result["内容"])
        self.assertIn("感情线", result["内容"])
        self.assertTrue(
            result["出处"].startswith(
                f"https://github.com/tenpai-ai/kanxiang/blob/{REVISION}/"
                "skills/tenpai-kanxiang/references/shouxiang.md#L"
            )
        )

    def test_unknown_section_lists_available(self):
        with self.assertRaises(ValueError) as ctx:
            get_palm_section("不存在的分节")
        self.assertIn("二、掌线解析", str(ctx.exception))

    def test_chat_respond_with_palm_tool(self):
        replies = iter([
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_palm_1",
                    "type": "function",
                    "function": {
                        "name": "get_palm_section",
                        "arguments": json.dumps({"section": "二、掌线解析"}, ensure_ascii=False),
                    },
                }],
            },
            {
                "role": "assistant",
                "content": "生命线主要看整体精力与生活节奏。",
            },
        ])
        history = new_history()
        answer = respond(history, "手相里的生命线怎么看？", send=lambda _msgs: next(replies))
        self.assertIn("生命线主要看整体精力与生活节奏。", answer)
        self.assertIn("本轮查阅原文", answer)
        self.assertIn("手相参考规则[二、掌线解析]", answer)
        self.assertIn(REVISION, answer)
