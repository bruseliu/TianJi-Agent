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
from palmistry import get_palm_section, list_sections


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
    tool("get_palm_section", "读取手相参考知识库指定分节。",
         {"section": {"type": "string", "enum": list_sections()}}, ["section"]),
]


def completion(messages, *, routing=False, vision=False):
    model = ((os.getenv("DEEPSEEK_VISION_MODEL") if vision else None)
             or os.getenv("DEEPSEEK_MODEL") or "deepseek-flash")
    payload = {"model": model,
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


def palm_prompt(note="", meta=None):
    info = []
    if meta and meta.get("手别"):
        info.append(f"检测手别：{meta['手别']}")
    if meta and meta.get("几何测量"):
        info.append(f"客观几何测量：{meta['几何测量']}")
    if note:
        info.append(f"用户关注：{note}")
    detail = "；".join(info)
    request = (
        "请根据这张手掌照片做手相文化解读，语气自然实在，篇幅精炼（约 300 至 500 字，3 至 4 个自然段），不要写成千篇一律的长篇体检报告。"
        "只有整张图严重模糊到连手型和三大主线都完全辨认不出时，才请用户重拍。"
        "严格遵循以下区分度要求：\n"
        "1. 必须先核对下面提供的客观几何测量数据（如有）再判断手型，严禁与实测比例矛盾；在五种基本手型（原始手/方形手/圆形手/锥形手/精神手）中明确选出最贴合的一类，绝不要默认把所有手都说成“厚实方正、踏实肯干”。\n"
        "2. 仔细观察这张手最突出的 2 至 3 个辨识特征，重点排查：是否断掌（智慧线与感情线合为一条横贯掌心的深纹）、生命线与智慧线起点相连还是分开、智慧线是明显平直还是大幅下垂、感情线终点止于中指下还是食指下、掌纹是简洁清晰还是细纹繁密。\n"
        "3. 严禁套用万金油话术（禁止反复使用“厚实肯干、话不多、能扛事、既理性又有直觉、命运线偏浅所以靠自己一步步走出来”这类模板句）。未明显看到的次要细纹（如太阳线、命运线）无需展开编理由，一句带过或直接略过，把笔墨集中在真正看得清、有辨识度的特征上。\n"
        "4. 调用 get_palm_section 查阅 1 至 3 个与这张手最匹配的分节，将参考要点自然融入白话解读；如有必要，结尾用一句话提醒如何补拍特写即可。"
    )
    if detail:
        request = f"{request}\n补充信息：{detail}"
    stored = f"[手掌照片]{('（' + detail + '）') if detail else ''} 请解读这张手相。"
    return request, stored


def respond(history, question, send=completion, *, image_url=None, stored_question=None):
    user_index = len(history)
    if image_url:
        user_msg = {"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]}
    else:
        user_msg = {"role": "user", "content": question}
    messages = history + [user_msg]
    sources = {}
    for _ in range(8):
        message = completion(messages, vision=True) if (image_url and send is completion) else send(messages)
        messages.append(message)
        if not message.get("tool_calls"):
            answer = message.get("content")
            if not answer:
                raise ValueError("模型返回空回答")
            if sources:
                answer += "\n\n本轮查阅原文\n" + "\n".join(
                    f"- {label}({url})" for label, url in sources.items())
            if image_url:
                messages[user_index] = {"role": "user", "content": stored_question or question}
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
                    sources[f"《子平真诠》[{result['章节']}]"] = result["出处"]
                elif fn["name"] == "get_palm_section":
                    result = get_palm_section(args["section"])
                    sources[f"手相参考规则[{result['章节']}]"] = result["出处"]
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
                "手相问题或看手相照片时，以清晰可见的手型、指形和主线为主体，用自然温润的日常中文整体解读；"
                "若个别次要纹路偏浅或略受光线影响，顺口说明并结合整体给出大致方向性判断，不机械罗列“看不清清单”，也不凭空编造奇特纹路；"
                "每轮从工具目录选1至3节调用 get_palm_section 查手相参考规则并自然融入解读，不做医疗诊断或宿命断言。"
                "周易问事请用户输入 /起卦 加所问事项。已有本地卦盘时，沿用最近一卦和所附卦爻辞，"
                "结合所问事项逐条解释动爻，无动爻侧重本卦卦辞。解卦无需生辰，不调用八字工具。"
                "区分逐字引文和解读。出处链接由程序附上。无依据就说明，勿断言未来事件。"}]


def answers(history, question):
    command, *arguments = question.split(maxsplit=1) or [""]
    if command == "/看手相":
        if not arguments:
            yield ("用法：/看手相 图片路径 [想问的问题]")
            return
        from palm_vision import prepare_palm_image
        parts = arguments[0].split(maxsplit=1)
        image_path = parts[0]
        note = parts[1].strip() if len(parts) > 1 else ""
        image_url, meta = prepare_palm_image(image_path)
        prompt, stored = palm_prompt(note, meta)
        yield respond(history, prompt, image_url=image_url, stored_question=stored)
        return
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
