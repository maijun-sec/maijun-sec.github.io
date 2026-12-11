# MLCQ 数据集（Arcelli 与 Fasanelli 2017）

归档日期：2026-12-11
对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 规范引文

Arcelli, Marta; Fasanelli, Alessandro.
*A ML-based approach for assessing the maintainability of Java software.*
In: Proceedings of the 13th International Conference on Software Engineering and Formal Methods (SEFM), ICTSM 2017.

- 数据集镜像（公开 CSV 副本）：<https://github.com/SoftEng-ML/CodeSmell>
- 本次读取的文件：`mlcq_new_2023.01.24-2-drop.csv`（全量 9,176,731 字节）

## 为什么它是最硬的证据

想知道「inFusion / iPlasma 一族工具到底能给出哪些度量」，产品页和论文正文都是二手描述；**一份公开数据集的 CSV 表头是可以逐列数出来的**——列名就是度量名，一列不多一列不少。这份 CSV 的表头共 **92 列**。

## 92 列表头逐列拆解

按列序分成 8 组，组内列数相加 = 92。

### 第 1 组：标注与审核元数据（17 列）

| 列 | 列 | 列 | 列 | 列 |
| --- | --- | --- | --- | --- |
| commit_hash | reviewer_id | sample_id | smell | severity |
| review_timestamp | type | code_name | repository | path |
| start_line | end_line | link | relevant | lines |
| num_commits | reason | | | |

### 第 2 组：iPlasma 设计度量（11 列）

| 列名 | 中文 | 怎么读 |
| --- | --- | --- |
| NumberOfAccessedVariables | 访问的属性变量数 | 一个方法摸到多少个**别的对象**的字段；越高越像 Feature Envy |
| CouplingDispersion | 耦合散度 | 本类的依赖摊在多少个其他类上；越高越分散 |
| ChangingClasses | 变更过的类数 | 历史版本里这个类被改过多少次（变更度量） |
| MethodLinesOfCode | 方法代码行数 | 方法体有多长（不含注释与空白） |
| CyclomaticComplexity | 圈复杂度 | 分支与决策点的数量 |
| MaxNesting | 最大嵌套深度 | 最深一层的嵌套 |
| CouplingIntensity | 耦合强度 | 本类依赖的类数相对本类自身规模的比例 |
| ParameterCount | 参数个数 | 长参数列表的信号 |
| MaxCallChain | 最长调用链 | 调用链有多深，Message Chains 的信号 |
| ChangingMethods | 变更过的方法数 | 同 ChangingClasses，方法粒度 |
| repeticoes | 重复度 | 重复代码的占比（数据集里保留的原始列名，葡语） |

### 第 3 组：路径与类型标识（5 列）

`arquivo_org`、`ck_file`、`file`、`class`、`type_ck`

### 第 4 组：CK 类级套件（12 列）

`cbo`、`cboModified`、`fanin`、`fanout`、`wmc`、`dit`、`noc`、`rfc`、`lcom`、`lcom*`、`tcc`、`lcc`

其中六个主指标（wmc / dit / noc / cbo / rfc / lcom）与四个衍生量（cboModified / fanin / fanout / lcom*）加 tcc / lcc，正是 Chidamber & Kemerer 那一套。各指标的官方定义与读法见同目录 `cast-ck-metrics-suite.md`。

### 第 5 组：成员与可见性计数（18 列）

方法侧（10 列）：`totalMethodsQty`、`staticMethodsQty`、`publicMethodsQty`、`privateMethodsQty`、`protectedMethodsQty`、`defaultMethodsQty`、`visibleMethodsQty`、`abstractMethodsQty`、`finalMethodsQty`、`synchronizedMethodsQty`

字段侧（8 列）：`totalFieldsQty`、`staticFieldsQty`、`publicFieldsQty`、`privateFieldsQty`、`protectedFieldsQty`、`defaultFieldsQty`、`finalFieldsQty`、`synchronizedFieldsQty`

### 第 6 组：词法与规模计数（19 列）

`nosi`、`loc`、`returnsQty`、`loopQty`、`comparisonsQty`、`tryCatchQty`、`parenthesizedExpsQty`、`stringLiteralsQty`、`numbersQty`、`assignmentsQty`、`mathOperationsQty`、`variablesQty`、`maxNestedBlocksQty`、`anonymousClassesQty`、`innerClassesQty`、`lambdasQty`、`uniqueWordsQty`、`modifiers`、`logStatementsQty`

### 第 7 组：方法级计数（9 列）

`method`、`constructor`、`line`、`parametersQty`、`methodsInvokedQty`、`methodsInvokedLocalQty`、`methodsInvokedIndirectLocalQty`、`hasJavaDoc`、`clean_method`

### 第 8 组：合并标记（1 列）

`_merge`

## 计数核对

| 项 | 数 |
| --- | --- |
| 度量与计数列 | 11 + 12 + 18 + 19 + 9 = **69** |
| 非度量列 | 17 + 5 + 1 = **23** |
| 表头总列数 | **92** |
| 恒等式 | **69 = 92 − 23** ✓ |

## 归属上必须说清的一点

这 69 列**不是 iPlasma 一个工具算的**：iPlasma 出第 2 组设计度量，CK 出第 4 组类级套件，第 5/6/7 组的词法与规模计数从命名和口径看属于通用静态分析器那一类（未能从公开材料确认具体是哪个工具）。

⇒ 「支持 80 多个度量」是**整个平台的度量能力**（ml-Codesmell 论文 §3.1 的 "more than 80 source code metrics"）；「每个样本 69 列」是**一次具体分析的落盘产出**。两者不矛盾，也不能混着说。

## 复现方式

只要表头，用 HTTP Range 请求取前若干字节即可，不必下全量 9 MB：

```bash
curl -r 0-12000 -o mlcq-header.csv \
  'https://cdn.jsdelivr.net/gh/SoftEng-ML/CodeSmell@main/mlcq_new_2023.01.24-2-drop.csv'
```

拆列脚本（读第一行、按逗号切分、编号输出）：

```python
import csv, io
with io.open("mlcq-header.csv", encoding="utf-8", errors="replace", newline="") as f:
    cols = next(csv.reader([f.readline()]))
print("total_columns=%d" % len(cols))
for i, c in enumerate(cols, 1):
    print("%3d  %s" % (i, c))
```
