#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线上文章页双断言验收：旧写法必须消失，新写法必须出现。

只抓文章页，不抓索引页 —— 文章数不变时索引页字符数不变，反映不出正文改动。

断言要窄到能区分「我这次改掉的写法」与「页面上本来就有、
且这次刻意保留的引述」。例如 interop 篇把「100+ agent」从
无保留的断言改成「论文全文没有给出任何 agent 数量级数字」，
字符串「100+ agent」仍会作为被纠正的引述出现，所以断言必须打在
旧句式「100+ 只出现在引言的」上，而不是打在「100+ agent」上。

**断言打在去标签正文上，不打在原始 HTML 上。** Jekyll 用 Rouge 给代码块
做语法高亮，一行 Java 会被切成几十个 `<span>`，裸字符串
`ppp.withRules(updated)` 在 HTML 里根本不连续 —— 直接匹配原始 HTML
会把「已改好」误判成「没改」。去掉标签后再匹配，散文与行内代码都连续。
"""
import io
import os
import re
import sys
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
BASE = "https://maijun-sec.github.io"

TAGS = re.compile(r"<[^>]+>")
ENTITIES = [("&quot;", '"'), ("&#39;", "'"), ("&lt;", "<"),
            ("&gt;", ">"), ("&amp;", "&"), ("&nbsp;", " ")]


def plain(html):
    """去掉标签与实体，得到可连续匹配的正文。"""
    txt = TAGS.sub("", html)
    for a, b in ENTITIES:
        txt = txt.replace(a, b)
    return txt

# (页面路径, 必须消失的旧写法, 必须出现的新写法)
CLAIMS = [
    # 评测篇：LongMemEval 表 3 的 Top-5/Top-10 均值复现不出
    ("/2026/12/04/agent-evaluation/",
     ["6.74%", "4.11%", "12 格里 2 个变差"],
     ["4.911", "5.914", "aethercode/aethercode-evals/pom.xml"]),
    # 工具调用篇：把不据此断言同行评审的措辞统一 + 版本水印
    ("/2026/12/04/agent-tool-calling/",
     ["NeurIPS 2024", "不据此断言同行评审"],
     ["Preprint. Under review."]),
    # 互操作篇：把 PDF 全文 0 命中的「100+ agent」当论文原话
    ("/2026/12/04/agent-interop-protocols/",
     ["100+ 只出现在引言的", "中央式调度器会迅速成为吞吐与延迟的瓶颈"],
     ["论文全文没有给出任何 agent 数量级数字"]),
    # 权限篇：ARLAS 的 RL 算法写成 PPO，实为 GRPO
    ("/2026/12/04/agent-permission/",
     ["用 PPO", "PPO 协同训练"],
     ["GRPO"]),
    # 技能篇：渐进披露的压缩率数字
    ("/2026/12/04/agent-skills/",
     ["3.78", "约 3.5"],
     ["51.36", "aethercode/aethercode-examples/pom.xml"]),
    # 沙箱篇：维度数自相矛盾
    ("/2026/12/04/agent-sandbox-isolation/",
     ["五维分类"],
     ["四维分类"]),
    # 记忆篇：Reflexion 评审状态统一
    ("/2026/12/04/agent-memory/",
     ["不据此断言同行评审"],
     ["Preprint. Under review."]),
    # 任务拆分篇：工作流 YAML 与 pom 的仓内路径前缀
    ("/2026/12/04/task-decomposition/",
     ["`aethercode-workflows/pom.xml`"],
     ["aethercode/aethercode-workflows/pom.xml"]),
    # git-worktree 篇：源码引文与 HEAD 对齐（源码后来补了内部迭代编号）
    ("/2026/12/01/git-worktree-for-ai-agents/",
     ["out of scope for now."],
     ["out of scope for R361."]),
    # join-rule 篇：两处教学骨架补上伪代码标记
    ("/2026/11/30/join-rule-semantics/",
     [],
     ["伪代码 —— 有问题的 kill", "伪代码 —— 块内传播"]),
    # 可观测性篇：兜底档改成 DEFAULT_MODEL 常量；美元计数器接上了
    ("/2026/12/04/agent-observability-cost/",
     ['setPrice("default"', "但这个兜底档是失效的"],
     ["setPrice(DEFAULT_MODEL", "DEFAULT_MODEL", "addCostUsd",
      "recordSubagentUsage"]),
    # 权限篇：客户端装规则丢矩阵这条从「还没到位的」移出，单开 4.10
    ("/2026/12/04/agent-permission/",
     ["客户端装规则这条路会丢矩阵", "4.10 还没到位的"],
     ["4.10 刚修好的一条", "withRules", "installPolicyListeners"]),
    # 任务拆分篇：递归深度闸门接上了，六条断言翻成「已修」
    ("/2026/12/04/task-decomposition/",
     ["子智能体的递归深度上限写了，但没接上", "生产路径上深度恒为 0",
      "subagent_depth 没有写入方", "想拦但没拦上"],
     ["这道闸现在接上了", "SUBAGENT_DEPTH_EXTRAS_KEY", "再派一层就被挡住"]),
    # 记忆篇：遗忘机制的分母与软删落点修好了，四条断言翻成「已修」
    ("/2026/12/04/agent-memory/",
     ["遗忘机制只有公式没有执行路径", "软删没实现", "软删（`.trash/`）没有实现",
      "持续 7 天\"没有实现", "存储一直在记"],
     ["①（已修）默认参数下，软删和硬删都不会触发", "②（已修）软删",
      "③（已修）", "遗忘机制欠三件事", "频率信号恒为 0",
      "accessCount() 现在在生产里恒为 0",
      "软删作用的那批数据不是召回路径上的那批"]),
]

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
fail = 0
for path, olds, news in CLAIMS:
    url = BASE + path
    try:
        with opener.open(url, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
            code = r.status
    except Exception as e:  # noqa: BLE001
        print("[FAIL] %s: fetch failed: %s" % (path, e))
        fail += 1
        continue
    text = plain(body)
    problems = []
    if code != 200:
        problems.append("HTTP %d" % code)
    for s in olds:
        if s in text:
            problems.append("old style still present: %r" % s)
    for s in news:
        if s not in text:
            problems.append("new style missing: %r" % s)
    if problems:
        fail += 1
        print("[FAIL] %s: %s" % (path, "; ".join(problems)))
    else:
        print("[ OK ] %-46s (%d bytes)" % (path, len(body)))

print("\nTOTAL_PROBLEMS=%d" % fail)
sys.exit(1 if fail else 0)
