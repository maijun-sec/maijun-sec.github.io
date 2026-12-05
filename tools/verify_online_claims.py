#!/usr/bin/env python3
"""线上文章页双断言验收：旧写法必须消失，新写法必须出现。

只抓文章页，不抓索引页 —— 文章数不变时索引页字符数不变，反映不出正文改动。

断言要窄到能区分「我这次改掉的写法」与「页面上本来就有、
且这次刻意保留的引述」。例如 interop 篇把「100+ agent」从
无保留的断言改成「论文全文没有给出任何 agent 数量级数字」，
字符串「100+ agent」仍会作为被纠正的引述出现，所以断言必须打在
旧句式「100+ 只出现在引言的」上，而不是打在「100+ agent」上。
"""
import sys
import urllib.request

BASE = "https://maijun-sec.github.io/2026/12/04/"

# (slug, 必须消失的旧写法, 必须出现的新写法)
CLAIMS = [
    # 评测篇：LongMemEval 表 3 的 Top-5/Top-10 均值复现不出
    ("agent-evaluation",
     ["6.74%", "4.11%", "12 格里 2 个变差"],
     ["4.911", "5.914"]),
    # 工具调用篇：把不据此断言同行评审的措辞统一 + 版本水印
    ("agent-tool-calling",
     ["NeurIPS 2024", "不据此断言同行评审"],
     ["Preprint. Under review."]),
    # 互操作篇：把 PDF 全文 0 命中的「100+ agent」当论文原话
    ("agent-interop-protocols",
     ["100+ 只出现在引言的", "中央式调度器会迅速成为吞吐与延迟的瓶颈"],
     ["论文全文没有给出任何 agent 数量级数字"]),
    # 权限篇：ARLAS 的 RL 算法写成 PPO，实为 GRPO
    ("agent-permission",
     ["用 PPO", "PPO 协同训练"],
     ["GRPO"]),
    # 技能篇：渐进披露的压缩率数字
    ("agent-skills",
     ["3.78", "约 3.5"],
     ["51.36"]),
    # 沙箱篇：维度数自相矛盾
    ("agent-sandbox-isolation",
     ["五维分类"],
     ["四维分类"]),
    # 记忆篇：Reflexion 评审状态统一
    ("agent-memory",
     ["不据此断言同行评审"],
     ["Preprint. Under review."]),
]

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
fail = 0
for slug, olds, news in CLAIMS:
    url = f"{BASE}{slug}/"
    try:
        with opener.open(url, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
            code = r.status
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] {slug}: fetch failed: {e}")
        fail += 1
        continue
    problems = []
    if code != 200:
        problems.append(f"HTTP {code}")
    for s in olds:
        if s in body:
            problems.append(f"old style still present: {s!r}")
    for s in news:
        if s not in body:
            problems.append(f"new style missing: {s!r}")
    if problems:
        fail += 1
        print(f"[FAIL] {slug}: " + "; ".join(problems))
    else:
        print(f"[ OK ] {slug}  ({len(body)} bytes)")

print(f"\nTOTAL_PROBLEMS={fail}")
sys.exit(1 if fail else 0)
