---
layout: article
title: "SCANOSS 的输出侧：从指纹结果到一份能用的 SBOM"
date: 2026-12-04 21:35:00 +0800
tags: [SBOM, 输出格式, 供应链治理]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前面六篇讲的都是「怎么找到成分」——指纹怎么算、怎么查、怎么存、知识库怎么造。这一篇讲**找到之后怎么交付**：一份扫描结果，怎么变成一份别人能用的 SBOM。
>
> SCANOSS CLI 写三种格式：`raw`（默认的中立清单）、**SPDX 2.3**、**CycloneDX 1.7**。它们不是三选一，而是**三种消费者**——机器流水线要 raw，要往合规系统里塞要 CycloneDX，要给人审计要 SPDX。
>
> 本篇的重心是**输出的取舍**，不是字段列表。最关键的一个观察是：**raw 里的 `match_index`（这个成分在某个文件的候选列表里排第几）在另外两种格式里无处安放**——不是没做，是那两种格式装不下。SPDX 2.3 根本没有逐文件证据，CycloneDX 有 `evidence.occurrences` 但没有对应字段。**格式能表达什么，决定你能保留多少溯源信息。**
>
> 后半篇讲交付侧的两个动作：`sbom` 命令做**离线格式转换**（不联系 API，但尽力而为、**有损**），`enrich` 做**基于 PURL 的再装饰**（不重新指纹、不需要源码树，可以定期重跑刷新层）。

<!--more-->

## 一、这一段链路要解决什么问题

前面六篇把 SCANOSS 从源码走到成分的那一段讲完了：指纹怎么生成（[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)）、工具整体长什么样（[工具介绍](/2026/12/04/scanoss-tool-overview/)）、指纹怎么变成成分（[快速比对算法](/2026/12/04/scanoss-fast-matching/)）、成分存在哪里（[LDB 存储](/2026/12/04/scanoss-ldb-storage/)）、知识库怎么造出来（[知识库生成](/2026/12/04/scanoss-kb-generation/)）。这一篇是这条链路的最后一段：**找到成分之后，怎么把它交付出去**。

输出侧要回答的其实是三个问题。

**第一，同一份事实要喂给不同类型的消费者。** 一份 SBOM 可能同时要进 CI 流水线（要机器能逐文件复核）、要交给合规团队（要人看得懂许可证）、还要塞进客户的安全系统（要对方系统认的格式）。这三种需求对同一份数据的要求是不一样的。

**第二，每种格式的表达能力有天花板。** 你的数据里有些东西这个格式根本装不下——漏洞就是最典型的例子：SPDX 2.3 没有漏洞模型。

**第三，数据会过期。** 发行版发出去之后代码就不再变了，但「这个成分有哪些已知漏洞」每天都在变。这决定了输出侧不能只有一次性转换，还得有可重复运行的刷新机制。

这三问分别对应本文的三段：格式之间的取舍（第三、四、五节）、离线转换与再装饰（第六、七节），以及最后的代价与边界（第八节）。

### 1.1 三种格式，三个消费者

| 格式 | 定位 | 装得下什么 | 装不下什么 |
|---|---|---|---|
| `raw` | **默认**。SCANOSS 自己的中立清单 | 每个 `--include` 层都渲染，成分带逐文件证据 | 不绑定任何外部 schema |
| `spdx` | SPDX 2.3。合规与审计 | 成分、许可证 | `vulns` / `crypto` / `geo` |
| `cyclonedx` | CycloneDX 1.7。安全工具流水线 | 成分、许可证、证据、漏洞 | `crypto` / `geo` |

**这不是三个档次，是三种消费者。** raw 保留得最多，给机器流水线；CycloneDX 把漏洞和证据都摆到台面上，给安全工具；SPDX 把许可证讲清楚，给人审计。

## 二、总览：一份结果，三份交付

```mermaid
graph TD
    A["源码树"] --> B["指纹 + 匹配<br/>SCANOSS 引擎"]
    B --> C["raw 清单<br/>默认输出"]
    C --> D["sbom 命令<br/>离线转换，不联系 API"]
    D --> E["SPDX 2.3"]
    D --> F["CycloneDX 1.7"]
    C --> G["enrich 命令<br/>按 PURL 回查 API"]
    G --> H["刷新后的清单或 SBOM<br/>格式可保持不变"]
    E --> I["合规与审计"]
    F --> J["安全流水线"]
    H --> J
```

从扫描到交付一共只有**三条路径**，它们不是并列的三选一，而是**先有一份扫描结果，再从它派生出交付物**：

| 路径 | 命令 | 联系 API？ | 产物 |
|---|---|---|---|
| 扫描时直接产出 | `scanoss-cli scan ... --format <格式>` | 是 | 指定格式的清单 |
| 离线转换 | `scanoss-cli sbom <输入> --format <格式>` | **否** | 指定格式的清单 |
| 再装饰 | `scanoss-cli enrich <输入> --include <层>` | 是 | 刷新过层的清单或 SBOM |

### 2.1 扫描时直接产出

```bash
scanoss-cli scan ./my-project --api-key "$SCANOSS_API_KEY" --format raw       --output results.json
scanoss-cli scan ./my-project --api-key "$SCANOSS_API_KEY" --format spdx      --output sbom-spdx.json
scanoss-cli scan ./my-project --api-key "$SCANOSS_API_KEY" --format cyclonedx --output sbom-cdx.json
```

`-f, --format` 的**默认值是 `raw`**，可选值就是 `raw` / `spdx` / `cyclonedx` 三个。

**这一步有一个容易被忽略的细节**：如果选定的格式装不下某个 `--include` 层，CLI **根本不去取那一层**，并且提前打印一条消息。也就是说，**格式选择会反过来影响你采集什么数据**——扫的时候选 `spdx`，漏洞层连查都不会查。

### 2.2 输出侧与「在哪里匹配的」无关

还有一条容易被忽略的等式：**输出侧拿到的是同一份东西，不管匹配是在哪台机器上做的。**

在受限网络里做指纹、把指纹文件搬到联网机器上跑 `scan wfp`——**产出的就是一份普通的 raw 清单**：

```bash
scanoss-cli scan wfp project.wfp \
  --settings scanoss.json \
  --include licenses,vulns \
  --output scanoss-results.json
```

`scan wfp` 接受扫描那一侧的标志（`--format`、`--include`、`--settings`、`--identify`、`--ignore`、`--ranking-threshold`、`--chunk-size`、`--poll-interval`），**它写出的 raw 清单和普通 `scan` 是一样的**，所以后面所有配方都能照用。

连中断也能续上：上传结束时 CLI 就把 scan ID 打出来，连接断了就用 `results` 接着等：

```bash
scanoss-cli results <scan-id> --settings scanoss.json --include licenses,vulns --output scanoss-results.json
```

**这一条对输出侧的意义是：格式、层、证据粒度这些决策，与你的代码在哪台机器上被扫描无关。** 真正决定「SBOM 里有什么」的，只有 `--format` 和 `--include` 这两个开关。

## 三、raw：默认的那份中立清单

raw 是整个输出侧的中心，后面两种格式都是它的投影。先把它自己的形状讲清楚。

### 3.1 五个特征

官方对 raw 的描述是一句话，但里面塞了五条设计决定：

| 特征 | 含义 |
|---|---|
| **成分按 `scope` 打标** | 检测到的成分和声明出来的成分不是一回事，`scope` 把两者分开。`deps` 层的成分带 `"scope": "declared"` |
| **各层数据内联在成分上** | 许可证、加密算法这些不是另开一张表，而是挂在成分自己身上 |
| **漏洞是一个扁平列表** | 不是按成分嵌套在成分里，而是在清单顶层铺开 |
| **包在带版本号的外壳里** | 输出有明确的格式版本，便于将来演进 |
| **渲染每一个 `--include` 层** | 别的格式会挑着丢，raw 一个都不丢 |

顶层那两个数组的名字可以直接从官方脚本里看到——`components` 和 `vulnerabilities`：

```bash
jq -r '"Components: \(.components | length)   Vulnerabilities: \(.vulnerabilities // [] | length)"' "$inventory"
```

**「漏洞是扁平列表」这个选择值得说一句。** 嵌套式的模型（每个成分挂自己的漏洞列表）在语义上更整齐，但扁平列表有个实际好处：**查「这份清单里所有已知漏洞」不需要遍历成分树**，一次过滤就完事。这个选择更偏向「拿来做门禁」，而不是「拿来做展示」。

### 3.2 身份：什么算同一个成分

**PURL 和版本都相同，就合并成一个成分。** 官方给的例子很具体：一个同时列在 `package.json` 和 `package-lock.json` 里的包只出现一次；一个既被代码检测到、又被清单声明的成分也只出现一次。

**同一个 PURL 的不同版本保持分开。**

这条规则解决的是 SBOM 里最常见的重复问题：清单文件之间互相引用、检测结果和声明结果指向同一个包——如果不做归并，一份 SBOM 里同一个包会出现好几遍，下游的去重逻辑就成了每个消费者自己的活。

顺带说清一件事：**这些归并和排序都发生在客户端**。CLI 会在结果回来之后依次跑 `scanoss.json` 里的 BOM 规则——`bom.ignore` 丢成分、`bom.identify` 把成分提到该文件匹配列表的最前面、ranking 阈值筛匹配、`bom.remove` 中化整个文件、`bom.replace` 重新指向。**这些规则跑完，成分的列表和位次才定下来。**

### 3.3 排序：为什么你的项目排第一

成分在清单里的顺序是三级排序：

1. **它是多少个文件的主要匹配来源**；
2. **它匹配了多少个文件**；
3. **`url_hash`**。

官方把这条规则的后果说得很直白：**扫描自己的项目时，这个顺序把你的项目排在最前，它的 vendored 依赖排其次，fork 和镜像垫底。三种格式都用这个顺序。**

这不是按重要性排序，是按**「证据强度」排序**。一个成分越是很多文件的主要匹配来源，它就越可能是这份代码的真正出处；只是被匹配到但不是主来源的成分（fork、镜像、打包分发的副本）就往后排。

**这条排序规则是跨格式一致的**——raw、SPDX、CycloneDX 里成分的先后完全相同。所以三种格式之间转换时，顺序信息不会乱。

## 四、`match_index`：raw 里别处没有的东西

这一节是本文的重心。

### 4.1 候选列表按来源优先

对每一个文件，扫描器给出的候选成分是**来源优先**排的：

> **第一个候选是这个文件「来自」哪个成分**——比如它属于哪个 vendored 依赖。**其余候选是「谁分发了它」**：fork、镜像、打包的副本。

这个顺序就是「这个文件到底抄自谁」的答案，而后面的都是转手传播的。

### 4.2 raw 按成分分组，于是顺序被转置了

问题在于：**raw 的输出是按成分分组的**——一个成分一块，它匹配的所有文件作为它的证据挂在下面。

分组这件事把「以文件为主」的顺序**转置**成了「以成分为主」。于是每个文件的候选列表在输出里被打散了，散在多个成分块里。

**`match_index` 就是把这个被打散的顺序重新钉住的那根钉子**：它记录「这个成分在这个文件自己的候选列表里排第几」。

官方给的例子最短也最清楚：

```json
{ "purl": "pkg:github/curl/curl",
  "evidence": [ { "path": "lib/url.c", "match_type": "file", "match_index": 0 } ] },
{ "purl": "pkg:github/some-fork/curl",
  "evidence": [ { "path": "lib/url.c", "match_type": "file", "match_index": 1 } ] }
```

同一个文件 `lib/url.c`，在 curl 本体下面 `match_index` 是 `0`，在它的 fork 下面是 `1`。

**`match_index` 为 `0` 表示主要匹配**——这个文件来自 curl，而不是来自那个 fork。

### 4.3 怎么用它

**要重建某个文件的候选列表，就把它的证据跨成分收集起来，按 `match_index` 排序。**

这一步是机械的：把所有成分块的 `evidence` 摊平，过出 `path` 等于你要查的那个文件，按 `match_index` 升序排。排出来的第一个就是主要匹配。

### 4.4 三条例外

`match_index` 不是无条件存在的：

- **在 `declared` 证据上没有。** 声明型证据没有候选列表——包是清单里写明的，不是从代码里认出来的，没有「来自谁」的问题。
- **在 v0.10.0 之前写出的文档里也没有。** 老清单拿不到这个字段。
- **两个同 PURL 同版本的目录条目合并成一个成分、而且都匹配了同一个文件时**，那个文件只保留一条证据：**两者中位置更好的那条**。

第三条是归并的副作用：合并把两条证据压成了一条，位次靠前的那条胜出。

### 4.5 为什么另外两种格式装不下它

这是全文最想留下的一句：

> **只有 `raw` 输出有 `match_index`。CycloneDX 的 `evidence.occurrences` 没有对应字段，SPDX 根本没有逐文件证据。**

把它拆开看：

| 格式 | 有逐文件信息吗？ | 有「候选位次」吗？ |
|---|---|---|
| `raw` | 有（成分分组下的 `evidence`） | **有**（`match_index`） |
| `cyclonedx` | 有（`evidence.occurrences`） | **没有** |
| `spdx` | **没有** | **没有** |

**这不是实现偷懒，是格式的表达能力问题。**

- SPDX 2.3 的模型里，**组件是清单的主体，文件不是它的组成部分**。一份 SPDX 说的是「这个软件由这些组件构成」，没有位置说「这个文件来自哪个组件」。所以逐文件证据**无处安放**——不是丢了，是**没有对应的槽位**。
- CycloneDX 有 `evidence.occurrences`，能表达「这个文件出现在这个组件里」。但它的字段模型里**没有「这个组件是该文件的第几个候选」这一项**。CycloneDX 保留了「文件与组件的关联」，丢掉了「关联的强弱与次序」。

于是三者的信息量是一个**严格的递减链**：

```text
raw        ：文件 → 候选列表（有次序）→ 成分
cyclonedx  ：文件 → 成分（次序丢失）
spdx       ：           成分
```

**格式能表达什么，决定你能保留多少溯源信息。** 这也是为什么 raw 不是「一种 JSON」，而是**原始记录**：它是唯一一个把「证据是怎么来的」完整保留下来的格式。另外两种是面向特定消费器的**投影**，投影必然丢东西。

## 五、SPDX 2.3 与 CycloneDX 1.7

### 5.1 SPDX 2.3

**定位：给人审计。**

- 丢 `vulns` / `crypto` / `geo` 三层；
- **同一个成分上有多个许可证时，用 `AND` 合并**；
- 没有逐文件证据。

那个 `AND` 合并规则是个典型的「表达力换简洁」的取舍：拼成字符串的时候，「这个成分同时受 A 和 B 约束」这件事必须写清楚——写成 `A AND B` 就不会有人误读成二选一。**代价是许可组合的语义被压扁了一层**：CLI 的合并规则只有一条，一律用 `AND`，所以「A 或者 B，任选其一」这类条件性授权，在这个输出里表达不出来。

### 5.2 CycloneDX 1.7

**定位：给安全工具流水线。**

- 带许可证、证据、漏洞；
- 丢 `crypto` / `geo`；
- **带 `scanoss:identified` 属性**——被 `scanoss.json` 批准的成分，在 CycloneDX 里带这个属性。

这里有一个值得注意的**粒度差**：**被批准（identified）这个标志，只有 raw 有逐文件的细节**。CLI 会把它写在每个被匹配文件的证据上，同时在成分上写一份汇总；而 CycloneDX 只承载**成分级**的那一份，`raw` 才承载逐文件的那一份。

**所以同一份数据，CycloneDX 里的批准信息是「这个成分被批准了」，raw 里的批准信息是「这个成分在这几个文件上被批准」。** 审批要精确到文件粒度的时候，只有 raw 能给你。

### 5.3 层能力对照

| 层 | raw | CycloneDX | SPDX |
|---|---|---|---|
| 成分与证据 | 有 | 有 | 有 |
| 许可证 | 有 | 有 | 有 |
| 漏洞 | 有 | 有 | **没有**。CLI 把它略去并打印警告 |
| 加密算法、地理来源 | 有 | **没有** | **没有** |

这张表有个用途很容易被忽略：**它同时也是「扫描时该 `--include` 什么」的决策依据**。你最终要交 SPDX，那 `vulns` / `crypto` / `geo` 三层在扫描阶段就不必采集——不是「采了再丢」，是**根本不采**。

### 5.4 更广的格式集合

顺带说明一个容易混淆的地方。SCANOSS 文档另有一页列的是**整个工具链**支持的 SBOM 格式，比 CLI 的三种更多：

- **CycloneDX** —— 供应链成分分析的行业标准格式；
- **SPDX Lite** —— SPDX 标准的轻量变体；
- **Plain JSON** —— 原始 SCANOSS 扫描输出，**反映 SCANOSS 结果的原生结构，不绑定外部 schema**（这就是 raw）；
- **CSV** —— 表格格式，适合报表流水线、数据处理或电子表格分析。

这一页还说明 SBOM 生成不只走命令行，还有**桌面应用和 CI/CD 集成**两条入口。

**所以「三种格式」说的是 `scanoss-cli` 写文件时给的选择**，不是 SCANOSS 全家桶能产出的所有形态。CSV 在 CLI 这一层没有对应的 `--format` 值——`--format` 只收 `raw` / `spdx` / `cyclonedx` 三个值。CSV 出现在更广的那个格式集合里，属于工具链的其他入口。

## 六、离线转换：`sbom` 命令

### 6.1 它做什么

`sbom` 命令在**格式之间转换**，**不联系 API**。输入格式**从文件内容判断**，所以你不需要告诉它「这是什么格式」：

```bash
# SPDX -> CycloneDX
scanoss-cli sbom bom.spdx.json --format cyclonedx --output bom.cdx.json

# CycloneDX -> SPDX
scanoss-cli sbom bom.cdx.json --format spdx --output bom.spdx.json

# scanoss raw result -> CycloneDX or SPDX
scanoss-cli sbom results.json --format cyclonedx --output bom.cdx.json
```

命令接受 `-f, --format`（`cyclonedx` 或 `spdx`）和 `-o, --output`。

**注意这里有个不对称**：`sbom` 的目标格式只有 `cyclonedx` 和 `spdx` 两种——**没有 `raw`**。转换是投影，投影不能反着来。而 `enrich` 的 `-f, --format` 三个都收（含 `raw`）。要拿回 raw，只有两条路：重扫，或者用 `enrich --format raw`。

### 6.2 尽力而为：有损

这一条必须说透：

> **转换是尽力而为的。** CLI 会丢掉目标格式表达不了的数据，并打印一条警告。**例如 SPDX 2.3 没有漏洞模型，所以转成 `spdx` 会把漏洞全部略去。**

所以正确的说法不是「可以无缝转换」，而是：**`sbom` 保住了什么，取决于目标格式的模型有多宽**。

而且**丢弃只打印警告，不算失败**。这意味着：

> **转换本身不会让你的流水线失败。缺了漏洞的 SPDX 会安静地通过任何「文件存在且格式正确」的检查。**

### 6.3 一次扫描，多种交付

官方的发行版 SBOM 配方把这个模式讲得很清楚：**扫一次，离线转出两种 SBOM**，随发行版一起发布。

```bash
# 1. One scan, with the declared dependencies, licences, and vulnerabilities.
scanoss-cli scan . \
  --include deps,licenses,vulns \
  --output "$inventory"

# 2. Convert offline: no second scan, no API calls.
scanoss-cli sbom "$inventory" --format cyclonedx --output "$cyclonedx"
scanoss-cli sbom "$inventory" --format spdx      --output "$spdx"

# 3. Sanity checks before publishing.
jq -e '.bomFormat == "CycloneDX"' "$cyclonedx" > /dev/null
jq -e '.spdxVersion | startswith("SPDX-2.")' "$spdx" > /dev/null
```

**第 3 步是这段配方里最值钱的两行。** 因为转换是尽力而为的、失败是静默的，所以**必须自己验**：`jq -e` 在文件不是预期格式时返回非零，**流水线会在发布坏 SBOM 之前停住**。

这个配方还给出了三种产物的分工：

| 文件 | 内容 | 用途 |
|---|---|---|
| `inventory-<version>.json` | raw 清单：每个成分带它的证据、许可证，外加一份扁平的漏洞列表。**所有层都在** | 自己的存档；也是日后刷新的输入 |
| `sbom-<version>.cdx.json` | CycloneDX 1.7：成分、许可证、证据、漏洞 | 安全工具，以及要 CycloneDX 的客户 |
| `sbom-<version>.spdx.json` | SPDX 2.3：成分和许可证，多许可证用 `AND` 合并 | 许可证合规，以及要 SPDX 的客户 |

**保留 raw 是有意的**：它是唯一一份既留得住证据细节、又能喂给后面 `enrich` 的文件。

### 6.4 只留一种格式的变体

配方也给了「只要一种格式」的走法：

```bash
scanoss-cli scan . --include deps,licenses,vulns --format cyclonedx --output sbom.cdx.json
```

官方说得很坦白：**你失去了 raw 清单**，但**仍然可以在日后刷新那个 CycloneDX 文件**。也就是说，`enrich` 的输入可以是 CycloneDX，不必非得是 raw。

**代价要说清楚**：raw 是唯一带逐文件候选位次的格式，这份 raw 没了，那个位次信息也就跟着没了。如果将来要按文件粒度复核成分从属关系，只能重新扫一份出来。

## 七、`enrich`：基于 PURL 的再装饰

### 7.1 它是什么

`enrich` 读一份**已有的**清单或 SBOM，**按 PURL** 通过 SCANOSS API 查每个成分，把文件重新写出来，附带最新的数据。

```bash
# Refresh vulns/licenses/crypto on a raw inventory (raw in, raw out)
scanoss-cli enrich inv.json --include vulns,licenses,crypto --api-key "$SCANOSS_API_KEY" > enriched.json

# Enrich an SPDX document (spdx in, spdx out)
scanoss-cli enrich sbom.spdx.json --include licenses --api-key "$SCANOSS_API_KEY" > enriched.spdx.json

# Enrich a CycloneDX document and convert to SPDX in one pass
scanoss-cli enrich sbom.cdx.json --include licenses --format spdx --api-key "$SCANOSS_API_KEY" > enriched.spdx.json
```

输入格式同样从内容判断，输出**默认保持输入格式**：raw 进 raw 出，CycloneDX 进 CycloneDX 出，SPDX 进 SPDX 出。`-f, --format` 可以在同一次里换格式。

可选的层是 `vulns`、`licenses`、`crypto`、`geo` 四个。

### 7.2 和「重新扫描」的根本区别

这是 `enrich` 最该被记住的一句：

> **它不需要源码树，也不做任何指纹和重新扫描。因为它只靠 PURL 工作，你可以对同一个文件反复跑它——比如每周一次——来刷新这些层。**

把它和重新扫描摆在一起，差别很清楚：

| | 重新扫描 | `enrich` |
|---|---|---|
| 需要源码树吗 | 需要 | **不需要** |
| 能不能在没有源码的机器上跑 | 不能 | **能**——这是关键差别 |
| 要重新算指纹吗 | 要 | **不要** |
| 要重新匹配成分吗 | 要 | **不要**——成分和证据原样不动 |
| 查什么 | 指纹 → 知识库 → 成分 | **PURL → API → 层的最新数据** |
| 要联系 API 吗 | 要 | 要，但只按 PURL 查层 |
| 适合什么时候 | 想知道「代码里有什么」 | 想知道「我这份清单现在还准不准」 |

**所以发布之后要保持 SBOM 新鲜，用的是 `enrich`，不是重新扫描。** 重新扫描会把发布版和当前工作区的差异混进来，而 `enrich` 只换数据、不换结论。

### 7.3 事先跳过装不下的层

`enrich` 的层跳过规则和 `scan` 完全一致，但**发生的时机不同**：

- `scan`：选了装不下的层，**提前打印消息，根本不去采集**；
- `enrich`：目标格式装不下某层，**事先跳过该层并打印提示**。

具体地：`spdx` 跳过 `vulns`、`crypto`、`geo`；`cyclonedx` 跳过 `crypto`、`geo`。

**「事先」这两个字是设计上的重点。** 跳过发生在查询之前，所以不是「查完了发现用不上扔掉」——**不会有浪费的 API 调用，也不会有「说是有漏洞其实没查」的糊涂账**。

### 7.4 部分失败：仍然出结果

`enrich` 对失败的容忍度值得单独说：

> **某个服务失败不会中断 enrich。** 它记录失败、跳过那个服务、**仍然写出部分结果**。

刷新配方把这条讲得更具体：某个查询失败时，`enrich` **仍然写文件并以 `0` 退出**，但在 stderr 上打印警告：

- `Enrichment incomplete` —— 整层失败；
- `layer returned no data for some components` —— 一层里部分成分失败。

**这意味着 `enrich` 的退出码不能当作「数据完整」的信号。** 官方刷新脚本因此专门去 grep 这两条文本，命中就把这次刷新当成失败、删掉输出文件、不拿部分数据去和上次比。

**这是输出侧最容易踩的坑**：一条绿色的流水线，产出的是一份**缺了整层漏洞数据**的清单。

### 7.5 `deps` 层补不回来

有一条硬限制：

> **`deps` 不是 enrich 层。** 依赖分析需要清单文件或源码树，所以 `--include deps` 在这里会报错。

原因是显然的：**声明型依赖来自源码树里的清单文件**，`enrich` 没有源码树可读。

所以 `deps` 层**必须在首次扫描时就带上**。想省事的人往往会想「先扫个纯检测的，以后再补依赖」——**这个想法在这里行不通**。

### 7.6 和成分解析那篇的关系

`enrich` 这个动作，本质上就是[成分解析（decoration）](/2026/12/04/scanoss-decoration/)那件事——**按 PURL 问 SCANOSS API 要一个成分的各种属性**。区别只在于作用对象：

- 成分解析是**你给它 PURL，它给你数据**；
- `enrich` 是**它有清单，它替你按 PURL 查完了再写回去**。

所以 `enrich` 不是另一种匹配方式，而是**把成分解析批量地、针对一份现成清单地跑一遍**。

### 7.7 交付物是要持续维护的

把前面几块拼起来，会得到一个和「发布」不太一样的结论：**SBOM 不是一个一次性产物**。

发行版发出去之后代码不变了，但「这个成分有哪些已知漏洞」在变。官方给的刷新流程是：把发行时存下的清单当输入，每周跑一次 `enrich`，然后**和上一次的结果比**，只报新增的公告：

```bash
# First run: compare against the release inventory itself
ci/scanoss-refresh.sh sbom/inventory-2.4.0.json

# Later runs: compare against last week's refresh
ci/scanoss-refresh.sh sbom/inventory-2.4.0.json sbom/inventory-2.4.0.refreshed-2026-09-29.json
```

**注意比较的对象是「上次」的刷新文件，而不是发行时的清单**——这样每次只报这一周新出现的东西，不会把老公告反复念一遍。脚本按严重程度设了门槛（默认门槛是 `high`），**只有达到或超过门槛的新增公告**才让流水线失败；已经看过的老公告不会再失败一次。

**这件事把输出侧的性质变了**：SBOM 不只是「发布时附一份文档」，而是「一份持续更新的状态」。也正因如此，**发行时把 raw 清单存下来这件事才重要**——它是这条刷新链的起点。

## 八、代价与边界

| 代价 | 说明 |
|---|---|
| **格式有天花板** | SPDX 2.3 没有漏洞模型，CycloneDX 没有加密算法和地理来源。**SBOM 里没有的东西，不会因为换了格式就回来** |
| **转换是尽力而为的** | 目标格式表达不了的数据被丢弃，只打印警告。转换成功不代表数据完整 |
| **丢弃是静默的** | 缺了漏洞的 SPDX 会通过任何「文件存在且格式正确」的检查。**必须自己验**（`jq -e` 那一类） |
| **转换不能回到 `raw`** | `sbom` 的目标格式只有 `cyclonedx` 和 `spdx`，投影不能反着来。raw 丢了只能重扫 |
| **`enrich` 依赖 PURL 清单的质量** | 它只靠 PURL 工作。**PURL 缺失或写错，等于这一层查不到**；而且它不改变成分和证据，清单本身错了它也救不回来 |
| **`enrich` 会部分失败** | 失败时仍然写文件、仍然退 `0`。**退出码不是数据完整性的信号**，得看日志 |
| **`deps` 不可刷新** | 依赖来自源码树里的清单文件，`enrich` 补不了。必须在首次扫描时带上 |
| **排序是启发式** | 「主要匹配数优先」把证据强度当成了排序依据，但**顺序不是重要性**，也不是许可证风险 |
| **`match_index` 不是全都有** | `declared` 证据没有；v0.10.0 之前的文档没有；归并时只保留位置更好的那条 |

**最该被记住的一条是最后那句「SBOM 里没有的东西，不会因为换了格式就回来」。** 转换是投影，不是挖掘。**扫描阶段没采集的层（或者被目标格式丢掉的层），任何后续的转换都变不出来。** 格式选择不是发布前的最后一步，而是**采集阶段的第一个决策**。

## 小结

前面六篇讲的是「怎么找到成分」，这一篇讲「找到之后怎么交付」。输出侧的骨架其实只有三句话：

**第一，三种格式是三种消费者，不是三个档次。** raw 是给机器流水线的无损原件，SPDX 2.3 是给人审计的，CycloneDX 1.7 是给安全工具的。三者的成分顺序完全一致，因为排序规则是「证据强度」而不是「重要性」。

**第二，格式的表达能力决定你能保留多少溯源信息。** raw 里的 `match_index` 在另外两种格式里无处安放——SPDX 2.3 根本没有逐文件证据，CycloneDX 有 `evidence.occurrences` 但没有对应字段。这不是实现取舍，是模型本身的边界。

**第三，交付侧有两个动作，而且都不该被写成「无缝」。** `sbom` 做离线转换，快、不联系 API，但**尽力而为、有损、失败静默**；`enrich` 做基于 PURL 的再装饰，不需要源码树、不重新扫描、可以每周重跑，但它**依赖 PURL 清单的质量**，而且**部分失败时仍然退 `0`**。

至此，这一系列把 SCANOSS 的主链路走完了：**[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)**（指纹怎么来）、**[工具介绍](/2026/12/04/scanoss-tool-overview/)**（整体长什么样）、**[快速比对算法](/2026/12/04/scanoss-fast-matching/)**（指纹怎么变成成分）、**[存储实现](/2026/12/04/scanoss-ldb-storage/)**（成分存在哪）、**[知识库生成](/2026/12/04/scanoss-kb-generation/)**（库怎么造）、**本篇**（结果怎么交付）。

往后还有几篇把这条链路上的其他环节拆开：[成分解析](/2026/12/04/scanoss-decoration/)（`enrich` 背后那件事本身）、[目录级匹配](/2026/12/04/scanoss-hfh-matching/)、[高精度片段匹配](/2026/12/04/scanoss-hpsm/)、[加密算法检测](/2026/12/04/scanoss-crypto-finder/)、[生命周期状态](/2026/12/04/scanoss-lifecycle-status/)、[Earnie](/2026/12/04/scanoss-earnie/)。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 三种输出格式、`raw` 的五个特征、`--format` 默认值、成分身份合并规则、成分排序规则、候选列表的来源优先顺序、`match_index` 的语义与三条例外、只有 `raw` 有 `match_index`、`sbom` 命令的离线转换与输入格式识别、尽力而为的转换与警告 | [SCANOSS 文档 · Output formats](https://docs.scanoss.com/en/latest/cli/scanoss-go/output-formats) |
| 扫描标志（`-f/--format`、`--include`）、输出层的定义与「装不下就不采集」、BOM 规则在客户端的执行顺序与优先级、`identified` 标志落在证据与成分上的位置、`scanoss:identified` 属性 | [SCANOSS 文档 · Scanning your project](https://docs.scanoss.com/en/latest/cli/scanoss-go/scanning-your-project) |
| `enrich` 的行为（按 PURL 回查、不需要源码树、不重新扫描）、可用的 `--include` 层、`deps` 不是 enrich 层、目标格式装不下某层时事先跳过、部分失败仍写出结果 | [SCANOSS 文档 · Decoration and enrichment](https://docs.scanoss.com/en/latest/cli/scanoss-go/decoration-and-enrichment) |
| 一次扫描产出两种 SBOM 的做法与脚本、层能力对照表、`deps` 层成分带 `"scope": "declared"`、检测与声明同时出现的成分只出现一次、批准成分在 CycloneDX 里带 `scanoss:identified`、`jq -e` 格式校验 | [SCANOSS 文档 · Generate an SBOM for each release](https://docs.scanoss.com/en/latest/developer-tools/recipes/release-sbom) |
| `enrich` 刷新既有清单的流程、输入格式到输出格式的对应、部分失败时的告警文本与退出码、SPDX 输出跳过 `vulns` 层、`deps` 层无法补 | [SCANOSS 文档 · Keep an existing SBOM current](https://docs.scanoss.com/en/latest/developer-tools/recipes/refresh-sbom-with-enrich) |
| 指纹侧扫描的产出同样是 raw 清单、`scan wfp` 拒绝 `deps`、BOM 规则在结果回来之后于连接侧应用、扫描成功即退出码 0 | [SCANOSS 文档 · Fingerprint-only scanning](https://docs.scanoss.com/en/latest/developer-tools/recipes/fingerprint-only-scanning) |
| CLI 之外支持的 SBOM 格式集合（SPDX Lite、Plain JSON、CSV）与生成入口（命令行、桌面应用、CI/CD 集成） | [SCANOSS 文档 · SBOM Formats](https://docs.scanoss.com/en/latest/advanced/sbom-formats) |
| 凭据走环境变量 `SCANOSS_API_KEY`、密钥不必出现在命令行上 | [SCANOSS 文档 · Configuration](https://docs.scanoss.com/en/latest/cli/scanoss-go/configuration) |
| 本系列前六篇与后续几篇 | [本系列文章](/2026/12/04/winnowing-algorithm/) |
