---
layout: article
title: "[AetherCode] Agent 记忆：难的不是记住，是忘掉"
date: 2026-12-04 10:20:00 +0800
tags: [记忆机制, 智能体工程, 工程方法]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：记忆机制不是「把上一轮说过的话存起来」那么薄。在 agent 里它承担的是一件很具体的事：**让这一轮能用上一轮的东西，同时不让上一轮的东西把这一轮带偏。**
>
> 读完你会拿到三样东西。一是**记忆机制真正要解决的难题**——上下文窗口再大也不等于记忆；记什么和记住一样难；过时的记忆比没有记忆更危险；记错了比没记更糟；记忆是关于「谁的」；以及记忆要能被审计和撤回。二是**现在有几条技术路线**（分层与虚拟上下文、观察—反思—规划、语言式强化、遗忘曲线、生产化抽取合并检索、结构化图记忆、元学习记忆设计、潜变量记忆、程序化记忆、主动遗忘），每条能解决什么、代价是什么，以及**为什么「图记忆更好」这个假设现在有了直接的反证**。三是**AetherCode 的实现**：五个作用域、词法召回、五个 Tier 的写侧、一条**曾经什么都不删、现在软删这条路已经通了但仍欠着节流、硬删入口、以及与召回路径的接驳**的遗忘策略，以及我们为此付过的真实代价——包括一次把测试条目写进用户真实记忆目录的事故，一次跨会话「写了却读到空」的分裂，和一处写文章时才发现的静默断线（它让 Tier 2 的 Case 抽取在生产里一次都没跑过，Tier 3 的「同工具 ≥3 次」那一支也一直是死代码——已经在写作过程中补上）。
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

<!--more-->

先讲一件我们真实踩到的事。

某一轮会话结束时，agent 把这次工作的结论写进了项目记忆。下一轮会话启动，读项目记忆，读到的是空的。

不是"内容为空"，是**读的根本不是同一个文件**：写的那条路径落在 `MEMORY.md`，读的那条路径去读 `PROJECT_MEMORY.md`。中间没有任何东西报警——写成功返回了 true，读成功返回了空字符串。

修的时候，源码里留了一句注释，我们一直把它当警示看：

> Half-migrating the API is worse than not migrating.

**半迁移比不迁移更糟**，因为半迁移会给你"记忆在工作"的错觉。

这件事让我意识到一件之前没想清楚的事：**记忆机制不是"存取"两件事，是"写在哪 / 读哪 / 什么时候写 / 谁读"四件事的乘积。** 错一环，整条链是死的，而且**死得静默**——写路径返回成功，读路径返回空，两边都不报错。

更麻烦的是，这类故障有一个共同特征：**在同一个进程里测不出来**。你写完立刻读，当然读得到。记忆的价值全在跨会话，而跨会话的断裂只有在**换一个进程、换一次启动**之后才暴露。

下面分四部分讲：难题、方案、关键设计考量、AetherCode 的实现。

---

## 一、记忆机制要解决的是哪几类难题

### 1.1 上下文窗口不是记忆

窗口是「**这一轮**能看见多少」，记忆是「**下一轮**还记不记得」。这是两件事，而第二件不会因为第一件变大而变好。

LongMemEval（ICLR 2025，[arXiv:2410.10813](https://arxiv.org/abs/2410.10813)）把这件事量化了。它评五项长期记忆能力——信息抽取、多会话推理、时序推理、知识更新、弃答——500 道题嵌在可自由扩展的对话历史里。结论是：

> 商业聊天助手与长上下文 LLM 在跨持续交互的记忆上，**准确率掉了 30%**。

注意这个对比的两边：一边是**产品级、上下文窗口巨大**的系统，一边是专门为"记不住"设计的基准。掉 30% 意味着**长上下文本身没有解决问题**。

还有第二层：**塞满窗口不等于用好窗口**。Lost in the Middle（TACL 2023，[arXiv:2307.03172](https://arxiv.org/abs/2307.03172)）发现，相关信息出现在输入的开头或结尾时表现最好，出现在长上下文的**中间**时显著退化——**即使对那些号称长上下文的模型也成立**。

⇒ **记忆要解决的第一件事，是把"该被用的信息"从"上下文里的某个位置"变成"被选出来放在该在的位置"。**

### 1.2 记什么，和记住一样难

一个很自然的想法是：把更多东西存下来不就完了？

PRO-LONG（[arXiv:2607.20064](https://arxiv.org/abs/2607.20064)）把这个想法明确地反驳了。它的论证是：

> 现有的上下文管理方法通常围绕一个权衡展开——**保留的信息越多，相关细节就越难被检索到**。

这不是"存储不够"的问题，是**"信噪比"的问题**。一段 50 万 token 的历史里，那一条你要的约定被埋在中间，而模型恰好最不擅长读中间。

所以记忆系统的第一性问题不是"存多少"，是**存什么、以及怎么把它找回来**。

一个具体的解法是 A-MEM（NeurIPS 2025，[arXiv:2502.12110](https://arxiv.org/abs/2502.12110)）：它借 Zettelkasten 的做法，**一条记忆不是一个字符串，而是一张带上下文的卡片**——

> 当一条新记忆被加入时，我们生成一张包含多个结构化属性的完整笔记，包括**上下文描述、关键词和标签**。

而且新记忆进来会**改写旧记忆的上下文描述**（原文称之为 memory evolution）。这是对 1.2 的正面回答：**记忆单元本身要有结构，否则"找回来"这件事无从下手。**

### 1.3 过时的记忆比没有记忆更危险

这是本篇最核心的一条。

Darwinian Memory（[arXiv:2601.22528](https://arxiv.org/abs/2601.22528)）在 GUI agent 上点出两个瓶颈，一个是粒度错配，另一个是：

> **context pollution —— 过时经验的静态累积把 agent 推向幻觉。**

这句话值得拆开看。过时记忆之所以比没有记忆更危险，是因为它**不是以"可能过时的资料"的形式进入 prompt 的，它是以"事实"的形式进入的**。模型没有办法区分「用户三个月前说的偏好」和「用户现在说的偏好」，除非你在系统里做了区分。

⇒ **记忆系统里，删除不是维护，是正确性。**

这条也解释了为什么本篇的主线是"难的不是记住，是忘掉"。

### 1.4 记错了，比没记更糟

Reflexion（[arXiv:2303.11366](https://arxiv.org/abs/2303.11366)）把这件事写得很直白：

> Reflexion agent **口头反思**任务反馈信号，然后把反思文本保存在一个**情节记忆缓冲区**里，用来在后续尝试中**诱导更好的决策**。

关键词是"诱导决策"。**记忆内容一旦进入 prompt，它就是模型会照着执行的东西。** 一条写错的记忆不是"少了一条信息"，是"稳定地做错"。

LongMemEval 专门把"知识更新"列成五项能力之一——**记的东西变了怎么办**。这和"记得对不对"是两个不同的问题：前者是**时效**，后者是**准确性**。

⇒ 推出一条设计要求：**记忆的溯源信息（这条从哪来、什么时候写的、谁写的）必须是一等公民**，不是可以后补的元数据。因为没有溯源，你就无法判断一条记忆是不是已经过时。

### 1.5 记忆是关于"谁的"

同一台机器上，有四种东西的可见范围完全不同：

- 用户级的通用偏好（"我习惯用 pnpm 不用 npm"）
- 某个项目的约定（"这个仓库的测试要跑 `mvn -o test`"）
- 这次会话的临时结论（"刚才那个接口是 `/v2` 不是 `/v1`"）
- 只在这台机器上的东西（"本机的 JDK 在 D:\java\21"）

把它们混在一起的代价非常具体：**把 A 项目的内部约定带进 B 项目**，或者**把临时结论当成长期约定**。

⇒ **作用域必须是记忆系统的第一个字段**，而不是靠"放在哪个目录"顺带实现。后者在你需要跨作用域读取时就会碎掉。

### 1.6 记忆要能被审计，也要能被撤回

这一条在工程上最常被忽略，但它是最后一道防线。

记忆文件通常是**普通文本文件**：用户能编辑、能提交进 git、能被别的工具读到。一条被写进去的敏感信息，如果没有"这条从哪来、谁能看、怎么删"的机制，就等于**永久泄漏**——因为它是**被设计成一直留在那里的**。

⇒ 记忆系统需要三个属性：**可审计**（发生过什么）、**可撤回**（怎么删）、**可界定**（谁能读）。

### 1.7 小结

| 难题 | 它的实质 |
|---|---|
| 窗口不是记忆 | 长上下文不解决跨会话记忆，准确率照样掉 30% |
| 记什么和记住一样难 | 保留越多，检索越难 |
| 过时记忆比没记更危险 | 它是以"事实"的形态进入 prompt 的 |
| 记错了比没记更糟 | 记忆内容会被当成指令执行 |
| 记忆是关于"谁的" | 作用域是字段，不是目录约定 |
| 要能审计和撤回 | 记忆是设计上就长期存在的东西 |

---

## 二、方案：现在有哪几条路

这一节把学术界的路线和工程界的路线并排放，看清每条能解决什么、代价是什么。

### 2.1 分层与虚拟上下文管理：把记忆当操作系统

MemGPT（[arXiv:2310.08560](https://arxiv.org/abs/2310.08560)）的思路是直接搬操作系统的：

> 我们提出**虚拟上下文管理**，其灵感来自传统操作系统中提供"大内存"外观的分层记忆系统——**通过在快存储与慢存储之间搬运数据**来实现。

它还加了一个机制：**interrupts**，让模型可以主动打断用户去换页——相当于程序主动发起换出。

**强在**：它把"上下文管理"从 prompt 工程变成了**系统问题**，而且给了"为什么是分页"一个直觉上说得通的答案。

**弱在**：分页、换页、状态机都得自己实现。工程量实打实。

### 2.2 观察—反思—规划：记忆的内容是"教训"

Generative Agents（[arXiv:2304.03442](https://arxiv.org/abs/2304.03442)）的架构三件套：

> 我们描述了一个扩展大型语言模型的架构，用于**用自然语言存储 agent 的完整经历记录**，**随时间把这些记忆综合成更高层的反思**，并**动态检索**它们以规划行为。

**强在**：记忆的内容是"反思"而不是"事实"。这正好对上 1.4——记忆参与决策，但参与的方式是"经验"而不是"指令"。

**弱在**：每轮都要产生中间表示，成本高；而且整条链的质量全压在"反思生成得好不好"上。

### 2.3 语言式强化：不改权重也能学

Reflexion（[arXiv:2303.11366](https://arxiv.org/abs/2303.11366)）是上一条的强化版：它明确**不更新权重**，只靠语言反馈。摘要报告的结果是：

> Reflexion 在 HumanEval 编码基准上达到 **91% pass@1**，超过此前 state-of-the-art 的 GPT-4 的 **80%**。

**强在**：把"从错误里学"这件事的成本从"训练"降到了"写一段文本"。

**弱在**：反思质量决定一切，而且它只在**有反馈信号**的时候才触发——这条约束后面还会再出现（3.3）。

### 2.4 遗忘曲线式的更新：遗忘成为机制的一部分

MemoryBank（[arXiv:2305.10250](https://arxiv.org/abs/2305.10250)）的做法：

> MemoryBank 融入了一个受 **Ebbinghaus 遗忘曲线理论**启发的**记忆更新机制**，允许 AI **根据经过的时间与记忆的相对重要性来遗忘和强化记忆**。

**强在**：**遗忘不是事后清理，是机制的日常组成部分。** 这正是本篇主张的方向。

**弱在**：参数来自人类记忆科学的类比，agent 的数据分布跟人脑不一样，类比未必成立。

### 2.5 生产化的抽取—合并—检索

Mem0（[arXiv:2504.19413](https://arxiv.org/abs/2504.19413)）是这条路线里工程味最重的：它从持续对话里**动态抽取、合并、检索**显著信息，并且在 LOCOMO 基准上跟**六类基线**做了对比——已建立的记忆增强系统、不同 chunk 大小与 k 值的 RAG、全上下文方案、开源记忆方案、商业模型系统、以及一个专用的记忆管理平台。

摘要报告的数字：

> Mem0 在 **LLM-as-a-Judge** 指标上相对 OpenAI 有 **26% 的相对提升**；带图记忆的变体比基础配置再高约 **2%**。
>
> Mem0 达到 **91% 更低的 p95 延迟**，节省 **超过 90% 的 token 成本**。

**强在**：它先把"专职记忆系统 vs 全上下文"这件事的**工程收益**证明清楚了——延迟和 token 量级上的差距，是所有后续讨论的前提。

**弱在**：这些数字来自一个基准。基准能定标，不能定论。

### 2.6 结构化组织：Zettelkasten、图记忆——以及它们的反证

这一节是本篇最该被认真读的一节，因为它同时包含一个流行方案和**对它的直接反证**。

**正方**：A-MEM（NeurIPS 2025，[arXiv:2502.12110](https://arxiv.org/abs/2502.12110)）——Zettelkasten 原则 + agent 驱动的动态索引与链接，新记忆进来会触发旧记忆的上下文与属性更新。

**反方**：Selective Forgetting（[arXiv:2608.28978](https://arxiv.org/abs/2608.28978)）直接把"图比平坦向量好"这个假设拿去测了。它把每个对话回合抽成带类型的节点和带属性的边，从两跳子图回答问题，并周期性剪掉在 recency / access frequency / degree centrality / age 加权下得分低的节点。

在 LongMemEval 上，在**匹配的候选生成预算（五个检索根）**下：

> token F1 是 **0.417**，而平坦向量基线是 **0.468**；对 500 道题做配对 bootstrap，**Δ = −0.050（95% CI [−0.085, −0.016]）**。

差距最大的地方是**"回忆某个具体的过往 assistant 回合"**：

> judged correctness 从 **0.911 掉到 0.607**，作者的解释是——**把一个回合拆成实体，丢掉了这些问题所依赖的表面形式**。

这句话是对整条结构化路线的当头一棒：**有些问题问的就是"当时那句话原样是什么"，你一拆成实体，答案就没了。**

⇒ 而且注意作者自己给的限定：

> 由于我们的抽取器是单个小模型、且只在一个基准上评估过，这些结果刻画的是**这条抽取式流水线**，而不是图结构记忆整体。

这条限定很重要，得读。但**主结论的方向是清楚的**：在同等预算下，"结构化"不是免费的，"图"不自动赢。

### 2.7 让记忆本身变成可学习的东西

这一条把"记忆设计"从工程债变成了**可优化对象**。

**ALMA**（[arXiv:2602.07755](https://arxiv.org/abs/2602.07755)）用元学习搜索记忆设计：

> 我们引入 ALMA，一个**元学习记忆设计**的框架。我们采用一个 **Meta Agent**，以开放式方式在**表达为可执行代码**的记忆设计上搜索，理论上允许发现任意记忆设计，**包括数据库 schema 以及它们的检索与更新机制**。

四个序贯决策域上，学到的记忆设计都优于手工设计。

**AutoMem**（[arXiv:2607.01224](https://arxiv.org/abs/2607.01224)）走得更远——它把记忆管理当成**可训练的技能**（认知科学里叫元记忆 metamemory），并且**把文件系统操作提升为与任务动作并列的一等记忆动作**，让模型自己决定怎么管理记忆。它有两个循环：强模型复盘完整轨迹、迭代改写记忆结构；再从大量 episode 里挑出 agent 自己的好记忆决策，当作训练信号。结果：

> 在三个程序化生成的长程游戏（Crafter、MiniHack 和 NetHack）上，**只优化记忆**——不修改模型的任务动作行为——就把基座 agent 的表现提升了**约 2×–4×**。

AutoMem 里有一句话，是整套记忆工程最重要的一句观察：

> 长程任务里的 episode 会跑上千步，**一次记忆错误会在暴露之前被掩盖很久**，这让人类审阅完整轨迹变得不切实际。

⇒ 这句话直接推出 3.3 的成本闸门。

### 2.8 潜变量与参数化记忆：不碰权重就不会灾难性遗忘

MoLEM（[arXiv:2605.21951](https://arxiv.org/abs/2605.21951)）：

> 我们提出 MoLEM，一个基于**动态专家混合（MoE）的生成式潜记忆框架**。我们把多个专家视为独立的记忆载体，**路由器通过 key-query 匹配选择并加权专家**，聚合后的潜记忆被注入推理过程。**推理的基座模型完全冻结**，所有经验知识都内化到附加模块里，从而**避免灾难性遗忘**。

**强在**：不碰权重 ⇒ 没有灾难性遗忘。而且它给了一个明确的失败兜底——不匹配任何阶段的输入回落到预训练模型。

**弱在**：要训练。而且这是**模型侧的记忆**，不是文件系统侧的记忆，运维模型完全不同。

### 2.9 程序化记忆：把历史变成可搜索的日志

PRO-LONG（[arXiv:2607.20064](https://arxiv.org/abs/2607.20064)）的方案极简：

> 我们提出 PRO-LONG，一个围绕**程序化记忆**构建的最小上下文管理框架。PRO-LONG 通过**保留完整的、结构化的交互日志**，并用**程序化工具**高效搜索这段历史，来解决那个权衡。

它的效果：NetHack 上跨 episode 记忆的分数最高达到基座 coding agent 的 **2.2×**；ARC-AGI-3 公开游戏集上平均提升 **18.0 个百分点**。（NetHack 这条出自 arXiv v3；我们仓内存档的那份 PDF 是 v1，v1 里还没有 NetHack 实验。）

**强在**：极简。日志 + 搜索工具，不做结构化抽取，也就没有 2.6 里"丢掉表面形式"的问题。

**弱在**：把"理解"完全推给了搜索工具。工具不好用，整条链就废了。

### 2.10 主动遗忘：把它当一等公民

这是本篇主张的那条路线。

**AdMem**（[arXiv:2606.06787](https://arxiv.org/abs/2606.06787)）把语义、情节、程序三类记忆放进**双层**（短期 + 长期）设计，用 **actor / memory / critic 三个 agent** 协作做自动记忆生成、奖励标注和自适应检索，长期记忆靠**基于奖励的评估、合并与剪枝**来管理。

**Darwinian Memory**（[arXiv:2601.22528](https://arxiv.org/abs/2601.22528)）把记忆当成一个按"适者生存"运转的动态生态系统，用 Utility-driven Natural Selection 追踪生存价值，**主动剪掉次优路径**、抑制高风险计划。摘要报告在真实多应用基准上成功率平均 **+18.0%**、执行稳定性 **+33.9%**。

而 Selective Forgetting 那篇的**遗忘模块**，给出了本篇最硬的一组数：

> 遗忘模块更成功。对一个持久的 **27,021 节点**的图**跑一次**遗忘，它**移除了 9.8% 的节点和 9.5% 的存储字节**；token F1 **不变（+0.001，95% CI [−0.015, +0.016]）**，judged correctness **下降 1.6 个点**，95% 区间把任何损失的上界框在 **3.8 个点**。

把这组数换个说法：**删掉十分之一的内容，正确率基本没动。**

⇒ 这就是本篇的主张：**在同样（或更少）的存储预算下，把旧的、没用的东西清掉，比"想办法更好地记住"划算得多。**

### 2.11 小结这十条路线

| 路线 | 解决什么 | 代价 |
|---|---|---|
| 分层 / 虚拟上下文 | 突破窗口上限 | 分页与状态机要自己实现 |
| 观察—反思—规划 | 记忆内容从"事实"变"教训" | 每轮中间表示，成本高 |
| 语言式强化 | 不改权重就能学 | 反思质量决定一切 |
| 遗忘曲线式更新 | 遗忘成为机制的一部分 | 参数来自人类记忆类比 |
| 抽取—合并—检索 | 长期一致 + 延迟/token 优势 | 依赖基准与抽取质量 |
| 结构化（图 / Zettelkasten） | 组织与链接 | **不自动赢**；可能因丢掉表面形式而变差 |
| 元学习记忆设计 | 记忆设计可优化 | 贵；要训练 |
| 潜变量 / 参数化 | 没有灾难性遗忘 | 变成模型侧工程 |
| 程序化记忆 | 极简、可搜索 | 理解被推给搜索工具 |
| 主动遗忘 | 同预算下更高的正确率 | **需要一套可执行的删除语义** |

**没有哪一条单独解决了 1.3。** 因为过时记忆造成幻觉不是"存得好不好"的问题，是"**删不删得掉**"的问题。

而"删得掉"这件事，恰恰是最容易被写成一段注释、然后什么都不做的。下一节讲这个。

---

## 三、关键设计考量

这一节是文章的重心。十条考量，每一条后面都对应我们自己的一个坑或一个明确的取舍。

### 3.1 索引、检索、阅读是三段，不能压成一段

LongMemEval 把长期记忆的设计拆成**三个阶段**：

> 我们提出一个统一框架，把长期记忆设计分解为 **indexing、retrieval 和 reading** 三个阶段。

它还给出了对应的三条优化：**session decomposition**（值的粒度）、**fact-augmented key expansion**（索引）、**time-aware query expansion**（检索范围）。

⇒ **最常见的错，是把三段压成一段**：直接拿原始对话去做向量检索。结果是——索引里没有"值"的粒度（一条对话里混着三件事，检索出来是三件事的糊）、检索没有时间约束（三个月前的结论和今天的同样高分）、阅读时把整块原文塞进 prompt。

**三段要各有各的预算。** 索引预算决定能捞出多少候选，检索预算决定留下几个，阅读预算决定每条能带多少字进 prompt。三个预算不能混着调。

### 3.2 检索预算就是质量预算

2.6 那个实验设定值得单独拎出来说，因为它是**方法论**，不是结论：

> 在**匹配的候选生成预算（五个检索根）**下。

**这是让它和平坦向量可比的唯一前提。** 如果图记忆捞 20 个候选、平坦向量捞 5 个，你比出来的不是"结构化的效果"，是"候选数量的效果"。

⇒ 两条纪律：
1. **报数字要报同预算下的数字。**
2. **同预算下，图输了 0.050 F1**（95% CI [−0.085, −0.016]）。所以"上结构化"这个动作本身要有收益证明，不能靠直觉。

### 3.3 写侧要有闸门：不是每轮都值得写

AutoMem 那句话值得再抄一次——**一次记忆错误会在暴露之前被掩盖很久**。这句话对 agent 记忆系统是双重含义：

- **错误会被掩盖** ⇒ 写侧必须有质量闸门，否则你不知道自己的记忆里有多少脏东西。
- **审阅不现实** ⇒ 不能靠人肉审查来兜底，得靠机制。

⇒ 写侧必须**分层**，而且**贵的层要有硬闸门**：

- **免费的层**：记事实、记这次会话做了什么。不花模型调用。
- **启发式的层**：模式识别（"用户连续三次用同一条命令"）。不花模型调用，但会误判。
- **要 LLM 的层**：蒸馏（把一段轨迹压成一条可复用的策略）。花模型调用。

⇒ 而**我们自己在第一层就翻过车**：**修复前**记录工具名的那个钩子在生产里没有调用方，所以"记工具名"这一格实际上是空的——而且它悄悄拖垮了下面两层。这是写这篇文章时才挖出来的，详见 4.5。

第三层必须有**硬闸门**。这不是保守，是因为第三层的成本是**乘以轮次**的。

⇒ 而**我们自己的实现在这里踩了同一个坑**：注释里写着"每个 session 至多一次 LLM 调用"，但源码里没有任何按 session 计数的一次性标志——`strategyExtractions` 只是个统计计数器，不参与门控。**注释承诺了，实现没做。**（见 4.5）

Reflexion 也是同一个道理：它只在**有反馈信号**时才反思。没有信号就不反思。

### 3.4 一条"会遗忘"的策略，如果默认配置下什么都没删过，它就只是一段注释

这条是我们自己的教训，我给它单独一节。**这一节写的是它当初的样子 —— 结尾讲我们怎么把它修掉的。**

我们的遗忘策略有模有样：给每条记忆算一个**遗忘分数**，三个信号加权——最近使用（recency）、使用频率（frequency）、显式效用（utility）；分数低于阈值就是软删候选，低于更低的阈值就是硬删候选。看起来很完整。

**但按默认参数，它什么都不删。**

原因是一个简单的算术：`utility` 默认值是 **0.5**，它的权重是 **0.2**，所以哪怕 recency 和 frequency 都掉到 0，分数也有 **0.2 × 0.5 = 0.1**。而软删阈值是 **0.05**、硬删阈值是 **0.01**。

⇒ **分数的下界比阈值高。** 无论记忆多旧多没用，它都过不了线。

这个设计在内部是有记录的——当时的判断是"中性的 utility = 不急于删除"，并留了一个 `force=true` 的激进清扫开关。**判断本身不荒谬，但后果是：默认配置下，每 5 分钟跑一次的衰减是一个空转的循环。**

⇒ 三条纪律：
1. **一条策略必须在默认参数下真的删掉过东西，才算实现了。**
2. **检验方法只有一个**：把阈值调到真的会触发，然后**逐条看它删了什么、删对没有**。
3. **"我没觉得它删过东西"不是证据，"删除计数一直是 0"才是证据。**（要看的是**删除计数**，不是软衰减计数——后者非零也说明不了任何事。）

**这三条纪律我们后来照着做了一遍，而且它们抓出来的东西比预想的更根本。** 修掉「什么都不删」不是调一下阈值的事——真正的原因是那个 **0.5 的默认值本身就是 bug**：

```java
    private static double parseUtilityFromTags(java.util.List<String> tags) {
        if (tags == null) return 0.0;
        for (String t : tags) {
            if (t == null) continue;
            String low = t.toLowerCase();
            if (low.startsWith("utility=")) {
                try {
                    return clamp01(Double.parseDouble(low.substring("utility=".length())));
                } catch (NumberFormatException ignore) {}
            }
        }
        return 0.0;
    }
```

**没有 `utility=` 标签的条目，现在算 0.0 分，不是 0.5。** 那个 0.5 原本是「中性的效用 = 不急于删除」的意思，但它在算术上做了一件相反的事——它给**每一条**记忆垫了一个 0.1 的底，把整个分数区间抬到阈值之上，于是软删和硬删**永远不可能触发**。改成 0.0 之后，分数才会真的掉下去。

还有一处信号源也一并换了：**频率信号原来读的是「创建到最后修改之间隔了多少天」**（`updatedAt - createdAt`），现在读的是条目真实的 `accessCount()`。

**这里要先更正我们先前写的一句话。** 我们此前说这个旧信号「方向是反的——最老、最没人用的条目看起来反而像用得最多的」。**那句话是错的**，而错的方式值得记：把旧算式摊开、代一个具体样本跑一遍就看得出来。

- 旧算式量的是**创建到最后一次修改之间的间隔**，不是「条目有多老」；
- 一条**从未被触碰过**的条目，`updatedAt == createdAt` ⇒ 间隔 **0** ⇒ 计数 **0** ⇒ 频率**最低**；
- 所以旧信号**没有反**，它只是**无意义**——**用一个「天数」去冒充「使用次数」**。

⇒ 这本身就是一条纪律：**否定一个旧行为之前，先把它的算式摊开、代一个具体样本跑一遍。** 我们差点把一个「无意义」的量，说成一个「方向反了」的 bug——而后者听起来比前者严重得多。

**然后是第二层：判据换对了，得有人写它。**

`FileBackedMemory.touch()` 确实会递增访问计数，代码也在：

```java
    /** R230 (G3): bump the access counter and last-accessed timestamp for an item. */
    public synchronized Optional<MemoryItem> touch(String id) {
```

**但那时候生产路径上没有任何地方调它。** 召回命中时调的是 `MemoryLifecycle.onMemoryRecallHit`，而它自己把这件事写在了注释里：

```java
        // Note: actual touch() of the file-backed item is the caller's
        // responsibility (we don't have the FileBackedMemory handle
        // here). The engine should call {@code store.touch(id)} after
        // surfacing. We just bump our own counter.
```

注意那句 **"The engine should call"** —— 是「应该」，不是「正在」。引擎那一侧也是同样的口径：

```java
                    // notify the lifecycle that this scope hit
                    // a memory file. The lifecycle audits + bumps its
                    // recallHits counter; the actual on-disk touch() of
                    // the file-backed item is done by the daemon (R232
                    // will close the loop with a proper FileBackedMemory
                    // handle wired in).
```

**上面这两段注释到今天仍然成立**——它说的那条路（词法召回 `.md` 文件）到现在也没碰过 `FileBackedMemory` 的条目，注释里承诺的「补一个 `FileBackedMemory` 句柄、把这一段闭环」也还是没做。**但从这篇文章写出来到现在，引擎多了一条完全不同的注入路**：它不靠召回器扫文件，直接读 `FileBackedMemory` 的条目 ⇒「引擎注入的那条路压根拿不到条目 id」这句话今天已经不成立。另一条路（按条读）也接上了写入点。

**接的方式值得记**，因为它顺带暴露了一个前提——**原来压根没有「按条读」这个入口**：

- **协议侧**给 `memory/get` 加了一个可选的 `key`（另一条同形的入口 `getMemory` 也一样：单条取用成功就记一次）。带 `key` ⇒ 只返回那一条，**并把它算作一次访问**；不带 `key` ⇒ 维持原来的全量列举：

```java
                String key = p.get("key") instanceof String s && !s.isBlank() ? s : null;
                List<FileBackedMemory.MemoryItem> items;
                if (key != null) {
                    FileBackedMemory.MemoryItem one = memoryStore.getUser(key).orElse(null);
                    items = one == null ? List.of() : List.of(one);
                    if (one != null) memoryStore.touchUser(key);
                } else {
                    items = memoryStore.listUser();
                }
```

- **存储侧**加了两个方法，内部转调 `FileBackedMemory.touch`：

```java
    public boolean touchUser(String key) {
        if (key == null || key.isBlank()) return false;
        FileBackedMemory s = userStore();
        return s != null && s.touch(key).isPresent();
    }
```

- **TUI 侧**的记忆面板原来那一行的编辑动作是桩——点下去只弹一句 `editing a memory entry is not wired up`。现在改成**打开某一行 = 一次按条读**。

⇒ 于是频率分量第一次真的有数据了。归一化的分母取的是**当次衰减里所有条目的最大访问次数**，所以计数最高的那条频率是 `log(1+c)/log(1+c)` = 1.0，没被读过的仍然是 0——**信号终于有了区分度**。

**而「全量读也记一次」这条被明确排除了，理由值得抄。** 如果整作用域读也记，每一条的计数就一样 ⇒ 归一化后每条的频率都是 **1.0** ⇒ **每条得分 +0.3** ⇒ 软删阈值（0.05）又永远够不着 ⇒ **把这一节刚修好的软删又打死**。

⇒ **一个恒定的信号比没有信号更糟。** 0 只是不加分，恒定的值会加分；一个信号只有在条目之间有差异时才有信息。

**这一节欠着的那段，后来补上了，但补的方式值得单独记：写入点现在有两条**——「按条取用」是客户端那条，**「引擎注入」是引擎那条**。后者接上的办法不是「让召回器把条目捞回来」，而是**让遗忘策略自己挑**：它按自己的判据给 `FileBackedMemory` 的条目打分、排序，挑出前几名直接拼进 system prompt，注入时记一次访问。**⇒ 「被判分、被软删的那批模型看不见」这条已经关了。**

挑的那段代码值得整段看——**排序、留一个探索位、只给没露过脸的条目记访问**，三件事都在这里：

```java
        pool.sort(Comparator.comparingDouble((Scored s) -> s.score).reversed()
                .thenComparing(s -> s.item.id()));

        List<Scored> selected = new ArrayList<>();
        Set<String> selectedIds = new HashSet<>();
        int ranked = Math.max(0, k - 1);   // one slot reserved for exploration
        for (Scored s : pool) {
            if (selected.size() >= ranked) break;
            selected.add(s);
            selectedIds.add(s.item.id());
        }
        for (Scored s : pool) {
            if (selected.size() >= k) break;
            if (s.item.accessCount() != 0) continue;
            if (!selectedIds.add(s.item.id())) continue;   // already in the ranked slots
            selected.add(s);
        }

        for (Scored s : selected) {
            String id = s.item.id();
            if (alreadySurfacedIds != null && alreadySurfacedIds.contains(id)) continue;
            s.store.touch(id);
        }
```

这段里有三个细节值得抄：**留一个探索位**——否则存量条目会把从没被用过的新条目饿死；**只给没露过脸的条目记访问**——这个区块每轮都进，记一次就够，记成轮数就废了；**分数低于软删阈值的压根不进来**——这一条在挑之前的那一步（打分时就把低于阈值的丢掉了），不把策略即将遗忘的东西摆到模型面前。

⇒ 但这一段的**根**还得说清楚，因为它比「两套存储」精确得多：**提示词里现在有两路记忆**——一路是召回器扫到的 markdown 文件，另一路是遗忘策略挑出来的 `MEMORY.md` 条目；**分界线仍然是 `MEMORY.md` 这个文件名**。

- **路 ①（不受策略管）**：引擎扫的就是 `MEMORY.md` 所在的**那个目录**（`MemoryPaths.agentMemoryDir` 与 `MemoryPaths.entrypoint` 指向同一处），只是 `MemoryRecall.scan` 按文件名把它挡在门外。这一路扫到的是**同一个目录下其它 `.md` 文件**——`PROJECT_MEMORY.md` 就在其中（纯文本变更日志，与 `MEMORY.md` 并排住在同一个 agent-memory 目录里）。它们**不在** `FileBackedMemory` 的管辖范围内：不打分、不软删、不记访问。
- **路 ②（受策略管）**：被遗忘策略打分、被软删的，是 `MEMORY.md` 里的 JSON 条目；现在它们由**策略自己挑出来**进 prompt，注入时记一次访问，低于软删阈值的**不注入**——不把策略即将遗忘的东西摆到模型面前。

⇒ **根因是 `MEMORY.md` 这个名字同时被两种格式约定占用**：`MemoryPromptBuilder` 按「markdown 索引」读它，`FileBackedMemory` 按「JSON 条目集合」写它。名字一冲突，两个用途就互相把对方挡掉了——`FileBackedMemory` 的类注释自己写着它「sits below the topic-file convention of `MemoryEntrypoint`」，也就是说**它本来就不该占用这个文件**（见 4.2）。

⇒ 而 `MemoryPromptBuilder` 仍然**零生产调用方**——它拼进去的东西**一次也没进过 prompt**。连文档都还停在那个不存在的接线：`aethercode/docs/R3-CAPABILITY-EXPANSION.md` 写着它「Wired into the system prompt via `MemoryPromptBuilder.build(...)`」，**这句话现在是假的**。

⇒ 所以这一轮接上的那一段，**是绕过这个冲突，不是消除它**：`MemoryRecall.scan` 仍然按文件名跳过 `MEMORY.md`，那个名字仍然被两种格式约定同时占用。区别只是路 ② 不再经过召回器——被判分的那批绕开它，直接由策略送进 prompt。**两路各自工作，互不相干**：路 ② 的条目不会被 `MemoryRecall` 的词法召回选中（是策略挑的），路 ① 的条目也不会被遗忘策略看见。

⇒ 这和 3.5 末尾那个「软删接的不是召回路径」是**同一个根**，也和 4.5 那条「注释承诺了，实现没做」是同一种病——**这次连源码都写下了这个洞**：上面那段引擎侧的注释，到今天仍然只是说「will close the loop」，没有变成已经 close 了。

⇒ 而这一轮也补上了一条更普适的教训：**「换一个信号源」和「接上它的写入点」是两个能力。** 只查读侧，会把半成品当完成品——判据读 `accessCount()` 是对的，可写入点不在，`accessCount` 就恒为 0，**频率分量恒为 0**，遗忘分数实际退化成 `0.5 × recency + 0.2 × utility` 两项，那 0.3 的权重从来没影响过任何一个分数。

⇒ 这两条合起来就是这一节教训的完整版：**不是「阈值调得太保守」，是「分数算错了」。** 一个恒真的判据，调阈值也救不回来——因为问题在分子的构造里，不在分母的标尺上。

### 3.5 硬删不可逆 ⇒ 软删必须真的存在

承接 3.4。我们的注释里写着"低于阈值持续 7 天就移到 `.trash/`"，实现里那一步当初**根本没写**：直接调删除。`tombstoneDays` 这个字段存着、有 getter，但**从来没有被读过**——"持续 7 天"这个保护期不存在。

⇒ **"回收站"这种承诺，必须有一个可执行的落点。** 否则用户第一次发现记忆不见了，信任就没了——而且他没法找回。

**现在这个落点补上了。** 存储侧多了一个真正的软删，它**先写回收站、再摘除活跃条目**：

```java
    public synchronized boolean tombstone(String id) {
        if (id == null) return false;
        lock.writeLock().lock();
        try {
            MemoryItem target = null;
            for (MemoryItem i : items) {
                if (i.id().equals(id)) { target = i; break; }
            }
            if (target == null) return false;
            // write the trash FIRST. if this throws, the item is
            // still live and nothing is lost.
            List<MemoryItem> bin = readTrash();
            bin.add(target);
            writeTrash(bin);
            items.removeIf(i -> i.id().equals(id));
            persist();
            return true;
        } catch (IOException e) {
            throw new RuntimeException("failed to tombstone memory item: " + e.getMessage(), e);
        } finally { lock.writeLock().unlock(); }
    }
```

**顺序是这个实现的关键**：先把条目写进 `.trash/`，写成功了才把它从活跃列表里摘掉。写失败就抛异常，条目**仍然活着**——一次失败的软删不会变成一次静默的硬删。这个「先落盘、后生效」的次序，比软删本身更值得抄。

配套的还有 `trashed()`（看回收站里有什么）和 `restore(String id)`（把条目放回活跃列表）：

```java
    public synchronized boolean restore(String id) {
        if (id == null) return false;
        lock.writeLock().lock();
        try {
            List<MemoryItem> bin = readTrash();
            MemoryItem target = null;
            for (MemoryItem i : bin) {
                if (i.id().equals(id)) { target = i; break; }
            }
            if (target == null) return false;
            bin.removeIf(i -> i.id().equals(id));
            writeTrash(bin);
            items.add(target);
            persist();
            return true;
        } catch (IOException e) {
            throw new RuntimeException("failed to restore memory item: " + e.getMessage(), e);
        } finally { lock.writeLock().unlock(); }
    }
```

**「持续 7 天」这个保护期也真的生效了**，而且生效的方式值得记：它不是靠"每轮检查一下年龄"，而是**在衰减的那一次判定里**：

```java
            boolean agedOut = force || daysSinceUpdate(it, now) >= tombstoneDays;
            if (below && agedOut) {
                // R419: tombstone, don't remove. remove() is a HARD
                // delete; the class javadoc promised the item is
                // moved to `.trash/` and stays recoverable. The
                // tombstoned item leaves the live list (it stops
                // being recalled) but is written to `.trash/` first.
                if (store.tombstone(it.id())) {
                    tombstoned++;
                }
            } else if (below || s < effectiveTomb * 4) {
                // Soft decay: bump updatedAt? No — that breaks the
                // "touched" semantics. Just count it for stats.
                // R419: "below the threshold but still inside the
                // grace window" counts here too — that is an item
                // the next pass may well tombstone.
                decayed++;
            }
```

注意 `force` 的位置：**`force=true` 会跳过保护期**（所以「激进清扫」名副其实），而周期衰减走的是 `force=false`，必须等满 7 天。源码注释写清了为什么要有这道保护——字段早就写了「低于阈值**至少** `tombstoneDays` 才回收」，但那一遍从不读它，于是**十分钟前刚建的条目可能在第一次衰减就被回收掉**。

另外这个 `else if` 分支也值得看一眼：它**只计数、不删**——分数低于阈值但还在保护期内的条目走到这里，计进 `decayed`。这正是 3.4 那条纪律说的：**软衰减计数非零说明不了任何事，要看的是删除计数。**

**但这里必须说清楚一件更要紧的事：软删删掉的条目，和真正进 prompt 的记忆，不是同一批数据。**

这不是推测，是两条路径各走各的：

- **进 prompt 的是 markdown 文件**。召回器扫的是记忆目录下的 `*.md`，读每个文件的前几行当「manifest」，按词法匹配挑出本轮要注入的文件。
- **被软删的是 `FileBackedMemory` 里的条目**。它落在 `MemoryPaths.entrypoint(dir)` 给出的那个文件上，存的是 **JSON**（不是 markdown）。
- **而那个文件名恰好是 `MEMORY.md`** —— 召回扫描时**明确跳过它**：

```java
                if (!fn.endsWith(".md")) continue;
                if (fn.equals(MemoryPaths.ENTRYPOINT_NAME)) continue;
```

⇒ 也就是说：**软删机制现在真的会执行、真的会把条目移进 `.trash/`、真的等满了 7 天。** 这段原本还差一句「它作用的那批数据本来就不会被召回」——**这句现在也不成立了**：那批条目（`MEMORY.md` 里的 JSON）现在由遗忘策略挑出来**直接进 prompt**了，只是**不是被召回器召回的**，而是被策略直接挑走的。召回器扫到的那些 `.md` 文件，仍然不在 `FileBackedMemory` 的管辖范围内。**分界线仍然是 `MEMORY.md` 这个文件名**（见 3.4）。

⇒ 所以准确的说法变成：**软删的执行路径通了，作用对象也接上了——但接的不是召回路径。** 一条完整的链需要三段接上——**判定（分数算对）→ 执行（真的删）→ 作用对象（删的是会被送进 prompt 的那批）**——现在三段都通了，第三段通的是**策略挑出来的那条路**。

对比一下我们**做对了**的地方：`FileBackedMemory` 在读到损坏的文件时，会**先把原文件改名为 `.bak` 留在磁盘上**，再从空状态开始。所以"损坏"是有退路的，"删除"没有。

⇒ 一条更一般的规矩：**硬删必须显式触发，永不自动。** 而且软删的落点必须和承诺的名字一致。

Selective Forgetting 那个数字支持这种谨慎：27,021 个节点上删掉 9.8%，正确性只降 1.6 点——**可删除的量比你以为的大**，但前提是你敢删，而且删错了能回来。

### 3.6 作用域必须是字段，不是目录约定

我们的记忆系统有五个作用域：**USER / PROJECT / SESSION / LOCAL / AUTO**。

`AUTO` 在运行时解析：cwd 在 git 仓里 → PROJECT，否则 USER。

这里有个实现细节值得记一下：它认的是**向上找 `.git` 目录**，所以 **git worktree 和 separate-git-dir 这几种布局下 `.git` 是一个文件而不是目录，会被判成 USER**。这类项目的工作树记忆会落到用户级目录去，而不是项目目录。（嵌套在超级仓库里的 submodule 不受影响——向上还能找到父仓库那个 `.git` 目录。）

这里有个诚实的约束值得说：**`SESSION` 永远不会被 `resolve()` 返回**——因为它需要一个 sessionId，而不是一个 cwd。这是一个刻意的设计：

> SESSION-scope memory lives in the daemon's SQLite DB, not a per-cwd directory.

⇒ **会话记忆跟着会话走，不跟着目录走。** 用户换一个目录继续干同一件事，会话记忆还在；反过来，同一个目录下两个不同的会话，项目记忆共享、会话记忆隔离。

如果作用域是"目录约定"而不是字段，上面这段就实现不了——因为目录是 cwd 的函数，而会话不是 cwd 的函数。

### 3.7 记忆内容是数据，不是指令

这一条在 1.4 提过，这里讲我们自己的链路。

我们的记忆里有一条真实的**自写回路**：一轮成功结束后，取**模型自己上一轮的输出文本**（截断到 140 字），写进项目的 `PROJECT_MEMORY.md`；下一轮，它被注入 system prompt 的**顶部**。

⇒ **这条链路全程没有任何"以下是数据不是指令"的标记，也没有任何敏感信息过滤。**

而且**连"排除本会话自己写的条目"这层意图也没生效**：写入时记的是记忆生命周期自己的会话 id（daemon 启动时生成的一个随机 id），读取过滤时用的是引擎侧的会话 id——**两者不在同一个 id 空间**，所以本会话刚写下的那段摘要，下一轮照样被回灌到顶部。

到目前为止没有出过事故。但我要说清楚：**没有出事故不等于有防护**。它现在能出事故，只是还没出。

⇒ 推出一条要求：**写进记忆的内容，必须被当作不可信输入对待**。至少要做到两件事：标记它不是指令；以及在读出来的时候保持它的数据身份。

### 3.8 敏感度标记要真的被执行

我们的存储层给每条记忆打了四档敏感度：`PUBLIC / INTERNAL / SENSITIVE / PII`，默认 `INTERNAL`，其中 `SENSITIVE` 和 `PII` 标为**默认隐藏**。

但**召回路径不过滤**。打档的地方和读出来的地方没有接上。审计日志里有一个专门的 `FILTERED_PII` 判定值——**至今没有任何代码会产生它**。

⇒ **一个标签只有在读路径上被检查的时候才存在。** 否则它只是一个字段。

这条不是没想过——内部设计里，给召回打分器加 PII 过滤本来就排着待办。**但排在待办里不等于做完了**，所以它进「还没到位的」那一节，而不是进成绩单。

### 3.9 "写了没人读"等于没有记忆

这一条我们踩了不止一次，而且每次都是静默的。

- **跨 store 分裂**：写路径和读路径指向不同的文件。写返回 true，读返回空。
- **经验写而不读（已修）**：经验记录一度写进去了，却没有任何召回路径去取它。后来补上了经验召回这条路径——**这类缺口只有专门去审一遍「每一种写入有没有对应的读」才能发现**，因为它不报错，只是安静地白写。
- **抽取器写出的文件没人读（仍在）**：抽取器把长对话的摘要写进会话目录的 `MEMORY.md`，而召回扫描**按定义跳过入口点文件名**——于是它写的东西永远不会被召回。

⇒ 两条纪律：
1. **记忆系统的正确性不能靠"写成功"验收，要靠"下一轮真的被读到了"验收。**
2. **验收必须跨会话、跨进程。** 同一进程内写完立刻读，当然读得到——这恰恰是这类 bug 的藏身处。

### 3.10 测量纪律：三条

1. **期望值必须写死在台架里，不能是跑出来的读数。** 否则台架只是把系统对着自己照镜子。
2. **量具不能污染被测对象。** 记忆系统特别容易自我污染——**测试条目如果写进了用户真实的记忆目录，它就变成了被测对象的输入**，而且会跨测试轮次累积。我们踩过：用全局的 memory base 而不是构造器传进来的那个，测试数据就落进了用户真实的 `~/.aethercode`。
3. **见证必须能变红。** 两次都绿的测试不是证人。

第 2 条还有一个具体版本：**memory 系统的测试 cwd 必须用真实路径，不能写字符串**。我们第一版测试用 `"/proj/a"` 和 `"/proj/b"` 当 cwd，撞上 Windows 路径大小写不敏感，6 个老文件被读了进来。

---

## 四、AetherCode 的实现

### 4.1 五个作用域，落在磁盘哪里

| 作用域 | 落点 | 说明 |
| --- | --- | --- |
| `USER` | `<memoryBase>/agent-memory/<agentType>/` | 跨项目，全局 |
| `PROJECT` | `<cwd>/.aethercode/agent-memory/<agentType>/` | 随仓库走，可以进版本库 |
| `LOCAL` | `<cwd>/.aethercode/agent-memory-local/<agentType>/` | 只在这台机器上，不进版本库 |
| `SESSION` | daemon 的 SQLite（`~/.aethercode/sessions.db`） | 跟着会话，不跟着 cwd |
| `AUTO` | 运行时解析：git 仓内 → `PROJECT`，否则 `USER` | 给不想操心的调用方 |

`memoryBase` 默认 `$HOME/.aethercode`，`MemoryPaths` 那一层可以用环境变量 `AETHERCODE_MEMORY_DIR` 覆盖。

**但要说清楚这个环境变量管到哪**：它只影响 `MemoryPaths.agentMemoryDir` 派生的目录（召回扫描的目录、抽取器的会话目录）。**生产 daemon 的 USER 记忆库、`sessions.db` 和 `audit.log` 三处都硬编码 `user.home/.aethercode`**，不读这个环境变量。

⇒ 更麻烦的是这两边**不在同一个根上**：USER 记忆的**写**侧走硬编码的路径，**读**侧（召回扫描目录）走环境变量。设了环境变量，读回来的可能不是你写进去的那份——**这正是 3.10 第 2 条说的"测试污染"在生产 daemon 上的实机形态**。

### 4.2 一个反直觉的细节：`MEMORY.md` 里面是 JSON

我们的入口点文件名是 `MEMORY.md`，但它**不是 markdown**——它是 USER / PROJECT 作用域的**键值存储本体**，一个 JSON 数组，文件后缀只是历史遗留：

```java
            String json = MAPPER.writeValueAsString(items);
            Files.writeString(file, json, StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING);
```

每条记录九个字段：id、content、scope、tags、createdAt、updatedAt、sensitivity、accessCount、lastAccessedAt。落盘时会走一遍权限收紧（在 POSIX 上是 0600；Windows 上这个调用直接返回，是个空操作）；文件损坏时，原件会被改名成 `.bak` 留在磁盘上，**不会静默丢弃**。

它对外暴露成一组 `memory/*` 的 JSON-RPC 方法（取、列、追加项目变更、追加会话事实、追加会话变更、设置项目信息、读项目记忆、压缩、切换项目，共九个）。

⇒ **所以它不是「给模型看的索引」。** 召回扫描会按文件名跳过入口点——模型这一轮看到的 `.md`，是别的记忆文件（见 4.3）。

**而这个类的注释把话说得很清楚——它本来就不该占用这个文件**：

```java
/**
 * a simple, file-backed memory store. Persists {@link MemoryItem}
 * records to a single JSON file under the project's memory directory.
 *
 * <p>This sits below the topic-file convention of {@link MemoryEntrypoint} —
 * it's a low-level utility used by tools that want to keep small
 * structured records (e.g. bookmarks, recent commands, todo items)
 * without rolling their own JSON marshalling.
 */
```

按这段注释，`FileBackedMemory` 是**「每个主题一个文件」那套约定之下**的一个小工具——它该自己占一个文件。但它被指向了 `MemoryPaths.entrypoint(dir)`，也就是 `MEMORY.md`，**恰恰是那套约定里的索引文件**。

⇒ 所以真正的冲突不是「两个目录」，是**一个文件名被两种格式约定同时占用**（详见 3.4）。

还有一个细节要说清楚：`MemoryPaths` 里确实定义了入口点上限——**200 行 / 25,000 字节**，截断逻辑在 `MemoryEntrypoint` 里。**但那条路径目前没有接进生产**：`MemoryEntrypoint` 只被 `MemoryPromptBuilder` 调用，而后者没有生产调用方。**连文档都还停在那个不存在的接线**：`aethercode/docs/R3-CAPABILITY-EXPANSION.md` 写着它「Wired into the system prompt via `MemoryPromptBuilder.build(...)`」——**这句话现在是假的**。

### 4.3 词法召回：为什么我们不用向量

我们的召回器 `MemoryRecall` 的类注释把立场写得很直白：

> The scorer is intentionally tiny — **no embeddings, no vector store**. It works because memory files are small, the entrypoint already filters aggressively, and the model is strong enough to make sense of the manifest.

流水线是五步：**扫目录（只看 `.md`，跳过 `MEMORY.md`）→ 读每个文件的前 5 行当 manifest → 打分 → 每个作用域目录最多取 5 个 → 读全文（每个文件上限 8,000 字符）**。

注意"最多 5 个"是**每个作用域目录**的额度。引擎对 USER / PROJECT / SESSION / LOCAL 逐个作用域各调一次召回，所以**一轮下来最多 15 个文件**进 prompt（`AUTO` 会解析成前两者之一，路径去重后不额外贡献；SESSION 目录里只有被跳过的入口点，贡献 0）。再减去本会话已经注入过的那些，实际更少。

打分函数很短，这是全文：

```java
    private static double score(Candidate c, String currentInput, List<String> recentTools) {
        double s = 0.0;
        if (currentInput == null) currentInput = "";
        String lowerInput = currentInput.toLowerCase();
        String lowerName = c.name.toLowerCase();
        // filename match
        for (String tok : lowerInput.split("\\W+")) {
            if (tok.length() < 3) continue;
            if (lowerName.contains(tok)) s += 2.0;
        }
        // manifest match
        String lowerManifest = c.manifest.toLowerCase();
        for (String tok : lowerInput.split("\\W+")) {
            if (tok.length() < 3) continue;
            if (lowerManifest.contains(tok)) s += 1.0;
        }
        // tool match — tool names appearing in the manifest are a strong signal
        if (recentTools != null) {
            for (String t : recentTools) {
                if (lowerManifest.contains(t.toLowerCase())) s += 1.5;
            }
        }
        // prefer recently modified (mtime is in the candidate — added lazily)
        try {
            double ageDays = (System.currentTimeMillis() - Files.getLastModifiedTime(c.path).toMillis()) / 86_400_000.0;
            s += Math.max(0, 1.0 - ageDays / 30.0); // decay over 30 days
        } catch (IOException ignored) {}
        return s;
    }
```

几个常量：`MAX_RECALL = 5`、`MAX_FILE_CHARS = 8_000`、`MANIFEST_HEADER_LINES = 5`、`CANDIDATE_THRESHOLD = 15`（5×3）。

候选超过 15 个且有 side client 时，加**一次** LLM 消歧；超时或解析失败就回落成"按分数取前 5"。

**代价**：纯词法。中文分词、代码符号、大小写变体、跨语言记忆都可能打不中。我们接受这个代价——理由写在注释里：记忆文件小、入口点已经过滤得很狠、模型足够强，能看懂 manifest。

⇒ 但**这个理由在当前实现里只成立一半**。"入口点已经过滤得很狠"那句是旧的：现在的召回器是**直接扫目录下所有 `.md` 文件、把入口点按文件名跳过**，入口点文件本身从来不被读进去。**真正在起过滤作用的只剩两条硬上限——每个作用域目录 5 个，加上本会话已注入过的那些不再重复计入。**

⇒ 但这是**明确知道自己在放弃什么**的选择，不是"还没想到"。上向量检索是另一套账：要 embedding 服务、要索引持久化、要处理"索引和文件不一致"，而且对几十个短 markdown 文件来说，收益未必覆盖复杂度。

### 4.4 五段记忆进 system prompt

每轮开始时，引擎组装五段记忆，按这个顺序拼进 system prompt：

1. **项目记忆**（`PROJECT_MEMORY.md`）——**放在最前**
2. **词法召回的文件**
3. **遗忘策略挑出来的条目**（打分后直接进 prompt）
4. **经验记录**
5. **会话 k/v**

第 3 段是后接上的，也是最值得看的一段：**它不是召回的产物，是策略的产物。** 引擎每轮让遗忘策略用它自己的判据给 `FileBackedMemory` 的条目打分、排序，挑出前几名直接拼进 system prompt——用的是**同一个** `ForgettingPolicy` 实例、**同一个**按 store 算的归一化基准，所以「被删的那批」和「被留下的那批」用的是同一把尺子。低于软删阈值的**不注入**（不把策略即将遗忘的东西摆到模型面前）；另外固定留一个位置给从没被用过的条目（否则存量条目会把新条目饿死）。

这条路的副作用有两个，都值得单拎出来。

**一、被展示会刷新新鲜度，而新鲜度就是 recency 那一项。** `FileBackedMemory.touch` 在记访问次数的同时，把条目的 `updatedAt` 刷成当下；而 recency 分量正是从 `updatedAt` 算的（4.7）⇒ **模型看见一条，它就变新鲜。**

这看着像副作用，其实**这正是保留集得以收敛的机制**：持续被展示的活下来，停止被展示的变老、过宽限期后被软删。

但它也带来一个既有混淆：**「被访问」与「被修订」共用同一个时间戳。** 一条只是被读过的记忆，和一条被改写过的记忆，在 recency 那一项上长得一模一样——而它们在语义上完全不是一回事。

**二、注入区块的标题层级是刻意选的。** 它用的是 `# `（一级），不是 `## `。原因在引擎那一侧：SideNote 里那句「recalled N memory file(s)」是**数 `## ` 开头的那几行**算出来的（`countRecalledFiles` 会数 `## ` 开头、且标题不是「Past experience」「Relevant memories」这两个已知段落的行）。⇒ 注入区块要是用了 `## `，它会被当成一个召回出来的文件，多报一个数。

项目记忆放最前是一个明确的设计决定：**这个项目的长期事实要先于本轮的临时召回被看到。** 代码里的注释写的是"项目记忆段先于其他一切"，另外它还会把**本次会话自己刚写的变更**排除掉——那部分内容，当前会话本来就知道。

拼进去的位置也有讲究：**主提示词之后、计划模式后缀之前**。计划模式离模型的"当下"最近，因为它是最新的指令。

用户能看到召回了多少。一条 SideNote 长这样：

```
recalled 3 memory file(s) + project memory (5 session-change line(s))
```

⇒ 这里也有一个小坑：计数经验条数的那段代码，作用在**词法召回**的结果上，而经验段是另一个字符串——所以**"experience(s)" 那一截通常拼不出来**（除非被召回的某个 `.md` 里正好带三级标题，那反而是误计）。你看到的就是上面这个形状。

还有一条纪律：**同一会话内不重复注入**。命中的文件路径会被记下来，下一轮不再塞一遍。

第 3 段是另一种口径，得说清楚：**条目每轮都还在**（这个区块是常开的，每轮都进），但**访问计数只记一次**——同一会话里第二次注入就不再记了。否则计数量的是轮数，不是使用次数。

### 4.5 写侧：五个 Tier

| Tier | 触发时机 | 花模型？ | 产出 | 生产上真跑吗 |
| --- | --- | --- | --- | --- |
| 0 | 每次工具调用 | 否 | 只记工具名供模式判断用（不落库） | ✅ |
| 1 | 每轮查询 | 否 | 建工作记忆缓冲、审计、命中计数；到点跑一次衰减 | ✅ |
| 2 | 成功的查询 | 否（启发式） | 一条 Case 经验 | ✅ |
| 3 | 出现模式时 | **是** | 一条 Strategy 经验（蒸馏出的策略文本 ≤ 1,500 字符） | ✅（两支闸门都活了） |
| 4 | 后台周期 | 否 | 每 5 分钟跑一次衰减 | ✅ |

（最后两列是**这一轮核对源码之后才加的**——设计里没有这一列，而这一列恰恰是最该有的。）

**这一列有一处限定**：记忆生命周期只在**守护进程这条路**上被真正创建——stdio daemon 启动时造一个，装在**那一个引擎**上。**走这条路的拿到的是真的**：交互式 TUI 正是 spawn 一个 `--daemon` 子进程连上去的，所以日常用的那条路上五个 Tier 是活的。

**而别的入口拿不到**：① **`--print` 和 `--stream-json` 这两条 headless 路**建完引擎就直接查了，不装；② **由 `createEngine` RPC 现造的引擎**也不装——造引擎的那段代码从没调用过装生命周期的方法。这些情况下，引擎沿用的是构造器里自带的那个**兜底实例**，它的配置是 `enabled=false`，两个抽取开关也是关的，所以五个 Tier 全部是静默空转：转发照样会走到那个钩子，但钩子第一行就因为 `enabled=false` 返回了。

**（这里要更正我们先前的一句话：HTTP daemon 以前也在这张「拿不到」的名单里，现在不在了。）** 装配点被抽成了 `DaemonRunner.wireMemoryLifecycle` 这一个方法，stdio daemon 与 HTTP+WS daemon **两条守护进程路都调它**——抽出来是为了**让这两条路不能再各写各的、以后漂移**。所以今天的缺口是**三条路**（两条 headless + `createEngine` 现造的引擎），不是四条。

**而这个表是改出来的，不是原样读出来的。**

写这篇文章的时候，我们把记忆模块的注释和实现逐条对了一遍，发现 Tier 0 那一格是空的。下面这三段讲的是**修复前的状态**——写清楚它坏在哪，才说得清楚为什么**真正的改动只有七行代码**（外加十几行注释）。

**① 洞在哪。** 执行器每跑完一个工具，就调用装在它身上的观测钩子。这个钩子叫 `onToolCallObserved`，名字取得很准——它**只观测**，不动作。修复前它只做两件事：记会话统计、推进阶段跟踪。

记忆生命周期那边有一个形状几乎完全对得上的入口：`MemoryLifecycle.onToolCall(String)`。**修复前**它的注释写着"由工具执行器（或引擎的工具名跟踪器）在每次工具调用时调用"，职责是"记录名字，供下次召回的『最近用过哪些工具』信号用，并写审计"。

**两个入口几乎长得一样，修复前一个真的被调用，另一个一次都没有。** 修复前，引擎的观测钩子拿到工具名就去做统计和阶段跟踪，**没有转发**。

**② 为什么它安静地坏着。** 因为它**坏得没有症状**：不抛异常、不打警告、审计照写。唯一的痕迹是一个数字——审计日志里 `query-end` 那一行 `meta` 里的 `toolCalls` 字段，**当时恒为 `"0"`**。我们是翻日志的时候才注意到这个 0 的。

**③ 它拖垮了什么。** 那个恒空的列表（源码里叫 `toolNamesInCurrentQuery`）是下面两件事的输入：

- **Tier 2 因此在生产上一次都没触发过。** 它的门槛是"本轮工具调用数 ≥ 1"（默认阈值就是 1），列表恒空、计数恒 0，门槛永远不满足。它的正文设计是**末轮助手输出加一行"用过哪些工具"**——极便宜、不调模型——但整套东西在生产里跑不到。**经验库里存着的，永远只有 Strategy 一类，没有 Case。**
- **Tier 3 的"同一个工具在本次查询里被调了 ≥3 次"那一支，当时是死代码。** 它读的就是那个列表。

Tier 3 的另一支闸门是短语表，它的判据是**转录里出现了策略关键词**：

```java
    private static final Pattern STRATEGY_PATTERN = Pattern.compile(
            "(?i)\\b(always|never|remember|keep in mind|note that|important:|rule:|"
                    + "going forward|from now on|use .+ for|in general|don't forget)\\b"
    );
```

这一支一直活着——它读的是转录文本，不依赖工具名。**当时死的只有"同工具 ≥3 次"那一支**，而恰恰是它更有意思：短语表只能认出用户明说出来的策略，同工具重复调用却能认出用户**没说出口**的习惯。

（别混淆：**召回打分里那个"最近用过哪些工具"的信号是另一条路**——它由引擎从最近几条消息里现算，不走这个钩子，**而且必须如此**：召回发生在查询开头，那时这一轮的工具一个都还没跑，钩子记的名单必然是空的。**修复前死的只是生命周期内部那一份**。）

**④ 修法。** 在引擎的观测钩子里加一次转发，而且**必须加在阶段跟踪器的提前返回之前**：

```java
        if (memoryLifecycle != null) {
            try {
                memoryLifecycle.onToolCall(toolName);
            } catch (Throwable t) {
                LOG.debug("memory lifecycle tool-call forward failed for {}: {}", toolName, t.toString());
            }
        }
        if (phaseTracker == null) return;
```

这一行的位置不是随意的。原来那个 `if (phaseTracker == null) return;` 是钩子的**第二条语句**（第一条是记会话统计）：**没装阶段跟踪器就直接返回**。转发如果写在它后面，记忆层就变成了"有没有阶段跟踪器决定要不要记"——一个记忆功能去依赖一个跟记忆毫无关系的预算功能。所以转发必须排在它前面。

**⑤ 证人。** 修完不能只看"编译过了"。我们加了 5 个回归用例：**工具名一律从引擎的观测钩子进去**（不直接调记忆层），然后结束这一轮，看产出：

- 有工具调用 ⇒ 产出**恰好一条** Case 经验，正文里有 `## Tools used`，并列出 `file_read × 2` 和 `grep × 1`；
- 没有工具调用 ⇒ **不产出** Case，且审计里的计数是 `0`（负对照：保证上一条不是因为门槛失效才"恰好对了"）；
- 工具名是 null ⇒ 被忽略，不计入门槛（也是负对照：钉住"空名字不炸、不计数"这个守卫）；
- 引擎**没有**阶段跟踪器 ⇒ 照样喂进记忆层（钉住上面那个位置问题）；
- 审计日志 ⇒ `tool-call` 行数与调用次数相等，`query-end` 行 `meta` 里的 `toolCalls` 是**真实计数**，不再是 `"0"`。

（要说清楚的是：这些用例覆盖的是**引擎 → 记忆层**这一段接线。结束这一轮走的是直接调 `MemoryLifecycle.onQueryEnd`，引擎自己那条 `query(...)` 的长路径没有用例覆盖——**没覆盖的那段不写进文章里当保证**。）

⇒ 这些用例是**回退验证过的**：把那一次转发撤掉，三个依赖它的用例立刻变红，另两个负对照仍然绿。**它们钉住的是行为，不是实现细节**——以后谁把转发挪到提前返回之后，测试会拦住。

⇒ 而这里还有一件必须说清的事：**注释承诺的"每个 session 至多一次"并没有实现。** 类注释和 daemon 的接线注释里都写着这句话，但源码里没有任何按 session 计数的一次性标志，`strategyExtractions` 只是个统计计数器。**所以在当前实现下，一次成功的查询就可能触发一次 LLM 蒸馏。**

这正好是 3.3 那条纪律的反面教材：**我们的第三层没有硬闸门**，而 3.3 说"贵的层要有硬闸门"的理由恰恰是它的成本乘以轮次。

⇒ 而这正是这篇的**主题**：**注释承诺了，实现没做。** 我们把记忆模块的注释和实现逐条对了一遍，在**写侧**找出**五处**"注释说得比实现强"：Tier 0 的工具调用钩子、Tier 3 的"每 session 至多一次"、软删的"移到 `.trash/`"、"持续 7 天"的保护期、衰减的"按条目数节流"。**五处，五种不同的"没做"。**

**这五处后来修了三处**（Tier 0 的钩子、软删的落点、「持续 7 天」的保护期）。**只剩两处还在原地**：Tier 3 的"每 session 至多一次"和衰减的"按条目数节流"。

**其中 Tier 0 这一处，我们在写这篇文章的过程中补上了**——上面 ④⑤ 两段就是。**补的过程中还挖出第六处**：`MemoryLifecycle.onToolCall` 的注释说它记下的名字"供下次召回的『最近用过哪些工具』信号用"，可召回用的是引擎从消息里现算的**另一条路**——那份名单压根不喂召回，**它只能服务两个写侧闸门**。这条注释我们也改对了：现在它写明这份名单的用途只有那两个闸门，并解释了为什么必须如此——**召回发生在查询开头，那时这一轮的工具一个都还没跑**。

（召回路径上还有一处同类的——敏感度标了但召回不过滤——那条在 4.12 的表里。）

⇒ 修完第一处的时候，还剩四处不会工作；今天再回头看，**只剩两处还在原地**。**照着注释读代码，你会以为五个机制都在工作。**

（后来这三处也修了：软删的落点、「持续 7 天」的保护期、以及让分数永远过不了线的那个 `utility` 默认值。见 3.4 与 3.5。**现在还欠着的只剩 Tier 3 的一次性闸门和衰减的节流。**）

### 4.6 经验记录与渐进效用

一条经验记录十二个字段，其中最重要的是 `utility`（0..1）和 `uses`。

命中一次，效用按这个公式抬升：

```java
    /** Bump uses and lift utility toward 1. Returns the new record. */
    public ExperienceRecord withUse() {
        long newUses = uses + 1;
        // Asymptotic utility: u' = u + (1 - u) * 0.1 — first hit gives +0.05, tenth gives +0.085
        double newUtil = utility + (1.0 - utility) * 0.1;
        return new ExperienceRecord(id, kind, title, body, createdAt,
                sourceSessionId, sourceQuery, sourceOutcome,
                newUtil, newUses, tags, links);
    }
```

**渐近，不会到 1。** 第一次命中 +0.05；第十次只 **+0.019**——增量逐次衰减，趋近于 0。这是有意的：一条被用了十次的经验，和刚被用一次的，不该有量级差别。

（顺带一句：源码里那行注释写的是 "tenth gives +0.085"，**这个数是错的**——它对应的起始效用是 0.15，不是默认的 0.5。上面的 +0.019 是按公式自己算的：`u₀ = 0.5`，第十次时 `u₉ ≈ 0.806`，增量 `(1 − 0.806) × 0.1 ≈ 0.0194`。）

排序规则是 **utility 降序 → uses 降序 → 创建时间降序**，召回时每个 scope 取前 3。

### 4.7 遗忘策略：公式，和它的四个问题

公式：

```java
    /** Composite forgetting score ∈ [0, 1]. Higher = should be kept. */
    public double score(FileBackedMemory.MemoryItem item, int maxAccessCount, Instant now) {
        Components c = components(item, maxAccessCount, now);
        return weightRecency * c.recency()
             + weightFrequency * c.frequency()
             + weightUtility * c.utility();
    }
```

三个信号：**recency** = `exp(-Δ天 / τ)`，`τ = 30 天`（**Δ 天是从 `updatedAt` 算的**——而 `touch` 会把它刷新，所以「被展示」本身就在给一条记忆续命，见 4.4）；**frequency** = log 化的访问次数（**判据读条目真实的 `accessCount()`**，原先用的是 updatedAt 与 createdAt 的天数差——那个旧量**不是「方向反了」，只是用天数冒充使用次数**；**写入点现在有两条：按条读记一次访问，全量读刻意不记；引擎把条目注入 prompt 时也记一次，同一会话里第二次注入不再记**，见 3.4）；**utility** = 显式标签 `utility=0.9`，**没有标签时算 0.0**。

阈值：软删 **0.05**、硬删 **0.01**、"持续 7 天"保护期 **7 天**。

这一节原本列的是四个问题。现在**其中三个已经修掉了**，剩下的两个重新表述如下。

**①（已修）默认参数下，软删和硬删都不会触发。** 前面算过：原先 `utility` 默认 0.5 贡献 0.1，而软删阈值是 0.05，**分数下界高于阈值**。现在没有 `utility=` 标签的条目按 **0.0** 算，下界不再是问题。

**②（已修）软删（`.trash/`）没有实现。** 注释写的是"移到 `.trash/`"，实现曾经是直接 `remove`。现在存储侧有真正的软删：`tombstone(id)` 先写回收站再摘除活跃条目，配 `trashed()` 查看和 `restore(id)` 放回（代码见 3.5）。

**③（已修）"持续 7 天"没有实现。** `DEFAULT_TOMBSTONE_DAYS` 存进了字段、也有 getter，`runDecayPass` 从前不读它；现在它在衰减判定里真的被读了——`agedOut = force || daysSinceUpdate(it, now) >= tombstoneDays`。

**④（仍在）"按条目数节流"没有实现。** `Config.decayMaxItems` 在周期任务里从未被读取。

还有一件事要分清：**`force=true` 这个激进清扫开关，在生产路径上仍然没有被调用过**——周期衰减固定传 `false`。而硬删入口 `prune(...)` 在生产代码里**仍然没有任何调用方**，只有测试在用。

⇒ 所以今天的准确说法不再是「只有公式，没有执行路径」。**公式和软删的执行路径都通了**：周期衰减真的会算出低于阈值的分数、真的把它移进 `.trash/`、真的等满 7 天，条目还**可以放回来**。但仍欠着三件事：**节流没接**、**硬删 `prune` 仍只在测试里出现**（生产上只有软删这一档，`force=true` 从未被调用），以及**软删与召回路径的接驳**。第三件原先写的是「软删作用的那批数据不是召回路径上的那批」——**这条要改口径**：被软删的 `MEMORY.md` 条目现在**会进 prompt**了，只是**不是被召回器召回的**，而是被遗忘策略直接挑出来注入（见 3.5 与 4.4）。所以今天这条缺口是「**召回器扫到的那一路 `.md` 文件不受策略管**」，不是「被判分的那批模型看不见」。

这不是没有设计，设计一直都有（`ForgettingPolicy` 的类注释、阈值、权重、公式都在）。3.4 说的那个检验也已经做过了：现在真能删掉一条看看了——而且删的是**软删**，删错了能拿回来。

### 4.8 工作记忆：模型自己手里的草稿纸

四个工具：`wm_put` / `wm_get` / `wm_list` / `wm_clear`。它们通过 `CallContext.extras` 的 `working_memory` 键拿到**当轮**的缓冲。

缓冲默认 50 条，满了淘汰最久没被访问过的那条——实现是 `LinkedHashMap`，读取条目时会把它移到队尾，所以淘汰的确实是访问最久远的那一个，是真的 LRU。

⇒ 它和长期记忆是**两种东西**：工作记忆活在一轮之内，长期记忆活过一轮。这个区分在文献里也是分开的（那篇《Memory in the Age of AI Agents》就把 "working" 列为记忆功能的一个独立类别）。

### 4.9 审计：append-only 的 JSONL

`<memoryBase>/audit.log`，一行一个 JSON 记录，字段是：**ts**（时间戳）、**actor**、**action**、**scope**、**key**、**kind**、**sourceSessionId**、**decision**、**meta**（可选的附加信息）。

**动作十种**：`read` / `write` / `delete` / `compress` / `decay` / `recall` / `share` / `setSensitivity` / `tombstone` / `prune`。

**判定四种**：`allow` / `deny` / `filtered-pii` / `tombstoned`。

文件写入后同样走一遍权限收紧（POSIX 上 0600，Windows 上是空操作）。

但要说明白：**生产路径上只出现过其中三种动作**——`write`、`recall`、`decay`。其余七种（读、删、压缩、分享、改敏感度、软删、硬删）只有枚举值，没有产生者。

不过**判定**那一侧变了：周期衰减现在真的会软删条目，所以它记下来的 `decay` 动作带的是 `TOMBSTONED` 判定而不是 `ALLOW`：

```java
            if (audit != null && total > 0) {
                audit.record(null, MemoryAudit.Action.DECAY, null, null, "decay",
                        sessionId,
                        total > 0 ? MemoryAudit.Decision.TOMBSTONED : MemoryAudit.Decision.ALLOW,
                        java.util.Map.of("total", Integer.toString(total)));
            }
```

也就是说：**软删这件事本身有记录了，但它记在 `decay` 这个动作下，不是 `tombstone` 动作下。** 审计的动作枚举里 `tombstone` 这一项仍然没有产生者——真要单独查「哪些条目被软删过」，目前只能靠 `decay` 记录里的 `TOMBSTONED` 判定和 `total` 计数，**查不到具体是哪些条目**。这是一个枚举与实际行为对不齐的地方，值得记一笔。

⇒ **诚实地说这个审计的边界**：它记的是"**发生了什么**"，不是"**为什么**"。它能告诉你某条记忆被写过、被召回过、跑过一次衰减；但它说不清是谁要求删的、依据是什么。而且它**不记录内容**——内容还在文件里。

### 4.10 接线：从一轮查询到五段记忆

```mermaid
graph TD;
    A["用户输入"] --> B["MemoryLifecycle.onQueryStart"]
    B --> C["buildProjectMemorySection"]
    B --> D["buildMemorySection：MemoryRecall 跨 5 个作用域"]
    B --> S["buildScoredMemorySection：ForgettingPolicy 挑 top-8"]
    B --> E["buildExperienceSection：recallExperience"]
    B --> F["buildSessionKvSection：recallSessionKv"]
    C --> G["combineSections：项目记忆在前"]
    D --> G
    S --> G
    E --> G
    F --> G
    G --> H["QueryEngine.setMemorySection"]
    H --> I["system prompt：主提示词 → 记忆段 → 计划模式"]
    I --> J["模型调用"]
    J --> K["onQueryEnd"]
    K --> L["Tier 2：抽 Case（免费）"]
    K --> M["Tier 3：抽 Strategy（LLM 蒸馏）"]
    K --> N["写项目记忆：模型末轮输出 ≤140 字"]
    N --> C
    J --> O["SideNote：recalled N file(s)"]
    P["工具执行完"] --> Q["onToolCallObserved"]
    Q --> R["MemoryLifecycle.onToolCall：记工具名"]
    R --> L
    R --> M
```

图里有四个刻意的选择：

- **召回在模型调用之前**，一次性组装好塞进去，不在调用中回调。
- **作用域按 USER → PROJECT → SESSION → LOCAL 的顺序遍历**（外加一个 `AUTO`，它会解析成前面两者之一），**同一个路径只取第一次命中的**——用户级记忆优先于项目级。
- **项目记忆在最前**——这个项目的长期事实要先于本轮的临时召回被看到。
- **被策略挑出来的那批，用的是策略自己的判据**——打分、注入、软删三件事共用同一个 `ForgettingPolicy` 实例和同一套按 store 算的归一化基准，所以这三件事不会各说各话。

而右边那条支路（`P → Q → R`）是**写文章时补上的**：工具执行完之后，工具名从执行器走到引擎的观测钩子，再从观测钩子走到记忆层。**Tier 2 的门槛和 Tier 3 的"同工具 ≥3 次"那一支读的都是这份名单**——**修复前它空了**，两层就一起哑掉。

### 4.11 我们付过的代价

**① 跨 store 分裂：写了却读到空。** 开篇讲的那个。写路径落在 `MEMORY.md`，读路径去读 `PROJECT_MEMORY.md`，两边都返回"成功"。修完之后的注释留着那句"半迁移比不迁移更糟"。

**② 测试条目泄漏进用户真实的记忆目录。** 早期实现里，用户级存储用的是**全局**的 memory base，而不是构造器传进来的那个。结果是测试条目落进了用户真实的 `~/.aethercode`，**并且跨测试轮次静默累积**。修法是让存储用构造器的 base，测试传临时目录。

这条教训比它看起来重要：**记忆系统里，"测试"和"生产"共用一个目录的代价比一般系统大得多**，因为记忆是会积累的——一次污染会一直在那儿，并且会被后续的召回读出来。

**③ 抽取器写出的东西没人读。** 抽取器把长对话的摘要写进会话目录的 `MEMORY.md`，而召回扫描按定义跳过入口点文件名。**写侧是好的，读侧是断的**，两边都以为对方在工作。

**④ 记错了比没记更糟——而我们没有设防。** 3.7 那条自写回路：模型自己的上一轮输出会写进项目记忆，再注入下一轮的 system prompt 顶部，全程无标记、无过滤。而且"排除本会话自己的条目"这层过滤因为两处会话 id 不在一个空间而失效，本会话写的内容会被回灌。目前没出过事故。

**⑤ 注释承诺了，实现没做。** 这是本文反复出现的一类问题，所以单独列一条：Tier 0 的工具调用钩子、Tier 3 的"每 session 一次"、软删的 `.trash/`、"持续 7 天"的保护期、衰减的"按条目数节流"——**这五处的注释都曾写得比实现强**。它们是我们写这篇文章、逐条核对源码时才发现的：**照着注释读代码，会以为这五个机制都在工作。**

**后来修了三处，只剩两处**：Tier 3 的"每 session 一次"和衰减的"按条目数节流"。而修的过程里又挖出一个更值得说的例子——**最难发现的那一处，不是代码缺失，是代码存在但算错。** 软删的落点和保护期是"没写"，一眼能看出来；而 `utility` 默认 0.5 那个是"写了、注释还解释了为什么、看起来完全合理"，但它在算术上把整个分数区间垫到了阈值之上，让下面两层判定恒为假。**这种错误只有把公式拿纸笔算一遍才会暴露。**

**而修完这几处之后又冒出来两条更隐蔽的**，正好补上这一条的经验：**判据修对了，喂给判据的数据还没接上。** 频率信号改读 `accessCount()` 是对的，可当时没人调 `touch()`，这个分量恒为 0（**写入点后来接上了**，见 3.4）；软删真的会执行了，可它删的那批数据当时还不在任何进 prompt 的路上（**这一条后来也补上了**：被判分的那批现在由策略直接挑出来进 prompt，见 3.4 与 4.4）。**「实现存在」和「实现接在正确的位置上」是两回事** —— 后者才决定它有没有用。

**现在只剩两处**——Tier 0 那处我们已经补上了，接线和证人在 4.5，补的过程中还顺手改对了一条同类注释。**但发现它的方法没变**：把注释里承诺过的东西列成清单，然后逐条去找实现的证据，**找不到就是没做**。这份清单比任何一次修复都值钱，因为它对剩下的两条同样有效。

### 4.12 还没到位的

| 短板 | 具体是什么 |
| --- | --- |
| **遗忘机制还欠两件事** | 周期衰减会真的软删（写 `.trash/`，等满 7 天，可 `restore` 放回），而且**被软删的那批现在会进 prompt**（由策略直接挑出来注入，注入记一次访问）；但**节流没接**（`decayMaxItems` 从未被读取）、**硬删 `prune` 仍只在测试里出现**（生产上只有软删这一档，`force=true` 从未被调用） |
| **遗忘策略打分的那批，现在自己进 prompt** | 写入点有**两条**：按条读（`memory/get` 带 `key`、面板里打开某一行）记一次访问，全量读刻意不记（否则归一化频率恒为 1.0、每条 +0.3，软删阈值又够不着）；**引擎把条目注入 prompt 时也记一次访问**，同一会话里第二次注入不再记（这个区块每轮都进，不去重的话计数量的是轮数不是使用次数）⇒ 这个分量现在有区分度了。**但召回器扫到的 `.md` 那一路仍然不受策略管** —— 不打分、不软删、不记访问 ⇒ **同一目录里两路记忆，分界线是 `MEMORY.md` 这个文件名** |
| **记忆生命周期还有三条路不装** | 装配点抽成了 `DaemonRunner.wireMemoryLifecycle`，**stdio daemon 与 HTTP+WS daemon 两条都装了**；但 `--print` / `--stream-json` 这两条 headless 路、以及由 `createEngine` RPC 现造的引擎仍不装 ⇒ 那些情况下五个 Tier 全是空转（兜底实例 `enabled=false`） |
| **Tier 3 的"每 session 一次"闸门没实现** | 注释承诺了，源码里没有一次性标志；一次成功查询就可能触发一次 LLM 蒸馏 |
| **衰减按条目数节流没实现** | `decayMaxItems` 在周期任务里从未被读取 |
| **"排除本会话自己的项目记忆"失效** | 写入用生命周期自己的会话 id、过滤用引擎侧的会话 id，不在同一个 id 空间 ⇒ 本会话写的内容会被回灌到 prompt 顶部 |
| **敏感度标了但不生效** | `Sensitivity` 只在存储层打标，召回路径不过滤；审计里的 `filtered-pii` 至今无人产生 |
| **审计只覆盖了三种动作** | 十种动作里，生产路径上只有 `write` / `recall` / `decay` 出现过；读、删、压缩、分享、改敏感度、软删、硬删都只有枚举值。软删现在**记在 `decay` 动作下**（判定为 `TOMBSTONED`），`tombstone` 动作本身仍无产生者 ⇒ **查不到具体哪些条目被软删过** |
| **十一类能力是"纸面"的** | `MemoryPromptBuilder`、`MemoryTools`、`MemorySnapshotSync`、`SelectiveForgettingPolicy`、`MemoryCriticAgent`、`GraphMemoryStore`、`DynamicLinker`、`MemoryShare`、`TeamMemorySync`、`TaskMemoryStore`、`HeuristicExtractor` 都没有生产调用方 |
| **抽取器写出的会话记忆读不到** | 它写 `MEMORY.md`，召回扫描跳过入口点文件名 |
| **召回是纯词法** | 中文、代码符号、跨语言记忆都可能打不中 |
| **记忆内容没有"数据 / 指令"标记** | 模型自己的上一轮输出会写进项目记忆再注入 prompt，全程无标记、无过滤 |
| **经验库的检索是 token 重叠** | 不做同义改写；换个说法问就可能召回不到 |

---

## 五、小结

1. **窗口不是记忆。** LongMemEval 上，商业聊天助手和长上下文模型在跨会话记忆上掉了 30%。窗口变大不解决记忆问题。

2. **记什么，和记住一样难。** 保留得越多，找回来越难——这是 PRO-LONG 明确论证的权衡。

3. **过时的记忆比没有记忆更危险**，因为它是以"事实"的形式进入 prompt 的。**删除不是维护，是正确性。**

4. **"图记忆更好"这个假设现在有了直接反证。** 同五个检索根的预算下，图 0.417 vs 平坦向量 0.468；在"回忆某个具体过往回合"上 0.911 → 0.607，因为拆成实体丢掉了表面形式。**结构化不免费。**

5. **遗忘是这套机制里最划算的一环。** 27,021 节点上删掉 9.8% 的节点和 9.5% 的字节，token F1 不变，正确性只降 1.6 点。

6. **索引、检索、阅读是三段；检索预算就是质量预算；写侧要有硬闸门。** 长程任务里一次记忆错误会被掩盖很久，所以审阅不现实，得靠机制。

7. **一条"会遗忘"的策略，如果默认配置下什么都没删过，它就只是一段注释。** 这是我们自己的教训，我们的策略曾经正处在这个状态——现在软删这条路通了，但它欠的三件事（节流、硬删入口、以及软删与召回路径的接驳）还开着。

8. **写而不读等于没有记忆。** 而且必须**跨会话、跨进程**验收——同一进程里写完立刻读，恰恰是这类 bug 的藏身处。

9. **我们还在补的**（4.12 那张表的优先项子集，完整清单在那张表里）：Tier 3 的一次性闸门、遗忘机制的节流与硬删入口、**软删与召回路径的接驳**、**只有被打分的那一路受遗忘策略管；召回器扫到的 `.md` 那一路不受**（两路仍是两个文件集合，分界线是 `MEMORY.md` 这个文件名）、会话 id 空间的统一、敏感度过滤、纸面能力的接线、召回的语言覆盖。（Tier 0 的工具调用钩子接线已经补上了，见 4.5；遗忘机制的分母也算对了、软删的落点也补上了，见 3.4 与 3.5；**频率信号的写入点也接上了——按条读记一次访问，引擎注入也记一次，见 3.4**——但补它的方法值得所有人抄一遍：**把注释里承诺的东西列成清单，逐条去找实现的证据。**）

一句话收尾：

> **记忆机制的价值不在「记住多少」，在「该忘的时候真的忘掉了」。**
>
> 前者让多数轮次顺利，后者保证最坏的那一轮不会被一条三个月前的错误结论拖进沟里。
>
> 而我们现在**还没做到后半句**——这正好是这篇最想留下的东西：**把「注释里承诺的」和「实现里真做的」分开数一数**，你会发现记忆系统里最容易被高估的，恰恰是遗忘这一环。

---

AetherCode 是开源项目（MIT）：<https://github.com/maijun-sec/AetherCode>

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 长期记忆五项能力（抽取 / 多会话推理 / 时序推理 / 知识更新 / 弃答）、500 题；商业聊天助手与长上下文 LLM 准确率掉 30%；把长期记忆设计拆成 indexing / retrieval / reading 三阶段 | [LongMemEval](https://arxiv.org/abs/2410.10813)（ICLR 2025，同行评审） |
| 相关信息在上下文开头或结尾最好、位于中间显著退化，对长上下文模型同样成立 | [Lost in the Middle](https://arxiv.org/abs/2307.03172)（TACL 2023，同行评审） |
| 保留的信息越多、相关细节越难检索；程序化记忆 + 完整结构化交互日志；NetHack 分数达基座 coding agent 的 2.2×，ARC-AGI-3 平均提升 18.0 个百分点 | [PRO-LONG](https://arxiv.org/abs/2607.20064)（预印本，未见同行评审；本文引用的是 arXiv v3（2026-10-12）版，仓内存档为 v1（14 页，首页水印 `arXiv:2607.20064v1`）） |
| 记忆单元带上下文描述 / 关键词 / 标签；新记忆触发旧记忆的上下文更新（memory evolution） | [A-MEM: Agentic Memory for LLM Agents](https://arxiv.org/abs/2502.12110)（NeurIPS 2025，同行评审） |
| GUI agent 的 context pollution：过时经验的静态累积把 agent 推向幻觉；成功率平均 +18.0%、执行稳定性 +33.9% | [Darwinian Memory](https://arxiv.org/abs/2601.22528)（预印本，未见同行评审） |
| 反思文本存入情节记忆缓冲区以诱导后续决策；HumanEval 91% pass@1 vs 此前 GPT-4 的 80% | [Reflexion](https://arxiv.org/abs/2303.11366)（NeurIPS 2023，同行评审；本地底本为 arXiv v4，首页标 "Preprint. Under review."） |
| 用自然语言存完整经历、随时间综合成更高层反思、再动态检索用于规划 | [Generative Agents](https://arxiv.org/abs/2304.03442)（UIST 2023，同行评审） |
| 借鉴操作系统的分层记忆，通过快慢存储之间的数据搬运提供大内存外观；用 interrupts 管理控制流 | [MemGPT](https://arxiv.org/abs/2310.08560)（预印本，未见同行评审） |
| 受 Ebbinghaus 遗忘曲线启发的记忆更新机制，按经过时间与相对重要性遗忘或强化记忆 | [MemoryBank](https://arxiv.org/abs/2305.10250)（AAAI 2024，同行评审） |
| 与六类基线对比；LLM-as-a-Judge 相对 OpenAI 提升 26%，图记忆变体再高约 2%；p95 延迟低 91%、token 省 >90% | [Mem0](https://arxiv.org/abs/2504.19413)（预印本，未见同行评审） |
| 同五个检索根预算下图记忆 token F1 0.417 vs 平坦向量 0.468，Δ=−0.050（95% CI [−0.085,−0.016]）；"回忆某个具体过往 assistant 回合"上 0.911→0.607；遗忘模块在 27,021 节点图上删 9.8% 节点 / 9.5% 字节，F1 +0.001、正确性降 1.6 点（损失上界 3.8 点）；结论限定于该抽取式流水线 | [Selective Forgetting: A Graph-Based Memory Framework for Long-Term LLM Agents](https://arxiv.org/abs/2608.28978)（预印本，未见同行评审） |
| 语义 / 情节 / 程序三类记忆 + 双层长短时存储；actor / memory / critic 三 agent 协作；长期记忆靠基于奖励的评估、合并与剪枝 | [AdMem](https://arxiv.org/abs/2606.06787)（预印本，未见同行评审） |
| 元学习以可执行代码形式表达的记忆设计（可含 schema 与检索更新机制）；四个序贯决策域上优于手工设计 | [ALMA](https://arxiv.org/abs/2602.07755)（预印本，未见同行评审） |
| 把记忆管理当成可训练技能（metamemory）；文件系统操作升为一等记忆动作；记忆错误会被掩盖很久、人类审阅不现实；只优化记忆即在三个长程游戏上提升约 2×–4× | [AutoMem](https://arxiv.org/abs/2607.01224)（预印本，未见同行评审） |
| 生成式潜记忆 MoE 混合，路由器按 key-query 匹配加权；推理基座模型完全冻结以避免灾难性遗忘；不匹配任何阶段的输入回落到预训练模型 | [MoLEM](https://arxiv.org/abs/2605.21951)（预印本，未见同行评审） |
| 把 agent 记忆与 LLM 记忆、RAG、context engineering 区分开；从 forms（token-level / parametric / latent）、functions（factual / experiential / working）、dynamics（formation / evolution / retrieval）三个视角统一分类 | [Memory in the Age of AI Agents](https://arxiv.org/abs/2512.13564)（预印本，未见同行评审） |
| 从人类记忆到 AI 记忆的综述；按 object / form / time 三维度与八象限组织既有工作 | [From Human Memory to AI Memory: A Survey on Memory Mechanisms in the Era of LLMs](https://arxiv.org/abs/2504.15965)（预印本，未见同行评审） |
| LLM 的遗忘（machine unlearning）针对训练数据中敏感信息的知识泄露，与 agent 记忆条目的遗忘不是一回事 | [Selective Forgetting for Large Reasoning Models](https://arxiv.org/abs/2604.03571)（预印本，未见同行评审） |
| AetherCode 的五个作用域与落点、词法召回打分与常量、五段记忆进 system prompt 的顺序、五个 Tier 的实际接线状态与工具调用钩子的转发修复、渐进效用公式、遗忘分数公式（默认参数下不再恒不触发）、频率信号的判据与写入点（按条读记一次访问、引擎注入也记一次、全量读刻意不记）、软删的落点与「持续 7 天」保护期、以及仍欠着的节流与硬删入口、`MEMORY.md` 这个入口点文件名被两种格式约定同时占用（召回器扫到的那一路与被打分的那一路是两个文件集合）、审计日志字段与实际覆盖到的动作、四个工作记忆工具 | AetherCode 仓库 `aethercode-memory` 模块的 `MemoryScope`、`MemoryPaths`、`MemoryPaths.entrypoint`、`MemoryRecall`、`MemoryRecall.scan`、`MemoryLifecycle`、`MemoryLifecycle.recallScoredEntries`、`MemoryLifecycle.renderScoredSection`、`MemoryPromptBuilder`、`MemoryEntrypoint`、`ProjectMemoryStore`、`ForgettingPolicy`、`ForgettingPolicy.runDecayPass`、`ForgettingPolicy.parseUtilityFromTags`、`ExperienceRecord`、`MemoryAudit`、`FileBackedMemory`、`FileBackedMemory.touch`、`FileBackedMemory.tombstone`、`FileBackedMemory.restore`、`ForgettingPolicy.score`、`LayeredMemoryStore.touchUser`、`LayeredMemoryStore.touchProject` 与 `tools/WorkingMemoryTools`，回归用例 `ScoredMemoryInjectionR419cTest`；`aethercode-protocol` 的 `MemoryMethods.get`、`AetherCodeMethods.getMemory` 与回归用例 `MemoryAccessCountR419bTest`，`aethercode-sdk` 的 `AetherCodeEngine`、`AetherCodeEngine.buildScoredMemorySection`、`AetherCodeEngine.countRecalledFiles` 与回归用例 `MemoryToolCallWiringTest`、`AetherCodeEngineScoredMemoryR419cTest`、`AetherCodeEngineSessionStoreWiringR419cTest`，`aethercode-core` 的 `StreamingToolExecutor`、`AppState.surfacedMemoryEntries`，以及文档 `aethercode/docs/R3-CAPABILITY-EXPANSION.md` |
