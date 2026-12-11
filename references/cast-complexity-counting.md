# CAST《How Complexity metrics are calculated by CAST AIP》

归档日期：2026-12-11
抓取方式：厂商文档站公开页，GET 整页 HTML（37,697 字节，纯 LF）

对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 现行链接

<https://doc.castsoftware.com/export-v2/aipcore/aip-core-technical-information/how-complexity-metrics-are-calculated-by-cast-aip/>

⚠️ 文章最初引用的旧地址（`doc.castsoftware.com/export/AIPCORE/How+Complexity+metrics+are+calculated+by+CAST+AIP`）现在会跳到一个「页面已移动」的中转页，正文取不到。**引用请用上面的现行地址。**

## 这一页讲什么

CAST 提供了五个「复杂度类」度量：Cyclomatic Complexity、Basic Cyclomatic Complexity、Essential Complexity、Integration Complexity、Cost Complexity（后者用于成本估算功能）。页面给的是**计数口径**——这正是文章里「复杂度度量的计数口径」那条的来源。

## 计数总规则

> During an analysis and subsequent snapshot generation, CAST determines a complexity score for an artifact by counting the number of statements (i.e. IF, ELSE-IF, WHILE, DO etc.) it encounters - an increment of one per statement encountered is used. In addition, nested statements are also counted, which contribute to the overall complexity score.

⇒ **遇到一个语句加 1；嵌套语句额外计入。**

入口点的处理：

> For all the metrics listed below, the program or sub-program entry point is counted as 1. As a consequence, all the metrics below will have a minimum value of 1 (even if the object contains no code). When the minimum value is assigned to an object, an INFO message is listed in the analysis log, for example:
>
> ```
> 2021-09-22 09:03:15,587 INFO MODULMSG ; Body Missing cyclomatic complexity for <path_to_object). Assigned default value 1
> ```

⇒ **程序或子程序入口计 1；因此所有这些度量的下限是 1**（哪怕对象里没有代码）。

文章那句「嵌套语句额外计入，程序入口本身计 1」逐字对应这两段。

## Cyclomatic Complexity 的语句清单

> To compute this metric, a counter is incremented by one each time one of the following statements is encountered:
>
> - IF
> - ELSE-IF
> - AND-OR
> - CASE
> - CATCH
> - CONTINUE (only in loops)
> - DO-WHILE
> - WHILE
> - FOR
> - TRY

⇒ 文章里那句「IF、ELSE-IF、AND-OR、CASE、CATCH、循环内 CONTINUE、DO-WHILE、WHILE、FOR、TRY 各计 1 分」逐条对得上。

## Basic Cyclomatic Complexity 的语句清单

> To compute this metric, a counter is incremented by one each time one of the following statements is encountered:
>
> - IF
> - ELSE-IF
> - CASE
> - CATCH
> - CONTINUE (only in loops)
> - DO-WHILE
> - WHILE
> - FOR
> - TRY

与 Cyclomatic 的差别：**没有 AND-OR**。

## Essential Complexity 的语句清单

> Two statement types are taken into account for this metric:
>
> **Primitive Statements**
>
> - IF
> - ELSE-IF
> - AND-OR
> - SWITCH
> - CASE
> - TRY
> - CATCH
> - DO-WHILE
> - WHILE
> - FOR
>
> **Complex Statements**
>
> - BREAK (Only in loops)
> - CONTINUE (Only in loops)
> - GOTO
> - RAISE

它的工作方式：

> CAST walks through the Primitive statements in the artifact and then the Complex statements. If a statement is encountered in a Primitive statement but it is not determined to match one of the predefined Complex statements then the branch is "reduced" (i.e.skipped) back to the first Complex statement that was encountered (or the root if none).

页面给了三个算例：

| 算例 | 过程 | 结果 |
| --- | --- | --- |
| Complex statement encountered | Init = 1；Prim 1、Prim 2、Prim 3 各 +1；Complex 1 → Complex（不归约） | Result = 4 |
| Complex statement followed by non-Complex (reduction) | Init = 1；Prim 1 +1；Complex 1 → Complex；Prim 2、Prim 3 +1；随后一条非 Complex 语句 → 归约回第一个 Complex 语句 | Result = 2 |
| Non-Complex statement | Init = 1；Prim 1、Prim 2 各 +1；随后一条非 Complex 语句 → 归约回根 | Result: EvG = 1 |

## Integration Complexity

> This metric functions in exactly the same way as Essential Complexity (described above) except that the list of Complex Statements is different:
>
> **Primitive Statements**
>
> - IF
> - ELSE-IF
> - AND-OR
> - SWITCH
> - CASE
> - TRY
> - CATCH
> - DO-WHILE
> - WHILE
> - FOR
>
> **Complex Statements**
>
> - CALL

⇒ Primitive 清单与 Essential 相同，Complex 清单只有一条 **CALL**。

## Cost Complexity

> Cost Complexity is calculated in a different way to other Complexity metrics. It takes into account complexity scores for other types of complexity (such as Cylcomatic Complexity) and aggregates them to provide a score for Cost Complexity.

它取用的五项：

| 取用项 | 阈值（Average / High / Very High） |
| --- | --- |
| Lack of Comment index | 注释/代码比 15 / 7 / 3 |
| Cyclomatic Complexity index | 度量 65503 / 65504 / 65505 |
| SQL Complexity index | 度量 65803 / 65804 / 65805 |
| Artifact Granularity index | 度量 65102 / 65103 / 65104 |
| Artifact Coupling index | 度量 65302 / 65303 / 65304 |

聚合规则（原文摘录）：

> **Very High Cost Complexity** — Cost Complexity will be Very High when ONE of the following is true:
>
> - Cyclomatic Complexity index is Very High
> - SQL Complexity index is Very High
> - Artifact Granularity index is Very High and Lack of Comment index is Very High and Artifact Coupling index is Very High
>
> **High Cost Complexity** — Cost Complexity will be High when ONE of the following is true:
>
> - Cyclomatic Complexity index is Moderate and SQL Complexity index is Moderate and (Artifact Granularity index is Very High or Lack of Comment index is Very High or Artifact Coupling index is Very High)
> - Cyclomatic Complexity index is High
> - Artifact Granularity index is High and Lack of Comment index is High and Artifact Coupling Index is High
>
> **Moderate Cost Complexity** — Cost Complexity will be Moderate when ONE of the following is true:
>
> - Cyclomatic Complexity index is Low and SQL Complexity index is Low and (Artifact Granularity index is High and Lack of Comment index is High and Artifact Coupling index is High)
> - Cyclomatic Complexity index is Moderate
> - SQL Complexity index is Moderate
> - Artifact Granularity index is Moderate and Lack of Comment index is Moderate and Artifact Coupling index is Moderate

这一节说明了一件容易被忽略的事：**复杂度不是一个数，而是一族口径不同的数**——Cyclomatic、Basic Cyclomatic、Essential、Integration 四种，语句清单各不完全相同。文章只引用了 Cyclomatic 那一种的口径，引用时已写明是「圈复杂度」。
