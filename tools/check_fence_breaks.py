#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查代码围栏是否成对闭合。

闭合围栏必须**独占一行**（前面只有空白、后面没有别的内容），
长度不短于开启围栏 —— 这是 kramdown 的规则。
代码正文里出现 ``` 不会截断围栏，例如 `sb.append("```\\n");` 这种行
不构成闭合（它不是独占一行）。

所以本门禁只看两件事：
  1. 有没有围栏开了没关；
  2. 有没有围栏里出现「独占一行的 ```」—— 那会真的把代码截断。
"""
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
BLOG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG_ROOT, "_posts")

FENCE_LINE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")

problems = 0
for name in sorted(os.listdir(POSTS)):
    if not name.endswith(".md"):
        continue
    path = os.path.join(POSTS, name)
    lines = io.open(path, encoding="utf-8").read().replace("\r\n", "\n").split("\n")
    open_at = None
    marker_len = 0
    for i, line in enumerate(lines, 1):
        m = FENCE_LINE.match(line)
        if open_at is None:
            if m:
                open_at = i
                marker_len = len(m.group(2))
            continue
        if m and len(m.group(2)) >= marker_len and not m.group(3).strip():
            open_at = None
            continue
        # 围栏内出现独占一行的 ```（长度不短于开启围栏）⇒ 会被闭合
        if m and len(m.group(2)) >= marker_len and not m.group(1).strip() \
                and not m.group(3).strip():
            problems += 1
            print("%s:%d  围栏内出现会闭合围栏的 ``` （开启于第 %d 行）"
                  % (name, i, open_at))
            open_at = None
    if open_at is not None:
        problems += 1
        print("%s:%d  围栏开了没关（开启于第 %d 行）" % (name, open_at, open_at))

print("\nFENCE_PROBLEMS=%d" % problems)
sys.exit(1 if problems else 0)
