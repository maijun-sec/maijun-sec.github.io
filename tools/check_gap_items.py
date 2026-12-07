#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""缺口清单门禁：把 12 篇登记文章的「还没到位的」清单**抽出来**，逐篇给读数，
**并与上游登记表 §2.1 逐篇对账**。

★ WHY THIS EXISTS ★
上游的 `doc/tech-docs/blog-gap-status-2026-12-05.md` §2.1 有一张逐篇表，每篇记
→「条数 / 已修 / 部分修 / 未修」。那三个数是**从博客正文里读出来的** —— 而博客
里每篇的条目写法不一样：

  * 编号式   `N. **（已修）判定进仓了。**`      —— 评测篇
  * 编号式   `N. ~~**没有，压得对不对的量具。**~~ **已修。**` —— 压缩篇
  * 中文式   `**第一条，主会话看不到技能目录。**` —— 技能篇
  * 中文式   `**一、风险分级驱动的自动放行在仓内没有客户端。**` —— 权限篇
  * 表格式   `| **遗忘机制还欠两件事** | … |`    —— 记忆篇 / 意图识别篇

于是「这一条算已修还是未修」**不是文章自己的声明，是读的人判断出来的**。本轮
在评测篇就撞上了这个形状：第 6 条内容上已经修好，却没带状态前缀 —— 按前缀机械
数是「已修 10」，按内容数是「已修 11」，**两个数都能自圆其说**。

本门禁做三件事：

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

  3. ★★ **与上游登记表逐篇对账（第三十九轮补上）★★**
     ★ **为什么以前缺这一条**：这道门禁原来**只从博客算数**，从不读上游那张表
     ⇒ 于是「两边读数不一致」这件事**没有任何机器会发现** —— 上一轮那次回源
     对账是我**手工**做的，做对了但**下一次还是会漏**。
     ⇒ **人做的一次对账不是门禁**：它不会在下一轮自己跑。
     ★ **读的是上游**已提交的 HEAD**（`git show HEAD:…`），不是工作区 ——
     对方正在改的东西不该造成假红；而**结论要绑定到那个 commit**，所以输出
     里会打印 HEAD 的 SHA。
     ★ **对不上要报「没量到」还是报「对不上」？** 两者分开：
     - 上游仓读不到 / §2.1 表找不到 ⇒ **NOT MEASURED**（退出码 **2**），
       **不是**「一致」。**「没量到」不能与「没变」共用一个退出码** ——
       空转的绿点比红灯更坏。
     - 两边读数不等 / 篇目对不上 / 章节号对不上 / 小计对不上 ⇒ **报出来**（退出码 1）。
     ★ **对账是对上游那张表的「逐篇」对账，不是对总数**：总数相等而逐篇不等
     同样要红（那说明两篇互相抵消了，而读者只会看到「总数一样」）。
     ★ 顺带核一件事：**上游登记表头部写着它读的是我方博客的哪个 commit**
     （「博客基准」）。它落后于我方 HEAD **不是错**（那是对方还没重读），
       但**必须报出来** —— 对方的「每一轮都重读了受影响的篇目」这句话，
       只对它自己基准覆盖到的 commit 成立。

用法：
    python tools/check_gap_items.py            # 全部登记文章 + 与上游对账
    python tools/check_gap_items.py --post agent-evaluation
    python tools/check_gap_items.py --selftest  # 证明这道对账**会红**
"""
import io
import os
import re
import subprocess
import sys

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG, "_posts")
UPSTREAM = os.environ.get("AETHERCODE_REPO",
                           r"D:\work\workspace\idea\engine\AetherCode")
REGISTER_DOC = "doc/tech-docs/blog-gap-status-2026-12-05.md"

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


# ---------------------------------------------------------------- 上游登记表

def git_show(repo, rev, path):
    """读上游**已提交**的一份文件（UTF-8）。返回 None 表示读不到。"""
    p = subprocess.run(["git", "-C", repo, "show", "%s:%s" % (rev, path)],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if p.returncode != 0:
        return None
    return p.stdout


def git_head(repo):
    p = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=60)
    if p.returncode != 0:
        return None
    return p.stdout.strip()


def git_is_ancestor(repo, older, newer):
    """`older` 是不是 `newer` 的祖先（= `older` 是不是更老那一版）。

    返回 True / False；判不出来（仓库没这两个对象）返回 None。
    """
    p = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", older, newer],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=60)
    if p.returncode == 0:
        return True
    if p.returncode == 1:
        return False
    return None


def parse_upstream_table(doc):
    """解析上游登记表 §2.1 那张逐篇表。

    返回 (rows, subtotal, problems)：
      rows     —— [{slug, sec, total, fixed, partial, open, stale}]
      subtotal —— 同结构的合计行（没有则 None）
    ★ **表头认不出来 ⇒ 报出来**（不静悄悄当成「没有表」）。
    """
    problems = []
    rows = []
    subtotal = None
    lines = doc.splitlines()
    header_at = None
    for i, ln in enumerate(lines):
        if ln.startswith("| 文章 | 章节 | 条数 |"):
            header_at = i
            break
    if header_at is None:
        problems.append("上游登记表里找不到 §2.1 的表头（| 文章 | 章节 | 条数 | …）")
        return None, None, problems

    for ln in lines[header_at + 1:]:
        if not ln.startswith("|"):
            break
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 6:
            problems.append("上游登记表这一行列数不对：%s" % ln.strip()[:120])
            continue
        if set("".join(cells)) <= set("-: "):
            continue  # 分隔行
        name = cells[0].replace("*", "").strip()
        nums = []
        bad = False
        for c in cells[2:7]:
            v = c.replace("*", "").strip()
            try:
                nums.append(int(v))
            except ValueError:
                bad = True
                break
        if bad:
            problems.append("上游登记表这一行的数字读不出来：%s" % ln.strip()[:120])
            continue
        if name.startswith("小计"):
            subtotal = {"slug": "小计", "sec": cells[1].replace("*", "").strip(),
                        "total": nums[0], "fixed": nums[1], "partial": nums[2],
                        "open": nums[3], "stale": nums[4]}
            continue
        rows.append({"slug": name, "sec": cells[1].replace("*", "").strip(),
                     "total": nums[0], "fixed": nums[1], "partial": nums[2],
                     "open": nums[3], "stale": nums[4]})
    if not rows:
        problems.append("上游登记表 §2.1 一行数据都没有")
    return rows, subtotal, problems


HEX_RE = re.compile(r"^[0-9a-f]{7,40}$")


def upstream_blog_baseline(doc):
    """上游登记表头部写着它读的是我方博客的哪个 commit。

    ★ 那行的形状是「博客基准：`maijun-sec.github.io` **`806e20f7`**」——
      第一个反引号包的是**仓名**，不是 commit ⇒ 不能简单取第一个反引号块。
      ⇒ 改成**逐个候选块试**：取第一个**纯十六进制**的。
    """
    for ln in doc.splitlines():
        if "博客基准" not in ln:
            continue
        parts = ln.split("`")
        for i in range(1, len(parts), 2):  # 反引号之间的内容
            tok = parts[i].strip().strip("*").strip()
            if HEX_RE.match(tok):
                return tok
    return None


def cross_check(blog_counts, up_rows, up_subtotal):
    """逐篇对账。blog_counts: {slug: dict(total,fixed,partial,open,sec)}。"""
    problems = []
    up_by_slug = {r["slug"]: r for r in up_rows}
    for slug, b in blog_counts.items():
        key = slug.split("-", 3)[-1] if slug.count("-") >= 3 else slug
        key = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", slug)
        u = up_by_slug.get(key)
        if u is None:
            problems.append("上游登记表 §2.1 里没有 %s（我方博客有这一篇）" % key)
            continue
        for field, label in (("total", "条数"), ("fixed", "已修"),
                             ("partial", "部分修"), ("open", "未修")):
            if b[field] != u[field]:
                problems.append("%s 的%s对不上：博客读数 %d，上游登记表 %d"
                                % (key, label, b[field], u[field]))
        if b.get("sec") and u["sec"] and b["sec"] != u["sec"]:
            problems.append("%s 的章节号对不上：博客 §%s，上游登记表 §%s"
                            % (key, b["sec"], u["sec"]))
        if u["stale"]:
            problems.append("%s 的上游「描述已过期」是 %d —— 这一列我方读数不覆盖，"
                            "不认识就不当它没有" % (key, u["stale"]))
    for u in up_rows:
        key = u["slug"]
        hit = [s for s in blog_counts if re.sub(r"^\d{4}-\d{2}-\d{2}-", "", s) == key]
        if not hit:
            problems.append("上游登记表 §2.1 有 %s —— 我方博客里没有这一篇的登记" % key)
    if up_subtotal:
        s = (sum(r["total"] for r in up_rows), sum(r["fixed"] for r in up_rows),
             sum(r["partial"] for r in up_rows), sum(r["open"] for r in up_rows))
        t = (up_subtotal["total"], up_subtotal["fixed"],
             up_subtotal["partial"], up_subtotal["open"])
        if s != t:
            problems.append("上游登记表的小计行对不上逐篇求和：写着 %s，逐篇加起来是 %s"
                            % (t, s))
    return problems


def selftest():
    """反向验：这道对账**会红**。

    造两份夹具 —— 一份两边一致（应当零问题），一份把某篇的「已修」改一个数
    （应当被抓出来）⇒ 证明它不是恒真的空转门禁。
    """
    doc = """# 登记表

> 博客基准：`77165370`

### 2.1 有独立差距章节的 12 篇

| 文章 | 章节 | 条数 | 已修 | 部分修 | 未修 | 描述已过期 |
|---|---|---:|---:|---:|---:|---:|
| agent-evaluation | 4.10 | 16 | 14 | 2 | 0 | 0 |
| agent-memory | 4.12 | 15 | 1 | 3 | 11 | 0 |
| **小计** | | **31** | **15** | **5** | **11** | **0** |
"""
    rows, subtotal, problems = parse_upstream_table(doc)
    bad = 0
    if problems:
        print("[FAIL] 夹具解析就报了问题：%s" % problems)
        return 1
    if len(rows) != 2 or subtotal is None or subtotal["total"] != 31:
        print("[FAIL] 夹具解析不对：rows=%s subtotal=%s" % (rows, subtotal))
        return 1
    blog = {"2026-12-04-agent-evaluation": {"total": 16, "fixed": 14, "partial": 2,
                                             "open": 0, "sec": "4.10"},
            "2026-12-04-agent-memory": {"total": 15, "fixed": 1, "partial": 3,
                                        "open": 11, "sec": "4.12"}}
    if cross_check(blog, rows, subtotal):
        print("[FAIL] 一致的夹具被报成有问题")
        return 1
    # ★ 改一个数 ⇒ 必须被抓出来
    blog2 = dict(blog)
    blog2["2026-12-04-agent-evaluation"] = dict(blog["2026-12-04-agent-evaluation"],
                                                 fixed=13)
    ps = cross_check(blog2, rows, subtotal)
    if not ps:
        print("[FAIL] 把「已修」改了一个数却没被抓出来 —— 这道门禁是空转的")
        return 1
    # ★ 小计与逐篇不符 ⇒ 必须被抓出来
    rows2 = [dict(r) for r in rows]
    rows2[0]["total"] = 17
    if not cross_check(blog, rows2, subtotal):
        print("[FAIL] 小计与逐篇求和对不上却没被抓出来")
        return 1
    print("SELFTEST_OK：对账会红（已修数被改 / 小计与逐篇不符，各被抓一次）")
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()

    only = None
    if len(sys.argv) > 1 and sys.argv[1] == "--post":
        only = sys.argv[2]

    print("缺口清单读数门禁（计数不在本仓硬编码，上游那张表才是唯一一份）")
    problems = 0
    tot = [0, 0, 0, 0]
    blog_counts = {}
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
        blog_counts[slug] = {"total": len(raw), "fixed": fixed, "partial": partial,
                              "open": open_, "sec": sec}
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

    # ★ 与上游登记表逐篇对账（第三十九轮补上）
    if only:
        print("（--post 只看一篇 ⇒ 不与上游对账）")
        print("GAP_ITEM_PROBLEMS=%d" % problems)
        return 1 if problems else 0

    if not os.path.isdir(os.path.join(UPSTREAM, ".git")):
        print("\n[NOT MEASURED] 找不到 AetherCode 仓：%s" % UPSTREAM)
        print("（用 AETHERCODE_REPO 环境变量覆盖路径）")
        print("★ 这一步**没量到**，不是「对上了」 ⇒ 退出码 2，与「有问题」分开。")
        return 2
    head = git_head(UPSTREAM)
    if not head:
        print("\n[NOT MEASURED] 取不到上游 HEAD")
        return 2
    print("\n★ 与上游登记表 §2.1 逐篇对账（上游 HEAD %s）" % head[:12])
    doc = git_show(UPSTREAM, "HEAD", REGISTER_DOC)
    if doc is None:
        print("[NOT MEASURED] 上游 HEAD 上读不到 %s" % REGISTER_DOC)
        print("★ 这一步**没量到**，不是「对上了」 ⇒ 退出码 2。")
        return 2
    rows, subtotal, up_problems = parse_upstream_table(doc)
    mismatches = []
    for p in up_problems:
        print("  [UPSTREAM] %s" % p)
        problems += 1
    if rows is not None:
        mismatches = cross_check(blog_counts, rows, subtotal)
        for p in mismatches:
            print("  [MISMATCH] %s" % p)
            problems += 1
        if not up_problems and not mismatches:
            print("  [OK  ] 逐篇读数与上游登记表 §2.1 一致（%d 篇）" % len(rows))

    # ★ 上游登记表读的是我方博客的哪个 commit？落后要说出来。
    up_base = upstream_blog_baseline(doc)
    blog_head = git_head(BLOG)
    if up_base:
        # ★ 上游记的是**短哈希**（7–8 位），我方 HEAD 是 40 位全哈希 ⇒
        #   直接 `up_base == blog_head` **永远不成立** ⇒ 会把「指针一致」
        #   误报成「指针落后」（实测：上游基准 51d11440 = 我方 HEAD 51d11440…，
        #   门禁却打「指针落后」）⇒ 改成**前缀**比：`up_base` 是 `blog_head`
        #   的前缀 ⇒ 指针一致。
        same = bool(blog_head) and blog_head.startswith(up_base)
        if same:
            print("  [OK  ] 上游登记表的博客基准 = 我方 HEAD（%s）" % up_base[:12])
        else:
            # 指针不是同一个 commit ⇒ 分清三种：落后 / 领先或分叉 / 判不出。
            anc = None
            if blog_head:
                anc = git_is_ancestor(BLOG, up_base, blog_head)
            if anc is True:
                rel = "**落后**（上游读的还是我方更老的一版）"
            elif anc is False:
                rel = ("**领先或分叉**（上游记的那一版不是我方 HEAD 的祖先）"
                       "⇒ 它要么在我方 HEAD 之后，要么两边已分叉")
            else:
                rel = "**判不出先后**（本地找不到那两个对象之一）"
            print("  [INFO] 上游登记表的博客基准是 %s，我方 HEAD 是 %s ⇒ 指针%s（那不是错）%s"
                  % (up_base[:12], (blog_head or "?")[:12], rel,
                     "；但上面那次逐篇对账证明**数字没漂**。"
                     if (rows is not None and not mismatches and not up_problems)
                     else "；而上面那次逐篇对账**没能证明数字没漂** ⇒ 要当真。"))
    else:
        print("  [INFO] 上游登记表头部没写「博客基准」commit —— 读不到它读的是哪一版")

    print("GAP_ITEM_PROBLEMS=%d" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
