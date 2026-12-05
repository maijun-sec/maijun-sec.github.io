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
    # 记忆篇：遗忘机制的分母与软删落点修好了，四条断言翻成「已修」。
    # 「软删作用的那批数据不是召回路径上的那批」这句正文刻意引述为**旧说法**
    # （现在还出现着，但角色从「现状」变成「被改掉的那句」），所以不能拿它当
    # 「必须出现」——「必须消失」也不能，因为正文要引述它。
    ("/2026/12/04/agent-memory/",
     ["遗忘机制只有公式没有执行路径", "软删没实现", "软删（`.trash/`）没有实现",
      "持续 7 天\"没有实现", "存储一直在记",
      "遗忘机制欠三件事"],
     ["①（已修）默认参数下，软删和硬删都不会触发", "②（已修）软删",
      "③（已修）", "遗忘机制还欠两件事",
      "作用对象也接上了"]),
    # 记忆篇：遗忘链第三段接上了 —— 被打分的那批现在自己进 prompt。
    # 断言打在「两路记忆」这个新口径上，以及「策略挑出来」这个动作上。
    # 注意「它作用的那批数据本来就不会被召回」这句正文刻意引述为旧说法，
    # 所以不能拿它做「必须消失」的断言。
    ("/2026/12/04/agent-memory/",
     ["两套存储仍未打通", "两套存储没打通", "两套存储到现在还没打通",
      "至今是两个不相交的文件集合",
      "引擎注入 prompt 的那条路仍然不计数",
      "频率信号只覆盖「按条读」"],
     ["提示词里现在有两路记忆",
      "由策略自己挑出来",
      "召回器扫到的那一路 .md 文件不受策略管",
      "遗忘策略打分的那批，现在自己进 prompt",
      # 注入这条路的两条副作用：touch 刷新 updatedAt 影响 recency；
      # 注入区块用一级标题，避免被 SideNote 的「## 」计数误当成召回文件。
      "模型看见一条，它就变新鲜",
      "被访问」与「被修订」共用同一个时间戳",
      "注入区块的标题层级是刻意选的",
      "它会被当成一个召回出来的文件，多报一个数",
      # 这一轮是绕过文件名冲突，不是消除它
      "是绕过这个冲突，不是消除它",
      "两路各自工作，互不相干"]),
    # 记忆篇：频率信号的写入点接上了 —— 「恒为 0」翻掉。
    # 注意「方向反了」那句话正文刻意引述了（作为被纠正的对象），
    # 所以断言只打在「恒为 0」这类不再出现的旧句式上。
    ("/2026/12/04/agent-memory/",
     ["频率信号恒为 0", "accessCount() 现在在生产里恒为 0"],
     ["全量读刻意不记",
      "旧信号没有反，它只是无意义", "一个恒定的信号比没有信号更糟",
      "分界线是 MEMORY.md 这个文件名",
      "aethercode/docs/R3-CAPABILITY-EXPANSION.md",
      "引擎把条目注入 prompt 时也记一次"]),
    # 记忆篇：缺口的口径从「两套存储」改成「两路记忆」。
    # 「同一个目录里两个不相交的文件集合」这句已经被改写顶掉了——现在正文
    # 说的是「提示词里两路记忆」，而根因（MEMORY.md 这个文件名被两种格式
    # 约定同时占用）没变，所以这一块留着的另两句仍然有效。
    ("/2026/12/04/agent-memory/",
     ["两套存储仍未打通", "两套存储没打通", "两套存储到现在还没打通"],
     ["同一目录里两路记忆",
      "一个文件名被两种格式约定同时占用",
      "sits below the topic-file convention"]),
    # 记忆篇：五处「注释说得比实现强」的数量对齐（修了三处、只剩两处）
    ("/2026/12/04/agent-memory/",
     ["这五处后来修了四处", "剩下四处还在原地", "现在只剩四处",
      "后来修了四处，只剩两处"],
     ["这五处后来修了三处", "现在只剩两处"]),
    # 互操作篇：MCP 差分重载那条方向写反了 —— 实际是过度敏感，不是过敏
    ("/2026/12/04/agent-interop-protocols/",
     ["MCP 的差分重载对配置变更不敏感",
      "改了 env 但工具描述没变时，会被判成「没变」"],
     ["MCP 的差分重载实际上没有差分",
      "每次 reload 都会把所有 MCP 服务器关掉重起"]),
    # 权限篇：桌面端那个只记本地的「始终允许」是死动作，UI 已不调用
    # （旧句式「两个动作都在 UI 侧存在」被正文刻意引述为「我们写错的那句」，
    #   所以断言打在它前面那句引导语上，不打在词组本身）
    ("/2026/12/04/agent-permission/",
     ["两个动作都在 UI 侧存在，容易点错。两个动作"],
     ["这是一个留在 store 里、UI 已经不调用的死动作"]),
    # 可观测性篇：估算分支的美元口径分叉
    ("/2026/12/04/agent-observability-cost/",
     ["setPrice(\"default\"", "但这个兜底档是失效的"],
     ["setPrice(DEFAULT_MODEL", "DEFAULT_MODEL", "addCostUsd",
      "recordSubagentUsage", "美元口径已经分叉"]),
    # 可观测性篇：换模型之后单发子 agent 曾用旧 client 执行、用新 modelId 计价。
    # 这条已修（setChatClient 现在也推给工具执行器），但工具执行器里那个 client
    # 字段不是 volatile —— 跨线程不保证立刻可见。断言打在结论句上，
    # 不打在「client」「modelId」这些词组上。
    ("/2026/12/04/agent-observability-cost/",
     [],
     ["旧模型烧的钱，按新模型的单价记",
      "执行读的是构造器留下的快照，计价读的是引擎的当前字段",
      "换模型只换了一半",
      "这四步描述的是我们改之前的状态",
      "AetherCodeEngineChatClientSwapR419dTest",
      "跨进程的时序不构成 Java 内存模型意义上的 happens-before 边",
      "同一个类里同一种约束，一个字段遵守了，另一个没有",
      "现在也推给工具执行器"]),
    # 可观测性篇：构造期接线顺序踩空指针 —— 不是「没有数据流过来」，
    # 是「整条路根本跑不起来」；以及验收过滤器把同模块其它测试排除在外。
    ("/2026/12/04/agent-observability-cost/",
     [],
     ["整条路根本跑不起来",
      "它只咬一条路径",
      "它躲过了自己的验收",
      "另外五个同模块的测试类一直红着没人看"]),
    # 压缩篇：摘要模板加了具名子槽，但退化仍无测量
    ("/2026/12/04/memory-compression/",
     ["摘要的退化没有守卫。"],
     ["摘要的退化仍然没有守卫", "守卫加在了摘要的内容上，但没加在压缩的决策上"]),
    # v5 系列 · 单一数据面：缓存表名与「UNLOGGED」是跨页拼接的；
    # 搜索实现未被文档说明这一条，断言打在方法与数字上。
    ("/2026/12/05/dependency-track-v5-single-data-plane/",
     [],
     ["a single data plane on PostgreSQL", "pg_trgm", "CACHE_ENTRY",
      "search_index.json", "829,784", "模糊匹配",
      "forward-only compensating migrations"]),
    # v5 系列 · 持久化执行引擎：正式名与 dex 缩写、无 fencing token、
    # 并发键不保证公平、ADR-002 的量级目标。
    # 断言写在「渲染后的正文」上，所以 markdown 源码里的 `*D*` 要按
    # `<em>D</em>` 渲染、再被 plain() 去标签后的形态写成 `option D.` ——
    # 照抄 markdown 原文永远匹配不上（markdown 强调符会被 HTML 吃掉）。
    ("/2026/12/05/dependency-track-v5-durable-execution/",
     [],
     ["durable execution engine", "dex_workflow_history", "dex_workflow_inbox",
      "fencing token", "at least once", "FOR NO KEY UPDATE SKIP LOCKED",
      "100k tasks", "no gossip", "We will follow option D."]),
    # v5 系列 · 事务性发件箱：ADR-011 的正文与 follow-up 不一致这一条，
    # 断言打在「必须连 follow-up 一起读」和 at-least-once 的成因上。
    ("/2026/12/05/dependency-track-v5-transactional-outbox/",
     [],
     ["transactional outbox", "NOTIFICATION_OUTBOX", "UUIDv7",
      "advisory lock", "at-least-once", "64KiB", "fail-open",
      "Follow-up (2026-01-28)", "dual write problem",
      "Kafka and the notification-publisher service remain unchanged for now"]),
    # v5 系列 · CEL 策略引擎：「取代的是求值引擎不是条件编写模型」这一条，
    # 断言打在兼容层的存在、compare_age 的文档缺口、ADR-016 的方向矛盾上。
    ("/2026/12/05/dependency-track-v5-cel-policy-engine/",
     [],
     ["SCRIPT_BUILDERS", "PolicyCondition", "compat",
      "vulns.exists(vuln, vuln.severity",
      "DO NOT REPEAT THIS PATTERN",
      "compare_age", "lower values indicating higher precedence"]),
    # v5 系列 · Finding/Violation 与时序指标：归一发生在审计模型层而非
    # 数据模型层；「代价不对称」；1 亿条 finding 上的实测数字与官方自评。
    ("/2026/12/05/dependency-track-v5-finding-violation-and-metrics/",
     [],
     ["FINDINGATTRIBUTION", "DELETED_AT", "ANALYZERIDENTITY",
      "LAST_OCCURRENCE", "DROP PARTITION", "100 million finding",
      "90 seconds", "hand-waves", "2.3 GB", "ACCESS EXCLUSIVE",
      "Violations are open to audit",
      "A predictable, recoverable cost is safer to carry than a self-feeding one"]),
    # 工具调用篇：工具计数随 AetherCode HEAD 同步（history_search 加入后
    # StandardTools.all() 23 → 24，CLI / 守护进程路径上的静态工具 35 → 36）。
    # 注意别把「23 个标准工具」整词拿来做「必须消失」断言——正文里
    # 「调用 Tools.objectSchema / Tools.stringProp 的标准工具」仍是 23 个
    # （24 个里只有 subagent_list 不走 helper），两个 23 含义不同。
    ("/2026/12/04/agent-tool-calling/",
     ["assertEquals(23, StandardTools.all().size()",
      "静态工具有 35 个",
      "（23 个标准工具 + 8 个论文兼容工具 + 4 个工作记忆工具）"],
     ["assertEquals(24, StandardTools.all().size()",
      "静态工具有 36 个",
      "（24 个标准工具 + 8 个论文兼容工具 + 4 个工作记忆工具）",
      "只有 subagent_list 例外"]),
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
