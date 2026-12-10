"""Python 对话层可直接调用的面相参考目录与分节查询。"""

import argparse
import json
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent / "vendor/kanxiang"
DOC = ROOT / "skills/tenpai-kanxiang/references/mianxiang.md"
REVISION = "2a4973d4ca76db2e8669e710cdf779ac383b2b5c"


def _load_lines():
    if not DOC.is_file():
        raise FileNotFoundError("请先运行 bash setup-palmistry.sh 获取相学参考知识库")
    return DOC.read_text(encoding="utf-8").splitlines()


def list_face_sections(keyword=""):
    """按节名筛选，留空返回全部二级目录。"""
    lines = _load_lines()
    return [line[3:].strip() for line in lines if line.startswith("## ") and keyword in line[3:].strip()]


def get_face_section(section):
    """读取选定二级标题分节，返回来源行号与逐字引文。"""
    lines = _load_lines()
    headings = [(i, line[3:].strip()) for i, line in enumerate(lines) if line.startswith("## ")]
    for index, (heading, name) in enumerate(headings):
        if name != section:
            continue
        end = headings[index + 1][0] if index + 1 < len(headings) else len(lines)
        start = heading + 1
        while start < end and not lines[start].strip():
            start += 1
        while end > start and not lines[end - 1].strip():
            end -= 1
        if start == end:
            raise ValueError("本节没有正文")
        relative = quote(DOC.relative_to(ROOT).as_posix())
        return {
            "书名": "面相参考规则", "章节": name, "分节": name,
            "内容": "\n".join(lines[start:end]),
            "出处": f"https://github.com/tenpai-ai/kanxiang/blob/{REVISION}/{relative}#L{start+1}-L{end}",
        }
    raise ValueError("可用分节：" + "、".join(name for _, name in headings))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="", help="分节关键词或完整分节名")
    parser.add_argument("--section", help="按完整分节名取节，例如 一、面部三停")
    args = parser.parse_args()
    try:
        result = get_face_section(args.section) if args.section else list_face_sections(args.query)
    except (FileNotFoundError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
