---
layout: article
title: "[AetherCode] Agent 互操作协议：MCP、A2A、ACP 各管一段"
date: 2026-12-04 23:30:00 +0800
tags: [互操作协议, 智能体工程, 工程方法]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：MCP、A2A、ACP 这三个协议，我们仓里都实现了。写这篇的起因是一个具体的困惑：**它们到底是不是在解决同一件事？**
>
> 读完你会拿到三样东西。一是**互操作真正要解决的几类难题**——「互操作」互的到底是工具、数据还是意图；协议多不是问题，**语义重叠**才是；同一个缩写 `ACP` 在业界被两个不相干的协议占用；会话状态归谁持有，决定了三种完全不同的失败形态。二是**现在有哪几条技术路线**（分阶段叠加、双协议栈、给 A2A 加一层链上信任层、把协调从请求-响应换成发布订阅 + 贝叶斯信誉），每条能解决什么、代价是什么，以及**论文自己数据对不上的地方**——这一节我们把四篇论文的 PDF 逐条复算了一遍，有几处是论文自身的矛盾，有几处是仓内中文笔记写错了。三是**AetherCode 的实现**：三个协议各自的传输、核心数据模型、认证方式，以及**一条必须分开的红线**——「类存在」和「生产在跑」是两件事，我们三个模块分属三种状态。
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

<!--more-->

先讲一件我们真的踩到过的事。

我们有一个 `aethercode-acp` 模块，一个 `aethercode-a2a` 模块，一个 `aethercode-mcp` 模块。三个模块都能编译，类都在 `src/main` 下（MCP 和 A2A 各自有测试目录，ACP 一个都没有）。

然后我们去做可达性闭包——从仓里每一个入口（`aethercode-cli` 的 `Main`、`aethercode-a2a` 的 `Main`、`aethercode-acp` 的 `Main`、`aethercode-code` 的 `Main`、`aethercode-talon` 的 `Main`，加上 `DaemonRunner`）出发，沿着类名引用走传递闭包，只认 `new` / `builder()` / `of*(...)` 这些构造点。

结论是：

- **MCP 侧在生产路径上。** `aethercode-cli` 的 `Main` 里 `new McpManager()`，然后 `McpManager.loadInitial` 把 `mcp.json` 里配的服务器拉起来，工具进引擎工具池；`DaemonRunner` 里注册了 MCP 的热重载。
- **A2A 侧只有客户端在生产路径上。** `aethercode-cli` 的 `A2aCommand` 构造 `A2AClient` 去连远端的 agent；服务端 `A2AServer` 的**唯一**构造点是 `aethercode-a2a` 自己的 `Main`，而且挂的是 `A2AServer.echoHandler()`——一个把用户输入原样回显的演示处理器。
- **ACP 侧整条都不在。** `AgentServerACP` 只在 `TestAgentFactory` 和 `examples/DemoAgent` 里被构造，而 `TestAgentFactory` 造的图是 `CompiledStateGraph.builder().addNode("start", ...)` 加一层 `StreamingStateGraph.Unsupported` 包装——源码注释自己写着「the demo will surface a clear "not yet wired up" error」。

三个协议、三个模块、三种状态。

所以这篇要回答的不是「这三个协议哪个更好」，而是：**互操作这件事的边界该划在哪，以及我们为什么把这三个模块做成了三种状态。**

---

## 一、互操作要解决的是哪几类难题

### 1.1 「互操作」互的到底是工具、数据，还是意图

这是最容易混淆、也最该先钉死的一层。

把三个协议的最小调用单元摆在一起看：

| | 最小调用单元 | 里面装的是什么 |
|---|---|---|
| MCP | 一次 `tools/call` | 一个工具名 + 一份 JSON Schema + 一次执行结果 |
| A2A | 一个 `Task` | 一个 task id + 一段 `history` + 一份 `artifacts` + 一个 `status` |
| ACP | 一个 session 内的一次 `prompt` | 一个 session id + 一组 `ContentBlock` + 一串 `SessionUpdate` 增量 |

三层互的不是同一个东西：

- **MCP 互的是「能力」**。对方能替你做什么，用一份 schema 说清楚；你把参数填进去，它把结果吐出来。粒度是「一次函数调用」。
- **A2A 互的是「意图」**。对方是一个有自己上下文、可能跑很久、可能中途要澄清的 agent。粒度是「一件有始有终的活」，状态由 `Task`/`TaskStatus` 承载。
- **ACP 互的是「会话」**。对方是一个 IDE 或者前端，它要能看你干活：流式增量、计划、工具调用开始/结束、还要能中途问你「这个操作批不批」。粒度是「一段有人盯着的交互」。

这不是三种风格，是三种**时间尺度**。一次调用 < 一个任务 < 一个会话。

把这三个尺度混在一起，最典型的后果是：拿 A2A 的 `message/send` 当 MCP 的 `tools/call` 用。于是每次调用都要造一个 task、造一个 id、造一段 history，而对端只想执行一条命令；反过来，拿 ACP 的 `session/prompt` 当工具用，模型每调一次「工具」都要开一次会话。

### 1.2 协议多不是问题，语义重叠才是

四个协议并存这件事本身不构成工程问题。真正的问题出在**重叠区**。

看两个具体的重叠：

- **A2A 也能传工具。** A2A 的 `Message` 里的 `Part` 可以是 `DataPart`，塞什么 JSON 都可以。所以「调工具」这件事，完全可以编码成一次 A2A 消息。
- **MCP 也有反向调用。** MCP 的四个核心原语里，sampling 是「server 把生成任务委托回 client」。所以「让对方生成一段文本」这件事，MCP 也能做。

一旦重叠区存在，客户端要回答的问题就从「能不能」变成了「凭什么选它」。而这个问题的答案不在协议里——协议只规定信封，不规定**优先级**。没有哪份规范说「同一个能力既能用 MCP 也能用 A2A 时应该优先走 MCP」。

这就是为什么**协议数量不是难点，语义重叠才是**。三个协议各管一段、段与段之间不重叠，比四个协议各管一切但互相踩要好得多。

### 1.3 同一个缩写，两份完全不同的规范

这一节单独拎出来，因为它是这篇文章标题里那个 `ACP` 的由来。

**`ACP` 这个缩写在业界被至少两个不相干的协议占用了。**

第一份，是 2025 年 5 月那篇《A Survey of Agent Interoperability Protocols》里的 **Agent Communication Protocol**。论文的参考文献 [10] 指向 IBM BeeAI 的 `docs.beeai.dev/acp/alpha/introduction`，正文说它是「a REST-native performative messaging layer with multi-part messages, asynchronous streaming and observability features for local multi-agent systems」，论文的对比表里给它的架构是 "Brokered Client–Server (Registry + Task Routing)"，传输是 "HTTP with incremental streams"，发现机制是 registry。**它管的是 agent ↔ agent。**

第二份，是我们仓里 `aethercode-acp` 实现的那份。它有 `initialize` / `session/new` / `session/load` / `session/set_mode` / `session/prompt` / `session/cancel` 一整套会话生命周期，有 `session/request_permission`（客户端要批不批这次工具调用），有 `SessionUpdate` 增量推送（消息块、思考块、计划、工具调用开始/更新）。**它管的是 agent ↔ client（IDE / 前端）**，方向跟第一份正交。

两份协议缩写一样、领域相邻、完全不兼容。

这件事的工程含义很直接：**协议名字不是稳定标识符**。任何时候你写「我们支持 ACP」，读的人无法判断你支持的是哪一份。所以我们现在引用协议一律带三样东西：**协议全名 + 版本号 + 线格式**。`ACP (Agent Client Protocol) / session 生命周期 / JSON-RPC over stdio`——三样齐全，别人才知道你在说什么。

我们自己的注释里也有这个教训的痕迹：`aethercode-acp` 的 `AcpVersion` 把版本号写成 `0.0.10`，注释说它「Mirrors the Python `deepagents_acp._version` module」——它跟的是 Python 那一侧的发布节奏，不是任何一份规范的版本。

### 1.4 会话状态归谁：三种答案，三种失败形态

「这次调用属于哪次会话」这个问题，三个协议给了三种答案，每个答案对应一种典型失败。

**答案一：服务端记，客户端带 id。** ACP 的做法。`session/new` 返回一个 session id，之后每次 `prompt` 都带上它。失败形态：客户端重启、代理重连，服务端那边这个 session 的内存状态还在，但客户端忘了自己有哪些 session——两边对不上，孤儿 session 堆积。

**答案二：客户端传，服务端无状态。** A2A 的做法。`Task` 有 `id` 和 `contextId`，`contextId` 用来把多次调用归到同一个上下文。失败形态：`contextId` 由客户端生成，服务端只当字符串存；如果客户端生成规则变了（或者中间经过一个不保留上下文的代理），同一个逻辑会话就被切成两半。

**答案三：根本不带。** MCP 的基本形态。stdio 传输下一个进程一条连接，连接在就是同一个会话。失败形态：连接断了上下文就没了，所以 MCP 的多步交互要靠 client 自己把历史拼回去；`resources` 和 `prompts` 这两个原语的存在，就是为了缓解这个——让服务端把「上下文」打包成可寻址的对象，客户端只传 URI。

这三种没有优劣，只有适用面。选哪种，等于选「这次调用的状态由谁负责」。

### 1.5 协议只管信封，不管语义

这是所有协议类设计的共同软肋，也是最容易被「我们上了 MCP 所以我们标准化了」这句话掩盖掉的部分。

信封层管的是：字段叫什么、类型对不对、错误码在哪个区间、id 怎么配对。这些机器能查。

语义层管的是：`path` 这个参数是相对于工作目录还是绝对路径？返回的 `text` 是自然语言摘要还是原始内容？`isError` 为 true 的时候，出错的工具**有没有已经产生了副作用**？这些机器查不了。

举个具体的：MCP 的 `tools/call` 返回 `isError: true`，在 MCP 层面这只是一个字段。但在业务层面它至少有三档含义——参数非法（没副作用）、调用失败（可能副作用了一半）、执行成功但结果被下游拒收（有完整副作用）。协议把这三档压成了同一个布尔值。

所以我们自己的结论是：**上了协议不等于语义对齐了**。跨系统调用里剩下的那部分错位，协议解决不了，只能靠双方对契约的约定，而约定的载体不是 spec，是文档和测试。

### 1.6 版本兼容：两端不同步会怎样

协议升级是常态，不同步也是常态。看三个协议各自在版本这件事上的处理：

- **MCP** 有明确的 `protocolVersion` 协商：客户端在 `initialize` 里报版本，双方取「共同支持的最高版本」。这是三个协议里做得最正规的。
- **A2A** 的 AgentCard 里有个 `version` 字段，但那是 **agent 的版本**，不是协议的版本。A2A 的协议版本是靠 JSON-RPC 方法名本身表达的。
- **ACP** 的 `initialize` 传一个 int 类型的 `protocolVersion`。

我们这三种实现，各自踩到了版本处理的不同侧面：

- MCP 的 stdio 客户端在 `initialize` 里把 `protocolVersion` 写死成 `2025-06-18`，然后**不等回包**就把 `initialized` 置为 true——源码注释写得很直白：等 `tools/list` 的回复再说。也就是说服务端回一个不兼容的版本，我们不会发现。
- A2A 那边，AgentCard 的 `version` 默认值是 `"0.1.0"`，我们从来不拿它跟客户端期望的版本做比较。
- ACP 那边，`AgentServerACP.initialize` 把传进来的 `protocolVersion` **原样回显**——客户端说 1，我们回 1，等于没有协商。

三个都不对，但错法不同：第一个是**乐观假设**（不回读就当成功），第二个是**根本没做**，第三个是**假装做了**。这三种在真实升级里分别会表现为「静默错配」「版本错配但没人拦」「看起来兼容其实没验证」。

---

## 二、方案：现在有哪几条路

这一节我们看四篇论文。每一篇的机制、它给的数字、以及**必须照实说的地方**都摊开写。凡是论文自身数据对不上的地方，我们把复算的算式也写出来。

### 2.1 路线一：分阶段叠加，从工具到市场（arXiv:2505.02279）

**机制。** 这是一篇综述，梳理了四个协议（MCP、ACP、A2A、ANP），并给出一条 phased adoption roadmap。核心判断是：协议不是四选一，而是按「风险递增、可控性递减」的顺序分层叠加——先解决「我的 agent 能用什么」（MCP），再解决「我的 agent 能找谁」（A2A），最后解决「陌生 agent 凭什么相信我」（ANP）。论文把每个协议都按「架构 / 发现机制 / 身份认证 / 消息格式 / 核心组件 / 传输层 / 会话支持 / 目标范围 / 主要用例 / 优点 / 局限」十一列对齐（Table 7），并给每个协议配了一张按生命周期分阶段的威胁表（MCP 三阶段、ACP 四阶段、ANP 四阶段）。

**论文给的数字。** 这篇是综述，它自己的「实验结果」其实是工程落地层面的对比分析，不是测量。**迁移成本量级它一个也没给**——第 9 节只给了三条定性理由（protocol maturity、integration complexity、domain-specific use cases）。我们最初那版中文摘要曾据此补出一组排期（MCP 适配 1 个 sprint、ACP 集成 2-3 个 sprint、A2A 涉及能力建模 4-6 周、ANP 涉及 DID 治理跨季度规划），**那几个数字在 PDF 里查无出处**；这篇摘要后来已按 PDF 重写，文末「教训」一节点名了这件事。

**但这篇有三处必须照实说：**

> 1. **论文自己前后打架的路线图顺序。** 摘要和第 9 节给出的是 MCP → ACP → A2A → ANP（9.1 是 MCP、9.2 是 ACP、9.3 是 A2A、9.4 是 ANP），第 10 节结论也是这个顺序；但**第 2 节末尾写的是 "A phased adoption roadmap sequences MCP, A2A, ACP, and ANP"**。同一篇论文给了两个顺序。读者按哪个排部署都会踩坑——这是论文自身的数据不一致，不是我们抄错。
> 2. **路线图没有任何量化迁移成本。** 第 9 节只给了定性理由（protocol maturity、integration complexity、domain-specific use cases），全文**没有** sprint 数、没有人日、没有周数（"sprint" 全文 0 命中）。那组排期数字只能算我们自己的假设，不能当论文结论用。
> 3. **协议年份要按 Table 2 读。** 论文 Table 2（协议演进时间线）把 **MCP、ANP、ACP 都记在 2024 年**，**A2A 记在 2025 年**，参考文献 [11][12] 也都是 2024。Table 2 只给到年份，**没有月份**——「MCP 是 2024-11、A2A 是 2025-04」这种月份级说法来自仓外资料，不是论文的内容。我们最初那版中文摘要把 ANP 写成了 2025；这篇摘要后来已按 PDF 重写，时间线现在写的是「MCP / ANP / ACP (2024) → A2A (2025)」，与 Table 2 一致。

**能解决什么 / 代价是什么。** 它把「选型」问题变成了「分层」问题，这是它最大的工程价值。但它是**定性**的：论文**没有局限清单**——它本身就是定性的，第 9 节只给了三条定性理由，全文没有 sprint 数、人日或周数，也没有任何量化迁移成本模型。你拿它做决策依据可以，拿它做排期依据不行。

### 2.2 路线二：双协议栈，MCP 管 tool、A2A 管 agent（arXiv:2506.01804）

**机制。** Samsung SDS 的这篇是方法论 + 案例研究。它把两个协议按**分工**切开：论文的原话是「MCP focuses on enabling agents to interact effectively with external tools, A2A facilitates collaboration among agents」，并强调「they serve complementary roles」——两个协议各自独立，但互补。架构上是分层的：用户接口层、agent 管理层、核心协议层、工具集成层、安全与认证层。案例是 LangGraph + LangChain 搭的**股票信息系统**，四个 agent（价格查询、新闻采集、公司信息、财务数据）加一个分析引擎。

**论文给的数字。** 论文给了 Table 2（MCP / A2A / 通用 API 的十一个维度对照），以及一组来自二手引用的收益数据：用 ADK 能把 agent 开发时间减少最多 60%；用 LangGraph 能把代码量减少 70% 以上；MCP 规范称工具集成时间平均减少 65%；协作型 agent 系统的解题能力平均是单 agent 的三倍以上。

**但这篇有三处必须照实说：**

> 1. **论文里没有「7 步实施方法论」，也没有那些人和百分比。** 我们最初那版中文摘要把论文第 3 节拆成了 7 步（Capability Modeling / Tool Wrapping / Protocol Selection / Discovery / Authentication / Task Delegation / Result Aggregation），并给出每一步的人日（2 / 3 / 0.5 / 1 / 2 / 1.5 / 1）、总计约 11 人日、节省约 60% 工作量、200 次随机调用下路由正确率 100%、100 个差旅审批场景端到端完成率 94%。**PDF 里没有「7 步」这个提法，没有任何人日，没有路由正确率实验，也没有差旅审批这个案例**——论文唯一的案例是股票信息系统，四个工具模块是 stock_data、web_scraper、financial_data、analysis_engine。复算一下那版摘要自己给的 7 步人日：2+3+0.5+1+2+1.5+1 = 11，这个加法对得上；问题在于**这 11 个人日不是论文里的数**。这篇摘要后来已按 PDF 重写，页首「核心」一节写明「论文**没有「7 步实施方法论」这个提法**，也**没有任何人日估算**」，文末「教训」一节点名了早期那版的 7 步与人日表。
> 2. **论文的架构是 5 层，不是 3 层。** 第 3 节 A 小节列的是五层：User Interface / Agent Management / Core Protocol / Tool Integration / Security and Authentication；第 4 节 B 小节的案例也复用同一套五层。我们最初那版摘要画的那张三层图（用户入口 / 智能体协作 / 工具调用）是对 Figure 1 概念图的重画，跟论文正文编号的分层对不上。这篇摘要后来已按 PDF 重写，分层那一节现在直接写「这是论文的实施架构总纲（**不是 3 层**）」。
> 3. **论文自己一个对照实验都没做，所有量化结论都是二手引用。** 「减少 60% 开发时间」引的是 Pajo P. 的一篇 ResearchGate 文章，「减少 70% 代码量」引的是 Salimbeni 的一篇 Medium 博客，「减少 65% 工具集成时间」引的是 MCP 规范本身，「解题能力三倍以上」还是 Pajo P.。论文自列的局限里写着 "the study's analysis of security and privacy aspects was insufficient"。所以「双协议栈更完整」这个结论是**论证**出来的，不是**测**出来的——这是方法论论文的固有属性，但引用时不能当实测数据用。

**能解决什么 / 代价是什么。** 它回答的是「我该用 MCP 还是 A2A」——答案是两个都用，但分清什么时候用哪个。这个答案本身是对的，也是我们这篇文章标题的由来。代价是：它把协议边界讲成了**一个管工具连通、一个管 agent 间协作**（论文自己用的词是 complementary roles），而这个二分在实际系统里会漏掉「agent 调 agent 的工具」这一类真实拓扑。

### 2.3 路线三：给 A2A 加一层信任（arXiv:2508.01332）

**机制。** 清华的这篇指出 A2A 的三个安全缺口：身份框架碎片化（跨厂商 agent 的身份互不认）、通信信道不安全（数据截获 / 命令注入 / 工作流破坏）、对 Byzantine agent 缺乏防御。方案是 BlockA2A，三根支柱：去中心化标识（DID）做跨域身份、链上锚定的账本做不可篡改审计、智能合约做上下文感知的访问控制。上面再叠一个防御编排引擎（DOE），包含三个算法：按信誉阈值标记 Byzantine agent（Algorithm 1）、发现提示词被篡改就停执行（Algorithm 2）、实时撤销权限（Algorithm 3）。论文最后给了一个针对 Google A2A 的落地实例：把 A2A 的 agent 标识映射成 DID、把 AgentCard 的 skills 填进 DID 文档的 capabilities、把 `message/send` 转成带签名和哈希的链上交易。

**论文给的数字。** 论文自列的是「sub-second overhead」，并给了 Table 2 的分项操作成本。我把这张表复算了一遍，按链上链下分开看：

- 链上最贵的三项：状态转移 **64.0 ms**、任务初始化 35.0 ms、数据锚定 34.9 ms；再往下是 DID 注册的链上哈希锚定 27.9 ms、ACC token 签发 26.5 ms。多签与公钥聚合 45.4 ms 论文标的操作类型是**链上 + 链下**（On&Off chain），不计入纯链上那一列。
- 链下最贵的四项：签名验证 13.0 ms、DID 文档存储 7.5 ms、token 校验 7.0 ms、DID 文档取回 2.3 ms；最便宜的是签名生成 0.2 ms。

最大值 64.0 ms 落在摘要承诺的 "sub-second" 里，比例是 64.0 ms ÷ 1000 ms = 6.4%，离 1 秒还有 15 倍以上的余量。实验条件是 2.60 GHz x86_64 Linux + Hardhat testnet + IPFS Kubo，每项跑 10 次取平均；链上/链下分开标了操作类型。论文还说链下存储承担了 92% 以上的负载数据，链上只留元数据哈希。

**但这篇有两处必须照实说：**

> 1. **我们最初那版中文译文的「摘要」和那张检测延迟表，不是这篇论文的。** 旧版译文里逐字引了一段摘要，说 BlockA2A 用「5 detection rules（output length、echo attack、repetition ratio、error flooding、structural anomalies）」，在 AutoGen / CrewAI / LangGraph / MetaGPT / AgentScope 五个框架上做对抗实验，中位 2-3 步检出、漏报率 0%、误报率 < 1%、每步 50-100 ms 开销，还给了一张逐框架逐场景的表（AutoGen/Echo 检出 2.1 步、漏报 0%、误报 0.4%、80 ms/步……）。**PDF 的真实摘要讲的是 DID + 链上账本 + 智能合约三根支柱**，DOE 的三项能力是 Byzantine agent flagging、reactive execution halting、instant permission revocation，全文唯一的量化承诺就是 "sub-second overhead"。这篇论文里**没有那 5 条规则，没有五个框架的对照实验，没有漏报率，也没有误报率**。旧版那段引文与 PDF 的第 1 页摘要逐字对不上。这篇译文后来已按 PDF 整篇重写：页首「译者按」写明旧版描述的是另一篇论文（署名 Oregon State / Cisco Research 的那套设定），文末还有一张「译注 A：与上一版译文的差异清单」逐条对照。
> 2. **论文的「防御有效性」是定性论证，不是检测率实验。** 第 6.1 节是一张四列的定性对照表：威胁类别 → 具体攻击 → 技术机制 → DOE 防御策略。论文的检测逻辑是**信誉分低于阈值就标记**（Algorithm 1），而信誉分来自带衰减因子的贝叶斯建模（历史成功率、共识参与度、合约遵守情况），不是逐条规则匹配。把这两件事当成「5 条规则、0% 漏报」来理解，会把论文的贡献说小很多——它做的其实是「用链上账本给行为检测兜底」，而不是「发明了 5 条检测规则」。

**能解决什么 / 代价是什么。** 它证明的是：**A2A 的能力描述层足够，但信任层缺一块**。AgentCard 说了「我能做什么」，没说「你怎么验证我是谁、我做过什么」。代价是整条链都得落到链上或 IPFS 上——64 ms 的状态转移在一次请求里不算什么，但在一次任务几十次状态转移、几百个 agent 的规模上，账本就是瓶颈。论文自己也承认智能合约层成本最高，只是说「发生在少数关键信任点上」。

### 2.4 路线四：把协调从请求-响应换成发布订阅（arXiv:2602.08009）

**机制。** 这篇把多 agent 协调类比为动态自组网（dynamic ad-hoc networking）：节点可能随时进出、可能行为异常，而协调必须自适应、可扩展、鲁棒。方案是 RAPS——以分布式发布订阅为底座（agent 用 Subscriber 声明 intent，Publisher 发消息，Broker 按内容匹配路由），再叠两个覆盖层：Reactive Subscription（运行时动态细化 intent）和 Bayesian Reputation（每个 agent 内置 watchdog，对邻居做贝叶斯推断，输出 [0,1] 区间的信誉分）。

**论文给的数字。** 五个 benchmark（MMLU、GSM8K、SVAMP、AQuA、HumanEval）上的平均准确率 **90.0%**，比最好的基线 G-Designer（88.0%）高 2.0 个点，比单 agent 基线 Vanilla IO（81.0%）高 9.0 个点。消融表：去掉 Reactive Subscription，MMLU 从 88.2 掉到 85.6（−2.6）；去掉 Bayesian Reputation 掉到 86.9（−1.3）；两个都去掉掉到 83.7（−4.5）。注意 2.6 + 1.3 = 3.9 < 4.5，两个覆盖层去掉造成的损失比分别去掉之和还大——它们不是简单叠加，是耦合的。另一个实验把 agent 池从「精心配角」换成「泛化角色」：G-Designer 从 91.0 掉到 81.5（−9.5），RAPS 从 91.5 掉到 90.2（−1.3）。所有对比方法统一用 GPT-4o-mini 作骨干。

**但这篇有三处必须照实说：**

> 1. **标题就不一样。** 论文的原标题是 "Towards Adaptive, Scalable, and Robust Coordination of LLM Agents: A Dynamic Ad-Hoc Networking Perspective"——RAPS 是方法名，不是论文标题。
> 2. **「100+ agent 不掉性能」在论文里没有对应实验。** 扩展性实验（Figure 3）把 agent 数量扫的是 **3 / 5 / 10 / 20**。引言只定性地说集中式调度是单点故障的放大器："this centralized dependency also imposes a severe bottleneck on scalability, as the decision space for the meta-controller expands combinatorially as the agent population increases."——**论文全文没有给出任何 agent 数量级数字**（"100" 0 命中，"centralized scheduler" 0 命中）。把它写成实验结论就跨了一步。
> 3. **「注入 10–20% Byzantine 后完成率仅降 5–8%」这句的算式对不上。** 论文的 Table 2 是 MMLU **准确率**（不是「任务完成率」），列是 5T0A / 4T1A / 3T2A / 2T3A / 5T5A。RAPS 的准确率依次是 88.2 / 87.6 / 84.3 / 83.0 / 86.3。以 5T0A = 88.2 为基准复算：4T1A 掉 88.2 − 87.6 = **0.6** 点（对抗占比 20%）；3T2A 掉 88.2 − 84.3 = **3.9** 点（40%）；2T3A 掉 88.2 − 83.0 = **5.2** 点（60%）。所谓「5–8%」只在 60% 对抗这一格勉强成立；20% 对抗时实际只掉 0.6 点，比笔记给的下限低一个量级。而且 5T5A 那一列的 86.3 **比** 2T3A 的 83.0 还高——对应的 agent 池规模不同（10 个 vs 5 个），可 Table 1 的表注却写着「除单智能体模型外，所有方法都使用配置完全相同的五个 agent」。这是论文自己的口径不一致。

（另外还有一处小的：Algorithm 1 第 33 行过滤候选订阅者的条件写的是「保留期望信誉 E[P] 低于阈值 τ_rep 的那些」，而正文明确说 broker 是 reliability-aware、信息流要「steered away from untrusted hosts」，消融实验也说 BR 的作用是 "filtering out low-quality reasoning signals"。按正文应该是保留信誉**高于**阈值的。论文的**伪代码与实现说明一致地**用「低于阈值 = 可靠」——Implementation Details 里写着 τ_rep = 0.7，"only peers with a reputation expectation below this threshold are considered reliable for communication"——与叙述层相反。这不是伪代码单行写反，而是全篇沿用的同一个方向约定。）

**能解决什么 / 代价是什么。** 它给出的是第四条路：**不要把 agent 之间的协作做成请求-响应，做成发布订阅**。这样 agent 的加入/退出不需要重新编排路由，路由由内容匹配决定。代价是：消息复杂度从 O(N) 变成 O(N²) 的全广播降到语义组播，但**可解释性**掉得很厉害——一次任务为什么由这个 agent 来做，在 pub/sub 里没有直接答案，只能靠 Broker 的匹配日志回溯。而且这套东西跟协议是正交的：它不替代 MCP 或 A2A，它决定的是 agent 之间「怎么找到对方」。

### 2.5 四条路放在一起看

把四条路线按「它们各自回答了哪个问题」排一下，会发现它们**根本不冲突**：

| 路线 | 回答的问题 | 层次 |
|---|---|---|
| 分阶段叠加（2505.02279） | 我该按什么顺序引入协议 | 治理层 |
| 双协议栈（2506.01804） | MCP 和 A2A 的职责边界在哪 | 协议层 |
| 链上信任层（2508.01332） | 跨组织时凭什么相信对方 | 信任层 |
| 发布订阅 + 信誉（2602.08009） | agent 之间怎么找到对方、怎么隔离坏的 | 协调层 |

真正有冲突的只有第一和第二条：2505.02279 把 ACP 放在 MCP 和 A2A 之间（REST + MIME multipart 的 agent↔agent 消息），2506.01804 则干脆没有 ACP 这个位置（只有 MCP 和 A2A）。这不是谁对谁错，是两个不同的协议生态在 2025 年中的不同切片。**如果你的系统同时要接这两拨生态，你需要的不是二选一，而是知道自己站在哪一格。**

---

## 三、关键设计考量

这一节是全文重心。每个小节是一个具体的设计判断，以及我们为什么这么判。

### 3.1 边界该按什么划：接收方、数据形态，还是生命周期

划边界有三种常见切法：

- **按接收方**：对方是工具、是 agent、还是客户端。
- **按数据形态**：对方传的是结构化 schema，还是富媒体 part。
- **按生命周期**：一次调用、一个任务，还是一个会话。

我们选的是：**主要按接收方划，用生命周期做二级划分。**

理由是接收方决定了一件最关键的事——**对方能不能替你做决定**。工具不替你做决定，它只是执行；agent 会替你做决定（决定怎么拆任务、要不要澄清）；客户端是人机交互的另一端，它要能打断你。把这三类混在一层里，你的协议就必须同时承担执行、协商和交互三种语义。

生命周期作为二级划分，因为它是接收方划分的**结果**而不是前提：对方是 agent，那次交互自然长成一个 task；对方是客户端，那次交互自然长成一个 session。你不需要额外规定「A2A 必须有 task」，只要规定「A2A 的接收方是 agent」，task 就自然出现了。

**代价**：按接收方划，会在「agent 调另一个 agent 的工具」这种拓扑里产生歧义——从上面看是 agent 对 agent，从下面看是 tool 调用。我们现在的做法是在这种情况下按「谁是发起方」来判：发起方是 agent 且对方也是 agent，走 A2A；发起方是 agent 但对方是工具，走 MCP。这是启发式的，不是原理性的，遇到「agent 代理另一个 agent 调工具」就会摇摆。

### 3.2 抽象层放在哪一层：标记接口不是抽象层

**抽象层的位置 = 你要吸收的变化的轴数。**

MCP 侧的变化轴是「传输」——stdio、SSE、WebSocket、原始 TCP socket 四种，而且以后还会有 Streamable HTTP。所以抽象层应该放在**传输之下**：一个 `McpTransport` 接口，带 `connect()` / `listTools()` / `callTool()` / `close()` 四个方法，McpManager 只认这个接口。

我们放错了一点点。看这个文件：

```java
/**
 * Marker interface for any MCP transport. prior round has stdio and SSE; future rounds can add
 * Streamable HTTP, WebSocket, etc. without touching the rest of the framework.
 */
public interface McpProtocol {
    // intentionally empty — exists so callers can pin a "transport" type if they want.
}
```

它叫「抽象层」，实际上是一个**空标记接口**——没有任何方法。更要命的是，四个传输里只有 `WebSocketMcpClient` 和 `SocketMcpClient` 实现了它，`StdioMcpClient` 和 `SseMcpClient` 都没实现。所以它连「统一类型」的作用都没起到：McpManager 里只能写成一个 switch，按具体类型分别 new：

```java
    private List<Tool> startServer(String name, String type, Map<String, Object> cfg) throws Exception {
        return switch (type) {
            case "sse"    -> startSse(cfg);
            case "socket" -> startSocket(cfg);
            case "ws"     -> startWebSocket(cfg);
            default       -> startStdio(cfg);
        };
    }
```

这不是「抽象层放错层」，是「抽象层不存在」。代价是实打实的：**每个传输各自重复了一遍「把远端工具描述变成引擎里的 `Tool`」的映射逻辑**——取 `name`、取 `description`、把 `inputSchema` 转成 Jackson 的 `Map`、拼一个带 `mcp__<server>__` 前缀的名字、造一个调用闭包。四份几乎一样的代码，四份独立的 bug 面。

**更深一层的代价**：因为没有统一接口，`McpManager` 的四种 `startXxx` 方法返回的是 `List<Tool>` 而不是协议层的对象，所以「这个工具是从哪来的」这个信息在类型上就丢了，只能靠名字前缀 `mcp__` 反推。

### 3.3 一个能力同时暴露给 MCP 和 A2A，要写几遍

答案是：**两遍，而且第二遍不是「翻译」，是「重写」。**

同一段业务逻辑，要变成 MCP 的形态，得提供：一个工具名、一份 JSON Schema（参数类型、必填、取值范围）、一个执行闭包、一个错误表达方式（`ToolResult.error` 还是 `isError` 字段）。

要变成 A2A 的形态，得提供：一个 `Function<Message, Artifact>`——输入是一段消息（里面塞的是 `Part`），输出是一个 `Artifact`（里面塞的是命名 + 内容）。A2A 这条路**没有 schema 的位置**：`Artifact` 就是几段文本或一个 JSON，没有参数契约、没有必填校验、没有类型检查。

所以「写一遍」的代价不是重复代码行数，而是**契约重复**：两个 schema 校验器、两种错误语义、两份边界测试。而且它们会**漂移**——改了 MCP 那边的参数名，A2A 那边的 JSON 里还是老名字，而两边都不会报错。

我们仓里有一个 `McpA2aBridge` 试图解决这个问题，但它解决的是**消息级**的映射，不是**能力级**的：

```java
    public A2aMessage toA2aMessage(McpToolCall call) {
        Objects.requireNonNull(call, "call");
        Map<String, Object> header = new HashMap<>();
        header.put("type", "text");
        header.put("content", "tool:" + call.name());
        var parts = new java.util.ArrayList<Map<String, Object>>();
        parts.add(header);
        for (var e : call.args().entrySet()) {
            Map<String, Object> part = new HashMap<>();
            part.put("type", "data");
            Map<String, Object> data = new HashMap<>();
            data.put("name", e.getKey());
            data.put("value", String.valueOf(e.getValue()));
            part.put("content", data);
            parts.add(part);
        }
        return new A2aMessage("user", parts);
    }
```

看这个映射：工具名变成一段 `tool:` 前缀的文本，参数变成一串 `data` part，每个参数的值被 `String.valueOf` **拍平成字符串**。这是一次语义降级——JSON Schema 里的整数、布尔、嵌套对象，在这里全成了字符串，对端要自己猜类型。而且这个类的定位自己也写清楚了：「they don't talk to the network, they just transform one record into another」，加上「Higher-level dispatch is the caller's responsibility」。

**结论**：如果一个能力真要同时经 MCP 和 A2A 暴露，正确的做法是让两个协议各自只做**信封**，把业务逻辑抽到一个跟协议无关的中间层，MCP 和 A2A 各自只写「中间层结果 → 协议形态」这一小段适配。我们现在还没有这个中间层。

### 3.4 会话状态该由谁持有

回到 1.4 节那三种答案，我们的设计判断是：**状态归服务端，但状态的内容由协议显式定义**。

为什么不是「服务端记、客户端带 id」就完事？因为还差一句：**客户端要能知道服务端记了什么**。ACP 的做法是 `session/new` 返回 id、`session/load` 能把会话捞回来（我们 `AgentServerACP.loadSession` 就是这么做的：先从 checkpointer 读快照，校验 `cwd` 一致，再重放历史）。A2A 的做法是 `tasks/get` 按 id 取回任务（我们 `A2AServer.handleTasksGet` 就是 `tasks.get(id)`）。

我们现在的 A2A 实现有一个明确的缺口：`A2AServer` 把任务放在一个内存 `ConcurrentHashMap` 里，进程一重启全没了。AgentCard 里声明了 `stateTransitionHistory: true`，但那个能力说的是「状态变更历史可追溯」，不等于「状态持久化」。

所以设计判断是：**状态归服务端 + 协议提供取回语义 + 存储是实现细节但必须明确声明**。A2A 规范允许服务端声明 `stateTransitionHistory`，ACP 规范用 `session/load` 明确要求可恢复——但两个协议都没说「你的状态存在内存里还是磁盘上」。这是协议不管、必须自己写进文档的那一类约定。

### 3.5 协议解决不了的三件事：认证、错误语义、幂等

这三个是所有跨系统调用都会撞上的，而**没有一份协议把它们管完**。

**认证。** 我们三个模块的做法完全不同：

- MCP：有完整的 OAuth 2.0 + PKCE 流程。`McpOAuthFlow` 走授权码 + PKCE，`OAuthCallbackServer` 起本地回调端口收 code，`McpAuthOrchestrator` 负责读 `mcp.json` 里的 auth 段、编排 dance、把 token 落盘，`AuthRateLimiter` 做重试冷却。
- A2A：**只声明，不实现**。`AgentCard.Authentication` 有个 `schemes` 字段（`List<String>`），默认值是 `Authentication.open()`，也就是空列表 = 不需要认证。客户端 `A2AClient` 不加任何认证 header，服务端 `A2AHttpTransport` 也不校验任何东西。
- ACP：**完全没有**。`Client` 接口只有两个方法：`sessionUpdate` 推送、`requestPermission` 请求授权。

三份规范里，只有 MCP 把认证写进了协议的核心流程；A2A 把它降级成「卡片上声明一下你支持什么」，实现与否全看双方；ACP 因为是本地 IDE 场景，干脆假定信道可信。

**错误语义。** JSON-RPC 的 error code 是**传输级**的：-32700 解析错、-32600 请求非法、-32601 方法找不到、-32602 参数非法、-32603 内部错。三个协议都原样用这套码（A2A 的 `JsonRpcSupport.Codes`、MCP 的 `JsonRpc.JsonRpc`、我们自己的 `RpcErrorCodes` 各抄一份）。但业务级的错误——「这个文件不存在」和「这个路径没有权限」——都得自己塞进 message 字符串里，因为 JSON-RPC 没有给业务码留位置。

**幂等。** 三个协议都没有 idempotency key 的概念。任务取消、工具调用重试、消息重发，都需要应用层自己去保证幂等。我们的 MCP stdio 客户端在 `send` 里会循环读行、跳过 id 不匹配的响应——这解决了「响应错配」，没解决「请求重复执行」。

**这三件事的共同点**：它们都是**横切关注点**（cross-cutting concern）。协议信封管不了它们，因为它们横跨所有协议。这就是为什么「上了协议」和「系统能安全跑起来」之间还有距离。

### 3.6 版本号该绑在哪一层

我们在 1.6 节说了三个协议各自的版本处理都不对。设计判断是：**协议版本和实现版本必须是两个独立的字段，而且都要在握手时回显**。

- **协议版本**回答「我们的信封格式一样吗」。MCP 有 `protocolVersion`，ACP 有 `initialize` 的 int 参数，A2A 没有（靠方法名表达）。缺了就补。
- **实现版本**回答「你提供的这版能力都一样吗」。A2A 的 AgentCard 有 `version`，ACP 的 `Capabilities.Implementation` 有 `version` 和 `title`，MCP 的 `initialize` 里客户端报了 `clientInfo.version`。

现在的三个具体缺陷：

1. **MCP stdio 侧不回读版本。** `connect()` 发出 `initialize` 之后直接置 `initialized = true`，不等回包。服务端回一个我们不支持的版本，我们会拿着错误的假设去调 `tools/list`。
2. **A2A 侧不比较版本。** AgentCard 的 `version` 我们读了、用在 `A2aCommandHelper` 里挑 RPC 路径，但从不跟客户端期望的版本做兼容性判断。
3. **ACP 侧原样回显。** `AgentServerACP.initialize` 把传进来的 `protocolVersion` 直接放进 `Responses.InitializeResponse`，等于客户端说几就是几。

第 3 条最危险，因为它**看起来**做了协商。版本协商的最低要求是：声明一个我支持的版本区间，收到不在区间内的版本就明确拒绝，而不是照单全收。

### 3.7 「类存在」和「生产在跑」是两种状态

这是这篇最想传达的一条工程纪律。

一个类在 `src/main` 下、编译通过、测试有覆盖、甚至被文档引用过——这些都只说明**它存在**。它**在生产路径上**要满足三个条件：

1. **有构造点。** 有人真的 `new` 了它，或者调了它的 `builder()` / `of*(...)`。只被 import、只出现在方法签名里、只被反射按名字找，都不算。
2. **在可达路径上。** 从入口（`Main` / `DaemonRunner`）出发，沿类名引用做传递闭包，这个类得在闭包里。
3. **不是被注释掉的死代码。** 「源码里写了但那段永远走不到」是最隐蔽的一种。

我们这次用这个方法逐个判定，得到的结论是：

| 类 | 有构造点 | 在可达闭包里 | 判定 |
|---|---|---|---|
| `McpManager` | 有（`aethercode-cli` 的 `Main`） | 是 | **在跑** |
| `McpOAuthFlow` / `McpAuthOrchestrator` | 有（`McpAuthCommand`） | 是 | **在跑** |
| `A2AClient` | 有（`A2aCommand`） | 是 | **在跑**（客户端） |
| `A2AServer` / `A2AHttpTransport` | 有（`aethercode-a2a` 的 `Main`） | 是（仅本模块入口） | **在跑，但是演示** |
| `AgentServerACP` | 有（`TestAgentFactory`、`examples/DemoAgent`） | 是（仅本模块入口） | **在跑，但是桩** |
| `McpA2aBridge` | **无**（只有自己的单测） | 否 | **不在跑** |
| `McpPrompts` / `McpRegistry` / `McpToolCache` / `McpHealthCheck` | **无**（只有单测 / evals） | 否 | **不在跑** |
| `AgentCardDiscovery` | **无**（只有单测） | 否 | **不在跑** |
| `DeepAgentA2AHandler` | **无**（只有本模块单测） | 否 | **不在跑** |

这个方法的成本很低（一个脚本，剥注释只认构造点），收益是：**它能把你从「这个功能有吗」的错误对话里拉出来**。很多次争论到最后其实是在问「类在不在」，而真正该问的是「它能不能被一个真实用户触发」。

### 3.8 桥接模块的三种失败形态

3.7 的方法用在一个更具体的地方：**桥接**。

我们有两个桥接模块：

- `aethercode-bridge`：主源码 12 个类（另有 4 个测试文件），管的是 agent 群之间的协作——`SwarmCoordinator`、跨 agent 的共享黑板（`Blackboard` 接口 + `InMemoryBlackboard` / `SqliteBlackboard`）、把 agent 派到 tmux / iTerm2 终端的后端（`TmuxBackend`、`ITerm2Backend`），以及一套握手认证（`BridgeAuth`：客户端发 `hello` 带 `session_token`，服务端回一个随机 nonce，客户端算 `sha256(token + ":" + nonce)` 回 `auth`，nonce 单次有效）。
- `aethercode-a2a-deepagent-bridge`：只有 1 个类，`DeepAgentA2AHandler`，看起来是让 DeepAgent 能被 A2A 调用。

桥接模块有**三种**不同的失败形态，我们这两个模块正好落在后两种上：

**第一种：模块没人依赖。** 构建图上那条边根本不存在——没有任何模块在 pom 里声明它。这是**编译期连接缺失**。我们这两个模块里暂时没有实例，但它是这一类里最好认的一种。

**第二种：被依赖了，但依赖方只在自己的测试里引用它。** `aethercode-evals` 的 pom 里确实声明了 `org.aethercode:aethercode-bridge` 的 `<dependency>`——但**Maven 的依赖声明不等于代码引用**。在 **Java 侧**，真正 import `org.aethercode.bridge` 的只有 `aethercode-evals` 自己的测试类 `SdkBridgeInterfaceTest`（引 `Blackboard` / `InMemoryBlackboard` / `ReconnectStrategy`）；`aethercode-evals` 的 `src/main` 下**一处 import 都没有**。所以构建图上那条边是通的，代码图上那条边**只在测试里通**。`BridgeAuth` 那套挑战应答、`SqliteBlackboard` 的持久化、`TmuxBackend` 的终端派发，全都停在「类存在」这一级。⇒ ★ **而这里有一个「只按 Java 搜就漏掉」的坑**：**这个模块并不是零生产调用方** —— 消费者长在 Maven 仓之外：IntelliJ 插件（`idea-plugin`，Gradle + Kotlin）的 `RemoteAgentService` import 了 `org.aethercode.bridge.BridgeClient`，在 `ensureConnected()` 里构造它；插件的 `plugin.xml` 注册了「Connect to Remote AetherCode Agent…」这个 action，`actionPerformed` 直接调 `ensureConnected()` ⇒ **只搜 Java 模块，这一格会被错判成「没有生产调用方」**。

**第三种：模块被依赖了，但类没人用。** `aethercode-a2a-deepagent-bridge` **是** `aethercode-cli` 的构建依赖。但全仓搜下来，除了它自己的单元测试，没有任何地方 import 或构造 `DeepAgentA2AHandler`——CLI 的源码里一次都没提到过它。这是**运行期连接缺失**：构建图上那条边是通的，代码图上那条边是断的。

后两种比第一种更难发现，因为编译会过、依赖树里看得到、IDE 里点进去也有代码。它们只会在有人真的去调那个能力的时候才暴露。

三种形态归类不同，**生产可达性的结论却不一样**：`aethercode-a2a-deepagent-bridge` 真的不在生产路径上；而 `aethercode-bridge` **有一个生产消费者**（IntelliJ 插件那个）⇒ 它实际落在「只有一条腿」的形状上：**插件那条腿是通的，引擎那条腿仍然断着**（守护进程不 import 它，`aethercode-evals` 的 `src/main` 也不 import 它）。

---

## 四、AetherCode 的实现

先看全局。这是我们在 `aethercode` 目录下三个协议模块 + 公共协议模块 + 两个桥接模块的实际连接关系。实线是**代码级**连接（有构造点），虚线是**仅构建级**连接（模块在依赖树里但没有代码引用）：

```mermaid
graph TD;
  CLI["aethercode-cli 的 Main"] -->|"new McpManager + loadInitial"| MCPM["McpManager"]
  CLI -->|"new A2AClient"| A2AC["A2AClient"]
  CLI -->|"构建依赖，代码未引用"| DAB["aethercode-a2a-deepagent-bridge"]
  DR["DaemonRunner"] -->|"new HttpJsonRpcServer"| HTTP["HttpJsonRpcServer"]
  DR -->|"new AetherCodeMethods"| ACM["AetherCodeMethods"]
  A2AM["aethercode-a2a 的 Main"] -->|"echoHandler"| A2AS["A2AServer"]
  A2AS -->|"new"| A2AT["A2AHttpTransport"]
  ACPM["aethercode-acp 的 Main"] -->|"NoopClient"| ACPA["AgentServerACP"]
  ACPM -->|"TestAgentFactory"| TAF["TestAgentFactory"]
  MCPM -->|"按 type 分派"| STDIO["StdioMcpClient"]
  MCPM -->|"按 type 分派"| SSE["SseMcpClient"]
  MCPM -->|"按 type 分派"| WS["WebSocketMcpClient"]
  MCPM -->|"按 type 分派"| SOCK["SocketMcpClient"]
  MCPM -->|"tools/list 转成 Tool"| POOL["引擎工具池"]
  BR["aethercode-bridge"] -.->|"仅 evals 的测试引用"| EVT["（构建图通，代码图只在测试里通）"]
  IDEA["IntelliJ 插件（idea-plugin）"] -->|"new BridgeClient（唯一的生产腿）"| BR
```

### 4.1 三个协议的实际形态对照

这张表是本文的基础，全部来自源码：

| | **MCP** | **A2A** | **ACP** |
|---|---|---|---|
| 模块 | `aethercode-mcp` | `aethercode-a2a` | `aethercode-acp` |
| 主源码类数 | 19 | 14 | 28（该模块没有 `src/test` 目录） |
| 传输 | **四种**：stdio（子进程，逐行 JSON-RPC）、SSE（OkHttp `EventSource`，先 GET 拿 session id 和 POST 端点，再 POST 请求、响应走 SSE 回来）、WebSocket（`HttpClient.newWebSocketBuilder`）、原始 TCP socket。全部是 JSON-RPC 2.0 | **三种**：HTTP `POST /a2a`（同步 JSON-RPC）、HTTP `POST /a2a/stream`（SSE，`message/sendSubscribe`）、`GET /.well-known/agent.json`（AgentCard 发现）。另有同进程逐行 stdio 模式 | **零种**。只有 `Client` 接口；`Main` 挂的是 `NoopClient` |
| 信封类 | `org.aethercode.mcp.JsonRpc`（`Request` / `Notification` / `Response` / `ErrorResponse` / `ErrorData`） | `org.aethercode.a2a.JsonRpcSupport` | **无**。没有 JSON-RPC 编解码器 |
| 核心数据模型 | **没有独立模型类**。工具直接落成引擎的 `org.aethercode.core.tool.Tool`（名字 + 描述 + JSON Schema + 执行闭包） | `AgentCard`（发现契约）、`Task` + `TaskStatus`（任务与状态机）、`Message` + `Part`（消息与分片）、`Artifact`（产出物） | `Capabilities`（握手）、`SessionUpdate`（6 个变体的密封接口）、`SessionConfig`（配置项）、`ContentBlock` / `ContentBlocks`（内容块）、`Responses`（6 个响应记录）、`Client.ToolCallView` |
| 方法数 | 协议面窄：`initialize` / `tools/list` / `tools/call`，另有 `prompts/list`、`resources/list`、`prompts/get`、`resources/read`（但后四个**没在生产路径上**） | `message/send` / `tasks/get` / `tasks/cancel` / `agent/authenticatedExtendedCard`，加流式的 `message/sendSubscribe` | `initialize` / `session/new` / `session/load` / `session/set_mode` / `session/set_config_option` / `session/cancel` / `session/prompt` |
| 认证 | OAuth 2.0 + PKCE，本地回调端口，token 落盘 | **只声明不实现**：AgentCard 的 `Authentication.schemes`，默认 `open()`（空） | **无** |
| 状态持有 | 基本无状态；stdio 一进程一连接 | `Task` 存服务端内存 `ConcurrentHashMap` | session 状态在 checkpointer；`session/load` 可恢复 |
| 在生产路径上 | **是** | **客户端是；服务端只在本模块演示入口** | **否** |

### 4.2 MCP 侧：唯一真正在跑的那一个

MCP 是三个协议里我们唯一敢说「在生产路径上」的。

**接入点。** `aethercode-cli` 的 `Main` 里 `new McpManager()`，然后 `McpManager.loadInitial` 读 `mcp.json`（默认 `.aethercode/mcp.json`，可用 `--mcp-config` 覆盖），把每个服务器拉起来、列出工具、加进引擎的工具池。加进去之前统一加 `mcp:` 前缀：

```java
        for (Tool t : mcp.loadInitial(mcpFile)) {
            if (t.name() != null && t.name().startsWith("mcp:")) {
                pool.add(t);
            } else {
                // The McpServers factory returns tools named
                // "servername__toolname"; the manager
                // preserves that. Add the prefix so the
                // reload handler can find them later.
                pool.add(prefixMcpTool(t));
            }
        }
```

这个前缀是给热重载用的：`DaemonRunner` 里的 MCP reloader 调 `engine.mcpManager().reload(target)`，拿到新的工具列表后调 `AetherCodeEngine.replaceMcpTools` 做原子替换——靠 `mcp:` 前缀认出哪些是 MCP 工具、该被整体换掉。这是「工具池在运行时变」这件事能安全做的关键。

**热重载。** `McpManager.reload` 做的是**差分**：按服务器名对比新旧配置，只有新增/删除/变更的服务器被处理，没变的保留活着的客户端句柄。删除的会 `close()` 掉进程、socket、SSE 连接。单个服务器启动失败不影响别的——错误进 `ReloadResult.errors`，工具池里只是少了那个服务器的工具。

**一个真实的瑕疵，而且我们先前把它写反了方向。** `McpManager` 的 `configEquals` 是个**假实现**：它把新配置序列化成 JSON，然后拿 `attachConfig(placeholder)` 去比——而 `attachConfig` 的实现是返回 `tools.get(0).description()`，也就是拿**第一个工具的描述**当配置的代理。源码注释自己承认了（"we accept that any 'changed' detection is a false-positive-safe identity check"）。

问题出在**比的是两个根本不是一回事的东西**：一端是「第一个工具的描述」（一串文字），另一端是「新配置序列化出来的 JSON」（一个对象）。**这两端语义不同，恒不相等。** 所以 `configEquals` 实际上**永远返回 false**，「unchanged」那个分支**永远进不去**——

⇒ **每次 reload 都会把所有 MCP 服务器关掉重起**，哪怕配置一个字都没改。`ReloadResult.unchanged` 恒为 0。

**这个方向和我们最初写的相反。** 我们当时说「改了 env 但工具描述没变时会被判成没变、继续用旧配置」——那是**不敏感**；实际是**过度敏感**：连没改配置都会被当成改了。

**但源码注释那句「false-positive-safe」不算说错。** 它说的假阳性是指「把没变的当成变了」，而这个方向恰恰是**安全的**——代价只是多做一次重启。反过来才是危险的：真变了却当成没变，旧的进程会拿着旧配置继续跑。所以这里真正缺的不是「让比较准确」，而是**让比较的两端是同一个东西**：配置得有个地方真的存下来，供下一次 reload 拿来比。

**代价也需要说清楚**：每次 reload 都重启所有 MCP 服务器，意味着**每次都会丢掉这些服务器的全部运行时状态**——stdio 子进程重启、session 重新握手、任何服务端侧攒的上下文归零。对那些启动很贵（要拉起一个 Node 进程、或连一个远端）的 MCP 服务器，这个代价不小。

顺带一个小观察：工具名会**套两层前缀**。`StdioMcpClient.listTools` 里拼的是 `mcp__<command>__<tool>`，CLI 再加一层 `mcp:`，最终是 `mcp:mcp__npx__read_file`。功能上没问题（`replaceMcpTools` 认的就是 `mcp:`），但两套前缀规则各写各的，改一套忘了另一套就会出事。

### 4.3 A2A 侧：客户端在生产路径上，服务端是演示

A2A 是三个协议里**分裂得最厉害**的一个。

**客户端这一半在跑。** `aethercode-cli` 注册了 `a2a` 命令组，五个子命令：`card` / `send` / `stream` / `get` / `cancel`。`A2aCommandHelper` 负责解析 base URI、拉 AgentCard、按卡片自声明的 URL 构造 `A2AClient`。解析规则很克制：卡片里的 URL 是占位符或者不可解析时，才退回用用户给的 base URI 拼默认 RPC 路径——注释里明说「in those cases we should trust the user's input over the placeholder」。

**服务端这一半是个演示。** `A2AServer` 的构造点只有一个模块的 `Main`，而且挂的是 `A2AServer.echoHandler()`：

```java
    /** Convenience: a default handler that echoes the user's text
     *  back inside a single text artifact. */
    public static Function<Message, Artifact> echoHandler() {
        return userMessage -> {
            StringBuilder sb = new StringBuilder();
            for (org.aethercode.a2a.schema.Part p : userMessage.parts()) {
                if (p instanceof org.aethercode.a2a.schema.Part.TextPart tp) {
                    sb.append(tp.text()).append('\n');
                }
            }
            return Artifact.of("echo", org.aethercode.a2a.schema.Part.TextPart.of(
                    "echo: " + sb.toString().trim()));
        };
    }
```

**这意味着我们的 A2A 服务端从来没有跑过一个真的 agent。** 它是一个协议形状的冒烟测试：一个回声处理器 + 四个 JSON-RPC 方法：

```java
    /** Internal: handle one method, with params coerced to a map. */
    protected Object invoke(String method, Map<String, Object> params) {
        return switch (method) {
            case "message/send" -> handleMessageSend(params);
            case "tasks/get"    -> handleTasksGet(params);
            case "tasks/cancel" -> handleTasksCancel(params);
            case "agent/authenticatedExtendedCard" -> card.toMap();
            default -> throw new UnsupportedOperationException("unknown method: " + method);
        };
    }
```

协议面本身是扎实的。`A2AHttpTransport` 是纯 JDK 的 `com.sun.net.httpserver.HttpServer`，三个 context：`/a2a`（同步）、`/a2a/stream`（SSE，`text/event-stream`，每帧 `event:` / `id:` / `data:` 三行，`id` 是请求内单调递增计数）、`/.well-known/agent.json`（AgentCard 发现，而且**故意**走 `agent/authenticatedExtendedCard` 这条路，好让发现端点和 JSON-RPC 共用一套渲染管线）。客户端 `A2AClient.subscribeMessage` 手写了一个 SSE 解析器，把每帧解成 `{taskId, event, data}` 的 map 再交给回调。

**但有两处硬伤：**

1. **任务状态在内存里。** `A2AServer` 的 `tasks` 是一个 `ConcurrentHashMap`。进程重启，所有任务消失。AgentCard 声明的 `stateTransitionHistory: true` 是「状态变更历史可追溯」，不是「状态可恢复」——这两件事在协议里容易被混为一谈。
2. **认证是纯声明。** `AgentCard.Authentication` 有 `schemes` 字段，`A2AHttpTransport` 里**没有任何一行**读它、校验它；`A2AClient` 也**不加任何认证 header**。所以 `AgentCard.Authentication.open()` 这个默认值意味着「默认不需要认证」，而且这个默认值在两端都没有被强制。

### 4.4 ACP 侧：数据模型齐了，传输和智能体都还没有

ACP 是三个协议里**完成度最低、但模型设计最完整**的一个。

**模型层做得很扎实。** `SessionUpdate` 是一个密封接口，六个变体（`AgentMessageChunk` / `UserMessageChunk` / `AgentThoughtChunk` / `AgentPlanUpdate` / `ToolCallStart` / `ToolCallUpdate`），每个带一个 `sessionUpdate()` 判别字段对应线上字段名。`ContentBlocks` 把文本、图片、音频、资源、嵌入式资源分成五个记录，其中音频转内容块直接抛 `UnsupportedOperationException`——明确不支持，而不是悄悄塞个占位符。`SessionConfig` 把「模式」和「模型」两种选择器统一成配置项，还留了一个 v0.8.x 的根包装 `SessionConfigOptionRoot` 兼容老客户端。`Capabilities` 把客户端能力（`fs` / `terminal`）和 agent 能力（`loadSession` / `prompt` 的 image / audio / embeddedContext）都做成 `Optional`，让 agent 可以只声明自己支持的那部分。

`schema/McpServers` 这块值得单独说：**ACP 的 `session/new` 可以带一份 MCP 服务器清单**。`McpServer` 是密封接口，三个变体 `HttpMcpServer` / `SseMcpServer` / `McpServerStdio`，HTTP 和 SSE 两个还带 `headers` 字段。这是**协议层面对协议的引用**——客户端告诉 agent「你可以用这些 MCP 服务器」。三个协议的边界在这一个字段上交汇了。

**传输层是空的。** `AcpAgent` 是个抽象基类，定义了七个生命周期钩子和一个 `run(Client)`。`run` 的默认实现只有一行：

```java
    /**
     * Run the agent against a {@link Client} until the client
     * closes. The default implementation simply calls
     * {@link #onConnect(Client)} and returns. Subclasses
     * (typically the {@code RunAcpAgent} transport) override
     * this to drive the JSON-RPC handshake.
     */
    public void run(Client client) {
        onConnect(client);
    }
```

注释里写着「Subclasses (typically the `RunAcpAgent` transport) override this to drive the JSON-RPC handshake」——**这个子类不存在**。模块的 `Main` 走的是另一条路：

```java
    /**
     * Run an agent against a client. Mirrors the Python
     * {@code acp.run_agent(...)} entry point. The Java
     * port currently provides a no-op default (no
     * JSON-RPC transport is bundled); real transports
     * (stdio, websocket, IDE frontends, ...) live in
     * the host application.
     */
    public static void runAcpAgent(AcpAgent agent) {
        if (agent == null) return;
        agent.run(new NoopClient());
    }
```

`NoopClient` 的两个方法都是空实现——`sessionUpdate` 直接 return，`requestPermission` 无条件返回 `PermissionOutcome.selected("approve")`。也就是说：**ACP 的默认入口会把所有权限请求都批了**，因为根本没有真人可以问。

**智能体也是桩。** `TestAgentFactory.createDefault()` 造出来的是一个只有一个 `start` 节点的图，包在 `StreamingStateGraph.Unsupported` 里，源码注释明说「The Java port does not yet have a runtime-backed `DeepAgent.compile()`... the demo will surface a clear "not yet wired up" error」。

**所以 ACP 这一侧现在的真实状态是：协议数据模型齐了，传输没写，智能体没接。** 它是一份**可运行的形状**，不是一条可用的链路。

### 4.5 公共协议层：`aethercode-protocol` 管的是第四件事

这里有一个必须说清楚的误解。我们仓里有一个 `aethercode-protocol` 模块，主源码 87 个类，很多人（包括我们最初那版中文笔记）会以为它是「三个协议的公共抽象层」。**它不是。**

我们逐模块查过 main 源码里的 import：`aethercode-mcp` 只 import `org.aethercode.core` 和自己包；`aethercode-a2a` **只 import 自己包**（零外部依赖）；`aethercode-acp` import core、backends、langchain_compat、middleware、tools 和自己包。**三个里没有一个 import `org.aethercode.protocol`。**

那 `aethercode-protocol` 是什么？它是 **AetherCode 自己的第四套协议**——守护进程和它的两个 TS 界面客户端之间说的那套 JSON-RPC：

- `JsonRpcCodec` + `JsonRpcRequest` / `JsonRpcResponse` / `JsonRpcNotification` / `JsonRpcError`：一套独立的 JSON-RPC 2.0 信封实现，跟 MCP 的 `JsonRpc` 和 A2A 的 `JsonRpcSupport` **各写各的**。
- `JsonRpcDispatcher` + `JsonRpcServer` + `StdioTransport`：stdio 承载。
- `HttpJsonRpcServer`：HTTP 承载，`aethercode-cli` 的 `DaemonRunner` 里 `new HttpJsonRpcServer(port, engine, sessionManager, worktreeSourceRepo)`，这条是**在跑的**。
- `AetherCodeMethods`：方法注册表，注册了 **132** 个方法名（源码里 `dispatcher.register(` 出现 133 处 —— `listMemory` 注册了两次）——`query`、`agent.run`、`session/rename`、`permissionResponse`、`reloadRegistries`、`worktreeStatus`、`evalRunTest` 等等，涵盖会话、任务、工作流、模型、授权、记忆、压缩、权限。

**这张表不是全部。** 守护进程实服务的 RPC 方法名一共 **164** 个，上面这张注册表只占 **132** 个；剩下 **32** 个走各自的注册器——`compact/run`、`compact/status`、`compact/reset`、`compact/history`、`compact/probe` 五个压缩方法由 `CompactMethods` 提供，`memory/get`、`memory/list`、`memory/compact` 等九个记忆方法由 `MemoryMethods` 提供，`permission/check`、`permission/clear`、`permission/list`、`permission/prompt`、`permission/revoke` 五个权限方法由 `PermissionMethods` 提供，`grants/clear`、`grants/list`、`grants/revoke`、`grants/setPreset` 四个授权方法由 `GrantMethods` 提供，`paperCompat.*` 八个由 `PaperCompatRpc` 提供，还有 `ensemble/run`。**只查一张注册表就下结论，是最容易整类漏掉端点的做法**——下面 4.7 节那个「`mcp/` 端点一个都没注册」的结论，必须把这 32 个也算进去才成立。

**这个发现本身就是一节设计考量。** 我们的直觉是「协议实现得多了，就该抽一个公共层」。实际做下来，这个公共层要么真的吸收了变化（像 3.2 节说的 MCP 传输抽象该做），要么就是**又一套要维护的重复**。`aethercode-protocol` 现在是后者：JSON-RPC 信封有**四份**（`org.aethercode.protocol.jsonrpc.JsonRpcCodec`、`org.aethercode.mcp.JsonRpc`、`org.aethercode.a2a.JsonRpcSupport`、`org.aethercode.tasks.supervisor.JsonRpcEnvelope` —— 最后那份是**故意**自己写的，它的注释说 tasks 依赖 protocol 会成环），JSON-RPC server 有**四份**（`protocol.server.JsonRpcServer`、`protocol.http.HttpJsonRpcServer`、`a2a.A2AHttpTransport`、`tasks.supervisor.SupervisorRpcServer`），stdio 传输有两份（`StdioTransport` 和 `StdioMcpClient`）。连错误码常量都抄了四遍。

**共同点比想象的多。** 「把远端工具变成本地工具」这段逻辑在 MCP 侧也是**各写各的**：`StdioMcpClient.listTools`、`SseMcpClient.listTools`、`WebSocketMcpClient.listTools`、`SocketMcpClient.listTools` **四份**各自实现一遍。

真正被三者共享的只有一样东西，而且不在 `aethercode-protocol` 里：**`org.aethercode.core.tool.Tool`**。MCP 用它（`StdioMcpClient.listTools` 把远端工具变成 `ToolDef` 再 `Tools.build`），A2A 不用（它有自己的 `Message` / `Artifact`），ACP 用的是另一套（`ToolCallTypes` / `SessionUpdate.ToolCallStart`）。

这直接回答了「有没有共用层」这个问题：**没有协议层的共用层，只有 MCP 侧跟引擎之间共用了一个工具抽象。** 这不一定是坏事——A2A 和 ACP 本来就不该共用工具抽象——但它意味着「三个协议长得像」只是因为都用了 JSON-RPC，不是因为共用了一层代码。

### 4.6 桥接：一个模块只在测试里被引用，另一个模块有边没路

前面 3.8 节已经说了三种失败形态。这里补充具体细节，因为它们各自代表一种「看起来做了」的典型。

**`aethercode-bridge`**：主源码 12 个类、另有 4 个测试文件，构建依赖只有 core、sdk 和父 pom。它在**构建图上不是孤立的**——`aethercode-evals` 的 pom 里声明了 `org.aethercode:aethercode-bridge` 的 `<dependency>`。但**依赖声明不等于代码引用**：在 Java 侧，真正 import `org.aethercode.bridge` 的只有 `aethercode-evals` 自己的测试类 `SdkBridgeInterfaceTest`（引 `Blackboard` / `InMemoryBlackboard` / `ReconnectStrategy`），`aethercode-evals` 的 `src/main` 下**一处 import 都没有**。⇒ ★ **但整仓还有一处 Java 之外的引用**：IntelliJ 插件（`idea-plugin`，Gradle + Kotlin）的 `RemoteAgentService` import 了 `org.aethercode.bridge.BridgeClient` 并在 `ensureConnected()` 里构造它（`BridgeClient(cfg.orchestratorUrl(), cfg.sessionToken())`）；插件的 `build.gradle.kts` 声明了 `org.aethercode:aethercode-bridge` 依赖，`plugin.xml` 注册了「Connect to Remote AetherCode Agent…」与「Disconnect from Remote AetherCode Agent」两个 action，前者的 `actionPerformed` 直接调 `ensureConnected()` ⇒ **这一格不能写成「没有生产调用方」**。内容其实很完整——`BridgeAuth` 的挑战应答握手（`sha256(session_token + ":" + nonce)`，nonce 单次有效）、`SqliteBlackboard` 的单行 SQLite 持久化（`CREATE TABLE IF NOT EXISTS blackboard (key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at INTEGER NOT NULL)`）、`TmuxBackend` 和 `ITerm2Backend` 把 agent 派到终端里、`ReconnectStrategy` 处理断连重连策略。

这些代码的质量不差。问题是它们**在引擎这一侧没有消费者**——`BridgeClient` 的构造点在守护进程侧是自己模块内，其它 Java 模块的生产源码连 import 都没有，Java 侧唯一引用它的位置是另一个模块的**测试**；唯一那个生产消费者长在 IntelliJ 插件里，而它连的是**远端**的 orchestrator，不是本地引擎。

**`aethercode-a2a-deepagent-bridge`**：1 个类，`DeepAgentA2AHandler`。它是 `aethercode-cli` 的**构建依赖**，所以出现在依赖树里、编译能过、IDE 能点进去。但全仓搜下来，除了它自己的单元测试，没有任何地方 import 或构造它。

我们特意查了 CLI 的 main 源码里所有提到 a2a / A2A / DeepAgent / mcp / Mcp / MCP 的文件，一共 10 个：六个 `A2a*Command`（客户端）、`McpCommand`、`McpAuthCommand`、加上 `Main` 和 `DaemonRunner`。**没有一个提到 DeepAgent。**

### 4.7 TypeScript 侧：面板在，端点不在

TypeScript 侧跟 Java 侧是分开的，而且形态完全不同。

我们仓里的 TypeScript 有五个包——`aethercode-tui`（终端界面）、`aethercode-desktop`（桌面端）、`aethercode-memory`、`aethercode-themes`、`aethercode-compact`；两个界面端在**协议层的角色都是客户端，不是服务端**。其中一个是 `aethercode-tui`：它自带三个 MCP 相关组件——`McpViewer`（只读的服务器与工具列表弹窗）、`McpLogin`（TUI 内的 OAuth 登录弹窗）、`McpReconnect`（三个确认弹窗：连接后是否重连、是否应用服务器变更、强制重连）。这三个组件的设计文档里写着它们应该走 `mcp/listServers`、`mcp/login`、`mcp/refresh`、`mcp/listTools` 四个端点。

我们查了 Java 侧的全部端点：守护进程实服务的 **164** 个方法名里，**没有一个带 `mcp/` 前缀**（`AetherCodeMethods` 那 132 个，加上 4.5 节说的另外 32 个）；`HttpJsonRpcServer` 的 dispatch switch 里也没有 `mcp/...` 分支。仓里带 `mcp.` 前缀的字符串**取值只有两个**，都不是方法名——`Doctor` 里的诊断项 `mcp.tokens`，和权限分类里的 `mcp.tool_invocation`（后者还被 TUI 的 `ConsentPrompt` **直接显示给用户**）。⇒ ★ **「两个取值」不等于「两处出现」**：这两个取值在源码里一共出现**七处**（诊断项两处、权限规则两处、测试断言两处、TUI 界面一处），另有一处**注释**里还写着第三个 `mcp.` 开头的名字（`mcp.reload()`）⇒ **取值数与出现点数是两个数**，混写成「只有两处」就会让人以为它只出现过两次。

而 TUI 侧确实在发这些端点：`aethercode-tui/src/line.ts` 里 `endpoint: "mcp/login"`、`endpoint: "mcp/reconnect"`、`endpoint: "mcp/listServers"`——实际派发的是这三个；设计文档里另外提到的 `mcp/refresh` 和 `mcp/listTools` 只出现在组件注释中，代码里没有发。

**所以 TS 侧的 MCP 面板目前是一个没有服务端的面板。** 组件本身写得很完整（prop 驱动、和 Java 侧一一对应的枚举），但它要的数据没有来源。

这不是 TS 侧的问题——TS 侧把协议边界摆在了正确的位置上（MCP 管理是 daemon 的职责，TUI 通过 AetherCode 自己的 JSON-RPC 去问 daemon），只是 daemon 那边还没实现这四个方法。**架构是对的，接线没接完。**

顺带说一句分工：MCP 侧我们**没有** TS 实现（TS 侧只做管理 UI，不直接连 MCP 服务器），A2A 和 ACP 侧我们**完全没有** TS 实现。Java 侧是三份完整度不同的实现，TS 侧有**两个**消费者——终端界面 `aethercode-tui` 与桌面端 `aethercode-desktop`（后者 **267** 个 `.ts`/`.tsx` 文件，其中 `src/` 下 258 个，比 TUI 还多），桌面端两层客户端都走 Tauri IPC ⇒ 渲染进程 → `invoke('rpc_call')` → Rust → WebSocket → 守护进程。

### 4.8 我们还没到位的

按「能不能被一个真实用户触发」的标准，列一份诚实的清单：

1. **A2A 服务端没有接真 agent。** 构造点有**两个**（`Main.runStdio` 与 `Main.runHttp`），挂的**都是** `echoHandler()`。协议面（四个方法 + SSE 流 + AgentCard 发现）验证过了，但没有一次真实的 agent-to-agent 任务跑过。
2. **A2A 任务状态在内存里。** `A2AServer` 的 `tasks` 是 `ConcurrentHashMap`，进程重启即丢。
3. **A2A 认证只有声明没有实现。** `AgentCard.Authentication.schemes` 会被渲染进卡片，但客户端不发 header、服务端不校验。
4. **ACP 没有传输层。** 没有 JSON-RPC 编解码器，`run(Client)` 的默认实现只有一行 `onConnect`，模块的 `Main` 挂 `NoopClient`，权限请求一律默认批准。
5. **ACP 的智能体是桩。** `TestAgentFactory` 造的是单节点图 + `StreamingStateGraph.Unsupported`，源码明说会报 "not yet wired up"。
6. **ACP 的 `initialize` 不做版本协商。** 传进来什么回什么。
7. **MCP 的 `prompts/list` / `resources/list` 这两个原语没接。** `McpPrompts` 实现了，但全仓没有调用点；而且 `asTool` 那个方法的实现是个明显的桩——它不持有客户端，只把 prompt 的名字和描述拼成一段文本返回，注释自己写着 "We don't have a live client here; the harness is expected to register a richer wrapper"。
8. **MCP 的健康检查和工具缓存不在生产路径上。** `McpHealthCheck` / `McpHealthDashboard` / `McpToolCache` / `McpAuthCache` 这四个类在 `src/main` 下都**没有外部调用方**——`McpAuthCache` 自己有个静态工厂（`McpAuthCache.defaultCache`）会在 `src/main` 里构造自己，但那个工厂没人调；其余三个的构造点只出现在各自的单元测试里。**结论是「不在生产路径」，理由是「没有调用方」，不是「只有测试在 new」。**
9. **MCP 的差分重载实际上没有差分。** `McpManager.configEquals` 拿第一个工具的**描述**去和新配置的 **JSON** 比——两端语义不同，恒不相等 ⇒ 「unchanged」分支永不进入 ⇒ **每次 reload 都会把所有 MCP 服务器关掉重起**，`ReloadResult.unchanged` 恒为 0。
10. **MCP 缺 Streamable HTTP 传输。** `McpProtocol` 的注释里写着 "future rounds can add Streamable HTTP"，目前只有四种传输。
11. **公共协议层没抽象成功。** 四份 JSON-RPC 信封、四份 server、两份 stdio 传输、四份工具映射逻辑，各写各的。
12. **两个桥接模块不能一起说成「都没有生产消费者」。** `aethercode-a2a-deepagent-bridge` 确实只有测试引用它；`aethercode-bridge` 在 Java 侧也只有测试引用它，但**整仓还有一条 Java 之外的引用** —— IntelliJ 插件的 `RemoteAgentService` 构造 `BridgeClient`，插件的 action 直接调它 ⇒ 它是**有生产消费者**的，只是那条腿长在 IDE 插件里，不在守护进程里。
13. **TUI 的 MCP 面板没有服务端。** 前端实际派发的三个 `mcp/` 端点（`mcp/listServers`、`mcp/login`、`mcp/reconnect`）在 Java 侧一个都没注册——守护进程实服务的 164 个方法名里没有任何 `mcp/` 前缀的名字。
14. **`McpA2aBridge` 只是消息级的纯函数映射。** 它把参数值 `String.valueOf` 拍平成字符串，是一次语义降级；而且它没有构造点，只在自己的单测里。

15. **（已修）桌面端的 Continue / Pause / Stop 三个按钮，现在在界面上了。** 这一条要分三半说，因为三半是**分三次**修好的，而每一半的病根都不一样。**方法名那半**：三个按钮曾经走 `useTaskControl`，把操作名拼成 `task/resume`、`task/pause`、`task/kill` 发出去——守护进程一条传输都不应答 `task/*`：`TaskMethods.registerAll` 声明了 **12** 个 `task/*` 名字，但 `src/main` 里没有 `new TaskMethods(...)`，`HttpJsonRpcServer` 的 dispatch switch 也没有 `task/` 分支，而守护进程对未知方法回 `-32601`（`task/pause` 连那 12 个名字都不在）。现在按钮改打 `setContinuationStopped {stopped}`（暂停 / 继续）与 `cancel`（停止），这两个方法守护进程都注册着，终端界面那一份早一步改对了。**传输那半**：那一层早期把请求发到 `POST /api/rpc`，**那个端点在任何配置下都不存在** ⇒ 每一次调用在生产里都失败，而桌面端自己的端到端用例全绿，因为它们打的是进程内的 mock；现在传输改走 Tauri IPC，mock 也只实现守护进程真有的方法。**挂载那半（修得最晚，也最要紧）**：前两半修完，**那三个按钮还是没人看得见**——`SessionControl` 这个组件在生产代码里**一次都没被渲染过**，只有它自己的单测与端到端用例引用它 ⇒ 用户在界面上**找不到** Continue / Pause / Stop。现在桌面端多了一个 `RunControlBar`，挂在输入框上方，渲染链是 `main.tsx → App.tsx → RunControlBar.tsx → SessionControl.tsx` ⇒ **按钮从这条链上被渲染出来了**；它的状态只从 store 派生（运行态 / 暂停标志 / 失败结局三个信号），**有可执行的动作才画那一行、没动作就不占行**。终端界面那一份**更早就在**：TUI 的 `StatusBar.tsx` 里渲染着它，`tui.tsx` 把三个回调都接上了。⇒ **这一条的教训不是「名字写错了」，是「一整层都是照着自己想象的形状写的」**：方法名、传输端点、mock 实现的事件，三处各自自洽，三处都不对得上产品。⇒ ★ **门禁现在把第四层也量进去了**：上游那道 `scripts/check-desktop-rpc-surface.py` 有 **8** 个检查小节，其中 **7** 条是自动判定的（第 ⑥ 节是「模板拼接的调用点」，它自己标着「必须人工判」）——原有的五条量的是「那一层自洽」（桌面端打的每个方法都在守护进程实服务面上、mock 只实现服务面里的方法、那份清单与调用点**双向相等**、**`src/rpc/` 里**每个模块都有生产 import 方、那份清单本身被生产代码 import）。★ **新增的两条正好补在缺口上**：第 **⑦** 条量的是「**每个会改状态的 mutation hook 至少有一个消费者组件被生产入口渲染**」——判据量的是「实现者有没有被渲染」，而不是「这个动作有没有别的实现」（后者量的是能力，而这篇抱怨的恰恰是**按钮没挂载**）；第 **⑧** 条补的是 store 用的**第二层 RPC 面**——`src/lib/methods.ts` 里那 **94** 个方法名必须全在守护进程的服务面里，**那一层此前门禁一个字都没看到**。⇒ 两条都配了**反向验**：**把渲染链摘掉一环、删掉一个方法名，门禁都要红**。

---

## 五、小结

三个协议，各管一段——这句话在代码里是能验证的，不是一句口号：

- **MCP 管「工具」**，核心模型是引擎自己的 `Tool`，四种传输，OAuth + PKCE，是唯一在生产路径上的。
- **A2A 管「任务」**，核心模型是 `AgentCard` / `Task` / `Message` / `Artifact`，HTTP + SSE + 发现端点，客户端在跑、服务端是回声演示。
- **ACP 管「会话」**，核心模型是 `Capabilities` / `SessionUpdate` / `SessionConfig` / `Responses`，形状完整、链路未通。

但「各管一段」这句话同时意味着**三段之间没有共用层**。我们花了力气想抽一个公共协议抽象，最后发现 JSON-RPC 信封有四份、JSON-RPC server 有四份、stdio 传输有两份、工具映射有四份。**协议实现得多了，该抽的层不抽，重复会按协议数量增长。**

我们从这次对照里带走三件具体的事：

**一，协议名字不是标识符，协议全名 + 版本 + 线格式才是。** `ACP` 这个缩写被两个不相干的协议占用着，我们自己实现的又是第三个语义。引用协议必须带齐三样。

**二，「类存在」和「生产在跑」要用构造点和可达闭包来判，不能靠读目录。** 我们用一条脚本把三个模块分成了三种状态：MCP 在跑，A2A 客户端在跑服务端是演示，ACP 整条不在。这条脚本比任何一次「这个功能有吗」的讨论都更省时间。

**三，最该抽的抽象层是「协议变化的那根轴」，不是「协议本身」。** MCP 侧该抽的是传输（四种传输现在共用一个空标记接口，工具映射逻辑抄了四遍）；我们真正需要的那个抽象——一个跟协议无关的中间业务层——还没有。

我们承诺要做的事，写清楚：把 MCP 的传输抽象从空标记接口换成真正的 `connect` / `listTools` / `callTool` / `close` 四方法接口，让四份工具映射逻辑收敛成一份；把 A2A 的任务状态从内存挪到可持久化的地方，让 `session/load` 那类语义在 A2A 侧也成立；给 ACP 补上真正的 JSON-RPC 传输和版本协商，把 `NoopClient` 换成能问真人的客户端；把桥接模块接上消费者——要么接上，要么删掉。**一个没人用的模块不是资产，是负债**，因为它会让人误以为那个能力已经有了。

---

## 本文引用的来源

| 结论 | 出处（可点击链接） |
| --- | --- |
| 四个互操作协议的分层路线（MCP → ACP → A2A → ANP）、每个协议十一列的对照表、按生命周期分阶段的威胁表；论文自身第 2 节与第 9 节的路线图顺序不一致 | [Survey: Agent Interoperability Protocols: Model Context Protocol (MCP), Agent Communication Protocol (ACP), Agent-to-Agent Protocol (A2A), and Agent Network Protocol (ANP)](https://arxiv.org/abs/2505.02279)（arXiv 预印本，2025-05，底本 v1） |
| 论文里的 ACP 指的是 Agent Communication Protocol（IBM BeeAI 提出的 REST-native、多段消息、异步流式的 agent↔agent 消息层），与我们实现的 Agent Client Protocol 不是同一份 | 同上，参考文献 [10] 与正文第 2、6 节 |
| MCP 聚焦于让 agent 与外部工具交互、A2A 促成 agent 之间的协作，论文称之为互补角色（complementary roles）；五层架构（用户接口 / agent 管理 / 核心协议 / 工具集成 / 安全认证）；唯一的案例是 LangGraph + LangChain 搭的股票信息系统 | [A Study on the MCP × A2A Framework for Enhancing Interoperability of LLM-based Autonomous Agents](https://arxiv.org/abs/2506.01804)（期刊排版本，2025，同行评审；卷期页码来自仓外书目，底本 PDF 不可核） |
| 论文自列的局限：协议的大规模生产环境长期稳定性未经检验；实现案例集中在股票信息系统；安全与隐私分析不足（"the study's analysis of security and privacy aspects was insufficient"） | 同上，第 5 节 B 小节（Significance and Limitations of the Study） |
| A2A 需要一层独立的信任机制；DID + 链上锚定账本 + 智能合约三支柱；DOE 的三项能力（标记 / 停执行 / 撤权）；Table 2 的分项操作成本（链上最高 64.0 ms 状态转移，链下最高 13.0 ms 签名验证） | [BlockA2A: Towards Secure and Verifiable Agent-to-Agent Interoperability](https://arxiv.org/abs/2508.01332)（arXiv 预印本，2025-08，v1，位置论文） |
| 论文的防御有效性分析是定性的威胁—机制对照表，检测依据是带衰减的贝叶斯信誉分而非逐条规则；实验环境为 2.60 GHz x86_64 Linux + Hardhat testnet + IPFS Kubo，每项 10 次取平均 | 同上，第 6 节与 Table 2 |
| 把多 agent 协调类比为动态自组网；分布式发布订阅底座 + Reactive Subscription + Bayesian Reputation 两层覆盖；五个 benchmark 平均准确率 90.0%（最好的基线 G-Designer 88.0%）；消融：去掉 RS −2.6、去掉 BR −1.3、两个都去掉 −4.5；agent 池从精心配角换成泛化角色，G-Designer −9.5 而 RAPS −1.3 | [Towards Adaptive, Scalable, and Robust Coordination of LLM Agents: A Dynamic Ad-Hoc Networking Perspective](https://arxiv.org/abs/2602.08009)（arXiv 预印本，2026-02，v1） |
| 扩展性实验的 agent 数量扫描范围是 3 / 5 / 10 / 20；Table 2 的 5T0A…5T5A 列中 RAPS 的 88.2 / 87.6 / 84.3 / 83.0 / 86.3，与 Table 1 表注「所有方法都用五个 agent」存在口径不一致 | 同上，Figure 3、Table 1、Table 2 |
| 三个协议各自的传输、核心数据模型、方法面、认证方式，以及「类存在」与「生产在跑」的判定 | AetherCode 仓库：`aethercode-mcp` 模块的 `McpManager.startServer` / `McpManager.reload` / `McpManager.configEquals`、`StdioMcpClient.connect` / `StdioMcpClient.listTools`、`SseMcpClient.connect`、`WebSocketMcpClient`、`SocketMcpClient`、`McpProtocol`、`JsonRpc`、`McpPrompts.listPrompts` / `McpPrompts.asTool`、`McpOAuthFlow`、`McpAuthOrchestrator.loadAuthConfig` / `McpAuthOrchestrator.persistToken`、`OAuthCallbackServer`、`AuthRateLimiter`；`aethercode-a2a` 模块的 `Main.runStdio` / `Main.runHttp`、`A2AServer.invoke` / `A2AServer.echoHandler` / `A2AServer.handleStreamSubscribe`、`A2AHttpTransport.start`、`A2AClient.subscribeMessage`、`AgentCard`、`AgentCard.Authentication`、`Task`、`TaskStatus`、`Message`、`Part`、`Artifact`、`JsonRpcSupport`；`aethercode-acp` 模块的 `Main.runAcpAgent`、`AcpAgent.run`、`AgentServerACP.initialize` / `AgentServerACP.newSession` / `AgentServerACP.loadSession`、`Client.requestPermission`、`Capabilities`、`SessionUpdate`、`SessionConfig`、`ContentBlocks`、`Responses`、`AcpVersion`、`TestAgentFactory.createDefault`、`schema.McpServers`；`aethercode-protocol` 模块的 `AetherCodeMethods.registerAll`、`HttpJsonRpcServer`、`JsonRpcCodec`、`StdioTransport`、`CompactMethods.registerAll`、`MemoryMethods.registerAll`、`PermissionMethods.registerAll`、`GrantMethods.registerAll`、`TaskMethods.registerAll`、`JsonRpcError.METHOD_NOT_FOUND`；`aethercode-orchestration` 模块的 `McpA2aBridge.toA2aMessage`、`PaperCompatRpc.register`、`EnsembleRpc`；`aethercode-bridge` 模块的 `BridgeAuth.helloFrame` / `BridgeAuth.authFrame`、`SwarmCoordinator`、`SqliteBlackboard`；`aethercode-a2a-deepagent-bridge` 模块的 `DeepAgentA2AHandler`；`aethercode-cli` 模块的 `Main.buildEngineForSession` / `Main.prefixMcpTool`、`A2aCommand.A2aCommandHelper`、`McpAuthCommand`、`DaemonRunner`；`aethercode-sdk` 模块的 `AetherCodeEngine.mcpManager` / `AetherCodeEngine.replaceMcpTools`；`aethercode-tui` 模块的 `components/McpViewer.tsx`、`components/McpLogin.tsx`、`components/McpReconnect.tsx`、`line.ts`、`components/session/SessionControl.tsx`、`runControl.ts`；`aethercode-desktop` 模块的 `components/session/SessionControl.tsx`、`rpc/mutations.ts` 的 `useTaskControl`、`rpc/MockRpcServer.ts`、`rpc/client.ts` |
