---
layout: article
title: 编译命令捕获：为什么一层 hook 抓不全，以及三层该怎么切
date: 2026-12-03 19:00:00 +0800
tags: [编译命令, 编译数据库, 工程方法]
categories: [程序分析]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：给静态分析器喂准确的编译命令，是所有基于编译的 SAST 的第一步。这件事看起来是「hook 住编译器」，实际上要切三层：**进程层**（谁真的创建了进程）、**脚本层**（哪些命令根本不创建进程）、**语言层**（一行命令行怎么变成结构化的编译命令）。本文先横向对比现有的主流做法，再给出一套已跑起来的跨平台实现（Windows 调试器 API + Linux `LD_PRELOAD` + JVM 字节码增强）在这三层上的实测边界——重点是三个「静默失败」最贵的地方：漏掉内建命令、声明式导出漏掉非编译调用、编译成功但捕获为空。

<!--more-->

这篇接的是我此前写过的两篇：《C/C++ 编译命令捕获机制及实现》与《Java 编译命令捕获机制及实现》。那两篇给的是**方法清单**——有哪些框架可用、技术栈该怎么搭。等真做了一遍才发现，清单里最关键的一条在实现层面被推翻了：Windows 上该走的不是进程内 hook，而是调试器 API。

所以这篇不再是一份清单，而是一条**从「我要拿到编译命令」到「我知道自己拿到了什么、还没拿到什么」**的完整路径：先横向对比现有做法，再逐层讲清楚一套跨平台实现（[CommandCapture](https://github.com/maijun-sec/CommandCapture)，MIT 开源）在这条路径上的实测边界。

## 一、先把问题问对：你要的是哪一条命令

给分析器喂编译命令，难点不在「拿到命令行」——命令行是最容易拿的东西。难在**判定哪一条才是编译命令，以及这条命令缺了什么**。

一次真实构建里跑过的东西长这样。Windows 上直接调 ninja（不经 CMake），实测捕获到的进程树是：

```
ninja → cmd.exe /C → c++.exe → c++ → cc1plus → as → collect2 → ld
```

深度 5。这里面：

- `c++.exe` 是**驱动**——它读参数、决定调用哪个后端；
- `c++` / `cc1plus` 是**编译器前端**——真正把 C++ 翻译成汇编；
- `as` 是**汇编器**，`collect2` / `ld` 是**链接器**。

只有 `c++.exe` 那一条是你要的。后面几条是编译器自己的内部步骤：它们也是真实进程、也带完整命令行，但拿它们当编译命令，只会让分析器对着 `.s` 和目标文件做一遍无用功。

所以第一层判断是：**你要的是驱动层的那条命令，还是编译器层的那条**。两边都拿得到，但驱动那条带的是你写的参数，编译器那条带的是驱动翻译后的参数——给分析器用，要的是前者。

第二层判断更麻烦：**同一次构建里，命令不止一条**。CMake 的 configure 阶段会做编译器探测（`TryCompile`），实测一次 configure 就产生 38 个事件；MSBuild 会在 `cmd.exe /Q /D /C ...exec.cmd` 里藏真正的编译命令；make 的 recipe 实际是 `sh -c "recipe"`，真正命令在 sh 内部再 exec 一层。

**更根本的差别在来源**——命令的来源分三种，性质完全不同：

| 性质 | 含义 | 例子 |
|---|---|---|
| 声明式 | 构建系统自己说要跑什么 | CMake 的 `compile_commands.json` |
| 观测式 | 实际跑了什么 | 调试器 / `LD_PRELOAD` 看到的事件 |
| 解析式 | 从别处的文本里反推 | 解析构建日志、解析 `.vcxproj` |

这三种的可靠性差别很大，是本文后面所有结论的基础。

## 二、现有做法横向对比

### 2.1 观测式：看进程

**strace / ptrace**（Linux 原生）：`strace` 能看到所有系统调用，`ptrace` 是它的底座。优点是零依赖、覆盖全；缺点是输出量大、语义要自己还原。

**`LD_PRELOAD` 注入 shim**（Linux）：拦截 `execve` 系与 `posix_spawn` 系，把 `(pid, ppid, argv, cwd)` 写回父进程。这是 Bear 这类工具的底层机制。

**调试器 API**（Windows）：`CreateProcessW(..., DEBUG_PROCESS)` 启动目标，内核自动把整棵进程树纳入调试，调试器侧在 `WaitForDebugEvent` 循环里收事件。

**做编译命令捕获的同类工具，在 Windows 上用的是调试器 API，不是进程内 hook。** 这一点和不少资料的默认印象相反，后面 §4.1 会给出实测对照。

`LD_PRELOAD` 路线有三个绕不开的限制，且都不是实现问题：

- **静态链接的二进制不走动态链接器**，shim 对它完全无效——它内部再拉起的子进程永远抓不到；
- **setuid/setgid 程序，内核会丢弃 `LD_PRELOAD`**；
- **很多构建系统会清空或重写环境变量**，`LD_PRELOAD` 被清掉，深层子进程就逃逸了。

第三条有成熟的对策：在 hook 到的 `execve` 里把 `LD_PRELOAD` 和采集地址**重新写回**即将传给子进程的环境块，所谓「环境变量自愈」。Windows 上有完全对应的机制要处理——`PATH` 被清空、`cmd.exe` 的 `/D` 开关、PowerShell 的 `$env:PATH` 覆盖。

后两条是内核语义，改不了。

### 2.2 声明式：构建系统自己说它要跑什么

| 工具 | 原理 | 平台 | 覆盖范围 |
|---|---|---|---|
| CMake | 原生 `CMAKE_EXPORT_COMPILE_COMMANDS=ON` | 全 | 只记 C/C++ 编译 |
| Ninja | 原生 `ninja -t compdb` | 全 | 同上 |
| Clang | `-MJ` 逐文件生成 | 全 | 同上 |

声明式**快、零权限、零干扰**，是性能敏感场景下的正确补充。但它有一个致命弱点：

> CMake 的 `compile_commands.json` **不包含** `custom_command`、`add_test`、install 步骤，以及所有非编译调用。

对「我只需要编译命令」这个需求，声明式够用；对「我要知道这次构建到底干了什么」这个需求，声明式根本不满足。

而且声明式和观测式的差别不只是覆盖面——**声明式是构建系统的自我陈述，观测式是事实**。构建系统的自我陈述可能过时、可能漏、可能和你要分析的那次构建不是同一份配置。

### 2.3 搭桥：介于观测与声明之间

搭桥的做法是：把构建配置里的 `CC` / `CXX` 指向一个包装脚本，包装脚本记下命令行再 `exec` 真正的编译器。

它确实看到了真实的编译器调用，所以算观测；但它**必须先修改被观察的构建**才能看到——这又把它拉回声明式那一侧。

```bash
#!/bin/bash
# capture.sh

# record the command line and work directory
work_dir=$(cd $(dirname $0);pwd)  # 当前命令执行路径
command=$@  # 当前的编译命令
# record workdir command  -- 这就是在 clang 编译数据库中我们可以拿到的

# 继续执行原始命令
exec $@
```

```bash
CC=capture.sh gcc
CXX=capture.sh g++
```

商业静态分析工具的编译器 wrapper 模式本质也是这一类。这条思路的成熟实现有 intercept-build（编译器 wrapper 或 `LD_PRELOAD`）和 cdcc（wrapper + SQLite）。

搭桥的代价是**它会改变被观察对象的行为**：包装脚本多了一层进程，`$0`、`argv[0]`、进程树形状都变了，某些构建系统对 `CC` 的探测逻辑会因此走偏。

### 2.4 解析式：从日志和工程配置里反推

解析式不去跑构建，而是从别处的文本里把编译命令反推出来。

| 工具 | 原理 | 平台 | 覆盖范围 |
|---|---|---|---|
| compiledb（原 compiledb-generator） | 解析 `make --dry-run` 的输出 | 全 | 仅 make，**是解析不是观测** |
| Visual Studio 工程配置解析扩展 | 解析 `.sln` / `.vcxproj` | Windows | MSBuild 项目 |

这一类的价值在于**不用跑构建**——拿一份现成的构建日志就能出结果。但准确性取决于那份文本的保真度：日志里被截断、被改写、被多层 wrapper 套住的命令，解析出来的就是错的。

### 2.5 一条结论

把这几类摆在一起：

> **声明式快但有洞，解析式是猜测，观测式是事实。**
>
> 对「把这次构建的编译命令准确地交给分析器」这个目标，主路径应该是观测式；声明式适合做补充和交叉校验；解析式只适合兜底。

这条结论在实现层面还会被推进一步——§3 会说明，即使选了观测式，单靠进程级机制**仍然抓不全**。

## 三、关键分水岭：`cd` 根本不是一个进程

这是整个问题里最容易被误解、也最值得单独讲的一点。

`cd` 的语义是**改变当前进程的工作目录**。而工作目录是**每进程**的属性——子进程从父进程继承一份副本，改自己的那份对父进程无效。

```
shell (cwd = /home/me)
  └─ fork → 子进程执行 "cd /tmp" → 子进程 cwd 变了 → 子进程退出
shell (cwd = /home/me)   ← 什么都没发生
```

如果 `cd` 是外部程序，那它改了目录也白改——父进程的目录不会跟着变。**这就是所有 shell 都把 `cd` 做成内建命令的根本原因，不是性能选择，是语义约束。**

同类的还有 `exit`（必须终止 shell 自己，不能终止子进程）、`export` / `unset`（必须改 shell 自己的环境变量）、`source` / `.`（必须在当前 shell 进程里执行，而不是 fork 一个新的）。

`echo` / `pwd` 是个例外：它们**可以**是外部程序（`/bin/echo` 确实存在），做成内建只是为了省掉 fork 开销。而 `cmd.exe` 有约 30 个这类内建命令。

### 3.1 实测：只有内建命令的脚本，运行时事件为 0

```bat
@echo off
cd C:\Windows
echo hello
set FOO=bar
dir > nul 2>&1
if 1==1 echo cond
```

```
$ ccap run builtins_only.bat --no-scan --format text
[000001] d=0 RT pid=16684 cmd.exe /c .../builtins_only.bat
```

只有 `cmd.exe` 自己。**7 个内建命令，0 个运行时事件。**

换成外部命令，立刻就有事件：

```bat
@echo off
where.exe cmd
```

```
[000001] d=0 RT pid=17452 cmd.exe /c .../external.bat
[000002] d=1 RT pid=19044 where.exe cmd     ← 真的有进程
```

加了静态分析层之后，内建命令才会出现，而且标成 `ST`（静态层）而不是 `RT`（运行时层）：

```
[000002] d=0 ST pid=- cd C:\Windows   [builtin.bat:2]   (builtin)
```

`pid=-` 就是「**没有进程**」。

### 3.2 于是结论是：两种不同的能力

> **「能拿到 `cd`」和「能抓到进程」是两个不同的能力。**
>
> 前者需要**读脚本源码**，后者需要**看进程**。

任何声称「我捕获到了整个构建」的工具，都必须回答一个问题：**你的内建命令从哪来的？**

所以采集必须分两层：

| 层 | 回答什么 | 手段 | 覆盖 |
|---|---|---|---|
| 运行时层 | 哪些进程真的被创建了 | 调试器 / `LD_PRELOAD` | 外部程序、编译器、构建工具 |
| 静态分析层 | 脚本里写了哪些命令 | 读脚本源码 | `cd` / `echo` / `set` / `for` / `if` 等内建命令 |

两层的事件用统一的结构输出，靠 `source` 字段区分（`RT` / `ST`）。

静态分析层的边界也很清楚：**它处理的是脚本源码，不是运行时状态**。

- `eval "$CMD"` 这种动态构造——无解；
- `cd %MYDIR%` 报的是**未展开的原文**，要拿到实际目录得建模环境变量；
- `for %i in (1 2 3) do cmd` 报**一次** `cmd`，不报 3 次（命令是什么是对的，但次数不准）；
- `Invoke-Expression "git status"` 里的实际命令**能**提取；`Invoke-Expression $cmd` 变量形式**不猜**——宁可少报，也不产生伪命令。

最后一条是刻意的取舍：**一个凭空猜出来的命令，比一条缺失的命令更危险**。

## 四、运行时层：两个平台怎么落地

### 4.1 Windows：调试器 API

```
CreateProcessW(target, ..., DEBUG_PROCESS)
        ↓
  ┌─────────────────────────────────────────────┐
  │  WaitForDebugEvent 循环                     │
  │   CREATE_PROCESS_DEBUG_EVENT → 记录事件     │
  │   EXCEPTION_DEBUG_EVENT    → DBG_CONTINUE    │
  │   EXIT_PROCESS_DEBUG_EVENT → 移除存活集合   │
  └─────────────────────────────────────────────┘
        ↓
  从被调试进程 PEB 读：
    ProcessParameters->CommandLine  （真实命令行）
    ProcessParameters->ImagePathName
    ProcessParameters->CurrentDirectory
  父进程 PID：
    NtQueryInformationProcess(ProcessBasicInformation)
      -> PROCESS_BASIC_INFORMATION.InheritedFromUniqueProcessId
```

三个必须知道的事实：

**第一，命令行不在事件结构里。** `CREATE_PROCESS_DEBUG_INFO` 根本没有 `lpCommandLine` 字段。真实命令行要从被调试进程的 PEB 里读：`PEB → ProcessParameters`（`RTL_USER_PROCESS_PARAMETERS`）→ `CommandLine` / `ImagePathName` / `CurrentDirectory`。

**第二，父进程 PID 不要去猜 PEB 偏移。** 那个位置读出来是 `0xFFFFFFFF`——它在 64 位下不是父 PID。正确做法是 `NtQueryInformationProcess(hProcess, ProcessBasicInformation, ...)`，取 `PROCESS_BASIC_INFORMATION.InheritedFromUniqueProcessId`。

**第三，WOW64 有两个 PEB。** 64 位目标读 PEB64，32 位目标读 PEB32，两者差 `0x1000`。`NtQueryInformationProcess(ProcessBasicInformation)` 给的是 64 位视角的 PEB，`ProcessWOW64Information` 给的才是 PEB32。命令行从 PEB64 读，但清 `BeingDebugged` 标志的补丁必须打到 PEB32——**对 PEB64 打补丁，目标完全没反应**。

#### 为什么是调试器 API，而不是 hook

这是本文要修正的一个旧结论。Windows 上做进程捕获有五条路，实测对照如下：

| 机制 | 需要管理员 | 覆盖 | 判断 |
|---|---|---|---|
| `CreateProcessW` + `DEBUG_PROCESS` | **否** | 整棵树 | 主路径 |
| `DebugActiveProcess` | 否 | 只跟被 attach 的那一个 | 容易用错 |
| 进程内 hook（如 Detours） | 否 | 进程内部调用 | 能力足够，但有注入竞态、需注入系统服务、会被安全产品标记 |
| ETW 内核进程事件 | **是** | 整棵树 | 权限出局 |
| WMI / CIM 轮询 | 否 | 漏短命进程 | 只能补充 |

本机实测（非管理员，Windows 10 19045）：`CreateProcessW` + `DEBUG_PROCESS` 捕获到 3 个 `CREATE_PROCESS`（根 / 子 / 孙）；`DebugActiveProcess` 只捕获到 1 个。ETW 的内核 session 在非管理员下直接 `Access is denied`。

**`DebugActiveProcess` 与 `DEBUG_PROCESS` 的区别是分水岭**：前者只跟一个进程，后者跟整棵树。

对进程内 hook 这条路的判断是：**它能做的事，调试器 API 大多能做，而且更干净。** 它多出来的那点能力（进程内部的 hook），恰好是「观测命令」这个需求不需要的；而它带来的注入竞态、系统服务注入、被安全产品标记，都是实打实的成本。

ETW 的唯一理论优势是「内核层」——它能抓到静态链接程序拉起的子进程。但调试器 API 同样是内核在创建进程时通知，**这个优势并不存在**。

#### 两个必须自曝的副作用

**第一，目标知道自己被调试。** `DEBUG_PROCESS` 一定会让目标看到 `PEB.BeingDebugged == 1`。可以清掉它：

| 检测方式 | 能否清掉 |
|---|---|
| `PEB.BeingDebugged` | ✅ 清零 |
| `IsDebuggerPresent()` | ✅ 返回 0（读的是同一个标志） |
| `CheckRemoteDebuggerPresent()` | ❌ 仍为 1（查内核的调试对象列表，用户态改不了） |

默认关闭。静默改变被观测程序的行为不是好习惯，只有确实知道目标会因此改变行为时才开。

**第二，树内进程之间的 socket 会被阻断。** 这是实测踩到的、文档里最容易被漏掉的一条：

| 场景 | 结果 |
|---|---|
| 进程内连接（同进程） | ✅ 正常 |
| 被调试树内的进程 → 树外的服务器 | ✅ 正常 |
| 被调试树内的进程 → 树内的另一个进程 | ❌ 超时 |

Gradle 的 client 和 daemon 恰好都在树里，所以直接报 `Could not connect to the Gradle daemon`。绕过办法是在树外先起一个 daemon 复用它——但那样 daemon 里没有注入点，捕获是空的。Maven 不受影响：它的编译是**进程内**的，没有 daemon，也没有跨进程 socket。

### 4.2 Linux：`LD_PRELOAD` shim

```
fork() → 子进程
  setenv("LD_PRELOAD", ccap_shim.so)
  setenv("CCAP_SHIM_FD", 3)
  execv(target)
        ↓
  shim 拦截 execve 系 / posix_spawn 系
    → 把 (pid, ppid, argv, cwd) 写到 fd 3
        ↓
  父进程 poll() 读管道 → 构造事件 → 算深度
```

拦截面是 9 个符号（`execve` / `execv` / `execvp` / `execvpe` / `execle` / `fexecve` / `execveat` / `posix_spawn` / `posix_spawnp`），用 `nm -D` 逐个核对过符号是精确匹配的。

注意 `__execve` / `__posix_spawn` 这两个内部符号：**现代 glibc 不导出它们**，按名字 hook 不可能。`posix_spawn` / `execve` 本身已经覆盖，实测 make / cmake / gcc 全链路都抓到了。

#### 深度怎么算

`exec` / `posix_spawn` **不改变 pid**——被替换的进程和替换它的进程是同一个 pid。所以 shim 报出的 `(pid, ppid)` 的真实含义是：

> 「pid 为 P 的那个进程（父进程是 Q）即将被替换成新程序」

于是：

```
depth(P) = depth(Q) + 1
```

Q 就是事件里的 `ppid`。同一个 pid 反复 exec 出来的每一条事件都是**同一层**（进程替换不改变层级）。

这里有两个极易写错的地方：

1. **兜底值必须是 0，不是 1。** 查不到父进程只可能是根进程这一层。
2. **采集器自己的 pid 要预先登记为 -1。** 否则根进程的 `ppid`（= 采集器的 pid）查不到，整条 exec 链都会掉回兜底值。

#### 根事件从哪来

fork 出来的子进程是采集器自己（没链接 shim），它调用 `execv` 时 shim 还没加载——**那次 exec 拦不住**。

所以根命令由**父进程补报**一条，事件里带说明：

```
"notes": ["root (reported by ccap: the first exec happens before LD_PRELOAD takes effect)"]
```

#### 内核限制要明确报出来

shim 在每次 hook 时检查目标 ELF 的程序头（只读文件头，几百字节）。静态链接的二进制没有 `PT_INTERP`，`LD_PRELOAD` 对它完全无效——**它内部再拉起的子进程永远抓不到**。

早期版本只诊断**根目标**，中间产物是盲区。现在每个事件都单独标记：

```
"notes": ["target is statically linked - LD_PRELOAD cannot hook it, so any
           child processes it spawns will NOT be captured"]
```

setuid 程序同理。

### 4.3 完整性要能自证

这是三层里最容易被忽略、但对使用者最重要的一层。

每次采集结束，输出里都要有一句结论，明确回答「你看到的这些，是不是全部？」：

```
"capture completeness: COMPLETE for process creation (DEBUG_PROCESS sees every
 descendant); script builtins are covered by the static analysis layer"
```

已知有丢失时明确说 `PARTIAL` 并说明原因（超时截断 / 静态链接的中间产物）。

**静默丢事件是最坏的失败模式。** 一个少了几百条编译命令的编译数据库，比一个明确报「这里抓不到」的数据库危险得多——因为前者看起来是完整的。

配套的还有一条：**过滤掉的条目也要计数**。

```json
"notes": ["filtered out 47 event(s) by --exclude/--include (kept 12 of 59)"]
```

被过滤掉的命令在展示时也要带上**被丢弃的原因**（`dropped: script (no compilation happens)`），这样你能确认「过滤掉的是脚本」而不是「它没被识别」。

## 五、Java 那条路：从结论走到实现

Java 的情况和 C/C++ 不一样，值得单独讲。

JVM 编译需要的信息少得多：源代码列表（或源码根路径）、编码方式、第三方依赖（classpath），Android 场景再加 bootclasspath。所以「捕获编译命令」在 Java 上其实是「捕获一次编译的真实参数」。

这件事在我此前那篇 Java 文章里给出的判断是：**基于构建工具的插件**（Maven / Gradle / Ant 插件）能拿到大部分信息，但**不是所有构建工具都能这样适配**，而且——这是关键——

> **因为所有的工具，都可以使用非 fork 的方式进行 Java 代码的编译，也就是说，没有新的 javac 命令，所以，命令行参数捕获的方式，肯定是无法应用在 Java 编译参数捕获上面的。**

非 fork 编译意味着编译器跑在构建工具自己的 JVM 里，**根本没有 `javac` 这个进程**。命令行捕获在这里是死路。

于是另一条路：**字节码增强**。给 JVM 挂一个 agent，在编译器真正执行的那一刻把参数取出来。这个方案不需要用户改构建配置，而且和 C/C++ 那侧的思路一致。

这个结论是对的。难的是把它做出来。

### 5.1 声明式入口点表

实现上最关键的一步，是**不写「通用反射提取器」，而是声明每个编译器的入口点**。

原因是三种 JVM 语言连「编译命令行」长什么样都不一致：

- **javac** 有 8 条不同的路径，取决于怎么被调起：命令行驱动、`javax.tools` API、IDE 路径、run 风格 API。选项在命令行路径上是 `String[]`，在 API 路径上是 `Iterable<String>` 加一个独立的 `Iterable<FileObject>`。
- **kotlinc** 只有一个真正的入口（`CLICompiler#exec(PrintStream, String...)`），`main` 只是它外面的一层壳。选项装在一个**生成的**参数对象里：classpath 是 `K2JVMCompilerArguments#getClasspath()`，输出目录是 `getDestination()`，源文件是**自由参数**。
- **scalac** 在 `Main#main` / `Main#process` 上收一个普通 `String[]`，根本没有参数对象。

一个通用反射提取器得同时知道三种形状，而且至少有一种会错。所以入口点按语言声明，参数怎么送达由 `EntryPoint.Kind` 决定。

入口点类名**必须对着真实 jar 用 `javap` 核过**，不能照文档猜。典型例子：`javax.tools.JavaCompiler` 在现代 JDK 上是**接口**，根本没有 `run` 方法——hook 它永远不会触发；`run` 方法在 `com.sun.tools.javac.api.JavacTool` 上。

> **只 hook 一个入口点意味着捕获会静默漏掉所有走别的路径的构建。这个失败是不可见的：扫描照跑，就是没有捕获。**

### 5.2 失败形态是统一的

这套实现里每一个坑，失败形态都是同一个：

> **编译成功，捕获不出现，而且没有报错。**

原因链条是固定的：

1. advice 被应用了（transform 成功）；
2. 但 advice 里的某个假设不对——类不可见 / 参数位置不对 / 方法根本没被调用；
3. 异常被吞掉，或者方法压根没被调到；
4. 捕获不出现。

两个最深的坑都落在这个形态上。

**第一个：模块看不见 agent 自己的类。** agent 注入到目标 JVM 后，它自己的类不在目标能看见的类加载器里——advice 里直接调 agent 的方法，会抛 `NoClassDefFoundError`，而这类错误通常被 `suppress = Throwable` 吞掉。结果是：编译成功，agent 打印「agent installed」，捕获永远不出现，而且一句错都没有。

解法是让 advice 只调一个放在 **bootstrap class loader** 上的桥（`CompiledSourcesBridge`），由桥用反射去够别的。而这个 bootstrap jar 里该带哪些类——**是算出来的，不是列出来的**：从字节码的常量池算出类闭包。任何「手工枚举依赖」的清单都会在某个时刻漏掉一个合成类（比如编译器生成的 `Foo$1`——写代码的人根本不会想到它），而失败的形态是「完全静默、彻底丢失」。

**第二个：编译器在哪个类加载器上，决定了能不能抓到。** ByteBuddy 的 `AgentBuilder.Default` **默认忽略两个类加载器**：bootstrap 和 platform。被它们加载的编译器类**永远不会被织入**。

| 编译器的类加载器 | 抓得到吗 |
|---|---|
| 应用类加载器（`java -cp tools.jar`） | ✅ |
| bootstrap（`-Xbootclasspath/a:tools.jar`） | ❌ 默认被忽略 |
| platform（JDK 9+ 的 `jdk.compiler` 模块） | ❌ 默认被忽略 |

Gradle 踩的就是这个。修法是放宽类加载器匹配，但**只放宽 loader 限制，保留 ByteBuddy 对自己类和反射内部的保护**——这后半句不能省。

这两条合起来给出一条硬规矩：**bridge 里的失败要报告，不要静默吞**。静默的失败等于看不见的不完整捕获。

配套的还有一条测试纪律：**端到端测试要跑真实编译器**。单元测试证明不了 advice 真的触发——mock 能证明 mock 是好的。

### 5.3 顺带一个 Java 独有的坑

JVM 侧还有一条和 OS 层无关的限制：**`javac` 本身不能带 `-javaagent`**（它不是 JVM 启动器）。Java 8 上还得自己把 `tools.jar` 放进 classpath；Kotlin / Scala 的编译器版本和 JDK 版本之间还有一堆交叉约束（某个 Kotlin 版本在某个 JDK 上必然失败）。

这类约束是**编译器版本矩阵**问题，和捕获机制无关，但同样会让「编译成功、捕获为空」发生——所以必须逐个编译器版本核对，而不是笼统地说「支持 JDK 8 及以上」。

## 六、语言层：从命令行到编译数据库

前两层解决「看到什么」和「看到全部」。第三层解决「把它变成分析器能吃的东西」。

这一层有个很好的性质：**它不关心命令是怎么来的**，只吃「命令行文本 + 工作目录」。所以下面四种来源都能吃，格式自动识别：

| 来源 | 怎么喂给它 |
|---|---|
| 自己捕获的事件流 | `ccap compdb export events.ndjson` |
| 普通文本（每行一条命令） | `ccap compdb export commands.txt` |
| 构建日志 | `ccap compdb export build-log.txt` |
| 已有的 `compile_commands.json` | `ccap compdb export compile_commands.json` |

### 6.1 识别编译器：规则表，不是 if-else

编译器识别必须是一张**可扩展的规则表**，匹配顺序是**精确名 → 前缀规则 → 后缀规则**。

后缀规则负责 `gcc-11` / `g++-12` / `clang-15` 这类带版本号的名字。

前缀规则存在是因为交叉编译器：`arm-none-eabi-g++` 的 basename 是 `g++`，但它跟本机 `g++` **不是同一个编译器**，不能混为一谈。

### 6.2 别名：软连接真实路径互认

现实中 `/usr/bin/cc → /usr/bin/gcc → /usr/bin/gcc-11` 这种链很常见。做法是解析真实路径，把同一真实路径下的所有名字归成一组——真实命令和软连接命令互为别名。否则同一次构建里的 `cc` 和 `gcc` 会被当成两种编译器。

### 6.3 wrapper 前缀要剥掉

静态分析工具的构建日志里，编译器前面常套着一层 wrapper：

```
COMPILING '/opt/bin/sa-translate g++ -c -o property.o property.cpp '
```

真正的编译器是**第二个** token。不剥掉的话，编译器会被认成 wrapper 的名字——一个根本不存在的编译器——于是 kind 判断不出来，参数全部解析错。

这里的关键是**只剥已知的 wrapper 名模式**，不剥任意同前缀的名字：用户真有个名字差不多的工具怎么办。剥除规则应该是**工具无关的通用写法**，不绑定任何厂商的拼法。

### 6.4 提取与导出

提取项按编译器分派，适配器之间互不依赖——加一种新编译器就是加一个文件，其它文件一行都不用动：

| 类别 | GCC/Clang | MSVC |
|---|---|---|
| 包含路径 | `-I` | `/I` |
| 系统包含路径 | `-isystem` | `/external:I` |
| 宏定义 | `-D` | `/D` |
| 语言标准 | `-std=` | `/std:` |
| 源文件 | 位置参数 | 位置参数 |
| 输出文件 | `-o` | `/Fe` `/Fo` |
| 强制包含 | `-include` | `/FI` |
| 显式语言 | — | `/TP` `/Tp<file>` `/TC` |

导出成 clang 的 `compile_commands.json` 时，用 `arguments` 而不是 `command`——前者不需要处理命令行转义，消费方两种都支持，但 `arguments` 更不容易出错：

```json
[
  {
    "directory": "/export/home/acc/qt/qmake",
    "arguments": ["g++", "-c", "-o", "property.o", "-I.", "-Igenerators", "-DQT_NO_TEXTCODEC", "property.cpp"],
    "file": "/export/home/acc/qt/qmake/property.cpp"
  }
]
```

还有两个容易被忽略的正确性要求：

**第一，翻译成 clang 命令时，有损的选项必须报出来，不能静默丢。** MSVC 的 `/EHsc` / `/MD` 没有 clang 等价物——丢掉就等于编译语义变了。正确做法是逐条报出损失，运行时库那类影响 ABI 的单独标出。

**第二，驱动选择不能只看扩展名。** MSVC 的 `/TP`（`.c` 按 C++ 编译）选错驱动是有后果的：`clang++` 链接 libstdc++，**会改变 ABI**。

### 6.5 JVM 侧的字段为什么要分开

JVM 编译由 **classpath** 描述——一堆 jar 和 class 目录。而 C/C++ 那侧的 `includeDirs` 是**头文件搜索路径**。这两件事真的不一样：消费者可能要去一个 jar 里找 class，而不是在目录里找头文件。

所以结构化字段是分开的（`classpathDirs` / `moduleDirs` / `processorDirs` / `includeDirs`），不是复用同一个。

还有一条职责划分上的经验：**选项不要解析两遍**。agent 已经解析过了，它有每编译器一张的选项表——那是在知道编译器语义的地方解析的。再解析一遍就是同一张表的两个实现，然后它们会各自漂移。所以结构化字段照单全收。

## 七、三条可以带走的判断

**一、观测优于声明。** 声明式导出快、无干扰，但它漏 `custom_command` / `add_test` / install 步骤和所有非编译调用，而且它是构建系统的自我陈述，不是事实。正确姿势是观测做主路径，声明式做补充和交叉校验。

**二、完整性必须能自证。** 每次采集都要给出「这些是不是全部」的结论：能就说 COMPLETE，不能就说 PARTIAL 并说明原因（静态链接、setuid、超时截断）。过滤掉的条目要计数，被丢弃的命令要带原因。**静默丢事件是最坏的失败模式**——一个少了几百条编译命令的编译数据库，比一个明确说「这里抓不到」的数据库危险得多。

**三、抓不全通常不是机制问题，是语义问题。** 内建命令抓不到，是因为 `cd` 根本不是一个进程；编译成功但捕获为空，是因为类加载器不匹配或者模块看不见 agent 的类；声明式导出漏掉非编译调用，是因为它压根不是观测。**这三个问题的解法都在「承认边界并把它说出来」，不在「再写一个 hook」。**

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 一次真实构建里的进程树（ninja → cmd.exe /C → c++.exe → c++ → cc1plus → as → collect2 → ld，深度 5）；cmake configure 38 个事件 | [CommandCapture · 实测覆盖的场景](https://github.com/maijun-sec/CommandCapture#实测覆盖的场景) |
| 两层捕获的划分与 `cd` 的语义论证；`RT` / `ST` 事件区分；内建命令的静态事件输出 | [CommandCapture · 为什么需要两层捕获](https://github.com/maijun-sec/CommandCapture#为什么需要两层捕获) |
| Windows 调试器 API 采集原理、PEB 读命令行、`NtQueryInformationProcess` 取父 PID、WOW64 双 PEB 差 `0x1000` | [CommandCapture · Windows 采集原理](https://github.com/maijun-sec/CommandCapture#windows-采集原理)、[Windows 采集原理设计文档](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/WINDOWS-CAPTURE-PRINCIPLE-2026-10-27.md) |
| Linux `LD_PRELOAD` shim 采集原理、深度计算、根事件补报、静态链接诊断 | [CommandCapture · Linux 采集原理](https://github.com/maijun-sec/CommandCapture#linux-采集原理) |
| 内建命令不是进程；7 个内建命令 0 个运行时事件；声明式 vs 观测式的对比；各构建系统的调用模式 | [CommandCapture 调研报告（跨平台脚本/构建命令捕获）](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/RESEARCH-COMMAND-CAPTURE-2026-10-27.md) |
| JVM 捕获：声明式入口点表、三种语言三种形状、bootstrap 桥与类闭包、类加载器覆盖、失败模式、Gradle daemon 限制 | [JVM 编译捕获（ccap_jvm）](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/JVM-CAPTURE-2026-11-02.md) |
| 编译器规则表、软连接别名互认、wrapper 前缀剥离、提取项矩阵、`compile_commands.json` 导出格式 | [CommandCapture · 编译命令工具（`ccap compdb`）](https://github.com/maijun-sec/CommandCapture#编译命令工具ccap-compdb) |
| 已知缺口清单（静态分析边界、内核限制、翻译损失、构建工具覆盖范围） | [CommandCapture · 已知缺口](https://github.com/maijun-sec/CommandCapture#已知缺口) |
| `compile_commands.json` 的字段规范与 `arguments` / `command` 两种写法 | [LLVM · JSON Compilation Database](https://clang.llvm.org/docs/JSONCompilationDatabase.html) |
| Ninja 的编译数据库导出 | [Ninja 手册 · `ninja -t compdb`](https://ninja-build.org/manual.html#_compdb) |
| `LD_PRELOAD` 注入机制与 `execve` / `posix_spawn` 的覆盖方式 | [man7 · execve(2)](https://man7.org/linux/man-pages/man2/execve.2.html)、[man7 · posix_spawn(3)](https://man7.org/linux/man-pages/man3/posix_spawn.3.html) |
| `ptrace` 作为可观测进程系统调用的 Linux 原生接口 | [man7 · ptrace(2)](https://man7.org/linux/man-pages/man2/ptrace.2.html) |
| 编译数据库生成器的既有实现（`LD_PRELOAD` 拦截 execve） | [Bear](https://github.com/rizsotto/Bear) |
| 以编译器 wrapper 或 `LD_PRELOAD` 为基础的既有实现 | [intercept-build](https://github.com/llvm/llvm-project/tree/main/clang/tools/scan-build-py/bin/intercept-build)、[cdcc](https://github.com/gicmo/cdcc) |
| 从 `make --dry-run` 输出解析编译命令的既有实现 | [compiledb（原 compiledb-generator）](https://github.com/nickdiego/compiledb) |
| 既有编译数据库生成器中友好协议的一支 | [CodeChecker](https://codechecker.readthedocs.io/) |
| 读取 Visual Studio 配置直接生成 clang 编译数据库的既有工具 | [clang-power-tools](https://github.com/Caphyon/clang-power-tools) |
| JVM 字节码增强所用的 agent 库 | [Byte Buddy](https://bytebuddy.net/) |
