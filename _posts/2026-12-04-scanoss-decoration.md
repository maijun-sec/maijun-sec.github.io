---
layout: article
title: "SCANOSS 的成分解析：从 MD5 到 PURL，再到许可证、漏洞和加密算法"
date: 2026-12-04 21:05:00 +0800
tags: [成分解析, PURL, 许可证]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前面六篇讲的都是「怎么认出这个文件来自哪个开源项目」——[Winnowing 算法](/2026/12/04/winnowing-algorithm/)、[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)、[快速比对](/2026/12/04/scanoss-fast-matching/)、[LDB 存储](/2026/12/04/scanoss-ldb-storage/)、[知识库生成](/2026/12/04/scanoss-kb-generation/)。但匹配跑完，手里只有两个哈希和几个行区间，**离「一份能提交给法务的归属报告」还差得远**。
>
> 这一篇讲中间这段：**一个 MD5 怎么变成一个成分**，以及拿到成分身份之后还能往上挂什么。SCANOSS 把后半段叫 **decoration**（装饰）——它不是重新判断，而是**按一个稳定的身份标识去查表**。理解这一点，就能解释这套 API 为什么几乎所有端点都以 PURL 为主键，以及为什么批量查询会把「单项失败」编码在结果项里而不是让整个请求失败。
>
> 文末会讲三件容易被忽略的事：**版本回退策略是策略不是技术**、**enrich 和重新扫描的区别**、以及**装饰的精度上限其实由知识库决定**。

<!--more-->

## 一、匹配跑完之后，手里到底有什么

先把输入输出摆清楚。

匹配阶段的产物长这样：

```json
{
  "test.c": [
    {
      "id": "snippet",
      "status": "pending",
      "lines": "1-192",
      "oss_lines": "3-194",
      "matched": "99%",
      "purl": ["pkg:github/scanoss/webhook@1.0"],
      "vendor": "scanoss",
      "component": "webhook",
      "version": "1.0",
      "latest": "1.0",
      "url": "https://github.com/scanoss/webhook@1.0",
      "release_date": "20200320",
      "file": "webhook-1.0/scanoss/github.py",
      "url_hash": "611e5c3a58a3c2b78385556368c5230e",
      "file_hash": "8c2fa3f24a09137b9bb3860fa21c677e",
      "licenses": [ ... ],
      "server": { "version": "4.2.4", "elapsed": "0.067090s" }
    }
  ]
}
```

注意两个哈希的分工：

| 字段 | 是什么 | 在知识库里对应 |
|---|---|---|
| `file_hash` | **被扫描文件**的 MD5 | `file` 表 / `pivot` 表的键 |
| `url_hash` | **命中文件所属那个发行归档**的 MD5 | `url` 表的键 |

`url_hash` 不是「某个文件的哈希」，而是「**当初被下载进知识库的那份发行包**的哈希」。这两个哈希指向的是完全不同粒度的东西，混淆它们是读这类结果时最常见的错误。

而合规系统真正需要的东西，比这两个哈希多得多：

- 这个成分**叫什么**、**哪个供应商**、**什么版本**、**什么时候发布的**；
- 它是什么**许可证**（而且是 SPDX 标识，不是自由文本）；
- 它有没有**已知漏洞**；
- 它用了什么**加密算法**；
- 贡献者**来自哪些国家**。

**从哈希到这堆元数据之间的这一段，就是本文要讲的成分解析。**

## 二、知识库这一侧：四张表怎么把哈希接到成分上

[知识库生成篇](/2026/12/04/scanoss-kb-generation/) 已经拆过 `mined/` 目录，这里只回顾跟本文直接相关的连接关系。

### 2.1 归档 MD5 是那个「中间物」

`mined/url.csv` 是成分登记表，一行八字段：

```
611e5c3a58a3c2b78385556368c5230e,scanoss,webhook,1.0,20200320,BSD-3-Clause,pkg:github/scanoss/webhook,https://github.com/scanoss/webhook/archive/1.0.tar.gz
```

**第一个字段是归档本身的 MD5**——这就是结果里的 `url_hash`。往后依次是 vendor、component、version、release date、license、purl、url。

`mined/file/xx.csv` 是文件清单，三字段：

```
6c067f97266c817b339f0e989499c8e4,00ac96f26eed6fab33d7451e8f697939,bison-3.5/lib/stat-w32.c
```

**组件归档 MD5 → 文件 MD5 → 文件名**。

而 `mined/pivot.csv` 是这张关系表的反向：

```
00fc6e8b3ae062fbcfbe8d2e40d36e68,6c067f97266c817b339f0e989499c8e4
```

**文件 MD5 → 归档 MD5**。

### 2.2 两条查询路径，一个终点

把这两张表拼起来看，就能看出[知识库生成篇](/2026/12/04/scanoss-kb-generation/)里那句「同一份数据，两条完全不同的查询路径」在成分解析这一侧意味着什么：

```mermaid
graph LR;
    A["你的文件"] --> B["file_hash<br/>MD5"]
    B --> C["file / pivot 表<br/>文件 MD5 → 归档 MD5"]
    C --> D["url_hash<br/>归档 MD5"]
    D --> E["url 表<br/>归档 MD5 → vendor / version / license / purl"]
    E --> F["成分身份<br/>PURL"]
    F --> G["装饰<br/>许可证 / 漏洞 / 加密算法 / 地理来源"]
```

**文件级匹配**（`id: "file"`）走的就是上面这条：拿 MD5 查文件表，拿到归档 MD5，再查 URL 表。**片段级匹配**（`id: "snippet"`）多绕一段——指纹先落到文件 MD5，再经 pivot 反查归档，最后同样落到 URL 表。

**两条路径的终点是同一个表。** 这就是为什么无论你走哪条路，最后拿到的成分身份都是同一种东西。

### 2.3 归档 MD5 是个「一次性的」身份

这里有个容易忽略的语义差别，值得单独点出来：

- **归档 MD5 指向「某次下载到的那个包」**。同一个项目发 1.0 和 1.1，两个包的 MD5 不同；同一个项目被 fork 之后重新打包，MD5 也不同。
- **PURL 指向「生态里的那个项目的某个版本」**。

所以 `url_hash` 是**归档级凭据**，`purl` 是**生态级身份**。前者用来定位「这份代码具体来自哪一次下载」，后者用来跨归档地聚合信息。

**而所有装饰接口只认 PURL。** 这个设计选择是理解整套 API 的钥匙。

## 三、成分的身份是 PURL

### 3.1 PURL 是什么

SCANOSS 用 **Package URL（PURL）** 作为成分的标准标识，格式是：

```
pkg:<type>/<namespace>/<name>@<version>
```

几个真实例子：

- `pkg:github/scanoss/engine@5.0.0`
- `pkg:npm/express@4.18.2`
- `pkg:maven/org.springframework/spring-core@5.3.23`
- `pkg:pypi/django@4.2.0`

PURL 规范本身是公开的（[package-url/purl-spec](https://github.com/package-url/purl-spec)）。

### 3.2 为什么不是继续用 MD5

一个很自然的疑问：既然 `url_hash` 已经唯一指向一个成分了，为什么不直接用它？

三个理由：

**第一，MD5 回答不了「这是哪个生态里的哪个项目」。** `url_hash` 只知道「这份归档是这个哈希」，不知道它属于 npm 还是 maven、不知道它对应哪个上游仓库。归因报告需要的是「这段代码来自 `pkg:npm/lodash`」，而不是「这段代码来自哈希 `a1b2c3...`」。

**第二，装饰数据是按 PURL 组织的。** 许可证、漏洞、CPE、加密算法、地理来源——这些全都以「成分 + 版本」为键。第三方漏洞库（NVD、CVE）记的是 CPE，SCANOSS 的知识库把 CPE 和 PURL 对齐；许可证证据挂在具体版本上；加密算法按版本区间覆盖。**如果身份是 MD5，这些表就全都得按 MD5 建一遍**，而且永远对不上外部生态。

**第三，MD5 不跨库。** 你扫自己的项目得到的是归档 MD5；别人的 SBOM 里写的是 PURL。要把两边的结果对齐，只能靠 PURL。

### 3.3 版本是第二个维度

PURL 里可以带版本，也可以不带。而 API 里另有一个可选参数 `requirement`，接受 **semver 约束**：

- `>=5.0.0` —— 大于等于
- `~1.30.0` —— 只允许补丁级变化（大致等价于 `1.30.x`）
- `^2.0.0` —— 允许次版本和补丁级变化（兼容 `2.x.x`）
- `1.0.0` —— 精确匹配

约束语法见 [semver 规范](https://semver.org)。

**「PURL + requirement」才是完整的查询键。** 只给 PURL 是问「这个项目有哪些版本」，给了 requirement 才是问「这个版本怎么了」。

## 四、装饰：拿到身份之后往上挂什么

SCANOSS v3 API 把能力划成若干个**域**，都挂在 `/v3/` 前缀下。官方 OpenAPI 描述里列出来的域是：

| 域 | 内容 |
|---|---|
| `licenses` | 归属文件 + 逐文件的许可证证据 |
| `copyright` | 版权证据 + 权利人（**目前是 stub**） |
| `components` | 自由搜索、版本、生命周期状态 |
| `crypto` | 按 PURL 的算法、提示、版本区间，以及规则集打包下载 |
| `crypto reachability` | 拼接后的密码学发现、调用链、入口点 |
| `dependencies` | 已声明依赖（含复合许可证解析）与有界的传递遍历 |
| `geo` | 贡献者声明/整理的位置，以及基于时区的来源分布 |
| `vulnerabilities` | 合并本地 NVD 知识库与 osv.dev，用 EPSS 富化 |
| `scan` | 直接的引擎扫描（WFP 上传、MD5 / urlhash / 片段查询） |
| `contents` | mz store 里的原始 notice / 源码 |

v2 那一套也还在，按功能域分成 cryptography、vulnerabilities、components、licenses、geoprovenance、dependencies、scanning、semgrep 八个区域，各自有 `Base URL`。

### 4.1 CLI 怎么组织这些装饰命令

`scanoss-cli` 把「按 PURL 查询」这件事做成了六个父命令，每个下面挂若干子命令：

| 命令 | 子命令 |
|---|---|
| `vulnerabilities` | `components`（默认）、`cpes` |
| `cryptography` | `algorithms`（默认）、`algorithms-range`、`versions-range`、`hints`、`hints-range` |
| `licenses` | `declared`（默认）、`attribution`、`evidence` |
| `geoprovenance` | `origin`（默认）、`countries` |
| `copyright` | `evidence`（默认）、`holders` |
| `components` | `search`（默认）、`versions`、`releases`、`status` |

**不带子命令时用默认操作**。典型长这样：

```bash
scanoss-cli vulnerabilities --purl 'pkg:github/scanoss/engine' --api-key "$SCANOSS_API_KEY"
scanoss-cli cryptography algorithms-range --purl 'pkg:github/scanoss/engine' --requirement '>5.0.0' --api-key "$SCANOSS_API_KEY"
scanoss-cli licenses attribution --purl 'pkg:github/scanoss/engine' --api-key "$SCANOSS_API_KEY"
scanoss-cli geoprovenance countries --purl 'pkg:github/scanoss/engine' --api-key "$SCANOSS_API_KEY"
scanoss-cli copyright holders --purl 'pkg:github/scanoss/engine' --api-key "$SCANOSS_API_KEY"
```

所有装饰命令共享这组参数：

| 参数 | 说明 |
|---|---|
| `--purl` | PURL，**可重复** |
| `--requirement` | 版本或版本范围 |
| `--input` | PURL 文件：可以是每行 `purl[,requirement]` 的文本，也可以是 `{"components":[...]}` 的 JSON |
| `--chunk-size` | 分批大小，默认 10 |
| `-t, --workers` | 并发数，默认 5 |

**「CLI 把 PURL 列表切成块并发查询」这件事本身就说明了设计意图**：装饰是**廉价的表查询**，不是重量级计算，所以可以随便并发。

### 4.2 搜索类端点用的是另一组参数

`components search`、`versions`、`releases` 不吃 PURL 列表，它们有自己的参数：

| 子命令 | 参数 |
|---|---|
| `components search` | `--search`、`--vendor`、`--component`（至少给一个）、`--purl-type`（默认 `github`）、`--limit`、`--offset` |
| `components versions` | `--purl`、`--limit`（`0` 表示服务端默认） |
| `components releases` | `--purl`（必填）、`--requirement`（精确版本或 semver 区间）、`--limit`、`--offset`。不给 `--requirement` 就列出全部发布 |
| `components status` | 用共享的装饰参数（PURL 列表） |

搜索有三种模式：**自由文本搜索**（`search` 参数）、**定向搜索**（`vendor` + `component`）、**按生态过滤**（`package`）。比如：

```bash
curl -X GET 'https://api.scanoss.com/v2/components/search?search=scanoss&limit=10' \
  -H "X-Api-Key: $SC_API_KEY" | jq
```

### 4.3 一个正在被淘汰的字段

搜索响应里有 `component` 字段，官方标注了 **deprecated**，将来会移除，请改用 `name`——两者提供同样的信息。

这种「留一个坑、给替代品、标清楚迁移路径」的做法在整套 API 里是常态，值得留意：**你今天写的解析代码可能明天就收到弃用通知**。

## 五、批量语义：为什么「整体 200」不等于「每项都成功」

这是整套装饰 API 里最值得学的一个设计。

### 5.1 两层状态

批量接口返回的整体状态 `status.status` 只有三种取值：

- `SUCCESS`
- `PARTIAL_SUCCESS`
- `ERROR`

而**每一项**还有自己的 `info_code`，取值是：

`REQUIREMENT_NOT_MET` / `INVALID_PURL` / `COMPONENT_NOT_FOUND` / `VERSION_NOT_FOUND` / `RESOLVE_FAILED` / `RELEASE_NOTES_UNAVAILABLE` / `WARNING`

官方对 `REQUIREMENT_NOT_MET` 的说明是：**它是信息性的**——意味着「你没要的那个版本没有数据，我换了个最接近的给你」。其余的才是失败。

这个设计的价值在于：**一项失败不会让另外九十九项失败。** 一个批里有 100 个 PURL，其中 3 个查不到，返回依然是 HTTP 200，只是整体状态是 `PARTIAL_SUCCESS`，那 3 项各自带着自己的 `info_code` 和 `info_message`。

对比一下另一种做法：任何一项失败就整个请求 500，那调用方就得重试全部——**把一个局部问题放大成了全局问题**。

### 5.2 批量请求长什么样

```json
{
  "components": [
    { "purl": "pkg:github/scanoss/engine", "requirement": "v5.4.5" },
    { "purl": "pkg:npm/lodash" }
  ]
}
```

`components` 数组最少一个元素。请求体里还能带一个可选的 `search` 配置块，对批里**每个**成分统一生效：

| 字段 | 默认 | 含义 |
|---|---|---|
| `max_results_per_purl` | `0` | 每个 PURL 的结果数组上限，0 表示不限 |
| `show_related_results` | `false` | 打开「源 PURL 回退查找」 |
| `show_url` | `false` | 结果里带上 `url`（占位符，数据来源待定） |
| `on_version_not_found` | `strict` | 版本回退策略，见下节 |
| `encoded` | `none` | 内容字符串的输出编码，可选 `url_encoded` / `base64_encoded` |

**默认值是「关掉所有回退」**——严格版本匹配，不给相关结果。这是刻意的保守选择，下一节会讲为什么它该由你来改。

### 5.3 错误码分两层

请求级别的错误用标准 HTTP 状态码：`400`（请求格式或参数不对）、`401`（缺密钥或密钥无效）、`403`（认证通过但没权限）、`404`、`429`（限流）、`500`、`503`（临时不可用）。

v3 的错误体有固定形状，`error.code` 是稳定的机器可读标识，取值包括：

`INVALID_BODY`、`INVALID_QUERY`、`INVALID_FILE_HASH`、`INVALID_RANGE`、`EMPTY_BATCH`、`INVALID_PURL`、`COMPONENT_NOT_FOUND`、`VERSION_NOT_FOUND`、`NOTICE_NOT_FOUND`、`FILE_NOT_FOUND`、`MZ_READ_FAILED`、`TIMEOUT`、`INTERNAL_ERROR`

**「稳定的机器可读标识」这个措辞值得强调**：它意味着调用方可以写 `if (code === 'COMPONENT_NOT_FOUND') { ... }` 这种分支，而不用去匹配错误消息的文本。错误消息会变，标识不会。

## 六、版本回退是一个策略问题

`on_version_not_found` 有五种取值：

| 取值 | 行为 |
|---|---|
| `strict` | 不回退（默认） |
| `show_latest` | 给最新版 |
| `show_closest_lt` | 给最接近的、更低的版本 |
| `show_closest_gt` | 给最接近的、更高的版本 |
| `show_any` | 随便给一个可用的 |

官方注明：**这个策略不作用于区间端点**。

### 6.1 为什么这个参数值得单独一节

「你要的 1.2.3 库里没有，该怎么办」——这**不是一个技术问题，是一个策略问题**。

不同的下游要不同的答案：

- **合规扫描**要 `strict`：你说用 1.2.3，库里没有，那就是没有。回退给你一个 1.2.4 的许可证结论，等于替你做了个你没要求的假设。
- **漏洞巡检**要 `show_closest_gt`：你要的版本已经过期了，但库里最新版本的漏洞数据可能更全。
- **资产盘点**要 `show_any`：我只想知道这项目在不在库里。

**把选择权交给调用方，而不是写死在服务端**，是这套 API 的基本立场。默认值取最保守的那个，也符合这个立场。

### 6.2 相关结果回退是另一回事

`show_related_results` 打开的是「源 PURL 回退查找」——按 source-purl 再找一遍。这解决的是**同一个组件在知识库里被登记过多次**的情况。

**这两个开关经常被搞混**：一个是「版本找不到时怎么办」，一个是「成分本身找不到时要不要扩大范围」。前者改版本，后者改成分。

## 七、enrich：不用重扫就能刷新

### 7.1 它是什么

`enrich` 给已有的清单或 SBOM **补层**，通过 SCANOSS API 完成。

它的关键性质是：**不需要源码树，不做指纹，也不重新扫描**。它只靠 PURL 工作。

```bash
# 给一份原始清单补层（原始进，原始出）
scanoss-cli enrich inv.json --include vulns,licenses,crypto --api-key "$SCANOSS_API_KEY" > enriched.json

# 给一份 SPDX 文档补许可证（SPDX 进，SPDX 出）
scanoss-cli enrich sbom.spdx.json --include licenses --api-key "$SCANOSS_API_KEY" > enriched.spdx.json

# 给一份 CycloneDX 文档补许可证，并在同一次里转成 SPDX
scanoss-cli enrich sbom.cdx.json --include licenses --format spdx --api-key "$SCANOSS_API_KEY" > enriched.spdx.json
```

### 7.2 它和「重新扫描」的根本区别

这是全文最容易被跳过、但工程上最要紧的一点：

**重新扫描会重新计算成分身份；enrich 不会。**

- 重新扫描：从源码出发，指纹、匹配、**重新判定成分是谁**。结果可能和上次不一样（知识库更新了、匹配算法改了、SBOM 上下文变了）。
- enrich：从你已有的 PURL 清单出发，**只往上挂数据**。成分身份是你给的，它照单全收。

所以 enrich 的适用场景非常明确：**成分身份没变，但周边信息过期了**。比如：

- 你的 SBOM 上个月生成的，这个月漏洞库更新了 → enrich 刷新漏洞层；
- 你换了输出格式想保留已有的匹配结果 → enrich 在同一次里转换；
- 你每周跑一次合规巡检 → 因为只依赖 PURL，**同一份文件可以反复 enrich 来刷新层**，不需要重新拿到源码。

### 7.3 哪些层能补，哪些不能

`--include` 可选 `vulns`、`licenses`、`crypto`、`geo`。

**`deps` 不是 enrich 层。** 依赖分析需要清单文件或者源码树——它要读的是「你声明了什么依赖」，不是「PURL 对应什么依赖」。传 `--include deps` 会直接报错。

### 7.4 格式与容错

**默认输出保持输入格式**：原始进原始出，CycloneDX 进 CycloneDX 出，SPDX 进 SPDX 出。传 `-f, --format` 可以在同一次里转换。

**目标格式表达不了的层，会在开始前就跳过并打印提示**——规则和 `scan` 一致：`spdx` 跳过 `vulns`、`crypto`、`geo`；`cyclonedx` 跳过 `crypto`、`geo`。

**某个服务失败不会中断 enrich**：它记录失败、跳过那个服务、**仍然写出部分结果**。

最后这条是整套设计的一贯风格：**尽可能多交付一点，而不是因为一个域挂了就什么都不给**。

## 八、代价与边界

| 代价 | 说明 |
|---|---|
| **装饰是查表，不是判断** | 许可证证据、加密算法覆盖范围，精度完全取决于知识库里有什么、粒度有多细。查不到就是查不到，不会因为你装饰得仔细就多出来 |
| **PURL 是硬前提** | 装饰接口只认 PURL。归档 MD5 只能走扫描/查询端点；跨库对齐必须先转成 PURL |
| **`enrich` 信任你的清单** | 它不校验 PURL 对不对。清单错了，装饰得再准也没用——**这是 enrich 最省事也最危险的地方** |
| **部分域还是桩** | `copyright` 域在官方 OpenAPI 里明确标着「stubbed pending KB data」。查得到结构，查不到数据 |
| **v2 与 v3 并存** | 旧的功能域在 `/v2/` 下（`X-Api-Key` 头），新的在 `/v3/` 下（`x-api-key` 头）。两套都有，迁移期要留意 |
| **批量接口整体成功 ≠ 逐项成功** | `SUCCESS` 只说明「这一批处理完了」，不说明「每一项都查到了」。逐项状态在 `info_code` 里 |
| **回退策略默认最保守** | `strict` 是默认值。不显式改，遇到「版本查不到」就是查不到，不会给你一个替代答案 |
| **`show_url` 还是占位符** | OpenAPI 里对这个参数的描述是「placeholder — data source TBD」。别指望它现在有值 |
| **CLI 的废弃字段** | 搜索响应里的 `component` 已标记弃用，将来会移除，改用 `name` |

## 小结

匹配跑完，手里只有 `file_hash`、`url_hash` 和几个行区间。要变成一份能用的归属报告，中间这一段的骨架是：

**两个哈希分两种粒度。** `file_hash` 是你手上文件的身份，`url_hash` 是「当初被下载进知识库的那份发行包」的身份。文件级和片段级走的是两条不同的表路径，但终点相同——都落到 URL 表。

**成分的身份是 PURL，不是哈希。** 因为只有 PURL 能跨归档地聚合信息，也只有 PURL 能跟外部生态（漏洞库、许可证库、加密算法库）对上。所有装饰接口以 PURL 为主键，是这个选择的必然结果。

**装饰是查表，不是判断。** 拿到 PURL 之后能挂上去的东西很多——许可证、漏洞、加密算法、地理来源、版权——但每一项的精度上限都由知识库决定。

**批量接口把失败编码在项里。** 整体 `status` 告诉你这批处理得怎么样，每项 `info_code` 告诉你这一项到底怎么了。`REQUIREMENT_NOT_MET` 是信息性的，其余是失败。这种「局部失败不放大成全局失败」的取舍，值得单独学。

**`enrich` 和重新扫描的区别是「信不信你的清单」。** enrich 不重算身份，只往上挂层，所以可以脱离源码反复刷新；而它也意味着**你对 PURL 的判断会被原样放大**。

系列里还没写的两篇：一篇讲[目录级匹配](/2026/12/04/scanoss-hfh-matching/)怎么靠文件夹指纹认出整个项目，一篇讲[输出侧](/2026/12/04/scanoss-sbom-output/)怎么把结果变成一份能用的 SBOM。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 匹配结果里 `file_hash` / `url_hash` 两个字段的分工、片段匹配结果的 JSON 形状 | [SCANOSS 文档 · Scanning a file or directory](https://docs.scanoss.com/en/latest/core/engine/scanning-file-or-directory) 与本系列[快速比对篇](/2026/12/04/scanoss-fast-matching/) |
| `url.csv` 的八字段布局、`file/xx.csv` 的三字段布局、`pivot.csv` 的「文件 MD5 → 归档 MD5」关系、导入后 LDB 的 `file` / `wfp` / `url` / `purl` 四张表 | 本系列[知识库生成篇](/2026/12/04/scanoss-kb-generation/) 与 [scanoss/minr README](https://github.com/scanoss/minr) |
| v3 API 的域划分（licenses / copyright / components / crypto / crypto reachability / dependencies / geo / vulnerabilities / scan / contents）、错误码清单、批量 `info_code` 取值、`on_version_not_found` 五种回退策略、`show_related_results` / `max_results_per_purl` / `encoded` 参数语义 | [SCANOSS 文档 · API Reference v3 · Resolve lifecycle status for a single purl](https://docs.scanoss.com/en/latest/developer-tools/api-reference/v3/components/resolve-lifecycle-status-for-a-single-purl) 与 [many purls in one call](https://docs.scanoss.com/en/latest/developer-tools/api-reference/v3/components/resolve-lifecycle-status-for-many-purls-in-one-call) |
| v2 API 的八个功能域与端点、认证头 `X-Api-Key`、PURL 格式与 semver `requirement` 写法、请求级错误状态码 | [SCANOSS 文档 · API Overview](https://docs.scanoss.com/en/latest/apis/api-overview) |
| 装饰命令的六个父命令与子命令表、共享参数 `--purl` / `--requirement` / `--input` / `--chunk-size` / `--workers`、`components search|versions|releases|status` 各自的参数、`component` 字段已弃用、`enrich` 的 `--include` 层集合与 `deps` 不是 enrich 层、格式保持与跳层规则、服务失败仍写部分结果 | [SCANOSS 文档 · Decoration and enrichment](https://docs.scanoss.com/en/latest/cli/scanoss-go/decoration-and-enrichment) |
| 组件搜索的三种模式与响应结构、`component` 字段的弃用说明 | [SCANOSS 文档 · Component Search API](https://docs.scanoss.com/en/latest/apis/component-search-api) |
