# Nguyen 等《ml-Codesmell: A code smell prediction dataset for machine learning approaches》

归档日期：2026-12-11
对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 规范引文

Binh Nguyen Thanh; Minh Nguyen N. H.; Hanh Le Thi My; Binh Nguyen Thanh.
*ml-Codesmell: A code smell prediction dataset for machine learning approaches.*
In: The 11th International Symposium on Information and Communication Technology, 2022, pp. 368–374.

- DOI：[10.1145/3568562.3568643](https://doi.org/10.1145/3568562.3568643)
- 出版商：ACM Digital Library
- 许可状态：Crossref 登记的是 ACM 版权政策链接，**不是开放获取** ⇒ 本目录只存引文与公开可见的正文片段，不存全文 PDF。

## 这一篇是「80 多个度量」和「iPlasma」的源头

文章里所有关于 iPlasma 能力与各条坏味道命中数的数字，源头都在这篇的 §3.1、Table 1、Table 2、Table 3。下面逐条抄录。

## §3.1 iPlasma introduction

> iPlasma is an integrated platform for quality analysis of object-oriented software projects written in Java or C++. iPlasma could provide more than 80 source code metrics in object-oriented software system design at many levels, from Method to Class and Package.

**「80 多个度量」就是这句的 "more than 80 source code metrics"**，覆盖 Method / Class / Package 三层。

紧接其后的一段还交代了 iPlasma 的来路与能力边界：

> Although iPlasma is a research tool, it provides powerful system analysis techniques for source code. Moreover, it can integrate with additional analysis tools and could be scalable. iPlasma has been used to analyze large industrial projects with millions of lines of code, such as Eclipse and Mozilla.

## §3.2 数据集构建流程

> The ml-Codesmell dataset creation process is shown in Figure 1, which follows the steps: S1: A catalogue of 525 open-source projects hosted on GitHub is collected. S2: The source code of projects in the catalogue is cloned, downloaded, and stored on the local computer. The entire source code of the above projects takes up to 50GB of local storage space. S3: For each project, iPlasma is used to analyse, extract source code metrics and label code smells at class-level, and method-level into class_i.csv and method_i.csv files, respectively. S4: After getting two result files for each project, they are merged into two datasets, such as class.csv and method.csv.

525 个开源项目、源码占 50GB —— 这两个数字在文章里用来给「525 个开源项目」这一说法兜底。

## §3.3 数据集描述

> The ml-Codesmell dataset includes two subsets, class-level and method-level datasets, with essential information in Tables 1, 2, and 3.

> The class-level dataset includes 373,400 samples with 41 source code metrics. Based on the source code metrics values, iPlasma detects and labels each sample with one or more class-level code smells labels, such as Brain Class, Data Class, Futile Abstract Pipeline, Futile Hierarchy, God Class, Hierarchy Duplication, Model Class and Schizofrenic Class. Similarly, the method-level dataset includes 2,486,282 samples, each with 33 source code metrics and tagged with one or more method-level code smell labels, such as Brain Method, Extensive Coupling, Feature Envy, Intensive Coupling, Shortcircuiting Method, and Shotgun Surgery.

> In these datasets, a sample is classified as Positive if assigned at least one code smell label, and it is classified as Negative if it is not assigned any code smell label.

## Table 1：数据集概要

| Subset | Size | No. code samples | No. metrics | No. smells |
| --- | --- | --- | --- | --- |
| class-level | 76 MB | 373,400 | 41 | 8 |
| method-level | 491 MB | 2,486,282 | 33 | 6 |

## Table 2：类级数据集各坏味道的正负样本数

| No | Code smell | Positive | Negative |
| --- | --- | --- | --- |
| 1 | Brain Class | 843 | 372,557 |
| 2 | Data Class | 22,170 | 351,230 |
| 3 | Futile Abstract Pipeline | 338 | 373,062 |
| 4 | Futile Hierarchy | 364 | 373,036 |
| 5 | God Class | 3,552 | 369,848 |
| 6 | Hierarchy Duplication | 0 | 373,400 |
| 7 | Model Class | 351,743 | 21,657 |
| 8 | Schizofrenic Class | 20,943 | 352,457 |

## Table 3：方法级数据集各坏味道的正负样本数

| No | Code smell | Positive | Negative |
| --- | --- | --- | --- |
| 1 | Brain Method | 15,280 | 2,471,002 |
| 2 | Extensive Coupling | 3,120 | 2,483,162 |
| 3 | Feature Envy | 22,423 | 2,463,859 |
| 4 | Intensive Coupling | 8,086 | 2,478,196 |
| 5 | Shortcircuiting Method | 5,323 | 2,480,959 |
| 6 | Shotgun Surgery | 19,644 | 2,466,638 |

## 文章里的占比是怎么算的

文章 §6.1 给的百分比，分母用的是**该坏味道所在层级样本总数**（类级 373,400、方法级 2,486,282）：

| 坏味道 | 命中数 | 层级总数 | 占比 |
| --- | --- | --- | --- |
| Model Class | 351,743 | 373,400 | 94.2% |
| Data Class | 22,170 | 373,400 | 5.9% |
| Schizofrenic Class | 20,943 | 373,400 | 5.6% |
| Brain Class | 843 | 373,400 | 0.23% |
| God Class | 3,552 | 373,400 | 1.0% |
| Futile Hierarchy | 364 | 373,400 | 0.10% |
| Futile Abstract Pipeline | 338 | 373,400 | 0.09% |
| Hierarchy Duplication | 0 | 373,400 | 0% |
| Feature Envy | 22,423 | 2,486,282 | 0.90% |
| Shotgun Surgery | 19,644 | 2,486,282 | 0.79% |
| Brain Method | 15,280 | 2,486,282 | 0.61% |
| Intensive Coupling | 8,086 | 2,486,282 | 0.33% |
| Shortcircuiting Method | 5,323 | 2,486,282 | 0.21% |
| Extensive Coupling | 3,120 | 2,486,282 | 0.13% |

逐条复算脚本见文章正文 §6.1 的说明。

⚠️ **Brain Class 这一行容易抄错**：Table 2 里它是 **843**（不是 8,843）——正负样本数 843 + 372,557 = 373,400，正好等于类级样本总数；写成 8,843 的话相加就变成 381,400，对不上。占比也是 843 / 373,400 = **0.23%**，不是 2.4%。

对账口径：论文 Table 2 / Table 3 每一行的正负样本数相加，都应等于该层的样本总数（类级 373,400、方法级 2,486,282）。这是核对抄录有没有抄错的最省事的办法。

## 数据集获取途径

论文把数据集指向 figshare（本机访问 figshare API 返回 403，取不到）。另有一份公开的 CSV 副本在 GitHub 上，可直接从 CDN 取：

```bash
curl -r 0-12000 -o mlcq-header.csv \
  'https://cdn.jsdelivr.net/gh/SoftEng-ML/CodeSmell@main/mlcq_new_2023.01.24-2-drop.csv'
```

文件 `mlcq_new_2023.01.24-2-drop.csv` 全量 9,176,731 字节，表头 92 列 —— 拆解见同目录 `arcelli-fasanelli-2017-mlcq-dataset.md`。
