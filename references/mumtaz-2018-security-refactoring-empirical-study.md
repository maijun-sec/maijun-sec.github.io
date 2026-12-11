# Mumtaz 等《An empirical study to improve software security through the application of code refactoring》

归档日期：2026-12-11
对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 规范引文

Mumtaz, Haris; Alshayeb, Mohammad; Mahmood, Sajjad; Niazi, Mahmood.
*An empirical study to improve software security through the application of code refactoring.*
Information and Software Technology, 96: 112–125, 2018.

- DOI：[10.1016/j.infsof.2017.11.010](https://doi.org/10.1016/j.infsof.2017.11.010)
- 出版商：Elsevier
- 许可状态：Crossref 登记的是 Elsevier 的 TDM 用户许可，**不是开放获取** ⇒ 本目录**只存引文与公开可见的摘要**，不存全文 PDF。

## 为什么这一篇重要

它是文章里唯一给出「inFusion 是商用产品、厂商页面在 `intooitus.com/inFusion.html`」这条出处的学术来源。同时它也是唯一一篇把 inFusion 用在**安全度量前后对比**上的论文——即「用 inFusion 检出坏味道 → 自动重构 → 再算一遍度量」这条链路。

## 公开可见的摘要（逐字）

> **Abstract**
>
> **Context** Code bad smells indicate design flaws that can degrade the quality of software and can potentially lead to the introduction of faults. They can be eradicated by applying refactoring techniques. Code bad smells that impact the security perspective of software should be detected and removed from their code base. However, the existing literature is insufficient to support this claim and there are few studies that empirically investigate bad smells and refactoring opportunities from a security perspective.
>
> **Objective** In this paper, we investigate how refactoring can improve the security of an application by removing code bad smell.
>
> **Method** We analyzed three different code bad smells in five software systems. First, the identified code bad smells are filtered against security attributes. Next, the object-oriented design and security metrics are calculated for the five investigated systems. Later, refactoring is applied to remove security-related code bad smells. The correctness of detection and refactoring of investigated code smells are then validated. Finally, both traditional object-oriented and security metrics are again calculated after removing bad smells to assess its impact on the design and security attributes of systems.
>
> **Results** We found 'feature envy' to be the most abundant security bad smell in investigated projects. The 'move method' and 'move field' are commonly applied refactoring techniques because of the abundance of feature envy.
>
> **Conclusion** The results of security metrics indicate that refactoring helps improve the security of an application without compromising the overall quality of software systems.

引言里还有一段把「安全坏味道」这个概念定义出来：

> The detected bad smells in our study are rigorously analyzed against security requirements to deduce with certainty about the effect of bad smells from a security perspective. In our study, the bad smells violating security requirements are referred to as "security bad smells".

## 文章里的断言与这里的对应关系

| 文章里的说法 | 这里的出处 |
| --- | --- |
| 用 inFusion 检测坏味道、再用 IntelliJ IDEA 自动重构、之后用安全度量前后对比 | 摘要 Method 段：「We used inFusion, a well-known bad smell detection tool… The identified code bad smells are automatically removed using the IntelliJIDEA tool. Subsequently, security metrics data is used to determine the presence of security concerns in the analyzed projects and to assess the impact of refactoring on the design and security attributes.」 |
| 结论「feature envy 是被研究项目中最多的安全相关坏味道」 | 摘要 Results 段：「We found 'feature envy' to be the most abundant security bad smell in investigated projects.」 |
| Move Method 与 Move Field 是常用重构 | 摘要 Results 段：「The 'move method' and 'move field' are commonly applied refactoring techniques because of the abundance of feature envy.」 |
| inFusion 厂商页面地址 `intooitus.com/inFusion.html`（2016 年访问） | 本文参考文献列表里的 inFusion 条目，见下 |

## 参考文献里的 inFusion 条目（逐字）

> inFusion. https://www.intooitus.com/inFusion.html, 2016 (accessed 23 February 2016).

文章正文据此写「厂商页面 `intooitus.com/inFusion.html`，2016 年的学术论文引用过这个地址」，并明确标注**公开材料只给了厂商域名，公司所在国没有可靠出处**。

顺带记一笔：论文摘要里说 inFusion「has the ability to detect more than 20 design flaws and code smells」——**二十多种**，而不是 Paiva 那篇的 **22 种**、也不是 inFusion 帮助文档清单里的 **23 条**。这正是文章里把「22 / 23 / 二十多」并排列成三个不同口径的由来之一。

## 全文获取途径

全文在 Elsevier 付费墙后面，本机取不到（ScienceDirect 返回反爬页面，linkinghub 只给中转页，机构镜像与开放获取渠道均未找到合法可下载版本）。

- 出版社页面：<https://www.sciencedirect.com/science/article/pii/S0950584916303664>
- DOI 跳转：<https://doi.org/10.1016/j.infsof.2017.11.010>

卷期与出版年是 2018 年 96 卷，但 online-first 的年份更早（Elsevier 的 pii `S0950584916303664` 对应 2016 年在线首发），这与参考文献里那条「2016（accessed 23 February 2016）」的访问年份正好对得上。
