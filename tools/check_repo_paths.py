#!/usr/bin/env python3
"""核博客文章里引用的 AetherCode 仓内路径是否真实存在。

规则：
  - TS 包在仓库根（aethercode-tui / aethercode-desktop / ...），
    Java 模块在 aethercode/ 下（aethercode-evals / aethercode-workflows / ...）。
  - 一个路径 token 若「原样」不解析、但「加 aethercode/ 前缀」能解析，
    说明文章漏了前缀 —— 这是要报出来的口径不一致。
  - 两种都不解析的，单独列出来人工判：可能是文章在故意讲一个错的路径。
"""
import os
import re
import sys

REPO = r"D:\work\workspace\idea\engine\AetherCode"
POSTS = r"D:\work\workspace\idea\engine\maijun-sec.github.io\_posts"

# 任何以 aethercode 开头的路径 token（带模块名或目录前缀）
TOKEN = re.compile(
    r"`((?:aethercode/)?aethercode(?:-[a-z0-9]+)+"
    r"(?:/[A-Za-z0-9_.*\-]+)+)`"
)


def resolves(rel: str) -> bool:
    p = os.path.join(REPO, rel.replace("/", os.sep))
    if os.path.exists(p):
        return True
    # 通配符段：只校验到第一段通配之前
    if "*" in rel:
        head = rel.split("*")[0].rstrip("/")
        return os.path.isdir(os.path.join(REPO, head.replace("/", os.sep)))
    return False


rows = []
for name in sorted(os.listdir(POSTS)):
    if not name.endswith(".md"):
        continue
    with open(os.path.join(POSTS, name), encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            for m in TOKEN.finditer(line):
                tok = m.group(1)
                if "*" in tok:
                    continue
                exact = resolves(tok)
                prefixed = resolves("aethercode/" + tok)
                if exact:
                    status = "OK"
                elif prefixed:
                    status = "MISSING_PREFIX"
                else:
                    status = "UNRESOLVED"
                rows.append((name, lineno, tok, status))

by_status = {}
for r in rows:
    by_status.setdefault(r[3], []).append(r)

for st in ("MISSING_PREFIX", "UNRESOLVED", "OK"):
    items = by_status.get(st, [])
    print(f"\n===== {st}  ({len(items)}) =====")
    for name, lineno, tok, _ in items:
        print(f"{name}:{lineno}  {tok}")

print(f"\n总 token {len(rows)}  OK={len(by_status.get('OK', []))}  "
      f"MISSING_PREFIX={len(by_status.get('MISSING_PREFIX', []))}  "
      f"UNRESOLVED={len(by_status.get('UNRESOLVED', []))}")
sys.exit(0)
