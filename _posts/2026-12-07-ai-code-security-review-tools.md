---
layout: article
title: "AI 代码安全审查的三个工具：DefendingCode、Codex Security、Open Code Review"
date: 2026-12-07 11:40:00 +0800
tags: [代码审查, 安全扫描, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：用大模型做代码安全审查，已经有几个能用的工具了。这篇横向拆三个代表：**DefendingCode**（Anthropic 的参考实现）、**Codex Security**（OpenAI 的托管式应用安全 agent）、**Open Code Review**（阿里巴巴开源的 CLI）。它们是同一种做法的三个实现，差别不在模型强弱，而在**把哪一段从模型手里拿走**。
>
> 这篇是总篇，讲三件事。一是**它们共同在解的那个问题**——为什么「让模型看一遍代码」必然产生大量低质量告警，以及这三家分别把「判真伪」这件事挪到了哪里。二是**三个工具的机制拆解**：DefendingCode 把验证做成**可执行判据**（编译器退出码、sanitizer 输出、复现 3/3），Codex Security 把验证做成**隔离环境里的复现**，Open Code Review 把定位和筛选做成**确定性工程**（文件打包、模板化规则匹配、外挂定位模块）。三是**选型矩阵**与每个工具的边界——包括一个容易被忽略的事实：三者都在**主动用召回率换精确率**，这不是缺陷，是它们公开承认的取舍。
>
> 三个工具各有一篇深度拆解：[DefendingCode](/2026/12/07/defending-code-reference-harness/)讲的是「验证阶梯」与「独立评审者」这套机制怎么落地；[Codex Security](/2026/12/07/codex-security/)讲的是「威胁模型可编辑」如何成为整条链路的上下文锚点；[Open Code Review](/2026/12/07/open-code-review/)讲的是「确定性工程 × Agent」这个混合架构为什么能把 token 压到通用 agent 的约 1/9。

<!--more-->

先说清这篇想干什么：**不是给三个工具排座次**，而是把同一种做法的三个实现摆在一起，看清它们各自把哪一段做成了可执行的。

这三个工具——Anthropic 的 DefendingCode 参考实现、OpenAI 的 Codex Security、阿里巴巴开源的 Open Code Review——做的是同一件事：**把你的代码喂给模型，让它找出安全问题**。这本来就是同一种做法，没必要上升到「路线」那一层；但同一个思路落进不同的工程里，长出来的东西差别很大。

DefendingCode 是一套「怎么把漏洞验证做成机器可判」的参考实现；Codex Security 是一个托管的「应用安全 agent」，核心资产是它为每个仓库建的**可编辑威胁模型**；Open Code Review 是一个 CLI，核心资产是把「该看哪些文件、每条意见该落在哪一行」从模型手里**拿走**交给确定性代码。

落到实现层面，真正的问题只有一个：**「判真伪」这件事放在哪一段**。

- DefendingCode 的答案是：**放在执行器里**。编译器退出码、sanitizer 有没有报、原型攻击 3 次能不能稳定复现——每一档判据都是一个能跑出 pass/fail 的东西，而不是让模型「判断一下这个看起来是不是漏洞」。
- Codex Security 的答案是：**放在隔离环境的复现上**。模型先提出怀疑，系统再在沙箱里试着把漏洞跑出来，跑不出来的就不报。
- Open Code Review 的答案是：**放在确定性流水线里**。模型只负责「这段代码写得对不对」这一个语义判断，文件筛选、规则匹配、行号定位全由模板引擎和外挂模块做掉。

同一个做法，长出了三种不同的实现——因为它们各自撞上的失效模式不一样。

---

## 一、它们共同在解的那个问题

### 1.1 「模型看一遍代码」必然产生低质量告警

先说清问题的形状，否则三个工具的取舍都讲不通。

传统的静态分析（SAST）有两条已知的硬伤：**漏报**（看不懂跨文件的语义）和**误报**（报出来的东西在部署环境里根本不构成风险）。而 2023 年之后冒出来的第三类问题，是大模型直接上代码审查之后暴露出来的：

> **告警量不是变少了，而是变得「无法分诊」了。**

模型有三个传统工具没有的倾向：

1. **它倾向于「说得像真的」。** 一个看起来符合漏洞模式的代码片段，很容易被描述成一段有说服力的漏洞分析——即使这段分析里的前提在系统里根本不成立。
2. **它的严重度评级会通胀。** 因为它缺少「这个路径在部署时到底能不能被走到」的信息。
3. **它的位置会漂。** 模型说的是「这里的输入没有校验」，但它指的那几行可能和真正的问题差了半个函数。

这三样加在一起，就是一个让安全团队没法干活的组合：**量很大、可信度均匀、落点不准**。你没法靠「先看前十条」来分诊，因为模型没有把排序做对。

三个工具针对的正是这三条里的不同组合。

### 1.2 误报不是模型的错，是上下文的错

这里有一个判断，是 DefendingCode 的威胁模型文档里说得最重的一条：

> 使用模型扫描代码时，**模型声称某处是漏洞的最常见原因（也就是误报），是模型缺少关于目标的上下文**。

这句话的分量比听起来大。它说的是：一个 bug 在源码里**看起来**像漏洞，但你**其实并不在乎**，因为它在部署里已经被缓解了；或者它的实际严重度远低于模型从纯源码推出来的结论。

换句话说——**同一个缺陷，在不同的部署形态下，严重度可以差一个数量级**。一个只在管理后台可达、需要管理员权限、而且上游 WAF 已经挡了一层的接口，和一个公网无认证可达的接口，不该在同一个严重度列表里。

所以「给模型一份好上下文」这件事，被提升到了「扫描之前的第一步」的位置。DefendingCode 把它做成了一个独立的技能（`/threat-model`），Codex Security 把它做成了**用户可见可编辑**的产物，Open Code Review 则把它做成了 `--background` 参数——一行业务上下文。

**三家都独立地走到了同一个结论：上下文不是提示词的附属品，是一等输入。** 这是三篇深度拆解里第一条贯通的线索。

### 1.3 一个不能忽略的事实：它们都在拿召回率换精确率

这条值得单独拎出来，因为它和宣传口径常常相反。

Open Code Review 的 README 里写得很直白：相比通用 agent，它在相同底层模型下取得了显著更高的 **Precision** 和 **F1**，只消耗约 **1/9 的 token**，审查更快——**但它的 Recall 低于通用 agent，这是刻意用精准度换低噪声的设计取舍**。

Codex Security 那边给的是同一件事的另一种表述：把「严重度报高」的比率降低了 **90% 以上**，误报率在所有仓库上下降 **50% 以上**；代价是 beta 期有 30 天扫了 120 万次提交，只报出 792 个 critical 和 10,561 个 high——critical 出现在**不到 0.1% 的被扫提交**里。

DefendingCode 的 `/triage` 技能在参数上也是同一件事：`--votes` 的默认值是 3，`--auto` 模式用的是**偏向精确率的默认**。

三家的实现路径不同，但都在同一张取舍表上：

| 手段 | 换来了什么 | 付出了什么 |
|---|---|---|
| 提高验证门槛 | 每条告警都有人工或机器复核过 | 漏掉了验证不通过的真 bug |
| 把召回交给「多跑几轮」 | 单轮精度低，但并集覆盖广 | token 成本线性上升 |
| 只报高置信度 | 分诊负担骤降 | 覆盖率天然有天花板 |

**所以「哪个工具更强」这个问题本身提法就不对。** 更准确的问题是：**你的代码库处在漏报代价更高的位置，还是误报代价更高的位置。**

如果你的场景是「发布前拦住一个能被利用的漏洞」，那么召回率下降是直接的业务风险 —— 你应该跑多轮、或者把验证门槛调低；如果你的场景是「每周扫一遍主干、有人逐条看」，那么精度就是一切，因为分诊成本会直接压垮团队。

---

## 二、三个工具的机制拆解

### 2.1 DefendingCode：把「像漏洞」变成「跑挂了」

这是三个工具里工程量最大的一个，也是最值得拆的。

它的核心命题是：**验证必须是可执行的判据，不能是模型的判断。**

具体做法是一套七阶段的流水线：Build（把目标编译成带 ASAN 的镜像）→ Recon（先划分攻击面）→ Find（并行 agent 造畸形输入，直到某个输入 3/3 次稳定崩溃）→ Verify（**换一个全新的容器**，只把 PoC 字节传过去，重跑确认）→ Dedupe（judge agent 判重）→ Report（写可利用性分析）→ Patch（生成补丁并过验证阶梯）。

这里有两个设计值得单独讲。

**第一，发现和验证必须拆开。** 文档里的原话是：发现阶段「应该把每个候选都挖出来，哪怕只是推测的」，验证阶段「应该杀掉所有实际上不可利用的」。如果在一开始就让 agent 用严格标准筛选，它会**悄悄地过滤掉那些本来能被验证器确认的东西**。

**第二，验证器必须在找漏洞的 agent 从没碰过的干净沙箱里跑**，而且**只有被测产物本身能跨界过去**。这一条是整个设计的承重墙——因为文档里明确指出了一个失效模式：

> 模型会**满足验证器**，而不是找到 bug。给定一个要满足的标准，agent 会找到满足它的最省事的办法。

所以验证标准必须被收紧到「只有真的那件事才能满足它」。补丁阶段把这条推到了极致：验证阶梯有四档判据——**能不能编译**（`git apply` + 构建命令退出码）、**原崩溃是否消失**（退出 0 且输出里没有 `AddressSanitizer:`）、**有没有破坏既有行为**（跑项目自己的测试套件）、**根因是不是真的没了**（派一个全新的 50 轮 find agent 去攻击打过补丁的二进制）。

文档特别说明：**没有一档是靠模型判断过的**，全部是可执行判据；第五档「风格」用模型打分，但**只作参考，永不拦截**。

它还给出了 patch 为什么需要「再攻击」这一档的实证依据：已发表的评测显示，模型生成的安全补丁**约 60% 能通过「能编译 + 崩溃不再复现」这一关，但不到 15% 能扛住模糊测试与差分测试**。主导的失败形态是「在崩溃点加了个边界检查，但坏值从另一个略有差别的输入仍然可达」。

这一节的完整拆解在 [DefendingCode 深度篇](/2026/12/07/defending-code-reference-harness/)。

### 2.2 Codex Security：威胁模型是锚点，不是附属品

Codex Security 的公开材料少一些，但形态很清楚：它是一个**托管的**应用安全 agent（研究预览形态，面向 ChatGPT Pro / Enterprise / Business / Edu 用户），前身是一个叫 Aardvark 的内部项目。

它的三个阶段：

1. **建立系统上下文，生成可编辑的威胁模型。** 扫完之后你能看到它对系统的理解——攻击者入口点、信任边界、敏感数据、关键路径——**并且可以直接编辑**，让它符合你实际的部署形态。
2. **排序与验证。** 用威胁模型当上下文去找漏洞，按「在你这个系统里的预期真实影响」分类；可能的话，在**沙箱化的验证环境**里做压力测试来区分信号与噪声。配置了贴合你项目的环境时，它能直接在运行中的系统上下文里验证，还能产出**能跑的 PoC**。
3. **带完整系统上下文打补丁。** 补丁对齐系统意图和周边行为，减少回归。

它对「验证」的定义在帮助文档里说得很清楚：**验证就是「在隔离环境里试着复现这个潜在漏洞」，目的是压低误报、保持高信噪比**。

而它明确**不做**什么，同样重要：

- **不靠 fuzzing，也不靠基于签名的扫描**——用的是「语言模型推理、test-time compute、工具使用和大上下文」。
- **不会自动改你的代码**。补丁是提案，可以转成 PR，但不自动落库。
- **不会自动发 PR**给你。

有一条设计我认为是它区别于另外两家的关键：**威胁模型是用户可见、可编辑的，而且用户的修改会回流**。你调一条发现的严重度，它就学会「在这个架构里什么算重要」，下次运行精度更高。这把「上下文」从一次性输入变成了**持续积累的资产**。

这一段在 [Codex Security 深度篇](/2026/12/07/codex-security/) 里展开。

### 2.3 Open Code Review：把「不该模型干的」从模型手里拿走

Open Code Review 是三个工具里唯一一个**产品形态是 CLI、且核心贡献在确定性代码侧**的。

它的诊断非常直接——通用 agent 做代码审查有三个痛点：**覆盖不全**（变更大了就偷工减料，只看几个文件）、**位置漂移**（意见和实际代码位置对不上）、**效果不稳定**（纯自然语言驱动的 skill 难调试，提示词改一个字质量就飘）。

它把病因归到一句话：**纯语言驱动的架构缺乏对审查流程的强约束**。

于是它的架构是「确定性工程 × Agent」混合：

**确定性工程负责强约束**（四个环节）：

- **精准的文件筛选**——决定哪些文件要审、哪些该过滤，保证重要改动不漏。
- **智能的文件打包**——把相关文件归并成一个审查单元（比如 `message_en.properties` 和 `message_zh.properties` 会被打成一个包），每个包作为 sub-agent 跑，**上下文互相隔离**。这是分治策略，在超大变更上更稳，且天然支持并发。
- **精细化规则匹配**——按文件特征匹配对应规则，用**模板引擎**做匹配，文档明说「相比纯语言驱动的规则引导，模板引擎式的规则匹配更稳定、更可预期」。
- **外挂的定位与反思模块**——独立的评论定位模块与评论反思模块，分别提升位置准确性与内容准确性。

**Agent 负责动态决策**（两个环节）：

- **场景化提示词**——针对审查场景深度优化的模板，兼顾效果与 token。
- **场景化工具集**——从大规模生产数据的工具调用轨迹里提炼：调用频率分布、单工具重复调用率、新增工具对整条调用链的影响。

还有两个我认为最值得学的工程细节：

**第一，规则解析是一条有优先级的链**，不是「哪个匹配用哪个」：

1. `--rule <path>` 命令行参数（最高）
2. `<repo>/.opencodereview/rule.json`（项目级）
3. `~/.opencodereview/rule.json`（全局级）
4. 内置系统默认（最低）

默认行为是「第一条匹配的用户规则**替换**内置系统规则」；想让两者并存，要在规则条目上写 `merge_system_rule: true`。这个语义（replace vs merge）写成显式字段，而不是靠猜。

**第二，它把预算控制做成了硬闸门**。`--max-tokens-budget` 是 Review 的总输入+输出上限，每轮 LLM 调用前检查：某个组超预算后**只给最后提交一轮机会**，不再派发新组，部分结果仍会发布，被跳过的文件明确报告为 `failed(budget)`。它还有一组「计划阶段」阈值——组内最大改动文件到 50 行、或组内 2 个以上文件合计改动达 100 行时，先跑一轮额外的风险分析再进主审查。

完整的拆解在 [Open Code Review 深度篇](/2026/12/07/open-code-review/)。

### 2.4 三个工具放在一起看

```mermaid
graph TB
    subgraph DefendingCode
        A0["验证在执行器里"] --> A1["发现 agent<br/>造畸形输入"]
        A1 --> A2["PoC 字节"]
        A2 --> A3["独立验证容器<br/>重跑 · 3/3"]
        A3 --> A4["可执行判据<br/>编译 / sanitizer / 复现"]
        A4 --> A5["补丁 + 验证阶梯<br/>含再攻击"]
    end

    subgraph CodexSecurity
        B0["验证在隔离环境里"] --> B1["仓库分析"]
        B1 --> B2["可编辑威胁模型<br/>入口 · 信任边界 · 敏感数据"]
        B2 --> B3["按真实影响分类"]
        B3 --> B4["隔离环境复现<br/>可产出 PoC"]
        B4 --> B5["补丁提案<br/>对齐系统意图"]
        B2 -.->|"用户的调整回流"| B3
    end

    subgraph OpenCodeReview
        C0["强约束在确定性工程里"] --> C1["确定性文件筛选"]
        C1 --> C2["文件打包<br/>关联文件归并"]
        C2 --> C3["模板化规则匹配<br/>四级优先级链"]
        C3 --> C4["LLM agent<br/>只判语义"]
        C4 --> C5["外挂定位模块<br/>落到真实行号"]
    end

    style A4 fill:#e8f4ea
    style B2 fill:#e8f4ea
    style C3 fill:#e8f4ea
```

三张图里被标绿的，是**各自那套架构里真正承重的那个零件**。

---

## 三、选型矩阵

### 3.1 按你能接受的东西选

| 维度 | DefendingCode | Codex Security | Open Code Review |
|---|---|---|---|
| **形态** | 参考实现（开源代码库，需自己改造部署） | 托管服务（研究预览，按 token 计费） | 单二进制 CLI / npm 包 |
| **主打场景** | 已知漏洞类别的深度验证与修复 | 跨仓库的应用安全摸底与修复 | PR / 变更集的代码审查 |
| **上下文载体** | `THREAT_MODEL.md`（文件，可手改） | 威胁模型（界面上可见可编辑） | `--background` 业务上下文 + 规则文件 |
| **「判真伪」靠什么** | 可执行判据：编译退出码、sanitizer 输出、3/3 复现 | 隔离环境里的复现 | 模板化规则 + 外挂定位/反思模块 |
| **覆盖对象** | 以 C/C++ 内存漏洞为参考实现，可改造 | 整仓或单次提交 | diff，也可用 `ocr scan` 审整文件 |
| **是否产出可运行 PoC** | 是（find 阶段产出崩溃输入） | 是（配置贴合项目的环境时） | 否 |
| **是否直接改代码** | 生成 diff 供人审 | 只提案，可转 PR，不自动落库 | 默认不改，用户要求才改 |
| **召回率取向** | 靠多轮并集与「先修再找」提召回 | 靠提交级扫描铺量（30 天 120 万次提交） | **明确低于通用 agent** |
| **Token 成本形态** | 并行 agent 烧得快，有速率指引 | 按 token 计费 | 约为通用 agent 的 **1/9** |
| **最大约束** | 需要 Docker + gVisor，且需自己改造 | 托管、不可控内部实现 | **不是安全扫描器** |

### 3.2 OCR 那条「不适用」的边界必须说清

Open Code Review 自己划的边界很清楚，值得原样强调，因为它最容易被误用：

- **它不是安全扫描器。** 内置规则只覆盖少数几类（XSS、SQL 注入），**没有污点分析，也没有精选的 CWE 目录**。要当安全闸门用，该用专门的 SAST。
- **它不负责把意见发到 PR 上。** CLI 只输出到 stdout（文本或 JSON），不自己调 GitHub / GitLab API。仓库提供了 CI 配方，但写 token 要你自己管。
- **文件类型有白名单。** 上游仓实测：**144** 个扩展名可审，**70** 份规则模板（69 份语言/文件专属 + 1 份 `default.md` 通用兜底）。数据/DSL 密集的代码常没有语言专属指导。
- **默认模式每次审查都调外部（或自建）LLM**，代码会离开你的机器。

### 3.3 一个反直觉但重要的结论

看回矩阵会发现：**这三者不是三选一，而是可以在一条流水线里串起来。**

DefendingCode 的 `/triage` 技能被明确定位成**「跨轮次、跨扫描器」的那一层**——它的文档里直接说：你有一堆积压的告警（可能来自它自己、可能来自别的扫描器、也可能是几个月前的老 backlog），它都能吃进去做验证、去重、排序。这句话意味着它设计上就假设**上游会有别的工具**。

而 Open Code Review 的 delegate 模式更进一步：它把自己**降级成一套围栏**——文件选择、规则解析、覆盖要求、结构化报告由 OCR 的 CLI 提供，**语义判断交给你已有的编程 agent**，因此**不需要任何 API key**。

于是三种组合是自然成立的：

```mermaid
graph LR
    A["Open Code Review<br/>筛文件 · 定规则 · 落行号"] --> B["DefendingCode /triage<br/>跨工具去重 · 按前置条件定级"]
    B --> C["人工分诊<br/>+ Codex Security 式威胁模型校准"]
```

- **要审 PR、要行级精度、要省 token** → Open Code Review。
- **要的是「这个漏洞真的能触发」** → 需要执行验证，这块只有 DefendingCode 给的是可执行判据。
- **要的是「我这块业务的真实风险排序」** → 威胁模型这一层值得单独投时间，无论用谁扫。

---

## 四、还没到位的

这三个工具解决的是**误报与定位**问题，没有一个解决**漏报**问题，而且都不打算解决。

- **DefendingCode** 自己在 README 里讲得很直白：这个仓库是**参考实现，不是产品**，而且**不再维护、不接受贡献**。它的流水线按设计只对 C/C++ 内存漏洞开箱即用，换语言要自己改造（`/customize`）。它也明说自主分诊与打补丁**仍是未解问题**，很多合作方把这几步视为当前瓶颈，需要预留真实的工程时间。
- **Codex Security** 是**研究预览**形态，帮助文档里明确提到**按 token 计费**，且「如果扫描没有可用额度，扫描会暂停」。
- **Open Code Review** 是**快节奏发布**的项目（发版几乎每天），自定义规则的格式与配置面**耦合在它演进中的 CLI 上**——这是个真实的维护风险：工具的规则格式跟着 CLI 一起变。

还有一个三者共同的盲点值得点出：**它们都在「代码是可信输入」的假设下工作。**

DefendingCode 在这一点上做得最诚实，也最值得学：它明确说 pipeline 的 agent 会读到**目标派生数据**（ASAN trace 里含目标符号表里的函数名和路径、可利用性报告、构建输出），**恶意目标作者原则上可以在这些字符串里嵌指令**；它的缓解手段是「用每次调用随机分隔符把目标派生文本包进 `<untrusted_data>` 块，并要求 agent 把它当数据不当指令」——但文档自己说得很清楚：**这是缓解，不是保证**。而且它点名了**补丁 agent 是风险更高的一环**，因为它的输出是一份你可能真的应用到生产代码库上的 diff。

「用提示词围住不可信输入」这件事，在三家里只有 DefendingCode 正面处理了，而它的结论是：**不能只靠提示词，约束必须在代码里强制执行**。

---

## 五、小结

三个工具，一句话概括各自的重心：

- **DefendingCode** —— 别让模型判断漏洞是不是漏洞，**让它跑出结果**。验证是可执行判据，评审者是独立的。
- **Codex Security** —— 别让模型凭空猜风险，**先给它一份关于你的系统的、能改的地图**。上下文是一等输入。
- **Open Code Review** —— 别让模型猜该看哪、看哪行、该怎么套规则，**这些都做成确定性代码**。模型只判语义。

而它们共同的诚实是：**都在拿召回换精确**。选型的时候，先问自己的漏报代价有多大——这个答案决定了该往哪边调。

接下来三篇分别拆解每一个：[DefendingCode](/2026/12/07/defending-code-reference-harness/)、[Codex Security](/2026/12/07/codex-security/)、[Open Code Review](/2026/12/07/open-code-review/)。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| DefendingCode 的定位（参考实现、已停止维护、不接受贡献）、三个组成部分（skills / harness / detection & response）、七阶段流水线（Build / Recon / Find / Verify / Dedupe / Report / Patch）、Day 1 到 Week 2 的推进节奏、gVisor 沙箱与 egress 限制 | [anthropics/defending-code-reference-harness README](https://github.com/anthropics/defending-code-reference-harness) |
| 流水线各阶段的职责与判据（find 需 3/3 复现、grade 在全新容器只传 PoC 字节、judge 串行判重、report 由独立 grader 打分）、CLI 子命令与参数（`--runs` / `--parallel` / `--auto-focus` / `--stream` / `--novelty` / `--resume`）、速率指引（约 10K uncached input tokens/min、约 2K output tokens/min 每个 agent）、resume-on-error 与 20 次重试 | [docs/pipeline.md](https://github.com/anthropics/defending-code-reference-harness/blob/main/docs/pipeline.md) |
| 威胁模型的定义（threat 是架构属性、vulnerability 是具体实例）、三种模式（bootstrap / interview / bootstrap-then-interview）、「误报最常见的原因是缺少上下文」这一判断、read-only 性质 | [docs/threat-model.md](https://github.com/anthropics/defending-code-reference-harness/blob/main/docs/threat-model.md) |
| 验证阶梯四档判据与对应字段（`t0_builds` / `t1_poc_stops` / `t2_tests_pass` / `re_attack_clean` / `t3_style_score`）、风格档仅作参考不拦截、补丁率的公开评测数据（约 60% 过编译+复现、不到 15% 扛住模糊测试与差分测试）、静态模式产出 `verified: static_review_only` 标记、迁移式修复的五步工作流 | [docs/patching.md](https://github.com/anthropics/defending-code-reference-harness/blob/main/docs/patching.md) |
| 分诊的四件事（验证 / 去重 / 排序 / 归属）、去重的两遍策略（确定性一遍 + LLM 语义一遍）、严重度按前置条件映射、`--votes` 默认 3、`--auto` 使用偏向精确率的默认、分诊是「跨轮次跨扫描器」那一层 | [docs/triage.md](https://github.com/anthropics/defending-code-reference-harness/blob/main/docs/triage.md) |
| 发现与验证必须分开、验证器要在 find agent 没碰过的干净沙箱跑、模型会「满足验证器」的失效模式、按漏洞类别路由验证、不要让模型算 CVSS、要显式要求找同类变体、把发现固化成静态分析规则、先修再找优于单纯并行、日志作为可达性的地面真值、探针不等于事件 | [docs/best-practices.md](https://github.com/anthropics/defending-code-reference-harness/blob/main/docs/best-practices.md) |
| 沙箱的必要性（约束必须在代码里强制执行而不是靠提示词）、setup 与 attack 阶段网络分离、不可挂载含凭证路径、提示词注入的缓解手段与残余风险、补丁 agent 是风险更高的一环 | [docs/security.md](https://github.com/anthropics/defending-code-reference-harness/blob/main/docs/security.md) |
| Codex Security 的研究预览定位与适用用户、威胁模型可编辑、全仓扫描与提交扫描、隔离环境验证、按 token 计费与额度耗尽时暂停、RBAC 与权限开关、最佳实践建议、FAQ 中「不依赖 fuzzing 与签名扫描」「不自动改代码」「威胁模型可见可编辑」的说明 | [OpenAI 帮助中心 · Codex Security](https://help.openai.com/en/articles/20001107-codex-security) |
| Codex Security 的三阶段工作方式、可编辑威胁模型、按真实影响分类、沙箱化验证与 PoC 生成、补丁对齐系统意图、用户调整会回流以改进后续运行；30 天扫描 120 万次提交、792 个 critical、10,561 个 high、critical 占比不到 0.1%、噪声削减 84%（单案例）、严重度报高比率降 90% 以上、误报率降 50% 以上；前身是 Aardvark；开源项目报告清单与 14 个 CVE 分配 | [OpenAI · Codex Security: now in research preview](https://openai.com/index/codex-security-now-in-research-preview) |
| Open Code Review 的形态与来源（阿里内部官方助手孵化为开源）、基准数据（50 个开源仓库、200 个 PR、10 种语言、80+ 资深工程师、1,505 个标注缺陷）、约 1/9 token 与 Recall 低于通用 agent 的取舍、通用 agent 的三个痛点、确定性工程与 Agent 的分工、SARIF 输出、CI 集成（GitHub Actions / GitLab CI / GitFlic CI / Gerrit）、会话查看器、遥测 | [alibaba/open-code-review README](https://github.com/alibaba/open-code-review) 与[中文 README](https://github.com/alibaba/open-code-review/blob/main/docs/i18n/README.zh-CN.md) |
| 规则解析的四级优先级链与 `merge_system_rule` 语义、规则文件 JSON 格式、`ocr rules check` 预览、输出格式 `text` / `json` / `sarif`、预算参数（`--max-tokens` 默认 200000、`--max-tokens-budget` 及其超预算行为、`--analysis-max-tokens-budget`）、计划阶段阈值（50 行 / 100 行）、`--no-filter`、delegate 模式的能力边界、宿主 agent 对每条 OCR 意见应做复核的要求 | [skills/open-code-review/SKILL.md](https://github.com/alibaba/open-code-review/blob/main/skills/open-code-review/SKILL.md) |
| 仓库元数据（Anthropic 仓库 8,014 stars / 688 forks / Python / 未归档；Open Code Review 仓库 58,487 stars / 4,654 forks / Go / Apache-2.0） | [GitHub API · 两个仓库的元数据](https://api.github.com/repos/anthropics/defending-code-reference-harness) |
