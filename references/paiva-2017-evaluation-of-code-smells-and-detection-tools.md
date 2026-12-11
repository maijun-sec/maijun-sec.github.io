# Paiva 等《On the evaluation of code smells and detection tools》

归档日期：2026-12-11
对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 规范引文

Paiva, Thanis; Damasceno, Amanda; Figueiredo, Eduardo; Sant'Anna, Cláudio.
*On the evaluation of code smells and detection tools.*
Journal of Software Engineering Research and Development, 5(1), Article 7, 2017.

- DOI：[10.1186/s40411-017-0041-1](https://doi.org/10.1186/s40411-017-0041-1)
- 出版社页面：<https://link.springer.com/article/10.1186/s40411-017-0041-1>
- 许可：**CC BY 4.0**（出版商 Sociedade Brasileira de Computação；Crossref `license` 字段登记为 `http://creativecommons.org/licenses/by/4.0`）
- 归档形式：**全文 PDF**（28 页），见同目录 `paiva-2017-evaluation-of-code-smells-and-detection-tools.pdf`

因为是 CC BY 4.0，允许再分发，所以这一篇存了全文而不只是摘录。

## 全文 PDF 怎么来的

```bash
curl -L -o paiva-2017-evaluation-of-code-smells-and-detection-tools.pdf \
  'https://link.springer.com/content/pdf/10.1186/s40411-017-0041-1.pdf'
```

下载后核过：文件头是 `%PDF-`，1,348,708 字节，28 页，可正常抽取文本。

## 文章用到的几处原文

下面每段都来自上面的 PDF，标注了所在小节，便于自己翻。

### §2.2 工具介绍：inFusion 是商业独立工具，检出 22 种坏味道

> inFusion is a commercial standalone tool for Java, C, and C++ that detects 22 code smells, including the three smells of our interest: God Class, God Method, and Feature Envy. As a commercial product, inFusion is no longer available for download at this moment. However, the open source version of the tool, called iPlasma, is still available.

这一句同时给出三件事：商业产品定位、支持 Java / C / C++、能检出 22 种坏味道。文章正文里「一款面向 Java、C、C++ 的商业独立工具，能检出 22 种代码坏味道」和「已不再提供下载、开源版本为 iPlasma」两句都出自这里。

### §2.2 工具介绍：检测策略的来源

> The detection techniques for all smells were initially based on the detection strategies defined by Lanza and Marinescu (2006), and then successively refined using source code from multiple open source and commercial systems.

文章提到的「检测策略最初基于 Lanza 与 Marinescu（2006）、后用多个开源与商业系统源码细化」即此句。

### Table 1 代码坏味道检测工具一览

| Tool | Version | Type | Languages | Refactoring | Export | Detection Techniques |
| --- | --- | --- | --- | --- | --- | --- |
| inFusion | 1.8.6 | 2015 | Standalone | Java, C, C++ | No | Yes | Software Metrics |
| JDeodorant | 5.0.0 | 2015 | Eclipse Plugin | Java | Yes | Yes | Refactoring opportunities |
| PMD | 5.3.0 | 2015 | Eclipse Plugin | Java, C, C++ and others | No | No | Software Metrics |
| JSpIRIT | 1.0.0 | 2014 | Eclipse Plugin | Java | No | No | Software Metrics |

表头顺序为：Tool、Version、Type、Languages、Refactoring、Export、Detection Techniques。

同页正文还说明 Export 列只有 inFusion 与 JDeodorant 支持，且「export the results in a HTML file and a XML file」——这一点就是文章里「23 类设计缺陷的判据与改法」那张表能逐条列出数值阈值的外部原因（判据被导出成机器可读的 XML）。

### §2.1 坏味道定义：22 这个数字的另一个来源

> Originally, 22 code smells were described by Fowler (1999), along with the suggested refactorings.

**注意这里有一处容易读混**：「22」在这篇论文里出现了两次，含义不同：

- Fowler 1999《Refactoring》原著描述了 **22 种**代码坏味道；
- inFusion 这个工具能检出 **22 种**代码坏味道。

两者数字相同但来源无关。文章正文只采用后者（工具能检出多少种），并单独说明了这个区别，避免把「Fowler 原本描述 22 种」误读成「inFusion 覆盖 Fowler 全部 22 种」。

## 参考文献里与本主题相关的条目

以下四条都是从 PDF 的参考文献列表里逐字抄的：

- Fowler M (1999) Refactoring: improving the design of existing code. Addison-Wesley, Boston
- Lanza M, Marinescu R (2006) Object-oriented metrics in practice. Springer, Heidelberg
- Marinescu C, Marinescu R, Mihancea PF, Ratiu D, Wettel R (2005) iPlasma: an integrated platform for quality assessment of object-oriented design. In: Proceedings of the 21st IEEE International Conference on Software Maintenance. IEEE, pp 25–30
- Tsantalis N, Chaikalis T, Chatzigeorgiou A (2008) JDeodorant: identification and removal of type-checking bad smells. In: Proceedings of the 12th European Conference on Software Maintenance and Reengineering. IEEE, pp 329–331

论文正文里把这个工具写成 **Tsantalis**（正文用 "Tsantalis et al. 2008"），论文自己的参考文献列表里也是 **Tsantalis**；另有资料写作 Tsantilis，此处以 PDF 为准。
