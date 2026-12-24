---
layout: article
title: "[AetherCode] git worktree 实战：给每个 AI Agent 一个独立工作目录"
date: 2026-09-22 10:30:00 +0800
tags: [git worktree, 代码隔离, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：一个仓库、几个 AI 同时改代码，最先崩的往往不是模型，而是文件系统。`git worktree` 是 git 自带的答案：同一份对象库，多个独立工作目录，谁也不踩谁。但它的坑比它的功能多——本文先把机制和七个坑讲清楚（前面五个是本机跑出来的原始报错，第六条是硬规则的推论，第七条是检出语义），再说清 AI Agent 到底为什么需要它、什么时候不该用它，最后讲 AetherCode 自己怎么用：一套「建 → 用 → 合 → 删」的方案怎么落地，以及其中几处真实缺陷各自教会了什么。

**先交代一件做完了的事**：AetherCode 的 worktree 生命周期里，桌面端那条路径曾经**没接上**——面板写着「下一个会话绑到 xxx」，实际绑到的是 daemon 的启动目录。这条缺口已经修掉了，本文单独讲一节，因为它教的东西比修复本身值钱。

<!--more-->

## 先把 worktree 是什么说准

`git worktree` 让一个仓库同时拥有**多个工作目录**。每个目录里是完整的源码树，但它们共用同一份对象库——不是各存一份。

我在本机实测（Git 2.40.0.windows.1）建了一个仓库，然后加了一个 worktree：

```bash
$ git worktree add <root>/wt-feature -b feature/x HEAD
Preparing worktree (new branch 'feature/x')
HEAD is now at 0106db3 init
```

关键在 worktree 目录里的 `.git` —— 它**不是目录，是一个文件**：

```text
gitdir: C:/Users/maijun/AppData/Local/Temp/mj-wt-demo/demo/.git/worktrees/wt-feature
```

主仓库那边相应多了一个 `.git/worktrees/` 目录。而 worktree 自己的 `.git/objects` **不存在**——它没有自己的对象库，所有对象都从主仓库那一份里取。

这就是 worktree 和 clone 的根本差别：**clone 是复制，worktree 是共享**。共享带来三个直接的好处：

- 建一个 worktree 几乎不花时间也不占磁盘（大仓库上尤其明显）；
- 各个 worktree 里的提交、分支、标签天然是同一套，不需要 push/pull 来同步；
- 在 worktree 里提交的 commit，主仓库立刻就能看到。

`git worktree list --porcelain` 把这些信息列出来，空行分段，一段一个 worktree：

```text
worktree C:/Users/maijun/AppData/Local/Temp/mj-wt-demo/demo
HEAD 0106db315cbda7ecd2b54d0adf24ad0d60378b1e
branch refs/heads/main

worktree C:/Users/maijun/AppData/Local/Temp/mj-wt-demo/wt-feature
HEAD 0106db315cbda7ecd2b54d0adf24ad0d60378b1e
branch refs/heads/feature/x
```

### 它和 branch 差在哪

branch 和 worktree 是**正交**的两件事：branch 是提交的指针，worktree 是文件的一份检出。平时我们只在一个目录里切分支，感觉它们是一回事；一旦要同时持有两份工作状态，就得把这两件事拆开。

| | clone | branch | worktree |
| --- | --- | --- | --- |
| 一份对象库 | 否，各存一份 | 共用 | 共用 |
| 独立的工作目录 | 是 | 否，只有一个目录 | 是 |
| 目录里 `.git` 的形态 | 目录 | 目录 | **文件**，指向 `.git/worktrees/<名字>` |
| 能否同时持有两份工作状态 | 能 | 不能 | 能 |
| 建一个的开销 | 大（复制对象库） | 零（只是移动指针） | 小（写一次 checkout） |

## 七个坑

下面七条里，前五条是本机跑出来的原始报错，第六条是从坑一那条硬规则推出来的，第七条是 `git worktree add` 的检出语义。

### 坑一：同一个分支不能被两个 worktree 同时检出

```bash
$ git worktree add <root>/wt-dup feature/x
Preparing worktree (checking out 'feature/x')
fatal: 'feature/x' is already checked out at 'C:/Users/.../wt-feature'
```

这是 git 的硬规则：**一个分支只能被一个工作目录检出**。它同时也解释了坑六。

### 坑二：`-b` 撞上已存在的分支会直接失败

```bash
$ git worktree add <root>/wt-again -b feature/x HEAD
Preparing worktree (new branch 'feature/x')
fatal: a branch named 'feature/x' already exists
```

这条最要命，因为它**不是边缘情况，它就是重试的样子**。上一次 `worktree add` 已经把分支建出来了，只是 checkout 被中断；重试时分支已在，命令直接报错。任何「创建失败就重试」的逻辑都会踩到它。

### 坑三：有未提交改动时 remove 会拒绝

```bash
$ git worktree remove <root>/wt-feature
fatal: 'C:\...\wt-feature' contains modified or untracked files, use --force to delete it
```

git 在这里是对的：有未提交改动就删目录，等于销毁工作成果。要删就得显式 `--force`，让「我知道我在删什么」这件事留在命令行上。

### 坑四：手工删掉目录，git 还记着它

```bash
$ git worktree list
C:/.../demo      0106db3 [main]
C:/.../wt-stale  0106db3 [stale/x] prunable
```

注意那个 `prunable`。目录没了，登记还在。`git worktree prune` 清掉。

这条在 agent 场景里出现频率很高：进程被 kill、机器重启、临时目录被清理器扫掉，都会留下这种僵尸登记。它们不占磁盘，却会让「我到底有哪些 worktree」这个问题的答案失真。

### 坑五：locked 的 worktree，`--force` 也不管用

```bash
$ git worktree lock <root>/wt-locked
$ git worktree remove --force <root>/wt-locked
fatal: cannot remove a locked working tree; use 'remove -f -f' to override or unlock first
```

注意 git 自己给的提示是 **`remove -f -f`**，两个 `-f`。一个 `-f` 是「我知道这有未提交改动」，两个 `-f` 是「我知道这被锁着」——两级确认。

而 worktree 什么时候会被锁？**上一次 `worktree add` 没跑完的时候**。git 会先写一个标记着 `initializing` 的锁文件，再做 checkout；checkout 中途被打断，锁就留下了。这正好和坑二接上：分支建出来了，目录可能只初始化了一半。

### 坑六：合并不能在 worktree 里做

这条不是报错，是前面那条硬规则的推论：**目标分支已经被检出在别处时，你没法在 worktree 里再检出它**。所以合并必须发生在**目标分支当前所在的那个仓库**里，也就是主仓库。

这条对 agent 编排影响很大，下面 AetherCode 那节会看到它怎么被写进代码。

### 坑七：worktree 装的是 commit 的内容，不是你工作区的内容

```bash
$ git worktree add <root>/wt-clean -b feature/clean HEAD
```

输出的形态和上面建第一个 worktree 时一样：`Preparing worktree` 之后跟一行 `HEAD is now at <sha>`。这行信息本身就在说明——**worktree 里装的是那个 commit 上的内容**，主工作区里还没提交的改动一行也不会跟过去。

这是「给每个 agent 一个目录」这个用法的前提级事实：agent 拿到的不是你的现场，而是从 commit 重新铺出来的一份干净副本。想把主工作区里的未提交改动带进 worktree，没有捷径：改动必须先变成一个 commit，worktree 才拿得到它。要么先在主工作区提交、再基于那个 commit 建 worktree；要么反过来，让改动在 worktree 里做出来，之后合回去（AetherCode 的 `mergeWorktree` 干的就是这件事）。

## AI Agent 为什么需要它

先说清楚要隔离的是什么。一个仓库里同时跑几个 agent，不出乱子的前提是三层隔离都成立：

| 隔离的层次 | 隔离的是什么 | 靠什么实现 |
| --- | --- | --- |
| 文件 | 两个 agent 同时改同一个文件不会互相覆盖 | 各自一份工作目录 |
| 提交 | 一个 agent 的 commit 不会插进另一个 agent 的提交序列中间 | 各自一条分支 |
| 对象库 | 不会因为每人一份仓库副本而把对象存 N 遍 | worktree 天然共享 |

前两层容易想到，第三层经常被忽略。clone 也能做到前两层，但代价是每个 agent 一份完整对象库——大仓库上这是几十兆到几 GB 的差别，而且**克隆出来的副本之间不再自动同步**：`git pull` 要在每个副本里各做一次，改错了还得挨个收拾。

worktree 三层一起解决，而且不需要额外同步。

于是「一个 agent 一个 worktree」就成了很自然的分工：

```
agent A ──► worktree A  ──► 分支 aethercode/task-a
agent B ──► worktree B  ──► 分支 aethercode/task-b
agent C ──► worktree C  ──► 分支 aethercode/task-c
                    └──────► 全部挂在同一个仓库的对象库上
```

工作目录也**要放在仓库外面**。放在仓库内部（比如 `<repo>/.worktrees/<name>`）有两个问题：一是 agent 的文件操作工具可能把 worktree 目录本身当成待改的文件（改到自己的脚手架）；二是 git 会把未忽略的目录算进工作树状态，`git status` 立刻变脏。放到临时目录或专门的 scratch 目录下，这两个问题都没有。

## 什么时候不要用 worktree

隔离是有代价的，不是所有任务都值得付这份代价。

1. **只有单个 agent 的普通任务。** worktree 的全部价值来自「多个 agent 同时干活」这件事。单 agent、单任务、一条分支往前推的时候，多建一个目录只是多一次 checkout、多一份要清理的东西，切分支就够了。
2. **构建产物很重的仓库，先解决依赖复现再说。** worktree 装的是 commit 的内容，`dist/`、`node_modules` 这些都不在里面（后面「当测量基准」那节还会正面撞上同一个问题）。每个 worktree 都重建一遍依赖，隔离省下来的时间全还回去了。
3. **需要共享同一份未提交改动的场景。** worktree 之间共享的只有对象库，工作区状态是各自分离的（见坑七）。两个 agent 想基于同一份还没提交的改动开工，worktree 帮不上忙——这类场景要么先把改动提交成 commit，要么干脆共用一个目录串行做。
4. **只是想看一眼某个文件或某条命令的结果。** `git show` 就够了；建一个 worktree 再删掉，是拿最重的办法解决最轻的问题。

## AetherCode 的方案

AetherCode 是开源的多智能体编码工作台（Java / Maven 多模块）：daemon 跑 JSON-RPC，前端（desktop / TUI）连上来，模型在 daemon 里干活。仓库在 [https://github.com/maijun-sec/AetherCode](https://github.com/maijun-sec/AetherCode)，下面提到的类名都能直接搜到。

这一节讲我们自己的 worktree 支持是怎么设计的——核心实现是 `aethercode-sdk` 里的 `WorktreeManager`，协议层在 `aethercode-protocol` 的 `AetherCodeMethods`，前端在 `aethercode-desktop` 和 `aethercode-tui`。**先说清楚一件事**：这套生命周期在桌面端**曾经**有一段没接上（`createEngine` 那条 RPC 不解析 worktree），后面有一节会具体讲它是怎么修的。

两处约定，免得读的时候别扭：

- 引用源码注释时，注释是**设计意图**，不是独立证据——注释和代码出自同一个人，读者分不清它是先有的设计记录还是事后补的叙事。所以每处注释后面我都补了**能从外部观察到的行为差异**（改前改后各是什么、靠哪个用例发现的、运行时到底吐了什么）。
- 文中偶尔出现的 `Rxxx` 是**本项目的内部迭代编号**，外部读者可以忽略；注释引用里这类编号已经去掉，只保留讲机制的那部分。

整体链路是这样的：

```mermaid
graph LR;
    A["addWorktree<br/>建目录 + 建分支"] --> B["createSession<br/>会话 cwd 切进去"]
    B --> C["agent 在这个目录里干活"]
    C --> D["mergeWorktree<br/>回到源仓库合并"]
    D --> E["removeWorktree<br/>删目录 + 删分支"]
```

### 命名与落位

分支名固定加前缀：`aethercode/<name>`。落位在生产上其实**只有两级**：

- 环境变量 `AETHERCODE_WORKTREE_ROOT`：worktree 根目录；
- 兜底是 `java.io.tmpdir` 下的 `aethercode-worktrees`。

★ **没有「显式参数」这一级。** 确实有一个 per-manager 的 `setRoot`，但它自己的注释写明是**给测试用的**（把根指向临时目录，免得测试在跑完之后留下脏目录），生产路径上没有人调它。⇒ 我们先前写的「显式参数 → 环境变量 → 兜底」多写了一级，而那一级在生产上是空的。

源仓库（worktree 挂靠的那个仓库）也是一条解析链，但**顺序要写对**：**CLI 参数 `--worktree-source-repo` → 环境变量 `AETHERCODE_WORKTREE_SOURCE_REPO` → 什么都没有（退化成纯目录桩）**。CLI 参数之所以排在环境变量**前面**，是因为它走的是**另一个通道**：守护进程启动时把命令行上的路径**直接装进** manager，而 manager 读的是「装好的值优先、装不上才看环境变量」。★ 我们先前把这句写成「显式参数 → 每个 manager 的 setter → 环境变量 → CLI 参数」，把 CLI 参数放到了环境变量**下面** —— 那与实际相反：真按那个顺序读，会以为设了环境变量就压得住命令行，而实际是命令行压得住环境变量。

`WorktreeManager` 的字段声明上留了一段很坦白的自白，值得原样引用：

```java
/** The source repo resolved from the environment,
 *  read ONCE at construction. R388: the javadoc
 *  used to promise "per-manager setter → env var
 *  → stub" but the env var was never actually
 *  read, so every deployment without an explicit
 *  {@code sourceRepo} argument silently degraded
 *  to the empty-directory stub. The resolution
 *  now happens here so the promise holds. */
private final String envSourceRepo;
```

**注释里写了、环境变量也定义了，但没有任何代码去读它**——于是所有没显式传参的部署全都悄悄降级成了「空目录」，而用户以为自己在用 git 隔离。这条后来由一轮专门的修复补上了。

上面那段是**设计意图（源码注释原话）**，本身不算证据。真正能从外部验证的行为差异有两条：**改前**，任何没有显式传 `sourceRepo` 的部署都静默降级成空目录，用户从面板上看不出区别；**改后**，环境变量 `AETHERCODE_WORKTREE_SOURCE_REPO` 真的会被读到，协议层的 `worktreeStatus` RPC 会返回 `available = false` 加一条 `reason`，桌面端把这行标成 `plain dir` 徽章、并把原因原样显示出来。结论由服务端给，RPC 响应和界面文案都能直接核对。

### 降级必须显式，不能「看起来像」

上面那个降级是真实存在的设计：拿不到源仓库、`git` 不在 PATH 上、或者那个路径根本不是 git 仓库时，代码会**创建一个空目录**当作 worktree，让会话仍然能跑。

问题在于——**空目录和真 worktree 在早期版本里长得一模一样**：分支是 `null`，源仓库是 `null`。用户看着面板上那一行「一切正常」，实际上一行 git 隔离都没有。

修复的方式不是加更多字段，而是**让结论由服务端直接给**。状态结构体 `WorktreeManager.WorktreeState`：

```java
public record WorktreeState(String name, Path path, String branch, String sourceRepo,
                            boolean isolated, String reason) {
```

`isolated` 说这是不是真的 git 隔离，`reason` 说不隔离的具体原因。两个字段**永远存在**，不是「有才代表真」。源码注释把这条讲得很清楚（`WorktreeManager.WorktreeState` 的字段注释原话）：

> `branch != null` and `isolated == true` mean the same thing today, but they are separate fields on purpose: the wire contract must not make the client infer the verdict from the presence of an optional field — the verdict comes from the server, not from the client's own parsing.

翻译成人话：**「有分支」是巧合，「是不是真隔离」是结论**。让客户端从「字段有没有值」去推断结论，等于把判断逻辑复制到每个客户端——两份逻辑迟早会漂移。

**能从外部验证的是**：这两个字段一路透到协议层——`worktreeStatus` RPC 返回的 `available` 与 `reason` 就是它们本身，没有第三处再推断一次；两个前端读的都是这同一份结论。

前端据此把每一行标成 `git` 或 `plain dir` 两个徽章，降级的那一行还把 `reason` 原样显示出来（桌面端 `WorktreePanel` 组件）。用户申请了隔离却没拿到，界面直接说清楚原因和补救办法：

> `"<name>" was created as a plain directory, NOT git isolation. ` + reason

协议层则把「能不能做真隔离」做成一个单独的 RPC `worktreeStatus`，返回 `available` 布尔值加 `reason`（`AetherCodeMethods.worktreeStatus`）。注释同样点明：**探针只写一份**——

> The manager owns the probe — the protocol layer does not re-implement it (two copies of a probe drift).

**能从外部验证的是**：探针逻辑只有 manager 一处，协议层只做转发——全仓库只有一个 `worktreeStatus` RPC，两个前端读的都是这一份 `available` / `reason`。桌面端和 TUI 的徽章文案不同，但判定来源是同一个。

### 进程调 git 的两个坑

worktree 的逻辑最终都要落到「起一个 git 子进程」上。AetherCode 在这一步踩过两个非常经典的坑，两个都有源码注释记录。

**第一个：stdin 被继承了，会吃掉 RPC 流。**

```java
// detach STDIN. Without it git INHERITS
// the daemon's stdin — which, in the stdio
// daemon, is the JSON-RPC pipe carrying the
// client's requests! A git command that reads
// stdin (or a pager / credential prompt) then
// CONSUMES the RPC stream, corrupting the
// protocol.
```

stdio 模式下 daemon 的标准输入就是 JSON-RPC 的管道。git 子进程如果继承了它，一旦 git 想读 stdin（翻页器、凭据提示、甚至 `worktree add` 的 checkout 阶段），就会把客户端的请求当成自己的输入吃掉——**协议直接损坏**，而且症状是「daemon 好像卡住了」，极难定位。

**能从外部验证的是**：改前，stdio 模式下 daemon 的 RPC 流被 git 读走，客户端表现为「daemon 卡住」、协议损坏；改后，git 子进程的 stdin 是一个开起来立刻关掉的管道，读到的永远是立即的 EOF——所以 `git worktree add` 的 checkout 阶段不会被输入阻塞，命令能自己跑完。

解法是显式切断：

```java
ProcessBuilder pb = new ProcessBuilder(full).directory(Path.of(cwd).toFile())
        .redirectErrorStream(true)
        .redirectInput(ProcessBuilder.Redirect.PIPE);
Process p = pb.start();
// close the stdin pipe → git sees EOF immediately
p.getOutputStream().close();
```

开一个管道然后立刻关掉，git 读 stdin 时拿到的是立即的 EOF。注释里还解释了为什么不用 `Redirect.from(new File("/dev/null"))`——那在 Windows 上不通用。

**第二个：`waitFor()` 排在读流之前，管道缓冲区会塞满。**

```java
// drain the output CONCURRENTLY with the
// wait. The old code called waitFor() FIRST and
// read the stream AFTER — a textbook pipe-buffer
// deadlock: `git worktree add` prints "Updating
// files: N%" for every file, which overflows
// the 64KB pipe buffer, git blocks on write,
// and waitFor() times out even though git is
// making progress.
```

`git worktree add` 在大仓库上会为每个文件打印一行 `Updating files: N%`，输出量轻松超过 64KB 的管道缓冲区。老代码先 `waitFor()` 再读流——git 写不进去卡住，`waitFor()` 等不到退出，超时。而 git 其实一直在干活，只是进度卡在缓冲区里。**结果是 worktree 停在半初始化的状态，还带着一个写着 `initializing` 的锁文件**——也就是坑五。

**能从外部验证的是**：改前，git 阻塞在写、`waitFor()` 超时，worktree 停在半初始化状态并留下 `initializing` 锁文件（这正是坑五要 `remove -f -f` 的那种残留）；改后，输出由另一个线程并发抽干，主线程只等退出，worktree 能正常建完。

修法是另起一个线程并发地抽干输出，主线程只管等：

```java
StringBuilder sb = new StringBuilder();
Thread drain = new Thread(() -> {
    try (var br = new BufferedReader(new InputStreamReader(
            p.getInputStream(), StandardCharsets.UTF_8))) {
        String line;
        while ((line = br.readLine()) != null) sb.append(line).append("\n");
    } catch (Exception ignored) {
        // the stream closes when the process dies
    }
}, "worktree-git-drain");
drain.setDaemon(true);
drain.start();
```

这两条坑合起来有个共同的教训，源码里也点破了：**工具的契约要从它的源码里读**。「进程退出后再读输出」只在输出能装进管道缓冲区时才是安全的——而这个前提从来没人写在文档里。

### 失败与重试的语义

**创建：分支已存在就改成「挂上去」，而不是再试一次。**

对应坑二。`WorktreeManager.addWorktree` 先按正常路径建分支，失败了先问一句「这个分支是不是已经在了」：

```java
try {
    runGit(effSourceRepo,
            "worktree", "add", path.toString(), "-b", branch, effBaseBranch);
} catch (Exception first) {
    if (!branchExists(effSourceRepo, branch)) {
        throw first;  // a real failure — surface it
    }
    LOG.info("R388b: branch {} already exists — attaching to it instead of creating it",
            branch);
    runGit(effSourceRepo,
            "worktree", "add", path.toString(), branch);
}
```

注意它是**先分清「分支已存在」和「真的失败」**，而不是无脑重试。判断分支存不存在用 `git branch --list` 而不是 `show-ref` 或 `rev-parse`，理由也在注释里：`--list` 接受模式、查不到就返回空列表，而 `rev-parse` 失败时会把输入原样打出来——那样「查不到」和「命令回显了我的参数」就分不清了。

**能从外部验证的是**：改前，重试一次撞上 `-b` 就直接失败（就是坑二那条 `a branch named 'feature/x' already exists`），worktree 建不出来；改后，同样再跑一次不会报错，而是换成挂到已有分支上的那条命令，worktree 出现在 `git worktree list` 里、面板上多出一行。

**删除：git 没放手，就不许忘记它。**

老代码是「先从内存表里删掉，再去删目录」。git 删除失败时，**daemon 已经忘了这个 worktree，但 git 还留着它**：列表里没有了（因为 daemon 查的是自己的表），git 那边的登记还在，分支也还在。用户想按名字重试删除都做不到——因为函数会告诉你「没这个东西」。

现在的做法是反过来的（`WorktreeManager.removeWorktree`）：**先查再删，只有 git 真的放手了才从表里移除**。

```java
WorktreeState st = resolveForMerge(name);
if (st == null) return false;
```

```java
if (gitRemoved) {
    states.remove(name);
    LOG.info("R149: removed worktree {}", name);
} else {
    LOG.warn("R388b: worktree {} still tracked by git — keeping it registered so it can be retried",
            name);
}
```

删除命令本身也分两级，对应坑五：先 `git worktree remove --force`，失败再 `git worktree remove -f -f`。两次都失败才退化成直接删目录，而且**这时不删表里的记录**，只记一条警告：

> a silent "removed" here is how a worktree becomes an orphan.

**能从外部验证的是**：改后 git 没放手时，登记留在表里，用户按名字重试删除能接着走——日志里会留下一条 `still tracked by git — keeping it registered so it can be retried` 的警告，而不是一条「已删除」。这条警告本身就是现成的运行时输出，不必另外造例子。

### 合并要保守

worktree 的生命周期如果只有「建」和「删」，那中间缺一环：分支推上去了，worktree 和分支却永远留着。所以要补一个「合回去」的动作。

这一步做得很克制（`WorktreeManager.mergeWorktree` 的注释原话）：

> The operation is deliberately conservative: it does NOT push, does NOT delete the branch by default, and REFUSES a dirty worktree. A merge that silently discarded uncommitted work would be a data-loss bug in the name of convenience.

具体到三条拒绝规则：

- **worktree 里有未提交改动 → 整个操作拒绝**，不只拒绝删除。理由写得很实在：合并本身是安全的（合的是 commit），但后面删 worktree 会把那些未提交的东西一起销毁。与其悄悄丢，不如整件事不做。
- **目标分支和源分支相同 → 拒绝**。
- **合并冲突 → 拒绝，并回滚**。冲突会让仓库停在 MERGING 状态，用户下一条命令会被 git 拒掉，所以代码在捕获冲突后显式调 `git merge --abort`。

**能从外部验证的是**：这三条规则的表现都是**RPC 直接返回失败**，不是静默合并——合并成功时留下的是一个 `--no-ff` 的合并提交，提交信息里带着被合分支的名字；拒绝时用户拿到的是失败，而不是一个「看起来成功」的结果。

合并的动作本身，正好落在坑六上——**从源仓库发起，而不是从 worktree 里发起**：

```java
// Merge from the SOURCE REPO, not from inside the
// worktree: git refuses to check out a branch that
// is already checked out in another worktree, so
// merging from inside the worktree into another
// branch is not possible. Merging from the repo
// whose HEAD is the target branch is.
```

```java
runGit(repo, "merge", "--no-ff", source, "-m",
        "merge worktree '" + name + "' (" + source + ") into " + target);
```

**能从外部验证的是**：合并发起在哪个仓库，直接决定 git 允不允许——目标分支已经被检出在源仓库里，所以只能在源仓库合进它。同一个道理也体现在判断干不干净的那一步上（见下）。

`--no-ff` 保留一个合并提交，于是「这个分支是从哪儿合过来的」在历史里看得见。

还有一个容易被忽略的细节：**判断 worktree 干不干净，`git status` 必须在 worktree 自己的目录里跑**，不能在源仓库里跑。源仓库的 `git status` 显示的是源仓库自己那份工作区的状态，跟这个分支所在的 worktree 没关系。代码里专门找到了那个分支对应的 worktree 路径再执行（`WorktreeManager.gitStatus`）：

```java
Path wtPath = findWorktreePath(repo, branch);
if (wtPath == null) return "";
return runGitForOutput(wtPath.toString(), "status", "--porcelain").trim();
```

### 列表与动作必须说同一件事

这是我们踩过最有代表性的一段。

worktree 列表的来源是**两处的并集**：daemon 自己创建的（内部登记表），加上 git 那边知道的（`git worktree list --porcelain`）。第二个来源是故意加的——用户自己用 `git worktree add` 建的 worktree，也应该能在面板里看到并挂上去。

并集就得去重，而这里去重的键不是名字而是**路径**（`AetherCodeMethods.listWorktrees`）：daemon 自己建的 worktree 同时出现在两张表里，不去重就会显示两遍。麻烦在于两边的路径**不是字符串相等**——git 报的是正斜杠（`D:/work/...`），JVM 手里是反斜杠（`D:\work\...`），而 `toAbsolutePath()` 并不统一分隔符。于是朴素比较会把同一个 worktree 当成两个。

解法是拿归一化后的路径当键：转绝对路径、反斜杠折成正斜杠、转小写（Windows 路径大小写不敏感）、去掉结尾斜杠。

顺带一提，两个前端对这份列表的呈现方式不一样：桌面端每行自带 `Merge` 和 `Remove` 按钮（降级的那行 `Merge` 是禁用的）；TUI 则没有行内按钮，动作走快捷键——`n` 新建、`m` 合并、`d` 删除选中、回车合并选中项，徽章是 `[git]` 和 `[plain dir]`。

但**动作只查了第一处**。于是列表里明明显示着，用户一点「合并」，daemon 回了这么一句：

```
mergeWorktree   → "no such worktree: r388-e2e"
```

**daemon 刚把 worktree 展示给用户，转头就说不认识它。**

这个缺陷不是单元测试发现的——二十多个用例全都通过，因为它们**每个都通过 manager 创建 worktree**，所以 worktree 永远在登记表里。测不到的那一种，恰恰是「存在于 git、但不在登记表里」。最后是跑打包产物的端到端探针，用一个真的 git 仓库当源，才撞出来。

**这就是测试上的差异**：缺陷存在的那段时间里，二十多个单元用例全绿——因为它们每个都从 manager 建 worktree，测不到「worktree 只存在于 git」这一种；把它撞出来的是跑打包产物的**端到端探针**（用一个真的 git 仓库当源）。换句话说，能抓住它的不是单元用例，而是端到端那条路径：要让用例覆盖住它，就必须从外部建一个 worktree 再走一遍面板。

修复方式很直接：动作也走同一个解析函数 `WorktreeManager.resolveForMerge`——先查登记表，查不到就去 git 的列表里找，找到就补上解析出来的源仓库：

```java
private WorktreeState resolveForMerge(String name) {
    if (name == null || name.isBlank()) return null;
    WorktreeState st = states.get(name);
    if (st != null) return st;

    String repo = resolvedSourceRepo();
    if (repo == null || repo.isBlank()) return null;

    String wanted = name.trim();
    for (WorktreeState git : listGitWorktrees()) {
        boolean nameMatches = wanted.equals(git.name());
        boolean pathMatches = wanted.equals(git.path().getFileName().toString());
        if (!nameMatches && !pathMatches) continue;
        // git's record has no sourceRepo; the worktree
        // belongs to the repo we just asked.
        return new WorktreeState(git.name(), git.path(), git.branch(),
                repo, git.isolated(), git.reason());
    }
    return null;
}
```

我们内部的一份设计文档把这类缺陷叫作「**列表和动作对『什么存在』各说各话**」（那份文档在 AetherCode 仓库里，文件名带内部编号）：

> the **list** is a claim about what exists, sourced from two places; the **action** resolves from one of them; so the list can promise something the action will refuse. **The user is the one who finds out**, because the gap only opens on the worktrees the manager did not create.

这条对任何「列表 + 动作」型界面都成立：**列表是承诺，动作是兑付，两者必须读同一份数据**。

上面那段运行时输出是最硬的证据——`mergeWorktree` 回的是 `no such worktree: r388-e2e`，而同一个 worktree 明明就在 `listWorktrees` 的结果里。修复之后的那条返回文案我没有留存，所以这里只保留能复现的这一条，不另编一个「修好之后应该长什么样」的输出。

### 会话怎么绑到 worktree 上

先说契约。会话规格是 `aethercode-sdk` 里的 `SessionSpec` record，四个字段：`sessionId`、`cwd`、`worktree`、`model`。

`cwd` 和 `worktree` **互斥**，而且互斥是在 `SessionSpec` 的构造器里强制的：

```java
// cwd and worktree are mutually exclusive
if (cwd != null && worktree != null) {
    throw new IllegalArgumentException("cwd and worktree are mutually exclusive");
}
```

这个互斥是对的：worktree 本身就是「在哪个目录干活」的答案，再叠一个 `cwd` 就出现了两个互相矛盾的答案。放在构造器里而不是散在各个 RPC 里，意味着**任何入口都绕不过去**。

然后是绑定过程。`AetherCodeMethods.createSession` 收到 `worktree` 之后，按三级顺序解析出路径：先查 daemon 自己的登记表 → 再查 `git worktree list --porcelain` → 都没有就自动建一个。解析出来的路径成为会话的 `cwd`，再调 `engine.setCwd(...)` 让模型看到的是 worktree 里的文件。

这里的「切目录」不是 `chdir`，也不是给子进程传一个参数就完事。实际链路是三段：

1. `engine.setCwd(path)` 把路径写进会话状态；
2. 工具层从这个状态里读出当前目录；
3. shell 工具把它交给 `ProcessBuilder.directory(cwd)`。

也就是说，**「模型在哪个目录干活」是贯穿到每个工具里的一条路径，不是进程级的工作目录切换**。这条设计让同一个 daemon 里的多个会话可以同时待在不同目录——而 daemon 本身的工作目录从头到尾没动过。

### 一条曾经没接上的路径

这里有个值得单独说的缺口，因为它正好是上面那条纪律的反面。

**当时的形状是：`createSession` 这条 RPC 解析 worktree，`createEngine` 这条不解析。**

桌面端走的是后者。用户在面板里选中一个 worktree，面板底部会显示（桌面端 `WorktreePanel` 组件）：

> Next new session binds to \<name\>

store 随后发起（桌面端 `store/index.ts` 的 `createNewSession`）：

```typescript
const selectedWorktree = get().selectedWorktree;
const r = await rpc.createEngine({
  sessionId: newId,
  cwd: selectedWorktree ? null : cwd,
  worktree: selectedWorktree,
  model: null,
});
```

RPC 侧把 `worktree` 塞进 `SessionSpec`，交给 `SessionManager.create(spec)`，最终落到 daemon 的引擎工厂 `Main.buildEngineForSession(SessionSpec)`。而那个方法里，worktree 分支当时是**一个空块**——里面只有一句注释，说 worktree 的接入「out of scope」。

`sessionCwd` 就停在 daemon 自己的目录上。注释是注释，代码是代码：**面板承诺「下一个会话绑到 xxx」，实际绑到的是 daemon 的启动目录。**

这类缺口之所以难发现，是因为**每一环单独看都是对的**：协议层收下了 `worktree` 参数，`SessionSpec` 好好地存着它，面板好好地显示了它，RPC 也好好地返回了 `ok`。只有把它们串起来走一遍，才会发现中间那一环是空的。

**这条已经修掉了，修法分两段。**

**协议层负责把名字解析成目录。** `createEngine` 收到的是一个 **worktree 名字**（面板传的就是名字），而引擎工厂要的是**路径**。解析是三段式：已登记的 worktree 直接取路径；git 里已经存在的按名字对上取路径；都没有就**建一个**，用新建那个的路径。⇒ 到引擎工厂手上时，已经是**真实目录**，不是拼出来的字符串。

**引擎工厂负责把它绑成 cwd。** 那段空块换成了这样（`Main.buildEngineForSession`）：

```java
            java.nio.file.Path wt;
            try {
                wt = java.nio.file.Paths.get(spec.worktree()).toAbsolutePath().normalize();
            } catch (RuntimeException badPath) {
                LOG.warn("worktree path is not usable, ignoring: {}", spec.worktree());
                wt = null;
            }
            if (wt != null && java.nio.file.Files.isDirectory(wt)) {
                sessionCwd = wt;
            } else if (wt != null) {
                LOG.warn("worktree path is not a directory, ignoring: {}", wt);
            }
        }
        if (spec.cwd() != null && !spec.cwd().isBlank()) {
            sessionCwd = java.nio.file.Paths.get(spec.cwd()).toAbsolutePath().normalize();
        }
```

⇒ 现在面板那句承诺是兑现的：**选中的 worktree 真的成了会话的工作目录。**

★ **但要看清真正生效的是哪一段**：上面那段读 `spec.worktree()` 的分支，**在生产上走不到**。协议层把 worktree 名字解析成路径之后，是**当成 cwd 交给引擎工厂**的（`createEngine` 里造 `SessionSpec` 时，worktree 那一格传的是 `null`，路径进的是 cwd 那一格）；而唯一能填上那一格的工厂方法 `SessionSpec.withWorktree`，**只有测试在调**。⇒ 真正把工作目录定下来的是上面那段 `spec.cwd()`。★ 而且**代码顺序本身也说明了一切**：`spec.cwd()` 那一段写在**后面**，它会**覆盖**前面 `spec.worktree()` 算出来的值 —— 两边同时有值时，cwd 赢。

**这一节要留着的理由是下面这句**：

> **承诺和兑付要分开验。**

每个组件单独看都自洽（参数收下了、字段存着了、界面显示对了），不等于串起来是对的。**把一条完整链路从用户点下去走到实际生效，中间每一跳都要走一遍。**

这条纪律在修好之后依然成立——它防的不是这一个 bug，是**下一条同形状的链路**。

### 除了给 agent 用，我们还拿它当基准

worktree 在我们这儿还有第二种用法，跟 agent 无关：**当测量基准**。

想知道「这一轮改动到底引入了哪些新的失败」，光看当前工作树是不够的——当前工作树里已经攒着历史遗留的失败。正确做法是拿 HEAD 拉一份**干净的检出**，在**同一台机器、同一份依赖**下把同样的测试再跑一遍，然后比**失败集合**，而不是比失败总数。

后来有一轮专门做这件事（对应的设计文档在 AetherCode 仓库里，文件名带内部编号），做法就是上面这条：主工作树 1846 个测试、49 条失败；HEAD 基准树跑同样的 18 个文件，也是 49 条；两个失败集合逐条比对，**新增 0 条、消失 0 条**。

这组数字要一个一个对得上，口径也得说清楚：

| | 主工作树 | HEAD 基准树 |
| --- | --- | --- |
| 跑的测试数 | 1846 | 没记下来 |
| 失败条数 | 49 | 49 |
| 失败落在几个文件 | 18 | 同样的 18 个文件 |
| 失败集合差异 | — | 新增 0 条、消失 0 条 |

**基线侧一共跑了多少个测试，当时没有记下来**——能对上的口径是「同样的 18 个文件」，也就是以失败集所在的那批文件为准，不是以全部 1846 个测试为准。这正是要把它记下来的理由：基线跑了什么、用了什么依赖，事后不写下来，下次就没人能复核。

结论不是「零失败」，而是「零**新增**失败」——后者才是能拿去汇报的东西。

更早一轮用的是同一招（那份运行控制文档同样在 AetherCode 仓库里，文件名带内部编号）：拉一份上一版的干净检出，在同一台机器、同一份 `node_modules` 下跑全量，把失败的**名字**抓下来逐条对账，而不是靠「我记得」来判断。

这里有个只有真跑过才会撞上的坑：**干净检出里没有构建产物**。那一轮的基线树上，`dist/ac-tui.js is fresh` 这类门禁是红的——因为 worktree 里没有 `dist/`，那是**检出方式的产物**，不是产品的毛病。

**依赖是怎么复现的，这一步必须写下来**，否则上面那张表全是假数据：基线树和主工作树共用**同一份 `node_modules`**，做法是把它接到基线树里，而不是每个基线各装一份。接法有几种（拷贝、软链、预置目录都行），Windows 上最省事的是做一个目录联接：

```powershell
cmd /c mklink /J <baseline>\node_modules <main>\node_modules
```

`dist/` 不一样——它是**构建产物**，干净检出里本来就没有，只能在基线树上重新构建一次；**依赖目录也一样**，而且要的是**完整**的依赖树（pnpm store、`.bin` 与类型包都得在，空壳是本仓真实发生过的故障）。★ 顺带把一个词收回来：**「构建缓存」在仓里没有对应物** —— 逐个候选核过，编译产物目录（`target/classes`）是**产物不是缓存**（清掉要重新编译），而 `node_modules/.cache` 这个目录**本仓根本不存在**（TUI 用 tsc ＋ esbuild，没有 vite / webpack 那套 cache 目录）。

⇒ **用 worktree 当基准时，基线必须把构建环境一起复现，不能只有源码。** 少复现一样东西，基线就假失败，然后你会去修一个根本没坏的缺陷。

⇒ **可执行的检查项：基线跑之前，先确认 `dist/` 与完整的 `node_modules` 在不在——缺一样，基线就假失败。**

★ **别把它当成「仓里只有这句散文」**：仓里已经有几处**可执行的断言**在做同一类事 —— 钉 `dist/ac-tui.js` 新鲜度、钉记忆侧那个产物在不在（不在时失败信息里带修法）、找编译器时两级都找不到就退出 1 并给出修法。⇒ ★ **缺的是一道统一的 preflight**，以及一句更重要的原则：**「没量到」必须与「量到了并且是红的」分开表达** —— 两者混在一起时，报表全绿而实际什么也没量到。

## 能直接抄的几条纪律

把上面这些收一收。括号里标的是每条纪律的来源，可以反着查回对应的坑或缺陷：

1. **worktree 放在仓库外面**，别放在仓库里的隐藏目录。放在仓库内会被 agent 的文件工具当成待改文件，也会让 `git status` 变脏。（←「AI Agent 为什么需要它」）
2. **一个 agent 一个 worktree、一条分支**。分支名加统一前缀（`aethercode/<name>`），这样清理时能一眼分辨出哪些分支是自己的。（←「AI Agent 为什么需要它」＋「命名与落位」）
3. **创建要能重试**。`-b` 撞上已存在的分支不是失败，是「去挂上去」；但要先分清「分支已存在」和「真的失败」。（← 坑二 ·「失败与重试的语义：创建」）
4. **删除要分级**：`remove --force` → `remove -f -f` → 直接删目录。最后一步是兜底，一旦走到这一步就**不要忘记这个 worktree**，让用户能重试。（← 坑五 ·「失败与重试的语义：删除」）
5. **失败时不要清空状态**。「git 还没放手」和「已经删掉了」是两件事，前者必须还能按名字重试。（←「失败与重试的语义：删除」）
6. **合并要保守**：脏 worktree 整个操作拒绝；冲突要 abort；合并从目标分支所在的仓库发起，而不是从 worktree 里发起。（←「合并要保守」＋ 坑六）
7. **降级必须显式**：能不能做真隔离由服务端给一个明确的布尔值加原因，客户端不许从「字段有没有值」去推断。空目录可以当兜底，但绝不能让它看起来像真隔离。（←「降级必须显式，不能「看起来像」」）
8. **列表和动作读同一份数据**。这条不限于 worktree——凡是「界面上列出来的」和「按钮能操作的」，都得走同一个解析路径。（←「列表与动作必须说同一件事」）
9. **承诺和兑付要分开验**。每个组件单独看都自洽（参数收下了、字段存着了、界面显示对了），不等于串起来是对的。**把一条完整链路从用户点下去走到实际生效，中间每一跳都要走一遍。**（←「一条曾经没接上的路径」）
10. **拿 worktree 当基准时，要连构建环境一起复现**。干净检出里没有构建产物，依赖产物的门禁会假失败——你会去修一个根本没坏的缺陷。（←「除了给 agent 用，我们还拿它当基准」）
11. **子进程的 stdin 一定要切断**，输出一定要并发抽干。前者在 JSON-RPC / stdio 服务里会吃掉协议流，后者会撞上管道缓冲区死锁。（←「进程调 git 的两个坑」）

## 小结

1. **`git worktree` 是共享，不是复制。**同一个仓库多个工作目录，共用一份对象库；目录里的 `.git` 是一个指向 `.git/worktrees/<名字>` 的文件。建一个几乎不花钱，也不需要额外同步。
2. **它的坑比它的功能多**，而且都不是罕见路径：同分支不能双检出、`-b` 撞上已有分支会失败（这正是重试的样子）、脏目录不能删、手工删目录会留下 `prunable` 僵尸、locked 要两个 `-f`、合并不能在 worktree 里做，以及 worktree 装的是 commit 的内容、不是主工作区里未提交的改动。
3. **AI Agent 需要的是三层隔离**：文件、提交、对象库。worktree 一次给全，而且不用为每个 agent 复制一份仓库。**但不是所有任务都值得付这份隔离成本**——单 agent、依赖很重、或者要共享同一份未提交改动时，先想清楚。
4. **AetherCode 的方案**给出了一套生命周期：建（`addWorktree`）→ 用（会话绑定，`cwd` 与 worktree 互斥）→ 合（`mergeWorktree`，保守、拒绝脏 worktree）→ 删（`removeWorktree`，分级重试、失败不遗忘）。**这条生命周期现在在桌面端也走通了**——`createEngine` 那条 RPC 会把 worktree 名字解析成真实目录并绑成会话的 cwd，面板说绑到 xxx、现在真的绑到 xxx（见「一条曾经没接上的路径」）。
5. **几处真实缺陷各自留下一条纪律**：注释写了但代码没读 ⇒ 降级要显式且带原因；stdin 继承与管道死锁 ⇒ 子进程契约要从源码读；git 没放手就忘了登记 ⇒ 失败时不要清空状态；列表与动作各读一处 ⇒ 两者必须读同一份数据；参数一路传到底却没人解析 ⇒ 承诺和兑付要分开验。
6. **worktree 还有第二种用法：当测量基准。** 拿 HEAD 拉一份干净检出当基线，比的是失败**集合**而不是失败总数——结论应该是「零**新增**失败」，而不是「零失败」。基线要连构建环境一起复现，否则会拿到一堆假失败。

> 这套实现里最值得记的，其实不是 worktree 的用法——那部分 git 手册上写着——而是**每一个「看起来正常」的状态是怎么被证伪的**。空目录冒充 worktree、僵尸登记冒充存在、列表冒充承诺、参数冒充生效，这四件事的共同点是：它们都长得像正常，直到有人认真去查。


## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| AetherCode 是开源的多智能体编码工作台（Java / Maven 多模块）：daemon 跑 JSON-RPC，前端（desktop / TUI）连上来，模型在 daemon 里干活 | [AetherCode 仓库](https://github.com/maijun-sec/AetherCode) |
| `git worktree` 让一个仓库同时拥有**多个工作目录**；每个目录里是完整的源码树，但它们共用同一份对象库——worktree 目录里的 `.git` 是一个**文件**（`gitdir:` 指向 `.git/worktrees/<名字>`），主仓库那边相应多了一个 `.git/worktrees/` 目录 | [git worktree 官方文档](https://git-scm.com/docs/git-worktree)（DETAILS 一节：“Each linked worktree has a private sub-directory in the repository's `$GIT_DIR/worktrees` directory… These settings are made in a `.git` file located at the top directory of the linked worktree.”） |
| 根本差别是**clone 是复制，worktree 是共享**：clone 的代价是每个 agent 一份完整对象库，而且克隆出来的副本之间不再自动同步 | [git clone 官方文档](https://git-scm.com/docs/git-clone)、[git worktree 官方文档](https://git-scm.com/docs/git-worktree) |
| 本机实测版本：Git 2.40.0.windows.1 | [Git 2.40.0 发布说明](https://raw.githubusercontent.com/git/git/v2.40.0/Documentation/RelNotes/2.40.0.txt) |
| 坑一（同一个分支不能被两个 worktree 同时检出）与坑二（`-b` 撞上已存在的分支会直接失败）是 git 的硬规则 | [git worktree 官方文档](https://git-scm.com/docs/git-worktree)（“By default, `git worktree add -b` refuses to create a new branch if it already exists.”） |
| 坑三：有未提交改动时 remove 会拒绝，要删就得显式 `--force`，让「我知道我在删什么」留在命令行上 | [git worktree 官方文档](https://git-scm.com/docs/git-worktree)、[git worktree 2.40.0 版本页](https://git-scm.com/docs/git-worktree/2.40.0) |
| 坑四：手工删掉目录，git 还记着它——`git worktree list` 会标出 `prunable`，`git worktree prune` 清掉 | [git worktree 官方文档](https://git-scm.com/docs/git-worktree)（LIST OUTPUT FORMAT 一节：“`prunable`, if the worktree can be pruned via `git worktree prune`.”） |
| 坑五：locked 的 worktree，`--force` 也不管用，git 自己给的提示是 `remove -f -f`；worktree 什么时候会被锁——`git worktree lock` 会加一个 `locked` 文件 | [git worktree 官方文档](https://git-scm.com/docs/git-worktree)（“use the `git worktree lock` command, which adds a file named `locked` to the entry's directory”） |
| `git worktree list --porcelain` 把信息列出来，空行分段，一段一个 worktree（第一行永远是 `worktree`，空行表示一条记录结束） | [git worktree 官方文档](https://git-scm.com/docs/git-worktree)（Porcelain Format 一节） |
| 核心实现是 `aethercode-sdk` 里的 `WorktreeManager`，协议层在 `aethercode-protocol` 的 `AetherCodeMethods`，前端在 `aethercode-desktop` 和 `aethercode-tui` | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager`、`io.github.maijunsec.aethercode.protocol.methods.AetherCodeMethods` |
| 分支名固定加前缀 `aethercode/<name>`；落位在生产上只有两级：环境变量 `AETHERCODE_WORKTREE_ROOT` → 临时目录兜底（per-manager 的 `setRoot` 只给测试用，生产无调用方）；源仓库的解析链是 **CLI 参数 `--worktree-source-repo` → 环境变量 `AETHERCODE_WORKTREE_SOURCE_REPO` → 纯目录桩** | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `addWorktree`、`root`、`resolvedSourceRepo`，以及 `io.github.maijunsec.aethercode.cli.Main` |
| `WorktreeManager` 的字段注释自白：环境变量定义了但没有任何代码去读它，于是所有没显式传参的部署全都悄悄降级成了「空目录」；修复后环境变量真的会被读到 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `envSourceRepo`、`readEnvSourceRepo` |
| 降级必须显式：拿不到源仓库 / `git` 不在 PATH / 路径不是 git 仓库时，代码会创建一个空目录当 worktree；状态结构体的 `isolated` 与 `reason` 两个字段永远存在，不是「有才代表真」 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager.WorktreeState` |
| 协议层的 `worktreeStatus` RPC 返回 `available` 布尔值加 `reason`；注释点明探针只写一份：「The manager owns the probe — the protocol layer does not re-implement it (two copies of a probe drift)」 | AetherCode 仓 `io.github.maijunsec.aethercode.protocol.methods.AetherCodeMethods` 的 `worktreeStatus` |
| 前端据此把每一行标成 `git` 或 `plain dir` 两个徽章，降级的那一行还把 `reason` 原样显示出来；桌面端每行自带 `Merge` 和 `Remove` 按钮（降级的那行 `Merge` 是禁用的） | AetherCode 仓 `aethercode-desktop/src/components/WorktreePanel.tsx`、`aethercode-tui/src/components/WorktreePanel.tsx` |
| TUI 则没有行内按钮，动作走快捷键——`n` 新建、`m` 合并、`d` 删除选中、回车合并选中项 | AetherCode 仓 `aethercode-tui/src/componentKeys.ts`、`aethercode-tui/src/components/WorktreePanel.tsx` |
| 进程调 git 的第一个坑：stdin 被继承会吃掉 JSON-RPC 流——解法是开一个管道然后立刻关掉，git 读 stdin 时拿到的是立即的 EOF | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `runGit`、`runGitForOutput` |
| 第二个坑：`waitFor()` 排在读流之前，管道缓冲区会塞满造成死锁——git 阻塞在写、`waitFor()` 超时，worktree 停在半初始化状态并留下 `initializing` 锁文件；修法是另起一个线程并发地抽干输出，主线程只等退出 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `runGit` |
| 创建：分支已存在就改成「挂上去」而不是再试一次；判断分支存不存在用 `git branch --list` 而不是 `show-ref` 或 `rev-parse`（后者失败时会把输入原样打出来） | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `addWorktree`、`branchExists` |
| 删除：先查再删，只有 git 真的放手了才从表里移除；命令分三级（`remove --force` → `remove -f -f` → 直接删目录），两次都失败时不删表里的记录，只记一条警告 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `removeWorktree` |
| 合并要保守：脏 worktree 整个操作拒绝、目标分支和源分支相同拒绝、合并冲突拒绝并显式调 `git merge --abort` 回滚；合并从源仓库发起而不是从 worktree 里发起，用 `--no-ff` 保留一个合并提交 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `mergeWorktree`、`abortMerge` |
| 判断 worktree 干不干净，`git status` 必须在 worktree 自己的目录里跑——代码里专门找到那个分支对应的 worktree 路径再执行 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `gitStatus`、`findWorktreePath` |
| 列表与动作必须说同一件事：列表来源是 daemon 登记表与 `git worktree list --porcelain` 两处的并集，去重的键不是名字而是归一化后的路径（绝对路径、反斜杠折成正斜杠、转小写、去掉结尾斜杠） | AetherCode 仓 `io.github.maijunsec.aethercode.protocol.methods.AetherCodeMethods` 的 `listWorktrees`、`normalizedPathKey` |
| 运行时输出 `mergeWorktree → "no such worktree: r388-e2e"`；这个缺陷不是单元测试发现的，是跑打包产物的端到端探针用一个真的 git 仓库当源撞出来的；内部设计文档把这类缺陷叫作「列表和动作对『什么存在』各说各话」 | AetherCode 仓 `docs/R388i-list-and-action-disagree.md`、`io.github.maijunsec.aethercode.sdk.WorktreeManager` 的 `mergeWorktree` |
| 会话规格是 `aethercode-sdk` 里的 `SessionSpec` record，四个字段：`sessionId`、`cwd`、`worktree`、`model`；`cwd` 和 `worktree` 互斥，而且互斥是在构造器里强制的 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.SessionSpec` |
| `createSession` 收到 `worktree` 之后按三级顺序解析出路径：先查 daemon 自己的登记表 → 再查 `git worktree list --porcelain` → 都没有就自动建一个；解析出来的路径成为会话的 `cwd` | AetherCode 仓 `io.github.maijunsec.aethercode.protocol.methods.AetherCodeMethods` 的 `createSession`、`resolveWorktreeCwd`，以及 `io.github.maijunsec.aethercode.sdk.SessionManager` 的 `create` |
| 「切目录」不是 `chdir`，实际链路是三段：把路径写进会话状态 → 工具层从会话状态读出当前目录 → shell 工具把它交给 `ProcessBuilder.directory(cwd)`；daemon 本身的工作目录从头到尾没动过 | AetherCode 仓 `io.github.maijunsec.aethercode.sdk.AetherCodeEngine` 的 `setCwd`、`io.github.maijunsec.aethercode.core.scope.SessionPaths` 的 `cwdOf`、`io.github.maijunsec.aethercode.tools.shell.BashTool` |
| 曾经没接上的那条路径：桌面端走的是 `createEngine`，协议层收下了 `worktree` 参数、`SessionSpec` 好好地存着它、面板好好地显示了它，RPC 也好好地返回了 `ok`，只有 `Main.buildEngineForSession` 的 worktree 分支当时是一个空块 | AetherCode 仓 `io.github.maijunsec.aethercode.cli.Main` 的 `buildEngineForSession`、`io.github.maijunsec.aethercode.protocol.methods.AetherCodeMethods` 的 `createEngine` |
| 桌面端 store 随后发起 `createEngine`，把 `selectedWorktree` 塞进 `worktree` 字段、`cwd` 置空 | AetherCode 仓 `aethercode-desktop/src/store/index.ts` 的 `createNewSession` |
| 拿 HEAD 拉一份干净的检出当基准：主工作树 1846 个测试、49 条失败；HEAD 基准树跑同样的 18 个文件，也是 49 条；两个失败集合逐条比对，新增 0 条、消失 0 条 | AetherCode 仓 `docs/R415-the-write-scope-and-the-engine-side-verdict.md` |
| 干净检出里没有构建产物：那一轮的基线树上「产物是新的」这类门禁是红的——因为 worktree 里没有构建输出目录，是检出方式的产物，不是产品的毛病 | AetherCode 仓 `docs/R375-run-control.md` |
| 依赖是怎么复现的：基线树和主工作树共用**同一份 `node_modules`**——拉一份上一版的干净检出，在同一台机器、同一份依赖下跑全量，把失败的名字抓下来逐条对账 | AetherCode 仓 `docs/R375-run-control.md` |

*如果这篇文章对你有用，欢迎在 [GitHub](https://github.com/maijun-sec/maijun-sec.github.io) 上提 issue 讨论。*
