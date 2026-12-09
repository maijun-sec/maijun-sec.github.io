---
layout: article
title: "Dependency-Track v5 的事务性发件箱：「至少一次投递」是怎么来的，代价是什么"
date: 2026-08-20 11:50:00 +0800
tags: [SBOM, 架构设计, 消息可靠性]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：通知系统有个绕不开的老问题——业务逻辑改了数据库，同时还要发一条通知，这两件事怎么保证不脱节。v5 用**事务性发件箱（transactional outbox）**解决它：通知先写进同一张数据库里的 outbox 表，再由中继异步派发。
>
> 这篇讲这套设计的三个阶段、它当初**放弃**的那条路（PostgreSQL 逻辑复制）、为什么最终契约是「至少一次投递」而不是「恰好一次」，以及一个很实际的坑：**ADR-011 的正文至今还写着 Kafka，但正文已经过时了——必须连 follow-up 一起读。**
>
> v5 系列第三篇。前两篇是[单一数据面](/2026/07/16/dependency-track-v5-single-data-plane/)和[持久化执行引擎](/2026/08/06/dependency-track-v5-durable-execution/)。

<!--more-->

## 一、问题：双写

任何一个「改数据 + 发通知」的系统都会撞上双写问题（dual write problem）：

业务逻辑在一个事务里把项目状态改了，同时要往 outbox 表插一条通知记录。这一步是原子的——**数据和通知一起提交，要么都成，要么都败**。这正是事务性发件箱模式的核心。

但通知只是**写进表里**。真正把它送到 Slack、邮件、Webhook 是另一件事，而那件事**不可能在同一个事务里完成**——你要发 HTTP 请求，要等响应，要重试。

于是问题变成：**从「写进 outbox」到「送到目的地」这一段，怎么保证不丢？**

如果这一步由数据库自己来做呢？——这正是 ADR-011 最初的方案。

## 二、约束

ADR-011 没有单列「Requirements」一节（那是 ADR-002 的体例），它的约束散在 Context 和 Decision 里。梳理出来是四条。

**约束一：原子性必须保住。**

> To emit notifications, records are inserted into the `NOTIFICATION_OUTBOX` table. This can be done as part of the database transactions that also perform the "business logic", thus preventing the dual write problem.

「通知可以与执行业务逻辑的数据库事务**在同一个事务里**完成，从而避免双写问题。」

**约束二：不能为了原子性引入新的基础设施。**

这是 ADR-011 那个最初的方案被放弃的根本原因，而它背后还有第一篇那条更硬的约束——运行时依赖集必须全 OSS。

**约束三：通知不能悄悄消失。**

> The contract becomes at-least-once delivery: consumers must tolerate duplicates, but no event silently disappears mid-flight.

「契约变成**至少一次投递**：消费方必须能容忍重复，但**没有事件会在半路悄悄消失**。」

**约束四：用户写的表达式必须能在高吞吐管道里安全求值。**

这是 ADR-017（过滤表达式）里的原话：

> What is needed is a mechanism that is expressive enough to cover arbitrary notification properties, does not require code changes when new properties are added, and is safe to evaluate in a high-throughput notification pipeline.

「需要的是一个机制：表达力足以覆盖任意通知属性，新增属性时**不需要改代码**，并且**在高吞吐的通知管道里安全求值**。」

## 三、做法：三段式

### 3.1 整体形状

通知系统被切成三段：

> The notification system informs users and external systems about events occurring in the platform. It consists of three phases:
>
> 1. **Emission**: Writing notifications to an outbox table
> 2. **Relay**: Polling the outbox, routing notifications to matching rules, and scheduling workflows
> 3. **Publishing**: Delivering notifications to destination systems via durable workflows

```mermaid
flowchart LR
    subgraph Emission
        D["Domain logic"]
        O[("NOTIFICATION_OUTBOX")]
    end
    subgraph Relay
        R["Outbox relay"]
        RT["Router"]
    end
    subgraph Publishing
        W["dex engine"]
        P["Publishers"]
        E["External systems"]
    end

    D -->|"INSERT"| O
    R -->|"DELETE RETURNING"| O
    R --> RT
    RT -->|"Schedule workflow"| W
    W --> P
    P --> E
```

设计页说得很清楚这是在跟什么对齐：

> This design follows the transactional outbox pattern, as described in ADR-011. It enables atomic emission of notifications, **removing the need for external message brokers in the critical path**.

「这个设计遵循 ADR-011 描述的事务性发件箱模式。它让通知可以原子地发出，**从而把关键路径上的外部消息 broker 去掉**。」

**「去掉关键路径上的外部 broker」是这一整段设计的收益**。这和第一篇「把状态收进数据库」是同一条思路的延续：少一个需要单独运维的组件。

### 3.2 outbox 表长什么样

```mermaid
erDiagram
    NOTIFICATION_OUTBOX {
        UUID ID PK
        TIMESTAMPTZ TIMESTAMP
        TEXT SCOPE
        TEXT GROUP
        TEXT LEVEL
        BYTEA PAYLOAD
    }
```

六列。三个要点：

**`ID` 是 UUIDv7。**

> `ID` is a UUIDv7, ensuring both global uniqueness and sortability. The latter also makes it index-friendly.

「`ID` 是 UUIDv7，同时保证全局唯一与可排序。**后者还让它对索引友好。**」

可排序这件事在这里有实际用处：中继是按顺序取记录的，而 UUIDv7 的时间前缀天然有序。

**`PAYLOAD` 是 Protobuf 序列化的通知。**

**后四列是给调试和监控用的，而且官方承认它们帮助有限：**

> The columns `TIMESTAMP`, `SCOPE`, `GROUP`, and `LEVEL` are included for debugging and monitoring purposes. They are also part of the notification itself, but since `PAYLOAD` is not human-readable, that doesn't help much.

「`TIMESTAMP`、`SCOPE`、`GROUP`、`LEVEL` 这几列是为了调试和监控而设的。它们**也是通知本身的一部分**，但由于 `PAYLOAD` 不可读，帮助不大。」

「它们也是通知本身的一部分」——这句话其实很关键：这几列是**冗余的**，冗余的目的就是**让你能直接用 SQL 查 outbox 而不必解开 Protobuf**。

### 3.3 写入前先过滤

这一步容易被忽略，但它决定了 outbox 表的负载：

> To reduce load on the outbox table, the system only inserts a notification if *at least one* enabled alert could *potentially* match it. The `INSERT` operation runs this check using an `EXISTS` subquery against the `NOTIFICATIONRULE` table.

「为了降低 outbox 表的负载，系统**只有在至少一个启用的告警有可能匹配时**才插入通知。`INSERT` 操作用一个针对 `NOTIFICATIONRULE` 表的 `EXISTS` 子查询来做这个检查。」

> Notifications that have no matching rules drop immediately.

「没有匹配规则的通知**立即丢弃**。」

注意「有可能（potentially）」这个词——预过滤只做粗筛，它不判断过滤表达式；真正的表达式求值发生在派发时。

### 3.4 Relay：一轮事务的六个步骤

中继是 API server 里的一个后台进程，持续轮询 outbox 表。这一轮做的事，按架构设计页的时序图：

```mermaid
sequenceDiagram
    participant D as Database
    participant R as Relay
    participant RT as Router
    participant DE as dex engine

    activate R
    R ->> D: Begin TX
    R ->> D: Acquire advisory lock
    D -->> R: Lock acquired
    R ->> D: DELETE FROM NOTIFICATION_OUTBOX<br/>RETURNING PAYLOAD
    D -->> R: Notifications
    R ->> RT: Route notifications
    RT -->> R: Matched rules per notification
    R ->> DE: Schedule workflows (atomic)
    R ->> D: Commit TX
    deactivate R
```

**六步全在一个事务里**。注意第 4 步和第 7 步：`DELETE ... RETURNING` 把记录取出来（删即取），第 7 步「排程 workflow」标着 **(atomic)**——**删除与排程在同一个事务内**。

这正是「不丢」的关键：如果排程失败，事务回滚，通知**还在表里**，下一轮会重来。不会出现「记录被删了但任务没排上」的空洞。

轮询参数：

> The polling interval is configurable via `dt.notification.outbox-relay.poll-interval-ms`, and defaults to 1 second.

> Per default, the relay polls every 1 second for up to 100 notifications. Interval and batch size are configurable.

**默认每秒一轮，一轮最多 100 条。**

**并发控制用事务级 advisory lock：**

> Transaction-level advisory locks prevent concurrent relay cycles across API server instances. This ensures the relay processes notifications in approximately the order the system emitted them. Batch processing offsets the lack of concurrency.

「事务级 advisory lock 阻止多个 API server 实例并发执行中继轮次。这确保了中继**按系统发出通知的大致顺序**处理它们。批处理弥补了并发度的缺失。」

**用锁换顺序，是一次明确的取舍。** ADR-011 里说得更直接：

> Transaction-level advisory locks are used to prevent concurrent execution. We ideally want notifications to be relayed in the order in which they were emitted. If we were to do concurrent relays, we would lose this property. Limiting concurrency further reduces load on the database.

「事务级 advisory lock 用来防止并发执行。我们**理想上希望通知按发出顺序被中继**；如果并发中继，就会失去这个性质。**限制并发同时也降低了数据库负载。**」

**路由**这一步的条件有四条：

> * Its scope matches the notification's scope
> * Its level is equal to or less verbose than the notification's level
> * The notification's group is in the rule's configured groups
> * If the rule limits delivery to specific projects or tags, the notification's subject matches

路由用一条带 `UNNEST` 的 SQL 批量跑，减少数据库往返。

### 3.5 Publishing：交给 dex

每个匹配到至少一条规则的通知，中继会排一个 **Publish Notification** workflow：

> For each notification with *at least one* matched rule, the relay schedules a *Publish Notification* workflow. The workflow coordinates delivery for all matched rules.

**注意粒度：workflow 是「每个通知一个」，不是「每条规则一个」。** 一个 workflow 协调**所有**匹配规则的投递。

workflow 内部，**每条规则一个独立的 activity，并发执行**：

> A separate activity publishes each rule concurrently, allowing independent retries per rule. If delivery to one destination fails, it does not affect delivery to others.

「每条规则由一个独立的 activity 并发投递，因此**每条规则可以独立重试**。一个目的地投递失败不影响其他目的地。」

成功判据是个容易看漏的设计：

> A workflow succeeds if *at least one* rule's publishing succeeded. Conversely, if publishing for *all* rules failed, the entire workflow fails.

「**只要至少一条规则的投递成功，workflow 就成功**；反过来，如果所有规则的投递都失败，整个 workflow 才失败。」

这个「至少一条即成功」在第二篇讲 dex 的重试语义时值得记一笔：**一条通知配了三个目的地，两个挂了，workflow 仍然算成功**——因为第三个收到了。反过来说，**「workflow 成功」不代表所有目的地都收到了**。

### 3.6 大载荷走文件存储

> Notifications exceeding a configurable size threshold (default: 64KiB) move to file storage instead of passing directly to the durable execution engine. This prevents large payloads (for example, `PROJECT_VULN_ANALYSIS_COMPLETED`) from bloating the workflow history. The publishing workflow retrieves the notification from file storage and deletes the file upon completion.

「超过可配置大小阈值（**默认 64 KiB**）的通知会**移到文件存储**，而不是直接传给持久化执行引擎。这避免了大的载荷（例如 `PROJECT_VULN_ANALYSIS_COMPLETED`）把 workflow 历史撑大。发布 workflow 从文件存储取出通知，**完成后删除文件**。」

为什么是 64 KiB？因为第二篇讲过——**workflow 历史是按天分区的只追加表，重放成本随历史长度线性增长**。把大载荷塞进 workflow 参数等于往历史里灌数据。

ADR-011 的 follow-up 把这件事讲得更细：

> Large notifications are stored in file storage to keep the workflow history small. In that case, **only the file metadata is passed as the workflow argument**. Smaller notifications are passed inline.

「此时**只有文件元数据作为 workflow 参数传递**。较小的通知则内联传递。」

## 四、代价

### 4.1 至少一次，不是恰好一次——重复是契约的一部分

这是整个设计最核心的代价，而且**原因只有一句话**：

> The database transaction is committed *after* Kafka has acknowledged reception of records. This is necessary to achieve at-least-once semantics, but can lead to duplicate messages should the commit fail after Kafka has successfully acked records. **Notification consumers can use the new `id` field to de-duplicate on their end.**

「数据库事务是**在下游确认接收之后**才提交的。这是达成至少一次语义所必需的，但**如果提交失败而下游已经确认成功，就会产生重复消息**。通知消费方可以用新增的 `id` 字段**在自己去重**。」

看这个顺序：**先送达，后记账**。反过来做（先提交，再投递）就变成了「至多一次」——投递失败就永久丢了。选「至少一次」意味着**把重复的责任推给了消费方**。

所以 UUIDv7 的 `id` 字段有两个用途：一个是 outbox 表的主键，一个是**消费方的去重键**。ADR 里明确说通知的 Protobuf schema 也扩展了这个字段：

> The notification Protobuf schema is extended to also include the UUIDv7 ID.

**一个诚实的说明**：ADR-011 里从来没有出现过 "exactly-once" 这个词。它正面写的是 at-least-once 和 "can lead to duplicate messages"。「为什么不是恰好一次」是我的对照说法，不是官方措辞。

### 4.2 ADR-011 的正文已经过时，必须连 follow-up 一起读

这是本篇最实际的一个坑。

ADR-011 的状态行至今是：

> | Accepted | 2025-10-26 | @nscuro |

**正文末尾的 Consequences 一节还写着：**

> * Notifications can atomically be emitted as part of database transactions
> * **Kafka and the notification-publisher service remain unchanged for now**

「Kafka 和 notification-publisher 服务**暂时保持不变**。」

而文末有一个 follow-up 小节：

> ## Follow-up (2026-01-28)
>
> The Kafka step is gone. As planned in ADR-001 and ADR-002, notification publishing now runs on the dex engine. The relay no longer sends Kafka records. For each notification it routes, the relay starts a `PublishNotificationWorkflow` run in dex. Dex then delivers the notification to its destination, such as Slack, a webhook, or email. This replaces the old `notification-publisher` service.

「**Kafka 这一步没了。** 正如 ADR-001 和 ADR-002 中计划的，通知发布现在跑在 dex 引擎上。中继不再发送 Kafka 记录。对它路由的每条通知，中继在 dex 里启动一个 `PublishNotificationWorkflow` 运行。dex 随后把通知投递到目的地，比如 Slack、webhook 或邮件。**这取代了旧的 `notification-publisher` 服务。**」

**只引 ADR-011 的正文会得出一个完全错误的现状描述。**

这里还藏着一个日期上的细节：**小节标题里的「2026-01-28」是代码变更发生的日期**（Kafka 被移除），而**这段文字被补进 ADR 是在 2026 年 6 月**——ADR 目录里没有任何独立的修订文件，follow-up 就是 ADR-011 文件内的一个二级小节。而且 ADR 的状态行至今仍是 Accepted 2025-10-26，**没有修订记录**。

**读 ADR 的方法论**：ADR 是一份决策快照，不是活文档。有 follow-up 小节时，正文里的「Consequences」往往停留在决策当时的状态。

### 4.3 顺序性是用并发度换的

前面引过：中继用 advisory lock 保证「按发出顺序的大致顺序」处理，代价是「批处理弥补了并发度的缺失」。

两个后果：

- **中继是集群里的单点（逻辑上的）**。所有节点都在轮询，但只有拿到锁的那个在干活。吞吐上限由「一轮最多 100 条 / 每秒一轮」决定。
- **一轮 100 条的延迟**：一批通知要等这一批全部排完 workflow 才提交。

好消息是这个代价可以调：`dt.notification.outbox-relay.poll-interval-ms`（默认 1000）和 `dt.notification.outbox-relay.batch-size`（默认 100）都在配置里。

### 4.4 Kafka 还在，只是离开了关键路径

一个容易搞混的点：**Kafka 仍然是内置 publisher 的一种**。

> Built-in publishers include email, Kafka, Slack, Microsoft Teams, Jira, Webhook, and more.

「内置 publisher 包括 email、**Kafka**、Slack、Microsoft Teams、Jira、Webhook 等。」

也就是说：**Kafka 作为「目的地类型」还在，但作为「系统内部的中转环节」没了。** 这两件事经常被混为一谈——如果你看到「v5 去掉了 Kafka」，指的是内部那一步，不是你能不能发到 Kafka。

### 4.5 outbox 记录是删除式的

> Notifications are *deleted* from the `NOTIFICATION_OUTBOX` table upon successful relay. We don't have use-cases that would require keeping them around for longer. Should that requirement arise, we should look into partitioning of the `NOTIFICATION_OUTBOX` table.

「通知在中继成功后**从 `NOTIFICATION_OUTBOX` 表中删除**。我们没有需要把它们留更久的用例。**如果将来出现这种需求，就应该考虑给这张表做分区。**」

这是有意为之的设计：outbox 是**在途队列**，不是**审计日志**。想要审计，得去别处找。

### 4.6 fail-open：表达式坏了会过度通知

过滤表达式是 ADR-017 加的能力（下面 4.7），它的失败策略是**故意选的一边**：

> At dispatch time, if a filter expression fails to evaluate due to a runtime error, the rule matches the notification. This fail-open strategy ensures that a misconfigured expression causes **over-notification rather than silent suppression**. For a security system, **failing to deliver a notification is worse than delivering one too many**.

「派发时，如果过滤表达式因运行时错误而求值失败，该规则**匹配这条通知**。这个 fail-open 策略确保配置错误的表达式造成的是**过度通知而非静默抑制**。对一个安全系统来说，**投递失败比多投一条更糟**。」

概念页给了同样的理由，还多补了一句运维视角：

> Evaluation failures appear in the logs as warnings; an alert with an expression that consistently fails behaves as though it has no filter expression at all.

「求值失败会以 warning 出现在日志里；**一个表达式持续失败的告警，表现得就像它根本没有过滤表达式一样**。」

**这是一个刻意的取舍，代价明确**：表达式写错 ⇒ 你会收到本该被过滤掉的全部通知。好处是不会因为表达式写错而**悄悄收不到**关键告警。

顺带一提，告警过滤的**顺序**是固定的：

> 1. Scope, group, and level matching.
> 2. Project and tag restrictions, if the alert limits delivery to specific projects or tags.
> 3. The filter expression, if the alert has one.

> The platform runs the filter expression only after a notification has passed the preceding checks. Project and tag restrictions thus always apply, regardless of what the expression contains.

「平台**只在通知通过前面的检查之后**才运行过滤表达式。因此**不管表达式里写了什么，项目与标签限制总是生效**。」

ADR-017 给的理由是双重的：先跑便宜的过滤，以及**保证项目级访问限制无条件执行**。这一点在安全语义上很重要——表达式是用户写的，不能让它绕过访问控制。

### 4.7 过滤表达式本身的几条边界

顺带记一下（CEL 引擎本身是第四篇的主题，这里只记跟发件箱相关的边界）：

- **保存时校验**：「表达式会被编译并按 CEL 类型环境检查。如果无效，API 返回 RFC 9457 problem details 响应，带精确的错误位置（行、列、消息）。」
- **长度上限 2048 字符**：「表达式长度上限是 2048 字符，以防滥用，这对任何合理的过滤条件都够用。」
- **编译结果缓存**：「编译后的 CEL program 在内存中缓存（最多 256 条，TTL 一小时），以避免在多次通知派发中重复编译同一个表达式。缓存以表达式文本为 key，所以更新表达式会自然地让旧缓存项失效。」
- **向后兼容**：「过滤表达式是可选的。没有过滤表达式的规则行为与以前完全一致，保持完整向后兼容。」
- **文档里的一句话值得注意**：「通知过滤器可以访问上表中的变量和标准 CEL 库。**这个上下文不存在任何额外的自定义函数。**」——策略侧那套自定义函数在通知过滤里**不可用**。

### 4.8 和 dex 引擎的对照

这是本篇最值得记住的一条设计对照。

第二篇讲过，**dex 引擎自己不用 outbox**：

> Single transactional boundary in PostgreSQL | Appending history, transitioning run state, draining inbox, and emitting outbound messages all commit together. **No outbox.** | Tied to PostgreSQL. Cross-database transactions are not available.

而通知子系统用了。

**两者的差别就是「是不是在同一个事务边界里」**：

- dex 的历史追加、run 状态迁移、inbox 排空、出站消息发出——**四件事在一个事务里**，所以不需要 outbox。
- 通知的**写入**在业务事务里（原子），但**投递**在事务外（不可能原子），所以需要 outbox 把两个阶段接起来。

**「什么时候需要 outbox」的判据就是这一句**：当「写」和「送」没法放进同一个事务时，就需要一个中间表把两段接起来，并且接受「至少一次」这个契约。

## 五、小结

发件箱的账是这样记的。

**换来的**：通知的发出与业务变更原子绑定，双写问题消失；关键路径上不需要外部消息 broker；中继的删除与排程在同一事务内，不会出现「记录删了但任务没排上」的空洞；outbox 表带冗余的 `SCOPE`/`GROUP`/`LEVEL` 列，可以直接用 SQL 排查；大载荷走文件存储，不撑 workflow 历史；过滤表达式让告警能按通知内容的任意字段过滤，且新增字段不需要改代码。

**付出去的**：契约是至少一次，**重复由消费方用通知的 UUIDv7 `id` 去重**；用 advisory lock 换来了顺序性，代价是没有并发度；outbox 记录成功即删，不是审计日志；过滤表达式 fail-open，写错会导致过度通知；表达式有 2048 字符上限、编译结果缓存 1 小时；用户必须懂 CEL 语法和通知的 Protobuf 结构。

**还有几笔没算清的**：ADR-011 的正文与 follow-up 不一致，且没有修订记录，只能靠读者自己发现；过滤表达式究竟在路由层求值还是在发布 activity 里求值——架构页的路由条件里只有 scope/level/group/project-tag，没有过滤表达式，顺序只在概念页给出；消费端去重这条在官方文档里只有一句「可以用 `id` 字段去重」，没有说官方提供的 publisher 是否真的做了去重。

下一篇讲 **CEL 策略引擎**——同一套 CEL，三个上下文，三套完全不同的变量与函数。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 三段式（Emission / Relay / Publishing）、outbox 表结构与列的用途、写入前的 `EXISTS` 预过滤、Relay 的事务步骤与 advisory lock、轮询与批大小默认值、路由的四个匹配条件与 `UNNEST` 批量、大载荷 64 KiB 阈值与文件存储、Publishing 的 workflow 粒度与「至少一条成功」判据、内置 publisher 清单、activity 重试语义 | [Notifications（架构设计）](https://dependencytrack.github.io/docs/next/concepts/architecture/design/notifications/)（`DependencyTrack/docs` 仓 `docs/concepts/architecture/design/notifications.md`） |
| 最初用逻辑复制的决定与放弃的三条理由（绕过连接池直连、`REPLICATION` 权限是「security footgun」、复制槽不推进会撑爆磁盘）、outbox 表 schema 与列的用途说明、at-least-once 的成因与消费端用 `id` 去重、通知成功即删、follow-up（2026-01-28）与 Kafka 移除、正文 Consequences 仍写着 Kafka | [ADR-011：Notification outbox](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/011-notification-outbox.md) |
| 过滤表达式的选型理由（Protobuf 原生支持、新字段自动可用、语言本身安全）、七个可用变量与示例表达式、保存时校验与 RFC 9457、fail-open 的理由、过滤顺序、编译缓存 256 条 / 1 小时、2048 字符上限、向后兼容 | [ADR-017：Notification filter expressions](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/017-notification-filter-expressions.md) |
| 过滤顺序与 fail-open 的概念页表述、告警级别语义、作用域与分组、两种触发器 | [About notifications](https://dependencytrack.github.io/docs/next/concepts/notifications/)（`docs/concepts/notifications.md`） |
| 求值上下文变量表与类型、枚举常量写法、示例表达式、长度上限、保存时校验的位置报告、「这个上下文不存在任何额外的自定义函数」 | [Filter expressions](https://dependencytrack.github.io/docs/next/reference/notifications/filter-expressions/)（`docs/reference/notifications/filter-expressions.md`） |
| 通知在同一事务里写入事务性发件箱、由中继异步派发、至少一次投递的契约表述 | [About changes in v5](https://dependencytrack.github.io/docs/next/concepts/changes-in-v5/) |
