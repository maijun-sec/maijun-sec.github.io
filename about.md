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

一个关于**静态代码分析**的技术笔记站。

内容大致围绕三条线：

- **程序表示** —— AST、三地址码、CFG、SSA、程序依赖图这类中间表示的取舍与构造；
- **分析算法** —— 数据流分析、污点传播、路径敏感与路径不敏感分析的工程实现；
- **引擎工程** —— 规则怎么写、误报怎么治、精度怎么度量、增量与并行怎么落地。

## 怎么写

写给自己看的技术笔记，特点是**尽量给可复现的代码和可验证的结论**，而不是复述定义。

每篇文章尽量回答三个问题：

1. 这个问题的**根因**是什么？
2. 常见的**朴素做法**会在哪里失效？
3. 有没有**可落地**的工程解法，以及它的代价？

## 站点说明

本站基于 [TeXt Theme](https://github.com/kitian616/jekyll-TeXt-theme) 构建，由 GitHub Pages 原生编译。
