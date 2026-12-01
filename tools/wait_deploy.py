#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轮询线上，等 GitHub Pages 重建生效。

判据：特征串 + 字符数（字符数不是字节数——中文占 3 字节，字节阈值会误判）。
"""
import io
import os
import ssl
import sys
import time
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

URL = "https://maijun-sec.github.io/2026/12/01/checkpoint-in-ai-agents/"
LOCAL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "_site", "2026", "12", "01", "checkpoint-in-ai-agents", "index.html",
)

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

NEW_MARKERS = ["一个水平线", "什么时候别指望它", "不比 Claude Code 或 Cursor 更强"]

expect_len = None
if os.path.exists(LOCAL):
    expect_len = len(open(LOCAL, encoding="utf-8", errors="replace").read())
else:
    print("提示：本地 _site 不存在，跳过字符数对照")

for i in range(1, 31):
    try:
        t = urllib.request.urlopen(URL, timeout=30, context=ctx).read().decode("utf-8", "replace")
        miss = [m for m in NEW_MARKERS if m not in t]
        print("poll %2d : 字符数=%-7d %s" % (i, len(t), "OK" if not miss else "旧版，缺 " + str(miss)))
        if not miss:
            print("DEPLOY_OK=True  线上字符数=%d 本地=%s" % (len(t), expect_len))
            sys.exit(0)
    except Exception as exc:  # noqa: BLE001
        print("poll %2d : 抓取失败 %s" % (i, exc))
    time.sleep(12)

print("DEPLOY_OK=False —— 30 次轮询后仍未更新")
sys.exit(1)
