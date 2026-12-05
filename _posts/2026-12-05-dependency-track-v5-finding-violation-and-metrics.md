---
layout: article
title: "Dependency-Track v5 的 Finding 与 Violation：一套审计模型，和一条只追加的时序"
date: 2026-12-05 15:00:00 +0800
tags: [SBOM, 漏洞管理, 数据治理]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：这篇讲两件事，都不大，但都容易踩：一个 finding 可能同时被多个分析器报告、也可能谁都不报了；一张指标表在每小时刷新一次的写法下，会在 MVCC 下自己把自己撑大。
>
> 第一件是 **Finding 与 Violation 的归一**。先纠正一个容易说错的地方：**v5 并没有引入一个统一的 FINDING 表**。数据模型没被统一成一个通用对象——组件、漏洞、许可证、项目仍是各自独立的实体表。真正被统一的是**审计模型**：组件策略的违规项（violation）复用了漏洞发现（finding）那套「抑制 + 评论 + 分析状态」的机制。
>
> 第二件是**时序指标**。v4 的指标表每小时「把已有行的 `LAST_OCCURRENCE` 往前推」，在 MVCC 下等于每天每对象制造约 24 个死元组，而且没有保留期，表无限膨胀。v5 改成**按天分区、只追加、永不更新**，保留期靠 `DROP PARTITION`。
>
> 附带还写了一份 ADR 里的实测数据：在 1 亿条 finding 的数据集上，默认排序几十毫秒返回，**按严重度排序 90 秒不返回**——以及官方对这个问题的诚实回答。
>
> v5 系列第五篇，也是最后一篇。前四篇是[单一数据面](/2026/12/05/dependency-track-v5-single-data-plane/)、[持久化执行引擎](/2026/12/05/dependency-track-v5-durable-execution/)、[事务性发件箱](/2026/12/05/dependency-track-v5-transactional-outbox/)、[CEL 策略引擎](/2026/12/05/dependency-track-v5-cel-policy-engine/)。

<!--more-->

## 一、问题（一）：一个 finding 可能同时被多个分析器报告，也可能谁都不报了

v5 之前，Dependency-Track 的「发现」是这样记的。

**主体**是一张简单的联结表 `COMPONENTS_VULNERABILITIES`：

| 列 | 类型 | 约束 |
| --- | --- | --- |
| `COMPONENT_ID` | BIGINT | PK, FK |
| `VULNERABILITY_ID` | BIGINT | PK, FK |

**元数据**记在 `FINDINGATTRIBUTION` 表里，多了分析器身份、归属时间、替代 ID、参考 URL、UUID 这些列。

关键约束在这里：

> Only a single `FINDINGATTRIBUTION` record can exist for each `COMPONENTS_VULNERABILITIES` record. This is enforced using a `UNIQUE` constraint on the `COMPONENT_ID, VULNERABILITY_ID` columns.
>
> Consequently, only the first analyzer that reported a finding gets an attribution.

「每条 `COMPONENTS_VULNERABILITIES` 记录只能有一条对应的 `FINDINGATTRIBUTION`。这由 `COMPONENT_ID, VULNERABILITY_ID` 上的 `UNIQUE` 约束保证。

**结果是，只有第一个报出这条 finding 的分析器拿得到归属记录。**」

ADR-013 原本认为这样够用：

> So far this design has been sufficient, because findings were only *added*, but never *removed*.

「到目前为止这个设计是够用的，因为 finding 只会被**新增**，从不会被**移除**。」

但现实不是这样：

> * Vulnerability databases get updated, vulnerable version ranges get revised.
> * Upstream analyzers such as OSS Index correct their data in response to FP reports.
> * Users disable analyzers that they no longer want to use.

「漏洞库会更新、脆弱版本范围会被修订；上游分析器（比如 OSS Index）会根据误报反馈纠正自己的数据；用户会禁用不再想用的分析器。」

**任何一种情况下，finding 都需要被移除。** 而当前设计让这件事做不到。ADR-013 给了一个三步的例子：

> 1. Analyzer **A** reports vuln **X** on component **C**. An attribution is created for analyzer **A**.
> 2. Analyzer **B** also reports vuln **X** on component **C**. No attribution is created because there already is one for analyzer **A**.
> 3. Analyzer **A** stops reporting the finding. Analyzer **B** still reports it. We can't safely remove the finding because we never tracked which analyzer other than **A** reported it.

「1. 分析器 **A** 报出成分 **C** 上的漏洞 **X**，为 A 建了归属记录。
2. 分析器 **B** 也报出同一条。**因为已经有 A 的归属记录了，B 的没被建。**
3. 分析器 **A** 不再报这条了，而 **B** 还在报。**我们没法安全地移除这条 finding，因为我们从来没记录过除 A 之外还有谁报过它。**」

第 3 步是关键：**不是「删不掉」，是「不知道该不该删」**。

而直接删也不能接受：

> * It would achieve the desired effect, but would leave users who check timeseries metrics behind wondering *what the hell happened*.
> * Findings may already have an audit trail with user comments etc., which would be wiped. If a finding is later re-discovered (e.g. by an analyzer being re-enabled), the audit trail no longer being there would be confusing.

「它确实能达到想要的效果，但会让那些**看时序指标**的用户一脸问号：*到底发生了什么？*」

「finding 可能已经带着用户评论等审计轨迹，删了就没了。如果这条 finding 后来被重新发现（比如某个分析器被重新启用），审计轨迹不在了会让人困惑。」

**第二条是本系列第二篇讲 dex 引擎时那条「不能贴已不存在的旧代码」的同一条道理**：删掉的东西会让历史失去连续性。

## 二、做法（一）：attribution 改成「谁报过它」的账本

ADR-013（Accepted 2026-02-12）的决策是四条改动，加两条语义。

**改动一：归属记录可以有多条。**

> Modify the `FINDINGATTRIBUTION` table such that all analyzers that reported a finding are tracked, not just the first. Modify the `UNIQUE` constraint to include the `ANALYZERIDENTITY`.

「修改 `FINDINGATTRIBUTION` 表，让**所有报过这条 finding 的分析器都被记录**，而不只是第一个。把 `UNIQUE` 约束加上 `ANALYZERIDENTITY`。」

**改动二：软删除。**

> Use soft-deletion for `FINDINGATTRIBUTION` records. Introduce a new `DELETED_AT` column for this. When an analyzer no longer reports a finding, update its attribution's `DELETED_AT` timestamp accordingly.

**改动三：主体记录不删。**

> Never delete `COMPONENTS_VULNERABILITIES` records, unless the corresponding `COMPONENT` record is deleted. This resembles the status quo and is necessary to retain attributions.

「**永不删除 `COMPONENTS_VULNERABILITIES` 记录**，除非对应的 `COMPONENT` 记录被删。这与现状相似，而且是保留归属记录所必需的。」

**改动四：重新报回来就清标记。**

> When analyzers report a finding again, unset their attribution's `DELETED_AT` column.

**语义一：active / inactive。**

> * Consider findings with *at least one* `FINDINGATTRIBUTION` record where `DELETED_AT` is `NULL` as *active*.
> * Consider findings with only deleted `FINDINGATTRIBUTION` records as *inactive*.

「**至少有一条 `DELETED_AT` 为 `NULL` 的归属记录** ⇒ 这条 finding 是 **active**；**只有已删除的归属记录** ⇒ **inactive**。」

**语义二：inactive 的默认隐藏，但 API 只报一条。**

> To avoid breaking changes in the REST API, continue to only report a single attribution per finding. The attribution to report is the *first, non-deleted one* (first meaning lowest `ID`), or, if all attributions are deleted, the *last deleted* one.

「为了避免对 REST API 造成破坏性变更，**继续只报一条归属记录**。要报的那条是*第一条未删除的*（第一条指 `ID` 最小的），如果所有归属都已删除，则是*最后一条已删除的*。」

**这一步是整个设计的收尾**：数据层记下了「谁报过」，API 层却只露一条。为什么——因为改 API 契约是破坏性变更，而内部记账不是。

ADR-013 还顺手记下一个**被否掉的选项**，它比决策本身更能说明设计者的思路：

> It was considered to automatically *suppress* findings that are no longer reported by any analyzer. This was discarded because it made coordination of who "owns" the analysis of a finding challenging. i.e.:
>
> 1. Finding gets reported.
> 2. User suppresses finding.
> 3. Finding is no longer reported, but already suppressed so no action.
> 4. Finding gets reported again, but is it safe / OK to un-suppress without user consent?
>
> It would have also mixed two different concerns, i.e. a finding being applicable at all, and it being applicable but suppressed.

「曾考虑过**自动抑制**那些不再被任何分析器报告的 finding。这被否决了，因为**谁『拥有』一条 finding 的分析决策**会变得难以协调」——第四步那个问题问得很到位：用户抑制过、finding 又被重新报出来了，**不经用户同意就取消抑制，安全吗？**

「而且这会把**两件不同的事混在一起**：一条 finding 是否**适用**，以及它适用但**被抑制了**。」

**「适用性」与「抑制」是两个正交的维度**——这条判断和第四篇里 CEL 过滤的「fail-open」是同一个家族：**宁可多报，不要静默丢失**。

## 三、做法（二）：violation 复用了同一套审计模型

这是「归一」真正发生的地方。

组件策略的违规项（violation）**不是**一个简化版的 finding，而是**用了同一套审计机制**：

> Violations are open to audit. Each one supports suppression, comments, and an analysis state, just like a vulnerability finding. The audit trail lives with the violation and persists across re-evaluations.

「**违规项是开放可审计的**。每一个都支持抑制、评论和分析状态，**就像一个漏洞 finding 一样**。审计轨迹与违规项同在，并在多次重新求值之间持续存在。」

violation 本身是这么定义的：

> A violation is a fact recorded against a `(component, project, condition)` triple. Every violation inherits the policy's *violation state*: `INFO`, `WARN`, or `FAIL`. The state propagates into project metrics, project badges, and the `POLICY_VIOLATION` notification group. Organizations typically use a `FAIL` violation to break a CI/CD pipeline.

「一条违规是**针对 `(成分, 项目, 条件)` 三元组记录的事实**。每条违规继承策略的*违规状态*：`INFO`、`WARN` 或 `FAIL`。这个状态会传导进项目指标、项目徽章和 `POLICY_VIOLATION` 通知组。组织通常用 `FAIL` 违规来打断 CI/CD 流水线。」

分析状态三档：

> The available analysis states are `APPROVED`, `REJECTED`, and `NOT_SET`. **Dependency-Track does not attach a fixed meaning to `APPROVED` or `REJECTED`; the convention is for the team to settle.** Two common ones are *risk-acceptance* (`APPROVED` records that the team accepts the violation, paired with suppression) and *workflow* (`APPROVED` records an actionable violation and `REJECTED` a non-actionable one). Pick one and document it.

「可用的分析状态是 `APPROVED`、`REJECTED` 和 `NOT_SET`。**Dependency-Track 不给 `APPROVED` 或 `REJECTED` 规定固定含义；惯例由团队自己定。** 两种常见约定是*风险接受*（`APPROVED` 记录团队接受了这条违规，通常配合抑制）和*工作流*（`APPROVED` 表示可执行的违规，`REJECTED` 表示不可执行的）。**选一种，然后写进文档。**」

「不规定固定含义、让团队自己选并写下来」——这是一个把**语义决策权交给使用者**而不是塞进产品的选择。留白可能显得不负责任，但另一种做法（规定含义）会让另一批团队别扭。

违规项的生命周期值得单独看，因为它解释了「审计轨迹在重新求值之间持续存在」是怎么做到的：

> Project analysis evaluates policies whenever a BOM lands, during the recurring scheduled portfolio analysis, and on a manual trigger. Each run **reconciles violations against the current state of the project**: new matches become violations and emit notifications; the engine **deletes prior violations that no longer match**. This makes a policy safe to author incrementally: tightening a license allow-list adds violations, loosening it removes them, and the audit trail reflects both.

「项目分析在 BOM 落地、周期性组合分析和手动触发时求值策略。每次运行都会**把违规与项目的当前状态对账**：新的匹配变成违规并发出通知；引擎**删掉不再匹配的旧违规**。

这让策略可以**渐进地安全编写**：收紧许可证白名单会增加违规，放松它会移除违规，**审计轨迹两者都反映**。」

**「收紧就加、放松就减，审计轨迹两头都记着」**——这是一条很实用的策略编写心法。

## 四、问题（二）：指标表在 MVCC 下自己把自己撑大

现在换一件事：**时序指标**。

v4 的 `DEPENDENCYMETRICS` 和 `PROJECTMETRICS` 存的是时间序列，每行是一个成分或项目的漏洞与策略违规计数快照。

问题出在**刷新方式**上。ADR-032（Accepted 2026-07-16）说得很清楚：

> The application refreshed metrics every hour. The refresh walked every active project and every component and recomputed the counts. **When nothing had changed since the last refresh, it did not add a row. Instead it updated the existing latest row and moved its `LAST_OCCURRENCE` timestamp forward**, to record that the values were still current. It added a new row only when the counts were different. **There was no retention.** Rows were never removed based on age, so the history grew without bound.

「应用每小时刷新一次指标。刷新会走遍每个活跃项目和每个成分，重算计数。**如果自上次刷新以来什么都没变，它不新增行，而是更新已有的最新行，把它的 `LAST_OCCURRENCE` 时间戳往前推**，以此记录这些值仍然有效。只有计数真的变了才新增行。**而且没有保留期。** 行从不因年龄被移除，所以历史无界增长。」

「把时间戳往前推」这个动作在 PostgreSQL 上不是免费的：

> PostgreSQL uses multi version concurrency control (MVCC). Under MVCC, an update does not change a row in place, it writes a new version and marks the old one dead. Deletion also marks the row dead. Dead rows stay on disk until autovacuum reclaims them.

「PostgreSQL 用多版本并发控制（MVCC）。在 MVCC 下，**更新不是原地改行，而是写一个新版本并把旧版本标记为死**。删除同样把行标记为死。死行留在磁盘上，直到 autovacuum 回收它们。」

于是：

> * Moving the timestamp forward once per component and project every hour produced **about 24 dead rows per subject per day**, even when no count had changed.
> * Cascading deletes on parent removal added more dead rows, and large deletes caused spikes in WAL traffic.
> * Because there was no retention, the tables also grew without bound.
>
> Over time they became the largest in the database by a wide margin. Autovacuum was busy on them constantly, the tables and their indexes bloated, and query performance suffered.

「每小时给每个成分和项目往前推一次时间戳，**即使计数没变，也产生了每对象每天约 24 个死行**。」

「最终它们以很大差距成为库里最大的表。autovacuum 一直忙于处理它们，表和索引膨胀，查询性能受损。」

ADR-032 把这个权衡讲成了一句很干净的话：

> Keeping the number of stored rows small favours updating one row in place. Keeping MVCC churn low favours never updating a row at all. The version 4 design kept the row count small and paid for it with a high volume of updates.

「**让存储的行数少**倾向于原地更新一行；**让 MVCC 抖动低**倾向于根本不更新任何一行。v4 的设计保住了行数少，代价是高数量的更新。」

**这一节顺带说明了「为什么它当时是对的」**——v4 的选择在它自己的约束下是合理的，问题出在规模涨上来之后。

## 五、做法（三）：按天分区、只追加、保留期靠 DROP PARTITION

ADR-032 评估了三个方案，选了 C。

- **A：保持普通表，调 autovacuum。** 「它没有消除根源。抖动随组合规模和刷新频率增长，**所以数据长大时 autovacuum 永远追不上**。」而且限制增长仍然需要批量 `DELETE`。
- **B：保持普通表，但只追加。** 去掉了每小时更新（最大的死行来源），但「限制增长仍然需要批量 `DELETE`，它会产生死行、撑大索引、造成 WAL 尖峰」，而且「所有历史都住在一张只增不减的表里，**vacuum 工作永远不被限制在数据的一小部分上**」。
- **C：按天分区，只追加。**

选 C 的理由：

> 1. Retention becomes a partition drop. Dropping a partition frees the space at once. It writes no dead rows and needs no vacuum.
> 2. The hourly updates are gone. Once a day has passed, its partition is read only, so autovacuum visits it once and then leaves it alone. Autovacuum work is limited to the current day.
> 3. PostgreSQL can skip partitions outside the requested range, which speeds up reads over the last few days.

「1. **保留期变成一次分区删除**。删掉一个分区立刻释放空间，**不写死行、不需要 vacuum**。
2. 每小时的更新没了。一天过去后它的分区变只读，**autovacuum 访问一次就再也不管它**。autovacuum 的工作被限制在当天。
3. PostgreSQL 可以跳过请求范围之外的分区，加快最近几天的读。」

**第 2 条是「只追加」真正的收益**——不是「省了写」，而是**「把 autovacuum 的工作量圈住了」**。

决策的理由也写得很坦率：

> We accept a larger footprint on disk in exchange for a maintenance cost that stays bounded. The tradeoff is justifiable because **the two costs are not symmetric**:
>
> * Storage grows in a straight line, and you absorb it by adding disk, with no downtime.
> * Bloat is worse, as once dead rows appear faster than autovacuum can reclaim them, the backlog only grows. Bigger tables and indexes slow both queries and vacuum, so vacuum falls further behind. Reclaiming that space later requires an expensive, disruptive table or index rewrite.
>
> **A predictable, recoverable cost is safer to carry than a self-feeding one.** The real limit in version 4 was this maintenance load, not the amount of data.

「我们接受更大的磁盘占用，换取一个有界的维护成本。这个权衡是合理的，因为**这两种代价不对称**」——磁盘是直线增长、加盘就行、无停机；膨胀则是自我喂养的。

「**一个可预测、可恢复的代价，比一个自我喂养的代价更安全。**」

**「v4 真正的限制是这个维护负载，不是数据量。」** 这句话直接把问题定位准了。

### 5.1 代价：磁盘和语义

> The tables use more disk than in version 4. Appending stores about one row per component per day, even when nothing changed. **Each row is about 230 bytes, counting both the heap and its indexes. So for a portfolio of 10 million components, a single daily partition is about 230 * 10000000 = 2.3 GB.** Total storage then depends on three things:
>
> 1. the size of the portfolio,
> 2. how often BOM uploads change the counts,
> 3. and the length of the retention window.

「每行约 **230 字节**（含堆与索引）。所以**一个 1000 万成分的组合，单个日分区约 2.3 GB**。总存储取决于三件事：组合规模、BOM 上传改变计数的频率、保留窗口长度。」

**1000 万成分 ⇒ 单日分区 2.3 GB。** 保留期默认 90 天的话，这一个数字就够让人重新算一遍磁盘预算。

语义也变了：

> The meaning of `LAST_OCCURRENCE` changes. It no longer means that a row is still current. It means **when the values were first seen**. Any consumer that needs to know whether a value is still current must get that another way.

「`LAST_OCCURRENCE` 的含义变了。它不再表示『这行仍然有效』，而是表示**这些值最初被观测到的时间**。任何需要知道某个值是否仍当前的消费方，必须换个办法得到这个信息。」

**「首次被观测到的时间」** ——所以这个字段名里的 "LAST" 其实已经名不副实了。ADR 没改字段名（改名是破坏性变更），只在文档里说明新语义。

### 5.2 怎么读「某一天的值」

> A read that needs the value for a given day takes the newest row whose `LAST_OCCURRENCE` is on or before that day. This works even though an unchanged subject has no row for every day.

「需要某一天的值时，取 `LAST_OCCURRENCE` 在那天**或之前**的最新一行。**即使没变化的 subject 不是每天都有行**，这个办法依然成立。」

### 5.3 顺带：官方文档把快照语义讲得更透

时序指标概念页对「快照 vs 增量」的说明，是这一整套设计里最好的一段文档：

> A metrics record is a *snapshot*: a complete count of vulnerabilities, findings, suppressions, audit progress, and policy violations at a single moment, scoped to one component, project, or the portfolio. **Reconstructing trends from deltas is fragile (a missed event corrupts the rest of the series), so Dependency-Track stores the absolute numbers and lets readers diff them.**

「一条指标记录是*快照*：某一时刻的漏洞、finding、抑制、审计进度和策略违规的完整计数，范围是一个成分、一个项目或整个组合。**从增量重建趋势是脆弱的（漏掉一个事件就会污染整条序列），所以 Dependency-Track 存绝对值，让读者自己去 diff。**」

**「漏掉一个事件就会污染整条序列」** ——这一句直接解释了为什么整套设计是「只追加」而不是「增量」。

### 5.4 组合指标为什么有两条路径

> Aggregating risk across an entire portfolio on every dashboard load degrades badly past a few thousand projects. Dependency-Track avoids that cost with a precomputed snapshot, then falls back to ad-hoc aggregation for the cases the snapshot cannot serve:
>
> * **Unrestricted callers** (the default, with no portfolio access control, or a principal who bypasses it) read from a precomputed snapshot that refreshes after each portfolio metrics run.
> * **Restricted callers** (those whom portfolio access control limits to a subset of projects) hit an ad-hoc aggregation instead. The query sums per-day project snapshots across the projects that caller can access. This stays cheap because the visible set is, by construction, smaller than the whole portfolio; **the snapshot cannot serve them because it carries portfolio-wide totals, not per-caller filtered ones.**

「在每个看板加载时聚合整个组合的风险，**超过几千个项目之后就明显劣化**。Dependency-Track 用一个预计算快照避开这个成本，然后对快照服务不了的情况退回临时聚合」——

- **无限权调用者**读**预计算快照**（每次 portfolio metrics run 后刷新）；
- **受限调用者**走**实时聚合**（对其可见项目按天求和）。这之所以便宜，是因为可见集按构造就比整个组合小；**快照服务不了他们，因为快照带的是组合级总数，不是按调用方过滤过的。**

还有一个容易被忽略的细节：

> Collection projects sit outside the precomputed snapshot for the same reason inherited risk resolves at read time: their numbers sum the children's, so folding them into the portfolio total would double-count.

「集合项目不进预计算快照，原因和继承风险在读取时解析一样：**它们的数字是子项目的和，折进组合总数会重复计数。**」

以及那个无法回避的取舍：

> The unavoidable trade-off: the precomputed path lags live data by up to one refresh cycle, where the ad-hoc path is always current. For a posture trend chart this stays invisible; for a "did the last scan land yet" check it occasionally surprises.

「不可避免的取舍：**预计算路径最多滞后一个刷新周期**，而临时聚合路径始终是当前的。对姿态趋势图来说这看不出来；但对『上次扫描到底落地了没』这种检查，它偶尔会让人意外。」

### 5.5 保留期的默认配置

- **保留期**：90 天（默认，可运行时改）
- **扫频**：每小时一次全 portfolio sweep，保证空闲项目每天至少一份快照
- **分区粒度**：按天——「sub-day retention is not possible」
- **量级说法**：「whether the table holds a million rows or a billion」

## 六、代价（三）：为了能安全 DROP PARTITION，外键被删了

这是 ADR-032 与 ADR-029 的接口，也是这一整套设计里最不直观的一环。

ADR-032 说得很清楚：

> This decision is the base that ADR 029 builds on. Dropping the metrics foreign keys is only safe because partition drop, not cascading `DELETE`, removes metric rows.

「这个决定是 ADR-029 建立的基础。**删掉 metrics 的外键之所以安全，正是因为移除 metric 行的是分区删除而不是级联 `DELETE`。**」

**为什么必须删？** ADR-029（Accepted 2026-06-10）解释了一个很具体的死锁：

> When a partition is dropped, PostgreSQL also drops the foreign key constraint that the partition inherited. Dropping the constraint removes the action triggers on the referenced side, which requires an `ACCESS EXCLUSIVE` lock on `COMPONENT` and `PROJECT`. Concurrent traffic holds weaker locks on the same tables: `SELECT` takes `ACCESS SHARE`, and a metric `INSERT` takes `ACCESS SHARE` plus a row-level `FOR KEY SHARE` while it validates the foreign key. `ACCESS EXCLUSIVE` conflicts with every other lock mode, so the two sides can deadlock. PostgreSQL aborts the partition drop, and the maintenance task fails. An occurrence of this was reported in [#6343].

「删除分区时，PostgreSQL 也会删掉该分区**继承来的**外键约束。删约束会移除被引用侧的触发器，这需要对 `COMPONENT` 和 `PROJECT` 取 `ACCESS EXCLUSIVE` 锁。并发流量在同样的表上持有更弱的锁：`SELECT` 取 `ACCESS SHARE`，而一次 metric `INSERT` 取 `ACCESS SHARE` 外加一个行级 `FOR KEY SHARE`（外键校验期间）。**`ACCESS EXCLUSIVE` 与其他所有锁模式都冲突**，所以两边可能死锁。PostgreSQL 会中止这次分区删除，维护任务失败。这个问题在 [#6343] 里有实际报告。」

**「分区继承来的外键」** —— 这是 PostgreSQL 分区表的一个特性：子分区继承父表的外键约束，而删分区时会连带处理这些约束。

风险不大，但确实存在：

> The risk is real but small, because the maintenance task runs on startup and then on the cron `1 * * * *`. ... Most hours, the writers are quiet and the maintenance task takes the lock without contention. **The deadlock becomes likely only under sustained back-to-back BOM uploads**, where re-analysis keeps the writers busy for hours.

「风险真实但很小，因为维护任务在启动时跑一次，然后每小时第 1 分钟跑一次……多数时候写入方是安静的，维护任务能无争用地拿到锁。**只有持续不断的连续 BOM 上传才会让死锁变得可能**——那种情况下重分析会让写入方忙上好几个小时。」

而外键还有另外两处成本：

> 1. A `DELETE` of a project must visit every metrics partition once per component, because the partition key is a date and PostgreSQL cannot prune by component or project ID.
> 2. Every metrics insert takes a read lock on `COMPONENT` and `PROJECT` for foreign key validation, which blocks exclusive locks taken by deletes.

「1. 删一个项目必须**每个成分访问每个 metrics 分区一次**——因为分区键是日期，PostgreSQL 无法按成分或项目 ID 做分区裁剪。
2. 每次 metrics 插入都要对 `COMPONENT` 和 `PROJECT` 取读锁做外键校验，这会阻塞删除所持的排他锁。」

**第 1 条特别有意思**：分区裁剪只能按分区键来，所以「按 ID 删」这种操作会退化成全分区扫描。

ADR-029 评估了四个方案：

- **A：只把 `ON DELETE CASCADE` 改成 `ON DELETE NO ACTION`。** 「被引用侧的触发器仍然存在。删分区仍然需要对 `COMPONENT` 和 `PROJECT` 取 `ACCESS EXCLUSIVE`。**[#6343] 的死锁窗口依然开着。**」
- **B：保留外键，用 `DELETE` 代替分区删除做保留期。** 「**扔掉了分区的主要好处。**批量 `DELETE` 写出 autovacuum 必须回收的死元组，索引只涨不缩。」
- **C：把分区删除安排在安静时段。** 「是运维手段，不是架构手段。**跨多个时区有用户的部署没有全局安静时段。**」
- **D：删掉外键。**

决策是 D：

> We will follow solution **D**. The three foreign keys from `DEPENDENCYMETRICS` and `PROJECTMETRICS` to `COMPONENT` and `PROJECT` are dropped. **The partition retention task becomes the only mechanism that removes metric rows.**

**「分区保留任务成为移除 metric 行的唯一机制。」** 这句话把设计责任划得很清：既然删除路径只剩一条，那条路径就必须没有副作用。

### 6.1 代价：孤儿行，和一个不便宜的回退

> Metric rows can outlive their parent. Orphans are not reachable from the API and self-clean when their partition is dropped.
>
> A race between a metric insert and a parent delete now produces an orphan instead of an aborted insert. We accept this.

「metric 行可能比它的父记录活得久。**孤儿行从 API 不可达，并在它们的分区被删除时自我清理。**」

「metric 插入与父记录删除之间的竞态，现在产生一个孤儿而不是一次被中止的插入。**我们接受这一点。**」

ADR 里对孤儿的安全性有一段论证，值得记：

> Through the API, metrics rows are read only through a parent UUID. If the parent is gone, the API returns `404` before it touches the metric tables.
>
> `PORTFOLIOMETRICS_GLOBAL` inner-joins `PROJECT`, so orphan rows drop out at refresh.
>
> **No path in the application reads a metric row without first resolving its parent.**

「通过 API，metrics 行只经由父记录的 UUID 读取。父记录没了，API 在碰到 metrics 表之前就返回 `404`。」

「`PORTFOLIOMETRICS_GLOBAL` 内连接 `PROJECT`，所以孤儿行在刷新时自然掉出去。」

「**应用里没有任何一条路径会在不先解析父记录的情况下读 metric 行。**」

**这是「孤儿无害」的完整论证**：API 层够不着、组合快照层靠内连接自然过滤、保留期最终会清掉。

回退的代价 ADR 也写清楚了：

> Reversing the decision later is possible but not free. A re-added foreign key must use `ADD CONSTRAINT ... NOT VALID` followed by `VALIDATE CONSTRAINT` to avoid the same exclusive lock that motivated this change.
>
> `VALIDATE CONSTRAINT` also fails as soon as it hits an orphan. A reversal must therefore purge orphans first, with queries like `DELETE FROM "PROJECTMETRICS" WHERE "PROJECT_ID" NOT IN (SELECT "ID" FROM "PROJECT")` ... **Each purge writes dead tuples that autovacuum must reclaim, so the reversal is more disruptive than the original drop.**

「以后要回滚这个决定是可能的，但不免费。加回外键必须用 `ADD CONSTRAINT ... NOT VALID` 再 `VALIDATE CONSTRAINT`，以避开促成这次改动的那个排他锁。」

「`VALIDATE CONSTRAINT` 一碰到孤儿就失败。所以回退必须**先清孤儿**……**每次清理都写出 autovacuum 必须回收的死元组，所以回退比当初的删除更具破坏性。**」

**「回退比当初的删除更具破坏性」** ——一句让人记住的自我评价。

## 七、一份 ADR 里的实测数据：1 亿条 finding 上，排序要 90 秒

ADR-037（Accepted 2026-07-07）是这个系列里信息密度最高的一份 ADR，专门讲 portfolio 级的 finding 列表。

### 7.1 v4 的做法：根本不在数据库里分页

> For perspective: Dependency-Track v4 did not paginate these endpoints in the database *at all*. The queries ran without a limit, the server loaded the entire result set into memory, and cut the requested page out of it there. **Every request paid the cost of the full portfolio, *even for the first page*, and the server's memory capped how large a portfolio could get.** The v5 queries push pagination into the database, which raises that ceiling.

「v4 **根本没有在数据库里分页**。查询不带 limit，服务端把整个结果集读进内存，再在内存里切出请求的那一页。**每一次请求都要付整个组合的代价，*哪怕是第一页*，而且服务端的内存决定了组合能有多大。**」

### 7.2 v5 把分页下推进数据库，但排序列有问题

> In the default order, the list query walks an index and stops at the requested page. On a 100 million finding dataset, it returns in tens of milliseconds. However, the endpoints also offer ~15 sortable columns, and **some of the sort keys are computed at read time rather than stored**:
>
> * Severity and CVSS combine an analysis override with the vulnerability's own value.
> * EPSS is resolved through aliases (see ADR 022).
>
> **No index can cover a computed key.** Sorting by one forces the database to compute the key for *every* matching finding, and sort the whole set, before it can return the first page. On the same dataset, **sorting by severity does not finish within 90 seconds.** Unindexed filters behave the same way, as does access control that grants a user only a few projects.

「默认顺序下，列表查询走索引、在请求页处停下。在**1 亿条 finding** 的数据集上，**几十毫秒**返回。但这些端点还提供约 **15 个可排序列**，而**有些排序键是读时计算而非存储的**：严重度和 CVSS 是「分析覆盖值」与「漏洞自身值」的组合；EPSS 通过别名解析。

**没有索引能覆盖计算出来的键。** 按这种键排序会强迫数据库为*每一条匹配的 finding* 计算键值、并对整个集合排序，然后才能返回第一页。在同一个数据集上，**按严重度排序 90 秒不返回。**」

「没有索引能覆盖计算出来的键」这一句是整篇 ADR 的技术核心：**这不是配置问题，是可索引性的结构问题。**

### 7.3 五个方案，四种被否

ADR-037 的 Possible Solutions 逐条列了五个，每个的 Pro/Con 都很具体。

**A：把解析出来的字段反规范化到 finding 行上。**
> 1. EPSS reloads daily. In Postgres, an update rewrites the entire row, so the reload would rewrite tens of millions of rows every day.
> 2. Denormalizing only the stable fields (mainly the resolved severity) avoids the write cost, but **access control still forces a scan when a user only sees a small slice of the portfolio.**
> 3. All other computed sort keys would still need a timeout boundary, so the added write-path complexity does not buy a simpler system.

**B：物化视图，按计划刷新。**
> 1. A refresh recomputes the entire join, which is the very scan we want to avoid, now on a schedule. **Postgres has no incremental refresh.**
> 2. On the 100 million finding dataset, **the initial populate did not finish within tens of minutes.**
> 3. The view would often be refreshed more often than it is read.
> 4. The view's snapshot is stale between refreshes. This matters, because suppression and analysis state must be current.

「**PostgreSQL 没有增量刷新。**」这一条几乎单独判了物化视图的死刑。

**C：把页面改成异步报表。**
> 1. The page works fine for the large majority of deployments. **Turning it into a report downgrades everyone, only to accommodate the extreme tail.**

**D：从漏洞粒度驱动漏洞粒度的排序。**
> 1. Measured on the 100 million finding dataset: **the EPSS sort returns in about 1.3 seconds, where the finding-driven query does not finish within 120 seconds.**

这是**唯一带来数量级改善的方案**——120 秒 → 1.3 秒。但它的代价是：

> 1. For a user whose access only grants a small slice of the portfolio, the walk expands millions of rows to fill a single page, and does not finish either.
> 2. Serving both cases means routing on how many projects the user can see, **i.e. two query paths for one endpoint.**
> 3. It only covers vulnerability-grain sort keys, so **a timeout boundary is needed regardless.**

**E：外置搜索/分析库（OpenSearch、ClickHouse）。**
> 1. It requires new infrastructure. **We removed Kafka precisely to reduce the operational burden on users and on our community support (ADR 001), and are not willing to walk that back at this time.**
> 2. The synchronization pipeline is a system of its own, with its own failure modes and monitoring needs.
> 3. The synchronized copy is stale between syncs.

「**我们移除 Kafka 正是为了减少用户和社区支持的运维负担，现在不打算走回头路。**」

### 7.4 决策：把成本留在读路径上

> We will keep serving portfolio-wide finding lists from live queries, and degrade gracefully as data grows, rather than build a materialized, denormalized, or externally synchronized read model.
>
> All rejected options move the cost of the portfolio-wide scan off the request path, and pay for that with staleness, write amplification, or new infrastructure.
>
> **We keep the cost on the read path instead, where only the queries that need it pay for it.**

「我们继续用实时查询服务组合级 finding 列表，随数据增长优雅降级，而不是构建物化的、反规范化的或外部同步的读模型。

**所有被否的方案都把组合级扫描的成本挪出了请求路径，代价是陈旧、写放大或新基础设施。**

**我们把成本留在读路径上，这样只有需要它的查询才付这个代价。**」

兜底是全局查询超时：

> Expensive operations are bounded by the platform's global query timeout (`dt.datasource.query-timeout-ms`, 60 seconds per default). Requests that exceed it fail with `504` instead of hanging.

以及两句很诚实的话：

> **For a timed-out sort, there is no remediation we can offer.**

「**对于超时的排序，我们提供不了任何补救办法。**」

> **We acknowledge that this hand-waves the underlying mismatch rather than solving it.**

「**我们承认这是把底层的不匹配糊弄过去，而不是解决它。**」

**「hand-waves」这个词选得很准**——不是「暂时绕开」，是「糊弄」。这句自评比任何外部批评都更狠。

还有一个关于**过滤**的发现，很反直觉：

> We initially assumed that applying a filter would make an expensive sort viable again by shrinking the result. However, **measurement showed that filtering narrows what is *returned*, not what must be scanned and sorted.**

「我们最初以为加个过滤条件就能让昂贵的排序重新可行，因为结果集变小了。但**实测表明，过滤缩小的是*返回什么*，不是*必须扫描和排序什么*。**」

以及一个**匹配零行反而更糟**的坑：

> A filter that matches few or no rows breaks the default view for a different reason. The page walks an index until it has enough rows to return, so such a filter makes it walk the whole table. On the 100 million finding dataset, **an EPSS score filter matching nothing reads every finding and times out, even in the default order with the bounded count. We have no fix, because the database cannot know how many rows a filter matches without looking.**

「匹配很少或零行的过滤器会**以另一种方式**破坏默认视图。页面会一直走索引直到凑够要返回的行，所以这样的过滤器会让它走遍整张表。在 1 亿条 finding 的数据集上，**一个匹配不到任何东西的 EPSS 分数过滤器会读完每一条 finding 并且超时，哪怕在默认顺序 + 有界计数下也是。**我们没有解法，因为**数据库不实际看一眼就无法知道一个过滤器会匹配多少行**。」

**「匹配零行」是最坏的输入** ——这个反直觉的结论值得记住。

### 7.5 那些数字的适用范围

ADR 自己给了硬件前提，这一点很少有文档写：

> The numbers in this ADR come from a reference machine that gives Postgres **HDD storage and about 3 GB of cache, for a 45 GB dataset**. The scan-heavy numbers are therefore pessimistic. For the largest portfolios, more memory and faster storage are a legitimate part of the solution. While hardware does not change the growth curve, **it can be the difference between failing the timeout budget and fitting it.**

「本 ADR 里的数字来自一台参考机：PostgreSQL 用 **HDD 存储、约 3 GB 缓存，数据集 45 GB**。所以偏扫描的那些数字是**悲观**的。对最大的组合来说，更多内存和更快存储是解决方案的正当组成部分。硬件不改变增长曲线，但**它可能就是『超时预算装不下』和『刚好装得下』之间的差别**。」

**「参考机是 HDD + 3GB 缓存」** —— 换句话说，实际生产环境（NVMe、更多内存）上的数字会更好，但增长曲线不变。

### 7.6 v2 API 的方向

ADR 最后给出了长期解法的轮廓：

> The long-term answer remains the v2 finding endpoint. The v2 API already prescribes keyset pagination and a total that states its own type.
>
> * The flat list only offers sorts that a stored, indexed key can serve, so every offered sort stops early.
>   * GitHub's organization-wide alert list offers three stored sort keys and cursor pagination only.
>   * GitLab limits the counts on its vulnerability report to a fixed bound.
> * The grouped view moves to vulnerability grain. ... **Measured at ~1/10th of the reference dataset, the sorted grouped page drops from about 100 seconds to well under a second.**
> * Aggregates such as the affected project count are computed live, for the current page only. We do not store them. **Every write that touches a popular vulnerability would rewrite its stored count, which causes bloat and contention.**

「长期答案仍然是 v2 的 finding 端点。v2 API 已经规定了 keyset 分页和一个**自报类型的**总数。」

「分组视图移到漏洞粒度。……**在参考数据集约 1/10 的规模上测得，带排序的分组页面从大约 100 秒降到远低于一秒。**」

「像『受影响项目数』这样的聚合值**实时计算，只算当前页**。我们不存它们。**每一次触及热门漏洞的写入都会重写它存储的计数，造成膨胀和争用。**」

**「v1 没有解法，v2 才有」** —— 这是 ADR 的最终落点，也是这一节最诚实的地方。

## 八、顺带：持久化层的方向

这一系列讲的都是功能，但 v5 在数据访问层也做了一件大事。这条写在 `docs/PERSISTENCE.md` 里：

> Dependency-Track (currently) has two persistence layers:
>
> * JDO, implemented by DataNucleus, is inherited from Dependency-Track v4 and Alpine framework.
> * JDBI with raw SQL, which is what all new code uses.
>
> The strategic goal is to remove JDO entirely. With JDO, fetch groups and lazy loading decide which queries run, **which often causes performance and correctness issues**. JDO also needs bytecode enhancement at build time.
>
> With JDBI, every query is hand-crafted, so round trips are visible and can be batched. By writing SQL directly, we also get to tune queries, and leverage Postgres features that generic ORMs cannot.

「Dependency-Track（目前）有两层持久化：JDO（DataNucleus 实现，继承自 v4 和 Alpine 框架）和 **JDBI + 裸 SQL，所有新代码都走这个**。

战略目标是**彻底移除 JDO**。用 JDO 时，**fetch group 和惰性加载决定实际会跑哪些查询，这常常引发性能与正确性问题**；JDO 还需要构建期字节码增强。

用 JDBI，每个查询都是手写的，所以**往返次数是可见的、可以批量化**。直接写 SQL 也让我们能调优查询、用上通用 ORM 用不了的 PostgreSQL 特性。」

**「fetch group 和惰性加载决定实际会跑哪些查询」** ——这一句是 ORM 最经典的性能陷阱，也是这次迁移的技术理由。

文档还给了一条硬规则和几个坑：

> * Write new persistence code with JDBI and raw SQL. Don't add JDO entities, JDOQL queries, or `QueryManager` methods.
> * Code running inside a JDO transaction must not open its own JDBI handle. A separate handle uses a separate connection. It can't see uncommitted JDO changes, doesn't roll back with the JDO transaction, and holds a second connection from the pool.
> * Don't use `qm` inside the JDBI handle callback. After it, JDO objects loaded earlier don't reflect what JDBI wrote.

「在 JDO 事务里跑的代码**不能自己开 JDBI handle**。独立的 handle 用的是独立连接——它看不到未提交的 JDO 改动，不随 JDO 事务回滚，还占着池子里第二个连接。」

「**别在 JDBI handle 回调里用 `qm`。**在它之后，之前加载的 JDO 对象不反映 JDBI 写入的内容。」

**两套并存**，而且过渡期的坑写得很具体——这大概能解释为什么 `CelPolicyEngine` 里满地都是 `withJdbiHandle` / `useJdbiTransaction` / `inJdbiTransaction`。

## 九、小结

这一篇的账是这样记的。

**换来的**：finding 的归属从「谁第一个报的」变成「谁报过它」，配合软删除支撑 active/inactive 生命周期，**不丢审计轨迹**；组件策略的违规项复用了同一套审计模型（抑制 + 评论 + 分析状态），「收紧就加、放松就减」且轨迹两头都记；时序指标改成按天分区、只追加，**autovacuum 的工作量被圈住在当天**，保留期变成一次 `DROP PARTITION`；组合指标有两条路径，无限权读快照、受限走实时聚合；portfolio finding 列表的分页下推进数据库，1 亿条上默认排序几十毫秒。

**付出去的**：指标表磁盘占用变大（**1000 万成分 ⇒ 单日分区 2.3 GB**）；`LAST_OCCURRENCE` 的语义从「仍然有效」变成「首次被观测到」，字段名与语义脱节；为了能安全 `DROP PARTITION`，metrics 的外键被删掉，代价是**孤儿行**和**一个比当初删除更具破坏性的回退**；极端规模的组合级排序仍然会超时，官方对此的评语是「**我们承认这是把底层不匹配糊弄过去，而不是解决它**」；过滤条件匹配零行反而是最坏输入；ADR-013 的数据层记下了全部归属，但 REST API 仍然只报一条。

**还有几笔没算清的**：v1 的 finding 列表在超大规模组合上**没有解法**，只能等 v2；`compare_age` 之类的文档缺口（第四篇）；ADR-016 与实现的优先级方向矛盾（第四篇）；dex 与 task-scheduler 的调度边界（第二篇）；v5 搜索的具体实现（第一篇）。

**这个系列到这里结束。** 五篇串起来是一条线：**v5 把所有状态收进一个 PostgreSQL，把长任务交给自研的持久化执行引擎，把「写」和「送」的原子性交给事务性发件箱，把策略求值交给 CEL，把审计与时序的维护成本压到有界。** 每一处收敛都换来了能力，每一处收敛也都有明码标价的代价——官方在 ADR 里把那些代价写出来、包括自评「这是糊弄过去的」，是我读这个项目时最欣赏的地方。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| `COMPONENTS_VULNERABILITIES` 与 `FINDINGATTRIBUTION` 的表结构、`UNIQUE` 约束只允许一条归属、finding 无法安全移除的三步例子、不能直接删除 finding 的两条理由、改为记录全部 analyzer、软删除 `DELETED_AT`、主体记录不删、active/inactive 语义、REST API 仍只报一条归属、自动抑制被否掉的四条步骤与「适用性与抑制是两件事」 | [ADR-013：Finding status](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/013-finding-status.md) |
| 违规项是 `(成分, 项目, 条件)` 三元组上的事实、三档违规状态、`APPROVED`/`REJECTED`/`NOT_SET` 与「约定由团队自己定并写进文档」、「违规项开放可审计，像漏洞 finding 一样」、每次分析对账违规、收紧加违规放松减违规且轨迹两头都反映 | [About component policies](https://dependencytrack.github.io/docs/next/concepts/component-policies/)（`docs/concepts/component-policies.md`） |
| v4 指标表每小时往前推时间戳、无保留期、MVCC 下每天每对象约 24 个死行、三个方案的取舍、方案 C 的三条收益、「两种代价不对称」与「可预测可恢复的代价比自我喂养的代价更安全」、每行约 230 字节与 1000 万成分对应 2.3 GB 日分区、`LAST_OCCURRENCE` 语义改变、读某一天取「不晚于那天的最新一行」、ADR-029 建立在这个决定之上 | [ADR-032：Partition metrics tables](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/032-partition-metrics-tables.md) |
| 分区删除连带删除继承的外键约束、`ACCESS EXCLUSIVE` 与并发写的死锁（#6343）、风险为何小、外键的两处额外成本、四个方案的取舍、删掉外键与「分区保留成为移除 metric 行的唯一机制」、孤儿行不可达且自我清理、回退需要 `NOT VALID` + `VALIDATE CONSTRAINT` 且必须先清孤儿 | [ADR-029：Drop metrics foreign keys](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/029-drop-metrics-fks.md) |
| v4 完全不在数据库里分页、v5 默认排序在 1 亿条上几十毫秒、约 15 个可排序列与读时计算的键、「没有索引能覆盖计算出来的键」、按严重度排序 90 秒不返回、五个方案的逐条取舍、物化视图无增量刷新与首次填充几十分钟、EPSS 排序 1.3 秒 vs 120 秒、外置搜索库与「不愿走回头路」、决策与兜底超时、「没有索引能覆盖」之外的「没有补救办法」与「糊弄过去」的自评、过滤缩小的是返回而非扫描、零匹配过滤器是最坏输入、参考机是 HDD + 3GB 缓存、v2 API 的方向与实测 | [ADR-037：Portfolio finding lists live, not materialized](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/037-portfolio-finding-lists-live-not-materialized.md) |
| 快照而非增量、「漏掉一个事件就会污染整条序列」、两条写入时机与每小时 sweep、按天分区与保留期 90 天、组合级指标两条路径、集合项目不进快照以免重复计数、预计算路径最多滞后一个刷新周期 | [About time series metrics](https://dependencytrack.github.io/docs/next/concepts/time-series-metrics/)（`docs/concepts/time-series-metrics.md`） |
| JDO 与 JDBI 两层并存、移除 JDO 的理由（fetch group 与惰性加载决定实际执行的查询）、新代码一律用 JDBI、JDO 事务里不得自开 JDBI handle、不得在 handle 回调里用 `qm` | [Persistence](https://github.com/DependencyTrack/dependency-track/blob/main/docs/PERSISTENCE.md) |
| 「computed in PostgreSQL」这句官方措辞与实际口径的差异 | [About changes in v5](https://dependencytrack.github.io/docs/next/concepts/changes-in-v5/) |
