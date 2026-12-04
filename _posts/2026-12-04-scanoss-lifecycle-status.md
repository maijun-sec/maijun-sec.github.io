---
layout: article
title: "SCANOSS 的成分生命周期状态：「还在维护」不是一个布尔问题"
date: 2026-12-04 21:55:00 +0800
tags: [生命周期状态, 成分解析, 供应链治理]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：合规巡检里最常被问的一句话是「这个依赖还在维护吗」。这句话听起来是个是非题，但只要看一眼 SCANOSS 的生命周期接口就会发现：**它不是布尔，它至少是两层状态加一组时间戳。**
>
> 本文讲 v3 API 的 `/v3/components/status` 这一个端点：成分级状态（`component_status`）和版本级状态（`version_status`）分别回答什么问题、规范值和上游原始值为什么都要保留、六个时间戳各自记的是什么、以及**最危险的一种误用——把「查不到」当成「已经 EOL」**。
>
> 也会讲两个工程上很实用的细节：`REQUIREMENT_NOT_MET` 为什么是「信息性」而不是失败（以及它怎么变成一个合规陷阱），以及**生命周期状态不在 `enrich` 的可刷新层里**——它得单独查。

<!--more-->

## 一、这个问题为什么不是布尔

### 1.1 「还在维护吗」至少要拆成三问

想象一次真实的巡检。你的 SBOM 里有 `pkg:npm/lodash`，你问「它还在维护吗」。

这句话背后其实藏着三个独立的问题：

| 问题 | 答案的粒度 |
|---|---|
| **这个项目还在吗？** | 成分级 |
| **我用的这个版本还在吗？** | 版本级 |
| **上游 registry 自己怎么说？** | 原始字符串 |

**三者不一定一致。** 一个项目可以「成分还在、但某个版本已经删了」；也可以「上游 registry 标着 active、但那个仓库一年没动过了」。

**「非布尔」不是一个设计缺陷，而是问题本身的要求。** 硬压成一个布尔，你必然要丢掉其中一层信息。

### 1.2 SCANOSS 的两层状态

v3 API 的 `GET /v3/components/status` 返回的每一项长这样：

```
purl
name
requirement
version_status
component_status
```

官方对这两个字段的出现条件写得很明确：

> `version_status` is present only when the requirement resolved (or near-matched) to a concrete version; `component_status` is present whenever the component itself is known.

翻译过来：

- **`version_status` —— 只有当你给的 `requirement` 解析（或近似匹配）到了某个具体版本时才有。** 你没给版本要求，它就没有。
- **`component_status` —— 只要这个成分本身是已知的，它就有。** 不管版本解析成功没有。

**这个「有没有」本身就是信息。** 拿不到 `version_status`，说明你的版本要求没落到地上；拿到 `version_status` 但没有 `component_status`……按上面的定义不会发生。

## 二、两层状态各自装了什么

### 2.1 版本级状态

```
version
status
repository_status
indexed_date
status_change_date
info_code
info_message
```

**`status` 是规范化的生命周期取值**，只有四个：

- `active`
- `removed`
- `deprecated`
- `deleted`

**`repository_status` 是注册表报上来的原始字符串。**

### 2.2 成分级状态

```
status
repository_status
first_indexed_date
last_indexed_date
status_change_date
info_code
info_message
```

成分级没有 `version`（它描述的不是某个版本），但多了 `first_indexed_date` 和 `last_indexed_date`。

### 2.3 为什么规范值和原始值都要留

这是这套接口里最值得学的设计。

**规范值**（`status`）给你一个可以直接判断的枚举——`active` 就是还能用，`deprecated` 就是该换，`removed` / `deleted` 就是上游撤了。

**但规范值会丢信息。** 上游 registry 说的可能是 "EOL"、可能是 "no longer maintained"、可能是 "deprecated, use v4"、也可能是 "archived"。**规范化成四个值之后，上游的原话就没了。**

合规场景里，「上游原话」往往正是你要写进报告里的那句。

所以两边都留：

| | 作用 |
|---|---|
| `status` | **机器判断用**。枚举有限，可以直接写 `if (status === 'active')` |
| `repository_status` | **证据用**。上游的原话，进报告时直接引 |

**这是一个「规范化便于判断、但保留原始便于举证」的典型设计。** 很多 API 只给前者，出事的时候你只能去 registry 自己查一遍。

### 2.4 四个时间戳分别记什么

| 字段 | 出现在 | 记的是什么 |
|---|---|---|
| `indexed_date` | 版本级 | 这个版本被索引进知识库的时间 |
| `first_indexed_date` | 成分级 | 这个成分**第一次**出现在知识库里的时间 |
| `last_indexed_date` | 成分级 | 这个成分**最近一次**出现在知识库里的时间 |
| `status_change_date` | 两级都有 | 状态变成现在这个值的时间 |

**`last_indexed_date` 是判断「还在不在维护」最硬的证据之一**，而且它比 `status` 字符串更硬：

> `status` 是**注册表说的**（注册表可能很久没人更新）；`last_indexed_date` 是**知识库最近一次真的还找得到它**。

一个 registry 上还标着 `active`、但 `last_indexed_date` 停在半年前的成分，**是一个值得人工看一眼的信号**。

> 诚实说明：OpenAPI 的 schema 对 `first_indexed_date` / `last_indexed_date` 只给了字段名，没给文字说明。它们的确切语义以服务实现为准，上面按字面含义理解。

## 三、查不到不等于 EOL

这是最容易出事的一处。

### 3.1 两种「没有答案」

| 情况 | 含义 |
|---|---|
| `COMPONENT_NOT_FOUND` | **这个成分在知识库里不存在** |
| `VERSION_NOT_FOUND` | 成分在，但**你要的那个版本不在** |
| `INVALID_PURL` | 你给的 PURL 本身就不合法 |

而 `active` / `deprecated` 是**事实性的状态**。

**「查不到」和「已经废弃」是两件完全不同的事**，但它们在很多报表里都被折叠成同一个标记「有问题」。

### 3.2 为什么这个区分很重要

三种后果完全不同：

- **`deprecated`** —— 结论是「上游说该换了」，这是**一条可执行的整改项**。
- **`COMPONENT_NOT_FOUND`** —— 结论是「知识库里没有它」。这可能是**你 PURL 写错了**、可能是**它是私有包**、可能是**它确实没被收录**。整改动作是「去查清楚」，不是「去升级」。
- **`VERSION_NOT_FOUND`** —— 成分是好的，版本没有。可能是那个版本还没被抓进知识库。

**把它们混成「这个依赖有问题」，就会催生大量「升级到最新版」的错误整改**——而实际根因可能是 PURL 拼错了。

### 3.3 HTTP 层和项层是分开的

v3 的错误体有固定形状，`error.code` 是稳定的机器可读标识：

`INVALID_BODY`、`INVALID_QUERY`、`INVALID_FILE_HASH`、`INVALID_RANGE`、`EMPTY_BATCH`、`INVALID_PURL`、`COMPONENT_NOT_FOUND`、`VERSION_NOT_FOUND`、`NOTICE_NOT_FOUND`、`FILE_NOT_FOUND`、`MZ_READ_FAILED`、`TIMEOUT`、`INTERNAL_ERROR`

而**批量查询里，单项失败不体现在 HTTP 状态码上**——请求照样返回 200，失败编码在那一项的 `info_code` 里。

**所以代码里必须两处都判**：既看 HTTP 状态（请求本身坏没坏），也看每项的 `info_code`（这一项查没查到）。

## 四、`REQUIREMENT_NOT_MET`：一个看起来无害的陷阱

### 4.1 它是信息性的

`info_code` 的枚举是：

`REQUIREMENT_NOT_MET` / `INVALID_PURL` / `COMPONENT_NOT_FOUND` / `VERSION_NOT_FOUND` / `RESOLVE_FAILED` / `RELEASE_NOTES_UNAVAILABLE` / `WARNING`

官方对 `REQUIREMENT_NOT_MET` 的说明是：**它是信息性的**——「a nearest-version was substituted」，也就是**你要求的版本没有数据，系统换了个最接近的版本给你**。

注意它**不在**「这些标记失败」的列表里。

### 4.2 为什么它危险

因为它**不报错**。

一个典型的误用：

1. 你的 SBOM 里写着 `pkg:npm/lodash@4.17.15`；
2. 你调 `components status`，带了 `requirement=4.17.15`；
3. 库里没有 4.17.15，系统给了最接近的 4.17.21；
4. 返回 `version_status.status = "active"`，`info_code = "REQUIREMENT_NOT_MET"`；
5. 你的程序只看了 `status == "active"`，于是写下结论：「lodash 4.17.15 仍在维护」。

**第 5 步是错的。** 你拿到的是 **4.17.21 的状态**，不是 4.17.15 的状态。

**在合规报告里，这叫「拿错的证据做了对的结论」**——比直接报错危险得多，因为它看起来完全正常。

### 4.3 正确做法

**凡是要对某个具体版本下结论，就必须先断言 `info_code` 不是 `REQUIREMENT_NOT_MET`。**

一个可以直接抄的判定顺序：

```text
1. HTTP 状态不是 2xx            → 请求本身有问题，重试或改参数
2. 整项没有 info_code           → 查到了，正常用
3. info_code == REQUIREMENT_NOT_MET → 结论无效！版本没解析到你要的
4. 其他 info_code               → 这一项失败，按 404 语义处理，别当成 EOL
```

**第 3 步是最容易被漏掉的一步**，因为它返回的不是错误，是一个看起来很正常的成功结果。

## 五、版本回退：要不要改

`on_version_not_found` 控制「你要的版本没有数据时怎么办」：

| 取值 | 行为 |
|---|---|
| `strict` | 不回退（**默认**） |
| `show_latest` | 给最新版 |
| `show_closest_lt` | 给最接近的、更低的版本 |
| `show_closest_gt` | 给最接近的、更高的版本 |
| `show_any` | 随便给一个可用的 |

官方注明：**这个策略不作用于区间端点。**

### 5.1 生命周期查询该用哪个

**默认的 `strict` 在这里是唯一正确的选择**，理由和[成分解析篇](/2026/12/04/scanoss-decoration/)里讲的一样，但在这里更要紧：

**回退给你的是「另一个版本的状态」，而不是「你要的版本的状态」。** 生命周期判断的价值恰恰在于**精确**——「4.17.15 是不是已经 deprecated 了」和「4.17.21 是不是 active」是两个不同的问题。

如果你的流水线需要批量跑、又想避免因为一个版本缺数据就中断整批，那更稳妥的做法是：**保持 `strict`，把 `REQUIREMENT_NOT_MET` 的项单独挑出来做二次查询**，而不是让服务端替你换版本。

### 5.2 另一个开关不是同一回事

`show_related_results` 打开的是**源 PURL 回退查找**——按 source-purl 再找一遍。

**一个改版本，一个改成分。** 生命周期查询里，`show_related_results` 有实际意义：同一个项目在知识库里可能因为 namespace 写法不同被登记成多条，让它回退一次有时能救回来。但它同样会引入「你查的 PURL 和实际返回的 PURL 不是同一个」的风险，**报表里必须回显实际查到的 PURL**。

## 六、批量查询：EOL 清扫的正确姿势

### 6.1 请求

单个用 GET，多个用 POST：

```json
{
  "components": [
    { "purl": "pkg:github/scanoss/engine", "requirement": "v5.4.5" },
    { "purl": "pkg:npm/lodash" }
  ]
}
```

`components` 数组最少一个元素。

批量请求体里还能带一个可选的 `search` 块，对批里每个成分统一生效，字段和 GET 的查询参数同名（`max_results_per_purl`、`show_related_results`、`show_url`、`on_version_not_found`、`encoded`）。

> 一个容易忽略的细节：`search` 是**共享 schema** 的一部分，官方描述说它目前真正被采纳的是 `/v3/license/evidence` 这类端点。`/v3/components/status` 的 GET 形式把这些开关做成了查询参数；POST 形式能不能同样生效，文档没说清楚，**不要默认它生效**。

### 6.2 整体状态和逐项状态

整体 `status.status` 只有三种：`SUCCESS`、`PARTIAL_SUCCESS`、`ERROR`。

**一批 500 个 PURL 里混着已废弃的、查不到的、写错 PURL 的，返回的仍然是 200，整体状态是 `PARTIAL_SUCCESS`。**

这一点在 EOL 清扫里尤其重要：**你的流水线如果只看整体状态，看到 `PARTIAL_SUCCESS` 就当失败重试，那会永远重试成功**——因为查不到的那些项重试多少次都查不到。

### 6.3 一条能落地的清扫规则

```mermaid
graph TD;
    A["SBOM 里的每个 PURL"] --> B["批量 POST /v3/components/status"]
    B --> C{"整项 info_code?"}
    C -->|"REQUIREMENT_NOT_MET"| D["结论无效<br/>版本没解析到<br/>→ 二次精确查询"]
    C -->|"COMPONENT_NOT_FOUND /<br/>VERSION_NOT_FOUND"| E["查不到<br/>≠ 已 EOL<br/>→ 人工核实 PURL"]
    C -->|"其他失败码"| F["查询失败<br/>→ 重试"]
    C -->|"无 / WARNING"| G{"component_status.status"}
    G -->|"active"| H["仍在维护<br/>→ 记录 last_indexed_date"]
    G -->|"deprecated"| I["已废弃<br/>→ 整改项"]
    G -->|"removed / deleted"| J["上游已撤<br/>→ 评估影响"]
    H --> K["附上 repository_status<br/>和 status_change_date"]
    I --> K
    J --> K
```

**注意最后那一步**：判定完之后，**把 `repository_status` 和 `status_change_date` 一起存进结论里**。前者是上游的原话，后者告诉你「这个结论是什么时候变成这样的」。前者是可以直接引用的证据，后者防止半年后没人说得清这条记录是什么时候产生的。

## 七、工具链上怎么用

### 7.1 CLI

```bash
# 查一个 PURL 的生命周期状态
scanoss-cli components status --purl 'pkg:github/scanoss/engine' --requirement '1.2.3' --api-key "$SCANOSS_API_KEY"

# 列出全部发布
scanoss-cli components releases --purl 'pkg:github/scanoss/engine' --api-key "$SCANOSS_API_KEY"

# 按版本区间看发布记录
scanoss-cli components releases --purl 'pkg:github/scanoss/engine' --requirement '>=1.0.0, <=2.0.0' --api-key "$SCANOSS_API_KEY"
```

`components status` 用的是装饰命令共享的那组参数（PURL 列表、`--requirement`、`--input`、`--chunk-size`、`--workers`），所以可以直接喂一整个 SBOM 的 PURL 列表进去。

`components releases` 有个值得注意的行为：**成分存在但那个版本没有发布说明时，它会在 stderr 打一句「no release notes available」的提示，仍然输出 JSON，退出码是 `0`。**

**又是同一个模式：提示归提示，数据归数据，流程不中断。**

### 7.2 v2 还在

v2 那边也有对应端点：

| 端点 | 作用 |
|---|---|
| `GET /v2/components/status/component` | 单个成分的生命周期状态 |
| `POST /v2/components/status/components` | 多个成分的生命周期状态 |

base URL 是 `https://api.scanoss.com/v2/components/`。

**v2 和 v3 的认证头不一样**：v2 用 `X-Api-Key`，v3 用 `x-api-key`。

### 7.3 一个必须知道的边界：生命周期**不在** enrich 的层里

[成分解析篇](/2026/12/04/scanoss-decoration/)里讲过 `enrich` 可以给已有清单补层，`--include` 可选 `vulns`、`licenses`、`crypto`、`geo`。

**`lifecycle` 不在这四个里面。** 而且 `deps` 也不是 enrich 层。

所以：**想刷新 SBOM 里的生命周期状态，不能靠 `enrich`，得单独调 `components status` 再把结果合回去。**

这个限制很容易踩——你可能会理所当然地以为「既然漏洞能刷新，生命周期也能刷新」。

## 八、代价与边界

| 代价 | 说明 |
|---|---|
| **状态是注册表给的，不是仓库给的** | `repository_status` 反映的是**包注册表**（npm、maven 等）报上来的状态。**上游仓库可能还在活跃开发，只是注册表里的状态没人更新** |
| **`last_indexed_date` 旧 ≠ 项目死了** | 它只说明**知识库**最近几轮没再找到它。可能是项目死了，也可能是它换了 namespace、换了发布方式、或者只是没被收录 |
| **「查不到」要单独一类** | `COMPONENT_NOT_FOUND` 不是 EOL，是「没有答案」。混淆这两者会产生大量错误整改 |
| **`REQUIREMENT_NOT_MET` 是最隐蔽的坑** | 它不报错，还给你一个正常的状态值。**不下断言就会拿错的证据做对的结论** |
| **版本级状态经常拿不到** | 你不给 `requirement`，或者给的版本解析不到，就没有 `version_status` |
| **规范化会丢原始信息** | 幸好 `repository_status` 留住了上游原话——但**别指望它有结构**，它是自由文本 |
| **批量语义容易误用** | 整体 `PARTIAL_SUCCESS` 不是「整体失败」，逐项 `info_code` 才是判据 |
| **不能靠 enrich 刷新** | 生命周期不在可刷新的层里，得单独查、自己合 |
| **v2 / v3 两套并存** | 端点路径、认证头、返回结构都不一样，迁移期容易踩 |

## 小结

「这个依赖还在维护吗」不是一个布尔问题，SCANOSS 的答案结构也诚实地承认了这一点：

**成分级和版本级是两层**，前者说项目还在不在，后者说你用的那个版本还在不在。**规范值和原始值都留着**——`status` 给你四个可判断的枚举，`repository_status` 留住上游的原话，让你的报告有证据可引。

**四个时间戳比状态字符串更硬**。`status` 是注册表说的，`last_indexed_date` 是知识库最近一次真的还找得到它。

**但最需要防的不是「状态判错」，而是「查不到被判成已废弃」**。`COMPONENT_NOT_FOUND` 是没有答案，不是 EOL；这两者混在一起会催生大量「升级到最新版」的错误整改。

**`REQUIREMENT_NOT_MET` 是最隐蔽的一个**——它不报错，还给你一个看着很正常的 `active`。**凡是要对具体版本下结论，必须先断言没踩到这个码。**

顺带记一条工程细节：**生命周期状态不在 `enrich` 的可刷新层里**，想刷新它得单独查、自己合。

系列里还没写的一篇是[输出侧](/2026/12/04/scanoss-sbom-output/)——怎么把识别结果变成一份能用的 SBOM。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| `GET /v3/components/status` 与 `POST /v3/components/status` 的路径与摘要、`version_status` / `component_status` 的出现条件、规范生命周期取值 active / removed / deprecated / deleted、`repository_status` 是注册表原始字符串、四个时间戳字段、批量请求体结构、`search` 块的字段与「当前只被 `/v3/license/evidence` 采纳」的说明、`info_code` 枚举与 `REQUIREMENT_NOT_MET` 为信息性的说明、错误码清单与错误体形状 | [SCANOSS 文档 · API Reference v3 · Resolve lifecycle status for a single purl](https://docs.scanoss.com/en/latest/developer-tools/api-reference/v3/components/resolve-lifecycle-status-for-a-single-purl) 与 [many purls in one call](https://docs.scanoss.com/en/latest/developer-tools/api-reference/v3/components/resolve-lifecycle-status-for-many-purls-in-one-call) |
| v2 的 `GET /v2/components/status/component` 与 `POST /v2/components/status/components`、v2 base URL、v2 认证头 `X-Api-Key` | [SCANOSS 文档 · API Overview](https://docs.scanoss.com/en/latest/apis/api-overview) |
| `components status` / `components releases` 的 CLI 用法与参数、`components releases` 在没有发布说明时打 stderr 提示但仍输出 JSON 且退出码为 0、装饰命令共享参数 | [SCANOSS 文档 · Decoration and enrichment](https://docs.scanoss.com/en/latest/cli/scanoss-go/decoration-and-enrichment) |
| `on_version_not_found` 五种取值与「不作用于区间端点」、`show_related_results` 的源 PURL 回退语义、`max_results_per_purl` 为 0 表示不限、`encoded` 的取值 | [SCANOSS 文档 · API Reference v3](https://docs.scanoss.com/en/latest/developer-tools/api-reference/v3/components/resolve-lifecycle-status-for-a-single-purl) |
| `enrich` 的 `--include` 可选层为 `vulns` / `licenses` / `crypto` / `geo`，`deps` 不是 enrich 层 | [SCANOSS 文档 · Decoration and enrichment](https://docs.scanoss.com/en/latest/cli/scanoss-go/decoration-and-enrichment) 与本系列[成分解析篇](/2026/12/04/scanoss-decoration/) |
