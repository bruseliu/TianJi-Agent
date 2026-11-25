"""Python 对话层可直接调用的典籍目录与分节查询。"""

import argparse
import json
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent / "vendor/pi-classics-kb"
BOOK = ROOT / "古籍/子平/子平真诠"
REVISION = "7b0f5bb354c903a6de65b27fd8156de120a7ab2b"


def list_chapters(keyword=""):
    """按篇名筛选，留空返回全书目录。"""
    if not BOOK.is_dir():
        raise FileNotFoundError("请先运行 bash setup-classics.sh 获取《子平真诠》")
    return [p.stem for p in sorted(BOOK.glob("[0-9][0-9]-*.md")) if keyword in p.stem]


def get_section(chapter, section="原文"):
    """读取选定篇章的二级标题，返回来源行号与逐字引文。"""
    if chapter not in list_chapters():
        raise ValueError("未找到篇章，请先查询目录")
    path = BOOK / (chapter + ".md")
    lines = path.read_text(encoding="utf-8").splitlines()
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
        relative = quote(path.relative_to(ROOT).as_posix())
        return {
            "书名": "子平真诠", "章节": chapter, "分节": name,
            "内容": "\n".join(lines[start:end]),
            "出处": f"https://github.com/Zefyr1120/pi-classics-kb/blob/{REVISION}/{relative}#L{start+1}-L{end}",
        }
    raise ValueError("可用分节：" + "、".join(name for _, name in headings))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="", help="篇名关键词或完整章节名")
    parser.add_argument("--section", help="按完整章节名取节，例如 原文 或 疏解")
    args = parser.parse_args()
    try:
        result = get_section(args.query, args.section) if args.section else list_chapters(args.query)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
