---
layout: article
title: "SCANOSS 的目录级匹配：靠文件夹指纹认出整个开源项目"
date: 2026-03-03 21:15:00 +0800
tags: [目录匹配, 项目识别, 相似度评分]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前面几篇讲 SCANOSS 怎么把**一个文件**认出来。这一篇讲另一条路——不看单个文件，而是把**一整个目录**的形状（文件名、目录结构、文件内容、文件类型分布）压成几层相似度哈希，整体去问知识库「这棵树是哪个开源项目」。官方文档里这条能力的标题是 **FolderHashScan**，它对目录结构的扫描方式是 "hierarchical proximity hashing"（层次化邻近哈希）。
>
> 本篇讲三件事：这条路由**长什么样**（一棵层次化的文件夹树 + 三路相似度哈希 + 一组可选闸门）、**怎么读它的结果**（`rank` 是知识库里成分的质量档位，`score` 是这次匹配对某个具体版本的相似度，`order` 是本次匹配内部的优先级——三者不能混为一谈），以及**它的边界**（它是启发式打分，不是等价判定；改了文件名、重排了目录、把依赖 vendor 得太深，都会让它失效）。
>
> 它在系列里的位置：**文件级 / 片段级匹配之外的第三条路**。前面几篇按「指纹怎么来 → 指纹怎么查 → 知识库怎么存 → 知识库怎么造」铺开，这篇是补在旁边的补充篇。

<!--more-->

## 一、前面几篇留下了一个缺口

先把已经讲过的两条路摆在一起。[工具介绍](/2026/01/27/scanoss-tool-overview/)那篇把 SCANOSS 的匹配路径分成 `id: file` / `id: snippet` / `id: binary` / `id: none` 四档；[摘要算法](/2026/01/13/scanoss-fingerprint-summary/)讲指纹怎么生成；[快速比对算法](/2026/01/20/scanoss-fast-matching/)讲指纹怎么在知识库里变成一个成分。

这两条路有一个共同前提：**你得先知道该看哪个文件**。工具逐个文件地问「这个文件是谁」，把答案拼起来就是一份成分清单。

但合规审计里最常见的一问并不是这么问的：

> **「这个 vendor 目录整体是从哪个项目搬来的？」**

逐文件回答不了这个问题。文件级匹配要求逐字节相同，vendor 目录里改过版本号、删过测试、加过自己的补丁的文件一个都匹配不上；片段匹配能告诉你「这个文件命中了上游的第 36 到 1082 行」，但它给的是**区间**，不是**身份**——一个 vendor 目录里有几百个文件，各自命中不同的上游，把这些碎片在脑子里拼成一个「这是某某项目的 1.2.3 版」，靠的是人，不是工具。

官方的 Scanning API 文档用一整节描述目录级扫描，这一节开头的定位句是：

> Provides high-precision scanning of folder structures to identify software components based on project hierarchy, file names, and content patterns.

这句话要连着输出形态一起读。**它的响应里没有任何「相同 / 不同」的布尔字段**，只有连续分数（`score`）、质量档位（`rank`）和优先级（`order`）。所以这里的 "high-precision" 描述的是**输入维度**的丰富（目录层级、文件名、内容都参与），而不是**判定等价**。这条能力属于**启发式打分**，和 `id: file` 那种「逐字节相同」的强结论不是一回事——这个区别是理解它全部优缺点的前提。

本文讲的就是这条补充路径。

## 二、难题：怎么把一棵目录树变成一个可比较的对象

### 2.1 目录没有指纹

winnowing 那套指纹是给**文本文件**设计的：归一化之后按 gram 取窗口、选最小值（[更早那篇](/2026/01/06/winnowing-algorithm/)讲过原理）。目录不是文本，没有行、没有 gram、没有窗口，**「目录的指纹」这件事本身不存在**。

那退一步，用「目录里所有文件的列表」去比行不行？这一步会立刻撞上三个麻烦：

- **列表要不要排序**。不排序就没有可比性；排序就等于承认了「顺序本身携带信息」——而实际上目录遍历顺序通常是文件系统决定的。
- **文件名改不改**。项目改名、文件重命名、`__init__.py` 换成别的名字，都会让列表整体错位。
- **增删一个文件怎么办**。上游多了一个 `pyproject.toml`，你这个目录没有，这份列表还比吗？

### 2.2 真正有区分度的是三类信号

抛开「完整列表」，一个目录能提供的信息其实归成三类。用哈希而不是精确列表去比，好处是**局部变化只会让相似度下降，不会让结论直接归零**——这正是哈希相比「逐条比对」的取舍：

| 信号 | 例子 | 它认得出什么 |
|---|---|---|
| **文件名** | `setup.py`、`Makefile`、`__main__.py`、`tsconfig.json` | 这个项目的「零件名」——很多项目的文件名本身带项目特有的词汇 |
| **目录结构** | 测试放 `tests/`、前端放 `web/`、示例放 `examples/` | 这个项目的「骨架」——同样的文件名装在同样的目录里，和装在另一个布局里，是两回事 |
| **文件内容** | 真正的代码 | 最终证据。内容和上游接近，这一路就不会太离谱 |

这三类合起来，才是官方描述里的 "project hierarchy, file names, and content patterns"。文档在这三路之外还给了**文件类型分布**——那是第四条弱信号，下面单独讲。

### 2.3 为什么是「层次化」而不是一张平面表

再往上一层：目录本身是嵌套的。`src/` 下面有 `src/utils/`，`src/utils/` 下面还有东西。如果只做一张平面表，你就丢掉了「谁是谁的父目录」这一层信息。

层次化结构的价值在于：**可以让每一层目录各自被提问一次**。父目录 `src` 可能整体对应上游项目的一个子包（或者就是那个项目本身），子目录 `src/utils` 可能对应另一个成分；两者的答案可以不同，而响应按 `path_id` 分组，正好把这种「不同」如实呈现出来。

官方请求体把这一点写得很直白：`root` 是根节点，`children` 是「嵌套的文件夹节点，遵循同样的结构」。

## 三、方案：层次化文件夹哈希

### 3.1 请求长什么样：一棵目录树

官方文档给出的请求格式，是一棵以 `root` 为根的树，每个节点带六个字段：

| 字段 | 官方说明 | 作用 |
|---|---|---|
| `root` | 根文件夹节点，包含要扫描的结构 | 树的入口 |
| `path_id` | 文件夹标识（**可以是混淆过的**） | 把响应里的结果对回自己的目录 |
| `sim_hash_names` | 由文件名导出的哈希 | 第一路信号：名字 |
| `sim_hash_content` | 由文件内容导出的哈希 | 第二路信号：内容 |
| `sim_hash_dir_names` | 由目录结构导出的哈希 | 第三路信号：结构 |
| `lang_extensions` | 文件类型分布（例如 `{"py": 15, "js": 8}`） | 第四路弱信号：语言构成 |
| `children` | 嵌套的文件夹节点，结构相同 | 递归下去 |

`path_id` 那一行值得多看一眼。文档明确写它「可以是混淆过的」——这和 SCANOSS 一贯的安全模型是一致的：源码不出本地，传出去的是派生值，文件名在传输前先被哈希（[平台架构](https://docs.scanoss.com/en/latest/introduction/platform-architecture-overview)那篇讲的就是这条）。目录级匹配没有绕过这个模型，它传上去的同样是「形状的哈希」，不是代码。

整体流程长这样：

```mermaid
graph TD;
    A["被扫描的目录树"] --> B["逐节点算三路相似度哈希<br/>sim_hash_names / sim_hash_content / sim_hash_dir_names"]
    B --> C["统计 lang_extensions<br/>文件类型分布"]
    B --> D["POST /v2/scanning/hfh/scan<br/>root + children"]
    C --> D
    D --> E["知识库比对<br/>生成相似度分数"]
    E --> F["results[]：按 path_id 分组"]
    F --> G["components[]：purl / name / vendor / rank / order"]
    G --> H["versions[]：version / score / licenses[]"]
```

注意 mermaid 图里第二张卡片的三行——**三路哈希是分开的**，不是先合成一个数再拿去比。文档对此没有给出更细的说明：它没写这三路哈希用什么算法算，也没写它们如何合成最终那个 `score`，更没说 `lang_extensions` 在合成里占多少权重。**这部分是文档留给实现的黑盒**，本文只按文档写到的部分陈述。

### 3.2 `lang_extensions` 为什么是「分布」而不是「列表」

字段说明写的是 "File type distribution"，示例是 `{"py": 15, "js": 8}`。也就是说，它记的是**每种扩展名各有多少个文件**，而不是「这个目录里有哪些文件」。

这个设计有三个直接的好处（下面是从这个字段的形态本身能推出来的，文档没有逐条论证）：

- **体积小**。一个几百文件的目录，扩展名种类通常只有个位数；逐个列文件名则是几百条。
- **不暴露具体文件名**。它给出的是「这个目录以 Python 为主、辅以少量 JavaScript」这样的**画像**，而不是「这里有 a.py、b.py、c.py」。和 `path_id` 可以混淆一样，它守住了「只传派生值」这条线。
- **不依赖文件名**。把 `a.py` 改名成 `b.py`，这份分布一个字都不变——它只关心「每种扩展名各有几个」，所以对第一路哈希要命的改名操作，它是无感的。

代价是它提供的信息量确实有限：两个语言构成完全一样、文件名完全一样、但实现完全不同的项目，这一路给不出区分。它的作用更像是**排除项**——用来把明显不是同一类项目的候选挡掉，而不是用来确认「就是它」。

### 3.3 五道可选闸门

请求体除了 `root` 之外，还有五个可选的过滤参数：

| 参数 | 官方说明 |
|---|---|
| `rank_threshold` | 按生态过滤（例如 github、npm、maven） |
| `category` | 按生态过滤（例如 github、npm、maven） |
| `query_limit` | 每个文件夹最多几条结果 |
| `recursive_threshold` | 递归匹配的最低分 |
| `min_accepted_score` | 最低相似度分数（0–1） |

这里有一处**官方文档自身的不一致，值得单独指出**：`rank_threshold` 和 `category` 的说明被写成**完全相同的一句**「按生态过滤（例如 github、npm、maven）」。

这显然不对——`category` 按生态过滤说得通，`rank_threshold` 按名字应该是一个 rank 阈值。而响应里的 `rank` 是一个 1 到 9 的整数（详见下一节），所以按名字猜，它大概是「rank 不得超过的上限」：示例请求里给的是 `5`，按这个读法就把 6 到 9 档挡在了外面。

但**这只是按字段名做的推断，文档本身没有说清楚**。接入这条路由时，`rank_threshold` 的确切语义需要实测确认，不要照着字段名写死逻辑。

### 3.4 客户端要准备什么，以及文档没说的部分

这条路由对客户端的要求，可以从请求结构反推出来。客户端要做的就两件事：

1. **遍历目录树，为每个文件夹节点算三个哈希、统计一份扩展名分布**；
2. **把节点按 `root` / `children` 组装成树**。

值得单独说的是第 2 步的**结构约束**：`children` 是嵌套节点，每个节点都带完整的同一组字段。也就是说，**每一层目录都要单独算一遍三路哈希**——父目录的哈希覆盖父目录，子目录的哈希覆盖子目录，不是把整棵树拍平了算一个哈希。

另一个可观察的性质是**请求体的形状**：每个节点只带三个哈希值、一份扩展名分布和一个 `path_id`，**不带文件名列表，也不带内容**。所以请求体的大小随**目录节点数**增长，而不是随**文件数**增长。一个几百个文件、十几个子目录的项目，请求体是十几个节点那么大的 JSON；同样的文件数摊在一个平目录里，请求体就是一个节点。**这是这套请求结构最实在的一个好处**——它天然契合「我要问的是这一棵子树」。

但有几件事文档**确实没有交代**，接入前要靠自己实测或者问上游：

| 没写的 | 影响 |
|---|---|
| 三路哈希用什么算法、编码多长、取值域是什么 | 客户端要自己实现或复用一套实现，算法对不对只能靠结果反推 |
| 三路哈希**如何合成**最终那个 `score` | 没法本地估算分数，只能调接口看结果 |
| `lang_extensions` 在合成里占多大权重 | 不知道它更像「过滤条件」还是「打分因子」 |
| `recursive_threshold` 里的「递归匹配」具体指什么 | 只能实测（见 4.4） |
| 目录树有多深、有多少节点会被拒 | 大目录的行为未知 |

**这些空白是这个能力当前最大的未知项**，也是下面几节反复要回到的地方。

## 四、关键设计考量

### 4.1 `rank`、`order`、`score` 是三条不同的轴

这是读这条路由的响应时最容易搞混的地方。三个字段都出现在 `components[]` 里，但它们问的是三个不同的问题：

| 字段 | 官方说明 | 它描述的是 | 谁的属性 |
|---|---|---|---|
| `rank` | Component quality rank (1–9) | **知识库里这个成分有多可信** | 成分的固定属性 |
| `order` | Match priority (1 = best match) | **这次匹配里谁排前面** | 本次请求的结果 |
| `score` | Similarity confidence per version | **这次匹配和这个具体版本有多像** | 本次 × 这个版本 |

把它们摊开：

- `rank` 是**知识库的判断**。这个成分来自官方仓库还是某个衍生 fork，知识库早就知道，跟你这次扫什么目录没关系。分档是 1–9：**1–2** 官方或高可信仓库，**3–4** 已验证的社区项目，**5–6** 一般开源项目，**7–9** 可信度较低或衍生匹配。
- `order` 是**这次请求内的排序**。同一个 `path_id` 下有多个候选时，谁是最优匹配。示例里 `scanoss-py` 是 `order: 1`，`similar-project` 是 `order: 2`。
- `score` 是**这次匹配对某个版本**的相似度，0 到 1。它挂在 `versions[]` 里面——**同一个成分的不同版本，score 可以差很多**。示例里 `scanoss-py` 的 1.30.0 是 0.95，1.29.0 是 0.87。

**混为一谈的实际后果**是：有人会把 `rank: 1` 读成「匹配度 100%」。不是的。`rank: 1` 只说明这个成分在知识库里属于最高可信档，跟「它和你这次的目录有多像」是两件不相干的事。同理，`src` 下的 `scanoss-py` 是 `rank: 1`、`score: 0.95`，而 `src/utils` 下的 `requests` 也是 `rank: 1`、`score: 0.92`——**两个 `rank: 1` 之间没有可比性，`score` 才是这次匹配里横向可比的数**。

### 4.2 `score` 的分档，以及 `min_accepted_score` 在哪

官方给的分档是四段：

| 分数区间 | 官方措辞 |
|---|---|
| 0.9 – 1.0 | Very high confidence（极高置信度） |
| 0.8 – 0.89 | High confidence（高置信度） |
| 0.7 – 0.79 | Moderate confidence（中等置信度） |
| 低于 0.7 | Low confidence（低置信度，**可以用 `min_accepted_score` 滤掉**） |

最后一行的括号直接给出了 `min_accepted_score` 的用途——**它就是这条分档表的下沿开关**。文档把 0.7 称为低置信度的界线，所以 `min_accepted_score` 设在 0.7 就等于「只要文档认为还算可信的版本」。示例请求里给的就是 `0.7`。

值得强调的是：**`score` 低不等于「没有匹配」**。0.78 和 0.2 是完全不同的两件事，但 `results` 里都会出现。前者是「这是另一个项目」，后者是「这棵树长得有点像但很可能不是」——**响应里没有给低分单独标一个状态**，所以读结果时必须自己看 `score` 的绝对值，不能只看「有没有命中」。

### 4.3 结果按 `path_id` 分组，而不是按文件分组

这一点和 v3 的指纹扫描差别很大，值得对照着看。

v3 的 `POST /v3/wfp/scan` 返回的是 `files[]`——每个被扫描文件一项，带 `path`、`match_type`（`file` / `snippet` / `none`）和 `matches[]`；每个 match 指向一个用 `url_hash` 标识的成分发行版，并带一个 `confidence` 档位（`LOW` / `MEDIUM` / `HIGH`），片段匹配还额外带 `match_percentage` 和两边的行区间；成分则按 `url_hash` 归到 `components` 里。

目录级这条路由的组织方式完全不同：

- **按 `path_id` 分组**。响应里每个元素是「一个目录 + 这个目录下命中的成分列表」，不是「一个文件 + 命中列表」。
- **粒度是目录**。它回答的是「这棵子树是谁」，不是「这个文件命中了哪几行」。
- **没有行级证据**。响应里没有 `lines` / `oss_lines` 这类字段，因为它的结论本来就不是关于「哪一段相同」的。

这个分组方式还有一个实际后果：**没有命中的目录根本不会出现在 `results` 里**。官方给的「无匹配」响应就是一个空数组：

```json
{
  "results": [],
  "status": {
    "status": "SUCCESS",
    "message": "Scan completed successfully"
  }
}
```

所以你无法只从响应里区分「这个目录扫了但没匹配上」和「这个目录压根没参与扫描」。要确认某棵子树被看过，得拿回自己发出去的 `path_id` 列表去对。

另外，这条路由的响应只有**请求级**的 `status`——官方示例里是 `status.status: "SUCCESS"` 配一句 `status.message`。**它没有 v3 那套逐项的 `info_code`**（`COMPONENT_NOT_FOUND`、`VERSION_NOT_FOUND` 之类）——v3 文档明确说批量请求有两级结果，`status.status` 管整体（`SUCCESS` / `PARTIAL_SUCCESS` / `ERROR`），`info_code` 管单个条目；而 FolderHashScan 的响应里根本不存在后一级。想知道某个候选为什么没返回，得看别的渠道。

### 4.4 三道预算闸门：怎么把召回压到可读

`query_limit`、`recursive_threshold`、`min_accepted_score` 这三个参数是一组，它们管的是同一件事的不同侧面——**别让一次扫描回给你一百个读不完的候选**。加上 `category` 这个生态过滤器，一共四个旋钮：

| 闸门 | 管住什么 |
|---|---|
| `query_limit` | 每个文件夹最多回几条结果（官方示例给 10） |
| `recursive_threshold` | 沿目录树递归匹配的最低分 |
| `min_accepted_score` | 低于这个分数的版本直接不返回（0–1） |

其中 `recursive_threshold` 的官方说明只有一句 "Minimum score for recursive matches"，**没有解释「递归匹配」具体指什么**。能从文档结构推出的只有两点：请求体是一棵带 `children` 的树，响应按 `path_id` 分组——所以「递归」最可能指的是沿目录树向下下探的那类匹配。但它究竟约束的是「父目录的结论向下传播需要多高的分」，还是「子目录被单独提问需要多高的分」，文档没有写。**这一条要靠实测确定，不能照字面写死。**

实践上推荐的顺序是：**先收生态，再收分数，最后收条数**。

1. 用 `category` 把候选池锁进你的生态（github / npm / maven）。这一步不花精度，只缩小搜索空间。
2. 用 `min_accepted_score` 把低置信度的版本砍掉。文档的分档表给了现成的界线（0.7）。
3. 用 `query_limit` 控制每个目录的回流条数。目录匹配天然容易宽——一棵树里命中好几个候选成分是常态。
4. `recursive_threshold` 留到最后，等你确认了它的实际语义再调。

### 4.5 v2 与 v3 的落差

这条路由的版本路径本身就是个值得注意的观察点。

`POST /scanning/hfh/scan` 的基址是 `https://api.scanoss.com/v2/`——它挂在 **v2** 下面。而 v3 的 API 概览开头就写着：**所有端点都在 `/v3/` 前缀下**，那份文档的端点覆盖表在扫描一栏里列出的示例端点只有 `/v3/wfp/scan` 和 `/v3/wfp/scan/{id}`。

也就是说，**在官方文档的当前形态里，文件级 / 片段级扫描已经搬到了 v3，而目录级这条路由还留在 v2**。

这带来的实际后果有三层：

- **形态不同**。v3 的指纹扫描支持两种提交方式：小输入一次同步 POST，大输入分块上传 + 用 `X-Scan-Id` 轮询结果。目录级这条路由在文档里只有**一次 POST 返回结果**这一种形态，没有会话机制。
- **请求体要整个塞进去**。一棵几百个节点的目录树，全在一份 JSON 里。这就意味着它的规模上限比 v3 指纹扫描紧得多——而 v3 那边专门为上传体积准备了分块和 `413` 的处理。
- **版本风险**。文档没有交代 v2 路由会保留多久，也没有说 v3 将来会不会有对应的目录级端点。**接这条路由要把它当成一个版本要锁死的依赖**，别默认它会一直在。

### 4.6 一个容易被忽略的事实：它是 v2 里的少数派

把 v2 的端点清单摊开看，会发现一件有意思的事：`https://api.scanoss.com/v2/` 底下挂着一大堆功能区——加密算法、漏洞、成分检索、许可证、地理溯源、依赖、Semgrep 检查，加上这个 Scanning API。**目录级扫描是这一大片功能里唯一一个「做扫描」的角色**：其余全是查成分元数据的。

而真正的主力扫描路径（`wfp`）已经搬到了 v3。

这个格局给出两条务实的读法：

- **功能是同源的**。目录级扫描查的仍然是同一个知识库——SCANOSS 的知识库只有一份，成分、版本、许可证都是同一套数据。识别出来的 `purl` 拿去查漏洞、许可证、加密算法，走的都是 v2 的那些查询端点。
- **但版本是分开的**。凡是把 v3 的扫描流程和 v2 的目录扫描混在一个客户端里的做法，都等于在同一条链路上跨了两个大版本。**这不是技术问题，是流程问题**：两边的响应形状完全不同（一个按 `files[]` 组织，一个按 `path_id` 分组），结果模型要各写一套。

## 五、一个完整的请求与响应

### 5.1 请求

官方文档给的 curl 示例，逐字如下（只去掉了标记用的 `theme={null}`）：

```bash
curl -X POST 'https://api.scanoss.com/v2/scanning/hfh/scan' \
  -H 'Content-Type: application/json' \
  -H "X-Api-Key: $SC_API_KEY" \
  -d '{
    "root": {
      "path_id": "src",
      "sim_hash_names": "abc123def456",
      "sim_hash_content": "789ghi012jkl",
      "sim_hash_dir_names": "345mno678pqr",
      "lang_extensions": {
        "py": 25,
        "md": 3
      },
      "children": [
        {
          "path_id": "src/utils",
          "sim_hash_names": "def456ghi789",
          "sim_hash_content": "012jkl345mno",
          "sim_hash_dir_names": "678pqr901stu",
          "lang_extensions": {
            "py": 8
          },
          "children": []
        }
      ]
    },
    "rank_threshold": 5,
    "category": "github",
    "query_limit": 10,
    "min_accepted_score": 0.7
  }' | jq
```

认证头是 `X-Api-Key`（v2 的 API 概览就是这么写的）。v3 的 API 概览补充了两条通用约定：HTTP 头名大小写不敏感，所以 `x-api-key` 同样有效；缺失或无效的 key 会被用 `401` 拒掉。

请求体里有几点值得注意：

- `sim_hash_*` 的值（`abc123def456` 之类）是**占位示例**，不是真实哈希——文档没有给出这些哈希的编码长度、算法或取值域。
- `path_id` 在这里就是普通的路径串。因为它「可以是混淆过的」，实际接入时完全可以换成自己的散列值，响应仍然会用同一个 `path_id` 把结果还给你。
- 这一次的请求覆盖了**两个目录**：`src` 和 `src/utils`，一次往返就问完了整棵树。

### 5.2 响应

对应的完整响应：

```json
{
  "results": [
    {
      "path_id": "src",
      "components": [
        {
          "purl": "pkg:github/scanoss/scanoss.py",
          "name": "scanoss-py",
          "vendor": "scanoss",
          "versions": [
            {
              "version": "1.30.0",
              "score": 0.95,
              "licenses": [
                {
                  "name": "MIT License",
                  "spdx_id": "MIT",
                  "is_spdx_approved": true,
                  "url": "https://spdx.org/licenses/MIT.html"
                }
              ]
            },
            {
              "version": "1.29.0",
              "score": 0.87,
              "licenses": [
                {
                  "name": "MIT License",
                  "spdx_id": "MIT",
                  "is_spdx_approved": true,
                  "url": "https://spdx.org/licenses/MIT.html"
                }
              ]
            }
          ],
          "rank": 1,
          "order": 1
        },
        {
          "purl": "pkg:github/example/similar-project",
          "name": "similar-project",
          "vendor": "example",
          "versions": [
            {
              "version": "2.1.0",
              "score": 0.78,
              "licenses": [
                {
                  "name": "Apache License 2.0",
                  "spdx_id": "Apache-2.0",
                  "is_spdx_approved": true,
                  "url": "https://spdx.org/licenses/Apache-2.0.html"
                },
                {
                  "name": "MIT License",
                  "spdx_id": "MIT",
                  "is_spdx_approved": true,
                  "url": "https://spdx.org/licenses/MIT.html"
                }
              ]
            }
          ],
          "rank": 3,
          "order": 2
        }
      ]
    },
    {
      "path_id": "src/utils",
      "components": [
        {
          "purl": "pkg:pypi/requests",
          "name": "requests",
          "vendor": "psf",
          "versions": [
            {
              "version": "2.31.0",
              "score": 0.92,
              "licenses": [
                {
                  "name": "Apache License 2.0",
                  "spdx_id": "Apache-2.0",
                  "is_spdx_approved": true,
                  "url": "https://spdx.org/licenses/Apache-2.0.html"
                }
              ]
            }
          ],
          "rank": 1,
          "order": 1
        }
      ]
    }
  ],
  "status": {
    "status": "SUCCESS",
    "message": "Scan completed successfully"
  }
}
```

### 5.3 逐项读这份响应

这份示例把三件事一次讲清了：

**第一，`rank` 和 `score` 确实是两回事。** `src` 下面的 `scanoss-py` 是 `rank: 1`（官方或高可信仓库），但它有**两个版本**：`1.30.0` 得分 0.95、`1.29.0` 得分 0.87。rank 只有一个，score 有好几个——因为相似度是「这次匹配 × 这个版本」的量。而 `similar-project` 的 `rank: 3`（已验证的社区项目），`order: 2`，score 0.78（中等置信度）。

**第二，`order` 是本次请求内的排序。** `src` 下 `scanoss-py` 是 `order: 1`、`similar-project` 是 `order: 2`；`src/utils` 下只有一个候选，所以也是 `order: 1`。**`order` 不能跨 `path_id` 比较**——它只在同一个目录的候选之间有意义。

**第三，`licenses` 挂在版本上，不挂在成分上。** 同一个成分的不同版本可以带不同的许可证集合：`similar-project` 的 2.1.0 同时带 Apache-2.0 和 MIT 两个许可证，而 `scanoss-py` 的两个版本都只带 MIT。这对合规很关键——**你要的是「我用的那个版本」的许可证义务**，不是「这个项目大概是什么许可证」。

顺带说下 `purl` 的格式，SCANOSS 全线用 Package URL 标识成分：

```
pkg:<type>/<namespace>/<name>@<version>
```

示例里的 `pkg:github/scanoss/scanoss.py`、`pkg:github/example/similar-project`、`pkg:pypi/requests` 都是这个格式。注意响应里的 `purl` **不带版本号**——版本是 `versions[]` 里的独立条目。

## 六、它跟文件级、片段级怎么配合

三条路的分工，看这张表就够了：

| | 文件级（`id: file`） | 片段级（`id: snippet`） | 目录级（FolderHashScan） |
|---|---|---|---|
| **粒度** | 单个文件 | 单个文件 | 一棵目录树 |
| **输入** | 文件 MD5 | winnowing 指纹 | 三路相似度哈希 + 类型分布 |
| **输出** | 逐字节相同的强结论 | 命中行区间、`matched` 百分比 | 目录 → 成分的映射，带 `score` |
| **强度** | 最强 | 中 | 启发式打分 |
| **回答什么** | 这个文件和上游一字不差 | 这个文件和上游有多少相同 | 这整个目录是哪个项目 |

**结论是配合用，不是二选一。** 目录级匹配最自然的用法是**当第一层筛子**：

1. 先用目录级匹配认出「`vendor/` 这整棵子树是某个项目的 1.2.3 版」——这一步给出的是**身份**，省掉了逐文件扫描的开销。
2. 再在这个项目的范围内，用文件级 / 片段级细查——需要行级证据、需要 `matched` 百分比、需要区分「哪个文件是原版、哪个文件被我改过」的时候，只有后两条路给得出。
3. 片段匹配想要更准的定位，可以开高精度模式（见[高精度片段匹配](/2026/02/24/scanoss-hpsm/)）；识别出来的成分再往下游走就是许可证、漏洞、加密算法（[加密算法检测](/2026/03/17/scanoss-crypto-finder/)）、生命周期状态（[生命周期状态](/2026/03/24/scanoss-lifecycle-status/)）这些成分级数据，最后汇成 SBOM（[输出侧](/2026/03/10/scanoss-sbom-output/)）。

还要说清楚一件事：**目录级的结论不能反过来当作文件级的证据**。「这个目录是某某项目」不等于「这个目录里的每个文件都来自某某项目」——它是一个整体形状的判断。反过来，「每个文件都命中了同一个上游」也不等于「这个目录就是一个上游项目」——可能是你自己拼的。

## 七、代价与边界

| 代价 / 边界 | 说明 |
|---|---|
| **启发式，不是等价判定** | 输出是连续分数，没有「相同 / 不同」的布尔结论。`score` 0.9 以上是「极高置信度」，不是「一样」 |
| **改名伤第一路哈希** | 文件名是 `sim_hash_names` 的全部输入。批量改名的项目，这一路的区分力会明显下降 |
| **重排伤第三路哈希** | 目录结构是 `sim_hash_dir_names` 的全部输入。把 `src/` 和 `lib/` 对调，结构哈希就变了 |
| **重写伤第二路哈希** | 内容被整体改写（[工具介绍](/2026/01/27/scanoss-tool-overview/)那篇的 Type 4）之后，内容哈希同样对不上 |
| **vendor 得太深会稀释信号** | 嵌套进去的第三方依赖会把内容哈希和语言分布搅浑——算出来的是「你的项目 + 它的依赖」的形状，不是「你的项目」的形状 |
| **不给行级证据** | 想知道具体哪几行相同，仍然只能靠片段匹配 |
| **没有逐项状态码** | 只有请求级 `status.status`；没有 v3 那套 `info_code` 告诉你某个候选为什么没回来 |
| **空结果不解释原因** | 没命中的目录不出现，响应里看不出「没匹配上」和「没扫过」的区别 |
| **v2 路径的版本风险** | 目录级还在 v2，文件级 / 片段级已在 v3；文档没说 v2 路由能活多久，也没说 v3 会不会补上 |
| **依赖知识库覆盖** | 匹配只在知识库里已有的项目上成立；没进知识库的项目，再像也认不出来 |

最后一条和前面的[工具介绍](/2026/01/27/scanoss-tool-overview/)、[知识库怎么造](/2026/02/10/scanoss-kb-generation/)两篇是同一件事：**知识库的覆盖面决定了识别的天花板**。目录级匹配不比文件级匹配更聪明，它只是换了一个提问角度。

还有一条要诚实地说清楚：**目录级匹配给的是「像不像」，不是「是不是」**。它给合规流程提供的是**线索**，不是**结论**。用它缩小范围、给出候选，然后让片段匹配和人工复核去落实——这才是它在流程里的正确位置。

## 小结

**这条路由是文件级 / 片段级之外的第三条路。** 前面六篇按「[winnowing 指纹](/2026/01/06/winnowing-algorithm/)怎么来 → [工具](/2026/01/27/scanoss-tool-overview/)是什么 → [摘要算法](/2026/01/13/scanoss-fingerprint-summary/)怎么算 → [快速比对](/2026/01/20/scanoss-fast-matching/)怎么查 → [LDB 存储](/2026/02/03/scanoss-ldb-storage/)怎么存 → [知识库](/2026/02/10/scanoss-kb-generation/)怎么造」铺开，这篇补的是「**怎么按目录整体认项目**」。

**它的做法是把目录树压成三路相似度哈希。** 文件名一路、目录结构一路、文件内容一路，外加一条文件类型分布。每层目录各自提问一次，请求体是一棵 `root` + `children` 的树，`path_id` 可以混淆——派生值上行的安全模型没有被绕过。

**它的输出必须把三个字段分开读。** `rank` 是知识库里成分的质量档位（1–9），`score` 是这次匹配对某个具体版本的相似度（0–1），`order` 是本次匹配内部的优先级。三者问的是三个不同的问题，混起来就会把「这个成分很可信」读成「匹配度百分之百」。

**它的闸门是一组预算旋钮。** `category` 收生态、`min_accepted_score` 收分数（文档的分档界线是 0.7）、`query_limit` 收条数；`recursive_threshold` 的确切语义文档没写，得实测。

**它的边界是机制决定的，不是参数决定的。** 改名伤名字哈希，重排伤结构哈希，重写伤内容哈希，vendor 太深稀释整体形状。它是启发式打分，给的是线索不是结论。

**它和文件级 / 片段级是配合关系。** 目录级负责「这整棵树是谁」，片段级负责「这文件命中了哪几行」，高精度的定位交给 [hpsm](/2026/02/24/scanoss-hpsm/)，成分级的元数据交给[成分解析](/2026/02/17/scanoss-decoration/)、[加密算法](/2026/03/17/scanoss-crypto-finder/)和[生命周期状态](/2026/03/24/scanoss-lifecycle-status/)，最后汇成 [SBOM](/2026/03/10/scanoss-sbom-output/)。想看这些能力在新平台上的形态，可以接着看 [Earnie](/2026/03/31/scanoss-earnie/)。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| FolderHashScan 的定位（"Provides high-precision scanning of folder structures to identify software components based on project hierarchy, file names, and content patterns"）、机制描述 "hierarchical proximity hashing"、请求树字段（`root` / `path_id` / `sim_hash_names` / `sim_hash_content` / `sim_hash_dir_names` / `lang_extensions` / `children`）、五个可选过滤参数（`rank_threshold` / `category` / `query_limit` / `recursive_threshold` / `min_accepted_score`）、响应结构、完整请求与响应示例、无匹配时的空响应、rank 与 score 的分档 | [SCANOSS 文档 · Scanning API](https://docs.scanoss.com/en/latest/apis/scanning-api) |
| `POST /scanning/hfh/scan` 的基址是 `https://api.scanoss.com/v2/`、认证头 `X-Api-Key`、v2 各功能区的端点划分、PURL 格式 `pkg:<type>/<namespace>/<name>@<version>` | [SCANOSS 文档 · API Overview](https://docs.scanoss.com/en/latest/apis/api-overview) |
| v3 API 的基址与「所有端点都在 `/v3/` 前缀下」、`x-api-key` 认证与 `401`、端点覆盖表在扫描一栏列出的示例端点 `/v3/wfp/scan` 与 `/v3/wfp/scan/{id}`、同步提交与分块上传 + `X-Scan-Id` 轮询两种方式、扫描结果的 `files` / `match_type` / `matches` / `confidence` / `components` 结构、请求级 `status.status` 与逐项 `info_code` 两级状态 | [SCANOSS 文档 · v3 API overview](https://docs.scanoss.com/en/latest/developer-tools/api-overview) |
| 知识库内容与安全模型（不含客户代码、只存派生指纹与元数据、文件名哈希后传输）、部署形态与开放标准 | [SCANOSS 文档 · Platform Architecture Overview](https://docs.scanoss.com/en/latest/introduction/platform-architecture-overview) |
| 引擎比对文件与片段指纹、LDB 的定位与只读特性、Python CLI 与 SBOM Workbench | [SCANOSS 文档 · Components Overview](https://docs.scanoss.com/en/latest/getting-started/components-overview) |
| 文件级 / 片段级匹配路径与 `id` 四档、Type 1–4 的改动分级、知识库覆盖面的边界 | [本系列 · SCANOSS 工具介绍](/2026/01/27/scanoss-tool-overview/) 与[快速比对算法](/2026/01/20/scanoss-fast-matching/) |
