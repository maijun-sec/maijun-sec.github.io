---
layout: article
title: "AI-BOM：模型和数据集的清单格式，SPDX 与 CycloneDX 怎么写"
date: 2026-12-03 00:05:00 +0800
tags: [AI 清单, SBOM, SPDX]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：软件物料清单（SBOM）回答的是「这个软件用了哪些组件、哪些组件有已知漏洞」。AI 系统要回答一组平行的问题：模型是哪一版、用哪些数据训的、数据从哪来、里面有没有个人信息、做过什么风险评估、推理要多少能耗。**AI-BOM（AI Bill of Materials，AI 物料清单）** 就是承载这些答案的机器可读清单。
>
> 读完你会拿到三样东西：一是 **AI-BOM 现在到底有几套格式**——不是一个，而是三套并行，其中两套已经是正式规范，一套还在孵化；二是 **SPDX 3.0.1 与 CycloneDX 1.6/1.7 分别怎么表示模型和数据集**（按字段拆开讲，不是笼统地说「都能记」）；三是 **官方组织在推什么**——OWASP 的 ECMA 标准化、Linux Foundation 主导的 SPDX profile 化、OWASP AIBOM 项目自己的格式工作流，以及一件必须先说清的事：**OWASP AIBOM 的格式规范目前还没有发布**。
>
> 本文出现的每一个字段名、版本号和日期都取自规范原文或官方发布稿，文末逐条给了出处。

<!--more-->

## 一、先把「AI-BOM」这个词拆开

SBOM 的逻辑很朴素：一个软件用了哪些组件、版本是什么、有没有已知漏洞——把它写成一份机器可读的清单，就能拿去和漏洞库比对、和准入策略对齐、和许可证清单核对。

AI 系统要回答的是一组平行的问题，只不过对象换了：

| 要回答的问题 | 在 AI 里的具体形态 |
| --- | --- |
| 这个东西是哪一版？ | 模型版本、微调轮次、权重文件的哈希 |
| 它由什么构成？ | 训练数据、数据处理脚本、基础模型 |
| 里面有没有已知问题？ | 数据投毒、被污染的开源权重、有漏洞的推理运行时 |
| 有没有合规风险？ | 数据集里有没有个人信息、许可证能不能用、有没有做过风险评估 |
| 代价有多大？ | 训练、微调、推理各消耗多少能源 |

把这些答案组织成一份清单，就是 AI-BOM。**它的价值不在于「多一个文档」，而在于让上面那张表里的每一格都能被机器读出来。** 人工写的模型卡是给人看的；AI-BOM 是给流水线、扫描器和策略引擎看的。

但有一个前提必须先说清楚：**AI-BOM 不是一个标准，它现在是三套并行的东西。**

1. **SPDX 3.0.1 的 AI profile 与 Dataset profile** —— 已经发布的正式规范，Linux Foundation 托管。
2. **CycloneDX 1.6 / 1.7 里的模型与数据组件** —— 已经发布的正式规范，OWASP 基金会托管，已进 ECMA 标准化。
3. **OWASP AIBOM 项目自己的格式** —— 孵化中的工作，格式规范**尚未发布**。

下面先把前两套的字段讲清楚，再讲第三套现在在做什么。

（**这里说的三套，指的是「把模型和数据集汇总成一份可审计清单」这一类格式。** 它们旁边还有另一族格式——数据集打包与自描述那一类，另有 BagIt、Data Package、RO-Crate、ML Croissant 等规范——两族不是竞争关系：清单族回答「系统里有哪些组件、彼此什么关系」，打包族回答「这个数据集内部长什么样、怎么被 ML 框架加载」。两族的完整对照见 [《AI 模型生产线：端到端要建哪些能力，业界做到哪一步了》](/2026/12/03/ai-model-production-line/)。）

## 二、SPDX 3.0.1：把 AI 做成两个独立的 profile

### 2.1 为什么 3.0 是一次重写，而不是加字段

SPDX 2.x 的数据模型是「扁平的 Package」：一个包有名字、版本、许可证、哈希，组件之间靠一小撮关系类型连起来。这套模型描述源代码和二进制很好用，但**没有地方放「这个模型是怎么训出来的」「这份数据是怎么收集的」**——它没有为「模型」和「数据集」准备过位置。

SPDX 3.0 的做法不是加字段，而是**换骨架**：把数据模型改成「带类型的元素 + 关系」，然后按用途切成若干个 **profile**。当前规范里的 profile 包括 Core、Software、Security、Licensing、Dataset、**AI**、Build、Lite、Extension。AI 相关的是两个：

- **AI profile** —— 描述模型（和以模型为交付物的 AI 系统）。
- **Dataset profile** —— 描述数据集。

3.0 于 2024 年 4 月 16 日由 Linux Foundation 发布（北美开源峰会期间），3.0.1 是其后的修订版，也是当前规范站上的默认版本。

### 2.2 AI profile：20 个属性，分在三个类上

AI profile 一共定义了 **20 个属性**，分布在三个类上：`AIPackage` 自己声明 **15 个**，`EnergyConsumption` 声明 3 个，`EnergyConsumptionDescription` 声明 2 个。

核心类是 `AIPackage`。它那 15 个属性可以按用途分成六组：

**模型身份**

- `typeOfModel` —— 模型类型（例如「梯度提升树」这一类描述）。
- `domain` —— 适用领域。
- `autonomyType` —— 自主程度。

**训练过程**

- `informationAboutTraining` —— 训练相关的自由描述。
- `hyperparameter` —— 超参数。
- `modelDataPreprocessing` —— 数据预处理方式。
- `informationAboutApplication` —— 使用场景相关的信息。

**数据与合规**

- `useSensitivePersonalInformation` —— 是否使用了敏感个人信息。

**评估与可解释**

- `metric` —— 评估指标。
- `metricDecisionThreshold` —— 指标的判定阈值。
- `modelExplainability` —— 可解释性说明。
- `limitation` —— 已知局限。

**风险与标准符合性**

- `safetyRiskAssessment` —— 安全风险评估结论，对应一个风险等级词表。
- `standardCompliance` —— 声明符合哪些标准。

**能耗**

- `energyConsumption` —— 能耗数据的入口（0..1），值是一个 `EnergyConsumption` 对象。

剩下 5 个能耗属性**不在** `AIPackage` 上，而在那两个配套类上：

- `trainingEnergyConsumption`、`finetuningEnergyConsumption`、`inferenceEnergyConsumption` —— 训练、微调、推理三个环节各自的能耗，都挂在 `EnergyConsumption` 上；
- `energyQuantity`、`energyUnit` —— 数量与单位，都挂在 `EnergyConsumptionDescription` 上，且都是必填。

把训练、微调、推理的能耗拆成三个独立属性，是这份规范里最有意思的一处设计：**它承认「一个模型」在不同环节的代价差异极大**，只报一个总数会把这件事抹平。

配套的词表有 `EnergyUnitType` 与 `SafetyRiskAssessmentType`。

### 2.3 Dataset profile：`DatasetPackage` 的 13 个属性

数据集侧是 `DatasetPackage`，属性分三类：

**数据本身**

- `datasetType`、`datasetSize`、`datasetNoise` —— 类型、规模、噪声情况。
- `datasetAvailability` —— 可得性（对外公开还是内部受限）。
- `datasetUpdateMechanism` —— 更新机制。

**数据是怎么来的**

- `dataCollectionProcess` —— 收集过程。
- `dataPreprocessing` —— 预处理方式。
- `anonymizationMethodUsed` —— 用了哪种去标识方法。

**数据能用来做什么**

- `intendedUse` —— 预期用途。
- `knownBias` —— 已知偏差。
- `hasSensitivePersonalInformation` —— 是否含敏感个人信息。
- `confidentialityLevel` —— 机密级别。
- `sensor` —— 采集设备相关（传感器数据场景）。

这组字段基本就是一次合规审计会问的清单。**`hasSensitivePersonalInformation` 和 `confidentialityLevel` 同时出现在模型侧和数据侧，是有意的**——模型继承了数据的属性，登记时两边都要填。

### 2.4 关系：清单的价值在图上，不在条目上

SPDX 3.0 的关系类型是一张固定词表。与 AI 相关的几条：

- `trainedOn` —— 「from 元素在 to 元素上训练过」。这就是「模型 ← 数据集」这条边。
- `testedOn` —— 「from 元素在 to 元素上被测试过」。测试集和训练集分开记，靠这条边区分。
- `hasTest` —— 测试制品。
- `hasDataFile` —— 「from 元素把 to 元素当作数据文件」。这一条的说明里明确写了：**数据文件可以是「一个 AI 模型文件」**，并且特别提示：训练数据集、测试数据集、配置数据、构建输入输出数据，应该优先用 `trainedOn`、`testedOn`、`hasTest`、`configures`、`hasInput`、`hasOutput` 这几条更精确的关系，而不是笼统地用 `hasDataFile`。

这个区分很关键：**「模型里引用了一个文件」和「模型是用这个数据集训出来的」是两种完全不同的断言**，混在一个关系类型里，溯源就断了。

其余常用关系还有 `contains`、`dependsOn`、`generates`、`usesTool`、`packagedBy`、`invokedBy` 等，都是 Core profile 里的通用关系。

### 2.5 一条硬约束：许可证不能空着

AI profile 对一致性（conformance）有明确要求：

> 对于每一个 `AIPackage`，必须恰好存在一个类型为 `hasConcludedLicense` 的 `/Core/Relationship`，其 `from` 是该元素、`to` 是 `/SimpleLicensing/AnyLicenseInfo`；并且必须恰好存在一个类型为 `hasDeclaredLicense` 的同类关系。

翻译过来就是：**模型清单里，「声明的许可证」和「结论许可证」两个字段都得填，缺一个就不符合 AI profile。**

`hasDeclaredLicense` 的语义是「由工具自动检测得出」；`hasConcludedLicense` 的语义是「清单作者人工判定的结论」。两者分开，是为了能表达「工具检出来是 MIT，但作者认为有额外限制」这种情况。

这条约束的实际影响是：**模型权重和数据集的许可证不是「可选信息」，它是一致性的前提。** 在一个还在争论「开源模型能不能商用」的时期，这条约束比任何一条建议都更能说明 SPDX 3.0 的取向。

### 2.6 序列化

SPDX 3.0 支持 JSON-LD、RDF/Turtle，以及旧版的 tag-value 与表格格式；每个元素带全局唯一的 IRI，所以一份 Build profile 的文档可以引用一份 AI profile 文档里的同一个制品而不必重复元数据。AI profile 的命名空间是 `https://spdx.org/rdf/3.0.1/terms/AI`。

## 三、CycloneDX 1.6 / 1.7：把模型卡挂在组件上

### 3.1 思路：不动骨架，加类型和加字段

CycloneDX 的数据模型一直是「组件（component）+ 服务 + 依赖关系」。它没有像 SPDX 3.0 那样重写骨架，而是**在组件类型枚举里加了两个值，再给组件加了一个可选的子对象**。

CycloneDX 1.6（2024 年 4 月）把组件类型扩展到了这些：

`application`、`framework`、`library`、`container`、`platform`、`operating-system`、`device`、`device-driver`、`firmware`、`file`、**`machine-learning-model`**、**`data`**、`cryptographic-asset`。

也就是说，**模型是 `machine-learning-model` 类型的组件，数据集是 `data` 类型的组件**——这是理解 CycloneDX 路线最关键的一句。

### 3.2 `modelCard`：组件上的模型卡

`machine-learning-model` 类型的组件可以挂一个 `modelCard` 对象，分三块：

**`modelParameters`** —— 模型本身的参数

- `approach` —— 方法（监督/自监督等）。
- `task` —— 任务类型。
- `architectureFamily` —— 架构族。
- `modelArchitecture` —— 具体架构。
- `datasets` —— 用到的数据集（指向 BOM 里的其他组件）。
- `inputs` / `outputs` —— 输入输出规格。

**`quantitativeAnalysis`** —— 量化分析

- `performanceMetrics` —— 性能指标。
- `graphics` —— 图表附件。

**`considerations`** —— 使用考量

- `users` —— 适用人群。
- `useCases` —— 适用场景。
- `technicalLimitations` —— 技术局限。
- `performanceTradeoffs` —— 性能取舍。
- `ethicalConsiderations` —— 伦理考量。
- `environmentalConsiderations` —— 环境考量。
- `fairnessAssessments` —— 公平性评估。

另外 `modelCard` 还能挂一组 `properties`（名值对），用来放标准没有覆盖但你想记的字段——这是 CycloneDX 一贯的扩展方式。

对照一下就会发现：**`modelCard.considerations` 和 SPDX `AIPackage` 的 `limitation` / `safetyRiskAssessment` / `standardCompliance` 覆盖的是同一片地面，但切分方式不同。** CycloneDX 按「读者想知道什么」切，SPDX 按「合规要证明什么」切。

### 3.3 `componentData`：数据集挂在哪

数据集侧对应的是 `componentData`，它带这些字段：

- `type` —— 取值是 `source-code`、`configuration`、**`dataset`**、`definition`、`other`。
- `name`、`contents`、`description`、`bom-ref`。
- `classification` —— 数据分类。
- `sensitiveData` —— 是否敏感数据。
- `graphics` —— 图表。
- **`governance`** —— 治理信息（对应 `dataGovernance` / `dataGovernanceResponsibleParty` / `dataClassification` 这几个定义）。

注意 CycloneDX 在这里比 SPDX 多了一层：**`governance` 把「谁负责这份数据、怎么管」显式放进格式里**。SPDX 把治理信息放在 `DatasetPackage` 的 `confidentialityLevel`、`intendedUse` 这些属性上；CycloneDX 把它做成了一个可以整体挂载的对象。

### 3.4 1.7 新增的「出处声明」

CycloneDX 1.7 于 2025 年 10 月 21 日由 OWASP 基金会发布。这次发布的重点是三块：

- **CBOM 增强** —— 标准化了密码算法族清单、椭圆曲线清单，这两份清单可以脱离 CycloneDX 独立使用。
- **出处声明（Citations）** —— 这是最值得注意的一块。官方公告里的原话是：SBOM 很少是一步生成的，它们经常被多个工具加工、在流水线里被转换、或者从零散数据里慢慢拼起来；**如果没有恰当的归属，信息从哪来、怎么生成的、谁负责，就越来越难追踪**。出处声明提供的是一个正式机制，用来声明信息的来源、生成方式与责任方，让每一步加工、每一个外部引用、每一次工具贡献都可追溯、可审计。
- **知识产权透明度** —— 首次支持专利与专利族，让 BOM 能表达除组件之外的知识产权权利与义务。

1.7 还把 `formulation` 的适用范围扩大了（从「组件和服务」扩到「BOM 内任何可引用对象」），支持带版本范围的外部组件、多个 SPDX 许可证表达式并存的写法、许可证表达式的细节与属性、外部引用上的 `properties`，以及用 TLP（交通灯协议）在 metadata 里标注分发限制。

后续的 1.7.1（2026 年 6 月）与 1.7.2（2026 年 9 月）都是修 bug 的小版本；1.6.2 与 1.5.1 是同期回移到旧版本线的修复版本。

### 3.5 标准化：ECMA-424

CycloneDX 1.6 在 2024 年 6 月被 Ecma International 批准为 **ECMA-424 第 1 版**；按 1.7 发布公告的说法，1.7 预计在 2025 年 12 月被批准为 ECMA-424 第 2 版。

这一步是 AI-BOM 从「社区格式」变成「国际标准格式」的关键节点。**如果一个格式要进采购清单、要进监管口径，它必须有一个稳定的、有版本治理的组织在背后。**

## 四、两套格式怎么选

| 维度 | SPDX 3.0.1 | CycloneDX 1.6 / 1.7 |
| --- | --- | --- |
| 托管方 | Linux Foundation | OWASP 基金会（Ecma TC54） |
| 标准化状态 | 社区规范 | ECMA-424 国际标准 |
| 模型怎么表示 | AI profile 里的 `AIPackage` | `machine-learning-model` 类型的组件 + `modelCard` |
| 数据集怎么表示 | Dataset profile 里的 `DatasetPackage` | `data` 类型组件 + `componentData` |
| 关系怎么表达 | 全局关系词表（`trainedOn`、`testedOn` 等） | 组件依赖图 + `modelCard.modelParameters.datasets` |
| 许可证约束 | **硬约束**：每个 `AIPackage` 必须有声明和结论两个许可证关系 | 走 CycloneDX 通用的组件许可证机制 |
| 能耗 | 训练/微调/推理三个环节分别有字段 | 1.6 起也有：`modelCard.considerations.environmentalConsiderations.energyConsumptions[]` |
| 序列化 | JSON-LD、RDF、tag-value、表格 | JSON、XML、Protobuf |

能耗那一行值得多说一句，因为两边的**形状不同**：SPDX 把训练、微调、推理拆成三个独立属性（`trainingEnergyConsumption`、`finetuningEnergyConsumption`、`inferenceEnergyConsumption`），外加一个总量入口 `energyConsumption`；CycloneDX 则是**一个数组**，数组每一项的 `activity` 是九值枚举——`design`、`data-collection`、`data-preparation`、`training`、`fine-tuning`、`validation`、`deployment`、`inference`、`other`——且每一项**必填** `activity`、`energyProviders`、`activityEnergyCost`，还额外带 `co2CostEquivalent` 与 `co2CostOffset` 两个碳排当量字段。

**结论是两边都原生支持分环节能耗，不需要自行扩展**；差别在于 SPDX 把环节固化成属性名，CycloneDX 把它做成可扩展的枚举值——后者多一个环节不用改 schema。

选哪套，不看「哪个更强」，看三件事：

1. **你的流水线现在出什么。** 已经在出 CycloneDX 的团队，用 1.6 的 `machine-learning-model` 加 `modelCard` 是最短路径；已经在用 SPDX 的团队，走 AI profile 才有意义。
2. **你要不要许可证这层硬约束。** SPDX 的 AI profile 把许可证变成了一致性前提，这是 SPDX 3.0 相对 CycloneDX 的一处实质性收紧。
3. **你要不要图。** SPDX 的关系是全局词表、跨 profile 自由连；CycloneDX 的依赖关系在组件图里更直观，但模型与数据集之间的边要通过 `modelCard` 里的引用来表达。

**这两套不是二选一。** 生态里常见的状态是：内部用 CycloneDX 跑流水线，对外交付时按需要转成 SPDX。但转换是有成本的，字段不是一一对应（这是选型时要提前确认的事，别等交付前一天才发现）。

## 五、官方组织在推什么

这一节是本文里最需要「有出处」的部分，因为「在推什么」变化很快。

### 5.1 OWASP：标准化 + 指南 + 工具生态

OWASP 基金会在 CycloneDX 1.7 发布公告里给出的动作是三件：

1. **ECMA 标准化**（见 3.5）。
2. **三本权威指南同时发布**：《Authoritative Guide to SBOM》第三版、《Authoritative Guide to CBOM》第二版，以及**《Authoritative Guide to MBOM》第一版**。
3. 官方称支持 CycloneDX 的工具**超过 250 个**。

这里有个**很容易搞混的缩写**，值得单独提醒：**`MBOM` 在 CycloneDX 官方指的是 Manufacturing BOM（制造物料清单）**，对应对象模型里的 formulation——记录东西是怎么被造出来的（配方、工作流、任务、步骤、命令）。它和 AI 没关系。

想在 CycloneDX 语境里谈模型与数据集，官方叫法是 **ML-BOM**，对应《Authoritative Guide to AI/ML-BOM》第一版（修订一）。**「Model BOM」不是 CycloneDX 的官方用语**——这个说法在 AI 圈里流通得很广，但和官方的 `MBOM`（制造）撞车，引用时最好把全称写出来。

（各类物料清单之间的边界与常见失效，另见 [《xBOM 的两条轴：各类物料清单的边界与失效》](/2026/12/03/xbom-types-and-failure-modes/)。）

### 5.2 Linux Foundation：SPDX 的 profile 化

SPDX 3.0 的最大变化就是第一节说的 profile 化——把原来一个扁平的模型拆成按用途划分的 profile，让不同角色只解析自己关心的部分。这是 SPDX 在 AI 时代的核心动作：**它没有新增一个「AI 专用格式」，而是让 AI 成为主数据模型里的一等公民。**

### 5.3 OWASP AIBOM 项目：自己定义一份格式

OWASP 下面有一个 **AI Bill of Materials（AIBOM）项目**，定位是 **Incubator Project（孵化项目）**，项目页标注的版本是 **0.8**。项目站已从 `owasp.github.io/owasp-aibom/` 迁到 **<https://owaspaibom.org/>**，仓库在 <https://github.com/OWASP/www-project-aibom>。

它把工作拆成 **10 条工作流（workstreams）**，其中和「格式」直接相关的几条：

- **Formats** —— 负责 AI-BOM 的 schema 设计与演进，格式规范覆盖 JSON、XML、YAML，并处理版本兼容与互操作。
- **Tools** —— 生成、校验、分析 AIBOM 的工具，含与既有 DevOps/MLOps 工具链的集成。
- **Prerequisites** —— 评估落地 AIBOM 的前置条件。**这一条工作流的公开进展里有一句话值得单独拎出来**：该团队正在评估现有的 AI 物料清单标准，**明确点名 CycloneDX 1.6 与 SPDX 3.0**，判断它们对 AI 系统需求的覆盖程度，以及是否需要在数据集版本管理、微调参数等领域做扩展。
- **Policy** —— 与监管机构打交道，做合规映射与政策建议。
- **Integrity/Quality** —— 数据质量标准、校验与验证框架、信任与证明机制、审计与合规流程。

项目的路线图分五个阶段，其中前两阶段的发布目标都定在 **2026 年 2 月**：阶段一是《AIBOM Operationalizing Guide and Best Practices》，阶段二是 **AIBOM 格式的评审与标准化**；阶段三的开发工具目标在 2026 年 3 月。

社区侧的动作是常规的：OWASP Slack 上的 `#project-aibom-community` 频道与按工作流分的频道、YouTube 频道、会议与线下活动。

### 5.4 一个必须说清楚的事实

**截至现在，OWASP AIBOM 项目仓库里还没有发布的格式规范文件。** 仓库当前的内容是站点骨架：首页、关于信息、路线图、指导、新闻、活动、赞助、加入方式、工作流说明等几个页面文件，以及图片资源；规范本身（schema、示例、字段定义）尚未进仓库。`info.md` 里标注的 0.8 是**项目版本**，不是已发布的规范版本。

这条事实很重要，因为它决定了现在该怎么做：

- **要今天就产出一份 AI-BOM**，只能用已经发布的规范——SPDX 3.0.1 的 AI/Dataset profile，或 CycloneDX 1.6/1.7。
- **要跟进 AIBOM 自己的格式**，现在能做的是参与工作流、跟踪路线图，而不是照着一个还不存在的 schema 写代码。

### 5.5 OWASP GenAI：AIBOM 生成器

OWASP GenAI Security Project 下面有一个 **AI Bill of Materials（AIBOM）Initiative**，目标是让组织能看清自己 AI 系统的模型组件。

这个项目在 **RSAC 2025** 上发布过一个开源工具，能为托管在 Hugging Face 上的模型生成 AI 软件物料清单；项目自己在 2025 年 12 月的公告里说，这个工具后来搬进了 OWASP（公告标题是「AIBOM Generator 的旅程与它在 OWASP 的新家」）。

OWASP GenAI Security Project 在 2026 年 3 月的公告里提到，社群规模已超过 2.5 万成员，并在 RSA 2026 之前扩充了 AI 安全框架与配套资源。

## 六、现在能做什么，做不到什么

### 6.1 现在就能做的

1. **从模型卡倒着填。** 你的模型卡（model card）里已有的信息，大部分能直接映射到 CycloneDX 的 `modelCard` 或 SPDX 的 `AIPackage`。这是投入产出比最高的一条路。
2. **先在一两个模型上试。** 不要一上来就要求全公司所有模型都登记。先挑一个要对外交付的、一个要过合规的，把字段填到 80% 以上，看看缺的那几格能不能补上。
3. **数据集先登记来源和许可。** `datasetType`、`datasetAvailability`、`hasSensitivePersonalInformation`、`confidentialityLevel` 这几格，价值最高、也最容易填。
4. **给产物算哈希。** 权重文件、容器镜像的哈希是 AI-BOM 里最容易被自动化、也最容易验证的部分。`safetensors` 这类只存张量不存代码的格式，在这一步能省掉很多麻烦。

### 6.2 现在做不到的

1. **一份清单不等于一个保证。** AI-BOM 记录的是**既有事实**，它不产生任何保证。「清单里有这个模型」和「这个模型是可信的」是两回事——后者要靠签名、准入策略、评审流程来保证。
2. **填不全的字段就是填不全。** 尤其是在开源权重上做微调的场景：基座模型的原始训练信息你多半不知道，`informationAboutTraining` 这一格只能留空或者标「未知」。**这恰恰是规范的价值**——它把「你不知道」这件事显式记下来，而不是让你悄悄不写。
3. **跨格式转换不是免费的。** 两种格式的字段不是一一对应，转换会丢信息。

### 6.3 我的建议

如果现在要动手：

- **先用 CycloneDX 1.6**，因为大部分团队的 CI 已经在出 CycloneDX，模型作为 `machine-learning-model` 组件加进去是增量改动。
- **同时把许可证这一格补上。** 这是 SPDX 的一致性硬要求，也是将来要过合规时最先被问到的。
- **把 AI-BOM 挂在「模型上线」这个动作上，而不是挂在「训练完成」上。** 因为训练产物和交付物经常不是一回事——中间可能还有微调、量化、蒸馏。挂在上线动作上，才拿得到最终交付物的那份清单。

## 小结

AI-BOM 现在有三套并行的格式：**SPDX 3.0.1 的 AI 与 Dataset 两个 profile**（已发布的规范，许可证是硬约束，能耗拆成训练/微调/推理三段），**CycloneDX 1.6/1.7 的模型组件与模型卡**（已进 ECMA-424，1.7 新增了出处声明），以及 **OWASP AIBOM 项目自己规划的格式**（孵化中，规范尚未发布）。

选哪套取决于你的流水线已经在出什么、要不要许可证那层硬约束、要不要跨制品的图。

官方在推的力度是清楚的：OWASP 走 ECMA 标准化加权威指南加工具生态；Linux Foundation 让 AI 成为 SPDX 主模型的一等公民；OWASP AIBOM 项目用 10 条工作流从格式、工具、政策、完整性四个方向同时推。

而最该记住的一句是：**清单只记录事实，不产生保证。** 想让一份 AI-BOM 真的有用，得先想清楚它要回答谁的问题——是审计、是准入策略、还是下一次事故复盘。答案不同，要记的字段和更新的频率都不同。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| SPDX 3.0 于 2024-04-16 由 Linux Foundation 发布；3.0 引入 profile 化数据模型 | [Linux Foundation 新闻稿：SPDX 3.0 Revolutionizes Software Management](https://www.linuxfoundation.org/press/spdx-3-revolutionizes-software-management-in-systems-with-enhanced-functionality-and-streamlined-use-cases) |
| SPDX 3.0.1 的 profile 列表、命名空间、AI profile 的一致性要求（`hasDeclaredLicense` 与 `hasConcludedLicense` 各恰好一个） | [SPDX 3.0.1 规范 · AI profile](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/AI/) |
| AI profile 的 20 个属性分布：`AIPackage` 15 个、`EnergyConsumption` 3 个、`EnergyConsumptionDescription` 2 个；两个词表 | [SPDX 3.0.1 规范 · AI profile 目录](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/)、[AIPackage](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/Classes/AIPackage/)、[EnergyConsumption](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/Classes/EnergyConsumption/)、[EnergyConsumptionDescription](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/Classes/EnergyConsumptionDescription/) |
| `DatasetPackage` 的 13 个属性与三个词表 | [SPDX 3.0.1 规范 · Dataset profile 目录](https://spdx.github.io/spdx-spec/v3.0.1/model/Dataset/)、[DatasetPackage 类](https://spdx.github.io/spdx-spec/v3.0.1/model/Dataset/Classes/DatasetPackage/) |
| `trainedOn`、`testedOn`、`hasDataFile`（说明里明确含「an AI model file」）等关系类型的官方定义 | [SPDX 3.0.1 规范 · RelationshipType 词表](https://spdx.github.io/spdx-spec/v3.0.1/model/Core/Vocabularies/RelationshipType/) |
| CycloneDX 1.6 的组件类型枚举含 `machine-learning-model` 与 `data`；`modelCard`、`componentData` 的字段结构 | [CycloneDX 1.6 JSON Schema](https://github.com/CycloneDX/specification/blob/master/schema/bom-1.6.schema.json) |
| CycloneDX 1.6 与 1.7 的 `modelCard.considerations.environmentalConsiderations.energyConsumptions[]`：每项必填 `activity`/`energyProviders`/`activityEnergyCost`，`activity` 为九值枚举，另有 `co2CostEquivalent`/`co2CostOffset`；`componentData` 的 `type` 枚举与 `governance` 等字段；`component.licenses` 无必填约束 | [CycloneDX 1.7 JSON Schema](https://github.com/CycloneDX/specification/blob/master/schema/bom-1.7.schema.json)（1.6 同名字段定义逐字相同） |
| CycloneDX 官方能力清单里 AI 那项叫 ML-BOM、MBOM 指制造物料清单（formulation），AI 相关指南为《Authoritative Guide to AI/ML-BOM》 | [CycloneDX Capabilities](https://cyclonedx.org/capabilities/)、[ML-BOM 能力页](https://cyclonedx.org/capabilities/mlbom)、[MBOM 能力页](https://cyclonedx.org/capabilities/mbom) |
| CycloneDX 1.7 于 2025-10-21 发布；出处声明、专利与知识产权透明度、TLP；ECMA-424 第 1/2 版的批准节奏；三本权威指南（含 MBOM）；250+ 工具 | [CycloneDX v1.7 发布公告](https://cyclonedx.org/news/cyclonedx-v1.7-released/) |
| CycloneDX 1.7.1 / 1.7.2 / 1.6.2 / 1.5.1 的发布时间与内容 | [CycloneDX 规范仓库发布列表](https://github.com/CycloneDX/specification/releases) |
| OWASP AIBOM 项目是孵化项目、版本 0.8、10 条工作流、Formats 与 Prerequisites 工作流的职责、对 CycloneDX 1.6 与 SPDX 3.0 的评估、五阶段路线图与时间点 | [OWASP AIBOM 项目仓库](https://github.com/OWASP/www-project-aibom)（`info.md`、`tab_workstreams.md`、`tab_guidance.md`、`tab_roadmap.md`） |
| OWASP AIBOM 项目站已迁至 owaspaibom.org | [项目站迁移说明](https://github.com/OWASP/owasp-aibom) |
| OWASP GenAI 的 AIBOM Initiative；RSAC 2025 发布的 AIBOM 生成器与后续并入 OWASP；社群规模 | [OWASP GenAI Security Project · AI Bill of Materials](https://genai.owasp.org/owasp-aibom/)、[AIBOM 生成器公告](https://genai.owasp.org/2025/12/18/evolving-ai-transparency-the-journey-of-the-aibom-generator-and-its-new-home-at-owasp/)、[2026 年 3 月项目公告](https://genai.owasp.org/2026/03/17/owasp-genai-security-project-expands-ai-security-frameworks-ahead-of-rsa-2026-celebrates-continued-sponsor-support/) |
