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
# ★ 1446 / 597 是当前上游 HEAD（0897b033，R493–R498）上的数 ★
#   这两个数**不是一件事**：
#     - 主源码文件数：每加一个 .java 就 +1（与可达性无关）
#     - 闭包内文件数：只在可达性变了的时候才动
#   ★★ 这两个数是**按第四十九轮修好的尺子**量的 ★★
#   旧尺子（剥注释用一条正则 `//[^\n]*|/\*.*?\*/`）把**任何** `/*` 都当成
#   块注释开头 ⇒ 上游 `memory/*`、`permission/*` 这类 RPC 命名空间名
#   （出现在行注释与字符串字面量里）会吞掉后面的真代码 ⇒ 实测
#   `DaemonRunner.java` 七成真代码被吃掉 ⇒ 闭包少算了三个**在跑**的文件
#   ⇒ 旧尺子的整条链比新尺子**少 2**（R492 上 591 vs 593）。
#   ⇒ 新尺子下 1429 / 578 是「R419z 之前」的数；
#   R419z（7dfc3ad5）新增 core/eval/EvalMetricApplicability.java（主源码 +1，
#   且在闭包内）⇒ 1430 / 579；R420a（1f963730）给评测模块加了 EvalCatalog.java
#   与 CliLauncher.java（主源码 +2，但 aethercode-evals 无模块声明为依赖 ⇒
#   不在闭包内）⇒ 1432 / 579；R420e（1d296124）给 core 加了 EvalSubagentEngine.java
#   （主源码 +1，且**被评测引擎直接引用** ⇒ 在闭包内）⇒ 1433 / 580；R420i
#   （824f9f1a）又给评测模块加了四个类（套件 / 脚本化模型 / 运行器 / 门禁）
#   ⇒ 主源码 +4，闭包**一个没变** ⇒ 1437 / 580；
#   R420r（a30179aa）给 core 加了 MemoryCompressionReporter.java ⇒ 1438 / 581；
#   R420s（809e3984）给 core 加了 CredentialNames.java，**并且把一个早就存在、
#   此前不可达的文件接到生产路径上** ⇒ 闭包 **+2** ⇒ 1439 / 583；
#   波次 50（8849a32959bb）给协议模块加了 PaperCompatPort.java ⇒ 1440 / 584；
#   波次 51（3214b44a）给 CLI 模块加了 MemoryWiring.java ⇒ 1441 / 585；
#   撤下 `theme/*` 与 `context/info` 那七个方法名连同声明它们的两个类
#   ⇒ 主源码 → **1439**，闭包**一个没变**；
#   937b72c7 **权限那一侧做了一次改写**（旧的四个流程类退场，换成六个新类）
#   ⇒ 主源码 → **1441**，闭包 585 → **591**（**+10 个进来、−4 个出去**，其中
#   **四个是「早就存在、此前不可达」的类**）；
#   R488（9c329807）退役 SDK 里那个零生产调用方的 `PlanClassifier` ⇒ 1440 / 591；
#   R489（f49eaea9）给 core 加了 `PermissionGate` ⇒ 1441 / 592；
#   R492（aa0e7918）给权限模块加了 `PermissionAuditQuery` ⇒ 1442 / 593；
#   R493–R498（0897b033）加了四个文件（计划评审 / 坏策略 / 项目清单 /
#   计划答法矩阵）⇒ 1446 / 597；
#   R499–R502（d6034ab9）**一个主源码文件都没动**（改的是 hook 那一侧）⇒ 1446 / 597；
#   R504（ea731b30）加了记忆召回的第一把量具，同时让压缩那一族的一份第二实现
#   退场 ⇒ 1447 / **597**（闭包 +1 −1 = 一个没变 ⇒ **这是唯一一次闭包自己变小**）；
#   R505（e4b8f50c）加了写工具自己的那把钥匙 ⇒ 1448 / 598；
#   R506（8d788069）加了 checkpoint 预览的理由码 ⇒ **1449 / 599**；
#   R507（b7e886ed）只改注释与测试 ⇒ 1449 / 599。
#   ⇒ ★ **十六个增量连起来正好是 1449**，闭包那侧在**十六样里有十一样**被碰到。
#   ★ 修扫描器之前是 1428 / 555，而 555 是**错的**：抽引用的正则贪婪，
#   「全限定名 + 方法调用」写法的引用整条被丢掉 ⇒ 少算 21 个有生产调用点的类。
EXPECT_TOTAL_FILES = 1449
EXPECT_CLOSURE_FILES = 599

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

# ★ 类型参数（泛型） ★
#   上游有两种写法是**旧正则看不见**的：
#     ① `new SelfCorrectionLoop<>(...)`   —— 菱形泛型构造
#     ② `AgentRuntime.<String>builder()`   —— 带显式类型参数的静态调用
#   旧正则 `new X\s*\(` / `X\s*\.\s*builder\s*\(` 两者都匹配不上
#   ⇒ 一个类**真的被接到生产路径上**时，这道判定仍然说「不在跑」⇒ **假绿**。
#   ⇒ 匹配深度允许**一层嵌套**（`<String, List<Integer>>`），再深的不覆盖。
TYPE_ARGS = r"(?:\s*<[^<>]*(?:<[^<>]*>[^<>]*)*>)?"

# ★ 注释剥离：一个**扫描器**，不是一条正则 ★
#   原来的写法是 `COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)` ——
#   它把**任何** `/*` 都当成块注释的开头。而上游的代码里有大量
#   `memory/*`、`permission/*`、`grants/*`、`compact/*` 这类 **RPC 命名空间名**，
#   它们出现在**行注释**与**字符串字面量**里 ⇒ `/*` 被误当成块注释开头，
#   于是正则一路吃到下一个 `*/` ⇒ **真代码被当成注释删掉**。
#   ⇒ 实测：上游 `DaemonRunner.java` 里 `/*` 出现 66 次、`*/` 只有 38 次
#     ⇒ 不配平 ⇒ 那个文件 **121,300 字节被剥到只剩 36,646**（七成真代码没了）
#     ⇒ 守护进程装配器对「JSON-RPC 权限提示器」「风险分类器」「计划答法矩阵」
#        的引用**全部看不见** ⇒ 闭包少算了三个**在跑**的文件。
#   ⇒ 方向最坏：漏算看起来像「这个类没在生产路径上」。
#   ⇒ 修法：**先认出字符串**，再剥注释；只把**注释那几个字符**换成空格，
#     **代码与字符串原样保留** ⇒ 方法不变（引用照样从字符串里抽），
#     只是不再把代码误删。
def strip_comments(text):
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            if text.startswith('"""', i):
                j = text.find('"""', i + 3)
                i = n if j < 0 else j + 3
                continue
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    j += 1
                    break
                if text[j] == "\n":
                    break
                j += 1
            i = j
            continue
        if c == "'":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "'":
                    j += 1
                    break
                if text[j] == "\n":
                    break
                j += 1
            i = j
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        i += 1
    return "".join(out)


WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DOTTED = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\b")
IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([A-Za-z0-9_.]+)\s*;", re.M)
CONSTRUCT = re.compile(r"\bnew\s+([A-Za-z_][A-Za-z0-9_]*)%s\s*\(" % TYPE_ARGS)
BUILDER = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*%sbuilder\s*\(" % TYPE_ARGS)
OF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*%sof[A-Z][A-Za-z0-9_]*\(" % TYPE_ARGS)


def git(*args):
    return subprocess.run(["git", "-C", REPO] + list(args), capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


def dotted_hit(dotted, by_fqn):
    """一个点分表达式命中哪个文件。

    ★ 这条规则**曾经是个洞** ★
    DOTTED 正则是贪婪的，`io.github.maijunsec.aethercode.core.eval.EvalComparison.compare`
    整串被当成一个候选；而 `by_fqn` 里只有**类**（`...EvalComparison`），
    不含方法名 ⇒ 原来的「整串查表，查不到就丢掉」把这条边**整条扔了**。
    后果：凡是「**全限定名 + 方法调用**」写法的引用，扫描器都看不见 ⇒
    闭包少算了 21 个**有生产调用点**的类（`AetherCodeAgent` /
    `MemoryPromptBuilder` / `ProfileRegistry` 这些明显在跑的都漏了）。

    ⇒ 修法：把命中**截到已知 FQN 的最长前缀**。
    """
    if dotted in by_fqn:
        return by_fqn[dotted]
    parts = dotted.split(".")
    for k in range(len(parts) - 1, 0, -1):
        cand = ".".join(parts[:k])
        if cand in by_fqn:
            return by_fqn[cand]
    return None


def selftest():
    """边规则的自测：拿「FQN + 方法调用」的例子把这条规则钉住。

    ★ 为什么要有这条自测 ★ 这条规则坏掉的时候**门禁不会报红** —— 闭包数
    变了会报 DIFF，但**方向是「变少了」**：一个漏掉的类看起来像「这个类没在
    生产路径上」，而那恰恰是最容易误导读者的结论。⇒ 这类「少算」的洞要靠
    自测挡，不能靠人记得去看数字。
    """
    by_fqn = {
        "io.github.maijunsec.aethercode.core.eval.EvalComparison": "f/EvalComparison.java",
        "io.github.maijunsec.aethercode.core.engine.AetherCodeAgent": "f/AetherCodeAgent.java",
        "io.github.maijunsec.aethercode.core.tool.Tools": "f/Tools.java",
    }
    cases = [
        # (表达式, 期望命中的文件或 None, 这条在讲什么)
        ("io.github.maijunsec.aethercode.core.eval.EvalComparison.compare",
         "f/EvalComparison.java", "★ 本次修的那条：FQN + 方法调用"),
        ("io.github.maijunsec.aethercode.core.eval.EvalComparison",
         "f/EvalComparison.java", "FQN 直接引用类"),
        ("io.github.maijunsec.aethercode.core.engine.AetherCodeAgent.run",
         "f/AetherCodeAgent.java", "FQN + 方法调用（另一个类）"),
        ("io.github.maijunsec.aethercode.core.tool.Tools.of",
         "f/Tools.java", "★ 同名类：必须按**全限定名**命中，不能按简单名乱连"),
        ("java.util.List.of",
         None, "JDK 的类不该命中仓内任何东西"),
        ("System.out.println",
         None, "不是全限定名的点分表达式不该命中"),
        ("io.github.maijunsec.aethercode.core.eval.EvalComparison.compare.deep",
         "f/EvalComparison.java", "多段尾巴也只截到最长已知前缀"),
        ("io.github.maijunsec.aethercode.core.eval.EvalComparisonX",
         None, "前缀相近但不同的类不该命中"),
    ]
    bad = 0
    print("闭包边规则自测：")
    for expr, want, why in cases:
        got = dotted_hit(expr, by_fqn)
        ok = got == want
        if not ok:
            bad += 1
        print("  [%s] %-56s → %s" % ("OK  " if ok else "FAIL", expr, got))
        if not ok:
            print("        期望 %s（%s）" % (want, why))

    # ★ 注释剥离的自测 ★
    #   这条规则坏掉时**门禁不会报红** —— 闭包变小看起来像「这个类没在
    #   生产路径上」，而那恰恰是最容易误导读者的结论 ⇒ 必须有反向验钉住。
    #   （实测过一次真事故：上游 `DaemonRunner.java` 里的 `/*` 出现在
    #     `memory/*` 这类 RPC 命名空间名中 ⇒ 旧正则把后面七成真代码当注释删了。）
    strip_cases = [
        # (源码片段, 剥完必须还看得见的符号, 剥完必须看不见的符号, 这条在讲什么)
        ('LOG.info("R720: memory/* RPCs registered");\nSomeClass here;',
         "SomeClass", None,
         "★ 字符串里的 `/*` 不是块注释开头（上游的 RPC 命名空间名就是这么写的）"),
        ('// R720: register the memory/* RPC surface\nSomeClass here;',
         "SomeClass", None,
         "★ 行注释里的 `/*` 也不是块注释开头"),
        ('/* GoneClass */\nSomeClass here;',
         "SomeClass", "GoneClass",
         "真的块注释要删掉，但它**后面**的代码要留着"),
        ('/* GoneClass\n   跨行 */\nSomeClass here;',
         "SomeClass", "GoneClass",
         "跨行块注释同理"),
        ('// GoneClass\nSomeClass here;',
         "SomeClass", "GoneClass",
         "真的行注释要删掉"),
        ('String a = "unterminated\nSomeClass here;',
         "SomeClass", None,
         "没闭合的字符串不能把后面整段吃掉"),
    ]
    print("注释剥离自测：")
    for src, want_in, want_out, why in strip_cases:
        got = strip_comments(src)
        ok_in = want_in is None or want_in in got
        ok_out = want_out is None or want_out not in got
        ok = ok_in and ok_out
        if not ok:
            bad += 1
        print("  [%s] %s" % ("OK  " if ok else "FAIL", why))
        if not ok:
            print("        剥完是：%r" % got)
    print("SELFTEST_PROBLEMS=%d" % bad)
    return 1 if bad else 0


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
    if "--selftest" in sys.argv:
        return selftest()

    # ★ 边规则自测**每次都跑**：这条规则坏掉时门禁不会报红（闭包变小看起来
    #   像「这个类没在生产路径上」），所以必须有一道自测钉住。
    st = selftest()
    if st:
        return st
    print()

    if not os.path.isdir(REPO):
        print("AetherCode 仓不存在：%s" % REPO)
        print("（用 AETHERCODE_REPO 环境变量覆盖路径）")
        return 2

    head = git("rev-parse", "HEAD").strip()
    print("比对对象：AetherCode 仓 HEAD  %s\n" % head[:12])

    # ★ 文件清单必须与内容**同一个源** ★
    #   这里的「源」是 **HEAD**，不是工作区、也不是暂存区 ——
    #   门禁自己写着「比的是 HEAD，别人正在改的未提交源码不应该造成假红」。
    #   ⇒ 原来这里用的是 `git ls-files`，它列的是**索引**：对方**已经 `git add`、
    #   还没 commit** 的新文件也会被算进来（实测：上游 R493 的 `PlanReview.java`
    #   与 `PlanOptionMatrix.java` 一暂存，主源码数就从 1442 变成 1444），
    #   而下面的内容却取自 `git archive HEAD` ⇒ **同一个测量的两半读了两个源**，
    #   闭包还是 591、主源码却成了 1444 ⇒ 报出一个「上游漂移」的假红。
    #   ⇒ 改成 `git ls-tree`：它只列 HEAD 里的文件，两半同源。
    files = [f for f in git("ls-tree", "-r", "--name-only", head).split("\n")
             if f.strip() and "/src/main/" in f and f.endswith(".java")]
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
    #   ② 全限定名写法（`io.github.maijunsec.aethercode.core.eval.ScoreAggregator`）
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
            # ★ DOTTED 是贪婪的：`org.x.Y.compare` 整串被当成一个候选。
            #   `by_fqn` 里只有类（`org.x.Y`），不含方法名 ⇒ 直接查表会**丢掉**
            #   这条边，于是「全限定名 + 方法调用」写法的引用全都看不见。
            #   ⇒ 把命中**截到已知 FQN 的最长前缀**（先整串，再逐段砍掉尾段）。
            #   ★ 变量不要叫 `f`：外层 `for f in files:` 用的就是它，
            #   遮蔽会让 `refs[f] = hit` 记到**被引用的那个文件**名下。
            hit_file = dotted_hit(dotted, by_fqn)
            if hit_file is not None:
                hit.add(hit_file)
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
    # ★ 第四十八轮：三种写法都补上**类型参数** ——
    #   `new SelfCorrectionLoop<>(...)`（菱形泛型）与
    #   `AgentRuntime.<String>builder()`（带类型参数的静态调用）
    #   旧正则一个都看不见 ⇒ 泛型类**永远**判成「不在跑」。
    def construction_files(cls):
        out = set()
        pats = [re.compile(r"\bnew\s+(?:[A-Za-z0-9_]+\.)*%s%s\s*\(" % (cls, TYPE_ARGS)),
                re.compile(r"\bnew\s+%s%s\s*\(" % (cls, TYPE_ARGS)),
                re.compile(r"\b(?:[A-Za-z0-9_]+\.)*%s\s*\.\s*%sbuilder\s*\(" % (cls, TYPE_ARGS)),
                re.compile(r"\b(?:[A-Za-z0-9_]+\.)*%s\s*\.\s*%sof[A-Z][A-Za-z0-9_]*\(" % (cls, TYPE_ARGS))]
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

    # ★ 泛型盲点的反向验 ★
    #   「构造点判定看得见泛型写法」这件事本身必须**可证伪**，
    #   否则「放宽」只是一句自我安慰 ⇒ 拿上游**真实存在**的泛型写法当探针。
    #   ★ 探针必须在**本门禁的语料**（src/main）里 —— 这道门禁只看主源码，
    #     而 `SelfCorrectionLoop` / `AgentRuntime` 的构造全在 src/test
    #     ⇒ 在这里当探针会误报「取法分不清」（第四十八轮实测踩过）。
    #   ⇒ 探针换成主源码里真实存在的两种写法：
    #     ① 菱形泛型构造：`new MultiAgentOrchestrator<>(...)`（旧正则 0 处）
    #     ② 带类型参数的静态调用：`List.<String>of(...)`（旧正则看不见那 4 处）
    #   判据：① 旧 0 / 新 >0；② 新 > 旧（这一类没法要求旧为 0，
    #     因为 `List.of(` 本来就到处都是）。
    stripped = {f: strip_comments(v) for f, v in src.items()}
    probes = [
        ("菱形泛型构造", "MultiAgentOrchestrator", "new", "zero"),
        ("带类型参数的静态调用", "List", "static", "more"),
    ]
    for what, cls, kind, rule in probes:
        if kind == "new":
            old_p = re.compile(r"\bnew\s+(?:[A-Za-z0-9_]+\.)*%s\s*\(" % cls)
            new_p = re.compile(r"\bnew\s+(?:[A-Za-z0-9_]+\.)*%s%s\s*\(" % (cls, TYPE_ARGS))
        else:
            old_p = re.compile(r"\b%s\s*\.\s*\w+\s*\(" % cls)
            new_p = re.compile(r"\b%s\s*\.\s*%s\w+\s*\(" % (cls, TYPE_ARGS))
        o = sum(len(old_p.findall(v)) for v in stripped.values())
        n = sum(len(new_p.findall(v)) for v in stripped.values())
        ok = (o == 0 and n > 0) if rule == "zero" else (n > o)
        if not ok:
            print("  [FAIL] 泛型盲点反向验（%s / %s）：旧正则命中 %d 处、新正则命中 %d 处 —— "
                  "取法分不清「有 / 没有」" % (what, cls, o, n))
            fail += 1
        else:
            print("  [OK  ] 泛型盲点反向验（%s / %s）：旧正则 %d 处、新正则 %d 处 —— "
                  "取法分得清" % (what, cls, o, n))

    print("\nCLOSURE_PROBLEMS=%d" % fail)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
