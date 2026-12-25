---
layout: article
permalink: /about.html
titles:
  en      : &EN       About
  en-GB   : *EN
  en-US   : *EN
  en-CA   : *EN
  en-AU   : *EN
  zh-Hans : &ZH_HANS  关于
  zh      : *ZH_HANS
  zh-CN   : *ZH_HANS
  zh-SG   : *ZH_HANS
  zh-Hant : &ZH_HANT  關於
  zh-TW   : *ZH_HANT
  zh-HK   : *ZH_HANT
  ko      : &KO       소개
  ko-KR   : *KO
key: page-about
---

## 这是什么

一个关于**程序分析**的技术笔记站，也会写 AI Agent、软件供应链安全与网络流量分析方向的实践。

内容按四个分类组织：

- **程序分析** —— 程序表示（AST、三地址码、CFG、SSA、程序依赖图）的取舍与构造，数据流分析、污点传播、路径敏感分析的工程实现，以及规则怎么写、误报怎么治、精度怎么度量、增量与并行怎么落地；
- **AI Agent** —— 智能体的构建、评测与工程化；
- **软件供应链安全** —— 供应链清单、依赖治理与漏洞管理；
- **网络流量分析** —— 流量的度量、分类与调度：大小流怎么认、拥塞怎么治、攻击流量怎么分诊。

分类回答「这篇文章属于哪个**方向**」，标签回答「这篇文章涉及哪些**主题词**」，两者正交：一篇文章一个分类，可以有多个标签。左侧栏和 [分类索引](categories.html) / [标签索引](tags.html) / [时间轴](timeline.html) 都按这两套维度组织。

## 怎么写

写给自己看的技术笔记，特点是**尽量给可复现的代码和可验证的结论**，而不是复述定义。

每篇文章尽量回答三个问题：

1. 这个问题的**根因**是什么？
2. 常见的**朴素做法**会在哪里失效？
3. 有没有**可落地**的工程解法，以及它的代价？

## 站点说明

本站基于 [TeXt Theme](https://github.com/kitian616/jekyll-TeXt-theme) 构建，由 GitHub Pages 原生编译。
