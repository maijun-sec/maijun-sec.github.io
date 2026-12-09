#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""断言可达性门禁：verify_online_claims.py 里的每条断言是不是**活的**。

verify_online_claims.py 是「旧句式必须消失、新句式必须出现」的双向断言，
跑在**线上页面**上。它有一个盲区：**「必须消失」那半边如果写错了，永远不会触发**，
而门禁显示全绿 —— 那不是覆盖，是假信心。

本门禁在**本地构建产物 + 页面历史**上把这件事查出来：

  1. 可达性（对每条「必须消失」）：
     这条串必须在**该页面某个历史版本的渲染形态**里真实出现过。
     从没出现过 ⇒ 它当初就不是那篇文章的写法 ⇒ 断言永远不会触发 ⇒ 空转。
     判定按**渲染形态**：去 markdown 强调/反引号，并把散文里的直引号
     按 kramdown 的规则转成智能引号（“ ”）。只看源码会偏松 ——
     源码里有、渲染后没有的串，线上永远匹配不上。

  2. 当下性（对每条「必须出现」与「必须消失」）：
     「必须出现」必须在**本地构建产物**的那一页里存在；
     「必须消失」必须在同一页里不存在。
     这让门禁在推送前就能跑，不必等线上部署。

反向验过：故意把一条断言改成历史上没出现过的写法，本门禁会报 VACUOUS；
故意把一条「必须出现」从文章里删掉，本门禁会报 MISSING。
"""
import ast
import io
import os
import re
import subprocess
import sys

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(BLOG, "_site")
CLAIMS_PY = os.path.join(BLOG, "tools", "verify_online_claims.py")
POSTS = os.path.join(BLOG, "_posts")

TAGS = re.compile(r"<[^>]+>")
# ★ front matter 的 date —— 页面 URL 的日期取自它，不是文件名 ★
FM_DATE = re.compile(r"(?m)^date:\s*(\d{4})-(\d{2})-(\d{2})")
ENTITIES = [("&quot;", '"'), ("&#39;", "'"), ("&lt;", "<"),
            ("&gt;", ">"), ("&amp;", "&"), ("&nbsp;", " ")]


def plain(html):
    txt = TAGS.sub("", html)
    for a, b in ENTITIES:
        txt = txt.replace(a, b)
    return txt


def strip_md(t):
    for ch in ("`", "**", "*"):
        t = t.replace(ch, "")
    return t


def smart_quotes(t):
    """散文里的直引号按开合交替转成 kramdown 的智能引号（近似）。"""
    out = []
    open_q = True
    for ch in t:
        if ch == '"':
            out.append("“" if open_q else "”")
            open_q = not open_q
        else:
            out.append(ch)
    return "".join(out)


def forms(t):
    a = strip_md(t)
    return {a, smart_quotes(a)}


def load_claims():
    src = io.open(CLAIMS_PY, "r", encoding="utf-8").read()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CLAIMS":
            return ast.literal_eval(node.value)
    return None


def page_files():
    """页面 URL → 仓内 markdown 相对路径。

    ★ URL 的日期取自 **front matter 的 date**，不是文件名 ★
    站点的 permalink 是 `/:year/:month/:day/:title/` ⇒ Jekyll 用 front matter
    的 date 生成路径；文件名里的日期只是命名习惯，与 URL 无关。
    （2026-12-09 实测：发布日期重排后文件名仍带旧日期，这里若按文件名算，
      门禁会把「页面找不到」当成「断言空了」报出来 —— 那是量具的错，不是文章的问题。）
    """
    out = {}
    for n in os.listdir(POSTS):
        if not n.endswith(".md"):
            continue
        slug = n[:-3]
        if slug.startswith("20"):
            raw = io.open(os.path.join(POSTS, n), encoding="utf-8").read()
            m = FM_DATE.search(raw)
            if m:
                out["/%s/%s/%s/%s/" % (m.group(1), m.group(2), m.group(3), slug[11:])] = \
                    "_posts/" + n
            else:
                out["/%s/" % slug] = "_posts/" + n
        else:
            out["/%s/" % slug] = "_posts/" + n
    return out


def history(path):
    out = []
    shas = subprocess.run(["git", "-C", BLOG, "log", "--format=%H", "--", path],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stdout.split()
    for sha in shas:
        r = subprocess.run(["git", "-C", BLOG, "show", "%s:%s" % (sha, path)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace").stdout
        if r:
            out.append(r)
    return out


def main():
    claims = load_claims()
    if claims is None:
        print("没找到 CLAIMS")
        return 1

    files = page_files()
    hist_cache = {}
    problems = 0

    print("断言可达性门禁")
    print("本地构建产物：%s" % (SITE if os.path.isdir(SITE) else "（缺失，只查可达性）"))

    for url, disappear, appear in claims:
        path = files.get(url)
        if path is None:
            print("  [DIFF] 找不到对应文章: %s" % url)
            problems += 1
            continue

        # ---- 1. 可达性：旧句式当年是否存在过 ----
        if path not in hist_cache:
            vf = []
            for raw in history(path):
                vf.extend(forms(raw))
            hist_cache[path] = vf
        versions = hist_cache[path]
        for s in disappear:
            if not any(sf in v for sf in forms(s) for v in versions):
                print("  [VACUOUS] %s —— 这条「必须消失」在页面历史上从未出现过，"
                      "永远不会触发" % url)
                print("      %s" % s)
                problems += 1

        # ---- 2. 当下性：对着本地构建产物 ----
        built = os.path.join(SITE, url.strip("/").replace("/", os.sep), "index.html")
        if not os.path.exists(built):
            continue
        body = plain(io.open(built, "r", encoding="utf-8", errors="replace").read())
        for s in appear:
            if s not in body:
                print("  [MISSING] %s —— 「必须出现」在本地产物里找不到: %s" % (url, s))
                problems += 1
        for s in disappear:
            if s in body:
                print("  [PRESENT] %s —— 「必须消失」在本地产物里还在: %s" % (url, s))
                problems += 1

    print("CLAIMS_REACHABILITY_PROBLEMS=%d" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
