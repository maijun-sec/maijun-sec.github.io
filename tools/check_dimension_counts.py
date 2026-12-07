#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""维度计数门禁：侧栏写的条数，必须等于主页里真能过滤出来的条数。

★ 这道门禁是为什么有的 ★

左侧栏的「按时间 / 按分类 / 按标签」是**在主页上做客户端过滤**的
（`_includes/scripts/site/filter.js`），而主页是 Jekyll 分页的
（`_config.yml` 的 `paginate`）。

过滤脚本**只看得见当前这一页的条目** ⇒ 文章总数一旦超过 `paginate`，
被挤到第二页的那些就再也过滤不出来。

实测踩到的形态（本仓真实发生过）：
    侧栏写着「程序分析 5」，点进去只显示「（2 篇）」，
    另外 3 篇（2026-11-30 的三篇）躺在第 2 页上。
    **构建不报错、其它门禁全绿** —— 只有人点进去才发现。

★ 为什么这条不能靠「记得抬 paginate」解决 ★

`paginate` 历史上被一路抬过：8 → 20 → 30 → 40。
每抬一次能撑一阵子，文章一过线又静默坏掉 —— 这就是「靠记忆维持的约束」
的典型形态：谁记得住、谁记得住下一次。

⇒ 所以这条约束必须**可执行地断言出来**，而不是写进注释里。
本门禁做两件事：

    1) 前置条件：主页必须是**完整列表**（条目数 == 全站文章数 == ≤ paginate）。
       不满足就是「过滤一定会漏」，直接判红，并指出该把 `paginate` 提到多少。
    2) 逐条比对：侧栏每一行的计数，必须等于主页里按该维度真能过滤出来的条数。
       分类 / 标签 / 年 / 月四个维度全查。

    侧栏的每一行靠 `data-dim` / `data-dim-value` 认领维度
    （见 `_includes/sidebar/site-nav.html`），不靠链接文案匹配 ——
    链接文案是中文、维度名也是中文，靠文本匹配迟早会错。

用法:
    python tools/check_dimension_counts.py
"""
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "_site")
CONFIG = os.path.join(ROOT, "_config.yml")
POSTS = os.path.join(ROOT, "_posts")

# 主页上的一个条目：<article class="item" ...> 的开标签（可能跨行）
ITEM_RE = re.compile(r'<article class="item"[^>]*>', re.S)
# 侧栏的一行：链接（带维度元数据）+ 紧随其后的计数
ROW_RE = re.compile(
    r'<a class="site-nav__link" data-dim="(?P<dim>[^"]*)" data-dim-value="(?P<val>[^"]*)"[^>]*>'
    r'.*?<span class="site-nav__count">(?P<count>\d+)</span>',
    re.S,
)
DATA_RE = re.compile(r'data-post-([a-z]+)="([^"]*)"')
PAGINATE_RE = re.compile(r"^paginate:\s*(\d+)\s*$", re.M)

problems = []
checks = 0


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def split_list(raw):
    return [x.strip() for x in raw.split(",") if x.strip()]


def main():
    global checks

    # ---------- 读配置与源文件 ----------
    cfg = read(CONFIG)
    m = PAGINATE_RE.search(cfg)
    if not m:
        print("错误：_config.yml 里找不到 paginate", file=sys.stderr)
        return 2
    paginate = int(m.group(1))

    post_files = []
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md"):
            continue
        if name.endswith(".draft.md"):
            continue  # 草稿不发布
        post_files.append(name)
    post_count = len(post_files)

    index = read(os.path.join(SITE, "index.html"))
    if not index:
        print("错误：_site/index.html 不存在 —— 先跑 bundle exec jekyll build", file=sys.stderr)
        return 2

    # ---------- 主页上的条目 ----------
    items = []
    for tag in ITEM_RE.finditer(index):
        attrs = dict(DATA_RE.findall(tag.group(0)))
        items.append(attrs)

    # ---------- 前置条件：主页必须是完整列表 ----------
    checks += 1
    if len(items) != post_count:
        problems.append(
            "主页只渲染了 %d 条，全站有 %d 篇 —— 主页已经不是完整列表，"
            "客户端过滤一定漏（被挤到后续页的文章过滤不出来）"
            % (len(items), post_count))
    checks += 1
    if post_count > paginate:
        problems.append(
            "文章数 %d > paginate %d —— 主页已分页，过滤必然漏。"
            "把 _config.yml 的 paginate 提到至少 %d"
            % (post_count, paginate, post_count))

    # ---------- 逐条比对侧栏计数 ----------
    rows = list(ROW_RE.finditer(index))
    checks += 1
    if not rows:
        problems.append("主页侧栏里没找到带 data-dim 的导航行 —— site-nav.html 的结构变了？")

    for row in rows:
        dim = row.group("dim")
        val = row.group("val")
        shown = int(row.group("count"))

        if dim == "category":
            got = sum(1 for it in items if val in split_list(it.get("categories", "")))
        elif dim == "tag":
            got = sum(1 for it in items if val in split_list(it.get("tags", "")))
        elif dim == "year":
            got = sum(1 for it in items if it.get("year", "") == val)
        elif dim == "month":
            parts = val.split("-")
            year, month = (parts + [""])[:2]
            got = sum(1 for it in items
                      if it.get("year", "") == year and it.get("month", "") == month)
        else:
            problems.append("侧栏出现了未知维度 %r（data-dim）" % dim)
            continue

        checks += 1
        if got != shown:
            problems.append(
                "维度 %s=%s：侧栏写 %d 篇，主页里真能过滤出 %d 条"
                % (dim, val, shown, got))

    # ---------- 汇总 ----------
    print("全站文章 %d 篇 · paginate %d · 主页条目 %d 条 · 侧栏维度行 %d 行"
          % (post_count, paginate, len(items), len(rows)))
    if problems:
        print("\n问题 %d 条：" % len(problems))
        for p in problems:
            print("  x %s" % p)
        print("\nFAILED")
        return 1
    print("OK —— 侧栏计数与主页过滤结果逐条一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
