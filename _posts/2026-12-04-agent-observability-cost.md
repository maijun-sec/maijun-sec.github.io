---
layout: article
title: "[AetherCode] Agent 可观测性：多智能体到底比单智能体贵多少"
date: 2026-12-04 23:30:00 +0800
tags: [可观测性, 成本核算, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：上一篇我们把「复杂任务拆分」讲到底，留下一条硬缺口：**引擎数得出「拆了多少」，数不出「拆了多贵」**。这篇接着往下走。
>
> 读完你会拿到三样东西。一是**这个领域的难题**——为什么「总 token 数」回答不了「多 agent 贵多少」；为什么「成功率」和「成本」压成一个分数会骗人；为什么多智能体的成本天生是树形的；以及为什么**没有调用链（trace）的时候，事后归属全靠猜**。二是**现在有哪六条路**（扁平计数器、会话级聚合、树形跨度、多维行为评估、架构级成本模型、步骤级对齐），每条能回答什么问题、代价是什么，以及**我们逐条对着论文原文复算后发现的、论文自己没对齐的地方**。三是**AetherCode 的实现**——我们其实已经有三层观测，但**三层的口径互不相同**，而且**有几处「类在、机制没接上」**：`MetricsCollector` 的美元计数器**曾经永远是 0、现在已经接上了**，子智能体按 job 分列的 token 计数器**仍然是 0**，按标签归属与导出那一整套**仍然没有任何生产调用方**。
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

## 一、这个领域要解决的是哪几类难题

### 1.1 「贵多少」这个问题，本身就缺一个口径

「多 agent 比单 agent 贵多少」听起来像个算术题，其实不是。它至少要先回答四个问题：

- **贵**是贵在 token 上，还是贵在钱上，还是贵在墙上时钟时间上？
- **比**是比一次 run 的平均值，还是比一次 run 的峰值，还是比同一批任务的总账？
- **单 agent**和**多 agent**是在同一批任务上跑的吗？跑了几轮？每轮几次采样？
- **算谁的钱**——只算被观测对象花的钱，还是连观测本身花的钱一起算？

这四个问题里任意一个换一套答案，「贵多少」的数就会变好几倍。所以第一件难事不是「怎么记」，是**先约定记的是哪一笔账**。

我们把这件事叫**成本归属（cost attribution）**：把一次执行消耗的资源，落到某个明确的范围上——一次会话、一次任务、一个工具调用、一个子智能体、一次模型调用。归属的**范围**就是口径。范围定不下来，后面所有数字都是无意义的。

### 1.2 token 总量是个没有单位的价格

最常见的做法是记一个 token 总量，配一张价格表，算出美元。这个做法有个致命问题：**token 没有单位**。

同样 10 万 token，摊在 `claude-3-5-sonnet` 上和摊在 `claude-3-opus` 上，价钱差 5 倍（我们自己的价格表里就是 `$0.003/$0.015` 对 `$0.015/$0.075` 每千 token）。而**同一次会话里换过模型**的情况在 agent 里很常见——主循环用一个大模型，做摘要用一个便宜模型，编排器又是第三个。

第二个问题是**缓存**。命中提示缓存的输入 token 和没命中的，价钱可能差一个数量级。一个只记「输入 token 总数」的计数器，把这两种 token 加在一起加出个和，然后乘一个单一单价——算出来的数在数学上成立，在业务上是假的。

第三个问题是**失败的调用**。一次模型调用超时、报错、被取消，它烧掉的 token 是真的烧掉了，但它的产出是零。如果计数器只在成功路径上累加，你算出来的「每次成功任务的成本」会**低于真实值**。

### 1.3 「成功率」和「成本」是两个维度，压成一个分就骗人

这是最容易被产品需求催生出来的坏设计：做一个「性价比分数」。

问题在于两个维度的**尺度不一样，而且会互相抵消**。一个方案成功率 60%、成本 $0.01；另一个成功率 55%、成本 $0.005。哪个更好？只看均值没法回答——因为成功率 5 个百分点在某些任务上等于「做成了」和「没做成」的分界，在另一些任务上等于噪声。

更糟的是**抵消**。一个方案如果成功率从 60% 掉到 30%、成本同时掉到 $0.001，综合分可能和原来一样高——但这个方案已经在**浪费时间**了。你要优化的东西悄悄换了一个。

还有个更隐蔽的：**成本高有时候是好事**。多花 $0.05 买回 20 个百分点的成功率，在某些任务上是净赚。成本这个数字只有在「和成功率一起看」的时候才有意义，单独看没有。

**结论**：成功率和成本必须分开报告。任何把它们合成一个标量的做法，都在把决策藏起来。

### 1.4 多智能体的成本天生是树形的

单 agent 的成本是一条线：调用一次，记一次，加起来。

多 agent 不是线，是**树**。父 agent 的上下文里装着子 agent 的结果——这意味着：

- **子 agent 的产出是父 agent 的输入**。父 agent 下一次调用的 token 里，包含了子 agent 已经烧掉的那部分工作的「回声」。
- **同一个 token 可能被计两次**。子 agent 写进结果里的 500 字，在父 agent 的下一次请求里又出现一次。如果两个计数器各自独立累加，你会看到 1000 字，实际发生的是 500 字的工作量加 500 字的传递。
- **失败的子 agent 一样要付钱**。父 agent 派了三个子 agent，两个失败了，父 agent 读到两条错误消息后自己重做——这轮里既有失败子 agent 的钱，也有父 agent 重做的钱。

要回答「多 agent 贵多少」，你必须能**顺着这棵树把每一笔钱挂到它真正发生的地方**，并且知道哪些是重复计数。

### 1.5 归集粒度决定你能问什么问题

这是本文最实用的一条经验：**观测粒度直接决定你能问的问题清单**。

| 你能问的问题 | 需要的最小粒度 |
|---|---|
| 这个会话花了多少钱？ | 会话级 |
| 这个模型烧了多少？ | 模型级 |
| 哪个工具最贵？ | 工具调用级 |
| 哪个子智能体最贵？ | 子智能体级 |
| 哪一次模型调用最贵？ | 模型调用级 |
| 这次为什么贵？ | 调用链（父子关系） |

粒度不够的时候，**问题不是「回答得不准」，是「回答不了」**。你只有会话级计数器，就没法回答「哪个子智能体最贵」——不是因为数据不准，是因为**数据里根本没有那个维度**。

这也是为什么「我们先记几个总数，以后再细分」这个说法通常是错的：后面加一个维度，不是加一个计数器那么简单，它牵涉到**每一次记录都得带上归属信息**。等你想回答「哪个子智能体最贵」的时候，会发现当初那次记录根本不知道自己在给谁记钱。

### 1.6 没有调用链的时候，事后归属全靠猜

假设你拿到一个数字：这个会话花了 $0.83。你能说什么？

- 是模型贵，还是工具贵？——**猜**。
- 是某个子智能体贵，还是主循环贵？——**猜**。
- 是重试贵，还是正常路径贵？——**猜**。
- 是不是某个工具失败了三次，每次都烧掉一大截上下文？——**猜**。

因为**总数抹掉了归属信息**。它是所有事件的一个标量投影，投影之后不可逆。要回答「为什么贵」，你需要的是**结构**：谁调用了谁、每一步花了多少、哪一步偏离了正常路径。

这就是「调用链（trace）」存在的全部理由：它不是为了画漂亮的图，是为了**让事后归属从猜变成查**。

## 二、方案：现在有哪几条路

下面六条路，按「观测粒度从粗到细」排。每一节给四样东西：机制是什么、论文给的数字、**但要照实说的地方**、能解决什么与代价是什么。

### 2.1 路线一：扁平计数器

**机制**。一进程一个（或一引擎一个）计数器集合，每个字段一个 `AtomicLong`，模型调用时、工具调用时各加各的。要看的时候拍一张快照。

这是最便宜的一档：零存储成本、零延迟、线程安全，实现只需要几十行。

我们自己的 `MetricsCollector` 就是这一档的完整形态（`org.aethercode.core.metrics.MetricsCollector`）：

```java
    private final AtomicLong turnsStarted   = new AtomicLong();
    private final AtomicLong turnsCompleted = new AtomicLong();
    private final AtomicLong toolCalls      = new AtomicLong();
    private final AtomicLong toolErrors     = new AtomicLong();
    private final AtomicLong toolRetries    = new AtomicLong();
    private final AtomicLong loopStops      = new AtomicLong();
    private final AtomicLong permissionAsks = new AtomicLong();
    private final AtomicLong permissionDenies = new AtomicLong();
    private final AtomicLong cacheHits      = new AtomicLong();
    private final AtomicLong cacheMisses    = new AtomicLong();
```

**能解决什么**：会话级别的「这个引擎干了多少活」「成功率大概多少」「token 用了多少」。够做状态栏、够做粗粒度的告警。

**代价**：粒度只到「这一整个引擎」。**任何需要回答「谁干的」的问题都答不了。** 而且因为是标量累加，**每一次记录都必须当场知道归属**——所以这条路一旦走远，后面补维度的成本极高。

### 2.2 路线二：会话级 / 任务级聚合

**机制**。在扁平计数器之上加一层：每次调用记录时多带一个键（会话 id、任务 id），按键分桶累加。

我们自己的 `CostTracker` 就是这一档（`org.aethercode.core.cost.CostTracker`）：它维护两张表——**按模型**和**按会话**——然后用一张价格表把 token 换算成美元：

```java
    public double costFor(String model, long inputTokens, long outputTokens) {
        double[] p = priceTable.get(model);
        if (p == null) p = priceTable.get(DEFAULT_MODEL);
        if (p == null) return 0.0;
        return (inputTokens / 1000.0) * p[0] + (outputTokens / 1000.0) * p[1];
    }
```

注意 `costFor` 的前两行：**价格表先按模型 id 精确匹配**，匹配不上再落到 `"default"` 那一档的兜底价上。精确匹配 + 一档兜底——这个组合是后来才补齐的，补齐之前这里只有精确匹配（见 3.7）。

**能解决什么**：「这个会话花了多少钱」「哪个模型烧得最多」。这两问是绝大多数人真正想问的，成本也低。

**代价**：分桶键的选择是个**不可逆的架构决策**。现在只有「会话」和「模型」两个维度，等你想问「哪个子智能体」时，发现分桶键里没有它——而历史数据也补不回来，因为当初那笔账只挂到了会话和模型上。

### 2.3 路线三：树形跨度

**机制**。每次操作开一个**跨度（span）**：一个带父子关系的记录单元。父跨度结束前开的子跨度挂在它下面。记录保留在一个有界队列里，满了丢最旧的。

我们自己的 `TraceRecorder` 是这一档（`org.aethercode.core.trace.TraceRecorder`）：

```java
    public String startChildSpan(String parentSpanId, String name, Map<String, Object> attrs) {
        String traceId = "tr-" + UUID.randomUUID();
        Map<String, Object> safeAttrs = attrs == null ? Map.of() : new LinkedHashMap<>(attrs);
        inFlight.put(traceId, new Span(
                traceId, name, parentSpanId, System.currentTimeMillis(), 0L, "running", safeAttrs));
        return traceId;
    }
```

**能解决什么**：「这次运行分几步」「哪一步慢」「哪一步报错」「父子结构长什么样」。**这是事后归属唯一可行的基础**——因为只有它记下了「谁在谁里面」。

**代价**：存储是 O(操作数)，而且**每个跨度都要带归属信息才有意义**。这一档最常见的失败是：跨度开了，但**跨度里没有 token、没有钱、没有模型 id**——于是你得到一棵树，树上全是时长，看不到钱的分布。这正是我们现在的状态（见 4.3）。

### 2.4 路线四：多维行为评估

**机制**。不只记一个成功/失败，而是分维度记：工具选择对不对、参数映射对不对、记忆检索准不准、环境约束守没守。然后看**分布**，不看均值。

论文 *Beyond Task Completion*（arXiv:2512.12791）就是这么做的：它把评估分成 LLM / Memory / Tools / Environment 四个维度，用**确定性日志分析**加**两种裁判协议**（LLM 当裁判、Agent 当裁判）双路测。

它最有价值的一个数字不是分数，是**成本对比**（我下面会逐条复算）：

| 项目 | 金额 | 输入 token | 输出 token | 耗时 |
|---|---|---|---|---|
| 场景执行本身 | $0.0621 / 次 | 19,644 | 1,301 | 183.5 s |
| LLM-as-Judge（全部场景合计） | $0.0593 | 18,602 | 1,277 | 14.7 s |
| Agent-as-Judge（全部场景合计） | $0.9572 | 289,006 | 23,472 | 913.4 s |

三个成本数字，**全部可以从 token 数精确复算出来**。按 GPT-4o 公开报价 $2.50/M 输入、$10/M 输出：

```
场景执行:   19644×2.5/1e6 + 1301×10/1e6 = 0.049110 + 0.013010 = $0.06212 → $0.0621 ✓
LLM 裁判:   18602×2.5/1e6 +  1277×10/1e6 = 0.046505 + 0.012770 = $0.05928 → $0.0593 ✓
Agent 裁判: 289006×2.5/1e6 + 23472×10/1e6 = 0.722515 + 0.234720 = $0.95724 → $0.9572 ✓
```

三组独立的（token，金额）对**同时**精确对上小数点后四位，基本可以断定论文用的就是这一档报价。这件事的意义比数字本身大：

> **成本是一个可完全复算的导出量。** 只要你有 token 数和一张价格表，美元数是可以被别人独立验证的。反过来说，一个报不出这个数的「成本」，要么没记 token，要么没记价格表，要么两者对不上。

**但这篇有三处必须照实说**：

1. **「成本」有两个，分母不同。** 论文给场景执行的是「**每次运行** $0.0621」，给两种裁判的是「**全部场景合计**」。同一个句子里给了三个数，读者没法判断「Agent-as-Judge 贵 16 倍」是相对谁。按两个口径分别复算：`0.9572 / 0.0593 = 16.14`（裁判对裁判，这是论文那句「16×」的来源），`0.9572 / 0.0621 = 15.41`（裁判对单次运行）。两个都成立，但**这是两笔不同的账**。
2. **「62 倍更慢」是对的，「16 倍更贵」是两种账。** `913.4 / 14.7 = 62.14` ✓，两个数都是「全部场景合计」，口径一致，没有问题。问题只在上一条。
3. **headline 那个数藏着一个 2.5 倍的波动。** 论文写 S1 的输入 token 在 **7,784–19,335** 之间——比值 `19,335 / 7,784 = 2.48`。按 $2.50/M 折算，仅输入部分就在 **$0.0195–$0.0483** 之间。也就是说 **$0.0405 这个 S1 平均值背后的单次运行成本可能相差两倍以上**。论文自己说每个场景只跑三次取平均——三次的均值，波动是被平均掉的。

**能解决什么**：把「这个 agent 好不好」从一个数变成一组可分维度的指标，并且在成本上给出了可复算的账。

**代价**：这一档的观测**本身要花钱**——Agent-as-Judge 那套是 $0.9572、913.4 秒，换来的是「部署前审计」的深度。论文自己给的建议是：LLM 裁判做持续监控，Agent 裁判做部署前审计。

### 2.5 路线五：把协调开销写进架构模型

**机制**。不只测「跑一次花多少」，而是把**协调结构本身**当成一个可建模的量：几种拓扑、几个 agent、多少次消息、每次协调烧多少 token，然后看这些量怎么预测性能。

论文 *Towards a Science of Scaling Agent Systems*（arXiv:2512.08296）是这条路目前最完整的样本。它覆盖 **260 种配置**：六个 agentic benchmark（BrowseComp-Plus、Finance Agent、PlanCraft、Workbench、SWE-bench Verified、Terminal-Bench）、五种架构（单智能体 + 独立式 / 中心化 / 去中心化 / 混合）、三个模型家族九个模型。

**这个 260 我复算了一遍**：`BrowseComp-Plus、Finance Agent、PlanCraft、Workbench` 各 45 种配置（9 模型 × 5 架构）= 180；`SWE-bench Verified` 与 `Terminal-Bench` 各 40 种（8 模型 × 5 架构，因为 Claude Sonnet 3.7 已下线）= 80。`4×45 + 2×40 = 180 + 80 = 260` ✓ 与论文一致。

它给出的**成本侧**结论，正是我们这篇文章要的那个数：

| 架构 | 协调开销 O% | 折合 token 预算 |
|---|---|---|
| 单智能体（基准） | 0% | 1.0× |
| 独立式 | 58% | ≈1.6× |
| 去中心化 | 263% | ≈3.6× |
| 中心化 | 285% | ≈3.9× |
| 混合 | 515% | ≈6.2× |

**「多 agent 贵多少」的答案在这张表里：1.6 倍到 6.2 倍**，而且不是「多一个 agent 多一份钱」，是**协调结构本身的钱**——独立式几乎不通信（1.6×），中心化和去中心化都要传消息（3.6× / 3.9×），混合最贵（6.2×）。

同一篇论文还给了一个我认为更重要的区分——**两种错误放大率**：

| 指标 | 含义 | 取值 |
|---|---|---|
| 任务级 A_e^task | 多智能体任务错误率 ÷ 单智能体任务错误率 | ≈ 1.1–1.3 |
| 追踪级 A_e^trace | 从执行追踪的 token 分析里估出来的额外计算量 | 单智能体 1.0 / 中心化 4.4 / 去中心化 7.8 / 混合 5.1 / 独立式 17.2 |

**这两条线差了将近一个数量级。** 任务级说「多 agent 的错误率只高了一成多」，追踪级说「多 agent 的计算浪费是单 agent 的 4 到 17 倍」。**两个都对，因为它们量的是不同的东西**——一个量结果，一个量过程。

> **但这篇有两处必须照实说**：
>
> 1. **开销 O% 的分母在论文内部是混的。** 论文把 O 定义成 `(T_MAS − T_SAS) / T_SAS × 100%`，在讲效率 E_c 时明确说 T 是「相对轮数（turn count）」；但到了结果段，同一个 O% 又被描述成「1.6–6.2 倍 **token 预算**」。而实验协议那一节写的是 MAS 与 SAS 之间**匹配了总轮数 / 总 token**（「matched total iterations」「matched total tokens」）。轮数匹配了，开销还报 1.6–6.2 倍——那多出来的只能是协调消息的 token，但那样的话 O% 的定义式里的 T 就是 token 而不是轮数。**两种读法不能同时成立**，而论文没有交代用的是哪一种。我复算了四个数（58% / 285% / 263% / 515%）与「1.6–6.2 倍」自洽（`1 + 0.58 = 1.58 ≈ 1.6`，`1 + 5.15 = 6.15 ≈ 6.2`），但**这个自洽性对两种读法都成立，所以它不能用来判定是哪种**。
> 2. **正文和图 3 对不上。** 论文在开销那一节写 Hybrid「整体成功率 0.452，在 Workbench 上 0.21」。可是 Workbench 的单智能体均值是 0.629，Hybrid 在 Workbench 上是「-1.2%」（0.621 附近），图 3 里 Workbench 一列的区间也是「-11% 到 +6%」。**0.21 与这三处都对不上**，而 `0.62 → 0.21` 看着像数字转置。我倾向它是笔误，但**论文没给证据，我按原文记下来**。

**能解决什么**：把「该不该上多 agent」从一个直觉变成一个有预测模型的决策问题。这篇论文的回归模型用四个预测族（模型能力、系统配置、任务属性、协调指标）解释表现，交叉验证 R² = 0.373，换成任务能力指标后 0.413，在留出配置上选对最佳架构的比例是 87%。

**代价**：这套东西要**先把协调过程记下来才建得起来**——开销、消息密度、冗余率、追踪级错误放大，全都得从追踪里算。没有带 token 归属的追踪，模型再漂亮也喂不饱。

### 2.6 路线六：步骤级 / 图级对齐

**机制**。把「整条工作流对不对」拆成三层：整体是否成功、**步骤顺序**是否对齐（最长公共子序列）、**图结构**是否对齐（节点类型 + 边的关系）。这样「模型从哪一步开始跑偏」就成了可定位的问题。

论文 *WorFBench*（arXiv:2410.07869）里最硬的一个数是这个：

> GPT-4 在**序列规划**上 `f1_chain = 67.32`，在**图规划**上 `f1_graph = 52.47`。差 `67.32 − 52.47 = 14.85` 个百分点 ≈ **15%**。

这跟论文摘要里那句「even GPT-4 exhibiting a gap of around 15%」对得上 ✓。

**能解决什么**：把黑盒成功率拆成可诊断的偏差类型。它的误差统计给了四类：粒度不对、表述太虚、图结构错、格式错——**每一种都是可以用不同手段修的**。

**代价**：这一档测的是**产出物的结构**，不是**运行的开销**。它回答「工作流生成得好不好」，不回答「跑一次花多少」。两条路要合起来用。

> **但这篇有一处必须照实说**：
>
> **我们仓里入库的这份 PDF 是 v1；我们最初那版中文摘要按 v3 写，两者的数字对不上。** PDF 首页明确写着 `arXiv:2410.07869v1 [cs.CL] 10 Oct 2024`，而旧版摘要写的是「v3」。拿 v1 的表 2 对：
>
> | 模型 | held-in 平均 f1_chain | held-in 平均 f1_graph | InterCodeSQL（留出）f1_chain / f1_graph |
> |---|---|---|---|
> | GPT-4 | 67.32 | 52.47 | 66.35 / 54.36 |
> | Qwen-2-7B | 60.39 | 43.69 | 54.20 / 39.72 |
> | Qwen-2-7B + FT | 79.35 | 70.38 | 62.37 / 48.72 |
>
> 我们最初那版中文摘要写的「Holistic 成功率 GPT-4 78.4% / Claude-3.5 75.1% / Gemini 72.6%」「延迟 4.21s → 3.23s」「成功率 70.1% → 77.9%」，**在 v1 的表 2 和表 3 里都找不到**。那版摘要自己内部也有打架：它一处写「与 GPT-4 的差距从 **18.2%** 缩小到 2.1%」，另一处写「从 50.2% 提升至 76.3%，与 GPT-4 的差距由 **28.2%** 缩小到 2.1%」。复算：`78.4 − 50.2 = 28.2` ✓、`78.4 − 76.3 = 2.1` ✓，所以 **28.2 那组自洽，18.2 那组不自洽**（`78.4 − 50.2` 不可能是 18.2）。这篇摘要后来已按 PDF 重写：页首「译者按」逐条列出了旧版译文里那些在 v1 里查无实据的内容并声明「已整篇重写」，摘要一节也写明「上一版笔记里那批数在这份 v1 PDF 里查无实据……全部删除，不以『疑似笔误』形式保留」。
>
> 这条本身不是学术问题，是**工程问题**：我们把论文笔记当成可信输入用了。如果照着旧版笔记去写一个「与 GPT-4 的差距缩小到 2.1%」的结论，而我们手上只有 v1 的 PDF，这个结论**无法被任何人核实**。**可观测性的第一课：来源本身要可观测、可复算。**

### 2.7 这六条路合起来暴露的同一个缺口

把六条路并排放：

| 路线 | 粒度 | 能答 | 答不了 |
|---|---|---|---|
| 扁平计数器 | 引擎 | 干了多少活、花了多少 token | 谁干的 |
| 会话级聚合 | 会话 / 模型 | 这会话多少钱、哪个模型最烧 | 哪个子智能体、哪次调用 |
| 树形跨度 | 操作 + 父子关系 | 为什么贵、哪一步偏离 | 花了多少钱（除非跨度里挂了 token） |
| 多维行为评估 | 维度 × 场景 | 行为偏在哪、观测本身多贵 | 单次 run 的归属 |
| 架构级成本模型 | 拓扑 × 配置 | 多 agent 该不该上 | 我们自己某个 agent 的账 |
| 步骤级对齐 | 步骤 / 图 | 工作流从哪步跑偏 | 运行的账 |

**共同缺口不是某条路线做得不够细，是这六条路线都需要同一个前提，而那个前提我们还没建：**

> **每一次资源消耗，都必须当场知道自己属于谁。**

计数器不记归属，聚合层就分不了桶；跨度不带 token，树上就长不出钱；聚合器不记归属，架构模型就建不起来；成本数不落到跨度上，「为什么贵」就永远只能猜。

这个前提是**一次性**的。归错了，后面补多少分析代码都救不回来。

## 三、关键设计考量

### 3.1 先问要回答什么问题，再决定记什么

最常见的错误顺序是：先定「我要记哪些指标」，再想「这些指标能回答什么问题」。这个顺序会让你记一堆**当时看着有用、后来一个都用不上**的数——因为「有用」是直觉判断，而直觉在设计时最不可靠。

正确顺序是反过来的：**先列出你真的会问的问题，然后为每个问题挑最小够用的粒度。**

一个实用的问题清单（我们自己的版本）：

1. 这个会话花了多少钱？
2. 拆开看，主循环 vs 子智能体各占多少？
3. 哪个子智能体最贵？贵在 token 还是贵在轮数？
4. 有没有子智能体触了 token 上限？
5. 这轮比上一轮贵，是因为上下文变长了，还是因为重试变多了？
6. 多开几个 agent 能省还是更贵？

这六问需要的粒度依次是：会话 → 任务/子智能体 → 子智能体 → 子智能体 → 调用 → 任务树。**能回答六问的最小结构，不是六个计数器，是一棵带 token 的任务树。**

### 3.2 计数器还是跨度：这是个假的二选一

很多人以为「计数器 vs 跨度」是架构选型。实际上它们回答的是**两个不同的问题**：

- 计数器回答「**现在整体是什么状况**」——低延迟、零存储、适合做状态栏和告警。
- 跨度回答「**刚才那一下发生了什么**」——有结构、有归属、适合做复盘和事后归属。

正确的关系是**上下两层**：计数器是从跨度里**流式聚合**出来的摘要。这样你既有便宜的实时视图，又保留了完整的结构用于事后查询。

反过来做——只有计数器、事后从日志里猜——就是我们现在的困境；只有跨度、不做聚合——你得为了画一个状态栏去扫整个队列。

### 3.3 成本是一等公民，还是事后报表

事后报表的意思是：先跑，攒日志，月底跑个脚本算钱。

这个做法在**个人项目**里完全可行，在**多智能体系统**里会崩，原因有三个：

1. **日志里没有 token**。要事后算钱，你得在日志里记 token；多数 agent 框架的日志记的是文本和工具参数，不是 usage。
2. **价格表会变**。事后算钱的时候用哪张表？用现在的价格算半年前的钱，是在给自己找麻烦。
3. **事后没法归属**。日志里的文本和那次调用之间，如果没有结构化关联，就只能靠时间戳猜。

一等公民的意思是：**成本在消耗发生的当场就算出来**，和 token 一起落进同一个归属结构里。价格表随调用一起被记下来（见 3.7）。

### 3.4 归集粒度和存储成本是一笔兑换

树越深、粒度越细，能回答的问题越多，存储也越贵。这笔兑换是真实的：

| 粒度 | 每 run 的记录条数量级 | 能回答 |
|---|---|---|
| 会话级 | 1 | 花了多少 |
| 任务级 | 几条到几十条 | 哪个子任务贵 |
| 工具调用级 | 几十到几百条 | 哪个工具贵 |
| 模型调用级 | 几百到几千条 | 哪次调用贵、重试贵不贵 |
| token 级 | 上万条 | 太细了 |

我们的 `TraceRecorder` 把队列上限设成 256 条——**这个数字直接决定了「多早之前的运行还查得到」**。256 是个能接受的折中，但它是有代价的：一次长任务跑下来，队列早就翻页了，你只能看到最近的几次运行。

选择粒度时要问一句：**我要保留多久以前的可查询性？** 保留期 × 记录条数 = 存储。这个乘法算出来，粒度选择就不是口味问题了。

### 3.5 失败的调用算不算钱

**要算。** 这是个没有争议的原则，但实践中经常被违反——因为「失败」在代码里通常表现为「没走到记账那一行」。

要算的理由很直接：失败的调用烧掉的 token 是真的烧掉了，它还占用了上下文窗口（下一轮要带着它），还可能触发了重试。把失败排除在外，你算出来的「每个成功任务的成本」会**系统性地偏低**，而且偏得越多、失败率越高，偏得越厉害。

但**要分两栏记**：成功率用成功的那批算，单位成本用全部算。两个数一起看才有意义。

### 3.6 观测本身也要花钱，而且往往比被观测的东西更贵

这一条在实践中被低估得最厉害。

论文 *Beyond Task Completion* 给的数字很说明问题：**Agent-as-Judge 整套评估花了 $0.9572、913.4 秒、31 万输入 token**，而被评估的场景执行本身只要 **$0.0621、183.5 秒**。观测的代价是**被观测对象的 15 倍**。

这不是说「不该观测」。它的结论是：

- **不要对每一步都做深度观测**。要分层：常规路径用便宜的计数器 + 轻量跨度，异常路径才触发昂贵的事后分析。
- **观测预算本身要成为一个指标**。「观测开销 / 被观测开销」这个比值应该被盯着。超过某个阈值，说明你的观测策略失控了。

### 3.7 价格表要带版本，而且要和调用绑在一起

「用哪张价格表」这个问题有三个层次：

1. **单价从哪来**——硬编码在代码里、从配置文件读、还是从模型注册表带过来？
2. **匹配怎么算**——精确匹配模型 id？前缀匹配？带兜底档？
3. **表变了怎么办**——上个月跑的任务，按这个月的价格重算，数字就变了。

第 3 点最容易被忽略，但它有一个很实际的解法：**把这次调用用的单价一起记下来**。记 `tokensIn / tokensOut / unitPriceIn / unitPriceOut`，而不是只记一个算好的美元数。这样：

- 美元数可以随时重算（也可以换成别的货币）；
- 价格表改了，历史数字不受影响；
- 别人能独立复算你的账。

**我们自己的 `CostTracker` 目前是三条全占**：价格表硬编码在类里；匹配是精确 `get(model)`；单价没有和调用绑定。

### 3.8 实测与估算必须可区分

不是每次调用都能拿到真实的 token 数。有些传输层不回 usage，有些被代理截断了。这时候估算（比如按字符数除以 4）是合理的兜底。

**危险的不是估算，是估算和实测混在同一个累加器里。**

我们的引擎现在就有这个情况：真实 usage 走一条路，估算走另一条路，**两条路加进同一个计数器**，事后无法分辨哪部分是实测的。

**而且这个分叉不止在 token 上——美元那一侧已经分叉了。** 实测那条路现在会写美元计数器：

```java
                                if (metricsCollector != null) {
                                    metricsCollector.addTokens(u.inputTokens(), u.outputTokens());
```

估算那条路（模型这一轮没回 usage 时兜底）**只写 token 和 `CostTracker`，不写 `metricsCollector.addCostUsd`**：

```java
                    if (!turnHadUsage && metricsCollector != null) {
                        int estOut = estimateAssistantChars(lastAssistantBlocks) / 4;
                        int estIn = estimateInputChars(appState.transcript()) / 4;
                        if (estOut > 0 || estIn > 0) {
                            metricsCollector.addTokens(estIn, estOut);
                            if (costTracker != null) {
                                try {
                                    costTracker.record(costSessionId(), effectiveChatClient.modelId(),
                                            new org.aethercode.core.cost.CostTracker.Usage(estIn, estOut));
                                } catch (Throwable ignored) { }
                            }
                        }
                    }
```

⇒ 也就是说：**走了估算的那些轮次，`MetricsCollector` 的美元数不会涨，但 `CostTracker` 的账会涨。** 两个口径记的不是同一件事——看板上的美元和 `CostTracker` 的汇总**对不上**，而且对不上的正好是「模型没回 usage」的那些轮次。

这是 3.8 那条纪律的一个更狠的版本：**不只是「混在一起无法分辨」，是「分成了两个互不覆盖的口径」**。修法也不只是加个标志位——**得让两条路写同一组计数器**，否则连「总量」这个最弱的口径都不可信。

正确做法是**分开记**：一个「实测 token」计数器，一个「估算 token」计数器，或者至少在快照里带上「本次有多少是估的」这个比例。成本数字一旦要拿去做决策，就必须知道它的可信度。

### 3.9 不要把成功率和成本压成一个标量

回到 1.3。这里给一条可执行的规则：

> **报告的时候并列两个数，不给加权综合分。**

如果非要给一个排序，用**两条独立的排序线**（比如「成功率达标线 + 成本上限」），而不是一个加权分。加权分的问题不是数学，是**它让权重变成了不可见的决策**——没人知道那个 0.7 是哪来的，也没人能在权重不合适的时候把它调回来。

## 四、AetherCode 的实现

### 4.1 我们有三层观测，三种口径

先给全景。这张图画的是**一笔 token 从产生到被显示的完整路径**，以及路径上每一段的归属口径：

```mermaid
graph TD;
  A["模型调用返回 Usage 事件"] -->|"实测 token"| B["MetricsCollector：进程级 41 个计数器"];
  A -->|"实测 token"| C["CostTracker：会话级 / 模型级"];
  D["模型不回 Usage 时按 字符数/4 估算"] -->|"估算 token"| B;
  D -->|"估算 token"| C;
  C -->|"硬编码价格表"| E["美元金额"];
  E -->|"经 RPC"| F["session/tokens"];
  F -->|"驱动"| G["桌面端 TokenUsage 面板"];
  B -->|"经 RPC"| H["getMetrics"];
  H -->|"驱动"| I["桌面端 StatusBar 预算条"];
  J["RPC 层开的跨度"] -->|"写入"| K["TraceRecorder：两级跨度树"];
  K -->|"驱动"| L["桌面端 TraceList：只有时长"];
```

三句话概括这张图的问题：

- **B 和 C 的口径不同**（进程级 vs 会话级），而且**两者记的是同一批 token**——同一个数字被记了两遍，各自有各的读法。
- **C 里的钱来自一张硬编码的表**，跟用户在 `providers.yaml` 里写的真实单价无关。
- **K 这条线上没有 token、没有钱**——树是空的。

### 4.2 第一层：41 个计数器，完整清单

这张表第一次写下来的时候是 26 个。**后来又补了五个——保真探针两个、拆分相关的三个；再后来补了三个——记忆侧压缩的三个；又补了七个——拆分第二级量具的七个——现在是 41 个。** 完整清单如下（`org.aethercode.core.metrics.MetricsCollector`）：

| # | 计数器 | 语义 |
|---|---|---|
| 1 | `turnsStarted` | 发起的轮次 |
| 2 | `turnsCompleted` | 正常结束的轮次 |
| 3 | `toolCalls` | 工具调用次数 |
| 4 | `toolErrors` | 工具调用失败次数 |
| 5 | `toolRetries` | 工具重试次数 |
| 6 | `loopStops` | 循环类硬停次数 |
| 7 | `permissionAsks` | 权限询问次数 |
| 8 | `permissionDenies` | 权限被拒次数 |
| 9 | `cacheHits` | 缓存命中次数 |
| 10 | `cacheMisses` | 缓存未命中次数 |
| 11 | `inputTokens` | 累计输入 token |
| 12 | `outputTokens` | 累计输出 token |
| 13 | `l1Offloads` | L1 工具结果落盘换出次数 |
| 14 | `l1CharsSaved` | L1 省下的字符数 |
| 15 | `l2Microcompacted` | L2 微压缩消息条数 |
| 16 | `l2CharsSaved` | L2 省下的字符数 |
| 17 | `l3DedupHits` | L3 执行器层去重命中数 |
| 18 | `l3TranscriptDedupHits` | L3 记录层去重折叠数 |
| 19 | `l4Strips` | L4 剥旧触发次数 |
| 20 | `l4Dropped` | L4 丢弃消息总数 |
| 21 | `l5Compacts` | L5 摘要压缩实际执行次数 |
| 22 | `lastCompactionTokens` | 最近一次摘要的输入 token 数 |
| 23 | `compactFailures` | 摘要连续失败次数 |
| 24 | `anchorInjections` | 会话锚点注入次数 |
| 25 | `idleTurnsDetected` | 空转轮次检测数 |
| 26 | `permissionAutoApprovals` | 权限策略自动放行次数 |
| 27 | `fidelityProbes` | 保真探针跑过的次数 |
| 28 | `lastFidelityScore` | 最近一次保真探针的分数（0–1） |
| 29 | `subTasksStarted` | 进过计划的子任务数 |
| 30 | `subTasksEnded` | 走到终态（completed / failed / skipped）的子任务数 |
| 31 | `subAgentsSpawned` | 真正创建出来的子 agent 数 |
| 32 | `memoryCompressions` | 记忆侧压缩发生次数 |
| 33 | `memoryModelSummaries` | 其中走了模型摘要的次数 |
| 34 | `memoryTagOnlyFallbacks` | 其中退回占位行兜底的次数 |
| 35 | `subTasksMeasured` | 引擎**真正量过**的子任务数（步数 / 重规划分布的样本量） |
| 36 | `subTasksSkipped` | 走到终态 `skipped` 的子任务数 |
| 37 | `subTaskFailures` | 走到终态 `failed` 的子任务数 |
| 38 | `subTaskStepsTotal` | 那些子任务的步数总和 |
| 39 | `subTaskStepsMax` | 单个子任务的最多步数（**粒度信号**） |
| 40 | `subTaskReplansTotal` | 引擎在这些子任务上发出的重规划决策总数 |
| 41 | `subTaskReplansMax` | 单个子任务的重规划次数上限（**重规划信号**） |

外加**一个非 `AtomicLong` 的累加器** `costUsd`（`AtomicReference<Double>`），和快照里现算的 `uptimeMs`。

**这一对值得单独看一眼，因为它们回答的不是同一个问题。** 前面 26 个计数器答的都是「**多少**」——多少轮、多少 token、省了多少字；而 `fidelityProbes` / `lastFidelityScore` 答的是「**对不对**」：压缩之后重建出来的摘要，还像不像原文。上游的注释把这层意思写得很直白——**别的计数器都在回答「多少」，只有这一个回答「对不对」；它必须和压缩次数待在同一个快照里，因为「压了很多次但保真度很差」是个问题，而两个数分开看，谁也发现不了**。

⇒ **这一条正好是这篇文章的主题在第一层上的投影**：光有「多少」这一维，永远算不出「多 agent 贵多少」。

快照一共 **50 个键**：41 个原始计数器 + `costUsd` + `uptimeMs` + 7 个派生值（`totalTokens`、`errorRate`、`cacheHitRate`，给桌面端用的两个别名 `totalQueries` / `totalToolCalls`，以及两个比例 `subTaskFailureRate` / `subTaskStepsAvg`）。派生那段是这样的：

```java
        m.put("uptimeMs",          System.currentTimeMillis() - startedAtMs);
        m.put("turnsStarted",      turnsStarted.get());
        m.put("turnsCompleted",    turnsCompleted.get());
        m.put("toolCalls",         toolCalls.get());
        m.put("toolErrors",        toolErrors.get());
        m.put("toolRetries",       toolRetries.get());
        m.put("loopStops",         loopStops.get());
        m.put("permissionAsks",    permissionAsks.get());
        m.put("permissionDenies",  permissionDenies.get());
        m.put("cacheHits",         cacheHits.get());
        m.put("cacheMisses",       cacheMisses.get());
        m.put("inputTokens",       inputTokens.get());
        m.put("outputTokens",      outputTokens.get());
        m.put("totalTokens",       inputTokens.get() + outputTokens.get());
        m.put("costUsd",           costUsd.get());
        m.put("errorRate",         ratio(toolErrors.get(), toolCalls.get()));
        m.put("cacheHitRate",      ratio(cacheHits.get(), cacheHits.get() + cacheMisses.get()));
        // aliases for the desktop UI's TS MetricsSnapshot type
        // (which uses the friendlier "totalQueries" / "totalToolCalls"
        // names). Without these, the TokenUsage panel and
        // StatusBar show "—" for these counters even after a run.
        m.put("totalQueries",      turnsStarted.get());
        m.put("totalToolCalls",    toolCalls.get());
```

后来补上的保真那两个是这样写进快照的——**分数存的是整数毫位**（`Math.round(clamped * 1000.0)`），快照里再除回 0–1：

```java
        m.put("fidelityProbes",       fidelityProbes.get());
        m.put("lastFidelityScore",    lastFidelityScore.get() / 1000.0);
```

拆分相关的**十个**分两批：先三个（量「拆了多少」），后七个（量「拆得对不对」）：

```java
        m.put(SUB_TASKS_STARTED,   subTasksStarted.get());
        m.put(SUB_TASKS_ENDED,     subTasksEnded.get());
        m.put(SUB_AGENTS_SPAWNED,  subAgentsSpawned.get());
```

后七个紧挨在它们后面：

```java
        m.put(SUB_TASK_FAILURES,      subTaskFailures.get());
        m.put(SUB_TASKS_SKIPPED,      subTasksSkipped.get());
        m.put(SUB_TASKS_MEASURED,     subTasksMeasured.get());
        m.put(SUB_TASK_STEPS_TOTAL,   subTaskStepsTotal.get());
        m.put(SUB_TASK_STEPS_MAX,     subTaskStepsMax.get());
        m.put(SUB_TASK_REPLANS_TOTAL, subTaskReplansTotal.get());
        m.put(SUB_TASK_REPLANS_MAX,   subTaskReplansMax.get());
```

紧跟在这七个后面的是**两个比例**（分子分母都在守护进程这一侧，`ratio()` 算）：

```java
        m.put(SUB_TASK_FAILURE_RATE, ratio(subTaskFailures.get(), subTasksEnded.get()));
        m.put(SUB_TASK_STEPS_AVG,     ratio(subTaskStepsTotal.get(), subTasksMeasured.get()));
```

⇒ ★ **这两个是「派生值」，不是计数器** —— 快照里没有它们对应的 `AtomicLong` 字段，每次发快照时现算。⇒ 而 **`ratio()` 在分母为 0 时发 0.0**（跟 `errorRate` 是同一个规矩）⇒ **「没量到」与「量到了」在快照这一层长得一样**，所以**渲染器得自己看它已经有的那个分母**：分母是 0 就画「—」，不是「0%」。

⇒ ★ **顺带记一个容易撞车的数**：上游那份公开面清单里另有一类 `metrics_snapshot_keys`，它是 **48** —— 比上面这个 50 少 2，因为**两个保真探针键（`fidelityProbes` / `lastFidelityScore`）在清单里单列成一类**（`metrics_fidelity_probe_keys`）。**两个数都被叫作「快照键」，口径却不同**：一个数的是快照方法一共写了多少个键（50），一个数的是清单里那一类收了哪些（48）。评测篇 4.11 会把那份清单整个讲一遍；这里先记这一笔，因为「快照有多少键」这句话一旦不说清口径，下一轮就会对着一个过期数改文章。

记忆侧的那三个在它们后面：

```java
        m.put(MEMORY_COMPRESSIONS,       memoryCompressions.get());
        m.put(MEMORY_MODEL_SUMMARIES,    memoryModelSummaries.get());
        m.put(MEMORY_TAG_ONLY_FALLBACKS, memoryTagOnlyFallbacks.get());
```

**这十五个键现在是具名常量**（`SUB_TASKS_STARTED` / `SUB_TASKS_ENDED` / `SUB_AGENTS_SPAWNED`、`SUB_TASK_FAILURES` / `SUB_TASKS_SKIPPED` / `SUB_TASKS_MEASURED` / `SUB_TASK_STEPS_TOTAL` / `SUB_TASK_STEPS_MAX` / `SUB_TASK_REPLANS_TOTAL` / `SUB_TASK_REPLANS_MAX`、`SUB_TASK_FAILURE_RATE` / `SUB_TASK_STEPS_AVG`，与 `MEMORY_COMPRESSIONS` / `MEMORY_MODEL_SUMMARIES` / `MEMORY_TAG_ONLY_FALLBACKS`），不是散在快照里的字面量。⇒ ★ **这十五个正好是上游公开面清单里 `metrics_snapshot_key_symbols` 那一类的个数**（评测篇 4.11）：清单把**键名与符号名**一起记着，所以键改了名，清单的 diff 立刻看得见。理由很实在：**评测侧要能点名自己没量到的计数器，而它必须用快照里那套一模一样的拼写**——同一个键在两处各写一遍字面量，就是两份可能对不上的拼写；一边改名另一边没改，评测会报「这个量到了」，快照却把同一个数发布在另一个名字底下。

**这张表最扎眼的地方是：早先那 26 个计数器里，和「多智能体」沾边的有 0 个。** 没有子智能体计数、没有子任务计数、没有 spawn 计数——**这正是上一篇留下的缺口，本篇要接着回答的那条。** ⇒ **现在这条已经补上了**：表里多了三个计数器（`subTasksStarted`、`subTasksEnded`、`subAgentsSpawned`），「我们拆了多少」在生产里终于有数了。⇒ **但补上的只是「多」这个维度**：这三个数字全是**个数**——没有 token、没有钱、没有跨度——**「多 agent 贵多少」这个问题，用它们还是答不了**。而这恰好是下面几层要处理的事。

### 4.3 第二层：有跨度，但没有 token，没有钱

`TraceRecorder` 是真的 span 结构，不是包装。它有父子关系、有状态、有时长：

- 根跨度叫 `"query"`（每次用户轮次一个）；
- 子跨度叫 `"tool.<工具名>"`（每次工具调用一个），挂在根跨度下面；
- 队列上限 256 条，满了丢最旧的；
- 快照通过 `getTraces` / `getTrace` 两个 RPC 暴露。

问题在**跨度上挂了哪些属性**。根跨度只有两个字段：

```java
            String queryTraceId = target.traces().startSpan("query", Map.of(
                    "runId", runId,
                    "promptLen", prompt.length()));
```

工具子跨度是 `toolId` / `runId` / `inputSummary` 三个字段。**没有 token，没有钱，没有模型 id。** 所以桌面上那张「执行日志」能告诉你「第几步慢、哪一步报错」，但**回答不了「哪一步贵」**。

还有一个更要紧的事实：**跨度不是引擎开的，是 RPC 层开的。**

我把仓里所有开跨度的点找了一遍——只有两处：`AetherCodeMethods.query` 开根跨度 `"query"`，`EngineContinuationDispatcher` 开根跨度 `"query.continuation"`。引擎自己那一次模型调用（`QueryEngine` 的主循环）**一个跨度都不开**。

这个差别不是吹毛求疵。跨度由**消费方**开，意味着它记的是「谁发起了这次调用」，而不是「引擎做了什么」。后果是：

- 走 SDK 直接调引擎（不经 RPC）的路径，**一条跨度都没有**；
- 模型调用本身不在树上，树的第二层是工具，不是推理——**树反映的是工具调用结构，不是推理结构**；
- 树只有两层（`query` → `tool.*`），**子智能体如果是通过工具触发的，它挂在工具跨度下面，但工具跨度里没有 token，所以子智能体的账在这棵树上仍然算不出来**。

### 4.4 第三层：会算钱，但价格表是硬的

`CostTracker` 是唯一一处真的在做「token × 单价 = 美元」的地方。它的价格表**硬编码在类里**：

```java
        setPrice("claude-sonnet-4-5", 0.003, 0.015);
        setPrice("claude-sonnet-4",   0.003, 0.015);
        setPrice("claude-opus-4",     0.015, 0.075);
        setPrice("claude-haiku-4-5",  0.001, 0.005);
        setPrice("claude-3-5-sonnet", 0.003, 0.015);
        setPrice("claude-3-5-haiku",  0.0008, 0.004);
        setPrice("claude-3-opus",     0.015, 0.075);
```

兜底档也写了：

```java
        // Catch-all for any model not in the table. Real chat clients vary
        // wildly in how they identify themselves; we pick a defensive
        // mid-tier estimate so the eval report shows non-zero cost.
        setPrice(DEFAULT_MODEL,       0.003, 0.015);
```

`DEFAULT_MODEL` 是 `CostTracker` 里声明的一个常量：

```java
    public static final String DEFAULT_MODEL = "default";
```

**但这一档曾经是失效的。** 当时的 `costFor` 只做精确匹配：模型 id 不在表里 → 查表得到 `null` → 直接 `return 0.0`。那个 `"default"` 键只有在模型 id 字面上就叫 `"default"` 时才会被命中——它从来不是兜底。注释说它是「Catch-all for any model not in the table」，**代码不是这么做的**。结果就是未知模型的成本是 $0 而不是 $0.003/1k，而且它不会报错，只会安静地少算钱——**最坏的失败形态**。

现在查表查不到会落到兜底档上：

```java
    public double costFor(String model, long inputTokens, long outputTokens) {
        double[] p = priceTable.get(model);
        if (p == null) p = priceTable.get(DEFAULT_MODEL);
        if (p == null) return 0.0;
        return (inputTokens / 1000.0) * p[0] + (outputTokens / 1000.0) * p[1];
    }
```

`priceFor` 那条路也一起改了（它以前同样只做精确匹配，查不到就返回 `null`）。

这个缺陷值得单独记一笔的地方在于它是**一类更隐蔽的错误**：注释和常量都摆在那里说「有兜底」，但没有任何一行代码把它接上。这类错编译器不报、测试也不报——只有拿一个真的不在表里的模型 id 跑一遍才会发现。

还有三件事：

- **用户配置的单价进不来。** 仓里的 `providers.yaml` 里有 `inputPer1k` / `outputPer1k` 字段（每个模型都有真实报价），但**生产代码里没有任何一处拿 `providers.yaml` 的价格去调 `setPrice`**——除 `CostTracker` 自己那张硬编码价格表里的 **11** 次 `setPrice` 之外，`src/main` 下**只有一处外部的 `setPrice` 调用**，在 `CostAttribution.newTagTracker` 里，写死的是 `sub.setPrice(model, 0.001, 0.001)`（见 4.5 第三处），价格表 100% 是那张硬编码的默认值。用户改了 `providers.yaml` 的价格，账不会变。
- **`CostAttribution`（按标签归属）、`CostExporter`（导出 JSON/CSV/文本表）、`CostBudget`（预算闸门）三个类在 `src/main` 下都没有生产调用方。** 其中 `CostAttribution` 还有一个更具体的毛病——它给每个标签建一个子 tracker 时，用的是**写死的 0.001/0.001**：

  注释说「继承父级的价格表」，代码做的是「给所有模型定一个固定价」：

```java
    private CostTracker newTagTracker() {
        CostTracker sub = new CostTracker();
        // Inherit the price table from the parent so costFor() works.
        CostTracker.Summary s = tracker.summary();
        for (String model : s.byModel().keySet()) {
            // We don't have direct access to the price table; use a sentinel
            // by setting prices to the model's existing cost-per-token ratio.
            // In practice, callers should configure the same prices on both.
            sub.setPrice(model, 0.001, 0.001);
        }
        return sub;
    }
```

**它算出来的按标签成本，是按 0.001/0.001 算的，不是按真实单价算的。**

- **仓里还有第二套价格系统。** `org.aethercode.models.Pricing` 用的是**每百万 token** 的单位，还带一个缓存 token 的折扣项（`cachedPerMTokensUsd`）。它的 javadoc 写的是 `cost = (tokensIn/1e6) × input + (tokensOut/1e6) × output + (cachedIn/1e6) × cached`，**但实现不是这么算的**：`Pricing.costUsd` 先把缓存量夹到 `tokensIn` 以内，再算 `nonCached = tokensIn - cached`，**输入项用的是 `nonCached` 而不是 `tokensIn`**——命中缓存的 token 按缓存价走，不重复计入输入价。这一套比 `CostTracker` 完整得多（多了缓存维度），但**它挂在 `ModelRegistry` 上，而 `ModelRegistry` 在生产代码里没有构造点**。两套系统，单位不同，一套在跑一套不在跑。

### 4.5 照实说：三处「类在，机制没接上」

这一节是本文最该被记住的部分。三处都不是「还没写」，是**写好了、接好了、但没有数据流过来**。**其中第一处已经接上了**——写在这里，是因为它演示了一类很难自己发现的错误。

**第一处：`MetricsCollector` 的美元计数器曾经永远是 0，现在有数据了。**

`costUsd` 字段是有的，`addCostUsd` 方法是有的，测试也是有的。但在**接上之前**，生产代码里没有任何一处调用 `addCostUsd`——只有测试文件在调它。也就是说 `getMetrics` 返回的 `costUsd` 快照项，**那时候永远是 0.0**。

上一篇文章把这个字段写成了「外加一个累计的 `costUsd`」——**这句话在字段层面是对的，在生产行为上是错的**。这里更正。

现在记 token 的那个点上同时算钱：

```java
                                    metricsCollector.addTokens(u.inputTokens(), u.outputTokens());
                                    // R419: the metrics collector had a
                                    // costUsd counter that NOTHING ever
                                    // wrote to — addCostUsd had zero
                                    // production call sites, so the
                                    // "cost" the UI showed was a hard
                                    // 0.00 no matter what the run cost.
                                    // Compute it from the same price
                                    // table CostTracker uses.
                                    if (costTracker != null) {
                                        try {
                                            String modelId = effectiveChatClient.modelId();
                                            metricsCollector.addCostUsd(costTracker.costFor(
                                                    modelId, u.inputTokens(), u.outputTokens()));
                                        } catch (Throwable ignore) {
                                            // pricing must never break the stream.
                                        }
                                    }
```

单发子 agent 走的是另一条路——它直接调 chat client，`StreamEvent.Usage` 没人接收，所以那些 token 与美元曾经整个丢掉。现在由引擎侧统一报回：

```java
    @Override
    public void recordSubagentUsage(int inputTokens, int outputTokens) {
        if (inputTokens <= 0 && outputTokens <= 0) return;
        if (metrics != null) {
            metrics.addTokens(inputTokens, outputTokens);
        }
```

**这一处的教训和 3.7 那个兜底档是同一种**：不是「没写」，是「写好了但没有数据流过来」。区别只在于——`addCostUsd` 这次是**一个计数器从来没人写**，现在写它的地方就在记 token 的同一个点上；而下面第二处那个 per-job 计数器（`SubagentRegistry` 的）到现在**仍然没人写**。

**第二处：子智能体的 token 计数器永远是 0。**

`SubagentRegistry` 里有一个 `SubagentJob.tokensUsed` 字段、一个 `addTokens(jobId, delta)` 方法，`AgentMetric` 里还有一个按 agent 汇总的 `tokensTotal`。**javadoc 说「worker 线程在每次 LLM token 到达时调用它」。**

翻遍 `src/main`，`addTokens` 的调用点是**零**。唯一写 `tokensUsed` 的地方就是它自己。

那唯一的写入者本该是谁？子智能体的启动器 `AgentTool`：

```java
            String jobId = SubagentRegistry.instance().register(
                    child.id(), prompt, registryRoleLabel, sessionId);
```

它调的是四参数重载，而四参数重载把 token 预算直接写成 0：

```java
    public synchronized String register(String taskId, String prompt, String role, String sessionId) {
        return register(taskId, prompt, role, sessionId, 0L);
    }
```

连起来的后果有三条：

1. `tokensUsed` 恒为 0 → 按 agent 汇总的 `tokensTotal` 恒为 0 → 桌面上那张子智能体看板的「tokens」列**永远是 0**（那个面板确实在跑，每 1.5 秒轮询一次 `subagentDashboard`）。
2. **每个子智能体的 token 预算闸门永远不会触发。** `addTokens` 里那段「超过预算就中断 worker 并标记失败」的逻辑，因为上游没有写入点，是一段**永远走不到的死代码**。
3. 唯一会写 `tokensUsed` 的地方，就是这个没人调的方法自己：

```java
    public synchronized void addTokens(String jobId, long delta) {
        if (jobId == null || delta <= 0) return;
        SubagentJob j = running.get(jobId);
        if (j == null) return;  // already finished; drop
        j.tokensUsed += delta;
```

**这一条仍然成立，但它旁边有一条刚接上的线，别混为一谈。** 单发子 agent（`AgentTool.callSingleShot`）是直接调 chat client 的，它发出的 `StreamEvent.Usage` 过去没人接收，那些 token 与美元整个丢掉；现在由引擎侧通过 `AetherCodeEngine.recordSubagentUsage` 统一报回——**写的是引擎级的 `MetricsCollector`**，不是 registry 里这个 per-job 计数器。

也就是说：**引擎级的总数现在看得到单发子 agent 的用量了，按子智能体分列的那一列还是 0。** 上面三条后果里的第 1 条（看板的「tokens」列永远是 0）依然成立。

**而这一处旁边还有一条——它不是第四处「机制没接上」，是另一种病：接上了，但两处不同步。**

它只在**换过模型之后**才出现。链条是四步，每一步都核过：

1. 换模型走 `AetherCodeMethods.switchProvider`，它调 `engine.setChatClient(newClient)`。这个 setter **只推给 `queryEngine`**——父轮确实换成了新模型；
2. `streamingToolExecutor` 里的那个 client **没跟着换**。它是在 `AetherCodeEngine` 的构造器里 `withChatClient(this.chatClient)` 设的，之后再没被推过；
3. 单发子 agent 用的正是这个旧 client——`AgentTool` 从 `ctx.extra("chat_client")` 里取，而那个 extra 正是执行器放进去的；
4. 于是**旧模型真的被调用了**。但用量报回引擎时，`recordSubagentUsage` 取的是**引擎当前那个 client 的 `modelId()`**——新模型。

⇒ **旧模型烧的钱，按新模型的单价记。**

错位就在第 2 步和第 4 步之间：**执行读的是构造器留下的快照，计价读的是引擎的当前字段。** 这两个本来是同一个对象，只是换模型的时候只有一个被更新了。

⇒ 顺着这条链还能看出一件事：**换模型只换了一半。** 父轮的模型换了、计价对了；单发子 agent 的模型没换，计价却跟着换了。**一个 setter，两种后果。**

**上面这四步描述的是我们改之前的状态。** 现在 `setChatClient` 也会把新 client 推给 `streamingToolExecutor`（提交 `b6108c1a`），和 `swapPolicy` / `setPermissionMode` 推 `setPolicy` 是同一个形状：**一个 setter 有几个持有者，就得推几处。** 回归用例是 `AetherCodeEngineChatClientSwapR419dTest`。

**但修法本身还差一步，而这步的形状很眼熟。** `StreamingToolExecutor` 里那个字段仍然**不是 `volatile`**：

```java
    /** optional ChatClient so tools like {@code AgentTool} can
     *  spawn subagents from inside the engine path. Set by
     *  {@code AetherCodeEngine}; null in unit-test contexts. */
    private org.aethercode.core.llm.ChatClient chatClient;
```

写它的是换模型那条路（一次 RPC 请求），读它的是工具派发那条路——`buildExtras` 每次工具调用现取，塞进 `ctx.extra("chat_client")`。daemon 是 Javalin + Jetty，**每个请求跑在自己的工作线程上**；而「先换模型、再发起下一轮查询」这个先后是**客户端**保证的——客户端在另一个进程里，**跨进程的时序不构成 Java 内存模型意义上的 happens-before 边** ⇒ 严格按 JMM，**不保证**下一次工具调用就能看到新 client。**如果两次请求恰好落在同一个工作线程上，那它是可见的——但那是调度的巧合，不是保证。**

眼熟在哪？同一个类里，`policy` 字段的 javadoc 原话是：

> the permission policy is now a mutable volatile reference instead of a final field. … Volatile gives us per-update visibility without locks; the executor reads `this.policy` on every call, so a concurrent setPolicy() is observed by the very next tool call.

**那正是同一个形状**——运行期改写、每次调用都读。当年给 `policy` 加了 `volatile`，这次换 client 没加。**同一个类里同一种约束，一个字段遵守了，另一个没有。**

⇒ 这条链完整地教了两件事：**一个 setter 要推几处，取决于它有几个持有者；而推过去了，还得保证另一个线程真的看得到。** 前一件是接线问题，后一件是内存模型问题——**后者不会让任何单线程的测试变红**，因为在一条线程上它永远是对的。

**第三处：`TaskStats` / `StatsHistory` / `SessionSummary` 整条链是休眠的。**

上一篇已经说了这条，这里补上判定依据。`org.aethercode.tasks.TaskStats` 是一个 record，字段 `total` / `pending` / `running` / `completed` / `failed` / `killed` / `rootTasks` / `oldestPendingAgeMs`，配了 `from(registry)` / `from(collection)` / `merge(list)` 三个静态工厂和 `summary()` 格式化方法。`StatsHistory` 是 20 个样本的滚动历史。`SessionSummary` 是给状态栏准备的一行摘要。

判定依据是**构造点**：在 `src/main` 下，除了它们自己的定义和彼此之间的引用（`SessionSummary` 用到 `TaskStats` 和 `StatsHistory`），**再无任何一处引用它们**。对应的测试文件倒是齐全（`TaskStatsTest`、`StatsHistoryTest`、`SessionSummaryTest`）——但测试只证明类能工作，不证明它在跑。

注意别看错：`aethercode-protocol` 里也有个叫 `SessionSummary` 的东西，那是 `SessionListResult` 里的一个嵌套 record，跟这条链没关系。

**所以「任务统计」这条链，在生产上是空的。** 界面上能看到任务进度，是因为**模型自己在 `todo_write` 里报的** done/total，不是引擎统计的。

**这一节最后还有一种形状，比上面三处更难发现——不是「没有数据流过来」，是「整条路根本跑不起来」。**

我们自己在 `AetherCodeEngine` 上踩过一次：构造器里 `attachSessionStore()` 排在 `streamingToolExecutor` 赋值之前，而它内部**第一条语句**就往那个还没建好的执行器上装 transcript resolver ⇒ 构造期空指针。修法不是加个 null 判断把那半段关掉，而是把「装 resolver」抽成独立一步 `installTranscriptResolver()`，在执行器建好之后补一次（幂等，构造器和后置路径都能调）。

这个缺陷的形状有两层，都值得记：

- **它只咬一条路径。** 构造器里 `attachSessionStore()` 挂在 `if (sessionStore != null)` 之下 ⇒ **不带 session store 建引擎的入口全都不受影响**，只有带 store 的那条路不可用。而且这条路的失败形态**不是降级，是直接抛**——`attachSessionStore()` 外层的 catch 只兜 `IOException`，空指针不被它接住 ⇒ 构造直接失败。
- **它躲过了自己的验收。** 那一轮的验收只跑了 `*R419Test` 这一个过滤器 ⇒ **另外五个同模块的测试类一直红着没人看**（它们恰好都带 session store 建引擎）。修完之后，那五个类一起转绿。

⇒ 所以「有没有接上」这个判定，光找写入点不够，还得看**它在哪些路径上真的能跑通**；而「验收过了」这个结论，还得看**验收的过滤器有没有把同模块的其它测试排除在外**。这两条都不是看代码看出来的，是被自己的测试教会的。

### 4.6 桌面端把数画出来了，但这一层曾经整段是错的

桌面端确实有面板：`TokenUsage` 显示 token 和钱，`TraceList` 显示跨度树，`SubagentDashboard` 显示按 agent 的统计。三者都在跑。

这一节最值得记的不是「现在还差什么」，而是**这一层曾经整段是错的**——而它错的方式比它错的范围更值得记：**桌面端是照着自己想象的形状在画，而守护进程答的形状是另一套。**

**第一张脸是传输。** 桌面端那一整层 `rpc/` 早期把请求发到 `POST /api/rpc`——**那个端点在任何配置下都不存在**（没有开发代理，Rust 壳里也没有 HTTP 服务）⇒ **每一次调用在生产里都失败**，而桌面端自己的端到端用例全绿，因为它们打的是进程内那个 mock。**现在传输改走 Tauri IPC**：渲染进程 → `invoke('rpc_call')` → Rust → WebSocket → 守护进程；`POST /api/rpc` 只剩 mock 注入自己的取数函数时才会走的那条私有路径。

**第二张脸是参数名。** 守护进程那边收的是 `sessionId`，前端发的是 `{ id }` ⇒ 后端永远走兜底分支，返回**当前活动会话**的数字——**查别的会话会安静地返回这个会话的账**。现在前端发的就是 `{ sessionId }`：

```typescript
export function useSessionTokens(id: string | null): UseQueryResult<SessionTokens> {
  const client = useRpc();
  const sessionId = id;
  return useQuery({
    queryKey: qkeys.sessionTokens(id),
    queryFn: () => client.call<SessionTokens>('session/tokens', { sessionId }),
    enabled: !!id && !!sessionId,
    refetchInterval: 5_000,
  });
}
```

**第三张脸是字段名。** 后端返回 `input` / `output` / `total` / `costUsd`，前端的类型曾经声明成 `tokensIn` / `tokensOut` / `totalTokens` ⇒ 取到的 token 是 `undefined`，面板落到兜底分支。现在类型与守护进程对齐，取数与兜底是这样写的：

```typescript
  const total = (input ?? 0) + (output ?? 0) || tokensQ.data?.total || metrics?.totalTokens;
  const cost = tokensQ.data?.costUsd ?? metrics?.costUsd;
```

后端那一侧从头到尾没改过，它答的形状一直是这个：

```java
    public Object sessionTokens(Object params) {
        Map<String, Object> p = asMap(params);
        String sessionId = p.get("sessionId") instanceof String s && !s.isBlank()
                ? s
                : (engine == null ? "" : engine.appState().sessionId());
        var tracker = engine == null ? null : engine.costTracker();
        if (tracker == null) {
            return Map.of("ok", false, "error", "no cost tracker wired");
        }
        var s = tracker.sessionSummary(sessionId);
```

⇒ ★ **三张脸合起来是一句话：形状活在两个语言之间，而没有任何一个编译器管它。** 前端是 TypeScript，后端是 Java，**跨语言的契约没有编译器** ⇒「字段对不上」不会让任何东西变红，只会让面板安静地显示错账。修法不是「再加一个空判断」，是把形状**钉**下来：桌面端那份类型逐字段对着守护进程的返回值写，旁边再放一道跨语言的形状门禁，把「守护进程从不发的字段」写成**必须不出现**的断言。

顺带一提，TUI 那边一直是对的——`/tokens` 命令发的就是 `session/tokens`，`formatSessionTokens` 读的也是 `input` / `output` / `total` / `costUsd`。**桌面对着 TUI 抄了 RPC 名，却没抄字段名。**

**今天还剩下什么？** 会话级拿不到的时候，`input` / `output` 落回进程级的 `metrics`，`cost` 也落回进程级的 `metrics?.costUsd` ⇒ **两边一起回落，口径仍然自洽**。`total` 的兜底链最后一环是进程级的 `metrics?.totalTokens`，但它前面还压着会话级的两数相加，所以**只有会话级一个数都拿不到时才会露出来**。⇒ 这已经不是 3.9 说的那种「**口径混用**」——那种混用（token 取进程级、钱取会话级，**同一个面板的一行里两个口径**）今天已经没了；现在剩下的是「**兜底排在最后是对的，但兜底那一项属于哪一层要写清楚**」——今天的读数要么整行会话级、要么整行进程级，**没有半行半行的**。

**还有一个更隐蔽的洞，而它证明「删掉」比「留着」好。** 面板曾经订阅过一个守护进程**从不发**的事件：那段代码订阅 `usage`，注释说「守护进程每次模型调用发一个」。守护进程实际发的事件类型是 `run_start` / `text_delta` / `tool_use_start` / `tool_result` / `tool_output_delta` / `run_end` / `side_note` / `sub_task_start` / `sub_task_end` 这九个——**没有 `usage`**；引擎里的用量事件是**旁路**的（引擎自己拿去记账，不转发给消费者）。所以那条「在两次轮询之间实时跳动」的路径是死的，面板只靠 5 秒轮询更新。**现在那段订阅已经删掉了**，组件的注释里留着它为什么该删：守护进程根本不发这种通知，订阅永远不会触发。⇒ ★ **一个永不触发的订阅比没有订阅更坏**：它让人以为面板是实时的，而它是每 5 秒轮询一次——**「看起来实时」和「真的是实时」之间，差一个没人点破的假设**。

**状态栏的预算条曾经恒为 $0，现在跟真实的钱走。** 桌面端的 `refreshMetrics` 是这样算的：

```typescript
        const mCost = (m as { costUsd?: number } | null | undefined)?.costUsd;
        const mIn = (m as { inputTokens?: number } | null | undefined)?.inputTokens ?? 0;
        const mOut = (m as { outputTokens?: number } | null | undefined)?.outputTokens ?? 0;
        const est = (mCost != null && Number.isFinite(mCost))
          ? mCost
          : mIn * 0.000003 + mOut * 0.000015;
        set({ metrics: m, cumulativeCostUsd: est });
```

写得很小心：`costUsd` 缺失或者不是有限数，就退回一个启发式单价。这段代码本身没错——错在它上游那个 `costUsd` 计数器**那时候永远是 0.0**（4.5 第一处已经接上，现在是真数）。

0.0 也是有限数，所以那时 `est` 一直取 `mCost`；而 `mCost` 一直是 0，**预算条上就一直显示 $0.00**，那条本该兜底的启发式分支一次也执行不到。**一个「缺失」被伪装成了「零」**，于是下游所有的兜底逻辑全部失效。

现在 `costUsd` 真的有数了（见 4.5 第一处），`est` 取到的就是这一轮真实的钱，预算条跟着动起来。那条启发式分支仍然不会执行——但这次它是**对的**：有数就用数，不用猜。

### 4.7 「我们比单 agent 贵多少」现在答不出来

现在把前面的事实串起来，走一遍这个我们最想回答的问题。

**第一步：单 agent 一次会话花了多少？**

`session/tokens` RPC 给得出来（会话级、模型级、有美元）。但：
- **参数名曾经对不上**（前端发 `{ id }`、后端读 `sessionId`）⇒ 查别的会话会安静地返回活动会话的账；**这一条已经修掉了**（4.6）；
- 未知模型的价格查不到 → 落到 `"default"` 那一档的兜底价上，是**估算价**而不是真实报价；
- 估算出来的 token 和实测 token 混在一起，无法分辨。

所以第一个答案是「**大致对，但口径不明**」。

**第二步：多 agent 那部分花了多少？**

答不出来。理由是三条独立的：

1. **子智能体的 token 恒为 0**（4.5 第二处）。桌面端子智能体看板上的 `tokensTotal` 恒为 0，这个 0 **不是「没花」，是「没记」**——两者在界面上长得一模一样。
2. **子智能体没有独立的美元账。** 子智能体的模型调用走的是它自己的 `ChatClient`；如果它嵌在同一个引擎里，用的是同一个 `CostTracker`，那它和父调用的 token 会加到**同一个会话桶**里，**无法分开**。如果它是独立引擎（下面会说），那它有**自己的** `CostTracker`，两边的账根本不相通。
3. **跨度树上没有钱。** 就算能拿到树，树上也没有 token 字段，所以「父调用 vs 子调用」这个最核心的比较做不出来。

**第三步：贵的到底是协调还是干活？**

答不出来。这需要论文 *Scaling Agent Systems* 里那一档的测量——协调开销（消息数、消息 token）、错误放大（追踪级 vs 任务级）、效率（成功数归一化后的相对轮数）。**这些量一个都不在树上。**

**第四步：换一个模型会不会更便宜？**

答不出来。`CostTracker` 按模型分桶了，所以「哪个模型最烧」能问；但「模型 A 和模型 B 谁更划算」需要**成功率一起看**，而成功率这一侧我们连 per-agent 的都没有。

**所以完整答案是：现在这道题的四步，每一步都断在不同的位置。** 这不是一个 bug，是一串缺口的叠加。

### 4.8 顺带说清楚一件容易被误会的事：多智能体在仓里是哪种形态

仓里确实有一个叫 `SwarmCoordinator` 的类，它的 `spawn` 方法**给每个队友造一个全新的引擎**：

```java
    public String spawn(List<Tool> tools) {
        String id = "teammate-" + UUID.randomUUID().toString().substring(0, 8);
        AetherCodeEngine engine = AetherCodeEngine.builder()
                .tools(tools == null ? java.util.List.of() : tools)
                .build();
        teammates.put(id, engine);
        LOG.info("spawned teammate {}", id);
        return id;
    }
```

**每个引擎有自己的 `MetricsCollector`、自己的 `TraceRecorder`、自己的 `CostTracker`。** 这在实现上很干净——队友之间完全隔离，一个队友崩了不影响另一个。

但它有一个直接后果：**整个群体的账是 N 个互不相通的账本。** 要回答「这 swarm 花了多少」，得把 N 个引擎的 tracker 加起来，而它们之间没有任何共同的归属键。

而且这个类**不在生产路径上**——它在 `aethercode-bridge` 模块里，而全仓**一个 `SwarmCoordinator` 的构造点都没有**（连测试也没有）⇒ 那个模块唯一被生产代码碰到的是 `BridgeClient`（IntelliJ 插件的 `RemoteAgentService` 构造它），`SwarmCoordinator` 不在那条腿上。

**但仓里现在有第二种形态，而且它已经接上生产了。** `ensemble/run` 这个 RPC 让 N 个成员（2 到 5 个）对着同一个 prompt 各跑**一次真的模型调用**，再按策略合并答案——独立 / 投票 / 辩论 / 批评 / 混合（见任务拆分篇 4.6）。⇒ 它跟 `SwarmCoordinator` 是**两种完全不同的形态**：前者是**一个进程里 N 个各自独立的引擎**，后者是**一次集成跑 N 次模型调用**。⇒ 而它对本节这个问题（多 agent 花了多少）**依然答不了**——报告里有胜出者、每个成员的答案、以及崩掉的成员名单（`failedAgents`），**但没有每个成员的 token 或美元**。⇒ 更麻烦的是它**自己也没有规划器**：产品里没有任何东西把拆好的任务交给它，所以现在只能手写一个 prompt 打进去。

⇒ 于是这张图现在的样子是：**形态有两种、账两种都分不开**——`SwarmCoordinator` 那种是 N 个互不相通的账本，`ensemble/run` 这种连 per-agent 的账都没有。而主 agent 循环里那个 `spawn_agent` 是第三件事，它默认串行（见任务拆分篇 4.4），**同样没有独立的账**。

顺便交代一下**五个入口的可达性**，因为「类存在」和「生产在跑」必须分开：

| 入口 | 会不会构建引擎 | 依据 |
|---|---|---|
| `aethercode-cli` 的 `Main` | **会** | `Main.buildEngine()` 里 `AetherCodeEngine.builder()`，产物交给 `DaemonRunner.run(engine, ...)` |
| `aethercode-a2a` 的 `Main` | 不会 | 它是一个回声 demo，`A2AServer.echoHandler()`，全文没有引擎 |
| `aethercode-acp` 的 `Main` | 不会 | 全文没有引擎字样，只有一个 `NoopClient` |
| `aethercode-code` 的 `Main` | 不会 | 类注释自己写着「This class is a placeholder」 |
| `aethercode-talon` 的 `Main` | 不会 | 整个 talon 模块搜不到引擎、计数器、追踪、成本追踪的引用 |

**所以 `MetricsCollector` / `TraceRecorder` / `CostTracker` 这三样，在生产上只有一条入口链路：CLI 的守护进程。** 桌面端是通过连这个守护进程拿到数据的。

### 4.9 最小改动：先让那道题可回答

如果只能改一处让「多 agent 比单 agent 贵多少」变成可回答的问题，改哪里？

**答：让 `SubagentRegistry` 的 token 记账真的有数据流。**

理由是它是**最短路径上唯一一个已经有完整骨架、只差一个写入点的环节**：

- 字段有了：`SubagentJob.tokensUsed`、`AgentMetric.tokensTotal`；
- 汇总有了：`AgentMetric.mergeRunning` / `mergeFinished`；
- 消费面有了：桌面端子智能体看板已经在画 `tokensTotal`（每 1.5 秒轮询一次），`subagentDashboard` 这个 RPC 已经在生产上；
- **缺的只有一处写入**：`AgentTool` 启动后台 job 之后，没有把子智能体的 usage 喂回 `addTokens`。

补上之后，立刻能回答的是：「这次会话里，哪个子智能体烧了多少 token」。这已经是「多 agent 贵多少」的**第一块砖**。

然后是第二块、第三块，顺序也很重要：

1. **把美元从 `MetricsCollector` 里接出来。** **这条已经做掉了**——记 token 的那个点上同时算钱、写进计数器（见 4.5 第一处）。
2. **把 token 挂到跨度上。** `TraceRecorder.Span` 的 `attrs` 是开放的——根跨度加 `inputTokens` / `outputTokens` / `modelId`，工具跨度加 `durationMs` 之外的 token 字段。这样「哪一步贵」就从猜变成查。
3. **把价格表接上真实配置。** 让 `providers.yaml` 里的 `inputPer1k` / `outputPer1k` 在引擎启动时灌进 `CostTracker`，并且**把实际用的单价和调用一起记下来**（3.7）。
4. **区分实测与估算。** 给「按字符数/4 估的」加一个独立计数器或一个标志位，让成本数字带上可信度。
5. **（已修）修桌面端的参数名与字段名。** `{ id }` → `{ sessionId }`，`tokensIn` → `input`。这是十分钟的活，但它决定面板显示的是不是这个会话的账——**现在两端发的是同一个名字，类型也是守护进程那套字段名**（4.6）。

**注意这五件事有严格的依赖顺序**：第 1 件事依赖第 3 件事（单价得先是对的），第 5 件事依赖第 1 件事（否则会话级仍然是 0）。**先做第 1 件（接 token 写入点），它独立、见效最快、不依赖任何人。**

### 4.10 还没到位的

按重要性排：

1. **子智能体没有独立的美元账。** token 补上之后，还是只能回答「哪个子智能体烧了多少 token」——换算成钱要么靠 `CostTracker` 统一算（但归不到 agent 头上），要么在 `SubagentRegistry` 里再做一次归属（需要 `CostAttribution` 那套，而它现在没生产调用方，而且价格是写死的 0.001）。
2. **父子调用的 token 重复计入。** 子智能体的产出进了父 agent 的上下文，父的下一次调用会把这段再算一遍输入 token。**这是真实发生的成本，但要把它标成「重复」而不是「额外开销」**，否则「多 agent 贵多少」会被算高。现在没有任何机制做这个标注。
3. **模型调用不是跨度。** 树只有 `query` → `tool.*` 两层，模型调用完全不在树上。要做「哪一次推理最贵」，得先在 `QueryEngine` 那一层开跨度——而现在跨度是 RPC 层开的，这条路要重新设计（3.3 那条「跨度应该是引擎内的一等公民」）。
4. **缓存 token 没有维度。** `MetricsCollector` 只有 `cacheHits` / `cacheMisses` 两个**次数**计数器，没有「命中了多少 token」。`CostTracker` 的价格表里也没有缓存档。而 `org.aethercode.models.Pricing` 那套有——只是不在跑。
5. **跨度队列只有 256 条。** 长任务跑完，最早的那几轮就查不到了。保留期这个维度目前是隐式的。
6. **失败调用的钱没有单独记。** `toolErrors` 记了失败次数，但失败调用消耗的 token 和钱混在总量里，无法单独回答「失败率上升时多花了多少」。
7. **估算和实测混在一起，而且美元口径已经分叉。** 3.8 那条：token 侧两条路径写进同一个累加器；美元侧更糟——**估算那条路只写 `CostTracker`，不写 `metricsCollector.addCostUsd`** ⇒ 走了估算的轮次，看板美元不涨、`CostTracker` 的账涨，两个口径记的不是同一件事。**还有第三种分叉**（4.5）：换模型之后，**单发子 agent 用旧 client 执行、用新 modelId 计价** ⇒ 旧模型的钱按新模型的单价记。**这第三种分叉已经关了**——`setChatClient` 现在会把新 client 一起推给工具执行器；**但关得还不干净**：执行器里那个字段不是 `volatile`，跨线程不保证立刻可见（4.5）。
8. **（已修）最初那版论文笔记不可信。** 2.6 节那件事——我们最初入库的那版摘要和 PDF 对不上，而且那版摘要自己内部打架。**这篇摘要后来已按 PDF 重写**，旧版那批数已整体删除；**但这是可观测性问题在文档层的翻版**：如果连「我们引用了什么」都不可复算，那「这个数字从哪来」就更不可复算了。

> 第 8 条记的这件事本身**已经修好了**（摘要按 PDF 重写过），留在这里是因为它的**教训**还在：它说明「不可复算的数字」是同一个问题的文档层版本。

## 五、小结

Agent 的可观测性，**难点不在「记」，在「归属」**。

扁平计数器最便宜，但它回答不了「谁干的」；树形跨度能回答「为什么」，但树上没有钱就长不出成本分布；会话级聚合能回答「花了多少」，但它的分桶键是不可逆的架构决策——**当初不记，以后补不回来**。

论文那一侧已经把数字摆出来了：`Scaling Agent Systems` 用 260 种配置量出多 agent 的协调开销是单 agent 的 **1.6 到 6.2 倍**，并且给出了两个相差近一个数量级的错误放大率（任务级 1.1–1.3，追踪级 4–17）——**一个量结果，一个量过程，缺哪个就看不见哪一半**；`Beyond Task Completion` 则证明了成本是可以被独立复算的（三个金额同时对上小数点后四位），也证明了观测本身可能比被观测对象贵 15 倍。

我们这一侧的现实是：**三层观测都在，但三层的口径互不相同，而且有三处「机制在、数据不来」。** 其中美元计数器已经接上了（4.5 第一处）；子智能体的 per-job token 仍恒为 0，按标签归属那一整套仍然没有调用方。**再往后还有一条不是「没接上」而是「接歪了」的**（4.5）：换模型之后，单发子 agent 曾用旧 client 执行、用新 modelId 计价——**账上的钱和真实发生的事之间，隔着一层不会报错的错位。**这条已经修掉了，但它留给我们两个教训：**一个 setter 要推几处，取决于它有几个持有者**；**推过去了，还得保证另一个线程真的看得到**——后者是内存模型问题，**单线程的测试永远抓不到**。而且我们撞上了一条更普遍的教训——**最初那版论文笔记和 PDF 对不上**：一份成本数字如果不能被独立复算，它就不该被引用。这篇笔记后来已按 PDF 重写，旧版那批数已删掉，但教训留着。

所以下一步不是加更多计数器，是**先把归属这件事做对一次**：让每一次消耗在发生的当场就知道自己属于谁。

具体到我们剩下就是四件事，顺序不能乱：**先接上子智能体的 token 写入点**（独立、见效最快、面板已经在等这个数），再把 token 挂到跨度上，再区分实测与估算，最后修桌面端的字段名。美元那条虽然接上了，但它记的是 `CostTracker` 兜底档的**估算价**——要让这个数字准，还得把价格表接上真实配置（3.7 第 1 条）。

做完这几步，「我们的多 agent 比单 agent 贵多少」就有了第一版答案——**哪怕那个答案只是一个开始时很难看的数字。** 一个能复算的难看数字，比一个永远显示 $0.00 的漂亮面板有用得多。

## 本文引用的来源

| 结论 | 出处（可点击链接） |
|---|---|
| 260 种配置 = 4 个 benchmark × 45 + 2 个 benchmark × 40；六个 benchmark、五种架构、九个模型；交叉验证 R² = 0.373（换任务能力指标 0.413）；留出配置上选对最佳架构 87% | [arXiv:2512.08296 — Towards a Science of Scaling Agent Systems](https://arxiv.org/abs/2512.08296) |
| 多 agent 协调开销：独立式 58%、中心化 285%、去中心化 263%、混合 515%，即 1.6–6.2 倍 token 预算 | 同上 |
| 两种错误放大率：任务级 ≈ 1.1–1.3，追踪级单智能体 1.0 / 中心化 4.4 / 去中心化 7.8 / 混合 5.1 / 独立式 17.2 | 同上 |
| 效率指标 E_c：单智能体 0.466，多智能体 0.074（混合）–0.234（独立式），2–6 倍代价 | 同上 |
| 能力饱和：单智能体基线超过 45% 后多智能体收益递减（SWE-bench Verified 单智能体均值 0.522，全部 MAS 架构下降 2.1%–14.9%） | 同上 |
| 场景执行平均 $0.0621/次（19,644 输入 + 1,301 输出 token，183.5 秒）；S1 $0.0405 / S3 $0.0818；S1 输入 token 在 7,784–19,335 之间 | [arXiv:2512.12791 — Beyond Task Completion](https://arxiv.org/abs/2512.12791) |
| LLM-as-Judge $0.0593 / 14.7 秒；Agent-as-Judge $0.9572 / 913.4 秒；$0.9572 ÷ $0.0593 = 16.1×，913.4 ÷ 14.7 = 62.1× | 同上 |
| 三个金额可由 token 数 × $2.50/M 输入、$10/M 输出精确复算（$0.06212 / $0.05928 / $0.95724） | 同上 |
| GPT-4 序列规划 f1_chain 67.32 与图规划 f1_graph 52.47，差 14.85 个百分点 ≈ 15%；留出任务上 Qwen-2-7B+FT 为 62.37 / 48.72 | [arXiv:2410.07869 — WorFBench（仓内 PDF 为 v1）](https://arxiv.org/abs/2410.07869) |
| 工作流作为先验知识：ALFWorld 上 GPT-4 由 27.14 升至 40.71，未见任务由 28.36 升至 47.01 | 同上 |
| 41 个计数器、`costUsd` 累加器与 50 键快照的实现（**键名到符号的映射是 15 个**，见 4.2；**公开面清单里那一类是 48 个**，差额是单列出去的两个保真探针键） | AetherCode 仓 `org.aethercode.core.metrics.MetricsCollector` |
| 跨度结构、父跨度 ID、256 条有界队列 | AetherCode 仓 `org.aethercode.core.trace.TraceRecorder` |
| 价格表硬编码、`costFor` 先精确匹配再落 `"default"` 兜底档；`priceFor` 同样先精确匹配 | AetherCode 仓 `org.aethercode.core.cost.CostTracker` |
| 模型调用处同时写计数器与成本追踪；单发子 agent 的用量经 `AetherCodeEngine.recordSubagentUsage` 报回引擎 | AetherCode 仓 `org.aethercode.core.engine.QueryEngine` 与 `org.aethercode.sdk.AetherCodeEngine` |
| 换模型后单发子 agent 仍用旧 client 执行、用新 modelId 计价：`setChatClient` 只推给 `queryEngine`，`streamingToolExecutor` 的 client 停在构造器那一版；**已修**——`setChatClient` 现在也推给工具执行器，回归用例 `AetherCodeEngineChatClientSwapR419dTest`；**但工具执行器里那个 client 字段不是 `volatile`**，跨线程不保证立刻可见 | AetherCode 仓 `org.aethercode.sdk.AetherCodeEngine.setChatClient`、`org.aethercode.core.engine.StreamingToolExecutor.withChatClient`、`org.aethercode.core.engine.StreamingToolExecutor.buildExtras`、`org.aethercode.tools.task.AgentTool.callSingleShot` 与 `org.aethercode.protocol.methods.AetherCodeMethods.switchProvider` |
| 构造期接线顺序踩空指针 ⇒ 带 session store 建引擎的那条路整个不可用；修法是把「装 resolver」抽成幂等的独立一步 | AetherCode 仓 `org.aethercode.sdk.AetherCodeEngine.attachSessionStore`、`org.aethercode.sdk.AetherCodeEngine.installTranscriptResolver`、`org.aethercode.core.engine.StreamingToolExecutor.withSessionTranscriptResolver`，回归用例 `AetherCodeEngineSessionStoreWiringR419cTest`，以及同一模块里此前一直红的 `AetherCodeEngineR178Test`、`AetherCodeEngineR398Test`、`AetherCodeEngineCheckpointR403Test`、`AetherCodeEngineVerdictR412Test`、`SessionManagerR151Test` |
| 子智能体 token 字段与 `addTokens` 无生产调用方 | AetherCode 仓 `org.aethercode.tools.task.SubagentRegistry` |
| 多智能体集成的五种策略、成员 2–5 与轮次 ≤3 的硬上限、判官的确定性解析（`[0,10]` 首个数字 / `PASS`·`FAIL`·`INCONCLUSIVE`）、解析不出来记 0 并说明、空回答抛错、四个策略共用的哨兵格式；报告里**没有 per-agent 的 token 或美元** | AetherCode 仓 `org.aethercode.orchestration.multiagent.EnsembleRpc`、`org.aethercode.orchestration.multiagent.ChatClientAgent`、`org.aethercode.orchestration.multiagent.IndependentStrategy`、`org.aethercode.protocol.methods.EnsembleRunner` |
| 桌面端 `session/tokens` 的参数名与字段名曾经不一致（两端现在都是 `sessionId` 与 `input` / `output` / `total`）、面板与状态栏的取数路径；桌面端那一层 `rpc/` 早期的传输端点根本不存在 | AetherCode 仓 `aethercode-desktop` 的 `TokenUsage.tsx`、`rpc/queries.ts`、`rpc/types.ts`、`rpc/client.ts` |
