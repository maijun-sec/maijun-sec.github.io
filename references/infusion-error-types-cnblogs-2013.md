# 《InFusion错误类型分析》（博客园 HackerVirus，2013-12-26）

归档日期：2026-12-11
抓取方式：博客园转载页，GET 整页 HTML（39,415 字节），转纯文本后逐条校对

对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 出处与替代地址

- 转载页（本次抓的）：<https://www.cnblogs.com/Leo_wl/p/3493231.html>
- 原帖（CSDN，有 JS 反爬，本机取不到正文）：<https://blog.csdn.net/wangdongliang129/article/details/52502225>

原文自己标注的参考文档：

> 《Infusion帮助文档》 - inFusion Hydrogen, Version 1.8.0
> 《重构 – 改善既有代码的设计》 - Martin Fowler，Kent Beck，John Brant，William Opdyke，Don Roberts

⇒ 这份清单是**二手转述**，判据的原始权威是 inFusion 帮助文档 **Hydrogen 1.8.0**。

## 23 条缺陷清单（逐条转录）

下表逐条照抄原文，阈值列写原文给出的**可复现数值**；写「—」的表示原文在该条没有给出可复现的数值阈值（多为截图或定性描述）。

| # | 缺陷 | 原文给出的判据 | 可复现阈值 | 修改方向 |
| --- | --- | --- | --- | --- |
| 1 | God Class | CPFD 从多个不相关类中引用数据；WOC 为类中所有函数圈复杂度之和；TCC 为类中直接相关方法与全部方法之比；三者**须同时满足** | **WOC > 65**、**TCC < 1/3** | 破坏 CPFD / WOC / TCC 中的一个 |
| 2 | Message Chains | 过度耦合的消息链；inFusion 通常会寻找具有较多调用其他类数据访问接口的方法，且会检查返回值是否匹配 | — | 隐藏委托关系；Extract Method 后 Move Method |
| 3 | Feature Envy | 函数对某个 class 的兴趣高过对自己 host class 的兴趣；ATFD 方法从外部获取了数据；LDA 为内部变量与所有可获取数据方法之比；FDP 数据来源于很少几个类 | **LDA < 1/3** | ATFD 难改；LDA 靠增加自身成员变量提高比值；FDP 靠把类 B 拆成多个类来增加 FDP 个数 |
| 4 | Blob Class | 体积大、高度复杂，难以维护；通常超过千行；大大增加与外部类耦合的可能性，降低内聚性 | — | 按判据破坏其判断条件 |
| 5 | Blob Module | 类似 blob class，模块高度复杂且体积过大；判据非常类似，只有稍微不同；面向过程语言中函数的长参数列表是正常的 | — | 拆分模块或类以降低规模和复杂度 |
| 6 | Cyclic Dependencies | 依赖结构中存在「环」，出现在系统及子系统级别；两个或更多子系统相互依赖，维护和重用几乎不可能；检测工具绘制依赖图并据此判断 | — | 原文写「略」 |
| 7 | Data Class | 单纯的数据持有者，不含复杂功能却被其他类频繁密切引用；缺乏封装性。inFusion 检测特征：**轻量级类，包含大量 get 和 set 方法（或 public 属性）** | — | 将他处的方法移到 data class 中提高封装性；或编写高复杂度函数 |
| 8 | Data Clumps | 《重构》里的数据泥团：许多地方出现相同的三或四笔数据项——两个 classes 内的相同值域、许多函数签名中的相同参数 | — | 将这些参数抽取为对象 |
| 9 | Data Module | 面向过程的设计缺陷；模块暴露了太多数据，自身却没完成什么功能，太过开放。检测规则：**提供了过多数据为外部访问；复杂度过低** | — | 原文未单列 |
| 10 | Distorted Hierarchy | 继承层次过窄和过深；**研究表明人的记忆难以记住超过 6 的层次**；还可能预示封装性问题或划分粒度太细 | **深度经验值 6** | 修改不合理的继承层次，减少深度、增加广度 |
| 11 | God Module | 类似 God Class：规模和复杂度高，低内聚，访问过多的外部数据 | — | 破坏检测条件，如拆包，降低复杂度和外部依赖 |
| 12 | Intensive Coupling | 某方法与系统中多个方法相关且这些方法位于某个或很少几个类之间；provider 类没有抽象层逻辑。inFusion 检测：**耦合方法调用了许多外部方法；外部方法位于一个类或少数几个类** | — | 将耦合方法中依赖的外部方法提取和抽象，把逻辑封装到 provider 类中 |
| 13 | Refused Parent Bequest | 子类拒绝使用父类中提供的方法或变量，表明继承关系存在问题 | — | 修改类的继承关系，把不使用的属性和方法拆到另外的类 |
| 14 | SAP Breaker | SAP 稳定抽象原则：包的抽象程度与其稳定程度一致；高抽象高稳定应在底层，低抽象低稳定应在上层 | — | 从抽象程度和稳定性上修改层次设计；成型系统中抽取接口较简单 |
| 15 | Schizophrenic Class | 一个类本应承担一种抽象，却完成两种或以上。inFusion 检测规则：**低内聚，定义大量接口，以及被不同的 client 使用** | — | 将不同职责分割到其他类中 |
| 16 | Schizophrenic Module | 检测规则类似于「精神分裂的类」 | — | 将职责提取到不同的 module |
| 17 | Shotgun Surgery | 修改该方法会引出其他大量修改，且分布不集中；此类方法常被称为「瓶颈方法」，复杂度高、引用大量外部方法、被众多方法调用，极有可能引入 bug | — | 用 Move Method 和 Move Field 把需要修改的代码放进同一个 class；必要时用 Inline Class |
| 18 | Significant External Duplication | 系统包层面上的重复；破坏系统唯一性，导致代码规模增大并提高问题定位难度 | — | 抽取公共代码 |
| 19 | Significant Internal Duplication | 类或模块间的代码重复，提高维护难度 | — | 提取公共代码 |
| 20 | Significant Sibling Duplication | 继承层次上的重复，一般指继承层次中的同一层次 | — | 提取公共代码到父类 |
| 21 | Tradition Breaker | 子类拒绝父类提供的方法和属性，破坏「继承」这一传统。检测方式：**子类重写了父类方法或使用了非公用继承** | — | 重新检视和修改继承关系 |
| 22 | Unnecessary Coupling | 通常指在 C++ 中引用了不必要的头文件，从而增加耦合性 | — | 去掉不使用的头文件 |
| 23 | Unstable Dependencies | 子系统需要依赖比其更稳定的子系统，至少同样稳定。inFusion **通过比较不同子系统中的 IF 来确定**：**IF = Ce / (Ce + Ca)**（Instability Factor，efferent coupling 与 total coupling 之比） | **IF = Ce / (Ce + Ca)** | 修改依赖层次 |

## 阈值只有 4 条可复现

把上表摊开看，23 条里**只有 4 条**给出了可以自己代一遍的数值阈值：

| 缺陷 | 阈值 | 形式 |
| --- | --- | --- |
| God Class | WOC > 65 ∧ TCC < 1/3 ∧ CPFD | 逻辑合取 |
| Feature Envy | LDA < 1/3 | 阈值 |
| Distorted Hierarchy | 继承深度经验值 6 | 经验值 |
| Unstable Dependencies | IF = Ce / (Ce + Ca) | 公式 |

其余 19 条的阈值在原始材料里是**截图**（inFusion 帮助文档里直接画出来的判定式），转述时没有落成文字。

⇒ 文章里那个「23 条里只有 4 条的判据带可复现的数值阈值」这个统计，就是按这张表逐条数出来的。

## 关于「22 / 23 / 二十多」三个数

- 本文的清单：**23 条**（按上表逐条数）
- Paiva 2017 论文说 inFusion 能检出 **22 种**代码坏味道
- Mumtaz 2018 论文摘要说 inFusion「has the ability to detect **more than 20** design flaws and code smells」
- Fowler《重构》原著描述了 **22 种**代码坏味道

三篇文章引用同一个工具时给出的数字并不一致，原因未知；文章正文把 22 / 23 / 二十多**并排列成三个不同口径**，不做合并。
