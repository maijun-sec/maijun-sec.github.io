---
layout: article
title: "Earnie：SCANOSS 的下一代 AI 治理产品线"
date: 2026-12-04 22:05:00 +0800
tags: [AI 治理, Earnie, 供应链治理]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：这个系列的前六篇讲的都是引擎内部：指纹怎么生成、成分怎么认出来、知识库怎么存。**Earnie 是另一层**——它不是那套内核本身，而是把这套内核（外加依赖解析、密码学检测、AI 模型溯源）组织成一套**带门禁的工作流**的产品线。
>
> Earnie 扫描代码，找出开源成分、依赖、密码学使用和 AI 模型，把它们变成**可判定的发现（finding）**，再拿你自己写的**策略（policy）**去检查，产出**裁决（verdict）**：Pass、Warn、Needs approval 或 Block。同一套策略同时出现在三个地方——开发者机器上的自检、PR / MR 上的合并门禁、web 应用里的治理台账。
>
> 本篇的重心是 **AI 溯源**：AI 生成的代码里，模型权重从哪来、谱系怎么走、许可证冲突怎么判；以及**合并门禁**如何把「一次扫描」变成「一次裁决」。
>
> 最后一节回答「下一代在哪」：用官方迁移文档里新旧工具的逐项对照来论证，而不是空喊更强。同时如实写出**还没到位的部分**——AI 溯源不能自托管、没有离线模式、CWE 策略无法迁移、邮件通知尚未实现等等。

<!--more-->

前面六篇的落点都在**引擎内部**：指纹怎么算、候选怎么排序、行范围怎么合并、知识库怎么存、KB 怎么造出来。这篇往上走一层，讲的是**产品线**——同一个 SCANOSS 知识库，被包装成一套能进组织流程的治理产品。

## 一、这一篇的位置：Earnie 不是那个内核

### 1.1 前六篇讲的是「认出成分」

[工具介绍](/2026/12/04/scanoss-tool-overview/)那一篇里，SCANOSS 的引擎做的是一件很干净的事：拿指纹去知识库里查，吐出 JSON。[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)讲指纹怎么生成（原理在更早的[winnowing 算法](/2026/12/04/winnowing-algorithm/)那一篇），[快速比对算法](/2026/12/04/scanoss-fast-matching/)讲候选怎么收敛，[存储实现](/2026/12/04/scanoss-ldb-storage/)讲这些查询为什么在 LDB 里是常数时间，[知识库怎么造](/2026/12/04/scanoss-kb-generation/)讲数据是怎么灌进去的。

这些部件合起来解决的是一个**识别**问题：**这段代码属于哪个成分**。

但引擎本身有明显缺口——它没有状态，没有角色，没有时间。一次扫描跑完、输出一份 JSON 就结束了。接下来谁看、怎么决定、决定记在哪儿、三个月后怎么重放，引擎一概不管。

### 1.2 Earnie 做的是「认出之后怎么办」

治理要回答的是另一组问题：

| 问题 | 引擎能答吗 |
|---|---|
| 这条发现该批准还是该拒绝？ | 不能——引擎只报事实，不做判断 |
| 谁做的决定，什么时候，为什么？ | 不能——JSON 里没有署名和时间 |
| 三个月后还能不能重放这次裁决？ | 不能——没有存储，就没有历史 |
| 这条规则在写代码的时候就生效吗？ | 不能——引擎是被调用的，不是常驻的 |

旧工具线其实已经踩在这些痛点上，只是解法散落在好几个地方：Code Compare 把人的判断写进仓库里的 `scanoss.json`（**不记录谁做的、什么时候做的**）；Dependency-Track 单独存策略、违规和豁免；GitHub Action 每次 PR 报三个检查；pre-commit hook 管本地提交。**每件事都有工具，但没有一处是全局状态。**

Earnie 的定位就是把这些收成一处。官方文档里有一句话把这件事说得很直白：

> 「一个阻断 PR 的许可证规则，和编码 agent 写代码时拿到的是同一条规则，和审计员在项目历史里看到的是同一条规则。」

## 二、难题：扫描器给的是清单，治理要的是决定

### 2.1 四个断点

把「扫描 → 治理」的链路拆开，会看到四个断点：

| 断点 | 具体表现 |
|---|---|
| **发现与处置脱节** | 扫出来的东西没有状态。下次扫描重来一遍，上次批过的还得再批一次 |
| **决定没有落库** | 判断留在文件里（`scanoss.json`），或者只留在某个人的脑子里。没有署名、没有时间、没有理由 |
| **规则分散** | 策略在 Dependency-Track，声明在 `scanoss.json`，拦截在 hook，审计记录在邮件和聊天里 |
| **AI 这一层根本没有模型** | 模型权重文件、SDK 依赖、数据集加载器，任何清单里都不会有 |

第四条是新的。前六篇的东西默认前提是「代码是人写的、依赖是声明过的」，**AI 写代码打破了这个前提**：它会从训练记忆里带出大段代码，会引入清单里不存在的 SDK，会顺手拉一个模型文件进仓库。

### 2.2 AI 让断点更硬

**模型权重文件非常大，而且清单里没有。** 几百 MB 到几 GB 的 `.safetensors` / `.gguf` 塞在 Git 仓库里，靠 `package.json` 永远看不见。

**训练数据的来源只能靠声明。** 模型卡上作者写的训练数据集，Earnie 记录下来，但**明确不验证**。这是诚实的：没人能替你验证一个模型用了什么数据。

**微调模型的许可证不能只看它自己那份。** 一个在 Llama 3.1 基座上用 MIT 发布的微调模型，**仍然受 Llama 3.1 许可证约束**——微调者改不了基座的许可条款。这条第四节会展开。

## 三、方案：三个域、五个术语、一条流水线

### 3.1 三个域

Earnie 把发现分成三个域：

- **开源（open source）**——指纹匹配 + 读包清单里声明的依赖；
- **密码学（cryptography）**——代码和依赖里用到的算法、协议、证书、密钥材料；
- **AI 溯源（AI provenance）**——仓库里的 AI 模型文件，以及调用 AI 服务或 SDK 的代码。

**哪个域对你可见，取决于你的组织开通了哪些扫描器。** 没开通密码学的组织，密码学的页面、面板、策略字段和导出选项全部隐藏。这个「按组织开关」的设计贯穿整个产品——它也是自托管版本差异的根源（第八节）。

### 3.2 五个术语

| 术语 | 含义 |
|---|---|
| **Project** | 被治理的代码库，带着它的扫描、决定和规则 |
| **Scan** | 某个时间点上对这份代码的一次分析 |
| **Finding** | 一条待人审阅的结果：开源匹配、依赖、密码学资产、AI 模型。许可证和漏洞数据**挂在发现上**，不是独立发现 |
| **Policy** | 一条规则：匹配上之后怎么办——阻断、警告、还是要求批准 |
| **Verdict** | 策略检查的结果：**Pass / Warn / Needs approval / Block** |

还有第五个状态：**Not evaluated**（未评估）——项目还没有策略跑过时显示这个。**它不是 pass。** 后面自检、合并门禁、策略评估全都建立在「没评估 ≠ 通过」这条原则上。

### 3.3 从扫描到裁决的四步

```mermaid
graph TD
    A["① Detect 检测<br/>开源 · 密码学 · AI 溯源"] --> B["② Enrich 补全<br/>许可证 + 漏洞数据挂到每个成分上"]
    B --> C["③ Evaluate 评估<br/>每条发现对每条策略求值"]
    C --> D["④ Decide 裁决<br/>最坏结果胜出"]
    D --> E["Verdict<br/>Pass · Warn · Needs approval · Block"]
```

第四步是**最坏结果胜出**：一条阻断结果阻断整个变更。它决定了策略的组合语义——加一条 Block 策略只会让门禁更严，不会更松。

### 3.4 一套策略，三个地方生效

这是 Earnie 相对旧工具最结构性的变化：

| 场景 | 覆盖什么 | Earnie 做什么 |
|---|---|---|
| **开发中** | 编码 agent、Earnie CLI、Git hooks | 把项目策略给到 agent 或开发者，在提交前对改动文件跑**自检（Self-check）**。自检不产生发现 |
| **PR 与 CI** | GitHub PR、GitLab MR、CI 流水线 | 扫描这次变更，报一个结果：pass / warn / needs approval / block。把结果贴到 PR 上；CLI 在流水线里把它作为退出码返回 |
| **治理** | web 应用 | 维护每个项目的当前状态、态势（posture），从全量扫描更新，记录分诊历史，导出 SBOM 之类的清单 |

三处用的是**同一套策略**。这就是「一个政策，到处生效」的含义，也是它跟旧工具最本质的差别——旧工具里 hook 的判断逻辑和 Action 的检查逻辑是两份代码。

### 3.5 另外两个域给什么

三个域共用同一套「发现 → 策略 → 裁决」流程：

| 域 | 找到什么 | 额外给出的判断 |
|---|---|---|
| **密码学** | 四类资产：算法、协议、证书、密钥材料 | 严重度、**后量子状态**、出口管制信号；还能做**可达性分析**，分 Reachable / Not reached / Unknown |
| **依赖** | 清单、lockfile、工具链解析出的传递依赖 | 每个清单的**覆盖度**：Complete / Partial / Unknown。Partial 意味着「没列出来的包不一定不存在」 |
| **漏洞** | 挂在成分具体版本上的 CVE | **VEX 陈述**：Affected / Not affected / Under investigation / Fixed，由人声明；版本对不上的 CVE 标为**未确认**，**永远不参与门禁** |

## 四、AI 溯源：这一篇的重心

### 4.1 两类发现，性质完全不同

AI 溯源扫描器产出的是**两类**发现，它们的页面、决策和语义都不一样：

| 种类 | 是什么 | 页面 | 决策 |
|---|---|---|---|
| **模型发现（model finding）** | 仓库里的一个 AI 模型文件，或你在 Models 页面手工加进来的，带上已知的许可证、谱系和声明的训练数据集 | **Models** | **Wrong identification**（认错模型） |
| **AI 使用发现（AI-usage finding）** | 代码或清单里用到了 AI：一个 AI SDK、AI 依赖、agent、工具、嵌入模型、向量库、数据集加载器 | **AI usage** | **Wrong detection**（检测错） |

注意这两类**只有「认错了」这一个决策**。检测对了的东西不需要决策——**证据本身已经记录了它**。要放行一个真实的 AI 使用或模型，走的是**策略批准（Policy Approval）**。这个区分是有意的：**决策用来纠正误报，批准用来接受风险**，两件事不混。

### 4.2 怎么认出一个模型文件

扫描器不跳过二进制文件，而是把一批扩展名**当成模型权重**处理：

`.safetensors`、`.gguf`、`.bin`、`.pt`、`.pth`、`.pkl`、`.onnx`、`.tflite`、`.mlmodel`、`.h5`、`.keras`、`.pb`。

每一个都拿文件去 SCANOSS 的模型知识库里匹配，匹配结果给出：

- **Candidate component**——一个标识该模型的 purl；
- **Matched by**——怎么对上的，从 **Exact file hash** 一路降到 **File name only**；
- **Confidence**——**High / Medium / Low** 三档，**从不给原始分数**；
- **Related candidates**——分不开的那些已知模型；
- 知识库记的东西：**Model license**、**Lineage**（从哪些基座派生来的）、**Datasets**（作者在模型卡上声明的训练数据集，Earnie 记录但不验证）、**Model card**。

**置信度给档位而不给分数**：分数会被拿来卡阈值，档位不会——Low 依然是一个需要人看一眼的状态，不是自动拒绝的理由。

### 4.3 六种状态，以及「认不出」不等于「扫描失败」

每个模型文件都会产生一条发现，哪怕完全认不出来。状态说明发生了什么：

| 状态 | 含义 |
|---|---|
| **Identified** | 匹配上了模型知识库 |
| **Not identified** | 匹配跑了，什么都没找到 |
| **Declared, not verified** | 知识库知道这个模型的 Hugging Face 仓库，但你手工加的模型 Earnie 证明不了这些文件就是它的：哈希对不上，或者仓库是 gated 的、藏了哈希 |
| **Matching unavailable** | 这次匹配跑不起来：没有 SCANOSS API key、key 被拒、配额用完、服务不可达 |
| **Too large to fingerprint** | 文件超过模型大小上限 |
| **Git LFS pointer** | 仓库把模型存在 Git LFS 里，Earnie 只拿到指针，没有权重 |

这里有一条值得单独讲的设计：**认不出的模型不会让扫描失败，而且算「已扫描」而不是「已跳过」。** 覆盖率仍然是 full，这个文件仍然是一条发现——**「我搞不定」被表达成一条待办，而不是一次失败**。对一个要出审计证据的系统来说这是对的：漏报会变成「文件没被扫」这种无法解释的洞。

两个相关的坑：

**Git LFS。** 默认情况下 LFS 里的模型只报一个 **Git LFS pointer**。要真正下载权重并识别，得由 Operator 或 Admin 在项目 Scan Configuration 的 **AI provenance** 段打开 **Fetch Git LFS models**。文档说明了它**默认关闭**的原因：拉取 LFS 对象会**消耗仓库所有者的带宽配额**，所以只有明确选择开的项目才做。

**Gated 的 Hugging Face 模型。** 某些仓库（Llama 就是典型）要求账号先接受模型条款，Hugging Face 才会显示文件哈希。管理员要在 **Settings → Integrations** 的 **Hugging Face token** 段配置组织自己的 read token；Earnie 加密存储、只发给 `huggingface.co`、只在读取模型信息和文件清单时发。文档里有一句很关键：**SCANOSS 从不提供 token，也从不代你接受模型条款。**

### 4.4 谱系许可证：这一节最值得看

这是 AI 治理里最有意思的一条规则，也是 Earnie 做得比「扫一遍模型卡」深的地方。

> **微调、量化、合并、蒸馏、适配一个模型的人，没法给它换一个许可证。**

一个用 MIT 发布、却建立在 Llama 3.1 基座上的微调模型，**仍然受 Llama 3.1 许可证约束**。

Earnie 的做法是：**沿谱系最多向上追溯五层**，把每个祖先的许可证类别和自己的许可证类别比一遍，比较顺序是**从宽到严**：

**Permissive → Copyleft → Use restricted → Non-commercial → Proprietary**

**Copyleft 是唯一的例外**：share-alike 条款要求衍生作品保持 copyleft 许可证，所以一个 copyleft 祖先和**其他任何类别都冲突**——包括更严的那几个。合并出来的模型，**每一个父模型都算数**。

结果是四种状态：

| 状态 | 含义 |
|---|---|
| **conflict** | 某个祖先的许可证比模型自己的更严，或者祖先是 copyleft 而模型自己不是。**这时该遵守祖先的条款，不是模型的** |
| **consistent** | 每个祖先的许可证都知道，且没有更严的 |
| **unverified** | 某个祖先的许可证未知，或知识库没有记录——但没有已知祖先冲突。模型自己的许可证也可能是未知的 |
| **not_derived** | 知识库没记录基座模型 |

两个细节：

- **同类不算冲突**：MIT 覆盖 Apache-2.0 不会被标出来。
- **unverified 不是 consistent**。祖先许可证查不到，只能说「没发现冲突」，不能说「一致」。这个区别在合规语境里很值钱——「没查出来」和「查过了没问题」不是一回事。

还有一个诚实的边界：**如果模型是在这个比较功能存在之前扫的，它会一直读作 unverified，直到你重扫一次。**

### 4.5 策略怎么读这些字段

每条发现都带一个 **AI Provenance** 字段组 `finding.ai`。策略用 CEL 表达式读它：

| 字段 | CEL 路径 | 取值 |
|---|---|---|
| **AI Finding Kind** | `finding.ai.kind` | `model` / `usage` |
| **AI Model Status** | `finding.ai.model_status` | `identified`、`unidentified`、`declared`、`matching_unavailable`、`too_large`、`lfs_pointer` |
| **AI Model License Category** | `finding.ai.model_license_category` | `permissive`、`copyleft`、`use_restricted`、`non_commercial`、`proprietary`、`unknown` |
| **AI Model File Format** | `finding.ai.model_format` | `safetensors`、`gguf`、`onnx`、`pickle`、`keras`、`tflite`、`other`（`.pt` / `.pth` / `.bin` / `.pkl` 都算 `pickle`） |
| **AI Model Transform** | `finding.ai.model_transform_kind` | `fine_tuned`、`quantized`、`merged`、`distilled`、`adapter` |
| **AI Model Lineage License Status** | `finding.ai.model_lineage_license_status` | `conflict` / `consistent` / `unverified` / `not_derived` |
| **AI Model Ancestor / Ancestor License / Ancestor License Category** | `finding.ai.model_ancestor_purl`、`finding.ai.model_ancestor_license`、`finding.ai.model_ancestor_license_category` | 冲突时是**与本模型许可证冲突的那个祖先**；没有冲突时是**许可证已知的最严格的那个祖先**。祖先的许可证一概查不到时，这三个字段为空 |
| **AI Model Match Method / Confidence Band** | `finding.ai.match_method`、`finding.ai.confidence_band` | 匹配方式；`high` / `medium` / `low` |
| **AI Detection Type / Vendor / SDK / Provider** | `finding.ai.detection_type` 等 | AI 使用侧：用的是哪类、哪家、哪个 SDK、哪个提供方 |

有一处规则设计得很细：**Sentence builder 在 AI 字段上不提供否定**，只有 **AI Vendor** 例外。

原因很实在：「AI SDK 不是 openai」如果当成普通否定条件去求值，会把**所有不是 AI 使用的发现**也匹配上——条件是假的，表达式却成立。正确写法是把否定条件放在 **AI Finding Kind is usage** 和 **AI Vendor is not empty** 旁边。**AI Vendor** 因此额外提供 `is not` 和 `is not one of`，让你维护「批准过的厂商」白名单。

还有一个刻意的取舍：AI 策略**必须先有 AI 溯源扫描器跑过**才能求值。如果某次扫描跳过了它，这条策略报的是 **Not evaluated**，**绝不是 pass**。

### 4.6 八个内置模板

| 模板 | 动作 | 匹配对象 |
|---|---|---|
| **Require review of unidentified AI models** | 要求批准 | 任何非 Identified 状态，或仅按文件名匹配上的模型 |
| **Block non-commercial AI model licenses** | 阻断 | 非商用许可证的模型 |
| **Require review of restricted or unknown AI model licenses** | 要求批准 | 受限或未知许可证的模型 |
| **Block model formats that run code on load** | 阻断 | 基于 pickle 的格式（加载即执行代码） |
| **Require review of models from restricted publishers** | 要求批准 | 你指定的发布者清单，**默认为空** |
| **Warn on derived AI models** | 警告 | 微调、适配器、合并、蒸馏出来的模型 |
| **Warn on AI model licenses that conflict with their lineage** | 警告 | 许可证比祖先宽松、或丢掉 copyleft 祖先 share-alike 条款的模型（`conflict` 状态），`unverified` **不**被标记 |
| **Enforce approved AI vendors** | 要求批准 | 不在白名单上的厂商，**默认为空** |

两个「默认为空」的清单值得注意：**第一次评估会标出所有在用的厂商**和所有在用的发布者。这是有意的——先看到全貌，再决定收窄。

### 4.7 在 SBOM 里长什么样

每个被识别出的模型都会导出成一个 CycloneDX `machine-learning-model` 组件，带上 purl、SHA-256 哈希、许可证、谱系和模型卡。**谱系里的每个基座模型都作为 pedigree ancestor 列出，最多五层**。

两条边界：

- **没识别出的模型、以及被标了 Wrong identification 的模型，都不导出。**
- **SPDX 描述不了 AI 模型**，所以它们只出现在 CycloneDX 文档里。

导出时选 **AIBOM**，或者在 **Customize contents** 里打开 **AI models**。

## 五、合并门禁：把「扫描」变成「裁决」

这一节是「治理」相对「扫描」的关键跃迁。

### 5.1 触发时机与判据

合并门禁（merge gate）是 Earnie 对「这次变更能不能合」的裁决。有人开或更新 PR 时，Earnie 扫描这次变更，拿发现去对项目策略，然后把结果报上去。

**判据只有一条：这次 PR 引入的发现决定检查结果。**

默认分支本来就有的发现会列在摘要评论里，但**它们不挡这个 PR**；为了分清哪些是新引入的，Earnie 拿这个 PR 和**默认分支最近一次已完成的扫描**做比较。

含义是：**存量问题不阻塞增量变更**。否则第一次接入门禁就会被历史积压压死。

### 5.2 检查结果

| 检查显示 | 结果 | 含义 |
|---|---|---|
| **Passed** / **No policy findings from this change** | 成功 | 所有生效策略都过了 |
| **Passed with warnings** | 成功 | 有警告，但没人阻断 |
| **No policies apply** | 成功 | 项目上没挂策略 |
| **Blocked by policy** | 失败 | 有策略阻断了这次变更 |
| **Approval required** | 失败 | 有一发现需要策略批准才能合 |
| **Evaluation failed** | 失败，或 advisory 模式下为中性 | 扫描失败，或策略因证据缺失无法求值 |
| **Base branch moved** / **No baseline to compare against** | 中性 | 无法与默认分支比较 |
| **Scan cancelled** | 已取消 | 扫描被停了（比如 PR 在扫完之前关了） |

扫描过程中检查显示 **Earnie is scanning this change**。

**关键一句：中性永远不是通过。** 它意味着 Earnie 既没发现问题，**也没放行任何东西**。文档里那句「A neutral check is never a pass」值得贴在墙上。

### 5.3 门禁靠谁执行

这一节是很多人踩坑的地方，文档也写得最细。

**Earnie 的检查只有在代码托管平台强制执行它的时候，才真的挡得住合并。** 其他所有地方，这个连接都是**咨询性的（advisory）**：Earnie 照样发检查、照样发评论，但摘要评论和扫描页会写明「Earnie recommends blocking. This connection cannot enforce it.」

- **GitHub**：发布 `Earnie` 检查本身不挡合并，得把它加进分支规则集或分支保护里的 required status check。Earnie 会自己读这个设置——**在 `Earnie` 检查被要求的地方门禁才真的挡，其他地方一律是建议**。读不到设置时（比如 GitHub 把经典分支保护规则对 app 隐藏了）就退化成 advisory。设置改动大约五分钟内生效。
- **GitLab**：**commit status 本身不会挡合并。** 只有通过 external status check 才能挡，而那需要 GitLab Ultimate，并且要在项目里打开「Status checks must succeed」。另外 GitLab **没有中性状态**——中性会显示成 success。

还有一个反直觉的后果：**被跳过的 PR 根本没有检查。** 如果 Earnie 是 required status check，一个被跳过的 PR 就永远拿不到它，也就永远合不了。

### 5.4 三条出路

策略阻断了一个 PR，总得有人做决定。Earnie 记录这个决定，摘要评论和行内评论都会展示**发现、触发的规则和证据**。三条路：

1. **修掉它**——升级或替换成分，推送变更，下次扫描重新求值，门禁自动放行。
2. **纠正发现**——发现本身是错的（比如你自己的代码匹配上了它自己的公开版本）。分诊掉它，比如标成 Mark original。
3. **请求批准**——风险真实、已知、被接受。

第三条要填的东西，是一套完整的「例外记录」：

- **Justification category**（为什么这条发现不适用或可接受）：Component not present、Vulnerable code not present、Vulnerable code not in execute path、Vulnerable code cannot be controlled by adversary、Inline mitigations exist、Fixed、Under investigation、Incorrect data、Other；
- **Justification**：你自己的书面理由；
- **Expiry**：**30 天（默认）**、90 天、自定义日期，或者「No expiry（不推荐）」。

两条约束值得记：**一个发现对一条策略同时只能有一个待批或在效的批准**；**批准只覆盖一个发现对一条策略**，不覆盖同一成分的别的发现，也不覆盖同一条发现下的别的策略。

**批准一旦生效，PR 上的检查会立刻更新，不需要重新推送、不需要重新扫描。** 扫描、发现、被判时的策略版本都不变，变的只是批准。但检查变绿的前提是**所有还挡着门禁的违规都被批准覆盖**——少一条就还是红的。

撤销批准同样立刻生效，方向相反。

### 5.5 失败时 fail closed

扫描失败或策略无法求值时，检查显示 **Evaluation failed**。项目级的 **When a scan fails** 决定它怎么办：

- **Block**（默认）——发成失败，PR 一直等到有一次扫描成功。
- **Advisory**——发成中性，标题是「Evaluation failed (advisory, not blocking)」，挡不住任何东西。

文档建议得很实在：**选 Advisory 的场景是 Earnie 侧的问题**（宕机、限流）**不该把所有 PR 都堵在一个 required check 后面**。但注意——**不管哪种模式，阻断或需要批准的策略照样让检查失败。**

这条设计的价值在于：**「工具坏了」不会被当成「没问题」。**

## 六、MCP：把治理能力交给 Agent 的可编程接口

### 6.1 为什么这件事本身是治理的一部分

旧工具线里，AI 写代码时 agent 对你的许可证政策**一无所知**：它从训练记忆里带出一段 GPL 代码、引入一个未声明的依赖，你只能在 PR 上才知道——而这时人已经写完了，改的成本最高。

Earnie 的 MCP 让 agent 在**写代码的时候**先读到策略（**以自然语言规则的形式**，不是让 agent 去读 JSON），写完或改完立刻调用一次自检，当场改掉问题，而不是等 PR 评论。

**「规则在什么时候进入流程」，是治理和扫描的分界线。** 扫描是事后审计，治理是事前约束。MCP 是把「事前约束」接到 agent 的工具链上。

### 6.2 三段结构

| 组成 | 是什么 |
|---|---|
| **你的 AI 客户端** | 你用的编码 agent，比如终端里的 Claude Code、VS Code 里的 Copilot |
| **Earnie 的 MCP 服务器** | 你自己 Earnie 的一部分，地址是 Earnie 地址加 `/mcp/v1`，比如 `https://your-company.earnie.dev/mcp/v1`。它提供一组**工具**，每个工具是一个具体的问题或动作 |
| **API key** | 每次请求都带的凭据。**它决定 agent 能看见哪些工具、能触达哪些项目** |

**你不直接调这些工具。** 你用自然语言问 agent（比如「这个项目现在是被卡住的吗？」），agent 自己决定调哪个工具、填什么参数。

连接建立时，Earnie 还会给 agent 灌一小段说明：会话开始先读策略、展示代码前先检查、策略保存前先 dry-run。

CLI 另外加了三样东西：

- **Session context**——用户级 hook 在会话开始时找到当前 checkout 对应的项目，把项目和策略作为 plain rules 交给 agent，**不写任何文件**；
- **Review hooks**——Claude Code 和 Codex 的 hook 在 agent 每轮结束时自动把改动文件送去自检；
- **仓库内的政策块**——`earnie mcp setup --repo` 把策略提交进 agent 读指令的文件（`CLAUDE.md` 或 `AGENTS.md`），适合没有用户级 hook 的客户端。

### 6.3 工具：按能力分组

MCP 工具表很长，按能力看只有四组：

| 组 | 代表工具 | 干什么 |
|---|---|---|
| **问现状** | `earnie_project_posture`、`earnie_search_findings`、`earnie_get_finding`、`earnie_dependency_paths`、`earnie_list_vulnerabilities` | 读态势、搜发现、读单个发现、解释传递依赖怎么进来的、列 CVE |
| **读与试规则** | `earnie_policy_context`、`earnie_policy_catalog`、`earnie_list_policies`、`earnie_check_policy`、`earnie_try_policy` | 把策略读成自然语言规则、列出可读字段和模板、检查草稿、**不保存地试跑** |
| **动手** | `earnie_review_code`、`earnie_export` / `earnie_export_bom`、`earnie_triage_finding` / `earnie_bulk_triage`、`earnie_save_policy` / `earnie_attach_policy`、`earnie_policy_approval` | 评审代码、导出 SBOM、记录分诊决策、改策略、请求与裁决批准 |
| **看基础设施** | `earnie_list_scm_connections`、`earnie_get_integrations_status`、`earnie_test_scanoss_api_key` | 查 GitHub / GitLab 连接是否健康、查集成状态、验 SCANOSS API key |

几个值得说的：

**`earnie_review_code`** 接受改动后的文件列表**或者**一个 unified diff（**二选一，不能都传**）。每个文件都要有路径，哪怕编一个 `snippet.go`——因为**策略依赖文件扩展名和清单文件名**。每次调用产生一次自检。它**不评审 AI 模型文件**：模型是在仓库扫描时识别的。上限是**一次 200 个文件、每文件 512 KiB、总共 1 MiB**；默认每个 key 每分钟能起 30 次评审。

**`earnie_try_policy`** 不保存任何东西，只回答「这条规则在 billing-service 上会阻断 340 条发现里的 12 条」，并列出最多十条命中的发现和各自命中的条件。**写策略先 dry-run 再保存**，是这套接口的核心工作流。

**`earnie_policy_approval`** 一个工具管四种动作：list / request / decide / revoke。它和 web 应用、REST API **调的是同一个服务**，所以检查、门禁更新、通知、审计记录完全一致。

有一条硬约束值得单独拎出来：**没有任何工具接受或返回密钥。** 需要密钥的渠道（webhook 签名密钥、Slack / Teams URL、邮箱密码）会以**禁用状态**保存并给一个链接，人去 **Settings → Notifications** 里填。

### 6.4 权限即边界

key 决定 agent 能看见什么：**没有的工具根本不出现在列表里**；硬调会被拒绝，并报出缺哪个权限。

几处边界写得很清楚：

- **Coding agent (MCP) 预设**能读项目、策略、发现、扫描，也能提交扫描。配合 CLI 用时，**同一个 key 能启动一次会改变项目发现的完整扫描**——文档说「把它当成 CI key 对待」。它**不含** `policies:write`，所以 agent 不能自己保存或挂载策略。
- **agent 的分诊决策立刻生效**——发现关闭、门禁影响立刻更新。Earnie 把它标记为**待人工复核**，审计记录归到 key 的名下。
- **MCP 下的批准人规则比组织设置更严**：**同一个 member 提出的请求，同一个 member 永远不能自己裁决**，无论组织的「Require a different approver」怎么配。
- **service account 的 key 不能做批准类写操作**，因为它不指向任何人，只能 list。

### 6.5 客户端边界

- **VS Code 目前还没有 hook**（它的 hook 支持还在 preview），只能用 `--repo` 的政策块。
- **Cursor 没有用户级 hook**，session context 和 review hook 都得靠 `--repo`。
- **Claude.ai 和 ChatGPT 只有有限支持**：它们从厂商云侧连过来，你的 Earnie 必须能被公网访问；而且它们期望 OAuth 登录，**Earnie 目前不提供**。
- **Codex 要在 `/hooks` 里手动批准 hook 之后才会跑。**

## 七、下一代在哪：一次具体的接口迁移

这一节不讲功能对比，讲**接口**：从 scanoss-py / Code Compare / GitHub Action 迁到 Earnie，每一处接口变了什么。官方迁移文档给了一份逐项对照，那就是证据。

### 7.1 旧工具各自干一件事

旧工具线的形态是「一个工具一件事，自己接线」：pre-commit hook 每次提交查一遍、scanoss-py 在本地扫并把结果写进 `.scanoss/results.json`、Code Compare 桌面工具看结果并把判断写进 `scanoss.json`、GitHub Action 每次 PR 报三个检查、Dependency-Track 单独存策略和豁免。

对照表：

| 原来 | 在 Earnie 里 |
|---|---|
| `scanoss/pre-commit-hooks` 钩子，跑 scanoss-py，任何未声明的匹配都拦住提交 | Earnie pre-commit 钩子，用**自检**按项目策略检查暂存的改动 |
| 在 Code Compare 里审阅匹配，决定写进 `scanoss.json` | **Review Workspace 里的分诊**。每条决定记录**谁做的、什么时候、为什么** |
| `scanoss.json` 里的跳过规则等设置 | **Scan Configuration**（项目级或组织级）。Earnie 仍然读你提交的 `scanoss.json`，但**从不改它** |
| code-scan GitHub Action，在你自己的 CI 上跑 scanoss-py | Earnie GitHub App 或 GitLab 连接，在你的 Earnie 环境里扫每次推送和 PR |
| 三个 PR 检查：`Policy Check: Copyleft`、`Policy Check: Undeclared`、`Policy Check: Dependency Track` | **一个叫 `Earnie` 的检查** |
| 行内评论 + PR 评论 + job summary | 一条持续更新的摘要评论，加上 PR 新增行上的行内评论 |
| `scanoss-py convert`（CycloneDX / SPDX Lite / CSV） | **SBOM 快照**（CycloneDX 1.7 和 SPDX 2.3 Lite），外加可读报告、notice 文件等；`earnie export` 能在流水线里下载 |
| `scanoss-py export dt`（上传到 Dependency-Track） | **不用传了**。Earnie 自己保存每个项目的成分、许可证和漏洞 |
| Dependency-Track 的策略和违规记录 | **组织级策略**，挂到项目上；例外只有**策略批准**一种形式 |

### 7.2 真正变了的三件事

**第一，产物从「文件」变成「服务端状态」。** 旧流程要改 `scanoss.json`、提交、推送；Earnie 里你在 web 应用做决定，**PR 上的检查直接更新，不用推送**。改代码本身还是得推送（Earnie 得扫到变更），但决定不用。

**第二，检查从三个变成一个，而且名字必须精确。** 这里有个很具体的坑：**分支保护是按检查的准确名字等待的。** 删掉旧 workflow 但旧检查还挂在 required 列表里，每个 PR 会永远等它；新旧都留着，每个 PR 会被检查两遍。官方给的迁移动作是**三件事一起做**：把 `Earnie` 加为 required status check、移除三个 `Policy Check: *`、在一个 PR 里删掉 code-scan workflow 再合，并且**在合那个 PR 的时候改分支保护**。

**第三，语义变了：确认 ≠ 接受。** 这是最容易踩的语义变化，文档专门用了一个警告框：

> 在 Code Compare 里，include 一个成分等于「声明过了」，这就足以通过「未声明成分」的检查。**在 Earnie 里，`Confirm match` 只是记录「这个匹配是真的」。这条发现仍然计入你的策略**，所以一条 copyleft 策略照样会标出一个已确认的 GPL 成分。**只有 `Mark original` 才把发现移出门禁**，而它的意思是「这是我们自己的代码」，不是「我们接受这个成分」。要接受一个真实存在、却被策略标记的成分，得去请求策略批准。

这条差别直接决定迁移期的行为：**确认过的成分会突然开始被策略拦。** 这不是 bug，是两个工具对同一个动作的语义不同。

### 7.3 迁移分五个阶段

官方把迁移拆成五段，每段有明确的完成判据：

1. **连接并扫描**——接上 GitHub App 或 GitLab token，导入仓库，每个仓库变成一个项目。完成判据是每个项目都有一次**全量覆盖**的默认分支扫描。
2. **把已有的认定搬过来**——Earnie 每次扫描都会读仓库里的 `scanoss.json`，所以不用导入：`bom.remove` 变成 **Mark original**，`bom.replace` 变成 **Replace component**（需要版本，缺版本的条目会被跳过），`bom.include` 变成 **Confirm match**，跳过规则变成项目的跳过模式。
3. **重建策略**——把 Dependency-Track 的策略手工翻成 Earnie 策略。
4. **切换门禁**——一个仓库一个仓库地换 required check。
5. **迁移开发侧工具**——装 Earnie CLI，换掉 pre-commit 钩子。

**在第 4 阶段之前，旧工具继续检查你的 PR，所以对开发者没有任何变化。** 文档也说得很直接：**Earnie 没法帮你把新旧结果做对比**，第 3 阶段要自己核对。

还有一条差别：仓库里的 `bom.ignore` 和 `bom.exclude`（隐藏匹配）**不再被应用**——Earnie 会把每个匹配都显示成发现让你决定，而不是藏起来。

## 八、代价与边界：还没到位的部分

### 8.1 AI 溯源目前不能自托管

这是**最大的一条限制**：**AI 溯源只在 SCANOSS 托管 Earnie 时可用**，自托管安装器会**直接拒绝 `ai` 扫描器**。

后果是：完全在你自己网络里跑的那套部署，**拿不到 AI 溯源这一整个域**——没有模型识别、没有 AI 使用发现、没有 AIBOM 导出、没有 AI 策略字段。

### 8.2 没有离线模式

「扫描从开发者的机器上搬走了」——CLI 把代码送到**你的 Earnie 环境**去扫，这是**设计如此**，文档明确说**没有离线模式**。对不能出内网的团队，这条和上一条叠加是硬约束。

### 8.3 迁移有不可自动化的部分

| 限制 | 说明 |
|---|---|
| **CWE 策略无法迁移** | Earnie 没有 CWE 数据，编辑器会拒绝一条读 CWE 字段的策略。别重建 CWE 策略 |
| **策略不会自动迁移** | 没有导入 Dependency-Track 策略的工具，只能手工重写 |
| **一条 copyleft 策略会变成两条** | Earnie 拆成强、弱两个，行为还不一样（强 copyleft 要求批准，弱 copyleft 只警告）。**只开强的那条，旧的弱 copyleft 检查就悄悄没了** |
| **一个例外只覆盖一个发现** | 同一成分出现在很多文件里，每条被标记的发现都要单独批准 |
| **不能只扫仓库的一部分** | monorepo 里想排除某些部分，只能用跳过模式 |

### 8.4 语义和通知上的空缺

- **没有邮件或聊天通知**——结果只出现在 PR 和 Earnie 里，依赖 Dependency-Track 通知的团队得自己补。
- **告警渠道的密钥必须人工配置**——任何工具都不接受也不返回密钥。

### 8.5 自托管的硬件和系统门槛

| 项 | 要求 |
|---|---|
| 操作系统 | 64 位 Linux，**x86-64（amd64）**。**镜像没有 ARM 版** |
| Docker | Docker Engine **29 或更高**，加 Compose v2 插件 **2.20 或更高**；安装器会拒绝更老的引擎（密码学沙箱在上面跑不起来） |
| 数据库 | **PostgreSQL 16**，不需要扩展，也不需要别的数据存储或消息队列——作业队列就在同一个库里 |
| 内存（只做开源匹配） | 最低 2 vCPU / 4 GB，推荐 2 vCPU / 8 GB |
| 内存（开密码学） | 最低 8 vCPU / 32 GB，推荐 16 vCPU / 32 GB。API 和 web 应用要 2 vCPU / 4 GB，密码学再加 26 GB |
| 磁盘 | 数据卷 **50 GB 起**，大组织或仓库多的话 200 GB；镜像约 10 GB |
| 端口 | 443（HTTPS：web、API、CLI、MCP 客户端、Git webhook）和 80（跳转、证书签发） |

还有一条安全提示值得记：**Docker 发布的端口会绕过 ufw。** Earnie 一启动，80 和 443 就在所有地址上开着，哪怕主机防火墙拦着。要限制访问，得在前面放一层防火墙（比如云厂商安全组），或往 Docker 的 `DOCKER-USER` 链里加规则。

### 8.6 「完全本地」还不是真的完全本地

即使选完全 on-premises，**匹配文件内容还是从 `api.scanoss.com` 取**——本地装的 SCANOSS 目前没法提供这部分内容，发出去的只有匹配文件的哈希。

而且 **Earnie 不支持气隙网络**：需要出站访问 SCANOSS API、发布包和容器仓库、CISA 的 KEV feed，以及（开密码学扫描时）依赖的包仓库或你自己的镜像。

### 8.7 自检的 Pass 不等于合规

这一条单拎出来，因为它最容易被误读。

自检**只看它拿到的那些文件**，所以覆盖率**永远是 Partial**。策略没给出结论时，文档会列一张「未评估」清单并说明原因：证据补全缺失、求值出错、不适用，或者**这次这个扫描器根本没跑**。

一句话：**Pass 的意思是「我审过的东西没有违反策略」，不是「这次变更满足项目要求的全部内容」。** 决定合不合的始终是 PR 上的门禁。

自检只保留 **30 天**就清掉，连同检测一起；但它的轨迹是从审计日志读的，所以**比运行本身活得久**。

### 8.8 还有一处人不能省

CRA（欧盟《网络韧性法案》）的报告流程里，**Earnie 永远不会替人向 ENISA 提交报告**——制造商自己决定某个暴露要不要报。agent 可以填表、可以记录提交动作，但**起表的是人的决定**，而且只有 Admin 能确认暴露，确认那一刻才起 24 小时和 72 小时两个时钟。

## 小结

Earnie 是**产品线**，不是那个内核。前六篇讲的那套识别能力（[指纹](/2026/12/04/scanoss-fingerprint-summary/)、[比对](/2026/12/04/scanoss-fast-matching/)、[存储](/2026/12/04/scanoss-ldb-storage/)、[建库](/2026/12/04/scanoss-kb-generation/)）在 Earnie 里是**零件**，不是产品。

它做的三件事：

**把发现变成可判定的对象。** 每个成分、每条依赖、每个密码学资产、每个 AI 模型，都是一条有状态、有证据、可被策略求值的 finding。

**把规则变成流程上的卡点。** 合并门禁让「一次扫描」变成「一次裁决」：PR 引入的发现决定检查结果；阻断有三条出路；批准是一条有署名、有理由、有到期日的记录；**评估失败时默认 fail closed**；**中性永远不是通过**。

**把介入时机提前到写代码的那一刻。** MCP 让编码 agent 在动笔前就拿到政策，写完立刻自检——这是治理和扫描的分界线。

**「下一代」体现在接口形态上，不是功能数量上**：产物从文件变成服务端状态；三个检查变成一个，而且名字必须精确匹配；**确认不再等于接受**；策略从项目私有变成组织共享、挂载生效。

而**还没到位的部分同样清楚**：AI 溯源不能自托管，没有离线模式，CWE 策略迁不过来，一条 copyleft 策略会裂成两条，通知只到 PR 和 Earnie，自检的 Pass 永远只是局部结论。

AI 治理这条线还很长——[成分解析](/2026/12/04/scanoss-decoration/)、[目录级匹配](/2026/12/04/scanoss-hfh-matching/)、[高精度片段匹配](/2026/12/04/scanoss-hpsm/)、[输出侧](/2026/12/04/scanoss-sbom-output/)、[加密算法检测](/2026/12/04/scanoss-crypto-finder/)、[生命周期状态](/2026/12/04/scanoss-lifecycle-status/)分别对应识别精度、输出证据和另两个域。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| Earnie 的定位、三个域、五个术语、扫描到裁决四步、一套策略三处生效 | [SCANOSS 文档 · What Is Earnie?](https://docs.scanoss.com/en/latest/earnie/introduction) |
| AI 溯源的两类发现、模型扩展名、匹配与置信度、六种状态、谱系许可证规则、`finding.ai` 字段、八个模板 | [SCANOSS 文档 · AI Provenance](https://docs.scanoss.com/en/latest/earnie/using-earnie/ai-provenance) |
| 合并门禁的判据、检查结果表、执行条件、三条出路、策略批准的字段与覆盖范围 | [SCANOSS 文档 · When the Gate Blocks a Merge](https://docs.scanoss.com/en/latest/earnie/using-earnie/merge-gate) |
| 自检不产生发现也不改变态势、覆盖率恒为 Partial、保留 30 天后清掉但轨迹留在审计日志 | [SCANOSS 文档 · Self-Checks](https://docs.scanoss.com/en/latest/earnie/using-earnie/self-checks) |
| MCP 的定位与三段结构、CLI 增加的三样东西、客户端支持与限制 | [SCANOSS 文档 · Earnie MCP](https://docs.scanoss.com/en/latest/earnie/mcp/overview) |
| 工具清单与分组、`earnie_review_code` 的上限、`earnie_try_policy`、批准人规则、权限要求 | [SCANOSS 文档 · Using Earnie Through MCP](https://docs.scanoss.com/en/latest/earnie/mcp/tools) |
| 新旧工具逐项对照、五个迁移阶段、`scanoss.json` 条目语义、CWE 策略无对应 | [SCANOSS 文档 · Migrating from SCANOSS Tools](https://docs.scanoss.com/en/latest/earnie/migrating/from-scanoss-tools) |
| on-premises 仍需从 `api.scanoss.com` 取匹配文件内容、不支持气隙网络 | [SCANOSS 文档 · Deployment Options and Data Flow](https://docs.scanoss.com/en/latest/earnie/deployment) |
| 自托管硬件与软件要求、端口、Docker 绕过 ufw | [SCANOSS 文档 · Self-Hosting Requirements](https://docs.scanoss.com/en/latest/earnie/self-hosting/self-hosting-requirements) |
| AIBOM 的导出方式（Customize contents 里的 AI models 开关） | [SCANOSS 文档 · Exporting an SBOM](https://docs.scanoss.com/en/latest/earnie/evidence/exporting-sboms) |
| 项目的 Scan Configuration 里的 AI provenance 段 | [SCANOSS 文档 · Scan Configuration](https://docs.scanoss.com/en/latest/earnie/using-earnie/scan-configuration) |
| 密码学资产种类、可达性、严重度与后量子状态 | [SCANOSS 文档 · Cryptography](https://docs.scanoss.com/en/latest/earnie/domains/cryptography) |
| 依赖清单的覆盖度语义（Complete / Partial / Unknown） | [SCANOSS 文档 · Dependencies](https://docs.scanoss.com/en/latest/earnie/using-earnie/dependencies) |
| VEX 陈述的状态与理由、版本对不上的 CVE 标为未确认且不参与门禁 | [SCANOSS 文档 · Vulnerability Statements](https://docs.scanoss.com/en/latest/earnie/using-earnie/vulnerabilities) |
