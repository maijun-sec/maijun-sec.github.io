#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 文章里那些「上游现在是什么样」的断言，对着上游 HEAD 核 ★

★ 为什么要有这道门禁 ★
上游那轮给自己建了一把 `check-register-peer-claims.py`：**它登记册里
「对方文章写了什么」这种断言，第一次用对方的文章去量** ⇒ 挖出了它自己两处错
（一处把对方早就写了的话当成缺口 · 一处指着一个对方仓里从未存在过的小节）。

★ **那一族形状的镜像在我方这边是同一件事** ★
我方文章里也有大量「上游现在是什么样」的断言（哪些 kind 能拒绝 · 预览有哪几个
理由码 · 覆盖范围那张 wire 上带不带散文 · hook 自己的活停了没有 …）。
★ 它们**同样会过期**，而**过期的方式与上游那两处一模一样**：一句关于别人代码的
错话，读起来和一句对的话一模一样。

⇒ ★ 所以这道门禁做的事就是：**把「我方文章断言的上游现状」逐条对着上游 HEAD 核**
（读的是 `git show HEAD:<path>` 的 blob ⇒ 不读工作区、不落快照目录 ⇒ 不引入
第二份缓存，也就没有「快照被别的门禁清掉」那一族失败）。

★ 三态 ★
每条断言有三种结果：
- **成立**（绿）
- **不成立**（红）：上游代码与断言不一致 ⇒ 文章该改，或断言该改
- **量不到**（红）：上游那个文件/那段代码**找不到** ⇒ ★ **「量不到」不是绿**
  （按上游那把门禁的规矩：NOT MEASURED 不是 OK）

★ 自检 ★
`--selftest`：**逐条把上游那份文本改坏**（把该有的删掉 / 把不该有的插进去），
要求**每一道断言都会变红** ⇒ ★ **证明这把尺子量得到东西**。
（改的是**上游那份文本**，不是断言本身 —— 断言被改坏，门禁当然会红，那不算证据。）

用法：
    python tools/check_upstream_claims.py                    # 逐条核（对着上游 HEAD）
    python tools/check_upstream_claims.py --selftest         # 反向验：每条都能红
    python tools/check_upstream_claims.py --ref <上游基线>   # ★ 对着**任意**基线核

★ `--ref` 是为了把「轴指着哪一版」从修辞变成读数 ★
上游说「R509 只搬命名空间、行为没变」—— ★ **那是他们的话** ⇒
⇒ ★ 同一把尺子在两个基线上各量一遍 ⇒ ★ **话变成数**
（实测：`--ref b7e886ed`（R507）与 `--ref 5866c92b`（R509）**11 条逐条相同**；
  换到 `--ref e4b8f50c`（R505）⇒ 「覆盖范围那张 wire 只带两张表」当场**不成立**、
  另两条**量不到** ⇒ ★ **尺子真的随基线变**）。
⇒ ★ **一把尺子换个基线，读数就变 ⇒ 「轴指着哪一版」不是修辞，是读数的前提。**
"""
import io
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import head_snapshot  # noqa: E402

REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")

# ★ 要量的那个**上游基线**（默认 HEAD）★
#   ★ 为什么要能换基线 ★
#   上游说「R509 只搬命名空间、行为没变」—— ★ **那是他们的话** ⇒
#   我方用**同一把尺子**在两个基线上各量一遍 ⇒ ★ **话变成数**。
#   （用法：`python tools/check_upstream_claims.py --ref b7e886ed`）
REF = os.environ.get("AETHERCODE_REF", "HEAD")

# ★ 这道门禁要读的上游文件：**按「模块 + 文件名」定位**（不写死完整路径），
#   上游再搬目录时定位跟着走。
#   每条断言 = 一句「上游现在是什么样」⇒ 它的判据**锚在上游的代码上**。
CLAIMS = [
    {
        "label": "能拒绝的 kind 恰好三个（PRE_TOOL_USE / USER_PROMPT_SUBMIT / PRE_MODEL_QUERY）",
        "module": "aethercode-hooks",
        "file": "HookRegistry.java",
        "scope": r"public static boolean canRefuse\(Hook\.Kind kind\) \{(.*?)\n    \}",
        "must": ["Hook.Kind.PRE_TOOL_USE",
                 "Hook.Kind.USER_PROMPT_SUBMIT",
                 "Hook.Kind.PRE_MODEL_QUERY"],
        "must_not": ["Hook.Kind.POST_TOOL_USE"],
        "set_re": r"Hook\.Kind\.([A-Z_]+)",
        "set_eq": {"PRE_TOOL_USE", "USER_PROMPT_SUBMIT", "PRE_MODEL_QUERY"},
    },
    {
        "label": "注册表从不取消 hook 自己的 future（超时只是不再等它）",
        "module": "aethercode-hooks",
        "file": "HookRegistry.java",
        "must_not": [".cancel("],
    },
    {
        "label": "hooks 模块里唯一的 cancel 在 TodoContinuationHook（取消它自己的 ScheduledFuture）",
        "module": "aethercode-hooks",
        "file": "TodoContinuationHook.java",
        "must": [".cancel("],
    },
    {
        "label": "模型侧那个 catch 读 failClosed 与 canRefuse（一张表，两个读者）",
        "module": "aethercode-hooks",
        "file": "HookedChatClient.java",
        "must": ["registry.failClosed()", "HookRegistry.canRefuse(kind)"],
    },
    {
        "label": "预览理由的 wire 码恰好四个",
        "module": "aethercode-core",
        "file": "PreviewNote.java",
        "scope": r"public enum PreviewNote \{(.*?)private final String wire;",
        "set_lit_re": r"\"([a-z_]+)\"",
        "set_lit_eq": {"skipped_link", "already_gone", "unreadable", "not_restorable"},
    },
    {
        "label": "覆盖范围那张 wire 只带两张表（不再带散文）",
        "module": "aethercode-protocol",
        "file": "AetherCodeMethods.java",
        "scope": r"private static Map<String, Object> filesCoverage\(\) \{(.*?)\n    \}",
        "must": ["coveredTools", "shellCovered"],
        "must_not": ["note"],
    },
    {
        "label": "那三条读数有可执行的用例钉着（四个用例）",
        "module": "aethercode-hooks",
        "file": "HookRegistryR507Test.java",
        "must": ["theChainStopsWhenARefusingKindTimesOut",
                 "theChainContinuesWhenTheKindHasNothingToRefuse",
                 "theOverrunningHooksWorkIsNotCancelled",
                 "aLateVerdictFromAnOverrunningHookIsDiscarded"],
    },
    # ★ 下面四条是上游 R509 之后那轮（登记册第六栏）带来的 ★
    #   判据的对象不再是「上游的产品代码」，而是**上游自己的登记册与门禁** ——
    #   但形状一模一样：一句关于对方现状的话，读起来和一句对的话一模一样。
    {
        "label": "上游 §2.3 那张表恰好八行编号行（四篇各在其中，每行都带 slug）",
        "path": "doc/tech-docs/blog-gap-status-2026-12-05.md",
        "scope": r"### 2\.3 .*?\n\n\| 文章 \| 缺口 \| 判定 \| slug \|\n\|---\|---\|---\|---\|\n(.*?)\n\n",
        "rows_eq": 8,
        "row_cell_min": 4,
        "row_last_lit_re": r"`[a-z0-9-]+`",
        "must": ["hook-in-ai-agents-a5-settings-hooks-unwired",
                 "checkpoint-in-ai-agents-a9-restore-follows-symlinks",
                 "tdd-for-ai-agents-a6-hook-timeout-fail-open",
                 "git-worktree-for-ai-agents-a7-worktree-ignored-by-engine"],
        "mutate_kind": "rows",
    },
    {
        "label": "上游门禁的文章词表写死 12 条（就是 §2.1 那 12 篇，那四篇不在内）",
        "path": "scripts/check-register-article-column.py",
        "scope": r"ARTICLE_SLUGS = \{(.*?)\n\}",
        "set_re": r":\s*\"([a-z0-9-]+)\"",
        "set_eq": {"agent-evaluation", "agent-interop-protocols", "agent-memory",
                   "agent-observability-cost", "agent-permission",
                   "agent-reasoning-budget", "agent-sandbox-isolation",
                   "agent-skills", "agent-tool-calling", "intent-recognition",
                   "memory-compression", "task-decomposition"},
        "must_not": ["hook-in-ai-agents", "checkpoint-in-ai-agents",
                     "tdd-for-ai-agents", "git-worktree-for-ai-agents"],
        "mutate_kind": "set_re",
    },
    {
        "label": "上游 §2.1 一旦多出一篇，那道门禁报 not-measured（不是绿）",
        "path": "scripts/check-register-article-column.py",
        "scope": r"(if set\(sections\) != set\(ARTICLE_SLUGS\.values\(\)\):.*?\(only21, onlymap\)\])",
        "must": ["not-measured: the article vocabulary no longer matches",
                 "set(sections) != set(ARTICLE_SLUGS.values())"],
    },
    {
        "label": "第六栏的前半截必须是「文章 §小节」——『— ／ 语义已改』被这条判红",
        "path": "scripts/check-register-article-column.py",
        "must": ["is not <article> §<section>",
                 "NO_SOURCE = \"\\u2014\"",
                 "if col == NO_SOURCE:"],
    },
]


def read_head_file(repo, rel):
    """读上游那个基线上的一条文件的 blob（**不读工作区**）。"""
    r = subprocess.run(["git", "-C", repo, "show", REF + ":" + rel],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if r.returncode != 0:
        return None
    return r.stdout


def scoped(claim, text):
    """取断言作用的那一段；★ 找不到 ⇒ 返回 None（= 量不到，不是绿）。"""
    scope = claim.get("scope")
    if not scope:
        return text
    m = re.search(scope, text, re.S)
    if not m:
        return None
    return m.group(1)


def split_row(line):
    """切一行的格子（★ 只认真分隔符；`\\|` 算内容的一部分）。"""
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    cells, cur, i = [], [], 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and i + 1 < len(inner) and inner[i + 1] == "|":
            cur.append(inner[i:i + 2])
            i += 2
            continue
        if ch == "|":
            cells.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def rows_of(region):
    """区域里的表格数据行（跳过表头与分隔行）。"""
    out = []
    for l in region.split("\n"):
        s = l.strip()
        if not s.startswith("|"):
            continue
        cells = split_row(s)
        if not cells or set("".join(cells)) <= set("-: "):
            continue
        out.append(cells)
    return out


def check(claim, text):
    """核一条断言 ⇒ 返回问题清单（空 = 成立）。"""
    problems = []
    region = scoped(claim, text)
    if region is None:
        problems.append("量不到：上游那个文件里找不到这段代码（scope 没命中）")
        return problems
    for s in claim.get("must", []):
        if s not in region:
            problems.append("缺：上游现在没有「%s」" % s)
    for s in claim.get("must_not", []):
        if s in region:
            problems.append("多：上游现在有「%s」（文章说的是没有）" % s)
    if claim.get("set_re"):
        got = set(re.findall(claim["set_re"], region))
        want = set(claim["set_eq"])
        if got != want:
            problems.append("集合不对：上游是 %s，文章说的是 %s"
                            % (sorted(got) or "（空）", sorted(want)))
    if claim.get("set_lit_re"):
        got = set(re.findall(claim["set_lit_re"], region))
        want = set(claim["set_lit_eq"])
        if got != want:
            problems.append("码表不对：上游是 %s，文章说的是 %s"
                            % (sorted(got) or "（空）", sorted(want)))
    # ★ 表格形状：行数 / 每行的格子数 / 最后一格长什么样 ★
    if claim.get("rows_eq") is not None:
        got_rows = rows_of(region)
        if len(got_rows) != claim["rows_eq"]:
            problems.append("行数不对：上游那张表 %d 行，文章说的是 %d 行"
                            % (len(got_rows), claim["rows_eq"]))
        if claim.get("row_cell_min"):
            bad = [i + 1 for i, c in enumerate(got_rows)
                   if len(c) < claim["row_cell_min"]]
            if bad:
                problems.append("有 %d 行少了格子（至少 %d 格）：第 %s 行"
                                % (len(bad), claim["row_cell_min"], bad[:6]))
        if claim.get("row_last_lit_re"):
            lit = claim["row_last_lit_re"]
            bad = [i + 1 for i, c in enumerate(got_rows)
                   if not c or not re.search(lit, c[-1])]
            if bad:
                problems.append("有 %d 行的最后一格不是 %s（编号行必须带 slug）：第 %s 行"
                                % (len(bad), lit, bad[:6]))
    return problems


def locate(claim):
    """取上游 HEAD 上那一份文本 ⇒ 找不到 = 量不到。

    ★ 两种定位：**按「模块 + 文件名」**（上游再搬目录时定位跟着走）·
      **按仓内相对路径**（登记册与门禁脚本那种没有模块前缀的文件）。
    """
    if claim.get("path"):
        return read_head_file(REPO, claim["path"])
    rel = head_snapshot.find_head_file(REPO, claim["module"], claim["file"],
                                       ref=REF)
    if not rel:
        return None
    return read_head_file(REPO, rel)


def mutate(claim, text):
    """★ 把上游那份文本改坏（用来证明断言会红）。返回 (新文本, 说明)。

    ★ **突变必须落在断言作用的那一段里** ★
    踩过一次：突变用的是「整份文本里的第一个匹配」⇒ 而 `coveredTools` 在那个
    文件里出现两次（注释里一次、方法体里一次）⇒ 删掉了注释里那个 ⇒ **方法体没
    变 ⇒ 断言仍然绿** ⇒ ★ **「仍然绿」不是「断言准」，是「针指着别处」**
    （上游那轮踩的是同一族：他们的反向针改的是行内第一个匹配）。
    ⇒ 这里改成：**先切出断言作用的那一段，在那一段里改，再拼回去。**
    """
    scope = claim.get("scope")
    m = re.search(scope, text, re.S) if scope else None
    if scope and not m:
        return None, ""
    start, end = (m.start(1), m.end(1)) if m else (0, len(text))
    region = text[start:end]
    kind = claim.get("mutate_kind")
    if kind == "rows":
        # ★ 删掉那张表的第一行数据行 ⇒ 行数与 slug 两条同时变 ⇒ 必须红
        lines = region.split("\n")
        for i, l in enumerate(lines):
            s = l.strip()
            if s.startswith("|"):
                cells = split_row(s)
                if cells and not (set("".join(cells)) <= set("-: ")):
                    del lines[i]
                    return (text[:start] + "\n".join(lines) + text[end:],
                            "在那张表里删掉第一行数据行")
        return None, ""
    if kind == "set_re":
        s = sorted(claim["set_eq"])[0]
        if not re.search(r"\b%s\b" % re.escape(s), region):
            return None, ""
        new_region = re.sub(r"\b%s\b" % re.escape(s), "<被改坏>", region)
        how = "在那一段里改掉一个词表条目「%s」" % s
    elif claim.get("must"):
        s = claim["must"][0]
        if s not in region:
            return None, ""
        new_region = region.replace(s, "<被改坏>")
        how = "在那一段里删掉「%s」" % s
    elif claim.get("must_not"):
        s = claim["must_not"][0]
        new_region = region + "\n" + s + "\n"
        how = "在那一段里插进「%s」" % s
    elif claim.get("set_lit_eq"):
        s = sorted(claim["set_lit_eq"])[0]
        if ('"%s"' % s) not in region:
            return None, ""
        new_region = region.replace('"%s"' % s, '"<被改坏>"')
        how = "在那一段里改掉码「%s」" % s
    elif claim.get("set_re"):
        s = sorted(claim["set_eq"])[0]
        new_region = re.sub(r"\b%s\b" % re.escape(s), "<被改坏>", region)
        how = "在那一段里改掉 kind「%s」" % s
    else:
        return None, ""
    return text[:start] + new_region + text[end:], how


def selftest():
    """反向验：每一条断言都必须**能被改坏的上游文本**弄红。"""
    bad = 0
    for claim in CLAIMS:
        text = locate(claim)
        if text is None:
            print("  [FAIL] %s —— 量不到上游那个文件（自检没法做）" % claim["label"])
            bad += 1
            continue
        # ★ 注意方向：**问题清单非空 = 不成立 = 失败** ⇒ 这里判的是「有清单」。
        #   （写反过一次：把「没有清单」当成失败 ⇒ 七条全报「正向就不成立」。
        #   ★ 自检自己先得站得住，否则它证明的是「自检会红」，不是「尺子准」。）
        ps = check(claim, text)
        if ps:
            print("  [FAIL] %s —— 正向就不成立（先修正向）：%s" % (claim["label"], ps[0]))
            bad += 1
            continue
        m = mutate(claim, text)
        if m is None:
            print("  [FAIL] %s —— 这一条造不出突变（自检必须有鉴别力）" % claim["label"])
            bad += 1
            continue
        mutated, how = m
        problems = check(claim, mutated)
        if problems:
            print("  [ OK ] %s —— %s ⇒ 变红（%s）" % (claim["label"], how, problems[0]))
        else:
            print("  [FAIL] %s —— %s ⇒ **仍然绿**（这道断言量不到东西）" % (claim["label"], how))
            bad += 1
    if bad:
        print("SELFTEST_FAIL：%d 条" % bad)
        return 1
    print("SELFTEST_OK：%d 条断言逐条都能变红（改的是上游那份文本，不是断言）" % len(CLAIMS))
    return 0


def main():
    global REF
    if "--ref" in sys.argv:
        i = sys.argv.index("--ref")
        if i + 1 >= len(sys.argv):
            print("用法：python tools/check_upstream_claims.py [--ref <上游基线>]")
            return 2
        REF = sys.argv[i + 1]
    if "--selftest" in sys.argv:
        return selftest()

    sha = head_snapshot.head_sha(REPO)
    print("上游 %s：%s" % (REF, sha if REF == "HEAD" else REF))
    print("核「我方文章断言的上游现状」：%d 条" % len(CLAIMS))
    problems = 0
    for claim in CLAIMS:
        text = locate(claim)
        if text is None:
            print("  [量不到] %s" % claim["label"])
            print("            └ 上游 %s 上找不到 %s / %s ⇒ ★ 量不到不是绿"
                  % (REF, claim["module"], claim["file"]))
            problems += 1
            continue
        ps = check(claim, text)
        if ps:
            print("  [ 不成立 ] %s" % claim["label"])
            for p in ps:
                print("            └ %s" % p)
            problems += 1
        else:
            print("  [ 成立   ] %s" % claim["label"])
    print("\nUPSTREAM_CLAIM_PROBLEMS=%d" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
