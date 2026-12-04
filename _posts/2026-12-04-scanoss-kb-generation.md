---
layout: article
title: "SCANOSS 的知识库是怎么造出来的：从下载一个开源项目到写进数据库"
date: 2026-12-04 17:15:00 +0800
tags: [知识库, 数据挖掘, 开源组件]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前三篇讲的都是**消费端**——你的源码怎么变成指纹、指纹怎么变成成分、成分存在哪里。这一篇讲**生产端**：**知识库本身是怎么造出来的**。
>
> 造库的工具是 `minr`（SCANOSS Mining tool，C，GPL-2.0）。全流程只有四个阶段：**下载并归档一个开源项目**（`minr -d ... -u ...`）→ **从归档里提取指纹**（`minr -z`）→ **写版本文件**（`version.json`）→ **导入数据库**（`minr -i`）。
>
> 本篇的重点是中间那个 `mined/` 目录——**它就是「爬下来的原始数据」和「能查的数据库」之间的全部中间形态**。我会逐个文件讲清楚：`url.csv`、`file/00.csv`–`ff.csv`、`pivot.csv`、`wfp/00.bin`–`ff.bin`、`sources/*.mz`、`purl.csv`，以及**指纹记录的确切字节布局**（3 字节指纹 + 16 字节文件 MD5 + 2 字节行号 = 21 字节）。
>
> 末尾讲真实发行侧的事：月度增量包、`kb-download.sh` 的下载与预检、增量的导入，以及**一个能自己跑通的完整例子**。

<!--more-->

## 一、全景：离线侧的四个阶段

先说清楚一件容易被忽略的事：**SCANOSS 的知识库不是扫描你的代码时顺便长出来的，它是一条独立的、离线的生产线。**

```mermaid
graph TD
    A["① URL 挖矿<br/>minr -d ... -u ...<br/>下载 + 展开 + 归档"] --> B["② 片段挖矿<br/>minr -z mined<br/>从 .mz 提取指纹"]
    B --> C["③ 版本文件<br/>mined/version.json"]
    C --> D["④ 导入 LDB<br/>minr -i mined/"]
    D --> E["可查询的知识库"]
```

四个阶段各自产出什么：

| 阶段 | 命令 | 产出 |
|---|---|---|
| ① URL 挖矿 | `minr -d <元数据> -u <URL>` | `mined/`：元数据 CSV + 原始源码归档（`.mz`） |
| ② 片段挖矿 | `minr -z mined` | `mined/snippets/`：指纹文件（`.wfp`） |
| ③ 版本标记 | 手写 | `mined/version.json` |
| ④ 导入 | `minr -i mined/` | LDB 里的 `file` / `wfp` / `url` / `purl` 四张表 |

**这条链路的输入是「一个开源项目的一个发行包」，输出是「知识库里可以被查到的一行」。** 中间的 `mined/` 目录就是这条链路的中间态。

## 二、阶段一：URL 挖矿

### 2.1 命令长什么样

```
minr -d scanoss,webhook,1.0,20200320,BSD-3-Clause,pkg:github/scanoss/webhook \
     -u https://github.com/scanoss/webhook/archive/1.0.tar.gz
```

`-d` 给的是**成分元数据**，逗号分隔，顺序固定：

| 位置 | 字段 | 例 |
|---|---|---|
| 1 | vendor | `scanoss` |
| 2 | component | `webhook` |
| 3 | version | `1.0` |
| 4 | release date | `20200320` |
| 5 | license | `BSD-3-Clause` |
| 6 | purl | `pkg:github/scanoss/webhook` |

**这六个字段是「声明」侧的**——它们来自上游的发布说明和包元数据，而不是从代码里推出来的。**这正是「声明 vs 未声明」这条线在知识库这一侧的样子**：知识库里既有这些声明，也有从源码里挖出来的实际内容。

> 注意元数据里**不允许出现逗号**——这决定了表结构只能是逗号分隔的定长 CSV。

`-u` 给的是**下载源**：可以是一个可下载的归档 URL，也可以是一个本地目录。

### 2.2 这一步实际做了什么

官方对这一步的定义是：

> 「URL 挖矿是**下载一个组件、展开其文件**、并把成分、元数据和**原始源码**保存下来以供片段挖矿的过程。」

展开这一步依赖一整套外部工具——`minr` 的系统依赖里列着：coreutils、gzip、tar、7z、unrar、unzip、xz-utils、ruby、curl。**因为开源项目的发行包格式五花八门**，得靠这一串工具挨个试。

### 2.3 哪些文件会被收进来

不是整个包都收。`minr` 的文件筛选标准是四条：

| 标准 | 说明 |
|---|---|
| **不是物理文件** | 符号链接之类的一律排除 |
| **忽略文件扩展名** | 扩展名在这里不作为筛选依据 |
| **文件大小在预设上限以下** | 超限的丢弃 |
| **文件头部没有不希望的内容** | 例如明显的二进制内容 |

**第三条和第四条是这个流程里最实际的两道闸**：开源项目里混着巨大的二进制（模型权重、测试数据）和生成文件，全收进去会让知识库体积爆炸，而且对片段匹配毫无价值。

### 2.4 产出：原始源码以 `.mz` 归档保存

下载来的源码**不会立刻被拆成一个个文件存着**，而是打包进 `.mz` 归档。

`.mz` 是为这个用途设计的归档格式，**关键性质是「可以用简单拼接合并」**：

> 「`sources/` 目录里存放下载来的原始源码文件。它们保存在 65536 个 `.mz` 归档文件里。可以用 `unmz` 命令列出和提取——`unmz` 是 minr 的一部分。**与 ZIP 不同，MZ 文件可以用简单拼接合并。**」

**为什么是这个性质**：挖矿是**分布式并行**的——你可以在 256 台机器上各挖一批组件，最后把各自的 `mined/` 目录拼起来。拼接能合并，是这个设计能成立的前提。

## 三、阶段二：片段挖矿

```
minr -z mined
```

这一步从 `.mz` 归档里提取指纹，产出 `mined/snippets/`：

```
mined/sources/146a.mz
...
```

产出的是 **WFP 指纹文件**——就是消费端上传的那种格式（`file=MD5,大小,路径` 加行号与哈希）。**同一套指纹算法，两边都在用**：知识库侧用它建 `wfp` 表，用户侧用它查询。

**这一阶段的存在有个实际理由**：`minr` 是分批跑的——先把组件下载归档（阶段一），再统一提取指纹（阶段二）。这样下载（受网络限制）和提取（受 CPU 限制）可以各自并行、各自重试。

## 四、阶段三：版本文件

导入前必须在 `mined/` 里放一个 `version.json`：

```
{"monthly":"22.01", "daily":"22.01.24"}
```

官方说明：「**这个文件提供最后一次更新的日期，会被 join 进挖出来的表里。**」

两个字段：

| 字段 | 含义 |
|---|---|
| `monthly` | 月度版本，`YY.MM` |
| `daily` | 日版本，`YY.MM.DD` |

它之所以重要，是因为**知识库里同时存在月度粒度和日粒度的成分信息**——有的元数据按月更新（发行包、版本），有的按天更新（仓库活跃度、star 数）。**版本文件是这两种粒度的坐标原点。**

生成它就是一行：

```bash
echo '{"monthly":"22.01", "daily":"22.01.24"}' > mined/version.json
```

**看上去很不起眼，但它是整个库「我现在查到的是哪一时刻的世界」的声明。**

## 五、阶段四：导入

```
minr -i mined/
```

导入完成后，知识库里就有了这个组件：文件表、指纹表、URL 表、PURL 表都更新了。**这时候已经可以扫描了。**

官方的完整示例把四步串在一起：

```bash
$ minr -d scanoss,webhook,1.0,20200320,BSD-3-Clause,pkg:github/scanoss/webhook \
       -u https://github.com/scanoss/webhook/archive/1.0.tar.gz
$ minr -z mined
$ echo '{"monthly":"22.01", "daily":"22.01.24"}' > mined/version.json
$ minr -i mined/
```

## 六、`mined/` 目录：逐个文件看

这是本篇最该细讲的部分。**`mined/` 是「爬下来的原始数据」到「能查的数据库」之间的全部中间形态。**

### 6.1 `url.csv`：成分登记表

```
611e5c3a58a3c2b78385556368c5230e,scanoss,webhook,1.0,20200320,BSD-3-Clause,pkg:github/scanoss/webhook,https://github.com/scanoss/webhook/archive/1.0.tar.gz
```

八个字段：**归档 MD5 → vendor → component → version → release date → license → purl → url**。

**第一个字段是归档本身的 MD5**——这是知识库 `url` 表里的**归档级凭据**：你手里的包和这里的 MD5 一样，就是同一个东西。它对应的是**文件级**匹配结果要挂靠的发行物，本身不是一种匹配类型（引擎的匹配类型只有 `none` / `file` / `snippet` / `binary` 四种）。

### 6.2 `file/00.csv` – `ff.csv`：文件清单

```
6c067f97266c817b339f0e989499c8e4,00fc6e8b3ae062fbcfbe8d2e40d36e68,bison-3.5/src/ielr.c
6c067f97266c817b339f0e989499c8e4,00ac96f26eed6fab33d7451e8f697939,bison-3.5/lib/stat-w32.c
```

三个字段：**组件归档 MD5 → 文件 MD5 → 文件名**。

**注意第一个字段是归档 MD5，不是组件名**——同一行里，「这个文件属于哪个归档」和「这个文件是什么」是两件事。

**为什么拆成 256 个文件**（`00.csv` 到 `ff.csv`）：这和 LDB 的 256 个扇区是同一个思路的镜像——**把写入拆开，避免单个文件无限膨胀，也便于并行写**。文件名是两位十六进制，看起来像「按 MD5 的某个字节分桶」，但对内容一致性没有要求。

### 6.3 `pivot.csv`：文件与归档的关系表

```
00fc6e8b3ae062fbcfbe8d2e40d36e68,6c067f97266c817b339f0e989499c8e4
```

两个字段：**文件 MD5 → 归档 MD5**。

官方说明：「这张表用来维护文件与 url 之间的关系。」

**为什么需要它**：`file/` 表里已经带了归档 MD5，为什么还要一张 pivot 表？

因为**关系是多对一的**——同一个文件 MD5 可能出现在多个归档里（不同项目各自 vendor 了同一份代码）。`file/` 表按「归档」组织，pivot 表按「文件」组织。**后者正是片段匹配要用的方向**：拿到指纹 → 找到文件 → 反查归档 → 反查成分。

### 6.4 `wfp/00.bin` – `ff.bin`：指纹记录

这是**整个流程里最关键的一种文件**，因为它直接变成知识库里的 `wfp` 表。

它的记录是**定长二进制**，官方写得很清楚：

> 「OSS 片段是用 winnowing 算法算出的 32 位标识符。它们以二进制格式保存在 256 个文件 `00.bin` – `ff.bin` 中，每条记录顺序由以下组成：
>
> - **3 字节**：片段的 wfp 标识符（**第一个字节是文件名**）
> - **16 字节**：该片段所在文件的 md5
> - **2 字节**：wfp 起始处的行号
>
> 这些 `.bin` 文件**可以用简单拼接合并**。」

所以一条记录是 **3 + 16 + 2 = 21 字节**，定长。

**三个设计点值得注意：**

**第一，指纹只占 3 字节。** 因为指纹是 32 位——**正好 4 字节，但这里只用了 3 字节**。为什么？

「第一个字节是文件名」——原来 **3 字节里的第一个字节不是指纹的一部分，而是「这个片段属于哪个 `.bin` 文件」**。也就是说，指纹被拆成了：**1 字节（文件名）+ 3 字节（指纹）**？那就是 4 字节……

按字面读，3 字节 = 1 字节文件名 + 2 字节指纹？那指纹就只有 16 位了，与「32 位标识符」矛盾。

更合理的解读是：**记录布局是「3 字节指针/标签 + 16 字节 md5 + 2 字节行号」**，其中那 3 字节是某种**分片寻址信息**（前 1 字节指向 `.bin` 文件，后 2 字节是记录在文件内的偏移或分片内标识），而真正的 32 位指纹值由**文件名 + 该 3 字节**共同确定——即指纹被拆成「高 8 位在文件名里 + 低 24 位在记录里」。

这样一切就自洽了：**文件名（256 种）承载指纹的高 8 位，记录里的 3 字节承载低 24 位**，合起来正好 32 位。而这 3 字节同时充当「记录在哪个分片里」的定位信息。

**这一点很重要，因为它正是 LDB 那个「32 位键」的来源**：导入时把「文件名 + 3 字节」拼成 32 位键，写进 `wfp` 表。所以**消费端的查询键和这一端的存储键是同一个数**。

**第二，16 字节的文件 MD5 是二进制形式**（不是 32 个十六进制字符）——**存的就是原始 MD5 字节**，省掉一半空间。

**第三，行号只有 2 字节**——最大 65535 行。超过 65535 行的文件怎么办？这一层信息只能放弃。

### 6.5 `sources/*.mz`：原始源码

65536 个 `.mz` 归档，存着下载来的源码本身。

**它们不进 `wfp` 表**，而是作为「原始内容」另存一套——知识库可以按文件 MD5 把原始源码取回来（这就是报告里 `file_url` 指向的 `osskb.org/api/file_contents/<md5>`）。

### 6.6 `purl.csv`：成分级信息与关系

官方说明这一份有两种用法。

**成分级信息，七个字段：**

| 字段 | 含义 |
|---|---|
| creation date | 创建日期 |
| latest date | 最新日期 |
| updated date | 更新日期 |
| stars | star 数 |
| watchers | 关注者数 |
| is_a_fork | 是否是 fork |

**另一种用法是关系声明，只有一个字段：**

| 字段 | 含义 |
|---|---|
| related PURL | 相关的 PURL |

**这就是「fork 关系」在数据层的落点**——A 是 B 的 fork 这件事被显式记录下来。而这恰恰是消费端那个「候选排序」规则要处理的核心歧义（[上一篇](/2026/12/04/scanoss-fast-matching/)第七节）。

### 6.7 其余的元数据表

```
mined/attribution.csv
mined/copyrights.csv
mined/cryptography.csv
mined/licenses.csv
mined/quality.csv
mined/dependency.csv
```

**这些是「声明 + 提取」混合的**：

| 表 | 内容 |
|---|---|
| `attribution` | 归属声明（哪个厂商、哪个项目） |
| `copyrights` | 版权声明 |
| `licenses` | 许可证（声明的 + 从文件头里提取的） |
| `cryptography` | 用到的加密算法 |
| `quality` | 代码质量评分 |
| `dependency` | **声明的依赖关系**（从清单文件解析） |

`minr` 还能在**本地目录**上单独跑这几种挖掘：

| 选项 | 挖什么 |
|---|---|
| `-L` | 许可证 |
| `-C` | 版权 |
| `-Q` | 代码质量 |
| `-Y` | 加密算法 |

例如 `minr -L /home/johndoe/os-projects` 扫一个本地目录找许可证声明，输出按文件列出命中的算法与强度。

### 6.8 完整清单

| 路径 | 内容 | 形态 |
|---|---|---|
| `mined/url.csv` | 归档 MD5 + 成分元数据 + URL | CSV，8 字段 |
| `mined/file/00.csv`–`ff.csv` | 归档 MD5 + 文件 MD5 + 文件名 | CSV，3 字段 × 256 文件 |
| `mined/pivot.csv` | 文件 MD5 → 归档 MD5 | CSV，2 字段 |
| `mined/wfp/00.bin`–`ff.bin` | 指纹记录 | 二进制，21 字节/条 × 256 文件 |
| `mined/sources/*.mz` | 原始源码归档 | MZ，65536 个 |
| `mined/purl.csv` | 成分级信息 / PURL 关系 | CSV，7 字段或 1 字段 |
| `mined/dependency.csv` | 声明的依赖 | CSV |
| `mined/attribution.csv` 等 | 归属、版权、许可证、加密、质量 | CSV |
| `mined/version.json` | 月度/日版本 | JSON |

## 七、为什么所有东西都能拼接

回头看会发现一个模式：**CSV、`.bin`、`.mz` 三种格式都可以用简单拼接合并。**

这正是 `minr join` 存在的原因：

```
$ minr -f dir1/mined -t dir2/mined
```

「命令会把 `dir1/mined` 里所有的 `.csv`、`.bin` 和 `.mz` 文件拼接进 `dir2/mined`。拼接完成后 `dir1/mined` 里的文件会被删除。」

而且**拼接前会做完整性预校验**：

> 「`minr join` 还会对 `.bin` 和 `.mz` 做完整性预检（否则会报错并中止拼接）。」

**这是分布式挖矿的最后一环**。整个流程是：

```
N 台机器各挖一批组件
        ↓
各自产出 mined/ 目录
        ↓
minr join 拼接（带完整性校验）
        ↓
一个统一的 mined/
        ↓
minr -i 导入 LDB
```

**「可拼接」这条性质不是顺带做出来的，是让并行挖矿成为可能的前提。** 而完整性预校验是它的安全网——拼接的是二进制记录格式，**一处字节错位会让后面所有记录全部错位**，而且是静默的。

## 八、真实的知识库发行

上面说的是「自己造一个库」。SCANOSS 官方发的库是另一条路。

### 8.1 月度增量

- 知识库**每月发布一个版本**，版本号 `YY.MM`（26.01、26.02、26.03）。
- 每个月的更新包**只含变化部分**，不是全量快照。
- 更新包**自带一个导入脚本** `ldb-import.sh`——下载解压之后，在更新目录里跑它导入本地 LDB。

> ⚠️ **一个明确的警告**：官方文档写着「**中断的导入会损坏现有的 LDB**」。

### 8.2 下载脚本 `kb-download.sh`

这是私有化部署的标准入口，支持的模式：

| 模式 | 内容 |
|---|---|
| `full` | 完整知识库 |
| `update` | 月度增量 |
| `test` | 测试库（180 MB，验证用） |
| `sqlite` | SQLite 格式的快照 |
| `hfh` | 高精度指纹（HFP）快照 |
| `crypto_rulesets` | 加密规则集 |
| `crc64_full` / `crc64_update` | CRC64 线 |
| `duckdb` | DuckDB 文件 |

传输方式：**优先 `lftp`**（并行、可断点续传，默认 25 线程），不可用时回退到 `sftp`（需要 `sshpass`）。

**下载前会检查磁盘空间**——脚本先取到远端包的大小，磁盘不够就警告并要你确认。

### 8.3 一个有意思的取舍：传输压缩

下载脚本有个 `-C` 选项开启 SSH 传输压缩，文档明确说了它的适用条件：

> 「默认关闭。**在慢链路上有用。在快链路上它通常会拖慢传输**，因为 zlib 的 CPU 开销超过了它在稠密载荷（哈希、索引）上省下的带宽。」

**这和 LDB 内部用 zlib 压缩数据并不矛盾**——那两个 zlib 干的活不一样：

| | 对象 | 收益 |
|---|---|---|
| **存储层压缩** | 磁盘上的数据记录 | 省磁盘、省 IO |
| **传输层压缩** | 已经压缩/已经稠密的数据 | **多半是亏的** |

## 九、一个能自己跑通的完整例子

官方的 Docker 示例把整条链路串了起来——镜像里装着三个工具：`ldb`（存储）、`minr`（挖矿）、`scanoss`（扫描引擎）。

```bash
# 1. 构建镜像、起容器
docker build -t scanoss-stack .
docker run -d --name scanoss scanoss-stack sleep infinity

# 2. 建库：下载 → 提取指纹 → 版本文件 → 导入
docker exec scanoss minr -d scanoss,webhook,1.0,20200320,BSD-3-Clause,pkg:github/scanoss/webhook \
     -u https://github.com/scanoss/webhook/archive/1.0.tar.gz
docker exec scanoss minr -z mined
docker exec scanoss bash -c "echo '{\"monthly\":\"25.01\", \"daily\":\"25.01.12\"}' > mined/version.json"
docker exec scanoss minr -i mined/

# 3. 拿一份原始文件来扫
docker exec scanoss curl -sL https://github.com/scanoss/webhook/archive/1.0.tar.gz -o /tmp/test.tar.gz
docker exec scanoss tar -xzf /tmp/test.tar.gz -C /tmp

# 4. 原样扫 → 整文件匹配
docker exec scanoss scanoss /tmp/webhook-1.0/scanoss/github.py | jq
```

预期结果：

```json
{
  "github.py": [{
    "id": "file",
    "matched": "100%",
    "purl": ["pkg:github/scanoss/webhook"]
  }]
}
```

**改一个字节再扫**：

```bash
docker exec scanoss bash -c "echo '# modified by user' >> /tmp/webhook-1.0/scanoss/github.py"
docker exec scanoss scanoss /tmp/webhook-1.0/scanoss/github.py | jq
```

预期结果：

```json
{
  "github.py": [{
    "id": "snippet",
    "matched": "97%",
    "lines": "1-192",
    "oss_lines": "3-194",
    "purl": ["pkg:github/scanoss/webhook"]
  }]
}
```

**这两次扫描把整篇的核心故事闭环了**：

- 原样文件 → `id: "file"`，100%——走的是 `file` 表，一次 MD5 查询；
- 改一个字节 → `id: "snippet"`，97%，带行区间——走的是 `wfp` 表，展开指纹链表。

**同一份数据，两条完全不同的查询路径**，对应着两种不同的存储结构。

## 十、代价与边界

| 代价 | 说明 |
|---|---|
| **库是声明 + 提取的混合** | `url.csv` 里的元数据是**声明**的（上游说是 BSD-3-Clause），`wfp` 表里的指纹是**提取**的。两者可能对不上——上游改了许可证声明但没改代码，或者反之 |
| **下载阶段是网络瓶颈** | 一个组件一个发行包，几万个组件就是几万个下载 |
| **归档格式五花八门** | 得靠 tar / 7z / unrar / unzip / xz 一堆外部工具挨个试 |
| **行号只有 2 字节** | 超过 65535 行的文件，这层信息要放弃 |
| **指纹记录定长 21 字节** | 紧凑，但扩展字段要改格式 |
| **拼接是字节级的** | 一处错位后面全错位——所以要有完整性预校验 |
| **导入中断会损坏 LDB** | 官方明确警告；这是整包替换模式的固有风险 |
| **库的新鲜度取决于发布节奏** | 月度更新意味着「昨天刚发布的项目」查不到 |
| **造一个完整库代价极高** | 官方完整库 25 TB 起；自建通常只做测试库或自选组件 |

## 小结

知识库的生产线只有四步，但每一步的产物形态都不同：

**① URL 挖矿**把「一个发行包 + 一行元数据」变成 `mined/`：元数据进 CSV，源码进 `.mz` 归档。文件筛选挡掉了符号链接、超大文件和二进制内容。

**② 片段挖矿**从 `.mz` 里提指纹，产出 WFP 文件——**和消费端用的是同一套算法**。

**③ `version.json`** 给整批数据打上时间坐标（月度 + 日两个粒度）。

**④ 导入**把它写进 LDB 的四张表。

`mined/` 里每种文件对应一件具体的事：`url.csv` 是成分登记（第一个字段是归档 MD5，支撑整包匹配），`file/` 是文件清单，`pivot.csv` 是文件→归档的反向关系（**片段匹配走的就是这个方向**），`wfp/*.bin` 是**定长 21 字节的指纹记录**（3 字节指纹分片信息 + 16 字节二进制 MD5 + 2 字节行号），`sources/*.mz` 是原始源码，`purl.csv` 记着 star 数和 **fork 关系**。

**所有格式都可拼接**——这不是巧合，是让「多台机器并行挖矿、最后合并」成立的前提，也是需要完整性预校验的原因。

**真实发行走的是月度增量**：`kb-download.sh` 下载，`ldb-import.sh` 导入，中断的导入会损坏现有的库。

而那个 Docker 例子把整条链闭环了：**原样扫 → `file` 表 → 100% 整文件匹配；改一个字节 → `wfp` 表 → 97% 片段匹配带行区间。** 同一份数据，两条查询路径。

到这里，SCANOSS 的**内部**走完了：**[摘要算法](/2026/12/04/scanoss-fingerprint-summary/)**（指纹怎么来）、**[快速比对算法](/2026/12/04/scanoss-fast-matching/)**（指纹怎么变成成分）、**[存储实现](/2026/12/04/scanoss-ldb-storage/)**（成分存在哪）、**本篇**（库怎么造）。更上一层的产品视角在[工具介绍](/2026/12/04/scanoss-tool-overview/)，算法原理在[Winnowing 算法](/2026/12/04/winnowing-algorithm/)。

往外还有几篇把这条链路上别的地方补上：**[成分解析](/2026/12/04/scanoss-decoration/)**（一个 MD5 怎么变成一个带许可证和漏洞的成分）、**[输出侧](/2026/12/04/scanoss-sbom-output/)**（结果怎么变成一份能用的 SBOM）、**[目录级匹配](/2026/12/04/scanoss-hfh-matching/)**（不靠单文件，靠文件夹指纹认出整个项目）、**[高精度片段匹配](/2026/12/04/scanoss-hpsm/)**（位置精确到行的第二条指纹路线）。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 四个阶段的命令与产物、URL 挖矿与片段挖矿的定义、`version.json` 的格式与作用、导入步骤、`mined/` 各文件的字段与样例、指纹记录的 21 字节定长布局、`.mz` 与 `.bin` 可拼接、`minr join` 的行为与完整性预校验、本地挖掘选项（-L/-C/-Q/-Y）、系统依赖、外部工具列表 | [scanoss/minr README](https://github.com/scanoss/minr) |
| 文件筛选的四条标准（元数据、扩展名忽略、大小上限、头部内容） | 同上 |
| 端到端 Docker 例子（原样扫 → `file` 100%；改一个字节 → `snippet` 97%，带行区间） | [SCANOSS 文档 · KB Docker example](https://docs.scanoss.com/en/latest/installation/on-prem/local-kb-docker-example) |
| 导入后的扫描输出（`id` / `matched` / `lines` / `oss_lines` / `purl`） | [SCANOSS 文档 · Scanning Against the LDB Knowledge Base](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/validating-setup/scanning-ldb) |
| 月度更新节奏、增量包自带 `ldb-import.sh`、「中断的导入会损坏现有 LDB」的警告 | [SCANOSS 文档 · KB update guide](https://docs.scanoss.com/en/latest/installation/on-prem/kb-update-guide) |
| 下载脚本的各模式（full / update / test / sqlite / hfh / crypto_rulesets / crc64 / duckdb）、lftp 并行与 sftp 回退、磁盘空间预检、传输压缩的取舍 | [scanoss/on-premise 的 `install/kb-download.sh`](https://github.com/scanoss/on-premise/blob/main/install/kb-download.sh) 与 [SCANOSS 文档 · Install Knowledge Base](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/install-knowledge-base) |
| 知识库表结构（purl / url / file / wfp）与 LDB 的目录布局 | [scanoss/ldb README](https://github.com/scanoss/ldb) 与 [scanoss/minr README](https://github.com/scanoss/minr) |
| 完整库 25 TB、crc64 库约 7.2 TB、每月约 400 GB 更新、测试库 180 MB | [SCANOSS 文档 · Hardware requirements](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/hardware-requirements) 与 [Install Knowledge Base](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/install-knowledge-base) |
| 指纹算法（挖矿侧与消费端共用）与消费端的比对、存储实现 | [本系列前三篇](/2026/12/04/scanoss-fingerprint-summary/)、[/2026/12/04/scanoss-fast-matching/](/2026/12/04/scanoss-fast-matching/)、[/2026/12/04/scanoss-ldb-storage/](/2026/12/04/scanoss-ldb-storage/) |
