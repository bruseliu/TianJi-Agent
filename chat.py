"""天机命盘对话的 DeepSeek 命令行入口。"""

import json
import os
import sys
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from chart import birth_chart
from classics import get_section, list_chapters
from oracle import cast_reading


def tool(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": required, "additionalProperties": False},
    }}


chart_fields = {key: {"type": "integer"} for key in ("year", "month", "day", "hour", "minute")}
chart_fields.update(calendar={"type": "string", "enum": ["公历", "农历"]},
                    gender={"type": "string", "enum": ["男", "女"]}, leap={"type": "boolean"})
TOOLS = [
    tool("birth_chart", "按已确认的东八区标准时间排盘。leap 表示农历闰月。",
         chart_fields, [key for key in chart_fields if key != "leap"]),
    tool("get_section", "读取《子平真诠》指定篇章的原文。",
         {"chapter": {"type": "string", "enum": list_chapters()}}, ["chapter"]),
]


def completion(messages, *, routing=False):
    payload = {"model": os.getenv("DEEPSEEK_MODEL") or "deepseek-flash",
               "messages": messages, "thinking": {"type": "disabled"}}
    if routing:
        payload["response_format"] = {"type": "json_object"}
    else:
        payload["tools"] = TOOLS
    request = Request("https://api.deepseek.com/chat/completions",
                      data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json",
                               "Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"]})
    with urlopen(request, timeout=90) as response:
        choice = json.load(response)["choices"][0]
    if choice["finish_reason"] not in ("stop", "tool_calls"):
        raise ValueError("模型输出未完成，请缩短问题后重试")
    return choice["message"]


def respond(history, question, send=completion):
    messages = history + [{"role": "user", "content": question}]
    sources = {}
    for _ in range(8):
        message = send(messages)
        messages.append(message)
        if not message.get("tool_calls"):
            answer = message.get("content")
            if not answer:
                raise ValueError("模型返回空回答")
            if sources:
                answer += "\n\n本轮查阅原文\n" + "\n".join(
                    f"- 《子平真诠》[{chapter}]({url})" for chapter, url in sources.items())
            history[:] = messages
            return answer
        for call in message["tool_calls"]:
            try:
                fn = call["function"]
                args = json.loads(fn["arguments"])
                if fn["name"] == "birth_chart":
                    result = birth_chart(**args)
                elif fn["name"] == "get_section":
                    result = get_section(args["chapter"], "原文")
                    sources[result["章节"]] = result["出处"]
                else:
                    raise ValueError("未知工具")
            except Exception as error:
                result = {"错误": str(error)}
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result, ensure_ascii=False)})
    raise ValueError("本轮工具调用次数已达上限，请缩小问题范围")


def new_history():
    return [{"role": "system", "content": f"今天是{date.today()}。你是八字文化解读助手。"
                "排盘前确认历法、出生地、性别和出生时间，只追问缺失项。"
                "只支持明确的东八区标准时间，勿猜时辰。整点可用零分。用 birth_chart 排盘，"
                "更正生日时重新调用。个人解读以最新命盘为依据，按大运阶段概述。"
                "八字解读默认写给第一次接触八字的人。开头用一两句日常中文直接回答所问，"
                "讲人生阶段时先说哪几年、这段解读与生活有什么关系。每段只讲一个重点。"
                "能用普通话说明的就省去术语。必须用或用户主动问到的词，第一次出现就用一句白话解释，"
                "例如把“大运”说成“传统八字把人生划分出的十年阶段”。避免用另一个术语解释术语。"
                "举生活例子时写清是假设，别替用户编经历。典籍短引放在白话回答之后，保留原句，"
                "再说明它支持哪一点。用户明确想看专业推导时才展开术语和推算过程。"
                "八字典籍问题从工具目录选1至3篇，每轮调用 get_section 读原文再解释。"
                "周易问事请用户输入 /起卦 加所问事项。已有本地卦盘时，沿用最近一卦和所附卦爻辞，"
                "结合所问事项逐条解释动爻，无动爻侧重本卦卦辞。解卦无需生辰，不调用八字工具。"
                "区分逐字引文和解读。出处链接由程序附上。无依据就说明，勿断言未来事件。"}]


def answers(history, question):
    command, *arguments = question.split(maxsplit=1) or [""]
    if command == "/起卦":
        if not arguments:
            yield ("用法：/起卦 所问事项；手摇可在末尾加 | 9 7 7 7 7 7")
            return
        subject, manual, scores = arguments[0].partition("|")
        if not subject.strip():
            raise ValueError("请输入所问事项")
        values = [int(v) for v in scores.split()] if manual else None
        reading = cast_reading(values)
        # 先保存卦盘，即使解读请求中断，追问也能继续用这次结果。
        history.extend([{"role": "user", "content": question},
                        {"role": "assistant", "content": reading}])
        yield reading
        question = "请结合刚才所问事项解读这次卦盘。"
    yield respond(history, question)


def main():
    if not os.getenv("DEEPSEEK_API_KEY"):
        raise SystemExit("请先设置环境变量 DEEPSEEK_API_KEY")
    history = new_history()
    user_label, agent_label = "你 >", "天机 >"
    if sys.stdout.isatty() and os.getenv("TERM") != "dumb" and not os.getenv("NO_COLOR"):
        user_label = f"\033[1;36m{user_label}\033[0m"
        agent_label = f"\033[1;32m{agent_label}\033[0m"
    print("天机对话已启动。输入 /起卦 加问题可问卦，/quit 退出。本次对话内容会发送给 DeepSeek。")
    while True:
        try:
            print(f"\n{user_label}", end=" ", flush=True)
            question = input().strip()
            if question == "/quit":
                break
            if question:
                for answer in answers(history, question):
                    print(f"\n{agent_label}\n{answer}", flush=True)
        except (EOFError, KeyboardInterrupt):
            break
        except HTTPError as error:
            print(f"DeepSeek 请求失败（HTTP {error.code}），请检查密钥、余额及模型设置。")
        except (URLError, TimeoutError, ValueError) as error:
            print(f"本轮未完成：{error}")


if __name__ == "__main__":
    main()
