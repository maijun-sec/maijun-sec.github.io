---
layout: article
title: "xBOM 的两条轴：各类物料清单的边界与失效"
date: 2026-12-03 11:50:00 +0800
tags: [物料清单, SBOM, AI 清单]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：行业把各种物料清单统称为「xBOM」——除了 SBOM，还有 HBOM、CBOM、SaaSBOM、ML-BOM、OBOM、MBOM、容器 BOM……但这个词在任何一份正式规范里都查不到。规范里真正发生的，是两件更朴素的事：**一条轴决定清点什么**（组件、服务、硬件、密码、模型与数据、制造配方、运维环境），**另一条轴决定什么时候清**（设计、源码、构建、分析、部署、运行时）。
>
> 前一条轴有 13 种官方能力页，后一条轴只有 6 个取值——而且它是 2026 年才被写进「最小元素」的**必填字段**。这篇给每一种类型一个洞察，落点要么是规范原文的一句定义，要么是论文里的一个具体数字。结论先给：**xBOM 家族真正扩展的方式是「加字段、加边」，不是「加格式」**；绝大多数 xBOM 提案之所以落不了地，也不是因为字段设计得不好，而是因为**权威归属、交付关系、更新触发**这三件事始终没被说清。
<!--more-->

## 一、先把词说清楚：「xBOM」是社区俗语，不是规范术语

要谈边界，先得说清楚这个词本身站在哪一层。结论有点反直觉：**规范里没有「xBOM」这一层**。

我逐条查了四份一手材料：

**第一，CycloneDX 官方能力页**把全部能力列成 13 项，每项都有独立页面：

| 能力页 | 官方名称 | 它清点什么 |
| --- | --- | --- |
| `/capabilities/sbom` | Software (SBOM) | 软件组件与依赖 |
| `/capabilities/saasbom` | Software as a Service (SaaSBOM) | 服务、端点、数据流 |
| `/capabilities/cbom` | Cryptography (CBOM) | 算法、密钥、证书 |
| `/capabilities/hbom` | Hardware (HBOM) | 物理硬件与固件 |
| `/capabilities/mlbom` | Machine Learning (ML-BOM) | 模型、数据集、模型卡 |
| `/capabilities/obom` | Operations (OBOM) | 运行时环境与配置 |
| `/capabilities/mbom` | Manufacturing (MBOM) | 制造配方（formulation） |
| `/capabilities/vdr` | Vulnerability Disclosure Report (VDR) | 漏洞披露 |
| `/capabilities/vex` | Vulnerability Exploitability eXchange (VEX) | 可利用性判断 |
| `/capabilities/bov` | Bill of Vulnerabilities (BOV) | 已知漏洞集合 |
| `/capabilities/attestations` | CycloneDX Attestations (CDXA) | 可签名的声明 |
| `/capabilities/bomlink` | BOM-Link | 跨清单引用 |
| `/capabilities/release-notes` | Common Release Notes Format | 通用发布说明 |

13 项里只有 7 项真的是物料清单（SBOM、SaaSBOM、CBOM、HBOM、ML-BOM、OBOM、MBOM）；3 项是漏洞侧的集合与判断（VDR、VEX、BOV），2 项是机制（CDXA、BOM-Link）。剩下那 1 项更直白——通用发布说明的能力页自己写着，这套格式「**independent of the Bill of Materials (BOM) capabilities**」（独立于物料清单能力之外）。**这 13 项本来就不是同一层东西。**

**第二，规范里只有一个谓词类型。** CycloneDX 规范总览页在「Recognized predicate type」一节写道：

> "Many tools in the software supply chain capture attestations at the time of execution. A predicate contains metadata about the attestation. Tools such as in-toto use predicate types to provide context about the subject of the predicate. OWASP recognizes `https://cyclonedx.org/bom` as the official predicate type for **all CycloneDX bill of material varieties** including SBOM, SaaSBOM, and HBOM."

一句话：**所有变体共用一个谓词类型、一组媒体类型、一套文件名约定**（`bom.json` / `bom.xml` / `*.cdx.json` / `*.cdx.xml`）。没有 `hbom.json` 这种东西。

**第三，ECMA-424 定义的是「一个」规范。** Ecma 官方页面上的措辞是：

> "This Standard defines the **CycloneDX v1.7 Bill of materials specification**, which defines a structured format for representing detailed inventory information of software and hardware components, services, dependencies, vulnerabilities, cryptographic artefacts, machine learning models, and other elements relevant to supply chain transparency and cybersecurity assurance."

第 2 版，2025 年 12 月；第 1 版是 2024 年 6 月。技术委员会是 TC54，ISO/IEC 编号 DIS 27055。在 Ecma 官方页面的分类信息里，Subcategory 一栏写的是 "Bill of materials"。

**第四，SPDX 3.0.1 的模型里也没有「xBOM」。** 它的顶层是 profile：Core、Software、Security、Licensing、SimpleLicensing、ExpandedLicensing、Dataset、AI、Build、Lite、Extension。没有一个叫「各类 BOM」的容器。

> **洞察 1：「xBOM」是一个民间约定，规范侧把同一件事拆成了「同一个格式 + 不同能力页 + 不同 profile」。**
>
> 这个区别不是吹毛求疵。它决定了一个具体后果：**当有人说「我们出 HBOM」的时候，交付出来的仍然是一份 CycloneDX 或 SPDX 文档**——变的只是里面装了什么，以及消费端按哪条规则去读它。以为 xBOM 是新格式的人，会去等一个永远不会出现的「HBOM 规范」。

## 二、两条正交的轴

把上面的事实摊开，能看到 xBOM 这个大杂烩其实是**两条正交轴**的组合。

### 2.1 轴一：清点什么

这一轴有 13 个官方能力页（见上表），其中只有 7 项是真正的物料清单。它回答的问题是「这次清点的主体是什么」。

这里要先记一个例外：行业里最常被提起的「容器 BOM」**不在这 13 项里**，规范层也没有对应的能力页——在 CycloneDX 1.6/1.7 里，它只是 `component.type` 的一个取值（见 §3.9）。

### 2.2 轴二：什么时候清

这一轴藏在另一个地方——**SPDX 3.0.1 的 `SbomType` 词表**。这个词表的来源写得很清楚：

> "The set of SBOM types with definitions as defined in [Types of Software Bill of Material (SBOM) Documents](https://www.cisa.gov/sites/default/files/2023-04/sbom-types-document-508c.pdf), published on April 21, 2023."

它有 6 个取值，每个都是一份「软件物料清单文档」的**类型**：

| 取值 | 官方定义（摘要） |
| --- | --- |
| `design` | 计划中的软件项目或产品的 SBOM，含尚未存在的组件 |
| `source` | 直接从开发环境、源文件与依赖生成 |
| `build` | 作为构建过程的一部分生成 |
| `analyzed` | 构建后对制品（可执行文件、包、容器、虚拟机镜像）做分析生成，通常需要启发式规则 |
| `deployed` | 盘点系统上实际存在的软件 |
| `runtime` | 通过对运行中的系统做插桩生成，只捕获当前存在的组件以及外部调用与动态加载的组件 |

规范在描述这个词表时写了两句关键的话：

> "An SBOM type describes the most likely type of an SBOM from the producer perspective, so that consumers can draw conclusions about the data inside an SBOM."
>
> "**A single SBOM can have multiple SBOM document types associated with it.**"

第二句是整篇文章的地基：**「什么时候清」是一个多值标注，不是新文件格式**。一份构建产物既可以是 `build` 也可以是 `analyzed`；一份部署清单则同时可以标成 `deployed` 和 `runtime`。

### 2.3 这条轴在 2026 年被写成了必填字段

2021 年 NTIA 那版最小元素里，「什么时候清的」只是生产者心里的一笔账。2026 年，CISA 把「什么时候清」这件事变成了一个**必须出现在文档里的元素**——`SBOM Generation Context`，官方定义：

> "The relative software lifecycle phase and data available at the time the SBOM author generated the SBOM. The SBOM Generation Context element conveys information about the component data documented in the SBOM. Component data may differ based on the phase of the software lifecycle during which the SBOM was generated. General software lifecycle references such as **"before build," "build," and "after build,"** as well as more specific identifiers, can satisfy this element. For example, an SBOM generated from source code could be identified as "before build," and binary analysis tools can generate an SBOM "after build.""

同一份文件还有一句话，把「AI 和 SaaS 要不要另起炉灶」直接给了答案：

> "The minimum elements discussed in this document apply to all software. Some types of software, such as **artificial intelligence (AI) software systems and software as a service (SaaS) in cloud environments, may require additional elements.** For different types of software, additional data fields, practices, and processes may be beneficial. **Any effort to improve software transparency, regardless of software type, should begin with the application of the SBOM minimum elements.**"

为什么时点必须显式写出来？NIST 给了很实际的理由：

> "SBOMs that are retroactively generated **may not be able to produce the same list of dependencies** used at build time."

**同一份清单，在不同时点生成，内容是不一样的**——这就是为什么「什么时候清」不能靠文件名或口头约定来暗示。

> **洞察 2：官方给的信号是「同一个 SBOM 骨架 + 按类型加字段」，不是「再开一种文档类型」。**
>
> `SBOM Generation Context` 的 "before build / build / after build" 和 `SbomType` 的 6 个取值讲的是同一件事，只是前者是必填字段、后者是可选类型标注。**官方的动作，是往同一份文档里加字段。** 这条路线释放的是同一个信号。

### 2.4 两条轴交叉之后

```mermaid
graph LR
    A["轴一：清点什么<br/>组件 / 服务 / 硬件 / 密码 / 模型与数据 / 制造配方 / 运维环境"]
    B["轴二：什么时候清<br/>design / source / build / analyzed / deployed / runtime"]
    A --> C["一份具体文档<br/>= 清点对象 × 生成时点"]
    B --> C
    C --> D["SBOM / SaaSBOM / HBOM / CBOM / ML-BOM / OBOM<br/>……这些不是新格式，是同一份文档的取值组合"]
```

两条轴交叉的结果才是「一份具体的清单文档」。所谓 xBOM 家族，本质上是**同一份文档在轴一上换了个清点对象**，偶尔在轴二上换个时点。

下面逐类给洞察。

## 三、逐类型一个洞察

### 3.1 SBOM：效力来自三样东西的叠加，不来自字段

SBOM 是这一族里唯一有**法定义务**的类型（CRA 把它写进技术文档义务），也唯一有**官方最小元素**；采购合同里「要一份 SBOM」这一条，指向的也是它。它的规范细节这里不再重复，只说最容易被忽略的一点。

CISA 2026 版相对 2021 版新增了 10 个元素，其中有两个很说明问题：

- `SBOM Author Signature` —— **签名成了最小元素的一部分**；
- `SBOM Data Format Name` 和 `SBOM Data Format Version` —— **连「用的什么格式、哪个版本」都要显式声明**。

这两条加在一起，指向同一件事：**一份 SBOM 的效力来自「可哈希的交付物 + 能签名的生成者 + 可追责的合同关系」这三样东西的叠加，字段本身只是载体。** 一个没有签名的 SBOM，在采购争议里只是一份声明；一个签了名但没绑定具体制品的 SBOM，签的是空气。

NIST 在执行第 14028 号行政令的采购指引里把这条写成了对采购方的**能力要求**：

> "Require software producers to maintain readily accessible and **digitally signed SBOM repositories** and to share SBOMs with software purchasers directly or by publishing them on a public website."

而现实里能做到这一点的极少。一份 2026 年的物料清单综述转述了 Nocera 等人对 **186 个 GitHub 开源项目**的分析：**只有 7% 的 SBOM 文件含全部 NTIA 必填字段**（这个数字出自被转述的那篇原始研究，不是综述自己测的；综述本身是预印本）。

> **洞察 3：「有 SBOM」和「SBOM 能用」之间隔着三道门——格式选择、字段完整性、签名绑定。**
>
> 漏掉第一道，消费端不知道按哪套规则解析；漏掉第二道，漏洞匹配只能覆盖一部分组件；漏掉第三道，SBOM 没法用来支撑任何追责。**合规检查通常只检查「有没有交」，这三道门才是「能不能用」。**

### 3.2 SaaSBOM：schema 几乎不管内容

SaaSBOM 是这一族里最值得单独讲的一个，因为它是**唯一一个「有格式、没文档类型」的 xBOM**。

先说出身。这个词最早出现在 2022 年 8 月 19 日发表的一篇提案文章里（《The case for a SaaS bill of material》），作者在文中的自称措辞是「我们相信这是首次使用 "SaaSBOM" 这个词」——**这是一个自称，不宜当成既成事实**。文章是观点与提案，不是规范。

真正被标准化的是 CycloneDX 的 `service` 类型。2026 年的物料清单综述列出了这个类型在云侧的专有字段：**外部服务名、API 端点、数据分类、数据流、认证要求**。

问题出在**必填基数**上。`service` 类型只有一个字段是必填的——`name`。`endpoints`、`authenticated`（是否需要认证）、`x-trust-boundary`（是否跨越信任边界）、`trustZone`、`data`（含数据流方向与数据分类）**全部可选**。

也就是说：

> **洞察 4：SaaSBOM 的 schema 规范的是「披露这个动作」，不是「披露什么」。**
>
> 后果很直接：「SaaSBOM 合规」这件事**只能靠采购方自己写进合同的要求来实现**，schema 不替你把关。一份什么都不填的 `service` 条目，在格式上完全合法，在审计上完全无用。
>
> 把这个缺口和其他几个因素放在一起看，SaaSBOM 就显出它的真实形状了。一个 xBOM 要想成为真规范，必须同时说清三件事：**谁生成（权威方）、交付给谁（法律或合同关系）、什么事件触发更新**。SaaSBOM 三样都不成立——供应商生成、客户接收、而服务依赖按分钟变。CISA 2026 版也只能写「SaaS **may require additional elements**」（可能需要额外元素），因为监管无法凭一个词创造新的强制力。所以最后落地的多半是「**SBOM + 一份服务披露 + 合同条款**」这三件套，而不是一份新的文档类型。

### 3.3 HBOM：接口是固件，但连固件版本都还没落到纸上

这一族里，**美国政府有一份专门的官方文件**：《A Hardware Bill of Materials (HBOM) Framework for Supply Chain Risk Management》（CISA，2023 年 9 月，33 页）。它自己就把边界划得很清楚——**SBOM 被明确划到范围之外**：

> "Also, out of scope for this HBOM Framework is SBOM information. It is important to recognize that SBOM information is a crucial component of the overall BOM information needed by purchasers to identify and evaluate their overall supply chain risks."
>
> "The HBOM Framework provides basic information about including the firmware associated with the products' components (i.e., **the provider of the firmware**), but **stops short of proposing a framework for examining the provenance and other attributes of that firmware**."

把这两句连起来读，是一件挺反讽的事：**这份官方框架能做到的也只是「记下固件的提供者」，连固件本身的来源和属性都不查**；而它把 SBOM 划出去的理由，恰恰是「SBOM 是采购方判断供应链风险所必需的那一块」。

框架也不假装格式已经能用：

> "As this document describes, **current HBOM formats need some assistance to be portable between suppliers and purchasers.** This document aims to advance such portability. However, **further work will be required to achieve the necessary maturity for true interoperability**, such as broader ICT industry discussion and proof-of-concept testing."

而且它是自愿的："the intent of this framework is for vendors and purchasers to use it **on a voluntary and flexible basis**"。

最有说服力的一处是它的字段映射。框架附录 C 逐个定义数据字段，每个字段块里带两行映射标注——「Equivalent CycloneDX field」与「Equivalent SPDX field」。我把这份清单逐条数了一遍：

**47 个数据字段里，只有 10 个在 CycloneDX 里有对应字段，37 个没有（约 79%）；SPDX 侧有 36 个没有。**

而能映射上的那 10 个全是通用元数据——`name`、`version`、哈希、作者、修改时间、供应商。**硬件特有的字段一个都映射不了**：封测供应商、封测地点与它的经纬度、ISO 国家与行政区代码、组件制造地点、工艺节点（nm）、封装尺寸、交期、数量、器件数据表、器件型号编码——在 CycloneDX 与 SPDX 里全部没有对应物。

框架自己在附录 B.2 里解释过这件事：字段无法一一映射时，"the developer of conversion tooling will need to make an **informed decision** on what the appropriate mapping is for that use case"；对方格式里根本没有的字段，"the developer should **create a user-defined field**"。

再看格式层。HBOM 在 CycloneDX 官方能力页上的定义很短：

> "Inventory hardware components for IoT, ICS, and other types of embedded and connected devices."

正文里的措辞更能说明它想解决什么：

> "CycloneDX extends its capabilities to represent information about physical hardware components used in modern systems. This includes processors, embedded systems, IoT devices, and industrial control systems. **By documenting hardware attributes alongside associated firmware and configurations**, organizations gain a holistic view of their technological landscape, bridging gaps between software and hardware security practices."

亮点列表里的第一条也是："Captures detailed inventories of physical hardware components **and associated firmware**."

而从历史看，HBOM 恰恰是这一族里**最老**的那个含义。2026 年的综述把 BOM 的演进分成三个阶段，第一阶段（pre-development stage） "is dominated by Hardware BOMs (HBOM), laying the foundation for the subsequent evolution toward other BOM systems"——其他几类 xBOM 都是从制造业那份硬件 BOM 延伸出来的。

> **洞察 5：HBOM 的接口是固件，但固件版本这件事至今没被任何官方文件兑现——它仍然只是一张采购表。**
>
> 硬件型号本身很少直接对应可利用的漏洞——真正会被打的是固件、是固件里那些第三方组件、是配置。所以 HBOM 的价值恰恰在于它把固件和配置**挂到了硬件属性旁边**，让「这块板子上跑的是什么版本、依赖了什么」变成一个可回答的问题。反过来说，只记 SKU 和厂商、不记固件版本与配置的 HBOM，价值接近于零。
>
> 但现实比这更保守。CISA 那份官方框架止步于「记下固件的提供者」，固件的来源与属性明确不在其范围内；它 47 个字段里有 37 个在 CycloneDX、36 个在 SPDX 都找不到对应；框架自认「尚不具备真正的互操作性」，而且是自愿性的。**换句话说，「HBOM 是一张采购表」不是外行人的误解，而是目前这份官方文件自己划下的边界。**
>
> **这一条也解释了为什么 OBOM（运维侧）要把运行态配置纳进来——那是同一条线索的另一端。**

### 3.4 CBOM：唯一一类不靠漏洞库驱动的清单

CBOM 的官方定义里有一句很精确：

> "Cryptography is foundational to digital security and privacy, and CycloneDX enables detailed representation of cryptographic assets within a system. This includes algorithms, keys, certificates, **and their relationships to software components**. Such granularity allows organizations to assess the robustness of their cryptographic implementations and address weaknesses and vulnerabilities like **the use of deprecated algorithms or expired certificates**."

注意那个 **vulnerabilities** 的用法：这里说的「弱点和漏洞」不是 CVE，而是「用了过时算法、证书过期了」。

官方能力页把这件事的目标说得更远：

> "Discover, manage, and report on cryptographic assets **in preparation for a quantum-safe future**."

正文里还点名了后量子迁移相关的国家级备忘录，并把配套材料列成两份：一份是 NIST SP 1800-38B（初步稿，讲密码学资产发现与后量子迁移），另一份是 OWASP/CycloneDX 的《Authoritative Guide to CBOM》，已经出到第二版。

> **洞察 6：CBOM 是这一族里唯一一类「会过期、但没人给它发 CVE」的清单。**
>
> 组件的失效由漏洞库定义——CVE 出现、清单才被消费。密码资产的失效由**时间与密码学敏捷性**定义：一个 RSA-2048 密钥今天没漏洞，三年后就是问题；一个仍在用的 SHA-1 签名不报 CVE，但已经不可接受。这决定了工具链的分工完全不同——**漏洞侧要订阅情报源，密码侧要自己判断「还能用多久」**。这也解释了为什么 CBOM 的消费工具和漏洞管理工具几乎没有交集。

### 3.5 ML-BOM / AI-BOM：结构齐了，语义是空的

AI 侧是这一族里格式最杂的地方。先把三套摆出来：

| 名称 | 治理方 | 状态 |
| --- | --- | --- |
| SPDX 3.0.1 **AI profile** | Linux Foundation | 正式规范 |
| CycloneDX **ML-BOM**（能力页） | OWASP 基金会 | 正式规范（ECMA-424 第 2 版范围内） |
| OWASP **AIBOM** 项目自有格式 | OWASP 孵化项目 | **尚未发布** |

第三套值得单独说。OWASP AIBOM 项目的 Formats 工作流状态仍标着 Active，路线图把「AIBOM 格式评审与标准化」阶段的发布目标定在 **2026 年 2 月**——那个仓库里至今没有 schema 文件。**规范还没定，生成器已经先跑起来了**，这也是下面那组实测的由来。（这三套格式的字段级对照，见 [《AI-BOM：模型和数据集的清单格式，SPDX 与 CycloneDX 怎么写》](/2026/12/03/ai-bom-standard/)。）

SPDX 3.0.1 的 AI profile 定义简洁：

> "The AI Profile is designed to provide a standardized way of documenting and sharing information about AI software packages (i.e. systems)."
>
> "The AI namespace defines a set of concepts and data elements related to AI system and model artifacts. These artifacts are the tangible outputs of the AI development process, such as software packages, models, and datasets."

它的一致性前提只有两条，但都是硬约束：每个 `AIPackage` 必须恰好有一条 `hasDeclaredLicense` 关系和一条 `hasConcludedLicense` 关系。

然后是一份实测。2026 年 7 月的一篇预印本（arXiv:2607.17242）对 **97,940** 份真实 AIBOM 做了完备度测量——

- 平均完备度 **54.31 / 100**，中位数 54.10；
- `name`、`type`、`version`、`purl` 在全部解析成功的产物里 **100% 存在**；
- `description` 的存在率 **99.99%**，但**只有 211 份产物（0.22%）**有超出占位内容的实质描述；
- 能耗相关字段基本全缺。

作者的结论值得原样记住：字段存在会**高估**文档质量。

> **洞察 7：AI-BOM 的空心化是结构性的——schema 给你一个槽位，不给你一个必须填的理由。**
>
> 三个数字放在一起看：结构 100% 齐、语义 0.22% 实、能耗几乎为零。这不是工具做得差，是**格式本身把「合规」和「做了评估」这两件事分开了**。SPDX 里 `safetyRiskAssessment` 是 0..1（可不填），`standardCompliance` 可不填；CycloneDX 里 `modelCard.considerations` 下的各项也全是可选。**一份填满了字段的 AI-BOM，可以完全没做过任何风险评估。**
>
> 需要补一句限定：那份实测的对象是当前主流生成器的输出，它证明的是「现有实现产出稀薄」，**不能推出「任何实现都会稀薄」**。它本身也是预印本，未经同行评审。

### 3.6 数据集 BOM 与模型 BOM：两个词，一个不是术语、一个不存在

先说「数据集 BOM」。这个名字在两大正式规范里**都不是术语**——CycloneDX 的官方能力清单里没有它，SPDX 3.0.1 的术语表里也没有。但两套规范各自提供了对应的东西，**形状完全不同**：

| | SPDX 3.0.1 | CycloneDX |
| --- | --- | --- |
| 类 / 位置 | `DatasetPackage`，**独立的一等包**（继承自 `/Software/Package`） | `componentData`，**组件内部的子对象**（挂在 `component.data`） |
| 覆盖重点 | 隐私、偏差、预期用途、匿名化方法、噪声、规模、可得性 | 责任主体（`dataGovernance`：owners / stewards / custodians）、内容位置、分类 |
| 跨文档引用 | 靠 Core 关系词表 | 靠 BOM-Link |

两者的分工恰好互补：**SPDX 回答「这份数据合不合规、能不能用」，CycloneDX 回答「谁在负责管这份数据」。** 前者有隐私与偏差字段但没有责任人实体，后者有责任人实体但没有偏差与预期用途字段。

必填基数还把「数据」和「模型」的合规语义切开了：`DatasetPackage` 强制 `originatedBy`（谁做的）与 `builtTime`（何时做的），而 `AIPackage` 强制 `suppliedBy`（谁供的）与 `packageVersion`（哪一版）。

再说「模型 BOM」。**在正式规范里它不存在。** CycloneDX 的 13 项官方能力里没有 Model BOM；MLOps 侧主流工具的官方叫法是 **model registry**，以 MLflow 为例，其官方文档这样描述：

> "The MLflow Model Registry is a centralized model store, set of APIs and a UI designed to collaboratively manage the full lifecycle of a machine learning model. It provides lineage (i.e., which MLflow experiment and run produced the model), versioning, aliasing, metadata tagging and annotation support…"

学术侧倒是有几个提法：Data BOM（IEEE Blockchain 2024，用区块链给数据供应链提供问责）、Decision BOM（ISoLA 2025）、NNBoM（Neural Network BOM）。2026 年那篇综述在 §5.3.2 里的判断是：AIBOM、DBOM、NNBoM **"are not yet formally standardized"**。

（这一族清单格式之外，「数据集内部长什么样、怎么被 ML 框架加载」是另一族问题——BagIt、Data Package、RO-Crate、ML Croissant 那一套。完整对照见 [《AI 模型生产线：端到端要建哪些能力，业界做到哪一步了》](/2026/12/03/ai-model-production-line/)。）

> **洞察 8：把 model registry 叫「模型 BOM」是换了一层，不是换了个名字。**
>
> 注册表记的是**哪一版被放行**（别名、标签、从哪个实验和 run 产出的）；清单要记的是**它由什么构成**（训练数据、基础模型、依赖、来源证明）。前者是运行时的目录，后者是交付给审计方的文件。把前者说成后者，会让人以为存在一份可交付的文档，实际交付的仍是一份注册表快照。
>
> 顺带一个必须点名的陷阱：**`MBOM` 在 CycloneDX 官方是「制造物料清单」**（Manufacturing BOM，对应 formulation），和 ML 领域说的 Model BOM 完全是两回事。同一个缩写在两套语境里指两样东西，这是 xBOM 家族里最容易出事的一处。

### 3.7 OBOM：填的是 SBOM 结构上答不了的那一格

OBOM 的官方定义：

> "Full-stack inventory of runtime environments, configurations, and additional dependencies."

能力页的正文：

> "It captures details about configurations, operating systems, hardware, and software dependencies **active in staging or production environments**. By connecting these elements, CycloneDX helps teams maintain operational integrity and quickly diagnose vulnerabilities or misconfigurations."

亮点列表的第一条："Captures configurations, runtime environments, and dependencies **in production systems**."

这和 §2.2 的 `SbomType` 词表对上了：`deployed`（盘点系统上实际存在的软件）和 `runtime`（对运行中的系统插桩生成）——**OBOM 填的正是这两个取值的位置。**

> **洞察 9：OBOM 不是新格式，是同一份文档在时间轴上的另一个取值 + 运行时采集。**
>
> SBOM 是构建期的一次性承诺，而现实是会漂移的：补丁打上去、镜像换了、配置漂了、服务被扩容了。SBOM 描述的是「应当是什么」，OBOM 描述的是「现在是什么」。规范早就承认了这条轴（`SbomType` 的 6 个取值），2026 年更是把时点升成了必填元素 `SBOM Generation Context`。**换句话说，OBOM 想解决的问题不需要新格式，只需要把采集点从构建流水线挪到运行时，再把时点标注清楚。**

### 3.8 MBOM：语义最远的一个

MBOM 在官方能力清单里的名字是 **Manufacturing (MBOM)**，对应 CycloneDX 对象模型里的 **formulation**。规范总览页对它的描述是：

> "Formulation describes how something was manufactured or deployed. CycloneDX achieves this through the support of multiple formulas, workflows, tasks, and steps, which represent the declared formulation for reproduction along with the observed formula describing the actions which transpired in the manufacturing process."

对象模型里的粒度是：formula、workflow、task、step、command、workspace、trigger。

> **洞察 10：MBOM 在软件供应链里几乎不被用，不是因为它设计得差，而是因为它的需求已经被另一条线接住了。**
>
> 它记的是「东西是怎么被造出来的」——工业场景要的是**可复现性**：同一份配方能再造出同一批货。软件侧对应的诉求也是可复现性，但承接它的是**构建来源证明**这一套机制，而不是再开一种物料清单。
>
> 这也顺带说明了 xBOM 家族的一个规律：**当一个需求已经被现有机制覆盖时，它就不会长出新的文档类型**。MBOM 是这个规律最干净的例子。

### 3.9 容器与镜像 BOM：不在 13 项能力清单里，行业照样叫它 xBOM

先说一件容易被忽略的事：**「容器 BOM」不在 CycloneDX 的 13 项官方能力清单里**。可它是业界最常被提起的 xBOM 之一——这本身就是第五节要说的「命名失控」的又一个样本。

看格式层。**CycloneDX 1.6 与 1.7 的 `component.type` 枚举里都有 `container`，但两版都没有任何一处用来记录镜像身份的字段**：`externalReferences[].type` 的 43 个（1.6）与 47 个（1.7）取值里没有 image 类，组件属性里也没有 `imageId`。

再看底层的镜像规范。OCI 定义的是**内容寻址**，不是清单：

> "The _digest_ property of a Descriptor acts as a **content identifier**, enabling **content addressability**. It uniquely identifies content by taking a **collision-resistant hash** of the bytes."
>
> "An OCI _Image_ is an **ordered collection of root filesystem changes** and the corresponding execution parameters for use within a container runtime."

digest 回答「这串字节是不是同一串」，不回答「这串字节里有哪些包」。规范把每一层定义为「recording files to be **added, changed, or deleted relative to its parent layer**」；至于「一个镜像里到底装了什么」，取决于是否按序应用全部层、按源码包还是二进制包计数、同名多版本是否合并——OCI 一条都没规定。它甚至明说 blob「has no schema and SHOULD be considered opaque」。

于是「一个镜像里装了什么」变成了各家工具各自的口径，而这个分歧可以被实测出来。一篇针对容器镜像的实证研究（预印本，未见同行评审信息）用四个扫描器与三家云厂商服务在 Debian 与 Alpine 基线镜像上交叉验证，给出三条观察：

- **包标识符互不兼容。** 论文的原话是 "Tools do not employ the same pURLs and **none of them respects the standard**"。某云厂商服务把 pURL 的 `upstream` 字段错填成包名加版本（`pkg:dpkg/libelf1@0.188-2.1?arch=AMD64&epoch=0&upstream=libelf1-0.188-2.1.src.dpkg`，正确值应是源码包 `elfutils`），而 `upstream` 是漏洞检索重度依赖的字段——"these inaccuracies can cause false positives / negatives"。
- **有的工具靠可选字段吃饭。** 一个托管扫描服务要求每个包都带 `primaryPackagePurpose`，否则直接解析失败；另一个扫描器要求 SBOM 里额外插一条自定义条目（`"attributionTexts": ["Class: os-pkgs", "Type: <os-name>"]`，且 `primaryPackagePurpose = OPERATING-SYSTEM`）——**缺这一条，它一个漏洞都发现不了**，因为它无法判断这个包属于哪个操作系统。
- **同一批镜像，不同工具报出的包数差得很远。** 论文的原话是 "Amazon and Docker report **remarkably higher numbers** than the rest of the tools"：Anchore、Google、Trivy 三家的计数与包管理器的权威清单一致；论文对 Microsoft 这 +10% 给出的解释很精确——它统计的是 "the information of **every layer** of the container"，而其余工具统计的是 "the **outcome of applying all the layers**"；Microsoft 最多比正确值多报 10%，而 Amazon 与 Docker 高出的幅度，论文正文没有给数字，只用「显著偏高」形容。

清单本身的质量在这一层也塌了。另一篇预印本对 11 个大型容器镜像做的扫描结果是：**11 份全部退化，孤儿节点比例 91.4–98.0%**，退化路径是文件条目。（这两篇都是 arXiv 预印本；其中容器那组数字来自 11 份 SBOM 的目的性抽样，论文自述支持「原型」结论而不支持总体比率估计。）

> **洞察 11：「一个镜像里装了什么」在规范层没有唯一定义——容器 BOM 是工具生态的产物，不是标准的产物。**
>
> 这把「加字段 vs 新格式」的判断推进了一层：容器的清单**并不是**一种新格式，它就是一份普通 SBOM，只是生成它的那一步（枚举镜像内容）在标准里根本没有对应物。于是同一个镜像，不同工具给出的包集合、包数乃至漏洞数都不一样。
>
> 更麻烦的是**退化路径**：容器场景里「包」与「文件」的边界本身就模糊——工具用包与文件之间的包含关系去搭依赖图，结果绝大多数节点成了孤儿。**在这种清单上跑可达性分析，得到的不是「这些组件不可达」，而是「这个工具没告诉我谁依赖谁」。**

### 3.10 VDR / VEX / BOV：和前面那些清单不在同一层

这一组经常被混进「xBOM 清单家族」里一起数，但它们和前面十一种**不在同一层**。

SPDX 3.0.1 把 VEX 做成了**关系**，不是独立文档：模型里有 `VexAffectedVulnAssessmentRelationship`、`VexNotAffectedVulnAssessmentRelationship`、`VexFixedVulnAssessmentRelationship`、`VexUnderInvestigationVulnAssessmentRelationship` 四个类，外加一个 `VexJustificationType` 词表（给「不受影响」这个断言一个受控的理由）。CycloneDX 1.7 的对象模型里，`vulnerabilities` 与 `components`、`services` 同级；ECMA-424 把「describing software and hardware components, services, dependencies, **vulnerabilities**, and compositions」并列写进同一份标准。

> **洞察 12：「这个组件到底受不受影响」是一条**边**上的断言，不是一份新的库存。**
>
> VEX 的内容永远是「针对某个已存在组件的某个已存在漏洞的一次判断」。把它做成独立文档，等于把「组件 × 漏洞」这个矩阵的某一行单独拎出来——那份文档自己什么都不清点。
>
> 这条洞察有一个直接的工程后果：**xBOM 家族真正的扩展方式是「加字段」与「加边」，不是「加格式」。** 每增加一种新的主体，要做的是在现有对象模型里多一个组件类型、多一条关系；每增加一种新的判断，要做的是多一种关系类型，而不是新开一个 schema。

### 3.11 BOM-Link 与 CDXA：撑起整个家族的是机制，不是格式

最后还有两个机制必须单独讲，它们把前面所有类型串了起来。

**BOM-Link** 是一个注册过的 URN，用来从一份 BOM 里引用另一份 BOM 里的组件、服务或漏洞。**CDXA（CycloneDX Attestations）** 让声明可以被签名与独立验证——对象模型里 Annotations 一节写得很清楚："Annotations can be independently signed and verified using digital signatures."

这两个机制才是「为什么不需要为每个 X 开一份标准」的真正原因。

> **洞察 13：让 xBOM 家族成立的不是一堆新格式，而是「引用」与「断言」这两个机制。**
>
> 举一个具体的例子。采购方真正想要的东西，是**一份把多家上游供应商的清单聚合起来的视图**——民间管这叫 BBOM（Bill of Bills of Materials）。这个需求是真的：SBOM 的责任边界在供应商，风险却落在采购方身上。
>
> 但有两件事要说明。第一，**「BBOM」这个提法在公开可检索范围内找不到任何正式规范依据**——它连「有人用」都算不上。第二，**这个需求已经被「SBOM + 引用 + 合同条款」填掉了**。NIST 在执行第 14028 号行政令的采购指引里写得很直接：联邦机构在采购时"should require their suppliers of software products and services to provide access to machine-readable SBOMs"，同时在组织层做的是"**Catalog SBOMs for all classes of software across the acquiring entities' enterprise**"——这是**一个目录**，不是一份新文档；它还提到要向 **sub-tier**（次级）供应商要清单，那正是「聚合」诉求的来源。
>
> 一句话：**聚合需求要的是引用能力，不是新格式**。

## 四、实证：这些清单到底被用起来了吗

前面的洞察都是结构判断。这一节看现实。

### 4.1 合规压力在加码，但方向并不一致

**2026 年 7 月 29 日**，CISA 连同 17 家各国机构发布了《2026 Minimum Elements for a Software Bill of Materials (SBOM)》，替代 NTIA 2021 年那版。发布方从一家变成十八家：CISA 之外包括 NSA、FBI、澳大利亚 ACSC、加拿大网络安全中心、捷克 NÚKIB、法国 ANSSI、德国 BSI、印度 CERT-In、意大利 ACN、日本 METI 与日本 NCO、韩国 NIS/NCSC 与 KISA、荷兰 NCSC、新西兰 NCSC、波兰 NASK、斯洛伐克 NBU。

相对 2021 版，这一份**新增了 10 个元素**（SBOM Author Signature、SBOM Data Format Name、SBOM Data Format Version、SBOM Generation Context、SBOM Tool Name、SBOM Tool Version、SBOM Version、Component Hash Value、Component Hash Algorithm、Component License），**8 项重大更新**（SBOM Author、Component Identifiers、Component Producer、Component Version、Accommodation of Updates to SBOM Data、Coverage、Explicitly Identifying Unknown Information、Machine-Processable Data）、**5 项次要更新**（SBOM Timestamp、Component Name、Component Dependency Relationship、Distribution and Delivery、Frequency），并**删掉了 1 个元素**（Access Controls，把相关考虑并入 Distribution and Delivery）。

欧洲方向，同一份文件把监管要求摆得很清楚：欧盟《网络韧性法案》（Regulation (EU) 2024/2847）要求数字产品制造商提供 SBOM，**作为技术文档的一部分**；德国 BSI 在 BSI TR-03183-2 里给出 SBOM 的技术要求；印度 CERT-In 有一份《Bill of Materials》技术指南。

**2026 年 5 月 12 日**，CISA 与 G7（德国、加拿大、法国、意大利、日本、英国，加上欧盟委员会）发布《Software Bill of Materials for AI – Minimum Elements》。这份文件的定位写得非常清楚：

> "Because AI systems are software systems, **these recommendations should be considered in addition to the general minimum elements for an SBOM.**"
>
> "While not exhaustive or mandatory, the supplemental minimal elements outlined in this guidance reflect the consensus of G7 experts and **will expand over time** to keep pace with the rapid advancement of AI technology."

（一个会让读者卡住的细节：CISA 的落地页当前把 "AI" 一律印成了 "SI"——页面标题、正文和分享链接都是 SI，而它链接的那份文件叫《Software Bill of Materials for AI – Minimum Elements》，托管在德国 BSI 的 AI 目录下、文件名也是 AI。**这是站点侧的一处笔误，本文按文件本身的写法引用。**）

但同一套术语之下，**美国联邦采购侧走的是相反的方向**。

2022 年 9 月 14 日的 OMB 备忘录 M-22-18 规定，联邦机构在采购时可以要求供应商提供 SBOM，而且格式被绑死在一份指定清单里：

> "A Software Bill of Materials (SBOMs) may be required by the agency in solicitation requirements, based on the criticality of the software as defined in M-21-30, or as determined by the agency."
>
> "SBOMs **must be generated in one of the data formats defined in** the National Telecommunications and Information Administration (NTIA) report "The Minimum Elements for a Software Bill of Materials (SBOM)," or successor guidance as published by the Cybersecurity and Infrastructure Security Agency (CISA)."

2026 年 1 月 23 日的 OMB 备忘录 M-26-05 把这套强制框架撤了，理由写得很直白：

> "OMB Memorandum M-22-18 ... imposed **unproven and burdensome software accounting processes** that prioritized compliance over genuine security investments. This policy diverted agencies from developing tailored assurance requirements for software and **neglected to account for threats posed by insecure hardware**. Accordingly, OMB Memoranda M-22-18 and M-23-16, a companion policy, are **hereby rescinded**."

替代条款的措辞从「机构可以要求」退回了「机构可以选用合同条款」：

> "Agencies **may** also choose to adopt **contractual terms** that require a software producer to provide a current software bill of materials (SBOM) **upon request**."

同日留下的义务里有一句更硬的话：「Agencies shall continue to maintain a **complete inventory of software and hardware**」；并且给云平台留了一个很具体的口径——要 SBOM，要的是「an SBOM of the **runtime production environment**」。

所以 2026 年底的准确图景不是「合规压力一边倒地在加码」，而是**几个方向的力同时在动**：元素定义在扩（最小元素 +10 个、G7 为 AI 单列一套），法定义务在落地（CRA），而采购侧的强制要求在退（自证体系被撤销，SBOM 退回「按需索取」）。**同一份 SBOM，在监管者那里是法定义务的一部分，在采购方那里变成了一项可以写进合同、也可以不写的条款。**

顺带纠正一个常见误解：**NIST 的安全软件开发框架并不要求 SBOM。** SP 800-218 在 PS.3.2 里的措辞是——

> "Collect, safeguard, maintain, and share provenance data for all components of each software release **(e.g., in a software bill of materials [SBOM])**."

那个 "e.g." 才是重点：框架强制的是**来源数据（provenance data）本身**，SBOM 只是它举的一个例子。同样地，SP 800-218 的实践映射表把 NTIA 最小元素列在 **References（参考资料）** 一栏，而不是要求项里。**「安全开发框架要求 SBOM」是一句流传很广的误读。**

### 4.2 但产出质量与消费能力都还没跟上

**产出侧**。前面已经给过两个数字：AI 侧 97,940 份实测的平均完备度 54.31/100、实质描述率 0.22%；SBOM 侧 186 个项目中只有 7% 含全部 NTIA 必填字段。另一组来自 PROFES 2025 的实证研究（对 620 个 GitHub SBOM 文件的分析）：**只有 0.56% 的热门 GitHub 仓库含有策略驱动的 SBOM**；这些声明的依赖里包含 **2,202 个唯一漏洞**；**22% 没有报告许可证信息**。

但这些数字都只衡量「字段填没填」。**更致命的问题是：清单里的依赖关系本身能不能用。**

一篇 2026 年的预印本对 **78,612 份**提交进公共代码库的 SBOM（其中 77,092 份可解析）做了大规模实测，结论是：

- **52.9% 的文档完全省略了依赖关系字段**——尽管 NTIA 最小元素明确要求这一项；把携带同一个自动化生成工具条目的那 46.5% 文档剔除之后，仍有 42.3%；
- 另有 **8.8%** 声明了依赖图，但其中多数组件是孤儿节点；
- 两者相加：**61.7% 的文档，「没有路径」说明不了任何可达性**；
- 若用闭世界读法（把「没声明路径」当成「不可达」）去消费这些退化文档，**中位数会丢掉 96.4% 的组件**——这些组件在 **1,901 份文档**里带着 **29 个版本已确认的已知利用漏洞**。

其中有一个反直觉的发现：**退化是生成器的行为，不是格式的属性。** 论文的结论是「格式无法预测哪些文档会退化，能预测的是生成工具」——按生成工具分组的解释力 η² 达到 0.41–0.65。同一个项目换个工具生成，就可能从「有图」掉进「没图」。

还有一个格式自身的信号：CycloneDX 的完整性声明（`compositions` 里的 completeness declaration）**只出现在 0.10% 的 CycloneDX 文档里**。格式其实提供了表达「我这份清单是完整的」的手段，但几乎没人用它——**没有完整性声明的清单，你无法区分「我确实只用了这些」和「我只知道这些」。**

**消费侧**。一篇被 ACM TOSEM 接收的多声部文献综述，把 AI-BOM 面临的挑战归成四类：生成与消费工具不成熟、数据源可得性、与既有基础设施互操作差、利益相关方认知不足。

NIST 的采购指引里有一句话，把这件事说得比任何论文都直接：

> "Federal acquirers that are **unable to appropriately ingest, analyze, and act on the data** that SBOMs provide will likely not improve their overall C-SCRM posture."

> **洞察 14：清单生态的瓶颈已经从「有没有」转移到「有没有人用」，而且卡在消费侧。**
>
> 合规端在持续加码（CISA 一次就扩了 10 个最小元素、G7 亲自出手定 AI 的最小元素），产出端的完备度却只有一半左右——更糟的是 **61.7% 的文档连依赖图都读不出来**，消费端的工具与认知还落后。而「0.56% 的仓库有策略驱动的 SBOM」这组数字说明：**大部分 SBOM 是为了交差而交的，不是为了被查询而生成的。**
>
> 这对「要不要再发明一种 xBOM」是个很实际的回答：**在消费能力没起来之前，多一种清单格式只会多一份没人读的文档。** 而且这批没人读的文档，连「读不出图」这一层都还没被普遍意识到——**一份 SBOM 可以完全合规、完全签了名，同时对可达性分析毫无用处。**

## 五、三种反复出现的失效模式

把上面这些类型的洞察叠起来看，失效方式可以归成三类。

**第一种：命名失控。** `MBOM` 在 CycloneDX 官方是「制造」，在 ML 语境里被说成「模型」；`OBOM` 在规范里是「运维」（Operations），把它读成「组织层」在公开可检索范围内找不到任何依据——**规范只承认一种读法，歧义却留给了使用者**；`DBOM` 同时指 Data BOM（IEEE Blockchain 2024）和 Decision Bill of Material（ISoLA 2025），两个方向都在活跃发论文；而 `DSBOM` / `Data BOM` 这个词，在 CycloneDX 1.6/1.7 的 JSON Schema 与 SPDX 3.0.1 的术语表里**一次都没出现过**——它是社区对「用 BOM 记数据集」这件事的叫法。**「容器 BOM」是另一个样本：它不在 CycloneDX 的 13 项官方能力清单里，在规范里只是 `component.type` 的一个取值，业界却把整套容器清单都统称为 xBOM。**

**第二种：字段在，信息不在。** AI 侧 99.99% 的 `description` 存在率对 0.22% 的实质率；SBOM 侧 7% 的完整率；再往下一层，**52.9% 的 SBOM 干脆没有依赖关系字段**。**格式完备度不等于文档质量**，而绝大多数检查只看前者。

**第三种：把「加字段」误当成「新格式」。** 这是 xBOM 提案最常见的失败方式——提出一套新 schema，而不是在既有对象模型里多一个组件类型、多一条关系。CISA 与 G7 的两份文件都把正确路线写明了：先满足通用 SBOM 最小元素，再按类型补额外元素。**官方给的信号是「加字段」，社区的提案却在造格式。**

## 六、判断一个新的 xBOM 提案：先问三个问题

如果有人要推一种新的物料清单，按下面三问过一遍，比看它的 schema 更有效。

1. **谁生成？** 权威方是谁。没有权威方的清单，写的人不负责、读的人不认。
2. **交付给谁？** 靠什么关系交付——合同条款、法规义务，还是自愿分享？CRA 把 SBOM 放进**技术文档**、交给监管机构，就不是交给买方。
3. **什么事件触发更新？** 版本发布、补丁、配置变更、还是每分钟？SaaSBOM 在这一条上就答不上来。

再补两个试纸：

- **它是新格式，还是既有格式的一个视图？** 如果内容本质上是「把现有 SBOM 过滤到某一类组件」，那它需要的不是新 schema，而是一个过滤规则。考虑到生态里已经有人把 AI 清单定义成「从 SBOM 里过滤出 AI 相关的部分」这种形态，这条试纸相当有效。本文里两个现成的例子正好分居两边：**容器 BOM 通过了这一条**——它就是一份普通 SBOM，只是生成它的那一步要枚举镜像内容；**HBOM 则是反例**——它缺的不是一个过滤规则，而是**格式本身**：官方框架 47 个字段里，37 个在 CycloneDX、36 个在 SPDX 都没有对应物，这种缺口靠造新 schema 补不上，得先有标准愿意收下这些字段。
- **它有没有跨清单的引用机制？** 聚合、跨厂商、跨层级的需求，要的是 BOM-Link 这类引用能力，不是新格式。

## 七、落地建议

**如果你在采购方**：先确认拿到的清单里，`SBOM Generation Context` 有没有填、`SBOM Author Signature` 有没有签。这两项直接决定它能不能用来做判断。**再加一项：依赖关系字段在不在——公开可见的清单里超过一半根本没写这一块**，那样的一份清单可以做成分匹配，但没法用来做可达性判断。SaaS 供应商那边别指望 schema 帮你把关——把要求写进合同。

**如果你在供应商**：先保证通用 SBOM 最小元素合规，再按类型补字段。CISA 与 G7 的两份文件给的顺序就是这个顺序。**然后检查自己的生成器会不会写出依赖关系块**——退化是生成器的行为，不是格式的属性，同一个项目换个工具生成，就可能从「有图」掉进「没图」。AI 制品特别要注意「字段填了不等于评估做了」这条——如果你的机器学习物料清单里 `description` 全是占位文本，那它在审计里的分量接近于零。

**如果你在工具方**：优先做消费侧而不是生成侧。一个生态里 SBOM 的价值取决于有没有人在查它，而不是有多少人在生成它。跨清单的引用与签名验证，是目前投入产出比最高的方向。容器场景尤其如此——**同一个镜像，不同工具报出的包数能差出一大截，谁先把「一个镜像里装了什么」这件事说清楚，谁就定义了这个生态的入口。**

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| CycloneDX 13 项官方能力清单与各能力页定义原文；通用发布说明页「independent of the Bill of Materials (BOM) capabilities」的自述 | [CycloneDX Capabilities](https://cyclonedx.org/capabilities/)、[SBOM](https://cyclonedx.org/capabilities/sbom)、[SaaSBOM](https://cyclonedx.org/capabilities/saasbom)、[CBOM](https://cyclonedx.org/capabilities/cbom)、[HBOM](https://cyclonedx.org/capabilities/hbom)、[ML-BOM](https://cyclonedx.org/capabilities/mlbom)、[OBOM](https://cyclonedx.org/capabilities/obom)、[MBOM](https://cyclonedx.org/capabilities/mbom)、[VDR](https://cyclonedx.org/capabilities/vdr)、[VEX](https://cyclonedx.org/capabilities/vex)、[BOV](https://cyclonedx.org/capabilities/bov)、[CDXA](https://cyclonedx.org/capabilities/attestations)、[BOM-Link](https://cyclonedx.org/capabilities/bomlink)、[Common Release Notes Format](https://cyclonedx.org/capabilities/release-notes) |
| 一个谓词类型覆盖全部 BOM 变体；对象模型各节定义；规范版本与发布日期 | [CycloneDX Specification Overview](https://cyclonedx.org/specification/overview) |
| ECMA-424 第 2 版（2025-12）= CycloneDX v1.7；TC54；ISO/IEC DIS 27055 | [Ecma International · ECMA-424](https://ecma-international.org/publications-and-standards/standards/ecma-424/) |
| SPDX 3.0.1 AI profile 的定义、一致性前提、属性与类清单 | [SPDX 3.0.1 · AI profile](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/AI/) |
| `SbomType` 词表的 6 个取值、来源（2023-04-21 CISA 文件）、「一份 SBOM 可关联多种文档类型」 | [SPDX 3.0.1 · SbomType](https://spdx.github.io/spdx-spec/v3.0.1/model/Software/Vocabularies/SbomType/) |
| SPDX 3.0.1 的 profile 结构（Core / Software / Security / Dataset / AI / Build …） | [SPDX 3.0.1 规范首页](https://spdx.github.io/spdx-spec/v3.0.1/) |
| 2026 最小元素：新增与变更元素清单（新增 10 / 重大更新 8 / 次要更新 5 / 移除 1）、`SBOM Generation Context` 定义、AI 与 SaaS「may require additional elements」、18 家作者机构 | [CISA · 2026 Minimum Elements for an SBOM](https://www.cisa.gov/resources-tools/resources/2026-minimum-elements-software-bill-materials-sbom) |
| G7 + CISA + 欧盟委员会的《Software Bill of Materials for AI – Minimum Elements》（2026-05-12）及其「in addition to」定位 | [CISA · Software Bill of Materials for AI – Minimum Elements](https://www.cisa.gov/resources-tools/resources/software-bill-materials-ai-minimum-elements) |
| NTIA 2021 版最小元素的发布信息与任务由来（行政令 14028） | [NTIA · The Minimum Elements For a Software Bill of Materials](https://www.ntia.gov/report/2021/minimum-elements-software-bill-materials-sbom) |
| 物料清单综述：五类 BOM 的划分、SaaSBOM 云侧字段、HBOM 的历史定位、「AIBOM / DBOM / NNBoM not yet formally standardized」、186 项目中 7% 含全部 NTIA 必填字段（转述自 Nocera 等 2025）、NNBoM 的 55,997 个 PyTorch 仓库 | arXiv:2601.11678 · *A Survey on Mapping Digital Systems with Bill of Materials: Development, Practices, and Challenges*（[摘要页](https://arxiv.org/abs/2601.11678)、[HTML 全文](https://arxiv.org/html/2601.11678v1)） |
| 97,940 份 AIBOM 的完备度测量：均值 54.31/100、中位 54.10、描述字段存在率 99.99%、实质描述 0.22%、能耗字段缺失 | arXiv:2607.17242 · *A Large-Scale Measurement of AI Bill of Materials Completeness in Hugging Face Models*（[摘要页](https://arxiv.org/abs/2607.17242)） |
| AI-BOM 的四类挑战（生成与消费工具不成熟、数据源可得性、互操作性、利益相关方认知） | Nocera 等 · *What We Know about AIBOMs: Results from a Multivocal Literature Review on AI Bill of Materials*，ACM TOSEM，DOI [10.1145/3786773](https://doi.org/10.1145/3786773) |
| 620 个 GitHub SBOM 文件的实证：0.56% 策略驱动、2,202 个唯一漏洞、22% 缺许可证 | Novikov、Fucci、Adamov、Mendez · *Policy-Driven Software Bill of Materials on GitHub: An Empirical Study*，Product-Focused Software Process Improvement（LNCS），DOI [10.1007/978-3-032-12089-2_16](https://doi.org/10.1007/978-3-032-12089-2_16) |
| OWASP AIBOM 项目的 Formats 工作流状态与路线图发布目标 | [OWASP AIBOM 项目仓库](https://github.com/OWASP/owasp-aibom)（`tab_workstreams.md`、`tab_roadmap.md`） |
| model registry 的官方定位与记录内容 | [MLflow Model Registry 文档](https://mlflow.org/docs/latest/ml/model-registry/) |
| Data BOM（区块链问责）与 Decision BOM 的学术出处 | IEEE Blockchain 2024，DOI [10.1109/blockchain62396.2024.00082](https://doi.org/10.1109/blockchain62396.2024.00082)；ISoLA 2025 · *Traceability and Accountability by Construction* |
| 联邦采购中 SBOM 的获取方式、企业级目录做法、签名仓库要求、消费侧瓶颈 | [NIST · Software Security in Supply Chains: Software Bill of Materials (SBOM)](https://www.nist.gov/itl/executive-order-14028-improving-nations-cybersecurity/software-supply-chain-security-guidance-20) |
| `SbomType` 六个取值的原始定义文件（CISA，2023-04-21） | [CISA · Types of Software Bill of Material (SBOM) Documents](https://www.cisa.gov/sites/default/files/2023-04/sbom-types-document-508c.pdf) |
| CBOM 能力页点名的后量子迁移国家级备忘录，以及配套的两份材料：NIST SP 1800-38B（初步稿，密码学资产发现方法学）与《Authoritative Guide to CBOM》（第二版） | [NIST SP 1800-38B（初步稿）](https://www.nccoe.nist.gov/sites/default/files/2023-12/pqc-migration-nist-sp-1800-38b-preliminary-draft.pdf)、[CycloneDX · Authoritative Guide to CBOM](https://cyclonedx.org/guides/OWASP_CycloneDX-Authoritative-Guide-to-CBOM-en.pdf) |
| 官方 HBOM 框架的范围声明（SBOM 出局、只到固件提供者）、互操作性自述、自愿性表述、附录 C 的字段定义块；以及本文对其中 47 个数据字段「Equivalent CycloneDX field」标注的逐块统计（10 有 / 37 无） | [CISA · A Hardware Bill of Materials (HBOM) Framework for Supply Chain Risk Management](https://www.cisa.gov/resources-tools/resources/hardware-bill-materials-hbom-framework-supply-chain-risk-management)（[PDF](https://www.cisa.gov/sites/default/files/2023-09/A%20Hardware%20Bill%20of%20Materials%20Framework%20for%20Supply%20Chain%20Risk%20Management%20%28508%29.pdf)） |
| 美国联邦采购侧 SBOM 要求的废止与改写：「hereby rescinded」「may … contractual terms … upon request」、云平台的运行时生产环境口径、仍保留的软硬件清单义务 | [OMB M-26-05 · Adopting a Risk-based Approach to Software and Hardware Security（2026-01-23）](https://www.whitehouse.gov/wp-content/uploads/2026/01/M-26-05-Adopting-a-Risk-based-Approach-to-Software-and-Hardware-Security.pdf) |
| M-22-18 第 II 节第 2 项：SBOM 的索取条件（按关键性）与「必须使用 NTIA/CISA 指定格式」的要求 | [OMB M-22-18 · Enhancing the Security of the Software Supply Chain（2022-09-14，存档件）](https://bidenwhitehouse.archives.gov/wp-content/uploads/2022/09/M-22-18.pdf) |
| SP 800-218 的 PS.3.2 措辞（"e.g., in a software bill of materials [SBOM]"）与实践映射表中 NTIA 最小元素所处的 References 栏 | [NIST SP 800-218 · Secure Software Development Framework (SSDF) v1.1](https://csrc.nist.gov/pubs/sp/800/218/final) |
| 78,612 份 SBOM 的依赖图实测：52.9% 省略依赖关系字段、8.8% 孤儿节点、合计 61.7% 的文档无法用于可达性判定、闭世界读法下中位数丢 96.4% 组件、1,901 份文档中的 29 个已利用 CVE、生成工具的解释力（η² 0.41–0.65）、完整性声明仅 0.10%、11 个容器镜像 91.4–98.0% 孤儿率 | arXiv:2607.22140 · *No Edges, No Verdict: A Large-Scale Empirical Study of Declared Dependency Graphs in 78K SBOMs in the Wild*（[摘要页](https://arxiv.org/abs/2607.22140)、[HTML 全文](https://arxiv.org/html/2607.22140v4)） |
| 容器镜像上工具间的包标识符不一致（"none of them respects the standard"）、`upstream` 字段填错、`primaryPackagePurpose` 与自定义条目的强制性依赖、包数量级的分歧（Microsoft 最多 +10%，Amazon 与 Docker「remarkably higher」）与成因 | arXiv:2510.05798 · *SBOMproof: Beyond Alleged SBOM Compliance for Supply Chain Security of Container Images*（[摘要页](https://arxiv.org/abs/2510.05798)、[HTML 全文](https://arxiv.org/html/2510.05798v1)） |
| OCI 镜像的内容寻址语义（digest）、层变更语义、blob「无 schema、应视为不透明」的说明 | [OCI Image Specification](https://github.com/opencontainers/image-spec) 的 `descriptor.md`、`config.md`、`image-layout.md` |
| CycloneDX 1.6/1.7 的组件类型（含 `container`）、`externalReferences[].type` 取值（1.6 为 43 项、1.7 为 47 项，均无 image 类）与 `modelCard` / `componentData` 结构 | [CycloneDX 规范仓库](https://github.com/CycloneDX/specification) 的 `schema/bom-1.6.schema.json` 与 `schema/bom-1.7.schema.json` |
