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

> **摘要**：给静态分析器喂准确的编译命令，看起来是件小事——跑一遍构建，把编译器被调用的那行记下来。真的做起来才发现里面有三块硬骨头：**有些命令根本不创建进程**（`cd`、`echo` 是 shell 的内建命令）、**有些语言的编译压根没有进程**（Java 非 fork 编译时，编译器跑在构建工具自己的 JVM 里）、**有些失败是完全静默的**（编译成功、捕获为空、一句错都没有）。[CommandCapture](https://github.com/maijun-sec/CommandCapture) 是我们做的跨平台方案（Windows / Linux，零第三方依赖，MIT 协议）。这篇讲它怎么把这三块啃下来——**从别的进程内存里把命令行挖出来**、**用声明式入口点表接管 JVM 编译器**、**让每一次不完整都被显式说出来**。

<!--more-->

先把难度摆出来。一次真实的构建，被捕获下来的进程树长这样：

```
+- cmd.exe /c D:/work/build.bat   [pid=13596 ppid=2992 d=0]
  +- whoami   [pid=18660 ppid=13596 d=1]
  +- cmd.exe /S /D /c echo piped    [pid=20448 ppid=13596 d=1]
  +- findstr piped   [pid=19720 ppid=13596 d=1]
  +- cmd /c D:\work\level3.bat   [pid=19976 ppid=13596 d=1]

static (script builtins, no process created):
  +- echo hello from echo   [D:\work\build.bat:3]
```

这一棵树上，最值钱的其实是**最底下那几行看起来最没用的东西**：`echo` 不创建进程，所以它不在进程树里，是静态分析层从脚本源码里读出来的。

问题也就出在这儿——**你要的是编译命令，而「跑过哪些命令」和「跑过的命令里有编译命令」是两回事**。

## 一、捕获：把构建放进调试器里

先说一个可能和直觉相反的选择：**我们没有 hook 编译器。**

Windows 上我们用的是**调试器 API**——`CreateProcessW(target, ..., DEBUG_PROCESS)` 启动目标，内核自动把所有子孙进程纳入调试，我们在 `WaitForDebugEvent` 循环里收事件：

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

为什么不用进程内 hook？因为在这条需求上，**hook 能做的事调试器 API 大多能做，而且更干净**。hook 多出来的那点能力（进程内部的调用拦截）恰好是我们不需要的，而它带来的注入竞态、系统服务注入、被安全产品标记，都是实打实的成本。

我们也比过 ETW：它确实在内核层，理论上能抓到静态链接程序拉起的子进程，但**它要管理员权限**——非管理员下创建内核 session 直接 `Access is denied`。而调试器 API 在非管理员下就能拿到整棵树。实测对照（Windows 10 19045，非管理员）：

| 机制 | 需要管理员 | 覆盖 |
|---|---|---|
| `CreateProcessW` + `DEBUG_PROCESS` | **否** | 整棵树 |
| `DebugActiveProcess` | 否 | 只跟被 attach 的那一个 |
| ETW 内核进程事件 | **是** | 整棵树，但需提权 |

`DebugActiveProcess` 与 `DEBUG_PROCESS` 的区别是分水岭——前者只跟一个进程，后者跟整棵树。这个区别很容易用错，而且用错时你只会看到「少了几层」，不会看到任何报错。

### 1.1 命令行不在事件里，得自己去翻

第一堵墙：`CREATE_PROCESS_DEBUG_INFO` **根本没有 `lpCommandLine` 字段**。事件只告诉你「有个进程起来了」，不告诉你它跑的是什么。

真实命令行只能从被调试进程的内存里读：

```
PEB → ProcessParameters（RTL_USER_PROCESS_PARAMETERS）→ CommandLine
```

也就是说，**你要把另一个进程的内存读出来**，解析出它的进程参数块，再取里面的命令行字符串。这是「捕获」这件事真正的技术含量所在——外面那一圈 `CreateProcess` + `WaitForDebugEvent` 只是壳。

### 1.2 父进程 PID 不要去猜 PEB 偏移

第二堵墙：进程树需要知道「这个进程的父进程是谁」。

直觉上会去 PEB 里找那个字段。我们踩过：`PEB+0x08` 读出来是 `0xFFFFFFFF`——**它在 64 位下根本不是父 PID**。正确做法是走系统调用：

```cpp
NtQueryInformationProcess(hProcess, ProcessBasicInformation, &pbi, sizeof(pbi), nullptr);
parentPid = pbi.InheritedFromUniqueProcessId;
```

### 1.3 WOW64 有两个 PEB

第三堵墙：**32 位目标有两个 PEB**。

`NtQueryInformationProcess(ProcessBasicInformation)` 给的是 **64 位视角**的 PEB（实测 `0x914000`），目标自己通过 `fs:[0x30]` 读到的是 **PEB32**（`0x915000`），两者差 `0x1000`。

麻烦在于：命令行要从 PEB64 读（那是真实参数块所在的地方），但清 `BeingDebugged` 标志的补丁必须打到 PEB32。**对 PEB64 打补丁，目标完全没反应。**

顺带说一个绕不开的副作用：`DEBUG_PROCESS` 一定会让目标看到 `PEB.BeingDebugged == 1`。我们提供了清除开关，但默认关闭——静默改变被观测程序的行为不是好习惯。

```
PEB.BeingDebugged                → ✅ 清零
IsDebuggerPresent()              → ✅ 返回 0（读的是同一个标志）
CheckRemoteDebuggerPresent()     → ❌ 仍为 1（查内核的调试对象列表，用户态改不了）
```

还有一个更反直觉的副作用，实测才撞到：**调试器模式会阻断被调试进程树内部两个进程之间的 socket 连接**。

| 场景 | 结果 |
|---|---|
| 进程内连接（同进程） | ✅ 正常 |
| 树内进程 → 树外的服务器 | ✅ 正常 |
| 树内进程 → 树内的另一个进程 | ❌ 超时 |

Gradle 的 client 和 daemon 恰好都在树里，于是直接报 `Could not connect to the Gradle daemon`。Maven 不受影响——它的编译是**进程内**的，没有 daemon，也没有跨进程 socket。

### 1.4 Linux：注入一个 shim，把 exec 拦下来

Linux 上没有调试器 API 这条路，我们用 `LD_PRELOAD` 注入一个 shim：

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

顺带一个容易白费功夫的点：`__execve` / `__posix_spawn` 这两个内部符号，**现代 glibc 不导出它们**，按名字 hook 不可能。`posix_spawn` / `execve` 本身已经覆盖，实测 make / cmake / gcc 全链路都抓到了。

**深度公式**是这条路上最需要动脑的一处。`exec` / `posix_spawn` **不改变 pid**——被替换的进程和替换它的进程是同一个 pid。所以 shim 报出的 `(pid, ppid)` 的真实含义是：

> 「pid 为 P 的那个进程（父进程是 Q）即将被替换成新程序」

于是：

```
depth(P) = depth(Q) + 1
```

Q 就是事件里的 `ppid`。同一个 pid 反复 exec 出来的每一条事件都是**同一层**（进程替换不改变层级）。

这个公式推导起来只有两行，写错起来有两条：

1. **兜底值必须是 0，不是 1。** 查不到父进程只可能是根进程这一层。
2. **采集器自己的 pid 要预先登记为 -1。** 否则根进程的 `ppid`（= 采集器的 pid）查不到，整条 exec 链都会掉回兜底值。

**根事件从哪来**：fork 出来的子进程是采集器自己（没链接 shim），它调用 `execv` 时 shim 还没加载——**那次 exec 拦不住**。所以根命令由**父进程补报**一条，事件里带说明：

```
"notes": ["root (reported by ccap: the first exec happens before LD_PRELOAD takes effect)"]
```

**环境变量会被构建系统清掉**：很多构建系统会清空或重写环境变量，`LD_PRELOAD` 被清掉，深层子进程就逃逸了。成熟的对策是**环境变量自愈**——在 hook 到的 `execve` 里把 `LD_PRELOAD` 和采集地址**重新写回**即将传给子进程的环境块。Windows 上有完全对应的机制要处理：`PATH` 被清空、`cmd.exe` 的 `/D` 开关、PowerShell 的 `$env:PATH` 覆盖。

**内核限制要明确报出来**：shim 在每次 hook 时检查目标 ELF 的程序头（只读文件头，几百字节）。静态链接的二进制没有 `PT_INTERP`，`LD_PRELOAD` 对它完全无效——**它内部再拉起的子进程永远抓不到**。早期版本只诊断根目标，中间产物是盲区；现在每个事件都单独标记：

```
"notes": ["target is statically linked - LD_PRELOAD cannot hook it, so any
           child processes it spawns will NOT be captured"]
```

setuid 程序同理——内核会丢弃 `LD_PRELOAD`，无法规避。

## 二、抓不到的那一半：脚本里的内建命令

进程级机制有一块**永远**抓不到：shell 的内建命令。

原因不是性能，是**语义约束**。`cd` 的含义是**改变当前进程的工作目录**，而工作目录是**每进程**的属性——子进程从父进程继承一份副本，改自己的那份对父进程无效：

```
shell (cwd = /home/me)
  └─ fork → 子进程执行 "cd /tmp" → 子进程 cwd 变了 → 子进程退出
shell (cwd = /home/me)   ← 什么都没发生
```

如果 `cd` 是外部程序，那它改了目录也白改——父进程的目录不会跟着变。**这就是所有 shell 都必须把它做成内建命令的根本原因。**

同类的还有 `exit`（必须终止 shell 自己）、`export` / `unset`（必须改 shell 自己的环境变量）、`source` / `.`（必须在当前 shell 进程里执行，而不是 fork 一个新的）。

所以采集必须分两层：

| 层 | 回答什么 | 手段 |
|---|---|---|
| 运行时层 | 哪些进程真的被创建了 | 调试器 / `LD_PRELOAD` |
| 静态分析层 | 脚本里写了哪些命令 | 读脚本源码 |

这不是理论推演，是实测。`cmd.exe` 大约 30 个内建命令，跑一个只有内建命令的脚本：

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

**7 个内建命令，0 个运行时事件**——只有 `cmd.exe` 自己。换成外部命令立刻就有事件：

```
[000002] d=1 RT pid=19044 where.exe cmd     ← 真的有进程
```

加上静态分析层，它们才出现，而且标成 `ST`（静态层），`pid=-` 表示「**没有进程**」：

```
[000002] d=0 ST pid=- cd C:\Windows   [builtin.bat:2]   (builtin)
```

### 2.1 cmd.exe 和 PowerShell 各自的坑

静态分析要按脚本语言分别做，因为它们的语法差得很远。

**cmd.exe** 的命令行是 CRT 规则的变体。我们踩过的坑里，有两个特别值得说：

- **`REM` 注释从来没被识别过**——`REM` / `Rem` / `rem` 都曾原样出现在命令列表里；
- **`for` 循环的迭代列表不是命令**——老实现把 `for %i in (a b) do echo loop` 报成 `a b`，把 `echo loop` 丢了。现在解析 `do` 之后的命令体。

**PowerShell** 的静态分析是词法切分 + 子表达式提取，**不是完整的 parser**，所以边界更明显，也更需要取舍：

| 场景 | 结果 | 说明 |
|---|---|---|
| 别名 / 管道 / 脚本块 / 调用运算符 / 外部程序 | ✅ | 常规形态都能认 |
| 子表达式 | ✅ | `$(Get-Date -Format o)` 里的命令被单独报出 |
| `Invoke-Expression "git status"` | ✅ | 字面量里的实际命令**会**被提取 |
| `Invoke-Expression $cmd` | ⚠️ | 变量形式**不猜**，只报 cmdlet 本身 |
| `& { }` 动态块 | ❌ | 解析不了 |

最后一行是**刻意**的。宁可少报一条，也不产生一条猜出来的命令——一个凭空出现的命令，比一条缺失的命令危险得多。

通用边界也是同理：`eval "$CMD"` 无解；`cd %MYDIR%` 报的是**未展开的原文**；`for %i in (1 2 3) do cmd` 报**一次** `cmd` 而不是 3 次（命令本身是对的，次数不准）。

## 三、从命令行到编译命令

抓到命令行只是第一步。第二步是把它变成分析器能吃的结构化编译命令。

这一步没有 OS 相关的难点，全是「认得准」的功夫。而它有个很好的性质：**它不关心命令是怎么来的**，只吃「命令行文本 + 工作目录」。所以四种来源都能吃，格式自动识别：

| 来源 | 怎么喂给它 |
|---|---|
| 自己捕获的事件流 | `ccap compdb export events.ndjson` |
| 普通文本（每行一条命令） | `ccap compdb export commands.txt` |
| 构建日志 | `ccap compdb export build-log.txt` |
| 已有的 `compile_commands.json` | `ccap compdb export compile_commands.json` |

### 3.1 认编译器：一张规则表

编译器识别是一张**可扩展的规则表**，不是散落在代码里的 if-else：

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

后缀规则负责 `gcc-11` / `g++-12` / `clang-15`。前缀规则存在是因为交叉编译器——`arm-none-eabi-g++` 的 basename 是 `g++`，但它跟本机 `g++` **不是同一个编译器**，认错了参数就全错。

### 3.2 软连接要按真实路径互认

```
/usr/bin/gcc  -> /usr/bin/gcc-11     (软连接)
/usr/bin/cc   -> /usr/bin/gcc
/usr/bin/c++  -> /usr/bin/g++
```

做法是解析真实路径，把同一真实路径下的所有名字归成一组。不做这件事，同一次构建里的 `cc` 和 `gcc` 会被当成两种编译器。

### 3.3 wrapper 前缀要剥掉

构建日志里，编译器前面常套着一层 wrapper：

```
COMPILING '/opt/bin/sa-translate g++ -c -o property.o property.cpp '
```

真正的编译器是**第二个** token。不剥掉的话，编译器会被认成 wrapper 的名字——一个根本不存在的编译器——于是类型判断不出来，参数全部解析错。

关键是**只剥已知的 wrapper 名模式**，不剥任意同前缀的名字：用户真有个名字差不多的工具怎么办。剥除规则用**工具无关的通用写法**，不绑定任何厂商的拼法。

### 3.4 提取与导出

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

导出成 clang 的 `compile_commands.json` 时用 `arguments` 而不是 `command`——前者不需要处理命令行转义，消费方两种都支持，但 `arguments` 更不容易出错：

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

最后两个正确性要求，都是「错了你不会立刻知道」的那一类：

**有损的选项必须报出来，不能静默丢。** MSVC 的 `/EHsc` / `/MD` 没有 clang 等价物——丢掉就等于编译语义变了。正确做法是逐条报出损失，运行时库那类影响 ABI 的单独标出。

**驱动选择不能只看扩展名。** MSVC 的 `/TP`（`.c` 按 C++ 编译）选错驱动是有后果的：`clang++` 链接 libstdc++，**会改变 ABI**。

## 四、Java：换一条完全不同的路

Java 是另一回事，因为**编译可能没有进程**。

JVM 编译需要的信息其实很少：源代码列表（或源码根路径）、编码方式、第三方依赖（classpath），Android 场景再加 bootclasspath。难的是拿到的必须是**真正生效的那一份**——classpath 可能是脚本拼出来的、插件塞进去的、IDE 临时决定的。

而命令行捕获在这里是**死路**：所有的构建工具都可以用非 fork 的方式编译 Java，也就是说**没有新的 `javac` 命令**，编译器跑在构建工具自己的 JVM 里，根本没有进程可抓。

另一条路是基于构建工具的插件（Maven / Gradle / Ant），能拿到大部分信息，但要么用户得改构建配置，要么不是所有构建工具都能这么适配。

我们走的是第三条：**字节码增强**。给 JVM 挂一个 agent，挂在编译器的入口点上，在编译真正发生的那一刻把参数取出来。

这条路的好处是它**不需要用户做任何额外配置**——而这正是它比前两条强的地方。

### 4.1 记录的是「生效的编译」，不是「请求的编译」

agent 记录的是：

- 真正用的 classpath（不是命令行上写的那个）
- 编译器**真正解析**的源文件（包括它在 source path 上自己找到的）
- 编码、语言级别、输出目录、module path、processor path

**为什么不用 btrace 那条路？** btrace 需要提权、需要原生 agent，而且在 Windows 上基本不可用。ByteBuddy 走的是标准的 `java.lang.instrument` 接口，普通用户权限就能跑。

### 4.2 「编译命令行」在任何语言里都不是一个方法

这是整个模块的核心事实。三种 JVM 语言连形状都不一样：

| 语言 | 命令行入口 | 选项怎么送进来 |
|---|---|---|
| javac | 8 个方法（命令行 / `javax.tools` API / IDE 路径 / run 风格 API） | CLI 是 `String[]`；API 是 `Iterable<String>` + 另一个 `Iterable<FileObject>` |
| kotlinc | `CLICompiler#exec(PrintStream, String...)` | argv 是**自由参数**；classpath 在**生成的参数对象**里 |
| scalac | `Main#main` / `Main#process` | 纯 `String[]` |

一个「通用反射提取器」必须同时知道三种形状，而它至少对一种是错的。

所以入口点是**声明式**的——加一个编译器、一个入口点，是改数据，不是改代码：

```
javap -p -cp kotlin-compiler-embeddable-2.2.0.jar org.jetbrains.kotlin.cli.common.CLICompiler
javap -p -cp scala3-compiler_3-3.10.0.jar dotty.tools.dotc.Driver
javap -p -cp ecj-3.33.0.jar org.eclipse.jdt.internal.compiler.Compiler
```

**入口点的类名和方法名不是猜的，是用 `javap` 对着真实的编译器 jar 读出来的。** 这条规矩救过好几次命：

- **`javax.tools.JavaCompiler` 在现代 JDK 上是接口**，只有 `getTask` 和 `getStandardFileManager`，**没有 `run`**。`run` 在 `com.sun.tools.javac.api.JavacTool` 上。挂在接口上的 hook 永远不触发。
- **run 风格 API 的 argv 在第 4 个参数**。`run(InputStream, OutputStream, OutputStream, String...)` 绑到参数 0，advice 会拿到一个 `InputStream`，ByteBuddy 直接拒绝应用——而且它只在 transform 时喊，编译照跑，捕获静默丢失。
- **Kotlin 的 `exec` 有四个重载，argv 分别在第 1、2、3 个参数**：

```
exec(PrintStream, String...)                          -> argv 在 1
exec(PrintStream, MessageRenderer, String...)         -> argv 在 2
exec(PrintStream, Services, MessageRenderer, String[])-> argv 在 3
exec(MessageCollector, Services, A)                   -> 根本没有 argv
```

按「参数个数」匹配会同时命中多个重载；一个 advice 类绑不了四个不同的位置。所以每个重载单独声明，**并且带上 argv 的类型**。

还有两个更隐蔽的：

- **Kotlin 2.x 的 CLI 走的是分阶段（phased）编译路径**，它不经过那些看起来像「编译步骤」的方法——环境里确实存着正确的文件，但分阶段路径**不问**环境要文件，advice 永远不触发。最后落在 `KtPsiFactory#createFile(String)`：**每一个**被编译的源文件都从这里造出来，每条路径都过，它是唯一可靠到达的点。
- **Kotlin 的 `-source` 是源根目录，不是语言级别**。用 javac 的选项表解析，会把源根目录记成语言级别——而且是自信地记错。

Scala 3 也有个转发壳：`dotty.tools.dotc.Main#main` 只是前向壳，它调 `Main$.main`，而那是 `Driver#main`。ECJ 的选项也不是 javac 的：classpath 拼作 `--class-path`，还有 javac 没有的 `-src` / `-profile` / `-log`——**用 javac 的表去解析，会把 classpath 整个丢掉，而 classpath 恰恰是静态分析器唯一不能缺的东西**。

### 4.3 捕获在编译结束时写

**编译结束时**写，不是开始时。

因为编译器真正编译了哪些源文件，只有跑完才知道。命令行只说了它拿到了哪些文件；编译器还会在 source path 上自己找到并解析别的文件——而那些恰恰是静态分析器必须看的代码。

所以流程是：开始时把 argv 暂存（`PENDING_COMPILES`），结束时取回暂存的编译，写出捕获。

API 路径上有个额外的坑：`JavacTaskImpl#call()` 和 `#generate()` **不带任何选项**——选项是在 task 创建时（`JavacTool#getTask`）设好的，而且**读不回来**：`com.sun.tools.javac.api` 不被 `jdk.compiler` 模块导出，任何反射读 task 的 `options` 字段都会抛 `InaccessibleObjectException`，除非 JVM 加 `--add-opens`。要求这个 flag，agent 在普通构建里就没法用了。

所以选项在**还能看见它的地方**记下来——`getTask` 那里——然后在 task 被驱动时按**对象身份**查回来。两个 task 不会共用一份选项。

### 4.4 最微妙的地方：模块看不见 agent

agent 的代码跑在编译器进程里，但**被增强的字节码住在编译器自己的类里**（`com.sun.tools.javac.Main` 和朋友们），那些类由**应用类加载器**加载。agent jar 只有 agent 自己的类加载器看得见——编译器直接调 agent 的类会 `NoClassDefFoundError`。

解决办法是把一个小组件 **append 到 bootstrap class loader**：bootstrap 是所有加载器的祖先，放在那里的类，编译器、应用、agent 都够得着。

**但模块看不见它。**

`jdk.compiler` 模块只读 `java.base`、`java.compiler`、`jdk.internal.opt`、`jdk.zipfs`——**不读应用类加载器的 unnamed module**。所以 advice 里直接调 agent 自己类加载器上的类，会抛 `IllegalAccessError`；而 advice 的 `suppress = Throwable` 把它吞得干干净净。

结果是：编译成功，agent 打印 "agent installed"，捕获**永远不出现**，而且**一句错都没有**。

真正能跨模块的只有 **bootstrap loader 上的类**——boot layer 的 unnamed module 是所有模块都读的。所以规则就一条：

> **advice 只能调 `CompiledSourcesBridge`**（它在 bootstrap 上），由 bridge 反射去够别的。

而且 bootstrap jar 里该带哪些类，**包括编译器替它生成的那些**：

- `javac` 为 enum 上的 `switch` 生成的合成类 `Foo$1`
- record / enum 的嵌套类 `Foo$Bar`
- lambda 产生的合成方法 `Foo$1`

手写的清单**一定会漏**。这里就漏过：`JvmOptions$1`——`JvmOptions#isSourceFile` 的 switch-map 类。捕获失败在一个 `NoClassDefFoundError` 上，而 advice 把它吞了。

所以闭包是**从字节码算出来的**：`BootstrapClosure` 读每个类的常量池（权威的「我引用了谁」），跟着本包里的引用一直走。给 recorder 加一个类，闭包自动跟上——因为清单是**实际发布的那份字节码**算出来的。

> `Foo$1` 是编译器生成的，**写代码的人不会想到它**。任何「手工枚举依赖」的清单，都会在某个时刻漏掉一个合成类——而失败的形态是「完全静默、彻底丢失」。

### 4.5 类加载器决定能不能抓到

ByteBuddy 的 `AgentBuilder.Default` **默认忽略两个类加载器**：bootstrap 和 platform。被它们加载的编译器类**永远不会被织入**。

| 编译器的类加载器 | 抓得到吗 |
|---|---|
| 应用类加载器（`java -cp tools.jar`） | ✅ |
| bootstrap（`-Xbootclasspath/a:tools.jar`） | ❌ 默认被忽略 |
| platform（JDK 9+ 的 `jdk.compiler` 模块） | ❌ 默认被忽略 |

Gradle 踩的就是这个。所以我们放宽了类加载器匹配，但**只放宽 loader 限制，保留 ByteBuddy 对自己类和反射内部的保护**——后半句不能省。

### 4.6 一个入口管所有语言

JVM 捕获可以自己用：

```bash
export CCAP_CAPTURE_DIR=/tmp/captures

# launcher：给子进程注入 agent，然后原样执行你的命令
java -jar ccap-jvm-capture.jar javac -cp lib.jar -d out src/Foo.java
java -jar ccap-jvm-capture.jar mvn -q clean install
java -jar ccap-jvm-capture.jar gradle build
```

也可以让 **ccap 自己注入**——不用改构建脚本：

```bash
ccap compdb capture --jvm-agent /path/ccap-jvm-capture.jar \
                     --jvm-capture-dir /tmp/captures \
                     --output compile_commands.json \
                     -- mvn -q clean install
```

CLI 侧会自动认出「JVM 捕获目录」——按**内容**判断（有 `compiler` 和 `language` 字段的 JSON 目录），不是按名字，所以用户不用特意起名字。

## 五、我们最在意的一件事：不许静默失败

把两层的失败形态放在一起看，是同一件事：

- 运行时层：**静默丢事件是最坏的失败模式。** 少了几百条编译命令的编译数据库，看起来是完整的。
- JVM 层：**编译成功，捕获不出现，而且没有报错。**

这两个失败形态有一个共同点：**它们不会报错**。所以对应的做法也是两条。

**一、完整性要能自证。** 每次采集结束，输出里都有一句结论，明确回答「你看到的这些，是不是全部？」：

```
"capture completeness: COMPLETE for process creation (DEBUG_PROCESS sees every
 descendant); script builtins are covered by the static analysis layer"
```

已知有丢失时明确说 `PARTIAL` 并说明原因（超时截断 / 静态链接的中间产物 / setuid）。配套的还有：**过滤掉的条目也要计数**，被过滤掉的命令要带**被丢弃的原因**——这样你能确认「过滤掉的是脚本」而不是「它没被识别」。

**二、失败要报告，不能吞。** 这条在 JVM 侧尤其关键：agent 的 bridge 里任何失败都必须报出来，而不是被 `suppress = Throwable` 吃掉。

这两条都不是功能，是**给使用者的承诺**：你拿到这份编译数据库，可以知道它能信到什么程度。

JVM 侧还留了一条测试纪律：**端到端测试要跑真实编译器**。单元测试证明不了 advice 真的触发——mock 能证明 mock 是好的。

## 六、最后

CommandCapture 是 MIT 协议的，可以直接拿去用。整体结构很小：

```
ccap_core      纯算法与纯数据，不允许引用任何平台 API
ccap_capture   需要 OS 能力：进程捕获（Windows 调试器 / Linux shim）
ccap_compdb    编译命令识别、解析、导出
ccap_jvm       JVM 语言编译捕获（ByteBuddy agent，Maven 模块）
ccap           CLI 入口
```

依赖方向单向：`compdb` 和 `capture` 都只依赖 `core`，`ccap_jvm` 完全独立。

如果你在做基于编译的静态分析，这三层大概率都要自己走一遍——尤其是「内建命令不是进程」和「JVM 编译可能没有进程」这两处，绕不过去。希望这篇能让你少踩几个坑。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 两层捕获的划分与 `cd` 的语义论证；`RT` / `ST` 事件区分；进程树与汇总统计的输出形态 | [CommandCapture · 为什么需要两层捕获](https://github.com/maijun-sec/CommandCapture#为什么需要两层捕获) |
| Windows 调试器 API 采集原理、PEB 读命令行、`NtQueryInformationProcess` 取父 PID、WOW64 双 PEB 差 `0x1000`、`BeingDebugged` 三种检测、树内 socket 被阻断 | [CommandCapture · Windows 采集原理](https://github.com/maijun-sec/CommandCapture#windows-采集原理)、[Windows 采集原理设计文档](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/WINDOWS-CAPTURE-PRINCIPLE-2026-10-27.md) |
| Linux `LD_PRELOAD` shim 采集原理、9 个符号、深度公式、根事件补报、环境变量自愈、静态链接与 setuid 诊断 | [CommandCapture · Linux 采集原理](https://github.com/maijun-sec/CommandCapture#linux-采集原理)、[调研报告 §2.2](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/RESEARCH-COMMAND-CAPTURE-2026-10-27.md) |
| 完整性结论 `COMPLETE` / `PARTIAL`、过滤计数进 `notes`、默认不过滤任何东西 | [CommandCapture · 捕获完整性](https://github.com/maijun-sec/CommandCapture#捕获完整性) |
| cmd.exe 与 PowerShell 静态分析的规则与坑（`REM` 注释、`for` 迭代列表、`Invoke-Expression` 只认字面量）；静默期不能当结束判据、树渲染丢节点、去重键、32 位 PEB 偏移 | [CommandCapture · 踩过的坑](https://github.com/maijun-sec/CommandCapture#踩过的坑都有实测依据)、[已知缺口](https://github.com/maijun-sec/CommandCapture#已知缺口) |
| 编译器规则表、软连接别名互认、wrapper 前缀剥离、提取项矩阵、`compile_commands.json` 导出格式、`arguments` 优于 `command`、有损选项上报 | [CommandCapture · 编译命令工具（`ccap compdb`）](https://github.com/maijun-sec/CommandCapture#编译命令工具ccap-compdb) |
| JVM 捕获：三种语言三套入口点、`javap` 核验、各语言的具体坑、编译结束时写、API 路径选项读不回来、bootstrap 桥与类闭包、类加载器覆盖、失败模式 | [JVM 编译捕获（ccap_jvm）](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/JVM-CAPTURE-2026-11-02.md) |
| 每语言一个 kind、classpath 与 include 路径字段分开、选项不解析两遍、源文件扩展名与参数文件展开的分语言差异 | [JVM 编译捕获 §9](https://github.com/maijun-sec/CommandCapture/blob/main/docs/zh/JVM-CAPTURE-2026-11-02.md) |
| `ccap compdb capture --jvm-agent` 的统一入口用法；模块划分与依赖方向 | [CommandCapture · 架构](https://github.com/maijun-sec/CommandCapture#架构) |
| `compile_commands.json` 的字段规范与 `arguments` / `command` 两种写法 | [LLVM · JSON Compilation Database](https://clang.llvm.org/docs/JSONCompilationDatabase.html) |
| JVM 字节码增强所用的 agent 库 | [Byte Buddy](https://bytebuddy.net/) |
