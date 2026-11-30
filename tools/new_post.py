#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
新文章脚手架 —— 按 TeXt 主题的 front matter 规范生成一篇可直接发布的文章。

用法:
    python tools/new_post.py "标题"
    python tools/new_post.py "标题" --slug my-slug --tags "静态分析,CFG" --categories "程序分析"
    python tools/new_post.py "标题" --date 2026-01-31 --draft

生成的正文里已经放好三个小节骨架（问题 / 朴素做法 / 工程解法），
对应本站 about 页里承诺的写作三问：根因、朴素做法在哪失效、可落地的解法与代价。

注意：文件一律以无 BOM 的 UTF-8 写入 —— BOM 会让 Jekyll 认不出 front matter。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date as Date
from pathlib import Path

BOM = "﻿"
ROOT = Path(__file__).resolve().parent.parent
POSTS = ROOT / "_posts"

TEMPLATE = """---
layout: article
title: {title}
date: {date} {time}
tags: {tags}
categories: {categories}
aside:
  toc: true
mathjax: true
mermaid: true
show_edit_on_github: true
---

> **摘要**：用两三句话说明这篇文章解决了什么问题、适合谁读。

## 问题是什么

<!-- 现象 / 触发条件 / 为什么值得写 -->

## 朴素做法会在哪里失效

<!-- 常见写法，以及它失效的具体位置 -->

## 工程解法与代价

<!-- 可落地的做法，以及它带来的开销、边界与不适用场景 -->

## 小结

<!-- 一到三句话 -->
"""


def slugify(title: str) -> str:
    """ASCII 标题转 slug；非 ASCII 标题无法可靠转写，返回空串由调用方兜底。"""
    s = title.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.ASCII)
    s = re.sub(r"[\s_]+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-")


def yaml_list(raw: str) -> str:
    """把逗号分隔的字符串转成 YAML 流式序列。

    必须写成列表：`tags: A, B` 在 YAML 里是一个字符串，
    Jekyll 不会拆分它，最终会生成一个名为 "A, B" 的标签。
    """
    items = [t.strip() for t in raw.split(",") if t.strip()]
    if not items:
        return "[]"
    return "[" + ", ".join(items) + "]"


def main() -> int:
    ap = argparse.ArgumentParser(description="生成一篇 TeXt 主题的新文章")
    ap.add_argument("title", help="文章标题")
    ap.add_argument("--slug", default=None, help="URL slug（默认从标题生成；中文标题需显式指定）")
    ap.add_argument("--tags", default="", help="标签，逗号分隔")
    ap.add_argument("--categories", default="", help="分类，逗号分隔")
    ap.add_argument("--date", default=None, help="发布日期 YYYY-MM-DD（默认今天）")
    ap.add_argument("--time", default="09:00:00 +0800", help="发布时间，默认 09:00:00 +0800")
    ap.add_argument("--draft", action="store_true", help="生成草稿（文件名带 .draft 后缀，Jekyll 不发布）")
    ap.add_argument("--force", action="store_true", help="目标文件已存在时覆盖")
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    if args.date:
        try:
            d = Date.fromisoformat(args.date)
        except ValueError:
            print(f"日期格式错误: {args.date}（应为 YYYY-MM-DD）", file=sys.stderr)
            return 2
    else:
        d = Date.today()

    slug = args.slug or slugify(args.title)
    if not slug:
        slug = f"post-{d.strftime('%Y%m%d')}"
        print("提示: 标题含非 ASCII 字符，自动使用占位 slug，可用 --slug 指定", file=sys.stderr)

    name = f"{d.strftime('%Y-%m-%d')}-{slug}.md"
    if args.draft:
        name = f"{d.strftime('%Y-%m-%d')}-{slug}.draft.md"

    POSTS.mkdir(parents=True, exist_ok=True)
    target = POSTS / name
    if target.exists() and not args.force:
        print(f"已存在，未覆盖: {target}\n（要覆盖请加 --force）", file=sys.stderr)
        return 1

    tags = yaml_list(args.tags)
    categories = yaml_list(args.categories)

    content = TEMPLATE.format(
        title=args.title,
        date=d.isoformat(),
        time=args.time,
        tags=tags if tags else "[]",
        categories=categories if categories else "[]",
    )

    # 明确以无 BOM 的 UTF-8 写入
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)

    print(f"已创建: {target}")
    print(f"  发布地址: /{d.strftime('%Y/%m/%d')}/{slug}/")
    print("  写完后跑一次: python tools/validate_site.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
