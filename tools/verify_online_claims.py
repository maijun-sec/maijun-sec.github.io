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
     ["6.74%", "4.11%", "12 个准确率格子里 2 个变差"],
     ["4.911", "5.914", "aethercode/aethercode-evals/pom.xml"]),
    # 工具调用篇：把不据此断言同行评审的措辞统一 + 版本水印
    ("/2026/12/04/agent-tool-calling/",
     ["NeurIPS 2024", "不据此断言同行评审"],
     ["Preprint. Under review."]),
    # 互操作篇：把 PDF 全文 0 命中的「100+ agent」当论文原话
    ("/2026/12/04/agent-interop-protocols/",
     ["100+ 只出现在引言的", "集中式调度器会迅速成为吞吐与延迟的瓶颈"],
     ["论文全文没有给出任何 agent 数量级数字"]),
    # 权限篇：ARLAS 的 RL 算法写成 PPO，实为 GRPO
    ("/2026/12/04/agent-permission/",
     ["用 PPO", "PPO 协同训练"],
     ["GRPO"]),
    # 技能篇：渐进披露的压缩率数字
    ("/2026/12/04/agent-skills/",
     ["3.78", "2.1×1.8 = 3.78"],
     ["51.36", "aethercode/aethercode-examples/pom.xml"]),
    # 沙箱篇：维度数自相矛盾
    ("/2026/12/04/agent-sandbox-isolation/",
     ["五维分类"],
     ["四维分类"]),
    # 记忆篇：Reflexion 评审状态统一
    ("/2026/12/04/agent-memory/",
     ["（NeurIPS 2023，同行评审）"],
     ["Preprint. Under review."]),
    # 任务拆分篇：工作流 YAML 与 pom 的仓内路径前缀
    ("/2026/12/04/task-decomposition/",
     ["`aethercode-workflows/pom.xml`"],
     ["aethercode/aethercode-workflows/pom.xml"]),
    # git-worktree 篇：worktree 绑定已修 —— 引擎工厂里那个空块换成了真实实现。
    # 旧的空块代码块整段删掉了，所以断言从「源码引文与 HEAD 对齐」改成
    # 「修法必须在页面上」：新代码块的那句 warn + 三段式解析 + 纪律那句。
    # 「当时的形状是：createSession 这条 RPC 解析 worktree…」是正文**刻意引述**
    # 的旧说法（那一节就是讲它怎么修的）⇒ 不能当「必须消失」；
    # 真正该盯的是开篇那句**现在时**的现状断言：它说「还有一段没接上」，
    # 而同文后面已经写了「这条已经修掉了」⇒ 两句自相矛盾。
    ("/2026/12/01/git-worktree-for-ai-agents/",
     ["out of scope for now.", "out of scope for R361.",
      "这套生命周期在桌面端还有一段没接上"],
     ["worktree path is not a directory, ignoring",
      "协议层负责把名字解析成目录",
      "引擎工厂负责把它绑成 cwd",
      "承诺和兑付要分开验",
      "这套生命周期在桌面端曾经有一段没接上"]),
    # hook 篇：七个 hook 点全部真的被派发；坏掉的 hook 默认被挡住；超时上限；
    # 配置通道接进引擎；文档按真实实现重写并挖出两套机制并存。
    # 「必须消失」这四条是旧口径（只有两个点接线 / fail-open / 没超时 /
    # fail-open 不可配），页面刻意不再这么写。
    # 第十二条：上游把那套零调用方的遗留 hook 机制删了（接口 + 注册表 + 超时执行器），
    # 并用一条**反向不变量**钉住「遗留那套不许回来」。
    # ⇒ 「两套机制并存」现在只作为**被纠正的那段历史**出现，断言仍然打在那句话上；
    #   但它不再代表现状 ⇒ 现状改由新增的那几条「必须出现」来钉。
    ("/2026/12/02/hook-in-ai-agents/",
     ["目前只有两个点真的被引擎触发", "fail-open", "hook 没有超时",
      "fail-open 不能配", "配置通道没接线",
      # 旧口径的「两套并存」那一句（单类名 + 遗留套的完整清单已不在），
      # 现在正文写的是「那套遗留的后来删掉了」。
      "一套是遗留的（core/tool/ToolHook）"],
     ["七个点现在全部真的被派发",
      "模型根本不会被调用", "hook_blocked",
      "这个加载器现在接到引擎上了",
      "默认是「挡住」，不是放行",
      "只有两类时机具备阻断能力",
      "那份文档现在按真实实现重写了",
      "两套 hook 机制并存",
      "那套遗留的后来删掉了",
      "反向不变量",
      "遗留的那套不许回来",
      "扫描器必须字面量感知",
      "坏掉的 hook 默认被挡住而不是被放过",
      "截止时间（默认 5 秒）"]),
    # 任务拆分篇：显式目标栈接上了 —— 有界、四类失败与四个具名操作一一对应、
    # 诊断桥接到模型真正能选的菜单；但对齐检查仍是词法的、真正改小计划
    # 仍由模型写 todo_write。
    ("/2026/12/04/task-decomposition/",
     ["这件事没有自动机制", "重规划能力是碎片化的"],
     ["现在多了一样：显式的目标栈", "越界直接拒绝",
      "四个类型与四个操作一一对应",
      "一个不会失败的闸门不是闸门",
      "拆归模型、控归引擎",
      "至今仍然没有生产调用方", "接上的是后一套",
      "对齐检查是词法的",
      "真正把计划改小的那一步，仍然由模型写"]),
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
     ["客户端装规则这条路会丢矩阵"],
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
    # 「两路各自工作，互不相干」「是绕过这个冲突，不是消除它」是上一轮的
    # 旧口径（那时结论是「只是绕过文件名冲突」），这一轮已经推翻：名字
    # 分家之后冲突是被消除的，不是被绕过的 ⇒ 这两条必须消失。
    # 注意「召回器扫到的那一路 .md 文件不受策略管」正文仍在说，但角色是
    # **策略管辖范围只覆盖条目那一半**，不是「两路记忆」——所以改成打
    # 在新措辞上。
    ("/2026/12/04/agent-memory/",
     ["两套存储仍未打通", "两套存储没打通", "两套存储到现在还没打通",
      "至今是两个不相交的文件集合",
      "引擎注入 prompt 的那条路仍然不计数",
      "频率信号只覆盖「按条读」",
      "是绕过这个冲突，不是消除它",
      "两路各自工作，互不相干",
      "提示词里现在有两路记忆"],
     ["由策略自己挑出来",
      "策略的管辖范围仍然只覆盖条目那一半",
      "策略管「条目还在不在」，排序管「谁先被看到」",
      # 注入这条路的两条副作用：touch 刷新时间戳影响 recency；
      # 注入区块用一级标题，避免被 SideNote 的「## 」计数误当成召回文件。
      "模型看见一条，它就变新鲜",
      "注入区块的标题层级是刻意选的",
      "它会被当成一个召回出来的文件，多报一个数"]),
    # 记忆篇：频率信号的写入点接上了 —— 「恒为 0」翻掉。
    # 注意「方向反了」那句话正文刻意引述了（作为被纠正的对象），
    # 所以断言只打在「恒为 0」这类不再出现的旧句式上。
    ("/2026/12/04/agent-memory/",
     ["频率信号恒为 0", "accessCount() 现在在生产里恒为 0"],
     ["全量读刻意不记",
      "一个恒定的比值信号比没有信号更糟",
      "分界线是",
      "aethercode/docs/R3-CAPABILITY-EXPANSION.md",
      "引擎把条目注入 prompt 时也记一次"]),
    # 记忆篇：记忆分家（ENTRIES.json / MEMORY.md）+ 统一排序池。
    # 「十一类纸面能力」翻成「十类」；根因那句「同一个名字被两种格式占用」
    # 仍然成立（sits below the topic-file convention 那句引用还在）。
    # 「两套存储」三连是旧口径，必须消失。
    ("/2026/12/04/agent-memory/",
     ["两套存储仍未打通", "两套存储没打通", "两套存储到现在还没打通",
      "十一类能力是", "召回是纯词法", "抽取器写出的会话记忆读不到"],
     ["十类能力是",
      "一个文件名被两种格式约定同时占用",
      "sits below the topic-file convention",
      "名字不再被两种格式占用",
      "whichever wrote last destroyed the other",
      "同一个池子、同一份排序",
      "当时的提示词里有两路记忆",
      "ENTRIES.json", "MemoryRanker",
      "缺失的重要度按「有值的那些」的均值插补",
      "相关性 0.40 / 新鲜度 0.25 / 频次 0.20 / 重要度 0.15"]),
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
     ["follow-up」。两个动作都在 UI 侧存在，容易点错"],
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
    # 第十二轮：上游把零调用方的 `ToolTimeoutEnforcer` 连同那套遗留 hook
    # 机制一起删了 ⇒ 工具调用篇缺口清单第 13 条的旧句式（「这个类在仓里」）
    # 作废。注意：删掉死代码**不等于**补上了兜底 ⇒ 引擎侧仍无工具级超时，
    # 所以旧句式退休、新句式只陈述现状，两边都钉。
    ("/2026/12/04/agent-tool-calling/",
     ["工具级超时兜底没接线",
      "这个类在仓里，但除了它自己和它的测试，没有第二个构造点"],
     ["工具级超时兜底没有",
      "仓里曾经有个",
      "引擎侧没有任何工具级超时兜底"]),
    # 第三轮 · 任务拆分篇：依赖图接上了，但只有机械规则、没有模型调用。
    # 断言打在**结论句**上，不打在类名上（正文写「它把算法委托给了 core 里的
    # TodoGraph」而不是类名连写）。旧的四条待办句式必须消失。
    ("/2026/12/04/task-decomposition/",
     ["依赖关系没有表达。", "子任务失败的影响面没定义。",
      "没有针对拆分的质量基准。",
      "它们要么被接上，要么被删掉",
      "DagPlan 那套能力在 SDK 里，不在主引擎"],
     ["依赖关系现在能表达了，但只表达了一半",
      "子任务失败的影响面现在有定义了，但只定义了一半",
      "针对拆分的质量基准还是空的，但空的方式变了",
      "三套拆分器还在仓里，但少了一座",
      "它把算法委托给了 core 里的"]),
    # 第三轮 · 记忆篇：排序策略改由多臂老虎机选 ⇒「同一个池子」不等于
    # 「只有一种排法」；保留期 τ 变成每条记忆一份。旧的「池子大的时候仍然
    # 让旁路模型挑」是上一轮的口径，必须消失。
    ("/2026/12/04/agent-memory/",
     ["同一个池子、同一份顺序",
      "池子大的时候仍然让旁路模型挑"],
     ["τ 现在是每条记忆一份，不是一个全局数",
      "不等于「只有一种排法」",
      "在位的那一套也在臂池里",
      "一个信号都没有的时候，根本不咨询老虎机",
      "检索层的奖励，不是任务成功",
      "检索老虎机的奖励是检索层的，不是任务层的"]),
    # 第三轮 · 压缩篇：触发带收成一条（CompactConfig.triggerFor）；
    # 8 段压缩器的「从这里总结」以前是假功能；compact/run 现在真跑；
    # 但 compact/history 仍拿不到自动预检压缩的记录 ⇒ 控制面只修好一半。
    ("/2026/12/04/memory-compression/",
     ["AetherCode 现在有三个数在管同一件事",
      "超过 168K（ctx 200K 减 buffer 32K）？",
      "但目前它并不真的触发",
      "压缩控制面有一半是空转的",
      "唯一会把标志置位的"],
     ["现在只有一个数了",
      "CompactConfig.triggerFor",
      "默认窗口的 40%",
      "以前是假功能",
      "压缩控制面修好了一半",
      "compact/run 现在真的跑一次压缩",
      "没有自动预检压缩的记录"]),
    # 第三轮 · 评测篇：规则型红旗检测接进查询引擎，但 daemon 侧默认关闭，
    # 且默认规则集故意很窄。断言打在开关名与代价句上。
    ("/2026/12/04/agent-evaluation/",
     [],
     ["AETHERCODE_RED_FLAG_RESAMPLE=1",
      "daemon 侧默认关闭",
      "默认规则集故意很窄",
      "一个老在正常答案上报错的闸门比没有闸门更糟",
      "它现在是一个接上了、但默认不开的闸门"]),
    # 第十一轮 · 评测篇：判定搬回仓内（R419u）。
    # 「必须消失」这批是旧口径——判定在仓外、判官类零构造点、安全检查假通过、
    # 上限事后判定、权限策略没人用、按任务查不了、pass@k 是输入不是测量、
    # 评测没有计数器、闭包数字 1414/574。
    # ⚠ 断言要打在**只属于旧口径**的句子上：正文为了讲清楚「我们以前写错过」
    #   仍会引述其中一些（所以像「判定由仓外的 Python harness 做」这种
    #   **不能**当「必须消失」——它在新文里是作为「早前…」出现的）。
    ("/2026/12/04/agent-evaluation/",
     ["而且它只负责「跑」不负责「判」",
      "但没有任何 RPC 会触发它们",
      "评测跑出来的分数，和生产里的行为之间隔着一个绕过引擎的调用",
      "还有一处判定根本不在仓里",
      "把判定搬回仓内",
      "让 trace 不再恒空",
      "主源码 1414 个文件里",
      "574 个在闭包内",
      "它无条件返回通过",
      "评测绕过 QueryEngine 直调 chatClient.stream",
      "没有按任务维度的结果表",
      "pass@k / pass^k 在仓内没有实现",
      "两套计数器不通",
      "判官和确定性检查的类没有生产调用方",
      "成本 / 延迟上限不会真的中断",
      "权限策略没接线",
      "安全检查在评测路径上失效",
      "评测一次都没用过它",
      # 这两条是第六轮的「必须出现」——评测侧没有计数器的那一轮口径。
      # 评测侧现在有自己专属的计数器了 ⇒ 它们改成「必须消失」。
      "评测侧连子任务数与派发数都没有",
      "31 个计数器评测一次没用",
      # 第十二轮：上游删掉了三个零调用方的 hook 类 ⇒ 主源码文件数
      # 1429 → 1426；闭包数不变（那三个类本来就不在闭包内）⇒
      # 文章里三处旧数字全部退休。
      "1429 个文件里多少个在闭包内",
      "主源码 1429 个文件里",
      "1429 个主源码文件中 553 个在闭包内"],
     ["（已修）判定进仓了",
      "（已修）判官与确定性检查有了生产调用方",
      "（部分修好）安全检查不再假通过",
      "（已修）成本 / 延迟上限会真的中断",
      "（已修）权限策略有主了",
      "（已修）报告带按任务维度的结果表",
      "（已修）pass@k / pass^k 改成实测的",
      "谁来判分」在生产上现在有答案了",
      "每收到一个流式事件",
      "EvalEngines.forRun",
      "TraceRecorder.asHookBridge",
      "ChatClientJudge",
      "1426 个主源码文件中 553 个在闭包内",
      "按任务的结果表"]),
    # 第四轮 · 记忆篇：上游给「平坦信号」加了兜底（整组同频时频率退回
    # 绝对量），并且把「排序」与「阈值」两条路的处理写进了注释。
    # ⇒ 旧口径「常量分量不加分」是错的：排序器给平坦分量的是 1.0，
    #   加的是同一个常数（不排序，但不是「不加分」）。
    ("/2026/12/04/agent-memory/",
     ["常量分量不加分", "对常量分量有明确处理",
      "阈值反而够不着", "归一化频率恒为 1.0"],
     ["退回绝对量",
      "既不退回归一化后的最大值，也不退成 0",
      "整组访问次数都相同时判它是「平坦」",
      "DEFAULT_FREQUENCY_SATURATION = 10",
      "c / (c + 10)",
      "basisFor",
      "平坦的分量给的是同一个常数",
      "不是「不加分」",
      "FACTOR_EPS = 1e-6",
      "排序只在乎顺序",
      "阈值在乎绝对高度",
      "同一个坑，两条路两个答案",
      "却没回头改"]),
    # 第五轮 · 压缩篇：快照接线（这条其实早于我第三轮的基线，是我漏核的）
    # + 保真探针（第二个量具）。旧口径「压缩前的快照写了没接线」「第二级量具
    # 是空的」必须消失。注意「没有「压得对不对」的量具」在正文里是**被改掉的
    # 那句**（删除线），所以不能拿它当「必须消失」。
    ("/2026/12/04/memory-compression/",
     ["对用户也不可逆",
      "第二级（它做得对吗）我们至今是空的",
      "目前是空白",
      "没有任何东西能回答「压完是否保住了该保住的」",
      "我们没有任何一个评测能发现「这次压缩把关键约束压没了」",
      "src/main 下没有一处 `new SnapshotStore(...)`",
      "用户现在也找不回被丢掉的原文",
      "压缩前的快照写了没接线"],
     ["从「写了没接线」到「接上了」",
      "ensureSnapshotStore",
      "并把同一份 store 共享给会话管理器",
      "保真探针",
      "CompactionFidelityProbe",
      "AETHERCODE_COMPACT_FIDELITY_PROBE=1",
      "同一个种子 ⇒ 同一批被遮的块 ⇒ 两次探针可比",
      "生产路径上抽出来的摘要是空的",
      "一个恒为 0 的分数，第一嫌疑是量具坏了，不是被测的东西坏了",
      "fidelityProbes",
      "lastFidelityScore",
      "对用户可逆",
      "量具有了，门禁还没有",
      "compact/probe"]),
    # 第六轮 · 记忆篇：把「软删删掉的条目不进 prompt」从缺口改成遗忘的定义本身。
    # 旧口径是「软删的那批和进 prompt 的是同一批」「被判分、被软删的那批模型
    # 看不见」——这两句断言的是「机制接上了」，方向反了。
    ("/2026/12/04/agent-memory/",
     ["一个恒定的信号比没有信号更糟",
      "已经是同一批数据了",
      "被判分、被软删的那批模型看不见",
      "AetherCodeEngine.buildScoredMemorySection"],
     ["一个恒定的比值信号比没有信号更糟",
      "但这条只对「比值」那一支成立",
      "不是边角情形，是生产的常见形状",
      "被判遗忘的条目根本不是候选",
      "低于软删阈值的压根不进池",
      "被软删之后就从池子里退场了",
      "这不是缺口，是遗忘的定义本身",
      "策略管「条目还在不在」，排序管「谁先被看到」",
      "collectEntryCandidates"]),
    # 第六轮 · 任务拆分篇：上游把子任务与派发计数都装上了（26 → 31 个计数器）。
    # 旧口径说「没有 subtask / spawn 计数」「连拆了多少都数不出来」。
    ("/2026/12/04/task-decomposition/",
     ["连「拆了多少」都数不出来",
      "拆得怎么样」在生产上是不可观测的",
      "26 个计数器里没有 subagent / subtask / spawn",
      "下一步最该做的不是加一套更聪明的拆分器，而是先装上量具"],
     ["「拆得对不对」的量具仍然没有",
      "现在这三个都补上了，计数器一共 31 个",
      "subTasksStarted",
      "subTasksEnded",
      "isTerminalSubTaskStatus",
      "subAgentsSpawned",
      "计数点要落在事实发生的那一行，而不是调用发生的那一行",
      "数得出「拆了多少个子任务」和「派出去几个子 agent」",
      "子任务步数分布、子任务失败率"]),
    # 第六轮 · 可观测性篇：计数器清单从 26 涨到 31，快照从 33 键涨到 38 键；
    # 摘要里「美元计数器在生产里永远是 0」也过期了（正文早已改成「曾经」）。
    ("/2026/12/04/agent-observability-cost/",
     ["第一层：26 个计数器，完整清单",
      "快照一共 33 个键",
      "这张表最扎眼的地方是：26 个计数器里",
      "进程级 26 个计数器",
      "MetricsCollector 的美元计数器在生产里永远是 0",
      "26 个计数器、costUsd 累加器与 33 键快照的实现"],
     ["第一层：31 个计数器，完整清单",
      "快照一共 38 个键",
      "fidelityProbes",
      "lastFidelityScore",
      "subAgentsSpawned",
      "早先那 26 个计数器里，和「多智能体」沾边的有 0 个",
      "但补上的只是「多」这个维度",
      "美元计数器曾经永远是 0、现在已经接上了",
      "进程级 31 个计数器"]),
    # 第六轮 · 评测篇：评测侧仍然零引用 MetricsCollector——但生产侧那三个拆分
    # 计数器已经装上了，所以旧口径「两边都没有」不再成立。
    ("/2026/12/04/agent-evaluation/",
     ["它的 26 个 AtomicLong 计数器是 turn 层 10 个",
      "两边都没有 subagent / subtask / spawn 计数",
      "26 个 AtomicLong 计数器（turn 层 10 / token 2 / L1~L5 压缩 11 / anchor + idle + permissionAutoApprovals 3），无 subagent / subtask / spawn 计数；评测侧零引用",
      "MetricsCollector 的 26 个计数器评测一次没用"],
     ["保真探针 2 个、拆分相关 3 个"]),
    # 第六轮 · 检查点篇：链接跳过必须被点名（名字 + 原因），且判定必须放在
    # 删除与写入之前。旧口径是「三点」「跳过不恢复」（不点名）。
    ("/2026/12/01/checkpoint-in-ai-agents/",
     ["具体是三点"],
     ["跳过的必须被点名",
      "跳过不恢复，且要点名",
      "链接的判定必须放在最前",
      "具体是四点"]),
    # 第七轮 · 压缩篇：保真探针的三条不变量 + 它自己仍然欠着的两样。
    # ② 重建器只看摘要 / 打分全确定性 / 「没量到」与「量到 0」分开；
    # ④ 跨压缩语料的回归基准与 TUI 面板仍然开着。
    # 口径上「量具分两级」改成「量具分三级」——第三级是「比本来该有多好」，
    # 需要语料与基线，不是再一把尺子。
    ("/2026/12/04/memory-compression/",
     ["量具要分两级",
      "量具分两级，第一级容易第二级难",
      "模型只当重建器这一件事"],
     ["重建器只能看摘要",
      "量到的就不是「摘要保没保住信息」，而是「模型能不能从邻居那儿抄」",
      "打分全确定性；模型只当重建器，不当裁判",
      "「没量到」与「量到 0」必须分开",
      "ran=false",
      "不许折成一个 0",
      "跨压缩语料的回归基准",
      "TUI 还没渲染",
      "通用形状：量具要分三级",
      "量具分三级，第一级容易，第二级难，第三级最难",
      "第三级（拿一批语料跑出基线、再把基线变成不许合并的闸）现在还完全没有",
      "第三级量具：比本来该有的样子差多少",
      "「0」至少有两个来源，而 ran 标志只能挡住其中一个",
      "跑的输入是不是有意义"]),
    # 第八轮 · 检查点篇：链接跳过有平台边界——软链到处都认得出，硬链靠 JDK 的
    # unix:nlink，只有 Linux/macOS 有，Windows 认不出（别写成已解决）。
    # 另加「查不出来 ≠ 是链接」的取舍、NOFOLLOW_LINKS、快照不取链接内容、
    # 故意不查祖先目录。
    ("/2026/12/01/checkpoint-in-ai-agents/",
     [],
     ["在 Windows 上，硬链接认不出来",
      "查不出来」不等于「是链接",
      "unix:nlink",
      "快照本身不取链接的内容",
      "NOFOLLOW_LINKS",
      "故意不查祖先目录"]),
    # 第八轮 · 记忆篇：R419t 两处。① 词法召回那半条流水线其实有一半在生产上
    # （旧口径「这条流水线现在不在生产路径上」已过期）；② 同分兜底从随机 UUID
    # 改成标题。另外来源表里那个 MemoryRecall.scan 是死符号（已改名 candidates）。
    ("/2026/12/04/agent-memory/",
     ["这条流水线现在不在生产路径上",
      "MemoryRecall.scan"],
     ["这一节的一半现在在生产路径上，另一半不在",
      "MemoryRecall.candidates",
      "排序后取前 8 条",
      "一轮下来最多 15 个文件进 prompt」是",
      "读不出 manifest」和「这个文件是空的」是两回事",
      "重试一次",
      "同分的时候按什么排",
      "随机 UUID",
      "新建一条记忆，就可能把同分的记忆换一次顺序"]),
    # 第八轮 · 任务拆分篇：B8 的三个计数器「量得到」但两个渲染器都没画；
    # B9 让多智能体协调策略第一次真跑起来（ensemble/run），但没有规划器
    # 把拆好的任务交给它。
    ("/2026/12/04/task-decomposition/",
     [],
     ["两个渲染器都还没画这三个数",
      "量得到」还没变成「看得见",
      "形状」与「对错」的区别",
      "但多智能体那套，最近第一次真跑起来了",
      "ensemble/run",
      "2 到 5 个成员",
      "空回答也是抛",
      "同一个哨兵格式",
      "上限是契约的一部分",
      "解析不出来记 0 分",
      "没有规划器把拆好的任务交给它",
      "拆出来的是一份 todo 列表，一起干的是一行手写的 prompt",
      "自洽性集成，不是模型多样性集成"]),
    # 第八轮 · 可观测性篇：多智能体在仓里的第二种形态（集成 RPC）已接生产，
    # 但它仍然没有 per-agent 的 token 或美元，也没有规划器。
    ("/2026/12/04/agent-observability-cost/",
     [],
     ["仓里现在有第二种形态",
      "failedAgents",
      "没有每个成员的 token 或美元",
      "它自己也没有规划器"]),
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
