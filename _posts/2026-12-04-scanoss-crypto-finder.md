---
layout: article
title: "SCANOSS Crypto Finder：不靠依赖清单，直接在代码里找出加密算法"
date: 2026-12-04 21:45:00 +0800
tags: [加密算法, 密码学检测, 成分分析]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前几篇的问题都是「这段代码是哪个开源项目」。这一篇换一个问法：「这段代码用了哪些加密算法」。SCANOSS Crypto Finder 是个命令行工具：它拿 SCANOSS 策展维护的密码学规则集，用 OpenGrep（默认）或 Semgrep 扫你的源码树，输出一份密码学资产清单，或者一份 CycloneDX 1.7 的 CBOM。
>
> 它填的是 SBOM 结构上填不了的洞。SBOM 告诉你你依赖了 `golang.org/x/crypto`，却不告诉你里面到底调用了哪些算法、用的什么模式、你的代码会不会真的走到那个调用。所以 Crypto Finder 除了扫自己的源码，还能在依赖模式下解析依赖树、跨包建调用图，把结论分成「可达 / 不可达 / 判不了」。
>
> 本篇的重心有三块：**规则集**为什么是这套东西的核心资产（能锁版本、能离线、能和自有规则并用）；**「检测到算法」为什么不能直接等于「这段代码不安全」**（判定是另一层的事）；以及算法要等到运行时才决定时，工具为什么宁可不给答案，也不给一个可能错的答案。

<!--more-->

## 一、难题：密码学清单比依赖清单更难拿到

先把问题摆清楚。前面几篇文章处理的都是「成分」问题：这段代码来自哪个开源项目、什么版本、什么许可证。这一篇处理的是另一类问题——**这段代码里用了什么密码学**。两者的难点结构完全不同，所以解法也不同。

### 1.1 看不见的那部分密码学

现代软件很少从零实现密码学。它依赖大量开源库和依赖包，而这些库内部可能带着多种不同的密码学实现。官方文档把这类实现难以察觉的原因列了四条：

| 原因 | 说的是什么 |
|---|---|
| **藏在传递依赖里** | 你直接依赖的库，自己又依赖了实现密码学的库，你根本不知道 |
| **随版本变化** | 某个特定的包版本里含有弱密码学，后来的版本里可能已经修了 |
| **没有文档** | 很多库内部用密码学，却从不声明自己用了哪些算法、哪些密钥长度 |
| **不是抗量子的** | 现有实现大多依赖 RSA、ECC 这类算法，量子计算推进后它们会被攻破 |

文档给的场景很能说明问题：你的应用用了一个流行的 HTTP 库，这个库内部依赖了一个密码学库，后者实现的是 1024 位 RSA 和 MD5 哈希。**这两样东西都不出现在你的依赖声明里**，但它们同时构成合规违规和安全漏洞。文档的结论是一句很不客气的断言：

> You cannot secure what you cannot see.

看不见的东西就管不住。这句话在依赖合规那边已经被说了一轮（见[工具介绍篇](/2026/12/04/scanoss-tool-overview/)），现在它换了个马甲又回来了：清单能看见成分，但看不见成分内部用了什么密码学。

### 1.2 为什么 SBOM 答不了这个问题

SBOM 不是没用，而是它的粒度停在「成分」这一层。密码学清单（CBOM）要回答的是资产级的问题：用了哪些算法、什么模式、什么填充、什么密钥材料、什么协议版本。两者的差别在官方文档里说得很直白：

> Just as Software Bills of Materials (SBOMs) provide component transparency, CBOMs provide cryptographic transparency.

更硬的约束来自格式本身：新一代平台 Earnie 的密码学域文档里明确写着，**SPDX 承载不了密码学资产，所以 CBOM 永远是 CycloneDX**。SBOM 和 CBOM 不是同一份清单的两个视图，是两种格式。

具体到「SBOM 结构上答不出来」的问题，至少有三个：

**第一，成分内部用了什么算法，清单里不会写。** SBOM 记的是 `purl@version`，算法是那个包源码里的事实：要么没被声明，要么只存在于文档里的「我们用了 AES」这句话里。加密 API 对此的印证是它专门提供了按版本区间查询的端点（`ComponentAlgorithmsInRange`、`ComponentVersionsInRange`），返回「哪些版本里有这个算法」「哪些版本里没有」——**这个问题只有把成分的各个版本都分析一遍才能回答**。

**第二，清单不知道你的代码会不会真的走到那个调用。** SBOM 没有控制流信息。「项目依赖了 `x/crypto`」和「你的代码会调起 `x/crypto` 里的 ChaCha20-Poly1305」是两回事。这正是 Crypto Finder 依赖模式存在的理由，官方把这个问题原样写在那里：

> Does my code actually reach this crypto function?

**第三，算法可能要到运行时才决定。** 代码写成 `Signature.getInstance(System.getenv("SIG_ALG"))`，清单和静态扫描都答不出这里用的是什么算法。这一点后面第三节会展开，因为工具在这件事上的取舍很值得讲。

### 1.3 监管在要什么

驱动这件事的不是好奇心，是一叠文件。

- **PCI-DSS** 和 **NIST SP 800-175B** 这类标准要求提供准确的密码学清单；
- **欧盟《网络韧性法案》(CRA)**、**DORA** 和 **美国第 14028 号行政令**要求对密码学使用有书面记录；
- **FIPS 合规**要求特定的算法认证；
- **出口管制**限制某些密码学技术的跨境流动；
- 客户、审计师和监管方开始**预期 CBOM** 的存在。

还有一条越来越实际：**量子计算会把很多现行方案变成历史。** 要规划迁移，前提是知道现在用的是什么、在哪里用。文档把这称为「密码学敏捷性」（cryptographic agility），它明确要求「准确知道密码学用在哪里、怎么用的」。

还有一条很朴素的现实：**人工审计慢且不一致**，在大型或快速变动的代码库上根本没法规模化。

## 二、方案：SCANOSS 的密码学能力是两条腿

在讲具体工具之前，得先把 SCANOSS 在密码学上的能力结构说清楚，因为**这里有一个容易被误解的地方**。

### 2.1 成分腿：出处已知，答案就已知

SCANOSS 的密码学数据是知识库的一个**专门子集**，叫 Encryption Dataset：它为「实现或引用了密码学功能」的开源成分提供详细的元数据和源码指纹。配合它的是一组加密 API 端点：

| 端点 | 回答什么 |
|---|---|
| `ComponentAlgorithms` | 某个成分里检测到了哪些算法 |
| `ComponentsAlgorithms` | 多个成分，一次问完 |
| `ComponentAlgorithmsInRange` | 版本区间内出现过哪些算法，分别出现在哪些版本 |
| `ComponentVersionsInRange` | 哪些版本有密码学、哪些版本没有 |
| `ComponentHintsInRange` | 检测到的协议、库、SDK、框架（分类是 `protocol` / `library` / `sdk` / `framework`） |

看一个具体的请求：

```bash
curl -X GET 'https://api.scanoss.com/v2/cryptography/algorithms/component?purl=pkg:github/scanoss/engine&requirement=>=5.0.0' \
  -H "X-Api-Key: $SCANOSS_API_KEY" | jq
```

返回的结构是这样的：

```json
{
  "component": {
    "purl": "pkg:github/scanoss/engine",
    "version": "5.0.0",
    "requirement": ">=5.0.0",
    "algorithms": [
      {
        "algorithm": "AES",
        "strength": "Strong"
      },
      {
        "algorithm": "RSA",
        "strength": "Strong"
      }
    ]
  },
  "status": {
    "status": "SUCCESS",
    "message": "Algorithms Successfully retrieved"
  }
}
```

**这一腿的逻辑，正是本系列一直在讲的那套方法。** 本系列从[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)、[快速比对算法](/2026/12/04/scanoss-fast-matching/)讲到[知识库的存储](/2026/12/04/scanoss-ldb-storage/)和[知识库怎么造](/2026/12/04/scanoss-kb-generation/)，解决的都是一个问题：**出处已知时，答案就可以直接查**。加密数据集把这件事复用到密码学维度上——你不需要读一个库的源码，只要问它「5.0.0 用了哪些算法」。

### 2.2 代码腿：Crypto Finder

Crypto Finder 是另一条腿，也是本篇的主角。官方对它的定义很朴素：

> [Crypto Finder](https://github.com/scanoss/crypto-finder) is a CLI tool that detects cryptographic algorithm usage in source code repositories. It scans codebases with one of several scanning engines and writes results in standard formats, including JSON and CycloneDX.

工作流程只有四步：

1. 你把 `crypto-finder` 指向一个源码仓库；
2. 它检测仓库里的编程语言，拉取匹配语言的密码学检测规则；
3. OpenGrep 或 Semgrep 用这些规则扫代码；
4. 结果写成 CycloneDX CBOM 或 JSON。

**这里必须把一个容易误解的点讲清楚：Crypto Finder 本身是规则驱动的，它不靠指纹认出处。** 它的识别机制和 Semgrep、OpenGrep 是同一族的——规则匹配调用点。指纹那套识别「这是哪个开源项目」的能力属于前面几篇讲的成分分析，属于 2.1 那条腿。

所以，如果要问「它和普通 SAST 有什么不同」，答案**不是**识别机制。真正的差别有三处：

| 差别 | 常规 SAST | Crypto Finder |
|---|---|---|
| **规则从哪来** | 工具方内置，或用户自己写 | SCANOSS 策展维护的远程规则集，可锁版本、可离线缓存、可与自有规则并用 |
| **输出是什么** | 漏洞列表（问题 + 位置） | 密码学**资产清单**（算法、协议、证书、密钥材料 + 位置），可直接导出 CBOM |
| **依赖怎么办** | 一般只扫你的代码 | 依赖模式下解析依赖树、扫依赖、跨包建调用图，回答「我的代码会不会走到那里」 |

第二和第三处是本文后面几节的重点。

### 2.3 两条腿在依赖模式下汇合

这里有个很值得注意的设计，把成分分析和源码扫描接在了一起。

依赖扫描的第三步是「并行扫描依赖」，但源码扫描不是唯一的入口：

> With an API key, crypto-finder can use the findings SCANOSS has already published for a dependency version instead of scanning it locally; each lookup sends the package's purl and version.

也就是说：**SCANOSS 已经发布过某个包某个版本的密码学检测结果时，直接按 purl 和版本取用，不必本地重扫。** 想关掉这个行为，用 `--no-dependency-findings-api`，让每个依赖都在本地扫。

这正是本系列那条主线在这里的落点：

```mermaid
graph TD;
    Q["要回答的问题：<br/>这段代码 / 这套依赖<br/>用了哪些加密算法"] --> L1["成分腿<br/>出处已知"]
    Q --> L2["代码腿<br/>代码已知"]
    L1 --> D1["SCANOSS 加密数据集 + 加密 API<br/>purl@版本 → 算法清单"]
    L2 --> D2["Crypto Finder<br/>规则匹配 + 调用图"]
    D1 --> D3["归并：<br/>资产 + 位置 + 可达性"]
    D2 --> D3
```

成分分析给出「**purl@版本 → 用了什么算法**」，源码扫描给出「**这段代码里在哪一行用了它**」，调用图把两者连起来，回答「**你的代码会不会真的走到那里**」。三段信息缺一不可，而 SBOM 只提供了第一段里的 `purl@版本` 那一层。

## 三、关键设计考量

### 3.1 规则集是这套东西的核心资产

密码学检测的上限就是规则集的上限。Crypto Finder 的规则不是随代码走的，是**一份被策展、被版本化、可分发的资产**。

**规则从哪来。** 默认走远程：SCANOSS 有一个密码学服务（Cryptography Service），通过 SCANOSS API 交付规则集。每次扫描时 Crypto Finder 检测目标项目的语言，拉取对应语言的规则，本地缓存 **7 天**。

**离线怎么办。** API 不可达或环境是气隙（air-gapped）时，它回退到最近一次缓存的规则，继续扫。缓存过期也允许回退，默认行为如此；`--strict` 关掉这个回退。回退能接受多久由 `--max-stale-age` 控制，默认 **30 天**，上限 **90 天**。

**怎么复现一次扫描。** 默认跟随最新规则发布；`--ruleset-version` 可以钉住某个具体发布，比如：

```bash
crypto-finder scan --ruleset-version v1.40.0 /path/to/code
```

每份报告都会在 `rules` 块里记录它用的是哪个发布。这对「上周和这周的扫描结果为什么不一样」这类问题很关键——**规则集变了，结果就会变，而规则集的版本是要能追溯的**。

**完全离线自持。** `--no-remote-rules` 关掉远程拉取，配合 `--rules-dir` 指向本地规则目录；`--rules` 也能指定单个规则文件。这两条组合起来就是「完全离线扫描」。

**规则集本体是可以下载的。** 加密 API 有一个 `DownloadRuleset` 端点，返回压缩的 `.tar.gz` 包，规则分两类：

- `dca`：Deep Code Analysis 规则，用于语义检测；
- `keywords`：基于关键词的模式匹配规则。

包内按语言分目录（`java/`、`python/`、`go/` 等），带一个 `manifest.json` 记录元数据和 `checksum_sha256`。规则格式兼容 Semgrep 和 OpenGrep。

**加速。** 因为要做语言检测，工具只加载适用语言的规则，扫描因此更快。更细的一层是 `--rule-prefilter imports`：按被扫描单元（项目本身或每个依赖批次）**丢掉其源码从不 import 的库所对应的规则**；规则的要求从规则的 import 守卫、限定名或规则里显式的 `metadata.imports` 列表里判断，要求不明的规则一律保留。这个开关默认是 `off`，只对 OpenGrep 生效。

**只换规则不换代码。** 这是个很实用的命令：规则集更新了但代码没动时，`annotate` 可以复用缓存的调用图片段重跑检测，跳过调用图重建——而建调用图（解析 + 类型推断）恰是扫描里最贵的一步。

```bash
# One-time: full scan, cache the structural fragment
crypto-finder scan --export-graph-fragment fragment.json /path/to/code

# Every rules change afterwards: detection-only re-annotation
crypto-finder annotate --import-fragment fragment.json --source /path/to/code --output annotation.json
```

官方给的量级感是：一个大库上原本要几分钟的重扫，用 `annotate` 只需要其中一小部分时间。

### 3.2 「检测到算法」不等于「这段代码不安全」

这是这类工具最容易被误用的地方，必须单独讲。**检测、判定、可达性是三层不同的东西。**

**第一层是检测。** 规则命中，产生一条密码学资产记录。记录里的 `severity`（`INFO` / `WARNING` / `ERROR`）是**规则自带的字段**，不是安全结论；`status` 默认是 `pending`，意思是「这是一条待复核的发现」。

**第二层是判定。** 「这个算法弱不弱」是另一件事，而且要靠策展表来做。新一代平台 Earnie 把这件事做成了三个独立判断：

- **Severity**：这个密码学有多弱，来源是关于算法族、密钥长度、模式、协议版本和密钥材料的策展表；
- **后量子状态**：`Vulnerable` / `Safe` / `Not applicable` / `Unassessed`；
- **出口管制信号**：为自己的出口管制自分类提供证据——工具**只给信号，不下分类结论**。

这一层有个很值得学的诚实处理：**表没覆盖的东西，工具会明说自己判不了。** 没被策展收录的算法，后量子状态是 `Unassessed`，severity 是一个占位值 `Medium`，而不是一个假装确定的判断。想知道为什么是这个结论，策展表可以公开查看（`Settings → Crypto Assessment`，按 `Algorithms` / `Key material` / `Protocols` 三张表分开，整套规则还能导出成 JSON）。

**第三层是可达性。** 弱算法如果你的程序根本不会执行到，优先级就低一些——但这里有个必须记住的限定：

> Not reached is not the same as not used.

可达性是静态分析的结论，它追不动只通过反射或配置才走到的代码。**把可达的发现看得更紧急，但绝不要把不可达的发现当成无害。**

至于「算法本身合法但用错了地方」，源文档支撑得住的形态有这么几种：

- **出口管制维度**。某些密码学技术受跨境限制，同一个算法在不同用途下合规结论可能不同。工具给证据，分类是你自己的事。
- **认证维度**。FIPS 合规要求的是特定算法的**认证**，不是「用了某个算法就算合规」。
- **用法维度**。同一个算法，模式和填充不同、IV/nonce/salt 从哪来不同、密钥材料怎么管不同，风险完全不同。工具因此把算法模式（`algorithmMode`）、填充方案（`algorithmPadding`）作为一等元数据记录，还把密钥、盐、nonce、IV 这类东西单列为 `related-crypto-material` 资产（`materialType` 可以是 `salt`、`nonce`、`initialization-vector`、`private-key`）。
- **协议版本维度**。协议是独立的一类资产（TLS、SSH 这类），版本本身是要单独看的。
- **自实现维度**。源码扫描能覆盖「依赖清单里看不到的本地修改和自写实现」——这一条正是 Crypto Finder 存在的理由之一。

**本文不会写「必须用某个算法」这类硬性规则。** 源文档没有给出这种规定，我也不会用通用密码学知识去补。**「检测到 MD5」是一个事实，「用了 MD5 就是漏洞」是另一回事**，而后者需要的是策展表 + 可达性 + 你的合规上下文，不是工具输出的一个字段。

### 3.3 运行时才知道的算法：宁可不给，也不给错的

这是一个很见功力的设计细节，值得单列。

有些程序是**运行时才读到算法名**的。工具的立场很明确：

> The scan reports no value rather than a value that can be wrong.

——**宁可不给值，也不给一个可能错的值。**

具体做法是：当一条规则按参数选择算法，而扫描跟着这个参数追到了它的值，它会为每个值各产生一条资产（`conditioned_value` 记下解析出来的值，比如 `param[0]==HmacSHA256`）。但如果这个值只能运行时才知道——从一个环境变量、一个 Java 系统属性、一个程序参数里读——那这条发现就**保持通用状态**，并在元数据里记下 `algorithmSource`，告诉你是从哪儿读的：

| 记法 | 输入 | Java | Python | JavaScript / TypeScript |
|---|---|---|---|---|
| `env:NAME` | 环境变量 | `System.getenv("NAME")` | `os.environ["NAME"]` 等 | `process.env.NAME` |
| `property:KEY` | Java 系统属性或 `Properties` 项 | `System.getProperty("KEY")` | — | — |
| `argv:N` | 第 N 个程序参数 | `args[N]` | `sys.argv[N]` | `process.argv[N]` |

多个调用方带来不同输入时，值会排序后用逗号连接，最多 16 个。

**关键的一条是：读到的名字不再被当成算法。** 文档给的两个例子值得抄下来：

> `Signature.getInstance(System.getenv("SHA256withECDSA"))` and `hashlib.new(os.getenv("sha256"))` stay unresolved instead of matching a rule for that algorithm, and the default in `System.getProperty("sig.alg", "SHA256withECDSA")` is not reported, because the input can override it.

第一行里写着 `SHA256withECDSA`，但它来自环境变量，**不能据此断言代码用的是 SHA256withECDSA**。第二行连默认值都不报——因为输入可以覆盖默认值。

什么时候工具会**放弃**给值？规则同样清楚：名字可能被重新绑定、别的模块可能在运行时写这个值（比如 `settings.ALG = os.environ["HASH_ALG"]`）、字段可能被反射写（Java 的 `Field.set`）。这些情况下它宁可不给。

反过来，**能确定的它会跨文件去追**：函数参数（调用方在另一个文件也追得到）、局部变量和常量（模块常量、跨文件导入的常量、Java 的 `static final` String、TypeScript 的 `export const`）、枚举成员、构造器设置字段后的 getter。

### 3.4 C/C++ 的死代码过滤：别报程序永远不用的算法

C/C++ 代码库里有一大块预处理器分支是**编译时就被排除**的代码。不处理它们，工具就会报出程序运行时根本不存在的算法。

Crypto Finder 会自动识别这些静态死区并排除掉里面的密码学发现：

| 模式 | 例子 | 行为 |
|---|---|---|
| `#if 0` | `#if 0 ... #endif` | 恒假，整块排除 |
| `#ifdef` | `#ifdef UNDEFINED_MACRO` | 宏未定义时排除 |
| `#ifndef` | `#ifndef DEFINED_MACRO` | 宏已定义时排除 |
| `#elif 0` | `#elif 0` | 后续分支视为死区 |
| `#else` | 与有效的 `#if` 配对 | 前置分支有效时排除 |
| 嵌套 | `#if 0 { #if 1 ... } #endif` | 递归求值 |

**不需要任何配置**：只要在目标目录里检测到 C 或 C++ 文件，这个过滤就会生效。文档给出的理由很直白：不过滤的话，`#if 0` 里的代码和永远不会被编译的平台专用分支会产生误报，工具会报出「程序运行时从不使用的算法」。

还有一条配套的细节：某个其他语言的组件里夹带的 C 代码（比如 Python 包里带着 C 源码），C/C++ 的发现照样会报出来，语言字段是 `c` 或 `c++`。

## 四、实现：跑一次扫描

### 4.1 装起来

前置条件只有一个：**要有一个扫描器**。OpenGrep（推荐）或 Semgrep，Docker 镜像里两个都带了。

```bash
# OpenGrep v1.30.2 (the version the default core mode runs against): download from https://github.com/opengrep/opengrep/releases/tag/v1.30.2
# Semgrep:
pip install semgrep==1.145.0
```

OpenGrep 是默认扫描器，**最低支持版本是 1.12.1**；默认的 core 模式对 **1.30.2** 验证过，用别的版本就退回跑 `opengrep` 命令行。core 模式直接调 `opengrep-core`，跳过 Python 包装层的启动和规则加载。

用 Go 装：

```bash
go install github.com/scanoss/crypto-finder/cmd/crypto-finder@latest
```

或者用 Docker，三个镜像的区别是：

| 镜像 | 大小 | 用在哪 |
|---|---|---|
| `latest` | ~800MB | 默认推荐：二进制 + OpenGrep + Semgrep |
| `latest-slim` | ~15MB | 只有二进制，扫描器自己带 |
| `latest-deps` | ~3GB | 依赖扫描需要的所有语言工具链 |

`latest-deps` 装的是 Go 工具链、Java（JDK 8/11/17/21，带 Maven 和 Gradle）、Rust（Cargo）和 Python 虚拟环境。注意它**不含 Semgrep**（从 0.48.0 起去掉了），要在里面用 Semgrep 得用标准镜像或者自己装。

进 CI 的写法大概是这样：

```yaml
name: Crypto Scan

on: [push, pull_request]

jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v7

      - name: Run Crypto Finder
        run: |
          docker run --rm \
            -v ${{ github.workspace }}:/workspace \
            -e SCANOSS_API_KEY=${{ secrets.SCANOSS_API_KEY }} \
            ghcr.io/scanoss/crypto-finder:latest \
            scan --output /workspace/results.json /workspace/src

      - name: Upload results
        uses: actions/upload-artifact@v7
        if: always()
        with:
          name: crypto-scan-results
          path: results.json

      - name: Check for findings
        run: |
          docker run --rm \
            -v ${{ github.workspace }}:/workspace \
            ghcr.io/scanoss/crypto-finder:latest \
            scan --fail-on-findings /workspace/src
```

### 4.2 两种模式

这是最容易混起来的地方，必须分清楚：

| | **直接扫源码** | **依赖扫描** |
|---|---|---|
| 命令 | `crypto-finder scan /path/to/code` | `crypto-finder scan --scan-dependencies /path/to/code` |
| 输入 | 源码目录 | 源码目录 + 可解析的依赖树 |
| 需要清单吗 | **不需要** | 需要（`go.mod` / `pom.xml` / `package-lock.json` / `requirements.txt` / `Cargo.toml`） |
| 需要工具链吗 | 不需要 | 需要（Go / Java / Python / Rust / Node 各自的生态工具） |
| 覆盖谁 | 只覆盖你自己的代码 | 你的代码 + 第三方依赖里的密码学使用 |
| 额外给出 | — | 归属（哪个模块哪个版本）、可达性（可达 / 不可达 / 判不了） |
| 覆盖范围 | 有规则的语言 | Go、Java（Maven 或 Gradle）、Python（pip）、Rust（Cargo）、Node（npm） |

**「不靠依赖清单」这句话说的就是左边那一列。** 你的代码里自己写的加密、自己抄来的加密、自己改过的加密，依赖清单里一个字都不会有，源码扫描照样报出来。

常用开关：

| 开关 | 作用 |
|---|---|
| `--format cyclonedx` | 直接出 CBOM |
| `--output <file>` | 结果写文件（默认 stdout） |
| `--fail-on-findings` | 有发现就报错退出，用在 CI 里卡构建 |
| `--timeout <dur>` | 扫描超时，默认 10m |
| `--include-tests` | 把测试代码也算进来 |
| `--exclude <glob>` | 按 gitignore 风格排除路径，可重复 |
| `--no-default-exclusions` | 关掉内置排除（`vendor`、`node_modules`、`shaded/`、生成的 protobuf 桩等） |
| `--languages <langs>` | 覆盖语言检测 |

超时按项目规模给建议：小项目 5m、中等项目 15m、大项目 30m、超大项目 1h 以上。

### 4.3 输出长什么样

默认输出是 SCANOSS 的 interim JSON，格式版本当前是 `1.5`：

```json
{
  "version": "1.5",
  "tool": {
    "name": "crypto-finder",
    "version": "0.1.0"
  },
  "findings": [
    {
      "file_path": "path/to/file",
      "language": "language_name",
      "cryptographic_assets": [
        {
          "start_line": 123,
          "end_line": 123,
          "match": "code snippet",
          "rules": [
            {
              "id": "rule.id",
              "message": "description",
              "severity": "INFO|WARNING|ERROR"
            }
          ],
          "status": "pending|identified|dismissed|reviewed",
          "metadata": {
            "assetType": "algorithm|certificate|protocol|related-crypto-material",
            "algorithmFamily": "algorithm_family",
            "algorithmPrimitive": "primitive_type",
            "algorithmMode": "mode_of_operation",
            "algorithmPadding": "padding_scheme"
          },
          "source": "direct|dependency",
          "dependency_info": {
            "module": "golang.org/x/crypto",
            "version": "v0.17.0",
            "purl": "pkg:golang/golang.org/x/crypto@v0.17.0"
          },
          "finding_id": "a1b2c3d4",
          "occurrence_key": "v1:0123456789abcdef"
        }
      ]
    }
  ]
}
```

几个字段值得单独说：

- **`metadata` 那四个字段是「资产」这一侧的骨架**：`assetType` 区分算法、证书、协议、密钥材料；`algorithmFamily` 是算法族；`algorithmPrimitive` 是密码学原语；`algorithmMode` 是分组密码的模式；`algorithmPadding` 是填充方案。
- **`source` 区分 `direct`（你的代码）和 `dependency`（依赖里的）**，依赖的发现额外带 `dependency_info`，里面是模块名、版本和 PURL。依赖发现的 `file_path` 是**相对于依赖根目录**的，成分身份留在 `dependency_info` 里，消费方不必从路径字符串里反解 `module@version`。
- **`finding_id` 是短哈希**，用来把 interim 报告和调用图导出对起来；`(finding_id, occurrence_key)` 才是唯一的对。
- Go 侧的公共契约在 `github.com/scanoss/crypto-finder/pkg/schema` 包里，`InterimFormatVersion` 当前是 `"1.7"`。

CBOM 那侧是 CycloneDX 1.7：

```json
{
  "bomFormat": "CycloneDX",
  "specVersion": "1.7",
  "version": 1,
  "metadata": {
    "timestamp": "2025-01-15T10:00:00Z",
    "tools": [
      {
        "vendor": "SCANOSS",
        "name": "crypto-finder",
        "version": "0.1.0"
      }
    ],
    "component": {
      "type": "application",
      "name": "scanned-project"
    }
  },
  "components": [
    {
      "type": "cryptographic-asset",
      "name": "AES",
      "cryptoProperties": {
        "assetType": "algorithm",
        "algorithmProperties": {
          "primitive": "block-cipher",
          "mode": "CBC",
          "padding": "PKCS5Padding"
        }
      },
      "evidence": {
        "occurrences": [
          {
            "location": "src/crypto/Example.java:29"
          }
        ]
      }
    }
  ]
}
```

两种格式怎么选，文档给了一张对照表：

| 特性 | Interim JSON | CycloneDX CBOM |
|---|---|---|
| **生态** | SCANOSS 专用 | 行业标准 |
| **细节程度** | 高（发现元数据、代码片段） | 中（结构化元数据） |
| **文件大小** | 较大 | 较小 |
| **适合** | 深度分析、自建工具 | 合规、集成、报表 |
| **Schema** | SCANOSS interim spec | CycloneDX 1.7 |
| **校验** | SCANOSS 工具 | CycloneDX 校验器 |

两者之间可以互转：

```bash
# Convert from file
crypto-finder convert results.json --output cbom.json

# Convert from stdin (pipe from scan)
crypto-finder scan /path/to/code | crypto-finder convert --output cbom.json

# Direct output during scan
crypto-finder scan --format cyclonedx --output cbom.json /path/to/code
```

### 4.4 依赖扫描的六步，以及可达性

依赖扫描的完整流水线是六步：

```mermaid
graph LR;
    A["① 解析依赖树"] --> B["② 加载并按语言过滤规则"] --> C["③ 并行扫描依赖"]
    C --> D["④ 跨包建调用图"] --> E["⑤ 反向追踪并归属"] --> F["⑥ 合并报告"]
```

**第一步解析依赖**用的是各生态自己的工具，问它「项目用了哪些依赖、什么版本、源码在磁盘上的哪里」。Go 用模块缓存，Java 把源码 JAR 解到 `~/.scanoss/crypto-finder/cache/sources/`，Node 用 `node_modules`，Python 用 `site-packages`，Rust 用 Cargo registry。**第二步过滤规则**很省事：Go 项目只留 `go` 规则，Java 项目只留 `java` 规则，其他语言的规则不会跑在依赖源码上。

**第三步并行扫描**，每个依赖按 `module@version` 扫一次，顺序稳定，所以重复扫描结果一致。这里有个三级来源的设计：

```mermaid
graph TB;
    W["依赖<br/>一个 module@version"] --> C{"结果缓存命中？"}
    C -->|命中| R0["缓存报告"]
    C -->|未命中| A{"SCANOSS 已发布该版本的检测结果<br/>（需要 API key）"}
    A -->|已发布| RA["已发布报告"]
    A -->|没有| P["本地并行扫描<br/>--dep-workers"]
    P --> R1["依赖报告"]
```

无论结果来自哪条路，**调用图和可达性永远用本地源码建**。

**第四步建调用图**是语法层面的，所以不需要编译器、Go 工具链、Python 解释器或 Rust 工具链。用户代码和有密码学发现的依赖被完整解析；Java 的其他依赖只贡献编译后 JAR 里的类型签名（类名、方法签名、返回类型），这已经足够跟上 `Jwts.builder().setId(id).signWith(algo, key)` 这种链式调用了。

**第五步反向追踪并归属**，这是可达性结论的来源：

```mermaid
graph TB;
    F["密码学发现<br/>chacha20.go 第 42 行"] --> C["所在函数<br/>chacha20poly1305.New"]
    C -.->|"被谁调用"| M["mypkg.SecureEncrypt<br/>用户代码"]
    M -.->|"被谁调用"| E["main.main<br/>入口"]
    E --> R["调用链<br/>main.main → mypkg.SecureEncrypt → chacha20poly1305.New"]
```

规则是：**从发现所在的函数出发，沿调用者反向走，直到走到没人调用的函数（比如 `main`）**；**只有穿过用户代码的链才保留**，整条链都待在依赖内部的丢弃；所有符合条件的路径都保留，不丢信息。

链的形状是一个有序数组：

> `[program_entry_point, ..., intermediate, ..., crypto_call_site]`

位置 `[i]` 调用位置 `[i+1]`。

**第六步合并报告**：用户代码的发现一定在，标 `source: "direct"`；依赖的发现标 `source: "dependency"` 并带 `dependency_info`。

详细的可达性切片（`call_chains`、`entry_call`、`crypto_call` 这些）**不在 interim 报告里**，要单独用 `--export-callgraph` 导出：

```json
{
  "finding_id": "a1b2c3d4",
  "call_chains": [
    [
      { "function_name": "main", "file_path": "main.go", "start_line": 15 },
      {
        "function_name": "example.com/app/mypkg.SecureEncrypt",
        "file_path": "mypkg/crypto.go",
        "start_line": 8
      },
      {
        "function_name": "golang.org/x/crypto/chacha20poly1305.New",
        "file_path": "chacha20.go",
        "start_line": 42,
        "dependency_info": {
          "module": "golang.org/x/crypto",
          "version": "v0.17.0"
        }
      }
    ]
  ]
}
```

**缓存是这套流程能落地的原因。** 一个依赖的扫描结果只取决于依赖版本和规则，所以结果被缓存起来：第二次扫描同样的依赖和规则时，依赖不再重扫，依赖扫描阶段从几分钟降到接近零。缓存键里包含规则的哈希，所以改规则会自动让旧条目失效，不用手工清。磁盘后端失败不致命（记个警告继续跑），Postgres 后端失败则是致命的（配置错了会让整个集群静默失去缓存共享，所以它选择直接报错）。

### 4.5 加密资产与「随机源」的关系

还有一条 0.51.0 之后的行为值得知道，它和「参数不当」这类风险直接相关：当扫描建了调用图时，**在一个函数里从随机源抽出的盐、nonce 或 IV，在另一个函数里被使用**这种情况会被报出来——一条 `related-crypto-material` 资产，和随机抽取那处同一个位置、同一套规则，元数据里只放 `assetType` 和 `materialType`（`salt`、`nonce`、`initialization-vector` 之类）。

判定依据是「契约知识库」声明了哪些参数是哪种材料，覆盖 Python 的 `cryptography` 与 PyCryptodome、Go 的 `crypto/cipher` 与 `pbkdf2`/`hkdf`/`scrypt`/`argon2`、Java 的 JCA 参数规范、Rust 的 OpenSSL/`pbkdf2`/`hkdf`/`aes-gcm`、Node 的 `crypto`。文档给的例子很形象：`salt = os.urandom(16)` 传给一个 helper，helper 里调 `PBKDF2HMAC(salt=salt)`，那么 `os.urandom` 那一行上就会有一条 `salt` 资产。而如果这个值在被使用前可能被重新绑定或覆写、通过字段/集合/接口调用传递、或者传到了互相矛盾的契约上，**就不报**。

这条规则背后是一个很朴素的判断：**密钥材料和随机源的位置，本身就是密码学用法是否正确的一部分**。

## 五、Earnie：把这套能力做成平台里的一个域

Crypto Finder 是命令行工具。新一代平台 Earnie 把同样的能力做成了平台里的一个**域**（和开源、AI 出处并列），做法上有几个值得学的设计：

- **策展表是公开可查的。** `Settings → Crypto Assessment` 页面把算法、密钥材料、协议三张表摊开，每行能看密钥长度和模式变体、后量子判断的理由、出口管制那一行，以及**每个值引用了哪些来源**；整套规则还能导出成 JSON。
- **判断和检测分开呈现。** 严重度、后量子状态、出口管制信号是三个独立维度，不是揉进一个分数。策展表最高到 `High`，而可达的发现比策展严重度高一级，所以**只有可达的发现才可能是 `Critical`**。
- **策略模板直接映射条款。** 七个密码学模板覆盖可达的弱密码学、后量子脆弱的密码学、弱的有限域密钥长度、弱椭圆曲线、遗留协议版本、超出口阈值的机密性密码学和未决的出口证据；**PCI DSS 4.0 — 12.3.3** 和 **CRA — Annex I(2)(e)** 两套监管模板能一键选中对应条款的所有模板。
- **证据链是产品化的。** CBOM 是 SBOM 快照里的一个导出项；含密码学资产且跑过密码学检测的快照，还会额外产出一份出口管制证据报告（一个 HTML 文件），列出检测到的资产、它们的出口管制信号、扫了什么、用了哪套规则。

关于 Earnie 的整体，见[这一篇](/2026/12/04/scanoss-earnie/)。

## 六、代价与边界

### 6.1 静态分析的天花板

调用图是从语法上的调用表达式建起来的，因此**接口分派、基于反射的调用、作为参数传递的函数值都解不了**。这不是实现偷懒，是静态分析的固有边界，官方在「Limitations」里第一条就写着这件事。

语言特定的坑更多：

| 语言 | 边界 |
|---|---|
| **Java** | 变量类型只按语法跟踪，接口方法调用点和抽象类方法调用点会扇出到同名同元数的具体实现上——这是「名字 + 元数」的启发式，不是真正的类型解析，**可能过度匹配兄弟实现里的同名重载**；缺源码 JAR 的依赖在调用图导出里标 `without_source: true`，从应用出发的每条路径都穿过它时结论是 `unknown` 而不是 `unreachable` |
| **Python** | 依赖必须已安装（或者加 `--install-dependencies`）；纯 C 扩展包没有 Python 源码，扫不了；`getattr`、`__getattr__`、元类魔法这些动态分派追不到 |
| **Rust** | 没有 trait 分派（`dyn Cipher` 这类方法调用只按类型名做语法解析）；宏生成的函数（`proc_macro`）在语法解析里不可见；解析器假设 `src/` 是 crate 根，非标准的 `[lib] path` 配置可能产生错误的模块路径 |
| **Go** | 只覆盖生产导入闭包；构建约束按**扫描宿主机**的 `GOOS` / `GOARCH` 求值，所以只给别的平台准备的模块不进清单；跨模块的方法解析不做——`cipher.Encrypt()` 这类调用记录的是变量名当类型 |

### 6.2 依赖扫描不是免费的

- **要工具链。** 依赖模式需要各生态的解析工具，这就是 `latest-deps` 镜像 ~3GB 的原因。
- **依赖得先装好。** Node 和 Python 的依赖是从「已经装好的」地方读的，项目没装就得先装。`--install-dependencies` 可以让扫描自己装（要联网），但官方对此有一条警告：**只有以源码分发包发布的 Python 包，构建时会执行包里的代码**，所以这个开关只该在隔离沙箱里开。
- **Maven 是三级回退。** 第一级用 `--fail-never` 跑 reactor，第二级按模块解析，第三级是本地安装再试。第三级需要编译，可能因为缺特定 JDK 版本或构建工具而失败。
- **Go 的依赖只扫真正会被编译的文件。** 一个 Go 程序只包含它 import 的包，而每个包里只有构建会编译的文件。所以依赖扫描读的就是那部分文件，不多不少。

### 6.3 规则缓存过期回退是个双刃剑

默认行为是：缓存过期且 API 不可达时，**继续用旧缓存扫**，并允许 `--max-stale-age` 规定的窗口内（默认 30 天）这么做。好处是气隙环境能干活；代价是**你可能在用一套过期的规则做合规扫描，而报告看起来和平时没有区别**。`--strict` 关掉回退——要严格，就该关。

### 6.4 其他几条

- **语言覆盖是有限的。** 规则集覆盖 C/C++、C#、Go、Java、JavaScript/TypeScript、Kotlin、PHP、Python、Ruby、Rust、Swift 等，但依赖扫描的生态只支持 Go、Java、Python、Rust、Node。
- **可达性结论有真空地带。** 不做依赖解析时（或者解析不出任何依赖），工具没有「用户包」这个集合可用来判定可达性，**所有发现都会报 `not_applicable`**，而不是 `reachable` 或 `unreachable`。这是个很容易被误读的状态：它不是「不可达」，是「这个问题没问」。`--export-callgraph-project-reachability` 可以用项目自己的源码包补上这个集合，但它把目标下所有源文件都当第一方代码，内置排除没覆盖到的 vendored 包会被误判成项目代码而不是依赖。
- **报告是待复核清单，不是结论。** 每条发现的 `status` 默认 `pending`。**工具告诉你「这里有一处算法使用」，判定和处置仍然是人（或你接进去的策略）的事。**
- **版本线要跟。** 这条在加密 API 侧同样成立：查出来的算法结论对应的是**你给的那个版本**，而组件的算法能力会随版本变化——这正是 `ComponentVersionsInRange` 这类端点存在的理由。拿着「5.0.0 的结论」去描述一个正在用的旧版本，是典型的误用。

## 小结

Crypto Finder 干的事，用一句话说清是：**把「这段代码用了哪些加密算法」从一个靠人读代码回答的问题，变成一个可以进 CI 的命令**。

它和本系列前面几篇的关系是清晰的：成分分析那一套（[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)、[快速比对](/2026/12/04/scanoss-fast-matching/)、[存储实现](/2026/12/04/scanoss-ldb-storage/)、[知识库生成](/2026/12/04/scanoss-kb-generation/)、[工具全景](/2026/12/04/scanoss-tool-overview/)）解决的是「这是谁」，Crypto Finder 解决的是「用了什么密码学算法」；而加密 API 和加密数据集那一腿，恰恰是前一套方法在密码学维度的复用——**出处已知，答案就已知**。两条腿在依赖扫描里汇合：成分分析给出 `purl@版本 → 用了什么算法`，源码扫描给出「在哪一行」，调用图给出「会不会真的走到」。

这篇里最该记住的三件事：

**规则集是核心资产，不是附属品。** 它被策展、被版本化、能锁版本复现、能离线自持、能和自有规则并用，改规则还能只重跑检测不重建调用图。「报告里的结果依赖哪套规则」是可追溯的。

**「检测到算法」和「这段代码不安全」之间隔着一整套判断。** 检测只告诉你这里有一处算法使用；弱不弱是策展表的事，会不会执行到是可达性的事，合不合法是你的合规上下文的事。工具给出的严重度字段是规则属性，不是安全结论。

**宁可不给，也不给错的。** 算法在运行时才决定时，工具不给算法名，而是告诉你在哪儿读；值可能被重绑定或反射改写时，它放弃给值。一个诚实的「我判不了」，比一个看着确定的错答案有用。

接下来这几篇把这个系列补齐：[成分解析](/2026/12/04/scanoss-decoration/)讲成分怎么从指纹还原出来，[目录级匹配](/2026/12/04/scanoss-hfh-matching/)讲整目录怎么比，[高精度片段匹配](/2026/12/04/scanoss-hpsm/)讲位置精度怎么提，[输出侧](/2026/12/04/scanoss-sbom-output/)讲 SBOM 怎么出，[生命周期状态](/2026/12/04/scanoss-lifecycle-status/)讲成分的维护状态，[Earnie](/2026/12/04/scanoss-earnie/)讲新一代平台。winnowing 的原理在[更早的一篇](/2026/12/04/winnowing-algorithm/)里。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| Crypto Finder 的定位（检测源码仓库中的密码学算法使用、用若干扫描引擎扫描、输出 JSON 与 CycloneDX）、工作流程四步、为什么需要密码学清单（PCI-DSS、NIST SP 800-175B）、远程策展规则与本地缓存、规则集版本锁定、离线模式与 `--strict`、`annotate` 复用图片段、C/C++ 死代码过滤的六种预处理器模式与自动生效、五类用例、密码学服务的规则获取与离线模式 | [SCANOSS 文档 · Crypto Finder Overview](https://docs.scanoss.com/en/latest/cli/crypto-finder/overview.md) |
| 密码学检测的动机：实现藏在传递依赖里 / 随版本变化 / 没有文档 / 不是抗量子的；HTTP 库间接引入 1024 位 RSA 与 MD5 的例子；「看不见就管不住」；监管压力（CRA、DORA、第 14028 号行政令）、FIPS、出口管制、密码学敏捷性；SBOM 与 CBOM 的分工；四条策略路径（成分级检测、源码扫描、协议与框架识别、版本区间分析）；加密数据集、加密 API、Crypto Finder、SBOM Workbench、SCANOSS-PY 各自的定位 | [SCANOSS 文档 · Cryptography Detection](https://docs.scanoss.com/en/latest/introduction/use-cases/crypto-detection.md) |
| 加密 API 的端点与字段：`ComponentAlgorithms` / `ComponentsAlgorithms` / `ComponentAlgorithmsInRange` / `ComponentVersionsInRange` / `ComponentHintsInRange` 与 `versions_with` / `versions_without`；错误码（`INVALID_PURL`、`COMPONENT_NOT_FOUND`、`NO_INFO`、`INVALID_SEMVER`）与组件级错误时整体状态仍为 `SUCCESS`；hint 的四种分类；`DownloadRuleset` 的 `dca` 与 `keywords` 两类规则集、版本指定方式、`manifest.json` 与 `checksum_sha256`、按语言分目录的包结构 | [SCANOSS 文档 · Cryptography API](https://docs.scanoss.com/en/latest/apis/encryption-api.md) |
| interim JSON 的格式规范与字段表（`cryptographic_assets`、`metadata` 的 `assetType` / `algorithmFamily` / `algorithmPrimitive` / `algorithmMode` / `algorithmPadding`、`source`、`dependency_info`、`finding_id`、`occurrence_key`、`parameter_conditions`、`conditioned_value`）、格式版本 `1.5` 与 Go 契约 `InterimFormatVersion` 为 `1.7`、`algorithmSource` 的三种取值与「运行时读取的算法不再被当作算法」、随机源与 `related-crypto-material` 的关联、CycloneDX CBOM 的示例与四种资产类型、两种格式的对照表 | [SCANOSS 文档 · Crypto Finder Output formats](https://docs.scanoss.com/en/latest/cli/crypto-finder/output-formats.md) |
| 依赖扫描的六步流水线、依赖解析与各生态的解析方式、规则的按语言过滤、依赖扫描的三级来源（缓存 / SCANOSS 已发布结果 / 本地并行扫描）、调用图与 Java 字节码类型签名、跨文件解析算法参数的四类来源、无法确定时宁可不给值、反向追踪规则与调用链数组形状、`source` 与 `dependency_info` 的归属输出、结果缓存与缓存键设计、各生态的解析细节、Limitations 里的静态分析边界与各语言限制 | [SCANOSS 文档 · Dependency scanning and call chain attribution](https://docs.scanoss.com/en/latest/cli/crypto-finder/dependency-scanning.md) |
| 常用命令示例（远程规则集、本地规则、CBOM、`--fail-on-findings`、合并自有规则、`--no-cache`、`--ruleset-version v1.40.0`、`convert`、`annotate`）、配置优先级、`scanoss.json` 的用法、常用命令行参数表（`--ruleset-version`、`--scanner`、`--scanner-jobs`、`--opengrep-mode`、`--rule-prefilter`、`--format`、`--fail-on-findings`、`--timeout` 默认 10m、`--include-tests`、`--exclude`、`--detect-paths-from`、`--scan-dependencies`、`--dep-ecosystem`、`--dep-workers`、`--no-dependency-findings-api`、`--findings-cache`、`--export-callgraph` 系列）、`--max-stale-age` 默认 30 天上限 90 天、规则缓存 7 天 TTL | [SCANOSS 文档 · Crypto Finder Quick start](https://docs.scanoss.com/en/latest/cli/crypto-finder/quick-start.md) |
| 配置优先级链、配置文件与环境变量清单、纯 HTTP API 的拒绝与 `--allow-http` 例外、Java 运行时选择、结果缓存两种后端与行为差异、内置排除规则清单、`--rule-prefilter imports` 的判定依据、OpenGrep core 模式与回退条件、语言检测与支持的语言列表、超时与重试策略、按项目规模的超时建议 | [SCANOSS 文档 · Crypto Finder Configuration](https://docs.scanoss.com/en/latest/cli/crypto-finder/configuration.md) |
| 安装前置（OpenGrep 最低 1.12.1、core 模式对 1.30.2 验证、Semgrep 1.145.0）、Go 安装命令、三个 Docker 镜像的差异、CI/CD 的 GitHub Actions 写法、`latest-deps` 镜像包含的语言工具链且不含 Semgrep | [SCANOSS 文档 · Crypto Finder Installation](https://docs.scanoss.com/en/latest/cli/crypto-finder/installation.md) 与 [Docker usage](https://docs.scanoss.com/en/latest/cli/crypto-finder/docker-usage.md) |
| Earnie 的密码学域：四种资产、检测规则记录调用点与精确行、三个判断（严重度 / 后量子状态 / 出口管制信号）、未收录算法时严重度是占位 `Medium`、可达性三态与「不可达不等于没在用」、策展表的公开查看与规则集导出、七个密码学策略模板与 PCI DSS 4.0 / CRA 条款映射、CBOM 只能走 CycloneDX 的原因、出口管制证据报告 | [SCANOSS 文档 · Earnie · Cryptography](https://docs.scanoss.com/en/latest/earnie/domains/cryptography.md) |
