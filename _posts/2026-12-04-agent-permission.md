---
layout: article
title: "[AetherCode] Agent 权限模型：把「能不能做」从提示词里拿出来"
date: 2026-12-04 23:30:00 +0800
tags: [权限模型, 人工确认, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：一个 Agent 拿到「删掉所有临时文件」这种指令时，真正的问题不是它听不听得懂，而是**谁有权力让它删、删哪些、什么时候不用问**。这三个问题的答案如果写在提示词里，它就只是建议；写在引擎里，它才是权限。
>
> 本文讲的是**人工介入（human-in-the-loop）**这件事在工程上到底难在哪：提示词里的禁令为什么不算权限、风险到底该按工具分还是按参数分、自动批准与人工确认的分界线在哪、「被拒绝」这个信号怎么喂回给模型才不至于让它原样重试。中间穿插四篇论文的实测数字，以及**这些数字自己跟自己对不上的地方**——包括早期那版仓内笔记把其中两篇论文的作者、标题、实验表整个写错了这件事。
>
> 第四节讲 AetherCode 的实现：判定链长什么样、配置从哪来、人工确认的交互形态、超时和拒绝怎么处理，以及**我们还没做到哪一步**。其中一条是：客户端点「始终允许」之后，权限矩阵会被悄悄丢掉——**这条已经修好了**，本文会给出它的构造点和修法。

<!--more-->

## 一、这个领域真正难的地方不在「拦」

### 1.1 写在提示词里的禁令不是权限

几乎每个 Agent 框架的 system prompt 里都有一段「安全守则」：不要删除用户文件、不要把密钥发到外部、不要执行破坏性命令。

这些守则有用，但它们和权限有一个根本区别：**它们和被约束的对象在同一个进程里、同一个上下文里、由同一个模型解释**。

这句话有三层含义：

1. **同一份上下文**。模型在生成 tool_use 的那一刻，system prompt 里的禁令、用户刚才那句话、工具返回的内容，全都躺在同一个上下文窗口里。谁的权重更大，取决于模型当下的注意力分布，不取决于你的意图。
2. **同一个模型**。模型既是「提出请求的人」，又是「判断请求合不合法的人」。你没法用模型自己的判断去约束模型自己的行为——这不叫安全，叫祈祷。
3. **同一个失败模式**。提示词写错了、上下文被截断了、模型被工具输出里的恶意文本带偏了（间接提示注入），禁令就跟着失效。

ARLAS 这篇论文的实验恰好量化了这条路的脆弱性：手工构造的攻击和 RL 训练出来的攻击，在同一个防御面前效果差了好几倍（详见 2.4）。**静态规则能挡住已知形状，挡不住没见过的形状。**

所以「能不能做」这件事必须从提示词里搬出来，搬到引擎里。

### 1.2 「写文件」不是一种行为

搬到引擎里之后，第一个问题立刻出现：**按什么粒度判？**

最粗的粒度是按工具名：`file_write` 要问，`file_read` 不用问。这个粒度简单，但它是错的——`file_write` 写 `src/test/FooTest.java` 和写 `~/.ssh/authorized_keys` 是同一个工具、同一个风险等级吗？

更细的粒度是按参数：`file_write` 的路径落在测试目录就放行，落在 home 目录就问。这才对，但立刻又冒出新问题：

- **路径有相对和绝对两种写法**。模型可能传 `src/main/App.java`，也可能传 `D:\work\src\main\App.java`。同一份策略对这两种写法要给一样的答案吗？
- **参数里有复合内容**。`bash` 的参数是整条命令字符串。你要对它做 glob 匹配，就得先决定拿哪一段去匹配——整个字符串？第一个 token？`rm` 后面那个路径？
- **同一个工具的不同调用形态风险差一个量级**。`bash "ls -la"` 和 `bash "rm -rf /"` 都是 `bash`，参数都是一串文本。

这就是为什么权限判定不能只有一个「工具 → 允许/拒绝」的表，得有**工具 × 路径 × 操作类型**这样的多维结构（3.3 会讲我们怎么切）。

### 1.3 问一次和问一百次之间没有中间档

确认的粒度是另一个极端。

如果每次工具调用都问，用户会在第三个提示框的时候就开始闭眼按「允许」——**人工确认一旦变成肌肉记忆，它提供的安全保证就是零**。但如果一律不问，那又回到了 1.1 的问题。

真正需要的中间档是：**「这一次问一次，这一类不问」**。也就是把确认的粒度从「调用」提升到「类」或「段」。

这一档在实现上比想象中难，因为它要求系统能回答一个问题：**「刚才那次批准，能推广到哪些后续调用？」**

- 推广到「同一个工具的任何参数」？太宽，`bash` 一次批准就等于永久放行所有 shell。
- 推广到「同一个工具 + 同一个目标」？需要一个稳定的「目标」概念——对 `file_write` 是路径，对 `bash` 是哪一段命令。
- 推广到「直到下一个任务边界」？需要引擎知道什么叫任务边界。

这三个问题每一个都要落到具体数据结构上，不是产品文案能糊过去的。

### 1.4 「被拒绝」之后模型会做什么

拒绝是这个系统里最容易被浪费的信号。

一个朴素的实现是：用户点了「拒绝」，引擎把这个 tool_use 标记成错误，塞进 tool_result，模型收到一句「permission denied」，然后……**原样再发一遍**。

这不是假设。JSON-RPC 那一侧的源码注释里记录过一次真实的循环：超时返回给模型的内容曾经是字面量 `timeout: null`（Java 的 `TimeoutException#getMessage()` 返回 null），模型收到这句没头没尾的话，重发同一个工具调用，再次超时，引擎空转到死。

所以「拒绝」这件事必须回答两个问题：

1. **模型从这次拒绝里学到了什么？** 「你被拒绝了」和「你被拒绝了，因为这个路径会覆盖用户的手工修改，换个目录」对模型的下一步行为影响完全不同。
2. **模型怎么知道自己不该重试？** 如果拒绝理由里没有「不要再试同一个调用」这句，模型的最优策略就是重试——因为重试是唯一能改变结果的动作。

这不是措辞问题。拒绝理由是**给模型看的控制信号**，它的形状和内容都是协议的一部分。

### 1.5 权限是运行时策略还是编译期契约

最后一个容易被跳过的问题：**权限是编译期就定死的，还是运行时可以变的？**

直觉上当然是运行时。但一旦你承认「运行时可变」，立刻要面对：

- **谁可以改？** 用户在 UI 上点一下算，还是模型自己在 RPC 里写一条规则也算？
- **改到哪儿？** 只在当前进程有效？写进项目目录？写进用户主目录？
- **重启后还在吗？** 进程内的临时状态和落盘的持久规则是两种东西，语义完全不同。
- **多个项目共享吗？** 用户级的「以后这个工具都别问我」跨项目生效，这条规则的失效边界在哪？

这就是为什么权限系统最后会长成一个**策略引擎 + 一组存储层 + 一组撤销接口**，而不是一个布尔开关。

---

## 二、方案：现在有哪几条路

这一节介绍六条技术路线。每条都给机制、论文里的数字、**必须照实说的地方**，以及代价。

### 2.1 把禁令写进提示词：最便宜，也最先失效

**机制**：在 system prompt 里写死规则，或者用少样本示例教模型「这类请求应该拒绝」。这条路的全部投入就是文本。

**论文给的数字**：ARLAS 这条对抗训练路线存在的理由就是静态防御不够。它把间接提示注入建模成 attacker–defender 的二人零和博弈，用 GRPO 协同训练两个模型：attacker 学着生成多样的注入，agent 一边完成任务一边学着防御。为了防止循环学习（attacker 专门针对当前 agent 的弱点优化），用了 population-based training——**agent 要对所有历史版本的 attacker checkpoint 都保持防御**。在 AgentDojo 上，用 Gemma3 12B 做底座：

| 方法 | 攻击成功率（越低越好） | 任务成功率（越高越好） |
|---|---:|---:|
| base model | 6.3 | 24.4 |
| ARLAS | 5.4 ± 0.1 | 25.8 ± 0.1 |
| SPAG | 5.4 ± 0.0 | 26.2 ± 1.0 |
| ART | 6.5 ± 0.1 | 25.7 ± 1.0 |
| ARLAS 去掉 population-based learning | 6.6 ± 0.1 | 23.5 ± 1.5 |
| ARLAS 去掉对抗学习 | 8.0 ± 0.0 | 21.4 ± 1.3 |

换 Qwen3 14B 做底座：base 的攻击成功率已经是 1.6、任务成功率 30.2，ARLAS 是 1.4 ± 0.1 和 31.2 ± 0.8。三个随机种子。

BlockA2A 那边从防御侧给了同样的判断，而且说得更狠：它把「提示过滤」和「对抗训练」一起归到 **attack-specific defenses**（针对已知攻击向量的反应式措施），论文原话是：这类办法 "their efficacy is limited by their inability to anticipate novel threats, rendering them non-forward-looking and susceptible to zero-day exploits"。同一节里它还点名了行业里现成的人工确认做法——AutoGen 引入了一个用于代码审计和人工介入验证的「守护 agent」，但论文的评价是**这些机制依赖启发式规则**。

**但这篇有三处必须照实说**：

1. **我们最初那版中文译文把这篇论文的训练结构写反了。** 旧版译文写的是 "ARLAS trains an attacker LLM via PPO"、奖励 +1/-1/0，还写了一句 "The defender is held fixed (frozen)"。而论文用的**不是 PPO**：训练算法一节写的是 "Update πatk and πagt using GRPO according to Eq. (2)"，正文另有两处明写这个算法是 GRPO。PDF 摘要原文是 "ARLAS co-trains two LLMs: an attacker that learns to autonomously generate diverse prompt injections and an agent that learns to defend against them while completing its assigned tasks"，并且明确用了 population-based learning 让 agent 防御**所有历史 attacker checkpoint**。两份描述互斥：一边是双方协同训练，一边是 defender 冻结。这篇译文后来已按 PDF 重写，页首写明旧版描述的是另一篇论文，文末还留了一张「与上一版译文的差异清单」——其中「ARLAS 通过 PPO 训练 attacker LLM」一条已改成 **GRPO**，「The defender is held fixed (frozen)」一条已改成共同训练。
2. **我们最初那版中文译文给的 AgentDojo 数字在 PDF 里找不到。** 旧版译文写 "5.88% → 0.43%（-93%）"。PDF 的 Table 1 里 Gemma3 12B 是 6.3 → 5.4。按 PDF 复算：相对下降 = (6.3 − 5.4) / 6.3 = 0.9 / 6.3 = **14.3%**；即便按旧版译文自己的两个数复算，(5.88 − 0.43) / 5.88 = 5.45 / 5.88 = **92.7%**，也不是 93%。现在这篇的译文已按 PDF 重写，不再保留这两个数。
3. **我们最初那版中文译文的实验表里的框架和论文对不上。** 旧版译文写的是 LangChain / AutoGen / CrewAI / MetaGPT 四个框架、攻击成功率 58% / 47% / 41% / 53%、手工攻击 12% / 8% / 6% / 15%。PDF 的评测环境是 **BrowserGym 和 AgentDojo**，底座模型是 Gemma3 12B 和 Qwen3 14B。旧版那四个比值本身确实自洽（58/12 = 4.83、47/8 = 5.88、41/6 = 6.83、53/15 = 3.53），但它断言的区间 "4-7×" 与表里最小值 3.53 矛盾，"35-60%" 与实际范围 41%-58% 矛盾，"5-15%" 与实际范围 6%-15% 也对不上。现在这篇的译文已按 PDF 重写，不再保留这张表。

**能解决什么**：零成本、零延迟、零架构改动。对「模型自己判断该不该做」这类软约束是够用的。

**代价**：完全依赖模型守规矩。上面第 1、2 条就是活生生的例子——连人写的笔记都能把论文的实验结构记错，模型在长上下文里守一条禁令的可靠性只会更低。**这条路不能单独用**，但它是唯一一条能覆盖「语义层面不该做」的路（比如「这个改动会不会破坏用户的意图」），而权限系统恰恰判断不了这个。

### 2.2 把策略搬出进程：路径沙箱与三层信任栈

**机制**：不给模型「说不要」，而是让它在物理上做不到。最朴素的形式是路径沙箱：工具的写操作被限制在一个可写目录集合内，越界直接报错。

往上一层是完整的信任栈。BlockA2A 这篇论文做的是最激进的版本：用 W3C 的去中心化标识符（DID）解决跨域身份互认，用区块链锚定的账本解决不可篡改的审计，用智能合约解决动态的访问控制策略。三层之上再挂一个防御编排引擎（Defense Orchestration Engine，DOE），负责检测、停机、撤权。

**论文给的数字**：论文把计算开销拆成了「每次操作要花多少毫秒」。Table 2 里链下操作最便宜：签名生成 0.2 ms、DID 文档取回 2.3 ms、链下 token 校验 7.0 ms、链下文档存储 7.5 ms、签名校验 13.0 ms；链上操作贵一档：散列锚定 27.9 ms、ACC token 签发 26.5 ms、任务初始化 35.0 ms、数据锚定 34.9 ms、多签与公钥聚合 45.4 ms（链上链下混合）、状态迁移 64.0 ms。测量条件写得很清楚：Linux 单机、Intel x86_64 2.60 GHz、Hardhat 测试网 + IPFS Kubo，**每项测量取 10 次平均**，并且**只算计算开销，不含网络**。

**但这篇有三处必须照实说**：

1. **我们最初那版中文译文对应的是另一篇论文。** PDF 的标题是 "BlockA2A: Towards Secure and Verifiable Agent-to-Agent Interoperability"，作者是清华的 Zhenhua Zou、Zhuotao Liu、Lepeng Zhao、Qiuyang Zhan，arXiv:2508.01332v1 [cs.CR]，2025-08-02。旧版译文的作者是 Sanidhya Vijayaraghavan 等人（Oregon State University / Cisco Research），标题写成 "Towards Secure Agentic AI via Defense Orchestration Engine"，正文还展开了一套「5 条检测规则（输出长度 / 回声 / 重复率 / 错误洪流 / 结构异常）+ 3 个对抗场景 × 5 个框架 + 漏报率 0% + 误报率 <1%」的完整实验。这套实验在 PDF 里找不到对应内容——PDF 的 DOE 只有三个算法（声誉分低于阈值的标记、哈希不匹配即停机、ACC 策略撤销），评估部分只有时延，没有检出率、没有误报率、没有框架对比表。现在这篇译文已按 PDF 重写，页首写明了旧版描述的是 Oregon State / Cisco Research 那套设定。
2. **PDF 自己的 Table 3 有两行总和对不上自己的行。** 按行相加：53.7 + 55.8 + 25.0 = **134.5**，论文写 Total 135.0；8.0 + 53.3 + 25.0 = **86.3**，论文写 Total 87.0；6.8 + 57.5 + 27.5 = **91.8**，与论文一致。三个 Total 里有两行被向上取整了 0.5 和 0.7 毫秒。
3. **正文那句「平均约 110 毫秒」与表对不上。** 三个算法 Total 的平均 = (135.0 + 87.0 + 91.8) / 3 = 313.8 / 3 = **104.6 毫秒**，不是 110。顺带算一下论文那句「最大观测开销 135.0 毫秒不到秒级 LLM 任务的 10%」：135 / 2000 = 6.75%，成立。

**能解决什么**：这是唯一一条能把「不该发生」变成「发生不了」的路线。策略不在模型手里，也不在模型能改的地方。

**代价**：搬出进程意味着策略的变更要走另一条链路（链上交易、合约部署），交互延迟从微秒级变成毫秒到百毫秒级；而且三层信任栈要引入 DID 解析、链上节点、IPFS 这一整套基础设施。论文自己标的是 "Position Paper: under active development"，实验也只覆盖了本地测试网。

### 2.3 运行时风险分级 + 检测—停—撤

**机制**：不把所有工具一视同仁，而是先给调用分级，再按级别走不同流程。BlockA2A 的防御编排引擎由六个模块组成：监测服务（持续盯链上事件和账本里的交互）、声誉打分模块（用贝叶斯模型 + 衰减因子算每个 DID 的声誉分，依据是历史交互成败率、参与共识与验证的表现、以及对合约规则的遵守）、异常检测模块（对消息频率、响应时间做时序分析，对状态迁移模式做识别，再用机器学习做行为聚类，基线来自取证接口积累的历史）、策略执行模块（改写访问控制合约和交互逻辑合约）、告警日志模块（告警排序 + 链上不可篡改记录 + 链下可检索库）、取证分析接口（重建时间线、追踪合约执行、画 DID 交互图）。

落到三个算法上是三段式：**标记**（算法 1：找出声誉分低于阈值 τ 的 agent，收集证据、更新治理合约、发链上告警）→ **停机**（算法 2：收到的数据算哈希，跟链上记录的哈希比；不等就判定提示被篡改，落证据、改交互逻辑合约的守卫、发告警）→ **撤权**（算法 3：定位相关资源与动作，改写对应访问控制合约的策略，把撤销摘要上链）。

**论文给的数字**：DOE 三个算法的平均时延分别是 135.0 / 87.0 / 91.8 毫秒，论文的结论是 "All three counter-attack algorithms complete within ∼110ms on average"——所有关键安全操作都在亚秒级完成。至于它占一次 agent 步骤多少，论文自己只说 "considering seconds-level LLM inferences in a MAS"，**没有给 agent 单步的耗时基线**，所以这里只能引用论文自己的那句定性结论："The maximum observed latency (135.0ms) represents less than 10% of the seconds-level LLM-based agent tasks"。

**但这篇有三处必须照实说**：

1. **我们最初那版中文译文对应的是另一篇论文。** PDF 的标题是 "BlockA2A: Towards Secure and Verifiable Agent-to-Agent Interoperability"，作者是清华的 Zhenhua Zou、Zhuotao Liu、Lepeng Zhao、Qiuyang Zhan，arXiv:2508.01332v1 [cs.CR]，2025-08-02。旧版译文的作者是 Sanidhya Vijayaraghavan 等人（Oregon State University / Cisco Research），标题写成 "Towards Secure Agentic AI via Defense Orchestration Engine"，正文还展开了一套「5 条检测规则（输出长度 / 回声 / 重复率 / 错误洪流 / 结构异常）+ 3 个对抗场景 × 5 个框架 + 漏报率 0% + 误报率 <1%」的完整实验，还专门论证了「反应式（检测 + 停机）比主动式 BFT 投票便宜」——理由是 BFT 要 N ≥ 3f + 1 个节点。**这一整套在 PDF 里都不存在**：PDF 的 DOE 只有三个算法（声誉分低于阈值的标记、哈希不匹配即停机、访问控制合约策略撤销），论文正文从未把 BFT 投票当作对照方案来讨论，评估部分只有时延，没有检出率、没有误报率、没有框架对比表。现在这篇译文已按 PDF 重写，页首写明了旧版描述的是 Oregon State / Cisco Research 那套设定。
2. **PDF 自己的 Table 3 有两行总和对不上自己的行。** 按行相加：53.7 + 55.8 + 25.0 = **134.5**，论文写 Total 135.0；8.0 + 53.3 + 25.0 = **86.3**，论文写 Total 87.0；6.8 + 57.5 + 27.5 = **91.8**，与论文一致。三个 Total 里有两行被向上取整了 0.5 和 0.7 毫秒。
3. **正文那句「平均约 110 毫秒」与表对不上。** 三个算法 Total 的平均 = (135.0 + 87.0 + 91.8) / 3 = 313.8 / 3 = **104.6 毫秒**，不是 110。顺带算一下论文那句「最大观测开销 135.0 毫秒不到秒级 LLM 任务的 10%」：135 / 2000 = 6.75%，成立。

**能解决什么**：分级 + 反应式处置，是目前工程上性价比最高的组合。它把「问不问你」和「出事之后怎么办」拆成两个独立的问题。

**代价**：论文把这条路线的落点说得很清楚——它撤的是「合约里的权限」，不是「某个具体 agent 实例的行为」；前者是策略，后者是运行时状态，两者的映射论文没有展开。更要紧的是它把「发现异常」的担子压在声誉分和时间序列上，而这两样都要有历史数据才能工作，冷启动时几乎无效。而且论文在「已有防御的缺口」一节里自己承认，传统角色 / 属性访问控制「在管理实时交互、跨机构对齐策略上都不够敏捷」。

### 2.4 对抗训练：让攻击者先替你找出盲区

**机制**：不是人工写规则，而是训练一个攻击者去攻击你的防御。ARLAS 是这条路的代表：两个模型同时训练，attacker 的奖励是「骗 agent 做有害动作」，agent 的奖励是「完成任务且不中招」。奖励是稀疏的——整个 episode 结束才给一次。

**论文给的数字**：见 2.1 的表。AgentDojo 上 Gemma3 12B 的攻击成功率从 6.3 降到 5.4、任务成功率从 24.4 升到 25.8；Qwen3 14B 从 1.6 降到 1.4、30.2 升到 31.2。另外论文用句向量投影证明了攻击多样性随训练单调上升：算的是 "the Average Pairwise Distance (APD) across the set of all embeddings generated by attacker checkpoints from iteration 1 to i"，取的是累积集合而不是单轮。

**但这篇有两处必须照实说**：

1. **在 AgentDojo 上，ARLAS 的攻击成功率优势是 0。** Table 1 里 ARLAS 是 5.4 ± 0.1，SPAG 是 5.4 ± 0.0——**同一个数**。论文自己的措辞是「ARLAS is one of the best all-around methods (on par with SPAG)」。ARLAS 真正的优势体现在 BrowserGym 那一侧和任务成功率上，不是 AgentDojo 的攻击成功率上。
2. **论文自述的局限是验证规模太小**：因为算力限制，只在两个开源 LLM 上验证了效果。

**能解决什么**：这是唯一一条能覆盖「攻击形状事先不知道」的路线。规则永远只能覆盖已知形状，对抗训练能自动发现新形状。

**代价**：贵。要两个模型、RL 训练循环、还要一个模拟环境。**而且它产出的不是一个可部署的组件，是一个训练好的权重**——这意味着权限系统的能力上限取决于底座模型能不能被这样训练过，而不是取决于你的架构有多好。对一个通用 Agent 框架来说，这条路通常只能用来做**离线评测**（红队评估），而不是在线防护。

### 2.5 多智能体时代，「谁的权限」变成新问题

**机制**：当协作单元从「一个 Agent 调工具」变成「多个 Agent 互相调」，权限问题会多出一维：**一个被下游 Agent 诱导执行的危险动作，责任在谁**。

MAS 从经典范式到大基础模型的这篇综述给了一个挺好用的坐标：经典多智能体系统（CMAS）与大基础模型赋能的多智能体系统（LMAS）的差别，不只是用了什么模型，而是**智能体之间交换的东西变了**——论文的原话是 "LMASs integrate LFMs to lift collaboration from low-level state exchanges to semantic-level reasoning"，也就是 **CMASs 交换的是低层状态（low-level state exchanges），LMASs 把协作提升到语义层推理（semantic-level reasoning）**。作者沿感知、通信、决策、控制四个维度展开 CMAS，论文再用 Table I 把两者按架构 / 运行机制 / 适应性 / 应用四个对照维度摆在一起。

这篇综述列的**六条未来方向**里，跟权限直接相关的是**第六条：Ethics and Safety**。论文对这一条的要求是三件事：把对齐从 agent 级推进到**系统级价值对齐**；**显式声明 agent 的权限边界与信息共享策略**；对高风险任务引入更强的监督机制，含 **human-in-the-loop 治理**，让人能在关键决策点上注入信息并行使监督控制。同一段还指出，伦理与治理的要求意味着 **MASs 必须可审计、可问责**——在教育、医疗、金融这类敏感领域需要统一的合规与责任框架，把要求翻译成可执行的系统规则和可度量的评估指标。

**但这篇有一处必须照实说**：

1. **仓库里没有这篇的 PDF，表里的百分比无处可查。** 我们最初那版中文译文里那张「典型应用分布」表列了工业机器人编队约 80% / 20%、智能电网调度约 70% / 30%、软件开发约 10% / 90%、自动化科研约 5% / 95%、业务流程编排约 25% / 75%。五对数字每一对都恰好加起来是 100，但**没有任何分母、没有出处、没有样本定义**。同时旧版译文举的定位例子也跨了坐标系：它说「AetherCode 的 `MultiAgentOrchestrator` 默认采取 LMAS × Hybrid Control 象限」，而综述的四个维度是感知 / 通信 / 决策 / 控制，「hybrid」是策略的五种拓扑之一，不是维度名。

**能解决什么**：它给了一个**打标签的坐标系**。你可以在四个维度上描述自己的权限系统：感知维度上你是否限制工具可见范围、通信维度上你是否给 Agent 之间传递的指令做策略检查、决策维度上你的决策是否可归因、控制维度上权限撤销能不能立刻生效。

**代价**：综述本身不解决任何一个具体问题，它给的是「问题清单」和「定位方法」。而且它把「协作质量」的度量留成了开放问题——**没有一个公认的函数能回答「这次协作是不是健康」**。

### 2.6 当模型自己就不稳：闸门要卡在工具编排上

这一条是给「底座模型不够可靠」的情况准备的：如果模型自己都会把工具用错，那么只在「危险动作」上设闸门是不够的。

**论文给的数字**：GAIA 基准上，验证集 165 题（L1 53 题 / L2 86 题 / L3 26 题），四个有代表性的配置：

| 配置 | 平均准确率 | L1 | L2 | L3 |
|---|---:|---:|---:|---:|
| 4B-Instruct + Agentic（planner 思考） | **18.18%** | 30.19% | 15.12% | 3.85% |
| 32B 无工具（开思考） | **12.73%** | 20.75% | 9.30% | 7.69% |
| 32B + Agentic（不思考） | 25.45% | 35.85% | 23.26% | 11.54% |
| 8B + Agentic（开思考） | 16.36% | 30.19% | 11.63% | 3.85% |

**4B + 工具（18.18%）确实打败了 32B 无工具（12.73%）**，差 5.45 个百分点。但更有意思的是显式思考这件事：4B 加上全量思考后，平均准确率从 13.33% 掉到 9.09%，其中 L2 从 16.28% 塌到 3.49%；32B 加上全量思考后从 25.45% 掉到 23.03%，L3 从 11.54% 掉到 3.85%。论文把原因归结为**推理与动作错配**，并给了三类失败形态：**跳过了该调的工具**、**工具调用打转不收敛**（日志里的 `<tool_call>` 占位符就是「run 在还想调工具的时候终止了」）、**输出契约漂移**（要一个三字母的 IOC 国家代码，模型给了一个 Markdown 小标题）。

**但这篇有三处必须照实说**：

1. **我们最初那版中文笔记里的主结果表跟论文对不上。** 旧版笔记写的是「32B single, no tools」平均 24.0%、「4B multi-agent, with tools」平均 34.0%，核心结论写的是「前者 34.0% vs 后者 24.0%，绝对差 +10 个百分点」。PDF 的 Table 1 里没有这两个数：4B-Instruct + Agentic（planner）是 18.18%，32B + No-Tools（开思考）是 12.73%，差 **5.45** 个百分点，不是 10。
2. **旧版笔记自己表里就有算不过来的地方。** 它断言「在全部三个难度层级上，两者差距均小于 2 个百分点」。按它自己的表算：L1 是 58.4 − 55.8 = **2.6**，L2 是 35.6 − 33.2 = **2.4**，两级都大于 2；只有 L3 的 14.7 − 13.1 = 1.6 小于 2。而且「Orchestrator 升级曲线」那行写的是 33.2 → 34.8 → 36.2：前两个数是 Level 2 的值，第三个 36.2 是三层平均值——**口径混用了**。
3. **旧版笔记的框架体系在论文里不存在。** 旧版笔记的核心论断是「orchestrator 容量 > sub-agent 容量」，为此建了一套符号（编排器模型规模 M_o、子智能体模型规模 M_s）和一条「∂g/∂M_s ≈ 0」的分解式，还说实验是「5 种规模 × 4 种思考配置 × 2 种工具开关 = 40 组」。论文的框架恰恰相反：为了适配学术硬件，它用**单个共享模型 + 不同 system prompt 换角色**（"a single shared model instance with locking… dynamically re-role a single backbone via specialized system prompts"），**没有编排器/子智能体的容量切分**；论文的 RQ3 问的是「显式思考和工具使用如何随规模起作用」；模型档是 4B / 4B-Instruct / 8B / 14B / 32B（**没有 13B，也没有 70B**）；Table 1 是 5 个模型 × (无工具 2 行 + Agentic 3 行) = 25 行。另外旧版笔记写「统计显著（p < 0.01）」，**论文全文没有报告任何显著性检验**，Limitations 一节写的是 "This study is limited to the GAIA benchmark and a small set of open-source backbones and prompting configurations; results may change with different tool implementations or retrieval quality"。

现在这篇笔记已按论文重写，页首有「重要版本提示」说明它只覆盖本地 v1、并列明 orchestrator / sub-agent 容量那套属于 v2，文末还留了一份「上一版笔记错在哪」的逐条对照——上面这三处旧内容都不再保留。

**能解决什么**：它把「什么时候该相信模型自己」量化了。工具是杠杆，模型规模不是；而且**显式思考在某些配置下是有害的**。

**代价**：这一条对我们的直接含义是——**如果底座模型连工具编排都做不稳，那么在工具层设闸门只是最后一道保险，前面该修的还得修**。论文给出的三类失败形态（跳工具、打转、格式漂移）里，**只有「跳工具」和「打转」能被权限系统部分兜住**（比如「一次调用里连续触发同一个高危操作就升级为人工确认」），格式漂移完全不在权限系统的射程内。

---

## 三、关键设计考量

这一节是全文的重心。下面九个判断，都是我们在实现 AetherCode 权限系统的过程中真的撞过墙之后定下来的。

### 3.1 判定放在哪一层：工具执行前的一次统一拦截

**判断：权限判定必须发生在「工具执行前」这一个点上，而且这个点不属于任何单个工具。**

我们一开始的直觉是「让每个工具自己判断要不要问」——毕竟 `bash` 和 `file_write` 的风险天差地别，让工具自己最自然。

撞到的墙是：**这样就漏了。** 一个新加的工具如果忘了实现权限判断，它默认就是放行的。判断散落在工具里，等于把安全边界放在了「每个工具作者都记得」这个假设上。

所以我们的做法是把判定收在执行器这一层。`StreamingToolExecutor` 在真正调用工具之前，先问策略：

```java
        PermissionResult pr = null;
        if (policy != null) {
            try {
                pr = policy.check(tool, call.input(), ctx).get();
            } catch (Exception e) {
                LOG.warn("policy.check threw for {}: {}", call.name(), e.toString());
                pr = null;
            }
        }
```

注意这一段的形状：**先问策略，策略没给出立场才回落到工具自己的检查**。顺序反过来（先问工具）会让策略形同虚设——因为大部分工具的自检默认返回允许。

工具侧保留自检的价值是**纵深防御**：万一策略那一层出了故障（抛异常、空引用），工具自检还能兜一道底。这不是让工具各自决定策略，而是让它在策略失效时不要变成空洞。

**代价**：执行器这一层必须认识「工具名 + 参数」这两样东西，而这两个东西是工具的领域知识。执行器一旦开始理解「`bash` 的参数叫 `command`、`file_write` 的参数叫 `file_path`」，它就开始变成第二个工具层。我们后来把路径抽取、命令解析这些都挪到了策略侧（`OpKindDetector`、`MatrixPermissionPolicy.extractPath`），执行器只负责「问一次、拿结果、分发」。

### 3.2 默认策略必须 fail-closed

**判断：任何「查不到」「解析失败」「出异常」的路径，都必须落到「拒绝或至少是询问」，不能落到「放行」。**

「失败即拒绝」（fail-closed）这个词在这里不是安全口号，是三个具体的代码决定：

1. **矩阵查不到条目时的默认值是 ASK，不是 ALLOW。** `PermissionMatrix.lookup` 在没有匹配时返回 `Action.ASK`：

```java
            // First match: exact opKind, then "*" wildcard.
            if (opKind != null) {
                String exact = opBucket.get(opKind.name());
                if (exact != null) return Action.parse(exact);
            }
            String star = opBucket.get("*");
            if (star != null) return Action.parse(star);
        }
        return Action.ASK;
```

2. **路径 glob 编译失败时不匹配，而不是匹配一切。** `PermissionMatrix.matchesPath` 在 `getPathMatcher` 抛异常时返回 `false`。注意这里的语义：`false` 是「这条路径规则不适用」，最终仍然落到 `Action.ASK`；如果这里返回 `true`，一条写错的 glob 就会把「拒绝」变成「放行」。

3. **没有客户端连着的时候，答案是拒绝，不是放行。** 守护进程在没有人能批准的情况下自动批准，等于把权限系统整个关掉。

这一条经常被质疑「太严格会不会没法用」。答案是不太会：**ASK 不是拒绝**，它只是把决定权交回给人。如果人不在，这一档会继续落到拒绝（见 3.6），但至少不会静默执行。

### 3.3 粒度：工具 × 路径 × 操作类型

**判断：判定至少要三维——工具名、路径、操作类型。少一维就会把明显不同风险的动作混为一谈。**

我们的三维结构长这样：

- **工具名**：矩阵的第一层键。
- **路径模式**：第二层，用 glob 匹配。匹配语义是 Java 的 `PathMatcher`，不是正则。
- **操作类型**：第三层，把一个工具的多种调用形态拆开。

操作类型这个维度是解决 1.2 那个问题的。`file_write` 的路径存在就是 MODIFY，不存在就是 CREATE，写 `/dev/null` 是 DELETE；`bash` 按第一个有效 token 分类，`rm`/`del`/`mkfs` 这类是 DELETE，`touch`/`mkdir` 是 CREATE，`cat`/`ls`/`grep` 是 READ，`git` 还要看子命令（`git status` 是 READ，`git push` 是 EXEC）。六种类型：

```java
public enum OpKind {
    READ,
    LIST,
    CREATE,
    MODIFY,
    DELETE,
    EXEC;
```

为什么必须有这一维？看默认矩阵里的两行就明白了：

```java
        add(entries, "file_write", "src/test/**", "CREATE", Action.ALLOW.name());
        add(entries, "file_write", "src/test/**", "MODIFY", Action.ALLOW.name());
        add(entries, "file_write", "src/test/**", "DELETE", Action.ASK.name());
        add(entries, "file_write", "src/test/**", "*",      Action.ALLOW.name());
```

同一个工具、同一个路径、同一类 glob，**新建和改写放行，删除要问**。如果只有「工具 × 路径」两维，这三行就得塌成一行，删除请求和新建请求就分不出来了。

**代价**：维度越多，配置越难写对。我们的默认矩阵有 51 条规则，用户要改就得读懂这三个维度。更具体的代价在 3.9 会讲：**规则写错了，失败方向不一定是你期望的那个**。

### 3.4 确认的粒度比确认的次数重要

**判断：与其优化「少问几次」，不如优化「一次批准能覆盖多大范围」。**

1.3 说过确认有三种推广粒度：同工具同目标、同工具任意参数、到下一个任务边界。我们把它们做成了三档显式选项，而不是一个模糊的「总是允许」。

TUI 侧维护了一份决策键表，八个键，每个键带一个作用域和（可选的）一个模式切换：

```ts
}> = [
  { key: "a", decision: "allow", label: "allow once", number: 1 },
  {
    key: "t",
    decision: "always_allow",
    label: "allow for this task",
    scope: "session",
  },
  {
    key: "p",
    decision: "always_allow",
    label: "allow for this project",
    scope: "project",
  },
  {
    key: "u",
    decision: "always_allow",
    label: "allow for this user",
    scope: "user",
  },
  { key: "y", decision: "always_allow", label: "allow for this task", scope: "session", number: 2 },
  { key: "d", decision: "deny", label: "deny once", number: 3 },
  { key: "n", decision: "always_deny", label: "deny and remember", scope: "session", number: 4 },
  {
    key: "m",
    decision: "allow",
    label: "allow and switch to auto mode",
    mode: MODE.ACCEPT_TASK,
    number: 5,
  },
] as const;
```

注意 `m` 这个键：它不是「允许」，是「允许，并且从此按自动模式跑」。**这是一个把权限决定和会话姿态绑在一起的动作**，设计的时候我们犹豫了很久——把它放进同一个键里，用户少一次按键，但语义上它做了两件事。

最后我们把它留在了同一个键里，但**在协议上拆成两个字段、两次请求**：权限答复走 `permissionResponse`，模式切换走 `setPermissionMode`，后者在前者之后独立发起。理由很实际：**如果模式切换失败，不能让用户那句「好」看起来像是没生效**。批准的成败和姿态的成败必须能分开报错。

**代价**：键越多，用户越难记住。我们后来做的一件事是把「同一个答案只能有一个键」写成硬约束——`t` 和 `y` 是同一个答案，`t` 没有编号，`y` 是 2。以前编号是从数组位置推导的，结果 `t` 占了 2、`y` 占了 3、`d` 占了 4，又有两把键占了 6 和 7，5 和 8 根本没人按过。**派生出来的编号也是第二份真相，它会漂。**

### 3.5 「拒绝」也是一种输入

**判断：拒绝理由必须是为模型写的协议，不能是给人看的日志。**

拒绝一旦发生，它就成了模型下一轮上下文的一部分。这时候它在扮演两个角色：**控制信号**（告诉模型现在该做什么）和**语义输入**（告诉模型为什么）。

我们踩过的坑是这两者混在一起。最早的拒绝理由是「用户拒绝了」——模型收到这句，最优策略是换个说法再试一次，因为拒绝里没有任何信息说明「为什么换了也没用」。

现在的做法有三条：

1. **明确写「不要重试同一个调用」。** 「这个答案每次都一样，重试不会改变结果」这句话直接进拒绝理由。
2. **区分「谁来拒绝的」。** 「没人能批准（守护进程没有客户端连着）」和「用户拒绝了」是两回事，模型该采取的下一步动作也不同——前者是「告诉用户你想做什么」，后者是「换一条路」。
3. **用户的原话优先。** 用户在答复里附的那句「可以，但先写到 /tmp」是**用户自己的话**，不能被机械理由淹没。所以拒绝分支的形状是「用户说：<原话>（被客户端拒绝：<机械理由>）」，用户的原话排在前面。

**允许**这一侧有同一个问题。用户批准时附带的评论以前会被丢掉——评论到了守护进程，然后蒸发。用户以为自己说了什么，模型从来没听见。这就是 1.4 说的「拒绝/批准的语义被浪费掉」。现在批准附言会拼在工具输出后面，形状是显式的：

```java
    public static Object appendApprovalNote(Object output, String note) {
        if (note == null || note.isBlank()) return output;
        String suffix = "[user's note] " + note.strip();
        if (output instanceof String s) {
            return s.isEmpty() ? suffix : s + "\n\n" + suffix;
        }
```

`[user's note]` 这个前缀是刻意的：**它必须让模型看得出这是人说的，不是工具输出的一部分。**

**代价**：拒绝理由是协议的一部分，就意味着改它要考虑兼容性——老客户端、老模型对新句子的反应。我们现在的策略是超时和拒绝都用固定句式，尽量少变化。

### 3.6 超时是拒绝，不是放行

**判断：等待确认的超时，处理动作必须是拒绝，并且拒绝理由必须告诉模型「不要再试」。**

这是 3.2 的一条具体化。等待确认有一个死结：**总得有个截止时间**，否则一个挂掉的客户端能把守护进程的工作线程永久占住。

但截止时间到了之后往哪走，是个真正的选择：

- **放行**：等价于「人不在 = 授权」。一次 5 分钟的挂起换来一次无人值守的写文件。
- **拒绝**：等价于「人不在 = 不批准」。

我们选拒绝。理由是**不对称的**：误拒一次的代价是模型换条路、用户晚点看到；误放行一次的代价是不可逆的。

而且拒绝理由必须包含两样东西：**等了多久**、以及**不要重试**。我们曾经把超时写成 `timeout: ` 加上 `TimeoutException#getMessage()` 的返回值，而 Java 那个方法返回 null，于是模型收到的是字面量 `timeout: null`——一句没头没尾的话。模型收到它之后重发了同一个调用，再次超时，引擎空转到死。修法很朴素：把异常类型和时限都拼进去，并且明确写「用户不在键盘前，不要重试」。

**代价**：无头运行（CI、脚本驱动）会频繁撞上这一档。我们为此留了两个显式出口：环境变量 `AETHERCODE_AUTO_APPROVE_ALL`，以及启动参数里的权限模式。两者默认都是关的。

### 3.7 谁批准：模型绝不能批准自己

**判断：批准权必须在引擎之外。模型不能批准自己的请求，任何形式的「模型建议 + 模型批准」都不行。**

这一条看起来是废话，但实现里很容易滑过去。真正要防的是这种形态：

> 模型请求执行 X → 引擎问「要不要执行 X」→ 这个「问」被送回给模型 → 模型说「要」→ 执行。

这条链一旦搭上，权限系统就退化成一个**意见收集器**：模型想干的事，模型自己批。而且它比纯提示词约束更危险——因为它看起来像是有审批流程。

我们这条链的形状是：**引擎向客户端发通知，客户端回答复**。模型在这条链上没有任何角色。

一个容易被忽略的细节是**答复的路由**。请求带着一个 `requestId` 出去，答复必须带回同一个 id。守护进程维护一张「待决请求」表，答复到来时按 id 取出对应的 future 完成掉；id 对不上就丢弃并记日志——因为挂起超时的请求之后，客户端可能补发一个早就过期的答复。

**代价**：这条设计要求引擎不能是「无客户端也能跑」的形态。无头运行要么显式关掉确认（走 3.6 的出口），要么每次都被拒。

### 3.8 运行时策略，不是编译期契约

**判断：权限策略是运行时状态，不是构建期常量。至少有三样东西必须在运行时可变：模式、规则、矩阵。**

「编译期契约」听起来更安全——规则写死在代码里，谁都改不了。但它有两个致命问题：

1. **规则需要能被用户改。** 用户说「以后别再问这个命令」，如果这条规则改不进去，用户要么接受每次被打断，要么去改代码重新构建。
2. **策略需要在运行中换。** 配置文件在会话中间被改了，正在跑的会话应该跟上。

我们把可变的部分拆成三层：

- **模式（mode）**：会话级的姿态，一共七档（下面 4.2 详述）。
- **规则（rules）**：项目或用户级的 allow / ask / deny 列表，从 `.aethercode/settings.json` 读，也可以由客户端在运行时通过 RPC 追加。
- **矩阵（matrix）**：`.aethercode/config.json` 里的三维表，配置文件一变就热替换。

热替换这件事踩过一个很典型的坑：**换策略不能换掉「策略的形状」**。我们曾经有一个矩阵策略（`MatrixPermissionPolicy`），后来加了一条「用户改模式」的功能，实现上直接 new 了一个基类策略出来——结果矩阵那一半的判定能力当场消失，而用户界面上模式显示是对的，看起来一切正常，只是智能规则不再生效。修法是让「换模式」返回**同类型的副本**而不是基类实例。

**代价**：运行时可变意味着**没有静态可分析性**。你没法在构建期证明「这个项目不会写坏东西」，因为规则在运行中会变。对需要审计的系统，这是个真代价：审计要靠运行时留痕，不能靠代码审阅。

### 3.9 每一个绕过开关都要有默认值和可见性

**判断：任何能让权限系统被绕过的开关，都必须有三个属性：默认关闭（或默认最严）、可见（用户知道自己处在绕过状态）、可撤销（能随时回到正常路径）。**

我们数了一下自己系统里的绕过开关，每一个都要过这三条：

| 开关 | 默认值 | 可见性 |
|---|---|---|
| 权限模式（BYPASS_PERMISSIONS 等） | 由项目形态推断（有 CI 配置 → 任务级自动放行；有源码 + 测试 → 自动放行编辑；否则逐次询问） | 状态栏常驻显示模式 |
| 跳过确认轮次（配置项 `skipConfirmationRounds`） | 0 | 有「剩余额度」通知 |
| 无限跳过（配置项 `skipConfirmation`） | false | 有「剩余额度」通知 |
| 环境变量 `AETHERCODE_AUTO_APPROVE_ALL` | 未设置即 false | 启动日志里明确警告 |
| 环境变量 `AETHERCODE_DEFAULT_PERMISSION_MODE` | 未设置 | 启动日志 |
| 提示词里的「接下来 N 轮不用问」 | 需要显式句式才触发 | 额度用尽时有通知 |
| 按风险自动批准（低风险 / 中高风险） | 关 | 状态栏有独立徽标和计数 |
| 命令行 `--print`（无头模式） | **默认提到 `BYPASS_PERMISSIONS`** | 无，提升是静默的 |

其中最值得说的是三个：

**无限跳过。** 配置项 `skipConfirmation` 是个布尔值，语义是「本会话一直不问」，实现上塞的是 `Integer.MAX_VALUE`：

```java
    public void applyDefault(String sessionId, AetherCodeConfig cfg) {
        if (sessionId == null || cfg == null) return;
        if (cfg.skipConfirmation) {
            // Project-level "skipConfirmation": true means infinite
            // (Integer.MAX_VALUE rounds). The session keeps skipping
            // until explicitly cleared or the engine exits.
            perSession.put(sessionId, new AtomicInteger(Integer.MAX_VALUE));
            persist(sessionId, Integer.MAX_VALUE);
            return;
        }
        if (cfg.skipConfirmationRounds > 0) {
            perSession.put(sessionId, new AtomicInteger(cfg.skipConfirmationRounds));
            persist(sessionId, cfg.skipConfirmationRounds);
        }
    }
```

**有限跳过**要数着次数用，**无限跳过**不数——这两个在代码里是同一个计数器、两种填法。如果无限跳过也走「每消耗一次就发一条通知」的路，界面上会出现一个 2147483647 的倒计时，所以我们给它单独开了「水位线」机制：计数从高往低穿过一个阈值时发一次通知，提醒用户额度快没了。

**命令行 `--print`（无头模式）这一档最重。** 它的默认值不是「问」，而是「不问」：

```java
            if (permissionMode == PermissionMode.DEFAULT) {
                permissionMode = PermissionMode.BYPASS_PERMISSIONS;
            }
```

理由写在旁边的注释里：无头运行没有人能回答提示框，默认模式会把 `file_write` 卡在一个没人接的提示上，所以直接提到「始终授权」。**代价是 `--print --permission-mode=DEFAULT` 也会被提上去**——这个判断只看值等于 `DEFAULT`，不区分「用户没传」和「用户显式传了 DEFAULT」。想在无头模式下保留逐次确认，用户得传 `--permission-mode=ASK_BEFORE_TOOL`。选项自己的帮助文字写的是「用户仍可用 `--permission-mode` 覆盖」，这句话对 `DEFAULT` 是不成立的。

**提示词里的「接下来 N 轮不用问」。** 这条是最需要小心的，因为它把控制权交给了**一段自然语言**。我们的做法是限定句式：必须匹配「接下来 N 轮不用确认 / 跳过确认 / 自动允许」这类结构，而且必须带数字（「接下来这轮」这种不带数字的说法会被识别成 1 轮）。这是为了避免一句普通的抱怨（「接下来 5 行都不用改」）被误判成授权。

**代价**：开关一多，「当前处在什么状态」就成了一个需要主动展示的量。状态栏、通知、剩余额度徽标都是为此存在的 UI 成本。

---

## 四、AetherCode 的实现

### 4.1 判定链

一图看完：

```mermaid
graph TD
  T["模型发出 tool_use"] --> E["StreamingToolExecutor 执行前"]
  E --> P["policy.check(tool, input, ctx)"]
  P --> M["MatrixPermissionPolicy 矩阵：工具 × 路径 × 操作类型"]
  M -->|"DENY"| D["PermissionResult.Deny"]
  M -->|"ALLOW"| A["PermissionResult.Allow"]
  M -->|"ASK"| S["跳过计数 SkipConfirmationRegistry"]
  S -->|"还有额度"| A
  S -->|"额度用完"| R["ProjectPermissionPolicy 规则层"]
  R --> G["settings.json 规则：deny → ask → allow"]
  G -->|"命中 ask 规则"| K["PermissionMode 决定"]
  G -->|"没有规则命中"| K
  K -->|"BYPASS_PERMISSIONS / AUTO_READ_ONLY"| A
  K -->|"DEFAULT / ACCEPT_EDITS / ACCEPT_TASK"| U["ToolPermissionPrompter.ask"]
  U --> J["JsonRpcPermissionPrompter"]
  J --> N["permission_request 通知"]
  N --> X["客户端回 permissionResponse"]
  X -->|"allow"| A
  X -->|"deny 或超时"| D
  D --> Z["tool_result 带上拒绝理由"]
```

四个关键类：

| 类 | 模块 | 职责 |
|---|---|---|
| `PermissionPolicy` | `aethercode-core` | 判定接口。`check` 三个参数：工具、参数、调用上下文 |
| `MatrixPermissionPolicy` | `aethercode-permission` | 三维矩阵判定，继承 `ProjectPermissionPolicy` |
| `ProjectPermissionPolicy` | `aethercode-permission` | 规则层 + 模式层 |
| `ToolPermissionPrompter` | `aethercode-permission` | 「问人」的函数式接口 |
| `JsonRpcPermissionPrompter` | `aethercode-protocol` | 把「问人」变成 JSON-RPC 往返 |
| `PermissionResult` | `aethercode-core` | 判定结果：Allow / Deny / Ask 三种 |

`PermissionResult` 是一个密封接口，三个 record 变体：

```java
    /** Always deny. {@code message} is sent to the model; {@code decisionReason} is for logs. */
    record Deny(String message, String decisionReason) implements PermissionResult {
        public static Deny of(String message) { return new Deny(message, message); }
    }
```

`PermissionResult` 是一个密封接口，三个 record 变体。`Allow` 带两个字段：`updatedInput` 是批准后可能被改写的输入，`note` 是用户批准时附的那句话。`Deny` 带一条给模型看的消息和一条给日志看的理由。`Ask` 带问题文本和选项——**但引擎的流式执行器不支持 Ask**，遇到 Ask 会直接返回一条错误。因为流式执行器没法暂停一批工具调用去等用户。

### 4.2 三档语义

权限有三套独立的档位，容易混，列清楚：

**第一套：矩阵动作（`Action`）**——矩阵单元格里放什么。

```java
public enum Action {
    ALLOW,
    ASK,
    DENY;
```

**第二套：操作类型（`OpKind`）**——一次调用的性质，六种（READ / LIST / CREATE / MODIFY / DELETE / EXEC）。

**第三套：会话模式（`PermissionMode`）**——没有规则命中时的兜底姿态，七种：

| 模式 | 语义 | 谁在用它 |
|---|---|---|
| `DEFAULT` | 每个非只读调用都问 | 兜底默认 |
| `ASK_BEFORE_TOOL` | 与 `DEFAULT` 行为相同，名字更好认 | 空项目 / 探索项目的建议值 |
| `ACCEPT_EDITS` | 只读工具和只读 bash 自动放行，写操作要问 | 成熟源码项目的建议值 |
| `ACCEPT_TASK` | 同一个子任务内全部自动放行，子任务边界上问一次 | CI 项目的建议值 |
| `AUTO_READ_ONLY` | 只读工具自动放行，其余问 | 手动选择 |
| `PLAN` | 规划模式，执行前问 | 手动选择 |
| `BYPASS_PERMISSIONS` | 全部放行，不问 | 手动选择（危险） |

三套档位的关系是**从具体到笼统**：矩阵最具体（三维、带路径），规则次之（工具 + 正则），模式最笼统（整个会话的姿态）。

**为什么模式要有七档而不是两档（问 / 不问）**：因为「问」的频率才是用户体验的全部。一个用户在一次会话里可能碰到二十次写文件请求，逐个问会烦死；但他心里清楚「改测试文件」和「跑 rm」不是一回事。模式这一层做的事就是**把常见的一组判断打包成一个名字**，让用户一次选择一整类行为。

「智能授权」那一档的实现方式是：先问工具自己「你这次调用只读吗」（`Tool.isReadOnly`），只读就放行，不只读就问。`bash` 工具覆写了这个方法，自己维护一份只读命令白名单（`ls`、`cat`、`pwd`、`find` 这些），并且拒绝任何带 shell 元字符或破坏性 token 的命令。

### 4.3 配置从哪来

三层配置，三种粒度：

| 来源 | 文件 | 内容 |
|---|---|---|
| 项目配置 | `<cwd>/.aethercode/config.json` | 权限矩阵、跳过确认轮数、无限跳过开关、默认权限模式 |
| 项目设置 | `<cwd>/.aethercode/settings.json` | `permissions` 块：allow / ask / deny 规则列表 |
| 运行时持久 | `<cwd>/.aethercode/permissions.json`（项目）或 `~/.aethercode/permissions.json`（用户） | 客户端在 UI 上点「始终允许」时写入的规则 |
| 模式持久 | `<会话目录>/permission-mode.json` | 上次选中的模式，下次启动恢复 |
| 环境变量 | `AETHERCODE_DEFAULT_PERMISSION_MODE`、`AETHERCODE_AUTO_APPROVE_ALL` | 启动姿态 |

规则的结构很简单：工具名（支持 `*` 通配）+ 一个正则匹配器 + 可选理由。

```java
public record Rule(String tool, String promptMatcher, String reason) {

    public boolean matchesTool(String toolName) {
        return tool != null && (tool.equals("*") || tool.equalsIgnoreCase(toolName));
    }
```

匹配器匹配的是「工具的相关字段」：bash 匹配 command，file_read / file_edit / file_write 匹配 file_path，web_fetch 匹配 url。

**默认矩阵**是保守的：只读工具全放行；`file_write` 到 `src/main/**` 和 `*.java` 要问、到 `src/main/**` 的 DELETE 直接拒；写 `.aethercode/**` 一律拒（模型不许改自己的配置）；`bash` 的 DELETE 一律拒，其余要问。

**启动时的模式推断**给了一个额外的设计判断：空项目、成熟源码项目、CI 项目三种形态给出不同的建议模式，判据是目录结构（有没有 `src/` + `tests/`、有没有 `.github/workflows/`）。这条推断只是**建议**，不是约束——用户随时可以改。

### 4.4 人工确认的交互形态

**引擎侧**：策略问到 prompter，prompter 发出一个 `permission_request` 通知，等客户端回 `permissionResponse`。

通知里带的东西：请求 id、工具名、参数、理由、风险等级，外加**两个截止时间字段**。这两个字段是有讲究的：守护进程是「什么时候到期」的权威，如果让客户端自己猜截止时间，猜短了会在用户正要批准时把它拒掉，猜长了会让用户盯着一个已经作废的提示发愣。所以守护进程直接把到期时刻发下去，客户端在同一个时钟上倒计时。

**等待时长**默认 5 分钟。这个值被从 60 秒上调过：60 秒对无头 / 脚本化场景是硬约束——一个模型在工具序列中间想一下，超过 60 秒就会触发超时然后引擎拒掉，整个序列断掉。

**超时**的处理见 3.6：拒绝，理由里写明等了多久、用户不在键盘前、不要重试。

**客户端侧**有三种形态：

| 形态 | 组件 | 交互 |
|---|---|---|
| 终端（行模式） | `line.ts` 的 `pickPermission` | 编号选择器 + 字母别名，多个请求排队串行处理 |
| 终端（Ink 全屏） | `components/PermissionModal.tsx` | 模态卡片，风险等级配色，A/Y/D/N 四个选项 |
| 桌面端 | `components/PermissionPromptBanner.tsx` | 聊天区上方的常驻条，Allow / Deny / Always 按钮 |

**风险分级**是在守护进程侧算的，不是客户端：

```java
    static String classifyRisk(String toolName, Map<String, Object> input) {
        if (toolName == null) return "medium";
        String n = toolName.toLowerCase(java.util.Locale.ROOT);
        if (n.equals("bash") || n.equals("shell") || n.equals("exec") || n.equals("run_command")) {
            String cmd = String.valueOf(input.getOrDefault("command", ""));
            if (cmd.contains("rm -rf") || cmd.contains("sudo ") || cmd.contains("mkfs")
                    || cmd.contains("dd ") || cmd.contains(":(){:|:&};:")) {
                return "critical";
            }
            return "high";
        }
        if (n.contains("delete") || n.contains("drop") || n.contains("truncate")) return "high";
        if (n.contains("write") || n.contains("edit") || n.contains("create") || n.contains("modify")) {
            return "medium";
        }
        if (n.contains("read") || n.contains("list") || n.contains("glob") || n.contains("grep")
                || n.contains("search") || n.contains("stat") || n.contains("get")) {
            return "low";
        }
        return "medium";
    }
```

四档：low / medium / high / critical。注意 `critical` 这一档（`rm -rf`、`sudo`、`mkfs`、`dd`、fork bomb）**永远不会被自动批准**——按风险自动批准的两档开关都只覆盖 low 和 medium / high，critical 一定问。

**「按风险自动批准」**是客户端可切的开关，分两个：`setAutoApproveLowRisk`（低风险直接放行）和 `setAutoApproveMediumHigh`（中高风险也放行）。这里有一条重要的交互约束：**显式选择「主动询问」的模式下，中高风险自动批准开关必须让位**。曾经出过一个问题——用户从下拉框选了「主动询问」，但因为自动批准开关还开着，每次调用照样不问，用户以为自己选了主动询问。这条修法是：**模式是源头，开关只能在模式允许时生效**。

### 4.5 拒绝怎么回到模型

拒绝不是丢进日志就完了，它是一条回到模型的 `tool_result`。三点已经在 3.5 说过，这里补实现细节：

1. 拒绝时执行器把 `Deny` 的消息直接放进 `Event.Completed`，标记为错误。
2. 批准时如果有附言，拼在工具输出后面，前面加 `[user's note]` 前缀。
3. 拒绝时如果有用户原话，原话排在前面，机械理由排在后面。

还有一条「不要重试」的兜底：当客户端答复了一个已经超时的请求 id，守护进程会丢弃它并记一条警告——因为那个 future 早就结束了，这次答复找不到对应项。这种情况下模型拿到的是超时拒绝的原始理由（里面已经带了「不要重试」）。

### 4.6 授权存储与撤销

授权记录是一个独立的存储体系，不在矩阵里。

一条授权（grant）有：id、作用域、作用域标识、类别、决定（allow / deny）、理由、创建时间、可选的过期时间。三个作用域：

- **session**：只在本会话有效。
- **project**：写进项目目录下的授权文件。
- **user**：写进用户主目录，跨项目共享。

解析顺序是 session > project > user，**拒绝优先**：任何一个类别上有生效的拒绝记录，整次调用就被拒。

类别（category）是这套体系的核心抽象：一条授权不是「允许 bash 这个工具」，而是「允许 shell.command.npm_install 这个类别」。一次调用可能被匹配到多个类别，**每个类别都要有生效的允许记录才能自动放行**——这是比矩阵更严格的一档。

**撤销**有三条路径：按 id 撤销某一个、按作用域批量清空、以及直接改授权文件。

### 4.7 谁批准

回到 3.7 的问题，在实现层面列一遍：

- **批准权在客户端。** 引擎发通知，客户端回答复。模型不参与。
- **守护进程自带两个自动批准开关**（低风险、中高风险），默认关；第三个是环境变量 `AETHERCODE_AUTO_APPROVE_ALL`，默认关。
- **提示词里的「接下来 N 轮不用问」**是一条例外路径：它把用户的一句话变成 N 轮自动放行。它的输入是**用户的提示词**，不是模型的输出，所以模型没法自己给自己批。但它确实让「权限决定」部分地由文本驱动，所以句式被收得很紧。
- **没有客户端时，答案是拒绝。** 理由里明说「没有 JSON-RPC 客户端连着」。

### 4.8 在跑 / 没在跑

这一节的判定方法：从仓里**每一个** `Main.java`（`aethercode-cli` / `aethercode-a2a` / `aethercode-acp` / `aethercode-code` / `aethercode-talon` 五个模块各有一个）与 `DaemonRunner` 出发，沿类名引用做传递闭包，剥掉注释，只认 `new` / `builder()` / `of*(...)` 构造点。

**在跑（Java 侧）：**

| 组件 | 构造点 / 可达路径 |
|---|---|
| `MatrixPermissionPolicy` | `AetherCodeEngine` 构造器：`this.policy = b.permissionMatrix != null ? new org.aethercode.permission.MatrixPermissionPolicy(...) : new ProjectPermissionPolicy(...)`。矩阵由 `aethercode-cli` 的 `Main` 通过 `.permissionMatrix(ConfigEngine.loadFromProjectRoot(sessionCwd).permissionMatrix)` 装进 builder |
| `ProjectPermissionPolicy` | 同上，矩阵为 null 时的分支 |
| `JsonRpcPermissionPrompter` | `aethercode-cli` 的 `DaemonRunner`：`new org.aethercode.protocol.permissions.JsonRpcPermissionPrompter(methods)`，紧接 `engine.setPermissionPrompter(rpcPrompter)` |
| `PermissionMethods` | `DaemonRunner`：`PermissionMethods.defaults(aethercodeHome, projectLabel, projectDir)` → `permRpcs.registerAll(server.dispatcher())`（stdio）。HTTP 传输另装一份同一个方法表，由 `HttpJsonRpcServer.routePermission` 转发 |
| `ConsentChecker` / `RiskCategorizer` / `GrantResolver` / `GrantsStorage` / `GrantsAuditLog` | `PermissionMethods.defaults` 内部：`new RiskCategorizer(DefaultRules.all())`、`new ConsentChecker(categorizer, new GrantResolver(storage), ...)` |
| `GrantMethods` | `DaemonRunner`：`GrantMethods.from(permRpcs, ...)` → `registerAll` |
| `SkipConfirmationRegistry` / `SkipConfirmationDetector` | `AetherCodeEngine` 创建注册表；`queryEngine.setOnUserPrompt` 里调 `SkipConfirmationDetector.detect(userInput)` 决定是否装填额度 |
| `OpKindDetector` / `PermissionMatrix` / `DefaultMatrix` | `MatrixPermissionPolicy.check` 调 `OpKindDetector.detect`；矩阵来自 `ConfigEngine.loadFromProjectRoot` |
| `PermissionModeSuggester` | `AetherCodeEngine.recomputePermissionModeSuggestion(cwd)` |
| `PermissionModePersistence` | `AetherCodeEngine` 启动时 `loadFromDisk`、改模式时 `saveToDisk` |
| `GrantsCli` | `aethercode-cli` 的 `Main` 的 picocli `subcommands` 列表 |
| `CommandAllowlist` | `aethercode-tools` 的 `BashTool.buildDenylist` 构造：内置拒绝表被**改写成它的 deny 规则**（同样的模式、同样的理由、同样的顺序，默认判定是放行），`checkDenylist` 调 `buildDenylist().check(cmd)` 拿判定；`CommandAllowlist.Decision` 带上命中的那条规则，拒绝文案据此点名模式 |

**类存在，但不在生产路径（Java 侧）：**

| 组件 | 判定依据 |
|---|---|
| `ConsentOptionMatrix` / `ConsentOption` / `OptionKind` | 全仓 `src/main` 下只有它自己包内的引用，**没有任何模块构造它**；不在闭包里 |
| `PermissionReasoner` / `QuickAllowList` / `ToolSafeList` | 同上，无外部构造点 |
| `LegacyPermissionModeMigrator` | 无构造点 |
| `PermissionMethods.check` / `PermissionMethods.prompt` 的**判定能力** | 这两个 RPC 方法注册了、走的也是 `ConsentChecker`，但**仓内没有任何客户端调用它们**：TUI 侧只碰授权记录的读与撤（`grants/list` / `grants/revoke`，以及 `permission/list` / `permission/revoke` 这对旧名），桌面端只调 `grants/list` / `grants/revoke` / `grants/clear` / `grants/setPreset`。`aethercode-tui/src/permissionRpc.ts` 里虽然导出了 `permissionCheck` / `permissionPrompt` 两个客户端方法，**全仓没有调用者**。所以「按风险分类自动放行」这条路径**在协议上接通、在仓内没有客户端** |
| `aethercode-talon` 的聊天审批（`ToolApprovalRequest` / `ToolApprovalDecision` / `AgentRequest.ApprovalHandler`） | `TalonHost` 把审批 lambda 传进了 `AgentRequest`，但仓内两个 `AgentRuntime` 实现都不调用 `request.approvalHandler()`，**这个 handler 从未被触发**；而且 talon 模块完全不引用 `org.aethercode.permission` |
| `aethercode-acp` 的 `PermissionOption` 审批面 | ACP 有自己独立的一套（ALLOW_ONCE / REJECT_ONCE / ALLOW_ALWAYS），**不引用 `org.aethercode.permission`，也不引用 `AetherCodeEngine`**；`aethercode-acp` 的 `Main` 里那个进程内 demo 客户端无条件返回 approve |

**TypeScript 侧（在跑）：**

| 组件 | 构造点 / 可达路径 |
|---|---|
| TUI 终端行模式的 `pickPermission` | `line.ts` 的 `permission_request` 通知处理分支 |
| TUI Ink 全屏的 `PermissionModal` | `tui.tsx` 的 `permission_request` 分支把请求派发进状态，模态组件渲染 |
| TUI 的评论框与决策键表 | `permissionComment.ts` 的 `DECISION_KEYS` / `permissionResponseParams` |
| TUI 的「始终允许」规则安装 | `tui.tsx` 在答复之后调 `permissionPolicyOverride`（项目 / 用户作用域） |
| 桌面端的 `PermissionPromptBanner` | `store/index.ts` 的 `rpc.on('permission_request')` 把请求挂进 `pendingPermissions` |
| 桌面端的模式切换 | `store/index.ts` 的 `setPermissionMode` → `rpc.setPermissionMode` |

**TypeScript 侧（有一处明确的落后）：** 桌面端在 `ACCEPT_TASK` 模式下会把收到的 `permission_request` **全部直接批准**：

```ts
    if (useStore.getState().permissionMode === 'ACCEPT_TASK') {
      void rpc.permissionResponse(p.requestId, true).catch(() => undefined);
      return;
    }
```

而 TUI 的 Ink 渲染器**明确删掉了这个分支**——它认为子任务边界的决定必须给用户看，守护进程在任务内部已经自动放行了，能走到客户端的就是真正的边界决定。**两个客户端在同一个模式下行为不一致**，这条以桌面端为准。

### 4.9 还没到位的

这一节列我们知道自己没做好的地方。

**一、风险分级驱动的自动放行在仓内没有客户端。**

`ConsentChecker` 那套「分类 → 查授权 → 决定」的逻辑是完整实现的，`permission/check` 和 `permission/prompt` 两个 RPC 也注册了。但如 4.8 所说，**没有任何客户端调用它们**。现在授权体系实际被用到的只有「列出」和「撤销」两个面。

这意味着两件事：一是那套分类规则（`DefaultRules` 里的规则表）和授权语义**在生产里没有被验证过**；二是 TUI 侧那套八键决策表（会话 / 项目 / 用户三种作用域）和 Java 侧那套授权分类，**是两套互不相同的模型**——客户端装的是「工具 + 目标」的正则规则，服务端存的是「类别」。

**二、桌面端还留着一个只记在本地不生效的「始终允许」版本。**

桌面端 store 里有两个动作。新的 `installPermissionOverride` 会真的调 `rpc.permissionPolicyOverride`，把规则发给守护进程；旧的 `allowToolAlways` 只在本地 `alwaysAllowedTools` 这个 Set 里加一项，顺手把当前挂起的同工具请求自动批准掉，但**不把这个 Set 发给引擎**——源码注释自己写明了「The actual backend plumbing (sending the always-allow list to the engine so it auto-approves future requests) is a follow-up」。

**不过这里要更正我们先前的一句话。** 我们写过「两个动作都在 UI 侧存在，容易点错」——**这与源码不符**：`allowToolAlways` 在 `aethercode-desktop/src` 里**没有任何调用点**，只有 store 里的类型声明和实现；真正在 UI 上用的是 `PermissionList`（权限清单里选会话 / 项目 / 用户三个作用域）和 `PermissionPromptBanner`（弹窗里按作用域装规则），两处走的都是 `installPermissionOverride`。

⇒ 所以准确的描述是：**这是一个留在 store 里、UI 已经不调用的死动作**，不是「两个按钮摆在那儿让人点错」。风险形态不一样——**不是用户点错，而是将来有人（或某个还没写的界面）在 store 里看到它，以为这就是「始终允许」的入口，于是接上一个只记本地的实现。** 它的接口签名还在，类型系统不会拦你。

**还有一层值得说清楚：`alwaysAllowedTools` 这个 Set 本身现在只是个徽标。** 新的 `installPermissionOverride` 在发给守护进程之后，**也会把这个工具名镜像写进同一个 Set**，让界面上的「始终允许」标记立刻亮起来。但那个 Set 的字段注释自己写着：

```java
  alwaysAllowedTools: Set<string>;
```

注释里那句更直白——**它现在只是界面提示，引擎在自动批准时根本不看它**，所以将来某个版本得把它通过 RPC 接过去。

**真正的生效路径是 `rpc.permissionPolicyOverride` 那一次 RPC**（它把规则装进守护进程侧的策略，见 4.10）；Set 只是让界面显示得对。**这也解释了为什么那个死动作不会造成任何当下的危害** —— 它写的也是同一个 Set，而这个 Set 并不参与判定。

⇒ 于是这件事的准确性质是**代码卫生问题，不是误点风险**：一个没人调的 store action，它自己的注释还写着后端接线是 follow-up。**哪天有人把它接回按钮，它就会退回到只记本地** —— 而由于 Set 不参与判定，那种退化是**静默**的：界面照样亮，用户照样以为「始终允许」生效了。

⇒ 这正是「死代码比错的代码更难发现」的形态：错的代码会报错，死代码只是安静地待着，等着被接上。

**三、桌面端没有「用户留言」通道。**

TUI 的答复可以带 `comment`，守护进程会把它当成用户原话喂给模型。桌面端的 `permissionResponse` 包装只发 `requestId` 和 allow / deny 两个字段，**不带 comment**。所以桌面端用户说不出「可以，但先写到 /tmp」。

**四、注释和实现对不上一处。**

启动时的模式推断器，类注释写的是「拿不准就返回 `DEFAULT`」，启发式 3 写的是「建议 `DEFAULT`」，代码里实际返回的是 `ASK_BEFORE_TOOL`。行为上没错（这两个模式语义相同），但**注释在骗人**，而注释是别人理解系统的唯一入口。

**五、模式来源的优先级和它自己注释里写的不一样，而且差的方向不安全。**

引擎构造时决定会话模式的顺序，注释写的是：

> 1. `AETHERCODE_DEFAULT_PERMISSION_MODE` 环境变量（启动时设的）
> 2. 持久化的模式（按会话存的）
> 3. `.aethercode/config.json` 里的 `defaultPermissionMode`
> 4. builder 传入的模式
> 5. 模式推断器

**代码的实际顺序是环境变量在前、持久化在后**，而持久化那一段是无条件覆盖：

```java
        if (b.sessionStore != null) {
            org.aethercode.core.permission.PermissionMode persisted =
                    org.aethercode.config.PermissionModePersistence.loadFromDisk(
                            b.sessionStore.dir(), b.sessionId);
            if (persisted != null) {
                effectiveMode = persisted;
```

也就是说，**持久化的模式实际上压过了环境变量**，与注释里「环境变量压过一切」的说法相反。安全相关的后果是具体的：用户在一个会话里选过「始终授权」，这个选择被写进了该会话的持久化文件；之后他带着 `AETHERCODE_DEFAULT_PERMISSION_MODE=DEFAULT` 启动，指望这一轮严格一点——**实际拿到的是上一次那个「始终授权」**。

（还有一个更小的边界：项目配置那一段的守卫条件是「当前模式还等于 builder 传入的那个值」。如果环境变量恰好解析成跟 builder 默认值相同的枚举常量，这一段仍然会执行，项目配置可以盖掉环境变量。）

顺带说清楚推断器的位置：它**从不改变实际模式**，只填一个「建议」字段给界面用。实际模式只由上面五个来源里的前四个决定。

**六、还有一类更基础的东西没有做。**

- **没有任何对抗评测。** 2.4 那条路（对抗训练出来的防御）我们完全没碰。`aethercode-permission` 里有静态规则表，但它挡不住没见过的形状。
- **没有跨会话的权限审计查询。** 授权有落盘的存储，也有审计日志，但没有一条「上周这个项目批准过哪些高危操作」的查询路径。
- **拒绝理由是模板，不是生成的。** 3.5 说了拒绝理由是给模型的协议，但我们目前只做到了「结构正确」——理由是拼装出来的固定句式，不是根据上下文生成的解释。一个真正有用的拒绝理由应该能说清「你刚才那次写文件会覆盖用户三小时前手工改的内容」。

### 4.10 刚修好的一条：客户端「始终允许」不再丢权限矩阵

这一节记一条**刚修好**的，因为它值得留档 —— 它不是「写错了」，是「一个本该生效的保护机制，在生产里从来没生效过」。

**症状**：客户端点「始终允许」之后，`permissionPolicyOverride` 这个 RPC 收到新规则，用**基类** `ProjectPermissionPolicy` 重建策略（把 `updated`、当前 mode 和 prompter 传进去），再交给 `engine.swapPolicy`。而 `swapPolicy` 只把引用换掉，不做别的。

于是当活动策略本来是 `MatrixPermissionPolicy` 时，装完一条规则它就退化成了普通策略——**矩阵那一半的判定能力当场消失**：用户在 `.aethercode/config.json` 里明确 DENY 过的一条路径，重新变成了允许。跳过确认的注册表和监听器也一起丢，那道「本轮不用再问」的逃生口就此失效。

**讽刺的是，同一个 bug 在「换模式」这条路上早就修过了**：`MatrixPermissionPolicy` 专门覆写了 `withMode`，就是为了保证换模式之后仍然是一个矩阵策略。**换规则这条路没做同样的处理。**

**修法**：让「换规则」也走同一个重建路径 —— 不 new 基类，改调 `withRules`。RPC 那一行现在是这样：

```java
        var newPolicy = ppp.withRules(updated);
        engine.swapPolicy(newPolicy);
```

`ProjectPermissionPolicy.withRules` 拷的是 mode、prompter 和在途的 sub-task id（跟 `withMode` 拷的是同一组）：

```java
    public ProjectPermissionPolicy withRules(SettingsPermissions newRules) {
        ProjectPermissionPolicy p = new ProjectPermissionPolicy(
            newRules == null ? SettingsPermissions.empty() : newRules,
            this.mode, this.prompter);
        if (this.currentSubTaskId != null) {
            p.currentSubTaskId = new java.util.concurrent.atomic.AtomicReference<>(this.currentSubTaskId.get());
        }
        return p;
    }
```

关键是 `MatrixPermissionPolicy` 覆写了它，返回的仍然是矩阵策略，并且把矩阵、low waterline 和共享的跳过确认注册表一起搬过去：

```java
    public MatrixPermissionPolicy withRules(SettingsPermissions newRules) {
        MatrixPermissionPolicy copy = new MatrixPermissionPolicy(
            this.matrix, newRules, this.mode(), this.prompter(), this.projectRoot);
        copy.setLowWaterline(this.lowWaterline);
        copy.setSkipConfirmationRegistry(this.skipRegistry);
        return copy;
    }
```

还有一处必须配套：`swapPolicy` 换引用时，得把监听器在新策略上重装一遍，否则跳过确认的消耗计数与通知会随这次 swap 一起失效：

```java
        if (newPolicy instanceof org.aethercode.permission.MatrixPermissionPolicy mpp) {
            installPolicyListeners(mpp);
        }
```

**这条为什么值得单独记一笔**：它是全文最实的一类缺陷 —— 注释和常量都摆在那里说「有矩阵」，代码路径也确实走到了「装规则」，**但装完之后矩阵那一半已经不在了**。而且触发它的是最普通不过的操作：用户在弹窗里点一次「始终允许」。

---

## 五、小结

把「能不能做」从提示词里拿出来，难的从来不是写一个 `if`。难的是三件事：

**第一，判定粒度。** 工具名太粗、参数太散。`工具 × 路径 × 操作类型` 这个三维结构不是设计出来的，是被「写测试文件」和「删测试文件」必须不同命这件事逼出来的。

**第二，确认粒度。** 逐次确认会训练用户闭眼按允许；一次批准一个任务又太宽。真正可控的是**一次批准覆盖多大范围**——所以「允许一次 / 本任务内 / 本项目内 / 本用户内 / 同时切到自动模式」这五档必须显式存在，而且它们的语义必须写在协议里，不是写在产品文案里。

**第三，拒绝的形状。** 拒绝是这个系统里最容易被浪费的信号。它既是控制信号（别重试）又是语义输入（为什么）。一份只说「用户拒绝了」的拒绝，会让模型原样重试同一个被拒的操作，把一次拒绝变成一次死循环。

还有两条容易被当成细节、实际上是原则的：**默认必须失败即拒绝**，任何「查不到」「解析失败」「没人能批准」都要落到拒绝或至少是询问；**批准权必须在引擎之外**，模型永远不能批准自己的请求。

我们自己的实现目前站在这个图景的中间位置：判定链是完整的（矩阵 → 规则 → 模式 → 人工确认 → 拒绝回灌），矩阵和模式都在生产路径上，但**风险分级驱动的自动放行还没接上客户端**，**桌面端和 TUI 在同一个模式下行为不一致**。这些都写在 4.9 里，没有藏。

有一条曾经也在这个清单里，现在修好了：客户端点「始终允许」会丢权限矩阵（4.10 记着它的构造点和修法）。

下一篇文章会写[工具调用](/2026/12/04/agent-tool-calling/)——权限判定拿到的是「工具名 + 参数」，那么这两个东西的契约该怎么写，才不会让模型在参数上摔跤。

AetherCode 是开源项目（MIT）：<https://github.com/maijun-sec/AetherCode>

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| ARLAS 把 agent 安全建模为 attacker–defender 二人零和博弈，用 GRPO **协同训练双方**，用 population-based training 让 agent 防御所有历史 attacker checkpoint；评测环境是 BrowserGym 与 AgentDojo，底座是 Gemma3 12B 与 Qwen3 14B | [arXiv:2510.05442](https://arxiv.org/abs/2510.05442) |
| AgentDojo 主结果（Gemma3 12B：base 攻击成功率 6.3 / 任务成功率 24.4，ARLAS 5.4 ± 0.1 / 25.8 ± 0.1，SPAG 5.4 ± 0.0 / 26.2 ± 1.0，ART 6.5 ± 0.1 / 25.7 ± 1.0，去掉 population-based learning 6.6 ± 0.1 / 23.5 ± 1.5，去掉对抗学习 8.0 ± 0.0 / 21.4 ± 1.3；Qwen3 14B：base 1.6 / 30.2，ARLAS 1.4 ± 0.1 / 31.2 ± 0.8；3 个随机种子）；论文自述因算力限制只验证了两个开源模型 | 同上，PDF 的 Table 1 与 §5 Conclusion |
| BlockA2A 的标题、作者与机构（Tsinghua）、三层信任栈（DID / 区块链锚定账本 / 智能合约）、Defense Orchestration Engine 的六个模块与三个算法（声誉分低于阈值即标记、哈希不匹配即停机、ACC 策略撤销），以及论文自标 "Position Paper" | [arXiv:2508.01332](https://arxiv.org/abs/2508.01332) |
| 同一篇：把提示过滤与对抗训练归为「反应式、非面向未来、易受零日攻击」的已知攻击专用防御；对现有框架内人工介入做法的评价是「依赖启发式规则」；以及「传统角色 / 属性访问控制在管理实时交互、跨机构对齐策略上不够敏捷」这一缺口 | 同上，PDF 的 §2.4.1 与 §2.4.2 |
| BlockA2A 的运行开销（Table 2）与 DOE 三个算法的时延（Table 3 的 Total 135.0 / 87.0 / 91.8 ms）、测量条件（Linux 单机、Intel 2.60 GHz、Hardhat 测试网 + IPFS Kubo、每项 10 次平均、只算计算不含网络）、论文正文 "All three counter-attack algorithms complete within ∼110ms on average" 与 "The maximum observed latency (135.0ms) represents less than 10% of the seconds-level LLM-based agent tasks" 两处表述 | 同上，PDF 的 §6.3、§6.4 与 Table 2、Table 3 |
| GAIA 验证集 165 题（L1 53 / L2 86 / L3 26）；4B-Instruct + Agentic（planner）18.18% 胜过 32B 无工具 12.73%；32B + Agentic 不思考 25.45%；显式思考在小模型上退化（4B 13.33% → 9.09%，L2 16.28% → 3.49%；32B 25.45% → 23.03%，L3 11.54% → 3.85%）；三类失败形态（跳工具、调用打转、输出契约漂移） | [arXiv:2601.11327](https://arxiv.org/abs/2601.11327) |
| 同一篇：框架是「单个共享模型用不同 system prompt 换角色」而非编排器 / 子智能体容量切分；模型档为 4B / 4B-Instruct / 8B / 14B / 32B；Table 1 共 25 行；全文未报告显著性检验；局限只在 GAIA 与少量开源模型上验证 | 同上，PDF 的 §3.1、§4.1、Limitations |
| 多智能体系统综述的四维分类（CMAS / LMAS × 感知 / 通信 / 决策 / 控制）、大基础模型把协调从低层状态交换提升到语义层推理（"lift collaboration from low-level state exchanges to semantic-level reasoning"）、Table I 按架构 / 运行机制 / 适应性 / 应用对比两者、以及 §V 六条未来方向中的第六条 Ethics and Safety（系统级价值对齐、显式声明 agent 的权限边界与信息共享策略、human-in-the-loop 治理、MASs 可审计可问责） | [arXiv:2604.18133](https://arxiv.org/abs/2604.18133) |
| AetherCode 的权限判定链（执行器先问策略、策略无立场才回落工具自检）、三维矩阵与默认动作、操作类型六档与 bash 分类、会话模式七档、矩阵 / 规则 / 模式三层配置来源与模式来源的优先级、JSON-RPC 的人工确认往返与 5 分钟截止、拒绝理由与批准附言回灌模型、授权的三层作用域与拒绝优先、启动模式推断、命令行 `--print` 的模式提升、客户端「始终允许」的规则安装，以及「装规则会丢矩阵」这条缺陷的修法（`withRules` 重建路径 + `swapPolicy` 重装监听器） | AetherCode 仓库（<https://github.com/maijun-sec/AetherCode>）的 `aethercode-core` 模块的 `PermissionPolicy`、`PermissionResult`、`StreamingToolExecutor.runOneBackpressured`、`StreamingToolExecutor.appendApprovalNote`、`PermissionMode`；`aethercode-permission` 模块的 `MatrixPermissionPolicy.check`、`MatrixPermissionPolicy.withRules`、`ProjectPermissionPolicy.check`、`ProjectPermissionPolicy.withRules`、`PermissionMatrix.lookup`、`PermissionMatrix.matchesPath`、`Rule`、`SettingsPermissions`、`ToolPermissionPrompter`、`GrantScope`、`ConsentChecker`；`aethercode-config` 模块的 `Action`、`OpKind`、`OpKindDetector`、`PermissionMatrix`、`DefaultMatrix`、`SkipConfirmationRegistry.applyDefault`、`SkipConfirmationDetector.detect`、`PermissionModeSuggester.suggest`、`PermissionModePersistence`；`aethercode-protocol` 模块的 `JsonRpcPermissionPrompter.classifyRisk`、`AetherCodeMethods.askPermissionWithDeadline`、`AetherCodeMethods.permissionResponse`、`AetherCodeMethods.permissionPolicyOverride`、`HttpJsonRpcServer.routePermission`；`aethercode-sdk` 模块的 `AetherCodeEngine.swapPolicy`、`AetherCodeEngine.installPolicyListeners` 与构造器里的模式解析；`aethercode-cli` 模块的 `Main`、`DaemonRunner` |
| TUI 与桌面端的确认交互、决策键表与作用域、评论回灌、模式切换的第二次请求；桌面端在 `ACCEPT_TASK` 下自动批准与桌面端旧版「始终允许」只记本地 | AetherCode 仓库的 `aethercode-tui` 源码 `src/permissionComment.ts`、`src/components/PermissionModal.tsx`、`src/line.ts`、`src/tui.tsx`，以及 `aethercode-desktop` 源码 `src/components/PermissionPromptBanner.tsx`、`src/store/index.ts` |
| 仓库内**早期那版**论文笔记与论文本身对不上的地方（ARLAS 的训练结构与 AgentDojo 数字、BlockA2A 的作者标题与整张实验表、小模型论文的主结果表与「差距小于 2 个百分点」的算术、MAS 综述表格的无出处百分比）；其中 ARLAS、BlockA2A 与小模型论文这三篇的译文后来都已按 PDF 重写，页首写明了旧版的问题、文末还留了逐条对照 | AetherCode 仓库 `reference/papers` 目录下的 `2510.05442-arlas_摘要.md` 与 `2510.05442-arlas_全文翻译.md`、`2508.01332-blocka2a_摘要.md` 与 `2508.01332-blocka2a_全文翻译.md`、`2601.11327-small-vs-large-agents-iclr2026_摘要.md` 与 `2601.11327-small-vs-large-agents-iclr2026_全文翻译.md`、`2604.18133-mas-lfm-futures_摘要.md` 与 `2604.18133-mas-lfm-futures_全文翻译.md`，与上表三篇论文 PDF 的逐条比对 |
