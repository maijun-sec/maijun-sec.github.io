---
layout: article
title: "Dependency-Track v5 的单一数据面：砍掉三种数据库支持，换来了什么"
date: 2026-07-16 09:20:00 +0800
tags: [SBOM, 架构设计, 数据治理]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：Dependency-Track v4 的关键状态散在四个地方：数据库、进程内的内存队列、本地磁盘上的 Lucene 索引，以及一层「数据库随便选都行」的抽象。v5 把前三样收进 PostgreSQL，把第四样扔掉。官方给这次收敛起的名字是 **a single data plane on PostgreSQL**。
>
> 这篇讲它的动机、做法，以及明码标价的代价：一个直接消失的能力（模糊匹配）、一条被折叠掉的迁移历史、一批落到你手上的数据库调参，以及一件官方文档始终没写清楚的事——**v5 的搜索到底怎么实现**。最后那件事我会给出一套可复现的验证方法，而不只是说一句「文档没写」。
>
> 这是 v5 系列的五篇之一。整体背景、升级须知见[概览篇](/2026/07/02/dependency-track-v5-overview/)。

<!--more-->

## 一、问题：状态散在四个地方

v4 的形态，官方一句话说完了：

> v4 ran as a single API server that owned an in-memory queue and a local Lucene index, on a database of the operator's choice.

这句话里有四个东西：**单个 API server 进程**、**进程内的内存队列**、**本地磁盘上的 Lucene 索引**、**一个由运维自选的数据库**。

接下来这句是这套形态的自我评价：

> That shape suited small deployments but constrained anyone who needed high availability, predictable resource usage, or recovery from partial failures.

「适合小部署，但会卡住那些需要高可用、资源占用可预测、或者要从局部失败里恢复的人。」三条约束，条条指向同一个根因：**状态不住在数据库里**。

把它拆开看，v4 有三个具体的问题。

**第一，队列和索引都在进程内，进程一死就没了。** 内存队列意味着正在处理的 BOM 解析、漏洞分析、通知投递，在 API server 重启的那一刻全部蒸发。Lucene 索引更糟一点——它是一个磁盘目录，官方文档明确点名了它的两类失败模式：

> The on-disk `~/.dependency-track/index` directory disappears, along with the index-corruption and disk-space failure modes that came with it.

索引会损坏、会撑爆磁盘。更关键的是，**每个节点各有一份索引**——这跟「多个 Web 节点共享同一份状态」这件事在结构上就是冲突的。

**第二，数据库可以随便选，是有代价的。** 为了同时支持 H2、MySQL、Microsoft SQL Server 和 PostgreSQL，一堆 PostgreSQL 特有的能力用不上，约束也只能留在应用代码里：

> The schema tightens constraints that v4 deferred to app code under the multi-database abstraction. Stricter constraints catch bad data at the persistence layer rather than letting it propagate silently.

坏数据在应用代码这一层被放过，就只能等它往下游扩散才被发现——而到了下游，往往已经没法回溯是哪一步写进去的。

**第三，指标是「时点计数器」，每小时重算一遍。** v4 每个活跃项目、每个组件每小时重算一次；没有变化就不插新行，把已有行的 `LAST_OCCURRENCE` 往前推。这在 MVCC 下每天制造大量死元组，而且表没有保留期，会无限膨胀。指标的具体形态第五篇再展开，这里只记一件事：**它也是这次收敛的目标之一**。

所以「状态散在四个地方」这个说法里，真正散的是三个：**内存队列、磁盘索引、Java 里的重算循环**。第四个（数据库抽象）不是「散」，是「挡路」。

## 二、约束：四条不能违反的线

在动手之前，先把「什么不能破」列出来。这几条不是我编的约束，前两条官方文档直接写了，第三条是我加的——而它恰好是被违反得最厉害的一条。

**线一：Web 节点和 worker 节点必须能独立横向扩展。**

> Web and worker nodes now scale independently, and background work distributes through PostgreSQL-backed queues instead of an in-memory pool.

注意这里有个隐含前提：**「共享」状态必须放在所有节点都能到达的地方**。对 v4 来说那是内存队列和本地索引，天然做不到。

**线二：崩溃后要能恢复，而且资源占用要可预测。**

> v5 removes v4's in-process single point of failure (the in-memory queue and local index).

「可预测」这半句容易被跳过，但它有很具体的含义：v4 的资源占用取决于 Lucene 索引在磁盘上长到多大、以及内存队列积了多少条。v5 要让占用变成**由数据库规模和配置决定**，而不是由运行了多久决定。

**线三：收敛不能以砍掉能力为代价。**

这条是我加的。理由很简单：砍掉一种数据库支持是架构决策，砍掉「成分没有 CPE 时还能模糊匹配」是**能力损失**，两者不在一个量级。官方自己也把后者单列在「What this breaks」里，而不是混在架构变更里一笔带过。后面第四节会看到这条线被切掉了一块。

**线四：运行时依赖集必须保持全 OSS。**

这条是 ADR-020 里冒出来的，也是最容易被忽略的一条——它把一个许可证问题直接变成了一次架构决策：

> The project requires its full runtime dependency set to remain OSS, so staying on Liquibase past 4.x is not a viable long-term path.

原因是 Liquibase 5.0 换了非 OSS 许可，且 4.x 线的支持窗口不明。换句话说，**迁移工具从 Liquibase 换成 Flyway，不是技术选型，是许可证倒逼**。ADR-020 把这一点写在最前面，因为它决定了后面所有事的基调：这个项目不打算背着非 OSS 的运行时依赖往前走。

## 三、做法：把两个独立进程搬进数据库

### 3.1 只支持 PostgreSQL 14+

> v5 commits to PostgreSQL and drops H2, MySQL, and Microsoft SQL Server.

版本下限写在数据库配置页的第一段：

> The lowest supported version is 14. Prefer the newest available version.

不是「14 及以上随便挑」，是「**越新越好**」——文档明确让运维优先用最新版本。

扩展也收紧了。v5 **强制要求** `pg_trgm`：

> Dependency-Track **requires** the following PostgreSQL [extensions]. When choosing a hosting solution, verify it supports them.
>
> * `pg_trgm`: *Support for similarity of text using trigram matching*

并且给出了扩展准入的两条硬规则：

> Dependency-Track limits extension usage to those that:
>
> 1. Ship with PostgreSQL out-of-the-box
> 2. Are trusted by default

这两条规则是后面第五节的关键——它们解释了为什么 `pg_trgm` 是唯一的硬证据，而别的可能性都排掉了。

好消息是启用扩展不用手工做：

> Dependency-Track executes the necessary `CREATE EXTENSION IF NOT EXISTS` statements during schema migration. You do not need to enable extensions manually.

### 3.2 搜索：直接打 PostgreSQL

> **Search** runs directly against PostgreSQL. The on-disk `~/.dependency-track/index` directory disappears, along with the index-corruption and disk-space failure modes that came with it. Lucene's fuzzy matching disappears with it.

这段话做了三件事：换掉查询引擎、去掉索引目录、**顺带去掉一类失败模式**。

第三件是最容易被忽略的收益。Lucene 索引目录是个需要运维知识、需要磁盘监控、会在半夜把进程写挂的东西；直接打数据库，这些问题跟着索引一起消失了。

但这段话**只说了结果，没说做法**。v5 的搜索具体用什么查询方式（`ILIKE`？全文检索？trigram 相似度排序？），官方文档一个字都没提。第五节专门处理这件事。

### 3.3 缓存：UNLOGGED 表 + 强制 TTL

> **Cache** still lives in PostgreSQL, but in `UNLOGGED` tables: no write-ahead log overhead, non-durable by design. v4 stored cache rows in normal tables and bounded them only through recurring cleanup tasks. v5 enforces per-cache TTLs.

三句话里有两个关键词值得展开。

**UNLOGGED** 意味着写这些表不产生 WAL——缓存丢了可以从上游重新拉，所以「非持久」不是缺陷而是设计。v4 把缓存放在普通表里，代价是每次写都要走 WAL；v5 把这部分开销砍掉了。

**per-cache TTL** 是 v4 没有的。v4 的缓存「只靠定期清理任务来限制体积」——也就是说，一个没人清理的部署里缓存会一直涨。v5 改成每个具名缓存各有一个 TTL 属性：

> Each named cache has its own TTL property of the form `dt.cache."<name>".ttl-ms`.

缓存落在哪张表，缓存配置页写得很清楚：

> The `database` provider stores cache entries in the `CACHE_ENTRY` table on a configured data source. This is the only built-in provider.

这里有个细节值得记住：**「UNLOGGED」和「`CACHE_ENTRY`」这两个信息来自两页不同的地方，而没有任何一页把它们绑在一起。** 缓存页全文没有出现 "UNLOGGED"，changes-in-v5 那一节也没有点名表名。要写「缓存落在 UNLOGGED 的 `CACHE_ENTRY` 表里」，得跨两页拼。

缓存设计里最见功力的一处，是条目里存了 `ETag` 和 `Last-Modified`：

> Entries include the response body together with `ETag` and `Last-Modified` validators so that refreshes after the freshness window revalidate with a conditional request and receive a 304 when the upstream response hasn't changed. **The TTL must exceed the 12 h freshness window for conditional requests to fire.**

也就是说，TTL 配得比 12 小时短，条件请求就永远不会触发，每次都变成完整拉取。这是配置与语义耦合的一个典型例子——TTL 不只是「多久算过期」，它还决定了这个缓存用哪种刷新方式。

### 3.4 指标：按天分区、只追加

changes-in-v5 对这一段的措辞是：

> Metrics also move into the database. v4 recomputed point-in-time counters row-by-row in Java tasks. v5 turns metrics into a proper time series, computed in PostgreSQL.

**「computed in PostgreSQL」这句话容易读错。** 按官方的时序指标文档，指标记录是**快照**——某一时刻的完整计数，由应用侧算好后写入；数据库负责的是按天分区、只追加、以及组合级的聚合读取。

> A metrics record is a *snapshot*: a complete count of vulnerabilities, findings, suppressions, audit progress, and policy violations at a single moment, scoped to one component, project, or the portfolio.

两句话差得很远：一个说「计数由数据库算」，一个说「计数是一次快照的内容」。指标具体怎么分区、组合级为什么有两条读取路径，第五篇展开。

### 3.5 迁移工具：Liquibase → Flyway

这是「收敛」这件事在工程侧最实在的一块。ADR-020 的决策很短：

> We will adopt Flyway as the migration tool. Flyway is Apache-2.0 licensed, SQL-first, and the de facto alternative to Liquibase in the JVM ecosystem.

做法是把全部历史折叠成**一条** baseline migration：

> We will collapse the entire Liquibase changelog into a single timestamped baseline migration that creates the schema as it stands today. A follow-up versioned migration will drop the legacy Liquibase bookkeeping tables.

折叠的理由是历史 changelog 已经长到没法玩了：

> the Liquibase changelog has grown to several hundred changesets across multiple per-version XML files, plus a handful of custom Java change classes for transformations the XML DSL could not express.

「好几个 changeset，散在多个按版本分的 XML 文件里，外加几个 XML DSL 表达不了的 Java 转换类。」这种结构下，每加一个迁移都要跟一堆历史文件打交道。

换成 Flyway 之后，迁移就是一堆按时间戳命名的纯 SQL 文件。规范写在 `docs/DATABASE_MIGRATIONS.md` 里：

> * `V<timestamp>__<description>.sql` for versioned migrations, applied once in timestamp order. `<timestamp>` is `YYYYMMDDHHMM` (UTC).
> * `R__<name>.sql` for repeatable migrations (stored procedures, functions, views). Reapplied automatically when their content changes.

还有两条容易被忽略的工程细节。

一条是**乱序执行**，为的是打补丁分支：

> Migrations run with `outOfOrder=true` so they can be backported to patch branches without blocking the next minor upgrade.

另一条是**迁移本身要被 lint**：

> New and modified migrations are linted with squawk to catch operationally unsafe DDL (missing `CONCURRENTLY` on indexes, blocking locks, `NOT NULL` columns without defaults, etc.) before they hit production deployments.

用的是 squawk，而且这个检查在 CI 里跑，PR 引入 squawk 告警就会挂。

### 3.6 约束收紧到持久化层

前面引过那句「v4 把约束留给了应用代码」。v5 的做法是把它们收回数据库：

> Stricter constraints catch bad data at the persistence layer rather than letting it propagate silently.

这一条不需要额外机制，它是「只支持一个数据库」的自然结果——以前为了跨库兼容而不敢下的约束，现在可以下了。

### 3.7 顺带一提：v5 引入了 ADR 制度

这条不在架构里，但它是这一节所有决策的载体。`V5_MIGRATION.md` 写着：

> v5 introduces Architecture Decision Records. Substantial changes now require an ADR that reaches **Accepted** before the implementation PR merges. v4 had no such requirement.

「重大变更必须先有一份达到 Accepted 状态的 ADR，实现 PR 才能合入。」本系列后面几篇会反复撞到这些 ADR——ADR-002（执行引擎选型）、ADR-011（通知外发箱）、ADR-017（过滤表达式）、ADR-020（迁移工具）——它们不是补充材料，而是这些设计为什么长成这样的唯一一手依据。

### 3.8 收敛之后，调参变成你的活

这一条是「统一到 PostgreSQL」的连带后果，也是最容易被忽略的运维成本。官方数据库配置页给了四个推荐参数，每个都有默认值和推荐值：

| 参数 | 默认 | 推荐 | 针对的表 |
| --- | --- | --- | --- |
| `autovacuum_vacuum_scale_factor` | `0.2` | `0.02` | `COMPONENT` |
| `default_toast_compression` | `pglz` | `lz4` | 全局 |
| `wal_compression` | `off` | `lz4` 或 `zstd` | 全局 |
| `jit` | `on` | `off` | 全局 |

四个里最值得展开的是 `autovacuum_vacuum_scale_factor`。理由写得非常具体：

> The `COMPONENT` table is very frequently inserted into, updated, and deleted from. This causes lots of dead tuples that PostgreSQL needs to clean up. Because autovacuum also performs `ANALYZE`, slow vacuuming can cause the query planner to choose inefficient execution plans.

这条链子值得读两遍：成分表高频增删改 → 死元组堆积 → vacuum 拖长 → 因为 vacuum 顺带做 `ANALYZE`，统计信息更新不及时 → **查询计划器选错执行计划**。也就是说 autovacuum 调参在这套系统里不是一个「清理磁盘」的问题，是一个**查询性能**的问题。

官方给的调整语句：

```sql
ALTER TABLE "COMPONENT" SET (AUTOVACUUM_VACUUM_SCALE_FACTOR = 0.02);
```

`jit` 那条的理由同样值得记：

> PostgreSQL's just-in-time (JIT) compilation can accelerate long-running, CPU-bound analytical queries. It tends to hurt the short, latency-sensitive queries that dominate Dependency-Track's workload. When the planner overestimates a query's cost, it compiles machine code whose overhead can exceed the time it saves by orders of magnitude.

「当计划器高估了查询代价时，它编译出的机器码开销可能比省下的时间大上几个数量级。」而且 Dependency-Track 自己已经在**逐条查询**层面关掉 JIT 了——这说明他们量过。

## 四、代价：明码标价的六笔账

### 4.1 模糊匹配没了——这是能力损失，不是重构

官方把它单列在「What this breaks」里：

> **Fuzzy vulnerability analysis.** v4's internal analyzer optionally fell back to Lucene-based fuzzy matching against the internal vulnerability database when a component lacked a CPE. Dropping Lucene removes this capability.

读一下这个条件的形状：**成分没有 CPE**。这在实际数据里不罕见——很多内部制品、私有仓库的包、上游写得不规范的项目，成分条目里就缺 CPE。v4 在这种情况下会退一步做模糊匹配；v5 直接不匹配。

影响在 API 上是可见的。v5 的破坏性变更清单里，`/v1/search` 整组端点被删掉了：

> | GET | `/v1/search` | None. v5 removes the Lucene-backed search index. v5 has no fuzzy-matching capability. |

顺带一提，`/v1/search/reindex` 也一起没了——理由很直白：「搜索索引不再需要重建。」

**这一笔最该拿去做产品决策。** 如果你的组件里缺 CPE 的比例高、且这些成分正是你关心的那批，升级前应该先量一下自己数据里的这个比例。这是可以用旧版本查出来的。

### 4.2 迁移历史不可重放

> Historical changesets are no longer replayable. A developer cannot reconstruct the schema's evolution by reading the migration directory alone, and must consult git history for anything older than the baseline.

折叠成 baseline 的另一面。ADR 里对此有清醒的认知：

> We consider this an acceptable cost given the changelog's prior volume and the project's pre-GA status. **After GA the same option will not be available without a coordinated upgrade.**

「在 GA 之前这么做是可接受的代价。**GA 之后，同样的选项不再可用，除非做一次协同升级。**」

这句写得很克制，但它其实是一条**不可逆声明**：v5 一旦 GA，「把历史折叠掉」这个动作就锁死了。

### 4.3 回滚 DSL 没了，可逆性改成向前写

> The Liquibase precondition and rollback DSLs are gone. Preconditions were used sparingly, and rollbacks were never relied on in production. Future migrations express conditional logic in plain SQL, and reversibility is handled by writing forward-only compensating migrations.

注意这里的因果链：「precondition 用得少，**rollback 在生产里从来就不是靠得住的**」——所以移除它们是安全的；新的可逆性靠**向前写的补偿迁移**。

这是个实质性的模型变化：**从一个可以「撤销」的迁移系统，变成一个只能「向前修正」的迁移系统。** 写补偿迁移意味着你要在出错之后再写一个迁移来收拾，而不能直接退回去。

### 4.4 Flyway 强制 checksum，合入主干的迁移文件不可变

> Flyway enforces checksum validation on applied migrations, so versioned files merged to the main branch are immutable. This was already the convention under Liquibase, and is now mechanically enforced rather than left to reviewer discipline.

「这在 Liquibase 时代已经是约定俗成，现在从靠 reviewer 自觉变成了机器强制。」

工程规范里对应的说法更直接：

> Do not modify versioned migrations already merged to `main`. Flyway rejects checksum mismatches on existing deployments. Add a new migration instead.

后果是：`outOfOrder=true` 的存在让打补丁分支变得容易，但**同一份迁移文件在不同分支上必须完全一致**，否则 checksum 会对不上。

### 4.5 没有 `updateSQL` 了

> Liquibase's `updateSQL` workflow, which produced a delta migration script for operators to review or hand-apply under change control, has no Flyway OSS equivalent and is not being replaced.

这条对**受变更管控的运维流程**影响最大：原来可以生成一份增量 SQL 脚本、让 DBA 审完手工执行；现在没有等价物了。

官方给了一个替代思路，但同时劝你别用：

> Under Flyway, migrations are already plain SQL files committed to the repository, so anyone wishing to inspect pending migrations can read them directly from `migration/src/main/resources/org/dependencytrack/migration` in version order. **Hand-applying that SQL out-of-band is discouraged regardless**, because it would not update Flyway's `flyway_schema_history` table and would cause Flyway to attempt to re-apply the same migrations on the next run.

「手工执行那些 SQL 是**不被鼓励的**——因为它不会更新 `flyway_schema_history`，下次 Flyway 会试图重复执行这些迁移。」

要给运维一个受控的迁移步骤，官方给的正确姿势是：

> Operators wanting a controlled migration step should run the API server with `dt.init-tasks.exit-after-completion=true` so migrations execute and history is recorded.

即：让 API server 跑一次迁移然后退出，而不是把 SQL 抠出来自己执行。

### 4.6 集中式连接池多了一条硬约束

这条不在「What this breaks」里，但在实际部署时会撞上。用 PgBouncer 这类集中式连接池（官方建议「超过 5 个实例」时用）时：

> Init tasks **must** connect to the database directly, bypassing the connection pooler, when using pooling mode `transaction`. Init tasks coordinate across instances using session-level PostgreSQL advisory locks, which are not supported with the `transaction` pooling mode.

原因是 **init task 用 session 级 advisory lock 在多实例间协调，而 `transaction` 池化模式不支持 session 级锁**。所以必须给 init task 单独配一个直连 PostgreSQL 的数据源。

这条约束的根源还是第一节那条线——**所有节点通过 PostgreSQL 协调**。它顺带也解释了为什么连接池本身成了敏感点。

## 五、官方没写清的那件事：v5 的搜索到底怎么实现

前面 3.2 节留了个口子：官方说了搜索改到 PostgreSQL 上做，但**没说怎么做**。

这不是吹毛求疵。「用 `ILIKE` 还是用全文检索还是用 trigram 相似度排序」，直接决定了搜索在大项目上快不快、准不准，以及要不要建额外索引。**这是部署前需要知道的信息，而文档里没有。**

### 5.1 怎么证明「文档里确实没有」

「官方文档没写」是一个需要证据的断言。凭印象翻几页然后下结论是不行的——你怎么知道你翻的那几页里没有？

有一个可复现的办法。文档站是 mkdocs 生成的，它会产出一份**搜索索引**：

```
https://dependencytrack.github.io/docs/next/search/search_index.json
```

这份 JSON 里是 next 版**全部页面的正文 + 代码块**，按章节切成条目。把它整个抓下来做关键词计数，比一页页翻要硬得多——而且它顺带覆盖了代码块，这一点下面会用到。

我抓下来实测了一遍。索引一共 **1,152 个条目、829,784 个字符**。全文关键词计数：

| 关键词 | 命中 | 落在哪 |
| --- | --- | --- |
| `ILIKE` | 1 | 5.2.0 升级指南里查 `svc:` 用户名的那段 SQL，**与搜索无关** |
| `trigram` | 1 | 数据库配置页扩展清单里 `pg_trgm` 那一条的描述文字本身 |
| `similarity` | 1 | 同上，同一条 bullet |
| `tsvector` / `tsquery` / `to_tsquery` / `plainto_tsquery` | 0 | — |
| `full-text` / `fulltext` / `full text` | 0 | — |
| `Lucene` | 6 | 全在讲 v4 的移除 |
| `fuzzy` | 3 | 同上 |

比关键词计数更硬的一条：**next 文档里没有任何一页的标题或 URL 含 "search"。**

也就是说，搜索这件事在 v5 的用户文档里**连一个自己的页面都没有**。它只以「被移除的旧能力」的形式出现在两个地方：changes-in-v5 的架构说明，和 v5 破坏性变更清单里那张被删端点的表。

还有一个细节值得说，因为它关系到上面结论的可信度：唯一那处 `ILIKE` 出现在**一个 SQL 代码块内部**。这说明索引确实把代码块收进去了，不是只索引散文。**所以「0 命中」的结论覆盖到代码块**——如果实现方式是写在文档示例里的 SQL，那个索引里也会有。

### 5.2 结论能说到什么程度

能说的：

- 官方文档**没有**说明 v5 的搜索用的是什么查询方式。`ILIKE`、全文检索（`tsvector`/`tsquery`）、trigram 相似度排序，三种可能一种都没被提到。
- `pg_trgm` 是唯一的硬证据。但文档**甚至没有把 `pg_trgm` 和搜索建立因果**——扩展清单里就一句话，`pg_trgm` 列在里面，理由是 "Support for similarity of text using trigram matching"，然后就没了。

不能说的：

- **「v5 用 trigram 替代 Lucene 的模糊匹配」只能是推断，不能挂官方文档的引用。** 要坐实它，得去读 `dependency-track` 仓里实际的查询代码。

这一节真正想说的其实不止搜索：**「官方文档没写 X」本身是一个需要证据的断言，而反查全站关键词索引是一种可复现的证法。** 任何人拿到这个站点的快照，都可以重复我上面那张表。工具越笨，结论越硬——这一条对写技术文档、对做技术选型都成立。

## 六、还有一处官方文档自己打架的地方

写这篇的时候还撞到另一处不一致，同样是官方文档，同样关于 schema 迁移。

changes-in-v5 里说：

> Schema changes now flow through an explicit, versioned changelog rather than runtime object-relational mapper (ORM) diffing, so upgrades stay predictable and **roll back cleanly**.

ADR-020 里说：

> The Liquibase precondition and rollback DSLs are gone. Preconditions were used sparingly, and **rollbacks were never relied on in production**. Future migrations express conditional logic in plain SQL, and reversibility is handled by writing **forward-only compensating migrations**.

前者说升级「回滚干净」，后者说回滚 DSL 整个没了、可逆性靠向前写的补偿迁移。

把这两句放在一起，能读通的唯一方式是：changes-in-v5 那句里的 "roll back cleanly" 说的**不是「有回滚按钮」，而是「升级过程可预测、不至于半途失败留下脏状态」**；ADR-020 描述的才是真实机制。

但官方没有在任何一页把这两句调和过。所以这是一处**文档站自身的不一致**。写在这里是提醒：读 v5 文档时，「可回滚」这三个字要自己再确认一遍——机制在 ADR-020 里，而且 ADR-020 的说法才是可执行的那个。

## 七、小结

这次收敛的账是这样记的。

**换来的**：Web 与 worker 节点可以独立横向扩展（状态共享进了数据库）；崩溃后能恢复；资源占用由配置和数据库规模决定，而不是由运行时长决定；Lucene 索引目录连同它的两类失败模式一起消失；缓存不再产生 WAL 开销、并且有了强制 TTL；约束回到了持久化层；schema 迁移变成了纯 SQL 文件 + CI lint。

**付出去的**：模糊匹配能力直接消失，成分缺 CPE 时不再有兜底；迁移历史被折叠成一条 baseline，不可重放，且这个折叠在 GA 之后锁死；回滚模型从「可撤销」变成「向前补偿」；`updateSQL` 没有等价物，受变更管控的运维流程要重新设计；四个 PostgreSQL 参数从「不管也能跑」变成「不调就会踩坑」；集中式连接池多了一条 init task 必须绕开的硬约束。

**还有一笔没算清的**：v5 的搜索到底怎么实现，官方文档一个字没说。

这五篇的顺序是有依赖关系的：这一篇是地基；下一篇讲**持久化执行引擎（durable execution engine，代码里叫 `dex`）**——它是把内存队列收进数据库之后，那些「长任务跑不完怎么办」的问题的新答案；再下一篇讲**事务性发件箱**，也就是在同一个数据库边界内怎么做到「不丢事件」；第四篇讲**CEL 策略引擎**；最后一篇讲**Finding 与 Violation 归一**与时序指标。

## 本文引用的来源

本文所有引文取自以下一手来源，行号与 commit 均已固定：

| 结论 | 出处 |
| --- | --- |
| v4 的形态、单一数据面的三段描述、指标搬进数据库、schema 收紧约束、模糊匹配被移除、Lucene 索引目录路径、升级需手工操作 | [About changes in v5](https://dependencytrack.github.io/docs/next/concepts/changes-in-v5/)（`DependencyTrack/docs` 仓 `docs/concepts/changes-in-v5.md`） |
| PostgreSQL 14 下限、`pg_trgm` 强制要求、扩展准入两条规则、四个调优参数的默认值与推荐值、迁移作为 init task 运行 | [Database](https://dependencytrack.github.io/docs/next/reference/configuration/database/)（`docs/reference/configuration/database.md`） |
| 缓存表 `CACHE_ENTRY`、TTL 属性命名形式、`ETag`/`Last-Modified` 与 12 小时新鲜度窗口、维护任务 | [Cache](https://dependencytrack.github.io/docs/next/reference/configuration/cache/)（`docs/reference/configuration/cache.md`） |
| 指标是快照而非增量、按天分区、保留期 90 天、组合级指标两条读取路径 | [About time series metrics](https://dependencytrack.github.io/docs/next/concepts/time-series-metrics/)（`docs/concepts/time-series-metrics.md`） |
| Liquibase → Flyway 的决策与四条代价、baseline 折叠、`updateSQL` 无等价物、`dt.init-tasks.exit-after-completion` | [ADR-020：Flyway migrations](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/020-flyway-migrations.md) |
| 迁移命名规范、`outOfOrder=true`、squawk lint、不能进事务的四条 DDL 与 `.conf` sidecar | [Database Migrations](https://github.com/DependencyTrack/dependency-track/blob/main/docs/DATABASE_MIGRATIONS.md) |
| ADR 制度化、v4 维护窗口、无原地升级 | [V5 Migration](https://github.com/DependencyTrack/dependency-track/blob/main/V5_MIGRATION.md) |
| 四个调优参数的逐条理由、连接池约束与 init task 绕行要求、托管/自建方案边界 | [Configuring the database](https://dependencytrack.github.io/docs/next/guides/administration/configuring-database/) |
| `/v1/search` 等端点被移除、列表端点默认分页上限 | [Breaking changes in v5](https://dependencytrack.github.io/docs/next/reference/api/v5-breaking-changes/) |
| 搜索实现未被文档说明（关键词反查的原始索引） | [文档站搜索索引 `search_index.json`](https://dependencytrack.github.io/docs/next/search/search_index.json)（1,152 条目 / 829,784 字符） |
