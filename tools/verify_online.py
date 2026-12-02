#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线上验收：线上每一页都要与**本地构建产物**逐字一致。

判据同 `wait_deploy.py`：换行归一化后比全文。
不写死「哪几篇、几个分类、多少条标签」——写死的清单会漏掉新文章，
也会在文章删除后继续查已经不存在的页面。页面清单从本地 `_site` 自动发现。

不参与逐字比对的：
  feed.xml  —— 含构建时间戳，每次构建都不一样，比了必然报红；
  sitemap.xml —— 同理（若实测稳定，可单独加回）。
"""
import io
import os
import re
import ssl
import sys
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "https://maijun-sec.github.io"
ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_site")

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE


def normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def fetch(path):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "blog-verify"})
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        return resp.read().decode("utf-8", errors="replace")


def discover():
    """从本地 _site 发现要核对的页面，返回 [(URL 路径, 本地文件)]。"""
    pages = []
    for y in sorted(os.listdir(ROOT)):
        yp = os.path.join(ROOT, y)
        if not os.path.isdir(yp) or not y.isdigit():
            continue
        for mo in sorted(os.listdir(yp)):
            mp = os.path.join(yp, mo)
            if not os.path.isdir(mp):
                continue
            for da in sorted(os.listdir(mp)):
                dp = os.path.join(mp, da)
                if not os.path.isdir(dp):
                    continue
                for slug in sorted(os.listdir(dp)):
                    p = os.path.join(dp, slug, "index.html")
                    if os.path.exists(p):
                        pages.append(("/%s/%s/%s/%s/" % (y, mo, da, slug), p))
    for name in sorted(os.listdir(ROOT)):
        p = os.path.join(ROOT, name)
        if not os.path.isfile(p) or not name.endswith(".html"):
            continue
        url = "/" if name == "index.html" else "/" + name
        pages.append((url, p))
    return pages


def taxonomy_counts(text):
    counts = {}
    for chunk in text.split('<h2 class="taxonomy__heading"')[1:]:
        head = chunk.split("</h2>", 1)[0]
        head = head.split(">", 1)[1] if ">" in head else head
        head = re.sub(r'<span class="taxonomy__count">.*?</span>', "", head)
        name = re.sub(r"<[^>]+>", "", head).strip()
        counts[name] = len(re.findall(r'class="taxonomy__item"', chunk))
    return counts


def main():
    if not os.path.isdir(ROOT):
        print("本地构建产物不存在：%s" % ROOT)
        print("请先跑 bundle exec jekyll build —— 这个脚本拿本地构建当真值。")
        return 1

    pages = discover()
    if not pages:
        print("本地 _site 里没发现任何页面")
        return 1

    ok = True
    online_text = {}
    print("--- 逐页核对（线上 vs 本地构建，换行归一化后比全文）---")
    for url, local in pages:
        expect = normalize(open(local, encoding="utf-8", errors="replace").read())
        try:
            got = normalize(fetch(url))
        except Exception as exc:  # noqa: BLE001
            print("  %-48s 抓取失败: %s" % (url, exc))
            ok = False
            continue
        online_text[url] = got
        same = got == expect
        if not same:
            ok = False
        print("  %-48s 本地=%-7d 线上=%-7d %s"
              % (url, len(expect), len(got), "OK" if same else "!! 不一致"))

    print()
    print("--- 分类计数 ---")
    for page in ("/categories.html",):
        if page not in online_text:
            continue
        counts = taxonomy_counts(online_text[page])
        for name, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            print("  %-12s 条目=%d" % (name, n))
        print("  合计=%d" % sum(counts.values()))

    print()
    print("--- 标签计数 ---")
    if "/tags.html" in online_text:
        counts = taxonomy_counts(online_text["/tags.html"])
        for name, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            print("  %-12s 条目=%d" % (name, n))
        print("  合计=%d" % sum(counts.values()))

    print()
    print("--- 首页条目 ---")
    if "/" in online_text:
        links = sorted(set(re.findall(r'href="(/\d{4}/\d{2}/\d{2}/[^"/]+/)"', online_text["/"])))
        print("  首页文章链接=%d" % len(links))
        for l in links:
            print("    " + l)

    print()
    print("ONLINE_OK=%s" % ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
