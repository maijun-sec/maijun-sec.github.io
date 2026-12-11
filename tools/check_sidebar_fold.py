#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按年折叠接线门禁：侧栏「按时间」树与时间轴页的折叠必须自洽。

★ 这道门禁盯的是什么 ★

「按时间」有两处按年分组，折叠是两套实现：

    侧栏（_includes/sidebar/site-nav.html）
        年份行里一个 <button>，控制该年月份子列表的 `hidden` 属性。
        为什么不用 <details>：年份那一行本身是过滤链接（/?year=2026），
        把 <a> 塞进 <summary> 会同时触发跳转与展开。

    时间轴页（_layouts/taxonomy.html）
        原生 <details>/<summary>，不依赖脚本、键盘可达。

    归档页（_layouts/archive.html + _includes/article-list.html 的 fold_by_year）
        也是原生 <details>/<summary>，同一口径；★ 但它多一层交叉 ——
        它带标签筛选（scripts/archieve.js），而**折起来的内容看不见**
        ⇒ 筛选命中旧年份时必须把那几年展开，否则用户以为「那篇文章不见了」。

两处都可能在改动中悄悄坏掉，而**坏掉的样子是「页面照常渲染」**：
    - 折叠按钮被删了 → 侧栏月份恒展开（没人会抱怨，文章多了才明显）
    - `aria-expanded` 说展开、子列表却带着 `hidden` → 屏幕阅读器与视觉不一致
    - `aria-controls` 指着一个不存在的 id → 折叠对辅助技术失效
    - 默认展开的不是最新的一年 → 新文章所在的那一年默认折着，最不显眼
    - 折叠时把年份的过滤链接弄丢 → 「按年过滤」这个入口没了
    - 时间轴页的月份锚点被删 → 深链（#y2026-m11）落空

⇒ 所以这些都必须**可执行地断言**，而不是靠记性维持。

用法:
    python tools/check_sidebar_fold.py
"""
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "_site")
POSTS = os.path.join(ROOT, "_posts")

# ★ 文章的年份/月份取自 **front matter 的 date**，不是文件名 ★
# 站点的 permalink 是 /:year/:month/:day/:title/ ⇒ Jekyll 用 front matter 的 date；
# 文件名里的日期只是命名习惯（发布日期重排后文件名仍带旧日期）。
FM_DATE = re.compile(r"(?m)^date:\s*(\d{4})-(\d{2})-(\d{2})")

FOLD_BTN_RE = re.compile(r'<button[^>]*class="site-nav__fold"[^>]*>', re.S)
SUBLIST_RE = re.compile(r'<ul class="site-nav__sublist"([^>]*)>', re.S)
YEAR_LINK_RE = re.compile(r'<a class="site-nav__link" data-dim="year" data-dim-value="(\d{4})"')
MONTH_LINK_RE = re.compile(r'<a class="site-nav__link" data-dim="month" data-dim-value="(\d{4})-(\d{2})"')
DETAILS_RE = re.compile(r'<details class="taxonomy__group taxonomy__year"( open)?>', re.S)

problems = []
checks = 0


def read(path):
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def attr(tag_text, name):
    """从标签文本里取属性值。"""
    m = re.search(r'\b%s="([^"]*)"' % re.escape(name), tag_text)
    return m.group(1) if m else None


def post_years():
    """从 front matter 读出每篇文章的年份与月份。"""
    out = {}
    if not os.path.isdir(POSTS):
        return out
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md") or name.endswith(".draft.md"):
            continue
        body = read(os.path.join(POSTS, name))
        m = FM_DATE.search(body)
        if not m:
            problems.append("文章 %s 的 front matter 里没有 date" % name)
            continue
        out.setdefault(m.group(1), []).append(m.group(2))
    return out


def main():
    global checks

    index = read(os.path.join(SITE, "index.html"))
    timeline = read(os.path.join(SITE, "timeline.html"))
    if not index:
        print("错误：_site/index.html 不存在 —— 先跑 bundle exec jekyll build", file=sys.stderr)
        return 2
    if not timeline:
        print("错误：_site/timeline.html 不存在 —— 先跑 bundle exec jekyll build", file=sys.stderr)
        return 2

    years = post_years()
    if not years:
        print("错误：_posts 下没有读到任何带 date 的文章", file=sys.stderr)
        return 2
    newest = max(years)
    year_counts = {y: len(ms) for y, ms in years.items()}

    # ================= 侧栏 =================
    btns = list(FOLD_BTN_RE.finditer(index))
    checks += 1
    if not btns:
        problems.append("侧栏里没有折叠按钮 —— site-nav.html 的按年折叠被去掉了？")

    btn_by_year = {}
    for b in btns:
        year = attr(b.group(0), "data-year")
        expanded = attr(b.group(0), "aria-expanded")
        controls = attr(b.group(0), "aria-controls")
        if not year or not expanded or not controls:
            problems.append("折叠按钮缺属性：data-year=%r aria-expanded=%r aria-controls=%r"
                            % (year, expanded, controls))
            continue
        btn_by_year[year] = (expanded, controls)

    sublists = {}
    for m in SUBLIST_RE.finditer(index):
        attrs = m.group(1)
        sid = attr(attrs, "id")
        if not sid:
            problems.append("侧栏月份子列表没有 id —— 折叠按钮的 aria-controls 会指空")
            continue
        sublists[sid] = ("hidden" in attrs)

    year_links = set(YEAR_LINK_RE.findall(index))
    checks += 1
    if year_links != set(btn_by_year):
        problems.append("侧栏年份入口与折叠按钮对不上：链接 %s，按钮 %s"
                        % (sorted(year_links), sorted(btn_by_year)))
    checks += 1
    if year_links != set(years):
        problems.append("侧栏年份集合与文章年份集合对不上：侧栏 %s，文章 %s"
                        % (sorted(year_links), sorted(years)))

    for year, (expanded, controls) in sorted(btn_by_year.items()):
        checks += 1
        if controls not in sublists:
            problems.append("%s 年的折叠按钮 aria-controls=%r 指向的子列表不存在"
                            % (year, controls))
            continue
        hidden = sublists[controls]
        checks += 1
        if (expanded == "true") == hidden:
            problems.append("%s 年：aria-expanded=%r 与子列表的 hidden=%r 互相矛盾"
                            % (year, expanded, hidden))

    # 默认展开的应当且仅当是最新的一年（与时间轴页同口径）
    expanded_years = sorted(y for y, (e, _c) in btn_by_year.items() if e == "true")
    checks += 1
    if expanded_years != [newest]:
        problems.append("侧栏默认展开的年份是 %s，应当只有最新的一年 %s"
                        % (expanded_years, newest))

    # 每个年份子列表里的月份链接都属于该年
    parts = re.split(r'(?=<ul class="site-nav__sublist")', index)
    for part in parts[1:]:
        sid = attr(part[:200], "id")
        months = MONTH_LINK_RE.findall(part)
        checks += 1
        if not months:
            problems.append("侧栏子列表 %s 里没有月份链接" % sid)
            continue
        year = sid.split("year-")[-1] if sid and "year-" in sid else None
        for my, mm in months:
            checks += 1
            if year and my != year:
                problems.append("侧栏 %s 年的分组里混进了 %s-%s 月的链接"
                                % (year, my, mm))

    # ================= 时间轴页 =================
    details = list(DETAILS_RE.finditer(timeline))
    checks += 1
    if len(details) != len(years):
        problems.append("时间轴页的年份分组 %d 个，文章年份 %d 个 —— 对不上"
                        % (len(details), len(years)))

    open_years = []
    for i, d in enumerate(details):
        # 该 <details> 到下一个 </details> 之间的内容
        start = d.end()
        nxt = timeline.find("<details class=\"taxonomy__group taxonomy__year\"", start)
        chunk = timeline[start:nxt if nxt > 0 else len(timeline)]
        m = re.search(r'<h2 class="taxonomy__heading" id="y(\d{4})">', chunk)
        if not m:
            problems.append("时间轴页第 %d 个年份分组里没有带 id 的年份标题" % (i + 1))
            continue
        year = m.group(1)
        if d.group(1):
            open_years.append(year)
        checks += 1
        items = len(re.findall(r'class="taxonomy__item"', chunk))
        if items != year_counts.get(year, 0):
            problems.append("时间轴页 %s 年列了 %d 篇，文章有 %d 篇"
                            % (year, items, year_counts.get(year, 0)))
        # 月份锚点还在（深链要靠它）
        months = set(years.get(year, []))
        anchors = set(re.findall(r'id="y%s-m(\d{2})"' % year, chunk))
        checks += 1
        if anchors != months:
            problems.append("时间轴页 %s 年的月份锚点 %s 与文章的月份 %s 对不上"
                            % (year, sorted(anchors), sorted(months)))

    checks += 1
    if open_years != [newest]:
        problems.append("时间轴页默认展开的年份是 %s，应当只有最新的一年 %s"
                        % (open_years, newest))

    # ================= 归档页 =================
    # ★ 归档页的年份分组是**第四处**按年分组（顶栏「归档」进得来），
    #   它与侧栏、时间轴页同口径：原生 <details>，默认只展开最新的一年。
    #   ⇒ 它的坏法与前两处一样是「页面照常渲染」：折叠被去掉只是少了个箭头，
    #     而筛选命中折起的年份时用户会以为「那篇文章不见了」。
    archive = read(os.path.join(SITE, "archive.html"))
    checks += 1
    if not archive:
        problems.append("错误：_site/archive.html 不存在 —— 归档页没了？")
    else:
        arc_details = list(DETAILS_RE.finditer(archive))
        checks += 1
        if len(arc_details) != len(years):
            problems.append("归档页的年份分组 %d 个，文章年份 %d 个 —— 对不上"
                            % (len(arc_details), len(years)))
        # 每个分组都要有一个 <section> 包着（过滤脚本按 section 找分组）
        # ⇒ 只数 .js-result 区域里的：主题的评论区也有 <section>，但它不在这个区域里
        js_result = archive.split('class="js-result', 1)
        arc_region = js_result[1] if len(js_result) > 1 else ""
        checks += 1
        if arc_region.count("<section>") != len(arc_details):
            problems.append("归档页 .js-result 区域里的 <section> 数 %d 与年份分组数 %d "
                            "对不上 —— 过滤脚本会找不到分组"
                            % (arc_region.count("<section>"), len(arc_details)))

        arc_open_years = []
        for i, d in enumerate(arc_details):
            start = d.end()
            nxt = archive.find('<details class="taxonomy__group taxonomy__year"', start)
            chunk = archive[start:nxt if nxt > 0 else len(archive)]
            m = re.search(r'<h2 class="taxonomy__heading"[^>]*>(\d{4})</h2>', chunk)
            if not m:
                problems.append("归档页第 %d 个年份分组里没有年份标题" % (i + 1))
                continue
            year = m.group(1)
            if d.group(1):
                arc_open_years.append(year)
            checks += 1
            items = len(re.findall(r'<li class="item"', chunk))
            if items != year_counts.get(year, 0):
                problems.append("归档页 %s 年列了 %d 篇，文章有 %d 篇"
                                % (year, items, year_counts.get(year, 0)))

        checks += 1
        if arc_open_years != [newest]:
            problems.append("归档页默认展开的年份是 %s，应当只有最新的一年 %s"
                            % (arc_open_years, newest))

        # ★ 折叠 + 筛选的交叉处：折起来的内容看不见 ⇒ 筛选命中旧年份时
        #   必须把那几年展开，否则用户会以为「那篇文章不见了」。
        checks += 1
        if "find('details')" not in archive or "prop('open'" not in archive:
            problems.append("归档页的过滤脚本里没有「筛选时展开命中的年份」的逻辑"
                            "（scripts/archieve.js）—— 折起的旧年份里的命中结果看不见")

    # ================= 汇总 =================
    print("文章 %d 篇 · 年份 %d 个（最新 %s）· 侧栏折叠按钮 %d 个 · 时间轴年份分组 %d 个"
          % (sum(year_counts.values()), len(years), newest, len(btns), len(details)))
    if problems:
        print("\n问题 %d 条：" % len(problems))
        for p in problems:
            print("  x %s" % p)
        print("\nFAILED")
        return 1
    print("OK —— 侧栏、时间轴与归档页的按年折叠接线自洽")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
