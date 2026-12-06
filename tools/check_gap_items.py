#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""缺口清单门禁：把 12 篇登记文章的「还没到位的」清单**抽出来**，逐篇给读数。

★ WHY THIS EXISTS ★
上游的 `doc/tech-docs/blog-gap-status-2026-12-05.md` §2.1 有一张逐篇表，每篇记
「条数 / 已修 / 部分修 / 未修」。那三个数是**从博客正文里读出来的** —— 而博客
里每篇的条目写法不一样：

  * 编号式   `N. **（已修）判定进仓了。**`      —— 评测篇
  * 编号式   `N. ~~**没有，压得对不对的量具。**~~ **已修。**` —— 压缩篇
  * 中文式   `**第一条，主会话看不到技能目录。**` —— 技能篇
  * 中文式   `**一、风险分级驱动的自动放行在仓内没有客户端。**` —— 权限篇
  * 表格式   `| **遗忘机制还欠两件事** | … |`    —— 记忆篇 / 意图识别篇

于是「这一条算已修还是未修」**不是文章自己的声明，是读的人判断出来的**。本轮
在评测篇就撞上了这个形状：第 6 条内容上已经修好，却没带状态前缀 —— 按前缀机械
数是「已修 10」，按内容数是「已修 11」，**两个数都能自圆其说**。

本门禁做两件事：

  1. **结构检查（会红）**：定位不到文章 / 小节、或抽不出条目 ⇒ 报出来。
  2. **逐篇读数（只打印）**：给出「条数 / 已修 / 部分修 / 未修」。
     ★ 本门禁**不硬编码任何计数** —— 硬编码就是第二份会漂的数；上游那张表
     才是唯一一份。这份读数是用来**核对上游那张表**的，不是替代它。
     ★ 「部分修」的判据只认**字面上的**标记，不猜语义。猜语义的那版把
     「美元口径已经分叉」「反思回路没有接进生产路径」这两条**仍然开着**的项
     误判成「已修」。
     ★ 第二十二轮补了一条**优先级**：**显式状态前缀压过字面词**。
     起因是一次**两边读数不一致** —— 同一个标题「只做了一半 / 只量了一半」，
     我这边按字面读成「部分修」，上游登记表读成「未修」。回源核了内容：
     那个「一半」说的是**交付的完整度**，不是**缺口关掉了多少**。
     ⇒ 修法不是改数字，是让**文章自己声明状态**（`（未修）` / `（部分修好）`）。
     ⇒ 改完之后，两边在**门禁能解析的那几篇**上读数完全一致；
     剩下的差异全在**表格式**那几篇 —— 那里三态写在同一格，机械上分不开。
    ★ 表格式的解法是**把状态显式写进第一格**（`（已修）` / `（部分修好）`）——
     第二十五轮起 `agent-memory` §4.12 已经这么做了 ⇒ 那篇的三态**现在能读**。
     ⇒ 门禁输出里那句说明是**算出来的**（看这篇有几条带显式状态），不是写死的：
     写死就会在文章改好之后还在说「机械上分不开」—— 一句恒为真的假话。

用法：

    python tools/check_gap_items.py            # 全部登记文章
    python tools/check_gap_items.py --post agent-evaluation
"""
import io
import os
import re
import sys

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG, "_posts")

# ★ 与上游登记表 §2.1 对应的 12 篇：文件名 → (章节号, 清单格式)
# 章节号只用来定位小节，清单格式只决定怎么抽条目 —— 都不是数据。
REGISTERED = [
    ("2026-12-04-agent-evaluation", "4.10", "numbered"),
    ("2026-12-04-agent-interop-protocols", "4.8", "numbered"),
    ("2026-12-04-agent-memory", "4.12", "table"),
    ("2026-12-04-agent-observability-cost", "4.10", "numbered"),
    ("2026-12-04-agent-permission", "4.9", "bold_para"),
    ("2026-12-04-agent-reasoning-budget", "4.9", "numbered"),
    ("2026-12-04-agent-sandbox-isolation", "4.10", "numbered"),
    ("2026-12-04-agent-skills", "4.6", "bold_para"),
    ("2026-12-04-agent-tool-calling", "4.9", "numbered"),
    ("2026-12-03-intent-recognition", "4.9", "table"),
    ("2026-12-04-memory-compression", "4.11", "numbered"),
    ("2026-12-04-task-decomposition", "4.10", "numbered"),
]

NUM = re.compile(r"^(\d+)\.\s+(.*)$")
STRIKE = re.compile(r"^~~\*\*(.+?)\*\*~~")
BOLD = re.compile(r"^\*\*(.+?)\*\*")
# 中文序号：`第一条` / `一、`
CN_ITEM = re.compile(r"^\*\*(第[一二三四五六七八九十]+条|[一二三四五六七八九十]+、)")
TABLE_ROW = re.compile(r"^\|\s*\*\*(.+?)\*\*\s*\|")
FIXED_PREFIX = "（已修"
PARTIAL_PREFIX = "（部分修好"
# ★ 第三十七轮：上游第十九封信要求给评测篇 §4.10 第 16 条标的「（部分修）」
#   **不是**「（部分修好）」的前缀 ⇒ 原先读不出来 ⇒ 那一条被记成「未修」
#   ⇒ 我方 22/8/103 与上游 22/9/102 对不上（**是门禁测错了对象**）。
PARTIAL_PREFIX_ALT = "（部分修）"
# 标签**写法**不认识时要报出来 —— 否则它静悄悄变成「未修」，而三个数照样齐整。
KNOWN_LABELS = ("已修", "部分修", "未修")
LABEL_RE = re.compile(r"^（([^）]{0,16})）")
# ★ 第二十二轮：显式的「未修」也要能压过字面词（见 classify 的顺序）
OPEN_PREFIX = "（未修"
# 「修了一半」这类**字面**的部分修标记
PARTIAL_WORDS = ["修了一半", "一半"]


def find_section(lines, sec):
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("### ") and sec in ln:
            start = i
            break
    if start is None:
        return None, None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("##"):
            end = i
            break
    return start, end


def numbered_items(lines, start, end):
    """编号式：`N. **标题**`。编号重新从 1 开始 ⇒ 上一张清单结束。"""
    items = []
    cur = None
    for ln in lines[start:end]:
        m = NUM.match(ln)
        if m:
            n = int(m.group(1))
            if n == 1 and items:
                break
            if cur:
                items.append(cur)
            cur = [n, m.group(2)]
        elif cur is not None and (ln.startswith("#") or ln.startswith("|")):
            items.append(cur)
            cur = None
    if cur:
        items.append(cur)
    return items


def bold_para_items(lines, start, end):
    """中文序号式：`**第一条，……**` / `**一、……**`。"""
    items = []
    n = 0
    for ln in lines[start:end]:
        if CN_ITEM.match(ln.strip()):
            n += 1
            items.append([n, ln.strip()])
    return items


def table_items(lines, start, end):
    """表格式：首格是加粗短板的行。"""
    items = []
    n = 0
    for ln in lines[start:end]:
        if not ln.startswith("|"):
            continue
        m = TABLE_ROW.match(ln.strip())
        if m:
            n += 1
            items.append([n, "**%s**" % m.group(1)])
    return items


EXTRACTORS = {
    "numbered": numbered_items,
    "bold_para": bold_para_items,
    "table": table_items,
}


def title_of(rest):
    """从条目正文里取出标题与状态线索。"""
    rest = rest.strip()
    m = STRIKE.match(rest)
    if m:
        tail = rest[m.end():]
        if "已修" in tail:
            return m.group(1), "fixed"
        return m.group(1), "open"
    m = BOLD.match(rest)
    if m:
        return m.group(1), None
    return None, None


def classify(title, kind):
    if kind == "fixed":
        return "fixed"
    if title.startswith(FIXED_PREFIX):
        return "fixed"
    if title.startswith(PARTIAL_PREFIX) or title.startswith(PARTIAL_PREFIX_ALT):
        return "partial"
    # ★ 第二十二轮：显式状态**优先于**字面词 ——
    #   「（未修）按需暴露只做了一半」这个标题里的「一半」说的是**交付的完整度**，
    #   不是**缺口关掉了多少**；而「（部分修好）压缩控制面修好了一半」才是后者。
    #   ⇒ 标题一旦自己声明了状态，就用它；字面词只是**没有声明时**的兜底。
    if title.startswith(OPEN_PREFIX):
        return "open"
    for w in PARTIAL_WORDS:
        if w in title:
            return "partial"
    return "open"


def main():
    only = None
    if len(sys.argv) > 1 and sys.argv[1] == "--post":
        only = sys.argv[2]

    print("缺口清单读数门禁（计数不在本仓硬编码，上游那张表才是唯一一份）")
    problems = 0
    tot = [0, 0, 0, 0]
    for slug, sec, fmt in REGISTERED:
        if only and slug != only:
            continue
        path = os.path.join(POSTS, slug + ".md")
        if not os.path.exists(path):
            print("  [MISS] 找不到文章：%s" % slug)
            problems += 1
            continue
        lines = io.open(path, "r", encoding="utf-8").read().splitlines()
        start, end = find_section(lines, sec)
        if start is None:
            print("  [MISS] %s 找不到小节 §%s" % (slug, sec))
            problems += 1
            continue
        raw = EXTRACTORS[fmt](lines, start, end)
        if not raw:
            print("  [MISS] %s §%s 没抽到条目" % (slug, sec))
            problems += 1
            continue
        fixed = partial = open_ = 0
        explicit = 0
        for n, rest in raw:
            title, kind = title_of(rest)
            if title is None:
                print("  [MISS] %s §%s 第 %d 条 —— 读不出标题：%s"
                      % (slug, sec, n, rest[:50]))
                problems += 1
                continue
            if title.startswith((FIXED_PREFIX, PARTIAL_PREFIX, PARTIAL_PREFIX_ALT, OPEN_PREFIX)):
                explicit += 1
            lm = LABEL_RE.match(title)
            if lm and not lm.group(1).startswith(KNOWN_LABELS):
                print("  [LABEL] %s §%s 第 %d 条 —— 这个标签写法不认识：%s"
                      % (slug, sec, n, lm.group(0)))
                problems += 1
            st = classify(title, kind)
            if st == "fixed":
                fixed += 1
            elif st == "partial":
                partial += 1
            else:
                open_ += 1
        tot[0] += len(raw)
        tot[1] += fixed
        tot[2] += partial
        tot[3] += open_
        # ★ 这句说明必须是**算出来的**，不是写死的 —— 写死就会在某篇文章把三态
        #   写成显式声明之后还在说「机械上分不开」⇒ 一句恒为真的假话。
        note = ""
        if fmt == "table":
            if explicit:
                note = "  ← 表格式：三态已写成显式声明，可读（%d 条带状态）" % explicit
            else:
                note = "  ← 表格式：三态在正文里混写，机械上分不开"
        print("  %-38s §%-6s 条数 %2d  已修 %2d  部分修 %2d  未修 %2d%s"
              % (slug, sec, len(raw), fixed, partial, open_, note))
    if not only:
        print("  %-38s %-7s 条数 %2d  已修 %2d  部分修 %2d  未修 %2d"
              % ("【合计】", "", tot[0], tot[1], tot[2], tot[3]))
    print("GAP_ITEM_PROBLEMS=%d" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
