---
layout: article
title: git worktree 实战：给每个 AI Agent 一个独立工作目录
date: 2026-12-01 10:30:00 +0800
tags: [git worktree, 代码隔离, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：一个仓库、几个 AI 同时改代码，最先崩的往往不是模型，而是文件系统。`git worktree` 是 git 自带的答案：同一份对象库，多个独立工作目录，谁也不踩谁。但它的坑比它的功能多——本文先把机制和六个**实测**出来的坑讲清楚，再说清 AI Agent 到底为什么需要它，最后以开源项目 [AetherCode](https://github.com/maijun-sec/AetherCode) 的实现为样本，看一套「建 → 用 → 合 → 删」的完整方案是怎么落地的，以及其中四个真实缺陷各自教会了什么。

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

## 六个实测出来的坑

这一节全是本机跑出来的，错误文案是 git 自己的原话。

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

## AetherCode 的方案

[AetherCode](https://github.com/maijun-sec/AetherCode)（MIT，Java/Maven 多模块）是一个 AI 编码工作台：daemon 跑 JSON-RPC，前端（desktop / TUI）连上来，模型在 daemon 里干活。它的 worktree 支持做得很完整，值得当样本拆。

整体链路是这样的：

```mermaid
graph LR;
    A["addWorktree<br/>建目录 + 建分支"] --> B["createSession<br/>会话 cwd 切进去"]
    B --> C["agent 在这个目录里干活"]
    C --> D["mergeWorktree<br/>回到源仓库合并"]
    D --> E["removeWorktree<br/>删目录 + 删分支"]
```

### 命名与落位

分支名固定加前缀：`aethercode/<name>`。落位则有两个来源，优先级是「显式参数 → 环境变量 → 兜底」：

- `AETHERCODE_WORKTREE_ROOT`：worktree 根目录；
- 兜底是 `java.io.tmpdir` 下的 `aethercode-worktrees`。

源仓库（worktree 挂靠的那个仓库）同样是一条解析链：显式参数 → 每个 manager 的 setter → 环境变量 `AETHERCODE_WORKTREE_SOURCE_REPO` → CLI 参数 `--worktree-source-repo`。

源码里有一处很坦白的自白，值得原样引用（`aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:158-166`）：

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

**注释里写了、环境变量也定义了，但没有任何代码去读它**——于是所有没显式传参的部署全都悄悄降级成了「空目录」，而用户以为自己在用 git 隔离。这条后来被内部编号为 R388 的修复补上了。

### 降级必须显式，不能「看起来像」

上面那个降级是真实存在的设计：拿不到源仓库、`git` 不在 PATH 上、或者那个路径根本不是 git 仓库时，代码会**创建一个空目录**当作 worktree，让会话仍然能跑。

问题在于——**空目录和真 worktree 在早期版本里长得一模一样**：分支是 `null`，源仓库是 `null`。用户看着面板上那一行「一切正常」，实际上一行 git 隔离都没有。

修复的方式不是加更多字段，而是**让结论由服务端直接给**。状态结构体（`WorktreeManager.java:1152-1153`）：

```java
public record WorktreeState(String name, Path path, String branch, String sourceRepo,
                            boolean isolated, String reason) {
```

`isolated` 说这是不是真的 git 隔离，`reason` 说不隔离的具体原因。两个字段**永远存在**，不是「有才代表真」。源码注释把这条讲得很清楚（`:1141-1151`）：

> `branch != null` and `isolated == true` mean the same thing today, but they are separate fields on purpose: the wire contract must not make the client infer the verdict from the presence of an optional field (R383's lesson — the verdict comes from the server, not from the client's own parsing).

翻译成人话：**「有分支」是巧合，「是不是真隔离」是结论**。让客户端从「字段有没有值」去推断结论，等于把判断逻辑复制到每个客户端——两份逻辑迟早会漂移。

前端据此把每一行标成 `git` 或 `plain dir` 两个徽章，降级的那一行还把 `reason` 原样显示出来（`aethercode-desktop/src/components/WorktreePanel.tsx:210-226`）。用户申请了隔离却没拿到，界面直接说清楚原因和补救办法：

> `"<name>" was created as a plain directory, NOT git isolation. ` + reason

协议层则把「能不能做真隔离」做成一个单独的 RPC `worktreeStatus`，返回 `available` 布尔值加 `reason`（`aethercode/aethercode-protocol/src/main/java/org/aethercode/protocol/methods/AetherCodeMethods.java:10066-10083`）。注释同样点明：**探针只写一份**——

> The manager owns the probe — the protocol layer does not re-implement it (two copies of a probe drift).

### 进程调 git 的两个坑

worktree 的逻辑最终都要落到「起一个 git 子进程」上。AetherCode 在这一步踩过两个非常经典的坑，两个都有源码注释记录。

**第一个：stdin 被继承了，会吃掉 RPC 流。**

```java
// R388: detach STDIN. Without it git INHERITS
// the daemon's stdin — which, in the stdio
// daemon, is the JSON-RPC pipe carrying the
// client's requests! A git command that reads
// stdin (or a pager / credential prompt) then
// CONSUMES the RPC stream, corrupting the
// protocol.
```

stdio 模式下 daemon 的标准输入就是 JSON-RPC 的管道。git 子进程如果继承了它，一旦 git 想读 stdin（翻页器、凭据提示、甚至 `worktree add` 的 checkout 阶段），就会把客户端的请求当成自己的输入吃掉——**协议直接损坏**，而且症状是「daemon 好像卡住了」，极难定位。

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
// R388: drain the output CONCURRENTLY with the
// wait. The old code called waitFor() FIRST and
// read the stream AFTER — a textbook pipe-buffer
// deadlock: `git worktree add` prints "Updating
// files: N%" for every file, which overflows
// the 64KB pipe buffer, git blocks on write,
// and waitFor() times out even though git is
// making progress.
```

`git worktree add` 在大仓库上会为每个文件打印一行 `Updating files: N%`，输出量轻松超过 64KB 的管道缓冲区。老代码先 `waitFor()` 再读流——git 写不进去卡住，`waitFor()` 等不到退出，超时。而 git 其实一直在干活，只是进度卡在缓冲区里。**结果是 worktree 停在半初始化的状态，还带着一个写着 `initializing` 的锁文件**——也就是坑五。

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

对应坑二。代码先按正常路径建分支，失败了先问一句「这个分支是不是已经在了」（`WorktreeManager.java:356-367`）：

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

**删除：git 没放手，就不许忘记它。**

老代码是「先从内存表里删掉，再去删目录」。git 删除失败时，**daemon 已经忘了这个 worktree，但 git 还留着它**：列表里没有了（因为 daemon 查的是自己的表），git 那边的登记还在，分支也还在。用户想按名字重试删除都做不到——因为函数会告诉你「没这个东西」。

现在的做法是反过来的（`WorktreeManager.java:464-465`、`:524-535`）：**先查再删，只有 git 真的放手了才从表里移除**。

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

### 合并要保守

worktree 的生命周期如果只有「建」和「删」，那中间缺一环：分支推上去了，worktree 和分支却永远留着。所以要补一个「合回去」的动作。

这一步做得很克制（`WorktreeManager.java:596-600`）：

> The operation is deliberately conservative: it does NOT push, does NOT delete the branch by default, and REFUSES a dirty worktree. A merge that silently discarded uncommitted work would be a data-loss bug in the name of convenience.

具体到三条拒绝规则：

- **worktree 里有未提交改动 → 整个操作拒绝**，不只拒绝删除。理由写得很实在：合并本身是安全的（合的是 commit），但后面删 worktree 会把那些未提交的东西一起销毁。与其悄悄丢，不如整件事不做。
- **目标分支和源分支相同 → 拒绝**。
- **合并冲突 → 拒绝，并回滚**。冲突会让仓库停在 MERGING 状态，用户下一条命令会被 git 拒掉，所以代码在捕获冲突后显式调 `git merge --abort`。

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

`--no-ff` 保留一个合并提交，于是「这个分支是从哪儿合过来的」在历史里看得见。

还有一个容易被忽略的细节：**判断 worktree 干不干净，`git status` 必须在 worktree 自己的目录里跑**，不能在源仓库里跑。源仓库的 `git status` 显示的是源仓库自己那份工作区的状态，跟这个分支所在的 worktree 没关系。代码里专门找到了那个分支对应的 worktree 路径再执行（`WorktreeManager.java:817-829`）：

```java
Path wtPath = findWorktreePath(repo, branch);
if (wtPath == null) return "";
return runGitForOutput(wtPath.toString(), "status", "--porcelain").trim();
```

### 列表与动作必须说同一件事

这是 AetherCode 里最有代表性的一段。

worktree 列表的来源是**两处的并集**：daemon 自己创建的（内部登记表），加上 git 那边知道的（`git worktree list --porcelain`）。第二个来源是故意加的——用户自己用 `git worktree add` 建的 worktree，也应该能在面板里看到并挂上去。

并集就得去重，而这里去重的键不是名字而是**路径**（`AetherCodeMethods.java:10150-10174`）：daemon 自己建的 worktree 同时出现在两张表里，不去重就会显示两遍。麻烦在于两边的路径**不是字符串相等**——git 报的是正斜杠（`D:/work/...`），JVM 手里是反斜杠（`D:\work\...`），而 `toAbsolutePath()` 并不统一分隔符。于是朴素比较会把同一个 worktree 当成两个。

解法是拿归一化后的路径当键：转绝对路径、反斜杠折成正斜杠、转小写（Windows 路径大小写不敏感）、去掉结尾斜杠。

顺带一提，两个前端对这份列表的呈现方式不一样：桌面端每行自带 `Merge` 和 `Remove` 按钮（降级的那行 `Merge` 是禁用的）；TUI 则没有行内按钮，动作走快捷键——`n` 新建、`m` 合并、`d` 删除选中、回车合并选中项，徽章是 `[git]` 和 `[plain dir]`。

但**动作只查了第一处**。于是列表里明明显示着，用户一点「合并」，daemon 回了这么一句：

```
mergeWorktree   → "no such worktree: r388-e2e"
```

**daemon 刚把 worktree 展示给用户，转头就说不认识它。**

这个缺陷不是单元测试发现的——二十多个用例全都通过，因为它们**每个都通过 manager 创建 worktree**，所以 worktree 永远在登记表里。测不到的那一种，恰恰是「存在于 git、但不在登记表里」。最后是跑打包产物的端到端探针，用一个真的 git 仓库当源，才撞出来。

修复方式很直接：动作也走同一个解析函数（`WorktreeManager.java:771-790`）——先查登记表，查不到就去 git 的列表里找，找到就补上解析出来的源仓库：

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

设计文档（`docs/R388i-list-and-action-disagree.md`）把这类缺陷叫作「**列表和动作对『什么存在』各说各话**」：

> the **list** is a claim about what exists, sourced from two places; the **action** resolves from one of them; so the list can promise something the action will refuse. **The user is the one who finds out**, because the gap only opens on the worktrees the manager did not create.

这条对任何「列表 + 动作」型界面都成立：**列表是承诺，动作是兑付，两者必须读同一份数据**。

### 会话怎么绑到 worktree 上

先说契约。会话规格是一个 record，四个字段：`sessionId`、`cwd`、`worktree`、`model`（`aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/SessionSpec.java:66-81`）。

`cwd` 和 `worktree` **互斥**，而且互斥是在 record 的构造器里强制的（`:94-97`）：

```java
// cwd and worktree are mutually exclusive
if (cwd != null && worktree != null) {
    throw new IllegalArgumentException("cwd and worktree are mutually exclusive");
}
```

这个互斥是对的：worktree 本身就是「在哪个目录干活」的答案，再叠一个 `cwd` 就出现了两个互相矛盾的答案。放在构造器里而不是散在各个 RPC 里，意味着**任何入口都绕不过去**。

然后是绑定过程。`createSession` 这条 RPC 收到 `worktree` 之后，按三级顺序解析出路径（`AetherCodeMethods.java:7271-7305`）：先查 daemon 自己的登记表 → 再查 `git worktree list --porcelain` → 都没有就自动建一个。解析出来的路径成为会话的 `cwd`，再调 `engine.setCwd(...)` 让模型看到的是 worktree 里的文件（`:7324-7331`）。

这里的「切目录」不是 `chdir`，也不是给子进程传一个参数就完事。实际链路是三段：

1. `engine.setCwd(path)` 把路径写进会话状态；
2. 工具层从这个状态里读出当前目录；
3. shell 工具把它交给 `ProcessBuilder.directory(cwd)`。

也就是说，**「模型在哪个目录干活」是贯穿到每个工具里的一条路径，不是进程级的工作目录切换**。这条设计让同一个 daemon 里的多个会话可以同时待在不同目录——而 daemon 本身的工作目录从头到尾没动过。

### 但另一条路径没接上

这里有个值得单独说的缺口，因为它正好是上面那条纪律的反面。

**`createSession` 这条 RPC 解析 worktree，`createEngine` 这条不解析。**

桌面端走的是后者。用户在面板里选中一个 worktree，面板底部会显示（`aethercode-desktop/src/components/WorktreePanel.tsx:252-256`）：

> Next new session binds to \<name\>

store 随后发起（`aethercode-desktop/src/store/index.ts:6442-6448`）：

```typescript
const selectedWorktree = get().selectedWorktree;
const r = await rpc.createEngine({
  sessionId: newId,
  cwd: selectedWorktree ? null : cwd,
  worktree: selectedWorktree,
  model: null,
});
```

RPC 侧把 `worktree` 塞进 `SessionSpec`，交给 `SessionManager.create(spec)`，最终落到 daemon 的引擎工厂 `Main.buildEngineForSession(SessionSpec)`。而那个方法里，worktree 分支是**一个空块**（`aethercode/aethercode-cli/src/main/java/org/aethercode/cli/Main.java:894-903`）：

```java
java.nio.file.Path sessionCwd = this.cwd;
if (spec.worktree() != null && !spec.worktree().isBlank()) {
    // the worktree path is conventionally a
    // sub-directory of the daemon's worktree root.
    // sessionCwd stays as this.cwd for now; the
    // git-worktree integration is out of scope for R361.
}
if (spec.cwd() != null && !spec.cwd().isBlank()) {
    sessionCwd = java.nio.file.Paths.get(spec.cwd()).toAbsolutePath().normalize();
}
```

`sessionCwd` 停在 daemon 自己的目录上。上面那段注释自己承认了——「worktree 的接入留给以后的轮次」——但注释是注释，代码是代码：**面板承诺「下一个会话绑到 xxx」，实际绑到的是 daemon 的启动目录**。

而 `SessionSpec.effectiveCwd(defaultCwd)` 这个本该兜底的辅助方法，也只认 `cwd`，不看 `worktree`（`SessionSpec.java:116-119`）。

这类缺口之所以难发现，是因为**每一环单独看都是对的**：协议层收下了 `worktree` 参数，`SessionSpec` 好好地存着它，面板好好地显示了它，RPC 也好好地返回了 `ok`。只有把它们串起来走一遍，才会发现中间那一环是空的。

写下来不是为了挑刺——这个仓库把 worktree 做到了「每一个状态都能自证」的程度，却在**会话绑定**这一环上留了个洞。恰恰说明「每个组件都自洽」不等于「串起来是对的」：**承诺和兑付要分开验。**

## 能直接抄的几条纪律

把上面这些收一收：

1. **worktree 放在仓库外面**，别放在仓库里的隐藏目录。放在仓库内会被 agent 的文件工具当成待改文件，也会让 `git status` 变脏。
2. **一个 agent 一个 worktree、一条分支**。分支名加统一前缀（`aethercode/<name>`），这样清理时能一眼分辨出哪些分支是自己的。
3. **创建要能重试**。`-b` 撞上已存在的分支不是失败，是「去挂上去」；但要先分清「分支已存在」和「真的失败」。
4. **删除要分级**：`remove --force` → `remove -f -f` → 直接删目录。最后一步是兜底，一旦走到这一步就**不要忘记这个 worktree**，让用户能重试。
5. **失败时不要清空状态**。「git 还没放手」和「已经删掉了」是两件事，前者必须还能按名字重试。
6. **合并要保守**：脏 worktree 整个操作拒绝；冲突要 abort；合并从目标分支所在的仓库发起，而不是从 worktree 里发起。
7. **降级必须显式**：能不能做真隔离由服务端给一个明确的布尔值加原因，客户端不许从「字段有没有值」去推断。空目录可以当兜底，但绝不能让它看起来像真隔离。
8. **列表和动作读同一份数据**。这条不限于 worktree——凡是「界面上列出来的」和「按钮能操作的」，都得走同一个解析路径。
9. **承诺和兑付要分开验**。每个组件单独看都自洽（参数收下了、字段存着了、界面显示对了），不等于串起来是对的。**把一条完整链路从用户点下去走到实际生效，中间每一跳都要走一遍。**
10. **子进程的 stdin 一定要切断**，输出一定要并发抽干。前者在 JSON-RPC / stdio 服务里会吃掉协议流，后者会撞上管道缓冲区死锁。

## 小结

1. **`git worktree` 是共享，不是复制。**同一个仓库多个工作目录，共用一份对象库；目录里的 `.git` 是一个指向 `.git/worktrees/<名字>` 的文件。建一个几乎不花钱，也不需要额外同步。
2. **它的坑比它的功能多**，而且都不是罕见路径：同分支不能双检出、`-b` 撞上已有分支会失败（这正是重试的样子）、脏目录不能删、手工删目录会留下 `prunable` 僵尸、locked 要两个 `-f`、合并不能在 worktree 里做。
3. **AI Agent 需要的是三层隔离**：文件、提交、对象库。worktree 一次给全，而且不用为每个 agent 复制一份仓库。
4. **AetherCode 的方案**给出了一套完整生命周期：建（`addWorktree`）→ 用（会话绑定，`cwd` 与 worktree 互斥）→ 合（`mergeWorktree`，保守、拒绝脏 worktree）→ 删（`removeWorktree`，分级重试、失败不遗忘）。
5. **四个真实缺陷各自留下一条纪律**：注释写了但代码没读 ⇒ 降级要显式且带原因；stdin 继承与管道死锁 ⇒ 子进程契约要从源码读；列表与动作各读一处 ⇒ 两者必须读同一份数据；参数一路传到底却没人解析 ⇒ 承诺和兑付要分开验。

> 这套实现里最值得学的，其实不是 worktree 的用法——那部分 git 手册上写着——而是**每一个「看起来正常」的状态是怎么被证伪的**。空目录冒充 worktree、僵尸登记冒充存在、列表冒充承诺、参数冒充生效，这四件事的共同点是：它们都长得像正常，直到有人认真去查。

---

## 附：源码位置索引

本文基于 [maijun-sec/AetherCode](https://github.com/maijun-sec/AetherCode) 的 `master` 分支分析（采样于 commit `6cc1fc4`）。为了让你能回查每条结论，列出关键位置：

| 主题 | 位置 |
| --- | --- |
| worktree 生命周期的总述 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:42-111` |
| 环境变量从未被读取的自白 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:158-166` |
| 源仓库解析链 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:186-189`、`:322-329` |
| 隔离可用性与原因 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:196-230` |
| git 子进程超时（30 秒） | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:151-156` |
| 建 worktree（`-b` 与挂靠两条路径） | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:336-367` |
| 降级为空目录时的原因文案 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:421-430` |
| 删 worktree（先查后删、两级重试） | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:452-536` |
| 判断分支是否存在（`git branch --list`） | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:561-584` |
| 合并的保守策略 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:586-600`、`:681-702` |
| 从源仓库发起合并 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:694-702` |
| 列表与动作不一致的修复 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:741-790` |
| `git status` 必须在 worktree 目录里跑 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:817-829` |
| stdin 切断与并发抽干输出 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:941-1013` |
| worktree 根目录的解析 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:1124-1133` |
| `WorktreeState` 与 `isolated` / `reason` | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/WorktreeManager.java:1135-1182` |
| 协议层注册的 worktree RPC | `aethercode/aethercode-protocol/src/main/java/org/aethercode/protocol/methods/AetherCodeMethods.java:1858-1869` |
| `addWorktree` RPC 的返回值 | `aethercode/aethercode-protocol/src/main/java/org/aethercode/protocol/methods/AetherCodeMethods.java:9976-10014` |
| `worktreeStatus` RPC | `aethercode/aethercode-protocol/src/main/java/org/aethercode/protocol/methods/AetherCodeMethods.java:10060-10084` |
| `listWorktrees` RPC 与路径归一化去重 | `aethercode/aethercode-protocol/src/main/java/org/aethercode/protocol/methods/AetherCodeMethods.java:10135-10197` |
| 会话规格与 `cwd` / `worktree` 互斥 | `aethercode/aethercode-sdk/src/main/java/org/aethercode/sdk/SessionSpec.java:66-98`、`:116-119` |
| 会话绑定 worktree（`createSession` 路径） | `aethercode/aethercode-protocol/src/main/java/org/aethercode/protocol/methods/AetherCodeMethods.java:7244-7331` |
| `createEngine` 路径下 worktree 未被解析 | `aethercode/aethercode-cli/src/main/java/org/aethercode/cli/Main.java:888-903` |
| 桌面端发起 `createEngine` 的地方 | `aethercode-desktop/src/store/index.ts:6435-6448` |
| 桌面端面板的隔离徽章与原因 | `aethercode-desktop/src/components/WorktreePanel.tsx:26-47`、`:210-256` |
| TUI 面板的快捷键与徽章 | `aethercode-tui/src/components/WorktreePanel.tsx:110-143`、`:283-287` |
| 设计文档：列表与动作不一致 | `docs/R388i-list-and-action-disagree.md` |
| 设计文档：判定由服务端给出 | `docs/R383-the-verdict-comes-from-the-daemon.md` |
| 架构文档（worktree 生命周期） | `aethercode/docs/R148-R150-ARCHITECTURE-COMPLETE.md` |

*如果这篇文章对你有用，欢迎在 [GitHub](https://github.com/maijun-sec/maijun-sec.github.io) 上提 issue 讨论。*
