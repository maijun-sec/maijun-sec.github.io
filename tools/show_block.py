# -*- coding: utf-8 -*-
"""取出某篇文章里第 N 个 java 代码块的原文（按 kramdown 围栏规则）。"""
import io
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

post = sys.argv[1]
want = int(sys.argv[2])
lang = sys.argv[3] if len(sys.argv) > 3 else "java"

raw = io.open(post, encoding="utf-8").read().replace("\r\n", "\n")
lines = raw.split("\n")
i, n, idx = 0, len(lines), 0
FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
while i < n:
    m = FENCE.match(lines[i])
    if not m:
        i += 1
        continue
    marker, info = m.group(2), m.group(3).strip()
    close, j = None, i + 1
    while j < n:
        cm = FENCE.match(lines[j])
        if cm and len(cm.group(2)) >= len(marker) and not cm.group(3).strip():
            close = j
            break
        j += 1
    if close is None:
        break
    if info and info.split()[0].lower() == lang:
        idx += 1
        if idx == want:
            print("=== %s 第 %d 个 %s 块（围栏 L%d，内容 L%d..L%d）==="
                  % (post, want, lang, i + 1, i + 2, close))
            print("\n".join(lines[i + 1:close]))
            break
    i = close + 1
