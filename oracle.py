"""三钱起卦。行序均为初爻至上爻。"""

import secrets

SOURCE = ("https://github.com/JinyangWang27/ichingpy/blob/"
          "4eb8c0f7ba49fcd14d062be04a1bec8ba7554139/src/ichingpy/data/iching_zh.json")


def cast_reading(values=None):
    try:
        from ichingpy import Hexagram
    except ImportError as error:
        raise ValueError("请按 README 安装起卦依赖，并使用 .venv/bin/python chat.py 启动") from error
    if values is None:
        # 每次抛铜钱实时取系统加密随机熵，严格按三钱法 1/8, 3/8, 3/8, 1/8 分布生成六爻。
        hexagram = Hexagram.from_binary([sum(secrets.randbits(1) for _ in range(3)) for _ in range(6)])
    else:
        if len(values) != 6 or any(v not in (6, 7, 8, 9) for v in values):
            raise ValueError("手摇结果须从初爻到上爻输入六个数，每个为 6、7、8 或 9")
        hexagram = Hexagram.from_binary([v - 6 for v in values])
    original = hexagram.interpretation
    changed = original.transformed
    moving = [line.name for line in original.lines if line.is_transform]
    scores = " ".join(str(v + 6) for v in hexagram.values)
    lines = [f"六爻（自下而上） {scores}", f"本卦 {original.name} · {original.text}",
             f"动爻 {'、'.join(moving) or '无'}", f"变卦 {changed.name} · {changed.text}"]
    lines.extend(f"{line.name}　{line.text}" for line in original.lines)
    if len(moving) == 6 and original.use:
        lines.append(f"{original.use.name}　{original.use.text}")
    return "\n".join(lines + [f"经文出处（ichingpy 中文转录） {SOURCE}"])
