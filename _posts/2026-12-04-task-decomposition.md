---
layout: article
title: "[AetherCode] 复杂任务拆分：拆成什么，比拆多快更难"
date: 2026-12-04 17:30:00 +0800
tags: [任务拆分, 智能体工程, 工程方法]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：复杂任务拆分不是「把一件事切成几件」那么薄。在 agent 里它承担的是一件很具体的事：**让模型在一个自己看不见全貌的上下文里，持续做出一连串「先做哪件」的决策。**
>
> 读完你会拿到三样东西。一是**复杂任务拆分真正要解决的难题**——「拆」是一个决策而不是一次调用；拆错了比不拆更贵；拆得再对、执行不了也没用；子任务的边界是模糊的；依赖关系比任务列表更难；以及最难的一层——**拆得对不对，你看不见**。二是**现在有哪九条技术路线**（层级任务森林、依赖图加模型分档、任务级与结构级并行、有界目标栈、递归分解加自评估、自组织的智能体团队、自适应分解、语义分解加可改写的工作流、把验收条件写进分解本身），每条能解决什么、代价是什么，以及**为什么八条停在「还没解决怎么知道拆对了」这一步、唯一往前挪了半步的那条又是怎么挪的**。三是**AetherCode 的实现**：我们把「拆」交给模型、把「控」留在引擎（软阈值、升级问人、并发限流、后台 job 生命周期），以及我们为此付过的真实代价——**仓里有三套完整的拆分器，一套都没在跑**（子智能体的递归深度上限曾经也在这份清单里，如今已经接上了，见 4.3）。
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

## 一、复杂任务拆分要解决的是哪几类难题

### 1.1 「拆」是一个决策，不是一次调用

拆分的最终产物看起来像一份任务列表。但任务列表只是**结果**，不是**过程**。

真正的过程是：模型在第 k 步看到「还剩 3 件事没做」，然后决定「先做哪一件、要不要再往下拆一层、这一件要不要交给别人」。这个决策每一步都在做，而且每一步的输入都只有**局部信息** —— 模型看不到全局计划的全貌，除非它自己把计划重新写一遍。

这就是为什么「给模型一个 `todo_write` 工具」不等于「实现了任务拆分」。工具只提供了**表达**拆分的能力；真正难的是**在局部视野下持续做出正确的拆分决策**。

### 1.2 拆错了，比不拆更贵

不拆的代价是明确的：上下文塞满、工具调用撞上限、任务做一半。

拆错的代价是**隐性的**，而且往往更大：

- **多了一层协调成本**。每个子任务都有自己的启动、收尾、状态汇报。
- **切错了边界**。把一个本来该原子完成的事切成三份，中间状态要跨子任务传递 —— 而模型的上下文里，「上一件事做到哪了」恰恰是最容易丢的信息。
- **切得太细**。子任务数量膨胀，模型在「标记 in_progress / completed」上花掉的 token 比干活还多。
- **切得太粗**。名义上拆了，实际上还是那个大任务，只是换了个名字。

**拆分是有损操作**，而它的损失和记忆压缩一样 —— 不在当场显现，在下游显现。

### 1.3 拆得再对，执行不了也没用

一份完美的计划，如果执行侧接不住，整个拆分就是空转。

执行侧接不住的情形很具体：

- **没有并发能力**。模型一次发 5 个子任务，引擎串行跑，延迟是并行的 5 倍。
- **没有依赖表达能力**。模型知道「B 要等 A」，但引擎不知道，于是 B 提前跑了，拿到的是过期状态。
- **没有失败回退**。第 3 个子任务失败，前两个的结果留在上下文里，模型不知道该重试还是该重来。
- **没有隔离**。子任务失败了，把主上下文也带崩了。

**拆分与执行是一对**：拆得再细，执行侧跟不上，净效果是负的。

### 1.4 子任务的边界是模糊的

「把一个任务拆成子任务」听起来很自然，实际上边界判定是整件事里最主观的一步。

「给这个模块补测试」——是一个子任务，还是三个（写测试、跑测试、修失败）？「实现这个接口」——要拆成「设计」「编码」「自测」吗？拆得太粗，模型在子任务里还是会跑偏；拆得太细，子任务之间的依赖开始变成隐式的。

而且**边界会漂移**：模型在执行过程中发现原来的划分不对，就得重划。重划一次是能力，重划五次是拆分机制本身有问题。

### 1.5 依赖关系比任务列表更难

任务列表是**一维**的：第 1 项、第 2 项、第 3 项。依赖是**图**。

一旦依赖是图，立刻冒出一堆一维列表里不存在的问题：

- 哪些子任务**现在**可以开始？（拓扑序上的「就绪集」）
- 图里有没有**环**？（A 等 B、B 等 A —— 这是死锁）
- 哪些子任务其实**互不依赖**，可以并发？
- 一个子任务失败，**谁**该被阻塞？

模型用自然语言写「先做 A 再做 B」很容易，但引擎要把它变成可执行的东西，就得把依赖显式化 —— 而这一步恰恰是最容易丢的。

### 1.6 最难的一层：拆得对不对，你看不见

这是我们踩得最深的一层。

拆分质量的下降**没有任何症状**。模型拆得不好，任务照样一件件标成 completed，界面上的进度条照样一路走到 100%，没有任何一个计数器会变红。

这和记忆压缩那篇里的「压缩压根没触发过」是同一类问题：**「它没做对」和「它不需要做对」在日志里长得一模一样。**

要判断拆得对不对，你至少需要能回答：

- 拆出来的子任务，是不是真的各自独立可完成？
- 有没有子任务被拆得太粗（内部还需要再拆）？
- 有没有子任务被拆得太细（本身不值一次调度）？
- 依赖关系对不对？

这四个问题**没有一个**是「数一数有多少个子任务」能回答的。

### 1.7 小结

把这六条压成一句话：**复杂任务拆分的难点不在「切」，在「切完之后谁来兜底」。**

## 二、方案：现在有哪几条路

复杂任务拆分这几年的路线不少，但真正落到「怎么切、切完怎么跑」的其实不多。下面九条，按机制分组。

### 2.1 层级任务森林 + 完全并行

**AgentGroupChat-V2**（[arXiv:2506.15451](https://arxiv.org/abs/2506.15451)）把「分而治之」当成多智能体系统的**架构**，而不是一个提示词技巧。它的核心是一个**层级任务森林**（hierarchical task forest）结构：用户查询被分解成一棵树，每个节点可以再往下分解，节点之间声明依赖，独立的子树**完全并行**执行。

它还有第二个组件叫自适应协作引擎 —— 根据任务的性质动态挑选异构的 LLM 组合与交互模式。

论文的头条数字是：GSM8K **91.50%**、竞赛级 AIME **30.4%**、HumanEval pass@1 **79.20%**。

**但这三条都得打折读**，因为论文摘要自己把两个模型混在了一起：

- **GSM8K 的「超过最好基线 5.6 个百分点」**：91.50% 是 Llama-3.1-70B 的数，而同一格的最好基线是 Multi-Agent Debate Llama 的 90.82 —— 差 **0.68 个百分点**。5.6 这个数对应的是 **Qwen 行**（V2 87.41 − AutoGen 81.80 = 5.61）。**同模型比只差 0.68，跨模型比才有 5.6。**
- **AIME 的「接近翻倍」**：最好基线是 20.0，倍数是 **1.52 倍**；对 AutoGen 的 16.7 才是 1.82 倍。正文另一处还把 30.4% 这个 Llama 的数写成了 Qwen 的数（Qwen 的 AIME 是 21.4）。
- **MATH Level 5 的「高 11 个百分点以上」**：Llama 行是 +11.56（83.54 对 71.98），Qwen 行只有 +6.96（59.10 对 52.14）。

**真正值得抄的是它把「优势随难度递增」这件事分层说了**：MATH Level 5 上 Llama 行赢 11.56 个点，但 Level 3 上反而输给 AutoGen（84.07 对 88.05），Level 4 上也输给 AutoGen 与 Multi-Agent Debate。**「V2 全面领先」不成立**，成立的只是「难的那一档赢」。

而论文自己有一处结论比它的头条数字更有意思 —— Finding 3 说：**分而治之对常识题是净负担**。HellaSwag 上 V2 的 Qwen 行 70.3 不如直接调模型的 73.7；论文的解释是「把一眼能答对的问题拆成不必要的子任务，多智能体讨论还会把对的辩倒」。代码生成上是同一形态：**V2 的 pass@1 最高（79.20），pass@5 却被 ReAct 反超（80.91 对 87.66）** —— 首解质量好，探索能力反而差。

**能解决什么**：把「并行」建立在结构上，而不是靠模型碰巧同时发几个请求。
**代价**：一棵森林意味着一次分解要决定整棵树的形状；分解错了，错的是所有后代。而且**拆得越细越好只在难任务上成立**，简单任务上同一套机制是纯负担。

### 2.2 依赖图 + 模型分档

**RouteFlow**（[arXiv:2612.00386](https://arxiv.org/abs/2612.00386)，WoAIS '26 workshop）走的是另一条路：把任务分解成**依赖图**，然后**按子任务的计算类型**把每一个子任务分派给强 / 中 / 轻三种不同的 LLM，整个图作为无服务器工作流执行，独立子任务并行。

它的出发点是两个被普遍忽略的成本：

- **延迟**：独立子任务互相等着；
- **成本**：简单子任务被过度配置了一个昂贵的模型。

数字：并行把端到端延迟降了 **22%**；再加上模型分档，相对顺序执行加速到 **1.47×**，成本比并行基线低 **7–9%**。

（22% 是几何平均加速比口径 $1-1/1.28$；同一篇给出的中位延迟 156 s → 125 s 实际是 **20.0%** —— 同一句话里混了两个口径。1.47× 是 **P-Sonnet** 那一档；换成 P-DeepSeek 只有 1.34×，而它相对并行基线的加速 1.05× 置信区间跨 1，论文自己说路由收益「接近 run-to-run 波动，应读作初步结果」。）

**这篇论文有三个必须照实说的地方**：

1. **并行其实涨了成本。** 论文自己的小节标题就是 "Parallelism does not reduce cost"，并行相对顺序执行成本 **+5%**。摘要里只说了降延迟，没提这一条。原因是无服务器按「等待时长」计费 —— 所有 worker 同时启动、边等边计费，**计费的 Lambda 时间有 67% 花在等前驱**上。
2. **并行与分档没有多解出一道题。** 四个配置都只解出 100 题里的 **15–16** 题，**而且没有一道 hard 题被解出来**。B0（顺序 + 全用强模型）反而并列最高 16 题。
3. **降级到便宜模型不保证省钱。** light 档上，DeepSeek V4.1 Flash 每子任务 $0.0005，比 GPT-5.2 低 85%；但 **Claude Sonnet 4.5 是 $0.012，比 GPT-5.2 贵 3.5 倍** —— 它在这些子任务上生成的输出 token 约为 GPT-5.2 的 3.5 倍，单价还更高。

所以这篇的真正结论不是「并行更快更省」，而是「**并行更快，但更贵，而且并没有更准**」。当任务的成功率由别的东西决定时（这里是化学推理本身），加速买到的是**响应速度**，不是**能力**。

而它给出了一条值得直接抄进设计原则的话：**档位要按实测的每子任务成本绑定模型，不能按名声绑定。**

### 2.3 任务级并行 vs 结构级并行

**TIPEX**（[arXiv:2608.05791](https://arxiv.org/abs/2608.05791)，ICML 2026）把推理期并行建模成**两个层次的决策过程**，这个切分很值得记：

- **Replica Parallelism（副本并行）** —— 在**任务层面**探索多条完整的解路径；
- **Structural Parallelism（结构并行）** —— 在**单条解路径内部**，通过任务分解实现并发。

TIPEX 提供一个可控的执行框架，把两者统一在同一套执行语义下，支持系统地组合与比较不同并行策略。

GAIA 基准上的结论：**推理期并行能显著提升准确率并降低端到端延迟，代价是 token 消耗增加**（实测 token 是基线的 1.25×–2.60×）。更细的分析显示两种并行在不同任务复杂度上**互补** —— **中等难度**的任务从两者的协同中获益最多，而**过度激进的并行策略不一定带来更好的表现**。

**但论文那三句概括都有反例**，必须照实说：

1. **「三个难度级别上准确率都更高」不成立** —— 表 1 里有一族配置（FVES）在 **L1 / L2 / L3 全部低于基线**，另有若干配置与基线持平。
2. **「耗时降 15%–40%」只覆盖了 18 个单元里的 6 个** —— L1 只降 2.7%–12.8%，还有一个配置反而**慢 47.1%**；L3 的降幅全在 48%–71.8%，远超 40%。
3. **「OHG 的实际–Oracle 差距更小」只在 L1 成立** —— 按百分点差算，L2 与 L3 的多个配置上 RIG 的差距反而更小。而论文关于「实际 vs Oracle」的两处分析**根本没覆盖 FVES** —— 那恰恰是准确率低于基线最多的一族。

「过度并行更糟」这条，比「并行更快」有用得多。

### 2.4 有界目标栈 + 双视野验证

**VBL（Verify–Backtrack Loop）**（[arXiv:2610.41564](https://arxiv.org/abs/2610.41564)）处理的是**恢复**，不是分解本身。

论文的诊断很锋利：长程任务的核心难点不是轨迹长度，而是**恢复** —— 当前提缺失或早先的分解已经失效时，**换一个看似合理的动作很少有用**。ReAct 与后续的反思 / 自适应规划方法虽然支持局部纠正，但**恢复是以自由文本表达的，没有显式的控制状态把终端目标、当前目标和失败来源连起来**。

VBL 是一个**训练无关**的 ReAct 扩展：

- 把演进中的任务分解维护成一个**有界目标栈**（bounded goal stack）；
- 在三个时机做 readiness check：目标激活时、执行失败后、发生重大状态变化后；
- 每次检查**联合验证两个视野** —— 当前目标**是否对终端目标有贡献**，以及它**在当前状态下是否可行**；
- 配合**带类型的失败归因**，触发四种显式控制操作：**PUSH、POP、retry、BACKTRACKTO（回到父目标）**。

用 Qwen3.5-9B、GPT-4o、DeepSeek-V3.2 在 AppWorld、ALFWorld、ScienceWorld 上评测：每一个「模型 × 基准」组合上都优于 ReAct 与基于反思的控制。在最难的 AppWorld 上，任务成功率相对 ReAct 最多提升 **22.07 个百分点**（Qwen3.5-9B 在 AppWorld Challenge 上，8.63 → 30.70）。

**消融是最有说服力的一段**：去掉验证或去掉诊断中的**任意一个**都会退化，**24 个消融格里有 11 格直接掉到 ReAct 基线以下** —— 两个机制是互补的，不是冗余的。论文自己的总结是「**目标栈本身不是安全的新增件；只有两个模块都管着它，它才划算**」。

**但代价也是真的**：控制层要额外花 token。论文把执行器、`VERIFY`、`DIAGNOSE`、`SUMMARIZE` 的 token 统一计入后，每个 episode 一定更贵；「每解出一个任务的成本」则依环境而定 —— 难的两个 AppWorld split 上省了（804.8 → 620.2、2587.5 → 1460.9），ScienceWorld 上反而从 200.7 涨到 342.9，因为控制器开销跑得比成功率涨得快。

### 2.5 递归分解 + 学出来的自评估

**SERA（Self-Evaluating Recursive Agents）**（[arXiv:2610.04902](https://arxiv.org/abs/2610.04902)）解决的是递归式分解的一个具体痛点。

递归式 LM agent 把任务分解并委派给**同一策略的子实例**，形成一棵工作树。训练很难：**最终结果可验证，但自创的中间子任务数量众多且没有 ground truth**。既有做法是用 verifier 或 judge 给每个节点打分 —— 这在规模上很贵，而且**对分解质量是盲的**。

SERA 的做法是**把评估变成策略自己的一项学习能力**：

- 父节点在委派之前，先为每个子任务写一份**带权的成功标准 rubric**；
- 用一个**排序目标**（对照已验证的结果）训练 rubric 生成，让这些标准真正追踪子任务的成败；
- 另有一条**叶子覆盖信号**，为任务分解本身提供直接信用。

论文的中心发现很反直觉但很有说服力：**训练策略生成对齐的 rubric 才是增益的来源** —— 因为同一套权重既评估又执行，**学会评判子任务反而锐化了它解决子任务的能力**。

外部监督也随之减少：judge **只用来训练 rubric 生成器**，而求解是**对着 agent 自己的 rubric 分数**训练的 —— 而且这个自评分**比直接用 judge 更好**。

数字：TextCraft-Synth 与 TextWorld-Sync 上分别比强递归基线 RAO 高 **5.38** 与 **13.14** 分；推理时用 rubric 引导的树搜索在 TextWorld-Sync 上再加 **2.43** 分。

**这两个数要连着限定读**：「+5.38 / +13.14」是相对 **RAO**（递归 RL 基线）说的；相对同族最强的变体 **SERA w/o D**，SERA 在 TextWorld 上还高 +4.81（集中在 Hard +8.58、Extreme +17.43），但在 **TextCraft 上反而低 0.53** —— 也就是说「分解训练」这一项的收益**不是全方向兑现**。而那 +2.43 的推理期选择收益有个前提：**策略确实受过训练**；没训练过的策略上，同一套选择机制是 −0.22。

### 2.6 自组织的智能体团队

**Self-Organizing Agent Teams**（[arXiv:2609.22682](https://arxiv.org/abs/2609.22682)）把问题从「怎么分解」挪到了「**谁来做、团队怎么长**」：团队结构本身不是设计出来的，而是从协作过程里长出来的。

它的做法是**离线学一套策略库**：在少量题（15 道 AIME-2024 + 25 道 GPQA Diamond）上让智能体协作、反思，把「怎么一起想」固化成一组带阶段和角色的策略，然后**冻结**，原封不动搬到四个迁移基准上。

数字上，数学与物理套件的平均分 **66.7%**，相对最强成员高 **17.9** 个点，相对「把最强成员串行扮演每个角色」的 linearization 对照高 **8.0** 个点。

**但这篇有两个特别值得学的诚实之处**：

1. **它给出了一个可证伪的上界** —— routing oracle。团队解出的题里有一部分是任何单个成员都解不出来的，oracle 覆盖率（75.2% / 87.9%）就是那个上界。团队在数学侧超过了 oracle（66.7 对 59.0），但在知识与逻辑套件上**只有 72.8%，低于 oracle 的 79.6%** —— 团队造出了正确解，却没认出来。
2. **「造得出」与「认得出」是两个独立的瓶颈**。覆盖率比准确率高 8 个点，说明**选择器（证书格式 + 判官协议）是独立的一层工程**，不是「多想想」能解决的。

还有一条方法论：**可演示性**（demonstrability）—— 团队「造出正确推理」与「让人认出这份推理」之间的差距越大，协作的收益越大（Spearman ρ = 0.90，精确置换 p = 0.005）。

**而这篇对我们最直接的启示是**：它学的是「怎么一起想」，**不是「分成几块」**。论文明确说策略**不**指派问题专属子任务、不生成逐题分解。所以它和「任务分解 + 并行」是两条不同的路线，不能互相替代。

### 2.7 自适应分解

**MetaDecomp**（[arXiv:2611.33822](https://arxiv.org/abs/2611.33822)）走的是另一条路：分解策略本身被**当成程序性记忆来学**，而不是每次临场生成。

它的支点是一个很容易被读错的地方：**它学的不是「分解策略」，是「进度区分的粒度」与「状态之间的程序」两样东西**。外层循环从成功训练轨迹里**同时**学出①哪些字段的哪些取值值得区分（一个状态空间），②挂在状态对之间的转移 DAG（这一段进度具体怎么做）。真正吐出子任务列表的，仍然是测试期那个 LLM 规划器。

**而记忆的索引方式是「状态 → 状态」，不是「任务 → 任务」。** 这是它能跨实例迁移的原因，也是它和「缓存一份分解模板」这类做法的分界线。

数字上：ALFWorld 未见任务上 **94.5%**（Qwen3-8B）与 **86.3%**（4B），对上 MPO 的 90.3 / 79.9；ScienceWorld 上 57.1（8B）、69.5（9B）、82.1（27B）—— **「五组里四组最优」是真的，但输的那一组输在最强模型上**（27B 上 SkillOpt 85.5 > 82.1）。推理 token 在五个设置里**全都比 ReAct 与 AutoRefine 少**。

**但这篇最该带走的是它的代价那一栏。** 论文自己把「部分覆盖」叫作**低性能区**：在 **265 / 480 个任务（55%）** 上，能看见记忆的版本比看不见记忆的版本**低 3.02 个百分点**。原因是源方法匹配了早期操作、却把后续步骤与前置条件留在外面，于是规划被导向「不完整的续接」。

**负迁移不是意外，是复用机制的内在代价。** 而且记忆也不是越多越好 —— 全部 1,442 个存储的操作节点里，只有 **66.78%** 在测试期被复用至少一次。

**能解决什么**：把「怎么分解」从每次临场生成变成一次离线学习，之后靠检索复用。
**代价**：它同时买来了负迁移和遗忘 —— 论文的后向迁移（BWT）只有 +0.31，而 SkillOpt 是 +5.19。

### 2.8 语义分解 + 可改写的工作流

**Self-Evolving Agentic Workflows**（[arXiv:2611.01840](https://arxiv.org/abs/2611.01840)）把「分解」推进到了**可以自我改写**的那一步。

它把复杂交互任务拆成一棵**带显式适用条件**的子任务树，每个子任务挂一个**可直接执行的程序**，然后让 agent 拿执行反馈去**改写程序本身**。论文最值钱的一句批评在这里：**前人的做法（DSPy / AFlow / HyEvo 那一类）按接口与角色组织步骤，或生成与修订程序，但两边都把「这一步服务哪种情境」留成隐式** —— 把情境命名出来之后，「改一个节点而兄弟不动」才成为可能操作。

决策最终由三路执行器给出：**代码、拟合出来的机器学习模型、LLM 调用**。数字很硬：GLEE 的议价 / 谈判 / 说服三个环境，最终工作流里 **98–100% 的最终决策由代码给出**，局部决策均值 **0.118–0.198 ms**，而实测的 LLM 调用**以秒计且多数失败**。这条结论不依赖任何受控对比 —— 它是描述性的，测出来就是测出来。

**但这篇论文最有价值的东西在它的「保留还是回滚」这一步。** 候选工作流要经过 replay / held-out 记录 / 有限部署三选一的评估，通过才成为下一版，否则**回滚到上一版**。论文自己的措辞是「演化包含试验、撤销与修复 besides 增长」—— Table 2 里三个策略都在来回翻转：说服的低质量商品策略改了四次才收敛，议价的 Rubinstein responder 在 8 次迭代里被提拔和降级两次，plateau exit 死了两次又带着 guard 复活。

**没有回滚机制的自演化系统会把试验当成果留下来。** 这条对我们直接：如果我们哪天真做自演化，「改完验证一下」这一步必须**先有**，否则整件事退化成「改了就算」。

**而必须照实说的是：这篇没有回答「演化带来多少收益」。** 结论一节自己写着「需要受控对比才能量化」；正文那句「三个环境的 rating 都随工作流演化而上升」是**观察性描述**—— 附录明确说这些是观测点之间的变化，不是单次改动的受控估计。而且论文自己记录到的谈判最高观测值（2923.32）**比最终值 2761.67 还高**。**引用时不能写成「演化让 rating 涨了 X 点」。**

### 2.9 把验收条件写进分解本身

**GAD（Goal-Aware Dynamic Multi-Agent Collaboration）**（[arXiv:2610.39193](https://arxiv.org/abs/2610.39193)）是这批里唯一一篇**从诊断开始**的：它先花两次审计把长程 agent 的病找出来，再据此设计机制。

**第一次审计**跑在 Terminal-Bench 2 的 45 题子集上，193 条轨迹、4,842 个 agent 步，用一个独立裁判模型把每一步归到七种职责之一。两条结论：

- **验证与任务成功关联最强，却来得最晚。** 验证是所有「占比超过 10%」的职责里最小的一个，占 agent 输出**至多 14%**，且轨迹早期几乎不存在、在末尾才到峰值。按验证占比把轨迹三等分，通过率从最低组的 **36%** 升到最高组的 **74%**，而且**没有一条通过的轨迹跳过验证**。但验得更多也不够 —— 最高组里仍有约四分之一是失败的。
- **上下文里与当前职责相关的比例越来越低。** 轨迹前序步数从约 **5** 涨到约 **30**，而真正相关的只从 **1.4** 涨到 **3.0**；相关占比从 **33%** 降到 **14%**。每种职责都得在为别的职责生产的内容里翻找自己需要的东西。

**第二次审计**回答「那就分工好了」，结论是**分工不自动解决问题**：在同一批题上评了六种多 agent 范式，**偏轨率是单 agent 的 2–5 倍**（几乎所有偏轨步都是在重复已经试过的动作），**4%–30% 的交换消息对接收方无关**（压缩越激进的系统越高），**新被委派的 agent 头两步失败率最高可达后续步的 2.3 倍**。

GAD 的机制就建在这四条审计上。它的骨架是**增长执行图**（growing execution graph）：

- 每个节点存三样东西 —— **目标** $g_v$、**验收条件** $K_v$、**执行状态** $\sigma_v$（四态：READY / ACTIVE / WAITING / VERIFIED）；
- 分解由**正在执行的 agent 按需发起**，不依赖中心编排器、也不依赖事先定死的通信拓扑；
- 控制器只做**规则校验**：分解至少要引用一条先前执行步骤、依赖声明合法、符合资源上限、更新后的图无环 —— **全程不做额外模型推理**；
- 上下文按依赖构造：节点拿到的既有**自己声明的依赖的已验证结果**，也有**无依赖检索**补上的相关结果；
- 最后用**独立上下文的语义验收器**逐条检查验收条件，**必须逐条回应并引用支撑证据**，不通过就把反馈退回让节点继续修。

**这条最值得抄的是硬约束**：附录 C 的 worker 规则写得很死 —— **「任务很宽」不构成分解理由**，每次 `DECOMPOSE` 必须引用一条或多条先前本地证据步骤 ID，**没有引用的图扩张会被运行时拒绝**。还有一条更反直觉：**父节点绝不会因为子节点完成就变成已验证**，它必须自己再过一次验收检查。

**数字**（Terminal-Bench 2.1 的 89 题 + SWE-Bench Pro Hard-51 的 51 题，13 个基线，全部同执行预算）：

| 设置 | GAD | 对最强单 agent | 对最强 MAS 基线 |
|---|---|---|---|
| TB2.1 · Sonnet 4.6 | **71.9** | +14.6pp | +6.7pp |
| TB2.1 · Qwen3.7-Plus | **64.0** | +7.8pp | +6.7pp |
| Hard-51 · Sonnet 4.6 | **66.7** | +2.0pp | +23.6pp |
| Hard-51 · Qwen3.7-Plus | **33.3** | +1.9pp | +3.9pp |

消融是干净的：**去掉目标感知或去掉动态协作，四种设置全部掉分**。

**但这篇有三处必须照实说**：

1. **论文自己的结论把最大增益写小了。** 结论一节写「gains of up to 6.7 percentage points over the strongest baseline」，而正文 §5.2 与 Table 1 一致：四个设置对最强 MAS 基线是 **6.7 / 6.7 / 23.6 / 3.9 个百分点**。**引用「最大增益」必须用 23.6pp，不能用 6.7pp** —— 这是论文正文与结论句的直接冲突。
2. **「分解」这条机制的正面证据主要来自一个模型。** Qwen3.7-Plus 在 89 道 TB2.1 题里**只分解了 2 道**，分解的贡献自然被限制住了；论文自己也说分解只在 agent 主动请求时才改变任务结构。**分解机制用不上，等于没做。**
3. **最漂亮的成本对比有一个前提。** GAD 每题约 **50k token**，多 agent 基线在同样题上要 **105–170k**，长程 harness 要 **2.6M** —— 这个「加结构不加算力」的说法很动人。但同一张表里，**对单 agent 的那一行 GAD 是 58k、单 agent 基线是 57k**，即**在两方共同解出的题上 GAD 并不更便宜**。「与单 agent 持平」是量级结论，不是逐条更低。而且成本口径的前提是**按 agent 记账**（每个 agent 的每次调用都计入，含验收调用，再取共同解题的题比中位数）。

还有一条论文没说但数字自己说出来的：多 agent 设计**并不稳定优于单 agent**（TB2.1/Sonnet 的 Chain 58.4 高于表里绝大多数配置），**动态设计也不总优于固定拓扑**（LongHorizon-Harness 的 ReAct 后端 57.3 低于它自己的 Claude Code 后端 65.2）。

**能解决什么**：把「验收条件」变成**分解时就要写下来的东西**，而不是执行后才知道的既成事实。
**代价**：一个验收器、一套依赖引导的上下文构造、一份必须被引用的证据链 —— 三样都得有人维护。而且**证据门槛是有代价的**：门槛挡住了无谓分解，也挡住了「先拆了再说」的灵活。

### 2.10 这九条路线的共同终点

把它们并排放，会看到一件事：**每一条路线都在「分解之后」付出更大的代价，换取更细的控制粒度**。

- 任务森林用树的深度换依赖表达；
- 依赖图用图的边换并行度；
- 目标栈用栈的深度换可恢复性；
- 递归用无限的层数换上下文隔离；
- rubric 用一次额外的生成换评估质量；
- 副本并行用多份完整解换准确率上限；
- 自组织团队用一次离线搜索换一套协作策略；
- 程序性记忆用一次离线学习换一套可复用的分解；
- 增长执行图用一层验收条件加一份证据链，换「每个节点都能被独立判定」。

**但共同缺口也在这九条里收敛成了一个形状：没有一条能在拆的那一刻就告诉你「你拆错了」。**

最接近的两条只到了一半：SERA 学出的 rubric 判的是「这个子任务成没成」，判据要等**执行之后**才拿得到；Self-Organizing 的 routing oracle 判的是「这个答案是不是没人能独立做出」，判据要等**整棵树跑完之后**才拿得到。

**GAD 往前挪了半步，也只挪了半步。** 它把判据**前置到分解那一刻** —— 拆之前就得写下「这个节点做到什么算完」，而且每次分解必须引用一条真实执行过的步骤，否则运行时拒绝。这不是「拆完立刻知道对错」，验收器照样要等执行之后才给结论；它换来的是另一件事：**「拆得对不对」第一次变成了引擎能检查的东西。**

**这个区分值得单独记下来：判据可以在运行之前写下来，但判据的结论一定在运行之后才拿得到。** 前者决定这套系统能不能被审计、被复盘、被自动拒绝；后者才决定质量。

所以九条路线合起来仍然指向同一句话：**缺的不是更聪明的拆分器，是一条把「拆得对不对」变成可判定问题的路。**

## 三、关键设计考量

这一节是这篇的重心。十条，每条一个设计判断。

### 3.1 拆分的决策权归谁，是整件事的起点

三种做法：

1. **代码决定** —— 用规则、模板或启发式切分。确定、可测，但写不出通用规则。
2. **模型决定** —— 模型自己列清单、自己往下拆。灵活，但质量不可控、不可复现。
3. **学出来的** —— 分解策略被训练出来（SERA、MetaDecomp 这类）。

我们选了第 2 种。理由不是「模型更聪明」，而是**第 1 种写不出通用规则，而第 3 种需要训练管线**。

但第 2 种有一个必须认下来的代价：**决策权交出去了，质量判据也得跟着交出去** —— 不然你就是在让一个没人审计的组件决定任务怎么切。

### 3.2 分解的形状：树还是图

树好写、好画、好解释；图能表达真实的依赖。

真实的任务依赖既不是树也不是纯图 —— 它通常**近似树，但有跨枝的共享依赖**。这正是 TIPEX 要把「任务级」与「结构级」两种并行分开建模的原因，也是 AgentGroupChat-V2 用「任务森林」而不是「任务树」这个词的原因。

**代价落在执行侧**：图需要拓扑排序、需要环检测、需要「就绪集」的计算；树只需要深度优先。

### 3.3 上下文隔离：子任务该不该看见父上下文

两种极端：

- **完全继承** —— 子任务能看见父的一切。好处是不会「丢上下文」，坏处是子任务背着父的噪声干活。
- **完全隔离** —— 子任务从干净上下文开始。好处是干净，坏处是它得重新知道一遍必要的前提。

我们在 `spawn_agent` 的 `multi_step` 模式上选了**共享**（工具池、系统提示词、transcript 上下文都共享），而在默认的单次调用模式上接近**隔离**。

SERA 的路线给了第三个答案：**用 rubric 传递上下文**。父节点不需要把上下文塞给子节点，它只需要写清楚「这个子任务算成功是什么样」—— 那是几十个字，而不是几千个 token 的转述。

### 3.4 并行的代价是一笔明确的兑换

并行不是免费的。TIPEX 明确说了：推理期并行**显著提升准确率并降低端到端延迟，代价是 token 消耗增加**（实测 1.25×–2.60×）。

RouteFlow 更进一步，它把代价写进了小节标题：**并行并不降低成本**（并行相对顺序 +5% 成本）。而且它的原因不是「算力不够」—— **无服务器按等待时长计费，67% 的计费时间花在等前驱上**。这条对我们做本地并行同样成立：并行的成本不只是算力，还有「先启动者替后启动者垫付的等待」。

所以「要不要并行」这个问题，正确形式是：**我愿意用多少 token 换多少延迟？** 而不是「并行是不是更好」。

还有一条更反直觉的：**降级到便宜模型不保证省钱**。RouteFlow 的 light 档上，Claude Sonnet 4.5 因为生成的输出 token 更多、单价又更高，每子任务成本反而是 GPT-5.2 的 3.5 倍。**档位要按实测的每子任务成本绑定模型，不能按名声绑定。**

### 3.5 过度并行比不并行更糟

TIPEX 的结论值得单独抄下来：**过度激进的并行策略不一定带来更好的表现**，而且**中等难度**的任务才最适合两种并行的协同。

而它自己表 1 里那一族配置在三个难度上全部低于基线，说明「过度并行更糟」不是修辞 —— **有一族并行策略在所有难度上都比不并行差**。

这解释了为什么「让模型自己决定并行度」比「固定并行度」更靠谱，也解释了为什么**一刀切地全并行**是错的 —— 简单任务并行只是白烧 token，困难任务并行则会让每个分支都更弱。

### 3.6 失败的归因比失败的修复更重要

VBL 的双视野验证里，「当前目标是否对终端目标有贡献」这一条**不是关于执行的，是关于目标的**。

一个子任务失败了，可能是**执行错了**（换个动作重试），也可能是**这个子任务本身就不该做**（目标错了，该 BACKTRACKTO 父目标）。这两种错误的正确处置完全相反 —— 分错了，前者会无限重试，后者会一路错下去。

**没有失败归因的恢复机制，就是让模型用错误的工具去修正确的问题。**

VBL 的数据还说明了一件反直觉的事：**大多数卡壳是「缺一个前提」，不是「分解整个错了」**。`PUSH` 的 episode 触发率是 33.9%–93.5%，而 `BACKTRACKTO` 只有 4.0%–27.3%。所以实现时该优先投资「能不能提出一个具体的前提」，而不是「怎么聪明地回滚」。

### 3.7 恢复要有控制状态，不能只有自由文本

VBL 对既有方法的批评是这一整篇里最值钱的一句：恢复**被表达成自由文本**，**没有显式的控制状态**把终端目标、当前目标和失败来源连起来。

这说的是一个很具体的东西：模型说「我先试试别的做法」时，这句话**没有可执行的含义** —— 引擎不知道该重试当前目标、回退到父目标，还是把整个分解作废。自由文本的恢复只能碰运气。

「有界目标栈 + 四个显式控制操作 + 带类型的失败归因」这套东西，看起来朴素，但它是**把恢复从修辞变成状态机**。

而它的消融给出了这条路的**顺序要求**：24 个消融格里有 11 格掉到 ReAct 基线以下 —— **目标栈本身不是安全的新增件，只有两个模块都管着它，它才划算**。翻译成工程话：**别先上数据结构，再想谁来驱动它。**

### 3.8 分解质量需要被判据，而不只是被计数

这是我们目前最缺的一节，也是这九条路线共同的缺口。

能数出来的：拆了多少个子任务、子任务平均几步、失败率。
**数不出来的**：这些子任务是不是真的各自独立可完成、有没有该拆而没拆、有没有拆得过细。

正面处理这件事的有两条，方式正好相反：**SERA 在训练里学出判据，GAD 在运行时写下判据。**

SERA 让策略**学着写出与真实成败对齐的 rubric**，然后用这个 rubric 当作**推理时的选择器**。这是目前我见过的、把「拆得好不好」变成可优化目标的最好尝试。

GAD 则把判据**写进分解动作本身**：拆之前就要为每个子节点写下验收条件，分解还必须引用一条真实执行过的步骤，否则运行时拒绝。它的判据不是学出来的，是**当场写下来的**。

而它的副产品同样重要：**当同一套权重既评估又执行时，学会评判反而提升了执行。** 这暗示了一件我们还没验证的事 —— 如果我们给引擎装上「能评价子任务质量的判据」，也许不只是能发现问题，还能改进行为。

还有一条它的教训值得单独拎出来：**对齐 > 区分度**。论文试过加一个「让分数散开一点」的奖励，结果从 74.84 掉到 65.77 —— 分数有方差不等于分数对应真实成败。**任何「让模型给自己打分」的设计都别先想着让分数更好看。**

### 3.9 「造得出」与「认得出」是两个不同的瓶颈

这一条来自 Self-Organizing，是这批论文里最容易被漏掉、但对我们最贴身的一条。

它的知识与逻辑套件上，团队的**覆盖率 87.9%**（oracle 意义上，这些题至少有一个成员能独立解出），但**准确率只有 72.8%**，比线性对照只高 0.7 个点。**也就是说：团队造出了正确的解，但没认出来。**

这两个瓶颈需要完全不同的工程：

- 「造得出」靠分解策略、并行度、上下文隔离；
- 「认得出」靠**选择器** —— 结论的格式、判官协议、验证机制。

我们现在的 `spawn_agent` 恰好**只有前者，没有后者**：子智能体把一段文本交回来，主 agent 只能整段读，没有结构化的判据可以据此挑。

**所以「多派几个子智能体」不会自动提高质量 —— 如果认不出来的那些，全是白烧的 token。** 这也解释了为什么我们装上量具之后，第一件该量的不是「拆了多少」，而是「**跑了但没被采纳的有多少**」。

### 3.10 复用会负迁移，而记忆不是越多越好

这一条来自 MetaDecomp，是最容易被「学出来的分解听起来总是好事」这句话盖过去的一条。

它的实验里有一栏叫「低性能区」：**265 / 480 个任务（55%）上，能看见记忆的版本比看不见记忆的版本低 3.02 个百分点。** 机制很清楚：被复用的源方法匹配了早期操作，**却把后续步骤与前置条件留在外面**，于是规划被导向「不完整的续接」—— 看上去像是知道怎么办，实际上漏了关键一环。

**任何「把过去的做法存下来复用」的机制都要有这一条防御。** 我们现在还没有这样的机制，但等我们有了，这就是第一个要量的数：**复用了但没改善的比例**。

而存储量本身也不是目标：MetaDecomp 存了 1,442 个操作节点，只有 66.78% 在测试期被复用至少一次；某一类任务存了 53 个节点、只用了 11 个。**存量与利用率是两件事。** 同样，它的持续遗忘也是真实代价 —— 后向迁移只有 +0.31，因为「只吃完全成功的 episode」「新操作必须有执行证据」这类防御只防「错」，不防「忘」。

**这条对我们的直接含义是：当我们开始「复用拆好的东西」时，第一件该问的不是「能复用多少」，是「复用了但更差了的有多少」。**
## 四、AetherCode 的实现

整张图先摆出来 —— 这就是「模型拆、引擎控」的形状：

```mermaid
graph TD
  T["一个复杂任务"] -->|"模型决定怎么拆"| M["todo_write：全量清单 + subtasks[]"]
  T -->|"模型决定派给谁"| S["spawn_agent：单次调用 / multi_step / background"]
  M --> E["引擎层：控制怎么跑"]
  S --> E
  E --> C["StreamingToolExecutor：同一轮的多个工具并发跑"]
  E --> R["SubagentRegistry：后台 job 的生命周期"]
  E --> V["TodoRunController：软阈值 15，每次 bump +15"]
  V -->|"连撞 10 次"| U["升级问人"]
  S -->|"深度到顶就拒绝"| G["MAX_DEPTH = 2：再派一层就被挡住"]
```

**这张图里有两处值得先说。** 一是「引擎层」这一格里**没有「决定怎么拆」这一项** —— 拆分权完全在模型手上，引擎只负责在模型拆完之后收拾。二是最深那一层的 `MAX_DEPTH` 闸门曾经也是虚线（写了但没接上），现在它是真的实线（4.3 讲）。

这一节讲的全部是 **Java 侧**的实现（`aethercode` 下的各个 Maven 模块）。TypeScript 侧没有拆分、委派或计划引擎，只有视图 —— 这条界线的依据见 4.6 末。

### 4.1 我们把「拆」交给模型，把「控」留在引擎

这是我们最重要的一条设计决定，而且它是**写在提示词里，不是写在代码里**的。

`AetherCodeAgent.defaultSystemPromptFragment()` 会在每次会话开始时拼进系统提示词，其中有一段是这么写的：

```java
                # Working contract for multi-step tasks

                You are running inside an AetherCode engine that already has these
                capabilities wired in by default:

                - **Todo tracking.** The engine exposes a `todo_write` tool. Each
                  top-level todo may carry a `subtasks[]` array. The engine
                  watches transitions and emits `SubTaskStart` / `SubTaskEnd`
                  events to the renderer.
```

以及行为契约里的第 1 条：

```java
                1. **For any task that will take more than 3 tool calls, call
                   `todo_write` FIRST.** Send the full ordered list with one
                   top-level todo per logical phase and (when the work is
                   decomposable) a `subtasks[]` array under each. Mark the first
                   one `in_progress` in the same call. The engine will pick up
                   the new list and the user will see live progress.
```

**请注意这段话的性质**：它不是「引擎会帮你拆分」，而是「**你必须自己先拆**」。引擎提供的是 `todo_write` 这个工具和一份契约，拆不拆、拆成什么样，**是模型自己决定的**。

我们试过在代码里做拆分器（见 4.6），最后没走通。理由写在 4.6。

`todo_write` 这个工具的描述很短，但把两件事说清楚了：

```java
                "Update the in-session todo list. The full new list is sent on every call. "
                + "Each top-level todo may carry a `subtasks[]` field for finer-grained "
                + "business units the engine tracks separately.",
```

**「The full new list is sent on every call」** —— 这是一条容易被忽略但极其重要的设计：它不是增量补丁，而是**全量覆盖**。模型每次都重写整份清单。

这条选择的代价是 token（每次重写整个列表），换来的是**状态不可能不一致** —— 没有「漏删了一项」「两个版本合并」这类问题。对我们这种清单通常只有几项的场景，这个交换是划算的。

配套的还有 `sub_todo_write`：改单个子任务的状态，不动整份清单。

### 4.2 引擎管什么：软阈值、升级与问人

模型自己拆，引擎就得盯着它拆得对不对。我们盯的方式是**卡步数**。

`TodoRunController` 在每个工具批次之后看一眼当前子任务已经走了多少步：

```java
    public static final int DEFAULT_SOFT_THRESHOLD = 15;
    /** Default bump amount: how much the soft threshold grows
     *  each time the LLM says "continue with current strategy". */
    public static final int DEFAULT_BUMP_INCREMENT = 15;
    /** Default max LLM bumps before we escalate to the user. */
    public static final int DEFAULT_MAX_BUMPS_BEFORE_USER = 10;
```

15 这个数不是拍脑袋来的。源码里的注释写得很清楚：

```java
     * lowered from 30 to 15 because a sub-task is a smaller
     *  business-concept unit ("完成模块XX的测试" / "finish writing tests for module XX" — typically 3-10
     *  steps), not the whole top-level todo. */
```

**阈值是「软」的**：撞到 15 步不会停，而是让模型自己决定。它的判定结果只有两种：

```java
        /** Max bumps reached. Engine should stop the run and
         *  surface an {@code AwaitUserDecision} event. */
```

`AskLlm` 的动作是**注入一条合成的用户消息**，问模型「你打算怎么办」，同时把阈值抬高 15 步。模型可以回答「改计划」或者「继续」。

**连撞 10 次才升级问人**（`DEFAULT_MAX_BUMPS_BEFORE_USER`）。这是个刻意选的松阈值：模型自报「我在调整策略」很容易，于是我们给它 10 次机会；但 10 次之后还卡在同一个子任务上，那就不是策略问题，是拆分本身错了 —— 这时候才值得打断用户。

这套机制的巧妙之处在于**它把「拆分错了」这个信号变成了可观测的**。模型卡在同一个 `in_progress` 子任务上 15 步，就是引擎能拿到的第一个「这个子任务可能不该这么大」的证据。

### 4.3 委派：spawn_agent 与后台 job

拆完之后还有第二个决策：**这一件要不要交给别人做**。

`AgentTool` 提供的就是这个能力，工具名 `spawn_agent`。它的描述把几种模式说得很细：

```java
                "Spawn a subagent. The subagent has its own task ID (visible in /tasks). " +
                        "Default mode (multi_step=false) is a single LLM call with no tool use — " +
                        "good for summarising a file, drafting a doc, asking a focused question. " +
                        "Set multi_step=true to let the subagent call tools; it will share the " +
                        "parent's tool pool, system prompt, and transcript context. Recursion " +
                        "is bounded to " + MAX_DEPTH + " levels. Prior round: pass a 'role' to pick " +
                        "a specialised subagent preset (explore / general-purpose / coder). " +
                        "Prior round: pass background=true to fire-and-forget; the tool returns a " +
                        "job id immediately and the subagent runs on a daemon thread.",
```

递归深度**看起来**是硬上限：

```java
    /** maximum subagent recursion depth. Each subagent invocation
     *  bumps the depth by 1; once depth >= MAX_DEPTH, the tool refuses
     *  to spawn further. Claude Code allows 1 level of delegation; we
     *  allow 2 so the model can have a parent agent, a child agent,
     *  and a grandchild agent for the rare 3-tier delegation. */
```

工具描述里也写着「Recursion is bounded to 2 levels」。注释给的理由很明确：**这个上限是防爆炸的，不是防不够** —— 递归委派一旦没有硬上限，模型可以自己和自己对话到上下文耗尽。2 层是「父 → 子 → 孙」，注释里也承认这是为少数三层委派场景留的。

**这道闸现在接上了。**

`AgentTool` 判断当前深度的方式，是从 `CallContext` 的 extras 里读一个叫 `subagent_depth` 的键：

```java
    private static int currentDepth(Tool.CallContext ctx) {
        Object v = ctx.extra(org.aethercode.core.engine.StreamingToolExecutor.SUBAGENT_DEPTH_EXTRAS_KEY);
        if (v instanceof Number n) return n.intValue();
        return 0;
    }
```

这个键名被提成了一个常量，声明在引擎侧：

```java
    public static final String SUBAGENT_DEPTH_EXTRAS_KEY = "subagent_depth";
```

**写入方在引擎的 extras 组装处** —— 每一次工具调用的上下文都会带上当轮的深度：

```java
        extras.put(SUBAGENT_DEPTH_EXTRAS_KEY, subagentDepth);
```

**这个值是怎么一路传下来的**，是一条完整的参数链：

1. `RunContext` 带一个 `subagentDepth` 分量（record 的一个分量），随本轮上下文一起创建；
2. `QueryEngine` 从上下文里取出它，作为参数传给执行器：`streamingExecutor.run(..., turnSubagentDepth)`；
3. `StreamingToolExecutor.run` 把它存进一个 `AtomicInteger` 字段，执行器在这一轮开始时记下、在这一轮结束时还原（**还原是为了不让一个兄弟调用的深度泄漏到另一个**）；
4. 分批时它跟着 `Batch` 走：`new Batch(safe, subagentDepth)`；
5. 组装每个调用的 `CallContext` 时写进 extras。

而**增量的那一端**在 `AgentTool`：它读到当前深度，就用 `currentDepth + 1` 往下传 —— 前台多步走 `callMultiStep(..., currentDepth + 1, ...)`，后台 job 走 `runBackgroundJob(..., currentDepth + 1)`，多步子智能体最终用这个值发起查询：`engine.query(fullPrompt, null, roleFilteredFinal, newDepth)`。

**于是拒绝分支不再是死代码**：`currentDepth(ctx)` 在生产路径上拿到的是真实深度，`depth >= MAX_DEPTH` 会真的成立，工具返回一条明确错误：

```java
        int currentDepth = currentDepth(ctx);
        if (currentDepth >= MAX_DEPTH) {
            return Tool.ToolResult.error(
                    "max subagent depth reached (" + currentDepth + " >= " + MAX_DEPTH + "); "
                    + "refusing to spawn further. Flatten your task into a single multi_step subagent.");
        }
```

**这段代码此前存在、此前也不生效**：`callMultiStep` 的 javadoc 早就承诺会 bump 这个 extra，但生产路径上没有任何地方写它，于是每一层嵌套都读到 0，**递归深度实际上没有任何上限**。现在写入方补上了，javadoc 的承诺才第一次变成事实 —— 这也是本文这一节唯一一处「注释曾经跑到了未来、后来被代码追上了」的地方。

真正兜住递归的不止深度，还有**轮次预算**：`QueryEngine` 的 `maxTurnsPerQuery`（默认值是 `-1`，也就是**不设限**，由 CLI 的 `effectiveMaxTurns()` 在启动时注入），加上每轮 10 分钟的墙钟预算（`DEFAULT_MAX_TURN_MILLIS`）。子智能体重入的是同一个引擎（`AetherCodeEngine` 自身就是那个 `SubagentEngine`），所以它受同一份预算约束 —— 但那是「这个子智能体自己跑多久」的预算，不是「你不能再往下派」的预算。**深度与层数无关，与耗时有关。**

`multi_step` 这个参数决定子智能体是「一次 LLM 调用」还是「跑完整引擎循环」。前者适合「总结这个文件」「起草一份文档」这类**上下文隔离**的活 —— 子智能体拿到的是一份干净的上下文，干完把结论带回来，主上下文不会被子智能体的中间过程撑爆。这是拆分能省 token 的主要来源。

**这里源码自己打架，值得记一笔**：工具描述说 `multi_step` 的子智能体会「share the parent's tool pool, system prompt, and transcript context」，而 `callMultiStep` 的 javadoc 说「the subagent's own transcript is **fresh** (doesn't pollute the parent's)」。**同一件事两处说法相反。** 我们按工具描述那一侧写，但两句话不可能同时对 —— 要么子智能体继承父 transcript，要么它是干净的。

`background=true` 则是**异步委派**：工具立刻返回一个 job id，子智能体在守护线程上跑，模型用 `subagent_status` 轮询。

后台 job 的生命周期由 `SubagentRegistry` 管 —— 它是个单例，管着运行中的线程、已完成/失败标记、取消与重试。对应的四个工具是 `subagent_status`、`subagent_list`、`subagent_retry`、`subagent_cancel`。

### 4.4 并发与限流

系统提示词的第 3 条明确要求模型自己批处理：

```java
                3. **Batch related tool calls.** When two `file_write` calls
                   don't depend on each other, emit them in the same turn
                   (one assistant message with two `tool_use` blocks). The
                   engine will run them concurrently. Don't serialise work
                   that can be parallel.
```

**「don't depend on each other」这个判断，是模型做的，不是引擎做的。** 引擎只负责把同一轮里的多个 `tool_use` 并发跑起来 —— 而且还多一道闸：只有报告自己是「并发安全」的工具才会被放进并发批次，其余的照旧串行。

这正是 1.5 那个问题的直接后果：我们有并发的**执行**，但没有依赖的**表达**。模型说「A 和 B 无关」时，引擎信它；模型说错了呢？引擎无从发现。

但**子智能体这一层是另一回事**：`SubagentConcurrencyLimiter` 按 agent 名字限流，而它的默认配额是 **1 —— 也就是默认串行**：

```java
    /** default per-agent quota. 1 = serial (the safest
     *  default — concurrent subagents of the same role
     *  rarely help). */
    public static final int DEFAULT_QUOTA = 1;
```

类注释把理由写得很直白：内置 agent 通常没法并发取得有意义的进展 —— 两个并行的「总结这个」子智能体反而比一个接一个更慢，因为**它们抢同一个 chat-client 配额**。要真正并发，得由自定义 agent 在启动钩子里调 `setQuota` 调高，或者直接改 `~/.aethercode/agents.yaml`。

这个默认值本身是合理的，但它意味着**「我们有并发」这句话在子智能体层面是不成立的** —— 默认是排队的。熔断另算，在 `SubagentCircuitBreaker` 上。

### 4.5 阶段机：SDD 与 YAML 工作流

有一类任务不需要模型临场拆分 —— 它的步骤是**事先定好的**。这类我们走阶段机。

`SddOrchestrator` + `SddPhaseState` + `SddPhaseSpec` 构成一个规格驱动开发（Spec-Driven Development）的阶段机，由 `DaemonRunner` 装配、注入到 `AetherCodeMethods`。每个 phase 有明确的输入文件、输出文件与完成判据。

更通用的是 `WorkflowExecutor`：它按 YAML 描述的节点执行 —— `gate` 分支、`shell`、`parallel`、`pipeline`、`reflection`、`router`、`skill` / `agent` 步。

**但这里有个容易搞错的细节：工作流 YAML 不是从 classpath 读的。** `WorkflowPaths` 规定运行时只找两个地方：用户层 `~/.aethercode/workflows/<name>.yaml` 与项目层 `<cwd>/.aethercode/workflows/<name>.yaml`，项目层覆盖用户层。classpath 上确实带了六份模板（`add-changelog` / `code-review` / `explain-failure` / `migrate-deps` / `security-audit` / `tdd-feature`），与仓库根的 `workflows/` 目录逐字节相同。

而 `aethercode/aethercode-workflows/resources/workflows/ssd-workflow.yaml` **不在 classpath 上** —— `aethercode/aethercode-workflows/pom.xml` 里没有 `<resources>` 块，`src/main/resources` 才是资源根。而且这份 YAML 自己的头注释就写着：**「This is NOT auto-runnable as a workflow kind」**。

**所以「仓里有一份 ssd 工作流 YAML」和「跑的时候能跑它」是两件事。** 这份 YAML 是给人看的规格说明，不是运行时能吃的输入。

**这两条路的共同点是：拆分不由模型做。** 阶段边界是写死在 YAML 或代码里的。

这不是「模型能力不够」的妥协，而是**分工**：确定性的流程用确定性路径跑（这也是我们内部的一条原则），只有真正需要临场判断的部分才交给模型。

### 4.6 仓里那三套不在跑的拆分器

这是这篇文章里我最想讲的一段。

**AetherCode 仓里有三套完整的「复杂任务拆分」实现，代码齐全、测试齐全、注释齐全 —— 一套都没在生产路径上。**

**第一套，DAG 规划器**：`orchestration/planner/TaskDecoupledPlanner` 与 `CentralPlanner`。前者是真会做子目标依赖图的规划器（`SubTask.dependsOn` + 拓扑执行 + 自修订），后者做子目标拓扑排序与环检测。旁边还有 `ModelSizeRouter`，按「这个任务可不可拆、拆成几个」路由模型。

**第二套，编排器与池**：`core/agent/SubagentOrchestrator`、`SubagentPool`、`TaskDispatcher`、`SubagentDedup`，以及 SDK 侧的 `SchedulerBackedSubagentPool`。这是一整套「子智能体编排 + 任务派发 + 去重」的基础设施。

**第三套，依赖图引擎**：`sdk/DagPlan` 与 `sdk/PlanExecutor`。

三者的共同点是：**没有接到主引擎 / 模型的决策路径上**，只有它们自己的 Builder 和测试。

**这个判断我们没有靠人眼扫 —— 是从仓里**每一个** `Main.java`（CLI / A2A / ACP / code / talon 五个模块各有一个）加 `DaemonRunner` 出发，沿着类名引用做传递闭包，再在闭包可达的文件里找 `new` / `builder()` / `of*(...)` 构造点算出来的。对照组是已知的在跑类：`TodoWriteTool`（`StandardTools`）、`AgentTool`（`StandardTools`）、`TodoRunController` 与 `StreamingToolExecutor`（`QueryEngine`）、`ResumePlanner`（`SupervisorProcess`）—— 全部命中，这套判定才算可信。

**「没有接到主引擎路径上」不等于「`src/main` 里一个引用都没有」**，中间隔着好几层，需要说清楚：`SubagentOrchestrator` 在 `AetherCodeSubagents` 里被构造过，但那个工厂本身没人装配；`TaskDispatcher` 有 `BreakerGuardedPool` 这个实现，但没人 new 它；`DagPlan` 与 `PlanExecutor` 被同模块的 `PlanStats` / `PlanEvent` / `CachedStepExecutor` 引用，而那三个也一起没被装上。**三套拆分器是三座孤岛，岛与岛之间有桥，桥通向的是没有人的地方。**

**而这个闭包还挖出一处例外，值得单独说。** `orchestration/plan/GlobalPlan` 与 `HierarchicalExecutor` —— 一套「全局计划 + 层级执行器」—— **是被构造了的**：`PaperCompatRpc` 的 `paperCompat.plan.executeSequence` 端点里调 `GlobalPlan.ofSequence(...)` 与 `HierarchicalExecutor.builder().build()`，而 `PaperCompatRpc` 由 `DaemonRunner` 在生产里 `new` 出来并 `register` 到 RPC dispatcher 上。

但**它在主 agent 循环里一次也没走**。那八个 RPC 端点（架构推荐 / 饱和度 / 红旗 / byzantine / 投票 / 计划执行）是给外部调用方用的兼容面，不是 agent 自己会走的路径。更能说明问题的是投票那个端点 —— 源码注释写着它「用一个**合成的** agent 循环返回样本，`对一个演示投票策略端到端的 RPC 来说足够了`」。

**所以准确的描述不是「这些代码是死的」，而是「它们被装配在一个兼容面里，而兼容面不在主路径上」。** 这比「死代码」更麻烦：死代码会让人忽略它，兼容面里的死代码会让人以为它可用。

`DagPlan` 是其中最值得看的，因为它把「依赖图」这件事做得非常干净：

```java
    /** compute the set of step ids whose dependencies are
     *  all in {@code completed}. The result is in topological
     *  order so the caller can process them sequentially. */
    public List<String> readySteps(Set<String> completed) {
        if (completed == null) completed = Set.of();
        List<String> out = new ArrayList<>();
        for (String id : topoOrder) {
            if (completed.contains(id)) continue;
            Step s = byId.get(id);
            if (completed.containsAll(s.dependsOn())) {
                out.add(id);
            }
        }
        return out;
    }
```

构造器里还做了三件对的事：拒绝重复 id、拒绝指向未知步骤的依赖、用 Kahn 算法算拓扑序并在发现环时抛异常。

**这套东西是能用的 —— 它只是没接在主引擎上。** SDK 使用者可以直接 `DagPlan.of(...)` 构造一个带依赖的计划，然后交给 `PlanExecutor.executeDag`。

**而且连它也不是并行的** —— `PlanExecutor.executeDag` 按拓扑序**一个一个**跑，不是「算出就绪集再并发派发」。所以这套能力实际提供的是「**不乱序**」，不是「**更快**」。这两个目标经常被混为一谈。

**为什么没接？** 一句话：**主引擎的拆分权已经给了模型。** 如果引擎再有一套 DAG 规划器，就有两套拆分决策权 —— 谁说了算？最后的结果是引擎那套被架空，模型那套在跑，但模型那套没有依赖表达（4.4 说过）。

**顺便说清楚「并发」到底在哪儿**：真正把一轮里的多个 `tool_use` 并发跑起来的是 `StreamingToolExecutor`；子智能体那一层有独立的配额与熔断，但**默认配额是 1**（见 4.4）。

**这里还有一处假的接线声明。** `AetherCodeAgent.Builder.addMiddleware` 的 javadoc 里列了「哪些中间件恒定开启」，其中一条是这么写的：

```java
         *   <li>{@code "subagent"} — engine has
         *       {@code SubagentPool} / {@code SubagentOrchestrator}
         *       always on; the {@code spawn_agent} tool is in the
         *       standard tool pool.</li>
```

这段话**一半是真的**：{@code spawn_agent} 确实在标准工具池里。**另一半是假的** —— `SubagentPool` 与 `SubagentOrchestrator` **都没有生产调用方**。注释描述的是一个**计划中的接线**。

（同一条列表里的另一项写着 `{@code "todo-tracking"} — engine has {@code TodoRunController} always on; this string is documentation only.` —— 那个是真的，`TodoRunController` 确实在跑。这条列表的诚实程度并不一致。）

同类的情况还有几处：`orchestration/plan/GlobalPlan` 被 `orchestration/verifier/WorkflowEval` 的注释描述成「produces plan graphs」，而它其实是一个**线性**的 `Skill` 序列；`AgentTool` 的工具描述里至今残留着两句 **"Prior round:"** —— 那是「上一轮计划」的说法，功能早就实现了，描述没跟上；而 `AgentTool.callMultiStep` 的 javadoc 声称会 bump 深度 extra —— 这一条**曾经也是假的**，写入方后来补上了（见 4.3），如今是全文唯一一处「注释追上了代码」的地方。

### 4.7 重规划与崩溃恢复

拆分做砸了之后怎么办？

**在跑的是崩溃恢复**：`tasks/supervisor/ResumePlanner` 负责在进程崩溃后决定怎么恢复，它经 `SupervisorProcess` 暴露，由 CLI 的 `SupervisorRpc` 对外服务。

**不在跑的是自纠正环**：`orchestration/selfcorrect/` 下的 `SelfCorrectionLoop`、`RetryStrategy`、`LlmSelfCorrectionStrategy`、`CorrectionStrategy`、`HumanCorrectionStrategy` —— 一整套「发现做歪了 → 自己纠正 → 必要时找人类」的设计，只被 `orchestration/runtime/AgentRuntime` 引用，而 `AgentRuntime` 自己没有生产调用方。

**在跑的是局部重试**：`SubagentRetryTool` 调 `SubagentRegistry.retry` 重置状态重开线程；`SubagentCancelTool` 中断运行中的线程。

**在跑的是卡死检测**：`TodoRunController` 的软阈值（4.2）与 `ProgressLoopDetector` 的工具指纹滑窗检测。

**现在多了一样：显式的目标栈。** 卡住不再只是一句「你打算怎么办」，而是引擎先给出**诊断**，再让模型选。

栈本身是有界的——终端目标加三层子目标，上界 4，**越界直接拒绝**。这不是保守，是必要的：一个不停往下嵌套子任务的模型，就是分解在失控，而**无界的栈会把失控表现成内存增长，而不是表现成一次拒绝**。

每到一个校验点，引擎跑两个**确定性**检查：

- **对齐**：当前活跃目标与它服务的目标，还共享实义词吗？跑偏了就是「子目标跑偏」；
- **就绪**：它声明的前置子任务做完了吗？没做完就是「缺前置」。

两个检查加上重试次数，给出**一个类型化的失败**，以及**一个具名操作**——四个类型与四个操作**一一对应**：

| 失败类型 | 引擎的操作 |
| --- | --- |
| 子目标跑偏（`WRONG_SUBGOAL`） | `BACKTRACK_TO_PARENT` —— 回到父目标重新规划 |
| 缺前置（`MISSING_PRECONDITION`） | `PUSH` —— 先做那个没做完的前置 |
| 分解太粗（`WRONG_DECOMPOSITION`） | `POP` —— 摘掉这一层，让父目标重拆 |
| 只是慢（`NONE`） | `RETRY` —— 留在原地再给点时间 |

**一一对应这件事是刻意做的**：早一版把「缺前置」和「分解太粗」都映射到 `PUSH`，结果 `POP` 永远不可达——**一个文档里写着、引擎却永远做不出来的操作**。一一对应才让四个操作都真的有人用。

⇒ **恢复路径没变**（还是引擎问模型），但**问法变了**：诊断先说，再问怎么办。而且诊断会被**桥接到模型真正能选的那份菜单**上——引擎那套词汇（`POP` / `PUSH`）和模型那份菜单（A 标完成、B 改计划、C 承认、D 中止）本来是两套，不桥接的话，模型会被告知「推荐 `POP`」，然后去一份根本没有 `POP` 的菜单里挑——**等于又让它猜**，而猜正是类型化诊断要消除的东西。菜单也不是另写一份：模型看的那份和界面给用户点的那份是同一份。

**还没到位的两点**：

- **对齐检查是词法的**（共享实义词），不是语义判断。它至少做到了**中文也能切**（汉字按 bigram 切）——否则一个中文目标切不出任何词，那个闸门就永远通过，**一个不会失败的闸门不是闸门**。
- **真正把计划改小的那一步，仍然由模型写 `todo_write` 完成**。引擎管的是「栈」——它知道链有多深、哪个前置没做完；模型管的是「计划」。**拆归模型、控归引擎**，这是分工，不是缺口。

所以我们现在的重规划能力**不再碎片化**：卡住能发现、能诊断、能给出具名操作；子智能体失败能重试；进程崩了能恢复。**「这个拆分本身错了，重新拆一遍」这件事现在有自动机制了**——只是它的最后一步仍由模型执行。

> 顺带说清一件容易混的事：`orchestration/selfcorrect/` 那一族（`SelfCorrectionLoop` 那一套）**至今仍然没有生产调用方**。上面这条自动机制**不是它**——那是 `core/engine/GoalStack` 配 `TodoRunController` 的另一套东西。两套设计说的是同一件事，**接上的是后一套**。

### 4.8 没有「计划审批」这件事

一个自然的期待是：复杂任务应该**先出计划给人看，人点头了再执行**。

我们没有这个机制。仓里找不到 `PlanApproval`、`approvePlan`、`preliminary` 这样的任何东西。

我们做的是**执行中逐点问**：`TodoRunController` 的 `AwaitUser` 判定会产出 `AwaitUserDecision` 事件，界面渲染成可点击的卡片；权限系统则在每个敏感动作前问一次。

这两种模式的差别很大：

- **审批**是**前置**的 —— 计划错了，人在开工前就能拦住。
- **逐点问**是**后置**的 —— 计划错了，已经做了一半才发现。

对一个 20 步的计划，后置的代价可能是十几步白工。

### 4.9 我们付过的代价

我们没有一次「拆分把生产搞挂了」的事故。这篇不编。

我们付的代价是**三种债**，都真实存在：

**第一种，认知债。** 想知道「我们到底支持哪几种拆分」，得先在四个模块里翻（`aethercode-tools` 的 task 包、`aethercode-core` 的 agent 包、`aethercode-orchestration` 的 planner 包、`aethercode-sdk`），然后逐个确认生产可达性。三套拆分器在仓里并排躺着，看代码的人会以为它们都在用。

**第二种，维护债。** 三套拆分器各自带测试。改一个语义（比如「子任务失败算 FAILED 还是 KILLED」），你不知道该改哪一套 —— 因为你不知道哪一套在跑。

**第三种，描述债。** 上面提到的三处：javadoc 宣称 `SubagentPool` / `SubagentOrchestrator` 「always on」、`GlobalPlan` 被说成「produces plan graphs」、`AgentTool` 描述里的「Prior round:」。**注释比代码先跑到了未来。**（还有第四处曾经是：`callMultiStep` 声称会 bump 深度 extra —— 写入方后来补上了，见 4.3，它是这几条里唯一被追平的。）

这三种债有一个共同点：**它们都不会让任何东西变红。** 没有测试会因为「这个类没有生产调用方」而失败，没有 lint 会因为「注释说 always on 而代码没有」而失败。

### 4.10 还没到位的

按重要性排：

1. **没有「拆得对不对」的量具。** `MetricsCollector` 里有 **26 个计数器** —— turns、toolCalls、toolErrors、loopStops、permissionAsks、cache 命中、各级压缩的换出与省下的字符数、tokens，外加一个累计的 `costUsd`。**里面没有 subagent 计数，没有 subtask 计数，没有 spawn 计数。** `SessionStats` 同样没有。**「我们拆了多少、拆得怎么样」在生产上是不可观测的。**
2. **任务统计链整条是休眠的。** `tasks/TaskStats` 是一个 record，字段有 `total` / `pending` / `running` / `completed` / `failed` / `killed` / `rootTasks` / `oldestPendingAgeMs`，`StatsHistory` 有历史，`SessionSummary` 有会话摘要 —— 但 `TaskStats.from`、`TaskStats.merge`、`SessionSummary.` 这一整串在 `src/main` 下**都没有调用方**。界面上能看到进度，是因为**模型自己在 `todo_write` 里报的** done/total，不是引擎统计出来的。
3. **依赖关系没有表达。** 模型能说「A 和 B 无关」，但引擎不知道「B 要等 A」。`DagPlan` 那套能力在 SDK 里，不在主引擎。
4. **子智能体默认是串行的。** 见 4.4：`SubagentConcurrencyLimiter.DEFAULT_QUOTA = 1`。模型同轮的多工具调用确实并发，但「派多个子智能体同时干活」在默认配置下是**排队**。要并发得显式调高配额 —— 这件事**有入口**：守护进程暴露 `subagentSetQuota` 这个 JSON-RPC，桌面端子智能体面板的每张角色卡片上有一个配额药丸可以直接改，改完还会写回 `~/.aethercode/agents.yaml` 持久化。但**默认值仍然是 1**，而模型看不到这个面板 —— 没人点那个药丸，子智能体就一直排队。
5. **没有计划审批。** 见 4.8。
6. **「拆分错了就重拆」现在有自动机制了**。见 4.7：引擎维护一条**有界的显式目标栈**，卡住时给出**类型化诊断**（子目标跑偏 / 缺前置 / 分解太粗 / 只是慢）和**一一对应的具名操作**（`BACKTRACK_TO_PARENT` / `PUSH` / `POP` / `RETRY`）。**还差两点**：对齐检查是词法的（共享实义词）而非语义判断；真正把计划改小的那一步仍由模型写 `todo_write` 完成。
7. **三套拆分器还在仓里。** 见 4.6。它们要么被接上，要么被删掉 —— 现在的状态是第三种：让人以为它们在用。
8. **子任务粒度没有判据。** 15 步软阈值是**卡住**的检测，不是**粒度**的检测。一个 3 步就做完的子任务和一个 14 步的子任务，在引擎看来没有区别。
9. **子任务失败的影响面没定义。** 一个子任务失败，同级的子任务该不该继续？依赖它的该不该取消？引擎不知道，因为没有依赖图。
10. **子任务之间不共享上下文，除了父上下文。** `multi_step` 的子智能体共享父的工具池、系统提示词与 transcript 上下文 —— 但**兄弟子任务之间互不可见**。两个子任务都要读同一个文件时，会读两次。
11. **深度闸门的提示语没跟上。** 闸门本身接上了（见 4.3），`MAX_DEPTH = 2` 现在真的拦得住。但那句拒绝提示是让模型**别拆了**（「Flatten your task into a single multi_step subagent」），而不是「换个拆法」—— 模型撞到深度上限时收到的是一条劝退，而不是一条可选路径。
12. **没有针对拆分的质量基准。** 仓里有评测器 —— `WorkflowEval` 给工作流结构打分、`RedFlagDetector` 查异常行为 —— 但**没有一个是评「模型这次拆得糟不糟」**。这是 1.6 那个问题的直接后果：连发现它的手段都没有。
13. **注释与代码的漂移没有检查。** 见 4.9 的第三种债。`SubagentPool` / `SubagentOrchestrator` 的「always on」声明能活这么久，就是因为没有任何机制会去核对它。
14. **唯一被装配上的计划执行器挂在兼容面上。** `GlobalPlan` + `HierarchicalExecutor` 确实在跑，但跑的是 paper-compat 的 RPC 端点，主 agent 循环一次也走不到它；而投票那个端点用的还是**合成 agent**。能力在，路径不在 —— 而「它在 paper-compat 里跑着」这件事，比「它不在跑」更容易让人以为它可用。

## 五、小结

复杂任务拆分真正难的地方，不是「怎么切」，是**「切完之后谁来兜底」**。

我们走的是「模型拆、引擎控」这条路：把拆分的决策权交给模型，把控制权留在引擎 —— 软阈值、升级问人、并发限流、后台 job 生命周期、崩溃恢复。这条路的代价是**拆分质量不可观测**，而我们目前连「拆了多少」都数不出来。

「写了但没接上」的闸门曾经是最扎手的一类问题 —— 递归深度上限是其中一处：它在源码里、它有测试、它的 javadoc 承诺会生效，但生产路径上没人写那个键。**这一处后来接上了**（见 4.3），现在剩下的缺口是**量具**：闸门能拦住深度，却没有任何数字能告诉你拆得对不对。

下一步最该做的不是加一套更聪明的拆分器，而是**先装上量具**：子任务数、子任务步数分布、子任务失败率、同一子任务反复重规划次数。这四个数字装上之后，1.6 那节的问题才第一次变得可回答 —— 在那之前，我们对拆分质量的判断全靠读日志。

而那三套躺在仓里没人用的拆分器，是这条路上最诚实的一面：**能力早就有了，缺的是把它接到一个可信的判据上。**

## 本文引用的来源

| 结论 | 出处 |
|---|---|
| 把「分而治之」做成层级任务森林：查询分解成树、独立子树完全并行；GSM8K 91.50%、AIME 30.4%、HumanEval pass@1 79.20%；但摘要的「超过最好基线 5.6 个百分点」是跨模型比较（同模型只差 0.68 个百分点），AIME「接近翻倍」实为 1.52 倍，MATH Level 5 的 +11.56 个百分点只发生在 Llama 一行；Level 3/4 反而输给基线，常识推理上是净负担，pass@1 最高而 pass@5 被 ReAct 反超 | [AgentGroupChat-V2: Divide-and-Conquer Is What LLM-Based Multi-Agent System Need](https://arxiv.org/abs/2506.15451)（预印本，未见同行评审） |
| 把子任务组织成依赖图、按计算类型分派强/中/轻三档模型、整图作为无服务器工作流执行；并行把端到端延迟降 22%（同句给出的中位延迟口径是 20.0%），P-Sonnet 相对顺序执行 1.47×、成本比并行基线低 7–9%；但并行成本反而 +5%（计费的等待时间有 67% 花在等前驱），四个配置都只解出 100 题里的 15–16 题且无一道 hard 题被解出，降级到 Claude Sonnet 4.5 反而比 GPT-5.2 贵 3.5 倍 | [Dependency-Aware Task Decomposition and Parallel Multi-LLM Execution on Serverless Workflows](https://arxiv.org/abs/2612.00386)（arXiv comment 标注 WoAIS '26，journal_ref 为空） |
| 把推理期并行拆成「副本并行（任务层面）」与「结构并行（单条路径内部）」两个正交旋钮；GAIA 上准确率与端到端延迟双改善，token 消耗升到基线的 1.25×–2.60×；但「三个级别上准确率都更高」不成立（FVES 一族在 L1/L2/L3 全部低于基线），「耗时降 15%–40%」只覆盖 18 个单元里的 6 个，「OHG 的实际–Oracle 差距更小」只在 L1 成立 | [A Two-Tier Perspective on Inference-Time Parallelism in Multi-Agent LLM Systems](https://arxiv.org/abs/2608.05791)（arXiv comment 标注 ICML 2026，journal_ref 为空） |
| 恢复需要显式控制状态而不是自由文本：有界目标栈 + 双视野验证（是否对终端目标有贡献 / 当前状态下是否可行）+ 带类型的失败归因，触发 PUSH / POP / retry / BACKTRACKTO 四种显式控制操作；AppWorld 上相对 ReAct 最多提升 22.07 个百分点（Qwen3.5-9B 在 Challenge 上 8.63 → 30.70），12 个「模型 × 基准」组合全为正；消融的 24 个格里有 11 格掉到 ReAct 基线以下；控制层开销让 ScienceWorld 上每解出一个任务的 token 从 200.7 涨到 342.9 | [Verify–Backtrack Loop: Structured Precondition Recovery for Long-Horizon Language Agents](https://arxiv.org/abs/2610.41564)（预印本，未见同行评审） |
| 把分解质量的评估变成策略自己可训练的一项能力：父节点先为每个子任务写带权成功标准 rubric，用排序目标训练 rubric 生成，再加一条叶子覆盖信号给分解本身信用；相对递归 RL 基线 RAO 在 TextCraft-Synth / TextWorld-Sync 上高 5.38 / 13.14 分，训练后自评分超过外部裁判 1.74 分，推理期用 rubric 引导树搜索再加 2.43 分（前提是策略确实受过训练）；但相对同族最强的 SERA w/o D，TextCraft 上反而低 0.53，且「分数离散度」奖励把 74.84 打到 65.77 | [Self-Evaluating Recursive Agents](https://arxiv.org/abs/2610.04902)（预印本，未见同行评审） |
| 团队结构可以从协作过程里长出来：离线学一套带阶段与角色的策略库并冻结迁移，数学与物理套件平均 66.7%（相对最强成员 +17.9 个点）；但知识与逻辑套件上覆盖率 87.9% 而准确率只有 72.8%，低于 routing oracle 的 79.6% —— 「造得出」与「认得出」是两个独立瓶颈；可演示性与协作收益的秩相关 ρ = 0.90（精确置换 p = 0.005） | [Self-Organizing Agent Teams Learn to Reason Together](https://arxiv.org/abs/2609.22682)（预印本，未见同行评审） |
| 把分解当成程序性记忆来学：外层循环同时学出「进度区分的粒度」（状态空间）与「状态对之间的转移 DAG」（程序），内层用冻结记忆生成当前任务的分解并按反馈在线改写；**索引方式是「状态 → 状态」而不是「任务 → 任务」**；ALFWorld 未见任务 94.5%（8B）/ 86.3%（4B）、ScienceWorld 57.1 / 69.5 / 82.1，「五组里四组最优」成立但 27B 上输给 SkillOpt（85.5）；推理 token 五个设置全都比 ReAct 与 AutoRefine 少；但负迁移是机制内生的 —— **265 / 480 个任务（55%）上可见记忆比隐藏记忆低 3.02 个百分点**，1,442 个操作节点只有 66.78% 在测试期被复用至少一次 | [MetaDecomp: Adaptive Task Decomposition as Procedural Memory](https://arxiv.org/abs/2611.33822)（预印本，未见同行评审） |
| 把复杂交互任务拆成带显式适用条件的子任务树，每个子任务挂一个可直接执行的程序，agent 拿执行反馈去**改写程序本身**；GLEE 议价 / 谈判 / 说服三个环境跑 725 次迭代，最终工作流里 **98–100% 的最终决策由代码给出**、局部决策均值 0.118–0.198 ms；但论文自己承认**没有受控对比**，「演化到底带来多少收益」没有量化，且策略代码提交数在正文与附录里是 530 与 527 两个数 | [Self-Evolving Agentic Workflows via Semantic Decomposition of Complex Tasks](https://arxiv.org/abs/2611.01840)（预印本，未见同行评审） |
| 把「验收条件」写进分解本身：每个节点存目标、验收条件与四态状态，分解由执行中的 agent 按需发起且必须引用一条真实执行过的步骤（没有引用的图扩张会被运行时拒绝），控制器只做规则校验不做额外模型推理，最后用独立上下文的语义验收器逐条检查验收条件并引用证据；Terminal-Bench 2.1 上 71.9%（对最强单 agent +14.6 个百分点）、Hard-51 上 66.7%（对最强 MAS 基线 +23.6 个百分点），消融去掉目标感知或动态协作四种设置全掉分；但论文结论句把最大增益写成「up to 6.7 个百分点」，与正文 §5.2 和表自相矛盾（应为 23.6 个百分点），Qwen3.7-Plus 在 89 题里只分解了 2 题，父节点不会因为子节点完成就变成已验证；成本口径是「每个 agent 的每次调用都计入」，GAD 每题约 50k token、多 agent 基线 105–170k、长程 harness 2.6M，但对单 agent 那一行 GAD 58k 对基线 57k，并不更便宜 | [Goal-Aware Dynamic Multi-Agent Collaboration for Long-Horizon Tasks](https://arxiv.org/abs/2610.39193)（预印本，未见同行评审） |
| AetherCode 的拆分契约写在系统提示词里而不是代码里（`todo_write` 全量覆盖 + `subtasks[]`）、`TodoRunController` 的软阈值 15 / 每次 bump +15 / 连撞 10 次后问人、`AgentTool` 的 `MAX_DEPTH = 2` 与它那条「深度到顶就拒绝」的分支（深度值经 `StreamingToolExecutor.SUBAGENT_DEPTH_EXTRAS_KEY` 从 `RunContext` 一路传到 `CallContext` 的 extras，写入方已接上）、`SubagentConcurrencyLimiter.DEFAULT_QUOTA = 1` 使子智能体默认串行、真正并发的一层是 `StreamingToolExecutor`、`DagPlan.readySteps` 与 `PlanExecutor.executeDag` 按拓扑序串行且无生产调用方、`TaskDecoupledPlanner` / `CentralPlanner` / `ModelSizeRouter` / `SubagentOrchestrator` / `SubagentPool` / `TaskDispatcher` / `SubagentDedup` / `SchedulerBackedSubagentPool` / `DagPlan` / `PlanExecutor` / `SelfCorrectionLoop` / `AgentRuntime` 一组经「从每个 Main.java 与 DaemonRunner 出发的可达性闭包 + 构造点」判定**均未接到主引擎 / 模型决策路径上**；`GlobalPlan` 与 `HierarchicalExecutor` 是个例外 —— 它们由 `PaperCompatRpc` 构造、随 `DaemonRunner` 在生产里注册，但只挂在兼容 RPC 端点上，主 agent 循环走不到、`MetricsCollector` 26 个计数器里没有 subagent / subtask / spawn、`TaskStats.from` 与 `SessionSummary.` 整条统计链休眠、`AetherCodeAgent.Builder.addMiddleware` 的 javadoc 谎称 `SubagentPool` 与 `SubagentOrchestrator` always on | AetherCode 仓库 `aethercode-tools` 模块的 `TodoWriteTool`、`SubTodoWriteTool`、`AgentTool`、`SubagentRegistry`、`SubagentConcurrencyLimiter`、`SubagentCircuitBreaker`，`aethercode-core` 的 `TodoRunController`、`ProgressLoopDetector`、`StreamingToolExecutor`、`StreamingToolExecutor.buildExtras`、`AetherCodeAgent`、`WorkflowExecutor`、`MetricsCollector`、`RunContext`，`aethercode-workflows` 的 `WorkflowPaths`、`WorkflowLoader`，`aethercode-sdk` 的 `DagPlan`、`PlanExecutor`，`aethercode-orchestration` 的 `TaskDecoupledPlanner`、`CentralPlanner`、`ModelSizeRouter`、`GlobalPlan`、`HierarchicalExecutor`、`PaperCompatRpc`，`aethercode-core` 的 `SubagentOrchestrator`、`SubagentPool`、`TaskDispatcher`、`SubagentDedup`，`aethercode-tasks` 的 `TaskStats`、`ResumePlanner` |
