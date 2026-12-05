#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重算评测篇 §4.8 的「可达性闭包」数字，并与文章里写的数比对。

为什么要有这道门禁：§4.8 的结论（「哪些类在生产路径上跑，哪些只是存在」）
依赖两个可量化的数——主源码文件总数、闭包内文件数。这两个数**每次上游提交都会变**，
而它们写在文章正文里 ⇒ 不检查就会静默过期。

方法（与文章 §4.8 描述的一致）：
  · 根：从五个模块的每一个 `Main.java` 出发，外加 `DaemonRunner`；
  · 边：沿**类名引用**走传递闭包（引用某个类的简单名或全限定名即视为引用）；
  · 剥注释后再抽引用（注释里的类名不算引用）；
  · 只认**构造点**：`new X(...)` / `X.builder()` / `X.of*(...)`。

比的是 AetherCode 仓 **HEAD**（已提交的源码），不是工作区——
别人正在改的未提交源码不应该造成假红。

用法：
    python tools/check_eval_closure.py

环境变量：
    AETHERCODE_REPO    覆盖 AetherCode 仓路径
"""
import io
import os
import re
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BLOG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")

# 文章 §4.8 写的两个数
EXPECT_TOTAL_FILES = 1426
EXPECT_CLOSURE_FILES = 553

# 文章 §4.8 的两张表：类 -> 该类构造点是否落在闭包内（True=在跑）
EXPECT_RUNNING = {
    "AgentRunner": True,
    "CostLedger": True,
    "ScoreAggregator": True,
    "EvalRequest": True,
    "EvalResult": True,
    # 「类存在但生产路径上没有构造点」那一族
    "JudgeClient": True,
    "DeterministicEvaluator": True,
    "LlmClient": False,
    "TraceRecorder": True,
}

ROOT_MODULES = ["aethercode-cli", "aethercode-a2a", "aethercode-acp",
                "aethercode-code", "aethercode-talon"]

COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DOTTED = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\b")
IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([A-Za-z0-9_.]+)\s*;", re.M)
CONSTRUCT = re.compile(r"\bnew\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
BUILDER = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*builder\s*\(")
OF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*of[A-Z][A-Za-z0-9_]*\(")


def git(*args):
    return subprocess.run(["git", "-C", REPO] + list(args), capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


def git_batch(paths):
    """一次读回所有文件内容。

    每个文件一次 git show 会起一个进程，1400 多个文件太慢；
    `git cat-file --batch` 的输出是按字节切分的，按行解析会错位。
    ⇒ 用 `git archive --format=zip` 一次导出，再用 zipfile 读。
    """
    import tempfile
    import zipfile

    if not paths:
        return {}
    tmp = tempfile.mkdtemp(prefix="aethercode_src_")
    zpath = os.path.join(tmp, "src.zip")
    subprocess.run(["git", "-C", REPO, "archive", "--format=zip",
                    "--output=" + zpath, "HEAD", "--", "*/src/main/*.java"],
                   capture_output=True, text=True, encoding="utf-8",
                   errors="replace")
    res = {}
    with zipfile.ZipFile(zpath) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            res[info.filename] = zf.read(info).decode("utf-8", errors="replace")
    try:
        os.remove(zpath)
        os.rmdir(tmp)
    except OSError:
        pass
    return res


def main():
    if not os.path.isdir(REPO):
        print("AetherCode 仓不存在：%s" % REPO)
        print("（用 AETHERCODE_REPO 环境变量覆盖路径）")
        return 2

    head = git("rev-parse", "HEAD").strip()
    print("比对对象：AetherCode 仓 HEAD  %s\n" % head[:12])

    files = [f for f in git("ls-files", "*/src/main/*.java").split("\n") if f.strip()]
    total = len(files)

    # 简单名 -> 文件列表；全限定名 -> 文件；包 -> {简单名: 文件}
    by_simple = {}
    by_fqn = {}
    by_pkg = {}
    for f in files:
        simple = os.path.basename(f)[:-5]
        by_simple.setdefault(simple, []).append(f)
        pkg = f.split("/src/main/java/", 1)[-1].rsplit("/", 1)[0].replace("/", ".")
        by_fqn[pkg + "." + simple] = f
        by_pkg.setdefault(pkg, {})[simple] = f

    # 读全部源码（剥注释）
    src = git_batch(files)

    def strip_comments(text):
        return COMMENT.sub(" ", text)

    # 根
    roots = []
    for mod in ROOT_MODULES:
        for f in files:
            if f.startswith("aethercode/" + mod + "/") and os.path.basename(f) == "Main.java":
                roots.append(f)
    for f in files:
        if os.path.basename(f) == "DaemonRunner.java":
            roots.append(f)
    roots = sorted(set(roots))

    # 每个文件引用了哪些类。边规则取三条精确的：
    #   ① import 语句（含 static import 的宿主类）
    #   ② 全限定名写法（`org.aethercode.core.eval.ScoreAggregator`）
    #   ③ 同包引用（不写 import 就是同包）
    # 只按简单名匹配会把重名类（`Tools` 有 4 个）全连上，闭包会被撑大。
    refs = {}
    for f in files:
        text = strip_comments(src.get(f, ""))
        pkg = f.split("/src/main/java/", 1)[-1].rsplit("/", 1)[0].replace("/", ".")
        hit = set()
        for imp in IMPORT.findall(text):
            if imp.endswith(".*"):
                continue
            owner = imp
            if owner.rsplit(".", 1)[-1][:1].islower():
                owner = owner.rsplit(".", 1)[0]      # static import 的宿主类
            if owner in by_fqn:
                hit.add(by_fqn[owner])
        for dotted in DOTTED.findall(text):
            if dotted in by_fqn:
                hit.add(by_fqn[dotted])
        same_pkg = by_pkg.get(pkg, {})
        for n in set(WORD.findall(text)):
            if n in same_pkg:
                hit.add(same_pkg[n])
        refs[f] = hit

    # 传递闭包
    closure = set(roots)
    stack = list(roots)
    while stack:
        cur = stack.pop()
        for nxt in refs.get(cur, ()):
            if nxt not in closure:
                closure.add(nxt)
                stack.append(nxt)

    n_closure = len(closure)
    print("主源码文件：%d" % total)
    print("闭包内文件：%d" % n_closure)
    print("根：%s" % "、".join(os.path.basename(r) for r in roots))
    evals_in = [f for f in closure if "/aethercode-evals/" in f]
    print("闭包内的 aethercode-evals 文件：%d" % len(evals_in))

    # 构造点在哪
    def construction_files(cls):
        out = set()
        pats = [re.compile(r"\bnew\s+(?:[A-Za-z0-9_]+\.)*%s\s*\(" % cls),
                re.compile(r"\bnew\s+%s\s*\(" % cls),
                re.compile(r"\b(?:[A-Za-z0-9_]+\.)*%s\s*\.\s*builder\s*\(" % cls),
                re.compile(r"\b(?:[A-Za-z0-9_]+\.)*%s\s*\.\s*of[A-Z][A-Za-z0-9_]*\(" % cls)]
        for f in files:
            text = strip_comments(src.get(f, ""))
            if any(p.search(text) for p in pats):
                out.add(f)
        return out

    fail = 0
    if total != EXPECT_TOTAL_FILES:
        print("  [DIFF] 文章写的主源码文件数是 %d，实际 %d" % (EXPECT_TOTAL_FILES, total))
        fail += 1
    else:
        print("  [OK  ] 主源码文件数 = %d" % total)

    if n_closure != EXPECT_CLOSURE_FILES:
        print("  [DIFF] 文章写的闭包内文件数是 %d，实际 %d" % (EXPECT_CLOSURE_FILES, n_closure))
        fail += 1
    else:
        print("  [OK  ] 闭包内文件数 = %d" % n_closure)

    print("\n各类构造点是否落在闭包内：")
    for cls, want in sorted(EXPECT_RUNNING.items()):
        cf = construction_files(cls)
        in_closure = any(f in closure for f in cf)
        ok = in_closure == want
        if not ok:
            fail += 1
        print("  [%s] %-24s 构造点 %d 处，落在闭包内 %s（文章写 %s）" % (
            "OK  " if ok else "DIFF", cls, len(cf),
            "是" if in_closure else "否",
            "在跑" if want else "没在跑"))

    print("\nCLOSURE_PROBLEMS=%d" % fail)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
