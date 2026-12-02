#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线上验收：抓 https://maijun-sec.github.io 的文章页，核对关键句。

判据用「特征串」和「字符数变化」，不用字节数阈值——
Invoke-WebRequest 的 .Length 是字符数，中文占 3 字节，字节数阈值会误判。
"""
import io
import re
import ssl
import sys
import time
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "https://maijun-sec.github.io"

PAGES = {
    "/2026/12/01/checkpoint-in-ai-agents/": [
        "一个水平线", "已知盲区", "什么时候别指望它", "不比 Claude Code 或 Cursor 更强",
    ],
    "/2026/12/01/tdd-for-ai-agents/": [
        "最关键的一道质量闸门", "什么时候这套方法不划算",
    ],
    "/2026/12/01/git-worktree-for-ai-agents/": [
        "什么时候不要用 worktree", "内部迭代编号",
    ],
    "/2026/11/30/git-ai-authorship/": [
        "两层结构", "三分钟自己看一眼", "偏高口径",
    ],
    "/2026/11/30/false-positive-triage/": [
        "最小可行版本", "占比取整到整数", "示意数据",
    ],
    "/2026/11/30/ir-feature-loss-audit/": [
        "一次探针评测长什么样", "哪些特性可以直接划掉",
    ],
    "/2026/11/30/join-rule-semantics/": [
        "典型漏检", "对称差",
    ],
    "/2026/12/02/hook-in-ai-agents/": [
        "够用且干净", "19 种字段写法", "fail-open", "没有超时",
    ],
}

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE


def fetch(path):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "blog-verify"})
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        return resp.read().decode("utf-8", errors="replace")


def main():
    ok = True
    for path, keys in PAGES.items():
        try:
            t = fetch(path)
        except Exception as exc:  # noqa: BLE001
            print("  %-44s 抓取失败: %s" % (path, exc))
            ok = False
            continue
        miss = [k for k in keys if k not in t]
        print("  %-44s 字符数=%-7d %s" % (path, len(t), "OK" if not miss else "缺 " + str(miss)))
        if miss:
            ok = False

    for path in ["/categories.html", "/tags.html", "/"]:
        try:
            t = fetch(path)
        except Exception as exc:  # noqa: BLE001
            print("  %-44s 抓取失败: %s" % (path, exc))
            ok = False
            continue
        print("  %-44s 字符数=%-7d" % (path, len(t)))
        if path == "/categories.html":
            counts = {}
            for chunk in t.split('<h2 class="taxonomy__heading"')[1:]:
                head = chunk.split("</h2>", 1)[0]
                head = head.split(">", 1)[1] if ">" in head else head
                name = re.sub(r"<[^>]+>", "", head).strip()
                counts[name] = len(re.findall(r'class="taxonomy__item"', chunk))
            print("      线上分类计数: %s" % counts)
            for c, want in [("程序分析", 3), ("AI Agent", 5), ("软件供应链安全", 0)]:
                if counts.get(c) != want:
                    print("      !! 分类 %s 期望 %d 实际 %s" % (c, want, counts.get(c)))
                    ok = False
        if path == "/tags.html":
            counts = {}
            for chunk in t.split('<h2 class="taxonomy__heading"')[1:]:
                head = chunk.split("</h2>", 1)[0]
                head = head.split(">", 1)[1] if ">" in head else head
                head = re.sub(r'<span class="taxonomy__count">.*?</span>', "", head)
                name = re.sub(r"<[^>]+>", "", head).strip()
                counts[name] = len(re.findall(r'class="taxonomy__item"', chunk))
            print("      线上标签计数: %s" % sorted(counts.items(), key=lambda kv: -kv[1]))
            for tg, want in [("检查点", 1), ("智能体工程", 5), ("工程方法", 3)]:
                if counts.get(tg) != want:
                    print("      !! 标签 %s 期望 %d 实际 %s" % (tg, want, counts.get(tg)))
                    ok = False
        if path == "/":
            links = set(re.findall(r'href="(/\d{4}/\d{2}/\d{2}/[^"/]+/)"', t))
            print("      首页文章链接=%d" % len(links))
            if len(links) != len(PAGES):
                print("      !! 首页文章链接数 %d != %d" % (len(links), len(PAGES)))
                ok = False

    print("ONLINE_OK=%s" % ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
