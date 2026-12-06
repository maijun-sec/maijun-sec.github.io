---
layout: article
title: git-ai 源码剖析：AI 代码归属的两层结构——证据、启发式，以及什么时候放弃
date: 2026-11-30 12:00:00 +0800
tags: [代码归属, Git Notes, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：开源项目 git-ai 能回答「这段代码是 AI 写的还是人写的」。但它的答案分两层，而且这两层和 README 讲的不太一样：**证据层靠智能体主动上报，把改动整块归集到具体的归属键上；恢复层确实用了启发式，靠时间窗和提交元数据补洞**。本文基于 v1.7.8 的源码逐层拆开——上报什么、证据不足时怎么猜、猜到什么程度为止、什么时候干脆放弃、归属数据以什么格式存进 Git Notes、历史被改写时它靠什么活下来。

口径先交代一句，免得读错方向：证据层的「行级」指的是**归属键精确到行号区间**，不是逐行判定——整块 hunk 都会归给 AI，所以它给出的 AI 占比是**偏高口径**；恢复层的启发式同样只往上加。会把占比压低的是「未跟踪」——没装扩展、没配合上报的行压根不在分母里。文末附来源表，正文里引用的源码位置都在里面，可以逐条回查。

<!--more-->

## 先把结论说准

git-ai 的 README 里有一句话，位置在 `README.md` 的 FAQs 一节（"How does it work?" 那段）：

> *Git AI does not use AI or heuristics to "detect" AI code — the Agents report exactly which lines they wrote, providing the most accurate, explicit attribution possible.*

这句话**对了一半**。

对的那一半是主干：它确实**没有**任何按代码风格、注释密度、命名习惯去猜「像不像 AI 写的」的逻辑。这类启发式在别处很常见——但在这里不存在。

不对的那一半是「does not use heuristics」这个绝对说法。源码里有一整个模块专门在做启发式**恢复**（`src/authorship/attribution_recovery.rs`，88KB）：当证据不足、某些行还没有归属时，它会用 bash 历史的时间窗、session 事件的时间窗、commit 的作者身份和 trailer 来补。另有几个兜底路径，会把整个 commit 判给某个 agent。

所以准确的说法是**两层结构**：

| 层 | 干什么 | 依据 | 精度 |
| --- | --- | --- | --- |
| 证据层 | 主力 | 智能体主动上报它写了哪些行 | 行级 |
| 恢复层 | 补洞 | 时间窗、提交元数据、身份 | 行级到 commit 级 |

而且这两层之间有明确的优先级和明确的**放弃条件**——这才是这个项目最值得学的地方。

整条链路大致是这样：

```mermaid
graph LR;
    A["智能体改代码"] -->|"hook 触发"| B["git-ai checkpoint"]
    B --> C["适配器解析<br/>定 CheckpointKind"]
    C --> D["工作区账本<br/>按基线 SHA 分目录"]
    D --> E["daemon 发现提交<br/>trace2 事件 + reflog"]
    E --> F["对齐上报与提交<br/>算 accepted"]
    F -.->|"证据不足的行"| R["恢复层<br/>时间窗 / commit 元数据"]
    R -.-> F
    F --> G["写 note<br/>refs/notes/ai"]
    G --> H["push 到远端<br/>GitHub"]
```

## 边界与坑

用之前该知道的限制，先列在这里，后面再逐条展开。

1. **归属依赖智能体配合。** 智能体不调 `checkpoint`，就没有数据。这是设计取舍，不是 bug，但意味着**归属的覆盖率等于智能体的覆盖率**。
2. **「未跟踪」不是「人写的」。** 统计时务必把分母限定在有归属的行上。
3. **已知人类需要 IDE 扩展。** 没有扩展，人手动改过的行只会体现为「AI 写的那行被人改过」，而不是一条独立的 `h_` 记录。
4. **note 内容对有仓库权限的人可见。** 包括模型名、agent 名、以及背后那个人的姓名和邮箱。**完整的 prompt 不进仓库**，留在本地——但如果你打算把归属数据推到公开仓库，那等于公开了「这个仓库的代码主要由哪些模型生成、用什么邮箱提交」这类信息。
5. **AI 占比是偏高口径。** AI 的改动整块归 AI，连纯空白也算；恢复层的启发式也只往上加。只有「未跟踪」那一侧会把占比压低——统计时先看未跟踪占比，再谈 AI 占比。
6. **兜底路径会整块 commit 地误判。** 靠环境变量探测后台 agent 的那条路径，判据是环境不是内容：带着 `CLAUDE_CODE_REMOTE=true`、`HOSTNAME=cursor` 这类变量手工提交代码，那些没有归属的行会被记成 agent 写的，模型名还标成 `unknown`。用它产出的归属前，先确认这个 commit 确实由那个后台 agent 产生。
7. **历史大规模重写不支持**：`git mv`、`filter-branch`、`filter-repo`、`git replace`。
8. **多仓库根目录下，Bash 归属可能失效**：智能体如果一次操作跨多个仓库，而命令的工作目录不在对应仓库里，基于 stat-diff 的那部分就推不出来（README 能力表里标注为 ⚠️）。
9. **旧格式的 `overriden_lines` 字段在实现里恒为 0。** 规范说这个计数器应该在「人改了 AI 的行」时递增（`specs/git_ai_standard_v3.0.0.md` 的 "Prompt Record Object (Legacy)" 一节里 `overriden_lines` 那行），但源码里四个构造点全都写死成 `0`（`src/authorship/authorship_log_serialization.rs` 里四处构造 `PromptRecord` 的地方）。底层有 `LineAttribution.overrode` 字段记录「这行被人覆盖过」（`src/authorship/attribution_tracker.rs` 的 `find_dominant_author_for_line_candidates` 里算 `overrode` 那段），只是**没有写进 note 格式**。所以别指望从 note 里读到这个数。**而且这个字段名本身是笔误**：规范的 E-001 条目写明 `overriden_lines` 在 v3.0.0 里是拼写错误、已经成了事实上的规范名，**到 v4.x 会改名成 `overridden_lines`**——所以读这个字段的程序得记住它迟早会变。

## 证据层：让智能体自己说

### 上报的入口

智能体每写一次代码，就调用一次 `git ai checkpoint`，把这次编辑的信息报上来。麻烦在于各家智能体 hook 传上来的数据格式并不统一——Claude Code、Codex、Cursor、Copilot 各有各的字段名和结构。git-ai 的做法是给每一种智能体各写一套**适配器**，专门负责把该智能体的数据解析成统一的内部事件（源码目录 `src/commands/checkpoint_agent/presets/`，trait 名 `AgentPreset`；上游源码里这套东西叫 `preset`，本文一律叫「适配器」），覆盖 Claude Code、Codex、Cursor、Copilot、OpenCode、Windsurf、Gemini、Droid、Amp、Continue 等十几种。

以 Claude Code 的适配器为例（`src/commands/checkpoint_agent/presets/claude.rs` 里 `ClaudePreset::parse`），它从 hook 的 JSON 数据里取这样几个字段：

| 字段 | 用途 |
| --- | --- |
| `cwd` | 本次编辑发生在哪个目录下 |
| `transcript_path` | 本次会话的对话记录文件路径 |
| `session_id` | 智能体侧的会话标识 |
| `tool_name` | 用了哪个工具（Write / Edit / Bash …） |
| `tool_use_id` | 单次工具调用的标识 |

其中 `transcript_path` 还被用来提取模型名——`crate::streams::model_extraction::extract_model` 直接去读对话记录文件，把当前用的模型抽出来。这解释了为什么归属数据能精确到某个具体模型：**不是猜的，是从智能体的会话文件里读出来的。**

### 关键在于「调用的是哪个适配器」

这是整个证据层最核心的一行逻辑。**一次 checkpoint 是 AI 还是人，不看内容，只看调用它的是哪个适配器**——适配器名记在 `preset_name` 变量里，分支只有两条（`src/commands/checkpoint_agent/orchestrator.rs` 里 `execute_post_file_edit`）：

```rust
let checkpoint_kind = match preset_name {
    "ai_tab" => CheckpointKind::AiTab,
    _ => CheckpointKind::AiAgent,
};
```

适配器解析完，最终落成四种 `CheckpointKind`（`src/authorship/working_log.rs` 的 `CheckpointKind` 枚举）：

```rust
pub enum CheckpointKind {
    Human,
    AiAgent,
    AiTab,
    KnownHuman,
}
```

四个取值分别对应：未跟踪（`Human`，是个哨兵值，后面会看到它写 note 时会被剔除）、编码智能体（`AiAgent`）、IDE 内联补全（`AiTab`）、已知人类（`KnownHuman`）。

判定是不是 AI，只有一个布尔函数（`src/authorship/working_log.rs` 里 `CheckpointKind::is_ai`）：

```rust
pub fn is_ai(self) -> bool {
    matches!(self, CheckpointKind::AiAgent | CheckpointKind::AiTab)
}
```

**没有分数，没有概率，没有权重。**这就是个二值判断。

### 工具要先分类

并不是每次工具调用都值得记账。`src/commands/checkpoint_agent/bash_tool.rs` 的 `ToolClass` 定义了三分类：

```rust
pub enum ToolClass {
    /// A known file-edit tool (Write, Edit, etc.) — handled by existing preset logic.
    FileEdit,
    /// A bash/shell tool — handled by the stat-diff system.
    Bash,
    /// Unrecognized tool — skip checkpoint.
    Skip,
}
```

- **FileEdit**（Write、Edit 等）：智能体明确说「我改了这个文件的这些行」，按工具语义取增量；
- **Bash**：智能体跑了句 `cat > foo.py <<EOF`，从命令本身看不出改了哪些行，只能靠**文件系统状态比对**反推；
- **Skip**：认不出来的工具直接跳过，不硬猜。

### AI 的归属比人更「粗」

有个反直觉但很重要的细节：**AI checkpoint 会把整块 hunk 都算成 AI 的**，哪怕里面有些 token 根本没变。源码注释写得很清楚（`src/authorship/attribution_tracker.rs` 里 `process_changed_hunk` 的 `force_split` 那段注释）：

> 所有新字节归 AI，包括恰好与旧内容相同的 token（如 `)` 或重名的变量）

为什么要这样？因为如果沿用「相同内容继承旧归属」的规则，AI 改写过的代码会继承它原来主人的归属——那显然不对。所以 AI 的改动走 `force_split`，整块重新归给 AI。

配套的还有两条：

- **AI checkpoint 关闭代码移动检测**（`src/authorship/attribution_tracker.rs` 里 `update_attributions_for_checkpoint` 的 Phase 3）。注释：AI 的格式化 / 重构 checkpoint 应当把重写区域归给 AI，而不是保留原来的主人。
- **AI 的纯空白改动也算 AI 的**（`src/authorship/attribution_tracker.rs` 里 `transform_attributions` 处理 AI 删除与 AI 插入的两处分支）。而已知人类则不适用这条规则（同文件 `find_dominant_author_for_line_candidates` 里 `include_ai_whitespace` 的判断）——人敲的格式化操作不会因此被算成 AI 的，但 AI 敲的会。

同一行被多个作者碰过时，**时间戳最新的胜出**（`src/authorship/attribution_tracker.rs` 里 `find_dominant_author_for_line_candidates` 选最新时间戳那段）。

这组规则的统计含义要说清楚：**AI 行数是上界，不是逐行事实。** 一块 hunk 里只要有一行是 AI 动的，整块就都算 AI 的；AI 做的纯空白改动同样算。所以「AI 写了多少行」这个数字天然偏大——它回答的是「哪些行被 AI 碰过」，而不是「哪些行是 AI 敲出来的」。反过来，人敲的行只要落进 AI 改过的那块 hunk，也会被一并记到 AI 那一侧。

### 落在哪

上报的数据不会直接进 git 对象，而是先落到工作区的一份账本里（`src/git/repo_storage.rs` 里 `RepoStorage::for_repo_path` 与 `RepoStorage::ensure_config_directory` 定下的目录结构）：

```text
<git_dir>/ai/
├── working_logs/
│   └── <base_commit_sha>/
│       ├── INITIAL              # 未提交改动的初始归属
│       ├── checkpoints.jsonl    # 每次 checkpoint 的流水
│       └── blobs/<sha256>       # 文件内容快照，文件名即内容哈希
└── logs/
```

用 SHA 做目录名是有讲究的：账本是**相对于某个基线**成立的，一旦提交完成，基线就变了，账本也要跟着搬家。源码里 `rename_working_log`（`src/git/repo_storage.rs` 的 `RepoStorage::rename_working_log`）专门干这件事。

## 恢复层：证据不足时怎么补

前面那条证据层链路是主干。但现实里总有漏掉的情况：智能体没装扩展、装的是系统不认识的 agent、agent 崩了没上报……这些行就变成「无归属」。

git-ai 对这些行不是简单地扔掉，也不是简单地算成人写的，而是走一层**有序的恢复流程**（`src/authorship/attribution_recovery.rs` 的 `recover_attribution`）：

```text
1. recover_bash_mtime            # ① bash 历史时间窗
2. recover_adjacent_edges        # ② 相邻行外推
3. recover_session_event_mtime   # ③ session 事件时间窗
4. recover_commit_metadata       # ④ commit 元数据匹配
5. recover_remaining_as_known_human  # ⑤ 兜底归给人
```

**顺序是有意义的**：越靠前证据越强。① 靠的是 bash 历史里命令执行的时间，③ 靠的是 session 事件的时间，④ 靠的是 commit 里留下的文字痕迹。

### 时间窗：3 秒

两条时间窗路径用的都是 **±3 秒**（`src/authorship/attribution_recovery.rs` 里 `BASH_RECOVERY_WINDOW_NS` 与 `SESSION_EVENT_RECOVERY_WINDOW_NS` 两个常量）：

```rust
const BASH_RECOVERY_WINDOW_NS: u128 = 3_000_000_000;
const BASH_RECOVERY_COARSE_TIMESTAMP_NS: u128 = 1_000_000_000;
pub(crate) const SESSION_EVENT_RECOVERY_WINDOW_NS: u128 = 3_000_000_000;
```

（中间那个 `BASH_RECOVERY_COARSE_TIMESTAMP_NS` 是 1 秒的粗粒度时间戳，跟这条 ±3 秒的窗口不是一回事，列出来是为了让这段引用保持源码原样。）

含义是：如果某个 bash 命令的执行时间和某次文件修改的时间差在 3 秒内，就认为这次修改可能是那条命令造成的。

但时间窗是弱证据，所以候选还要**分级**（`src/authorship/attribution_recovery.rs` 的 `BashCandidateTier` 枚举）：

```rust
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum BashCandidateTier {
    ExistingCommitSession,
    WorkdirAncestor,
    CwdAncestor,
    TimeOnly,
}
```

分级由同文件的 `BashCandidateTier::score` 给出：`ExistingCommitSession` 0、`WorkdirAncestor` 1、`CwdAncestor` 2、`TimeOnly` 3。分数越小越靠前，只有时间对得上、别的都对不上的候选，排在最后一级。

session 事件那条路径更严格：**只有仓库地址完全相等这一级被接受**。设计文档 `docs/session-event-attribution-recovery-plan.md` 的「Solver: Session Event Mtime Recovery」一节写明了理由：

> Time-only evidence is not strong enough because unrelated active agent sessions can have nearby event timestamps.

也就是说，光靠「时间差不多」不能作为归属依据，还得确认是同一个仓库。

### commit 元数据：文字里的痕迹

还有一路是靠 commit 自己的信息（`src/authorship/attribution_recovery.rs` 的 `detect_commit_metadata_agents`）：

- **trailer 探测**（同文件 `detect_commit_metadata_agents` 里那几段）：找 `claude-session:`、`codex-session:`、`cursor-session:` 这类 trailer，以及 `Co-authored-by:`；
- **身份标记匹配**（同文件 `detect_agent_from_identity` 与 `contains_identity_marker`）：commit 的 author 身份串里是否含有某个工具的标记词。匹配要求标记词前后是非字母数字边界，避免误命中。

匹配上之后，这个 commit 里**所有还没归属的行**都归给检测出的 agent，metadata 里记 `"solver": "commit_metadata"`。

### 兜底：无 hook 的后台 agent

还有一条更激进的路径（`src/authorship/background_agent.rs`）。它靠**环境变量和文件系统特征**判断当前跑在什么 agent 里（同文件的 `detect` 函数）：

| 特征 | 判定 |
| --- | --- |
| `CLAUDE_CODE_REMOTE=true` | `claude-web` |
| `HOSTNAME=cursor` 且 `CURSOR_AGENT=1` | `cursor-agent` |
| 任意 `CLOUD_AGENT_*` 前缀 | `cloud-agent` |
| `CODEX_INTERNAL_ORIGINATOR_OVERRIDE=codex_web_agent` | `codex-cloud`（会话 id 取自 `CODEX_THREAD_ID`） |
| `GIT_AI_CLOUD_AGENT=1` | `git-ai-cloud-agent` |
| `/opt/.devin/devin_id` 存在 | `devin` |

如果判定出的是源码里的 `NoHooks` 分支（`claude-web` 和 `cursor-agent` 走的是 `WithHooks` 分支，不触发这一步），`fill_unattributed_lines`（`src/authorship/background_agent.rs` 的同名函数）会把该 commit 里**所有无归属的行**全部归给它，模型名标成 `unknown`。

这条路径的判据是**环境**，不是代码内容。代价是它**整块 commit 地误判**：只要你带着这些环境变量手工提交过代码，那些没有归属的行就会被记成「agent 写的」，模型名还标成 `unknown`。换个说法——它的适用条件是「这个 commit 确实由那个后台 agent 产生」；这个条件一旦不成立，它给的就不是「依据比较弱的证据」，而是**方向相反的强证据**。

### 什么时候放弃

恢复层最重要的一条纪律是**什么时候不猜**。源码里有一处注释写得极好（`src/authorship/attribution_recovery.rs` 的 `recover_attribution` 里讲 fail-closed 那段）：

> 宁可把它们留成未归属；**丢失归属是可以接受的，编造归属不行**。

数据库打不开、查询出错的时候，正确的输出是「留空」，不是「归给人」。

兜底归给人也有门槛（`src/authorship/attribution_recovery.rs` 的 `should_recover_remaining_as_known_human`）：只有**在这个 commit 里完全没有已落地的 AI 归属**时，才把剩下的行归给人。理由很实在——如果这个 commit 明明有 AI 参与过，剩下的行大概率也是 AI 的，只是没抓到证据。

还有一处防误判的规则值得单独提（`src/daemon/checkpoint.rs` 的 `KNOWN_HUMAN_MIN_SECS_AFTER_AI` 常量，以及 `execute_resolved_checkpoint` 里那段拒绝逻辑）：**AI checkpoint 之后 1 秒内到达的「已知人类」编辑，直接丢弃**。

```rust
const KNOWN_HUMAN_MIN_SECS_AFTER_AI: u64 = 1;
```

注释解释得很清楚：这些多半是 IDE 在 AI 写完文件后自动触发的保存事件，不是人的真实敲击。这条规则防的是「AI 写完 → IDE 保存 → 扩展报了个 known human → 归属被抢走」这个很常见的误判链条。

## 「AI 还是人」其实是三态

这是全文最想强调的一点，也是最容易读错的地方。

`CheckpointKind` 四个取值里，`Human` 这个哨兵值在写 note 的时候会被**直接剔除**（`src/authorship/virtual_attribution.rs` 的 `build_attestations_from_attributions` 里跳过 `Human` 那几行）：

```rust
if line_attr.author_id == CheckpointKind::Human.to_str() {
    continue;
}
```

所以最终落到 note 里的，只有三类东西：

| 状态 | 归属键前缀 | 含义 |
| --- | --- | --- |
| AI 生成 | `s_`（新）或裸 hex（旧） | 智能体上报过，且对齐后确认进了提交 |
| 已知人类 | `h_` | IDE 扩展**观测到人手动编辑**过的行 |
| 未跟踪 | 无 | 没有任何归属记录，**来源未知** |

第三种状态最容易被误读：

> **「未跟踪」不等于「人写的」。**

一份仓库如果压根没装智能体扩展、或者代码是在装之前写的，那所有行都处于「未跟踪」状态。它既不是 AI，也不是已知的人类——它只是**没有证据**。

这个区分在统计上直接落地了。`src/authorship/stats.rs` 的 `CommitStats` 结构体里，human / unknown / AI 三个归属计数并列，其中 `unknown_additions` 的算法是（同文件的 `stats_from_authorship_log` 收尾处）：

```rust
// Unknown additions: lines with no attestation at all (not AI-accepted, not KnownHuman)
commit_stats.unknown_additions = git_diff_added_lines
    .saturating_sub(commit_stats.ai_accepted)
    .saturating_sub(known_human_accepted);
```

终端进度条也分三段显示（`src/authorship/stats.rs` 的 `write_stats_to_terminal` 里画 bar 那几行）：`█` 是已知人类、`░` 是 AI、`·` 是未跟踪，而且未跟踪占比不到 1% 时那一段根本不显示。

把「没证据」默认当成「人写的」，在统计上会**低估** AI 占比；而证据层整块归集、恢复层又只往上加的机制，会**抬高** AI 占比。两个方向的偏差同时存在，所以拿到一个仓库的「AI 占比」要先问两件事：未跟踪那一段占多少，以及 AI 那一段是在「整块归集」的口径下统计的还是在逐行记录的口径下统计的。在合规上，把「无法追溯」默认当成「已确认合规」，是把风险洗白——这两种误判都不是显示问题，是结论问题。

### 「已知人类」的证据来自 IDE 扩展

`h_` 前缀的记录不是从 git 历史里猜的。`src/commands/checkpoint_agent/presets/known_human.rs`（也就是上面说的「已知人类」适配器）解析的是 IDE 扩展上报的数据：`editor` / `editor_version` / `extension_version`、`cwd`、`edited_filepaths`、`dirty_files`。

也就是说，**「这行是人敲的」是需要装扩展、并且扩展确实观测到编辑才能拿到的强证据**，不是默认假设。规范里对应的一句话是（`specs/git_ai_standard_v3.0.0.md` 的 1.2.4 Metadata Section 一节里「Human Record Object」那段）：known human attribution represents lines that were explicitly observed being typed by a human in an IDE with the git-ai extension installed。

### 三个哈希

归属键的设计很克制——定长十六进制前缀加哈希，**键本身不带明文**（元数据段另有一份人类身份记录，见后文）：

| 键 | 构造方式 | 稳定性 |
| --- | --- | --- |
| 会话 ID `s_<14 hex>` | `"s_" + SHA256("<tool>:<conversation_id>")[0..14]` | 同一会话的所有 checkpoint 相同 |
| 追踪 ID `t_<14 hex>` | `"t_" + 14 位随机十六进制 | 每次 checkpoint 调用都不同 |
| 人类哈希 `h_<14 hex>` | `"h_" + SHA256("<author_identity>")[0..14]` | 同一提交者身份恒定 |

会话 ID 用「工具名 + 会话 ID」做哈希输入，保证跨工具不会撞；追踪 ID 每次调用都换新，用来区分同一个会话里的不同批次。人类哈希的输入是 git 提交者身份串（例如 `Alice Smith <alice@example.com>`），所以同一个人在任何仓库里都是同一个键。

## 身份兜底：按提交者推断

还有一条性质完全不同的路径，值得单独说。

有些 AI 工具**自己就是提交者**——它们以独立的 bot 账号直接提交代码。这类 commit 的作者身份本身就是证据。`src/authorship/agent_detection.rs` 里维护了两张映射表：

```rust
const AGENT_EMAIL_MAPPINGS: &[(&str, &str)] = &[
    ("cursoragent@cursor.com", "cursor-agent"),
    ("+copilot@users.noreply.github.com", "github-copilot-agent"),
    (
        "+devin-ai-integration[bot]@users.noreply.github.com",
        "devin",
    ),
    ("noreply@anthropic.com", "claude-web"),
    ("noreply@openai.com", "codex-cloud"),
    ("roomote@roocode.com", "roo-background"),
];
```

匹配规则有两条（`src/authorship/agent_detection.rs` 的 `match_email_to_agent`）：

- **精确匹配**——邮箱全等；
- **后缀匹配**——GitHub 的 noreply 邮箱形如 `198982749+Copilot@users.noreply.github.com`，前面那串数字是用户 ID、会变，所以对以 `+` 开头的模式只比后缀。

匹配上之后，`simulate_agent_authorship`（`src/authorship/agent_detection.rs` 的同名函数）会**模拟**出一条归属记录（函数名就叫 simulate）：整个 commit 的所有行都算这个工具写的，模型名标成 `unknown`，会话 ID 直接用 commit SHA。

注意这条路径的性质：**它判断的是「这个提交是谁做的」，不是「这段代码像不像 AI 写的」。**依据是账号身份这个客观事实，代价是精度从行级退化到 commit 级，模型信息也丢了。

把这三条路径放在一起，「怎么识别 AI 写的还是人写的」的完整答案就是：

| 路径 | 依据 | 精度 | 性质 |
| --- | --- | --- | --- |
| 显式上报 | agent 说它写了哪些行 | 行级 | 证据 |
| 恢复层 | 时间窗 / commit 元数据 / 环境特征 | 行级到 commit 级 | 启发式 |
| 身份兜底 | 提交者是已知的 agent 账号 | commit 级 | 证据 |

第三条本质上也属于证据层——它凭的是客观的账号身份，不含任何猜测；单列出来，是因为它的精度只到 commit 级，代价是模型信息也丢了。

**没有任何一条是靠代码风格去猜的。**

## 数据落在哪：Git Notes

### 为什么不改 commit

最直觉的做法是把「这行是 AI 写的」写进 commit message 或者代码注释。但两个都不行：前者无法表达行级归属，后者污染源码且在代码移动后立刻失效。

git-ai 的选择是 **Git Notes**——一种附着在任意 Git 对象上的旁路元数据，写它不改变被附着对象的 SHA。

存放位置被规范强制约束（`specs/git_ai_standard_v3.0.0.md` 的 1.1 节「Attaching Git Notes to Commits」下的「Notes Reference」小节）：

```text
- Authorship logs MUST be stored under the `refs/notes/ai` namespace
- Implementations MUST NOT use the default `refs/notes/commits` namespace to avoid conflicts with other tools
- Each commit SHA MAY have at most one authorship log attached
```

用 `refs/notes/ai` 而不是默认的 `refs/notes/commits`，是为了不和别的工具抢同一个命名空间——这是把 notes 当成**公共基础设施**来用的自觉。源码里的常量在 `src/git/refs.rs` 顶部（`AI_AUTHORSHIP_FULL_REF`、`AI_AUTHORSHIP_FORK_TRACKING_REF`、`AI_AUTHORSHIP_PUSH_REFSPEC`）：

```rust
pub const AI_AUTHORSHIP_FULL_REF: &str = "refs/notes/ai";
pub const AI_AUTHORSHIP_FORK_TRACKING_REF: &str = "refs/notes/ai-remote/fork";
pub const AI_AUTHORSHIP_PUSH_REFSPEC: &str = "refs/notes/ai:refs/notes/ai";
```

### 一条 note 长什么样

note 的正文由两段组成，中间用一行 `---` 分隔（`specs/git_ai_standard_v3.0.0.md` 的 1.2 节「Log Format」）：

1. **归属段（Attestation Section）**：按文件列出「哪些行属于哪个键」；
2. **元数据段（Metadata Section）**：一个 JSON 对象，存会话记录、人类记录、版本信息。

下面是标准文档里的完整示例（`specs/git_ai_standard_v3.0.0.md` 的 1.2.5 节「Complete Example (Sessions Format)」），原样照抄：

```text
src/main.rs
  s_c9883b05a2487d::t_9f8e7d6c5b4a32 1-10,15-20
  s_c9883b05a2487d::t_a1b2c3d4e5f678 25,30-35
  h_31dce776f88375 42-50
src/lib.rs
  s_e7f2a90b31cc48::t_deadbeef012345 1-50
---
{
  "schema_version": "authorship/3.0.0",
  "git_ai_version": "1.4.5",
  "base_commit_sha": "7734793b756b3921c88db5375a8c156e9532447b",
  "prompts": {},
  "humans": {
    "h_31dce776f88375": {
      "author": "Developer <dev@example.com>"
    }
  },
  "sessions": {
    "s_c9883b05a2487d": {
      "agent_id": {
        "tool": "cursor",
        "id": "6ef2299e-a67f-432b-aa80-3d2fb4d28999",
        "model": "claude-sonnet-4-5-20250514"
      },
      "human_author": "dev@example.com"
    },
    "s_e7f2a90b31cc48": {
      "agent_id": {
        "tool": "claude",
        "id": "conv_abc123def456",
        "model": "claude-sonnet-4-5-20250514"
      },
      "human_author": "dev@example.com",
      "custom_attributes": {
        "team": "backend"
      }
    }
  }
}
```

这个格式有几个值得琢磨的细节：

- **分隔线是格式的一部分，不是排版。** 规范明确要求 `---` 独占一行、前面后面没有空白（`specs/git_ai_standard_v3.0.0.md` 的 1.2.2 节「Overall Structure」里那句 "The divider `---` MUST appear on its own line"）。这样做是为了让读取器可以**只读前半段**：`git ai blame` 要在几毫秒内给出行级作者，完全不需要加载会话和 prompt 的元数据。先按分隔线切一下，再决定要不要读后半段，是很典型的「按访问模式设计格式」。
- **行号是 1 起始的**，闭区间，且推荐连续行写成区间（`1-10` 而不是 `1,2,3,...,10`）。
- **键的前缀决定去哪张表里查**：`s_` 查 `sessions`，`h_` 查 `humans`，裸 hex 查 `prompts`。三种格式可以在同一条 note 里混用，这是从旧版本升级时的过渡设计。
- **文件名带空格要加引号**：`"src/my file.rs"`。这是从「按分隔符切文件」的解析器里学到的教训——不引号包裹就切不开。

还有两点「字段不存在」本身也是信息：

- **note 里没有「自己属于哪个 commit」的字段**——commit SHA 就是 git notes 的 key，它隐含在 notes 树的路径里，冗余存一份反而有不一致的风险。（元数据段里的 `base_commit_sha` 指父提交，不是它自己。）
- **note 里没有时间戳**——`AuthorshipMetadata` 及其子结构都没有时间字段（`src/authorship/authorship_log_serialization.rs` 的 `AuthorshipMetadata` 结构体定义）。时间只存在于**本地**的 `checkpoints.jsonl` 里（`src/authorship/working_log.rs` 的 `Checkpoint` 结构体定义）。

也就是说，推到远端的那份数据是**关于代码的静态事实**，不含时间维度。想做时间序列分析，得靠本地数据或者托管服务。

### 规范和实现差了一处

规范 `2.5` 节（`specs/git_ai_standard_v3.0.0.md` 的 2.5「Stash / Pop」）要求 stash 的归属写进另一个命名空间 `refs/notes/ai-stash`——stash 记录挂在 stash commit 的 SHA 上，和普通 commit 混在同一个命名空间里会串。

但在 v1.7.8 的 `src/` 目录里，`refs/notes/ai-stash` 这个 **ref 全名一次都没出现过**（字面串零命中）；只有规范本身（`specs/git_ai_standard_v3.0.0.md` 的 2.5 节里「Stash Push / Save」那段）和测试文件里还留着它——测试里那几处只是描述旧行为的注释。实际实现把 stash 归属存成 `<git-dir>/ai/stashes_v2/<stash-sha>/`——一个工作区账本形态的目录（`src/authorship/rewrite_stash.rs` 里 `stashes_v2_dir` / `stash_entry_dir` 那几个函数）。

这是读开源项目源码时值得留意的一类现象：**规范写的是「应该怎样」，实现可能只走到一半**。规范是给其他实现者看的契约，而这份参考实现自己未必已经完全对齐。判断一个行为到底是什么，得看代码，不能只看规范。

### note 是怎么写进去的

一个实现细节：写 note 用的不是 `git notes add`，而是 `git fast-import` 直接构造 notes 树（`src/git/refs.rs` 的 `notes_add_batch`）。源码注释解释了原因——`git notes add` 在小树上会产生扁平条目，和 fanout 目录混用会让 `git notes merge` 出问题。git-ai 自己按两字符 fanout 组织路径（`src/git/refs.rs` 的 `write_note_path`），保证树形结构一致。

这个细节看着琐碎，但它解释了为什么 note 的写入不依赖任何 git 配置，也不会因为用户的 `core.notesRef` 设置而跑偏。

## 三分钟自己看一眼

上面讲的全是机制。想确认它在自己仓库里到底是什么行为，装上、跑两条命令看一眼就够了。

**先装上。** 安装脚本就是后面 CI 那节里用的那一个：

```bash
curl -fsSL https://usegitai.com/install.sh | bash
```

装完把 `~/.git-ai/bin` 加进 PATH（`install.sh` 里设的 `INSTALL_DIR` 就是它）。

**看别人仓库里已有的 note。** 在一个已经被 git-ai 记录过的仓库里：

```bash
git log --show-notes="ai"
```

每个 commit 后面会挂着一段 note：先是归属段（文件名 + 行号区间 + 归属键），然后是单独一行的 `---`，再是 JSON 元数据。这段 note 就是「这个 commit 的行归属」本身——它是普通的 git 对象，clone 下来就在，不需要额外的工具。

**看单个文件的行归属。**

```bash
git ai blame <path/to/file>
```

输出里每一行都会带上归属标注：AI 写的行、已知人类写的行，以及**没有任何证据覆盖的行**。第三类最值得看——它既不等于「人写的」，也不等于「AI 写的」，只是没有证据。

> 这几条命令的输出具体长什么样，取决于仓库里装了什么、agent 配没配；上面说的是「你会看到哪几类信息」，不是逐字的输出。真跑一遍比看文档快。

## 怎么进 GitHub

推送用的是最朴素的办法——一条 refspec（`src/git/sync_authorship.rs` 的 `build_authorship_push_args`）：

```rust
args.push("push".to_string());
args.push("--quiet".to_string());
args.push("--no-recurse-submodules".to_string());
args.push("--no-verify".to_string());
args.push("--no-signed".to_string());
args.push(remote_name.to_string());
args.push(AI_AUTHORSHIP_PUSH_REFSPEC.to_string());
```

也就是 git-ai 实际拼出来的那条命令（`-c core.hooksPath=/dev/null` 是关掉 git hook 用的，Windows 上源码里那一支是 `core.hooksPath=NUL`）：

```bash
git -c core.hooksPath=/dev/null push --quiet --no-recurse-submodules --no-verify --no-signed <remote> refs/notes/ai:refs/notes/ai
```

**没有用 REST API，没有写 PR comment，没有建 check run。**归属数据以普通的 Git 对象形式躺在远端仓库的一个特殊 ref 下，用任何 Git 客户端都能读——README 的 FAQs 一节（"How does it work?"）给的就是这条命令：

```bash
git log --show-notes="ai"
```

这个选择带来几个直接的好处：

- 远端可以正常 clone、fetch、mirror，**不需要 git-ai 也能拿到数据**——任何实现了这份标准（`specs/git_ai_standard_v3.0.0.md` 开篇那段说这是开放标准）的工具都能读；
- 不依赖任何一家的私有 API，GitHub、GitLab、自建 Gitea 都能用；
- 访问控制沿用仓库本身的权限模型，不需要额外一套。

### 推送不是一次直推

`git push` 之前还有一步。实际流程是**先 fetch、合并、再 push**（`src/git/sync_authorship.rs` 的 `push_authorship_notes` 与 `fetch_and_merge_tracking_notes`）：

```bash
git -c core.hooksPath=/dev/null fetch --no-tags --recurse-submodules=no --no-write-fetch-head --no-write-commit-graph --no-auto-maintenance <remote> +refs/notes/ai:refs/notes/ai-remote/<remote>
git -c core.hooksPath=/dev/null push --quiet --no-recurse-submodules --no-verify --no-signed <remote> refs/notes/ai:refs/notes/ai
```

中间那个 `refs/notes/ai-remote/<remote>` 是专门用来存远端副本的 tracking ref。合并用的是 `-s ours` 策略，失败时降级重试；**push 不带 force**，要求 fast-forward，非 fast-forward 时最多重试三轮。

这个设计解决的是多人和协作场景下的一个真实问题：两个人各自在本地产生了 note，直接推会互相覆盖。先把远端的拉下来合并，再推自己的，才不会丢数据。

对 fork 的 PR，CI 里还有额外处理：先探测 fork 上有没有 notes ref（`git ls-remote <fork> refs/notes/ai`），有就 fetch 进 `refs/notes/ai-remote/fork`，然后**只把这个 PR 涉及的那几个 commit 的 note 拷进 `refs/notes/ai`**（`src/ci/ci_context.rs` 的 `import_fork_notes_for_commits`）。为什么不能整包合并，源码注释说得很清楚（`src/git/refs.rs` 的 `copy_missing_notes_for_commits_from_ref` 上面那段文档注释）：

> 这刻意不做整体合并。源 ref 里可能含有来自 fork 的**不可信 note**，所以调用方必须精确指定哪些 commit 的 note 才允许进入本地的归属 ref。

### 还有一条不走 GitHub 的路

上面说的是默认模式。但 git-ai 还有第二种存储后端，这个后端**和 GitHub 没关系**。

配置里有个 `NotesBackendKind` 枚举（`src/config.rs` 顶部），两个取值：

| 后端 | note 落在哪 | 能推到 GitHub 吗 |
| --- | --- | --- |
| `GitNotes`（默认） | `refs/notes/ai`，是 git 对象 | ✅ 走上面那条 refspec |
| `Http` | `~/.git-ai/internal/notes-db` + 远端服务 | ❌ 推送被显式短路（`src/git/sync_authorship.rs` 的 `push_authorship_notes` 开头那段） |

**选了 Http 后端，note 就不再进 git 仓库，也就不再进 GitHub。**它先落到本地的一个 SQLite 队列里（`synced=0`），daemon 每三秒把一批 flush 到服务端，走的是 `POST /worker/notes/upload`；反向拉取是 `GET /worker/notes/?commits=<sha1,sha2,...>`（`src/api/notes.rs`）。客户端只是把 note 原文整段上传，服务端怎么存、是否解析，这个 OSS 仓库里看不到。

什么时候会切到 Http 后端？规则在 `src/config.rs` 的 `build_config` 里（`default_kind` 那几行）：**配了 API key 且没有显式指定后端时，默认切到 Http**。也就是说，登录使用托管服务之后，归属数据就走托管服务了——只有保持本地模式，数据才会随 git push 进入 GitHub。

另外，仓库里还带了一个 `git-ai notes migrate` 命令（`src/commands/notes_migrate.rs`），可以把已有的 `refs/notes/ai` 全量上传到 Http 后端，做模式迁移。

> 这两条路的取舍很清楚：**要数据跟着仓库走、跟着 clone 走、要任何工具都能读，就用 Git Notes；要服务端托管和跨仓库聚合，就用 Http 后端。**鱼与熊掌不可兼得——HTTP 后端的数据不在 git 里，clone 仓库是拿不到的。

### 隐私的边界

代价也很直白：**note 的内容对所有有仓库读权限的人可见**。仓库自己写的隐私说明（`data-privacy.md` 的 "Data written to your git repository" 一节）把这点列得很清楚——模型、agent、哪些行是 AI 生成的、以及背后那个人的 git 身份（姓名和邮箱），全都进仓库。而**完整的 prompt 不会进仓库**，它留在开发者本地的 SQLite 里（`data-privacy.md` 的 "Local-only data" 一节）。这个切分是合理的：元数据进版本库（大家都能看，本来也没什么秘密），内容不进（那是私人的）。

不过这份隐私说明和实现之间还有一处出入：`data-privacy.md` 那节列的「Model, agent, and accepted-rate percentages」说写进 notes 的内容包含「accepted-rate percentages」，但当前的 session 格式（也就是 `s_` 开头的键）里，`SessionRecord` 结构体（`src/authorship/authorship_log.rs` 的 `SessionRecord` 定义）**没有任何统计字段**——`accepted_lines`、`overriden_lines` 这些只存在于旧格式的 `PromptRecord` 里。所以新生成的 note 并不带接受率数据。

## 历史被改写时，归属怎么活下来

这是整个系统里最难的部分。它的规范（`docs/rewrite-ops-spec.md`）开头先立了四条**第一性原理不变量**，这四条比任何具体实现都更值得读：

> **I1 — 证据规则。** 一行代码只有在两种情况下才有归属：checkpoint 证据，或者已有的归属记录通过**不可变的 git 对象数据**连到了新位置。**不允许**基于相似度、时间戳、或者「大概是同一行」的推断。
>
> **I2 — 守恒规则。** 如果一行内容在改写后**由 git 自己的 tree diff 判定为未变**，它的归属跟着它走（包括跨文件重命名）。如果 git 的 diff 说这块变了，旧归属就地丢弃——新内容需要新证据。
>
> **I3 — 不可变规则。** 改写决策的每个输入，在决策时刻都必须不可变：commit SHA、tree SHA、blob 内容、note、持久化的账本快照、以及由命令确切拥有的 ref 变更。**活的工作区**只有在 checkpoint 处理内部、在 checkpoint 那一刻才是合法输入；git 退出后才跑的 daemon 副作用，绝不能去读工作区并把它当成刚才那条命令的状态。
>
> **I4 — Fail-closed 规则。** 当 I1–I3 需要的事实拿不到时（比如延迟执行的改写无法确定精确的前后 tip），正确的输出是**不迁移**——**归属有缺口是可以接受的，错误归属不行**。

这四条读完，很多设计就自解释了。比如 I3 里那句「这条规则杀死了历史上的 mtime 保护快照和活工作区 stash 恢复竞态」——这是被真实 bug 逼出来的约束，不是预防性编程。

### 核心算法：九步迁移

把一组「源 commit → 目标 commit」的映射搬过去，流程是固定的（`docs/rewrite-ops-spec.md` 的 "Core note-shift algorithm" 一节）：

1. 批量读所有源和目标的 note；
2. 把每个唯一的 commit SHA 一次性解析成 tree SHA（一次 `git rev-parse`）；
3. 对所有 tree 对跑**一次** `git diff-tree --stdin -p -U0 -M -r`；
4. 解析每个 pair 的 hunk 和重命名；
5. 算出「保留段」（所有 hunk 之外的区域）和累计行号偏移；
6. 把落在保留段里的归属区间做行号位移；**与任何 hunk 重叠的区间直接丢弃**（I2）；
7. 与目标已有的 note 合并（冲突解决可能已经写过归属），按 `(文件路径, 哈希)` 去重并合并区间；
8. 把 `base_commit_sha` 更新成目标 commit；
9. 批量写回目标 note。

有个性能约定挺有意思（`docs/rewrite-ops-spec.md` 的 "Core note-shift algorithm" 一节里 "Performance contract" 那段）：**每批改写启动的 git 子进程数量是 O(1)，不是 O(commit 数) 也不是 O(文件数)**。与历史规模成正比的工作被塞进单次 git 调用内部（`diff-tree --stdin`、`range-diff`、`rev-list`、`log --stdin` + `patch-id --stable`）——这是 git 本身能给的性能下限。

还有个**明知故犯的局限**，规范里写得很坦率（同一节里 "Known, intentional limitation" 那段）：

> 算法是行级的。hunk 内部被重写的内容会丢掉旧归属，哪怕人会说「这还是同一行，只是改了措辞」。模糊匹配是 I1 禁止的启发式层。

另外一处是刻意的收紧（同一文档 "Non-fast-forward" 一节里那段 "Note (intentional, not a regression)"）：冲突区内容变了又没有对应的解决 checkpoint 时，**故意留成无归属**。规范里说明了理由——老行为会按位置把旧归属映射到改写后的行上，那违反了 I1 和 I2，所以被移除了。

### 各操作的处理方式

| 操作 | 归属怎么处理 |
| --- | --- |
| `rebase`（1:1） | 逐个复制到新 SHA，行号不变（内容没变） |
| `rebase`（调序） | 行号按新顺序重算 |
| `rebase`（squash） | 多个 commit 的会话记录合并，行号按最终文件状态算；同一行被不同会话改过时，**最后一个会话胜出** |
| `rebase`（拆分） | 原归属按行拆分到各个新 commit，每个 commit 只带自己 diff 里出现的行 |
| `cherry-pick` | 复制到新 SHA，行号按新位置重算；用 `patch-id --stable` 配对源和目标 |
| `merge --squash` | 归属从已提交的 note **迁到工作区账本**，下次提交时自然带上 |
| `reset --soft/--mixed` | 同上，迁到工作区账本 |
| `reset --hard` | 工作区账本清空，但**已提交的 note 不删** |
| `stash` | 账本存进 `<git-dir>/ai/stashes_v2/`，pop 出来时再迁回工作区 |
| `commit --amend` | 原 note + 工作区账本合并后写到新 SHA；原 note 删除 |
| `merge`（产生 merge commit） | merge commit 只记**冲突解决**产生的那部分 |

「迁到工作区账本」这个概念是整套设计里最巧的一笔。它解决的是这样一类问题：`merge --squash` 之后代码还**没有提交**，归属数据既不在任何一个 commit 上（因为还没 commit），也不该丢。git-ai 给它找了个去处——工作区账本，等下一次提交时自然被吸收进去。

### 不支持的场景

README 的能力表里明确列了几个「不支持」：

| 操作 | 状态 | 原因 |
| --- | --- | --- |
| `git mv` | ❌ | 重命名还没被跟踪，归属不会跟着文件走 |
| `git filter-branch` / `git filter-repo` | ❌ | 批量历史重写不跟踪 |
| `git replace` | ❌ | 对象替换不跟踪 |

前三条都是「历史被大规模重写」的场景，本质上和 rebase 一样要重算归属，但实现难度高得多。git-ai 选择先不支持，这是合理的取舍。

## GitHub 上还差一环：CI

上面说的所有归属保住逻辑，都发生在**本地**。但在 GitHub 上，合并 PR 时还有一道坎：

- **Squash and Merge**：把 N 个 PR commit 压成 1 个新 commit，SHA 全变；
- **Rebase and Merge**：把 PR commit 重新 base 到主干，每个 commit 的 SHA 都变。

这两种合并方式都会让 PR 里积累的归属归零。git-ai 的解法是让 CI 在合并后补算一次。

源码里带的 GitHub Actions 模板在 `src/ci/workflow_templates/github.yaml`，完整内容不长：

```yaml
name: Git AI

on:
  pull_request:
    types: [closed, synchronize]

jobs:
  git-ai:
    if: github.event.pull_request.merged == true || github.event.action == 'synchronize'
    runs-on: ubuntu-latest
    permissions:
      contents: write

    steps:
      - name: Install git-ai
        run: |
          curl -fsSL https://usegitai.com/install.sh | bash
          echo "$HOME/.git-ai/bin" >> $GITHUB_PATH
      - name: Run git-ai
        id: run-git-ai
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          git config --global user.name "github-actions[bot]"
          git config --global user.email "github-actions[bot]@users.noreply.github.com"
          git-ai ci github run
```

几个点：

- 触发条件是 **PR closed 且已合并**，或者 **PR 内容更新**（`synchronize`）；
- 权限只申请了 `contents: write`——**够用来推 notes，不够用来动代码**。这是最小权限的正确写法；
- 用 `GITHUB_TOKEN` 鉴权，且它只用于**克隆认证**（`src/ci/github.rs` 的 `get_github_ci_context` 里 `authenticate_clone_url` 那几行）；
- 提交者身份被设成 `github-actions[bot]`，所以 CI 补算出来的归属不会污染任何人的 git 身份。

GitLab 有对应的实现（`src/ci/gitlab.rs`），走的是 `PRIVATE-TOKEN` / `JOB-TOKEN`。

## 几个值得抄的工程决策

抛开功能不谈，这个项目里有几个设计选择我觉得可以直接搬到别的场景。

### 一、分层，并且每层都写清「什么时候不猜」

最值得学的不是「它用了启发式」，而是**它把启发式的边界写死了**：时间窗是 3 秒、候选分四个等级、session 事件要求仓库地址完全相等、兜底归人有前提条件、数据库不可用就留空。

**「证据不足时留空，而不是猜一个」**——这条纪律在归属系统里和在分析引擎里是同一条。留空是可观测的、可统计的（「未跟踪 8%」是一个可以拿去做决策的数字）；猜出来的归属不可观测，一旦错了，你连它错在哪都不知道。

### 二、把「不确定」显式建模成一种状态

「未跟踪」是三态模型里的第三态，它的存在让「AI 占比」这个数字有了确定的含义——**在有归属的行里，AI 占多少**，而不是「整个仓库里 AI 写了几行」。后者在装了扩展的老仓库上会严重偏低，在没装扩展的仓库上会直接是 0。反方向也要留个心眼：整块 hunk 归 AI 的归集规则，又会把 AI 那一侧抬高。所以「AI 占比」是两个方向的偏差叠在一起的净值，不是逐行事实。

### 三、用旁路元数据换掉侵入式标注

不改 commit、不改源码、不加注释，代价是「归属不在文件里」，换来的是零侵入、零污染、commit 照常可用。**能挂在对象外面就不要挂在里面。**

### 四、连分隔线都是格式契约

`---` 这一行不只是排版，它是**读取策略的一部分**。热路径只读前半段，冷路径才读后半段。格式设计时先问「谁会读哪一段」，比先问「长什么样」更有用。

### 五、不拦截 git，就不要装 git hook

README 强调「不依赖 git hook」（`README.md` 的 "Our Choices" 一节里 "No performance overhead" 那条），就 git hook 而言**属实**：源码里搜不到任何 `pre-commit` / `post-commit` 的安装逻辑，core hooks 功能已经下线，`src/commands/git_hook_handlers.rs` 的文件头写明这个模块现在只剩下三样残留：检测 hook 风格的二进制调用（`is_git_hook_binary_name`）、`remove_repo_hooks` 命令（让用户清理旧符号链接），以及**解析旧的 hooks path 并给子 git 进程设 `ENV_SKIP_MANAGED_HOOKS`**——最后这一项是过渡期的兜底，不是安装逻辑。

那 commit 是怎么被发现的？靠 **daemon**。git-ai 会写一条**全局** git 配置 `trace2.eventTarget` 指向 daemon 的 socket（`src/commands/install_hooks.rs` 的 `configure_daemon_trace2`），daemon 解析 trace2 事件流，识别出 `CommitCreated`（`src/daemon/analyzers/history.rs` 的 `HistoryAnalyzer::analyze` 里那段）；同时 daemon 还跟踪 git 的 reflog 来感知 ref 移动（`src/daemon/ref_cursor.rs`）。

> 这里有三点值得记下来：
>
> 1. README 自己有点自相矛盾——`README.md` 的 "Do I have to set up agent hooks?" 一节又说「Git AI manages the agent hooks」。准确的说法是：**不用 git hook，但确实要装 agent hook**（写进各智能体的配置文件，Claude Code 那边是 `~/.claude/settings.json`，见 `src/mdm/agents/claude_code.rs` 的 `ClaudeCodeInstaller::settings_path`；安装器接口在 `src/mdm/hook_installer.rs` 的 `HookInstaller` trait）。智能体不配合，整套机制就没有输入。
> 2. `trace2.eventTarget` 写的是**全局** git 配置，影响该用户**所有仓库的所有 git 调用**。README 只说「No per-repo setup」，没提这个全局副作用。
> 3. 二进制里确实保留了一个 git 代理分支（`src/main.rs` 的 `main` 末尾那行 `handle_git` 调用，当二进制以 `git` 这个名字被调用时透明转发）。不过官方安装脚本只把它装成 `~/.git-ai/bin/git-ai`（`install.sh` 里设 `INSTALL_DIR` 那几行），并不替换 `git`，所以日常路径仍是 daemon。

## 小结

1. **git-ai 的答案分两层。** 证据层靠智能体主动上报，做到行级精确；恢复层确实用了启发式（3 秒时间窗、commit 元数据匹配、环境特征探测），用来给证据不足的行补洞。**没有任何一层是靠代码风格猜的。**
2. **判定的核心是「调用的是哪个适配器」**，不是内容分析。`CheckpointKind` 四个取值，`is_ai()` 一个布尔，**没有置信度、没有权重**。
3. **状态是三态不是两态**：AI、已知人类、未跟踪。**未跟踪意味着没有证据，不等于人写的。** 统计里的分母必须是「有归属的行」。
4. **存储用 Git Notes，落在 `refs/notes/ai`**，正文是「归属段 + `---` + JSON 元数据」两段式；分隔线是格式契约，热路径只读前半段。
5. **进 GitHub 靠一条 refspec**：`git push <remote> refs/notes/ai:refs/notes/ai`。不用私有 API，别的工具按同一份开放标准也能读。但注意配了 API key 后会切到 Http 后端，那条路**不进 GitHub**。
6. **历史改写靠四条不变量**：证据规则、守恒规则、不可变规则、fail-closed。核心是 I1 和 I4——**不允许相似度推断，事实不足就不迁移**。
7. **GitHub 上的合并会毁掉归属**，得靠 CI 补算——模板在 `src/ci/workflow_templates/github.yaml`，只申请 `contents: write` 一个权限。
8. **规范和实现会不一致，文档和源码也会不一致。** 这篇文章里最值得记住的也许不是技术细节，而是：**读开源项目必须读代码，不能只读 README。**

---

## 本文引用的来源

本文基于 [git-ai-project/git-ai](https://github.com/git-ai-project/git-ai) 的 `main` 分支分析，核对于 `a08484dd`（2026-12-03），`Cargo.toml` 版本 `1.7.8`。为了让每条结论都能回查，正文里引用到的源码位置都在下面：

| 结论 | 出处 |
| --- | --- |
| 不做风格检测的声明 | `README.md` 的 FAQs 一节（"How does it work?" 那段） |
| 适配器（上游叫 preset）的目录与 trait | `src/commands/checkpoint_agent/presets/`、`AgentPreset` |
| checkpoint 适配器与 `CheckpointKind` 的对应 | `src/commands/checkpoint_agent/orchestrator.rs` 的 `execute_post_file_edit` |
| `CheckpointKind` 四值与 `is_ai()` | `src/authorship/working_log.rs` 的 `CheckpointKind`、`CheckpointKind::is_ai` |
| 本地流水条目（只存本地的那份） | `src/authorship/working_log.rs` 的 `Checkpoint` |
| Claude Code 上报适配器 | `src/commands/checkpoint_agent/presets/claude.rs` 的 `ClaudePreset::parse` |
| 模型名从会话文件里抽取 | `crate::streams::model_extraction::extract_model` |
| 「已知人类」适配器（IDE 扩展上报的数据） | `src/commands/checkpoint_agent/presets/known_human.rs` 的 `KnownHumanPreset::parse` |
| 工具三分类 | `src/commands/checkpoint_agent/bash_tool.rs` 的 `ToolClass` |
| AI 整块归属（force_split） | `src/authorship/attribution_tracker.rs` 的 `process_changed_hunk` |
| AI 关闭移动检测 | `src/authorship/attribution_tracker.rs` 的 `update_attributions_for_checkpoint` |
| AI 的删除 / 插入分支（含纯空白） | `src/authorship/attribution_tracker.rs` 的 `transform_attributions` |
| 同一行最新时间戳胜出、已知人类不含 AI 空白 | `src/authorship/attribution_tracker.rs` 的 `find_dominant_author_for_line_candidates` |
| `overrode`（人覆盖 AI） | `src/authorship/attribution_tracker.rs` 的 `find_dominant_author_for_line_candidates`（`LineAttribution::overrode`） |
| 恢复层求解器顺序 | `src/authorship/attribution_recovery.rs` 的 `recover_attribution` |
| 3 秒时间窗常量 | `src/authorship/attribution_recovery.rs` 的 `BASH_RECOVERY_WINDOW_NS`、`SESSION_EVENT_RECOVERY_WINDOW_NS` |
| 粗粒度时间戳常量（与上面的窗口不是一回事） | `src/authorship/attribution_recovery.rs` 的 `BASH_RECOVERY_COARSE_TIMESTAMP_NS` |
| bash 候选分级与打分 | `src/authorship/attribution_recovery.rs` 的 `BashCandidateTier`、`BashCandidateTier::score` |
| session 事件路径要求仓库地址完全相等 | `docs/session-event-attribution-recovery-plan.md` 的 "Solver: Session Event Mtime Recovery" 一节 |
| fail-closed（宁可留空不编造） | `src/authorship/attribution_recovery.rs` 的 `recover_attribution`（fail-closed 注释） |
| commit 元数据 marker 匹配 | `src/authorship/attribution_recovery.rs` 的 `detect_commit_metadata_agents`、`detect_agent_from_identity`、`contains_identity_marker` |
| 兜底归给人的门槛 | `src/authorship/attribution_recovery.rs` 的 `should_recover_remaining_as_known_human` |
| 后台 agent 环境探测 | `src/authorship/background_agent.rs` 的 `detect` |
| 无 hook 时把整块 commit 归给它 | `src/authorship/background_agent.rs` 的 `fill_unattributed_lines` |
| agent 账号邮箱 / 用户名映射 | `src/authorship/agent_detection.rs` 的 `AGENT_EMAIL_MAPPINGS`、`AGENT_USERNAME_MAPPINGS`、`match_email_to_agent` |
| 整 commit 归属的模拟 | `src/authorship/agent_detection.rs` 的 `simulate_agent_authorship` |
| KnownHuman 1 秒排斥 | `src/daemon/checkpoint.rs` 的 `KNOWN_HUMAN_MIN_SECS_AFTER_AI`、`execute_resolved_checkpoint` |
| `human` 哨兵在写 note 时被剔除 | `src/authorship/virtual_attribution.rs` 的 `build_attestations_from_attributions` |
| 统计里的三个归属计数（含 unknown） | `src/authorship/stats.rs` 的 `CommitStats`、`stats_from_authorship_log` |
| 终端进度条的三段显示 | `src/authorship/stats.rs` 的 `write_stats_to_terminal` |
| Git Notes 命名空间与推送 refspec | `src/git/refs.rs` 的 `AI_AUTHORSHIP_FULL_REF`、`AI_AUTHORSHIP_FORK_TRACKING_REF`、`AI_AUTHORSHIP_PUSH_REFSPEC` |
| 用 `git fast-import` 写 notes 树 | `src/git/refs.rs` 的 `notes_add_batch`、`write_note_path` |
| 推送前的 fetch-merge 流程 | `src/git/sync_authorship.rs` 的 `push_authorship_notes`、`fetch_and_merge_tracking_notes` |
| 推送命令的构造 | `src/git/sync_authorship.rs` 的 `build_authorship_push_args` |
| 两种 notes 后端的选择规则 | `src/config.rs` 的 `NotesBackendKind`、`build_config` |
| HTTP 后端的上传 / 拉取协议 | `src/api/notes.rs` 的 `upload_notes`、`read_notes` |
| 工作区账本的磁盘布局 | `src/git/repo_storage.rs` 的 `RepoStorage`、`PersistedWorkingLog` |
| 账本按基线 SHA 改名 | `src/git/repo_storage.rs` 的 `RepoStorage::rename_working_log` |
| stash 归属的实际落点 | `src/authorship/rewrite_stash.rs` 的 `stashes_v2_dir`、`stash_entry_dir` |
| 三种归属记录的结构体定义 | `src/authorship/authorship_log.rs` 的 `HumanRecord`、`PromptRecord`、`SessionRecord` |
| note 元数据段的结构定义（没有时间字段） | `src/authorship/authorship_log_serialization.rs` 的 `AuthorshipMetadata` |
| 旧计数器的构造点（`overriden_lines` 恒为 0） | `src/authorship/authorship_log_serialization.rs` 里构造 `PromptRecord` 的四处 |
| 改写操作的四条不变量 | `docs/rewrite-ops-spec.md` 的 Invariants (first principles) 一节 |
| 核心 note-shift 九步算法 | `docs/rewrite-ops-spec.md` 的 Core note-shift algorithm 一节 |
| 行级算法的固有局限 | `docs/rewrite-ops-spec.md` 的 Core note-shift algorithm 一节（Known, intentional limitation 段） |
| trace2 事件接入 daemon | `src/commands/install_hooks.rs` 的 `configure_daemon_trace2` |
| daemon 识别提交事件 | `src/daemon/analyzers/history.rs` 的 `HistoryAnalyzer::analyze` |
| daemon 跟踪 reflog | `src/daemon/ref_cursor.rs` 的 `RefCursor` |
| core hooks 已下线 | `src/commands/git_hook_handlers.rs` 的文件头注释、`src/main.rs` 的 `main` 里 `is_git_hook_binary_name` 那段 |
| GitHub CI 工作流模板 | `src/ci/workflow_templates/github.yaml` 的 `git-ai` job |
| GitHub CI 的克隆鉴权 | `src/ci/github.rs` 的 `get_github_ci_context` |
| GitLab CI 的实现 | `src/ci/gitlab.rs` |
| fork PR 的 note 处理 | `src/ci/ci_context.rs` 的 `import_fork_notes_for_commits`、`src/git/refs.rs` 的 `copy_missing_notes_for_commits_from_ref` |
| 智能体扩展的安装路径与安装器接口 | `src/mdm/agents/claude_code.rs` 的 `ClaudeCodeInstaller::settings_path`、`src/mdm/hook_installer.rs` 的 `HookInstaller` |
| 官方安装脚本的安装目录 | `install.sh` 里设 `INSTALL_DIR` 那几行 |
| notes 模式迁移命令 | `src/commands/notes_migrate.rs` |
| 隐私边界说明 | `data-privacy.md` |
| 开放标准全文 | `specs/git_ai_standard_v3.0.0.md` |

---

*如果这篇文章对你有用，欢迎在 [GitHub](https://github.com/maijun-sec/maijun-sec.github.io) 上提 issue 讨论。*
