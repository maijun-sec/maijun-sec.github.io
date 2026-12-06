---
layout: article
title: "[AetherCode] 思考预算：让 Agent 知道什么时候该查"
date: 2026-12-04 23:30:00 +0800
tags: [推理控制, 工具使用, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：思考预算（reasoning budget）不是「给模型多想一会儿」的那个旋钮，而是**一次回答里，模型有多少 token 可以用来想、想完之后要不要去查、查什么**这三件事的总开关。
>
> 读完你会拿到三样东西。一是**思考预算真正要解决的难题**——「多想」是最贵的 token；过度思考会**降低**准确率（该查不查，凭空推演出一个错的答案）；模型不知道自己不知道，「该不该查」必须由外部信号点亮；不同任务的最优思考量差几个数量级；以及最容易打架的一层——**推理预算、轮次上限、超时预算是三种不同的硬约束**。二是**现在有哪五条技术路线**（参数层面解耦推理与工具、自调节的规划器、规划/执行两段式、查错了能改回来、把思考当成可消融的变量），每条论文给了什么数字、**但论文自身有哪些数据必须照实说**。三是**AetherCode 的实现**：我们把「该不该查」写进了系统提示词，把「还剩多少」做成了两级告警加硬停，而这篇最扎手的一段是——**推理预算这个配置位在 Java 侧存在，却没有接到线上**；按模型分叉的提示词那一族类也在，但生产路径上没有人调用。
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

## 一、思考预算要解决的是哪几类难题

### 1.1 「多想」不是免费的：思考 token 是最贵的 token

一个 agent 的成本结构里，思考 token 通常是最贵的那一档。原因不复杂：思考 token 既占输出配额，又要按输出单价计费，而且它**不产生任何用户看得见的东西**。

我们的模型接入层把这条约束写得很直白 —— 默认出站上限是 64K token，注释里直接说这是为了「避免模型在一次失控的思考循环上跑上好几分钟」。这句话反过来读才是重点：**思考预算不够，代价不是「答案短一点」，而是「答案来得太晚」**。

于是「思考预算」这件事有一个很容易被忽略的前提：它不是一个纯粹的准确率旋钮，它同时是**延迟旋钮**和**花钱旋钮**。一个把思考上限从 1K 提到 16K 的改动，可能让准确率涨 2 个点，也可能让 P95 延迟翻倍 —— 而这两件事在报表上不会互相抵消。

### 1.2 过度思考会降低准确率：该查不查，凭空推演出一个错的答案

这是「思考预算」这个概念最反直觉、也最值钱的一面。

推理链越长，模型**编造**出一套自洽解释的概率越高 —— 而且这套解释比它直接说「我不知道」要危险得多，因为它的格式跟正确答案一模一样。我们自己在系统提示词里防的就是这一条：读文件之前不许猜，不确定路径就先搜。

论文那边给出的量级更狠。有一篇专门做消融的**预印本**论文在 GAIA 上把「显式思考」当成一个可开关的变量，发现**在 agent 框架里，开思考常常是掉分的**：

| 模型（GAIA 验证集 165 题） | 不思考 | 只让规划器想 | 全员都想 |
|---|---:|---:|---:|
| 4B | 13.33% | 10.91% | 9.09% |
| 8B | 10.30% | 12.73% | 16.36% |
| 14B | 17.58% | 19.39% | 20.61% |
| 32B | **25.45%** | 20.61% | 23.03% |

注意最后一行：**最大的模型，在 agent 框架里，成绩最好的是完全不思考**。论文对失败模式的归类也很具体 —— 不是事实错了，而是**推理与动作错位**：该调的工具没调、工具调用陷入不收敛的循环、输出格式漂移。

这直接推翻了「思考越多越好」的直觉，也解释了为什么「思考预算」不能只设上限：**上限之上还有一个「该不该想」的判断，而这个判断模型自己做不好**。

### 1.3 「该不该查」没有内生信号：模型不知道自己不知道

上面那张表最值得琢磨的地方是：**同一个模型，开思考是涨还是跌，取决于它在 agent 框架里的角色和任务的难度**。没有一个静态的「这个模型该想多少」能覆盖所有情况。

更麻烦的是，模型对自己「不知道」这件事是没有内生感知的。它可以为一个不存在的 API 编出漂亮的参数，可以把上一轮文件里的旧行号当成当前行号 —— 而它的语气跟答对时一模一样。**「该不该查」这件事，模型自己给不出可靠的信号，必须由外部点亮。**

外部信号长什么样？至少三种：

- **工具调用失败**（API 报参数格式错、路径不存在）；
- **工具返回了一个「不确定」形态的答案**（检索没命中、返回空集）；
- **引擎侧的结构性事实**（这一轮已经花了多少 token、预算还剩多少、上下文里的信息是不是已经过期）。

第三条最便宜，也最容易被忽略。

### 1.4 不同任务的最优思考量差几个数量级

把「思考预算」当成一个全局常数，是这一代 agent 框架最常见的浪费来源。

有一个数字能说明差距：有一篇自己调节规划的工作，报告自己在同等准确率下**比同规模的其他 agentic LLM 少用 25.8% 到 95.3% 的推理 token**。也就是说，同样是「想」，不同的做法之间差了将近一个数量级 —— 这个区间的两端分别是「少用两成半」和「少用九成五」。

而更细的看，同一个模型在同一个基准上，不同任务档位的平均规划深度（一次规划里包含几个步骤）是不同的：数学 2.32 步、表格分析 2.21 步、科学 2.15 步、网页信息检索 1.97 步。**连模型自己学出来的规划深度都在按任务分档**，一个全局常数显然不够。

工程上的后果很具体：一次「改个 typo」的任务和一次「跨七个文件重构」的任务，用同一个思考预算，前者浪费、后者不够。

### 1.5 三种硬约束互相打架：轮次、墙钟、花费

这是最容易在实现里翻车的一层。

一个 agent 循环至少有三把独立的尺子：

- **轮次上限**：这一轮最多调几次模型。
- **墙钟预算**：这一轮最多跑多久。
- **花费预算**：这一轮最多花多少钱（或者多少 token）。

它们量纲不同，所以**必须打架**。典型场景：

- 一个每次调用都很慢但都在推进的任务 —— 轮次没到，墙钟先到。轮次上限抓不住它。
- 一个每次调用都很快但内容完全不同的任务 —— 墙钟很宽裕，轮次先到。墙钟抓不住它。
- 一个三次调用就把上下文烧掉一半的任务 —— 轮次和墙钟都宽裕，花费先到。

还有一层更隐蔽的冲突：**轮次上限和思考预算在语义上是打架的**。你给模型 40 轮，它就会用满 40 轮 —— 因为多的一轮是白送的，不花白不花。所以只调轮次不调思考，等于给了一份「鼓励多想」的补贴。

### 1.6 「预算用完了怎么办」和「预算用来干什么」是两个问题

预算系统有两个独立的职责，经常被混为一谈：

1. **分配**：这一轮给多少？（思考 token 上限、轮次、时间、花费）
2. **收敛**：快用完了怎么办？（要不要提前告诉模型？怎么停？停的时候说什么？）

第二个问题经常被漏掉。一个只有上限、没有收敛路径的预算系统，表现是**突然断掉** —— 模型在写到一半的时候被砍掉，用户拿到半截答案，而模型完全不知道自己做了什么。

正确的做法是两级：**先在预算的最后一段给模型一个「收尾」信号，让它自己把话说完；到了硬上限才停**。而且停的方式本身是有讲究的：停的语义应该是「这一轮有意没做完，什么都没丢，问我继续」，而不是「失败了」。

### 1.7 小结：这一层的三个子问题

把上面的难题收一下，思考预算实际由三个独立的问题组成：

- **想多少**（量的上限）—— 难在它随任务和模型变；
- **想什么**（该想还是该查）—— 难在模型给不出内生信号；
- **还剩多少**（收敛与硬停）—— 难在它和另外两种硬约束量纲不同。

我们的实现今天只真正回答了第三个。第二个靠提示词软约束（4.3），第一个有一个配置位但没接到线上（4.2）。

## 二、现在有哪几条路

### 2.1 路线一：在参数层面把「推理」和「工具」拆开（DART）

这是这篇的主角。

**机制。** DART（Disentangled Action-Reasoning Tuning）来自一篇 2026 年 2 月的预印本，它提的问题非常具体：**在 agentic 强化学习里，推理 token 和工具调用 token 共用一套参数一起训练，是不是一件好事？**

作者的答案是「不是」，并且给了一套可验证的诊断方法。他们设计了一个叫 **LEAS（Linear Effect Attribution System，线性效应归因系统）** 的东西：构造六个模型变体（基座、只训推理的、只训工具的、统一训的，以及两个推理期混合的），用每个变体在同一个问题上的正确率做对数几率变换，然后解一个 6×6 的线性方程组：

```text
λ₂₃ = z_Uni − z_Tool − z_Reas + z_Base
```

其中 `z` 是正确率取 logit 之后的值，`λ₂₃` 是「工具使用」与「推理」这两个能力的**交互项**。`λ₂₃ < 0` 表示两者在联合优化下互相干扰（seesaw），`λ₂₃ > 0` 表示协同。

DART 本身的解法很轻：冻结主干，**挂两个互不相交的 LoRA**（推理一个、工具一个），按 token 角色路由 —— 推理 token 只更新推理 LoRA，工具 token 只更新工具 LoRA。

**论文给的数字。** 七个检索增强 QA 基准（NQ、TriviaQA、PopQA、HotpotQA、2WikiMultiHopQA、Musique、Bamboogle），Qwen2.5 的 3B/7B、Base/Instruct 四种配置：

| 配置 | Search-R1-GRPO 的 7 基准平均 | DART | 差值 |
|---|---:|---:|---:|
| Qwen2.5-3b-Instruct | 0.336 | 0.399 | +0.063 |
| Qwen2.5-3b-Base | 0.303 | 0.405 | +0.102 |
| Qwen2.5-7b-Instruct | 0.396 | 0.420 | +0.024 |
| Qwen2.5-7b-Base | 0.350 | 0.416 | +0.066 |

四行平均 +0.06375 —— 这就是摘要里那个 **6.35%+** 的来历。

诊断侧的数字更直接：问题级交互系数 `λ₂₃ < 0`（即表现为干扰）的比例，7B/NQ 是 **66.10%**、3B/NQ 是 **61.84%**、3B/HotpotQA 是 **42.30%**、7B/HotpotQA 是 **67.24%**（图 2 里蓝色是负值即干扰、红色是正值即协同，两组数分别标在对应颜色的那一侧）。梯度角度分析显示，同类 token 的梯度方向高度对齐，而推理梯度与工具梯度**接近正交**。

**但这篇有六处必须照实说**：

1. **「13 个基准」是错的，实际是 7 个。** 我们最初那版中文译文写「13 个 benchmark」，论文正文 §6「Experiments」的 Datasets 一段写的是「We evaluate on seven benchmarks」，引言里写的是「seven large-scale tool-augmented QA benchmarks」，表 1 和表 2 也只有 7 列数据集。这篇译文后来已按 PDF 重写，页首的「译者按」把「7 个基准」「不含 NL2SQL」两条点在了前面，文末的「译者后记」还点名了那个梯度余弦公式「看起来很合理，但论文里根本没有它」 —— 旧版错在哪，现在仓库里能直接看到。

2. **6.35% 的对照基线是 Search-R1-GRPO，不是同表最强基线。** 复算：`(0.063 + 0.102 + 0.024 + 0.066) / 4 = 0.06375`。但如果按每个配置**同表最强基线**重算（3b-Instruct 最强是 GRPO 0.336；3b-Base 最强是 PPO-Ins 0.325；7b 两个配置最强都是 PPO-Base 0.431）：`(0.063 + 0.080 − 0.011 − 0.015) / 4 = 0.02925`。**同一批数据，换一个对照，平均增益从 6.4 个点掉到 2.9 个点。**

3. **在两个 7B 配置上，DART 输给同表的 Search-R1-PPO-Base。** 表 2 的 7 基准平均：7b-Base 的 DART 是 0.416，Search-R1-PPO-Base 是 0.431；7b-Instruct 的 DART 是 0.420，PPO-Base 是 0.431。论文摘要写的是「consistently outperforms baseline methods」，§6.1 写的是「consistently achieves substantial gains across all settings」—— 至少这两句需要打折扣，因为它们跟自己表里的行冲突。

4. **「多数问题表现为干扰」在四组配置里只成立三组。** 论文 §4.3 写的是「for most questions, the interference happen」。但在 3B/HotpotQA 这一组，干扰占比是 42.30%、协同占比是 57.70% —— **多数是协同，不是干扰**。所以这句话的准确范围是「四个模型×数据集组合里的三个」。

5. **诊断系统的名字和公式都不是旧版译文里写的那个。** 最初那版译文称之为「CEA（Capability Effect Attribution）」并给了一个「梯度幅值 × 余弦」的公式。论文里的系统叫 **LEAS（Linear Effect Attribution System）**，做法是在 logit 空间解一个线性方程组；论文全文没有出现「CEA」这个缩写，也没有那个余弦公式。这篇译文现已按 PDF 重写：页首「译者按」写明诊断系统叫 LEAS、判定干扰看的是交互项系数 λ₂₃ 的符号，文末「译者后记」点名那个余弦公式「看起来很合理，但论文里根本没有它」。

6. **作者单位与发表状态都不对，交叉引用也错位。** 论文署名是**中国人民大学 + 字节跳动（北京） + 字节跳动（圣何塞）**，标注为「Preprint. February 3, 2026.」；最初那版译文写的是「华为 + 上海交大 + 清华」与「ICLR 2026 Workshop」（我们只核对了 PDF 里的 v1）。这篇译文现已按 PDF 重写，页首就列对了机构与「预印本」这个评审状态，文末还留了「译注：论文自身的交叉引用错误」一节。另外，附录 G 说 LoRA 秩的消融「reported in Figure 10(A)」，但秩消融那张图是图 9，图 10 是检索准确率；§6.2 里还有一句「Moreover, in Appendix H.」是一个断句。

**能解决什么 / 代价是什么。** 这条路线解决的是**训练期**的干扰：它证明了推理和工具能力确实在抢同一块参数空间，并且给出了一个很轻的解法（两个 LoRA，秩 8 × 2）。代价也清楚：一是需要训练，推理期框架拿不到；二是它建立在「推理 token 和工具 token 能被干净切分」这个**假设**之上 —— 而 token 角色一旦交织，路由规则就得跟着变，这是方案的结构性前提，不是它的保证；三是它对**推理期**的「该不该查」一个字都没说 —— DART 解决的是「模型同时具备两种能力时怎么别互相干扰」，不是「这一刻该不该动用第二种能力」。

### 2.2 路线二：把「想多少」变成一个学出来的决策（自调节的规划器）

**机制。** 另一条完全不同的思路：**不设固定预算，设一个「决策器」**。

有一篇 2026 年 5 月的工作（SR²AM）把 agent 的决策拆成三个系统：**System I 反应式执行**（细粒度动作）、**System II 模拟式推理**（用世界模型预测下一步状态，据此做目标导向的规划）、**System III 自我调节**（一个学出来的 configurator，决定这一刻要不要规划、要规划多深）。关键在于：**System I / II / III 都被实现成同一条思维链里的不同阶段**，所以一个模型就能同时扮演三个角色。

**论文给的数字。** 在 11 个基准（数学、科学、表格分析、网页信息检索）上：SR²AM-v0.1-8B 的 Pass@1 是 57.0，和 120–355B 的系统有竞争力；SR²AM-v1.0-30B 是 71.3，和 685B 的 DeepSeek-V3.2（73.2）、1.0T 的 Kimi-K2.5（70.9）同一量级。同时**推理 token 少用 25.8%–95.3%**。

最有意思的一组数是强化学习带来的变化：平均规划深度从 1.67 步涨到 2.05 步，**涨幅 22.8%**（复算：`(2.05 − 1.67) / 1.67 = 22.75%`）；而规划**频率**只动了 2.0 个百分点（图里「不规划」的那部分占比从 15.6% 降到 13.6%）。也就是说，**模型学会的是「往前看得更远」，不是「更频繁地规划」**。

**但这篇有三处必须照实说**：

1. **作者单位是错的。** 最初那版译文写「MBZUAI + Petuum」，论文写的是 **Institute of Foundation Models (IFM) + Carnegie Mellon University**。这篇译文后来已按 PDF 重写，页首「译者按」把「+2.0 个百分点」「区间不给端点」「唯一被点名的具体对比」三处最容易引错的地方点在了前面，文末「译者后记」也逐条点了出来。

2. **「+2.0%」的单位是百分点，而且方向和字面意思相反。** 论文原文是「planning frequency grows only 2.0 percentage points」。按图 4 左图的口径，「不规划」的那部分轮次占比是 15.6% → 13.6%，所以**规划频率上升 2.0 个百分点**；最初那版译文写成「planning frequency only +2.0%」丢掉了百分点这个单位。

3. **25.8%–95.3% 这个区间的两个端点没有说是哪两个模型。** 论文正文只给了一个具体对比：SR²AM-v1.0-30B 用 5,518 个推理 token，MiroThinker-v1.5-30B 用 11,295 个，**少 51.2%**（复算：`1 − 5518/11295 = 51.2%`）。区间的两个端点是哪个对哪个，论文正文没点明。

**能解决什么 / 代价是什么。** 这条路线解决的是**「想多少」随任务变**这件事 —— 而且是学出来的，不用手写规则。代价是要训练（先监督微调再强化学习），推理期框架拿不到；而且它管的是「规划深度」，不是 provider 侧的思考 token 上限 —— 这两件事在实现上是不同的开关。

### 2.3 路线三：把「想」和「做」拆成两段（规划器 + 执行器）

**机制。** 第三条路线更朴素：**长链任务里，思考和执行应该分开**。有一篇 2025 年 3 月的工作（Plan-and-Act）把 agent 拆成 PLANNER（输出结构化的「Step 1 / Step 2 / …」）和 EXECUTOR（把当前这一步落成具体动作），并且每执行一步就**重新规划一次**，把新观察到的实体注入后续步骤。

**论文给的数字。** WebArena-Lite（165 题）上最终 57.58%，是新的 SOTA（对照组 WebRL-3.1-70B 是 49.1%）。完整 WebArena 上 45.7（Llama-70B）/ 48.15（QWQ-32B）。WebVoyager 上 58.08（8B 模型）/ 81.36（QWQ-32B）。

更值得注意的是它的**增量归因**，因为它把「规划」这件事拆成了可以逐段加钱的台阶：静态规划器 + 数据扩充做到 43.63，加动态重规划到 **53.94（+10.31）**，再加思维链到 **57.58**。

**但这篇有两处必须照实说**：

1. **论文正文说思维链「improves performance by 4.36%」，但它自己的表算出来是 3.64 个点。** 表 1 的第 12 行（+ Dynamic Replanning）是 53.94，第 13 行（+ CoT）是 57.58，`57.58 − 53.94 = 3.64`。同一篇里另外两个增量都是对得上的 —— 动态重规划 `53.94 − 43.63 = 10.31`（正文说 10.31%）、超 SOTA `53.94 − 49.1 = 4.84`（正文说 4.84%），只有思维链这一处对不上。

2. **最初那版译文里的那张对比表在论文里找不到出处。** 旧版译文写「ReAct 34.5% / AgentOccam 45.0% / WebPilot 51.2% / AdaPlanner 48.0% / ADaPT 53.0%」。论文表 1 的 ReAct 式基线是 9.85 / 36.36 / 36.97；WebPilot 是 37.2；AgentOccam 出现在完整 WebArena 的表 3 里是 43.1（AgentOccam-Judge 45.7）；**AdaPlanner 和 ADaPT 这两行论文的结果表里根本没有** —— 这两个方法名只在相关工作正文里被定性讨论过（AdaPlanner 有 In-Plan / Out-of-Plan Refiner，ADaPT 在执行器失败时递归分解），论文没给它们任何准确率；而旧版译文那三个数 34.5 / 48.0 / 53.0 在论文全文 0 命中。所以旧版译文的「+23% on WebArena-Lite（57.58% vs 34.5%）」和「+13% on WebVoyager（81.36% vs 68.2%）」都失去参照物 —— 表 4 里没有 68.2 这个数。这篇译文后来已按 PDF 重写，页首「译者按」把「AdaPlanner 与 ADaPT 没有任何准确率数字」「表 4 里没有 68.2」写在了前面，文末「译者后记」又点了一次。

**能解决什么 / 代价是什么。** 这条路线解决的是**长链任务里「想」和「做」互相打断**的问题：单 agent 边想边做容易陷进局部分支。它的代价在论文里被诚实地写出来了 —— **每执行一个动作就重规划一次可能非常低效**，作者自己把「让 EXECUTOR 决定何时需要重规划」列为未来工作。对我们的意义是：**「什么时候该想」这个问题，被这条路线从架构上绕开了** —— 它不要求模型在同一条链里同时又想又查，而是把两件事分开。

### 2.4 路线四：查错了能改回来（工具反馈驱动的一次反射）

**机制。** 第四条路线针对的是 1.3 里那个「模型不知道自己不知道」的另一面：**如果它查错了，至少要能改回来**。

有一篇 KDD 2025 的工作（Tool-MVR）做了两件事：**MAMV（多智能体元验证）** 用多组验证器把工具指令数据里的幻觉 API 调用筛掉（ToolBench-V）；**EXPLORE（基于探索的反射学习）** 用「Error → Reflection → Correction」的范式造反射数据（ToolBench-R），让模型从工具的执行反馈里学。

**论文给的数字。** StableToolBench 的通过率：Tool-MVR(Q) **83.8%**、Tool-MVR(L) 80.5%，对照 GPT-4 68.5、GPT-3.5 43.9、ToolLLM(Q) 59.9。在它们自己造的 RefineToolBench 上，**错误纠正率 58.9%**（Tool-MVR(Q)），错误识别率 67.5%，而 ToolLLM(Q) 只有 9.1%。效率上，平均每个任务 3.48–3.99 次 API 调用，比 ToolLLM 少 37.4%、比 GPT-4 少 31.4%。

**但这篇有两处必须照实说**：

1. **最初那版译文把两个百分比的对象对调了。** 论文原文是「**37.4% 比 ToolLLM、31.4% 比 GPT-4**」；旧版译文把 −31.4% 挂在「更高效」那栏却没写对谁。同样地，旧版译文表里把「+15.3%」放在 GPT-4 那列、「+23.9%」放在 Tool-MVR 那列，论文是反过来的：复算 `83.8 − 68.5 = 15.3`（超 GPT-4）、`83.8 − 59.9 = 23.9`（超 ToolLLM(Q)）。这篇译文后来已按 PDF 重写，页首「译者按」把「37.4% 比 ToolLLM、31.4% 比 GPT-4」写在了最前面。

2. **「小模型 + 强反射 > 大模型」这句话只在一个指标上成立，而且同一张表还藏着一条反向结论。** Tool-MVR(Q) 的纠正率 58.9% 比 GPT-4 的 51.1% 高 7.8 个点 —— 这条成立。但同一张表上，**ToolLLM(Q) 的 9.1% 比完全没微调的 Qwen-2.5-7B 的 35.4% 还低 26.3 个点**。也就是说：静态模仿学习不只是「学不会改」，它把模型本来就会的纠错能力也一并弄没了。这对我们最有启发 —— **反射能力是会退化、会需要专门维护的资产，不是「模型越大越有」**。

**能解决什么 / 代价是什么。** 这条路线解决的是**「查错了之后能不能止血」**，而不是「该不该查」。代价是训练成本（要造数据、要微调）；而且它整条思路都建立在「有工具反馈可读」的前提上 —— 没有反馈可读的场景（纯推理任务）整条路线不适用。

### 2.5 路线五：把「思考」当成可消融的变量，而不是一个设定值

**机制。** 最后一条路线是方法论层面的：**不要问「这个模型该想多少」，要问「把思考关掉/调小之后，准确率怎么变」**。

那篇 GAIA 论文做的事情就是这个：把「模型规模」「显式思考」「工具使用」三个因素拆成可控的格子，跑完整交叉，结论是——**工具使用是最大且最稳定的增益来源；显式思考的效应高度依赖配置和难度**。具体到 Agentic 框架里：4B-Instruct + 工具的 planner-only 配置拿到 **18.18%**，而 32B 不带工具（开思考）只有 **12.73%** —— 小模型 + 工具赢了大模型。

**但这篇有两处必须照实说**：

1. **最初那版译文的结论方向和论文对最大的模型的结论正好相反。** 旧版译文写「思考应放在 orchestrator，sub-agent 别让它 think」。论文的分档是 no thinking / planner-only / full thinking，而且对最大的模型结论相反：**32B 在 agent 框架里最好的是完全不思考的 25.45%**，planner-only 20.61%、full 23.03%，两个都比不思考低。论文的结论句是「explicit thinking should be applied selectively」（显式思考应当被选择性地使用），并且明确指出「即便是最大的模型，在 agentic 设置里也在关闭思考时取得最好成绩」。旧版译文那条「实践意义」是译者自己的推论，不是论文的结论。这篇译文后来已按 PDF 重写：页首「译者按」写明上一版描述的是 arXiv v2 的框架、那些在本地 v1 里都不存在，文末还有一张「与上一版译文的差异清单」对照表，逐条列了旧版错在哪。

2. **「4B + tools > 32B no tools」成立，但要说清对照的是哪一格。** `18.18% > 12.73%`，差 5.45 个点。12.73% 是 32B **开思考**不带工具那一格；32B 不开思考不带工具是 9.70%。拿哪一格当对照，决定了这个结论的强度。

**能解决什么 / 代价是什么。** 这条路线不提供机制，提供的是**方法**：思考预算不该被拍脑袋定，该被消融出来。它的代价是评测成本 —— 每个「模型 × 思考档位 × 任务难度」的格子都要跑一遍完整基准。而且它给我们的一个反向提醒是：**开思考不只花钱，它还可能降低准确率**。

### 2.6 五条路线放在一起看

| 路线 | 管的是哪一段 | 需要训练吗 | 推理期框架能用吗 |
|---|---|---|---|
| DART（参数解耦） | 训练期的能力干扰 | 要 | 不能 |
| 自调节规划器 | 规划深度与频率 | 要 | 不能 |
| 规划器 + 执行器 | 长链任务的想 / 做分离 | 要（规划器要） | 能（但要自己写规划器） |
| 工具反射 | 查错了能不能改 | 要 | 不能（但「查错要能改」这条原则能借） |
| 消融式标定 | 「该想多少」这个数从哪来 | 不用，但要评测 | 能 |

**留给推理期框架的，是三条原则**：

1. **「想多少」不是一个数，是一个按任务和模型分档的函数**（2.2、2.5）。
2. **「该不该查」必须有外部信号，不能指望模型自己判断**（1.3、2.4）。
3. **思考和工具两条能力要分开度量，否则你分不清是谁在拖后腿**（2.1）。

## 三、关键设计考量

这一节是全文的重心。我们讲的不全是理论，而是**这八个判断是怎么来的**，以及每个判断背后我们放弃掉了什么。

### 3.1 思考预算该由谁定：固定 / 按任务分档 / 按模型分档

三种粒度：

- **固定一个值**：最简单的实现，也是最贵的默认。适合能明确知道「这个 agent 只干一件事」的场合。
- **按模型分档**：同一个任务，换个模型该想多少不一样 —— 大模型可能不需要那么多显式思考（2.5 里 32B 不思考最好），小模型可能需要更多外部脚手架。
- **按任务分档**：同一个模型，不同任务该想多少差几个数量级（1.4）。这是收益最大的一档，也是最难的一档。

**我们的选择是：先按模型分档，再按任务分档。**

先按模型分档的理由很实际 —— **模型换掉的时候，档位表必须跟着换**。一个「重推理」档在 32B 上可能是负收益（2.5 的消融已经量到了），在 4B 上却是正收益。如果只有一个全局档位，每换一次模型就要重新标定一次。

按任务分档放在第二层，是因为**任务的粒度比模型的粒度不稳定**。「这是个改 bug 的任务」还是「这是个重构任务」，谁来判？模型判就是把它变回了「该不该想」这个我们本来想绕开的问题；规则判就要写一套规则，而规则会过期。

**代价是：我们今天在「按模型分档」这层就停住了，而且连这一层都没接到线上（4.2）。** 任务分档是彻底没做的。这不是「先不做」，是「顺序上必须先做模型分档」—— 没有按模型分档的基准数据，按任务分档就是在一堆没有基线的数字上做微调。

### 3.2 提示词约束与预算约束的分工

这是最容易搞混的一层。**提示词是软的，预算参数是硬的。** 两者的职责必须分开：

| | 提示词 | 预算参数 |
|---|---|---|
| 管什么 | **该不该**查、查完该不该反思 | **能花多少** |
| 违反了会怎样 | 模型可能不听 | 一定被拦住 |
| 谁来执行 | 模型 | 引擎 / provider |

我们把「该查的时候查」写成提示词（4.3），把「还剩多少」做成引擎里的硬检查（4.6），中间没有第三种机制。

**为什么不把「该不该查」也做成硬规则？** 因为 1.3 说了：模型不知道自己不知道。如果引擎要替模型判断「该不该查」，引擎就得自己理解任务语义 —— 那就变成在写一个规则系统去替代模型。我们试过的那条路（任务拆分那一篇里的规则化拆分器）已经证明了这有多贵。

**为什么不用硬参数去管「该不该想」？** provider 侧的思考上限是硬的，但它管的是「最多能想多少」，不是「该不该想」。**把「该不该想」做成硬参数，在 provider 侧只有一种实现：直接关掉思考。** 那不是预算，那是开关。

### 3.3 「该不该查」怎么变成可检测的信号

3.2 说了不该用规则去判。那用什么？

**答案：不是判「该不该查」，而是判「这次查有没有产生新信息」。**

这是我们从引擎这一侧唯一能可靠测到的东西：

- **工具调用失败了** —— 这是最硬的信号，工具自己说的。
- **工具返回了空 / 没命中** —— 语义模糊，不同工具的含义不一样。
- **连续几轮没有产生新信息** —— 这个我们已经在做了。

第三种是最有价值的，因为它**不需要理解任务**。判断「这一轮有没有带来新东西」是个结构问题：文件有没有变、命令有没有产生新输出、查询有没有命中新的实体。这跟任务是什么无关。

我们把这个判断做成了 `ProgressLoopDetector` 里的 `noNewInfoThreshold`（默认 3 轮）。它的作用不是「叫停」，而是**先把模型往「该查了」的方向推**。

**代价：**「新信息」是个粗粒度的概念。模型换了个措辞重述同一件事，在指纹层面是新内容、在事实上不是。这种情况下我们不会叫停 —— 误报成本比漏报高。

### 3.4 三种硬约束的优先序

1.5 说它们会打架。那谁说了算？

**我们的顺序是：先轮次、再墙钟、最后花费。** 理由是**从便宜到贵**：

- 轮次是**计数**，判定是零成本的（一个整数比较），而且它的语义最清楚（「你最多还能调几次模型」）。
- 墙钟是**测量**，判定要读时钟，而且它的语义最模糊（「你还有两分钟」对模型来说很难转化成行为）。
- 花费是**估计**，我们自己的价格表就是估算的，而且它是最容易被模型误解成「我可以少花点就多跑几轮」的一个。

**但这个顺序目前是代码位置的副产物，不是写下来的仲裁规则。** 轮次检查和墙钟检查是 `QueryEngine` 里两个独立的 `if`，都在「一轮即将开始」那个分支里，谁先命中算谁。这个顺序恰好是对的，但它没有被写下来 —— 下一次有人调整这两段代码的位置，仲裁顺序就跟着变了，而且没人会发现。

**这条要改。** 一个隐式的优先级是**最容易被改坏的东西**。

### 3.5 推理参数变更的可观测性：改了预算之后怎么知道变好了

这是整节里最被低估的一条。

我们改一个推理参数（温度、思考上限、轮次上限），**怎么知道变好了？**

需要三样东西：

1. **一个 before/after 的对照口径**。同一个任务集、同一个模型、只改一个旋钮。
2. **一个比「准确率」更敏感的指标**。因为改预算通常带来的不是准确率的大幅变化，而是**成本与准确率的交换**。只看准确率，你会看到一个「几乎没变」的结论，然后丢掉那个 30% 的成本改善。
3. **一个能分层的口径**。整体准确率会掩盖掉「简单任务变好、难任务变差」这种结构变化。

**我们今天这三样都没有。** 而且更麻烦的是：由于 `Variant` 的四个旋钮**根本没有变成请求参数**（4.2），连「改了什么」这个记录都不存在。

**代价**：这意味着今天任何关于「我们把推理参数调过了」的陈述，都是无法验证的。**这是所有其他设计考量的前提** —— 没有量具，前面所有关于「该给多少」的讨论都只能停在纸面。

### 3.6 预算告警要发生在最后一个 1/5，而不是最后一刻

1.6 说过，硬上限之前必须有一级「收尾」信号。我们的做法是**在预算的最后五分之一开始提醒**。

为什么是 1/5 而不是更晚？因为**模型需要时间把提醒转化成行动**。模型读完提醒、决定怎么收尾、输出一段完整的收尾文字、再写一条工具结果 —— 这串动作本身要花时间。如果在最后一刻才提醒，模型收到的时候已经没有预算了，提醒就白给了。

为什么不能更早？因为更早提醒等于更早催命 —— 一个还有 8 分钟的轮次被告知「快收尾」，模型会草草收工，白白浪费了后面的时间。

**代价：**这个 1/5 是一个常数，不随任务长度变。一个 3 步就完事的任务，1/5 可能就是 0.6 步 —— 提醒来得太早；一个 200 步的长任务，1/5 就是 40 步 —— 提醒来得正好。

### 3.7 模型能力不一样时，同一套提示词够用吗？

**不够。** 2.5 的消融已经量到了：同一个模型，思考开与不开，效果差几个点，且方向随任务难度翻转。

但「按模型分叉提示词」这件事有个陷阱：**分叉的维护成本不是线性的**。

我们曾经准备做按模型分叉的提示词覆盖 —— 代码在仓里，`HarnessProfile` 这一族把「这个模型该有的行为习惯」做成了可注册的覆盖层，`AnthropicSonnet46Profile` 里甚至已经写好了一段非常好的提示词（4.8 引）。但那套东西**没有生产调用者**，原因不是写错了，是**没人接线**。

更麻烦的是第二层成本：**分叉之后，「同一套提示词」这个基准就没了**。你没法再拿 A 模型的提示词在 B 模型上测，然后说「分叉带来了提升」—— 因为基准本身变了。

**我们的结论：先做参数分叉，不做提示词分叉。** 参数分叉（给不同模型不同的思考上限）的成本低得多 —— 它不改变你测的东西，只改变你花多少。而提示词分叉要等到参数分叉的观测面装上之后（3.5），否则你分不清收益来自提示词还是来自参数。

### 3.8 「预算」是配置还是运行时状态？

最后一个考量，也是最容易被忽略的。

**预算有两个来源，混在一起会出事**：

- **静态预算**：这一轮最多多少轮、多少秒 —— 用户在设置里配的（我们的轮次上限默认无上限，墙钟默认 10 分钟）。
- **动态预算**：模型自己消耗了多少、上下文还剩多少 —— 引擎测出来的。

我们踩过的坑是：**只做静态预算，模型会在静态预算里把动态预算烧光**。一个宽的轮次上限配上 1M 的上下文窗口，模型完全可以在第三轮就把上下文写满，然后用剩下的轮次在压缩后的上下文里反复重试 —— 每轮都「合法」。

**正确的形态是动态的**：静态预算给上限，动态预算给当前剩余量，而**当前剩余量必须写进给模型的提示里**（3.6 那条提醒就是它的一个特例）。

**这条已经部分实现了**：我们的 `maxTurnMillis` 是在「每一轮即将开始时」读的，所以改设置能立刻影响下一轮，而不是要等下一条用户消息。但**上下文剩余量没有进入这个体系** —— 我们算得出上下文占了多少百分比，却没把它变成模型能看见的信号。

**代价**：模型在上下文快满的时候不会主动收尾，它会继续往里写，直到压缩器替它收。

## 四、AetherCode 的实现

### 4.1 我们现在的样子

先给一张图。这是**当前真实的生产路径**（Java 侧），不是设计草图：

```mermaid
graph TD
  A["用户一次提问"] --> B["QueryEngine 起一轮"]
  B --> C["系统提示词：先想还是先查"]
  B --> D["模型一次响应"]
  D --> E["文本 + 工具调用"]
  E --> F{"还有工具调用？"}
  F -->|"有"| G["执行工具，结果写回上下文"]
  G --> D
  F -->|"没有"| H["本轮结束"]
  B --> I["三种硬约束：轮次 / 墙钟 / 花费"]
  I -->|"进入最后 1/5"| J["注入收尾指令"]
  J --> D
  I -->|"撞到硬上限"| K["SideNote + RunEnd，本轮有意未完成"]
```

这张图里有三个值得注意的地方：

1. **「推理」不在图上。** 模型怎么想的，我们看不见。
2. **收尾指令是喂回给模型的一次普通输入**，不是引擎的强制动作 —— 引擎没有「强制模型收尾」的能力。
3. **硬上限的兜底只有一档**：到了就是到了。我们没有「预算不足时降级到更省的做法」这层。

### 4.2 推理预算：配置位存在，但没有接到线上

先回答那个最直接的问题：**推理预算在哪配？**

在 `aethercode-core` 的 `providers` 包里，`Variant` 这条记录把四个旋钮捆在一起 —— 温度、输出上限、思考预算、是否开扩展思考。四个 bundled 预设：

| 预设 | temperature | maxTokens | reasoningBudget | extendedThinking |
|---|---:|---:|---:|---|
| `LOW` | 0.3 | 16 000 | null | false |
| `MEDIUM` / `DEFAULT` | 0.7 | 32 000 | null | false |
| `HIGH` | 1.0 | 48 000 | null | false |
| `XHIGH` | 1.0 | 64 000 | **8 192** | **true** |

只有 `XHIGH` 设了思考预算：

```java
    /** R285: an "xhigh" preset. Maximum temperature
     *  plus an 8K reasoning budget (Claude
     *  Code-style "extended thinking" toggle). For
     *  deep research and hard open-ended
     *  questions — the most expensive preset, the
     *  user is opting in knowingly. */
    public static final Variant XHIGH = new Variant(
            "xhigh",
            "Maximum reasoning (temperature=1.0 + 8K thinking budget). The most expensive preset.",
            1.0,
            64_000,
            8_192,
            true);
```

**默认值是「没有思考预算」**：`DEFAULT` 这条预设的 `reasoningBudget` 是 `null`、`extendedThinking` 是 `false`。也就是说，走默认路径的调用**不会向 provider 请求任何思考预算**。

**按模型还是全局？** 两者都有，但解析顺序是四级的：**模型级 → provider 级 → 内置四档 → `Variant.DEFAULT` 兜底**（`ProviderSpec.variantFor` 就是这条链）。模型级写在 `providers.yaml` 的 `providers[].models[].variants` 下，provider 级写在 `providers[].variants` 下；一个模型不声明自己的 `variants` 块时，直接继承内置四档。

**在哪一层判定「按任务类型区分」？** **没有这一层。** 今天的分档只有一维：用户在 TUI / Desktop 里手动选 low / medium / high / xhigh。没有引擎侧的「这个任务简单 / 困难」判定，没有自动分档。

**然后是最扎手的一段：这个配置位没有接到线上。**

`ChatClient.Options` 这个记录 —— 所有出站请求参数的唯一载体 —— 里面没有思考预算这个字段：

```java
    /** Common parameters; transport-agnostic. R136.4: the
     *  record now also carries {@code contextWindow} so
     *  downstream callers (engine, compactor) can plan
     *  token budgets without re-querying the provider
     *  spec. Old 4-arg callers get the deprecated
     *  overload; new code should always pass the
     *  context window explicitly. */
    record Options(
            String apiKey,
            String baseUrl,
            int maxTokens,
            int contextWindow,
            double temperature
    ) {
        public static Options defaults() {
            return new Options(System.getenv("ANTHROPIC_API_KEY"),
                    "https://api.anthropic.com", 8000, 200_000, 1.0);
        }
```

而真正组装请求参数的 `SpringAiChatClient` 构造函数，下发的只有三个字段：

```java
        OpenAiChatOptions chatOptions = OpenAiChatOptions.builder()
                .model(this.model)
                // R136.4: if maxTokens is 0, fall back to 64K (was
                // 1024). Models that publish a 512K ceiling (MiniMax
                // M3) get the full 512K via the model-specific
                // default; 64K is the safe per-call cap for any
                // model whose ceiling we don't know.
                .maxTokens(this.options.maxTokens() > 0 ? this.options.maxTokens() : 65_536)
                .temperature(Double.isNaN(this.options.temperature()) ? 1.0 : this.options.temperature())
                .build();
```

**没有思考预算，没有扩展思考开关。** 而且再往上一层看，`SpringAiChatClient.forProvider` 连 `Variant` 都不看 —— 它用的是模型注册表里的 `maxOutput`，温度是写死的 `1.0`。`switchProvider` 这个 RPC 虽然会先 `engine.setVariant(variantName)` 再重建客户端，但重建路径不经过 `Variant`。

最后是「那它去哪儿了」。`getActiveVariant()` 在整个 `src/main` 里的调用点只有三个，**全在协议层**，用途是拼 RPC 响应：

```java
        org.aethercode.core.providers.Variant activeVariant = engine.getActiveVariant();
        java.util.Map<String, Object> variantRow = new java.util.LinkedHashMap<>();
        variantRow.put("name", activeVariant.name());
        variantRow.put("description", activeVariant.description());
        variantRow.put("temperature", activeVariant.temperature());
        variantRow.put("maxTokens", activeVariant.maxTokens());
        variantRow.put("reasoningBudget", activeVariant.reasoningBudget());
        variantRow.put("extendedThinking", activeVariant.extendedThinking());
        resp.put("activeVariant", variantRow);
        return resp;
```

**结论：Java 侧今天的「思考预算」是一个显示面，不是一个执行面。** 用户在 TUI 里选 `xhigh`，界面上的 `+ think` 标记会变，`reasoningBudget: 8192` 会出现在 RPC 响应里 —— 但**没有任何一个字节把它带给 provider**。★ **这里要分清两件事**：请求本身**确实**带 `maxTokens` 与 `temperature`（4.2 那个构造函数里发了这两个），但走 `forProvider` 时下发的是**模型注册表里的 `maxOutput`** 与**写死的 `1.0`**，**不是 `Variant` 上的那两个旋钮**；而 `reasoningBudget` 与 `extendedThinking` **连字段都没有**——整个 provider 适配层里搜不到这两个名字。

这不是一个「忘了接线」的小 bug，而是一个**设计上的空洞**：我们把旋钮的**名字、取值、解析顺序、传输协议、渲染**全做完了，唯独没有做**生效**。而没有生效的旋钮比没有旋钮更糟 —— 用户会以为自己在控制推理预算。

### 4.3 提示词这一侧：我们怎么要求「该查的时候查」

引擎不管「该不该查」（3.2），所以这一层全部落在系统提示词上。

我们写在 `defaultWorkflow()` 里的 Phase 2，整段的立场是**「先看再改，不要凭记忆改」**：

```java
                Phase 2 — Explore (read before write)
                - Before editing a file, read it (or the relevant section). Never edit
                  a file based on what you "think" it contains. File contents change
                  between sessions and between projects; what you remember from
                  earlier in the same conversation may already be stale.
                - For a new project: read the README, the build file
                  (pom.xml / package.json / Cargo.toml / build.gradle / etc.), and
                  one or two representative source files. Identify the test command
                  and the directory layout before you start changing things.
                - For a known project: still read the file you're about to edit.
                  The line numbers in your memory are from a previous read; they
                  may be stale.
                - Never invent file paths or line numbers. If you're not sure, call
                  `file_read` or `file_search` first. "I think it's line 42" is
                  worse than "let me read the file to find the right line".
```

三句话，三个层次：**动手前先读**（不许凭印象改）、**上下文可能已经过期**（会话之间文件会变）、**不确定就去查而不是猜一个行号**。

身份段里还有一条同向的规则（第 4 条「尊重用户的工作目录」）：**不确定要做什么的时候，先读项目再动手，而不是猜 —— 猜了产生的 diff 要用户去 revert。** 这句话是对着用户的钱说的：我们不只是在保护正确性，我们是在保护用户的返工时间。

**什么时候该先想、什么时候可以直接动手**，我们也写清楚了 —— `defaultDesignFirst()` 里的 design-first 段规定：非平凡任务（跨 1-2 个以上文件、跨多个关注点、有不止一种合理实现、预计要超过约 30 分钟）**先给设计再调任何工具**；但有三条可以跳过设计这一步 —— 单行 / 单函数的明显修复、单次只读检查（读一个文件、总结、完事）、以及用户明说「别设计直接做」**或**「接下来 N 轮不用确认」。**把「可以不想」的出口也写出来，是为了防止「该想就想」被执行成「什么都先来一遍」。** 这正是 2.5 那篇论文量到的东西：**把思考当成默认之后，它自己会膨胀。**

**代价：这些都是软约束。** 提示词没有强制力，模型可以不听。我们没有任何机制能验证「模型这次到底查没查」—— 只能从工具调用序列里事后推断。这和 3.5 是同一个洞：**没有量具**。

### 4.4 一轮里「推理」和「工具调用」是什么关系

先答一个具体问题：**一次 assistant 消息里能同时有推理和工具调用吗？**

**在 runtime 这一侧的消息模型里，能。** `AIMessage` 有一个 `Optional<String> reasoning` 字段和一个 `List<ToolCall> toolCalls` 字段，而且有一个把两者一起塞进同一条消息的工厂方法：

```java
    public static AIMessage withReasoning(String reasoning, String content, List<ToolCall> toolCalls) {
        return new AIMessage(
                java.util.UUID.randomUUID().toString(),
                Optional.empty(),
                content == null ? "" : content,
                content == null ? List.of() : List.of(new TextBlock(content)),
                toolCalls == null ? List.of() : toolCalls,
                Optional.ofNullable(reasoning),
                Optional.empty());
    }
```

**但 core 这一侧的消息模型里，没有「推理」这个东西。** `ContentBlock` 是一个密封接口，只有三个变体：

```java
@JsonTypeInfo(use = JsonTypeInfo.Id.NAME, property = "type")
@JsonSubTypes({
        @JsonSubTypes.Type(value = ContentBlock.TextBlock.class,      name = "text"),
        @JsonSubTypes.Type(value = ContentBlock.ToolUseBlock.class,   name = "tool_use"),
        @JsonSubTypes.Type(value = ContentBlock.ToolResultBlock.class,name = "tool_result")
})
public sealed interface ContentBlock
        permits ContentBlock.TextBlock, ContentBlock.ToolUseBlock, ContentBlock.ToolResultBlock {
```

text / tool_use / tool_result —— **没有 thinking 变体**。这不是「忘了加」，加进去要动序列化、要动 provider 适配、要动渲染。

而且再往上一层看，**`StreamEvent` 里也没有推理事件**：事件类型里有 `TextDelta`、`ToolUseStart`、`ToolResult`、`RunEnd`、`SideNote`，但没有 reasoning 那一类。**推理不是事件流里的一等公民，渲染器拿不到它。**

所以完整答案是：

- **数据模型上**（runtime 侧）一条 assistant 消息可以同时带推理和工具调用；
- **引擎主循环上**（core 侧）一次响应就是「文本 + 工具调用」两件事，**推理既不在消息模型里，也不在事件流里**；
- **链路上**我们走的是 OpenAI 兼容协议，`OpenAiChatOptions` 没有 Anthropic 那种 thinking block 的位置。

**代价**：用户在 TUI 里看不到模型在想什么。这对「思考预算」这个题目来说是个硬伤 —— **我们要给用户一个「让 agent 多想」的开关，但用户连「它到底想了没有」都看不见**。这两件事必须一起解决，否则预算就只是个数字。

### 4.5 三种硬约束的完整常量表

这张表是这一节最实用的部分。这四个来源能改这些值，优先级从高到低是：RPC（运行时）> CLI 参数 > 环境变量 > 内置默认。

| 约束 | 常量 / 开关 | 值 | 谁注入 |
|---|---|---|---|
| **轮次上限** | `QueryEngine.maxTurnsPerQuery` | 默认 **−1**（无上限） | CLI `--max-turns`（默认 0 = 无上限）/ `AETHERCODE_MAX_TURNS`；`AetherCodeEngine.Builder.maxTurnsPerQuery`（> 0 才生效）；RPC `setTurnBudget` 的 `maxTurns` |
| **墙钟预算** | `QueryEngine.DEFAULT_MAX_TURN_MILLIS` | **600 000 ms（10 分钟）** | `AetherCodeEngine.Builder.maxTurnSeconds`（≥ 0 才生效）；RPC `setTurnBudget` 的 `maxTurnSeconds`；CLI `--max-turn-seconds`（默认 −1 = 未设，解析后回落到 600）/ `AETHERCODE_MAX_TURN_SECONDS` |
| **循环检测** | `ProgressLoopDetector.Builder` 的 `window` / `fingerprintThreshold` / `sameErrorThreshold` | **8 / 3 / 3** | CLI `--loop-detect-window`（8）/ `--loop-detect-threshold`（3） |
| **循环检测** | `longOutputThreshold` / `longOutputConsecutive` | **1500 / 1** | 同上 builder |
| **循环检测** | `emptyInputStreakThreshold` / `noNewInfoThreshold` | **2 / 3** | 同上 builder |
| **阶段花费预算** | `PhaseTracker.setBudget(phase, maxToolCalls, maxCostUsd)` | 0 = 不限 | RPC（`AetherCodeMethods`）；由 `PhaseBudgetHook` 在 `PRE_TOOL_USE` 上执行 |
| **子智能体 token** | `SubagentRegistry` 的每 agent token 预算 | 0 = 不限 | 注册时传入 |
| **出站输出上限** | `SpringAiChatClient` 的 `maxTokens` | 缺省 **65 536** | `SpringAiChatClient.minimaxDefaults()` = 65536 / 1 000 000 / 1.0；`--max-tokens` |
| **首包超时** | `SpringAiChatClient.FIRST_CHUNK_TIMEOUT_MS_DEFAULT` | **180 000 ms** | JVM 环境变量 `AETHERCODE_R744_FIRST_CHUNK_TIMEOUT_MS` 可覆盖 |

**两个必须说明的口径**：

1. **轮次上限的默认值是「无上限」**，不是某个数。CLI 的 `--max-turns` 默认是 0，解析后仍然是 0（0 = 无上限），引擎里存的是 −1。也就是说**默认配置下，轮次上没有闸门**，兜底只有墙钟（10 分钟）和循环检测。

2. **墙钟预算是「一个用户轮次」的总时长，不是「一次模型调用」的时长**。它从这一轮开始计时，跨过所有模型调用和工具执行。

### 4.6 「预算超了怎么办」：一级告警 + 一级硬停

两级机制。

**第一级：在预算的最后 1/5 给模型一条收尾指令。** 这条指令是文本，会作为普通输入回到对话里：

```java
        long millis = maxTurnMillis;
        if (millis > 0) {
            long remainingMs = millis - elapsedMillis;
            if (remainingMs <= millis / 5) {
                if (sb.length() > 0) sb.append("\n\n");
                sb.append("""
                # Turn time budget (R417, per-turn)

                This turn has a hard budget of %d seconds of wall-clock time and about %d of
                them are left. The budget is about WALL CLOCK, not about calls: a long build,
                a slow network and a long search all spend it.
                FINISH the step you are on, then report what is done and what is not. If the
                work does not fit in the time left, say so plainly — the user can continue
                the task in a new turn. Do NOT start a verification pass you cannot finish.""".formatted(
                        millis / 1000, Math.max(remainingMs / 1000, 0)));
            }
        }
```

这段文字有三个设计点：**它说清楚量纲是墙钟不是调用次数**（不然模型会以为多调几次没关系）；**它要求「收尾」而不是「继续」**；**它明确禁止「开一个你完不成的验证流程」** —— 这是我们最常见的一种烧钱方式。

轮次那条指令是同一个套路、另一个量纲：「你有 N 轮，已经用掉多少，剩下的要花在**完成**上而不是**探索**上；如果活儿装不下，直说装不下，用户可以开新一轮。」

**第二级：撞到硬上限，停。** 停的方式不是抛异常，而是发一条 `SideNote` 再发 `RunEnd`，并且 `stopReason` 说清楚是哪个上限：

```java
                        if (maxTurnsPerQuery > 0 && turnsTaken >= maxTurnsPerQuery) {
                            emit(new StreamEvent.SideNote(
                                    "max_iterations",
                                    "R416: this turn reached its budget of " + maxTurnsPerQuery
                                            + " model turns, so it is being stopped. The work is "
                                            + "unfinished on purpose — nothing was lost. Ask for the "
                                            + "rest, or narrow the request."));
                            stopReason = "max_iterations: the turn reached its budget of "
                                    + maxTurnsPerQuery + " model turns";
                            finished = true;
                            emit(new StreamEvent.RunEnd(stopReason, lastAssistantBlocks));
```

**「unfinished on purpose — nothing was lost」** 这句话是刻意的。预算耗尽不是失败，是这一轮的设计边界。把话说成「失败」会让用户以为要重新开始；说成「有意留到下一轮」才符合「一轮一个任务」的语义。墙钟那条的措辞一样，只是换成了时间。

**代价 —— 这一节的代价是最实在的**：

- **第一级是软的。** 指令发出去了，模型可能不听。我们的引擎没有「强制模型收尾」的能力，它只能把话说到。
- **第二级是硬的，但代价是这一轮的工作真的断了。** 没有降级路径 —— 不会自动切到更省的策略、不会把已完成的中间产物固化成一份可续的状态。
- **1/5 这个常数不随任务长度变**（3.6 已经说过）。

### 4.7 TypeScript 侧：effort 这一层是显示面

**Java 侧和 TypeScript 侧必须分开说，因为它们能做的事不一样。**

TypeScript 侧有两条独立的线：

**线一：effort / 质量档位。** TUI 里的 `/effort` 走的是 daemon 的 `switchVariant` 方法（不是 `effort/set` —— 这个命名差曾经让 TUI 告诉用户「这个功能不存在」）。`aethercode-tui` 的 `effort.ts` 里定义了四个档位 `low / medium / high / xhigh`，每个档位配一句说明 —— `xhigh` 那一档的原文是 “slowest, priciest; only for genuinely hard problems”（最慢最贵，只用于真正难的问题）。

那行摘要文本的生成规则值得看一眼：

```typescript
export function variantLine(v: VariantInfo | null | undefined): string {
  if (!v || !v.name) return "unknown";
  const knobs: string[] = [];
  if (typeof v.temperature === "number") knobs.push(v.temperature.toFixed(1));
  if (typeof v.maxTokens === "number") knobs.push(`${Math.round(v.maxTokens / 1000)}k`);
  if (knobs.length === 0) return v.name;
  const think = v.extendedThinking ? " + think" : "";
  return `${v.name} — ${knobs.join(" / ")}${think}`;
}
```

**`think` 标记的依据是 `extendedThinking` 这个布尔，不是 `reasoningBudget` 这个数。** 也就是说，**即使推理预算真的接上了，TUI 这一行也不会显示它** —— 用户只会看到一个「+ think」，看不到「+ 8K」。

**线二：轮次预算。** 这一条是**真的接上了的**。Desktop 的设置面板有预算项，走 `setTurnBudget` RPC，参数是 `maxTurnSeconds` 和 `maxTurns`；TUI 也有对应的命令。引擎侧确实会读这两个值（`AetherCodeMethods` 里 `setMaxTurnsPerQuery` / `setMaxTurnMillis`），而且**读的是每轮开始时的当前值**，所以用户在设置里改完，下一轮立刻生效，不用重开会话。

**所以 TypeScript 侧的实际能力边界是**：

| 想调的东西 | TUI / Desktop 能改吗 | 引擎真的生效吗 |
|---|---|---|
| 轮次上限 | 能 | **能** |
| 墙钟预算 | 能 | **能** |
| 温度 / 输出上限 | 能（档位里） | **不能**（见 4.2） |
| 推理预算 | **不能**（只能选档位，档位里的数没生效） | **不能** |

**「不能」那一列是这个产品当前最诚实的一张表。** 我们在 UI 上给了用户一个「推理预算」的心智模型，但底下没有对应的执行。

### 4.8 按模型分叉的提示词：类在，但没接线

这是仓里**写得最好但没接上**的一块，正好是 3.7 讨论的那个取舍。

`aethercode-core` 的 `runtime/llm/profiles` 下面有一整套「按模型定制行为」的机制：`HarnessProfile` 是覆盖层（可以替换系统提示词、覆盖工具描述、排除某些工具和中间件），`ProviderProfile` 管模型怎么构造，`BuiltinProfiles` 做惰性 bootstrap，`ProfilePluginRegistry` 给第三方留了插件位。

而 `AnthropicSonnet46Profile` 里已经写好了三段针对 Claude 模型的提示词覆盖，其中两段跟这篇文章直接相关：

```java
    public static final String SYSTEM_PROMPT_SUFFIX = ""
            + "<use_parallel_tool_calls>\n"
            + "If you intend to call multiple tools and there are no dependencies between the tool calls, make all of the independent tool calls in parallel. Prioritize calling tools simultaneously whenever the actions can be done in parallel rather than sequentially. For example, when reading 3 files, run 3 tool calls in parallel to read all 3 files into context at the same time. Maximize use of parallel tool calls where possible to increase speed and efficiency. However, if some tool calls depend on previous calls to inform dependent values like the parameters, do NOT call these tools in parallel and instead call them sequentially. Never use placeholders or guess missing parameters in tool calls.\n"
            + "</use_parallel_tool_calls>\n"
            + "\n"
            + "<investigate_before_answering>\n"
            + "Never speculate about code you have not opened. If the user references a specific file, you MUST read the file before answering. Make sure to investigate and read relevant files BEFORE answering questions about the codebase. Never make any claims about code before investigating unless you are certain of the correct answer - give grounded and hallucination-free answers.\n"
            + "</investigate_before_answering>\n"
            + "\n"
            + "<tool_result_reflection>\n"
            + "After receiving tool results, carefully reflect on their quality and determine optimal next steps before proceeding. Use your thinking to plan and iterate based on this new information, and then take the best next action.\n"
            + "</tool_result_reflection>";
```

`<investigate_before_answering>` 说的正是 1.3 那件事：**「Never speculate about code you have not opened」** —— 不要凭空编，先去查。`<tool_result_reflection>` 说的是 2.4 那件事：**拿到工具结果之后要反思它，再决定下一步**。

**但它今天不生效。**

判定方法是可达性闭包：从仓里五个 `Main.java`（CLI / A2A / ACP / code / talon）加上 `DaemonRunner` 出发，沿类名引用做传递闭包（剥掉注释，按引用走而不只按声明走），再在可达文件里找构造点。结论是：

- `HarnessProfile`：**不在生产路径上**。全仓 `src/main` 里 `BuiltinProfiles.ensureBuiltinProfilesLoaded()` 没有调用者，`HarnessProfile.harnessProfileForModel` 也没有调用者；这两个方法之外，`HarnessProfile` 的其余静态入口在 `src/main` 的调用点**全部落在 `core/runtime/llm/` 与 `core/runtime/llm/profiles/` 这两个包里**（`HarnessProfileConfig` 调它校验配置字符串，五个 profile 类的 `register()` 调 `registerHarnessProfile` 注册内置档案，`BuiltinProfiles` 调它存取快照）——**没有一条边指向包外，整族因此不可达**。
- `AnthropicSonnet46Profile`、`BuiltinProfiles`、`ChatModelFactory`：**同样不可达**。

**这段提示词写得比我们现在用的系统提示词更精准，但它一行都不生效。** 这就是 3.7 那条结论的现实代价：**按模型分叉的提示词，我们已经能写，但还不会用。**

（对照一下：**在跑**的东西是有的。`Variant` 在生产路径上 —— `DaemonRunner → AetherCodeEngine → Variant`，构造点在 `Variant` 自己和 `VariantSpec` 里；`QueryEngine`、`SpringAiChatClient`、`SystemPrompt`、`RulesLoader` 也都在。上面那段提示词只是**没接线**，不是**没写**。）

### 4.9 还没到位的

这一节列的是我们**知道自己没做到**的地方。每一条都标了它在第几节里的对应位置。

1. **推理预算没有下发通道。** `ChatClient.Options` 里没有这个字段，`SpringAiChatClient` 也不组装它；provider 走的是 OpenAI 兼容协议，连思考 block 的位置都没有。（4.2、3.5）
2. **`Variant` 的温度和输出上限也没下发。** `SpringAiChatClient.forProvider` 用的是模型注册表里的 `maxOutput`，温度是写死的 `1.0`。四个旋钮里没有一个成为请求参数。（4.2）
3. **推理不是事件流里的一等公民。** `StreamEvent` 没有推理事件，core 的 `ContentBlock` 没有 thinking 变体，渲染器拿不到模型的思考过程。**给用户一个「多想」的开关，却不让他看见「想了没有」，这是自相矛盾的。**（4.4）
4. **按模型分叉的提示词没有生产调用者。** `HarnessProfile` 一族整族不可达，那三段写得很好的覆盖不生效。（4.8）
5. **没有「按任务类型分档」的判定层。** 分档只到「用户手动选一档」，而且那一档还没接到线上。引擎侧没有任何自动判定。（3.1）
6. **推理参数变更没有可观测性。** 没有任何 before/after 的对照面，也没有把推理 token 单独计量的计数器 —— 因为改了也不会生效，所以连「改了什么」都没记录。（3.5）
7. **三种硬约束的优先序没有写下来。** 轮次先、墙钟后是代码位置的副产物，不是写下来的仲裁规则；花费预算目前只在阶段粒度上有，而且默认不限。（3.4、4.5）
8. **上下文剩余量没有进入预算体系。** 我们算得出上下文占了多少百分比，但没把它变成模型能看见的信号，所以模型不会主动收尾，它会继续写直到压缩器替它收。（3.8）
9. **预算耗尽时没有降级路径。** 硬停就是硬停：不会自动切到更省的策略，不会把中间产物固化成可续状态。（4.6）

## 五、小结

思考预算这件事，真正难的不是「给多少 token」，是**「谁来决定」和「怎么知道这个决定是对的」**。

论文那边给出的教训是一致的：**思考不是越多越好**（GAIA 上最大的模型不开思考反而最好），**推理和工具两种能力会互相干扰**（DART 量到了 42%–67% 的问题上是负交互），**「该不该查」必须由外部信号点亮**（模型不知道自己不知道），**「该想多少」应该学出来而不是写死**（自调节规划器把平均规划深度调高 22.8% 而规划频率只动 2.0 个点）。

我们走的是另一条路：**软约束管「该不该查」，硬约束管「还剩多少」，中间的量具还没装。**

具体到今天，我们做到了三件事：**系统提示词里明确写了「先读再改、不要凭记忆猜路径」，并且把「什么时候可以不想」的出口也写出来**；**三种硬约束全部接了线、都能从 CLI 参数、环境变量、RPC 这三个入口改**；**预算的最后 1/5 会给模型一条带量纲的收尾指令，硬上限触发时停得干净** —— 「有意未完成，什么都没丢」。

但这篇最该被记住的不是这些。**最该被记住的是那个空洞**：`Variant` 里躺着一个 8192 的思考预算，有解析顺序，有 RPC 传输，有 TUI 上的 `+ think` 标记 —— 然后它就停在那儿了，因为 `ChatClient.Options` 里没有那个字段。**我们把一个旋钮的说明书、刻度盘和传动轴全做完了，忘了给它一根轴。**

而这根轴要接上，前提是 3.5 那三样量具先到位：不装量具，接上轴之后我们也没法知道它是变好了还是变差了。

下一步最该做的顺序因此很清楚：**先装量具（推理 token 单独计量 + before/after 对照面），再接轴（思考预算进 `ChatClient.Options`），然后才谈分档**。反过来的顺序会得到一个「能调但不知道好不好」的旋钮 —— 那比不能调还糟。

## 本文引用的来源

| 结论 | 出处 |
|---|---|
| 推理与工具两种能力在联合训练时互相干扰，且干扰是常态：问题级交互系数 `λ₂₃ < 0`（即负交互、干扰）的比例在 7B/NQ 是 66.10%、3B/NQ 是 61.84%、3B/HotpotQA 是 42.30%、7B/HotpotQA 是 67.24%（图 2 中蓝色标的是负值即干扰、红色标的是正值即协同）；用两个互不相交的 LoRA 按 token 角色路由后，DART 在七个检索增强 QA 基准上相对 Search-R1-GRPO 平均 +6.35 个点（`(0.063+0.102+0.024+0.066)/4 = 0.06375`）。但必须照实说：基准是 7 个不是 13 个；6.35% 的对照基线只是 GRPO，换成同表最强基线后平均只剩 +2.9 个点（`(0.063+0.080−0.011−0.015)/4`），且在两个 7B 配置上 DART（0.416 / 0.420）输给 Search-R1-PPO-Base（0.431 / 0.431）；「多数问题表现为干扰」在 3B/HotpotQA 上不成立（42.30% vs 57.70%）；诊断系统叫 LEAS 不是「CEA」，那个余弦公式论文里没有；署名是中国人民大学 + 字节跳动，PDF 标注为 Preprint（我们只核对了 v1）；附录 G 的「Figure 10(A)」应为 Figure 9 —— 最初那版译文把这几处都写错了，这篇译文现已按 PDF 重写，页首「译者按」与文末「译者后记」逐条列明 | [DART: Reasoning and Tool-use Compete in Agentic RL (Disentangled Tuning)](https://arxiv.org/abs/2602.00994)（预印本，未见同行评审） |
| 「想多少」应该是一个学出来的决策而不是一个常数：把 agent 决策拆成反应式执行、模拟式推理（世界模型）、自我调节（学出来的 configurator）三个系统，SR²AM-v0.1-8B 的 Pass@1 57.0、v1.0-30B 的 71.3（对照 685B 的 DeepSeek-V3.2 73.2、1.0T 的 Kimi-K2.5 70.9），推理 token 比同规模竞品少 25.8%–95.3%（与 MiroThinker-v1.5-30B 的具体对比是 5,518 vs 11,295，少 51.2%）；强化学习把平均规划深度从 1.67 抬到 2.05（+22.8%），而规划频率只动 2.0 个百分点（「不规划」占比 15.6% → 13.6%）。但最初那版译文的作者单位（MBZUAI + Petuum）与论文（Institute of Foundation Models + CMU）不符；「+2.0%」的单位是百分点不是百分比 —— 这篇译文现已按 PDF 重写，页首「译者按」与文末「译者后记」逐条列明 | [Efficient Agentic Reasoning Through Self-Regulated Simulative Planning](https://arxiv.org/abs/2605.22138)（预印本，未见同行评审） |
| 长链任务里「想」和「做」应该拆开并支持动态重规划：WebArena-Lite 上最终 57.58%（对照 WebRL-3.1-70B 的 49.1%），动态重规划贡献 +10.31 个点（43.63 → 53.94），完整 WebArena 45.7 / 48.15，WebVoyager 58.08（8B）/ 81.36（QWQ-32B）。但正文说思维链「improves performance by 4.36%」，而它自己表 1 的 13 行减 12 行是 57.58 − 53.94 = 3.64 个点（同篇另两个增量 +10.31 与 +4.84 都与表对得上，只有这一处对不上）；最初那版译文里那张「ReAct 34.5% / AdaPlanner 48.0% / ADaPT 53.0%」的对比表在论文里找不到出处（这三个数在论文全文 0 命中；AdaPlanner / ADaPT 这两个方法名只在相关工作正文里被提及，结果表里没有这两行），表 1 的 ReAct 式基线是 9.85 / 36.36 / 36.97 —— 这篇译文现已按 PDF 重写，页首「译者按」把这两条写在了前面 | [Plan-and-Act: Improving Planning of Agents for Long-Horizon Tasks](https://arxiv.org/abs/2503.09572)（预印本，未见同行评审） |
| 查错了要能改回来，而反射能力是会退化、需要专门维护的资产：StableToolBench 通过率 Tool-MVR(Q) 83.8%（超 GPT-4 的 68.5 共 15.3 点、超 ToolLLM(Q) 的 59.9 共 23.9 点），RefineToolBench 错误纠正率 58.9%、识别率 67.5%（GPT-4 为 51.1% / 54.2%），平均每任务 3.48–3.99 次 API 调用（比 ToolLLM 少 37.4%、比 GPT-4 少 31.4%）。但最初那版译文把两个百分比的对象对调了（论文原文是「37.4% 比 ToolLLM、31.4% 比 GPT-4」），也把 +15.3% / +23.9% 的对照对象弄反 —— 这篇译文现已按 PDF 重写，页首「译者按」把两个百分比的对手写在了最前面；更值得记的是同一张表上 ToolLLM(Q) 的 9.1% 比未微调的 Qwen-2.5-7B 的 35.4% 还低 26.3 个点 | [Advancing Tool-Augmented Large Language Models via Meta-Verification and Reflection Learning](https://arxiv.org/abs/2506.04625)（KDD '25，同行评审） |
| 思考预算不该拍脑袋定，该被消融出来，而且开思考可能掉分：GAIA 验证集 165 题（53/86/26 分三档）上，工具使用是最大且最稳定的增益来源，4B-Instruct + 工具的 planner-only 配置 18.18% 高于 32B 不带工具的 12.73%；在 agent 框架里 4B 全员思考反而从 13.33% 掉到 9.09%，32B 最好的一格是**完全不思考**的 25.45%（planner-only 20.61%、full 23.03%），论文明说「显式思考应当被选择性地使用」（原文：explicit thinking should be applied selectively）。但最初那版译文的实践意义（「思考应放在 orchestrator、sub-agent 别让它 think」）与论文对最大模型的结论方向相反；旧版译文记的版本日期（2026-04-13 v2）与我们手上这份 PDF 的标注（arXiv v1，2026-01-16）不一致 —— 我们只核对了 v1，这篇译文现已按本地 v1 重写，页首写明了旧版描述的是 v2 框架，文末还有一张「与上一版译文的差异清单」对照表 | [Can Small Agent Collaboration Beat a Single Big LLM?](https://arxiv.org/abs/2601.11327)（预印本，未见同行评审；仓库笔记标注为 ICLR 2026 Workshop 的报告，未能从 PDF / arXiv 元数据核实） |
| AetherCode 的推理预算目前是一个配置位而不是一条执行链：`providers` 包的 `Variant` 把温度、输出上限、思考预算、扩展思考捆成四个旋钮，只有 `XHIGH` 设了 `reasoningBudget = 8_192`，`DEFAULT`/`LOW`/`MEDIUM`/`HIGH` 全是 `null`（即默认不请求任何思考预算）；解析顺序是模型级 → provider 级 → 内置四档 → `Variant.DEFAULT`；**但** `ChatClient.Options` 里没有思考预算字段，`SpringAiChatClient` 只下发 model / maxTokens / temperature，`SpringAiChatClient.forProvider` 连 `Variant` 都不看（用模型注册表的 `maxOutput` 与写死的 1.0），`getActiveVariant()` 在 `src/main` 里的三个调用点全在 `AetherCodeMethods` 里拼 RPC 响应；按模型分叉的提示词那一族（`HarnessProfile` / `AnthropicSonnet46Profile` / `BuiltinProfiles` / `ChatModelFactory`）按「从五个 `Main.java` 与 `DaemonRunner` 出发的可达性闭包 + 构造点」判定**均不在生产路径上**（`ensureBuiltinProfilesLoaded` 与 `harnessProfileForModel` 在 `src/main` 里都没有调用者），那段 `<investigate_before_answering>` 覆盖一行都不生效；在跑的是 `Variant`（`DaemonRunner → AetherCodeEngine → Variant`）、`QueryEngine`、`SpringAiChatClient`、`SystemPrompt`、`RulesLoader` | AetherCode 仓库 `aethercode-core` 的 `providers.Variant`、`providers.VariantSpec`、`providers.ProviderSpec.variantFor`、`llm.ChatClient.Options`、`runtime.llm.HarnessProfile`、`runtime.llm.profiles.AnthropicSonnet46Profile`、`runtime.llm.profiles.BuiltinProfiles`、`runtime.llm.ChatModelFactory`、`message.ContentBlock`、`stream.StreamEvent`、`engine.QueryEngine`、`engine.ProgressLoopDetector`，`aethercode-engine-springai` 的 `SpringAiChatClient`，`aethercode-prompts` 的 `SystemPrompt.defaultWorkflow` / `defaultDesignFirst`，`aethercode-cli` 的 `Main`、`DaemonRunner`，`aethercode-protocol` 的 `AetherCodeMethods`，`aethercode-hooks` 的 `PhaseTracker.setBudget`，`aethercode-tools` 的 `SubagentRegistry`；TypeScript 侧 `aethercode-tui` 的 `effort.ts`、`commands.ts`，`aethercode-desktop` 的 `components/SettingsPanel.tsx`、`store/index.ts` |
