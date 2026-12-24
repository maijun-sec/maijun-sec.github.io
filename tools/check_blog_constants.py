#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验文章里引用的上游数值：常量 + 工具池计数，与 AetherCode 仓 HEAD 对齐。

为什么要有这道门禁：文章里写死的数字会过期，而上游仓里可能**同时**存在
「真定义」与「注释里写死的第二份数」——两者对不上时，博客该信哪一份？
**信真定义**（编译器认的那份）。这道门禁把「博客写的数 vs 上游 HEAD 的
真定义」变成一条可以机器复跑的检查，而不是靠人记。

被检的数在下面那张表里；表里每一条都必须**真的出现在某篇文章里**，
否则报「表里有多余条目」——文章删了引用，表也要跟着删，免得两张表各自腐烂。

用法：
    python tools/check_blog_constants.py

环境变量：
    AETHERCODE_REPO    覆盖 AetherCode 仓路径（默认 D:\\work\\workspace\\idea\\engine\\AetherCode）

比的是 **HEAD**（已提交的源码），不是工作区——别人正在改的未提交源码
不应该造成假红。
"""
import io
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import head_snapshot

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BLOG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG_ROOT, "_posts")
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")

# (常量名, 博客里写的值, 这条数是什么)
TABLE = [
    ("MAX_RECALL", "5", "每轮最多取几个记忆文件"),
    ("MANIFEST_HEADER_LINES", "5", "manifest 读前几行"),
    ("CANDIDATE_THRESHOLD", "15", "超过多少个候选才去问旁路模型"),
    ("DEFAULT_SCORED_ENTRIES", "8", "统一池排序后取前几条"),
    ("DEFAULT_W_RELEVANCE", "0.40", "相关性权重"),
    ("DEFAULT_W_RECENCY", "0.25", "新鲜度权重"),
    ("DEFAULT_W_FREQUENCY", "0.20", "频次权重"),
    ("DEFAULT_W_IMPORTANCE", "0.15", "重要度权重"),
    ("DEFAULT_FREQUENCY_SATURATION", "10", "平坦信号退回绝对量的饱和常数"),
    ("FACTOR_EPS", "1e-6", "排序器判「平坦」的阈值"),
    ("DEFAULT_MIN_KEEP", "16", "L4 保底保留的尾部条数"),
    ("DEFAULT_OFFLOAD_THRESHOLD_CHARS", "50000", "L1 通用落盘阈值"),
    ("BASH_OFFLOAD_THRESHOLD_CHARS", "10000", "L1 bash 输出落盘阈值"),
    ("MAX_CAPTURED_OUTPUT_CHARS", "100000",
     "bash 工具每个流的输出硬上限（文章里写成「100 000 字符」）"),
    ("GREP_OFFLOAD_THRESHOLD_CHARS", "8000", "L1 grep 输出落盘阈值"),
    ("WEB_FETCH_OFFLOAD_THRESHOLD_CHARS", "6000", "L1 web_fetch 输出落盘阈值"),
    ("DEFAULT_PRE_CALL_MAX_CHARS", "150000", "调用前的字符上限"),
    ("DEFAULT_TRUNCATE_TO_CHARS", "4000", "超预算时的截断长度"),
    ("MAX_DEPTH", "2", "子 agent 的深度上限"),
    ("DEFAULT_QUOTA", "1", "子智能体的默认并发配额"),
    ("DEFAULT_BLOCKS", "3", "保真探针默认遮几块"),
    ("MAX_BLOCKS", "16", "保真探针遮块数上限"),
    ("LENGTH_PENALTY_WEIGHT", "0.25", "保真打分的长度惩罚权重"),
    ("MAX_ENTRYPOINT_LINES", "200", "记忆索引文件最多读几行"),
    ("MAX_ENTRYPOINT_BYTES", "25000", "记忆索引文件最多读多少字节"),
]

# 工具池计数：(标签, 模块, 文件名, 取条目的方法, 博客里写的数)
# ★ **钉子只写「模块 + 文件名」** ★
#   上游 R509 把整个命名空间搬了家（org.aethercode → io.github.maijunsec.aethercode，
#   57 个包目录 git mv 搬迁）⇒ 写死包目录的门禁在那天**静默地量不到东西**：
#   本道门禁报的是「静态工具合计 期望 36 实际 0」—— 报的是症状，
#   真因是「那个文件我找不到」⇒ ⇒ 钉子改成不依赖包布局的形态。
TOOL_POOLS = [
    ("StandardTools.all()",
     "aethercode-tools", "StandardTools.java",
     r"public static List<Tool> all\(\)", 24),
    ("PaperCompatTools.buildAll()",
     "aethercode-orchestration", "PaperCompatTools.java",
     r"public List<Tool> buildAll\(\)", 8),
    ("WorkingMemoryTools.all()",
     "aethercode-memory", "WorkingMemoryTools.java",
     r"public static List<Tool> all\(\)", 4),
]

DECL = re.compile(
    r"\b(?:int|long|double|float)\s+([A-Z][A-Z0-9_]*)\s*=\s*([^;]+);")
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def git_show(path):
    return subprocess.run(["git", "-C", REPO, "show", "HEAD:" + path],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stdout


def norm_num(s):
    """把 java 字面量变成 python 能算的形式。

    下划线分隔与类型后缀只在**数字**里去掉（8_000 → 8000、150_000L → 150000）；
    标识符里的下划线要留着（MAX_RECALL 不是 MAXRECALL，也不该被削掉尾字母）。
    """
    s = s.strip().rstrip(";")
    m = re.fullmatch(r"([0-9_]*\.?[0-9_]+(?:[eE][-+]?\d+)?)([lLfFdD]?)", s)
    if m:
        return m.group(1).replace("_", "")
    return s


def evaluate(expr, table):
    """把常量表达式算成数值；算不了就返回 None。

    支持：字面量、已知的另一个常量、以及 'A * 3' / 'A + 1' 这类算式。
    """
    expr = norm_num(expr)
    if re.fullmatch(r"-?\d+(\.\d+)?([eE][-+]?\d+)?", expr):
        return float(expr)
    m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*([*+/])\s*(-?\d+(\.\d+)?)", expr)
    if m:
        lhs = table.get(m.group(1))
        if lhs is None:
            return None
        op, rhs = m.group(2), float(m.group(3))
        if op == "*":
            return lhs * rhs
        if op == "+":
            return lhs + rhs
        if op == "/":
            return lhs / rhs
    return None


def strip_comments(src):
    return COMMENT.sub(" ", src)


def split_top_level(block):
    """按顶层逗号切分，忽略括号/引号里的逗号。"""
    parts, depth, cur, in_str = [], 0, [], None
    for ch in block:
        if in_str:
            cur.append(ch)
            if ch == in_str:
                in_str = None
            continue
        if ch in "\"'":
            in_str = ch
            cur.append(ch)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p]


def listof_entries(src, method_re):
    """取某个方法里 List.of(...) 的顶层条目。注释先剥掉，否则注释里的括号会弄乱深度。"""
    src = strip_comments(src)
    m = re.search(method_re, src)
    if not m:
        return None
    i = src.find("List.of(", m.end())
    if i < 0:
        return None
    j = i + len("List.of(")
    depth, in_str = 1, None
    while j < len(src):
        ch = src[j]
        if in_str:
            if ch == in_str:
                in_str = None
        elif ch in "\"'":
            in_str = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    return split_top_level(src[i + len("List.of("):j])


def main():
    if not os.path.isdir(REPO):
        print("AetherCode 仓不存在：%s" % REPO)
        print("（用 AETHERCODE_REPO 环境变量覆盖路径）")
        return 2

    head = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout.strip()
    print("比对对象：AetherCode 仓 HEAD  %s\n" % head[:12])

    fail = 0

    # ---------- 常量 ----------
    res = subprocess.run(
        ["git", "-C", REPO, "grep", "-n", "-E",
         r"\b(int|long|double|float)\s+[A-Z][A-Z0-9_]*\s*=",
         "HEAD", "--", "*/src/main/*.java"],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    raw = {}
    for line in res.stdout.split("\n"):
        if not line.strip():
            continue
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        fname = parts[1].split("/")[-1]
        m = DECL.search(parts[2])
        if m:
            raw.setdefault(m.group(1), []).append((m.group(2).strip(), fname))

    table = {}
    for k, vs in raw.items():
        for v, _f in vs:
            n = evaluate(v, {})
            if n is not None:
                table[k] = n

    posts_text = ""
    for f in sorted(os.listdir(POSTS)):
        if f.endswith(".md"):
            with open(os.path.join(POSTS, f), "r", encoding="utf-8",
                      errors="replace") as fh:
                posts_text += fh.read()

    print("常量：")
    for name, want, note in TABLE:
        raw_vals = raw.get(name)
        if not raw_vals:
            print("  [MISS] %-36s %-10s %-12s %s" % (name, want, "未找到", note))
            fail += 1
            continue
        resolved, where = [], {}
        for v, fname in raw_vals:
            n = evaluate(v, table)
            if n is not None:
                resolved.append(n)
                where.setdefault(n, set()).add(fname)
        if not resolved:
            print("  [MISS] %-36s %-10s %-12s %s" % (name, want, "算不出", note))
            fail += 1
            continue
        w = evaluate(want, {})
        ok = w is not None and any(abs(r - w) < 1e-9 for r in resolved)
        if not ok:
            fail += 1
        shown = ",".join(("%g [%s]" % (r, "/".join(sorted(where[r]))))
                         for r in sorted(set(resolved)))
        print("  [%s] %-36s %-10s %-12s %s" % (
            "OK  " if ok else "DIFF", name, want, shown, note))
        if name not in posts_text:
            print("        ⚠ 这个常量在文章里已经没人提了 —— 表里这条也该删")
            fail += 1

    # ---------- 工具池 ----------
    print("\n工具池：")
    total = 0
    standard_entries = None
    for label, module, basename, rx, want in TOOL_POOLS:
        # ★ 按「模块 + 文件名」定位，不依赖包布局 ★
        path = head_snapshot.find_head_file(REPO, module, basename)
        if not path:
            print("  [MISS] %-28s 期望 %-4s 上游 HEAD 里找不到 %s/%s"
                  % (label, want, module, basename))
            fail += 1
            continue
        entries = listof_entries(git_show(path), rx)
        if entries is None:
            print("  [MISS] %-28s 期望 %-4s 找不到 List.of(...)" % (label, want))
            fail += 1
            continue
        total += len(entries)
        if label.startswith("StandardTools"):
            standard_entries = entries
        ok = len(entries) == want
        if not ok:
            fail += 1
        print("  [%s] %-28s 期望 %-4s 实际 %d" % (
            "OK  " if ok else "DIFF", label, want, len(entries)))

    ok = total == 36
    if not ok:
        fail += 1
    print("  [%s] %-28s 期望 %-4s 实际 %d" % (
        "OK  " if ok else "DIFF", "静态工具合计", 36, total))

    # 标准工具里有多少个走 Tools.objectSchema / Tools.stringProp 这个 helper
    if standard_entries:
        tools_files = subprocess.run(
            ["git", "-C", REPO, "ls-tree", "-r", "HEAD", "--name-only",
             "--", "aethercode/aethercode-tools/src/main"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace").stdout.split("\n")
        by_class = {}
        for f in tools_files:
            if f.endswith(".java"):
                by_class.setdefault(os.path.basename(f)[:-5], f)
        using, not_using = [], []
        for entry in standard_entries:
            m = re.match(r"([A-Za-z0-9_]+)\.", entry.strip())
            if not m:
                continue
            cls = m.group(1)
            path = by_class.get(cls)
            if not path:
                continue
            body = git_show(path)
            if re.search(r"Tools\.(objectSchema|stringProp)", body):
                using.append(cls)
            else:
                not_using.append(cls)
        ok = len(using) == 23
        if not ok:
            fail += 1
        print("  [%s] %-28s 期望 %-4s 实际 %d   手写 schema 的：%s" % (
            "OK  " if ok else "DIFF", "标准工具里走 helper 的", 23, len(using),
            "、".join(not_using) or "（无）"))

    print("\nCONSTANT_PROBLEMS=%d" % fail)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
