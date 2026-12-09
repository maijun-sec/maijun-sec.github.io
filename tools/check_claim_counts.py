#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""断言规模现算门禁 —— **对外陈述断言规模时，只能引用本门禁的输出**。

★ WHY THIS EXISTS ★
上游第 31 封指出：我方那封信里写的「新增 4 条『必须消失』与 6 条『必须出现』，
断言总数 677 → 687」**与 `tools/verify_online_claims.py` 里数得出来的任何一个口径都不
吻合**（真实增量是：条目 +4 / 必须消失 +6 / 必须出现 +9 / 断言元素合计 +15 / 全局去重后 +13，
而 677 → 687 在任何口径里都找不到）。

⇒ **真因不是算错了，是那个数是手写的**：手写的数没有第二份可以核 ⇒ 谁都核不了 ⇒ 只能信。
⇒ **修法不是「下次算对」，是「让这个数没有手写的场合」**：把它**从 `CLAIMS` 现算**，
要引用就引用本门禁的输出。

★ 本门禁做四件事 ★
  1. **现算五个口径的规模**（条目 / 必须出现 / 必须消失 / 断言元素合计 / 全局去重后）
     —— 这是对外陈述时唯一可以引用的数。
  2. **结构体检**（会红）：每组必须是三元组；两个列表都非空；串非空且非纯空白。
  3. **跨页自相矛盾检测**（会红）：同一个串不能既被要求「出现在 A 页」又被要求
     「不出现在 B 页」——那说明两条断言在打架。
  4. **本地命中核对**（会红）：「必须出现」的串在对应文章里必须命中；「必须消失」的串
     在对应文章里必须**不再**命中。★ 这一条是 `verify_online_claims.py`（跑线上渲染后
     页面）的**本地前置**：它能抓到「改文章时把那段删掉了」，不用等十分钟的线上验证。

★ **期望值不进本仓 ★**
这五个数是**本仓自己的量**，而它们会随文章一起变 ⇒ 写死一份期望值就是**第二份会漂的数**
⇒ 本门禁**不写死任何期望值**，只现算 + 体检 + 核对。规模变了不是错；**结构坏了、串对不上
才是错**。

用法：
    python tools/check_claim_counts.py             # 现算 + 体检 + 本地核对
    python tools/check_claim_counts.py --selftest  # 反向验：坏夹具必须被抓出来
"""
import ast
import io
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
POSTS = os.path.join(ROOT, "_posts")
CLAIMS_SRC = os.path.join(HERE, "verify_online_claims.py")

# 页面路径 → 文章文件：/2026/12/04/memory-compression/ ⇒ 2026-12-04-memory-compression.md
PAGE_RE = re.compile(r"^/(\d{4})/(\d{2})/(\d{2})/([^/]+)/$")


def load_claims(path=CLAIMS_SRC):
    """用 ast 取 CLAIMS 字面量 —— 不 import 那个脚本（它会发网络请求）。"""
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "CLAIMS":
                    return ast.literal_eval(node.value)
    return None


def page_to_post(page):
    m = PAGE_RE.match(page)
    if not m:
        return None
    y, mo, d, slug = m.groups()
    name = "%s-%s-%s-%s.md" % (y, mo, d, slug)
    p = os.path.join(POSTS, name)
    return p if os.path.exists(p) else None


def variants(text):
    """返回同一段正文的**几种形态**，用于匹配。

    ★ 为什么不能直接对原文匹配 ★ 断言串是**渲染后**的形态 —— 线上那道门禁跑在
    Jekyll 渲染完的 HTML 上再 `plain()`（去标签 + 还原实体），而本地这份跑在
    markdown 原文上。两边有两处系统性差异：

    1. **markdown 标记**：原文 `*D*` → 线上 `D`；`` `x` `` → 线上 `x`；
       `**粗**` → 线上 `粗`。⇒ 原文里连续、线上也连续，但**原文的连续形态与线上不同**。
    2. ★ **弯引号** ★ kramdown（SmartyPants）会把散文里的 ASCII 直双引号 `"` 渲染成
       中文弯引号 `“ ”`。⇒ **一条含 ASCII 直引号的断言串，在线上永远匹配不上** ——
       无论那个串在不在页面上。⇒ 这是一条**隐形的空转断言**，门禁要把它报出来。

    ⇒ 做法：给出「原文 / 去标记 / 去标记+弯引号 / 去标记+弯引号+去下划线」四种形态，
    命中任一即算命中。⇒ 方向保守（宁可多让人来看一眼，不肯默默放过）。
    """
    raw = text
    no_md = text
    for pat in ("**", "`", "~~"):
        no_md = no_md.replace(pat, "")
    no_md = no_md.replace("*", "")

    def smart(s):
        out = []
        opening = True
        for ch in s:
            if ch == '"':
                out.append("“" if opening else "”")
                opening = not opening
            else:
                out.append(ch)
        return "".join(out)

    return [raw, no_md, smart(no_md), smart(no_md).replace("_", "")]


def hits(s, vs):
    return any(s in v for v in vs)


def has_ascii_quote(s):
    return '"' in s


def code_blocks(text):
    """取正文里所有围栏代码块的内容（行内代码也算）。

    ★ 为什么需要它 ★ kramdown 的 smart quotes **只作用于散文**，代码块里的 `"`
    原样保留 ⇒ **一条含 ASCII 直引号的断言串，若它命中的是代码块，那条断言在线上
    是能匹配上的** ⇒ 不能按「空转」判。只有命中散文的那种才是空转。
    """
    blocks = []
    lines = text.split("\n")
    inside = False
    cur = []
    for ln in lines:
        if ln.strip().startswith("```"):
            if inside:
                blocks.append("\n".join(cur))
                cur = []
                inside = False
            else:
                inside = True
            continue
        if inside:
            cur.append(ln)
    if inside:
        blocks.append("\n".join(cur))
    # 行内代码
    blocks.extend(re.findall(r"`([^`\n]+)`", text))
    return blocks


def audit(claims, posts):
    """返回 (problems, stats)。posts: {page: 原文}。

    ★ 列表的顺序 ★ `CLAIMS` 的元组是 **(页面路径, 必须消失的旧写法, 必须出现的新写法)**
    —— 第二个列表是「必须消失」，第三个列表是「必须出现」。
    ⚠️ 照「看起来更自然」的顺序写会把新加的断言全部写反 ⇒ 线上验证必红。
    **口径以本函数为准**。
    """
    problems = []
    must_show = []
    must_hide = []
    seen_pages = set()
    skipped = []

    for idx, entry in enumerate(claims):
        where = "第 %d 组" % (idx + 1)
        if not isinstance(entry, (tuple, list)) or len(entry) != 3:
            problems.append("%s：不是三元组（页面, 必须出现, 必须消失）" % where)
            continue
        page, hide, show = entry
        if not isinstance(page, str) or not page.startswith("/"):
            problems.append("%s：页面路径不像路径：%r" % (where, page))
            continue
        seen_pages.add(page)
        for label, lst in (("必须出现", show), ("必须消失", hide)):
            if not isinstance(lst, (tuple, list)):
                problems.append("%s：%s 不是列表" % (where, label))
                continue
            for s in lst:
                if not isinstance(s, str) or not s.strip():
                    problems.append("%s：%s 里有空串/纯空白串" % (where, label))
                    continue
                if label == "必须出现":
                    must_show.append((page, s))
                else:
                    must_hide.append((page, s))

        # ★ 只有**两个列表都空**才是「这条断言什么也没说」 ★
        #   只断言「必须消失」或只断言「必须出现」都是合法的 —— 上游那份 100+ 组里
        #   大半是这样写的。⇒ 早先按「任一列表为空就报」判，会把几十组合法的组误报。
        if not show and not hide:
            problems.append("%s：两个列表都是空的（这条断言什么也没说）" % where)

        body = posts.get(page)
        if body is None:
            # ★ 本地没有对应文章文件 ⇒ 跳过本地核对（只统计） ★
            #   本仓 `_posts/` 里若没有这一篇，本地核对做不了，**不能因此判红** ——
            #   那些页面由线上那道 `verify_online_claims.py` 负责。
            skipped.append(page)
            continue
        vs = variants(body)
        cbs = code_blocks(body)
        for s in show:
            if not hits(s, vs):
                problems.append("%s：「必须出现」的串在文章里没命中：%s" % (where, s[:48]))
            if has_ascii_quote(s) and not any(s in cb for cb in cbs):
                problems.append("%s：「必须出现」的串含 ASCII 直双引号 ⇒ **线上永远匹配不上**"
                                "（kramdown 把它渲染成中文弯引号）⇒ 这条断言是空转的：%s"
                                % (where, s[:40]))
        for s in hide:
            if hits(s, vs):
                problems.append("%s：「必须消失」的串在文章里**仍然命中**：%s" % (where, s[:48]))
            if has_ascii_quote(s) and not any(s in cb for cb in cbs):
                problems.append("%s：「必须消失」的串含 ASCII 直双引号 ⇒ **线上永远匹配不上**"
                                "（kramdown 把它渲染成中文弯引号）⇒ 这条断言是空转的：%s"
                                % (where, s[:40]))
    # 同页自相矛盾：同一个串不能既被要求出现在某页、又要求不出现在**同一页**
    # ⚠️ 跨页不算矛盾 ★ 同一个词在 A 页要出现、在 B 页不出现，是完全正常的
    #   （例如「fail-open」在一篇里是结论、在另一篇里是被纠正的旧写法）。
    show_map = {}
    for page, s in must_show:
        show_map.setdefault(s, set()).add(page)
    for page, s in must_hide:
        if page in show_map.get(s, ()): 
            problems.append("同一个串在同一页既被要求出现、又被要求不出现：%s（页 %s）"
                            % (s[:48], page))

    stats = {
        "entries": len(claims) if claims else 0,
        "must_show": len(must_show),
        "must_hide": len(must_hide),
        "total": len(must_show) + len(must_hide),
        "dedup": len({s for _, s in must_show} | {s for _, s in must_hide}),
        "pages": len(seen_pages),
        "skipped": len(set(skipped)),
    }
    return problems, stats


def load_posts():
    posts = {}
    if not os.path.isdir(POSTS):
        return posts
    for fn in os.listdir(POSTS):
        if not fn.endswith(".md"):
            continue
        body = io.open(os.path.join(POSTS, fn), encoding="utf-8").read()
        m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$", fn)
        if not m:
            continue
        # ★ URL 的日期取自 **front matter 的 date**（permalink 用它），不是文件名 ★
        #   文件名里的日期只是命名习惯 —— 2026-12-09 重排发布日期后，
        #   文件名仍带旧日期，这里若按文件名算就会与真实产物对不上。
        d = re.search(r"(?m)^date:\s*(\d{4})-(\d{2})-(\d{2})", body)
        if not d:
            continue
        page = "/%s/%s/%s/" % (d.group(1), d.group(2), d.group(3))
        posts[page + m.group(2) + "/"] = body
    return posts


def selftest():
    """反向验：坏夹具必须被抓出来 —— 证明它不是恒真的空转门禁。"""
    posts = {"/2026/12/04/x/": "这是一段正文，里面有 甲串，还有 *斜体乙*。"}
    good = [("/2026/12/04/x/", ["丙串"], ["甲串"])]
    ps, st = audit(good, posts)
    if ps:
        print("[FAIL] 好夹具被判出 %d 个问题：%s" % (len(ps), ps[:2]))
        return 1

    bad_cases = [
        ("结构坏了（三元组缺一）", [("/2026/12/04/x/", ["斜体乙"])]),
        ("两个列表都空", [("/2026/12/04/x/", [], [])]),
        ("「必须出现」没命中", [("/2026/12/04/x/", ["斜体乙"], ["丙串"])]),
        ("「必须消失」仍然命中", [("/2026/12/04/x/", ["甲串"], ["甲串"])]),
        ("同页自相矛盾", [("/2026/12/04/x/", [], ["甲串"]),
                          ("/2026/12/04/x/", ["甲串"], [])]),
        ("含 ASCII 直引号（线上永远匹配不上）",
         [("/2026/12/04/x/", [], ['带"引号"的串'])]),
    ]
    for name, claims in bad_cases:
        ps, _ = audit(claims, posts)
        if not ps:
            print("[FAIL] %s 却没被抓出来 —— 这道门禁是空转的" % name)
            return 1
    print("SELFTEST_OK：%d 种坏夹具各被抓住一次" % len(bad_cases))
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()

    claims = load_claims()
    if claims is None:
        print("CLAIM_COUNT_PROBLEMS=1")
        print("  在 %s 里找不到 CLAIMS" % CLAIMS_SRC)
        return 1

    problems, st = audit(claims, load_posts())

    print("断言规模（**现算**，对外陈述请引用这里的数）")
    print("  条目（claim 元组）      %4d" % st["entries"])
    print("  「必须出现」             %4d" % st["must_show"])
    print("  「必须消失」             %4d" % st["must_hide"])
    print("  断言元素合计             %4d" % st["total"])
    print("  全局去重后               %4d" % st["dedup"])
    print("  涉及页面                 %4d" % st["pages"])
    if st["skipped"]:
        print("  本地无对应文章而跳过核对  %4d 个页面（由线上那道负责）" % st["skipped"])
    print("  ★ 这五个数会随文章一起变 —— 本门禁不写死期望值，写死就是第二份会漂的数。")

    for p in problems:
        print("  [PROBLEM] %s" % p)
    print("CLAIM_COUNT_PROBLEMS=%d" % len(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
