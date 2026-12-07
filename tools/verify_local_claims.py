#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地版线上断言核验：把 verify_online_claims.py 的 CLAIMS 拿来对 _site 里的页面核。

用途：改文章之前先在本地跑一遍，挡住「改措辞把断言踩掉了」——
不用等到推送上线、Pages 重建之后才发现。

★ 为什么用 AST 读 CLAIMS 而不是 import 那个模块 ★
   verify_online_claims.py 在模块层就会去抓线上页面（它是线上验收脚本），
   import 它等于顺手发起一轮网络抓取 —— 本地核验就会卡在网络上。
   ⇒ 这里用 AST 把 `CLAIMS = [...]` 这个字面量抠出来，不执行那个模块。

用法:
    python tools/verify_local_claims.py            # 需要先重建 _site
    python tools/verify_local_claims.py --site <dir>
"""
import ast
import io
import os
import re
import sys

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAGS = re.compile(r"<[^>]+>")
ENTITIES = [("&quot;", '"'), ("&#39;", "'"), ("&lt;", "<"),
            ("&gt;", ">"), ("&amp;", "&"), ("&nbsp;", " ")]


def plain(html):
    txt = TAGS.sub("", html)
    for a, b in ENTITIES:
        txt = txt.replace(a, b)
    return txt


def load_claims():
    src = io.open(os.path.join(BLOG, "tools", "verify_online_claims.py"),
                  encoding="utf-8").read()
    i = src.index("CLAIMS = [")
    tree = ast.parse(src[i:].split("\ndef ")[0])
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CLAIMS":
            return ast.literal_eval(node.value)
    raise SystemExit("CLAIMS not found")


def main():
    site = os.path.join(BLOG, "_site")
    if "--site" in sys.argv:
        site = sys.argv[sys.argv.index("--site") + 1]
    problems = 0
    claims = load_claims()
    for page, must_disappear, must_appear in claims:
        path = os.path.join(site, page.strip("/").replace("/", os.sep), "index.html")
        if not os.path.exists(path):
            print("MISSING PAGE %s (%s)" % (page, path))
            problems += 1
            continue
        html = io.open(path, encoding="utf-8", errors="replace").read()
        text = plain(html)
        for s in must_disappear:
            if s in text:
                print("STILL-PRESENT  %s  %r" % (page, s[:70]))
                problems += 1
        for s in must_appear:
            if s not in text:
                print("MISSING        %s  %r" % (page, s[:70]))
                problems += 1
    print("LOCAL_CLAIM_PROBLEMS=%d  (pages=%d)" % (problems, len(claims)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
