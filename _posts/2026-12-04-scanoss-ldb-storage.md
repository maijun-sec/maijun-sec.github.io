---
layout: article
title: "SCANOSS 的数据库存储实现：LDB 怎么把一次指纹查询变成常数时间"
date: 2026-12-04 17:05:00 +0800
tags: [知识库, 存储引擎, 数据库实现]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前两篇讲了指纹怎么生成、指纹怎么变成成分。这一篇讲**这两件事最终踩在什么上面**——SCANOSS 自研的存储引擎 **LDB**（Linked-list database）。
>
> LDB 的自我描述是：一个**无头**的数据库管理系统，专为**单键、只读**、**海量数据**设计，数据**用链表组织**，内存与磁盘占用小、系统调用次数少。
>
> 本篇的重点是**磁盘布局**——从源码读出来的确切结构：**表 = 一个目录，扇区 = 一个文件（按键的第一个字节命名，每表 256 个），扇区文件头部是一张 80 MiB 的直接寻址表，表项是 40 位指针，指向一条由节点组成的链表**。而**键就是 32 位的 CRC32C 指纹**——这是整条链路快的根本原因。
>
> 后半篇讲更新机制（`.tmp` 扇区 → 改名成 `.ldb` 的非打断式批量替换）、数据整理（collate）、版本线的强耦合，以及这套设计付出的代价。

<!--more-->

## 一、为什么不写一个通用数据库

先讲清楚设计动机，否则后面的结构会显得莫名其妙。

知识库的访问模式**极其特殊**，只有一个：

> **给一个 32 位整数，取回挂在它下面的一串记录。**

没有范围查询、没有多键组合、没有排序扫描、没有事务、没有并发写。

而知识库的规模是**几十 TB**（官方给完整知识库的硬件要求是 25 TB 起步的 SSD、128 GB 内存、32 核；另一条 crc64 线上的库目前约 7.2 TB）。

用通用数据库（MySQL、PostgreSQL、SQLite）做这件事，意味着：

- 要建索引，而索引**要占空间**（几十 TB 的库上，索引往往和数据本身一个量级）；
- 要处理写事务，而知识库**几乎不需要写**；
- 要处理并发、锁、崩溃恢复——而知识库是**只读**的。

于是 SCANOSS 决定：**把数据库写成一个只做这一件事的东西。**

## 二、LDB 的特征表

LDB（[scanoss/ldb](https://github.com/scanoss/ldb)，GPL-2.0）自己的 README 里列了一份特征表，逐条对上上面的动机：

| 特征 | 对应解决什么 |
|---|---|
| **单一、固定长度、数值型键（32 位）** | 键就是指纹，直接寻址，不需要字符串比较 |
| 单字段记录 | 每个键下挂的记录形态统一 |
| **无索引（直接映射）** | 用一张直接寻址表代替索引树，省掉索引空间 |
| 表可定义定长或变长记录 | 不同表的记录形态不同（有的定长、有的变长） |
| **只读** | 查询路径不需要并发写与事务 |
| **更新是单线程、不打断的批量操作** | 整包替换，不是在线改 |
| **zlib 压缩** | 几十 TB 的库，压缩比直接换算成磁盘与 IO |
| **记录用链表组织** | 一个键天然对应多个值，链表是最省内存的表达 |
| 提供 C 库 | 引擎直接链接 |
| **LDB shell** | 也能和其他语言交互 |

源码里的关键常量（`src/ldb/definitions.h`）：

```c
#define LDB_KEY_LN 4      // 主 LDB 键：32 位
#define LDB_PTR_LN 5      // 节点指针：40 位
#define LDB_MAP_SIZE (256 * 256 * 256 * 5)  // 扇区表大小
#define LDB_MAX_RECORDS 500000   // 每条链表的最大记录数
#define LDB_MAX_NODE_DATA_LN (4 * 1048576)  // 单条数据记录最大 4 MB
#define LDB_MAX_NODE_LN ((256 * 256 * 18) - 1)
#define MD5_LEN 16
```

**`LDB_KEY_LN 4` 是整篇最重要的一行**：主键就是 4 字节。而指纹就是 32 位的 CRC32C。**键和指纹是同一个东西**——这不是巧合，是设计。

## 三、磁盘布局

这一节是从源码读出来的确切结构。

### 3.1 三层：表 → 扇区 → 节点

```mermaid
graph TD
    A["表 table<br/>= 一个目录<br/>{db}/{table}/"] --> B["扇区 sector<br/>= 一个文件<br/>%02x.ldb（256 个）"]
    B --> C["直接寻址表 map<br/>文件头部 80 MiB<br/>256³ 项 × 5 字节"]
    C --> D["链表 list<br/>节点 LN(5) + NN(5) + TS(2/4) + 记录"]
```

**第一层：表 = 一个目录。** 路径形如 `{ldb_root}/{db}/{table}/`。表本身有元数据（`src/ldb/types.h` 里的 `struct ldb_table`）：键长、记录长度、扇区总长度的保留位（2 或 4 字节）、是否临时扇区、CSV 里的二进制键个数、以及「是不是 MZ 格式」「是否加密」这类定义标志。

**第二层：扇区 = 一个文件。** 文件名由**键的第一个字节**决定：

```c
sprintf(sector_ldb, "%s/%s/%s/%02x.ldb", ldb_root, table.db, table.table, key[0]);
sprintf(sector_tmp, "%s/%s/%s/%02x.tmp", ldb_root, table.db, table.table, key[0]);
```

**一张表有 256 个扇区文件**——因为 32 位键的第一个字节有 256 种取值。**这个划分是纯粹的机械切分，不看数据分布**：键空间被均匀切成 256 份。

**第三层：节点与记录。** 扇区文件里，map 之后是若干节点，每个节点里是若干记录。

### 3.2 那张 80 MiB 的直接寻址表

这是 LDB 最核心的结构。

扇区文件**以这张 map 开头**——`ldb_create_sector` 写入 `LDB_MAP_SIZE` 个零字节：

```c
void ldb_create_sector(char *sector_path)
{
	uint8_t *ldb_empty_map = calloc(LDB_MAP_SIZE, 1);
	FILE *ldb_map = fopen(sector_path, "w");
	...
	fwrite(ldb_empty_map, LDB_MAP_SIZE, 1, ldb_map);
	...
}
```

`LDB_MAP_SIZE = 256 × 256 × 256 × 5` = **83,886,080 字节 = 80 MiB**。

**这张表的槽位由键的后三个字节决定。** 源码里的 `ldb_map_pointer_pos`（在 `src/pointer.c`）：

```c
uint64_t ldb_map_pointer_pos(uint8_t *key)
{
	uint64_t out = 0;
	uint8_t *k = (uint8_t *) &out;
	k[0]=key[3];
	k[1]=key[2];
	k[2]=key[1];
	return out * LDB_PTR_LN;
}
```

注释说得很清楚：「**用键的最后 3 个字节求 map 位置，因为扇区名里含的是第一个字节**」。

于是：

- 键的**第一个字节** → 选哪个扇区文件（256 选 1）；
- 键的**后三个字节** → 24 位索引，落到这张 80 MiB 的表里的一个槽位；
- 每个槽位 **5 字节**，存一个 **40 位指针**。

**这就是 README 里「No indexing: Mapping」的确切含义**：不是索引树，是**直接寻址**。没有 B 树、没有哈希桶、没有比较——**算一次偏移，seek 一次，读 5 个字节**。

### 3.3 指针指向链表

map 槽位里的 40 位指针，指向的是**链表最后一个节点**。链表由节点组成，每个节点的头部是：

| 字段 | 长度 | 含义 |
|---|---|---|
| **LN** | 5 字节 | 链表最后一个节点的指针（供 O(1) 追加） |
| **NN** | 5 字节 | 下一个节点的指针（0 表示链表结束） |
| **TS** | 2 或 4 字节 | 节点长度：定长记录时是**记录条数**，变长时是**字节数** |
| — | — | 记录数据 |

源码里的注释解释了这套指针的设计：

> 「LN: A new list starts with a pointer to the last node (which is itself after LN(5))」
> 「NN: Node starts with a zeroed "next" pointer, since it will be the last in the list」

所以**追加一条记录**是 O(1)：从 map 拿到链表尾节点指针，直接在文件末尾追加一个新节点，改一下前驱的 NN 和链表头的 LN——**不需要遍历链表**。

### 3.4 记录

记录可以是**定长**（表定义了 `rec_ln`）或**变长**（`rec_ln = 0`）。

上限：单条数据记录最大 **4 MB**（`LDB_MAX_NODE_DATA_LN`），一个节点最大 **1,179,647** 字节，一条链表最多 **500,000** 条记录。

**超出 4 字节的键**怎么处理？源码里 `subkey_ln = table.key_ln - LDB_KEY_LN`——**多出来的键部分存在数据记录里**。这正好对应 README 那句「更大的键也支持，把超出的数据键存在数据记录中」。

## 四、一次查询的完整路径

把前面三节拼起来，一个指纹查询是这样完成的：

```mermaid
graph TD
    A["指纹 key（4 字节 CRC32C）"] --> B["key[0] → 扇区文件<br/>%02x.ldb"]
    B --> C["key[1..3] → map 槽位偏移<br/>index × 5 字节"]
    C --> D["seek + 读 5 字节<br/>得到链表尾指针"]
    D --> E["沿 NN 逐节点遍历<br/>读 TS 定长度"]
    E --> F["取出记录"]
```

**全程没有一次比较，没有一次哈希，没有一次索引下降。**

对比一下通用数据库的做法：同样的查询要经过 B+ 树的若干层下降、若干次键比较、可能的页分裂处理、缓冲池管理。**LDB 把这些全部换成了「算偏移 + seek」。**

代价是**空间换时间**：那张 80 MiB 的 map 是纯粹的冗余——每个表每个扇区都要有一张，哪怕里面大部分槽位是空的。这是**用磁盘换掉了 CPU 和指针跳转**。

### 4.1 完整性自检

源码里到处都有同一类检查：

```c
if (new_node < LDB_MAP_SIZE) {
	fprintf(stderr, "\n=== DATA CORRUPTION ON MAP UPDATE ===\n");
	fprintf(stderr, "Error: E054 - Invalid node pointer\n");
	...
}
```

**逻辑很直白**：节点都排在 map 之后，所以节点指针**必须 ≥ `LDB_MAP_SIZE`**。小于这个值就说明 map 被写坏了或者文件被截断了——报错并拒绝继续。

对应的文件合法性判据在调试输出里写得很直白：

> `File valid: file_size >= LDB_MAP_SIZE ? "yes" : "NO - CORRUPTED"`

**这个设计值得单独说一句**：数据库在**每次写入**时都检查自己有没有被破坏，而不是等到查询出错才发现。上一条提到的「版本错配在启动期被拒绝」是同一个思路——**能早检出的，不要留到运行期变成诡异结果。**

## 五、更新：`.tmp` → `.ldb`

知识库不是一次建好就永远不变的——上游每天都有新项目、新版本。

但 LDB 是**只读**的。那怎么更新？

答案是**整包替换**：

```c
sprintf(sector_ldb, "%s/%s/%s/%02x.ldb", ...);
sprintf(sector_tmp,  "%s/%s/%s/%02x.tmp", ...);
```

写入全部落到 `.tmp` 扇区，**全部写完之后再改名成 `.ldb`**。源码里 `ldb_sector_erase` / 扇区更新的逻辑就是「把 `.tmp` 移成 `.ldb`」。

这个模式的好处：

- **查询侧完全不受影响**——查询只读 `.ldb`，更新期间的 `.tmp` 对它不可见；
- **不需要事务**——「要么是旧版本，要么是新版本」，没有中间态；
- **失败是安全的**——`.tmp` 写到一半断电，`.ldb` 还是完整的旧版本，只是这次更新白做了。

代价是**每次更新都要重写受影响的扇区**，而不是原地改几行。对一个 25 TB 的库来说，月度增量更新必须只重写变化的部分——这就是知识库更新包里只含变化内容的原因。

### 5.1 collate：数据整理

写入之后有一道整理工序：`collate`。

```
collate DBNAME/TABLENAME max LENGTH
    Collates all lists in a table, removing duplicates and records greater than LENGTH bytes
```

它做两件事：

1. **去重**——同一个键下重复的记录删掉；
2. **裁剪**——超过指定长度的记录删掉。

导入时也有对应的参数：`MAX_RECORD`（默认 2048 字节）——「超过这个大小的 CSV 记录被跳过并计数记录日志，而不是像以前那样对整行 CSV 用 1 KB 的固定上限」。还有 `MAX_RAM_PERCENT`（默认 50）限制整理阶段的内存占用，以及 `THREADS`（默认系统可用线程数的一半）控制导入并行度。

**去重这件事在 SCANOSS 语境下特别重要**：同一个文件被多个组件包含是常态（fork、vendor、依赖），`wfp` 表里同一个指纹→MD5 的组合会出现很多次。**去重直接决定了链表长度和最终库的体积。**

### 5.2 压缩

LDB 用 **zlib** 压缩数据记录。

这是纯赚的：知识库里存的是哈希和指针，**压缩率极高**（哈希是近似随机的十六进制/二进制，压缩不了太多；但链表结构里大量重复的结构字段能压掉）。而几十 TB 的库，压缩比直接换算成**磁盘占用**和**IO 带宽**。

**注意一个反直觉的点**：zlib 压缩是 CPU 密集的。知识库下载脚本里有个 `-C` 选项专门控制 SSH 传输压缩，文档明确写了它的取舍：

> 「默认关闭。在快链路上它通常**拖慢**传输，因为 zlib 的 CPU 开销超过了它在稠密载荷（哈希、索引）上省下的带宽。」

**压缩在存储层是赚的，在传输层可能是亏的**——取决于链路速度。这个选项就是让你自己按环境选。

## 六、知识库有哪几张表

表结构由挖掘工具 `minr` 决定，它要求预建这些目录：

```bash
sudo mkdir -p /var/lib/ldb/oss/{purl,url,file,wfp}
```

四张表，**它们正好对应四种访问模式**：

| 表 | 键 | 值 | 支撑什么 |
|---|---|---|---|
| **`file`** | 文件的 MD5 | 成分信息 | 整文件匹配（`id: file`）：一次查询 |
| **`wfp`** | 32 位指纹 | 该指纹关联的文件清单（链表） | 片段匹配（`id: snippet`）：一次查询拿链表 |
| `url` | 上游地址的哈希 | 归档信息 | 归档级信息：把命中的文件挂到上游发行物上 |
| `purl` | PURL | 组件级信息与版本关系 | 报告里的成分、版本、发布日期 |

**`file` 和 `wfp` 这一对是核心**——它们和上一篇讲的两种匹配路径（`id: file` 与 `id: snippet`）一一对应。

另外还有几张元数据表：`attribution`、`copyrights`、`licenses`、`cryptography`、`quality`、`dependency`。它们是**成分级**的属性，挂在 `url` / `purl` 上，不参与指纹匹配。

**表数量的含义**：完整知识库要 25 TB，而单张表的 map 就要 256 × 80 MiB ≈ 20 GB。**数据量比表结构大三个数量级**——这正是「为一种访问模式定制」换来的空间效率。

## 七、版本线：LDB 与引擎必须一起升

这一条很容易踩坑，官方专门有说明。

LDB 和扫描引擎是**两条平行的发布线**，必须配套升级：

| 线 | LDB | 引擎 |
|---|---| --- |
| 传统线 | 4.x | 5.x（如 `v5.5.1`） |
| CRC64 线 | 5.x | 6.x 及以后（如 `v6.0.0-crc64`） |

CRC64 线的 tag 带**强制的 `-crc64` 后缀**。两边的划分同时覆盖**磁盘表布局**和**库 API**——6.0.0-crc64 之前的引擎**读不了** LDB 5.x-crc64 建出来的表，也链接不上它的库 API。

但有一条容易搞混：**这个划分不决定表用哪个哈希**。也就是说，**CRC64 线上的部署照样可以跑 MD5 哈希的表**。

**失败模式选得很好**：引擎启动时**比较它编译时绑定的 LDB 版本与运行时实际的 LDB 版本**，不一致就**拒绝启动**。

> 「不一致就拒绝启动，而不是让它在后面以不可预测的方式失败。」

排查时三个地方都能查：`ldb -v`、`scanoss -v`、以及 JSON 输出里的 `server.version` 字段。

## 八、部署形态

托管形态下是**负载均衡器 + 多个引擎节点 + 共享的知识库**：

```mermaid
graph TD;
    A["扫描请求"] --> B["负载均衡器"];
    B --> C["引擎节点 1"];
    B --> D["引擎节点 2"];
    C --> E["知识库<br/>（LDB，只读）"];
    D --> E;
```

节点冗余掉一个不影响服务，加节点可以水平扩容。

**知识库只读这一条让这件事变得简单**：所有节点读同一份数据，不需要协调、不需要复制、不需要选主。

私有化部署的官方硬件要求：

| | 完整知识库 | crc64 知识库 | 测试知识库 |
|---|---|---|---|
| CPU | 8 核起，32 核推荐 | 16–20 线程 | 8 核起 |
| 内存 | 32 GB 起，128 GB 推荐 | 64 GB | 16 GB 起 |
| 磁盘 | **25 TB SSD** 起，27 TB 推荐 | **7.2 TB SSD** + 每月约 400 GB | 700 GB 起 |

**大部分内存用作知识库的页缓存**，所以内存越大扫描越快。

## 九、代价与边界

| 设计 | 换来什么 | 付出什么 |
|---|---|---|
| 32 位数值键 | 寻址是常数时间 | 键空间固定；更宽的键要把溢出部分塞进记录 |
| 80 MiB 直接寻址表 | 没有索引树、没有比较 | **纯冗余空间**；每个表每个扇区都要一张 |
| 链表组织 | 一个键对应多个值最省内存 | 遍历是逐节点跳转，不是顺序读 |
| 只读 + 整包替换 | 查询路径极简，无并发写与事务 | 更新要重写受影响的扇区，不是原地改 |
| zlib 压缩 | 磁盘和 IO 直接受益 | CPU 开销；**在快链路上传输反而更慢** |
| LDB 自研 | 精确匹配访问模式，最小占用 | 生态小、工具链薄、版本线要手工配对 |
| 256 个扇区 | 机械切分，文件名即分区 | 分布不均时某些扇区远大于其他 |

**规模本身就是代价。** 25 TB 不是工程没做好，是「把一切都建成一张扁平的单键查找表」这个选择的必然结果——换来常数时间寻址，付出磁盘和一次全量导入。

## 小结

LDB 是**为一种访问模式定制的数据库**。它的全部设计都可以从「键是 32 位指纹、只读、几十 TB」这三个约束推出来：

**磁盘布局是三层的**：表 = 目录，扇区 = 按 `key[0]` 命名的文件（256 个/表），扇区内先是一张 **80 MiB 的直接寻址表**（`256³` 槽 × 5 字节），槽位由 `key[1..3]` 决定，存 40 位指针指向链表；链表由节点组成，节点头是 **LN(5) + NN(5) + TS(2/4)**。

**一次查询没有比较、没有哈希、没有索引下降**——算偏移、seek、读 5 字节。代价是那张 map 的纯冗余空间。

**键就是指纹**（`LDB_KEY_LN = 4`），这是整条链路快的根本原因；也是为什么摘要算法必须用 32 位的 CRC32C 而不能换 SHA-256。

**更新是 `.tmp` → `.ldb` 的整包替换**：查询侧零影响，不需要事务，断电也安全。

**版本线必须配套升级**，错配在启动期就被拒绝启动。

最后是这篇最想留下的一句：**LDB 的每一个决定都能追溯到某个上游约束**——32 位键来自指纹宽度，80 MiB 的 map 来自「不要索引树」，只读来自「知识库基本不变」，整包替换来自「查询不能被打断」。

往下是[知识库是怎么从爬数据造出来的](/2026/12/04/scanoss-kb-generation/)——上面这些表里的每一行，都是从一个开源项目的下载包开始，一步步挖出来的。

存下来的东西最终要变成一份能交出去的清单：[成分解析](/2026/12/04/scanoss-decoration/)讲的是一个 MD5 怎么变成一个带许可证和漏洞的成分，[输出侧](/2026/12/04/scanoss-sbom-output/)讲的是结果怎么变成一份能用的 SBOM。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| LDB 的定位（无头、单键只读、用链表组织、内存磁盘占用小、系统调用少）、特征表（32 位数值键、无索引映射、定长/变长记录、只读、单线程批量更新、zlib 压缩、C 库、shell）、命令用法与导入参数（`MAX_RECORD`、`MAX_RAM_PERCENT`、`THREADS` 等） | [scanoss/ldb README](https://github.com/scanoss/ldb) |
| `LDB_KEY_LN 4`、`LDB_PTR_LN 5`、`LDB_MAP_SIZE = 256×256×256×5`、`LDB_MAX_RECORDS 500000`、`LDB_MAX_NODE_DATA_LN` 4 MB、`LDB_MAX_NODE_LN`、`MD5_LEN 16` | [scanoss/ldb 的 `src/ldb/definitions.h`](https://github.com/scanoss/ldb/blob/master/src/ldb/definitions.h) |
| 表结构（键长、记录长度、`ts_ln`、临时扇区标志、键个数、MZ/加密标志）与记录集结构（`subkey_ln = key_ln - 4`、节点指针、扇区总长度保留位） | [scanoss/ldb 的 `src/ldb/types.h`](https://github.com/scanoss/ldb/blob/master/src/ldb/types.h) |
| 扇区文件名由 `key[0]` 决定（`%02x.ldb` / `%02x.tmp`）、扇区创建时写入 `LDB_MAP_SIZE` 的空表、扇区加载与擦除 | [scanoss/ldb 的 `src/sector.c`](https://github.com/scanoss/ldb/blob/master/src/sector.c) |
| map 槽位由键的后 3 字节决定（`ldb_map_pointer_pos`）、40 位指针读写、链表摘除 | [scanoss/ldb 的 `src/pointer.c`](https://github.com/scanoss/ldb/blob/master/src/pointer.c) |
| 节点布局（LN / NN / TS）、追加时在文件末尾新建节点、完整性检查（指针小于 `LDB_MAP_SIZE` 即判定损坏）、文件合法性判据 | [scanoss/ldb 的 `src/node.c`](https://github.com/scanoss/ldb/blob/master/src/node.c) |
| 知识库表结构（purl / url / file / wfp）、由 minr 增量构建、月度 YY.MM 版本 | [scanoss/minr README](https://github.com/scanoss/minr) 与 [SCANOSS 文档 · KB update guide](https://docs.scanoss.com/en/latest/installation/on-prem/kb-update-guide) |
| LDB 与引擎的版本线配对（4.x/5.x 与 5.x/6.x）、`-crc64` 后缀、启动期版本校验拒绝启动、CRC64 线与哈希宽度的关系、负载均衡与共享知识库 | [SCANOSS 文档 · SCANOSS LDB](https://docs.scanoss.com/en/latest/core/scanoss-ldb) |
| 私有化硬件要求（25 TB / 32 核 / 128 GB；crc64 约 7.2 TB；测试库 700 GB） | [SCANOSS 文档 · Hardware requirements](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/hardware-requirements) |
| 知识库下载脚本的传输压缩取舍（快链路上 zlib 反而更慢）、SFTP/lftp、磁盘空间预检 | [scanoss/on-premise 的 `install/kb-download.sh`](https://github.com/scanoss/on-premise/blob/main/install/kb-download.sh) 与 [SCANOSS 文档 · Install Knowledge Base](https://docs.scanoss.com/en/latest/installation/on-prem/deployment-guide/install-knowledge-base) |
| 摘要算法与比对算法 | [本系列前两篇](/2026/12/04/scanoss-fingerprint-summary/) 与[/2026/12/04/scanoss-fast-matching/) |
