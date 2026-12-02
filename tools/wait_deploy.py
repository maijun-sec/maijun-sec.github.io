#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轮询线上，等 GitHub Pages 重建生效。

判据：线上页面与**本地构建产物**逐字一致（换行归一化后比全文）。

为什么不用「特征串」：特征串是写死的，上一轮提交上线后它就一直在线上；
再拿它当判据，下一轮即使线上还是旧版本也会立刻报 OK。本仓库踩过一次——
分类改名那轮线上字符数比本地少 2 个字（正好是「软件」两个字），
读数明摆着不一致，脚本却因为旧特征串还在而先返回了 True。

为什么不用字节数或哈希：本地构建产物里混着主题模板带进来的 CRLF，
而 GitHub Pages 在 Linux 上重建出来的是 LF —— 字节数必然对不上
（本仓库实测每页差 983 字节），拿哈希比会永远不等。
把 \\r\\n 归一化成 \\n 之后，全文逐字相同（11 页实测全对）。

用法：
    python tools/wait_deploy.py                                # 探测首页 /
    python tools/wait_deploy.py 2026/12/02/hook-in-ai-agents/   # 探测指定页面
"""
import io
import os
import ssl
import sys
import time
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)

BASE = "https://maijun-sec.github.io"
ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_site")
MAX_POLL = 30
INTERVAL = 12


def normalize(text):
    """把 CRLF / CR 统一成 LF —— 本地构建产物与线上唯一的系统性差异。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def local_file_for(path):
    """URL 路径 → 本地 _site 里的文件。"""
    p = path.strip("/")
    if p in ("", "index.html"):
        return os.path.join(ROOT, "index.html")
    if p.endswith("/"):
        return os.path.join(ROOT, p, "index.html")
    if p.endswith(".html"):
        return os.path.join(ROOT, p)
    return os.path.join(ROOT, p, "index.html")


def first_diff(a, b):
    """返回首个不同位置的上下文，便于定位差异。"""
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    lo = max(0, i - 40)
    return i, a[lo:i + 60].replace("\n", "\\n"), b[lo:i + 60].replace("\n", "\\n")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "/"
    if not path.startswith("/"):
        path = "/" + path

    local = local_file_for(path)
    if not os.path.exists(local):
        print("本地构建产物不存在：%s" % local)
        print("请先跑 bundle exec jekyll build —— 这个脚本拿本地构建当真值。")
        return 1

    expect = normalize(open(local, encoding="utf-8", errors="replace").read())
    url = BASE + path
    print("探测 %s" % url)
    print("本地 %s 字符数=%d" % (os.path.relpath(local, ROOT), len(expect)))

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    for i in range(1, MAX_POLL + 1):
        try:
            raw = urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": "blog-wait"}),
                timeout=30, context=ctx,
            ).read().decode("utf-8", errors="replace")
            got = normalize(raw)
            if got == expect:
                print("poll %2d : 字符数=%-7d OK（与本地构建逐字一致）" % (i, len(got)))
                print("DEPLOY_OK=True")
                return 0
            pos, a, b = first_diff(expect, got)
            print("poll %2d : 字符数=%-7d 旧版（本地 %d，首个差异在第 %d 字）"
                  % (i, len(got), len(expect), pos))
            print("            本地: …%s…" % a)
            print("            线上: …%s…" % b)
        except Exception as exc:  # noqa: BLE001
            print("poll %2d : 抓取失败 %s" % (i, exc))
        time.sleep(INTERVAL)

    print("DEPLOY_OK=False —— %d 次轮询后线上仍未与本地构建一致" % MAX_POLL)
    return 1


if __name__ == "__main__":
    sys.exit(main())
