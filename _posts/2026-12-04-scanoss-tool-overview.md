---
layout: article
title: "SCANOSS 工具介绍：不看依赖清单，直接从代码里认出开源成分"
date: 2026-12-04 16:35:00 +0800
tags: [SBOM, 开源组件, 许可证合规]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：SCANOSS 是一个开源的软件成分分析工具，它和绝大多数 SCA 工具走的是**相反的路**：别的工具读 `package.json`、`pom.xml` 这类清单，SCANOSS **直接读源码**。
>
> 这篇讲四件事。一是**它要解决什么问题**——清单里没有的依赖（内嵌的库、从 Stack Overflow 抄的函数、被 vendor 进来的整棵目录）恰恰是许可证事故的高发区。二是**它是什么**（归属、许可、由哪几个部件组成、部署形态）。三是**它的工作方式**（本地算指纹 → 上传指纹比对知识库 → 输出 SBOM 与风险元数据）以及它的**安全模型**：源码不出本地，上传的只有派生指纹。四是**四种匹配类型**——把「你的代码和上游差多少」分成 Type 1 到 Type 4 四档，讲清楚 SCANOSS 在每一档上**认得出多少、为什么认得出、以及认不出的时候该怎么办**。
>
> 最后一节讲它除识别之外还能给什么（许可证、加密算法、漏洞、依赖、代码质量、版权、代码库比对），以及它的边界在哪里。

<!--more-->

## 一、它要解决什么问题：清单之外的依赖

先说清楚这个工具站在哪个位置。

现代软件的依赖关系大部分是**声明出来的**：构建工具读清单，把依赖树解析出来，写进 SBOM。这条路是可靠的，但它只能看见**声明过的东西**。

而真实代码库里有三类东西，**任何清单里都不会有**：

| 类型 | 典型形态 | 清单能看见吗 |
|---|---|---|
| **内嵌组件** | 一个库整个源码被复制进你的仓库（vendor 目录） | 不能 |
| **复制粘贴的片段** | 从 Stack Overflow 或别的项目里抄了一个函数 | 不能 |
| **无归属的复用** | 同一段代码在组织内几个项目里各写了一遍 | 不能 |

这三类恰恰是许可证风险最集中的地方——一段抄来的代码带着原项目的许可证义务，而这个义务在构建系统眼里是**完全不存在**的。

**SCANOSS 的整个产品逻辑就是补这一块**：它不看声明，它看代码本身。

官方文档给的定位是「**software risk intelligence**（软件风险情报）平台」——它不止回答「用了什么」，还回答「这个成分带来什么许可证义务、有没有已知漏洞、用了什么加密算法」。

## 二、它是什么

| 项目 | 值 |
| --- | --- |
| 归属 | SCANOSS（GitHub 组织 `scanoss`） |
| 主要语言 | Python（客户端与 CLI）、C（引擎与知识库） |
| 许可 | 客户端 MIT；引擎与知识库库 GPL-2.0 |
| 官网 | <https://scanoss.com/> |
| 文档 | <https://docs.scanoss.com/> |
| 当前主线 | 工具线（V1）与新平台 Earnie（V2）并行，V2 用同一个 API key |

它由几个可分别使用的部件组成：

| 部件 | 语言 | 干什么 |
| --- | --- | --- |
| `scanoss.py` | Python | 客户端与命令行工具：本地指纹化、上传、结果处理、SBOM 生成 |
| `scanoss-winnowing.py` | Python + C 扩展 | winnowing 指纹算法的快速实现，Python 里调 C |
| `engine` | C | 扫描引擎：拿 WFP 指纹去知识库里比对，出 JSON 结果 |
| `ldb` | C | 链表数据库（LDB）：知识库的存储引擎 |
| `wfp` | C | winnowing 指纹提取器 |
| `minr` | C | 数据挖掘工具：把开源项目灌进知识库 |

还有面向开发流程的外围件：pre-commit 钩子、GitHub / GitLab / Jenkins / Azure DevOps 集成、SonarQube 插件、Dependency-Track 集成、桌面版比对工具。

部署形态有三种：**托管 SaaS**（SCANOSS 在欧洲数据中心跑的，官方分「专用」和「共享」两种）、**本地私有化**（on-premise，知识库和引擎都在你自己机器上），以及**桌面工作台**（图形界面，做逐文件并排比对）。

## 三、它怎么工作

三步，很短：

```mermaid
graph LR;
    A["本地：<br/>读源码 → 归一化 →<br/>算 winnowing 指纹"] --> B["上传：<br/>只传指纹 + 哈希化文件名"]
    B --> C["比对：<br/>知识库查指纹"]
    C --> D["输出：<br/>成分 / 许可证 / 漏洞<br/>SPDX · CycloneDX"]
```

**第一步是本地指纹化。** 每个文件算出一组指纹（上一篇讲的 winnowing，参数是 gram=30、window=64），同时算出文件的 MD5。

**第二步是比对。** 指纹被送到 SCANOSS 的 API（或你自己的知识库），在知识库里查。

**第三步是出结果。** 命中的成分会带上许可证、版本、发布日期、已知漏洞、加密算法等元数据，并可以导出成 SPDX 或 CycloneDX 格式的 SBOM。

### 安全模型：源码不出本地

这是 SCANOSS 反复强调的一点，值得单独讲，因为它是选型的关键：

> **源码永远不离开你的环境。** 派生指纹在本地算，文件名在传输前先被哈希，只有这些派生值会被发出去分析。

这句话的后果很实际：**知识库里没有你的代码**，只有公开开源项目的派生指纹、成分与版本标识、许可证信息这类元数据。所以「上传源码」这个动作根本不存在，也就没有「对方拿我的代码去训练模型」这类风险。

不过要如实说清楚一件事：**指纹是可以被反推的**。一段足够长的唯一代码片段，其指纹序列本身就是该代码内容的强约束——这是所有基于指纹的检测方案的共同性质，不是 SCANOSS 独有的。SCANOSS 的设计把暴露面缩到了「派生指纹」而不是「源码」，但不是零。

## 四、四种匹配类型：你的代码和上游差多少，SCANOSS 还能认出几成

这一节要回答一个很具体的问题：**代码被改过之后，SCANOSS 还认不认得出来？**

要回答它，得先把「改了多少」分档。代码克隆研究里有一套成熟的分档：由 Baxter 等人在 1998 年提出，Roy 与 Cordy 在 2007 年综述过，从「几乎没改」到「完全重写」分成四级：

| 类型 | 改动程度 | 典型场景 |
| --- | --- | --- |
| **Type 1** | 改动很少，只差空格和换行 | 复制粘贴，但缩进风格不同 |
| **Type 2** | 结构没变，标识符被改了名 | `total` 改成 `sum`，`MAX_SIZE` 改成 `LIMIT` |
| **Type 3** | 结构相近，有语句被增删改 | 加了一个边界检查，改了一行逻辑 |
| **Type 4** | 语义一样，代码被整个重写 | 换一种写法实现同一段逻辑 |

这四级是**代码差异程度的刻度**。它和报告里那个 `id` 字段不是一回事——`id` 回答的是「以什么方式对上的」，4.5 节专门讲这个区分，因为它是最容易搞混的地方。

### 4.1 能不能认出来，只看归一化之后还剩多少

答案不取决于引擎多聪明，而取决于**归一化把什么抹掉了**。SCANOSS 的归一化规则在指纹实现里写得很直接：

```c
char normalize(char byte)
{
    if (byte < '0' || byte > 'z')
        return 0;
    if (byte <= '9')
        return byte;
    if (byte >= 'a')
        return byte;
    if ((byte >= 'A') && (byte <= 'Z'))
        return byte + 'a' - 'A'; /* just a lowercase */
    return 0;
}
```

只留数字和字母，其余一律丢弃；换行不进入文本，只用来记行号。逐条对上四个类型：

- **空格、缩进、制表符** → 丢弃。缩进风格变了，指纹一模一样。
- **换行** → 丢弃，只计行号。连 CRLF 与 LF 的区别都看不出来——归一化时行尾会先统一成 LF。
- **下划线、大小写、标点、运算符** → 丢弃。`user_name`、`userName`、`USER-NAME` 归一化后是同一个字符串。
- **注释里的文字** → **保留**。`//`、`/* */` 这些符号被丢掉了，但注释里的单词是字母数字，会原样进入归一化文本。
- **非 ASCII 字符** → 丢弃。`normalize` 的上界是 `'z'`，UTF-8 的每个字节都大于它，所以**注释里的汉字完全不参与指纹**，而注释里的英文单词仍然参与。
- **标识符的字母本身** → 保留。改了名字就改了指纹。

最后两条是这一节的关键：**SCANOSS 是文本指纹工具，不是语义工具。**

（补充一个例外：如果开了 `skip_headers`，文件开头的许可证头、文档注释和 import 会被单独过滤掉——头部过滤只作用于文件开头，正文里的注释仍然参与指纹。）

### 4.2 逐级判定

| 类型 | 归一化之后 | 认不认得出 | 报告里长什么样 |
| --- | --- | --- | --- |
| **Type 1**（只差空格换行） | 逐字相同 | **完全认得出** | 指纹一条不差；但文件的 MD5 变了，所以报成 `id: snippet` 而不是 `id: file` |
| **Type 2**（改了标识符名） | 部分变化 | **部分认得出** | 只改大小写或下划线的改名完全看不出来；改了字母的那一段指纹断了，周围的没改部分照常命中 |
| **Type 3**（增删改语句） | 部分变化 | **部分认得出** | 改动的语句不命中，其余命中，`matched` 百分比下降 |
| **Type 4**（语义一样、重写） | 文本没有交集 | **认不出** | 指纹是文本指纹，没有共同片段就无从命中 |

Type 1 那一行值得展开：文件的 MD5 是对**原始文件**算的，文件里改了空格，MD5 就变了，整文件匹配（`id: file`）这一路直接走不通；能救回来的是片段匹配——因为指纹一模一样。所以一份只改了排版的拷贝，报告里是 `id: snippet`，命中行数却几乎覆盖整个文件（`matched` 接近 100%）。

Type 3 有官方实测可以对照：往文件末尾追加一行 `# modified by user` 再扫一次，整文件匹配就变成了片段匹配，`matched` 掉下来。改一行如此，改一大段同理。

### 4.3 为什么 Type 2 比想象中更容易被认出来

Type 2 是「改名」，但改名分两种，结果差很多：

- `user_name` → `userName`：**归一化后完全一样**。下划线和大小写都被抹掉了，指纹一字不差，工具根本看不出你改过名。
- `user_name` → `account_name`：字母变了，这一段的指纹就变了。

而且损失是**局部的**。改一个标识符，影响的是它周围大约 30 个字符（一个 gram）内的指纹，再往外一个窗口（64 个指纹）里被选中的最小值也可能换人；再往外的指纹不受影响。winnowing 是**局部算法**，一次改动的影响半径有上界——这个性质在[更早那篇](/2026/12/04/winnowing-algorithm/)里展开过。

所以「SCANOSS 能不能认出改过的代码」这个问题没有「能 / 不能」两个答案：**它取决于改动落在文本的哪一段、改动有多密，而不是改动有多「语义」。**

### 4.4 Type 4 是工具的边界，不是配置的边界

Type 4 的文本和上游没有交集，指纹也就没有交集——没有任何参数能救它。把 `min_snippet_hits` 调小只会换来更多误报，不会让重写的代码被认出来。

碰到「明明是抄的，工具却报 none」，先判断它在第几级：

- 抄了原文但改过排版 → Type 1，应该能命中；
- 抄了但改了变量名 → Type 2，可能只命中一部分；
- 抄了又改了逻辑 → Type 3，命中一段算一段；
- 照着思路自己重写了一遍 → Type 4，**工具看不见**，只能靠人审。

最后一行是这个工具的固有边界，值得写进合规流程里：SCA 工具给的是**证据**，不是**结论**。

### 4.5 另一条轴：`id` 字段不是这四档

报告里还有一个字段叫 `id`，它是**引擎这次走了哪条匹配路径**。引擎源码里的匹配类型就四个：

```c
const char *matchtypes[] = {"none", "file", "snippet", "binary"};
```

| `id` | 含义 | 强度 |
| --- | --- | --- |
| `file` | 文件的 MD5 在知识库的「文件表」里查得到——逐字节相同 | 强 |
| `snippet` | 整文件没匹配上，改用指纹做片段比对 | 中 |
| `binary` | 二进制文件走二进制指纹，不走文本指纹 | 特殊 |
| `none` | 都没命中 | — |

（知识库里另有一张 `url` 表，记的是上游归档的信息：地址、MD5、对应组件和版本。它是**归档级**的信息，用来把命中的文件挂到具体的发行物上，不是一种匹配类型。）

`id` 和前面那四档**不是同一件事**：`id` 说的是引擎走了哪条路，四档说的是文本差异到了什么程度。两者的关系是：

- `id: file` 只可能出现在逐字节相同的文件上——差异为零，比 Type 1 还严；
- `id: snippet` 说明存在共同片段，那么它具体属于 Type 1、2 还是 3，要看改动落在哪儿；
- `id: none` 既可能是 Type 4，也可能是这个项目还没进知识库。

所以**同一档差异可能对应不同的 `id`**（Type 3 改得碎，结论就是 none），**同一个 `id` 也可能横跨好几档**（snippet 覆盖 Type 1、2、3）。

判定是有先后的：命中前面就不再往下走。文件级匹配只需要一次键值查询，片段匹配要展开成一张映射表做归并，引擎把文件匹配放在片段匹配**之前**，就是为了让绝大多数文件走廉价路径。文件级匹配给出的信息也更完整——成分、版本、许可证一应俱全。

片段匹配的结果里有两个字段值得盯：

- `lines`：**你的文件里**命中了哪几行，例如 `"36-1082"`。
- `oss_lines`：**上游文件里**对应的行号。

两个行号一起给出，人才有办法去核对「上游的第 171 行对应我的第 62 行」这种对应关系。片段匹配给的是**区间**，不是字符级对齐——因为 winnowing 的指纹本来就是区间性的（指纹带行号，指向一段）。

### 4.6 「没有匹配」不等于「这是你写的」

`id: none` 是一个有效结论：知识库里没有它对应的东西。但它只说明「知识库里没有」：

- 这段代码是自己写的；
- 这段代码来自还没被灌进知识库的项目（知识库是持续增量更新的，月度一版）；
- 这段代码是 Type 4 那样重写过的；
- 这段代码被改得太碎（Type 3 的大改），指纹全断了。

### 4.7 类型不同，处置也不同

- **Type 1 / Type 2 命中** → 基本可信，重点是补声明、补许可证义务。
- **Type 3 命中** → 命中行数少、`matched` 百分比低，**不要据此判定「无关」**，先看 `lines` 区间落在哪儿。
- **Type 4** → 工具看不见，只能靠人审。

最后，`id` 只告诉你「这个数是怎么来的」，`matched` 才是判断「这个文件有多少是别人的」的那个数：

$$\text{Matched Percentage} = \frac{\text{Matched Snippet Lines}}{\text{Total File Lines}} \times 100$$

而**匹配行数**是这么算的：

$$\text{Matched Snippet Lines} = \text{End Line} - \text{Start Line} + 1$$

那个 **+1** 是关键——行号区间是**闭区间**，两端都算。漏掉它，百分比会系统性偏低。

官方给的例子：文件共 1083 行，命中区间 `36-1082`，那么匹配行数是 `1082 - 36 + 1 = 1047`，占比 `1047 / 1083 ≈ 96%`。

## 五、识别之外：它还能给什么

识别成分只是入口。同一份结果里还带着：

| 能力 | 说明 |
| --- | --- |
| **许可证** | 许可证标识、是否 copyleft、是否含专利条款、**证据来源**（`component_declared` / `license_file` / `file_header` / `file_spdx_tag` / `scancode`）、以及与项目许可证的冲突 |
| **加密算法** | 代码里用到的加密算法与强度，服务于出口管制与安全审计 |
| **已知漏洞** | 命中的成分对应的 CVE、严重度、引入与修复版本 |
| **依赖** | 从清单里解析出的依赖关系 |
| **版权声明** | 文件里的版权归属 |
| **代码质量** | 给成分打的分（rank 1–9：1–2 是官方或高可信仓库，3–4 是已验证的社区项目，5–6 是普通开源项目，7–9 是可信度较低或衍生匹配） |
| **代码库比对** | 两个代码库并排比对，找共享代码——用于并购审计、第三方代码贡献审查 |

另外还有一条**整目录**的识别路径：把目录结构、文件名、文件内容、文件类型分布一起做**层次化相似度哈希**，匹配到整棵项目而不是单个文件。这对「这个 vendor 目录整体是哪个项目」这类问题比逐文件匹配更有优势。

## 六、怎么用起来

最小的一次扫描长这样：

```bash
pip install scanoss
scanoss-py scan ./src --output results.json
```

生成 SBOM：

```bash
scanoss-py scan ./src --format spdxlite --output sbom.spdx.json
scanoss-py scan ./src --format cyclonedx --output sbom.cdx.json
```

也可以用 Go 写的 `scanoss-go`、JS 写的 `scanoss-js`，或直接用容器镜像。

**调参**有两个入口。一个是命令行参数（引擎层的旋钮）：

| 参数 | 含义 |
| --- | --- |
| `--min-match-hits` | 一个匹配成立所需的最少指纹命中数（引擎默认 **2**） |
| `--min-match-lines` | 一个匹配区间所需的最少行数（引擎默认 **5**） |
| `--range-tolerance` | 一个区间里允许有多少行不匹配（默认 5） |
| `--ignore-file-ext` | 片段匹配时忽略文件扩展名 |
| `-H` / `--hpsm` | 开启高精度片段匹配模式 |
| `-F` / `--flags` | 位掩码开关，可分别关掉依赖、许可证、版权、漏洞、质量、加密算法等模块 |

> 这三个默认值取自引擎的 `inc/limits.h`（`SNIPPETS_DEFAULT_MIN_MATCH_HITS` = 2、`SNIPPETS_DEFAULT_MIN_MATCH_LINES` = 5、`SNIPPETS_DEFAULT_RANGE_TOLERANCE` = 5）。官方文档里出现的 5 和 3 是**用户自选值**（`scanoss.json` 示例），不是默认值；客户端不传这两个参数时就用引擎的默认。
>
> 还有一个容易忽略的副作用：**显式指定 `--min-match-hits` 会顺带关掉「按文件大小自动调整容差」**（源码里 `scan_adjust_tolerance = false`）。想保留自动调整，就别手动改 hits。

另一个是项目根目录下的 `scanoss.json`（策略层）：

```json
{
  "self": { "name": "my-project", "license": "MIT" },
  "settings": {
    "file_snippet": {
      "min_snippet_hits": 5,
      "min_snippet_lines": 3,
      "skip_headers": true,
      "skip_headers_limit": 50
    }
  },
  "bom": {
    "include": [
      { "path": "src/vendor/", "purl": "pkg:npm/lodash@4.21.1" }
    ]
  }
}
```

这里最值得注意的一条是 `bom.include`：**它既是合规声明，也是扫描提示**。声明某个路径下就是某个组件，这份声明会作为上下文送到服务端，让扫描更准。一个声明干两件事。

## 七、边界与代价

**它的强项是「未声明的代码」，弱项也是这一块。** 片段匹配报的是**区间**而不是精确来源，误报和漏报都存在：

- **误报**：短小的通用片段可能匹配到不相干的成分。`min_snippet_hits` / `min_snippet_lines` / `skip_headers` 就是用来压这个的。
- **漏报**：改得太厉害的代码可能一个指纹都对不上。

**它依赖知识库的覆盖面。** 知识库是持续增量更新的（月度一版），但**新项目、新版本、私有仓库**天然不在里面。「没匹配上」和「没开源」不是一回事。

**它不做包管理，也不做漏洞匹配的主场。** 声明出来的依赖它读清单；漏洞信息是挂在已识别成分上的。

**私有化部署不便宜。** 官方给完整知识库的硬件要求是 32 核 / 128 GB 内存 / **25 TB 起的 SSD**（推荐 27 TB）；另一条 crc64 线上的知识库目前约 7.2 TB，每月更新还要再吃 400 GB 左右。**这个体量决定了它是「组织级基础设施」而不是「随手在 CI 里装一个」**——也正是这个体量催生了上面说的那个匹配算法和下一个要讲的数据结构。

**指纹算法是公开的。** 扫描引擎与指纹算法全部开源，任何人都可以独立复核检测是怎么做出来的。这是它的可信度来源，也是它和闭源黑盒工具最大的区别。

## 小结

SCANOSS 的定位一句话：**从源码本身认出开源成分，而不是只相信清单**。它补的是「内嵌的、抄来的、复用的」那一块——恰恰是清单类工具的结构性盲区。

它的安全性来自一个简单的取舍：**源码不出本地，只有派生指纹上传**；知识库里存的是公开项目的指纹和元数据，不含客户代码。

报告里的 `id` 字段给出**四种匹配路径**——`file` / `snippet` / `binary` / `none`，它回答「以什么方式对上的」；而「你的代码和上游差多少」是另一条轴，分成 Type 1 到 Type 4 四档：只差空格换行、改了标识符名、增删改语句、语义一样但重写。SCANOSS 是文本指纹工具，**Type 1 必然认得出，Type 2、Type 3 部分认得出，Type 4 认不出**——这条边界由机制决定，调参改不了。真正用来判断「这个文件有多少是别人的」的还是 `matched` 百分比，而它的分子是闭区间行数（`End - Start + 1`）。

它还给的不只是成分：许可证（带证据来源）、加密算法、漏洞、依赖、版权、代码质量、代码库比对。

它真正的代价在规模上：**私有化部署要 25 TB 起步的 SSD**。这个数字背后是三块技术——指纹算法、比对算法、知识库存储——接下来逐一拆开：[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)、[快速比对算法](/2026/12/04/scanoss-fast-matching/)、[存储实现](/2026/12/04/scanoss-ldb-storage/)，外加一篇[知识库是怎么造出来的](/2026/12/04/scanoss-kb-generation/)。指纹算法的**原理**（winnowing 的定理与参数取舍）在[更早的一篇](/2026/12/04/winnowing-algorithm/)里讲过（gram=30、window=64）。

认出成分之后还有两件事值得单独看：[成分解析](/2026/12/04/scanoss-decoration/)讲的是一个 MD5 怎么变成一个带许可证和漏洞的成分；[输出侧](/2026/12/04/scanoss-sbom-output/)讲的是结果怎么变成一份能用的 SBOM。而识别路线不止文件级和片段级——[目录级匹配](/2026/12/04/scanoss-hfh-matching/)靠文件夹指纹认出整个项目。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 工具定位：分析源码以识别声明与未声明的开源使用、产出 SBOM、面向开发者工作流的命令行接口；「源码永不出本地、只上传派生指纹、文件名哈希后传输」的安全模型；知识库不含客户代码 | [SCANOSS 文档 · What is SCANOSS](https://docs.scanoss.com/en/latest/introduction/what-is-scanoss) |
| 平台架构、知识库内容、部署形态、代码即由多个部件组成这一开源策略 | [SCANOSS 文档 · Platform Architecture Overview](https://docs.scanoss.com/en/latest/introduction/platform-architecture-overview) |
| `id` 的匹配路径与判定顺序（file / snippet / binary / none）、片段匹配过程、行范围生成与合并、组件排序逻辑、引擎参数与位掩码开关 | [SCANOSS 文档 · Scanning a file or directory](https://docs.scanoss.com/en/latest/core/engine/scanning-file-or-directory) 与 [scanoss/engine README](https://github.com/scanoss/engine) |
| 引擎的匹配类型枚举只有 `none` / `file` / `snippet` / `binary` 四种（没有 `url`） | scanoss/engine 源码 `src/match.c` 的 `matchtypes` 数组 |
| 归一化的确切规则：只保留数字与字母、其余丢弃、大写转小写、换行不进入文本只计行号；`skip_headers` 只过滤文件开头的许可证头与文档注释 | scanoss/scanoss-winnowing.py 源码 `src/scanoss_winnowing/_winnowing.c` 的 `normalize` 函数、`src/scanoss_winnowing/winnowing.py` 的 `_normalize` 与 `header_filter` |
| 代码克隆的 Type 1–4 分级定义：从「只差空格换行」到「语义一样、代码重写」 | [Baxter 等，Clone Detection Using Abstract Syntax Trees，ICSM 1998](https://www.semanticscholar.org/paper/90bc65f1dbdfe47b659d67c27e2cf244deb34a0d)；分级综述见 Roy & Cordy，A Survey on Software Clone Detection Research，2007 |
| `matched` 百分比的公式、闭区间行数的 +1、结果 JSON 的字段含义（`id` / `lines` / `oss_lines` / `licenses` / `quality` 等） | [SCANOSS 文档 · Understanding Scan Results](https://docs.scanoss.com/en/latest/getting-started/understanding-scan-results) |
| 指纹化的四步、归一化规则、跳过哪些扩展名、指纹与扫描的区别 | [SCANOSS 文档 · Fast Winnowing & Fingerprinting](https://docs.scanoss.com/en/latest/advanced/fast-winnowing-fingerprint-algorithms) |
| `scanoss.json` 的位置、`bom.include` 同时充当扫描上下文、`file_snippet` 各参数含义 | [SCANOSS 文档 · Improving Scan Accuracy](https://docs.scanoss.com/en/latest/poc/evaluation/improving-scan-accuracy) |
| 私有化硬件要求（32 核 / 128 GB / 25 TB SSD 起，crc64 知识库约 7.2 TB、每月约 400 GB 更新） | [SCANOSS 文档 · Hardware requirements](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/hardware-requirements) 与 [KB update guide](https://docs.scanoss.com/en/latest/installation/on-prem/kb-update-guide) |
| 整目录层次化相似度哈希（`sim_hash_names` / `sim_hash_content` / `sim_hash_dir_names` / `lang_extensions`）、rank 与 score 的含义 | [SCANOSS 文档 · Scanning API](https://docs.scanoss.com/en/latest/apis/scanning-api) |
| 各部件的归属、语言与许可（客户端 MIT；engine / ldb / wfp 为 GPL-2.0） | [scanoss 组织下的仓库列表](https://github.com/orgs/scanoss/repositories) |
