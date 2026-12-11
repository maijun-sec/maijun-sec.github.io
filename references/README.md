# 文章引用来源归档

这个目录是博客文章《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》的**底稿归档**：把文章里引用的每一份外部材料抓一份可长期保存的副本放在仓库里，方便日后自己复核文章里的每个数字。

文章正文里只写「结论 + 出处」，不贴大段原文；原文一律放在这里，两边用同一套小节名互相指认。

> 这个目录在 `_config.yml` 的 `exclude` 里，**不会**被 Jekyll 发布到公网，只进 git 仓库。

## 归档清单

| 归档文件 | 类型 | 对应来源 | 取得方式 | 许可状态 |
| --- | --- | --- | --- | --- |
| `paiva-2017-evaluation-of-code-smells-and-detection-tools.pdf` | 全文 PDF（28 页） | Paiva 等《On the evaluation of code smells and detection tools》 | Springer 开放获取页直链下载 | CC BY 4.0，允许再分发 |
| `paiva-2017-evaluation-of-code-smells-and-detection-tools.md` | 关键段摘录 | 同上 | 从上面的 PDF 抽取 | CC BY 4.0 |
| `mumtaz-2018-security-refactoring-empirical-study.md` | 摘要 + 参考文献条目 | Mumtaz 等《An empirical study to improve software security through the application of code refactoring》 | 出版社页面公开可见的摘要段 | 出版商版权，**仅存引文与摘要摘录**，未存全文 |
| `nguyen-2022-ml-codesmell.md` | §3.1 与 Table 1–3 摘录 | Nguyen 等《ml-Codesmell: A code smell prediction dataset for machine learning approaches》 | 公开可访问的论文正文片段 | 出版商版权，**仅存引文与片段摘录** |
| `arcelli-fasanelli-2017-mlcq-dataset.md` | 表头拆解 + 获取途径 | Arcelli 与 Fasanelli《A ML-based approach for assessing the maintainability of Java software》（MLCQ 数据集） | 数据集 CSV 表头逐列读出 | 依数据集仓库许可 |
| `cast-ck-metrics-suite.md` | 文档正文摘录 | CAST《CMS Assessment Model – Information – CAST Enforce Object Oriented Metrics – Chidamber and Kemerer Metrics Suite》 | 厂商文档站公开页 | 厂商文档，仅存摘录与链接 |
| `cast-complexity-counting.md` | 文档正文摘录 | CAST《How Complexity metrics are calculated by CAST AIP》 | 同上 | 同上 |
| `cast-ck-metrics-suite-2026-12-11.html` | 原始快照 | 同 `cast-ck-metrics-suite.md` | 抓取当时保存的原始字节 | 同上 |
| `infusion-error-types-cnblogs-2013.md` | 全文摘录 | 《InFusion错误类型分析》（博客园 HackerVirus 2013-12-26） | 博客园转载页 | 作者保留著作权，仅存摘录与链接 |
| `infusion-metrics-pyramid-cnblogs-2015.md` | 全文摘录 | 《infusion度量金字塔数据解释》（博客园 octocat 2015-08-17） | 博客园转载页 | 同上 |
| `design-thresholds-2026-12-11.md` | 阈值对照表 + 推导法 | 各工具的设计缺陷阈值（PMD 源码实测 + MLCQ 论文的自动推导法 + 阈值推导文献谱系） | PMD 仓库源码（GitHub API）+ 论文公开片段 | 阈值数值本身是公开事实；论文摘录依各自许可 |

## 为什么大部分不是 PDF

只有 Paiva 2017 那篇是**开放获取（CC BY 4.0）**，可以合法再分发，所以存了全文 PDF。

其余**两份论文**分别卡在出版商付费墙后面（Mumtaz 2018 在 Elsevier、ml-Codesmell 在 ACM），按惯例只归档**规范引文 + 公开可见的摘要与片段 + 获取途径**，不存全文：

- 要全文走 DOI 对应的出版社页面，用机构订阅或馆际互借。
- ml-Codesmell 的**数据集**本身另有一份可公开下载的副本，路径写在归档文件里。
- MLCQ 数据集那篇（Arcelli 与 Fasanelli 2017）本身也不在开放获取范围内，所以这里只归档**数据集表头的逐列拆解**，不存论文全文。

CAST 两份文档的厂商页面会改版（本文第一次引用的旧链接现在已经跳到「页面已移动」中转页），所以除了正文摘录，还留了一份当时抓下来的原始 HTML 快照。

## 复现方式

各归档文件头部都写了**现行 URL**与**抓取日期**。厂商文档与论文页面会变，重新抓的时候按这些地址走；如果链接已经失效，说明文档改版了，摘录仍然按当时的状态留着，并在文件里标注了这一点。

MLCQ 的 CSV 表头用 HTTP Range 请求只取前若干字节即可：

```bash
curl -r 0-12000 -o mlcq-header.csv \
  'https://cdn.jsdelivr.net/gh/SoftEng-ML/CodeSmell@main/mlcq_new_2023.01.24-2-drop.csv'
```

表头共 92 列，拆解结果见 `arcelli-fasanelli-2017-mlcq-dataset.md`。
