---
layout: article
title: 数据流分析的合流规则：为什么 kill 不能落到全局状态
date: 2026-11-30 09:00:00 +0800
tags: [数据流分析, 精度, 引擎工程]
categories: [程序分析]
aside:
  toc: true
mathjax: true
mermaid: true
show_edit_on_github: true
---

> **摘要**：污点分析要能报出漏洞，就必须遵守一条容易被违反的纪律：**kill 只能在产生它的那条路径上生效，不能落到全局状态**。合流的方式则由分析语义决定——**may 分析（可能为真）取并集，must 分析（必然为真）取交集**。本文用一个典型漏检的形状说明：把「路径局部的事实」提升成「全局事实」，会让分析器在最常见的控制流形态上集体失明。

<!--more-->

## 一个看起来没问题的实现

写数据流分析引擎时，赋值语句的处理几乎都是同一套形状：**kill + gen**。

> 以下代码块均为**示意**，用来说明结构，不是某个具体项目的 API。

```java
// 伪代码：块内逐条指令处理
// killedFacts()：这次覆盖写作废掉的旧事实集合，通常就是 var 上原有的全部事实
for (Instruction insn : block.instructions()) {
    if (insn.isWriteTo(var)) {                   // 覆盖写
        state.kill(var, insn.killedFacts());     // 作废 var 上原有的事实
        state.gen(var, insn.rhsFacts());         // 写入新的事实
    }
}
```

这个写法本身没错。`x = "safe"` 确实让 `x` 上原有的污点失效，`x = user` 确实让 `x` 带上 `user` 的污点。

问题不在赋值语句，而在**这些赋值发生在不同的分支里，最后要在合流点上合并**的时候。

## 它在哪失效

先看这段代码：

```c
void handle(int flag, const char *user) {
    char *x;

    if (flag) {
        x = "constant";        // 分支 A：x 被覆盖，干净
    } else {
        x = user;              // 分支 B：x 承接了 user 的污点
    }

    sink(x);                   // 无论走哪个分支，x 都可能带 user 的污点
}
```

这里期望的行为很清楚：**两个分支的输出取并集**，`x` 带污点，报出来。

而下面这种「看起来也合理」的合流实现会漏掉它：

```java
// 伪代码：合流
Map<Var, Set<Taint>> merged = new HashMap<>();
for (BasicBlock pred : block.predecessors()) {
    mergeIn(merged, stateAfter(pred));
}

// mergeIn 内部：
void mergeIn(Map<Var, Set<Taint>> merged, Map<Var, Set<Taint>> incoming) {
    for (var e : incoming.entrySet()) {
        Set<Taint> acc = merged.computeIfAbsent(e.getKey(), k -> new HashSet<>());
        acc.addAll(e.getValue());          // 看起来是并集
    }
}
```

并集本身没错。问题出在别处：**如果 `kill` 不是记录在路径上，而是直接从某个共享的全局结构里删掉标签**。

```java
// 伪代码 —— 有问题的 kill：直接改全局状态
void kill(Var var, Set<Taint> taints) {
    globalFactsOf(var).removeAll(taints);   // ← 路径局部的事实被提升成了全局事实
}
```

于是执行顺序变成：

1. 先处理分支 A：`x = "constant"` → 覆盖写把 `x` 上的 `UNTRUSTED` 标签作废 → 全局结构里这个标签被删掉；
2. 再处理分支 B：`x = user` → `gen(x, UNTRUSTED)` → 标签又被加回来；
3. 合流：`x` 带 `UNTRUSTED` —— 这一次侥幸对了。

但只要**处理顺序反过来**，或者分支 B 里没有重新赋值 `x`，结论就完全相反：

```c
void handle(int flag, const char *user) {
    char *x = user;            // x 带污点（入口就带）

    if (flag) {
        x = "constant";        // 分支 A：kill 掉了 x 的污点
    }
    // 分支 B：什么都不做，x 仍带污点

    sink(x);                   // 这里 x 可能仍带 user 的污点
}
```

- 处理顺序 A → B：分支 A 把全局标签删了 → 分支 B 没有 `gen` 把它加回来 → 合流时 `x` 是干净的 → **漏检**。
- 处理顺序 B → A：分支 A 的 `kill` 发生在最后 → 结果碰巧是对的。

**同一个程序，同一份代码，只是块的处理顺序不同，结论就相反。** 这就是这类缺陷最危险的地方：它不崩溃、不报错，它只是安静地少报。更麻烦的是，它的结果依赖块的处理顺序，而**遍历顺序通常没被写进测试断言**——所以它能在 CI 里长期绿灯。

## 根因：污点是 may 属性

把上面的现象抽象一下就清楚了。

「`x` 带污点」这个事实的含义是：**在这条执行路径上，`x` 的值可能源自不可信输入**。

这是一个 **may 属性**（可能为真），不是一个 must 属性。may 属性的合流规则就是**并集**：

$$
\operatorname{join}(S_1, S_2) = S_1 \cup S_2
$$

含义很直白：只要有一条路径上 `x` 是脏的，合流点上 `x` 就可能是脏的。

`kill` 的含义则是：**在这条路径上，从这里往后的这条事实不再成立**。

关键在于「**在这条路径上**」这四个字。kill 产生的是一个**路径局部的事实**：

$$
\operatorname{kill}_p(S) = S \setminus \{t \mid t \text{ 在路径 } p \text{ 上被覆盖}\}
$$

它绝不能被提升成全局事实。一旦提升，合流就失去了「取并集」的意义——因为被抹掉的那个标签，是从**所有**路径上消失的，包括那些根本没有发生覆盖的路径。

### 一张表

分析语义和合流方式是成对出现的，不能各选各的：

| 分析类型 | 事实的含义 | 合流方式 | 用错的后果 |
| --- | --- | --- | --- |
| may（污点、可能为真） | 存在一条路径使之为真 | 并集 $\cup$ | 用交集会**漏报** |
| must（确定、必然为真） | 所有路径都使之为真 | 交集 $\cap$ | 用并集会**误报** |

> 还有一个容易混淆的点：引擎里同时维护着「污点」和「确定安全」两套标签，于是某条指令的 `kill` 只对其中一套生效，另一套走了「全局抹除」的分支。表现出来就是「某些标签的行为符合预期，另一些完全不对」——因为它们的合流语义根本不是一套。

## 正确的实现骨架

把「路径局部事实」和「全局状态」分开，代码长这样：

```java
// 伪代码 —— 块内传播：kill 与 gen 都作用在「本块的输出状态」上，不碰任何共享结构
BlockState propagate(Block block, BlockState in) {
    BlockState out = in.copy();          // 拷贝，绝不共享可变结构

    for (Instruction insn : block.instructions()) {
        if (insn.isWriteTo(var)) {
            out.kill(var, insn.killedFacts());   // 只从 out 这份拷贝里移除
            out.gen(var, insn.rhsFacts());
        }
    }
    return out;
}

// 合流：纯并集，且不做任何 kill（这里讨论的是 may 分析）
BlockState merge(List<BlockState> incoming) {
    BlockState result = BlockState.empty();
    for (BlockState s : incoming) {
        result.unionWith(s);              // 只有 union
    }
    return result;
}
```

三条纪律：

1. **状态不共享**：每个块拿到的是输入状态的**拷贝**，块内的 `kill` 不可能影响别的块。
2. **kill 只在块内发生**：合流点不产生 kill，只做 union——这是本文讨论的 may 分析下的写法。must 分析里 kill 同样发生在块内，只是合流取交集：**每条入边各自做一次 kill 再取交集，也是合法的**。
3. **合流是纯函数**：`merge` 不修改传入的任何状态。

### 怎么验证它是对的

别靠「读代码觉得对」。验证分两级：**一级任何引擎五分钟能做完，二级需要大语料。**

**一级：最小用例，手动对调两个分支块的先后。**

用上面那个 `handle` 就够了：无论块的处理顺序如何，`x` 必须带污点。

1. 把这个用例做成回归测试，断言 `sink(x)` 会被报出来。
2. 在测试里**手动对调两个分支块的先后**，再跑一遍。
3. 两次结论不同——一次报、一次不报——就说明引擎里还残留着共享状态。

这一步不需要语料，也不需要写脚本，只需要一个能改块遍历顺序的开关（多数引擎里就是遍历前驱集合的顺序）。

> **没有语料时怎么做？** 就做到一级为止。语料只是把结论从「一个例子」推广到「一批例子」，不是验证的前提。**先拿到那个确定性的结论，再去攒语料。**

**二级：批量打乱遍历顺序，量「顺序敏感性」。**

在语料上跑多次，每次打乱遍历顺序，比较两次的 finding 集合。

- **怎么比**：取两次 finding 集合的**对称差**——两次都出现的是稳定项，只有一次出现的是可疑项。比较的是**集合**，不是条数；顺序变了但集合没变，才是真正的稳定。
- **差多少算可疑**：这里不需要精确阈值。**只要两次结果不完全相同，就值得查**——同样的输入、不同的遍历顺序得到不同结论，本身就说明有东西依赖了顺序。差一条和差一百条同样值得查，只是严重程度不同。
- **怎么查**：把差异条目定位回源码，看它落在哪两个块之间；如果某条差异在多次打乱后稳定出现，它就指向一个确定的共享状态位置。

> 第二级尤其值得做成常态化指标：遍历顺序是引擎里最容易藏共享可变状态的地方，而共享可变状态又是最难靠 code review 发现的一类缺陷。

## 代价：路径敏感不是免费的

守住上面的纪律，得到的只是一个**路径不敏感**的 may 分析：合流之后，只知道「x 可能是脏的」，不知道「是哪条路径脏的」。

这会带来一类无法避免的误报：

```c
void handle(int flag, const char *user) {
    char *x;
    if (flag) {
        x = sanitize(user);   // 分支 A：已经消毒
    } else {
        x = user;             // 分支 B：仍是脏的
    }
    sink(x);
}
```

路径不敏感的分析在合流点只能说「x 可能是脏的」，于是 `sanitize` 这个消毒函数形同虚设——**只要一个分支没消毒，合流点就整体失去消毒语义**。

要区分这两条路径，就得做**路径敏感**：

$$
\text{state} = (\mathrm{path\_condition},\ \mathrm{taint\_facts})
$$

合流时不再简单并集，而是按路径条件分流：

```mermaid
graph LR;
    E["entry<br/>x tainted"] --> C{"flag"}
    C -->|"true"| A["branch A<br/>x = sanitize(user)<br/>x clean"]
    C -->|"false"| B["branch B<br/>x = user<br/>x tainted"]
    A --> M["merge<br/>按路径条件分流"]
    B --> M
    M --> S["sink(x)<br/>分支 B 仍脏"]
```

代价是**状态空间膨胀**：路径条件随分支数指数增长，合流点要维护多份状态，跨函数传播时还要处理状态合并。

工程上通常这么折中：

| 策略 | 做法 | 代价 |
| --- | --- | --- |
| 路径不敏感 | 合流点取并集 | 简单、快；有「一个分支没消毒就全废」的系统性误报 |
| 路径敏感（有限） | 只对少数「敏感合流点」做路径分流 | 精度提升明显；需要定义「敏感点」的判据 |
| 消毒函数感知 | 把 `sanitize` 建模成「消除特定标签」的转换 | 精度最高；依赖消毒函数的正确识别与建模 |
| 摘要抽象 | 合流点按摘要（如「是否被消毒过」）合并状态 | 折中；摘要的设计是新的精度瓶颈 |

**没有普适最优解，只有针对具体误报形状的取舍。** 但无论选哪种，上面那三条纪律都得先守住——否则连「路径不敏感」这个基线精度都保不住。

## 小结

1. 污点是 **may 属性**，may 合流是**并集**（must 合流是**交集**）；`kill` 是**路径局部事实**，不能落到全局状态。
2. 把 kill 提升成全局抹除，会让分析结果**依赖块的处理顺序**——一个安静、不崩溃、而且能在 CI 里长期绿灯的漏检来源。
3. 实现上的三条纪律：状态拷贝、kill 只在块内、合流是纯函数。
4. 验证方式：先用最小用例手动对调分支块的顺序（一级，不需要语料），再在语料上量「顺序敏感性」这个指标（二级）。
5. 路径敏感是精度升级的手段，但它建立在基线语义正确的前提上；基线错了，越往上盖楼越歪。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 污点是 **may 属性**：合流点只能取并集，「x 可能是脏的」分不出是哪条路径脏的；must 分析是它的对偶，合流点取交集 | [Monotone data flow analysis frameworks](https://doi.org/10.1007/bf00290339)（Kam & Ullman，Acta Informatica 7(3)，1977，同行评审） |
| 数据流分析在「格上的传递函数 + 迭代到不动点」的框架下求解；`gen` / `kill` 是描述块内「产生 / 杀死某个事实」的经典形式 | [A unified approach to global program optimization](https://doi.org/10.1145/512927.512945)（Kildall，POPL 1973，同行评审） |

本文的代码块是**示意伪代码**（`sanitize` / `sink` 都是占位名），不引用任何第三方源码；「kill 落到全局状态」这一类反例是本文构造的最小用例，「实现上的三条纪律」也是本文自己的工程约定。

*如果这篇文章对你有用，欢迎在 [GitHub](https://github.com/maijun-sec/maijun-sec.github.io) 上提 issue 讨论。*
