#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫断言串里的 markdown 标记：带反引号的「必须消失」是**隐形**的。

★ WHY ★
`check_claims_reachable.py` 的「当下性」那半边是拿**渲染后的正文**（去标签）
比对的，而渲染出来**没有反引号** ⇒ 一条带反引号的「必须消失」断言
**永远匹配不上**，等于一条空转断言：门禁全绿，其实没在咬。

「必须出现」带反引号反而会被报成 MISSING（它比的是同一个正文）⇒ 那半边会红。
所以**危险的方向只有「必须消失」那半边**。

★ 同类的还有**列表编号前缀**（"16. "）★
渲染成 `<ol><li>` 之后正文里**没有编号那串** ⇒ 「必须出现」永远 MISSING、
「必须消失」永远匹配不上 ⇒ 两半边都失效 ⇒ 一并在这里挡住。

用法：python tools/check_claim_markers.py
"""
import ast
import io
import os
import re
import sys

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLAIMS_PY = os.path.join(BLOG, "tools", "verify_online_claims.py")

BACKTICK = chr(96)
STAR = "*"
EMPH = "*_"

# ★ 列表编号前缀：渲染成 <ol><li> 之后，"16. " 这串**不在正文里** ⇒
#   「必须出现」永远 MISSING，「必须消失」永远匹配不上（空转）。
#   ⇒ 与反引号 / 星号同类：**写法让它在正文里不存在**。
LIST_MARKER = re.compile(r"^\d+[.、]\s")


def load_claims():
    src = io.open(CLAIMS_PY, "r", encoding="utf-8").read()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CLAIMS":
            return ast.literal_eval(node.value)
    return None


def markers(s):
    out = []
    if BACKTICK in s:
        out.append("反引号")
    # 成对的强调标记（**xx** / *xx*）——渲染后也会消失
    if STAR in s:
        out.append("星号")
    # 列表编号前缀（"16. "）——渲染成 <li> 之后正文里没有这串
    if LIST_MARKER.match(s):
        out.append("列表编号前缀")
    return out


def main():
    claims = load_claims()
    if claims is None:
        print("没找到 CLAIMS")
        return 1
    problems = 0
    total = 0
    for url, disappear, appear in claims:
        for s in disappear:
            total += 1
            mk = markers(s)
            if mk:
                print("  [INERT] %s —— 「必须消失」带 %s，渲染后没有 ⇒ 永远匹配不上"
                      % (url, "/".join(mk)))
                print("      %s" % s)
                problems += 1
        for s in appear:
            total += 1
            mk = markers(s)
            if mk:
                print("  [MARKED-appear] %s —— 「必须出现」带 %s（这半边会报 MISSING，"
                      "不是隐形，但也要改）" % (url, "/".join(mk)))
                print("      %s" % s)
                problems += 1
    print("断言总数 %d  带 markdown 标记的 %d" % (total, problems))
    print("CLAIM_MARKER_PROBLEMS=%d" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
