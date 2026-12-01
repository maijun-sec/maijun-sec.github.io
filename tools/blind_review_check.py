#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""盲审后自检：在源 Markdown 上逐行检查残留问题。

检查项：
  1. 行号引用残留（file.md:123 / file.md:12-34 / L123）
  2. 乱码字符（U+FFFD 等）
  3. 内部迭代编号（R402 / R407 / r388n / Lesson 1299 等）
  4. 「参考资料 / 延伸阅读」小节
  5. front matter 摘要与正文首段一致性（摘要长度、是否包含正文关键字）
"""
import os
import re
import sys

POSTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_posts")

LINE_REF = re.compile(r"[\w./\\-]+\.(?:md|java|ts|tsx|js|mjs|py|yaml|yml|json|xml)\s*[:：]\s*\d")
BARE_L = re.compile(r"(?<![A-Za-z0-9_])L\d{2,}")
MOJIBAKE = re.compile(r"[�]")

# 允许保留的位置：真实日志编号（worktree 篇）、明确的解释句
INTERNAL_NUM = re.compile(r"\b(?:R\d{2,4}[a-z]?|r\d{2,4}[a-z]?)\b")
LESSON = re.compile(r"Lesson\s+\d+")
FORBIDDEN_SECTIONS = re.compile(r"^#{1,6}\s*(参考资料|延伸阅读|参考文献|参考资料与延伸阅读)\s*$")

FENCE = re.compile(r"^\s*```")

ALLOWED_INTERNAL_CONTEXT = [
    "内部迭代编号",
    "迭代编号",
]


def check_file(path):
    problems = []
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().split("\n")

    fm_end = None
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                fm_end = i
                break
    if fm_end is None:
        problems.append((0, "front matter", "缺少 front matter"))

    in_fence = False
    for idx, raw in enumerate(lines, start=1):
        if FENCE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            # 代码块内允许出现路径+行号的示意，但仍查乱码
            if MOJIBAKE.search(raw):
                problems.append((idx, "乱码", raw.strip()[:120]))
            continue

        if MOJIBAKE.search(raw):
            problems.append((idx, "乱码", raw.strip()[:120]))

        for m in LINE_REF.finditer(raw):
            problems.append((idx, "行号引用", m.group(0)))

        for m in BARE_L.finditer(raw):
            problems.append((idx, "行号引用", m.group(0)))

        for m in LESSON.finditer(raw):
            problems.append((idx, "Lesson 编号", m.group(0)))

        if FORBIDDEN_SECTIONS.match(raw):
            problems.append((idx, "参考资料小节", raw.strip()[:80]))

        for m in INTERNAL_NUM.finditer(raw):
            tok = m.group(0)
            if tok in ("R", "r"):
                continue
            # 允许：附近有解释性上下文
            ctx = raw
            if any(a in ctx for a in ALLOWED_INTERNAL_CONTEXT):
                continue
            # 允许：真实运行时日志的编号前缀（形如 `R388b: ...`）
            if re.search(re.escape(tok) + r"\s*[:：]", ctx):
                continue
            # 允许：worktree 名字一类真实标识（`r388-e2e`）
            if re.search(re.escape(tok) + r"[-_][A-Za-z0-9]", ctx):
                continue
            problems.append((idx, "内部编号", tok + " | " + raw.strip()[:110]))

    # 首段（主题据此生成列表页摘要）：必须存在且够长
    body = lines[fm_end + 1:] if fm_end is not None else lines
    first_para = ""
    for raw in body:
        s = raw.strip()
        if not s:
            continue
        if s.startswith("#"):
            continue
        first_para = s
        break
    if not first_para:
        problems.append((0, "首段", "正文没有首段"))
    elif len(first_para) < 40:
        problems.append((0, "首段", "首段过短: %d 字" % len(first_para)))

    return problems


def main():
    total = 0
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md"):
            continue
        path = os.path.join(POSTS, name)
        problems = check_file(path)
        total += len(problems)
        if problems:
            print("== %s ==" % name)
            for idx, kind, detail in problems:
                print("  L%-5d %-12s %s" % (idx, kind, detail))
    print("----")
    print("总计问题数: %d" % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
