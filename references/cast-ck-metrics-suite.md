# CAST《CMS Assessment Model – Information – CAST Enforce Object Oriented Metrics – Chidamber and Kemerer Metrics Suite》

归档日期：2026-12-11
抓取方式：厂商文档站公开页，GET 整页 HTML（77,832 字节，纯 LF）
原始快照：同目录 `cast-ck-metrics-suite-2026-12-11.html`

对应文章：《[inFusion 拆解：架构分析工具的度量金字塔、23 类设计缺陷与「缺陷 ↔ 指标」关系](https://maijun-sec.github.io/2026/12/11/infusion-architecture-analysis/)》

## 现行链接

<https://doc.castsoftware.com/export-v2/tg/information-guides/information-guides-by-cast-aip-component/cms-assessment-model/cms-assessment-model-information-cast-metrics/cms-assessment-model-information-cast-enforce-object-oriented-metrics-chidamber-and-kemerer-metrics-suite/>

⚠️ 文章最初引用的旧地址（`doc.castsoftware.com/export/TG/CMS+Assessment+Model+-+…`）现在会跳到一个「页面已移动」的中转页，正文取不到。**引用请用上面的现行地址。**

## 这一页讲什么

CAST 是商业应用架构分析工具，它对 CK 度量套件的六个指标逐个给了**定义、读法（viewpoints）和重构建议（refactoring）**——文章里「CK 度量套件」那段讲的就是这个结构。

页面原文的结构：

> The CK Metrics Suite is composed of 6 metrics, which are described in details in this document:
>
> - Weighted Methods per Class (WMC)
> - Depth of Inheritance Tree (DIT)
> - Number Of Children (NOC)
> - Coupling Between Object classes (CBO)
> - Response For a Class (RFC)
> - Lack of Cohesion in Methods (LCOM)

> The Chidamber and Kemerer Object-Oriented metrics aim to measure design and code quality by investigating the coupling among classes, the cohesion within classes, complexity of classes and the complexity of the inheritance hierarchy.

> To support these uses, this document provides the definition of each metric along with viewpoints to help interpret results and potential refactorings (metrics are then used as code smells to detect potential refactoring candidate classes).

最后那句是文章里「CK 度量套件：文档给每个指标写清定义、怎么读这个数、以及对应的重构动作」的直接依据。

## 高值与什么相关

> High values of the CK metrics have been shown to be correlated with:
>
> - Low productivity
> - High effort to reuse classes
> - High effort to design and implement classes
> - Number of maintenance changes
> - Number of faults
> - User reported problems.

文章里写的「高值与低产出、重用成本高、维护变更多、缺陷多、用户报障等相关」即这六条。

## 六个指标逐个摘录

页面把指标分成四类：

> WMC is a complexity metric.
> DIT and NOC are inheritance metrics.
> CBO and RFC are communication / coupling metrics.
> LCOM is a cohesion metric.

### WMC —— Weighted Methods per Class

> This metric investigates the complexity of the class.
> The Weighted Methods per Class metric is defined as the sum of all the class method's cyclomatic complexity.

读法：

> The number of methods and complexity of methods is an indicator of how much time and effort is required to develop and maintain the object.
> Objects with large number of methods are likely to be more application specific, limiting the possible reuse.
> High Weighted Methods per Class can denote that the class concentrates complex or important business logic.

重构：

> Classes with very high number of methods can be good candidates for the following refactorings:
>
> - "Move method" to a component class (with a delegation from the existing class to the component class)
> - "Extract Class" (the original class is split into two or more classes)

同段还给了 WMC 与 LCOM 联用的读法：

> In this case, it can be interesting to check the LCOM metric to detect if there is low cohesion for this class. A correlation between LCOM and WMC (low cohesion and high number of methods) would favor a split to improve design.

### DIT —— Depth of Inheritance Tree

> This metric investigates complexity of the inheritance hierarchy.
> The depth of inheritance of a class is defined as the number of ancestor levels in the inheritance tree.

读法与重构：

> The deeper a class is in the hierarchy, the more methods it is likely to inherit, making it more complex. Deeper inheritance trees indicate greater design complexity.
>
> On the other hand, very low numbers of DIT across an entire application indicates a lack of use of inheritance. The consequence of this a low level of code reuse and low maintainability of the application.

> Deep inheritance trees (usually DIT higher than 5) should be redesigned for the sake of simplicity using one of these refactoring (when applicable):
>
> - Collapse Hierarchy
> - Replace Inheritance with Delegation

**「DIT 高于 5」这个阈值出自这里**——文章讨论继承深度时引用了它。

### NOC —— Number Of Children

> This metric investigates complexity of the inheritance hierarchy.
> The Number Of Children (NOC) is the number of immediate sub-classes of the class.

> Depth is generally better than breadth in class hierarchy, since it promotes reuse of methods through inheritance.
> NOC gives an idea of the potential influence a class has on the design. Classes with large number of children may require more testing.

### CBO —— Coupling Between Object classes

> This metric investigates the coupling among classes.
> The Fan-out of a class, C, is the number of other classes that are referenced in C
> A reference to another class, A, is a reference to a method or a data member of class A.
> In the fan-out of a class multiple accesses are counted as one access.
> The Coupling Between Object classes (CBO) is equal to the fan-out of a class.

> Excessive coupling between objects is detrimental to modular design and prevents reuse. The more independent an object is, the easier it is to reuse it in another application.
> The larger the number of couples, the higher the sensitivity to changes in other parts of the design and therefore maintenance is more difficult.

> High CBO numbers might indicate that a class has to many responsibilities. Such a class is potential candidate for a refactoring where the class would delegate some the responsibilities to other classes or new classes ("Extract Class", "Extract Method"). This will increase modularity and reusability.

### RFC —— Response for a Class

> This metric investigates the coupling among classes.
> Response For a Class is complementary to Coupling Between Objects metrics. It counts all methods that can be invoked in response to a message to an object of the class.
>
> The definition of the metrics is the following:
>
> ```
> RFC = NLM + NRM where
> NLM = number of local methods in the class
> NRM = number of remote methods called by methods in the class.
> ```
>
> A given remote method is counted only once.

> The larger RFC implies longer and more complicated testing and debugging.

> Refactorings proposed for High CBO can also be proposed for high RFC classes.

### LCOM —— Lack of Cohesion in Methods

> This metric investigates cohesion within a class. Intuitively, Cohesion refers to the internal consistency within parts of the design (i.e. class).
> LCOM is measure of the interrelatedness of a class's interface. Low cohesion indicates that the class does many different things. High cohesion suggests a class is a good conceptual "chunk", a good abstraction.

> LCOM is implemented using Henderson-Sellers (1995) definition as original CK definition was ill formed and Henderson-Sellers one is easier to compute.

> At maximum cohesion LCOM* = 0.
> At minimum cohesion LCOM* = 1.

> LCOM is the most interesting metric from the point of view of refactoring.
> Classes that have LCOM close to 1 (very low cohesion) are usually either:
>
> - Proxy classes that have no or few class attributes and only redirect methods calls to other classes in order for example to control access (also called Delegate),
> - Function Libraries (old functional programming practice),
> - Classes having unused attributes,
> - Classes implementing too many concepts.

> When a class is implementing too many concepts, it should be redesigned using one of the following refactorings:
>
> - Extract Class,
> - Extract Method,
> - Add Super Class,
> - Add Sub Class.

文章里那句「LCOM 接近 1 → 拆类」对应的是这里最后一条重构清单。

### LCOM2（补充）

> Addition to LCOM, LCOM2 does not take into account methods that do not access any field. The threshold is a parameter and can be changed at will.

## 页面自列的参考文献

> A Metrics Suite for Object Oriented Design
> Chidamber, S.R. and C.F. Kemerer
> IEEE Transactions on Software Engineering, 1994. 20(6): p. 476-493.
>
> Object-Oriented Metrics: Measures of Complexity
> Brian Henderson-Sellers
> Prentice Hall; ISBN: 0132398729
>
> Refactoring: Improving the Design of Existing Code
> Martin Fowler
> Addison-Wesley Pub Co; ISBN: 0201485672
>
> The Refactoring Home Page
> http://www.refactoring.com/

## 页面标注的「在哪个版本观测到」

| 观测位置 | 版本 | 是否支持 |
| --- | --- | --- |
| CAST AIP | 8.0.x | ❓ |
| CAST AIP | 7.3.x | ❓ |
| CAST AIP | 7.2.x | ❓ |
| CAST AIP | 7.0.x | ✅ |
| RDBMS | Oracle Server | ✅ |
| RDBMS | Microsoft SQL Server | ✅ |
| RDBMS | CSS2 | ✅ |
| RDBMS | CSS1 | ✅ |
