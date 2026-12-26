#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产物验收：关键句是否落到 HTML、分类/标签计数、索引页条目。"""
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

# ★ **新增一篇文章，必须在这里登记一条** ★
# 键 = 文章的**发布路径**（`/2026/12/11/<slug>/`），
# 它由 front matter 的 `date` + 文件名里的 slug 决定（`permalink: /:year/:month/:day/:title/`），
# **不是**文件名里的日期 —— 有几篇的 front matter 日期与文件名日期不同。
# 值 = 若干条**散文里不带 markdown 标记**的关键句，必须能在产物 HTML 里原样找到
#（渲染后反引号与星号都会消失，带标记的串匹配不上）。
# 为什么要登记：下面「索引页文章链接数 == len(CHECKS)」这条断言，
# 靠的就是「一篇一条」这个对应关系 —— 新文章不登记，报错只会是一句
# 「索引页文章链接 50 != 49」，看不出该做什么。
CHECKS = {
    "2026/05/19/false-positive-triage": [
        "最小可行版本", "占比取整到整数", "示意数据", "那个 +61",
    ],
    "2026/09/08/git-ai-authorship": [
        "两层结构", "三分钟自己看一眼", "偏高口径",
    ],
    "2026/05/26/ir-feature-loss-audit": [
        "拿不到", "一次探针评测长什么样", "哪些特性可以直接划掉",
    ],
    "2026/05/12/join-rule-semantics": [
        "典型漏检", "对称差",
    ],
    "2026/10/30/checkpoint-in-ai-agents": [
        "一个水平线", "已知盲区", "什么时候别指望它", "不比 Claude Code 或 Cursor 更强",
    ],
    "2026/09/22/git-worktree-for-ai-agents": [
        "什么时候不要用 worktree", "内部迭代编号",
    ],
    "2026/09/24/tdd-for-ai-agents": [
        "最关键的一道质量闸门", "什么时候这套方法不划算",
    ],
    "2026/09/28/hook-in-ai-agents": [
        "够用且干净", "19 种字段写法", "默认是「挡住」，不是放行", "hook_blocked",
    ],
    "2026/10/08/ai-bom-standard": [
        "AIPackage", "DatasetPackage", "trainedOn",
        "machine-learning-model", "modelCard", "ECMA-424",
    ],
    "2026/04/14/ai-model-production-line": [
        "模型卡", "数据卡", "safetensors", "Article 113", "血缘",
        "ML Croissant", "model_signing/signature", "Sleeper Agents",
        "CVE-2025-32434", "OpenSSF Model Signing",
    ],
    "2026/07/02/dependency-track-v5-overview": [
        "VEX", "组件完整性校验", "Protobuf", "PostgreSQL", "CEL",
        "单一数据面", "durable execution engine",
    ],
    "2026/07/16/dependency-track-v5-single-data-plane": [
        "single data plane", "pg_trgm", "UNLOGGED", "CACHE_ENTRY",
        "Flyway", "829,784", "search_index.json", "模糊匹配",
        "autovacuum_vacuum_scale_factor", "forward-only compensating migrations",
    ],
    "2026/08/06/dependency-track-v5-durable-execution": [
        "durable execution engine", "dex_workflow_history", "dex_workflow_inbox",
        "fencing token", "at least once", "FOR NO KEY UPDATE SKIP LOCKED",
        "100k tasks", "dex_workflow_task", "no gossip",
    ],
    "2026/08/20/dependency-track-v5-transactional-outbox": [
        "transactional outbox", "NOTIFICATION_OUTBOX", "UUIDv7",
        "advisory lock", "at-least-once", "64KiB", "fail-open",
        "dual write", "Follow-up (2026-01-28)",
    ],
    "2026/09/03/dependency-track-v5-cel-policy-engine": [
        "Common Expression Language", "SCRIPT_BUILDERS", "compat",
        "compare_age", "EXPRESSION", "PolicyCondition",
        "vulns.exists(vuln, vuln.severity",
        "DO NOT REPEAT THIS PATTERN",
    ],
    "2026/09/17/dependency-track-v5-finding-violation-and-metrics": [
        "FINDINGATTRIBUTION", "DELETED_AT", "ANALYZERIDENTITY",
        "LAST_OCCURRENCE", "DROP PARTITION", "100 million finding",
        "90 seconds", "hand-waves", "2.3 GB", "ACCESS EXCLUSIVE",
    ],
    "2026/11/05/xbom-types-and-failure-modes": [
        "SBOM Generation Context", "SbomType", "ECMA-424", "before build",
        "54.31", "0.22%", "BOM-Link", "NIST SP 1800-38B",
        "M-26-05", "hereby rescinded", "61.7%", "primaryPackagePurpose",
        "content addressability", "47 个数据字段",
    ],
    "2026/05/05/compile-command-capture": [
        "DEBUG_PROCESS", "NtQueryInformationProcess", "RTL_USER_PROCESS_PARAMETERS",
        "compile_commands.json", "语义约束", "静默丢事件是最坏的失败模式",
        "编译成功，捕获不出现", "BootstrapClosure", "CompiledSourcesBridge",
        "PENDING_COMPILES",
    ],
    "2026/09/29/intent-recognition": [
        "IntentClassifier", "ProfileRegistry", "requestsWorkspaceChange",
        "READ_ONLY_DENY", "setProfile", "领域轴", "能力轴", "提示词是软的",
        "CLINC150", "1909.02027", "概念阻断词", "先命中先赢",
        "63 次", "5 个字节", "mutating",
    ],
    "2026/09/30/agent-memory": [
        "MemoryScope", "MemoryRecall", "MemoryLifecycle", "ForgettingPolicy",
        "ExperienceRecord", "MemoryAudit", "工作记忆", "词法召回",
        "2410.10813", "2608.28978", "27,021", "0.911",
        "写了却读到空", "半迁移", "难的不是记住，是忘掉",
        "onToolCallObserved", "MemoryToolCallWiringTest", "回退验证",
    ],
    "2026/10/06/memory-compression": [
        "AutoCompact", "TranscriptPruner", "StructuredCompactor8",
        "ProjectMemoryCompressor", "CompactMethods", "MetricsCollector",
        "l5Compacts", "stripOldestToFit", "DEFAULT_MIN_KEEP",
        "Active Constraints", "2510.00615", "2609.37590", "2611.25123",
        "2609.08273", "6.63 亿", "2.3 倍",
        "压掉什么，比压掉多少更难",
    ],
    "2026/10/09/task-decomposition": [
        "复杂任务拆分", "todo_write", "TodoRunController", "SubagentRegistry",
        "SubagentConcurrencyLimiter", "spawn_agent", "关键设计考量",
        "拆成什么，比拆多快更难",
    ],
    "2026/01/06/winnowing-algorithm": [
        "Winnowing", "局部算法", "密度", "低熵", "RobustWinnowing",
        "gram=30", "window=64", "CRC32C", "二次哈希", "归一化",
        "每个窗口取最小",
    ],
    "2026/01/27/scanoss-tool-overview": [
        "SCANOSS", "software risk intelligence", "派生指纹", "Type 1",
        "Type 2", "Type 3", "Type 4", "片段匹配", "二进制指纹", "闭区间",
        "SPDX", "CycloneDX", "25 TB", "scanoss.json", "matched",
        "代码克隆", "归一化", "matchtypes",
    ],
    "2026/01/13/scanoss-fingerprint-summary": [
        "摘要算法", "CRC32C", "gram=30", "window=64", "二次哈希",
        "归一化", "指纹数量", "smaller_hash", "wfp", "hpsm",
        "换行", "索引",
    ],
    "2026/01/20/scanoss-fast-matching": [
        "matchmap", "先处理稀有的指纹", "LIST_SIZE", "行范围",
        "SBOM 声明优先", "路径相似度", "最早发布", "min_snippet_hits",
        "min-match-hits", "min-match-lines", "range-tolerance", "oss_lines",
        "MAP_INDIRECTION_CAT_NUMBER", "MIN_LINES_COVERAGE", "MATCHMAP_ITEM_SIZE",
    ],
    "2026/02/03/scanoss-ldb-storage": [
        "LDB", "Linked-list database", "LDB_KEY_LN", "LDB_PTR_LN",
        "LDB_MAP_SIZE", "扇区", "节点", "collate", "zlib",
        "直接寻址", "crc64", "版本线",
    ],
    "2026/02/10/scanoss-kb-generation": [
        "minr", "mined/", "url.csv", "pivot.csv", ".mz", "version.json",
        "65536", "256", "挖矿", "拼接", "KB Docker example",
    ],
    "2026/02/17/scanoss-decoration": [
        "file_hash", "url_hash", "mined/pivot.csv", "PARTIAL_SUCCESS",
        "REQUIREMENT_NOT_MET", "on_version_not_found", "show_related_results",
        "max_results_per_purl", "COMPONENT_NOT_FOUND",
    ],
    "2026/03/03/scanoss-hfh-matching": [
        "sim_hash_names", "sim_hash_content", "sim_hash_dir_names",
        "lang_extensions", "min_accepted_score", "rank_threshold",
        "recursive_threshold", "query_limit", "path_id",
    ],
    "2026/02/24/scanoss-hpsm": [
        "libhpsm.so", "MAX_LONG_LINE_CHARS", "strip_hpsm_ids",
        "compute_hpsm", "calc_hpsm", "crc8_update", "crc8_generate_table",
        "Maxim-Dow",
    ],
    "2026/03/10/scanoss-sbom-output": [
        "match_index", "evidence.occurrences", "bom.ignore", "bom.identify",
        "bom.remove", "bom.replace", "package-lock.json", "scanoss:identified",
    ],
    "2026/03/17/scanoss-crypto-finder": [
        "crypto-finder", "related-crypto-material", "materialType",
        "algorithmPrimitive", "opengrep", "manifest.json", "checksum_sha256",
        "ComponentAlgorithmsInRange",
    ],
    "2026/03/24/scanoss-lifecycle-status": [
        "component_status", "version_status", "repository_status",
        "first_indexed_date", "last_indexed_date", "indexed_date",
        "status_change_date", "REQUIREMENT_NOT_MET", "COMPONENT_NOT_FOUND",
        "on_version_not_found",
    ],
    "2026/03/31/scanoss-earnie": [
        "finding.ai.model_status", "finding.ai.model_license_category",
        "finding.ai.model_lineage_license_status", "finding.ai.model_ancestor_purl",
        "finding.ai.confidence_band", "matching_unavailable", "lfs_pointer",
        "earnie_project_posture",
    ],
    "2026/10/22/agent-permission": [
        "MatrixPermissionPolicy", "ProjectPermissionPolicy", "ConsentChecker",
        "GrantResolver", "RiskCategorizer", "判定链", "OpKind", "PermissionMode",
        "在跑 / 没在跑", "还没到位的", "ACCEPT_TASK", "setAutoApproveLowRisk",
        "拒绝理由必须是为模型写的协议", "一次批准覆盖多大范围",
    ],
    "2026/11/03/agent-observability-cost": [
        "MetricsCollector", "CostTracker", "SubagentRegistry", "26 个计数器",
        "costUsd", "多 agent 贵多少", "协调结构本身的钱",
        "估算和实测混在同一个累加器里", "口径混用", "TraceRecorder",
    ],
    "2026/10/26/agent-tool-calling": [
        "StandardTools", "PaperCompatTools", "SelfCorrectionLoop",
        "ToolTimeoutEnforcer", "schema 是手写的 JSON", "工具名是权限契约的主键",
        "还没到位的", "工作记忆",
    ],
    "2026/10/19/agent-sandbox-isolation": [
        "CommandAllowlist", "QuickJS", "Registry.createRuntime",
        "边界的单一答案", "拒绝表", "范围逃逸检查", "hook 子进程", "解释器隔离",
    ],
    "2026/11/10/agent-interop-protocols": [
        "McpManager", "McpA2aBridge", "AgentServerACP", "AgentCard",
        "echoHandler", "aethercode-protocol",
    ],
    "2026/11/06/agent-evaluation": [
        "AgentRunner", "ScoreAggregator", "ContextbenchJudge", "DrbenchJudge",
        "DeterministicEvaluator", "JudgeClient", "no_destructive_actions",
        "三套评测体系", "判定方式一共五种",
        # 第十三轮：上游 R419w 接了 CI 分数回归门禁 ⇒ §4.10 标题跟着改。
        "回归机制：分数回归刚接上，真评测仍然没有",
        "类存在", "还没到位的", "HumanEval",
    ],
    "2026/10/13/agent-reasoning-budget": [
        "ProgressLoopDetector", "noNewInfoThreshold", "SpringAiChatClient",
        "PhaseTracker", "SubagentRegistry", "HarnessProfile",
        "AnthropicSonnet46Profile", "BuiltinProfiles", "ChatModelFactory",
        "推理预算：配置位存在，但没有接到线上", "三种硬约束", "还没到位的",
    ],
    "2026/10/16/agent-skills": [
        "SkillRegistry", "SkillsMiddleware", "SkillMarketplace", "SkillLoad",
        "SkillComposer", "DeepAgentRuntime", "available_skills", "渐进披露",
        "还没到位的", "项目层优先", "3,136", "240",
    ],
    # ★ 2026-12-07 三个 AI 代码安全审查工具（DefendingCode / Codex Security /
    #   Open Code Review）。关键句取**散文里不带 markdown 标记**的写法 ——
    #   渲染后反引号与星号都会消失，带标记的串在产物里匹配不上。
    "2026/11/13/ai-code-security-review-tools": [
        "判真伪", "召回率换精确率", "可编辑的威胁模型",
        "确定性工程", "1/9", "选型矩阵",
        "验证必须是可执行的判据", "隔离环境", "文件打包",
    ],
    "2026/11/16/defending-code-reference-harness": [
        "验证必须是可执行的判据", "满足验证器", "3/3",
        "t0_builds", "t1_poc_stops", "t2_tests_pass", "re_attack_clean",
        "gVisor", "不是保证", "提示词注入",
    ],
    "2026/11/19/codex-security": [
        "威胁模型", "隔离环境", "验证",
        "120 万", "792", "10,561", "14 个 CVE",
        "按 token 计费", "不自动改代码",
    ],
    "2026/11/24/open-code-review": [
        "确定性工程", "模板引擎", "文件打包",
        "merge_system_rule", "failed(budget)",
        "1/9", "Recall", "144", "70",
    ],
    "2026/12/08/ifds-signal-passing": [
        "信号转换器", "上帝信号", "转换函数",
        "call-to-return", "exploded supergraph", "超图",
        "kill", "gen", "可分配", "Fact",
        "摘要", "meet-over-all-valid-paths",
        "上下文敏感", "常量传播",
        "三本账", "0 长度路径边", "回灌",
        "PathEdge", "SummaryEdge", "WorkList",
        "call-to-start", "h-sparse",
    ],
    # ★ 2026-12-09 华为漏洞治理（白皮书 + PSIRT 策略页 + SA 门户三份公开材料）。
    #   关键句取**散文里不带 markdown 标记**的写法 —— 渲染后反引号与星号都会消失，
    #   带标记的串在产物里匹配不上。
    "2026/06/18/huawei-vulnerability-governance": [
        "五项基本原则", "七个处置阶段", "受影响告知",
        "Security Advisory", "Security Notice", "Release Note",
        "24 小时", "90 天", "离朱", "全量漏洞视图",
        "资产注册", "全量源码构建", "CSAF Trusted Provider",
        "PGP 加密电子邮件", "高风险（High Risk）", "例行（周三）",
        "信息交互多", "威胁建模", "EOFS", "CVRF",
    ],
    # ★ 2026-12-11 inFusion 架构分析工具（帮助文档转述 + Paiva 2017 + iPlasma + CAST 现行文档）。
    #   关键句取**散文里不带 markdown 标记**的写法 —— 渲染后反引号与星号都会消失，
    #   带标记的串在产物里匹配不上。
    "2026/12/11/infusion-architecture-analysis": [
        "度量金字塔", "质量缺陷指数", "God Class", "Feature Envy",
        "CPFD", "WOC", "TCC", "耦合密度", "iPlasma",
        "SAP Breaker", "Shotgun Surgery", "归一化 QDI",
        # 度量清单与「缺陷 ↔ 度量」关系（本轮补写）
        "实测度量清单", "CouplingDispersion", "CouplingIntensity",
        "NumberOfAccessedVariables", "ChangingClasses",
        "哪些指标喂哪些缺陷", "Model Class", "Hierarchy Duplication",
        # 来源归档指引（references/ 目录进 git、不发布到公网）
        "归档副本",
    ],
    # ★ 2026-12-21 Anthropic Rattle（仓库 README / THREAT_MODEL / AnTT README /
    #   两个 Agent Skills + Anthropic 2026-10-22 形式化验证研究 + Valauskas 解析器问题报告）。
    #   关键句取**散文里不带 markdown 标记**的写法 —— 渲染后反引号与星号都会消失，
    #   带标记的串在产物里匹配不上。
    "2026/12/21/rattle-formal-verification-ai-agents": [
        "形式化验证能证明解析器做了规格所说的事情",
        "它不能证明规格说了作者本意所说的事情",
        "把生成与验收拆开", "与生成方独立", "结论可复现", "可判定",
        "求解器优先可预测", "声明级并行", "小内核复检 elaborator 的产出",
        "预期要跑二十次以上", "不给结论", "不维护、不接受贡献",
        "Polonius", "笛卡尔立方体类型论", "23 万余条定理", "1.4 GB",
        "reward hacking", "也能验研究数学", "一个假公理会让所有保证失效",
    ],
    # ★ 2026-12-25 大象流 / 老鼠流（网络流量分析 —— 站点第四个分类）。
    #   2026-12-26 改稿：全文收窄到 Web 服务 / HTTP 接口请求，
    #   识别与定位落到 Grafana 看板，危害只瞄准 Web 服务。
    #   关键句取**散文里不带 markdown 标记**的写法 —— 渲染后反引号与星号都会消失，
    #   带标记的串在产物里匹配不上。
    "2026/12/25/elephant-mice-flows": [
        "在 Web 服务里，一条流就是一次请求",
        "HTTP/2 的多路复用让连接数彻底不再等于请求数",
        "带宽曲线贴着顶、QPS 反而在往下掉",
        "未完成的请求通常不会写进访问日志",
        "日志安静不等于没有流量",
        "分类不是标签，是动作",
    ],
}

CATEGORIES = ["程序分析", "AI Agent", "软件供应链安全", "网络流量分析"]
TAGS = ["检查点", "智能体工程", "工程方法"]

root = "_site"
problems = []


def read(p):
    return open(p, encoding="utf-8", errors="replace").read()


print("--- 各篇产物关键句 ---")
for slug, keys in sorted(CHECKS.items()):
    p = os.path.join(root, slug, "index.html")
    if not os.path.exists(p):
        print("  缺失 %s" % slug)
        problems.append("产物缺失 %s" % slug)
        continue
    t = read(p)
    miss = [k for k in keys if k not in t]
    tm = re.search(r"<title>(.*?)</title>", t, re.S)
    title_txt = (tm.group(1).strip() if tm else "(取不到 title)")
    dm = re.search(r'<meta name="description" content="(.*?)">', t, re.S)
    desc = dm.group(1).strip() if dm else ""
    print("  %-42s 字符数=%-7d" % (slug, len(t)))
    print("  %-42s 标题=%s" % ("", title_txt))
    print("  %-42s 摘要=%s..." % ("", desc[:40]))
    print("  %-42s 缺失=%s" % ("", miss if miss else "无"))
    if miss:
        problems.append("%s 缺关键句 %s" % (slug, miss))
    if "�" in t:
        problems.append("%s 产物含乱码" % slug)
    if not desc:
        problems.append("%s 摘要为空" % slug)
    if desc and "摘要：" not in desc:
        problems.append("%s 摘要格式异常: %s" % (slug, desc[:30]))

print()
print("--- 分类页 ---")
cat_t = read(os.path.join(root, "categories.html"))
cat_counts = {}
for chunk in cat_t.split('<h2 class="taxonomy__heading"')[1:]:
    head = chunk.split("</h2>", 1)[0]
    head = head.split(">", 1)[1] if ">" in head else head
    name = re.sub(r"<[^>]+>", "", head).strip()
    cat_counts[name] = len(re.findall(r'class="taxonomy__item"', chunk))
for c in CATEGORIES:
    if c not in cat_counts:
        print("  %-12s 不在分类清单里" % c)
        problems.append("分类 %s 不在分类清单里" % c)
        continue
    n = cat_counts[c]
    print("  %-12s 条目=%d" % (c, n))
extra = [k for k in cat_counts if k not in CATEGORIES]
if extra:
    print("  计划外分类: %s" % extra)
    problems.append("计划外分类 %s" % extra)
if sum(cat_counts.values()) != len(CHECKS):
    problems.append("分类条目合计 %d != %d" % (sum(cat_counts.values()), len(CHECKS)))

print()
print("--- 标签页 ---")
tag_t = read(os.path.join(root, "tags.html"))
tag_counts = {}
for chunk in tag_t.split('<h2 class="taxonomy__heading"')[1:]:
    head = chunk.split("</h2>", 1)[0]
    head = head.split(">", 1)[1] if ">" in head else head
    head = re.sub(r'<span class="taxonomy__count">.*?</span>', "", head)
    name = re.sub(r"<[^>]+>", "", head).strip()
    tag_counts[name] = len(re.findall(r'class="taxonomy__item"', chunk))
for tag in TAGS:
    if tag not in tag_counts:
        print("  %-12s 不在标签清单里" % tag)
        problems.append("标签 %s 不在标签清单里" % tag)
        continue
    print("  %-12s 条目=%d" % (tag, tag_counts[tag]))
print("  全部标签: %s" % sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0])))
if sum(tag_counts.values()) != len(CHECKS) * 3:
    print("  标签条目合计=%d（每篇 3 个标签时应为 %d）" % (sum(tag_counts.values()), len(CHECKS) * 3))

print()
print("--- 索引页文章条目 ---")
# 首页只放 paginate 篇（_config.yml 的 paginate: 60），超出后其余落在 /pageN/。
# 所以「每篇文章都能从索引够到」要跨分页统计，而不是只看 index.html。
# （paginate 的具体值不在这里写死：读出来只用于分页目录的兜底统计，
#   而「paginate ≥ 全站文章数」这条约束由 tools/check_dimension_counts.py 断言。）
LINK_RE = r'href="(/\d{4}/\d{2}/\d{2}/[^"/]+/)"'
links = set(re.findall(LINK_RE, read(os.path.join(root, "index.html"))))
page_dirs = sorted(
    d for d in os.listdir(root)
    if os.path.isdir(os.path.join(root, d)) and re.fullmatch(r"page\d+", d)
)
for d in page_dirs:
    links |= set(re.findall(LINK_RE, read(os.path.join(root, d, "index.html"))))
print("  索引页文章链接=%d（含分页 %d 页）" % (len(links), len(page_dirs) + 1))
for l in sorted(links):
    print("    " + l)
if len(links) != len(CHECKS):
    problems.append("索引页文章链接 %d != %d" % (len(links), len(CHECKS)))

print()
print("--- 索引页正文：.html 页面不走 Markdown 转换 ---")
# ★ 为什么要有这条 ★ 这几个页面是 `.html` ⇒ 正文**原样**进 HTML，不做 Markdown 转换
#   ⇒ 正文里写 `**加粗**` 会**字面输出**（页面上读起来是「标签是文章涉及的**主题词**」）。
#   ⇒ 这类页面要加粗得写 `<strong>`。
#   ★ 而这种坏法**构建不报错、别的门禁全绿**，只有人打开页面才发现 ——
#   实测：分类页与标签页各有两处，一直是字面输出。
#   ⇒ 查的是**源文件**的正文（front matter 之后、去掉 Liquid 之后），
#     不查产物 —— 产物里那些条目是布局生成的，混进来会有假红。
INDEX_PAGES = ["tags.html", "categories.html", "timeline.html", "archive.html"]
for page in INDEX_PAGES:
    if not os.path.exists(page):
        problems.append("索引页源文件 %s 不存在" % page)
        continue
    src = io.open(page, encoding="utf-8").read()
    parts = src.split("---", 2)
    body = parts[2] if len(parts) > 2 else src
    body = re.sub(r"\{%-?.*?-?%\}", " ", body, flags=re.S)
    marks = sorted(set(re.findall(r"\*\*|`", body)))
    print("  %-18s 正文里的 markdown 标记=%s" % (page, marks if marks else "无"))
    if marks:
        problems.append("索引页 %s 的正文里有字面 markdown 标记 %s —— .html 页面不走 "
                        "Markdown 转换，要加粗请写 <strong>" % (page, marks))

print()
if problems:
    print("问题:")
    for p in problems:
        print("  - " + p)
    sys.exit(1)
print("OK —— 产物关键句 / 分类标签全部通过")
