---
layout: article
title: 命令捕获的两层机制：CommandCapture 如何跨平台拿到真实的编译命令
date: 2026-12-03 19:00:00 +0800
tags: [编译命令, 编译数据库, 工程方法]
categories: [程序分析]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：[CommandCapture](https://github.com/maijun-sec/CommandCapture) 要解决的问题是：把一次真实构建里跑过的命令完整、结构化地取出来，交给静态分析器。这件事的难点不在「拿到命令行」，而在三处：**有些命令根本不创建进程**（`cd`、`echo` 是 shell 的内建命令）；**有些语言的编译压根没有进程**（Java 非 fork 编译时编译器跑在构建工具自己的 JVM 里）；**有些失败是完全静默的**（编译成功、捕获为空、一句错都没有）。本文按这三处讲清楚它的两层捕获机制（运行时层 + 静态分析层）、两个平台各自的实现（Windows 调试器 API / Linux `LD_PRELOAD` shim）、语言层怎么把命令行变成结构化的编译命令，以及 JVM 那条完全不同的路子（java agent + ByteBuddy 挂在编译器入口点上）。

<!--more-->

## 一、整体结构：四个模块，两条命令

CommandCapture 是一个跨平台（Windows / Linux）、零第三方依赖、单文件可执行程序的 C++ 项目，MIT 协议。它的模块划分只有一条硬规矩：**依赖方向单向，且核心层不许碰任何平台 API**。

```
modules/
  ccap_core/            纯算法与纯数据，**不允许**引用任何平台 API
    core/
      event.h/.cpp             统一事件模型（CommandEvent / EventCollector）
      command_line.h/.cpp      Windows CRT & POSIX shell 命令行切分
      normalize.h/.cpp         路径归一化、可执行文件解析、环境变量展开
      script_scanner.h/.cpp    脚本静态分析（bat/cmd/sh）
      powershell_scanner.h/.cpp PowerShell 静态分析
      tree.h/.cpp              进程树视图渲染
      filter.h/.cpp            事件过滤（--exclude / --include）
      json.h/.cpp              极简 JSON 序列化与解析

  ccap_capture/         需要 OS 能力（进程捕获）
    capture/
      platform.h/.cpp          平台抽象 + 统一调度 + 完整性结论
      windows_debugger.cpp     Windows：CreateProcessW + DEBUG_PROCESS 事件循环
      peb_reader.cpp           Windows：从被调试进程读 PEB 命令行 / 父进程 PID
      linux_preload.cpp        Linux：fork/exec + 管道收集
      linux_shim.cpp           Linux：LD_PRELOAD 共享库（shim，独立构建）
      capi.cpp                 C ABI 实现
    include/
      ccap_capture.h           **稳定 C ABI**（对外唯一契约）

  ccap_compdb/          编译命令识别 / 解析 / 导出
    compdb/
      compiler_table.cpp 编译器全量表（可扩展规则）
      alias_resolver.cpp 软连接真实路径别名互认
      command_parser.cpp 多来源命令解析
      compile_command.cpp 编译命令结构化
      filter_rules.cpp   脚本/链接器/汇编器过滤
      compdb_exporter.cpp 导出 clang 编译数据库 / 分析器翻译命令
      clang_translator.cpp 把任意编译器的命令翻译成真正的 clang 命令
      jvm_capture_parser.cpp 解析 JVM 捕获 agent 产生的 JSON 捕获
    adapters/
      adapter_registry.cpp 适配器注册表
      gcc_adapter.cpp / clang_adapter.cpp / msvc_adapter.cpp / generic_adapter.cpp
      jvm_adapter.cpp       javac / ECJ / Kotlin / Scala

  ccap_jvm/              JVM 语言编译捕获（ByteBuddy agent，Maven 模块）
    ccap-jvm-capture/src/main/java/org/ccap/jvm/capture/
      CaptureAgent.java        agent 入口（premain / agentmain）
      CaptureLauncher.java     launcher：给子进程注入 agent
      Main.java                jar 的入口（分发 attach / launcher）
      CompilerEntryPoints.java 声明式入口点表（每个编译器一张）
      CompilerHooks.java       ByteBuddy Advice 钩子
      CaptureRecorder.java     记录器（bootstrap class loader）
      CompiledSourcesBridge.java 跨模块可见的桥（bootstrap）
      BootstrapClosure.java    从字节码算出 bootstrap 类闭包
      CompilerOption.java      每编译器一张的选项表
      CaptureEntry.java        捕获的数据模型
      SourcePaths.java         从编译器自己的对象里取路径
    支持的 JDK：8 及以上（agent 自身编译为 Java 8 字节码）

  ccap/                 CLI 入口
    app/
      main.cpp / cli.cpp / compdb_cmd.cpp
```

```
   ccap_compdb ──► ccap_core
   ccap_capture ──► ccap_core
   ccap ──────────► ccap_capture, ccap_compdb
   ccap_jvm      ──► （独立，不依赖上面任何一个）
```

这个依赖方向带来两个关键性质：

**`ccap_compdb` 不依赖 `ccap_capture`。** 它只吃「一串命令行 + 一个工作目录」，所以能吃 CMake / ninja / 各家构建工具产生的编译命令，不一定要自己跑捕获。

**`ccap_jvm` 是一个 Java agent，不是一个 C++ 库。** 它用 Maven 构建，产出 `ccap-jvm-capture.jar`，挂在 javac / ECJ / sjavac / kotlinc / scalac 的入口点上。

对外就两条命令：`ccap run` 负责捕获进程树，`ccap compdb` 负责把一堆命令行变成编译数据库。

## 二、运行时层：进程是怎么被看到的

### 2.1 为什么单靠一层抓不全

`cd` 的语义是**改变当前进程的工作目录**。而工作目录是**每进程**的属性——子进程从父进程继承一份副本，改自己的那份对父进程无效。

```
shell (cwd = /home/me)
  └─ fork → 子进程执行 "cd /tmp" → 子进程 cwd 变了 → 子进程退出
shell (cwd = /home/me)   ← 什么都没发生
```

如果 `cd` 是外部程序，那它改了目录也白改——父进程的目录不会跟着变。**这就是所有 shell 都把 `cd` 做成内建命令的根本原因，不是性能选择，是语义约束。**

所以采集必须分两层：

| 命令类型 | 例子 | 进程级机制能看到吗 |
|---|---|---|
| 外部程序 | `whoami`、`gcc`、`cmake` | ✅ 会创建进程 |
| shell 内建命令 | `echo`、`cd`、`set`、`for`、`if` | ❌ **不创建进程** |
| 管道两侧 | `a \| b` | ✅ 但中间有 shell 自己的 `cmd.exe /c` |
| 构建系统包装 | `ninja` → `cmd.exe /C cd . && cl ...` | ✅ 需要逐层跟踪 |

运行时层负责「真的创建了进程的事件」，静态分析层负责「扫描脚本内容，捕获内建命令」。两层的事件用统一的结构输出，靠 `source` 字段区分（`RT` / `ST`）。

### 2.2 Windows：调试器 API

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

**`DEBUG_PROCESS` 会让 Windows 自动把所有子孙进程也纳入调试**，所以整棵树都能捕获，不需要提权。这条路线的三个要点：

**命令行不在事件结构里。** `CREATE_PROCESS_DEBUG_INFO` 根本没有 `lpCommandLine` 字段。真实命令行要从被调试进程的 PEB 里读：`PEB → ProcessParameters`（`RTL_USER_PROCESS_PARAMETERS`）→ `CommandLine` / `ImagePathName` / `CurrentDirectory`。

**父进程 PID 不要去猜 PEB 偏移。** 那个位置读出来是 `0xFFFFFFFF`——它在 64 位下不是父 PID。正确做法是 `NtQueryInformationProcess(hProcess, ProcessBasicInformation, ...)`，取 `PROCESS_BASIC_INFORMATION.InheritedFromUniqueProcessId`。

**WOW64 有两个 PEB。** 64 位目标读 PEB64，32 位目标读 PEB32，两者差 `0x1000`。`NtQueryInformationProcess(ProcessBasicInformation)` 给的是 64 位视角的 PEB，`ProcessWOW64Information` 给的才是 PEB32。命令行从 PEB64 读，但清 `BeingDebugged` 标志的补丁必须打到 PEB32——**对 PEB64 打补丁，目标完全没反应**。

还有一个容易写错的判据：**结束判据是「所有被调试进程都退出了」，不是「一段时间没有事件」。** 静默期只能当安全网。

#### 被调试程序能察觉

`DEBUG_PROCESS` 一定会让目标看到 `PEB.BeingDebugged == 1`。可以清掉它：

| 检测方式 | 能否清掉 |
|---|---|
| `PEB.BeingDebugged` | ✅ 清零 |
| `IsDebuggerPresent()` | ✅ 返回 0（读的是同一个标志） |
| `CheckRemoteDebuggerPresent()` | ❌ 仍为 1（查内核的调试对象列表，用户态改不了） |

默认关闭。静默改变被观测程序的行为不是好习惯，只有确实知道目标会因此改变行为时才开。

#### 一个反直觉的副作用

调试器模式会**阻断被调试进程树内部两个进程之间的 socket 连接**：

| 场景 | 结果 |
|---|---|
| 进程内连接（同进程） | ✅ 正常 |
| 被调试树内的进程 → 树外的服务器 | ✅ 正常 |
| 被调试树内的进程 → 树内的另一个进程 | ❌ 超时 |

Gradle 的 client 和 daemon 恰好都在树里，所以直接报 `Could not connect to the Gradle daemon`。绕过办法是在树外先起一个 daemon 复用它——但那样 daemon 里没有注入点，捕获是空的。Maven 不受影响：它的编译是**进程内**的，没有 daemon，也没有跨进程 socket。

### 2.3 Linux：`LD_PRELOAD` shim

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

#### 环境变量会被构建系统清掉

很多构建系统会清空或重写环境变量，`LD_PRELOAD` 被清掉，深层子进程就逃逸了。成熟的对策是**环境变量自愈**：在 hook 到的 `execve` 里把 `LD_PRELOAD` 和采集地址**重新写回**即将传给子进程的环境块。

Windows 上有完全对应的机制要处理——`PATH` 被清空、`cmd.exe` 的 `/D` 开关、PowerShell 的 `$env:PATH` 覆盖。

#### 内核限制要明确报出来

shim 在每次 hook 时检查目标 ELF 的程序头（只读文件头，几百字节）。静态链接的二进制没有 `PT_INTERP`，`LD_PRELOAD` 对它完全无效——**它内部再拉起的子进程永远抓不到**。

早期版本只诊断**根目标**，中间产物是盲区。现在每个事件都单独标记：

```
"notes": ["target is statically linked - LD_PRELOAD cannot hook it, so any
           child processes it spawns will NOT be captured"]
```

setuid 程序同理——内核会丢弃 `LD_PRELOAD`，无法规避。

### 2.4 完整性要能自证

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

## 三、静态分析层：脚本里那些不创建进程的命令

运行时层看不见内建命令，所以必须有第二层读脚本源码。支持四类脚本：`.bat` / `.cmd` / `.sh` / `.ps1`。

产物长这样：

```
[000002] d=0 ST pid=- cd C:\Windows   [mixed.bat:2]   (builtin)
```

`pid=-` 就是「**没有进程**」——这条事件来自静态分析层，不是运行时层。

### 3.1 cmd.exe

`cmd.exe` 的解析规则要单独做，因为它的命令行语法是 CRT 规则的变体：反斜杠转义、`REM` 注释、管道两侧各自都是一条命令。实测踩过的坑包括：

- **`REM` 注释从来没被识别过**——`REM` / `Rem` / `rem` 都曾出现在命令列表里；
- **引号里的 token 不能丢**；
- **`for` 循环的迭代列表不是命令**——老实现把 `for %i in (a b) do echo loop` 报成 `a b` 而丢掉 `echo loop`；现在解析 `do` 之后的命令体；
- **内建命令不能报 "resolved" 路径**——`cd` 没有可执行文件可以解析。

### 3.2 PowerShell

PowerShell 的静态分析是词法切分 + 子表达式提取，**不是完整的 parser**，所以边界更明显：

| 场景 | 状态 | 说明 |
|---|---|---|
| 别名 / 管道 / 脚本块 / 调用运算符 / 外部程序 | ✅ | 常规形态都能认 |
| 子表达式 | ✅ | `$(Get-Date -Format o)` 里的命令被单独报出 |
| `Invoke-Expression "git status"` | ✅ | 字面量里的实际命令**会**被提取 |
| `Invoke-Expression $cmd` | ⚠️ | 变量形式**不猜**，只报 cmdlet 本身 |
| `& { }` 动态块 | ❌ | 解析不了 |
| 动态构造的命令名 | ❌ | `$cmd = "git"; & $cmd` 只能看到变量名 |

`Invoke-Expression` 只认字面量是**刻意的取舍**：宁可少报，也不产生伪命令——一个凭空猜出来的命令，比一条缺失的命令更危险。

另外还有一条判断和运行时层是分开的：**脚本判定 = 「这个名字是 shell 解释器」**（`sh` / `bash` / `cmd.exe` / `powershell.exe`），**排除名单 = 用户配置的名字黑名单**。所以 `--keep-scripts` 能把脚本命令放回来，它不是从黑名单里删掉的。

### 3.3 静态分析层的通用边界

静态分析层处理的是**脚本源码**，不是运行时状态：

- `eval "$CMD"` 这种动态构造——无解；
- `cd %MYDIR%` 报的是**未展开的原文**，要拿到实际目录得建模环境变量；
- `for %i in (1 2 3) do cmd` 报**一次** `cmd`，不报 3 次（命令是什么是对的，但次数不准）。

## 四、语言层：怎么把命令行变成编译命令

前两层解决「看到了什么」和「看到了全部」。这一层解决「把它变成分析器能吃的东西」。

它有个很好的性质：**不关心命令是怎么来的**，只吃「命令行文本 + 工作目录」。所以四种来源都能吃，格式自动识别：

| 来源 | 怎么喂给它 |
|---|---|
| 自己捕获的事件流 | `ccap compdb export events.ndjson` |
| 普通文本（每行一条命令） | `ccap compdb export commands.txt` |
| 构建日志 | `ccap compdb export build-log.txt` |
| 已有的 `compile_commands.json` | `ccap compdb export compile_commands.json` |

### 4.1 识别编译器：规则表，不是 if-else

编译器识别是一张**可扩展的规则表**：

```
Known compiler types:

  gcc      (id: gcc)
      names:  gcc g++ cc c++ cpp gcc-cc gpp
  gcc      (id: gcc-versioned)
  clang    (id: clang)
      names:  clang clang++ clang-cl clang-cpp
  msvc     (id: msvc)
      names:  cl
  iar      (id: iar)
      names:  iccarm iccarm.exe iarc ilink
  generic  (id: generic)

Versioned names are recognized too: gcc-11, g++-12, clang-15 ...
```

匹配顺序是**精确名 → 前缀规则 → 后缀规则**。

后缀规则负责 `gcc-11` / `g++-12` / `clang-15` 这类带版本号的名字。前缀规则存在是因为交叉编译器——`arm-none-eabi-g++` 的 basename 是 `g++`，但它跟本机 `g++` **不是同一个编译器**，不能混为一谈。

### 4.2 别名：软连接真实路径互认

现实中这种链很常见：

```
/usr/bin/gcc  -> /usr/bin/gcc-11     (软连接)
/usr/bin/cc   -> /usr/bin/gcc
/usr/bin/c++  -> /usr/bin/g++
```

做法是解析真实路径，把同一真实路径下的所有名字归成一组——真实命令和软连接命令**互为别名**。否则同一次构建里的 `cc` 和 `gcc` 会被当成两种编译器。

### 4.3 wrapper 前缀要剥掉

构建日志里，编译器前面常套着一层 wrapper：

```
COMPILING '/opt/bin/sa-translate g++ -c -o property.o property.cpp '
```

真正的编译器是**第二个** token。不剥掉的话，编译器会被认成 wrapper 的名字——一个根本不存在的编译器——于是 kind 判断不出来，参数全部解析错。

这里的关键是**只剥已知的 wrapper 名模式**，不剥任意同前缀的名字：用户真有个名字差不多的工具怎么办。剥除规则用**工具无关的通用写法**，不绑定任何厂商的拼法。

### 4.4 提取与导出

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

被过滤掉的命令在展示时也要带上**被丢弃的原因**，这样你能确认「过滤掉的是脚本」而不是「它没被识别」：

```
[DROP] make all
       dropped: script (no compilation happens)
[KEEP] g++ -c -o property.o -I. -Igenerators -DQT_NO_TEXTCODEC property.cpp
       kind:       gcc
       directory:  /export/home/acc/qt/qmake
       sources: /export/home/acc/qt/qmake/property.cpp
       includes: . generators
       defines: QT_NO_TEXTCODEC
       output:     property.o
```

还有两个正确性要求：

**有损的选项必须报出来，不能静默丢。** MSVC 的 `/EHsc` / `/MD` 没有 clang 等价物——丢掉就等于编译语义变了。正确做法是逐条报出损失，运行时库那类影响 ABI 的单独标出。

**驱动选择不能只看扩展名。** MSVC 的 `/TP`（`.c` 按 C++ 编译）选错驱动是有后果的：`clang++` 链接 libstdc++，**会改变 ABI**。现在按编译器显式指定的语言来选。

## 五、JVM：另一种捕获，因为编译可能没有进程

Java 的情况完全不同，这是 CommandCapture 里唯一一条「不靠进程」的捕获路线。

### 5.1 为什么命令行捕获在 Java 上是死路

JVM 编译需要的信息只有几样：源代码列表（或源码根路径）、编码方式、第三方依赖（classpath），Android 场景再加 bootclasspath。

关键在于：**所有的构建工具都可以使用非 fork 的方式进行 Java 代码的编译**——也就是说，没有新的 `javac` 命令。编译器跑在构建工具自己的 JVM 里，**根本没有 `javac` 这个进程**，命令行捕获在这里无路可走。

另一条路是**基于构建工具的插件**（Maven / Gradle / Ant），能拿到大部分信息。但不是所有构建工具都能这样适配，而且插件要用户改构建配置。

第三条路是**字节码增强**：给 JVM 挂一个 agent，在编译器真正执行的那一刻把参数取出来。这个方案不需要用户做额外配置。

### 5.2 记录的是「生效的编译」，不是「请求的编译」

有些工程无法静态分析：classpath 可能是脚本拼出来的、插件塞进去的，或者 IDE 临时决定的。对这类工程，唯一可信的事实是**编译器真正执行的那次编译**。

`ccap_jvm` 是一个 ByteBuddy agent，挂在编译器的入口点上，记录：

- 真正用的 classpath（不是命令行上写的那个）
- 编译器真正解析的源文件（包括它在 source path 上自己找到的）
- 编码、语言级别、输出目录、module path、processor path

**为什么不走 btrace 那条路？** btrace 需要提权、需要原生 agent，而且在 Windows 上基本不可用。ByteBuddy 走的是标准的 `java.lang.instrument` 接口，普通用户权限就能跑。

### 5.3 三种语言，三套入口点

**「编译命令行」在任何一个语言里都不是一个方法**，而三种 JVM 语言连形状都不一样：

| 语言 | 命令行入口 | 选项怎么送进来 |
|---|---|---|
| javac | 8 个方法（命令行 / `javax.tools` API / IDE 路径 / run 风格 API） | CLI 是 `String[]`；API 是 `Iterable<String>` + 另一个 `Iterable<FileObject>` |
| kotlinc | `CLICompiler#exec(PrintStream, String...)` | argv 是**自由参数**；classpath 在**生成的参数对象**里 |
| scalac | `Main#main` / `Main#process` | 纯 `String[]` |

所以一个「通用反射提取器」必须同时知道三种形状，而它至少对一种是错的。入口点因此是**声明式**的（`CompilerEntryPoints`）：加一个编译器、一个入口点，是改数据，不是改代码。

入口点的类名和方法名**不是猜的**，是用 `javap` 对着真实的编译器 jar 读出来的：

```
javap -p -cp kotlin-compiler-embeddable-2.2.0.jar org.jetbrains.kotlin.cli.common.CLICompiler
javap -p -cp scala3-compiler_3-3.10.0.jar dotty.tools.dotc.Driver
javap -p -cp ecj-3.33.0.jar org.eclipse.jdt.internal.compiler.Compiler
```

这条规矩救过好几次命：

**javac：`javax.tools.JavaCompiler` 在现代 JDK 上是接口**，只有 `getTask` 和 `getStandardFileManager`，**没有 `run`**。`run` 在 `com.sun.tools.javac.api.JavacTool` 上。挂在接口上的 hook 永远不触发。

**javac：run 风格 API 的 argv 在第 4 个参数。** `run(InputStream, OutputStream, OutputStream, String...)` 绑到参数 0 会让 advice 拿到一个 `InputStream`，ByteBuddy 拒绝应用——而且它只在 transform 时喊，编译照跑，捕获静默丢失。

**Kotlin：`exec` 有四个重载，argv 分别在第 1、2、3 个参数。**

```
exec(PrintStream, String...)                          -> argv 在 1
exec(PrintStream, MessageRenderer, String...)         -> argv 在 2
exec(PrintStream, Services, MessageRenderer, String[])-> argv 在 3
exec(MessageCollector, Services, A)                   -> 根本没有 argv
```

按「参数个数」匹配会同时命中多个；一个 advice 类绑不了四个不同的位置。所以每个重载都单独声明，**并且带上 argv 的类型**。

**Kotlin 2.x 的 CLI 走的是分阶段（phased）编译路径**，它不经过那些看起来像「编译步骤」的方法——环境里确实存着正确的文件，但分阶段路径**不问**环境要文件，advice 永远不触发。最后落在 `KtPsiFactory#createFile(String)`：**每一个**被编译的源文件都从这里造出来，每条路径都过。它是唯一可靠到达的点。

**Scala 3：`dotty.tools.dotc.Main#main` 只是前向壳**，它调 `Main$.main`，而那是 `Driver#main`。同样地，`Main#process` 也只是 `Driver#process` 的转发。Scala 的文件列表是 `scala.collection.immutable.List`，agent 没法直接命名这个类型，所以用反射遍历。

**ECJ 的选项不是 javac 的选项**：classpath 拼作 `--class-path`，还有 javac 没有的 `-src` / `-profile` / `-log`。用 javac 的表去解析会把 classpath 整个丢掉——而 classpath 恰恰是静态分析器唯一不能缺的东西。

**Kotlin 的 `-source` 是源根目录，不是语言级别。** 用 javac 的表解析会把源根目录记成语言级别——而且是自信地记错。

**sjavac 自己什么都不编译**，它驱动 javac。所以它编译的源文件由 javac 的解析 hook 看到，编译本身由 javac 的编译 hook 看到；它需要的是**自己的选项表**（它消费 javac 不认识的选项）和**自己的 argv**。

### 5.4 捕获在什么时候写

**编译结束时**写，不是开始时。

原因：编译器真正编译了哪些源文件，只有编译跑完才知道。命令行只说了它拿到了哪些文件；编译器还会在 source path 上自己找到并解析别的文件——而那些恰恰是静态分析器必须看的代码。

所以流程是：开始时把 argv 暂存（`PENDING_COMPILES`），结束时取回暂存的编译，写出捕获。

API 路径有个额外的坑：`JavacTaskImpl#call()` 和 `#generate()` **不带任何选项**——选项是在 task 创建时（`JavacTool#getTask`）设好的，而且**读不回来**：`com.sun.tools.javac.api` 不被 `jdk.compiler` 模块导出，任何反射读 task 的 `options` 字段都会抛 `InaccessibleObjectException`，除非 JVM 加上 `--add-opens`。要求这个 flag 会让 agent 在普通构建里没法用。

所以选项在**还能看见它的地方**记下来——`getTask` 那里——然后在 task 被驱动的时候按**对象身份**查回来。两个 task 不会共用一份选项。

### 5.5 bootstrap class loader：整个模块最微妙的地方

agent 的代码跑在编译器进程里，但**被增强的字节码住在编译器自己的类里**（`com.sun.tools.javac.Main` 和朋友们），那些类由**应用类加载器**加载。agent jar 只有 agent 自己的类加载器看得见，所以编译器直接调 agent 的类会 `NoClassDefFoundError`。

解决办法是把一个小组件 **append 到 bootstrap class loader**：bootstrap 是所有加载器的祖先，放在那里的类，编译器、应用、agent 都够得着。

**但模块看不见它。** `jdk.compiler` 模块只读 `java.base`、`java.compiler`、`jdk.internal.opt`、`jdk.zipfs`——**不读应用类加载器的 unnamed module**。所以 advice 里直接调 agent 自己类加载器上的类，会抛 `IllegalAccessError`；而 advice 的 `suppress = Throwable` 把它吞得干干净净。

结果就是：编译成功，agent 打印 "agent installed"，捕获**永远不出现**，而且**一句错都没有**。

真正能跨模块的是 **bootstrap loader 上的类**——boot layer 的 unnamed module 是所有模块都读的。所以规则是：

> **advice 只能调 `CompiledSourcesBridge`**（它在 bootstrap 上），由 bridge 反射去够别的。

而且 bootstrap jar 里该带哪些类——**包括编译器替它生成的那些**：

- `javac` 为 enum 上的 `switch` 生成的合成类 `Foo$1`
- record / enum 的嵌套类 `Foo$Bar`
- lambda 产生的合成方法 `Foo$1`

手写的清单**一定会漏**。这里就漏过：`JvmOptions$1`——`JvmOptions#isSourceFile` 的 switch-map 类。捕获失败在一个 `NoClassDefFoundError` 上，而 advice 把它吞了。

所以闭包是**从字节码推出来的**：`BootstrapClosure` 读每个类的常量池（权威的「我引用了谁」），跟着本包里的引用一直走。给 recorder 加一个类，闭包自动跟上，因为清单是**实际发布的那份字节码**算出来的。

### 5.6 类加载器决定能不能抓到

ByteBuddy 的 `AgentBuilder.Default` **默认忽略两个类加载器**：bootstrap 和 platform。被它们加载的编译器类**永远不会被织入**。

| 编译器的类加载器 | 抓得到吗 |
|---|---|
| 应用类加载器（`java -cp tools.jar`） | ✅ |
| bootstrap（`-Xbootclasspath/a:tools.jar`） | ❌ 默认被忽略 |
| platform（JDK 9+ 的 `jdk.compiler` 模块） | ❌ 默认被忽略 |

Gradle 踩的就是这个。所以 `CompilerHooks` 里放宽了类加载器匹配：**只放宽 loader 限制，保留 ByteBuddy 对自己类和反射内部的保护**——这后半句不能省。

### 5.7 统一的失败形态

这套模块里每一个坑，失败形态都是同一个：

> **编译成功，捕获不出现，而且没有报错。**

原因链条是固定的：

1. advice 被应用了（transform 成功）；
2. 但 advice 里的某个假设不对——类不可见 / 参数位置不对 / 方法根本没被调用；
3. 异常被吞掉，或者方法压根没被调到；
4. 捕获不出现。

所以有几条硬规矩：

| 规矩 | 为什么 |
|---|---|
| **advice 只调 bootstrap 上的 bridge** | 跨模块看不见 agent 的类 |
| **bootstrap 闭包是算出来的** | 手写清单一定会漏合成类 |
| **参数位置和 argv 的**类型**都要匹配** | 按个数匹配会命中错误的重载 |
| **入口点要对着真实 jar 用 `javap` 核过** | 猜的入口点永远不触发 |
| **bridge 里的失败要报告，不要静默吞** | 静默的失败 = 看不见的不完整捕获 |
| **端到端测试跑真实编译器** | 单元测试证明不了 advice 真的触发 |

最后一条是血的教训。mock 能证明 mock 是好的。

## 六、跨语言怎么统一

### 6.1 每个语言一个 kind

`ccap_compdb` 里的编译器种类是：`gcc` / `clang` / `msvc` / `iar` / `generic`，加上 JVM 侧的 `javac` / `ecj` / `kotlin` / `scala3` / `scala2`。

**为什么每个语言一个 kind，而不是一个 "jvm" kind？** 每个编译器的选项语法不同，adapter 相互隔离是项目一贯的约定；而且消费者要能区分 Kotlin 编译和 Scala 编译。

### 6.2 classpath 和 include 路径是两件事

`CompileCommand` 里原来只有 `includeDirs`（`-I`），那是**头文件搜索路径**。JVM 编译由 **classpath** 描述——一堆 jar 和 class 目录。

这两件事**真的不一样**：消费者可能要去一个 jar 里找 class，而不是在目录里找头文件。所以结构化字段是分开的（`classpathDirs` / `moduleDirs` / `processorDirs` / `includeDirs`），不是复用同一个。

### 6.3 选项不要解析两遍

agent 已经解析过了——它有每编译器一张的选项表（`CompilerOption`），在 Java 那边，在知道编译器语义的地方。在这里再解析一遍，就是同一张表的两个实现，然后它们会各自漂移。

所以结构化字段照单全收。选项按 `(名字, 编译器)` 索引，所以 ECJ / sjavac / Kotlin / Scala 的选项不会互相撞。

三个语言对「什么是源文件」的判断也不同（扩展名）：

| 语言 | 源文件扩展名 |
|---|---|
| Java | `.java` |
| Kotlin | `.kt` / `.kts` |
| Scala | `.scala` / `.sc` |

**参数文件展开**也是分语言的：javac 和 scalac 按空白切分并去掉引号（不分组）；**Kotlin 根本没有 `@file` 约定**，给它展开一个就是凭空发明一个功能。

### 6.4 一个入口管所有语言

JVM 捕获可以自己用：

```bash
export CCAP_CAPTURE_DIR=/tmp/captures

# launcher：给子进程注入 agent，然后原样执行你的命令
java -jar ccap-jvm-capture.jar javac -cp lib.jar -d out src/Foo.java
java -jar ccap-jvm-capture.jar mvn -q clean install
java -jar ccap-jvm-capture.jar gradle build
```

也可以让 **ccap 自己注入**——不用改构建脚本，一个入口管所有语言：

```bash
ccap compdb capture --jvm-agent /path/ccap-jvm-capture.jar \
                     --jvm-capture-dir /tmp/captures \
                     --output compile_commands.json \
                     -- mvn -q clean install
```

CLI 侧会自动认出「JVM 捕获目录」——按**内容**判断（有 `compiler` 和 `language` 字段的 JSON 目录），不是按名字，所以用户不用特意起名字。

## 七、几个值得单独说的坑

**静默期不能用来判定结束。** 「一段时间没有事件」不等于「跑完了」——构建系统可能正在等一个慢步骤。结束判据是「所有被调试进程都退出了」。

**树渲染器不能把节点 move 出去。** 旧实现把子节点 `std::move` 出 pool，pid 索引仍指向 moved-from 节点——**孙进程从树里消失**。现在用稳定节点池 + 子节点索引，每个运行时事件**恰好渲染一次**。

**静态事件的去重不能只按 (pid, exe, argv)。** 静态事件按 (脚本, 行号) 区分，运行时事件按 (pid, 可执行, argv, exec 序号) 区分。同一 pid 连续 exec 相同命令不会被合并。

**32 位进程的 PEB 偏移和 64 位一样。** 曾经以为 x86 有一套不同的偏移（0x24/0x38/0x40），结果读 32 位 MSBuild 时数据全是错的。

**批量改名会改到不该改的地方。** 有一次把 `posix_spawn` 改成了 `posixSpawn`（连符号名一起改了），有一次把 JSON 键也改了——而文档门禁看不见 `#else` 分支里的代码。

## 八、最贵的一条教训

把两层的失败形态放在一起看，是同一件事：

- 运行时层：**静默丢事件是最坏的失败模式。** 少了几百条编译命令的数据库，看起来是完整的。
- JVM 层：**编译成功，捕获不出现，而且没有报错。**

所以 CommandCapture 对应的做法是两条：**完整性要能自证**（每次采集给出 COMPLETE / PARTIAL 结论并说明原因，过滤掉的条目计数），以及**失败要报告而不是吞掉**（bridge 里的失败必须报出来）。

这两条都不是功能，是**给使用者的承诺**：你拿到这份编译数据库，可以知道它能信到什么程度。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 四个模块的划分、依赖方向单向、核心层不引用平台 API；`ccap_compdb` 不依赖 `ccap_capture`；`ccap_jvm` 是独立 Maven 模块 | [CommandCapture · 架构](https://github.com/maijun-sec/CommandCapture#架构) |
| 两层捕获的划分与 `cd` 的语义论证；`RT` / `ST` 事件区分 | [CommandCapture · 为什么需要两层捕获](https://github.com/maijun-sec/CommandCapture#为什么需要两层捕获) |
| Windows 调试器 API 采集原理、PEB 读命令行、`NtQueryInformationProcess` 取父 PID、WOW64 双 PEB 差 `0x1000`、结束判据、`BeingDebugged` 三种检测 | [CommandCapture · Windows 采集原理](https://github.com/maijun-sec/CommandCapture#windows-采集原理)、[Windows 采集原理设计文档](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/WINDOWS-CAPTURE-PRINCIPLE-2026-10-27.md) |
| Linux `LD_PRELOAD` shim 采集原理、9 个符号、深度计算、根事件补报、环境变量自愈、静态链接与 setuid 诊断 | [CommandCapture · Linux 采集原理](https://github.com/maijun-sec/CommandCapture#linux-采集原理)、[调研报告 §2.2](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/RESEARCH-COMMAND-CAPTURE-2026-10-27.md) |
| 完整性结论 `COMPLETE` / `PARTIAL`、过滤计数进 `notes`、默认不过滤 | [CommandCapture · 捕获完整性](https://github.com/maijun-sec/CommandCapture#捕获完整性) |
| cmd.exe 与 PowerShell 静态分析的规则、坑与边界；`REM` 注释、`for` 迭代列表、`Invoke-Expression` 只认字面量 | [CommandCapture · 踩过的坑](https://github.com/maijun-sec/CommandCapture#踩过的坑都有实测依据)、[已知缺口](https://github.com/maijun-sec/CommandCapture#已知缺口) |
| 编译器规则表、软连接别名互认、wrapper 前缀剥离、提取项矩阵、`compile_commands.json` 导出格式、`arguments` 优于 `command` | [CommandCapture · 编译命令工具（`ccap compdb`）](https://github.com/maijun-sec/CommandCapture#编译命令工具ccap-compdb) |
| JVM 捕获：三种语言三套入口点、`javap` 核验、各语言的具体坑、编译结束时写、API 路径选项读不回来、bootstrap 桥与类闭包、类加载器覆盖、失败模式与硬规矩 | [JVM 编译捕获（ccap_jvm）](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/JVM-CAPTURE-2026-11-02.md) |
| 每语言一个 kind、classpath 与 include 路径字段分开、选项不解析两遍、源文件扩展名与参数文件展开的分语言差异 | [JVM 编译捕获 §9](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/JVM-CAPTURE-2026-11-02.md) |
| `ccap compdb capture --jvm-agent` 的统一入口用法 | [CommandCapture · 架构（挂载方式）](https://github.com/maijun-sec/CommandCapture#架构) |
| `compile_commands.json` 的字段规范与 `arguments` / `command` 两种写法 | [LLVM · JSON Compilation Database](https://clang.llvm.org/docs/JSONCompilationDatabase.html) |
| JVM 字节码增强所用的 agent 库 | [Byte Buddy](https://bytebuddy.net/) |
