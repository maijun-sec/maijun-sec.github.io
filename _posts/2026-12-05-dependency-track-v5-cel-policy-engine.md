---
layout: article
title: "Dependency-Track v5 的 CEL 策略引擎：旧条件没被删掉，它们被编译成了 CEL"
date: 2026-09-03 13:20:00 +0800
tags: [SBOM, 策略引擎, 表达式]
categories: [软件供应链安全]
code_source: dependency-track
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：v5 把策略求值换成了 CEL（Common Expression Language）引擎。但这里有个容易被说错的点：**CEL 取代的是求值引擎，不是条件编写模型**——v4 的 `subject + operator + value` 结构化条件一个都没删，12 个算子一字未改，只多了一个 `EXPRESSION` subject。
>
> 那这些旧条件怎么接进 CEL 引擎的？答案是 Dependency-Track 自己写了一层**兼容层**：把结构化条件**编译成 CEL 源码**再求值。这篇把这一层拆开看——`policy/cel/compat` 包里有 16 个翻译器，`SEVERITY IS "HIGH"` 会被编译成 `vulns.exists(vuln, vuln.severity == "HIGH")`。
>
> 也如实说几处没对上的：文档列了 9 个自定义函数，源码注册了 10 个；ADR-016 写的优先级方向和实现相反；兼容层里有翻译器违反了它自己定的规矩。
>
> v5 系列第四篇。前三篇是[单一数据面](/2026/07/16/dependency-track-v5-single-data-plane/)、[持久化执行引擎](/2026/08/06/dependency-track-v5-durable-execution/)、[事务性发件箱](/2026/08/20/dependency-track-v5-transactional-outbox/)。

<!--more-->

## 一、问题：每加一个过滤维度就要改三次

v4 的策略编辑器长这样：一份**固定操作符**的条件列表，选一个 subject（许可证、版本、严重度……），选一个操作符（等于、不等于、大于……），填一个值。

这套模型够用，直到你想按内容过滤。ADR-017 把这件事说得很清楚：

> Users have long requested the ability to filter notifications based on their content. For example, an organization may only want to receive notifications for newly discovered vulnerabilities of `CRITICAL` or `HIGH` severity, or only for components matching a certain name pattern. The existing notification rule model supports filtering by project and tags, but has no mechanism for filtering by the properties of the notification itself.

「用户早就要求能按通知**内容**过滤了。比如一个组织只想要 `CRITICAL` 或 `HIGH` 严重度的新漏洞通知，或者只想要匹配某个名字模式的组件。现有通知规则模型支持按项目和标签过滤，但**没有按通知自身属性过滤的机制**。」

ADR-017 评估了两条替代路线，两条都被否了。

**第一条：给规则加专用过滤字段。**

> One approach would be to add dedicated filter fields to notification rules, such as a severity threshold dropdown or a component name input. This does not scale. Every new filter would require a schema migration, API changes, and corresponding UI work. As the number of filterable properties grows, the rule model and UI become increasingly complex and rigid.

「加一个严重度下拉框或者一个组件名输入框这样的专用字段。**这条路走不通**。每加一个新过滤器就要一次 schema 迁移、一次 API 变更、一轮 UI 工作。可过滤属性越多，规则模型和 UI 就越复杂、越僵硬。」

**第二条：把项目和标签过滤器扩展到内容属性。**

> This would conflate two fundamentally different concerns. Project and tag filters control which projects a rule applies to. Content filters control which notifications within those projects are relevant. Mixing the two makes the filtering logic harder to reason about and harder to extend.

「这会把**两件根本不同的事混在一起**。项目和标签过滤器决定一条规则**作用于哪些项目**；内容过滤器决定**这些项目里哪些通知相关**。混在一起，过滤逻辑更难推理、也更难扩展。」

**剩下的一条路**是 ADR-017 最后选定的：让用户直接写表达式。

## 二、约束

ADR-017 的 Context 结尾把需求压成了三句：

> What is needed is a mechanism that is expressive enough to cover arbitrary notification properties, does not require code changes when new properties are added, and is safe to evaluate in a high-throughput notification pipeline.

拆开是三条约束。

**约束一：表达力要覆盖任意属性。** 不是「覆盖我现在想到的几个」，是「覆盖任意」。

**约束二：新增属性时不用改代码。** 这条直接决定了技术选型——ADR-017 的理由里有一条是关键：

> Dependency-Track's notifications are defined as Protocol Buffer messages, and CEL has native support for Protobuf types. This means that all fields of a notification and its subject are **automatically available in expressions without any additional mapping or configuration**. When new fields are added to the notification schema, they become available in filter expressions immediately.

「Dependency-Track 的通知是 Protobuf 消息定义的，而 **CEL 原生支持 Protobuf 类型**。这意味着通知及其 subject 的**所有字段自动出现在表达式里，不需要任何额外的映射或配置**。当通知 schema 新增字段时，它们**立刻**就能在过滤表达式里用。」

**「不需要任何额外的映射或配置」** —— 这是整段选型里最值钱的一句。它意味着新增一个可过滤属性，改的是 Protobuf schema，不是引擎。

**约束三：语言本身要安全。**

> The language is designed to be fast, safe (no side effects, no I/O, no unbounded loops), and well-specified.

「这个语言被设计成快的、安全的（**无副作用、无 I/O、无无界循环**）、且有明确规约的。」

这三条正好对应 CEL 的三个特性，第五节会逐个展开。

## 三、做法：三个上下文，一套语法

### 3.1 CEL 在 v5 里用在三个地方

> Dependency-Track uses the Common Expression Language (CEL) in three places:
>
> * **Policy conditions**, evaluated against components or vulnerabilities to drive policy violations and analyses.
> * **Notification filters**, evaluated against notification subjects to control which notifications are dispatched.
> * **Workload identity binding conditions**, evaluated against the claims of a verified platform token to decide whether a workload may act as a service account. Available in 5.2.0 and later.

三个上下文：**策略条件**、**通知过滤**、**工作负载身份绑定条件**（5.2.0 起）。

但紧接着这句是本篇最该记住的边界：

> The contexts share the syntax described on this page, but expose **different variables, types, and custom functions**. The custom functions documented for policies (for example `depends_on`, `spdx_expr_allows`) are not available to notification filters or binding conditions, and the variables differ entirely.

「这三个上下文共享这一页描述的**语法**，但暴露**完全不同的变量、类型和自定义函数**。策略侧文档化的自定义函数（比如 `depends_on`、`spdx_expr_allows`）**在通知过滤和绑定条件里不可用**，变量也完全不同。」

**「同一套语言，三套世界」** —— 这不是实现偷懒，是刻意的隔离。通知过滤和绑定条件是给终端用户写的表达式，策略侧那些函数会暴露内部数据模型，不该出现在那个面上。

标准库这一层倒是共享的：

> Both contexts have access to the standard definitions of the CEL specification and the CEL strings extension, which adds functions like `charAt`, `indexOf`, `join`, `lowerAscii`, `replace`, `split`, `substring`, `trim`, and `upperAscii`.

策略侧额外注册自定义函数；通知过滤与绑定条件**一个都没有**。

### 3.2 策略条件的两套求值上下文

| 上下文 | 变量 | 求值粒度 |
| --- | --- | --- |
| 组件策略 | `component`（Component）、`project`（Project）、`vulns`（list(Vulnerability)）、`now`（Timestamp） | 项目内**每个组件**各跑一次 |
| 漏洞策略 | `component`、`project`、`vuln`（单个 Vulnerability）、`now` | 项目内**每个 finding** 各跑一次 |

文档说：

> The two contexts differ only in how they expose vulnerabilities. Component policies iterate over `vulns` (a list); vulnerability policies receive a single `vuln`. All custom functions documented below are available to both contexts.

「两个上下文只在**如何暴露漏洞**上有差别。组件策略遍历 `vulns`（一个列表）；漏洞策略拿到单个 `vuln`。下面文档化的所有自定义函数在两个上下文里都可用。」

### 3.3 策略的形状：条件 + ANY/ALL

> A policy carries one or more conditions and an operator that combines them. With operator `ANY`, a single matching condition raises a violation; with `ALL`, every condition must match.

一条策略带一组条件和一个组合算子。`ANY` 是**任一条件匹配就违规**，`ALL` 是**全部条件匹配才违规**。`ANY` 是默认值。

源码里就是两行（`CelPolicyEngine.evaluateComponentAgainstPolicies`）：

```java
            final boolean policyViolated =
                    switch (policy.getOperator()) {
                        case ANY -> !violatedConditions.isEmpty();
                        case ALL ->
                            violatedConditions.size()
                                    == policy.getPolicyConditions().size();
                    };
```

### 3.4 核心：旧条件被编译成了 CEL 源码

这是本篇最值得看的部分，也是我读完源码后最想纠正的一个说法。

**先看 ADR-043 的官方表述**（Accepted 2026-09-15）：

> The policy engine evaluates every condition as a CEL expression that returns `true` or `false`. Legacy subjects such as `EPSS`, `SEVERITY`, or `LICENSE` are **translated into CEL expressions** of the form `vulns.exists(vuln, vuln.epss_score >= 0.5)`. The `EXPRESSION` subject lets users write the CEL expression themselves.

「策略引擎把每个条件都当作一个返回 `true` 或 `false` 的 CEL 表达式来求值。**旧 subject（`EPSS`、`SEVERITY`、`LICENSE` 等）被翻译成 CEL 表达式**，形如 `vulns.exists(vuln, vuln.epss_score >= 0.5)`。`EXPRESSION` subject 让用户自己写 CEL 表达式。」

**「被翻译成 CEL 表达式」** —— 这就是「CEL 取代的是求值引擎，不是条件编写模型」的机制层面含义。

翻译器全在 `org.dependencytrack.policy.cel.compat` 包里。调度它们的是 `CelPolicyEngine` 里的一张表：

```java
    private static final Map<Subject, CelPolicyScriptSourceBuilder> SCRIPT_BUILDERS = Map.ofEntries(
            Map.entry(Subject.AGE, new ComponentAgeCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.COMPONENT_HASH, new ComponentHashCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.COORDINATES, new CoordinatesCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.CPE, new CpeCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.CWE, new CweCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.EPSS, new EpssCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.EXPRESSION, PolicyCondition::getValue),
            Map.entry(Subject.IS_INTERNAL, new InternalStatusCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.LICENSE, new LicenseCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.LICENSE_GROUP, new LicenseGroupCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.PACKAGE_URL, new PackageUrlCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.SEVERITY, new SeverityCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.SWID_TAGID, new SwidTagIdCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.VERSION, new VersionCelPolicyScriptSourceBuilder()),
            Map.entry(Subject.VERSION_DISTANCE, new VersionDistanceCelScriptBuilder()),
            Map.entry(Subject.VULNERABILITY_ID, new VulnerabilityIdCelPolicyScriptSourceBuilder()));
```

**16 个 subject，16 条映射**。注意 `Subject.EXPRESSION` 那一条——它不是某个翻译器，而是 `PolicyCondition::getValue`，也就是**用户写的 CEL 源码原样透传**，不经过任何翻译。

其余 15 条，每条一个翻译器。举个最直观的例子——`SEVERITY` 的翻译器全文：

```java
public class SeverityCelPolicyScriptSourceBuilder implements CelPolicyScriptSourceBuilder {

    @Override
    public String apply(final PolicyCondition policyCondition) {
        if (policyCondition.getOperator() == PolicyCondition.Operator.IS) {
            return """
                    vulns.exists(vuln, vuln.severity == "%s")
                    """.formatted(escapeQuotes(policyCondition.getValue()));
        } else if (policyCondition.getOperator() == PolicyCondition.Operator.IS_NOT) {
            return """
                    vulns.exists(vuln, vuln.severity != "%s")
                    """.formatted(escapeQuotes(policyCondition.getValue()));
        }

        return null;
    }
}
```

**一条 v4 语义的 `SEVERITY IS "HIGH"`，被编译成 `vulns.exists(vuln, vuln.severity == "HIGH")`。**

这行代码解释了三件事：

1. **为什么条件模型没被替换。** 用户填的还是「严重度 等于 HIGH」，但底层跑的是 CEL 表达式。
2. **为什么 `vulns` 在组件策略里是列表。** 旧语义是「这个组件**存在一个** HIGH 严重度的漏洞」，翻译成 CEL 就必须是 `exists` 而不是比较。
3. **为什么 `IS_NOT` 翻译成 `!=` 而不是 `not exists`。** 这是一个**语义变化**：v4 的 `IS_NOT` 大概率是「没有 HIGH 漏洞」，翻译后变成「**存在一个**非 HIGH 的漏洞」。这两个不等价——组件只要有一个 MEDIUM 漏洞，`IS_NOT HIGH` 就为真。

第 3 点是我从代码读出来的**推论**，官方文档没有明确说明 `IS_NOT` 的翻译语义是否与 v4 完全一致。记在这里，供读者自己判断。

再看最复杂的一个——`LICENSE`。它的翻译器里有一大段多级 fallback：

```java
    /// Expression to determine the effective component license expression
    /// to evaluate, matching v4's LicensePolicyEvaluator.
    ///
    /// Users should generally be steered to writing the CEL expressions
    /// themselves, and making the field selection explicit.
    static final String EFFECTIVE_COMPONENT_LICENSE_EXPR = """
            (component.resolved_license.id != ""
              ? component.resolved_license.id
              : (component.resolved_license.name != ""
                  ? component.resolved_license.name
                  : (component.license_expression != ""
                      ? component.license_expression
                      : (component.license_name != ""
                          ? component.license_name
                          : "unresolved"))))""";
```

注释里那句 "**matching v4's LicensePolicyEvaluator**" 很关键：**兼容层存在的目的就是逐字复刻 v4 的行为**，哪怕 v4 的行为本身未必正确——同一个文件里另一段注释就直说了：

> Again, this matches v4's LicensePolicyEvaluator, **which doesn't mean it's strictly correct**.

「同样，这与 v4 的 LicensePolicyEvaluator 一致，**但这不代表它严格正确**。」

### 3.5 CEL 的语言限制，以及它们怎么被补偿

CEL **不是图灵完备**：

> However, CEL is not Turing-complete. As such, it does *not* support constructs like `if` statements or loops (that is, `for`, `while`).

用宏补偿：

> As a compensation for missing loops, CEL offers macros like `all`, `exists`, `exists_one`, `map`, and `filter`.

**没有 null** 是更容易踩坑的一条：

> CEL does not have a concept of `null`. Accessing a field that is not set returns its default value (for example, `""` for strings, `0` for numbers, `false` for booleans), **which can lead to misleading matches**. Use the `has()` macro to check for field presence before accessing it.

「CEL 没有 `null` 这个概念。访问一个未设置的字段会返回它的默认值（比如字符串是 `""`、数字是 `0`、布尔是 `false`），**这可能导致误导性的匹配**。访问之前用 `has()` 宏检查字段是否存在。」

在安全场景里这条特别要命：一个没设 CVSS 向量的漏洞，`component.vulnerability.cvss_v3_vector` 求值得到空串，而不是「没有」——用 `== "AV:N/..."` 去匹配会得到 false（安全），但用 `!= ""` 去匹配会得到 true（**不安全**）。官方给的正确写法是：

```js
has(subject.vulnerability.cvss_v3_vector)
  && subject.vulnerability.cvss_v3_vector.matches(".*/AV:N/.*")
```

### 3.6 策略侧的自定义函数

文档列了 9 个：`depends_on`、`is_dependency_of`、`is_direct_dependency_of`、`is_exclusive_dependency_of`、`matches_range`、`spdx_expr_allows`、`spdx_expr_requires_any`、`version_distance`、`has_package_artifact_hash_mismatch`。

依赖图遍历支持 `re:`（RE2 正则）与 `vers:`（版本区间）两个前缀，但**可用字段是有选择的**：

| 字段 | `re:` | `vers:` |
| --- | :---: | :---: |
| `uuid` | | |
| `group` | ✅ | |
| `name` | ✅ | |
| `version` | ✅ | ✅ |
| `classifier` | | |
| `cpe` | ✅ | |
| `purl` | ✅ | |
| `swid_tag_id` | ✅ | |
| `is_internal` | | |

`matches_range` 支持 6 种版本方案（deb / generic / golang / maven / npm / rpm），组件哈希条件支持 13 种算法（MD5、SHA-1、SHA-256/384/512、SHA3-256/384/512、BLAKE2b-256/384/512、BLAKE3）。

### 3.7 v5 漏洞策略新增的几件事

v5 的**漏洞策略（vulnerability policy）**是相对 v4 的大幅加强。它带来几样新东西。

**优先级。** 多条策略命中同一个 finding 时：

> When two or more policies match the same finding, **the policy with the highest priority value wins**, and only its analysis and ratings take effect. When two or more matching policies share the same priority, **the oldest policy wins**.

「当两条或更多策略命中同一个 finding 时，**优先级数值最高的胜出**，只有它的分析和评级生效。匹配策略优先级相同时，**最旧的那条胜出**。」

**有效期窗口。**

> `validFrom` — No — RFC 3339 timestamp. The policy is inactive before this instant.
> `validUntil` — No — RFC 3339 timestamp. The policy is inactive after this instant.

**操作模式。** 文档说三档：

> - Apply — Apply the analysis and ratings to the finding. This is the default.
> - Log — Record that the policy matched, but don't change the finding. Useful for validating a new policy.
> - Disabled — The policy doesn't run at all.

`LOG` 那一档的用途很实在：**「记录匹配但不改变 finding」—— 用来在正式启用前验证一条新策略。**

**命名空间共享。** 用户自建策略和 bundle 同步的策略共用一个名字空间：

> Policy names are globally unique across user-managed and bundle-managed policies.

ADR-016 解释了为什么这是**故意**的：

> Bundle-synced and user-managed policies share a single name namespace. This is intentional, as it prevents the confusing situation where two policies with the same name behave differently. However, it means that a bundle sync can fail if it tries to create a policy whose name is already taken by a user-managed policy.

「bundle 同步的策略与用户自建的策略共享同一个名字空间。**这是故意的**，因为它避免了『两条同名策略行为不同』这种困惑局面。不过这也意味着，如果一次 bundle 同步要创建的策略名已被用户自建策略占用，同步会失败。」

### 3.8 策略与 finding 原子应用

这一条是 v5 相对 v4 最实质的行为变化：

> Dependency-Track evaluates and applies policies atomically with the findings themselves. **A finding suppressed by a policy never enters an unsuppressed state, not even briefly.** As a result, suppressed findings do not trigger `NEW_VULNERABILITY` or `NEW_VULNERABLE_DEPENDENCY` notifications, and they do not surface as new findings in dashboards or metrics.
>
> This is a meaningful advantage over post-hoc triage approaches such as VEX ingestion, where a notification fires on first detection and is only retracted once the triage decision lands.

「Dependency-Track **与 finding 本身原子地**求值并应用策略。**被策略抑制的 finding 绝不会短暂处于未抑制状态。** 因此被抑制的 finding 不会触发 `NEW_VULNERABILITY` 或 `NEW_VULNERABLE_DEPENDENCY` 通知，也不会作为新 finding 出现在看板或指标里。

这相比事后分诊的做法（比如导入 VEX）有实质优势——**后者是在首次检测时就把通知发出去，等分诊结论落地了才撤回。**」

「**哪怕只是短暂地**」这个措辞很重：**不存在「先发通知、再撤回」的窗口**。这是架构层面的保证，不是流程纪律。

### 3.9 策略保存不立即生效

这条常让人困惑：

> Saving or editing a policy does not re-run analysis in the moment. Existing violations stay until the next project analysis on each project, which runs on the next BOM upload, on the next scheduled portfolio analysis, or on a manual trigger.

「保存或编辑策略**不会当场重跑分析**。已有的违规会一直留着，直到每个项目的下一次项目分析——也就是下一次 BOM 上传、下一次定时组合分析，或一次手动触发。」

还有一个更隐蔽的坑：有些条件输入的数据是**异步填充**的。

> Some condition inputs come from data that Dependency-Track resolves from external sources after analysis starts: the component's publication date, its latest known version, EPSS scores, and vulnerability metadata. On the first evaluation of a freshly uploaded BOM, these fields may still be empty, and conditions that read them (`AGE`, `VERSION_DISTANCE`, `EPSS`, and expressions referencing the same data) do not match. They begin to match on the next evaluation, once the background tasks complete.

「有些条件输入来自 Dependency-Track 在分析开始**之后**才从外部源解析出来的数据：成分的发布日期、它的最新已知版本、EPSS 分数、漏洞元数据。**新上传的 BOM 第一次求值时，这些字段可能还是空的**，读它们的条件（`AGE`、`VERSION_DISTANCE`、`EPSS`，以及引用同样数据的表达式）**不会匹配**。等后台任务完成后，它们在下一次求值才开始匹配。」

**「策略保存了但没生效」和「策略生效了但首轮没匹配」是两个不同的问题**，排查时别混。

## 四、代价

### 4.1 文档说 9 个函数，源码注册了 10 个

这是我读源码时发现的、**官方文档里查不到的**一个差异。

`CelPolicyLibrary` 的 `Function` 枚举实际注册的是 **10 个**：`depends_on`、`is_dependency_of`、`is_exclusive_dependency_of`、`is_direct_dependency_of`、`matches_range`、**`compare_age`**、`version_distance`、`has_package_artifact_hash_mismatch`、`spdx_expr_allows`、`spdx_expr_requires_any`。

而 `condition-expressions` 参考页的「Function reference」只列了 **9 个**——**没有 `compare_age`**。

而 `compare_age` 是**可以被用户表达式调用的**：`compat` 包里的 `ComponentAgeCelPolicyScriptSourceBuilder` 正是用它来翻译 v4 的 `AGE` 条件（翻译成 `component.compare_age("<operator>", "<duration>")`）。

**这意味着**：`AGE` 这个 subject 的行为你从文档能查到，但如果你想**直接写** `component.compare_age(...)` 表达式，文档里没有这个函数——你只能从源码或翻译结果反推它存在。

**这是一个实打实的文档缺口**：文档漏了一个可用函数，漏的是「恰好没写，但用户可能想用」的那一类。

### 4.2 ADR-016 的优先级方向和实现相反

这是另一处官方文档自相矛盾。

ADR-016 的 Decision 一节写：

> We add a `PRIORITY` column (integer, 0 to 100, **lower values indicating higher precedence**) to give explicit control over evaluation order.

「我们加一个 `PRIORITY` 列（整数，0 到 100，**数值越小优先级越高**），用来显式控制求值顺序。」

而另外两处官方文档说的是反过来的：

> `priority` — No — Integer between 0 and 100. **Higher values run first.** Defaults to 0.

概念页也写：

> **the policy with the highest priority value wins**

**三处一致（概念页、参考页、实现）对抗一处（ADR-016）**，所以以实现为准：**数值越大，优先级越高**。

实现侧的排序是 `ORDER BY vp."PRIORITY" DESC, vp."ID"`——**优先级降序，同优先级按 ID 升序**（即最早插入的胜出，与「the oldest policy wins」一致）。

**写文章引用 ADR-016 时，这一段不能引。**

### 4.3 兼容层里有翻译器违反了自己定的规矩

`compat` 包的设计意图在 `LicenseCelPolicyScriptSourceBuilder` 自己的注释里写得很清楚：

> Script builders were intended to be thin translation layers, and **not do any I/O whatsoever**.

「脚本构建器本应是**纯粹的翻译层，不该做任何 I/O**。」

而**同一个文件**就违反了这条：

```java
        // Unfortunately, the legacy v4 behavior of this condition is a bit overloaded.
        // It does not only check EQUALITY, but also applies SPDX expression logic.
        // The condition as configured by users only gives us a license UUID,
        // which ofc does not suffice for SPDX expression evaluation.
        //
        // We don't have another choice than do a DB lookup here to resolve the license ID.
        // DO NOT REPEAT THIS PATTERN ELSEWHERE. Script builders were intended to be thin
        // translation layers, and not do any I/O whatsoever.
        final ConditionLicense conditionLicense = tryLookupLicense(value);
        if (conditionLicense == null) {
            LOGGER.warn("No license with UUID {} exists; Skipping condition {}", value, policyCondition.getUuid());
            return null;
        }
```

「可惜 v4 这个条件的行为有点过载。它不只检查相等，还应用 SPDX 表达式逻辑。用户配置的这条条件只给我们一个许可证 UUID，**这当然不足以做 SPDX 表达式求值**。

**我们别无选择，只能在这里查一次数据库来解析许可证 ID。别在别处重复这个模式。**脚本构建器本应是纯粹的翻译层，不该做任何 I/O。」

「**别在别处重复这个模式**」——这句自嘲式的祈使句，说明作者自己知道这是个例外，而例外的根源在**用户界面**：用户填的是一个 UUID，而表达式需要的是许可证的 ID 与名称。

这引出一个更一般的观察：**兼容层要复刻旧行为，就必然继承旧行为的坏味道。** 许可证这条尤其明显——旧条件把「相等判断」和「SPDX 表达式求值」两件事塞在一个条件里，翻译层只能照单全收。

### 4.4 `re:` 前缀根本不在 CEL 里求值

文档说：

> The `re:` prefix enables RE2 regular expression matching on the field value:

这句话会让人以为 `re:` 是 CEL 里的正则。但从 `CelPolicyFunctions` 的实现看，`re:` 和 `vers:` 是被**下推给 PostgreSQL** 的：`re:` 走数据库的正则运算符（作用在 GROUP / NAME / VERSION / CPE / PURL / SWIDTAGID 六列上），`vers:` 用 `Vers.parseLenient` 解析后在内存里比较。

**只有 CEL 侧的 `matches()`（比如 `component.purl.matches(...)`）才真的走 CEL/RE2。**

所以「CEL 策略引擎」这个说法，严格说是**混合执行**：一部分表达式在 CEL 运行时里求值，一部分（依赖图遍历的正则与版本匹配）被下推到 SQL。**这一点官方文档没有说明。**

### 4.5 策略作者必须懂确定性，而策略演进很难

第二篇讲 dex 引擎时说过「workflow 作者必须理解确定性，向后兼容的演进不轻松」。策略侧是同一个包里的同一类问题——**策略表达式存在数据库里，一改就可能让历史策略的求值结果变化**。

ADR-043 引入的违规消息功能（5.3.0 起）专门处理了这个问题：

> Runtime failures are handled as today. If an expression fails during evaluation, the engine logs a warning and treats the condition as not violated. The decision adds no new failure path, because there is no second evaluation.

「运行期失败按今天的方式处理。表达式求值失败时引擎记一条 warning，并把该条件当作**未违规**。这个决定不增加新的失败路径，因为**没有第二次求值**。」

「没有第二次求值」——这是 ADR-043 最重要的设计约束：**匹配与消息必须来自同一次求值**，否则两者可能不一致。ADR 里明说了：

> Match and message come from the same generated expression, so they cannot drift apart.

### 4.6 版本标注：文档跑在已发布版本前面

条件表达式的参考页里有两处这样的标注：

> !!! note "Available in 5.3.0 and later"
>
>     Earlier versions require condition expressions to return `bool`.

而 **5.3.0 尚未发布**。也就是说 `next` 文档描述的功能有一部分在已发布的版本里还不存在。

**引用这一类功能时必须标注版本**，否则读者按文档去 5.2.2 上找会找不到。

## 五、小结

CEL 策略引擎的账是这样记的。

**换来的**：一套语言驱动三个上下文，语法共享而变量与函数隔离；新增可过滤属性不用改引擎（Protobuf 原生支持）；CEL 语言本身安全（无副作用、无 I/O、无无界循环）；表达式保存时校验、失败时给精确行列号；策略与 finding 原子应用，**不存在「先通知再撤回」的窗口**；v4 的结构化条件一个没删，**12 个算子一字未改**，只多了一个 `EXPRESSION` subject。

**付出去的**：兼容层是必需的，也必然继承旧行为的坏味道（许可证条件就是过载的，`IS_NOT` 的翻译语义与 v4 可能不等价）；兼容层里至少有一个翻译器违反了「翻译器不做 I/O」这条自定规矩；CEL 没有 `null`，未设置字段返回默认值，可能造成误导性匹配；文档漏了一个可用函数 `compare_age`；ADR-016 的优先级方向写反了；`re:` / `vers:` 实际被下推到 SQL，不是 CEL 在求值；策略保存不立即生效，且异步填充的字段在首轮必然不匹配；策略表达式演进困难。

**这一节还没到位的**：文档没有把 `re:` / `vers:` 的下推实现讲清楚；`compare_age` 没有进文档的函数表；ADR-016 与实现的优先级方向没有调和；策略条件里哪些字段走 CEL 求值、哪些走数据库，文档没有一张对照表。

下一篇是这一系列的最后一篇：**Finding 与 Violation 归一**，以及时序指标为什么最终选了「按天分区、只追加」这条路。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 三个 CEL 上下文、共享语法但变量/类型/函数不同、标准库与 strings 扩展、非图灵完备与宏、没有 null 与 `has()` | [CEL Expressions](https://dependencytrack.github.io/docs/next/reference/cel-expressions/)（`DependencyTrack/docs` 仓 `docs/reference/cel-expressions.md`） |
| 策略侧求值上下文与变量表、`ANY` / `ALL`、9 个自定义函数、`re:` / `vers:` 前缀与可用字段表、`matches_range` 的 6 种版本方案、返回字符串的表达式与 1024 字符截断（5.3.0 起） | [Condition expressions](https://dependencytrack.github.io/docs/next/reference/policies/condition-expressions/)（`docs/reference/policies/condition-expressions.md`） |
| 策略定义与三类 subject 家族、保存不立即生效、异步填充的字段首轮不匹配 | [About component policies](https://dependencytrack.github.io/docs/next/concepts/component-policies/)（`docs/concepts/component-policies.md`） |
| 漏洞策略的优先级、有效期窗口、三档操作模式、与 finding 原子应用、命名空间共享 | [About vulnerability policies](https://dependencytrack.github.io/docs/next/concepts/vulnerability-policies/)（`docs/concepts/vulnerability-policies.md`） |
| 漏洞策略文件格式：`priority` 0–100 且数值大者先跑、`validFrom` / `validUntil`、操作模式、bundle 布局与命名空间规则 | [Vulnerability policies（参考）](https://dependencytrack.github.io/docs/next/reference/policies/vulnerability-policies/)（`docs/reference/policies/vulnerability-policies.md`） |
| 旧 subject 被翻译成 CEL 表达式、`EXPRESSION` subject、消息与匹配来自同一次求值、bindings 扩展 | [ADR-043：Policy condition message expression](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/043-policy-condition-message-expression.md) |
| bundle 同步与用户自建策略共享名字空间及其理由 | [ADR-016：User-managed vulnerability policies](https://github.com/DependencyTrack/dependency-track/blob/main/docs/adr/016-user-managed-vuln-policies.md) |
| v4 的策略编辑器结构不变、换新引擎、同一引擎驱动漏洞策略 | [About changes in v5](https://dependencytrack.github.io/docs/next/concepts/changes-in-v5/) |
| `SCRIPT_BUILDERS` 的 16 条 subject→翻译器映射、`EXPRESSION` 直通 `PolicyCondition::getValue`、`ANY` / `ALL` 的判定 | `dependency-track` 仓 `apiserver/src/main/java/org/dependencytrack/policy/cel/CelPolicyEngine.java`（commit `433d2c71`）的 `SCRIPT_BUILDERS` 与 `evaluateComponentAgainstPolicies` |
| `SEVERITY` 条件被翻译成 `vulns.exists(vuln, vuln.severity == "…")` | 同上仓 `apiserver/src/main/java/org/dependencytrack/policy/cel/compat/SeverityCelPolicyScriptSourceBuilder.java` 的 `apply` |
| 许可证的多级 fallback 表达式与「matching v4's LicensePolicyEvaluator」注释、翻译器做数据库查询的例外与「DO NOT REPEAT THIS PATTERN」 | 同上仓 `apiserver/src/main/java/org/dependencytrack/policy/cel/compat/LicenseCelPolicyScriptSourceBuilder.java` 的 `EFFECTIVE_COMPONENT_LICENSE_EXPR` 与 `apply` |
| 12 个算子与 `EXPRESSION(null)` subject | 同上仓 `apiserver/src/main/java/org/dependencytrack/model/PolicyCondition.java` 的 `Operator` 与 `Subject` 枚举 |
| 源码注册了 10 个自定义函数（多出 `compare_age`），文档只列 9 个 | 同上仓 `apiserver/src/main/java/org/dependencytrack/policy/cel/CelPolicyLibrary.java` 的 `Function` 枚举，对照条件表达式参考页的 Function reference |
