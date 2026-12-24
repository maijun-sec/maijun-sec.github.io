---
layout: article
title: "[AetherCode] AI Agent 的 hook：在模型动手之前，留一个能插手的口子"
date: 2026-09-28 08:30:00 +0800
tags: [智能体工程, hook, 工具调用]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：模型决定调某个工具之后、工具真正动手之前，是整个 agent 循环里唯一一段「你还能改主意」的窗口。hook 就是开在这个窗口上的口子——它让你看见模型想做什么，并且能说「不」，或者「换个做法」。
>
> **读完你会拿到三样东西**：一是 hook 在业界已经收敛出来的形状（查了三家的官方文档：Claude Code、Cursor、OpenCode），包括它们各自的事件清单和三种做决定的方式；二是 **AetherCode 的 hook 机制**是怎么设计的，以及三个值得单独拿出来讲的设计选择；三是**哪些场景该用 hook**——用一个具体案例（git-ai 怎么用 hook 记录「哪几行是 AI 写的」）把判断标准讲清楚。
>
> 第三节会把 AetherCode 当前的状态摊开讲：**七个 hook 点分别落在哪、能拒绝还是只能观测、坏掉的 hook 会怎样**，以及一个还没做出来的边界（异步结局）。

<!--more-->

## 一、hook 是什么：业界已经收敛的形状

先说结论，再给证据。

**hook 是「在 agent 生命周期的某个时刻，把控制权交给你一段代码」的机制。** 你交出去的那段代码能拿到当时的数据，并且能返回一个决定：这个动作继续、换个参数继续、还是到此为止。

它的价值不在于「多一个回调」，而在于**这个回调拿到的是结构化的数据**（上游管这叫 payload）。这一点后面会展开——它是区分「玩具 hook」和「能写出通用逻辑的 hook」的分水岭。

### 三家的官方口径

这三家我都查了官方文档，不是凭印象。

**Claude Code**（`code.claude.com/docs/en/hooks`）目前列了 **34 个事件**，官方把它们归成三种节奏：

| 节奏 | 事件 |
| --- | --- |
| 每会话一次 | `SessionStart`、`SessionEnd` |
| 每轮一次 | `UserPromptSubmit`、`Stop`、`StopFailure` |
| 每次工具调用 | `PreToolUse`、`PostToolUse`、`PostToolUseFailure`、`PermissionRequest` |

其余二十来个是更细的 hook 点：`PreCompact` / `PostCompact`（上下文压缩前后）、`SubagentStart` / `SubagentStop`（子代理）、`PreModelSwitch`（换模型前）、`FileChanged`（被监视的文件变了）、`WorktreeCreate`、还有 `MessageDisplay`（助手消息正在流式输出时）。

它的 hook 有**五种执行方式**：shell 命令、HTTP 端点、MCP 工具、一段交给模型判断的自然语言提示词、一个 agent。输入通过 stdin（或 HTTP body）以 JSON 交给你。

**Cursor**（`cursor.com/docs/agent/hooks`）把 hook 分成**三类**：Agent hook（在 agent 会话里，包括 `preToolUse` / `postToolUse` / `beforeShellExecution` / `beforeSubmitPrompt` / `preCompact` / `stop` 等）、Tab hook（补全场景的 `beforeTabFileRead` / `afterTabFileEdit`）、应用生命周期 hook（`workspaceOpen`）。配置写在 `.cursor/hooks.json`（项目级）或 `~/.cursor/hooks.json`（用户级），执行方式分 command 和 prompt 两种。官方还写明可以直接加载 Claude Code 的 hook 配置。

**OpenCode**（`opencode.ai/docs/plugins`）走的是插件路线：插件返回一个 hook 对象，订阅 `tool.execute.before` / `tool.execute.after`、`session.*`、`file.edited`、`permission.*`、`shell.env` 这些事件。

### 三点共识

把三家的文档并排放，会看到三件事是**大家都做了**的：

1. **hook 点是有限的几个，而且大部分落在「工具调用前后」。** 这是所有 hook 最有价值的两个点，因为那里同时能拿到「要做什么」和「做成了什么」。
2. **数据是结构化的，不是一段文本。** 工具名、参数、结果，都是可以编程的字段。
3. **hook 能做决定，不只是能观察。** 这是 hook 和「日志订阅」的分界线。

这三家在「做决定」这件事上，可以横着比成三件事：怎么拒绝、能不能改参数、能不能改结果。

| | 怎么拒绝 | 能不能改参数 | 能不能改结果 |
| --- | --- | --- | --- |
| Claude Code | `PreToolUse` 返回 `deny` / `ask` / `defer`；也可以用退出码 2 阻断，stderr 里的文字就是给模型看的原因 | 能。`updatedInput` 会**整体替换**工具入参 | 能。`updatedToolOutput` 替换交给模型的结果，`additionalContext` 在结果旁边追加内容 |
| Cursor | 退出码 2 = 阻断（等价于 `permission: "deny"`）；权限类 hook 返回的 JSON 不合 schema 也算阻断；`agent_message` 把原因回给模型 | 能。返回 `updated_input` 即可，但 MCP 工具上会被忽略 | 部分。普通工具只能追加 `additional_context`；MCP 工具可以用 `updated_mcp_tool_output` 替换结果 |
| OpenCode | 在 `tool.execute.before` 里抛异常 | 能。直接改 `output.args` | 官方文档未说明（只给了 `tool.execute.before` 的示例，没写 `after` 能改什么） |

**注意一件事**：Claude Code 的 `updatedInput` 是**整体替换**入参，不是合并；而且它在 `auto mode` 下有个坑——服务端审查的是模型原始写的入参，不是 hook 改过之后的入参，于是 hook 改参数可能触发一次「服务端审的不是最终入参」的拒绝。

这个细节值得记住，因为它是**「hook 能改参数」这件事的边界**：改参数这件事在实现上比看起来要脏。

### 一句话定性

> **hook 不是「新增能力」的接口，是「决定既有能力能不能发生」的接口。**

工具不会因为有 hook 而多出写文件、跑测试这些能力。hook 改变的是**这些能力发生的条件**：能不能发生、以什么参数发生、发生之后结果长什么样。

把 hook 当成「扩展点」去用（"我想让 agent 顺便做 X"）会失望；把它当成「护栏」和「观察点」去用才对得上。

## 二、AetherCode 的 hook：一个拦截点

### 它是什么

模型决定调某个工具之后、工具执行之前，AetherCode 的引擎会把「**工具名 + 参数**」交给一组回调。回调可以放行，也可以带理由拒绝。工具执行完，回调还能改写返回给模型的结果。

这条通道的核心是三个角色：

- **hook 的接口** —— 它声明自己关心哪个生命周期点，以及一个执行方法。
- **注册表** —— 一张扁平的列表，按生命周期点过滤，顺序执行，**第一个说「拒绝」的赢**。
- **转换层** —— 把注册表翻译成引擎执行器认识的形状。

接线点在 SDK 的引擎构造器里：引擎把注册表接到工具执行器的 pre / post 两个桥上。

### 三个值得单独讲的设计选择

#### 一、挂在引擎的拦截点上，不挂在工具里

这是整个设计里最要紧的一条。

工具调用的 pre / post 是在**引擎的执行器**里发生的，不是在任何一个具体工具里。这意味着：

- 所有工具**统一**经过同一条通道。加一个新工具，自动就被覆盖了，不用记得去那个工具里插一遍。
- hook 的作者不需要知道有哪些工具。他只知道「有工具要被调用了，名字和参数在这儿」。
- 要限定范围，就在 hook 内部按工具名判断——AetherCode 的内置 hook 就是这么做的，没有单独的「按工具注册」机制。

**对比**：如果 hook 挂在工具里，每个工具都得自己记得调用一遍 hook 链。新工具作者忘了，这一工具就绕过了所有护栏；旧的工具作者改代码时也可能顺手漏掉。这种「靠自觉的覆盖」在一个多工具的引擎里是必然会漏的。

#### 二、拒绝必须带理由，而且理由要走到模型

拒绝的结果有一种「带理由」的形态。带这个理由不是装饰——它会一路传到模型看到的那条工具结果里。

这一点值得展开，因为它是一个**很容易做错、而且做错了很难发现**的地方：

如果拒绝只返回一个布尔值，模型收到的是「被拒了」。它不知道是被什么规则拒的、也不知道下一步该干什么。于是常见的失败模式是：模型换个写法再试一次、换个文件再试一次、或者反复试到上限。**一个不会说明理由的护栏，教不会模型怎么绕过自己。**

而带理由的拒绝是可以教的：「这个文件你还没读过，先读一遍再改」——模型读到这句就知道该做什么了。

AetherCode 在这里踩过一次坑并修掉了：早期实现把 `Block` 折叠成了一个布尔值，模型看到的是一句干巴巴的「被 pre-hook 拦下」，hook 自己写的解释被丢掉了。现在的实现是把 `Block` 翻译成带消息的拒绝，**理由随拒绝一起到模型**。

#### 三、改参数不是 hook 的活，权限层才是

引擎里**改写工具入参**的正式通道是权限层，不在 hook。

工具最终拿到的入参，来自权限检查的结果 —— ★ **引擎内部是有载体的**：裁决对象带着一份「改写后的入参」，执行器把改过的那份交给工具。★ **但人工批准这件事在 wire 上没有出口** —— 批准那条 RPC 只收请求 id、决定、理由、附言、选项序号与作用域，**带不了改过的入参** ⇒ 「人点头的时候顺手改一下参数」今天做不到。hook 的 pre 阶段能拿到入参、能拒绝，但**不能改入参**。

★ 换句话说：**这里缺的不是能力，是出口** —— 产品内部有载体，对外没接线。（顺带一处同族的缺口：TUI 的权限答复带得了附言，桌面端带不了 —— 答复的载荷形状由各客户端各自决定。）

这看起来是「少一个口子」，但其实是一次职责分离：

- **权限层**回答的是「这次调用要不要人点头，人点头的时候能不能顺手改一下」—— ★ 今天后半句还差一步：**引擎里有载体，批准那条 RPC 上没有出口**。
- **hook 层**回答的是「这次调用该不该发生、结果该不该原样交给模型」。

两者问的问题不同。放在一个机制里，你会得到一个既臃肿又难推理的东西——比如 hook 改了入参，权限层审的却是改之前的入参（Claude Code 在 `auto mode` 下就正好踩了这个坑）。

**代价是诚实的**：想用 hook 改参数，现在做不到，得走权限那条路。

### hook 点一览

AetherCode 的引擎里声明了 7 个 `Kind`：`PRE_TOOL_USE`、`POST_TOOL_USE`、`USER_PROMPT_SUBMIT`、`STOP`、`SESSION_IDLE`、`PRE_MODEL_QUERY`、`POST_STREAM_END`。

但**声明不等于触发**——这是这条设计里最该记住的一句：**类型写出来只是举手，真被派发才是干活。**

把「谁在跑 `runAll`」这件事查清楚，答案是：**七个点现在全部真的被派发。**

| 时机 | 能拿到什么 | 能做什么 | 现在的状态 |
| --- | --- | --- | --- |
| 工具调用前 | 会话 id、工具名、工具入参 | 放行；带理由拒绝 | **已接线** |
| 工具调用后 | 上面这些，加上工具结果 | 替换输出文本；改成功/失败标记；换掉附件列表 | **已接线** |
| 提交提示词时 | 会话 id、提示词 | 放行；带理由拒绝 | **已接线**（引擎侧） |
| 轮次结束 | 会话 id | 观测 | **已接线**（引擎侧） |
| 会话空闲 | 停止原因、待办清单 | 观测 | **已接线**（引擎侧） |
| 模型调用前 | 会话 id、模型 id、轮次序号、消息快照 | 放行；带理由拒绝 | **已接线**（模型侧） |
| 流结束后 | 会话 id、模型文本、模型发出的工具调用 | 观测 | **已接线**（模型侧） |

落点分成两处：模型侧那两个（`PRE_MODEL_QUERY` / `POST_STREAM_END`）挂在一个 chat client 的包装器上——它包住模型调用的两头；引擎侧三个（`USER_PROMPT_SUBMIT` / `STOP` / `SESSION_IDLE`）挂在引擎生命周期上。

**拒绝语义也补齐了，而且拒绝得很干脆**：模型调用前的 hook 一旦拒绝，**模型根本不会被调用**——整条流被替换成一个只带停止原因的结束事件，停止原因是 `hook_blocked`，后面跟着 hook 自己给的理由；这一轮还被判成**失败结局**，不是「跑了但没干成活」。

> 这条和工具侧的前置 hook 是同一个契约：**拒绝必须带理由**。理由不到模型或用户手上，拒绝就是不可执行的——模型不知道为什么停，用户也不知道为什么被拦。


另外有两件事**长得像 hook 但不是 hook**，容易混：

- **权限询问**走的是另一条路：权限询问器是一个函数式接口，实现挂在 JSON-RPC 上，请求下发到客户端弹窗，人点头之后回填。它能改参数，也能拒绝——但它不是 `Hook` 的实现。
- **会话空闲后的自动续跑**挂在应用状态的一个监听器上（`onSessionIdle`），不是 `Hook`。它做的事是：会话空闲了、待办还没做完，就倒计时几秒自动续跑。

### 挂上去的三种方式

**一、代码注册。** 引擎构造器里按类去重注册内置 hook，外部可以通过引擎构造器的 `hookRegistry(...)` 注入自己的注册表。注册表本身用的是写时复制列表，运行中动态加 hook 是安全的。

**二、内置 hook。** 引擎默认带三个：

| 内置 hook | 挂在哪 | 解决什么 |
| --- | --- | --- |
| 写保护守卫 | 工具调用前 | 拦住「覆盖一个本会话里还没读过的既有文件」。留了两个例外：显式传「覆盖」标志，或者写进项目里预留的草稿目录。它还会从会话记录里回灌这个会话写过的路径，避免**重启恢复会话后第一次写就被拦下** |
| 编辑失败恢复 | 工具调用后 | 编辑失败时改写返回给模型的错误文本，给出可执行的恢复指引 |
| 阶段预算 | 工具调用前 | 某一阶段的工具调用数或成本超预算就拒绝。需要配一个阶段计数器才生效 |

**三、配置声明。** 引擎里有一个从 `settings.json` 读 hook 配置的加载器，格式是：

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash", "action": "deny", "reason": "这个项目不允许从模型里跑 shell" }
    ],
    "PostToolUse": [
      { "matcher": "*", "action": "log", "path": "~/.aethercode/audit.log" }
    ]
  }
}
```

`matcher` 是工具名（`*` 表示全部），`action` 目前支持三种：`deny`（拒绝）、`log`（追加一行到 `path`）、`allow`（显式放行，留给人看配置用）。

**这个加载器现在接到引擎上了。** CLI 启动时读 `settings.json`，把配置里的 hook 装进注册表，再把注册表交给引擎——**通道和接线都在了**，上面这段配置现在会生效。

配置里支持的键也不止这两个：`PreToolUse`、`PostToolUse`、`UserPromptSubmit`、`Stop` 各对应一个 hook kind。**但配置只能覆盖这四个** —— 会话空闲、模型调用前、流结束后这三个点**在 `settings.json` 里配不出来**，它们只能由代码注册。所以「七个点全部真的被派发」说的是**派发**，不是**配置**：写在配置文件里的 hook，最多只能落在七个点里的四个上。

★ **而那三个配不出来的点里，有两个的「拒绝」是惰性的** —— 会话空闲与流结束后，hook 返回的「拒绝」**被直接丢掉**（那两个派发点都不读返回值：一个传的是 `Consumer`，另一个调完就扔）。⇒ **在那里写「拒绝」什么也不会发生**，工具照跑、模型照被调用，**连报错都没有**。⇒ 这是比「配不出来」更狠的一种坑：配不出来至少还会让你以为配上了，写了不生效是**静默**的。（模型调用前那个点不一样：它的「拒绝」是真的被认的，模型根本不会被调用。）

### 三个边界

**一、hook 自己坏了会怎样——默认是「挡住」，不是放行。**

注册表给每个 hook 设了**截止时间**（默认 5 秒），也给了**失败策略**这一个开关：

- **超时**：hook 到点没返回，它被**放弃**、它的那份裁决被丢弃；
- **抛异常**：同样处理。

★ **「链条继续往下走」这句话只对一半** —— 接下来发生什么，取决于失败处理给的是**跳过**还是**拒绝**：那个时机「有东西可以拒绝」且开着 fail-closed ⇒ **这次调用被拒绝，而且链条就断在那里**（后面的 hook 一个都不会被问）；否则 ⇒ 跳过这个 hook，链条继续。⇒ ★ 另有一处更细的：**那个 hook 自己的工作并没有被停掉** —— 它的 future 从来没有被取消过（`CompletableFuture` 也没法被中断），所以一个慢的 hook 在被放弃之后**可能还在后台跑**。

但**默认不是放行，是阻断** —— 不过**这条只在「有东西可以拒绝」的时机成立**。一个处在那样时机上的 hook 如果没能给出答案（超时了、抛了、甚至整条链条本身都问不着），这次调用**被拒绝**，理由里写着是哪个 hook 出的问题、以及想放行该怎么配。

这个默认值是反过来的，而且是对的：**护栏层最怕的不是误伤，是失效。** 一个挂住不返回的 hook 能让整轮永久卡死——不报错、不超时、不继续；一个抛异常的 hook 如果被放行，等于护栏根本不存在。

这里要分清**三种不同的语义**，混起来就会把文章说反：**主动拒绝**（hook 自己返回「拒绝」，引擎认不认）、**失败即阻断**（hook 自己坏了，引擎兜不兜底）、**链条级失败**（整条链问不着，引擎放不放行）。

- **主动拒绝**有四个时机，但它们**拒绝的东西不一样**：**工具调用前**、**提交提示词时**、**模型调用前**这三个拒绝的是**还没发生的那件事** —— 最后这个是后补上的，模型调用前的 hook 返回「拒绝」时，**模型根本不会被调用**，流的结束原因里直接写着是哪个 hook 拒的、为什么拒；★ **工具调用后**那个拒绝的是**已经发生的事** —— 工具**已经跑完了**，世界已经改了，引擎只是把它的结果换成一条错误交给模型（`Tool.ToolResult.error(reason)`）。⇒ 同一个 `Block`，pre 侧是「这次调用不发生」，post 侧是「事情做过了，但结果是失败」⇒ ★ **审计与界面分不出这两种拒绝**（post 侧那个文件可能已经写下去了）。
- **失败即阻断**只有三个：**工具调用前**、**提交提示词时**、**模型调用前**。因为只有这三个时机「有东西可以拒绝」—— 工具还没跑、提示词还没交出去、模型还没被调用。其余四个（工具调用后、轮次结束、会话空闲、流结束后）观察的是**已经发生的事**，hook 坏了只能跳过，而跳过与放行是同一个结果。⇒ ★ 「模型调用前」是**后补上去的**：早先注册表那份名单把它算成「只是标注一个时刻、没东西可拒」，而消费者那边明明实现了「拒绝 ⇒ 模型不被调用」⇒ **策略表与消费者各写一份，同一件事有两个读数** ⇒ 现在两边读的是**同一张表**。
- **链条级失败**（整条链问不着）**两边现在都是阻断**：问不着就拒绝这次调用 —— 工具侧与模型侧读的是**同一张名单**，模型侧那个 catch 也**读 `failClosed`** ⇒ ★ 这一条也是**后补上的**：原先模型侧那个 catch **压根不读** `failClosed` 开关（无条件放行），而注册表那份名单又只列了工具调用前与提交提示词时 ⇒ **同一个 `failClosed` 开关，模型侧与工具侧宽窄不一**（模型调用前那个 hook 坏了，即使开着 fail-closed 也只是被跳过）⇒ 现在两边合上了。

这两个开关也在配置里，和规则列表放在同一个 `hooks` 块：

```json
{
  "hooks": {
    "timeoutMs": 5000,
    "failClosed": true,
    "PreToolUse": [ ... ]
  }
}
```

**二、hook 有超时上限。**

每个 hook 有自己的截止时间（默认 5 秒）。到点没返回就放弃它 —— 它的那份裁决被丢弃，而**那个 hook 自己的工作还可能在后台跑着**（它的 future 从来没有被取消过）。

⇒ 挂上去的 hook 再复杂（要读文件、要发网络请求），也不会把 agent 挂死。

**三、异步结局没有落地。**

`Hook.Outcome` 里定义了一个异步形态，语义是「这个动作先继续，稍后我把结果补上」。但这层转换目前只处理同步的几种形态，异步结局不会被应用。

也就是说：**别指望写一个异步 hook 去跑耗时长的事**——要跑，就用超时上限兜住，或者别放进 hook。

## 三、哪些场景该用 hook

### 一条判据

> **只有当你要在事情发生前看一眼它的输入、或者在事情发生后改一改它的结果时，hook 才是对的工具。**

展开成几个更具体的问句：

- 你需要**在事情发生前**看一眼它的输入，才能决定放不放行？（→ 工具调用前的 hook）
- 你需要**在事情发生后**把它的结果改一改，再交给模型？（→ 工具调用后的 hook）
- 这两件事都需要**成对出现**？（→ 两个点一起用）

如果这三个问句都是否，hook 就是过度设计——直接改工具本身，或者干脆在提示词里说清楚就行。

### 场景表

| 场景 | 挂在哪 | 拿什么 | 做什么 |
| --- | --- | --- | --- |
| 写保护 | 工具调用前 | 工具名 + 路径 | 拦住「没读过的文件不许覆盖」 |
| 审计留痕 | 工具调用后 | 工具名 + 结果 | 追加一行到日志文件 |
| 输出脱敏 | 工具调用后 | 结果文本 | 把密钥换掉再交给模型 |
| 失败引导 | 工具调用后 | 失败的结果 | 改写错误信息，告诉模型怎么改 |
| 预算 | 工具调用前 | 工具名 + 计数 | 超预算就拒绝 |
| **代码归属** | 工具调用前 **+** 工具调用后 | 路径 + 内容 | 成对快照，算出「哪几行是 AI 改的」 |

最后一行值得单独讲——它是唯一一个**必须成对使用**的场景，而它的形状恰好说明了 hook 到底是什么。

### git-ai 那个案例：为什么归属记录必须是「编辑前 + 编辑后」

开源项目 git-ai 回答的是一个很朴素的问题：**这段代码是 AI 写的，还是人写的？**

要回答它，光知道「AI 改过这个文件」是不够的——一个文件可能是人写了一半、AI 改了三行。你要的是**字符级**的归属。

办法只有一条：**成对快照**。

1. AI 准备改文件之前，拍一次快照——文件当时的样子。
2. AI 改完之后，再拍一次——文件新的样子。
3. 两次一比，**差集就是 AI 改的部分**。

这就是 hook 的形状，而且它解释了为什么 hook 要有「编辑前」和「编辑后」两个点：

- 只有「编辑后」→ 你知道文件变了，但不知道原来什么样，算不出改了哪几行。
- 只有「编辑前」→ 你知道原来什么样，但不知道后来变成什么样。
- **两个点成对，才有差集。**

而 git-ai 面对的实际情况比这更难：**不同 agent 的 hook 数据完全不是一个形状。**

Claude Code 给的是工具名、参数、工具调用 id，外加会话 id、工作目录和会话记录路径；OpenCode 换了一套字段名；IDE 插件（VS Code、IntelliJ、Visual Studio）又是另一套——它们根本不是「agent hook」，而是编辑器扩展自己报的编辑事件。

git-ai 的做法是：**给每家 agent 写一个「适配器」**（上游叫 preset），**把它的数据翻译成统一的内部事件。**

内部事件只有六个：

| 统一事件 | 含义 |
| --- | --- |
| 编辑前 | 文件即将被改，拍「之前」的快照 |
| 编辑后 | 文件刚被改完，拍「之后」的快照 |
| 执行 shell 前 | 命令即将执行 |
| 执行 shell 后 | 命令执行完 |
| 已知的人类编辑 | IDE 侧确认是人手敲的，不是 AI |
| 未跟踪编辑 | 改了但没进版本库的改动 |

我数了一下 git-ai 里注册的全部 agent 适配器——**19 个**：Claude、Codex、Gemini、Cursor、Windsurf、Cline、Continue、OpenCode、Copilot、Amp、Pi、Firebender、Droid、AI Tab，再加 Cursor 的后台会话变体、一个通用的 agent-v1，以及几个内部用的适配器。

**19 种字段写法，收敛成 6 个统一事件。**

这件事的启发比「git-ai 支持很多 agent」本身大得多：

> **hook 的真正价值不在「能挂一个回调」，在「数据是可编程的」。**

只有数据是结构化字段（不是一段日志文本），你才写得出这种翻译层；只有翻译层存在，一个工具才可能跨 agent、跨 IDE 地复用。

反过来说：**传进来的如果是自由文本而不是字段，做不出通用工具，只能做一次性脚本。**

### 什么时候别用 hook

- **只想在提示词里说清楚的事。** 「改完代码记得跑测试」写在系统提示词里就够了，别为此写 hook。
- **一次性逻辑。** 如果这段逻辑只在一个场景用一次，直接写在那个工具里更简单。hook 的价值在**复用**。
- **需要改参数的场景。** AetherCode 的 hook 没有**声明式**的改参通道，但机制上并不是做不到：hook 拿到的是执行器手里**那张活的 input map**（不是副本），**就地改那张 map** 就生效了。**缺的是契约，不是能力** —— 改写只能靠这种副作用，`Hook.Outcome` 里没有一个字段叫「这是改过的入参」。要正经用起来就得自己写这层副作用，代码会很难懂。★ **内置的写文件守卫已经不用这条路**：它**不再就地改那张 map**（那张 map 权限判定与审计随后都要读，就地改等于两个读者读到的不是模型请求的东西），而是改用**工具自己的那把钥匙**（`mode="overwrite"` / `mode="append"`）—— 顺带还修掉两处：那个 `overwrite` 布尔**工具从来不读**（旧话术教模型去传一个工具不认的参数），以及追加写原来被同一条话术教去「覆盖」。
- **耗时长的事。** hook 同步跑在派发线程上，每个 hook 有 5 秒上限——到点就被放弃。一个要发网络请求的 hook = 一个大概率超时的 hook。

## 四、AetherCode 在这件事上的位置

摊开讲，不往自己脸上贴金。

**和业界已经对齐的：**

- hook 点落在工具调用的两侧——这是最有价值的两个点，和 Claude Code、Cursor 的重心一致。
- 拒绝带理由，而且理由一路走到模型。这不是所有实现都做对的——Claude Code 那边要靠退出码 2 的 stderr，或者 JSON 输出里的原因字段，才能把理由传下去。
- 结果可改写：输出文本、成功失败标记、附件列表，三个字段可以独立替换。
- 两种挂载方式：代码注册 + 配置声明。配置声明的格式和 Claude Code 的 `settings.json` 很像，迁移成本低。

**还没到位的，按重要性排：**

| 差距 | 具体是什么 | 影响 |
| --- | --- | --- |
| 覆盖面还是窄 | 七个点覆盖了工具前后、提示词提交、轮次结束、会话空闲、模型调用前后。Claude Code 有 34 个事件，Cursor 二十来个 | 上下文压缩前后、文件被改、权限落定这些位置还插不进去 |
| 改参数不在 hook | 走权限层 | hook 拿到的是活的 input map，能就地改，但没有声明式通道 |
| 异步没落地 | 异步结局在转换层里不被应用 | 耗时长的事只能阻塞式做，靠超时兜 |
| 阻断能力分两套 | 主动拒绝四个时机（工具调用前、提交提示词时、模型调用前、工具调用后 —— 最后一个拒绝的是**已经发生的事**）；失败即阻断三个（工具调用前、提交提示词时、模型调用前） | 其余时机的 hook 坏了只能跳过，护栏挂不上去 |

**这一栏最近一次变的时候，四行里塌了三行**——覆盖的时机从两个变成七个，配置通道接上了，超时有了，「失败即阻断」也成了默认。剩下的差距不再是「有没有」，而是「够不够」和「能不能异步」。

所以定位是这样的：

> **AetherCode 的 hook 是「够用且干净」的那一档，不是「覆盖全生命周期」的那一档。**
>
> 干净指的是：通道单一、职责分明（拒绝归 hook，改参数归权限）、拒绝带理由、内置的几个 hook 都是真在跑的、**坏掉的 hook 默认被挡住而不是被放过**。
>
> 不够指的是：覆盖面还是窄、异步这一块没做完、**阻断能力分两套而且宽窄不一**（主动拒绝四个时机，失败即阻断只两个）。

**跟 Claude Code / Cursor / OpenCode 比的话**：它们在 hook **点数量**和**生态成熟度**上领先——Cursor 甚至能直接加载 Claude Code 的 hook 配置，OpenCode 有插件生态。但它们是**外部进程型**的：你的 hook 跑在另一个进程里，通过 stdin/stdout 通信，进程起不来、语言不对、路径算错都会变成「hook 没生效」。AetherCode 的 hook 是**进程内**的（DeepAgents 那条链上也是进程内），拿到的是类型化的对象，不是 JSON 文本。

这是两种取舍，不是高下。进程内的好处是快、能直接用宿主语言的对象、失败可以立刻看到；坏处是**hook 和引擎共享进程**，hook 写坏了就是引擎的一部分坏了。

最后提一件值得写明的事：AetherCode 仓库里的 `doc/tech-docs/hook-system.md` 曾经列了 7 个内置 hook（路径消毒、bash 安全、权限检查、审计日志、遥测、脱敏、截断）——**这 7 个在代码里一个都不存在**，它们只出现在那份文档里。一份文档描述了不存在的能力，是会误导人的。

**那份文档现在按真实实现重写了。** 而且重写时挖出的问题比「文档列了虚构的类」更深一层：**仓库里有两套 hook 机制并存**，一套在跑（接口、注册表、模块都不同），一套是遗留的（工具钩子 + 它自己的注册表 + 超时强制器）。**而旧文档只写了那套没人用的**——它读起来是有内容的，不像凭空捏造七个类名那样一眼假。

**那套遗留的后来删掉了。** 它的注册表**只在它自己的单元测试里被构造过**，而工具执行器读的是另一套桥接，不是那个注册表 ⇒ 零生产调用方。于是仓库里长期背着**第二套没人够得着的 hook 系统**：读代码的人无从判断哪套是活的，**bug 也可以躲在那套死代码里**。

⇒ **删掉之后还钉了一道反向不变量**，这一步比删除本身更值得记。钉「活的那套必须存在」只能抓住某一个名字被改名；钉「**遗留的那套不许回来**」才抓住真正的缺陷——**出现第二套 hook 机制**——而且对活的那套的任何写法都免疫。三个用例：遗留机制不在主源码里、活的那套仍然是唯一一套、**扫描器自己不是瞎的**。

⇒ 最后一条最容易被忽略：**扫描器必须字面量感知**。源码里**允许提到**遗留那几个名字（那段解释它为什么消失的散文就写在源码里），不允许存在的是**用它写出来的代码**。而「从 Java 文本里读出代码」这件事本身有坑——一个**长得像注释的字面量**不能把后面的真代码一起吞掉——所以扫描器自己也要有用例证明它没瞎。

真正存在的内置只有三个：写保护守卫（工具调用前）、阶段预算（工具调用前）、编辑失败恢复（工具调用后）。还有一个**续跑器不是 hook**——它不实现那个接口，是独立的会话续跑器，把它算进「内置 hook 清单」是错的。

⇒ 这件事的教训值得单独记：**「文档写了什么」和「代码里有什么」之间，可能隔着一整套被遗忘的机制。** 比虚构类名更难发现，因为它读起来是通的。⇒ 而「被遗忘的机制」的下一步不是写文档，是**把它删掉**——**并且用一条反向不变量钉住它不许回来**，否则下一轮重构会把它重新长出来。

## 五、小结

1. **hook 是「决定既有能力能不能发生」的接口**，不是「新增能力」的接口。拿它当护栏和观察点用才对得上。

2. **业界的形状已经收敛了**：hook 点集中在工具调用前后，传进来的数据是结构化的，hook 能做决定。Claude Code 把它拆成 34 个事件，Cursor 分成三类，OpenCode 做成插件——但重心一致。

3. **AetherCode 的三个设计选择**：挂在引擎的拦截点上（对所有工具生效，加新工具自动覆盖）、拒绝必须带理由（理由要走到模型）、改参数归权限层不归 hook（职责分开）。

4. **git-ai 那个案例说明了一切**：19 个适配器各自的 hook 数据，收敛成 6 个统一事件。**数据可编程，才谈得上通用工具。**

5. **当前状态要说准**：七个 hook 点全部真的在派发；配置声明的加载器接到引擎了；每个 hook 有超时上限；hook 自己坏了默认**被挡住**而不是被放过（可配）；异步结局还没落地。

一句话收尾：

> **hook 的价值不在「模型要做什么我能看见」，在「模型要做什么，我能说不行，而且说清楚为什么不行」。**
>
> 前者让你能审计，后者才让你敢放手。

---

AetherCode 是开源项目（MIT）：<https://github.com/maijun-sec/AetherCode>

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| Claude Code 的 **34 个** hook 事件与三种节奏（每会话一次 / 每轮一次 / 每次工具调用）、五种执行方式（shell 命令 / HTTP 端点 / MCP 工具 / prompt / agent）；`PreToolUse` 可返回 `deny` / `ask` / `defer`，也可用退出码 2 阻断（stderr 里的文字就是给模型看的原因）；`updatedInput` **整体替换**工具入参、`updatedToolOutput` 替换交给模型的结果、`additionalContext` 在结果旁边追加；`auto mode` 下服务端审的是模型原始写的入参、不是 hook 改过之后的入参 | [Claude Code 官方文档 · Hooks reference](https://code.claude.com/docs/en/hooks) |
| Cursor 把 hook 分成 Agent / Tab / 应用生命周期三类；配置写在 `.cursor/hooks.json`（项目级）或 `~/.cursor/hooks.json`（用户级），执行方式分 command 与 prompt 两种；退出码 2 等价于 `permission: "deny"`，权限类 hook 返回的 JSON 不合 schema 也算阻断；`agent_message` 把原因回给模型；`updated_input` 改入参，普通工具只能追加 `additional_context`，MCP 工具可用 `updated_mcp_tool_output` 替换结果 | [Cursor 官方文档 · Hooks](https://cursor.com/docs/agent/hooks) |
| Cursor 可以直接加载 Claude Code 的 hook 配置（`.claude/settings.local.json` / `.claude/settings.json` / `~/.claude/settings.json`），事件名自动映射（`PreToolUse` → `preToolUse`、`UserPromptSubmit` → `beforeSubmitPrompt`），嵌套与扁平两种响应格式都接受 | [Cursor 官方文档 · Third Party Hooks](https://cursor.com/docs/reference/third-party-hooks) |
| OpenCode 走插件路线：插件返回 hook 对象，订阅 `tool.execute.before` / `tool.execute.after`、`session.*`、`file.edited`、`permission.*`、`shell.env`；在 `tool.execute.before` 里抛异常即阻断；改入参是直接改 `output.args`；官方文档只给了 `before` 的示例，没有说明 `after` 能改什么 | [OpenCode 官方文档 · Plugins](https://opencode.ai/docs/plugins) |
| AetherCode 的 hook 通道由三个类构成：接口 `Hook`（声明自己关心的 `Kind` 与一个 `run(HookContext)`）、注册表 `HookRegistry`（扁平列表、按 kind 过滤、顺序执行、**第一个说「拒绝」的赢**）、转换层 `Hooks`；引擎构造器把注册表接到 `StreamingToolExecutor` 的 pre / post 两个桥上 | AetherCode 仓库 `aethercode-hooks` 模块的 `io.github.maijunsec.aethercode.hooks.Hook`、`io.github.maijunsec.aethercode.hooks.HookRegistry`、`io.github.maijunsec.aethercode.hooks.Hooks`，以及 `aethercode-sdk` 模块的 `io.github.maijunsec.aethercode.sdk.AetherCodeEngine` 与 `aethercode-core` 模块的 `io.github.maijunsec.aethercode.core.engine.StreamingToolExecutor` |
| 拒绝必须带理由：`Hook.Outcome` 的 `Block(reason)` 形态，理由一路传到模型看到的那条工具结果里 | AetherCode 仓库 `aethercode-hooks` 模块的 `io.github.maijunsec.aethercode.hooks.Hook` 的 `Outcome` 与 `HookContext` |
| 7 个 `Kind`（`PRE_TOOL_USE` / `POST_TOOL_USE` / `USER_PROMPT_SUBMIT` / `STOP` / `SESSION_IDLE` / `PRE_MODEL_QUERY` / `POST_STREAM_END`）现在**全部真的被派发**；模型侧两个挂在 chat client 包装器上，引擎侧三个挂在引擎生命周期上 | AetherCode 仓库 `aethercode-hooks` 模块的 `io.github.maijunsec.aethercode.hooks.Hook` 的 `Kind`、`io.github.maijunsec.aethercode.hooks.HookedChatClient` 与 `io.github.maijunsec.aethercode.hooks.Hooks` |
| 模型调用前的 hook 一旦拒绝，模型根本不会被调用：整条流被替换成只带停止原因的结束事件，停止原因是 `hook_blocked`，这一轮被判成失败结局 | AetherCode 仓库 `aethercode-hooks` 模块的 `io.github.maijunsec.aethercode.hooks.HookedChatClient` 与 `aethercode-core` 模块的 `io.github.maijunsec.aethercode.core.engine.StreamingToolExecutor` |
| 权限询问走 JSON-RPC 上的函数式接口、会话空闲后的自动续跑挂在应用状态的监听器上，两者都**不是** `Hook` | AetherCode 仓库 `aethercode-protocol` 模块的 `AetherCodeMethods` 与 `aethercode-core` 模块的 `AppState.onSessionIdle` |
| 三个内置 hook：写保护守卫（拦「覆盖一个本会话里还没读过的既有文件」，并从会话记录回灌本会话写过的路径）、编辑失败恢复（改写返回给模型的错误文本）、阶段预算（某一阶段的工具调用数或成本超预算就拒绝，需要配阶段计数器） | AetherCode 仓库 `aethercode-hooks` 模块的 `WriteExistingFileGuardHook`、`EditErrorRecoveryHook`、`PhaseBudgetHook` 与 `PhaseTracker` |
| 配置声明式 hook：从 `settings.json` 读 `hooks` 块，`matcher` 是工具名（`*` 表示全部），`action` 支持 `deny` / `log` / `allow`；`timeoutMs` 默认 5000、`failClosed` 默认阻断；CLI 启动时读 `settings.json` 装进注册表再交给引擎 | AetherCode 仓库 `aethercode-hooks` 模块的 `io.github.maijunsec.aethercode.hooks.SettingsHooks` 与 `io.github.maijunsec.aethercode.hooks.HookRegistry`，以及 `aethercode-cli` 模块的 `io.github.maijunsec.aethercode.cli.Main`；回归用例 `SettingsHooksR419gTest`、`HookRegistryR419gTest`、`MainSettingsHooksR419gTest` |
| 「哪些时机有东西可以拒绝」是**一张表**，注册表的失败路径与模型侧的桥都读它（`PRE_TOOL_USE` / `USER_PROMPT_SUBMIT` / `PRE_MODEL_QUERY` 三个 kind）；超时那条说明现在写准了两件事：**失败处理给的是「跳过」就继续、给的是「拒绝」就断在那里**，而**那个 hook 自己的工作并没有被停掉**（它的 future 从来没有被取消过） | AetherCode 仓库 `aethercode-hooks` 模块的 `io.github.maijunsec.aethercode.hooks.HookRegistry` 的 `canRefuse` 与 `onHookFailure` |
| 内置写保护守卫**不再就地改工具实参**（那张 map 权限判定与审计随后都要读），改用**工具自己的那把钥匙**（`mode="overwrite"` / `mode="append"`）；追加写有自己的一条拒绝话术 | AetherCode 仓库 `aethercode-hooks` 模块的 `WriteExistingFileGuardHook` 的 `BLOCK_MESSAGE` 与 `BLOCK_MESSAGE_APPEND`，以及 `aethercode-core` 模块的 `io.github.maijunsec.aethercode.core.tool.WriteMode` |
| 整条 hook 机制的设计说明与 TUI 侧的 hook 改动 | AetherCode 仓库 `doc/tech-docs/hook-system.md` 与 `aethercode-tui/docs/R90-HOOK-MUTATION-AND-AGENT-LEVEL-ROLE.md` |
