---
layout: article
title: "[AetherCode] AI Agent 中的 checkpoint：能撤销什么，不能撤销什么"
date: 2026-12-01 17:00:00 +0800
tags: [检查点, 智能体工程, 工程方法]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：现在几乎每个 AI 编程工具都自称有 checkpoint，但它到底是什么、能撤销什么、不能撤销什么，业界并没有统一说法。这篇分三段：先把两种不该混为一谈的 checkpoint 分开——**会话级撤销**（回合边界的工作目录快照 + 对话位置锚点）和**长周期任务的状态固化**（断点续跑）；再说清 checkpoint 真正的价值不是「多了个撤销键」，而是把**纠错成本**压到接近零，从而让你敢把更大的活交给 agent（用 CAIR 框架解释）；最后逐家对比 Claude Code / Cursor / OpenCode / Codex CLI 各自的做法与**共同的盲区**，以及一条不能绕开的铁律——不可逆的事必须在它发生前被挡住，事后回滚救不回来。最后讲 AetherCode 自己怎么实现 checkpoint，重点在三个真难题：**怎么知道文件「改之前长什么样」**、**落盘点为什么必须自包含**、以及**怎么把「只覆盖写工具」这个限制从文档挪到 wire 上**。

<!--more-->

## 一、checkpoint 到底是什么

### 先分清两种不该混为一谈的东西

中文语境里「检查点」经常被混着用，但在 agent 语境里至少有两种完全不同的东西：

**第一种：会话级撤销（session-scoped undo）。** 这就是 Claude Code 的 `/rewind`、Cursor 的 checkpoint、OpenCode 的 `/undo` 干的事。形态是：**在你发出一条新提示词的边界上，拍一张工作目录的快照，同时记住对话当时的位置**。之后你回到那个点，文件回到拍照那一刻的样子，对话也（或不）回到那一刻。

**第二种：长周期任务的状态固化（durable state checkpointing）。** 这是给「跑一小时的架构迁移」「跑一夜的批量处理」用的：把**完整的会话状态 + 环境状态**固化下来，进程被 Ctrl+C、终端被关掉、机器断电之后，重启能把任务**从中断处接着跑**，而不是从头再来。中文社区里讨论长周期 agent 的 checkpoint，基本都在讲这一种。

这两种的触发时机、存储对象、恢复目标都不一样。混起来谈最容易得出错误结论——比如以为「有了 checkpoint，任务崩了就能接着跑」。

本文主要讲第一种，因为它是直接面向人的交互；第二种会在第三节顺带提到 AetherCode 里的对应物。

### 为什么要有它：纠错成本决定你敢委派多少

有一个框架能把这件事讲透。LangChain 的 Assaf Elovic 和 Harrison Chase 提出过 **CAIR（Confidence in AI Results）**：

```
CAIR = Value ÷ (Risk × Correction)
```

- **Value**：AI 带来的收益——省下的时间、产出的代码、修掉的 bug；
- **Risk**：错误输出的潜在损害——数据丢了、有安全洞、构建挂了；
- **Correction**：修复错误要付出的**工作量**——手动回退、翻 git 考古、从头重写。

想让 agent 的置信度高，就要 Value 大、Risk 和 Correction 小。而 checkpoint 直接打击的就是 Correction 这一项。

没有 checkpoint，纠正一个跨几个文件的错误可能要几分钟手动回退；有 checkpoint，纠错降级成一次 rewind——**几秒**。这就是全部的差别，但这个差别会改变你的行为习惯：当纠错成本接近零，你才敢让 agent 去做更大的、更容易跑偏的改动，因为你反悔得起。

CAIR 那篇论文列了建立人机信任的五条原则，checkpoint 明确对应其中两条：

- **可逆性（Reversibility）**——「每一个动作都应该容易被撤销」。checkpoint 就是这条原则的字面实现。
- **后果隔离（Consequence Isolation）**——「限制任何单个动作的爆炸半径」。因为 checkpoint 精确到某个 prompt，错误的爆炸半径就被限制在「上一个检查点之后的改动」里。

所以 checkpoint 的价值不是「多了一个撤销键」，而是**它决定了你能把多大的权限交给 agent**。

### checkpoint、git commit、git worktree：三层，不是一种

这三种东西都被叫做「保存你的工作」，但它们防的是不同的故障，混起来是很多误解的来源：

| | 是什么 | 生命周期 | 防的是什么 |
| --- | --- | --- | --- |
| **checkpoint** | 会话级撤销，便宜、自动、临时 | 只活在一个会话里（Claude Code 默认约 30 天过期，Cursor 的只存在本机，OpenCode 的存在你的仓库之外） | 刚才那一轮跑飞了 |
| **git commit** | 持久、共享的历史 | 活得比会话、工具、甚至机器都久（push 之后） | 三个月后我要找回那个版本 |
| **git worktree** | **隔离**，不是撤销 | 一直 | 让「跑飞的那一轮」根本不需要被撤销 |

第三条是最容易被忽略的，但它恰恰最有用。checkpoint 是**事后**的补丁，worktree 是**事前**的隔离——它让一个 agent 的改动物理上跟另一个分开，所以爆炸半径从一开始就不存在。

组合起来的纪律很朴素：

1. **让 harness 每轮都做 checkpoint**（它本来就在做）；
2. **在工作到达值得保留的状态时就 commit**——这一步把临时的撤销变成持久的历史，并且**覆盖 checkpoint 在文件系统上漏掉的东西**，尤其是 shell 命令的改动；
3. **给每个 agent 独立的 worktree 或 clone**——这样「你回退不了的那一轮」的爆炸半径被关在笼子里。

第三点就是本博客早前那篇讲 git worktree 的主题；这篇补上的是三层里的第一层。

## 二、业界怎么做

### Claude Code：目前最完整的一套

Claude Code 的 checkpoint 文档是最详细的，值得逐条说。

**取点时机**：**每一条开启新轮次的提示词都会创建一个新检查点**。也就是快照取在「你按下回车、agent 还没动手」的那一刻——那一刻工作目录里的状态，正是这一轮即将改变的东西。

**存多少**：为会话中**最近的 100 个检查点**保留文件快照。淘汰逻辑有个细节：丢弃较旧的检查点时，会删除不再被任何剩余检查点引用的快照文件，**但每个文件的首个快照除外**。这是个引用计数式的设计——同一份文件被多个检查点引用时不能提前删。

**活多久**：检查点**与对话一起保存**，所以隔天恢复会话后 `/rewind` 仍然可用。文件快照默认在会话最后一次保存快照后约 **30 天**被清理，可以用 `cleanupPeriodDays` 调；回退到一个快照已被删掉的检查点会失败并显示 `No files were restored`。

**能做什么**：运行 `/rewind`（别名 `/undo`），或在提示词输入框为空时**按两次 Esc**，打开回退菜单。菜单列出你在会话期间发过的提示词，选一个位置，然后选动作：

| 动作 | 效果 |
| --- | --- |
| **Restore code and conversation** | 代码和对话都恢复到该位置 |
| **Restore conversation** | 回退到该消息，**保留当前代码** |
| **Restore code** | 还原文件更改，**保留对话** |
| **Summarize from here** | 把该位置**往后**的对话压缩成摘要，释放上下文窗口 |
| **Summarize up to here** | 把该位置**之前**的对话压缩成摘要，完整保留之后的消息 |
| **Never mind** | 返回列表，不做任何更改 |

两个代码恢复选项**只在所选检查点存在可还原的已跟踪文件更改时**才出现。恢复对话或选了 summarize 之后，那条消息里的原始提示词会**回到输入框**，方便你改一改再发。

最后那两个 summarize 选项常被低估——它们跟「撤销」无关，是**上下文管理**：长会话里把中间的调试过程压掉，保留开头的架构决定。

### Cursor：只回滚文件，不回滚对话

Cursor 的 Agent 在**做显著改动之前**自动创建 checkpoint，捕获它已修改文件的状态；你从聊天时间线恢复（或点早期请求上的 Restore Checkpoint）。

它的恢复是 Claude Code 的镜像：**只回退文件，不删除对话消息**。所以对话会继续，只是代码回到了之前的状态。

Cursor 文档说得也很直白：checkpoint 存在本地、和 git 分离，只跟踪 agent 的改动而不跟踪你的手工编辑，**它们不是版本控制系统**——用来撤销 agent 的改动，永久历史交给 git。

### OpenCode：用 git 对象库存快照，但不建 commit

OpenCode 的做法最有意思：**它在每个模型步骤周围做快照，存进一个独立的内部 git 对象数据库**（在自己的数据目录下），**不创建 commit、不移动分支**。于是它享受了 git 的内容寻址和去重，却不污染你的仓库历史。

它的 `/undo` 是**分阶段**的：先把回滚暂存，恢复那些被回退步骤改过的文件（这些步骤**新建**的文件会被删除），然后把你的提示词送回输入框让你改；如果不满意，`/redo` 可以在你重新提交前取消这次暂存的回滚。

两个硬条件：**快照默认开启但需要一个 git 仓库**——不在仓库里时，`/undo` 能回退对话，但没有文件状态可恢复。另外它明确划了范围：**shell 的副作用（进程、网络调用、数据库）以及 git 状态本身都不反转**，超过 2 MiB 的未跟踪文件不捕获。

### Codex CLI 与 Antigravity：只回滚对话，文件交给 git

OpenAI 的 Codex CLI 截至 2026 年 10 月的官方命令集里**没有 checkpoint 恢复**：slash 命令参考里只有 `/fork`（把一个聊天复制成新聊天）和一个 `/diff`。它曾经有过一个实验性的 `/undo`（从快照恢复文件状态），在 2026 年初的构建里出现过，后来被移除了。所以今天 Codex 的回滚路径就是 git：**在有风险的轮次之前先 commit，搞砸了就 revert**。

Google 的 Antigravity CLI 文档化了 `/rewind`（别名 `/undo`），但它是**对话命令**：把对话历史回滚到之前某条消息；`/fork` 把线程克隆成并行会话，`/diff` 打开改动查看器。同样没有文件状态恢复。

### 对比

| | Claude Code | Cursor | OpenCode | Codex CLI | Antigravity CLI |
| --- | --- | --- | --- | --- | --- |
| 检查点何时取 | 每条开启新轮次的提示词 | 显著改动之前 | 每个模型步骤周围 | 无 | 无（只有对话回滚） |
| 恢复放回什么 | 代码、对话，或两者 | **只恢复文件**，对话保留 | 被回退步骤改过的文件 | 无 | **只回滚对话** |
| 存哪 | harness 自己的存储，与对话一起保存 | 本地，与 git 分离 | 内部 git 对象库 | — | — |
| 恢复后还能用吗 | 跨会话 resume 仍然可用 | 不适用 | 不适用 | 不适用 | 不适用 |
| 已知盲区 | shell 改动、多数子代理编辑、外部编辑、符号链接；约 30 天过期 | 手工编辑不跟踪 | 需要 git 仓库；shell 副作用不反转；>2 MiB 未跟踪文件不捕获 | 文件恢复是 git 的活 | 无文件状态恢复 |

### 五个共同的盲区

看下来，各家实现不同，但**盲区高度一致**。这才是真正需要你知道的部分：

1. **shell 命令的改动通常不跟踪。** Claude Code 只跟踪它自己的文件编辑工具写下的东西。agent 跑了个 `rm`/`mv`/`cp`，rewind 撤不掉。（有个例外：如果 agent **曾经**用编辑工具碰过这个文件，那么之后的 bash 改动会被一起撤销；纯粹只由 bash 改过的文件则保持原样。）
2. **子代理的编辑多数不恢复。** Claude Code 的规则是「只有你对话里 Claude 自己编辑过的文件会被恢复」。后台 fork 的 skill、后台跑的 `/code-review --fix` 改的东西都会留下。
3. **外部编辑不跟踪。** 你在另一个编辑器里改的、或者另一个并发会话改的，都不在快照里。
4. **符号链接和硬链接会被跳过。** Claude Code 恢复时跳过这些路径，并显示 `Restored the code, but skipped N files`。dotfile 管理器软链到项目里的配置、pnpm 硬链接的文件，都属于这一类。
5. **快照会过期。** Claude Code 约 30 天。

有一篇专门讲这个的文章把最后一个场景讲得很到位：**「回退到 checkpoint 怎么没把我的文件找回来？」** 大多数时候是因为文件离开了 checkpoint 的范围——被 shell 改的、被子代理改的、是软链、快照过期了。文章最后给了一句很实用的建议：**先查 git；如果那次改动从来没被提交过，harness 自己的存储就是唯一的副本。**

### 一条绕不开的铁律：不可逆的事要事前挡住

这是最容易被忽略、也最重要的一条。

**checkpoint 恢复的是文件内容，仅此而已。**

那么这些呢？

- 发了封邮件、调用了外部 API、推到了远端、部署上线了；
- 数据库迁移执行了、某些行被删了、某个服务重启了。

答案很干脆：**不在任何快照里**。OpenCode 的文档直接点名了进程、网络资源和数据库不会被反转。

所以正确的结论是：**不可逆的动作需要在它运行之前就被保护**——靠权限提示、靠作用域受限的凭据、靠沙箱——**而不是靠事后的回滚**。

checkpoint 解决的是「文件写错了」，不是「事情做过了」。这两件事必须分开看，否则你会因为「有 checkpoint 所以放心」而对不可逆操作放松警惕——那反而比没有 checkpoint 更危险。

### 四个典型用法

**探索替代方案。** 让 agent 用一种方式实现，你看完不满意，rewind 回去，换一种方式重来，不丢起点。比如购物车先用 Redux Toolkit，rewind 后改用 React Context。

**从错误里恢复。** agent 引入了 bug 或者误解了需求。与其在坏代码上继续调试，不如回退到上一个已知良好状态，**用更清楚的指令重新提示**。

**迭代设计。** 正在调一个组件的样式，想试三种视觉方案。每次尝试完，rewind 回基线，试下一个。

**释放上下文窗口。** 调试了二十轮，对话很长。开头的架构决定比中间的调试来回重要得多。用 summarize 把中间那段压掉，开头完整保留。

## 三、AetherCode 怎么实现 checkpoint

AetherCode 是个 AI 编码工作台：daemon 跑 JSON-RPC，桌面端和 TUI 连上来，模型在 daemon 里干活。我们也在 agent 里做了 checkpoint，这一节讲我们踩过的三个真难题。

> **关于下面会出现的 `R402`、`R407` 这类编号**：那是我们仓库里的**改动编号**（内部叫「轮次号」，一轮一个号），每一轮的设计文档都放在 `docs/` 目录下，文件名就是编号加一句话标题，比如 `R407` 那轮的文档叫 `R407-checkpoint-undo-the-next-turn.md`——标题是「回退到某点，要真的能撤销下一轮」。这些编号只是**给你一个能自己去翻的坐标**，不是要你记住的东西。下面每提到一个编号，我都会顺带把它的文档名写出来。

### 先说定位：回合边界的工作树快照 + 对话位置锚点

我们的 checkpoint 定义是：**一个用户回合边界处的工作树文件快照，加上一条对话位置锚点**，用来回退。

三个「不是」也要说清楚：

- **不是每一步快照**，是**每回合**一次；
- **不是上下文压缩点**——压缩是独立机制，由上下文窗口门槛控制；
- **不是任务进度记录**——那是另一件事。

仓库里有三个同名异物，第一次读代码时很容易混：

| 东西 | 是什么 | 是不是本文讲的这个 |
| --- | --- | --- |
| `aethercode-core` 的 `transcript/CodeCheckpointStore` | 回合边界的代码快照 + 位置锚点 | ✅ 就是它 |
| `aethercode-core` 的 `transcript/CheckpointStore` | 内存版，只存 `List<Message>` | ❌ **全仓无任何生产引用**，只有测试引用；它的 javadoc 说自己被某个 REPL 的 `/checkpoint` 用的，但仓库里找不到那个 REPL——是条陈旧注释 |
| `aethercode-tasks` 的 `Checkpoint` + `CheckpointScheduler` | 任务级会话 JSONL 自动存档，默认 30 秒一跳 | ❌ 第二件事，对应本文开头说的「长周期任务状态固化」 |
| `aethercode-deepagents` 的 `langgraph/Checkpointer` | langgraph 的线程状态 | ❌ 第三件事 |

取点时机是**回合边界**，理由写在 `AetherCodeEngine.setOnTurnBoundary` 的注释里：「★ This is where a checkpoint MUST be taken. ★ At the turn boundary the working tree still holds the state the turn is about to change, so that state is the "before" state.」

为什么不每一步都存？因为内存开销是「轮数 × 文件数 × 文件大小」的乘积，二次方增长。所以有内存上限 `CodeCheckpointStore.MAX_CHECKPOINTS = 64`，FIFO 淘汰。

### 难题一：怎么知道文件「改之前长什么样」

这是我们撞上的第一个真问题，而且它撞得很隐蔽。

**现象**：回退到某点，**撤不掉紧接其后那一轮做的事**。更糟的是它**不像失败**——回退报告四个空列表，用户以为成功了，文件还躺在磁盘上。

`docs/R407-checkpoint-undo-the-next-turn.md`（那轮的标题是「回退到某点，要真的能撤销下一轮」）里留了当时的探针读数，三行，三件事：

```text
PROBE boundary files=0 ; cancel files=1 names=[new.txt]
PROBE restore restored=[] deleted=[] skipped=[] failed=[]
PROBE the created file still on disk? true
```

**根因**：回合边界点在**回合开始时**取，快照的内容来自「到这一刻为止 transcript 里记过的 tool_use」。而那一轮新建的文件，是**那一轮**才第一次被写工具碰到的——在边界点拍照的那一刻，它还没被 transcript 记下。于是：

- 边界点的快照里没有它；
- 它的「写之前长什么样」（不存在，或者存在但被覆盖成什么）这个事实**随着写动作一起消失了**；
- 事后无论怎么从 transcript 反推都补不回来——**transcript 只说「写过这个路径」，不说「写之前它是什么」**。

那轮改动（`R407-checkpoint-undo-the-next-turn.md`）把这个叫做**三方空洞**：

| 角色 | 该做什么 | 实际做了什么 |
| --- | --- | --- |
| 取消点 | 记现场，**不**吸收被取消轮的文件 | 符合 |
| 回合边界点 | 撤销下一轮（含被取消轮）的工作 | **不知道那个文件存在** |
| 谁来告诉边界点那个文件的存在 | —— | **没人** |

**解法**：让写工具**在动手之前**先把路径报上来。`FileTouchRecorder.beforeWrite` 由 `file_write` / `file_edit` / `notebook_edit` 在写入前调用，daemon 借此记住「这个文件改前长什么样」；再由 `CodeCheckpointStore.settlePreTouches()` 把这些「改前状态」归给上一个回合点。

一句话概括这个机制：**写盘的那一方自曝家门**。你不能事后从「写过哪些路径」反推「写之前是什么」，只能在它动手前问它。

### 难题二：落盘点必须自包含，不能反推

第二个问题更隐蔽。

早期版本里，checkpoint 的**文件清单是从 transcript 反推**出来的——扫全量 transcript 的 `tool_use` 块，取那些写工具点名过的文件。

反推在当下是能对上的。但一旦**跨了 daemon 重启**或者**发生了上下文压缩**，transcript 已经变了，反推出来的集合就会是**另一个集合**——恢复的时候会动到错的文件。

那轮改动（`R403-checkpoint-persistence-cancel-marking.md`，标题是「checkpoint 落盘 + 取消打点」）的解法是：**落盘时把「快照内容 + 当时的 transcript 位置 + files 清单」当作一个整体存下**，跨重启后不再需要反推。

落盘布局是 `<sessionsDir>/<sessionId>/checkpoints/`：

```text
cp-<ordinal>-<millis>.json          元数据
cp-<ordinal>-<millis>/0.txt         各文件「改前」内容（UTF-8）
state.json                          {"evicted": N}
```

元数据里每个文件带三个标志位，**缺一不可**，因为它们编码的是三件不同的事：

| 标志 | 含义 | 恢复时的行为 |
| --- | --- | --- |
| `created: true` | 该文件在会话碰它**之前不存在** | **删除**它，而不是写一个空文件 |
| `restorable: false` | 二进制 / 不可读 | **跳过并报告**，而不是把乱码写回去 |
| `blob: null` | 没有内容可存 | — |

还有一个坑值得单独说：**内存和磁盘必须共用同一条驱逐规则**。如果内存淘汰了某个点而磁盘还留着，重启后就会「多出」幽灵点。所以驱逐时磁盘同步删，`evicted` 计数落盘到 `state.json`。

而且这个计数**不能因为清空而归零**——清空只清内存，不回收「已经丢了的点」这件事的事实。归零等于谎报「没丢过」。这也是 `AGENTS.md` 里那两条纪律的由来：

- **★ 内存与磁盘必须共用同一条驱逐规则 ★**（出自 `R403-checkpoint-persistence-cancel-marking.md`）
- **★ 「只覆盖写工具」这句话要么为真，要么别写 ★**（出自 `R406-checkpoint-files-coverage.md`）

### 难题三：把「只覆盖写工具」这句话从文档挪到 wire 上

第三个问题，是**诚实性**问题，而且它跟 Claude Code 撞的是同一个盲区。

我们早期也是只跟踪写工具写下的文件。shell 写下的文件（比如 `echo x > f`、`sed -i`）**根本不会点名任何文件**，所以没有路径可快照，**补不上**。

以前的处理是：在文档里写一句「已知限制」，界面不吭声。那轮改动（`R406-checkpoint-files-coverage.md`，标题是「checkpoint 的文件清单：说清它覆盖什么」）换了个做法——**把限制放到 wire 上**：

```text
filesCoverage: 说明文字是直接从 CodeCheckpointStore.writeTools() 的键集生成的
```

也就是说，「这次回退能覆盖哪些写通道」这句话**不是手写的，是从实现派生的**。任何渲染器（菜单、preview、未来的 API 客户端）都能读到它，并把它说给用户听。

桌面端那轮改动（`R402-desktop-checkpoint-menu.md`，标题是「桌面端的回退菜单，以及一句说反了的 javadoc」）里有一条正好配套：

> **「不知道」不是 0。** preview 里 `known: false`（二进制、读不了）显示「不知道」，不显示「0 行」——一个用户会照着做的数字，错不得。

还有一条：

> **渲染器只显示，不推导。** `kind`（turn / cancel）是 daemon 的裁决，渲染器不从 summary 散文里猜；「恢复会改动什么」的 preview 是 daemon 算的；**被丢弃的点数**也是 daemon 的——菜单从「point 40」开始而不说一声，看起来就像 daemon 把历史弄丢了。

这里有一个很微妙的次序问题：**要标注一条限制，前提是这条限制得先成真**。同一轮改动在标注之前，先发现并修了一个 bug——`notebook_edit` 这个工具**真的写盘**（`NotebookEditTool` 里直接 `Files.writeString`），路径字段和另外两个写工具**完全同形**，本该能覆盖，但它漏在了 `WRITE_TOOLS` 表外面。

也就是说，在把「只覆盖写工具」这句话写到 wire 上之前，先得让这句话为真。顺序反了，就是在给一个假承诺贴标签。

### 用户界面：五个动作，两个渲染器

TUI 侧从「四个 Claude Code 特性」那一轮改动起就有回退菜单（设计文档 `R388n-claude-code-parity.md`，代码在 `aethercode-tui/src/components/CheckpointMenu.tsx`），六个动作（五个 + `never_mind`），两级列表：上半选点（显示 `#N` 和 summary，下一行是足迹，比如 `3 files · ~12 lines`），下半选动作，`Tab` 切焦点。

快捷键：`↑/↓` 移动（**回绕**，不是夹住）、`Tab` 切列表、`1-6` 直选动作、`Enter` 确认、`Esc` 关闭。入口是裸 `/rewind`，或者 `Esc Esc`（`tui.tsx` 里的 `ESC_ESC_WINDOW_MS` 窗口内按两次）。

桌面端的菜单是后来补上的（`R402-desktop-checkpoint-menu.md`），五个动作（没有 `never_mind`），中文文案。那轮设计文档里有一条值得记：

> **动作集与 TUI 对齐**……两个包不能共享代码（各自打包），所以这份动作表**是**第二份副本——**真正把两边钉在一起的是 daemon 的 RPC**，动作 id 也用同一套字符串。

也就是说，两端各有一份动作表，靠「daemon 的 RPC + 同一套动作 id」保证不漂移。

同一轮设计文档还有一条很值得学：

> **「恢复代码和对话」不是第三套实现**，而是两个简单动作的 **flags 组合**（`touchesCode` / `touchesConversation`）。如果它有自己的实现，修「恢复代码」就修不到它，两边会漂。

另一轮改动修的是菜单本身的四个缺陷（`R388p-checkpoint-window.md`，标题是「回退菜单必须装得下，每个键都得有用」），而且**四个都是量出来的，不是读代码猜的**。举两个例子：

- **列表完全没有窗口。** 实测 40 个 checkpoint 渲染出 **53 frame rows**——菜单自己的行加 40 行 checkpoint 装不进 40 行的终端；面板无界增长跑出屏幕，**用户选中的那一项可能一起跑到屏幕外**。修法是加窗口（`src/listWindow.ts`）+「上面还有 N 个 / 下面还有 N 个」标记，让静默截断不像是列表到头了。修完是 22 frame lines、渲染 8 行。
- **`↓` 是个死键。** 菜单打开时选中的是**最新**项，而旧 handler 做的是 `Math.min(checkpoints.length - 1, i + 1)`——开菜单时已经在 `length - 1` 了，这个 clamp 把它钉死。

### 门禁：25 条变异

最后说说这些怎么被守住。

TUI 侧有三组门禁，每组配一个变异台。**变异台的做法是：把某条修复改回去，门禁必须变红**——红不了就说明门禁对那个缺陷是瞎的。

三组的分工是这样的：

| 组 | 保护什么 | 编号 |
| --- | --- | --- |
| 「菜单和后端的连线」 | 菜单动作表、快捷键、路由、回合边界 hook 那一整套接线 | `R388n` |
| 「菜单本身」 | 列表窗口、上下键行为、隐藏项计数 | `R388p` |
| 「preview 的诚实性」 | 回退前预览说的和 daemon 实际做的一致 | `R388s` |

- **「菜单和后端的连线」这一组（11 条）**，保护的是「菜单和后端的连接没被悄悄改掉」：

  1. `line.ts` 里私藏第二份 `CHECKPOINT_ACTIONS`；
  2. `tui.tsx` 里单独特判 `restore_code_and_conversation`；
  3. 裸 `/rewind` 又回去要求序号；
  4. `Esc Esc` 提前开菜单；
  5. 序号被直接推导；
  6. restore 改用 `userMessageIndex` 而不是 `cp.transcriptIndex()`；
  7. HTTP 路由消失；
  8. 回合边界 hook 被移除；
  9. `state.ts` 多出一个 `checkpointMenuOpen` 标志；
  10. 回合边界的调用被注释掉；
  11. 引擎里的 `saveCodeCheckpoint` 被注释掉。

  第 8 条和第 10 条改的是**同一处**——`QueryEngine` 里的 `onTurnBoundary.accept(userInput);`——为什么写两遍？第 10 条的注释写明了原因：

  > ★ This is the case that found a REAL gate bug. ★ The gate read the RAW source, so a commented-out call still satisfied "the hook must fire" — the text was still in the file.

  也就是说，门禁原来读的是**原始源码**，而「回合边界 hook 必须被调用」这条断言是拿**文本在不在文件里**判断的。于是把调用注释掉，文本还在，断言照样过——**门禁是绿的，缺陷是活的**。修法是让门禁读**去掉注释后的源码**，第 10 条变异就是证明这个修复生效的。

- **「菜单本身」这一组（7 条）**，保护菜单自己：列表不设窗口、选中项能跑出窗口、`↓` 退回夹住、`↑` 退回夹住、菜单不说明藏了多少、两个 summarize 读起来一样、`MAX_CHECKPOINTS` 上限被去掉。

- **「preview 的诚实性」这一组（7 条）**，保护的是「回退前预览告诉你会改什么」这件事不撒谎：足迹从行里被抹掉（preview 又看不见了）；**「没有 preview」被显示成「0 个文件」**（一个 daemon 从没发过的数字）；`known: false` 被写成「未改动」（一个 daemon 没法做的断言）；「无变化」的说法把不完整性藏起来；daemon 侧和 TUI 侧的行数统计各丢一次「末尾换行」修正；**新建文件被报成普通改动**（而不是「会被删除」）。

  这组是「不知道 ≠ 0」那条纪律的落地。前两条尤其要命：**用户会照着数字做决定**，把「不知道」写成 0，等于骗他。

为什么 restore 必须用**位置**而不是序号？因为引擎自动插入的 `Role.USER` 侧注会让「第 N 轮」这个说法错位。`AGENTS.md` 里写得很清楚：

> **(1) 序号和位置是两种地址。** ……而**以 checkpoint 为锚**的两个操作**根本不重新推导**边界——菜单说的是「回到这一点」，这一点是**位置**，不是序号。

这 25 条变异，加上 Java 侧和桌面端的对应测试，构成这道防线的全部。原则还是那一条：**没红过的门禁不是门禁。**

## 四、小结

把三段压成几句：

1. **checkpoint 有两种，别混。** 会话级撤销（回合边界的工作目录快照 + 对话位置锚点）解决「刚才那轮跑飞了」；长周期任务的状态固化解决「进程挂了怎么接着跑」。
2. **它的价值是压低纠错成本，从而放大你敢交给 agent 的活。** CAIR = Value ÷ (Risk × Correction)，checkpoint 直接打击 Correction；Correction 接近零，你才敢委派更大的改动。
3. **checkpoint、commit、worktree 是三层。** checkpoint 是廉价的会话级撤销，commit 是持久历史，worktree 是事前隔离——**让跑飞的那一轮根本不需要被撤销**。
4. **所有实现都有同一个盲区：只跟踪 agent 自己的写工具。** shell 改动、子代理编辑、外部编辑、软链，都不在快照里。
5. **checkpoint 恢复文件内容，仅此而已。** 发过的邮件、调过的 API、跑过的迁移、删掉的行，不在任何快照里。**不可逆的动作要在事前被挡住，不是事后回滚。**

对 AetherCode 来说，最后两条是自己撞出来的：

- 你不能事后从「写过哪些路径」反推「写之前是什么」——**只能在它动手前问它**（`FileTouchRecorder.beforeWrite`）；
- 落盘点必须**自包含**，因为反推出来的集合在重启或压缩之后会变成另一个集合；
- 而最容易忘的是第三件：**限制要上 wire，而且在上 wire 之前先得让那句话成真**。

一句话收尾：**checkpoint 的价值不在「能撤销」，在「因为能撤销，所以敢往前推」。**
