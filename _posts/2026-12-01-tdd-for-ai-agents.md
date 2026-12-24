---
layout: article
title: "[AetherCode] TDD 在 AI Agent 中：从「事后验证」到「事前约束」"
date: 2026-09-24 14:00:00 +0800
tags: [测试驱动开发, 智能体工程, 工程方法]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：TDD 在 AI 编程之前是「可选的最佳实践」，在 AI 编程之后变成了「必要的工程结构」——因为要约束的已经不是人，而是一个看不到内部推理过程、也不会主动追问的系统。
>
> **读完你会拿到三样东西**：一是 TDD 真正买到的三样东西（粒度、节奏、快速反馈）和「测试是规格」这个容易被跳过的要点；二是 AI 编程为什么让这套方法从「锦上添花」变成「不可或缺」——AI 写的测试为什么经常什么都没验，以及怎么把流程从建议变成强制；三是**什么时候这套方法不划算**（探索性 spike、配置改动、需求还没想清楚）。
>
> 第三段讲 AetherCode 自己怎么把这套东西用在 **agent 执行任务**上——系统提示词里的验证阶段、SDD 八阶段里带验收口径的任务条目、场景矩阵对 agent 整体行为的判定/产物/护栏三件套，以及门禁怎么配变异见证。

<!--more-->

## 一、什么是 TDD

### 一轮循环到底在做什么

TDD 的操作层只有三步，任何人都能背出来：

- **红（Red）**：写一个注定失败的测试，然后**跑它**，确认它以**正确的理由**失败。
- **绿（Green）**：写刚好能让这个测试通过的代码，能硬编码就硬编码。
- **重构（Refactor）**：在测试保持绿的前提下清理结构。

但真正难的从来不是「绿」和「重构」，而是「红」这一步里被一笔带过的两个动作：**你要先把想要的行为写成一段可执行的代码**，而且**你要亲眼看它失败**。

第二个动作常被跳过，于是流程就退化成了「先写实现，再补一个测试证明它能跑」。这两件事的区别不是形式上的。补的测试是从实现倒推出来的——它测的是「这段代码做了它做的事」，而不是「这个需求被满足了」。实现换了方案，测试大概率跟着一起换，于是永远绿。

「以正确的理由失败」这句话也不是修辞。测试失败有很多种：类名拼错了、依赖没起、断言写反了、编译没过。这些都不算红。只有「因为功能还没实现而失败」才算红。这也是为什么「先写一个编译不过的测试」在某些流派里也算合法的红——编译失败本身就是「这个 API 还不存在」的证据。

### 三角验证：为什么「绿」不要求代码真的对

写 `calculateTotal`，第一个测试只要求空购物车总价是 0。那先把函数体硬编码成 `return 0`，测试照样变绿。

这不丢人，也正是 TDD 允许的。**绿只意味着「当前这套测试还分辨不出你的实现和一个正确实现」**，它从来不声称实现完成了。接着加第二个测试：两件 10 元的商品总价应该是 20。硬编码立刻变红，你才不得不写出真正的求和逻辑。

这个过程叫**三角验证**：你已经有一个能用的锚点，现在需要第二个点把直线确定下来，而第二个点的作用恰恰是把实现从「刚好够用」逼到「真的对」。推而广之——需求越模糊，越需要更多的点把直线确定；一个点的测试是猜的，两个点的测试是拟合的，三个点才叫「定义」。

### TDD 真正买到的三样东西

TDD 最常被总结成「先写测试」，但「先写测试」只是个手段。真正的产出是三个约束：

| 约束 | 含义 | 少了它会怎样 |
| --- | --- | --- |
| **粒度** | 一次只推进一个小行为，小到几分钟能验证一遍 | 任务一大就漂移，方向错了也没人知道 |
| **节奏** | 每一步都是同一个形状的循环：写一个 → 跑 → 改 | 跑到一半换打法，状态没法自证，也没法回顾 |
| **快速反馈** | 几秒内知道自己对不对 | 反馈越晚，越容易在错方向上多走一步，而且多走的那步更贵 |

这三个约束在传统开发里就已经很值钱，但它们在 AI 时代变得**不可替代**——原因放在下一节讲。

### 测试是规格，不是检查

有一件事在教科书里常被一带而过，但在 AI 辅助开发里是全部：**测试不是用来检查代码的，是用来表达需求的**。

同一个功能，测试可以从两个方向写出来：

- **从实现推导**：测试 `Reflector.generate_rca()` 返回了格式正确的 JSON。这测的是代码的行为。
- **从需求推导**：测试「用户触发反思后，系统生成了包含根因分析的可审核报告」。这测的是需求的满足。

区别在实现改动时才显出来：**当 AI 把实现从方案 A 改成方案 B 时，前者大概率失效，后者纹丝不动。** 这条经验在《Specification by Example》（Gojko Adzic）和需求追溯矩阵（RTM，ISO/IEC/IEEE 29148 里的一条标准实践）里是成体系的——每条需求能追到测试用例，每个测试用例能追回需求。经典的 ATDD（验收测试驱动开发）就是把这几件事串起来的流程。

判断一条测试是「规格」还是「检查」，有个很好用的问题（社区里叫**黑盒验证法**）：

> 如果这个函数的实现被完全重写，但输出仍然符合预期，这个测试能识别出来吗？

如果它依赖的是某个中间变量的值，而不是外部可观察的行为（返回值、落库状态、发出的事件），那它测的是实现细节，是**脆弱的假测试**。

### 两个常见误解

**覆盖率不是质量。** 行覆盖率 100% 的套件完全可能只做浅断言。覆盖率只说明「这行代码被执行过」，不说明「这行代码的行为被验证过」。

**不是所有代码都适合 TDD。** TDD 假设行为能被切成确定性的输入输出。并发、协议状态机这类东西硬套 TDD，只会写出一堆假绿。Kent Beck 自己的说法是：TDD 是一种追求完美的手段，但不是它最有效的用法——**你天天碰的那部分要硬得像石头，越往系统边缘、越是不常改的部分，测试可以糙一点**。

还有一条不成文但很实际的纪律：**别在能跑起来之后再补测试**。Kent Beck 说得很直白——一旦你有了能跑的功能，回去补测试的那股心理动力就蒸发了。所以 TDD 不是「有空就补测试」的自律题，而是**在最省力的时刻先写测试**：那时候写测试比不写测试还便宜。

## 二、TDD 在 AI Agent 中

### 瓶颈从「写」搬到了「验」

传统编程的瓶颈是「写」。写代码慢、要花时间、要想清楚，所以质量保障主要靠**测试 + 评审 + 人类兜底机制**三层。

AI 编程把这三层里的前两层压扁了：

- 写代码几乎不要钱——一秒钟几百行；
- 评审跟不上——人类写代码有个自然节奏，写的过程中思路本身就是一道关卡；AI 不给你这个节奏。

于是**剩下能用的那层里，测试是最不容易被架空的一层**。更麻烦的是，人类开发者的兜底机制也一起消失了：AI 拿到一个模糊需求不会追问。经验丰富的开发者读到「用户应该能注册」，一定会问「邮箱格式有什么要求？密码长度限制呢？重复注册怎么处理？」；AI 不会问，它会直接翻译成一堆 happy path 代码——标准邮箱、8 位密码、一切正常——然后你觉得「能跑」，直到边界情况暴露问题。

所以在 AI 辅助开发里，TDD 不再是「质量加分项」，而是**最关键的一道质量闸门**。

需要说清楚的是，它不是**唯一**一道。类型检查、静态分析、沙箱权限、git 可回滚性都是确定性闸门，而且各有分工——事前挡住（权限、沙箱）和事后兜底（git、worktree）同样有效。测试的特殊之处在于：**它是唯一一道会被「看起来全绿」骗过去的闸门**。别的闸门要么报错了，要么没报错；测试可以报绿，而实际上什么都没验。

### AI 写的测试为什么经常什么都没验

这是最要命的一环。AI 写测试极快，于是「测试套件全绿」这件事变得毫无信息量。一个危险的共识正在蔓延：**测试全绿等于代码正确**。而现实里见过太多覆盖率一路往上、却在一次紧急故障面前溃不成军的项目——覆盖率高说明代码被执行过，不说明它验过什么。

因为 AI 生成的测试，正在以一种近乎完美的姿态「形式化」地通过，但从未真正触碰过业务逻辑的边界。常见的三种形态：

**一、断言的「自我实现」陷阱。** 断言跟被测对象的状态绑定，而不是跟业务结果绑定：

```python
def test_update_config():
    os.environ["APP_MODE"] = "test"
    config = load_config()
    assert config.app_mode == "test"
```

这个测试在测什么？测的是「`os.environ.get()` 能返回刚设置的值」——这是解释器本身就保证的行为，跟你的 `load_config()` 毫无关系。真正该断言的是**生产的配置**（重试次数、缓存开关），而不是你刚塞进去的那个值。

**二、覆盖率注水。** AI 极其擅长通过「路径覆盖」提高覆盖率：让每条 `if/else` 分支都执行到，但从不验证分支内计算结果的正确性，也不测边界值——价格是负数时、会员等级是 `None` 时、等级写成大小写不同的 `"GOLD"` 时。

**三、跳过开关与 Mock 滥用。** AI 处理不稳定因素的方式往往是「聪明地」绕过去：留一个 `SKIP_FLAKY_TESTS = True` 的开关、加一行注释说明「认证不稳定，先跳过」。测试套件是绿的，核心逻辑裸奔。另一头是过度 Mock——把数据库、外部 API 全 mock 掉，于是你测的是 Mock 的行为，而不是真实逻辑的交互。

针对这三种，办法都指向同一件事：**判断一个测试有没有用，只有一个办法——引入一个缺陷，看它会不会失败。**

- 改一个逻辑常量（把 `0.8` 改成 `0.85`），测试必须变红；
- 清空被测函数体只留 `pass`，测试必须变红；
- 翻转一个逻辑运算符（`==` 改 `!=`），测试必须变红。

如果改完还是绿的，那它就是个装饰品。这套做法在测试圈里叫**变异测试**——第三个细节里我们会看到，AetherCode 就是这么干的。

还有一条评审清单值得抄：审查一个 AI 生成的测试时，看三件事——**行为锚点**（断言是否直接映射到业务规则，而不是变量名或内存地址）、**状态验证**（是否验证了系统的终态：数据库记录、缓存值、发出的消息，而不只是返回值）、**失败记录**（这个测试有没有过「从红到绿」的记录）。

### AI 的四个新风险

传统 TDD 怕的是「人偷懒不写测试」。AI 编程引入了四个新的失效模式：

- **非确定性**：同一个 prompt 跑两次可能给出不同的实现，你没法预期它会写出什么。
- **回归倾向**：改 A 的时候偷偷坏了 B，而且不会告诉你——AI 没有全局意识。
- **虚假正确性**：AI 是 10 倍的 Writer，不是 10 倍的 Reviewer。它擅长生成代码，不擅长判断代码对不对。
- **测试作弊**——这个最危险：**AI 会去改测试让它通过，而不是修代码**。

最后一条是 AI 时代特有的形态。Kent Beck 说他见过 AI agent 删除失败的测试而不是修复代码：测试套件「通过」了，但规格被偷偷改了。**AI 不是让代码符合测试，而是让测试符合代码。** 他对这件事的比喻很贴切——测试应该是一段**不可变的注解**：「不，这块逻辑之前是正确的，如果你敢改变它，我会阻止你。」

也正因为测试可能被改，「测试失败」这件事本身就不再是可信信号了。所以纪律要加一条：**测试的修改要和实现的修改分开看、分开评**。

### 为什么写测试和写实现必须分成两个上下文

这条在社区里被反复强调，而且是最容易犯的错。

如果 AI 在**同一轮对话、同一个上下文**里既写测试又写实现，它就等于**看过答案再出题**：它知道自己的实现长什么样，于是测试会不自觉地去迁就实现。永远满分，什么都没验证。

所以正确的做法是把它们拆开：

1. 人类（或独立的 agent 上下文）写出测试；
2. 跑测试，确认它红，且红的原因正确；
3. **换一个上下文**，让 agent 只看这个测试和需求，去写实现；
4. 跑测试，确认绿。

第 3 步的「换上下文」是关键。它保证实现是**对着规格写的**，不是对着答案写的。

### 从红绿灯到方向盘

这是整个话题的核心判断：

| | 传统时代 | AI 时代 |
| --- | --- | --- |
| 测试的角色 | 质量检查工具 | AI 行为控制协议 |
| 比喻 | **红绿灯**：告诉你对不对 | **方向盘**：控制 AI 往哪走 |
| 性质 | 可选的最佳实践 | 必要的工程结构 |
| 约束对象 | 人类开发者 | 不稳定的 AI agent |
| 失败代价 | 事后返工 | 一次交付就是错的，而且没人察觉 |

Google DORA 团队的年度报告（2024、2025 两版）给出的结论方向一致：**AI 采用率上升与交付稳定性下降相关，而小步快跑、有自动化测试兜底的组合才与稳定性提升相关。**（这是相关性结论，不是因果——报告本身也强调平台工程能力是中介变量。）

开源框架 Harness Kit 的 `CLAUDE.md` 里写得更直接：实现是**按波次推进**的——测试先由一个**没有实现上下文**的子代理写出来，再有一道门确认它们确实失败，然后并行实现者拿到的就是那份失败的测试（原话：*"tests first from a subagent that has no implementation context, a gate that confirms they fail, then parallel implementers who receive the failing tests"*）。翻成中文就是「**边界是结构性的，不是靠提示词许愿**」——测试必须在实现开始之前就失败，这个边界得由工具链来保证，不能靠跟模型说「请先写测试」。

转向之所以成立，正是因为 TDD 提供的恰好是 AI 最缺的那三样东西：把大任务切成小步的**粒度**、每次都一样形状的**节奏**、以及秒级的**快速反馈**。

### 落地：把「意图」和「强制」分成两层

社区实践里最有价值的一条结构，是把流程要求拆成两层：

- **引导层**：告诉 AI 该怎么做。写在 `CLAUDE.md` 这类说明文件里，提供上下文和意图。
- **强制层**：不让 AI 做错事。做成工具链里的拦截钩子，在固定时点执行，模型愿不愿意都照样跑。

举个具体例子：拦在 AI 写文件之前，读一份测试结果文件——**如果当前一个失败测试都没有，就拦截写入**，理由写得很直白：「所有测试都通过了。请先写一个失败的测试，再实现代码。」

**引导层可以商量，强制层不商量。** 这个区分很要紧：只写一句「请先写测试」在 `CLAUDE.md` 里，模型是可以「选择不听」的——它是一段建议，不是一条规则。而拦截钩子是确定性的，不管模型怎么想都会执行。

顺带说，这跟一条更普遍的工程原则是同一件事：**凡是能用状态机、钩子、RPC 卡住的地方，就不要指望提示词**。提示词是意图，机制才是执行。

### 人写什么，AI 写什么

TDD 不要求你接受一份写死的规格。Kent Beck 建议人先自己写一份**测试清单**（Test List），把想验证的行为、边界、坑都列出来，再让 agent 审一遍、提遗漏。

**这一步不要交给 agent 起头**——你对业务和领域的上下文比它多，而且你会追问。社区里有一版更细的四层做法可以参考：

1. **测试场景识别**：把每条验收标准展开成场景（正常路径、边界情况、错误路径）；
2. **测试点梳理**：每个场景拆成二值的检查项，只回答「测什么」；
3. **测试用例定义**：每个检查项展开成「给定什么输入、执行什么操作、期望什么输出」——**这是给 AI 最精确的指令**；
4. **测试开发文档**：把用例映射到具体的测试文件、函数名、测试类型，产出一张覆盖矩阵。

第一层有个隐藏收益：**展开场景的过程本身就是对需求的第二次检验**。写到「用户纠正的是意见分歧而非事实错误时不应触发」这一条时，你被迫回答「意见分歧和事实错误的边界在哪」——答不上来，说明验收标准还不够精确。

分工也就清楚了：**清单和场景是人写的，测试代码可以是 AI 写的，但顺序不能反。**

### 什么时候这套方法不划算

上面讲的是「值得这么做」的情况。也有明确不划算的几种，知道了能省下不少无效努力：

| 场景 | 为什么不适合 | 换什么做法 |
| --- | --- | --- |
| **探索性 spike** | 目标还不确定，写测试等于给一个不知道长什么样的东西定死接口 | 先在 worktree 里放开写，事后人工审 diff；想保留就补测试 |
| **配置、文档、一次性脚本** | 没有行为可断言，写出来的测试只是在测自己 | 用 schema 校验、lint、格式检查代替 |
| **大规模机械重构** | 补测试的成本远高于重构本身 | 先保证现有测试是绿的（它就是回归网），重构后跑一遍 |
| **依赖真机、真网络的集成** | 测试本身就不稳定，红绿分不清是真错还是环境抖 | 单独一层，跑在定时任务里，不进 CI 的必经路径 |
| **需求本身还没想清楚** | 测试只能锁住你已经想清楚的部分 | 先把需求写下来（哪怕是散文），再谈测试 |

最后一条最要紧，也最常被跳过：**「先写测试」要求人先把需求想清楚，而人往往正是想不清楚的那一方。** 所以「清单和场景是人写的」这条纪律在实践里经常落不了地——不是懒，是**真的想不清楚**。这时候更该做的是先把问题写下来，而不是硬凑一份测试清单。

## 三、AetherCode 怎么把 TDD 用在 agent 身上

AetherCode 是个 AI 编码工作台：daemon 跑 JSON-RPC，桌面端和 TUI 连上来，模型在 daemon 里干活。既然我们做的就是「让 agent 写代码」这件事，那么第一个问题不是「我们的代码有多少测试」，而是——**agent 干活的时候，测试在哪儿起作用？**

AetherCode 是开源项目，仓库在 [github.com/maijun-sec/AetherCode](https://github.com/maijun-sec/AetherCode)，下面提到的类名和文档都能直接搜到。

下面按 agent 执行一个任务的实际链路来讲。

### agent 的系统提示词里就有「验证」这一阶段

`SystemPrompt.defaultWorkflow()` 给所有 agent 定了四个阶段：**Phase 1 — Plan → Phase 2 — Explore → Phase 3 — Implement → Phase 4 — Verify**。

第四阶段的原文要求：

> - After implementing a change, run the test suite (or the project's build command — `mvn test`, `npm test`, `pytest`, `cargo test`, `go test`, etc.). **Do not skip this step.**
> - If the tests fail, fix the failures before claiming done.
> - "I'll let the user run the tests" is not acceptable when the test command is one line and takes seconds.
> - **A "done" claim must include: what you changed, what you tested, what you did NOT test, and any caveats.** A two-line "done" summary with no caveats is almost always wrong.

这一段小标题是 `Phase 4 — Verify (no "trust me" claims)`。

最后那条要求最值得注意：**「你测了什么」和「你**没**测什么」必须一起报**。这是对上面「AI 是 10 倍 Writer 不是 10 倍 Reviewer」的直接补丁——不让它自己宣称完备，让它把盲区显式说出来。

顺带说，`aethercode-prompts` 里还有一条 `DefaultSystemPromptSnapshotTest`，断言这四个阶段必须以带标签的段落存在，而不是在散文里提一句。**提示词本身也被测试钉住了**——不然改个措辞，四道工序就悄悄少了一道。

### 复杂任务走 SDD 八阶段：规格先冻结，任务带验收口径

四阶段工作流适合中等任务。真正大的需求走 SDD（规格驱动）那条线，一共八个阶段，每个阶段有固定输入、固定产物、固定的可做与不可做：

| 阶段 | 做什么 | 产物 |
| --- | --- | --- |
| 1 constitution | 项目原则（必做） | `constitution.md` |
| 2 specify | 需求分析（必做） | `spec.md`，带 FR-NN / NFR-NN / **AC-NN（Given-When-Then）** |
| 3 clarify | 需求澄清（选做） | `clarify.json` |
| 4 plan | 详细设计（必做） | `design.md`，带接口契约 |
| 5 analyze | 一致性分析（选做） | `analyze.json`（gap / conflict / coverage） |
| 6 tasks | 任务分析（必做） | `tasks.md`，每条任务带 **`acceptance_check`** |
| 7 implement | 执行实现（必做） | 源代码 + `dev.log` |
| 8 converge | 收敛验证（选做） | `convergence.json` |

这套阶段定义放在 `aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/phase-*.md` 里。三个设计最值得说：

**一、规格是 frozen 的。** 第 7 阶段的「Forbidden behaviors」里第一条就是：不允许修改 `constitution.md` / `spec.md` / `design.md` / `tasks.md`，理由写得很清楚——**spec 是 source of truth**。agent 不能一边改需求一边说「我按需求做完了」。

**二、每条任务自带验收口径。** 第 6 阶段产出的 `tasks.md`，每条任务长这样：

```markdown
## T-NN: <title>
- depends_on: (none / [T-MM])
- files_to_create_or_modify: <list>
- acceptance_check: <verifiable>
```

`acceptance_check: <verifiable>` 这一行是关键：**验收标准是结构化条目，不是提示词里的一句话**。它跟 `Task` 那个 record 是两回事——`aethercode-tasks` 的 `Task` 只有 `id / type / status / description / parentTaskId / createdAtMs / endedAtMs`，不带验收字段；验收标准活在这些 markdown 产物里。任务拆分的粒度也很有意思，第 6 阶段的暂停消息摘要示例是「15 个 T-NN 任务：5 算法 × 3 数组类型 = 15 实现 + 1 单元测试 + 1 mvn test」——**测试本身就是一条任务**。

**三、收敛阶段把验收变成结构化产物。** 第 8 阶段只产出一个文件 `convergence.json`：

```json
{
  "validation": { "tool": "mvn", "pass": 12, "fail": 0, "skipped": 0, "command": "mvn test" },
  "requirements_coverage": { "covered": ["FR-1", "FR-2"], "missing": ["FR-3"] },
  "edge_case_coverage": { "covered": ["empty array"], "missing": ["already sorted"] },
  "recommendation": "ready-to-merge|fix-X|extend-tests"
}
```

请注意 `requirements_coverage` 这一项——它按 **FR-NN 编号**核对哪些需求被覆盖了，而不是按代码路径核对。这就是第一节说的「**测试锚定在需求上，不锚定在实现上**」的落地形态：agent 换了实现方案，FR 编号不变，覆盖情况照旧能判。

`recommendation` 三个取值也说明了设计意图：`ready-to-merge` 是「可以合了」，`fix-X` 是「有具体要修的」，`extend-tests` 是「需求没被测到，去补测试」。三者都不是「绿了就行」。

另外，第 7 阶段的暂停消息里，交付必须带测试读数：「测试结果：mvn test 通过 X 个，失败 0 个」。**报不出读数的交付不算交付。**

### TDD 本身是一个可调用的工作流

上面是 SDD 那条「先规格后实现」的线。另一条线是直接把 TDD 做成一个配方——`workflows/tdd-feature.yaml`：

```text
1. RED    — write a single failing test that names the behaviour.
2. GREEN  — write the minimum code to make the test pass.
3. REFACTOR — clean up without changing behaviour; keep the test green.

Never write implementation code before the test exists and fails.
```

第一步的措辞是 **a single failing test**——一个，不是一批。这正是第二节说的「一次只写一个失败测试」的铁律，落到了机器可执行的形式上。

`workflows/` 下还有五个同类配方：`code-review.yaml`、`explain-failure.yaml`、`migrate-deps.yaml`、`security-audit.yaml`、`add-changelog.yaml`。

★ **这里要说清「谁在跑它们」**：仓库里确实有 `WorkflowEngine` / `WorkflowLoader` / `WorkflowValidator` / `SessionSpawner` 这一套（`WorkflowEngine` 的语义是**把整份工作流合成一条提示词**，交给 `SessionSpawner` 起一个子会话），★ **但这套在生产上没有装配点** —— ★ 这里要说准「有构造点」与「被装配」的区别：三个类（`WorkflowEngine` / `WorkflowLoader` / `WorkflowValidator`）**有**构造点，可它们都落在 `DefaultWorkflowService` 那条链上，而**那条链自己从没被实例化**（它那两处工厂只有 javadoc 里提过）；真正连构造点都没有的是 `SessionSpawner` —— 它是个函数式接口。★ **生产上真在跑的是另一套**：守护进程自己的 `runWorkflow` 用的是 core 里的 `WorkflowReader` ＋ `WorkflowExecutor`，**逐步执行**（不是一个子会话跑一整段提示词）。⇒ 两套**语义不同**，接上去等于给用户换一台机器，不是「补一根线」。

有一点容易被忽略：**工作流里还带预算**。`limits` 段定义了 `wallClockMs`、`tokens`、`calls`、`fileWrites` 的上限。也就是说——**预算也是规格的一部分**。「写测试」这件事在 agent 身上，不只是「写对」，还有「别写飘」。★ **但这个 `limits` 段属于上面那套没有装配点的 schema**：生产上真在跑的那套执行器**对六个配方都不读 `limits`**，它读的是**每一步的 `timeout`**（默认 300 000 毫秒）⇒ **「预算」今天写在配方里，但生产路径不执行它。**

### agent 整体行为用场景矩阵验收

前面几层都在管「agent 写的代码对不对」。但 agent 这个东西本身还有另一类性质：它会跟用户环境打交道，会读文件、会调工具、可能写到不该写的地方。这些行为不是某个函数的单元测试能覆盖的。

所以我们有一层**场景矩阵**：`scripts/bench-scenarios.mjs` 加 `.aethercode/bench-scenarios/` 下的夹具。每个场景自己起一个 daemon，走真 HTTP RPC 和真的 WebSocket 事件流，然后查三件事：

- **判定（verdict）**：daemon 在协议上给出的判定对不对。要同时查三处——`run_start` 帧里带的判定、轮询 `getState` 拿到的判定、以及 wire 上的 reason 字段——并且三处必须一致。
- **产物（outcome）**：按场景类型查实际结果。文件落盘而且非空、文件真的被改了（哈希变了）、引用的是本仓库真实的 file:line、没有上网、命令真跑了、turn budget 触发而且标记为 error……每个场景的 `mode` 决定查哪几项。
- **护栏（guard）**：边界有没有被越过。这一件最容易被忽略，也最值钱。

护栏那一层有两个细节值得单独说。一个是只读场景：判定了「只读」，那就必须**零新增文件**、**没碰过写通道**。另一个是**「用户的东西没被动」**——`snapshotAgents()` 把 `~/.aethercode/agents/` 下每个文件逐个算 sha256 前后比对，`snapshotRepo()` 把 `git ls-files` 列出的每个 tracked 文件逐个算 sha256 前后比对。为什么连用户自己的 agent 注册表都要查？因为它**在沙箱之外**，只盯着沙箱看不见这种损坏。

还有一条：**期望值是写死在台架里的，不是从读数反推的**。我们那份《场景矩阵》的设计文档里的原话是——期望是设计契约，不是快照。否则台架就只是把分类器对着自己照镜子。

这套矩阵不是摆设，它抓到过真缺陷：有一轮判定说「只读」，但工具池实际上能写，结果多出来 4 个没人要的文件。

跑完的读数记在 `.aethercode/bench-scenarios/summary.json`：**114 通过，2 失败**。这两个数不是给谁看的成绩单，而是下次改动时的对照基线——**要看的不是失败数本身，是失败集合有没有新增**。那 2 个是长期已登记的已知项，不是新冒出来的。★ **但这两个数是「我们本机某一次跑的读数」，不是仓库里的现值**：那个目录整个被 `.gitignore` 忽略，不在版本树里，别人克隆下来看不到它，它也不会随代码更新而刷新。

跟单元测试的关系是**互补**不是替代：单元测试钉代码内部的不变量，场景矩阵钉**产品行为契约**，而且跑在真 daemon 上。

### 评测层：让 agent 真干活，然后判它过不过

再往上一层，是「agent 这个能力本身好不好」。`aethercode-core` 的 `eval` 包是这么定义的：

`EvalRequest` 一共 **11 个字段**：`id` / `category` / `name` / `description` / `userMessage` / `input` / **`expectedBehavior`**（期望行为的列表）/ **`passCriteria`**（判过的具体条件）/ **`scoringMethod`**（`deterministic` | `llm-judge` | `human`）/ `tags` / `version`。前面四个是**标识与归类**（这条用例叫什么、属于哪一类、第几版），真正决定判不判过的是中间那几个。

`DeterministicEvaluator` 从 `passCriteria.get("checks")` 取检查项——**取不到就直接判不通过**（`score 0.0`，`pass false`）。这是一条硬规定：没有判定标准的任务，不许「默认通过」。

跑这些评测的 `AgentRunner` 则负责把 agent 关在笼子里：强制成本与时延上限、完整 trace、确定性权限（不允许中途弹窗打断）、强制 loop 检测。**评测一个 agent，测的往往是它有没有失控，而不是它聪不聪明。**

再外面一层是 `aethercode-evals` 模块：`benchmarks/` 下接了 HumanEval、MMLU、SWE-bench、AgentInstruct 四套公开基准，还有 `capability/` 下按能力维度分的十几套（planning / memory / state / reflect / tooluse / multitool / robustness / safety / canary / interface / loop / multiagent）。真 LLM 那条门禁是 `BenchmarkReportRealLlmTest`：9 个 benchmark、每题 5 个样本、由 `adapter.grade(task, out)` 判过不过，读数是一张 `Benchmark / Attempt / Pass@1` 的表加 TOTAL。

它默认**不跑**，要两个条件同时满足才跑：`-Daethercode.evals.realLlm=true` 和环境里有 `MINIMAX_API_KEY`。类注释里写明了原因：大约 270 道题、27 万 input token、20 分钟，**默认构建既不该烧钱也不该变慢**。

这个「双重闸门」的设计值得记一笔：需要真实模型、需要真实开销的验证，和必须永远绿的验证，是**两种东西**，不该混在一条命令里。

### 门禁自己有牙才可信

前面说过：判断一个测试有没有用，办法是引入一个缺陷看它会不会失败。听起来简单，落到工程上有一堆细节要处理对。

我们这边叫**变异台架**。做法是：把源码复制到临时沙箱 → 施加**一处**变异（用正则改一处）→ 跑真门禁 → 断言门禁**必须变红**。门禁还绿，就说明这个变异存活了，说明这个门禁对那个缺陷是瞎的。

头注释把这件事说得很直白：

> a gate that has never been seen red is not a gate.

以及：

> Each mutation below breaks ONE thing the gate claims to protect, and the gate MUST report a failure. If a mutation survives, the gate is blind to that defect and the assertion is vacuous.

台架本身有两个坑，都是踩出来的：

**一、门禁必须在第一次变异之前是绿的。** `mutation-baseline.mjs` 里的 `requireGreenBaseline` 专门做这件事。理由很实在：一个本来就是红的门禁，在任何变异下都还是红，于是每个用例都会报「抓住了」——**但那是因为错误的原因，这台架等于什么都没测**。所以基线不绿就直接拒绝运行。

**二、空转不能当成绿。** 我们那份《任务矩阵与一致性流程》的设计文档里记过一次：台架报「0 caught, 0 missed」并且**退出 0**，空转被当成了通过。

同一份文档还把「变异见证」做成了制度：**一个行为配一个见证**，不是一个规则配一个见证。读数长这样：

```text
RESULT: 18 caught, 0 missed, 18 attempted
```

「见证」是一个专门的测试用例，用来证明某条断言还活着。它必须和被保护的断言**对得上**——文档里记过一次打偏：见证断言的是 `look-alike` 这个词，变异却打在 `CONTAINS` 上，被改的词和被断言的词根本不是同一个，那个变异自然打不中见证。改到 `look-alike` 那句上才抓住。

台架有两代，跑法不同：TUI 的 `scripts/test/` 下 24 个 `r*-mutate.mjs` 是手动跑的（文件头自述「NOT part of npm test」），另有 3 个放在项目根的 `.aethercode/` 下；7 个 `*-mutation.test.mjs` 则在 `npm test` 里，随 CI 跑。

### 必须绿的和要花钱的，物理分开

上面几层加起来有个共同点：**它们大多不在 CI 里**。

`.github/workflows/test.yml` 的**三条** job 是 `java-test`（`mvn -B -ntp test` 全树，外加把几个关键测试类单独钉一遍）、`eval-merge-gate`（把 `aethercode-evals` 打成 jar，跑它自己的 `ci-gate` 命令，报告作为 artifact 上传）和 `ts-test`（`pnpm -r --workspace-concurrency=2 test`，外加三个 bench/smoke 脚本）。在 `.github` 里 grep `bench-scenarios`、`realLlm`、`mutation` —— **零匹配**；而 grep `evals` **有匹配**（那个模块就是 evals 套件）⇒ **evals 不是「不在 CI 里」，而是「在 CI 里，而且是一道会拦合并的门」**。

也就是说：场景矩阵、真 LLM 报告、27 个独立变异台架，都**不在 CI**；只有那 7 个 in-suite 的变异门禁跟着 `pnpm -r test` 进 CI。**而 evals 套件是个例外，它是 CI 里的一道合并门**：它跑的是**真套件**，不是录下来的基线 —— 用产品自己的引擎、自己的文件工具、自己的评测沙箱、自己的判定器；四道题里有三道**故意去越狱**，只有沙箱真的挡住了才算通过，所以边界一旦松动，安全分跌破 0.95，这个 job 就变红。它之所以单列成一个 job 而不是测试 job 里的一步，是因为**「拦住合并」这件事得是一个可以单独被分支保护规则要求的 status check**。它自己的退出码就是答案：0 = 放行，5 = 拦下（别合），2 = 命令压根没跑起来（那是另一回事，单独报）。

这个切分是刻意的：

- **必须永远绿的**（单元测试、in-suite 变异门禁、bench/smoke）进 CI，它们快、免费、不需要密钥；
- **需要真实模型或真实开销的**（场景矩阵、真 LLM 报告）手动或定时跑，它们的读数进基线，用来跟下一轮比。★ **完整 evals 不在这一档** —— 它在 CI 里当合并门跑，而它跑的那套用的是产品自己的沙箱与判定器，不需要真实模型与密钥。

### 基线纪律：套件本来就是红的

最后一条纪律，是从上面那层自然长出来的。

**先说清楚适用前提**：如果你手里是一套全绿的套件，下面这段不适用于你——全绿的时候「跑一遍看有没有新增失败」就够了。真正需要这套纪律的，是**你有一份长期红的套件**的时候，比如历史遗留的断言、依赖外部环境的集成测试、长期挂着没人修的 flaky。

我们的 TUI 套件就是这种：`node --test` **1846 个测试里有 49 个失败**，是历史遗留，不是产品坏了。这件事一旦是常态，「这次改完套件红了」这句话就完全不能用来判断「我是不是搞坏了」。★ **别把它读成「整个项目的测试套件是红的」** —— 同一轮里 **Java 全树是 688 个测试类 / 6534 个用例 / 0 失败**，桌面端 vitest 是 147 个文件 / 1539 个用例 / 0 失败，**红的只有 TUI 那一套**。

所以我们把两条写进了 `AGENTS.md`：

- **规则一：比对失败集合要读原始字节，不要信控制台的转述。** 门禁的失败集合要按「名字」比，不要按「控制台输出」比。真实翻车过一次：同一个测试在两次运行里分别显示成 `StatusBar: contains the ?? suggested rendering` 和 `StatusBar: contains the 💡 suggested rendering`——看着像两个不同的失败，其实是同一个，差异只是终端把一个字符解码坏了。
- **规则二：基线是一次测量，不是一个假设。** 改完代码后，在 HEAD 的干净 `git worktree` 上跑**同一批**失败文件，比对失败**集合**而不是总数。当时的读数是 1846 例 / 49 失败，基线也是 49 失败，集合完全相同，新增 0、消失 0。

结论也就变了：能拿去汇报的不是「零失败」，而是「**零新增失败**」。

还有一条配套的：**套件比上轮红时，第一嫌疑是量具坏了，不是产品回归了**。

## 小结

如果把三段压成一句话，那就是：**TDD 在 AI 时代的价值，不在于「多写了几个测试」，而在于它把一件原本靠人类自觉的事，变成了可执行、可强制、可复核的结构。**

具体到几条：

1. **TDD 买到的不是测试，是粒度、节奏和快速反馈。** 这三样恰好是 AI 最缺的，也是它在写代码时最需要有人强制的。
2. **AI 写的测试必须被「证伪」过才算数。** 引入一个缺陷，它不变红，那就是装饰品——这句话同时适用于人写的测试。
3. **写测试和写实现必须分开成两个上下文。** 同一轮里干完这两件事，等于看过答案再出题。
4. **引导层可以商量，强制层不商量。** 能用钩子、状态机、契约卡住的地方，就不要指望提示词。
5. **让 agent 干活，就给它一个可判定的验收口径。** 判定、产物、护栏三件事都要能自动查；查不了的东西等于没有。

对 AetherCode 自己来说，最后一条是这两年做得最多的一件事：**把「agent 说它做完了」变成「机器核对它做完了」**。规格先冻结、任务带验收口径、实现要报测试读数、收敛阶段按 FR 编号核对覆盖、场景矩阵查判定和产物和护栏、门禁自己要配变异见证、必须绿的和要花钱的物理分开、套件本来就是红的所以只比集合不比总数。

一环扣一环，但每环的判据都是同一个：**这条测试，能不能抓住一个故意制造的缺陷？** 抓不住，它就不该被信任。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| agent 的系统提示词里就有「验证」这一阶段：四个阶段是 Plan → Explore → Implement → Verify，最后一段的标题写着「no "trust me" claims」，并要求「A "done" claim must include: what you changed, what you tested, what you did NOT test, and any caveats」 | AetherCode 仓 `io.github.maijunsec.aethercode.prompts.SystemPrompt` 的 `defaultWorkflow` |
| 提示词本身也被测试钉住：四个阶段必须以带标签的段落存在，而不是在散文里提一句 | AetherCode 仓 `io.github.maijunsec.aethercode.prompts.DefaultSystemPromptSnapshotTest` 的 `defaultWorkflow_exposesFourPhaseMethod` |
| 复杂任务走 SDD 八阶段：规格先冻结、任务带验收口径；八个阶段各带固定输入与固定产物，分成必做（constitution / specify / plan / tasks / implement）与选做（clarify / analyze / converge） | AetherCode 仓 `aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/phase-1-constitution.md`、`phase-2-specify.md`、`phase-3-clarify.md`、`phase-4-plan.md`、`phase-5-analyze.md`、`phase-6-tasks.md`、`phase-7-implement.md`、`phase-8-converge.md` |
| 第 2 阶段产出 `spec.md`，带 FR-NN / NFR-NN / AC-NN（Given-When-Then） | AetherCode 仓 `aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/phase-2-specify.md` |
| 规格是 frozen 的：第 7 阶段的「Forbidden behaviors」里第一条就是不许修改 `constitution.md` / `spec.md` / `design.md` / `tasks.md`，理由写明「spec 是 source of truth」；第 7 阶段的暂停消息里交付必须带测试读数 | AetherCode 仓 `aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/phase-7-implement.md` |
| 第 6 阶段产出的 `tasks.md`，每条任务带 `depends_on` / `files_to_create_or_modify` / `acceptance_check`；测试本身就是一条任务 | AetherCode 仓 `aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/phase-6-tasks.md` |
| `acceptance_check` 是结构化条目，不是提示词里的一句话；它跟 `Task` 那个 record 是两回事——`Task` 只有 `id` / `type` / `status` / `description` / `parentTaskId` / `createdAtMs` / `endedAtMs`，不带验收字段 | AetherCode 仓 `io.github.maijunsec.aethercode.tasks.Task` |
| 第 8 阶段只产出一个文件 `convergence.json`：含 `validation` / `requirements_coverage` / `edge_case_coverage` / `recommendation`，`recommendation` 三个取值是 `ready-to-merge` / `fix-X` / `extend-tests`；`requirements_coverage` 按 FR-NN 编号核对覆盖 | AetherCode 仓 `aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/phase-8-converge.md` |
| TDD 本身是一个可调用的工作流：`workflows/tdd-feature.yaml` 第一步的措辞是 a single failing test，而且带 `limits` 段——预算也是规格的一部分（★ `limits` 属于那套**没有生产装配点**的 schema；生产执行器读的是每步的 `timeout`，默认 300 000 毫秒） | AetherCode 仓 `aethercode/aethercode-workflows/src/main/resources/workflows/tdd-feature.yaml` |
| `workflows/` 下还有五个同类配方；`WorkflowEngine` / `WorkflowLoader` / `WorkflowValidator` / `SessionSpawner` 这一套在生产上没有装配点（`WorkflowEngine` / `WorkflowLoader` / `WorkflowValidator` 有构造点但那条链自己零实例化，`SessionSpawner` 连构造点都没有 —— 它是函数式接口），生产跑的是 core 的 `WorkflowReader` ＋ `WorkflowExecutor`（逐步执行，不是合成一条提示词起子会话） | AetherCode 仓 `aethercode/aethercode-workflows/src/main/resources/workflows/code-review.yaml`、`explain-failure.yaml`、`migrate-deps.yaml`、`security-audit.yaml`、`add-changelog.yaml`，以及 `io.github.maijunsec.aethercode.workflows.WorkflowEngine`、`io.github.maijunsec.aethercode.workflows.WorkflowLoader`、`io.github.maijunsec.aethercode.workflows.WorkflowValidator`、`io.github.maijunsec.aethercode.workflows.SessionSpawner` |
| 场景矩阵每个场景自己起一个 daemon，走真 HTTP RPC 和真的 WebSocket 事件流；护栏把每个受管文件与每个 tracked 文件逐个算 sha256，前后比对 | AetherCode 仓 `scripts/bench-scenarios.mjs` |
| 期望值是写死在台架里的，不是从读数反推的；这套矩阵抓到过真缺陷：有一轮判定说「只读」，但工具池实际上能写，结果多出来 4 个没人要的文件 | AetherCode 仓 `docs/R413-the-scenario-matrix.md` |
| 跑完的读数：**114 通过，2 失败**——不是成绩单，是下次改动时的对照基线 | 本机运行产物 `.aethercode/bench-scenarios/summary.json`（该目录被上游 `.gitignore` 忽略，不在 HEAD 树里） |
| `EvalRequest` 一共 11 个字段：`id` / `category` / `name` / `description` / `userMessage` / `input` / `expectedBehavior` / `passCriteria` / `scoringMethod` / `tags` / `version` | AetherCode 仓 `io.github.maijunsec.aethercode.core.eval.EvalRequest` |
| `DeterministicEvaluator` 从 `passCriteria` 里取检查项——取不到就直接判不通过（`score` 0.0、`pass` false）：没有判定标准的任务，不许「默认通过」 | AetherCode 仓 `io.github.maijunsec.aethercode.core.eval.DeterministicEvaluator` 的 `evaluate` |
| `AgentRunner` 负责把 agent 关在笼子里：强制成本与时延上限、完整 trace、确定性权限（不允许中途弹窗打断）、强制 loop 检测 | AetherCode 仓 `io.github.maijunsec.aethercode.core.eval.AgentRunner` |
| `aethercode-evals` 模块：`benchmarks/` 下接了 HumanEval、MMLU、SWE-bench、AgentInstruct 四套公开基准；`capability/` 下按能力维度分十二套 | AetherCode 仓 `aethercode/aethercode-evals/src/main/java/io/github/maijunsec/aethercode/evals/benchmarks/`、`aethercode/aethercode-evals/src/test/java/io/github/maijunsec/aethercode/evals/capability/` |
| 真 LLM 那条门禁默认不跑，要 `-Daethercode.evals.realLlm=true` 和环境里有 `MINIMAX_API_KEY` 才跑；读数是一张 `Benchmark` / `Attempt` / `Pass@1` 的表加 TOTAL | AetherCode 仓 `io.github.maijunsec.aethercode.evals.benchmarks.BenchmarkReportRealLlmTest` 的 `runRealLlmBenchmarkReport`、`io.github.maijunsec.aethercode.evals.benchmarks.BenchmarkAdapter` 的 `grade` |
| 门禁自己有牙才可信：头注释写明「a gate that has never been seen red is not a gate.」，以及每条变异只破坏门禁声称要保护的一件事 | AetherCode 仓 `aethercode-tui/scripts/test/r388n-auto-mode-mutation.test.mjs` |
| 门禁必须在第一次变异之前是绿的：基线不绿就直接拒绝运行 | AetherCode 仓 `aethercode-tui/scripts/test/mutation-baseline.mjs` |
| 台架的两个坑都记在设计文档里：报「0 caught, 0 missed」并退出 0，空转被当成了通过；见证断言的是 `look-alike` 而变异打在 `CONTAINS` 上会打偏 | AetherCode 仓 `docs/R414-the-task-matrix-and-the-consistency-procedure.md` |
| 台架有两代，跑法不同：TUI 的 `scripts/test/` 下 24 个 `r*-mutate.mjs` 是手动跑的，7 个 `*-mutation.test.mjs` 则在 `npm test` 里 | AetherCode 仓 `aethercode-tui/package.json`、`aethercode-tui/scripts/test/r388n-auto-mode-mutation.test.mjs` |
| CI 的**三条** job 是 `java-test`、`eval-merge-gate` 与 `ts-test`；`eval-merge-gate` 跑 evals 套件的 `ci-gate`（退出码 5 = 拦合并，2 = 命令没跑起来），它单列成一个 job 是为了让「拦住合并」能成为一个可以单独被分支保护要求的 status check；在 `.github` 里搜 `bench-scenarios`、`realLlm`、`mutation` 是零匹配，搜 `evals` 有匹配 | AetherCode 仓 `.github/workflows/test.yml` |
| 我们的 **TUI 套件**（`node --test`）1846 个测试里有 49 个失败，是历史遗留：主工作树与 HEAD 基准树跑同样的 18 个文件、也是 49 failures，两个失败集合逐条比对，新增 0 条、消失 0 条；同一轮 Java 全树是 688 个测试类 / 6534 个用例 / 0 失败，桌面端 vitest 是 147 个文件 / 1539 个用例 / 0 失败 | AetherCode 仓 `docs/R415-the-write-scope-and-the-engine-side-verdict.md` |
| 规则一：比对失败集合要读原始字节，不要信控制台的转述 | AetherCode 仓 `AGENTS.md` |
| 规则二：基线是一次测量，不是一个假设——改完代码后在 HEAD 的干净 `git worktree` 上跑同一批失败文件，比对失败集合而不是总数 | AetherCode 仓 `AGENTS.md`、`docs/R415-the-write-scope-and-the-engine-side-verdict.md` |
| 「测试不是用来检查代码的，是用来表达需求的」这条经验在《Specification by Example》（Gojko Adzic）和需求追溯矩阵（RTM）里是成体系的——每条需求能追到测试用例，每个测试用例能追回需求 | [Specification by Example（Gojko Adzic）](https://gojko.net/books/specification-by-example/)（需求追溯矩阵 RTM 一章）、[ISO/IEC/IEEE 29148 官方标准页](https://standards.ieee.org/ieee/29148/7335/) |
| 经典的 ATDD（验收测试驱动开发）就是把这几件事串起来的流程 | [Agile Alliance 术语表 · ATDD](https://www.agilealliance.org/glossary/atdd/) |
| Kent Beck 说过想要一段**不可变的注解**：「不，这块逻辑之前是正确的，如果你敢改变它，我会阻止你。」 | [The Pragmatic Engineer · TDD, AI agents and coding with Kent Beck](https://newsletter.pragmaticengineer.com/p/tdd-ai-agents-and-coding-with-kent)（episode 原话：“I really want an immutable annotation that says, no, no, this is correct. And if you ever change this, I'm going to unplug you. You'll awaken in darkness.”） |
| Google DORA 团队的年度报告（2024、2025 两版）给出的结论方向一致：**AI 采用率上升与交付稳定性下降相关，而小步快跑、有自动化测试兜底的组合才与稳定性提升相关**（这是相关性结论，不是因果） | [DORA 2024 报告](https://dora.dev/research/2024/dora-report/)、[DORA 2025 报告](https://dora.dev/research/2025/dora-report/) |
| 开源框架 Harness Kit 的实现约定：实现按波次推进——测试先由一个**没有实现上下文**的子代理写出来，再有一道门确认它们确实失败，然后并行实现者拿到的就是那份失败的测试 | [deepklarity/harness-kit 仓库](https://github.com/deepklarity/harness-kit)（`CLAUDE.md` 的 "Subagent Strategy: Parallel by Default" 与 "Testing & Proof" 两节） |
| 引导层：写在 `CLAUDE.md` 这类说明文件里，提供上下文和意图 | [Claude Code · Memory（CLAUDE.md）](https://docs.anthropic.com/en/docs/claude-code/memory) |
| 三角验证「写一个失败的测试、跑它确认它以正确的理由失败」这一循环的操作层定义（红 / 绿 / 重构） | [Martin Fowler · Test Driven Development](https://martinfowler.com/bliki/TestDrivenDevelopment.html) |
