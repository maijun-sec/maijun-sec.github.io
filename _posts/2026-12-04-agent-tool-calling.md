---
layout: article
title: "[AetherCode] Agent 工具调用：调得准，比调得多难"
date: 2026-12-04 23:30:00 +0800
tags: [工具调用, 工具设计, 智能体工程]
categories: [AI Agent]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：工具调用不是「把工具挂上去」那么薄。在 agent 里它承担的是一件很具体的事：**让模型在一份可读的契约里，选对工具、填对参数，并且知道自己错在哪。**
>
> 读完你会拿到三样东西。一是**工具调用真正要解决的难题**——选错工具和用错工具是两类失败；工具不是越多越强；参数写错到底是模型的错还是契约的错。二是**现在有几条技术路线**（把工具说明书当成可验证对象、把工具返回的错当训练信号、用更少更精的数据、把标量反馈放大成可执行的第一人称文本、把推理与工具两种能力解耦），每条能解决什么、代价是什么，以及论文自己数据对不上的地方。三是**AetherCode 的实现**：手写的 JSON Schema、写在执行器这一层的参数校验、把报错当成「教模型下次改对」的载荷，以及三个我们还没修好的真实缺陷。
>
> 第三节是这篇的重心：**关键设计考量**。如果你只读一节，读那节。

<!--more-->

先讲一件我们真的踩到过的事。

模型在这一轮要列一列「我刚才派出去的后台子任务现在什么状态」。它调了 `list_agents`。这个工具确实存在、没被裁掉、描述里也确实有 "agent" 这个词——但它列的是 `~/.aethercode/agents/` 下的**agent 定义**，不是正在跑的 **job**。真正该调的是 `subagent_list`。

调用成功了，参数也合法，引擎什么错都没报。模型拿着一张「有哪些 agent 模板」的表，开始回答「你的子任务跑完了吗」。

这类失败没有报错可查。所以这篇要讲的就是：**工具调用这件事，错的从来不只是模型**。

---

## 一、工具调用要解决的是哪几类难题

### 1.1 选错工具和用错工具，是两类不同的失败

先把两种失败拆开，因为它们的修法在完全不同的地方。

**选错工具**：该调 A，调了 B。问题出在工具表上——两个工具的名字或描述挨得太近，模型没有理由分辨。

**用错工具**：调对了 A，但参数填错了。问题出在契约上——参数的类型、必填性、合法取值没有说清楚，或者说了但没法被机器检查。

这两类失败在日志里长得一模一样：都是一次 `tool_use`，都带一个名字和一串参数，都可能是「模型说它做完了，但事情没做成」。区别在于：**选错要改工具表，用错要改 schema**。把这两种混在一起谈，就永远只能靠「把描述写得更详细一点」这种没有落点的建议。

AetherCode 里现成的一对是 `list_agents` 和 `subagent_list`。前者的描述第一句是「List every agent the primary can dispatch to via spawn_agent(agent_name=...)」，后者的第一句是「List all subagent jobs the engine knows about (running + recently finished)」。一个是定义，一个是运行实例；名字一个在前一个在后。模型要区分它们，只能靠读完两段描述并理解「agent」这个词在这两个工具里指的不是一回事。

这不是设计失误，这是**工具集合变大之后的必然产物**：任何一个语义域（agent、job、文件、会话）一旦超过三个工具，名字前缀就必须承担起区分责任。

### 1.2 工具不是越多越强

「把能力都做成工具，模型自己挑」是 agent 最popular的直觉。它有一个明确的问题：**工具越多，模型每一轮要读的选择空间越大；而工具描述是要占 prompt 的。**

更要命的是，多出来的工具不是均匀地增加难度，而是集中在最难的那一类上——**语义相近的那几个**。第 3 个 `file_read` 无所谓，第 3 个「列点什么」的工具才是真麻烦。

我们自己的池子是这样的：CLI 与守护进程（daemon）这两条生产路径上，静态工具有 36 个（24 个标准工具 + 8 个论文兼容工具 + 4 个工作记忆工具），再加 MCP 服务器在运行时装进来的若干个。这 36 个里，属于「读」这一类的有十几个，属于「列点什么」的有好几个，属于「改变状态」的有十来个。模型每一轮看到的是这几十个工具的名字加描述。

而我们的裁剪机制——`ProfileRegistry.prune`——确实存在，也确实在生产路径上。但它裁掉的是**权限**：只读姿态会把写工具、shell、agent 注册表的写工具从池子里拿掉。结果是模型仍然要面对二十几个工具做选择，只是其中几个不再可选。

**裁剪裁的是「允许做什么」，不是「可以选择什么」。** 这两件事在概念上像，在工程上完全不同。

### 1.3 参数写错，是模型的错还是 schema 的错

模型把 `status` 填成 `done`，而合法值是 `pending` / `in_progress` / `completed` / `cancelled` / `skipped`。谁该负责？

要回答这个问题，得先看**这个约束写在哪里**。

我们仓库里绝大多数字符串参数的合法取值，是写在**参数描述**里的散文：

> `status` — "One of: pending, in_progress, completed, cancelled, skipped."

这句话对模型是可读的，所以模型大概率会照着填。但它对**校验器**是不可读的——JSON Schema 里没有 `enum` 这个键，校验器只能检查「这个字段在不在、是不是字符串」。于是：

- 类型填错、必填参数漏掉 → **在校验层被拦住**，模型拿到一条精确的报错；
- 枚举值填错 → **在校验层看不出来**，只有工具自己执行到那行才发现，返回一句 `invalid status: done`。

同一个工具、同一类错误，两条完全不同的路径。这就是「模型的错还是 schema 的错」这个问题真正的形状：**取决于约束被写成了机器能读的形式，还是只有人能读的形式。**

### 1.4 枚举值写在哪里，决定了它能不能被拦下来

值得单独拎出来说，因为我们仓库里两种写法同时存在。

`file_write` 的 `mode` 参数，schema 里是这样加的：

```java
        @SuppressWarnings("unchecked")
        Map<String, Object> modeSchema = (Map<String, Object>) schema.get("properties");
        ((Map<String, Object>) modeSchema.get("mode")).put("default", MODE_OVERWRITE);
        ((Map<String, Object>) modeSchema.get("mode")).put("enum",
                java.util.List.of(MODE_OVERWRITE, MODE_APPEND));
```

`enum` 是 JSON Schema 的标准关键字。模型看得见它（很多 provider 会把 enum 渲染进 function description），校验器也看得见它，所以「`mode` 传了第三个值」这种错**在执行之前**就能被拦下来，而且报错能精确到「哪个字段、哪个值、哪些值可选」。

而 `todo_write` 的 `status` 没有 `enum`，只有描述里那句「One of: ...」。这两种写法的差别不是风格问题：**前者把校验从「运行时」提前到了「调用前」，后者没有。**

一个参数如果它的合法取值是个**闭集**，那这个闭集就应该出现在 schema 的机器可读位置，而不是只出现在一段说明文字里。

### 1.5 报错信息本身是工具契约的一部分

参数错了，引擎要回一句话给模型。这句话是模型下一次调用的输入——它是契约的一部分，不是日志。

我们踩过的最贵的一个坑就在这儿。早期引擎对「调用了本轮没有的工具」统一回一句 `unknown tool: bash`。这句话是错的，而且错得很贵：`unknown` 说的是「**这个东西不存在**」，模型照着这个理解，认为自己只是**记错了名字**，于是开始满世界找那个「真正的名字」——实测这一次烧掉了 48 次调用，最后猜出一个 provider 从没听过的名字。

现在这句话长这样：

```java
    static String toolNotAvailable(String name, java.util.List<Tool> toolPool, AppState appState) {
        StringBuilder allowed = new StringBuilder();
        if (toolPool != null) {
            for (Tool t : toolPool) {
                if (t == null || t.name() == null) continue;
                if (allowed.length() > 0) allowed.append(", ");
                allowed.append(t.name());
            }
        }
        org.aethercode.core.profile.Profile profile =
                (appState == null) ? null : appState.activeProfile();
        StringBuilder sb = new StringBuilder();
        sb.append("the tool `").append(name).append("` is not available in this turn.\n\n");
        if (profile != null) {
            sb.append("This turn is **").append(profile.label())
              .append("** (profile `").append(profile.name()).append("`)");
            if (profile.deniedTools() != null && profile.deniedTools().contains(name)) {
                sb.append(" — `").append(name).append("` is refused BY DESIGN for this kind of turn");
            }
            sb.append(".\n\n");
        }
        sb.append("The tools you MAY call in this turn are: ");
        sb.append(allowed.length() == 0 ? "(none)" : allowed.toString());
        sb.append(".\n\n");
        sb.append("Do not go looking for another name for it: there is no other name, ")
          .append("and there is no other way to do it in this turn. If the user wants ")
          .append("that change, say so and stop — the next turn is classified again ")
          .append("and the tools come back on their own.");
        return sb.toString();
    }
```

它比「unknown tool」多做了三件事：说清**约束**（这一轮是什么姿态）、列出**本轮可用的工具**、给出**下一步**（下一轮会重新分类，写工具自己会回来）。这段来龙去脉写在 `StreamingToolExecutor.toolNotAvailable` 上方的说明里。

报错质量是可以量化的：同样是「模型填错了参数」，一句 `invalid status` 和一句「哪个字段错了、期望什么形状、连续两次空转就停下来问人」，对模型下一轮行为的影响完全不同。

### 1.6 名字是契约的一部分，改名要改三处

工具名看着像是个标签，其实它是三张表的**主键**：

- `ProfileRegistry` 的只读姿态靠 deny 集合按**名字**裁剪工具池；
- 权限矩阵 `DefaultMatrix` 按 **工具名 × 路径通配 × 操作类型**三元组给动作（`file_read` 一律放行、`file_write` 命中 `.aethercode/**` 一律拒绝）；
- `OpKindDetector` 按**工具名**把一次调用判成读、写、改、列、执行五类之一。

于是改名不是改一个字符串，是改三处契约。而**打错字**更糟：deny 集合里多一个不存在的名字，裁剪会静默失效——那个本该被裁掉的工具还在池子里，姿态就只剩下一句提示词了。

我们为这件事留了一个测试（`ProfileRegistryToolNamesR401Test`）：凡是姿态点名过的工具名，必须是真实存在的工具。测试的注释写得很直白——「一个 typo prunes nothing」，症状是「agent 又在回答问题时写了文件」，而日志里什么都没有。

---

## 二、方案：现在有哪几条路

这一节讲五条路线。每条都是「机制 → 论文给的数字 → 但要照实说 → 能解决什么 / 代价是什么」。

### 2.1 把工具说明书当成可验证对象：MAMV

**机制**。Tool-MVR 论文（KDD 2025）认为工具调用失败的第一现场不在模型，在**工具的说明书**。它设计了一条流水线（论文里叫 MAMV，Multi-Agent Meta-Verification），把工具学习拆成三个元成分，分别由一个 agent 验证：API 本身（`APIOptAgent`——真存在吗、文档全不全）、用户 query（`QueryVerifyAgent`——可解吗、信息够吗）、调用轨迹（`APICallAgent`——参数对吗、步骤有冗余吗）。检查通过的样本才进训练集（ToolBench-V）。

**数字**。按论文的评测协议，ToolBench 的 query 质量总分是 52.7%，ToolBench-V 是 98.8%；API-call 质量总分从 25.6% 提到 81.3%。流水线把 11,302 个 API 处理成 6,770 个可用 API + 6,334 份补全过的文档 + 4,500 多个用模拟器兜底的不可用 API。

> **但这篇有四处必须照实说**：
> 1. **「坏查询占多少」有两个数** —— 论文 §1 引 Quality Matters 说「57.3% of queries contain unsolvable requests or incomplete information」；而 §3.2 按自己的表说「approximately 47.3% of queries exhibit three critical issues」。后者能跟 Table 1 对上：100 − 52.7 = 47.3。两个数说的不是同一件事（后者含逻辑一致性），但正文没有交代差别，读的时候很容易当成互相矛盾。
> 2. **保留下来的查询数，附录加不到正文那个数** —— §3.2.2 说「yielded 23,903 high-quality queries from an initial pool of 62,147」；附录 B.2 按组给出 11,776(G1) + 4,347(G2) + 6,664(G3) = **22,787**，比 23,903 少 1,116。三组留存率倒是自洽：11,776/27,059 = 43.5%、4,347/20,727 = 21.0%、6,664/14,361 = 46.4%；初始池 27,059 + 20,727 + 14,361 = 62,147 也对得上。差的就是最后那个合计数。
> 3. **训练时的 10:1 和数据集实际比例对不上** —— §4.3 说训练保持 ToolBench-V : ToolBench-R = 10:1，而两个数据集的样本数是 11,765 与 3,625（合起来正好是正文说的 15,390 条训练样本），比例是 3.25:1。真按 10:1 切这 15,390 条，应该是 13,991 + 1,399。论文没交代这个 10:1 是重采样来的还是笔误。
> 4. **API 池的三个数字加起来超过输入总数** —— §3.2.1 说「transformed 11,302 original APIs into an optimized pool: validating 6,770 functional APIs, enhancing 6,334 API documents, and providing simulation alternatives for 4,500+ unavailable APIs」。6,770 + 6,334 就已经 13,104，再加 4,500+ 超过 17,000，而输入只有 11,302——这三类必然有重叠（大概是「验证通过」和「文档补全」记的是同一批 API 的两个动作），但论文没说是怎么归的类。

**能解决什么**：把「工具写得糊」这件事从模型的负担变成数据工程的负担。**代价**：一整条多 agent 验证流水线，成本全在离线；而且它验证的是**训练集里的说明书**，不是你在跑的那批工具。

### 2.2 把工具返回的错当训练信号：EXPLORE

**机制**。同一篇论文的第二条路线（EXPLORE）针对的是另一个病灶：**模型看到了工具的错误，却修不了**。做法是主动在轨迹上采样错误步骤，把「错误 → 反思 → 修正」做成数据集（ToolBench-R），拿工具自己的执行结果当奖励信号，而不是人类偏好标注。

**数字**。论文自建的 RefineToolBench 上，ToolLLM 的错误修复率（ECR）是 9.1%，Tool-MVR 是 58.9%——约 6.47 倍。识别率（ERR）从 11.2% 提到 67.5%。

> **但这篇有三处必须照实说**：
> 1. **9.1% 不是「工具调用」的水平，是「被静态模仿训练过」的水平** —— Table 4 里没经过这轮训练的基座模型反而更高：LLaMA-3.1-8B 的 ECR 是 29.7%，Qwen-2.5-7B 是 35.4%，都远高于 ToolLLM 的 7.8% / 9.1%。论文自己下的结论是「static imitation learning on ToolBench actually impairs models' inherent error recovery capabilities」。所以「90% 的错修不了」这句话的主语是**那个被训坏的模型**，不是「工具调用这件事」。
> 2. **GPT-4 的错误修复率论文是给了的** —— Table 4：GPT-4 的 ERR 54.2%、ECR 51.1%，低于 Tool-MVR(Q) 的 67.5% / 58.9%，但高于「去掉 Stage 2」的 60.3% / 50.4%。
> 3. **消融的数字是 +7.6 和 +8.5，不是 +12 和 +18** —— Table 2：去掉 Stage 2，StableToolBench 通过率 83.8% → 76.2%（−7.6）；Table 4：去掉 Stage 2，ECR 58.9% → 50.4%（−8.5）。我们最初读到的那版中文摘要把这两处写成了「约 +12%」和「约 +18%」，论文的表里没有这两个数；这篇摘要后来已按 PDF 重写，消融一节现在写的就是论文表里的 7.6 与 8.5。

**能解决什么**：让「错误」变成可学习的信号，而不是一次性的失败。**代价**：这是**训练期**的方法——它要重新微调模型。推理期拿不到「反思数据集」，只能拿到一个已经被训好的模型。

### 2.3 更少更精：数据量不是护身符

**机制**。Tool-MVR 还有一条容易被忽略的观察：它用 **15,390** 条训练样本超过了用 **73,423** 条的 ToolLLM。

**数字**。StableToolBench 上，Tool-MVR(Q) 的平均通过率 83.8%，比 ToolLLM(Q) 的 59.9% 高 23.9 个百分点，比 GPT-4 的 68.5% 高 15.3 个百分点；效率上，每个任务平均 3.48–3.99 次 API 调用。

> **但这篇有两处必须照实说**：
> 1. **15,390 比的是训练样本条数，不是工具个数** —— 这条结论讲的是「训练数据规模」，不能直接推出「工具给少一点更好」。这是两回事：前者是数据量，后者是每轮的选择空间大小。论文没有做后者的实验。
> 2. **省下 31.4% 是相对 GPT-4，不是相对 ToolLLM** —— 摘要只写了「reducing API calls by 31.4%」，§4.7 才说清：Tool-MVR 每任务 3.48–3.99 次，比 **ToolLLM 少 37.4%**，比 **GPT-4 少 31.4%**。按这个口径复算：1 − 3.70/5.92 = 37.5%（与论文的 37.4% 一致，差在四舍五入；5.92 是 Figure 4 里 ToolLLM 的均值），1 − 3.70/5.39 ≈ 31.4%，倒推 GPT-4 的均值约 5.39 次。

**能解决什么**：把「给模型更多例子」换成「给模型更干净的例子」。**代价**：要重新造数据、要重训，工程量比加一个工具大一个量级。

### 2.4 把标量反馈放大成可执行的第一人称文本：Reflexion

**机制**。Reflexion（本地底本是 arXiv v4 预印本）解决的是另一个问题：**环境只给一个「成功/失败」，这个信号太小，没法直接改进策略**。它的做法是用三个模型接力——行动者出轨迹，评估者打分，反思者把这个分数翻译成一段第一人称的具体经验（「我漏了日期参数，下一次先把必填项填全」），写进情景记忆，下一轮再喂回给行动者。

**数字**。ALFWorld 134 个环境里完成 130 个；HotPotQA 上比基线提升 20%；HumanEval pass@1 91.0（此前 SOTA 是 GPT-4 的 80.1）。

> **但这篇有四处必须照实说**：
> 1. **假阳性率：表和正文对不上** —— Table 2 的 FP 列，HumanEval (PY) 是 0.01、MBPP (PY) 是 0.16；正文却说「the false positive test execution rate for MBPP Python is 16.3% while the rate for HumanEval Python is a mere 1.4%」。按表里的 TP/FP 做条件化换算：0.16/(0.84+0.16) = 16.0%、0.01/(0.99+0.01) = 1.0%，跟正文的 16.3% / 1.4% 差一截。论文没交代这两个数用的是哪个分母。
> 2. **HumanEval 的基线，正文说 82%，表里写 0.80** —— §4.3 正文说「the baseline pass@1 accuracies are relatively similar, 82% and 80%, respectively」（指 HumanEval 与 MBPP 的 Python），而 Table 2 的 Base 列 HumanEval (PY) 是 0.80。
> 3. **「22%」在这篇里出现了两次，指两件事** —— 摘要段说「improves performance over strong baselines by 22% in AlfWorld」，§4.1 的失败分类又说 ReAct-only 的**幻觉率**收敛在 22%。而 ALFWorld 里 ReAct-only 的成功率论文没在正文给数字（只在图 3 里），所以「+22%」和「130/134」之间的关系没法从正文复算。
> 4. **反思记忆不是越大越好，而且上限写得很小** —— ALFWorld 是「最近 3 条」反思，HotPotQA 是 3 条经验，编程任务只有 **1** 条；HotPotQA 的重试规则是「连续失败 3 次才停」。这是整套方法最反直觉也最有用的一条：记忆容量小不是缺点。

**能解决什么**：给「失败了」这件事补上可复用的经验。**代价**：依赖模型自己能写出有指向性的反思；论文的弱模型实验里，starchat-beta 在 HumanEval Python 上 Baseline 0.26 / Reflexion 0.26——**反思能力是模型规模的涌现特性**，小模型靠反思变不强。

### 2.5 把推理能力和工具能力解耦：DART

**机制**。DART（预印本，2026-02）换了个层面：它不问「工具怎么设计」，问「**训模型的时候，推理能力和工具调用能力会不会互相拖累**」。论文的诊断叫 LEAS（Linear Effect Attribution System）——用逻辑斯蒂回归把每道题的模型正确率拆成主效应和交互项，看交互项系数 λ 的符号：负数就是干扰，正数就是协同。解法是给推理 token 和工具 token 各挂一个互不相干的 LoRA，梯度不混。

**数字**。在 7 个 QA 基准上，DART 相对 Search-R1-GRPO 平均提升 **6.35%+**。Figure 2 给出干扰的规模：Qwen2.5-7B 在 NQ 上 66.10% 的问题 λ 为负，Qwen2.5-3B 在 NQ 上 61.84% 为负，Qwen2.5-7B 在 HotpotQA 上 67.24% 为负。

> **但这篇有五处必须照实说**：
> 1. **不是 13 个基准，是 7 个，也没有 NL2SQL** —— 论文写的是「seven large-scale tool-augmented QA benchmarks」：General QA 是 NQ / TriviaQA / PopQA，Multi-Hop QA 是 HotpotQA / 2WikiMultiHopQA / Musique / Bamboogle。
> 2. **诊断方法的名字和公式都不是我们最初那版笔记里写的那个** —— 论文的诊断叫 LEAS，用交互项系数的**符号**判断干扰。我们最初那版中文摘要写的是「CEA（Capability Effect Attribution）= ‖∂L/∂θ‖ · cos(∂L_r/∂θ, ∂L_t/∂θ)」，这个公式在论文里**不存在**——论文全文没有这类梯度余弦公式，诊断靠的是六个模型堆出来的线性方程组解出的交互项系数符号。这篇摘要后来已按 PDF 重写：页首「核心」一节现在写的是「LEAS（Linear Effect Attribution System）+ DART」，并直接点明「诊断靠交互项系数的符号，不是靠某个梯度余弦公式」；全文翻译的「译者后记」里也写明那个公式「看起来很合理，但论文里根本没有它」。
> 3. **作者单位和发表状态也不对** —— 论文的单位是「School of Information, Renmin University of China」加「ByteDance Inc.」，不是「华为 + 上交 + 清华」；首页标的是 Preprint（2026-02-03），没有写 ICLR 2026 Workshop。我们最初那版摘要的机构栏和评审状态栏写错了，这篇摘要后来已按 PDF 重写，机构栏现在是「中国人民大学信息学院 + ByteDance（北京 / 圣何塞）」，评审状态栏写的是「预印本（PDF 首页自标 "Preprint. February 3, 2026."）」。
> 4. **6.35% 这个数能复算出来** —— 四个设置下 DART 的平均 EM 减去 Search-R1-GRPO 的平均 EM：3B-Base 0.405 − 0.303 = +10.2，3B-Instruct 0.399 − 0.336 = +6.3，7B-Base 0.416 − 0.350 = +6.6，7B-Instruct 0.420 − 0.396 = +2.4；(10.2 + 6.3 + 6.6 + 2.4) / 4 = **6.375 个百分点**，与论文的「6.35%+」吻合（论文写的是带 + 的下限）。注意这是**百分点**，不是相对提升。
> 5. **「多数问题发生干扰」在四个面板里有一个例外** —— Qwen2.5-3B 在 HotpotQA 上是 **42.30% 为负、57.70% 为正**，也就是协同占多数。论文正文写的是「for most questions, the interference happen」，这句在四个面板里有三个成立。
>
> 另外，论文里「与 2-Agent 方案差距 1–3 个百分点」这个说法我们**没能复核**：它在 Figure 6 里，是一张柱状图，PDF 文本层取不出精确数字，所以这篇文章里不引用它。

**能解决什么**：把「工具调用不稳」的一部分原因定位到训练期，并给出一个很便宜的解法（拆 LoRA）。**代价**：整条路线在**训练期**，而且假设 reasoning token 和 tool token 能被干净地切开。论文**没有单独的局限清单**——但它的整个机制都建立在 token 级路由 ℓ(t) 上（ℓ(t) ∈ {r, a}，r 是 reasoning token、a 是 tool-use token），把 token 干净地分成这两类是方法的前提假设，所以它在训练期成立、推理期无从套用。

### 2.6 这五条路线的落点不一样

把上面五条摆在一起，会发现它们解决的是四个不同层次的问题：

| 路线 | 作用在哪一层 | 谁能用上 |
| --- | --- | --- |
| MAMV | 数据层：训练用的说明书 | 训模型的人 |
| EXPLORE | 数据层：错误变成信号 | 训模型的人 |
| 更少更精 | 数据层：规模换成质量 | 训模型的人 |
| Reflexion | 推理期：失败变成经验 | 写框架的人 |
| DART | 训练期：两种能力解耦 | 训模型的人 |

**只有 Reflexion 那条是推理期的**。也就是说：如果你不打算重训模型，上面五条里有四条你用不上。

那推理期能做什么？——**改契约**。这就是第三节的内容。

---

## 三、关键设计考量

这一节是全文的重心。每一条都是我们在自己实现里被迫回答过的问题。

### 3.1 描述是写给模型读的文档，不是写给人看的注释

工具描述的唯一读者是模型。这是它和普通代码注释最根本的区别。

普通注释写「这里为什么这么写」，因为读代码的人已经有上下文了。工具描述写「**这个东西是干什么的、什么时候该用它**」，因为读者对这个工具一无所知，而且是模型。

有三个后果：

**一、注释里的行话要清掉。** 我们仓库里 `spawn_agent` 的**模型看得见的**字符串上落了**五处**内部迭代痕迹（**剥掉注释之后数出来的**）：**工具自己的描述里两处**「Prior round:」——一处讲 `role` 怎么选、一处讲 `background=true` 怎么用；**`role` 参数**开头是「Prior round role preset: 'explore' (read-only), 'general-purpose' (default), 'coder' (write-focused, no web).」；**`background` 参数**开头是「Prior round: if true, the subagent runs in the background.」；**`agent_name` 参数**的描述直接以一个内部迭代编号开头。⇒ ★ **「Prior round」对我们有意义（它标着这是哪一轮加的），对模型毫无意义**，它只会占掉 token 并稀释后面那句真正有用的枚举。**这类东西每多一个，描述的信噪比就低一截。**

**二、描述要写「什么时候用我」，不只写「我是什么」。** 模型做的是选择，不是查字典。`subagent_retry` 的描述除了说自己干什么，还把**不该用它的情况**写清楚了：「Refuses RUNNING (cancel first), COMPLETED (spawn fresh instead), and unknown jobIds」——把这两种情况在描述里点名，模型就不必靠试错去发现。

**三、描述和实现必须一致，不一致的时候按实现改。** 这条我们踩过：`bash` 工具的描述里曾经写着「Default timeout 30s」，而同一份 schema 里的 `timeout_ms` 写的是「Default 180 000 (3 min)」，代码里的真实默认值也是 180 秒——**描述是改超时值时忘了同步的那一份拷贝**。这不是笔误级的小事——**描述里的数字会直接变成模型对时长的预期**，一个预期 30 秒实际跑 180 秒的工具，会让模型在构建类命令上提前放弃。⇒ **后来的修法不是把那个数改对，是消灭那份拷贝**：默认超时只留在一个常量里，描述、参数 schema、报错文案**全部由它算出来**（4.7）。

### 3.2 枚举值要机器可校验

回到 1.3 和 1.4 那个结论：**闭集约束要写在 schema 的机器可读位置**。

我们现在的状况是混合的：`file_write.mode` 有 `enum`，`todo_write.status` 只有描述里的散文，`spawn_agent.role` 更是两头都没有——描述里列了三个合法值，而代码对未知值**静默降级**成默认的 `general-purpose`。

这三种处理方式对应三种后果：

| 写法 | 模型填错时 | 谁发现 |
| --- | --- | --- |
| `enum` + 校验 | 调用前被拦下，报错精确到字段 | 校验层 |
| 只有描述里的散文 | 调用前拦不住，工具执行到那行才发现 | 工具自己 |
| 描述里列值 + 静默降级 | **没有任何人发现** | 没有 |

第三种最危险：`spawn_agent(role="explorer")` 会被当成 `general-purpose` 正常执行——而这两个角色的工具策略不同（explore 是只读的）。模型以为自己派了个只读侦察兵，实际派出的是一个能改文件的。

**降级可以，但必须留痕。** 静默降级会把契约错误变成行为差异，而行为差异没有报错可查。

### 3.3 必填项要少，而且每一个必填项都是一次失败机会

`spawn_agent` 的 schema 里，`required` 是 `("prompt", "multi_step")`——`multi_step` 是必填的，尽管它的描述写着「Default false (single-shot, text-only)」。

这个设计是故意的，而且值得辩护：**我们要求模型显式声明子代理的能力边界，而不是让它靠默认值。** 一个默认就能改文件的子代理，和一个必须写 `multi_step=true` 才改文件的子代理，在模型的心智模型里是完全不同的东西。前者模型不会去想要传这个参数，后者模型每次都会看见它。

但代价也是真的：**必填项每多一个，就多一次「模型忘了填」的机会**，而每一次机会都要消耗一轮往返。我们的取舍是：凡是「填错了会改变行为语义」的字段，一律必填；凡是「填错了只是默认值」的字段，一律可选。

按这个标准回看，`todo_write` 里子任务的 `id` 必填是有问题的——它不改变行为语义，只是一个句柄。

### 3.4 参数错了要报错，而且报错要能教会模型下次改对

这是本节最核心的一条。

**参数错了不报错，是最贵的省事。** 引擎把参数原样丢给工具，工具内部发现不对，返回一句 `invalid status: done`。模型看到这句，大概率原样再发一次——它只知道「错了」，不知道「哪错了、该填什么」。我们实测过这个循环：模型在 transcript 里写下「我这次会写上这个参数」，然后发出一个一模一样的空调用。

所以我们的报错做了三件事：

**一、区分两种不同的错。** 「这次调用一个参数都没带」和「带了参数但少了其中一个」，对模型来说是两种完全不同的处境，需要两种措辞。前者经常不是模型忘了，而是**上游把 arguments 丢了**——我们实测到这种形状的调用 21 次里有 21 次是空的，而且 id 是在上游铸的。

**二、把 schema 自己的描述回灌给模型。** 报错里逐个列出缺失字段，并附上它在 schema 里声明的类型和描述。模型不需要回头翻 prompt，就知道自己漏了什么。

**三、给一个可以照抄的形状。** 报错里带一段 `tool_use` 的 JSON 骨架，必填字段用占位符填好。模型本来就用 JSON 思考，给形状比给散文有用。

**四、给停止规则。** 最后一句是「如果你定不出这个值，就停下来问用户」，以及「如果参数一直是空的，别再重发同一个调用，换个工具或者告诉用户你在做什么」。**报错不只教模型怎么改对，还要教它什么时候别改了**——这是把循环检测器的工作前移到了单次报错里。

### 3.5 引擎不重试：把错误还给模型，把「连续空转」交给循环检测器

我们**不做**自动重试。参数错了，引擎不替模型猜一个值再跑一遍——它把错误当成这次工具调用的结果，原样还给模型，让模型自己决定下一步。

这不是省事，这是分工：**参数值是模型的意图，引擎替它猜就等于替它决策。** 引擎该管的是「它是不是在原地空转」。

具体地说，连续两次发出空参数调用，循环检测器就硬停这次运行。阈值是 2，不是 3——因为等到第三次，用户已经在界面上看了三张没用的工具卡片了。引擎不重试，但**引擎负责在模型陷进去之前把它拽出来**。

这也意味着「重试几次」这个问题在两个层面有不同答案：引擎层 0 次（不替模型重试），模型层不设上限（模型可以自己发很多次），但循环检测器会在第 2 次连续空转时终止整轮。

### 3.6 工具数量：裁剪要裁在选择空间上，不是权限上

回到 1.2。我们现在的裁剪（`ProfileRegistry.prune`）砍的是权限，模型的选择空间基本没变。

```java
    public static List<Tool> prune(List<Tool> pool, Profile profile) {
        if (pool == null || pool.isEmpty() || profile == null) return pool;
        if (!profile.prunes()) return pool;
        Set<String> allowed = profile.allowedTools();
        Set<String> denied = profile.deniedTools();
        List<Tool> out = new ArrayList<>(pool.size());
        for (Tool t : pool) {
            String n = t == null ? null : t.name();
            if (n == null) continue;
            if (denied != null && denied.contains(n)) continue;
            if (allowed != null && !allowed.contains(n)) continue;
            out.add(t);
        }
        return List.copyOf(out);
    }
```

这段代码的两半都很干净，而且**模型看到的和执行器能查到的是同一个池子**——被裁掉的工具不是「看不见」，是**根本查不到**，调用会以「本轮不可用」失败。

缺的是第三种裁剪：**按相关性裁**。比如一个「只读问答」姿态，只暴露读工具和搜索工具，把 todo、agent、论文兼容那一族全收起来。现在的 deny 集合做不到这一点，因为 deny 集合是按**权限**列名的，不是按**语义域**列名的。

我们没有做这个裁剪，是有意的取舍：MCP 可以在运行时往池子里加工具，一个按语义域的白名单会把所有 MCP 工具（哪怕是只读的）一起关掉。**deny 列表是诚实的代价，代价是每个可能改状态的工具都得被点名。**

### 3.7 返回值格式契约：结构化的东西别塞进自由文本

工具返回给模型的东西，格式应该和它的语义匹配。

我们的工具返回值最终都是**自由文本**：`ToolResult` 里装的是 `Object`，但落到模型面前是它的字符串形式。多数时候这是对的——`file_read` 返回文件内容，本来就是文本。

但有些返回值本质上是结构化的：后台 job 的状态、`todo_write` 之后的列表条目、`subagent_status` 的结果。它们的形状是稳定的、模型需要按字段去读的，把它们渲染成一句散文，模型就得再做一次信息抽取——而这一步它经常做错。

更麻烦的是**错误**。我们的工具用 `ToolResult.error(...)` 返回错误，错误消息是自由写的：有的带字段名，有的不带；有的说「缺什么」，有的说「你这是在干什么」。模型无法从消息的形状里推断出「这是可重试的参数错误」还是「这是不可重试的业务拒绝」。

我们的做法目前是**用措辞承担结构**：约定「fix: ...」开头的是「按这个改就能重试」，其余是「别重试了，换个思路」。这是弱结构——能管用，但靠的是约定，不是类型。

**该做而没做的**：给工具结果加一个机器可读的字段（比如 `kind: validation_error | permission_denied | tool_output`），让模型能按类型分支处理。现在还做不到，因为 `ToolResult` 的契约是一个 `Object` 加一个 `isError` 布尔。

### 3.8 近义工具：名字前缀 + 描述里的边界句

当一个语义域里有多个工具时，命名要有**前缀**，描述里要有**边界句**。

我们这一族的现状是：

- `spawn_agent` / `subagent_status` / `subagent_list` / `subagent_retry` / `subagent_cancel` —— 前缀 `subagent_` 统一了「后台 job」这一族，`spawn_agent` 是入口。
- `list_agents` / `create_agent` / `update_agent` / `delete_agent` —— 前缀统一了「agent 定义」这一族。

**但两组撞在了同一个词上。** `list_agents` 和 `subagent_list` 从名字上分不出「定义 vs 实例」。模型要读两段描述才能分辨，而两段描述里都有 "agent"。

这正是 1.1 那个真实事故的结构成因。规则应该是：**当两个工具的语义域共享一个名词时，其中一个必须改名，或者在描述里显式写出「我列的不是 X」**。我们目前只在描述里写了后者（`list_agents` 的描述第一句就把「可以派发给谁」讲清了），没有做前者。

### 3.9 工具集要能被枚举、计数、测试

最后一条工程约束：**工具集必须是一个可数的清单，而不是一团散落的注册代码。**

我们把它钉在一个地方（`StandardTools.all()`），并且用一个测试把数量钉死：

```java
        assertEquals(24, StandardTools.all().size(),
                "StandardTools count drifted — review TUI palette and classifiers");
```

注释把 24 拆成「23 + 后加的 1 个」，新加的那个工具叫 `history_search`；下面一行还留着更早的拆法「17 historical + 6」（后面列出了那 6 个工具的名字），末尾一句是「Bump on purpose, not by accident」。

这条约束的价值在于：**它把「加一个工具」变成一件需要被讨论的事**。加工具要同时过三关——界面调色板、权限分类器、计数断言。工具一多，最先出问题的不是模型，是这一堆跟着工具名走的契约（回到 3.1 那个「名字是主键」）。

---

## 四、AetherCode 的实现

这一节讲我们自己的东西，口吻是「我们」。所有「在跑 / 没在跑」的判断都从六个入口（五个模块的 `Main` 加 `DaemonRunner`）出发，沿类名引用做传递闭包，只认 `new` / `builder()` / `of*(...)` 这些构造点。

```mermaid
graph TD;
    A["StandardTools.all()<br/>24 个"] --> P["会话工具池<br/>36 个静态工具"];
    B["PaperCompatTools.buildAll()<br/>8 个"] --> P;
    C["WorkingMemoryTools.all()<br/>4 个"] --> P;
    D["MCP 服务器<br/>运行时装入"] --> P;
    P --> E["按本轮姿态裁剪<br/>ProfileRegistry.prune"];
    E --> F["prompt 里的工具表<br/>只有名字 + 描述"];
    E --> G["执行器里的工具查找<br/>被裁掉的查不到"];
    F --> H["模型发出 tool_use"];
    H --> I["参数校验<br/>ToolParamValidator"];
    I --> J["工具执行"];
    J --> K["结果回到模型<br/>自由文本"];
```

### 4.1 工具池是怎么装起来的

生产路径上，工具池在 `org.aethercode.cli.Main.buildEngineForSession` 里装配：

```java
        List<Tool> pool = new ArrayList<>(StandardTools.all());
        pool.addAll(new org.aethercode.orchestration.papercompat.PaperCompatTools().buildAll());
        // working-memory tools. The prior round created the
        // WorkingMemoryBuffer but no one was writing to it. These
        // 4 tools let the model actively curate its own per-query
        // scratchpad (TODO / EVIDENCE / PLAN_STEP / etc).
        pool.addAll(org.aethercode.memory.tools.WorkingMemoryTools.all());
```

**在跑**。构造点：CLI 的 `Main.buildEngineForSession` → `StandardTools.all()`（24 个）、`PaperCompatTools.buildAll()`（8 个）、`WorkingMemoryTools.all()`（4 个），外加 `McpManager.loadInitial` 装进来的 MCP 工具。**36 个静态工具 + 运行时装载的 MCP 工具。**

同一套装配被守护进程复用：`DaemonRunner` 把 `Main.buildEngineForSession` 当作造引擎的规范实现传给 `SessionManager`。

其余四个入口的情况要分开说：

- **A2A 模块**：`Main` 起的是 `A2AServer`，处理器是 `A2AServer.echoHandler()`。**这条路径上没有工具池。**
- **ACP 模块**：`Main` 走 `TestAgentFactory.createDefault()`，而它包的是一个占位图（`StreamingStateGraph.Unsupported`）。**这条路径上也没有真实工具池。**
- **code 模块**：`Main` 走 `MainCli.main`，而 `MainCli.main` 是一个**桩**——**方法**注释写「Stub CLI entry point. Currently prints a notice and exits」，方法体只有一行 `System.err.println("deepagents-code CLI is not yet wired. …")`。它定义的**另一套 12 个工具**（`ls` / `read_file` / `write_file` / `edit_file` / `delete` / `glob` / `grep` / `execute` / `web_search` / `fetch_url` / `ask_user` / `task`）**类在，但没有任何入口装配它们**，`aethercode-code` 也不被任何模块依赖。**不在生产路径上。**
- **talon 模块**：`Main` → `DeepAgentRuntime` → `CreateDeepAgent.createDeepAgent` → `FilesystemMiddleware` + `SkillsMiddleware`。**在跑，走的是 deepagents 那一套命名（`read_file`）。**

所以「36 个工具」这句话有前提：**它是 CLI / 守护进程这条生产路径上的数字**。而且仓里同时**存在**两套工具词汇表——CLI 是 `file_read` / `web_fetch` / `ask_user_question` / `spawn_agent` / `bash`，code 模块是 `read_file` / `fetch_url` / `ask_user` / `task` / `execute`。这不是笔误，是两个运行时的历史包袱；但它意味着**「工具名」这个主键在仓里不是全局唯一的**——哪怕 code 那套现在没人用，它也照样占着名字。

### 4.2 schema 是手写的 JSON，不是注解生成的

我们的工具 schema 是**手写的 Map**，用几个小helper拼出来：

```java
    /** Build a JSON-schema object with the given required properties. */
    public static Map<String, Object> objectSchema(LinkedHashMap<String, Map<String, Object>> properties,
                                                    String... required) {
        Map<String, Object> schema = new LinkedHashMap<>();
        schema.put("type", "object");
        schema.put("properties", properties);
        if (required != null && required.length > 0) {
            schema.put("required", java.util.Arrays.asList(required));
        }
        return schema;
    }
```

字符串参数的 helper 只有两个键：

```java
    /** Property descriptor for a string-typed argument. */
    public static Map<String, Object> stringProp(String description) {
        Map<String, Object> p = new LinkedHashMap<>();
        p.put("type", "string");
        if (description != null) p.put("description", description);
        return p;
    }
```

**在跑**。构造点：`Tools.objectSchema` / `Tools.stringProp` 被 23 个标准工具和 8 个论文兼容工具各自调用（24 个标准工具里只有 `subagent_list` 例外，它直接手写了一份空 properties，没走 helper）。

这个设计的含义是：**`stringProp` 造出来的参数，天生只有「类型 + 描述」**。想让它多一个 `enum`，就得像 `FileWriteTool` 那样，手工往 Map 里塞键：

```java
        @SuppressWarnings("unchecked")
        Map<String, Object> modeSchema = (Map<String, Object>) schema.get("properties");
        ((Map<String, Object>) modeSchema.get("mode")).put("default", MODE_OVERWRITE);
        ((Map<String, Object>) modeSchema.get("mode")).put("enum",
                java.util.List.of(MODE_OVERWRITE, MODE_APPEND));
```

**代价**：加一个枚举值要动三处（helper 里没有 `enumProp`，每个工具自己塞），容易漏——而且漏了不会报错，只是这个参数从此只能靠描述约束。

好消息是 schema 本身是**纯数据**，可以被检查、被测试、被生成文档（`ToolDocGenerator` 能把一个工具集渲染成 Markdown 工具页）。

### 4.3 参数校验发生在执行器这一层

校验的位置在 `StreamingToolExecutor` 里，**在工具被调用之前**：

```java
    public static ValidationResult validate(Tool tool, Map<String, Object> input) {
        Objects.requireNonNull(tool, "tool");
        if (input == null) input = Map.of();
        Map<String, Object> schema = tool.inputSchema();
        if (schema == null || schema.isEmpty()) {
            return ValidationResult.ok();
        }
        var schemaResult = SchemaValidator.validate(schema, input);
        List<String> errors = new ArrayList<>();
        for (String e : schemaResult.errors()) {
            errors.add("[" + tool.name() + "] " + e);
        }
        String hookError = tool.validateInput(input);
        if (hookError != null && !hookError.isBlank()) {
            errors.add("[" + tool.name() + "] " + hookError);
        }
        return new ValidationResult(errors.isEmpty(), errors);
    }
```

底下是 `SchemaValidator`——一个自带的 JSON Schema 子集实现，支持 `type` / `required` / `properties` / `enum` / `pattern` / `minLength` / `maxLength` / `minimum` / `maximum` / `items` / `oneOf`。`enum` 是被真正执行的：

```java
            // enum
            Object enumSpec = s.get("enum");
            if (enumSpec instanceof List<?> enums) {
                boolean found = false;
                for (Object e : enums) if (Objects.equals(e, value)) { found = true; break; }
                if (!found) {
                    errors.add(path + ": value " + value + " is not in enum " + enums);
                }
            }
```

**在跑**。构造点：`StreamingToolExecutor` 在拿到许可之后、调用工具之前调 `ToolParamValidator.validate`；`ToolParamValidator` → `SchemaValidator.validate`。

**但这里有一条路径我们漏了。** 引擎有两条执行工具的路：

1. `StreamingToolExecutor` 这条——**有校验**。
2. spring-ai 适配器 `ToolAdapter` 那条——**没有校验**。它把模型的参数 JSON 解析成 Map，解析失败就返回空 Map，然后直接调工具：

```java
    private static Map<String, Object> parseJsonArgs(String s) {
        if (s == null || s.isBlank()) return Map.of();
        try {
            return MAPPER.readValue(s,
                    new com.fasterxml.jackson.core.type.TypeReference<Map<String, Object>>() {});
        } catch (Exception e) {
            return Map.of();
        }
    }
```

也就是说：**参数 JSON 畸形，在这条路上会被静默地变成「没有参数」**，然后由工具自己抛出一个笼统的错误。这条路现在由 `SpringAiChatClient` 装配（`ToolAdapter.adapt`），是**在跑**的代码路径，但它不走 `StreamingToolExecutor` 的校验。

这是我们该修而没修的第一处。

还有一处顺序问题：执行器里**先查权限、再校验参数**。一次参数写错的调用，仍然会先走一遍权限判定——对 `bash` 这种要确认的工具，等于先打扰用户一次，再告诉他参数写错了。顺序应该反过来。

### 4.4 报错是当工具结果回去的，带骨架和停止规则

参数校验失败时，构造出来的错误消息是这样的（`StreamingToolExecutor.buildMissingParamError`）：

```java
        // worked example. Build a tiny {"key": "..."} object
        // for each required field. We don't try to fill in
        // the value — the model knows what command / file
        // path / pattern it wants to use; we just confirm
        // the shape.
        sb.append("expected tool_use shape (fill the placeholders):\n");
        sb.append("```\n");
        sb.append("{\"type\":\"tool_use\",\"id\":\"call_<unique>\",")
          .append("\"name\":\"").append(tool.name()).append("\",");
        sb.append("\"input\":{");
        boolean first = true;
        for (Object r : required) {
            String name = r.toString();
            String placeholder = placeholderFor(props, name);
            if (!first) sb.append(",");
            sb.append("\"").append(name).append("\":").append(placeholder);
            first = false;
        }
        sb.append("}}\n");
        sb.append("```\n");
        if (emptyCall) {
            sb.append("fix: re-emit the call with the FULL input object. ")
              .append("if the arguments keep arriving empty, STOP retrying and change your approach ")
              .append("(use another tool, or tell the user what you were trying to do) — ")
              .append("sending the identical call again cannot help.");
        } else {
            sb.append("fix: re-emit the call with the required field(s) filled in. ")
              .append("if you cannot determine the right value, STOP retrying and ask the user.");
        }
        return sb.toString();
```

**在跑**。构造点：`StreamingToolExecutor.buildMissingParamError`，由 `StreamingToolExecutor` 的两条分支（队列版与 sink 版）分别调用。

这段东西就是 3.4 那条原则的实现：形状、字段、类型、停止规则，一样不少。

### 4.5 工具表进 prompt，schema 走 API

我们给模型看的东西分两半，这是 3.6 之外另一条值得说的设计。

**prompt 里的工具表只有名字和描述**：

```java
    private static String toolingSection(List<Tool> tools) {
        StringBuilder sb = new StringBuilder("# Tools\n");
        if (tools == null) return sb.toString();
        for (Tool t : tools) {
            if (t == null) continue;
            sb.append("\n## ").append(t.name()).append("\n");
            sb.append(t.description()).append("\n");
        }
        return sb.toString();
    }
```

**schema 不进 prompt**，它跟着 `ChatClient` 的 tools 参数走到 provider，由 provider 渲染成 function calling 的 parameters。**在跑**。构造点：`SystemPrompt.toolingSection` → `SystemPrompt.withTooling` → `AetherCodeEngine.renderTurnPrompt`（传入的是本轮裁剪后的池子）；schema 那条路是 `ToolAdapter.adapt` → `FunctionCallback.getInputTypeSchema`。

我们曾经把 schema 也渲染进 prompt，后来去掉了：那份拷贝是从**全量池子**渲染的，而 API 那边给的是**裁剪后的池子**，于是模型读到一份过时的工具清单，去调了 API 根本没提供的工具——实测烧掉 48 次调用。

**但这里留了一个矛盾**：system prompt 里仍然有一句让模型去「Tools」小节查 per-tool JSON schema：

```java
                - The `input` object is MANDATORY and must contain every required
                  parameter from the tool's input schema (see the "Tools" section
                  below for the per-tool JSON schema). An `input: {}` is rejected
                  with "X is required" — the empty-object form is a parsing error
                  the user has hit before. If you find yourself writing an empty
                  `input`, stop and re-read the tool's required params.
```

而那个小节里**没有 schema**——上面那段 `toolingSection` 只写了名字和描述。模型被指向一处不存在的东西。这是我们该修而没修的第二处。

### 4.6 同一套工具里的三套状态词表

这是我们该修而没修的第三处，也是最实的一处。

`todo_write` 的 schema 是这样写的（`TodoWriteTool.build`）：

```java
        Map<String, Object> subProps = new LinkedHashMap<>();
        subProps.put("id",       Tools.stringProp("Stable identifier. Reuse the same id across calls."));
        subProps.put("content",  Tools.stringProp("Short description of this business unit."));
        subProps.put("status",   Tools.stringProp("One of: pending, in_progress, completed, failed, skipped."));
        subProps.put("summary",  Tools.stringProp("Optional one-line summary written when the sub-task closes."));
        Map<String, Object> subSchema = new LinkedHashMap<>();
        subSchema.put("type", "object");
        subSchema.put("properties", subProps);
        subSchema.put("required", List.of("id", "content", "status"));

        Map<String, Object> subs = new LinkedHashMap<>();
        subs.put("type", "array");
        subs.put("description", "Optional sub-tasks (business-concept units) under this top-level todo.");
        subs.put("items", subSchema);

        Map<String, Object> itemSchema = new LinkedHashMap<>();
        itemSchema.put("type", "object");
        Map<String, Object> itemProps = new LinkedHashMap<>();
        itemProps.put("content",     Tools.stringProp("Short description."));
        itemProps.put("status",      Tools.stringProp("One of: pending, in_progress, completed, cancelled, skipped."));
        itemProps.put("active_form", Tools.stringProp("Present-tense form shown to the user."));
        itemProps.put("subtasks",    subs);
        itemSchema.put("properties", itemProps);
        itemSchema.put("required", List.of("content", "status"));
```

现在把三个地方的合法值列出来放在一起看：

**顶层 todo 的 status**（`TodoWriteTool.isStatus`）：

```java
    private static boolean isStatus(String s) {
        return s != null && (s.equals("pending") || s.equals("in_progress") || s.equals("completed")
                || s.equals("cancelled") || s.equals("skipped"));
    }
```

**子任务的 status**（`TodoWriteTool.isSubTaskStatus`）：

```java
    private static boolean isSubTaskStatus(String s) {
        return s != null && (s.equals("pending") || s.equals("in_progress")
                || s.equals("completed") || s.equals("failed") || s.equals("skipped"));
    }
```

**`sub_todo_write` 的 status**（`SubTodoWriteTool.isValidStatus`）：

```java
    private static boolean isValidStatus(String s) {
        return s != null && (s.equals("pending") || s.equals("in_progress")
                || s.equals("completed") || s.equals("failed") || s.equals("skipped")
                || s.equals("cancelled"));
    }
```

对一下：

| 出现在哪 | 合法值 |
| --- | --- |
| `todo_write` 的顶层 `status`（schema 描述） | pending, in_progress, completed, **cancelled**, skipped |
| `todo_write` 的顶层 `status`（代码） | 同上，5 个，一致 |
| `todo_write` 的子任务 `status`（schema 描述） | pending, in_progress, completed, **failed**, skipped |
| `todo_write` 的子任务 `status`（代码） | 同上，5 个，一致 |
| `sub_todo_write` 的 `status`（schema 描述） | pending, in_progress, completed, failed, skipped（**5 个**） |
| `sub_todo_write` 的 `status`（代码） | 上面 5 个 **加上 cancelled**，6 个 |

也就是说：**同一个「子任务状态」概念，两个工具给出两套合法值集，其中一套比自己的说明多一个值。** 一个模型如果照着 `sub_todo_write` 的描述去写 `cancelled`，会被拒绝（描述里没有这个值，它不知道该写）；如果它从 `todo_write` 那边学到 `cancelled` 是合法的、然后写进 `sub_todo_write`，代码会接受——**同一个语义在两处宽严不一**。

而更根本的问题是：**这些合法值集一共有六份，散落在六个地方**（两个 schema 描述、两组代码判定、system prompt 里还有一份——prompt 告诉模型 todo 的 status 是「`pending` / `in_progress` / `completed`」，只有三个）。没有 `enum`，就没有单一真相源。

修法很直接：给这三个 status 都加 `enum`，然后让三处判定都从 schema 读。**一份数据，三处引用。**

### 4.7 描述与实现曾经有三处对不上

除了状态词表，仓里还有三处「描述与实现对不上」。**一处这一轮关掉了，两处还开着**：

**一、`bash` 的超时（这一轮关掉了）。** 早前 schema 与描述**各写了一份超时值**：
schema 写「Default 180 000 (3 min)」，描述写「Default timeout 30s」，
而代码里的真实默认值是 180 秒——**模型读的是描述那份**。
⇒ **现在的修法不是把那个数改对，是消灭那份拷贝**：默认超时只留在一个常量里
（`BashTool.DEFAULT_TIMEOUT_MS`，180 000），参数 schema 与工具描述**全部由它算出来**。

参数 schema 那一处：

```java
        props.put("timeout_ms", Tools.intProp("Optional timeout in milliseconds. Default "
                + DEFAULT_TIMEOUT_MS + " (" + (DEFAULT_TIMEOUT_MS / 60_000) + " min)."));
```

工具描述那一处：

```java
                "Run a shell command. Returns stdout, stderr, and exit code. Default timeout "
                + (DEFAULT_TIMEOUT_MS / 1000) + "s. " +
```

⇒ **描述里再也找不到一个字面量的超时值**。同类抄了两遍的六个工具
（`glob` / `grep` / `web_search` / `scholar_search` / `web_fetch` / `history_search`）也一起收了。
⇒ ★ **这一条真正值钱的地方不是那个数，是「谁在算」**：**一个数写两遍就是两份真相，
而漂掉的那份恰好是没人读两遍的那份**——模型只读描述，于是模型读到的是过期值。

**二、`spawn_agent` 的描述里有内部迭代痕迹 —— 一共五处。** 工具自己的描述里两处「Prior round:」，`role` 与 `background` 两个参数的描述各以「Prior round」开头，`agent_name` 参数的描述直接以一个内部迭代编号开头。模型读到的就是这些字符串。

**三、system prompt 指向一处不存在的 schema**（4.5 已经说过）。

这三处的共同点是：**它们都不会让引擎报错**。描述错了、描述过时了、描述指向了空处，引擎照常运行，模型照常读。这就是「描述是契约」这件事的难处——**契约的违约方是沉默的**。⇒ ★ **第一处被关掉的方式，正好说明了为什么难**：它不是靠一次人工同步关掉的，是靠**消灭那份拷贝**（描述由常量算出来）再加一道门禁（描述不得重抄常量的值）——**人只来得及同步一次，机器才管得住每一次**。

### 4.8 工具名是权限契约的主键

最后说一处我们特意用测试钉住的约定。

工具名同时是三张表的键：

- `ProfileRegistry` 的 deny 集合（按名字裁剪工具池）；
- `DefaultMatrix` 的权限矩阵（`file_read` 一律放行、`file_write` 命中 `.aethercode/**` 一律拒绝）；
- `OpKindDetector` 的分派（把一次调用判成读、写、改、列、执行）。

```java
        return switch (t) {
            case "file_read" -> OpKind.READ;
            case "file_write" -> detectFileWrite(in, projectRoot);
            case "file_edit", "notebook_edit" -> OpKind.MODIFY;
            case "bash", "shell" -> detectBash(in);
            case "glob" -> OpKind.LIST;
            case "grep" -> OpKind.LIST;
            case "web_fetch", "web_search" -> OpKind.READ;
            default -> OpKind.EXEC;
        };
```

注意这个 `default` 分支：任何没被点名的工具，一律按「执行」处理。好在权限判定**先看工具自己的 `isReadOnly(input)`**——只读工具直接放行，不进矩阵。所以新增一个只读工具不需要改矩阵；新增一个会改状态的工具，则默认要问用户。

**这是有意的取舍**：权限的第一原则是工具自己声明的 `isReadOnly`，矩阵只负责路径级的细化。代价是 `OpKindDetector` 里那串名字又是一份需要同步的清单。

我们为 deny 集合留的测试，断言的是「姿态点名的工具必须真实存在」——因为**打错字会让裁剪静默失效**，症状是「只读姿态下 agent 写了文件」，而日志里什么都没有。

### 4.9 还没到位的

如实列出来：

1. **枚举值没有机器可校验。** 除 `file_write.mode` 外，所有闭集参数都只写在描述里。`status`、`role` 都属于这一类。
2. **同一个语义有两套词表。** 4.6 那六份状态合法值没有单一真相源；`sub_todo_write` 接受的 `cancelled` 它自己的描述里没有。
3. **角色参数静默降级。** `spawn_agent(role=...)` 传了未知值会静默变成默认角色，工具策略随之改变，没有任何提示。
4. **一条执行路径没有参数校验。** spring-ai 适配器那条路不经过 `ToolParamValidator`，参数 JSON 畸形会被静默变成空参数。
5. **权限判定在参数校验之前。** 参数写错的调用仍然先走一遍权限确认。
6. **裁剪只裁权限，不裁选择空间。** 模型每轮仍然面对二十几个工具；按语义域裁剪的那一版没做。
7. **prompt 指向一处不存在的 schema。** 4.5 那个矛盾还在。
8. **（部分修好）描述与实现不同步没有检查。** 早前 `bash` 的超时就是活例子：仓里既没有比对描述和代码常量的机制，也没有测试盯住它。⇒ **现在有一道通用门禁**：先剥注释，再断言「描述不得重抄常量的值、说出来的默认值必须是那个常量」，并配一条按符号取真相的运行时测试；`bash` 那个活例子本身也修好了（描述由常量算出来，4.7）。⇒ **但这道门禁只管「默认值」这一类**：描述里的其它漂移它看不见——`spawn_agent` 那**五处**内部迭代痕迹（4.7 第二处）、system prompt 指向一处不存在的 schema（第 7 条）都还开着。
9. **两套工具词汇表并存。** CLI 是 `file_read` / `web_fetch` / `ask_user_question` / `spawn_agent` / `bash`，code 模块是 `read_file` / `fetch_url` / `ask_user` / `task` / `execute`。**两套都在仓里，但只有 CLI 那一套在生产路径上**——code 模块的入口是个打印「not yet wired」的桩。
10. **返回值没有结构化契约。** 工具结果是一个 `Object` 加一个 `isError` 布尔；错误消息靠措辞区分「可以重试」和「别重试」。
11. **（未修）按需暴露只做了一半。** 技能（skill）确实是渐进披露的——模型只看名字和描述，正文按需读（实现见 `SkillRegistry.renderSystemPromptBlock`）。但它跟「工具」不是一个体系：技能没有 schema、没有参数、没有校验，正文是在子会话的前言里注入的。**技能是按需暴露的能力，不是工具。** 这条边界我们目前是清楚的，但它意味着「工具契约」的那套方法在技能那边用不上。
12. **反思回路没有接进生产路径。** `SelfCorrectionLoop` 这个类在仓里，构造点全在测试代码里（`aethercode-orchestration` 与 `aethercode-evals` 的 `src/test`）⇒ **生产代码里有引用、没有构造点**：`src/main` 里 `orchestration/runtime` 那个 `AgentRuntime` 持有它（字段、getter 与 Builder 的 setter）、`RuntimeTrace.absorb` 把它的结果折进轨迹，但 `src/main` 里没有任何地方造它 ⇒ **走不到生产路径上**。2.4 那条路线——把失败变成经验——我们目前只有框架，没有接线。
13. **工具级超时兜底没有。** 仓里曾经有个 `ToolTimeoutEnforcer`（默认 60 秒，可按工具名覆盖），但除了它自己和它的测试没有第二个构造点。它后来连同那套没人用的遗留 hook 机制一起被删掉了。⇒ 结论和删之前一样，只是仓里不再躺着一个看着像「引擎侧有超时兜底」的类：**引擎侧没有任何工具级超时兜底**；`bash` 的 180 秒超时是工具自己实现的，超时上限也只存在于 `bash` 这一个工具里。

技能那块的具体形状是这样的：只给名字和描述，描述过长就截断，正文另存、按需再读。

```java
    public String renderSystemPromptBlock() {
        List<SkillMeta> all = list();
        if (all.isEmpty()) return "";
        StringBuilder sb = new StringBuilder();
        sb.append("\n\n<available_skills>\n");
        for (SkillMeta m : all) {
            sb.append("<skill>\n");
            sb.append("<name>").append(escapeXml(m.name())).append("</name>\n");
            String desc = m.displayDescription();
            // Truncate very long descriptions so the system prompt
            // doesn't bloat; the full text is in getBody().
            if (desc.length() > 240) desc = desc.substring(0, 237) + "...";
            sb.append("<description>").append(escapeXml(desc)).append("</description>\n");
            sb.append("</skill>\n");
        }
        sb.append("</available_skills>\n");
        return sb.toString();
    }
```

---

## 五、小结

工具调用的难点从来不在「能不能调」。JSON Schema 能写、function calling 能发、错误能捕获，这些都是工程问题。

难的是**调对**，而它落在两件事上：

**一，契约本身。** 描述是给模型读的文档，措辞就是行为；枚举值要写在机器能读的位置，否则约束只是散文；必填项每一个都是一次失败机会；名字是三张表的主键，改名要改三处。

**二，报错的质量。** 「invalid status」是一句日志，「哪个字段错了、期望什么形状、连续两次空转就停下来问人」是一次教学。模型不会因为引擎报错而变聪明，它只会因为报错写得好而少错一次。

五条技术路线里，四条要重训模型，只有 Reflexion 那条是推理期的。所以对绝大多数人来说，**能动的只有契约**——而契约的每一处改动，都比再加一个工具便宜得多。

我们接下来要做的事很具体：给所有闭集参数加 `enum`，让状态词表收敛成一份；把描述里的内部迭代痕迹清掉，给描述和代码常量之间加一条测试；把 spring-ai 那条路径的校验补上；把「先查权限、后校验参数」的顺序倒过来。

调得准，比调得多难。

---

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 工具描述里说出来的默认值现在由常量算出来：`BashTool.DEFAULT_TIMEOUT_MS`（180 000）是唯一一份，参数 schema 与工具描述都从它派生，**描述里没有字面量的超时值**；同类的 `glob` / `grep` / `web_search` / `scholar_search` / `web_fetch` / `history_search` 一并收掉；另有一道通用门禁断言「描述不得重抄常量的值」 | AetherCode 仓库 `aethercode-tools` 模块的 `BashTool.build` 与 `GlobTool.build` |
| 工具调用的失败分「选错工具」与「用错工具」两类；后者取决于约束是写成机器可读的形式还是只有人能读的形式 | 本文第三节，AetherCode 仓库 `aethercode-core` 模块的 `ToolParamValidator`、`SchemaValidator` 与 `aethercode-tools` 模块的 `TodoWriteTool.build` |
| 把工具说明书当成可验证对象：ToolBench 查询质量总分 52.7% → 98.8%，API-call 质量 25.6% → 81.3%；11,302 个 API 处理为 6,770 可用 + 6,334 补全文档 + 4,500+ 模拟兜底 | [Tool-MVR: Advancing Tool-Augmented Large Language Models via Meta-Verification and Reflection Learning](https://arxiv.org/abs/2506.04625)（KDD 2025，同行评审，DOI 10.1145/3711896.3736835） |
| 把工具返回的错当训练信号：RefineToolBench 错误修复率 9.1% → 58.9%，识别率 11.2% → 67.5%；基座模型（29.7% / 35.4%）反而高于被静态模仿训练过的模型 | 同上，Table 4 |
| 更少更精的数据：15,390 条训练样本超过 73,423 条；StableToolBench 通过率 83.8%，比 ToolLLM 高 23.9 个百分点、比 GPT-4 高 15.3 个百分点；每任务 3.48–3.99 次 API 调用，比 ToolLLM 少 37.4%、比 GPT-4 少 31.4% | 同上，Table 2 与 §4.7 |
| 把标量反馈放大成可执行的第一人称文本：ALFWorld 134 个环境完成 130 个；HotPotQA 提升 20%；HumanEval pass@1 91.0；反思记忆上限 ALFWorld 3 条、编程 1 条 | [Reflexion: Language Agents with Verbal Reinforcement Learning](https://arxiv.org/abs/2303.11366)（NeurIPS 2023，同行评审；本地底本为 arXiv v4，首页标 "Preprint. Under review."） |
| 假阳性率的表与正文不一致（Table 2 的 FP 0.16 / 0.01 对正文的 16.3% / 1.4%）；HumanEval 基线正文 82% 对表 0.80 | 同上，Table 2 与 §4.3 |
| 推理能力与工具能力解耦：7 个 QA 基准上平均提升 6.35%+（复算 (10.2+6.3+6.6+2.4)/4 = 6.375 个百分点）；干扰系数 λ 为负的题目占比 66.10% / 61.84% / 67.24%，但 Qwen2.5-3B 在 HotpotQA 上是 42.30% | [DART: Reasoning and Tool-use Compete in Agentic RL](https://arxiv.org/abs/2602.00994)（预印本，2026-02，未见同行评审） |
| 静态模仿学习会削弱模型固有的错误恢复能力；小模型靠反思变不强（starchat-beta 在 HumanEval Python 上 Baseline 与 Reflexion 同为 0.26） | Reflexion 同上，§4.3 与附录 A |
| AetherCode 的工具池装配、schema 手写方式、参数校验位置、错误消息形状、工具表裁剪、状态词表不一致、描述与实现的不同步（其中 `bash` 超时那一处已由常量派生修掉），以及「在跑 / 没在跑」的判定 | AetherCode 仓库：`aethercode-tools` 模块的 `StandardTools.all`、`TodoWriteTool.build`、`SubTodoWriteTool.build`、`AgentTool.build`、`FileWriteTool.build`；`aethercode-core` 模块的 `ToolParamValidator.validate`、`SchemaValidator.validate`、`ProfileRegistry.prune`、`StreamingToolExecutor.buildMissingParamError`、`StreamingToolExecutor.toolNotAvailable`；`aethercode-prompts` 模块的 `SystemPrompt.toolingSection`；`aethercode-sdk` 模块的 `AetherCodeEngine.renderTurnPrompt`；`aethercode-engine-springai` 模块的 `ToolAdapter.parseJsonArgs`；`aethercode-cli` 模块的 `Main.buildEngineForSession` |
