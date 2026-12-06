---
layout: article
title: "[AetherCode] 技能与渐进披露：能力不该一次全交出来"
date: 2026-12-04 23:30:00 +0800
tags: [技能机制, 渐进披露, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：技能与渐进披露不是「把能力说明书都塞进 prompt」那么薄。在 agent 里它承担的是一件很具体的事：**让模型知道有什么能力可用，但只在使用的那一刻才付出读它的代价。**
>
> 读完你会拿到三样东西。一是**这个问题真正要解决的难题**——上下文是一块零和预算，能力说明书和任务本身抢同一块地方；全暴露会让选择空间变大，全隐藏会让模型根本不知道有什么可用；描述写得越细，目录就越贵；以及一个组织级的难题——同一件事有四种实现，本身就是 bug。二是**现在有几条技术路线**（把读日志变成可编程动作、把记忆当第一类动作去训、把能力藏进潜变量而不是文字、先清洗说明书再教模型读说明书、以及框架层面的横截面），每条能解决什么、代价是什么，以及论文自己数据对不上的地方。三是**AetherCode 的实现**：两套真的在跑的技能机制、三层的披露结构、目录与正文的实测单位成本差，以及六条我们还没修好的真实缺陷——其中最要紧的一条是：**主会话里没有任何一个工具能读到技能正文。**
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

<!--more-->

先讲一件我们自己撞到的事。

我们在 AetherCode 里数技能的时候数出了**四套互不相干的技能实现**。四套，各自有自己的 frontmatter 解析器、自己的目录枚举规则、自己的重名策略。其中两套接在生产路径上，两套连调用点都没有。

更扎人的是那两套"在跑"的里面，接进主产品（CLI 与守护进程）的那一套——把技能目录渲染进系统提示词的那个——**全仓只有一个调用点**，而且那个调用点在**派生子会话**的前置提示里。主会话的系统提示词里，**没有技能目录**。

所以模型在主会话里不知道自己能干什么。它甚至没有任何一个工具能去把技能正文读出来。能力就躺在磁盘上，目录就躺在 RPC 响应里，**中间那一段是断的**。

这件事逼着我们回答一个比 AetherCode 大得多的问题：**能力太多装不下的时候，到底该怎么办？**

---

## 一、技能要解决的，是哪几类难题

### 1.1 上下文是一块零和预算，说明书和任务抢同一块地方

先把预算这件事说清楚。上下文窗口不是"够大就行"的池子，它是**零和的**：技能说明书的每一个字符，都从一个本该留给任务本身的字符那里扣走。

这件事的残酷之处在于**扣错了不会报错**。上下文溢出的表现不是崩溃，是模型开始犯傻：漏掉用户前面说过的一句约束、把工具调用参数填错、或者干脆开始重复自己上一轮说的话。没有任何一层会告诉你"你的 prompt 被技能说明书吃掉了"。

所以「我给每个技能写一份详尽的使用说明」这件事，在系统提示词那一层是**直接有害的**。写得越细，扣得越多。

### 1.2 全暴露的代价：选择空间变大，而且每轮都要付钱

那"把能力摘要挂出去，让模型自己挑"呢？这是社区里最流行的直觉，它其实有两个代价。

第一个是**选择空间**。模型每一轮都要在 N 个能力的描述里做一次匹配。N 越大，匹配越容易出错——尤其是当几个能力的描述语义相近的时候。这和工具调用是同一个道理：能力说明书就是工具描述的另一种形态，工具多了选错的概率就上去。

第二个是**每轮都要付钱**。能力摘要不是只在"可能会用到"的时候出现在上下文里，它是**每一轮都在**。一段 5,000 字符的技能目录，在一个跑 40 轮的会话里就是 200,000 字符的重复占用——哪怕这个会话从头到尾只用到其中 1 个技能。

### 1.3 全隐藏的代价：模型不知道有什么可用

反过来，什么都不给也有问题，而且这个问题更隐蔽。

模型不会主动去猜"我好像应该去查一下有没有一个做代码审查的东西"。它只能从**已经看见的东西**里选。如果能力目录不在上下文里，对模型来说那些能力就不存在。它不会说"我不知道有技能可用"，它会用自己的通用能力去做一件本该用技能做好的事——然后做出一份还行的、但没走对流程的答案。

**全暴露浪费钱，全隐藏浪费能力。** 这就是渐进披露（progressive disclosure）要解的那个夹缝：先让模型知道有什么，再让它在需要时去取。

### 1.4 描述膨胀：能力文档写得越细，占的地方越多

这一条最容易被忽略，因为它是自我强化的。

一个技能写得越好，作者越想把"什么时候该用它"讲清楚。于是描述越来越长。描述一长，为了塞进上下文就得截断。截断一发生，作者写在描述里的关键触发条件可能正好被砍掉。

于是形成了一个闭环：**描述越详细 → 目录越贵 → 截断越狠 → 越关键的触发条件越容易丢 → 模型越选不对 → 作者越觉得"描述写得不够清楚"**。

我们的实测数据把这个闭环量化得很直白，后面第三节会给出完整数字：22 个技能，描述原文合计 20,738 个字符，按 240 字符截断之后只剩 3,113 个——**85.0% 的描述文字被砍掉**，其中 10 个技能的描述被砍。而被砍掉的部分，**在大多数实现里根本读不回来**（第三节 3.5 展开）。

### 1.5 组织级的难题：同一件事有四种实现，本身就是 bug

上面四条是技术难题。这条不是。

我们仓里那四套技能实现，各自定义了：

- **frontmatter 怎么解析**——**五套**独立的解析器。core 的 `Frontmatter` 是手写的，支持块标量、子映射、引号；deepagents 走的 `SkillFrontmatterParser` 是用正则抠出 frontmatter 再交给真正的 YAML 解析器，还按 Agent Skills 规范校验技能名；剩下三套（`SkillLoad` 的私有解析、`aethercode-skills` 的 `loadOne`、`SkillComposer` 的 `parseSkillFile`）都是逐行扫 `key: value`，遇到 `description: |` 这种块标量时**只会读到那个竖线本身**；
- **目录怎么枚举**——四种约定：`<name>/SKILL.md` 的一级子目录（core）、后端 `ls` 一级再逐个下载 `SKILL.md`（deepagents）、`Files.walk` 递归找所有 `SKILL.md`（`SkillLoad`）、以及一级平铺的 `*.md` 文件（`aethercode-skills` 与 `SkillComposer`）；
- **重名怎么办**——三种相反的策略（详见第三节 3.3）；
- **能力放在哪一层**——有的把正文放文件，有的把正文放后端；
- **描述截断到多少**——**两个数**：core 那套截到 240 字符，deepagents 那套截到 1024 字符。

这不是"实现冗余"，这是**四种互不兼容的契约**。一个用户往 `~/.aethercode/skills/` 里放一个技能，不同的入口会以不同的名字、不同的正文、不同的优先级被看到。

对一个 agent 框架来说，"同一件事有四种实现"意味着：任何关于"技能"的 bug 报告，在被定位之前都要先回答"你说的是哪一套"。

---

## 二、方案：现在有哪几条路

这一节介绍五条技术路线。它们的共同点是：**都在回答"能力太多装不下怎么办"，但切入点完全不同**。我按"把能力放在哪"来分组——放在文本里、放在动作里、放在权重里、放在数据里、放在横截面上。

### 2.1 路线一：把"读日志"变成可编程动作

PRO-LONG（[arXiv:2607.20064](https://arxiv.org/abs/2607.20064)，预印本）处理的是一个具体场景：长程探索任务里，agent 的观测历史会长到几十万行，而模型一次能读进来的上下文只有十万到一百万 token 上下（论文图 1 标的是 100k–1M）。

它的做法很朴素：**写的时候全写，读的时候用代码查**。每一步动作都往 `logs.txt` 追加一条结构化记录（动作序号、关卡、尝试次数、当前分数、agent 的计划摘要、选中的动作、结果棋盘），不压缩、不摘要。然后读的时候，agent 用正则或 Python 去查这份日志。

它最有价值的数据不是最终分数，是**工具阶梯消融**——同一套日志，逐级放开程序化访问的权限：

| 放开到哪一级 | 分数 |
| --- | --- |
| 只能读文件 | 23.1 |
| + grep / 正则搜索 | 27.2 |
| + Python | 38.3 |
| + 写、编辑 | 41.2 |

分数是 GPT-5.5 在 ARC-AGI-3 上的 pass@1。读一下这张表的形状：**从"能读"到"能 grep"只涨 4.1 分，从"能 grep"到"能跑 Python"涨 11.1 分，从"能跑 Python"到"能写文件"只涨 2.9 分。**

也就是说：真正决定成绩的不是"给了多少上下文"，而是**"上下文可以被多精细地操作"**。

> **但这篇有三处必须照实说**：
> 1. **摘要写的是 "up to 76.1% pass@1"，旧版译文把它写成了"PRO-LONG 取得 76.1% pass@1，达到 SOTA 水平"。** 这是上限，不是整体成绩。论文正文 §3.1 给的是三个前沿模型各自的结果：GPT-5.5 是 **41.2%**、Opus 4.6 是 **42.4%**、Fable 5 是 **76.1%**。"76.1%" 来自 Fable 5 这一列，而且是那个 token 最贵的模型。复算依据：论文 §3.1 说 PRO-LONG 相对 no-log 基线"consistently improves by 15.7–21.0 percentage points"，而摘要说平均 **18.0 个百分点**——三列各自的增益是 41.2−24.0 = **17.2**、42.4−21.4 = **21.0**、76.1−60.4 = **15.7**，(17.2+21.0+15.7)/3 = 17.97 ≈ **18.0**。所以 18.0 是**三个模型各自增益的平均值**，不是任何一个模型的成绩。现在这篇译文已按 PDF 重写，页首明确更正了这一点：76.1 是 PRO-LONG 自己在 Fable 5 上的 pass@1，专用框架 Schema 的 best@2 是 84.4。
> 2. **"达到 SOTA 水平"在 Fable 5 那一列不成立。** 论文自己的口径比较（§3.1）写的是："either surpasses specialized harnesses (Opus 4.6, +3 pp at pass@1) or is within comparable range (**2–4 pp** on GPT-5.5 and Fable 5)"。也就是说在 GPT-5.5 和 Fable 5 上，PRO-LONG 是**落后** 2–4 个百分点的：Codex 上 41.2 对 WorldModeler 的 45.1，差 45.1−41.2 = **3.9** 个百分点；Claude Code 上 best@2 是 82.1 对 Schema 的 84.4，差 84.4−82.1 = **2.3** 个百分点。
> 3. **摘要和表格里的数字跨了不同的 action 预算。** 76.1% 是 500 次动作预算下的 pass@1；97.4% best@2 和 1,750 美元总成本来自 **Fable 5 的 2,000 次动作预算**，论文原文特意加了星号说这是 best@2 的下界（"as several games were not rerun"）。把它们并列在一张"关键数字"表里，读者容易当成同一次实验。
>
> 顺带一条对我们特别有用的事实：论文 §3.2 的工作区持久化消融显示，清空工作区后，no-log 基线掉 **4.1** 个百分点（24.0 → 19.9），而 PRO-LONG 只掉 **0.5** 个百分点（41.2 → 40.7）。**一旦有了可编程的日志，agent 自己写的那些"笔记"就不再重要了。**

### 2.2 路线二：把「记忆」当第一类动作去训

AutoMem（[arXiv:2607.01224](https://arxiv.org/abs/2607.01224)，预印本）换了个视角：记忆不是缓冲区，**记忆是一项可以被训练的技能**。

它把文件系统操作提升成与任务动作同等地位的第一类动作（read / write / search / append / create 五个文件操作），让模型自己决定怎么管理记忆。然后用两个外循环自动优化：

- **外循环 1（脚手架）**：强 LLM 审阅完整轨迹，迭代修正记忆结构本身（prompt、文件 schema、动作词汇）；
- **外循环 2（熟练度）**：从多个 episode 里挑出模型自己做出的"好的记忆决策"，当训练信号直接提升模型。

它报告的核心结果：只优化记忆、完全不碰任务动作，基础 agent 的进度率提升 **2–4 倍**——这是**论文摘要自己的表述**（"improves the base agent's performance ∼2×–4×"），不是某张表里两个轴的倍数；一个 32B 开源权重模型优化后可以与 Claude Opus 4.5、Gemini 3.1 Pro Thinking 竞争。

论文 Table 1 给的是**绝对进度率（%）**，三列分别是 Crafter / MiniHack / NetHack：

| 配置 | Crafter | MiniHack | NetHack |
| --- | ---: | ---: | ---: |
| sliding window（16 步滑窗） | 19.55 ± 3.46 | 2.50 ± 2.47 | 0.00 ± 0.00 |
| + chain-of-thought | 17.27 ± 2.71 | 10.00 ± 4.74 | 0.00 ± 0.00 |
| AutoMem v0（memory-as-file-system） | 25.00 ± 5.50 | 7.50 ± 4.16 | 0.42 ± 0.37 |
| + scaffold opt.（外循环 1） | 47.27 ± 2.05 | 27.50 ± 7.06 | 1.57 ± 0.35 |
| + memory training（外循环 2） | 51.36 ± 3.81 | 30.00 ± 7.25 | 1.85 ± 0.44 |

论文 §3.2（Results）把「只优化记忆」这一段单独算了一遍，给的是**同一个环境内**的倍数：Crafter 25.0% → 47.27%（**×1.89**）、MiniHack 7.5% → 27.5%（**×3.67**）、NetHack 0.42% → 1.57%（**×3.74**）。注意这三组只覆盖**外循环 1（脚手架优化）**，不含外循环 2；摘要里的「2×–4×」说的就是这个量级的区间。

> **但这篇有两处必须照实说**：
> 1. **"32B 与闭源旗舰竞争"这个对比不是同口径的。** 评审器用的是 **Claude Opus 4.6 / Opus 4.7**（见论文 §3.1「Base model and meta-LLM」：脚手架优化器与训练引擎分别以这两版模型作为 meta-LLM），并不是 Opus 4.5 / Gemini 3.1 Pro Thinking——后两者在论文里是**被对标的闭源前沿系统**（Table 1 的排行榜行）。也就是说，**那个 32B 模型之所以能和 Opus 4.5 打平，是因为它的脚手架是被 Opus 审出来的**。拿"用过 Opus 的产物"和"裸跑的 Opus"直接比，对比的是工程投入，不是模型能力。
> 2. **增益的来源被论文自己归错了因。** 论文 §3.2（Results）说两个外循环"互相增益"（"The two optimization axes thus work in sync"），但 AutoMem 自己恰恰引入了**两层自动优化 + 一个强 LLM 评审器**。结论的方向（少即是多）是对的，但"少"的是任务动作，不是机制本身。
>
> 这条路线对我们最有价值的其实是它的**反面教材**：它说明"把能力做成第一类动作、让模型显式调用"这条路是走得通的，但代价是要训练、要评审器、要算力。

### 2.3 路线三：把能力藏进潜变量，而不是文字

MoLEM（[arXiv:2605.21951](https://arxiv.org/abs/2605.21951)，预印本）走到了这条路的极端：**能力不写成文字，写进权重。**

它用一组可训练的 expert 当潜变量记忆，一个路由器（LoRA 适配器 + key-query 余弦匹配）决定当前输入激活哪几个 expert，把聚合后的潜记忆注入冻结的基座模型。多阶段持续学习时，每换一个领域就**新招一组 expert 并把旧组冻死**，路由组之间用轻量 autoencoder 按重构误差做域识别。

论文 Table 1 的最终阶段（Math → Science → Code）结果：

| 方法 | Math | Science | Code | 平均 | 相对 Vanilla |
| --- | --- | --- | --- | --- | --- |
| Vanilla（Qwen3-4B-Instruct-2507，不更新） | 30.40 | 88.20 | 72.00 | 63.53 | — |
| SFT（顺序全参数微调） | 12.80 | 27.20 | 63.20 | 34.40 | −29.13 |
| ExpeL（外部检索式记忆） | 32.00 | 91.80 | 60.60 | 61.47 | −2.06 |
| MemGen（潜记忆基线） | 32.00 | 84.80 | 73.60 | 63.47 | −0.06 |
| **MoLEM** | **59.20** | 88.40 | **74.20** | **73.93** | **+10.40** |

> **但这篇有一处必须照实说，而且它比论文自己强调的更严重**：
> 1. **"+10.40%" 的平均增益，92.3% 来自单一领域。** 复算：三个领域的绝对增益分别是 Math 59.20−30.40 = **28.80**、Science 88.40−88.20 = **0.20**、Code 74.20−72.00 = **2.20**；合计 31.20，除以 3 得 10.40 ✓（与论文一致）。但 28.80 / 31.20 = **92.3%**——**Math 一个领域的增益占了全部平均增益的九成**。Science 训了一整个阶段，正文准确率只比预训练模型高 0.20 个百分点。论文的表述是"average accuracy of 73.93% across the three test sets, exceeding ... the Vanilla pretrained reference (63.53%) by 10.40%"，一个"平均"把所有不对称都抹平了。
> 2. **表格里的对照基线是四个（Vanilla / SFT / ExpeL / MemGen），其中三个都被算作"在持续学习里被拖累"的方法。** 这条结论本身没问题——SFT 确实崩了。但要注意它和"检索式记忆"的关系：ExpeL 是这一栏里唯一的检索式方法。
> 3. **最要紧的一条，也是论文自己的观察，但常被跳过**：ExpeL 在 Code 任务最终阶段的准确率是 **60.60**，比 Vanilla 的 **72.00** 低了 **11.40 个百分点**（复算：72.00 − 60.60 = 11.40）。论文的原话是 "retrieved exemplars can interfere with code-generation prompts rather than help them"。**检索注入进来的内容，会把模型带偏。** 这一条我们在第三节 3.7 要展开，它是整篇文章里对我们冲击最大的一句。

### 2.4 路线四：先清洗说明书，再教模型读说明书

Tool-MVR（[arXiv:2506.04625](https://arxiv.org/abs/2506.04625)，KDD 2025，同行评审）处理的是另一个角度：**如果能力说明书本身是脏的，那么教模型怎么读它没有意义。**

它的两块：

- **MAMV（多智能体元验证）**：四个验证 Agent 分别从 API 合法性、query 解析、推理链一致性、答案一致性四个维度审训练样本，加权聚合过阈值的才进指令集。效果（论文 Table 1）：用户 query 质量总分 **52.7% → 98.8%**，API-call 轨迹准确率 **25.6% → 81.3%**。
- **EXPLORE（基于探索的反思学习）**：让模型在受控环境里故意触发工具错误（404、参数缺失、超时），生成反思，再生成修正后的调用，把工具执行反馈直接当奖励信号。

最终数字在 Table 2 和 Table 4：

- StableToolBench 平均 Pass Rate：Tool-MVR(Q) **83.8%**，ToolLLM(Q) **59.9%**，GPT-4 **68.5%**，GPT-3.5 **43.9%**；
- 训练样本 **15,390** 条 vs ToolLLM 的 **73,423** 条；
- RefineToolBench 错误修复率（ECR）：ToolLLM(Q) **9.1%** → Tool-MVR(Q) **58.9%**；而**没经过这一步训练的基座** Qwen-2.5-7B 就有 **35.4%**，GPT-4 是 **51.1%**。

> **但这篇有三处必须照实说**：
> 1. **"by 15.3%" 和 "by 23.9%" 是绝对百分点差，不是相对提升。** 复算：83.8 − 68.5 = **15.3**（对 GPT-4），83.8 − 59.9 = **23.9**（对 ToolLLM(Q)），83.8 − 43.9 = **39.9**（对 GPT-3.5）。三个都是同一个量纲上的减法。若按相对提升算，23.9 / 59.9 = **39.9%**（对 ToolLLM）、15.3 / 68.5 = **22.3%**（对 GPT-4）。**这里有个很危险的巧合：83.8 − 43.9 = 39.9 和 23.9 / 59.9 = 39.90% 数值几乎相同，但含义完全不同。** 中文笔记把三个减法结果写成了一行"成功率"里的三个相对百分比，还给基线填了个根本不存在的"100%"。同一张表里混两种口径，读的人必然算错。
> 2. **论文 Table 4 的 "Avg." 是按案例数加权的，不是三个场景分数的算术平均。** RefineToolBench 三个场景的案例数是 I1 = **344**、I2 = **388**、I3 = **178**（论文 §4.1）。复算 Tool-MVR(Q) 的 ECR 平均：(53.2×344 + 54.4×388 + 79.8×178) / (344+388+178) = (18300.8 + 21107.2 + 14204.4) / 910 = 53612.4 / 910 = **58.92%** ✓ 与表中 58.9 一致；而三个场景分数的算术平均是 (53.2+54.4+79.8)/3 = **62.47%**，比论文报的高 3.6 个百分点。同一套加权在 GPT-4 上也成立：(48.0×344 + 44.1×388 + 72.5×178)/910 = **51.13%** ✓ 对 51.1；GPT-3.5 得 **45.52%** ✓ 对 45.5；ToolLLM(Q) 得 **11.19%** ✓ 对 11.2。四行都对得上，结论是：**这个 "Avg." 是案例数加权平均。** 谁拿三个场景分数直接平均，谁就会算出一个比论文高 3.6 个百分点的数。
> 3. **"静态模仿学习会削弱模型固有的纠错能力"这条，比"小模型 + 强反思能打赢大模型"更值得抄。** 论文 §4.6.1 的原话是 "static imitation learning on ToolBench actually impairs models' inherent error recovery capabilities"：Qwen-2.5-7B 基座的 ECR 是 35.4%，被 ToolBench 静态模仿训练过的 ToolLLM(Q) 反而只有 9.1%。**一份塞满"正确做法"的示例集，把模型自己的纠错能力打掉了。** 这对技能说明书是一条直接的警告。
>
> 另外论文 §4.7 的效率数字我按 Figure 4 的数值复算过：对 GPT-4 的降幅能对上（Tool-MVR 平均 3.72 次调用 vs GPT-4 平均 5.43 次，(5.4333−3.7233)/5.4333 = **31.5%**，论文写 31.4%），但对 ToolLLM 我算出来是 **38.1%**（(6.02−3.7233)/6.02），论文写的是 37.4%。差 0.7 个百分点。图的数字我只能从 PDF 文本层读到，不排除是我读到的数值精度不够，也不排除论文用了别的平均方式——所以这里我只把能复现的那条写实。

### 2.5 路线五：横截面——框架都把记忆当组件，但没人数过有几家真支持过程性记忆

《Agentic AI Frameworks: Architectures, Protocols, and Design Challenges》（[arXiv:2508.10146](https://arxiv.org/abs/2508.10146)，IEEE 2025，同行评审）做的是横截面对比。它的结论之一是所有框架共享四个核心组件：**LLM 推理引擎、工具调用、记忆系统、护栏**。

它 Table III 的记忆支持矩阵覆盖了 11 个框架。逐列数一遍打勾的：

| 记忆类型 | 支持的框架 | 数量 |
| --- | --- | --- |
| 短期记忆 | LangGraph、OpenAI SDK、CrewAI、AutoGen、Semantic Kernel、LlamaIndex、Google ADK、Agno、MetaGPT | 9 / 11 |
| 长期记忆 | CrewAI、AutoGen、Semantic Kernel、LlamaIndex、Google ADK、MetaGPT | 6 / 11 |
| 语义记忆 | CrewAI、Semantic Kernel、LlamaIndex、MetaGPT | 4 / 11 |
| **过程性记忆** | **Semantic Kernel、MetaGPT** | **2 / 11** |
| 情节记忆 | CrewAI、AutoGen | 2 / 11 |

**过程性记忆**（procedural memory，记住"这类任务该按什么流程做"）在 11 个主流框架里只有 2 个原生支持——Semantic Kernel 和 MetaGPT。而这篇综述通篇没有说这两个框架在"披露"这一层采用什么策略，所以它们更像是"碰巧有"，而不是"设计过"。

这张表还有一个更实用的结论，在论文的局限一节：这些框架普遍缺乏**运行时发现**能力，"agent 或 skill 之间的交互必须静态定义"。论文给的解法是——建一个**注册表**（registry），让 agent 能发布和查询能力。

> **这篇有一处必须照实说**：
> 1. **中文摘要说"系统对比 7 大主流框架"，但记忆对比那张表覆盖的是 11 个。** 7 是 Table IV（服务计算兼容性）那一表的行数：CrewAI、LangGraph、AutoGen、Semantic Kernel、Agno、Google ADK、MetaGPT。Table III 的行是 LangGraph、OpenAI SDK、SmolAgents、CrewAI、AutoGen、Semantic Kernel、LlamaIndex、PydanticAI、Google ADK、Agno、MetaGPT，**11 行**。两者是两张不同的表，摘要把服务计算那张表的规模当成了全文口径。
> 2. **Table III 的判断依据是二手的。** 论文自己的表注写的是 "based on their official documentation and observed implementation patterns"。也就是说那些勾和叉是综述作者的判读，不是各框架自己声明的能力矩阵。同一个版本升级、同一个框架的不同子包，结果都可能变。**这类横截面表适合当"该往哪看"的地图，不适合当"某框架支持某能力"的证据。**

### 2.6 这五条路线放在一起

如果把这五条路线按"披露发生在什么时候"排一下，会发现它们其实在回答同一个问题的不同侧面：

- **PRO-LONG**：披露是**运行时**的，靠工具阶梯逐级放权；
- **AutoMem**：披露是**训练时**的，把"何时读"内化进模型的决策策略；
- **MoLEM**：披露是**推理时**的，但载体不是文字而是潜变量；
- **Tool-MVR**：披露的**内容质量**本身是研究对象；
- **框架综述**：披露的**前提**（有没有注册表、有没有运行时发现）是研究对象。

对 AetherCode 来说，这五条里能直接借鉴的只有两条：**PRO-LONG 的"可编程访问优于更多上下文"**，和 **Tool-MVR 的"说明书本身要当可验证对象"**。MoLEM 和 AutoMem 都要求训练，框架综述给的是问题地图。

下面进入这篇的重心。

---

## 三、关键设计考量

这一节讲设计判断。每一条都是我们在实现技能机制时必须回答的问题。

### 3.1 分几层：三层，而且中间那层比想象中重要

渐进披露在我们的实现里是三层：

1. **目录层**——技能的名字和一句描述。永远在上下文里。
2. **决策层**——模型判断"这个技能跟我有关吗"。发生在目录层之上。
3. **正文层**——完整的步骤、最佳实践、示例。只在选定之后才进上下文。

中间的决策层经常被忽略，但它恰恰是**唯一需要模型主动参与的一层**。第一层是机械的（渲染一段 XML），第三层是机械的（读文件），只有第二层是判断。

PRO-LONG 的工具阶梯还给了一个反直觉的补充：披露的粒度不是连续的，是**阶梯**的。"能读文件"和"能 grep 同一批文件"之间，隔着一个巨大的能力差（23.1 → 27.2 → 38.3）。所以"披露多少"这个问题，严格说应该拆成两个：**披露多少内容**，以及**披露的内容能被多精细地操作**。

### 3.2 谁来决定展开哪一层：模型问、规则匹配，还是训练

这是渐进披露最核心的设计分歧。五种做法，成本递减、可控性递减：

| 做法 | 谁决定 | 代价 | 适合 |
| --- | --- | --- | --- |
| 规则匹配 | 关键词/正则命中即注入 | 命中规则难写；误命中就是干扰 | 关键词足够稳定的场景 |
| 模型主动请求 | 模型看到目录后自己调工具读 | 模型可能根本不问；需要暴露工具 | 通用默认 |
| 引擎代劳 | 引擎判断并展开正文 | 判断逻辑写在引擎里，不在模型里 | 子会话、前置提示这类确定路径 |
| 路由匹配 | 一个训练过的路由器按隐状态选 | 要训练；匹配的是隐藏状态不是文本 | 大量同域能力 |
| 训练内化 | 策略直接学进权重 | 最贵；最难调试 | 长期演进的产品 |

我们的 core 那套走的是**第三种**：模型请求一个 `kind="skill"` 的子会话，引擎替它把正文读出来拼进前置提示。**决定权在模型，执行在引擎**——模型负责"选哪个技能"，引擎负责"把它读出来"。

MoLEM 走的是第四种，但它的匹配对象不是文本而是隐藏状态；AutoMem 走的是第五种，把决策完全交给训练。

选择哪一种，取决于**能力的数量和稳定度**。三五个能力、半年不动，规则匹配最省事。几十个能力、还在长，模型主动请求最灵活。

### 3.3 重名怎么办：三种策略，而且互相矛盾

同一个名字在多个地方出现，是渐进披露里最容易被忽略的冲突源。因为目录是扁平的（名字 → 一条描述），重名就意味着**其中一个能力被完全遮蔽**。

我们仓里现在有三种策略：

**策略一，项目层赢**（core 的 `SkillRegistry.reload`）：先扫项目层根目录，再扫用户层根目录；重名时后来的直接跳过。理由写在源码里："the project takes priority because it's the work the user is doing right now"。**正在做的这件事，应该赢过全局沉淀。**

**策略二，最后一个源赢**（`SkillLoad.listSkills`）：按 built-in → user → project → user-agent → project-agent → user-claude → project-claude → plugin:* 的顺序依次加载，然后 `byName.put(sm.name(), sm)` 覆盖。这条链上，排在 project 之后的 **user-agent、project-agent、user-claude、project-claude 和 plugin 五类源都会盖掉项目层**——"project 赢"这条直觉在这套实现里被反转了五层。

**策略三，最后一个源赢**（deepagents 的 `SkillsMiddleware.beforeModel`）：源顺序由 talon 的 `resolveSkillSources` 决定——先是 `<assistantDir>/skills`，再是环境变量 `DEEPAGENTS_TALON_SKILLS_DIRS` / `SKILLS_DIRS` 按路径分隔符切出来的目录。`all.put(s.name(), s)` 覆盖，源码注释直接写着 "last source wins on duplicate"。**所以在这条路上，环境变量里的目录赢过 assistant 目录。**

三种策略，两种方向。**这是必须在实现层面收敛掉的东西**——不是风格问题，是"用户往哪个目录放技能才生效"的正确性问题。

我们的取舍：**保留策略一**。理由不是"项目层更近"，而是**项目层的内容是这个仓库的作者自己维护的，用户层的内容是别人写的**。当两者同名时，用户大概率是想在项目里覆盖一份通用写法。但代价要说清楚：**遮蔽是彻底的**——用户层那份技能的名字、描述、正文，在项目层同名技能存在期间完全不可见，而不只是正文不加载。

### 3.4 单位成本差：目录和正文差多少

这是整个渐进披露的立身之本：**目录比正文便宜六倍以上，所以"先给目录后给正文"是纯赚的**。

我们做了一次实测。取用的样本是这台机器上**真实会被生产路径扫到的两个目录**：用户层 `~/.aethercode/skills/`（CLI 的 `resolveAethercodeHome` 解析出来的根目录下，一级子目录里带 `SKILL.md` 的有 12 个）和项目层 AetherCode 仓库的 `.aethercode/skills/`（10 个）。合计 **22 个技能**。

按 core 那个注册表自己的规则复算（直接跑仓库里的 `Frontmatter.parse` 与 `SkillRegistry.renderSystemPromptBlock`：描述按 240 字符截断、XML 逐字段转义）：

| 项目 | 字符数 |
| --- | --- |
| `<available_skills>` 目录块总长 | **4,792** |
| 22 份正文（frontmatter 之后的 Markdown）合计 | **30,259** |
| 只放目录比全放正文省下 | **84.2%** |
| 平均每条目录项 | 217.8 |
| 平均每份正文 | 1,375.4 |
| 22 份 SKILL.md 的文件字节合计 | 53,388 字节 |

**结论是：目录块只有全部正文的 15.8%。** 22 个技能的能力说明书全量前置要多花 5 倍以上的上下文，换来的信息量对大多数任务为零。

★ **这里有一处必须说清楚的口径**：上面这组数是**按仓库里那套 frontmatter 解析的真实行为**算的 —— `Frontmatter.parse` 的 `parseHeader` 对单行 `key: value` **会调 `stripQuotes` 剥掉首尾引号**，块标量（`description: |`）按 `|` / `>` 拼接之后 `trim()` 掉尾随换行 ⇒ ★ **所以「按实现读」与「按 YAML 语义读」在这批样本上给出的是同一组数**（描述原文 20,738、目录块 4,792），**没有可挑的口径分歧**；描述里剩下的引号是**正文内部**的引号，转义后才多出那 20 个字符。⇒ ★ **还要提醒一句**：这个样本里有一部分条目是**上游自己的测试残留** —— 上游测试扫目录时留下的临时技能目录，名字里带着上游内部的轮次编号 ⇒ 换一台机器，或者上游再跑一遍测试，这个样本就会变 ⇒ **这组数是「某个时点、某个样本」的实测**，不是常量。

还有一个更细的观察：**目录块的成本里，有 27.1% 是纯 XML 标签**。每条技能的标签骨架固定是 59 个字符（`<skill>` + `<name></name>` + `<description></description>` + `</skill>` 加换行），22 条就是 1,298 个字符，占 4,792 的 **27.1%**。整块 4,792 是这样对上的：**41**（`<available_skills>` 的开闭标签与换行）+ **1,298**（22 条的标签骨架）+ **320**（名字内容，转义后）+ **3,133**（描述内容，转义后——截断后的 3,113 再加上 XML 转义多出来的 20 个字符）。

也就是说，**渐进披露省下来的钱，有四分之一又被标签本身吃掉了**。如果目录条目更多（100 个技能就是 5,900 个字符的纯标签），这个比例会更难看。形状的选择不是审美问题。

### 3.5 描述长度上限：为什么是 240，以及截断掉的东西去了哪

`SkillRegistry.renderSystemPromptBlock` 里那行截断的注释说得很清楚：

```java
            // Truncate very long descriptions so the system prompt
            // doesn't bloat; the full text is in getBody().
```

**240 这个数字背后是一个职责判断**：描述的任务不是"教会模型怎么用这个技能"，而是"让模型判断这个技能跟我有没有关系"。这两件事需要的文字量差一个数量级。

截断的实现是 `desc.substring(0, 237) + "..."`——不是 240 加三个点，而是**截到 237 再补三个点，最终长度恒等于 240**。这是刻意的：让每一条目录项的宽度可预测，目录块的总长可以在渲染前就估出来。

我们的实测：22 个技能的描述原文平均 942.6 个字符，最长的 2,462 个；10 个超过 240。截断把描述总量从 20,738 压到 3,113，**砍掉 85.0%**。

**然后是这一节最要紧的一句：被砍掉的那 85.0%，在 core 这条路上读不回来。**

原因是 `getBody` 返回的是 **frontmatter 之后的 Markdown 正文**，不是整个文件。而我们这些技能的描述是写成块标量（`description: |`）的——里面是完整的"什么时候该用这个技能"的论述。截断砍掉的是 frontmatter 里的内容，`getBody` 只认正文。

所以：**17,625 个字符的技能作者手写内容，模型这一侧读不回来。** 截断只发生在渲染给模型的那块目录里（`SkillRegistry.renderSystemPromptBlock`）；**数据本身没被扔掉**——客户端那侧还能拿到全文（`listSkills` 给的是未截断的描述，`getSkillBody` 给的是正文）。⇒ 缺的不是数据，是「模型没有一条路能把它拿回来」。

这不是一个可以靠调大 240 解决的问题（调到 4096 目录块就回到全量暴露）。这是一个**格式问题**：描述和正文应该是两段东西，frontmatter 里应该只留一句触发条件，完整论述应该放在正文里。现在我们的技能文件不是这么写的，于是截断就变成了有损压缩。

### 3.6 按需加载的失效形态：正文在磁盘上，但模型读不到

`lazy` 这个设计本身是对的，而且省得很实在。core 的注册表有 4 参构造，`lazy=true` 时 `reload()` 只读元数据，正文由 `getBody(name)` 首次调用时从磁盘读、解析、缓存。

```java
    public Optional<String> getBody(String name) {
        ensureFresh();
        Entry e = byName.get(name);
        if (e == null) return Optional.empty();
        // lazy body. If we didn't load the body during
        // reload() (skill registry was constructed with
        // lazy=true), read it from disk now and cache it in
        // the body cache. The cache is separate from the
        // byName map (which is replaced atomically on
        // reload) so a concurrent reload() doesn't lose a
        // freshly-loaded body.
        if (e.body != null) return Optional.of(e.body);
        if (e.meta.path == null) return Optional.empty();
        // Double-checked: another thread may have loaded it
        // while we were parsing.
        String cached = bodyCache.get(name);
        if (cached != null) return Optional.of(cached);
        try {
            String content = Files.readString(e.meta.path);
            Frontmatter.Parsed p = Frontmatter.parse(content);
            bodyCache.put(name, p.body());
            return Optional.of(p.body());
        } catch (IOException ioe) {
            LOG.debug("lazy body read failed for {}: {}", name, ioe.getMessage());
            return Optional.empty();
        }
    }
```

但**按需加载有一个前提：得有一条路能把加载结果送到模型面前**。如果没有，这条设计就退化成了"文件还在那儿"。

我们仓里的真实情况就是这样：

- `aethercode-tools` 模块里**没有任何一行 skill 相关的代码**——没有一个工具能列技能，也没有一个工具能读技能正文；
- 唯一能把正文送到模型面前的路径，是发起一次 `kind="skill"` 的子会话；
- 而子会话是模型自己发起的，主会话的提示词里又没有技能目录，**模型不知道自己能发起技能子会话**。

所以渐进披露的三层里，第一层在主会话是空的，第三层在主会话是断的。**中间那层决策根本不会发生，因为模型看不见可选项。**

### 3.7 渐进披露的失败模式：注入可能比不注入更差

这一节讲我们从论文里学到的最重要的一件事，而且是反直觉的。

MoLEM 的 ExpeL（检索式记忆）在最终阶段的 Code 任务上准确率 **60.60**，比什么都不注入的 Vanilla 预训练模型（**72.00**）低了 **11.40 个百分点**。论文把原因写得很清楚：检索进来的范例会和代码生成的提示互相干扰。

PRO-LONG 的数据指向同一个方向，只是角度不同：它的工具阶梯里，**从"能跑 Python"（38.3）到"能写、编辑文件"（41.2）只涨 2.9 分**——而 no-log 基线（一个有完整文件工具、但没有日志的 coding agent）拿的是 24.0。也就是说，在"能不能编程式地操作上下文"这件事上，**多给的那点上下文几乎不值钱**。

把这两条合起来，可以得到一个明确的设计判断：

> **披露的"多"本身不是收益，披露的"可编程性"才是。**

这直接否定了"把更多技能塞进上下文"这条直觉。目录里多 10 个技能，如果那 10 个的描述彼此语义相近，模型的匹配准确率会掉；如果它们都很长，截断会让关键的触发条件丢掉。**两边的损失都会超过多出来的那点收益。**

对我们的直接含义：**能力数量应该靠"目录精准"来增长，而不是靠"目录变长"来增长。** 每加一个技能，都要问一句：它的描述和已有的描述，模型能分得开吗？

### 3.8 形状要抄模型见过的约定

最后一条设计判断，关于**目录用什么形状**。

core 那个注册表的 XML 形状，源码注释里写明了动机：形状镜像一个已有的约定（开标签、一条技能一个 `<skill>`、闭标签），这样"在那个约定上训练过的模型能正确解析它"。

```java
    public String renderSystemPromptBlock() {
        List<SkillMeta> all = list();
        if (all.isEmpty()) return "";
        StringBuilder sb = new StringBuilder();
        sb.append("\n\n<available_skills>\n");
        for (SkillMeta m : all) {
            sb.append("<skill>\n");
            sb.append("<name>").append(escapeXml(m.name())).append("</name>\n");
            String desc = m.displayDescription();
            // Truncate very long descriptions so the system prompt
            // doesn't bloat; the full text is in getBody().
            if (desc.length() > 240) desc = desc.substring(0, 237) + "...";
            sb.append("<description>").append(escapeXml(desc)).append("</description>\n");
            sb.append("</skill>\n");
        }
        sb.append("</available_skills>\n");
        return sb.toString();
    }
```

这条判断的本质是：**披露格式本身是一种协议，模型的解析能力是按协议训练出来的。** 我们自己发明的形状，模型只能靠上下文里的文字描述去猜它的语义；一个模型见过的形状，解析是免费的。

我们的 deepagents 那套用了完全不同的形状（Markdown 列表、`**Label Skills:**` 标题、`- **name**: description` 加一行 `  - Path:`），但配套的提示模板里明确写了 "progressive disclosure" 并且把使用步骤写成四步。**两种形状、两种哲学，目标是同一个。**

---

## 四、AetherCode 的实现

这一节讲我们自己。下面这张图是两条生产路径的全貌：

```mermaid
graph TD
    CLI["CLI 与守护进程"] -->|"装配"| ENG["AetherCodeEngine"]
    ENG -->|"构造"| SR["core 的 SkillRegistry"]
    SR -->|"渲染"| XML["available_skills 目录块"]
    XML -->|"注入"| CHILD["派生子会话的前置提示"]
    TAL["talon 运行时"] -->|"解析来源"| RSS["resolveSkillSources"]
    RSS -->|"装配"| CDA["CreateDeepAgent.create"]
    CDA -->|"加入"| MW["SkillsMiddleware"]
    MW -->|"注入三元组"| SP["模型可见的 system prompt"]
```

### 4.1 我们为什么有两套，它们的边界在哪

仓里接在生产路径上的技能机制有两套，机制完全不同。

**第一套是文件式的**：`org.aethercode.core.skill.SkillRegistry`，core 模块里的。它直接扫本地目录，构造点在 SDK 的 `AetherCodeEngine` 构造器里——四个参数是项目层根目录列表、用户层根目录列表、重载间隔、以及一个 `lazy` 标志位，CLI 和守护进程都传 `true`。CLI 那边由 `Main.buildEngineForSession` 把项目层解析成 `<cwd>/.aethercode/skills`、用户层解析成 `resolveAethercodeHome().resolve("skills")`（即 `~/.aethercode/skills`，可用 `AETHERCODE_HOME` 覆盖）。

**第二套是后端式的**：`org.aethercode.deepagents.middleware.SkillsMiddleware`，deepagents 模块里的。它不碰文件系统，而是通过 `BackendProtocol` 的 `ls` 和 `downloadFiles` 读每个源目录下的 `SKILL.md`，因此同样一套代码既能读本地目录也能读远端后端。

装配点在这里：

```java
        if (skills != null && !skills.isEmpty()) {
            // R3 fix: pass the default skills system-prompt template so
            // wrapModelCall actually injects the loaded skill list into
            // the model-visible system prompt. The 2-arg SkillsMiddleware
            // constructor uses SkillsPrompts.SKILLS_SYSTEM_PROMPT
            // internally; the previous 3-arg call with a {@code null}
            // template caused wrapModelCall to short-circuit and skip
            // the injection (see the "template is null" early return in
            // SkillsMiddleware.wrapModelCall).
            chain.add(new SkillsMiddleware(resolvedBackend, skills));
        }
```

生产来源是 talon 运行时的 `DeepAgentRuntime.resolveSkillSources`：有 `assistantDir` 就用 `<assistantDir>/skills`（还会顺手把目录建出来），再叠加环境变量 `DEEPAGENTS_TALON_SKILLS_DIRS` / `SKILLS_DIRS` 按路径分隔符切出来的一串目录。源列表为空时返回 null，`CreateDeepAgent` 那边的 `skills != null && !skills.isEmpty()` 判断不成立，这个中间件根本不会被装上。

**边界很清楚**：文件式那套服务 CLI 与守护进程（文件在本地，进程直接读）；后端式那套服务 talon 运行时（后端可能是远端）。它们的共同点是**都只把元数据放进模型上下文，正文都靠另一条路径**。

但两套连"目录有多贵"都不在一个量纲上。core 那套把描述截到 **240** 字符（`renderSystemPromptBlock` 里的硬编码），deepagents 那套截到 **1024** 字符（`SkillsPrompts.MAX_SKILL_DESCRIPTION_LENGTH`）而且**渲染时不做二次截断**——一份 900 字符的描述，在 core 的目录里被砍到 240，在 deepagents 的技能清单里原样出现。**同一份技能文件，走两条生产路径，模型看到的索引长度差三倍多。**

### 4.2 项目层优先：为什么「正在做的这件事」要赢过「全局沉淀」

core 的 `reload` 里，项目层根目录排在用户层根目录前面，重名时后来者直接跳过。源码里的理由是："the project takes priority because it's the work the user is doing right now"。

我们认这个理由，而且要把它说得更硬一点：**项目层的技能是这个仓库的作者自己写的，用户层的技能是别人写的。** 当同一个名字在两处出现时，用户几乎总是想在项目里覆盖一份通用写法——这正是全局沉淀该有的覆盖语义。如果反过来（用户层赢），那用户改不动自己项目里的技能，而别人的通用技能会一直挡在那儿。

代价要说清楚：**遮蔽是彻底的，不是"降级"**。项目层那份存在时，用户层那份的目录项不会出现、正文也不会被加载，名字也查不到。而且按需加载的正文缓存是按名字存的，所以不存在"先加载了用户层的、切到项目层还能读回来"这种情况。

### 4.3 按需加载：正文不进常驻内存，但 IO 一点没省

core 注册表的 4 参构造把 `lazy` 打开之后：

- `reload()` 只保留每个技能的 name、description、来源、路径、修改时间，**不把正文放进常驻的映射**；
- `getBody(name)` 第一次被调用时才从磁盘读整个文件、解析 frontmatter、把正文放进一个独立的缓存。

省下来的常驻内存是全部正文的体积——在我们这台机器上是 30,259 个字符，压成 4,792 个字符的目录块。

但这里有一个我们必须诚实指出的细节：**按需加载省的是常驻内存和注入 prompt 的体积，不省文件读取和 frontmatter 解析的 IO。** 因为 `reload()` 里无论 lazy 与否，都会 `Files.readString(skill)` 把整个文件读进内存、跑一遍 `Frontmatter.parse`，只是 lazy 时把解析出来的正文丢掉。也就是说，22 个技能的目录扫描，每次都要做 22 次整文件读。

这是我们下一步要改的地方之一：元数据扫描应该只读 frontmatter 那一段，读到关闭的 `---` 就停。

### 4.4 `<available_skills>` 的 XML 形状：为什么要模仿一个模型见过的约定

代码在 3.8 节已经贴出来了，这里只补三点判断。

**第一，形状是协议，不是排版。** 我们沿用的这个形状（开标签、一条一个、闭标签）是模型在别处见过的约定，所以解析是免费的。反过来说，如果我们自己发明一个形状，就得在提示词里用散文描述它的语义，那部分描述本身又要占目录块的空间。

**第二，240 截断是职责边界，不是容量妥协。** 描述的职责是"让模型判断相关性"，不是"教会模型怎么用"。我们那个 3.5 节说的格式问题（详述写在 frontmatter 里、截断后读不回来）是真问题，但解法是改格式，不是改上限。

**第三，XML 转义是必须的，不是洁癖。** 描述是用户写的任意文本，直接拼进提示词等于给了一个提示注入的口子。`escapeXml` 把 `<`、`>`、`&`、`"`、`'` 五个字符全部转义。

### 4.5 deepagents 那条：把「渐进披露」四个字写进提示词

后端式那套的提示模板在 core 的 `SkillsPrompts.SKILLS_SYSTEM_PROMPT` 常量里。这段英文是我们见过的、把渐进披露讲得最清楚的一段：

```java
    /** Default system-prompt template. */
    public static final String SKILLS_SYSTEM_PROMPT = """
            ## Skills System

            You have access to a skills library that provides specialized capabilities and domain knowledge.

            {skills_locations}{skills_load_warnings}

            Sources labeled "Deepagents" are specific to this agent tool; sources labeled "Agents" are shared across all agent tools on this machine.

            **Available Skills:**

            {skills_list}

            **How to Use Skills (Progressive Disclosure):**

            Skills follow a **progressive disclosure** pattern - you see their name and description above, but only read full instructions when needed:

            1. **Recognize when a skill applies**: Check if the user's task matches a skill's description
            2. **Read the skill's full instructions**: Use `read_file` on the path shown in the skill list above.
                Pass `limit=1000` since the default of 100 lines is too small for most skill files.
            3. **Follow the skill's instructions**: SKILL.md contains step-by-step workflows, best practices, and examples
            4. **Access supporting files**: Skills may include helper scripts, configs, or reference docs - use absolute paths

            **When to Use Skills:**

            - User's request matches a skill's domain (e.g., "research X" -> web-research skill)
            - You need specialized knowledge or structured workflows
            - A skill provides proven patterns for complex tasks

            **Executing Skill Scripts:**
            Skills may contain Python scripts or other executable files. Always use absolute paths from the skill list.

            **Example Workflow:**

            User: "Can you research the latest developments in quantum computing?"

            1. Check available skills -> See "web-research" skill with its path
            2. Read the full skill file: `read_file(file_path="...", limit=1000)`
            3. Follow the skill's research workflow (search -> organize -> synthesize)
            4. Use any helper scripts with absolute paths

            Remember: Skills make you more capable and consistent. When in doubt, check if a skill exists for the task!""";
```

这段模板里有三件事值得学：

- **它把"什么时候读"写成了第 1 步**，而不是第 2 步。顺序很重要：先判断相关性，再读正文。模型最容易犯的错是跳过第一步直接读。
- **它给了具体参数**：`limit=1000`，并解释了为什么（默认 100 行对大多数技能文件太小）。这种"别用默认值，用这个值，因为这个原因"的写法，比单纯给个数字有效得多。
- **它带了一个完整示例**（四步），而不只是抽象描述。

而 `SkillsMiddleware.beforeModel` 只往状态里放 `(name, description, path)` 三元组，`wrapModelCall` 才把它们渲染进模型可见的 system prompt——**和 core 那套的"目录先行、正文按需"是同一个结构。**

### 4.6 还没到位的（我们数出六条）

这一节是我们这篇最不想写、但最该写的部分。

**第一条，主会话看不到技能目录。** `renderSystemPromptBlock()` 在整个仓的主代码里**只有一个调用点**，在 `AetherCodeEngine.buildChildPreamble` 里——也就是只在**派生子会话**的前置提示里渲染。而 `AetherCodeEngine.defaultSystemPrompt` 组装的段落是 identity、environmentFrom、toolingFrom、rules、designFirst、agents，**没有 skills 段**。对照着看很清楚：agent 有对应物（`agentsBlock` 渲染 agent 索引），技能没有。

**第二条，没有任何工具能读到技能正文。** `aethercode-tools` 模块里搜不到任何 skill 相关的代码。模型要拿正文，只能发起一次子会话；而由于第一条，主会话的模型既不知道有技能、也不知道有"技能子会话"这回事。**渐进披露的第二层在主会话里是断的。**

**第三条，被截断的描述读不回来。** `getBody()` 返回 frontmatter 之后的正文。我们这 22 个技能的描述原文合计 20,738 个字符，截断后剩 3,113 个，**丢掉的 17,625 个字符模型这一侧读不回来**（客户端那侧还能拿到全文，详见 3.5）。

**第四条，deepagents 那套会重复注入。** `SkillsMiddleware.formatSkillsList` 按 source 标签分组渲染，但每个标签下都列**全部**技能——源码注释自己承认了这一点（"we emit every skill under every label when no per-source map is available"）。结果是 N 个源就把技能清单写 N 遍。talon 那条路在设了 `DEEPAGENTS_TALON_SKILLS_DIRS`（或 `SKILLS_DIRS`）时就有两个源（assistant 目录 + 环境变量目录），**同一批技能在这个机制下会被写两遍**。而清单本身的长度是 O(技能数 × 描述长度) 的量级——翻倍就是把这笔开销乘以二。

**第五条，桌面端只有客户端方法，没有面板。** `aethercode-desktop/src/lib/methods.ts` 里有 `listSkills`、`getSkillBody`、`reloadSkills` 三个方法，注释里说"桌面端的技能面板调用这些"。但 `components/` 目录下**没有任何技能面板组件**，`store` 里也**没有 `refreshSkills` 这个方法**（它只出现在一个测试文件的 mock 里）。更具体的一处：欢迎页有一块「加载 skill」的磁贴，它点了会往窗口上派发一个 `aethercode:open-skills-panel` 事件——**全仓没有任何一处监听这个事件**（只有那一个派发点）⇒ 点下去什么也不会发生。这是典型的"接口在、界面断"。

**第六条，四套实现并存，四套全是死的。** 逐个查了可达性：

- `org.aethercode.skills.SkillMarketplace`（内置技能市场，带五个内置技能：`frontend-review`、`backend-debug`、`sql-optimizer`、`security-audit`、`test-author`）：**生产路径上**唯一的构造点**在它自己内部**（`fromDirs` 方法里），而 `fromDirs` 除了它自己的单测之外没有任何调用方。**没有生产调用方。**
- `org.aethercode.skills.SkillRegistry.loadDir`：只被 `SkillMarketplace.fromDirs` 和 `aethercode-workflows` 的 `SkillComposer` 调用。而 `SkillComposer.forCwd` 有**两个**调用点：`aethercode-workflows` 的 `DefaultWorkflowService`（构造器）与 `WorkflowEngine.forCwd`。两条链路都没有生产调用方——`DefaultWorkflowService.with(spawner)` 在主代码里**没有调用点**（CLI 的 workflow 命令用的是 `StubWorkflowService`，它的 `run` 方法直接抛 "not yet wired in this build"），`WorkflowEngine.forCwd` 在主代码里同样没有调用点，只有单测调用它。**不在生产路径上。**
- `org.aethercode.code.skills.SkillLoad.listSkills`：八个来源（built-in / user / project / user-agent / project-agent / user-claude / project-claude / plugin:*），递归 `Files.walk` 找 `SKILL.md`，合并策略是后写覆盖前写。**全仓没有调用点。**
- `org.aethercode.code.tui.widgets.SkillTrustScreen`、`SkillTrust`、`PluginSkillsAdapter`、`SkillInvocation`：同样都没有调用点。

还有一个连带发现：`aethercode-examples` 模块里有五个文件 import 了 `org.aethercode.graph.CreateDeepAgent` 和 `org.aethercode.graph.DeepAgent`，而仓里实际的包是 `org.aethercode.deepagents.graph`——**`org.aethercode.graph` 这个包在仓里根本不存在**。这个断链一直没被发现，是因为 `aethercode/aethercode-examples/pom.xml` 把 maven-compiler-plugin 的 `skipMain` 设成了 `true`（`skipTestCompile` 也是 `true`，surefire 的 `skipTests` 也是 `true`）。**这些示例源码从来没有被编译过。**

### 4.7 代价：轮询、扫描，和目录膨胀

最后说说我们为这套机制付了什么。

**重载是 10 秒轮询。** `ensureFresh()` 在每次 `list()` 和 `getBody()` 时检查 `now - lastReloadAt > reloadIntervalMs`，默认间隔 10,000 毫秒。所以一个刚写好的 `SKILL.md`，最长要等 10 秒才出现在目录里——除非显式调 `reloadSkills` RPC。构造函数里还有一次初始 `reload()`，那次是同步的。

**扫描成本随目录数线性增长。** 每个根目录是一次一级子目录枚举，每个子目录是一次整文件读。22 个技能 = 22 次整文件读，每 10 秒一轮（只要有调用触发 `ensureFresh`）。而且如 4.3 所说，按需加载并不省这次读——省的是解析出来的正文，不省 IO。

**目录膨胀会先在标签上收费。** 按 3.4 的实测，目录块里 27.1% 是纯 XML 标签。50 个技能时标签就要 2,950 个字符；100 个技能时，光标签就接近 6,000 个字符，而且描述总量会因为截断而保持在 240 × N 的量级——**目录块的长度大致是线性于技能数的，不会因为截断而收敛**。

**还有一个隐性代价：多源时的清单重复。** 见 4.6 第四条，这个重复是乘性的。

---

## 五、小结

技能与渐进披露这件事，难点从来不在"能不能把能力写成文件"。写成文件很容易。

难的是**披露的三层要在同一个时刻保持一致**：目录里说有 22 个技能，正文里就有 22 份可读的内容，模型有一条路能读到其中一份。我们现在只做到了第一层的一半。

三节里最要紧的三条判断：

**一，目录比正文便宜六倍以上，所以渐进披露的方向是对的。** 22 个技能的目录块 4,792 个字符，全量正文 30,259 个字符——只放目录省 84.2%。这个方向没有争议。

**二，"更多"不等于"更好"，"可编程地访问"才等于"更好"。** MoLEM 的检索式方法在代码生成上比什么都不注入低 11.40 个百分点；PRO-LONG 的工具阶梯里，写文件只值 2.9 分，而 grep 加 Python 值 11.1 分。我们自己那 27.1% 的标签开销，是同一个道理在我们身上的投影。

**三，渐进披露的每一步都要能落地，否则就是一层幻觉。** 我们的目录渲染只发生在子会话里，主会话看不到；没有任何工具能读正文；被截断的 17,625 个字符，模型这一侧永远拿不回来。**一个模型看不见的能力清单，和不存在的能力清单，对模型来说是同一件事。**

我们接下来要做的事很具体：

- 把 `<available_skills>` 目录块接进**主会话**的系统提示词，和 `agentsBlock` 对称；
- 给技能正文一个**模型可调的工具**，让第二层决策真的能发生；
- 把技能文件的格式改成**两段式**——frontmatter 只留一行触发条件，完整论述挪进正文——这样 240 字符截断不再丢信息；
- 把重名策略**收敛到一个实现**上，方向是项目层赢；
- 把另外三套实现的去留写进路线图，**要么接上生产路径，要么删掉**；
- 修 `formatSkillsList` 的重复注入，和 `examples` 模块那个从来没被编译过的断链。

能力不该一次全交出来。但**该交的那一份，必须真的交到模型手上**。

---

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 把日志写全、用代码读回来：工具阶梯消融 23.1 → 27.2 → 38.3 → 41.2；相对 no-log 基线提升 15.7–21.0 个百分点、平均 18.0 个百分点；GPT-5.5 上 41.2% pass@1 vs WorldModeler 45.1%，Claude Code 上 best@2 82.1% vs Schema 84.4% | [PRO-LONG: Programmatic Memory Enables Long-Horizon Reasoning](https://arxiv.org/abs/2607.20064)（预印本，2026-07，未见同行评审），§3.1、Table 1、Table 2 |
| PRO-LONG 的摘要写的是 "up to 76.1% pass@1"（上限，Fable 5 一列），且 97.4% best@2 与 1,750 美元来自 2,000 次动作预算，与 500 次预算的 76.1% 不同源 | 同上，摘要与 §3.1 |
| 把记忆当第一类动作去训：论文摘要自己的表述是「只优化记忆即得 ∼2×–4× 提升」；Table 1 给的是绝对进度率（sliding window 19.55 / 2.50 / 0.00，+chain-of-thought 17.27 / 10.00 / 0.00，AutoMem v0 25.00 / 7.50 / 0.42，+scaffold opt. 47.27 / 27.50 / 1.57，+memory training 51.36 / 30.00 / 1.85，三列分别是 Crafter / MiniHack / NetHack），§3.2 另给同一环境内的倍数 ×1.89 / ×3.67 / ×3.74；评审器用的是 Claude Opus 4.6 / Opus 4.7（§3.1 Base model and meta-LLM） | [AutoMem: Automated Learning of Memory as a Cognitive Skill](https://arxiv.org/abs/2607.01224)（预印本，2026-07，未见同行评审），Table 1、§3.1、§3.2、§6 |
| 把能力藏进潜变量：MoLEM 最终平均 73.93%，相对 Vanilla 63.53% 为 +10.40%；三域增益分解为 28.80 / 0.20 / 2.20；ExpeL 在 Code 上 60.60%，比 Vanilla 72.00% 低 11.40 个百分点 | [Dynamic Mixture of Latent Memories for Self-Evolving Agents](https://arxiv.org/abs/2605.21951)（预印本，2026-05，未见同行评审），Table 1 与 §5.2 |
| 先清洗说明书再教模型读：ToolBench-V 使 query 质量 52.7% → 98.8%、API-call 准确率 25.6% → 81.3%；Pass Rate 83.8%；训练样本 15,390 vs 73,423；ECR 9.1% → 58.9%，基座 35.4%、GPT-4 51.1% | [Tool-MVR: Advancing Tool-Augmented Large Language Models via Meta-Verification and Reflection Learning](https://arxiv.org/abs/2506.04625)（KDD 2025，同行评审，DOI 10.1145/3711896.3736835），Table 1、Table 2、Table 4 |
| Tool-MVR 的 "by 15.3% / by 23.9%" 是绝对百分点差；Table 4 的 Avg. 按案例数 344 / 388 / 178 加权（复算 58.92%，而三项算术平均为 62.47%） | 同上，Table 2、Table 4 与 §4.1 |
| 框架横截面：11 个框架的记忆支持矩阵中，过程性记忆仅 Semantic Kernel 与 MetaGPT 支持；普遍缺乏运行时发现，论文建议建注册表 | [Agentic AI Frameworks: Architectures, Protocols, and Design Challenges](https://arxiv.org/abs/2508.10146)（IEEE 2025，同行评审），Table III、Table IV 与 §V |
| AetherCode 的技能机制：两套生产实现、两套死实现、目录块的形状与 240 字符截断、按需加载的正文缓存、项目层优先的重名策略、deepagents 的三元组注入与重复渲染、桌面端只有客户端方法、以及 `examples` 模块从未编译过的断链 | AetherCode 仓库：`aethercode-core` 模块的 `SkillRegistry.reload`、`SkillRegistry.getBody`、`SkillRegistry.renderSystemPromptBlock`、`Frontmatter.parse`、`SkillsPrompts.SKILLS_SYSTEM_PROMPT`；`aethercode-sdk` 模块的 `AetherCodeEngine.defaultSystemPrompt`、`AetherCodeEngine.buildChildPreamble`；`aethercode-deepagents` 模块的 `SkillsMiddleware.beforeModel`、`SkillsMiddleware.formatSkillsList`、`CreateDeepAgent.create`；`aethercode-talon` 模块的 `DeepAgentRuntime.resolveSkillSources`；`aethercode-cli` 模块的 `Main.buildEngineForSession`、`Main.resolveAethercodeHome`；`aethercode-protocol` 模块的 `AetherCodeMethods.listSkills`、`HttpJsonRpcServer`；`aethercode-code` 模块的 `SkillLoad.listSkills`、`SkillTrustScreen`；`aethercode-skills` 模块的 `SkillMarketplace.fromDirs`；`aethercode-workflows` 模块的 `SkillComposer.forCwd`、`StubWorkflowService.run` |
| 目录与正文的实测单位成本差（22 个技能：目录块 4,792 字符 vs 全部正文 30,259 字符，省 84.2%；XML 标签占 27.1%；描述从 20,738 截到 3,113，丢 85.0%） | 本机实测：按 `SkillRegistry.renderSystemPromptBlock` 与 `Frontmatter.parse` 的规则复算 `~/.aethercode/skills/` 与 AetherCode 仓库 `.aethercode/skills/` 下的 22 个 `SKILL.md` |
