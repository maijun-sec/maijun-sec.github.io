---
layout: article
title: "Dependency-Track v5 的持久化执行引擎：为什么长任务能在崩溃后从断点继续"
date: 2026-08-06 10:40:00 +0800
tags: [SBOM, 架构设计, 任务调度]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：v4 的后台工作跑在一个内存队列上——重启就丢，多实例之间也不共享。v5 换成了一个自研的持久化执行引擎（正式名 **durable execution engine**，代码与配置里叫 `dex`）：它把每一步都记成事件，崩溃后靠重放历史继续跑。
>
> 这篇讲它是怎么选型的（为什么不用 Temporal、为什么不用现成的作业调度框架）、它怎么把「workflow 必须是确定性代码」这个要求落到架构里，以及它明码标价的五笔代价——**没有 fencing token、并发键不保证公平、批量缓冲拿延迟换吞吐、workflow task 的锁超时没有心跳兜底、事件用 Protobuf 所以人读不了**。
>
> v5 系列第二篇。地基在[第一篇](/2026/07/16/dependency-track-v5-single-data-plane/)，整体背景见[概览篇](/2026/07/02/dependency-track-v5-overview/)。

<!--more-->

## 一、问题：一个内存队列，和一种看不懂的架构

v4 的后台工作队列有两个毛病，ADR-002 一句话点完：

> Dependency-Track v4 used an in-memory queue, which is neither reliable (queued messages are lost on restart), nor cluster-friendly (queue is not shared by multiple instances).

**不可靠**：排队中的消息在重启时全丢。**不集群友好**：多个实例之间不共享队列——每个实例各排各的，重复劳动和互相看不见同时存在。

但 ADR-002 指出问题不止队列本身。丢掉 Kafka 依赖之后，他们缺的不只是「一个能把活派出去的队列」，而是**一种架构风格**：

> We also expressed having grown unhappy with the choreography-style architecture, as it complicates observability and is hard to grasp. A solution that is more akin to an orchestrator is desirable.

「编排式（choreography-style）」架构——各个服务各自订阅事件、各自往下走——**复杂、难观测、难以理解**。他们要的是一个编排器。

而 Dependency-Track 的主流程恰好是编排式最难处理的形状。看 ADR-002 画的 BOM 处理流程：

```mermaid
flowchart LR
    A@{ shape: circle, label: "Start" }
    B["BOM Ingestion"]
    C@{ shape: fork, label: "Fork" }
    D["Vulnerability Analysis"]
    E["Repository Metadata Analysis"]
    F@{ shape: join, label: "Join" }
    G["Policy Evaluation"]
    H["Metrics Update"]
    I@{ shape: dbl-circ, label: "Stop" }
    A --> B
    B --> C
    C --> D
    C --> E
    D --> F
    E --> F
    F --> G
    G --> H
    H --> I
```

两个分支并行（漏洞分析、仓库元数据分析），然后汇合，再往下串行。ADR-002 对这张图的注解很坦白：

> Workflow simplified for brevity. Omitted failure compensations and further fork-join patterns.
>
> In reality, *Vulnerability Analysis* would split into more steps, one for each enabled analyzer.

「为了简洁做了简化，省略了失败补偿和更多的 fork-join 模式。实际情况里，*Vulnerability Analysis* 还要拆成更多步骤，每个启用的分析器一个。」

而且每个步骤的耗时是**不确定的**：

> Each step is either I/O intensive, or relies on external systems. It is not practical to execute all steps synchronously. Depending on the size of the BOM and system load, an execution of this workflow can take anywhere from a few milliseconds, to multiple minutes.

几毫秒到几分钟。这不是能塞进一个 HTTP 请求里的东西。

## 二、约束：ADR-002 的需求清单

这一节是本篇的骨架。ADR-002 把需求写成了六条，每一条后来都在实现里留下了对应的机制——也留下了对应的缺口。

### 2.1 并发控制：workflow 实例是「工作单元」，不是「任务链」

> To prevent race conditions and redundant work, an instance of the *Project Analysis* workflow for any given project should prevent other instances of *Project Analysis* for the same project from executing concurrently. This should be true even if the *Project Analysis* is part of another workflow, e.g. *BOM Upload Processing*. As such, **workflow instances must be treated as dedicated units of work, rather than a simple chain of tasks**.

两句话说清了：**同一个项目的 Project Analysis 不能并发**（避免竞态和重复劳动），而且**即使它嵌在别的 workflow 里也一样**。

最后那句加粗的推论很重要——它直接否掉了「用任务链拼工作流」的做法。后面 2.6 节会看到，这正是选型时被否决的路线。

### 2.2 公平性：客户端触发的必须排在定时触发的前面

> Since workflows can be triggered as part of a client interaction (i.e. BOM upload, explicit request), *and* on schedule, it is critical that the former take precedence over the latter.

「正在给整个组合做定时分析的调度器，不应该让客户端收不到及时反馈。」

这一条直接对应实现里的**优先级**机制。但记住它——实现并没有完全兑现这条，第三、四节会说清楚差在哪。

紧接着的是队列隔离：

> We expect to run multiple types of workflows on the system. Many instances of workflow `A` being scheduled for execution should not cause execution of instances of workflow `B` to be delayed. **Work queues must be isolated.**

「很多个 A 类型的 workflow 在排队，不应该导致 B 类型的执行被拖慢。**工作队列必须隔离。**」

这条是后面那张 worker/queue 表的设计依据。

### 2.3 性能：吞吐比延迟重要，而且给出了数量级

这是整份 ADR 里最实的一段：

> Throughput is more important than latency for Dependency-Track. This is particularly true as we aim to raise the ceiling of how many projects we can support in a portfolio.

「对 Dependency-Track 来说，**吞吐比延迟更重要**。」

然后给出了具体的量级目标：

> If the execution of a single task takes longer than a second, it's acceptable for dequeueing of `N >= 1` tasks to take up to a few hundreds of milliseconds. Given proper indexing, autovacuum configuration, and fast disks, Postgres should support dequeue queries *well below* 100ms, even for very large queues.

> Assuming a portfolio of 100k projects, a queue depth of at least 100k tasks must be supported with little to no performance degradation as the bare minimum.

翻译成工程语言：**10 万项目的组合 ⇒ 队列深度至少 10 万，出队查询必须「远低于 100 毫秒」**。单任务执行超过一秒时，出队 N≥1 个任务花几百毫秒是可接受的。

这段话解释了很多设计选择为什么长成那样——比如为什么会有批量缓冲（第四节），为什么出队要用 `FOR NO KEY UPDATE SKIP LOCKED`。

最后一句确定了技术选型的基调：

> We chose to rely on Postgres. A relational, MVCC-based database. The workflow orchestration solution should avoid usage patterns that are suboptimal for Postgres (e.g. lots of small transactions), and make use of features that allow Postgres to operate more efficiently (e.g. batching, advisory locks, `FOR UPDATE SKIP LOCKED`, partitioned tables).

「**避免对 Postgres 不友好的用法（比如大量小事务），多用能让 Postgres 高效工作的特性（批处理、advisory lock、`FOR UPDATE SKIP LOCKED`、分区表）。**」

这段话是后面整篇文档的隐藏主线。

### 2.4 韧性：单步可重试，节点挂了工作不能丢

> We frequently interact with external systems which can experience temporary downtime, or enforce rate limiting, causing RPCs to fail or be rejected. In the majority of cases, retries are sufficient to recover from such failures.

> Individual workflow steps must be retryable. It should be possible to define a backoff strategy, as well as a limit after which no more retries will be attempted. A workflow step being retried should not block the execution of steps belonging to other workflow instances.

> In case of node failures, it is expected that uncompleted work is not lost, and will be picked up by the same node upon restart, or other nodes in the cluster.

三条：可重试；要能定义退避策略和重试上限；**一个步骤在重试时不能阻塞别的 workflow 实例的步骤**；节点挂了未完成的工作不能丢。

### 2.5 调度：要有 cron

> The orchestration system should allow us to schedule recurring workflow executions, e.g. using cron expressions.

> Ideally, the system would allow for schedules to be adjusted at runtime, instead of requiring a restart.

「理想情况下，系统应该允许运行时调整调度，而不是必须重启。」

这条后来**没有在 dex 里实现**——cron 跑在另一个独立的层上。第三节末尾会说这个边界问题。

### 2.6 可观测性：不能假设你能看日志

这条是整份 ADR 里最容易被忽略、但最能说明这个项目处境的一条：

> Based on interactions with the community, it is clear that not everyone is able or willing to operate infrastructure for centralized log monitoring and alerting. Further, it is very common for users, even administrative ones, to *not* have direct access to application logs.

> We can thus not rely on logging and metrics instrumentation to ensure observability. We need a solution that has observability built in, and allows us to expose it on the application layer.

「不是所有人都**有能力或愿意**运维集中式日志监控与告警设施。**即便是管理员，也常常拿不到应用日志。**」

所以他们不能靠日志和指标来保证可观测性——**需要一个把可观测性做进产品里的方案**。

这条约束直接解释了后面几个看起来奇怪的设计：为什么有独立的 management server（端口 9000，给 Prometheus 和 K8s 探针）、为什么 workflow run 的历史要按保留期存着（为了事后追查失败）、为什么 UI 上能看到 workflow run。

## 三、做法：为什么最后是自研

### 3.1 四个选项，选了第四个

ADR-002 的「Possible solutions」一节列了四类。

**A：作业调度框架**（db-scheduler、JobRunr、Quartz）。否决理由集中在两点：一是这些框架的 job chaining 是「路由单（routing slip）模式」，正是 v4 依赖的模型，而 ADR 的评价是「不可靠、有时还限制表达力」；二是**不支持 fork-join / scatter-gather**，而漏洞分析和仓库元数据分析必须并发跑。另外 JobRunr 的 chaining 只在商业 Pro 版有——「作为开源项目，我们不能用商业工具」。

**B：嵌入式工作流引擎**（COPPER、nFlow）。COPPER「靠序列化 Java 栈帧来实现持久化」，这导致工作流一改就处处受限，而且仓库半年没动静；nFlow 需要 Spring Framework，而项目不用 Spring。

**C：外部工作流引擎**（Temporal、Cadence）。这是最诱人的一个——

> Out of all external engines we encountered, [Temporal] is a perfect match. It supports everything we need, allows us to write workflows as code, and is open source.

「在我们遇到的所有外部引擎里，Temporal 是完美匹配。它支持我们需要的一切，允许把 workflow 写成代码，而且是开源的。」

**但还是被否决了**：

> But systems like the above are built so scale, and scale in such a way that can support entire enterprises in running their workflows on shared infrastructure. This is great, but comes with a lot of additional complexity that we can't justify to introduce. We just need something that supports our own use cases, without additional operational burden.

「这类系统是**为大规模而构建的**——按能支撑整个企业跑工作流的方式扩展。这固然很棒，但带来的额外复杂度我们**无法justify**。我们只需要一个支持我们自己用例、不增加运维负担的东西。」

**D：自研。** 理由链条是这样的：

> [Temporal] is a spiritual successor to Microsoft's [Durable Task Framework] (DTFx). DTFx is not an external service, but an embeddable library. Unfortunately, DTFx is written in C#, so we can not use it.

Temporal 是微软 Durable Task Framework 的精神继承者。DTFx 不是外部服务而是可嵌入库——但它是 C# 写的，用不了。微软后来做了 Go 移植版 `durabletask-go`，也有 Java SDK，但那是 sidecar 形态，「我们不想要外部服务，哪怕只是个 sidecar」。

而且 DTFx 系缺一些东西：

> There are also some features that the DTFx implementations do not offer, for example scheduling, prioritization, and concurrency control. But the foundation for everything else we want is there.

「DTFx 系实现不提供的能力，比如**调度、优先级、并发控制**。但其他一切的基础都在。」

所以计划是：

> * Build a Java-based, embeddable port of DTFx, roughly based on the logic of [durabletask-go].
> * Omit abstractions to support multiple storage backends, focus entirely on Postgres instead.
> * Omit features that we do not need to keep the porting effort low.
> * Build features we need on top of this foundation.

**做 Java 版可嵌入的 DTFx 移植；砍掉多存储后端的抽象，只专注 Postgres；砍掉不需要的功能以控制移植成本；在这个基础上补上自己需要的能力。**

决策一句话：

> We will follow option *D*.

这份 ADR 的状态是 **Accepted，2025-01-16**——比 ADR-020 早一年多。也就是说，「自研一个执行引擎」的决定比「换掉 Liquibase」早得多，动机也完全不同：前者是架构诉求，后者是许可证。

### 3.2 正式名，以及它借了谁的措辞

引擎的正式名字：

> The durable execution engine (abbreviated as `dex` in code and configuration) is an embedded engine that provides reliable, scalable execution of potentially long-running processes.

**durable execution engine**，代码与配置里缩写为 `dex`。不是 "persistent execution engine"——中文译成「持久化执行引擎」之后这层差别就看不见了，所以正文里要一直带着英文原名。

它的血统写在明面上：

> The engine draws from [Temporal] and Microsoft's [Durable Task Framework]. Purpose-built for Dependency-Track's requirements, and optimized for PostgreSQL.

连术语都借了：

> Because the engine draws heavily from [Temporal], it has adopted most of its concepts and wording. Some concepts have different names in other engines. For example, Durable Task uses *orchestration* instead of *workflow*.

「因为大量借鉴了 Temporal，它采用了大部分概念和措辞。有些概念在其他引擎里名字不同——比如 Durable Task 用 *orchestration* 而不是 *workflow*。」

### 3.3 核心机制：事件溯源 + 重放

> Like [Temporal], the engine records every completed step of a workflow as an event in the database. If a process crashes or restarts, the workflow automatically resumes from where it left off by replaying its event history.

**这就是「从断点继续」的全部秘密**：每完成一步就往数据库写一个事件；崩了就重放这些事件，把代码跑到原来的位置。

但这里有一个**硬约束**，也是这套模型最反直觉的地方：

> You write workflows as normal Java code, but they must be *deterministic and free of side effects* to enable reliable history replay. Their sole purpose is orchestration: sequencing and coordinating work, not performing it directly.

「workflow 是普通 Java 代码，但它必须**确定且无副作用**，才能可靠地重放历史。它的唯一职责是编排：排序和协调工作，**而不是亲自干活**。」

重放时会发生什么：

> During replay, the workflow code re-executes, but the engine skips side effects. The engine returns results of completed steps from the history instead.

「重放期间 workflow 代码会重新执行，但引擎会跳过副作用——它从历史里返回已完成步骤的结果。」

违反确定性的后果是直接失败：

> If the code asks for an activity that disagrees with the recorded history, the engine fails the run with a determinism error.

「如果代码请求的 activity 和历史里记录的不一致，引擎会让这次运行以**确定性错误**失败。」

这里有个值得体会的细节：**控制流必须确定性，副作用本身只需要幂等。** 引擎在「动作已执行」和「动作已记录」之间的那个时间窗里，替开发者承担了不确定性。

### 3.4 八个概念和两套语义

引擎的词汇表不长，但每个词都有精确含义。挑几个关键的：

| 概念 | 含义 |
| --- | --- |
| **workflow** | 一段步骤序列的正式描述。普通 Java 代码，确定性、无副作用 |
| **activity** | 一个**非确定性**操作的正式描述。所有 I/O 和外部系统交互都发生在这里 |
| **workflow run** | workflow 的一次执行。有唯一标识，携带完整事件历史 |
| **workflow instance** | workflow 的一个具体实例化。客户端启动时自己提供 instance ID |
| **task** | 引擎生成的、驱动进展的工作单元 |
| **task queue** | 具名队列。每个队列有类型（workflow / activity）、容量和深度 |
| **task worker** | 从队列取任务并执行的进程。**每个 worker 只轮询一个队列**，且只处理一类任务 |

两个关键语义：

**activity 是至少一次。**

> Activities run **at least once**: a worker that crashes mid-execution releases its lock by expiry, and another worker picks up the same task. Activities must be [idempotent].

「worker 执行到一半崩了，锁到期释放，另一个 worker 会捡起同一个任务。所以 **activity 必须幂等**。」

**workflow task 排队是至多一次。**

> A `(queue_name, workflow_run_id)` primary key on `dex_workflow_task` guarantees **at most one queued workflow task per run**. Work that arrives while a task is already queued needs no coalescing: concurrent inserts collide on the primary key.

「`(queue_name, workflow_run_id)` 主键保证**每个 run 至多一个排队中的 workflow task**。已有任务排队时到达的工作不需要合并——并发插入会在主键上撞车。」

这两层语义的分界很清楚：**activity 可能执行多次（所以要幂等）；workflow task 排队不会重复（主键保证）。**

### 3.5 八张 `dex_` 表

引擎的全部状态住在八张 PostgreSQL 表里，都带 `dex_` 前缀：

| 表 | 作用 | 备注 |
| --- | --- | --- |
| `dex_lease` | 选主用的租约 | `UNLOGGED`，设计上就是临时的 |
| `dex_workflow_run` | run 状态：状态、并发键、优先级、标签、粘性、生命周期戳 | **run 状态的真相源** |
| `dex_workflow_history` | 每个 run 的只追加事件日志，载荷是 Protobuf 序列化的 `WorkflowEvent` | 按 `workflow_run_id` 哈希分成 **8 个分区**，摊开顺序的 UUIDv7 插入 |
| `dex_workflow_inbox` | run 的待处理消息（外部事件、activity 完成、定时器触发） | `visible_from` 支持延迟投递 |
| `dex_workflow_task_queue` | workflow 队列的元数据：容量、状态（`ACTIVE` / `PAUSED`） | 调度器负责执行容量限制 |
| `dex_workflow_task` | 待执行的 workflow task | `UNLOGGED`，按队列 list 分区。**崩溃后由下次调度轮询重建** |
| `dex_activity_task_queue` | activity 队列的元数据 | 同 workflow 队列元数据表 |
| `dex_activity_task` | 待执行的 activity 调用，带参数、重试策略、尝试次数 | 按队列 list 分区（**是 logged 表**：参数和重试状态无法从历史重建） |

`dex_workflow_inbox` 被称作**引擎的消息路由织物**：

> `dex_workflow_inbox` is the engine's message-routing fabric. A run is eligible for scheduling **if and only if** it has at least one inbox row with `visible_from <= now()`.

「一个 run **当且仅当** inbox 里有一行 `visible_from <= now()` 时才可被调度。activity 完成、定时器触发、子 run 完成、外部事件、run 控制信号（取消/挂起/恢复）——全都流经 inbox。」

「当且仅当」这个措辞很重：**inbox 是唯一入口**。

### 3.6 崩溃恢复：没有恢复例程

这一段是整套设计里最漂亮的地方：

> After a crash, `dex_workflow_task` partitions lose their data (they are `UNLOGGED`). No explicit recovery routine runs: the scheduler's next poll cycle re-creates task rows for every run that still has visible inbox messages.

「崩溃后 `dex_workflow_task` 的分区会丢数据（它们是 `UNLOGGED`）。**不跑任何显式的恢复例程**——调度器的下一次轮询会为每一个仍有可见 inbox 消息的 run 重新创建任务行。」

**为什么不需要恢复例程**：因为真相源是 `dex_workflow_inbox` 和 `dex_workflow_history`，而那两张表是持久化的。`dex_workflow_task` 只是「现在该谁干活」的缓存，丢了重建就行。

对比 `dex_activity_task` 为什么是 logged 表，文档给了理由：

> logged: argument and retry state are not reconstructible from history

「参数和重试状态**无法从历史里重建**。」

### 3.7 两个调度器，和九个 worker

引擎有两个调度器，都只在 leader 节点上跑。

**workflow task scheduler** 挑 run 的条件有五条，写得非常精确：

> * Are in a non-terminal state (`CREATED`, `RUNNING`, or `SUSPENDED`).
> * Have at least one row in `dex_workflow_inbox` with `visible_from <= now()`.
> * Do not already have a row in `dex_workflow_task` for this queue.
> * Respect concurrency-key serialization: if the run is in `CREATED` state and has a `concurrency_key`, it must be the highest-priority `CREATED` run for that key, no other run with that key is `RUNNING` or `SUSPENDED`, and no task for that key is already queued.
> * Do not push the queue past its `capacity`.

**activity task scheduler** 干的活不一样——它只做状态迁移：

> The scheduler transitions tasks from `CREATED` to `QUEUED` status, making them visible to workers.

为什么要分两阶段？因为重试延迟靠 `visible_from` 表达：`CREATED` 状态且 `visible_from` 在未来的任务还不该被执行。

> Because scheduler invocations and worker invocations may all access `dex_activity_task` concurrently, the scheduler uses `FOR NO KEY UPDATE SKIP LOCKED` to avoid lock contention and deadlocks across queues.

这就是 ADR-002 里点名的那个 Postgres 友好用法。

worker 与队列的对应关系（默认并发）：

| Worker 类型 | Worker 名 | 队列 | 默认并发 |
| --- | --- | --- | --- |
| `workflow-worker` | `default` | `default` | 100 |
| `activity-worker` | `default` | `default` | 25 |
| `activity-worker` | `vuln-analysis` | `vuln-analyses` | 10 |
| `activity-worker` | `artifact-import` | `artifact-imports` | 5 |
| `activity-worker` | `package-metadata-resolution` | `package-metadata-resolutions` | 3 |
| `activity-worker` | `notification` | `notifications` | 5 |
| `activity-worker` | `vuln-analysis-reconciliation` | `vuln-analysis-reconciliations` | 5 |
| `activity-worker` | `policy-evaluation` | `policy-evaluations` | 5 |
| `activity-worker` | `metrics-update` | `metrics-updates` | 5 |

队列的默认容量：两个 `default`（workflow 与 activity 各一个）都是 **1000**，其余七个 activity 队列都是 **25**。

这里有三个值得记的概念，因为它们不是同一个东西：

> - **Capacity** is the upper limit on pending tasks for a queue, enforced across the cluster.
> - **Depth** is the number of tasks currently pending in the queue, from zero to capacity. Each cycle, the scheduler creates up to `capacity - depth` new tasks, so depth never exceeds capacity.
> - **Backlog** applies to activity queues only. Workflow execution creates activity tasks directly, independently of the scheduler, so tasks can pile up in the `CREATED` state faster than the activity task scheduler moves them into the queue.

**backlog 只对 activity 队列有意义**：workflow 执行时是直接创建 activity 任务的，不经过调度器，所以 `CREATED` 状态的任务可能堆积得比调度器搬走它们更快。这就是 backlog。有专门的指标 `dt_dex_engine_activity_task_queue_backlog` 用来做扩容决策。

### 3.8 集群怎么协调：只靠数据库

部署拓扑页把这一条讲得很干脆：

> API server instances coordinate only through PostgreSQL. Instances do not need network connectivity to each other, only to PostgreSQL and to file storage. The cluster runs no peer-to-peer protocol, no gossip, and no `LISTEN` / `NOTIFY`.

「API server 实例**只通过 PostgreSQL 协调**。实例之间不需要网络互通，只需要能连到 PostgreSQL 和文件存储。这个集群**不跑任何点对点协议、不跑 gossip、不跑 `LISTEN` / `NOTIFY`**。」

由此推出三条运维后果：集群可以跨可用区、跨网络命名空间、跨 VPC；增删实例不需要任何对等配置；**实例之间的网络分区是不可见的**——每一侧各自独立地观察它能从数据库读到的东西。

引擎明确评估并否决了 `LISTEN`/`NOTIFY`：

> The engine evaluated and rejected `LISTEN` / `NOTIFY` because:
>
> * `LISTEN` requires a persistent, direct connection to the database, which does not play well with connection poolers.
> * > When a NOTIFY query is issued during a transaction, it acquires a global lock on the entire database […] during the commit phase of the transaction, effectively serializing all commits.

第一条是工程原因（`LISTEN` 需要一条持久直连，和连接池不兼容），第二条是**性能原因**——文档直接引了外部文章：「当 NOTIFY 查询在事务中发出时，它会在事务提交阶段对整个数据库取一把全局锁，**有效地串行化所有提交**。」

替代方案是「轮询 + 进程内唤醒」：

> Workers wake the scheduler immediately after they finish a task, so idle latency stays low without `LISTEN`/`NOTIFY`. These wake-ups are intra-node only: a worker on node B cannot wake a scheduler on node A.

「worker 干完活立刻唤醒调度器，所以空闲延迟仍然很低。**但这些唤醒只在节点内生效**——B 节点的 worker 唤不醒 A 节点的调度器。」

这一句的代价是明确的：**跨节点的空闲延迟只能靠轮询间隔兜底**，默认 100 毫秒。

### 3.9 dex 和 `dt.task-scheduler` 的分工，以及一处文档说不清的边界

v4 的定时任务没有消失。v5 有一层独立的 `dt.task-scheduler`：

> The task scheduler triggers recurring background activities like vulnerability data source mirroring, integration uploads, metric updates, and maintenance sweeps. Many tasks enqueue work for the durable execution engine (dex), which executes workflows and other asynchronous processing.

每个任务的调度式来自 `dt.task.<name>.cron`，五段式 UNIX cron，**全部用 UTC**：

```ini
dt.task.nvd-vuln-data-source-mirror.cron=30 3 * * *
```

内置的周期任务有 **19 个**，默认 cron 从 `* * * * *`（每分钟的定时通知派发）到 `0 */12 * * *`（每 12 小时的标签维护、包元数据维护）不等。完整清单见 task-scheduler 配置页，这里只摘几个有代表性的：portfolio 指标更新 `10 * * * *`、漏洞指标更新 `0 */6 * * *`、NVD 镜像 `0 4 * * *`、GitHub Advisories 镜像 `0 2 * * *`、OSV 镜像 `0 3 * * *`、EPSS 镜像 `0 1 * * *`、策略 bundle 同步 `*/15 * * * *`。

有意思的是官方对 `threads` 这个参数的评价：

> Because the durable execution engine performs most asynchronous work, this is rarely the right knob to tune.

「因为大部分异步工作是由持久化执行引擎干的，**这个参数很少是你该调的旋钮**。」

**但 dex 与 task-scheduler 之间的边界，官方文档确实没说清。** 这是本系列目前的一个未解缺口，原因有三层：

1. **ADR-002 期望的是 dex 内建 cron。** 需求那节写的是「编排系统应当允许我们调度周期性的 workflow 执行，比如用 cron 表达式」。而实现把 cron 放在了独立的 `dt.task-scheduler` 层，dex 并不提供定时器入口给业务方用。

2. **两个调度器用的是两套互不相干的协调机制。** task-scheduler 页明确说：

   > The scheduler coordinates execution through the database, so each due task runs on exactly one node **without requiring leader election**.

   「调度器通过数据库协调执行，所以每个到期的任务恰好在一个节点上运行，**不需要 leader election**。」

   而 dex 用的是 `dex_lease` 租约选主。**两套机制之间是什么关系，两页文档都没画出来。**

3. **两边都只是一半。** task-scheduler 页说「许多任务会为 dex 排程工作」，但没说哪些 `dt.task.*` 是 dex workflow、哪些只是普通 Java 定时任务。

所以「scheduler 管何时触发、dex 管怎么执行」这个概括是**我自己的归纳，不是官方措辞**。能确定的只有：cron 层负责按时间触发，dex 负责执行它排进去的工作。

## 四、代价：五笔明码标价的账

### 4.1 没有 fencing token，选主有一个短暂的重叠窗口

选主机制本身很简单：`dex_lease` 表里每行是一个具名租约，一条原子语句覆盖三种情况——没有租约就创建、已经是自己就续期、别人持有但已过期就接管。

但有一个警告：

> The lease grants leadership but does not produce a fencing token that the database validates on every write. A leader that pauses long enough to lose its lease cannot retract work that is already in flight, so a brief overlap with the new leader is possible.

「租约授予了领导权，但**不产生一个由数据库在每次写入时校验的 fencing token**。一个暂停过久、因而失去租约的 leader，**无法收回已经在途中的工作**，所以与新 leader 的短暂重叠是可能的。」

引擎用了一个替代方案：

> The engine instead relies on unique partial indexes on `dex_workflow_run` as a de-facto fencing layer: a duplicate scheduler can never produce two concurrently-executing runs that share a concurrency key, because the database rejects the second `RUNNING` transition.

「引擎转而依赖 `dex_workflow_run` 上的**唯一部分索引**作为事实上的围栏层：一个重复的调度器永远不可能造出两个并发执行、共享同一个并发键的 run，因为数据库会拒绝第二次 `RUNNING` 状态迁移。」

**这是一个聪明的替代，但它不是等价的。** 围栏只覆盖「并发键」这一条轴。文档自己列出了重叠窗口的可观察症状：

> Observable symptoms during a split-brain window are constraint-violation errors on the losing node, brief overruns of queue capacity (each leader sees its own snapshot of queue depth), and repeated work in maintenance batches (idempotent and harmless). Correctness of run execution is preserved. Throttling and observability are eventually consistent.

「脑裂窗口内的可观察症状：落败节点上的约束冲突错误、队列容量的短暂超限（每个 leader 只看到自己的队列深度快照）、以及维护批次的重复执行（幂等无害）。**run 执行的正确性得以保持**；限流与可观测性是最终一致的。」

「正确性保持、限流和可观测性最终一致」——这是官方对自己这套围栏的定性。

另外，`dex_lease` 是 UNLOGGED 表：

> Leases are ephemeral by design: losing them on a database restart is acceptable, since every node re-claims on its next attempt.

「租约**设计上就是临时的**：数据库重启时丢掉它们是可以接受的，因为每个节点下次尝试时会重新认领。」

### 4.2 并发键不保证公平——需求 2.2 没有被完全兑现

ADR-002 需求里写的是「客户端交互触发的分析必须优先于定时分析」，并且「工作队列必须隔离」。

第一件事兑现了：队列确实隔离，而且每个队列有独立的容量，满了就停止创建新任务（背压）。

**第二件没完全兑现。** 并发键这一层的排序规则是：

> Among `CREATED` runs with the same key, the scheduler dispatches in order of `(priority DESC, id ASC)`. A continuous stream of higher-priority runs for the same key can permanently starve lower-priority ones. **Concurrency keys serialize execution. They do not provide fairness.**

「在同键的 `CREATED` run 中，调度器按 `(priority DESC, id ASC)` 派发。同一个键上持续不断的高优先级 run 可以**永久饿死**低优先级的那些。**并发键序列化执行，但不提供公平性。**」

「永久饿死」这四个字是官方自己写的。文档的「Distinguishing choices」表里也把这一行列为取舍：

> Concurrency-key serialization as a first-class primitive | Per-key in-order execution as an engine primitive, enforced at the database via a unique partial index. Application code doesn't reinvent it. | No fairness across keys. Skewed priority can starve lower-priority runs sharing a key.

「收益：同键内按序执行成为引擎原语，由数据库的唯一部分索引强制，应用代码不用自己造。**代价：键之间没有公平性；优先级倾斜会饿死共享同一个键的低优先级 run。**」

**这正是 ADR-002 那条「客户端触发优先于定时触发」需求的一个缺口**：如果定时分析和高优先级的客户端请求共享同一个并发键，且高优先级请求源源不断，定时分析会一直排不上。

### 4.3 批量缓冲：拿延迟换吞吐，代价写得很直白

这一节的设计动机很有意思——它是**主动利用**一个无法消除的风险：

> A property all durable execution engines share is that there is always a time window between an action (for example, issuing an HTTP request) having been *performed* and its outcome having been *recorded* (for example, by writing it to a database). If recording the outcome fails, the engine has to assume that the action itself has never happened. No mechanism exists to make this atomic. This is one reason actions should be idempotent, so they remain safe to execute more than once. **The engine takes advantage of this inherent risk and uses buffering inside exactly that time window.**

「所有持久化执行引擎共有一个性质：总有一个时间窗，夹在『动作已被执行』和『结果已被记录』之间。如果记录失败，引擎只能假设这个动作从来没发生过。没有机制能让这两件事原子化。这也是动作应当幂等的原因之一——这样重复执行也安全。**引擎利用了这个固有风险，恰好在那个时间窗里做缓冲。**」

「恰好在那个时间窗里做缓冲」——这个说法很直白：**在引擎本来就无法保证原子性的地方，选择了吞吐而不是正确性**。

官方自己把这条取舍列成了 note：

> This is a trade-off that values throughput over latency, and efficiency over correctness:
>
>   * Throughput improves, but end-to-end latency increases by up to one flush interval.
>   * Flushing writes in batches comes with the risk of an increased blast radius on failure.

「这是一个**牺牲正确性换效率、牺牲延迟换吞吐**的取舍：吞吐提升，但端到端延迟最多增加一个 flush 周期；批量写入在失败时带来更大的爆炸半径。」

理由是这套系统的业务形态：

> Dependency-Track is not a latency-sensitive system. Waiting a few seconds for a workflow to complete is acceptable. Avoiding many small transactions that spike CPU and I/O on the database matters more.

「Dependency-Track **不是延迟敏感系统**。等几秒让一个 workflow 跑完是可以接受的。避免大量在数据库上打出 CPU 和 I/O 尖峰的小事务更重要。」

缓冲有三条独立路径：activity task 心跳、外部事件、任务事件。其中**任务事件缓冲是引擎的主提交路径**——workflow task 完成（追加历史、更新 run 状态、删任务、发出 inbox 消息、创建 activity task）和 activity task 完成都走它。

每个缓冲都配了熔断器。熔断打开后的行为值得注意：

> Newly submitted items fail fast instead of queuing indefinitely. Delivery is best-effort while the breaker is open. The engine surfaces the failure rather than absorbing it silently.

「新提交的项目**快速失败**，而不是无限排队。熔断打开期间投递是尽力而为的。**引擎把失败暴露出来，而不是默默吞掉。**」

以及背压的传导：

> Task workers whose completions or heartbeats flow through the affected buffer stop polling the database for new work. Workflow workers gate on the task-event buffer. Activity workers gate on both the task-event and heartbeat buffers. This propagates backpressure all the way up to the task tables: an unhealthy database stops handing out more work until the breaker recovers.

「完成或心跳要经过受影响缓冲的 worker 会**停止轮询数据库取新活**。这个背压一路传导到任务表：一个不健康的数据库会停止发放更多工作，直到熔断器恢复。」

设计得不错：**数据库出问题时，引擎不是继续傻干，而是主动停止领活。**

### 4.4 workflow task 的锁超时没有心跳兜底

activity task 可以心跳续锁：

> Long-running activities can heartbeat to extend their lock. Heartbeats flow through the heartbeat buffer and update `locked_until` in batches.

**workflow task 不行。**

> Workflow tasks do not support heartbeats, so the lock timeout must be long enough to cover the workflow body's wall-clock budget. **Values too short cause spurious re-execution. Values too long leave crashed work stuck.**

「workflow task 不支持心跳，所以锁超时必须足够覆盖 workflow 体的墙钟预算。**值太短会导致重复执行；值太长会让崩溃的工作卡住。**」

这是一个**没有好答案的旋钮**：调短了会重复执行（而且是「spurious」，不是幂等的重复——workflow 本身是确定性的，所以重复执行不会产生副作用，但会浪费资源并可能扰动状态机）；调长了崩溃恢复变慢。

（顺带一提，文档提到 `locked_until` 这个字段，但对 workflow task 来说，**它的注册期配置项名称和默认值在属性清单里查不到**——`dt.dex-engine.activity.lock-timeout-ms` 是 activity 的。）

### 4.5 workflow 作者必须懂确定性，而且演进很难

「Distinguishing choices」表里对第二行的取舍写得很直白：

> Workflows-as-code with deterministic replay | Fault-tolerant control flow indistinguishable from synchronous Java. No DSL, no message-shape design, no orchestration service. | **Workflow authors must understand determinism. Backward-compatible workflow evolution is non-trivial.**

「收益：容错的控制流与同步 Java 写起来没两样。没有 DSL，不用设计消息格式，不用编排服务。**代价：workflow 作者必须理解确定性；向后兼容的 workflow 演进不轻松。**」

「向后兼容的演进不轻松」这句尤其实在：**workflow 代码是长期运行的**，改一行逻辑可能让在途的 run 重放失败。这就是为什么引擎提供两个「逃生口」：

> **Side effects.** A side effect runs an arbitrary block of code once, records the result as a `SideEffectExecuted` event, and returns the recorded value on every later replay. This is how non-deterministic values such as generated identifiers or timestamps enter a workflow without breaking replay.

> **Continue-as-new.** Continue-as-new truncates the run's event history, increments a `continued_as_new_generation` counter on the run, and starts a fresh execution with the same run metadata (workflow name, version, queue, concurrency key, instance ID, priority, labels) but a new argument. Because replay cost grows linearly with history length, continue-as-new is the mechanism by which long-lived workflows, such as periodic schedulers, keep history bounded.

两个逃生口的分工很清楚：**side effect** 解决「我需要一个不确定的值」（生成 ID、时间戳）；**continue-as-new** 解决「我的历史太长」——重放成本随历史长度线性增长，长跑的 workflow（比如周期调度器）靠它把历史截断。

### 4.6 事件是 Protobuf，所以人读不了

> Protobuf serialization of events, arguments, and results. Compact and schema-evolvable. **Trade-off: events are not human-readable when inspecting tables.**

「Protobuf 序列化事件、参数和结果。紧凑且模式可演进。**代价：查表时事件不是人类可读的。**」

这一条对运维是真影响：**你想排查一个跑挂的 workflow，第一步通常是看历史事件——而那是一堆二进制。** 这也解释了 2.6 节那条约束（不能依赖日志）为什么难办。

### 4.7 dex 引擎自己不用 outbox——这和第三篇正好对照

「Distinguishing choices」表里第三行：

> Single transactional boundary in PostgreSQL | Appending history, transitioning run state, draining inbox, and emitting outbound messages all commit together. **No outbox.** | Tied to PostgreSQL. Cross-database transactions are not available.

「收益：追加历史、迁移 run 状态、排空 inbox、发出出站消息，**全部一起提交**。**不用 outbox。** 代价：绑定 PostgreSQL，跨库事务不可用。」

**dex 引擎没有 outbox。** 因为它把一切都放在同一个数据库边界里，一个事务就够。

而**通知子系统用了 outbox**——那正是第三篇的主题。两套并存，正好对照：**当你的东西不在同一个事务边界里时，就需要 outbox；当它在时，outbox 是多余的。**

### 4.8 instance ID 的唯一性只是软保证

这一条容易被忽略，因为文档第一句写得很绝对：

> Instances can execute more than once, but only a single execution in non-terminal state can exist at any given moment.

「实例可以执行多次，但任一时刻只能存在一个非终态的执行。」

紧接着的是限定条件：

> The uniqueness constraint on the instance ID applies only to runs in non-terminal state. **Two callers racing to start a workflow with the same instance ID immediately after a previous run terminated may both succeed.** Instance-ID uniqueness is a soft guarantee scoped to non-terminal runs, not a global lock across all generations.

「instance ID 上的唯一性约束**只作用于非终态的 run**。**两个调用方在上一次运行刚终止后竞争着用同一个 instance ID 启动 workflow，可能双双成功。** instance ID 的唯一性是限定在非终态 run 上的**软保证**，不是跨所有代次的全局锁。」

这个能力本身很好用：

> Whoever creates runs (a UI action, an API client, an internal scheduler) thus has a natural idempotency primitive: choosing a meaningful instance ID (for example, a project identifier) collapses repeated triggers into a single in-flight run.

「因此，创建 run 的人（UI 操作、API 客户端、内部调度器）天然有了一个**幂等原语**：选一个有意义的 instance ID（比如项目标识），就能把重复触发折叠成一次在途运行。」

「用户反复点同一个按钮」这种经典问题在这里有了解法——但前提是那个 race 窗口恰好不落在你的路径上。

### 4.9 状态机比直觉少两条边

run 的状态机在文档里是张 mermaid 图：

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> RUNNING
    RUNNING --> SUSPENDED
    SUSPENDED --> RUNNING
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> CANCELED
    SUSPENDED --> CANCELED
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELED --> [*]
```

`CREATED`、`RUNNING`、`SUSPENDED` 是非终态；`COMPLETED`、`FAILED`、`CANCELED` 是终态——「a run never leaves a terminal state」。

**这张图比直觉少两条边**：`SUSPENDED` 只有两条出边（回到 `RUNNING`、或者 `CANCELED`），**没有 `SUSPENDED → COMPLETED` 或 `SUSPENDED → FAILED`**；也没有 `CREATED → CANCELED`。

这个细节的实际含义是：**一个挂起的 run 不能被取消以外的任何方式终止**。挂起之后要么恢复，要么取消——没法「挂起着标记为成功」。

## 五、小结

dex 这个引擎，账是这样记的。

**换来的**：崩溃后从断点继续（事件溯源 + 重放）；Web 与 worker 节点独立扩展；集群协调只靠数据库，不需要点对点协议、不需要 gossip、不需要 `LISTEN`/`NOTIFY`；队列隔离 + 集群级容量上限提供了可预测的背压；instance ID 提供了天然的幂等原语；workflow 写起来就是普通 Java 代码；引入了 side effect 和 continue-as-new 两个受控逃生口。

**付出去的**：没有 fencing token，选主有一个短暂的重叠窗口（围栏只覆盖并发键这一条轴）；并发键之间没有公平性，高优先级可以永久饿死低优先级；批量缓冲牺牲正确性换效率，端到端延迟最多增加一个 flush 周期；workflow task 的锁超时没有心跳兜底，太短重复执行、太长卡住崩溃的工作；workflow 作者必须懂确定性，且向后兼容的演进不轻松；事件用 Protobuf 所以查表不可读；引擎绑定 PostgreSQL，跨库事务不可用；instance ID 的唯一性只是软保证。

**还有几笔没算清的**：dex 与 `dt.task-scheduler` 的调度边界——ADR-002 期望 dex 内建 cron，实现把 cron 放在独立的一层，两套协调机制的关系官方文档没说清；workflow task 的 `locked_until` 默认值在配置清单里查不到；`dex_workflow_history` 的「只追加」没有对应的强制约束说明；没有公开的吞吐与内存基准。

下一篇讲**事务性发件箱**——同一套数据库边界内，怎么做到「不丢事件」。它是 dex 的直接对照物：**dex 自己不用 outbox，通知子系统用了。**

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 引擎定位与命名（durable execution engine / `dex`）、借用 Temporal 与 DTFx 的概念与措辞、workflow 的确定性与无副作用要求、重放机制与确定性错误、八张 `dex_` 表、inbox 作为消息路由织物、两个调度器与五个入队条件、at-least-once 与 at-most-once 两层语义、UNLOGGED 表与「不跑恢复例程」、leader election 与无 fencing token、并发键不保证公平、缓冲与熔断器、history cache 的定位、维护与保留、取消/挂起/恢复的最终一致性、六个取舍与实现技术清单、拒绝 `LISTEN`/`NOTIFY` 的两条理由 | [Durable execution](https://dependencytrack.github.io/docs/next/concepts/architecture/design/durable-execution/)（`DependencyTrack/docs` 仓 `docs/concepts/architecture/design/durable-execution.md`） |
| 需求六条（并发控制、公平性、性能与量级目标、韧性、调度、可观测性）、四个选项与各自否决理由、选型 D 的四条计划、「We will follow option *D*.」 | [ADR-002：Workflow Orchestration](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/002-workflow-orchestration.md) |
| worker 类型与默认并发、队列与默认容量、capacity / depth / backlog 三个概念、backlog 指标、运行时改容量 | [Durable Execution Engine](https://dependencytrack.github.io/docs/next/reference/configuration/dex-engine/)（`docs/reference/configuration/dex-engine.md`） |
| 定时任务与 dex 的分工、五段式 UTC cron、19 个内置周期任务及默认 cron、`threads` 参数的官方评价、「不需要 leader election」 | [Task scheduler](https://dependencytrack.github.io/docs/next/reference/configuration/task-scheduler/)（`docs/reference/configuration/task-scheduler.md`） |
| 集群只通过 PostgreSQL 协调、无点对点协议 / 无 gossip / 无 `LISTEN`/`NOTIFY`、实例失败与全部实例失败的恢复路径 | [Deployment topology](https://dependencytrack.github.io/docs/next/concepts/architecture/deployment/)（`docs/concepts/architecture/deployment.md`） |
| 长任务跑在持久化执行引擎上、重启后从中断处继续、失败步骤按指数退避自动重试 | [About changes in v5](https://dependencytrack.github.io/docs/next/concepts/changes-in-v5/) |
