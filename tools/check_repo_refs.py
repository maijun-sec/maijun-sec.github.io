#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核文章里引用的 AetherCode 仓内出处是否真实存在。

`check_repo_paths.py` 只核**路径**（`aethercode/...` 那种），而且读的是工作区。
本文引用的来源小节里还有另一半：**符号**——类名、方法名、枚举变体、常量。
上半截核不到，下半截就会烂：上游改名 / 删类，文章里的出处就指向一个不存在的东西，
而门禁全绿。

判据：
  - 出处列里写着「AetherCode 仓」的行：路径形态（含 `/` 或带文件后缀）→ 核它在上游
    **HEAD** 的树里存在；`aethercode/xxx` 这种缺前缀的写法按 `check_repo_paths.py`
    的口径单独报；符号形态 → 核标识符在上游 HEAD 的源码里出现过（末段必查；
    次末段是类名的也查）；**字符串值形态**（第三十九轮补上）→ 一个带连字符的串
    （`eval-merge-gate` 这种 CI 作业名）**不是标识符** ⇒ 只能按**字面量**在 HEAD 的
    文件内容里找（⇒ 快照里加了 `.yml` / `.yaml`）。
  - ★ **本仓的类路径：包名那一层也要核** ★
    上游 2026-12-24 那一轮（R509）把整个命名空间搬了家
    （`org.aethercode` → `io.github.maijunsec.aethercode`，9290 处逐字替换、
    57 个包目录 `git mv` 搬迁）⇒ 十篇文章里 **151 处逐字类路径**因此指向了不存在的包。
    ★ 而类名一个没改 ⇒ **只核末段的老判据全绿**（760 个出处 token 改名前 0 个
      unresolved、改名后仍然 0 个）⇒ **包名那一层从来没被核过**。
    ⇒ 判据改成「**以本仓根包名开头**的点分串，它指的那个包必须在上游 HEAD 真实存在」：
      · 现在用的根包名**从上游 HEAD 的包目录里推出来**（所有包目录的最长公共前缀）
        ⇒ 上游再改名，这道门禁立刻知道新根是什么；
      · **已经退役的根包名**写死在 `RETIRED_ROOTS` 里 ⇒ 文章里再写它就是过期引用；
      · **只有本仓的根包名开头才归这道门禁管** ⇒ 第三方包（`java.lang.String`、
        `org.slf4j.Logger`）不是本仓的出处，不误报。
  - ★ **扫全文，不只扫出处列** ★
    那 151 处里有 **14 处**在**散文与代码块**里（互操作篇的 `…bridge.BridgeClient`、
    工具调用篇代码块里的 `…core.profile.Profile`、技能篇的四处…）⇒ 只扫出处列
    ⇒ **门禁看不见它们** ⇒ 「改名打断的是引用」这一类破损就漏了。
    ⇒ 所以根包名开头的点分串**逐篇扫全文**（出处列里那部分会一并命中，报告里去重）。
  - 比 **HEAD** 不比工作区：上游有别的会话在并行改代码，比工作区会假红。

上游快照用 `git archive` 导出（限定源码扩展名，否则上游跟踪的 PDF/数据集会把管道灌满）。
"""
import io
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import head_snapshot

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG, "_posts")
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")
# ★ 代码文件（标识符索引从这里来）与**配置文件**（字符串值索引从这里来）是两类。
CODE_EXTS = (".java", ".ts", ".tsx")
CONF_EXTS = (".yml", ".yaml")
EXTS = CODE_EXTS + CONF_EXTS
# ★ 这道门禁**独占**的快照目录前缀 ★（详见 tools/head_snapshot.py）
SNAP_PREFIX = "aethercode_head_src_rr_"
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CODE_SPAN = re.compile(r"`([^`]+)`")
PATHISH = re.compile(r"[/\\]|\.(java|ts|tsx|md|yml|yaml|xml|json|py|rs|sh|properties|pom)$")

# ★ **本仓用过的根包名**（点分形态）——
#   文章里写这些根包名开头的东西 ⇒ 它指的是本仓的类路径 ⇒ 包必须在上游 HEAD 存在。
#   ★ 「现在用哪个」是**从 HEAD 的包目录推出来的**（自动）；
#     「以前用过哪些」写在这张表里 ⇒ 表里那些**不是**当前根的，就是**已退役**的，
#     文章里再写它们 ⇒ 一定是过期引用。
#   ★ 上游再改名时：当前根自动跟着变 ⇒ 表里的旧根自动变成「已退役」⇒ 门禁立刻能抓；
#     同时门禁会提醒一句「把新根补进这张表」。
KNOWN_ROOTS = ("io.github.maijunsec.aethercode", "org.aethercode")
# ★ 刻意引述旧形态时的**标记词**：同一行里出现它 ⇒ 这一处是「故意写的旧样子」
#   （正文在讲「早前是什么样」），不算过期引用。
#   ★ 但**不静默** ⇒ 照样打印出来，读者看得见有几处被当成引述放过了。
HISTORY_MARKERS = ("改名前", "旧命名空间", "旧包名", "改名前的老")


def head_sha():
    r = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip()


def head_tree():
    r = subprocess.run(["git", "-C", REPO, "ls-tree", "-r", "--name-only", "HEAD"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return set(r.stdout.split())


def head_sources():
    """HEAD 的源码快照目录（标识符索引 + 字符串值索引）。"""
    # ★ 导出交给 `tools/head_snapshot.py` ★
    #   这道门禁的快照与另两道门禁落在**同一个临时目录**里 ⇒ 前缀必须
    #   各不相同，否则「清旧快照」会清到别人头上（实测形态见那个文件的
    #   开头：2795 个源文件被删到只剩 30 个，而下一个门禁照样当真用）。
    # ★ 目录名带 SHA：上游一提交，缓存就不是旧快照了。
    out = head_snapshot.export_head_snapshot(REPO, SNAP_PREFIX, EXTS)
    idents = set()
    blob = []
    for root, dirs, files in os.walk(out):
        for f in files:
            if not f.endswith(EXTS):
                continue
            try:
                text = io.open(os.path.join(root, f), "r", encoding="utf-8",
                               errors="replace").read()
            except OSError:
                continue
            if f.endswith(CODE_EXTS):
                idents.update(IDENT.findall(text))
            blob.append(text)
    return out, idents, "\n".join(blob)


def source_rows():
    """逐篇抽出「本文引用的来源」小节里，出处列写着「AetherCode 仓」的行。"""
    out = []
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md"):
            continue
        body = io.open(os.path.join(POSTS, name), "r", encoding="utf-8").read()
        i = body.find("## 本文引用的来源")
        if i < 0:
            continue
        sec = body[i:]
        for line in sec.splitlines():
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            concl, src = cells[0], cells[1]
            if concl.startswith("---") or "AetherCode 仓" not in src:
                continue
            out.append((name, concl, src))
    return out


def package_dirs(tree):
    """上游 HEAD 里**真实存在**的包目录（相对仓根，斜杠分隔）。

    ★ 为什么要它 ★ 上游 2026-12-24 那一轮（R509）把整个命名空间搬了家
    （`org.aethercode` → `io.github.maijunsec.aethercode`，9290 处逐字替换、
    57 个包目录 `git mv` 搬迁）⇒ 我方十篇文章里 **151 处逐字类路径**因此指向了
    不存在的包。★ 而这道门禁**一道都不会红** —— 它对点分 token **只核末段**
    （类名一个没改 ⇒ 末段照样查得到）⇒ **包名那一层从来没被核过**。
    ⇒ 所以要按**包**核：类名没变、包变了，那也是坏了。
    """
    dirs = set()
    for path in tree:
        for marker in ("/src/main/java/", "/src/test/java/"):
            if marker in path:
                rest = path.split(marker, 1)[1]
                dirs.add(rest.rsplit("/", 1)[0] if "/" in rest else "")
                break
    dirs.discard("")
    return dirs


def pkg_prefix_len(segs, pkg_dirs):
    """这个点分串里，**前几段**能对上上游真实存在的包（返回段数，0 = 一个都對不上）。"""
    for k in range(len(segs), 0, -1):
        cand = "/".join(segs[:k])
        if cand in pkg_dirs or any(d.endswith("/" + cand) for d in pkg_dirs):
            return k
    return 0


def repo_root(pkg_dirs):
    """本仓**现在**的根包名（斜杠形态）—— 所有包目录的最长公共前缀。

    ★ 为什么推出来而不是写死 ★ 上游每换一次根包名，写死的那个就过期了
    ⇒ 上游 2026-12-24 那次改名之后，**任何写死的根包名都是错的**。
    ⇒ 从 HEAD 的包目录推 ⇒ 上游再改名，这道门禁立刻知道新根是什么。
    """
    if not pkg_dirs:
        return None
    parts = [d.split("/") for d in pkg_dirs]
    common = []
    for i in range(min(len(p) for p in parts)):
        seg = parts[0][i]
        if all(p[i] == seg for p in parts):
            common.append(seg)
        else:
            break
    return "/".join(common) if common else None


def package_ok(pkg_path, pkg_dirs):
    """这个包路径在上游 HEAD 里存在吗（三种写法都算）。"""
    if not pkg_path:
        return True
    if pkg_path in pkg_dirs:
        return True
    # 包下面还有子包 ⇒ 这个包真实存在
    if any(d.startswith(pkg_path + "/") for d in pkg_dirs):
        return True
    # 文章里常写「相对仓根」的包（core.eval）⇒ 按后缀匹配
    if any(d.endswith("/" + pkg_path) for d in pkg_dirs):
        return True
    return False


def retired_roots(current_root):
    """**已经退役**的根包名 = 根包名表里那些不是当前根的。

    ★ 当前根是从 HEAD 推出来的 ⇒ 上游再改名，**旧根自动变成已退役**，
      门禁立刻能抓文章里残留的旧根（不必等人手工改这张表）。
    """
    cur = current_root.replace("/", ".") if current_root else None
    return tuple(r for r in KNOWN_ROOTS if r != cur)


def known_roots(current_root):
    """本仓用过的全部根包名（点分形态）：现在的 + 已退役的。"""
    roots = []
    if current_root:
        roots.append(current_root.replace("/", "."))
    roots.extend(retired_roots(current_root))
    return roots


def root_token_problem(tok, current_root, pkg_dirs):
    """这个**本仓根包名开头**的点分串有问题吗？返回一个原因串；没问题返回 None。

    ★ 第三方包不归这道门禁管（`java.lang.String` 不是本仓的出处）⇒
      不在根包名表里的串直接放过。
    """
    roots = known_roots(current_root)
    hit = None
    for r in roots:
        if tok == r or tok.startswith(r + ".") or tok.startswith(r + ":"):
            hit = r
            break
    if hit is None:
        return None
    if hit in retired_roots(current_root):
        return ("这个根包名上游已经不用了（改名前的老包名）"
                if current_root else "这个根包名上游已经不用了")
    # 现在用的根 ⇒ 核它指的那个包
    if ":" in tok:
        # groupId 形态（org.aethercode:aethercode-bridge）：左边必须等于现在的根
        return None
    root_segs = hit.split(".")
    segs = tok.split(".")
    rest = segs[len(root_segs):]
    # ★ **包段 = 根后面开头那几个小写段**（Java 的包名约定）；其后是大写开头的
    #   类名，再往后是方法名 ⇒ 不能把类名当包（否则「类还在、包没了」会查不出来）。
    npkg = 0
    for s in rest:
        if s[:1].islower():
            npkg += 1
        else:
            break
    pkg_path = "/".join(root_segs + rest[:npkg])
    if package_ok(pkg_path, pkg_dirs):
        return None
    return "上游 HEAD 没有这个包（%s）" % pkg_path


def body_root_scan(current_root, pkg_dirs, seen):
    """扫**全文**里根包名开头的点分串（散文与代码块里的那些出处列看不见）。

    ★ 返回 (problems, quoted) ★
      problems —— 过期引用（正文在引用一个上游已经没有了的包）；
      quoted   —— **刻意引述**旧形态的（行里有标记词）⇒ 放过，但照样打印出来。
    """
    problems = []
    quoted = []
    roots = known_roots(current_root)
    if not roots:
        return problems, quoted
    alt = "|".join("(?:%s)" % re.escape(r) for r in roots)
    # ★ groupId 形态（org.aethercode:aethercode-bridge）**排在前面** ⇒
    #   否则点分形态先匹配，报告里会只剩「org.aethercode」而丢掉 artifact。
    pat = re.compile(alt + r":[A-Za-z0-9_\-]+"
                     + "|" + alt + r"(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md"):
            continue
        body = io.open(os.path.join(POSTS, name), "r", encoding="utf-8").read()
        for lineno, line in enumerate(body.splitlines(), 1):
            for tok in pat.findall(line):
                if (name, tok) in seen:
                    continue
                why = root_token_problem(tok, current_root, pkg_dirs)
                if why is None:
                    continue
                if any(m in line for m in HISTORY_MARKERS):
                    quoted.append((name, lineno, tok, why))
                    continue
                problems.append((name, lineno, tok, why))
    return problems, quoted


# ★ ★ 跨拼接边界：一个名字被拆在**相邻的两个字符串字面量**之间 ★
#
# ★ 为什么要有它 ★
#   上游 R509 那一轮最有意思的发现不是「9290 处替换」，是这个：
#   路径写成两个相邻的字符串字面量时，那个名字就**拆在拼接边界上**了 ——
#   **按字面量搜，一处都搜不到**。他们那边做完替换之后还有 **223 处 / 92 个文件**
#   是这种形态，其中**六处是他们自己的门禁在引自己的源文件** ⇒
#   ⇒ 那六道门禁直接变成 NOT MEASURED（读不到自己要量的文件 ⇒ NOT MEASURED 不是绿）。
#   ⇒ ⇒ **通用形状：「按字面量搜」之后还要按语义再搜一遍** ——
#   **两个半截之间夹着分隔符，也要算命中**。
#
# ★ 本门禁怎么用这条形状 ★
#   把**相邻两个字面量之间的边界去掉**，那个被拆开的名字就拼回来了 ⇒
#   然后在拼回来的文本里再找一遍根包名。
#   · 拼回来才有的**退役根包名** ⇒ **文章坏了**（引用了上游已经没有的东西）⇒ 红；
#   · 拼回来才有的**当前根包名** ⇒ 文章没错，但**这道门禁看不见它** ⇒ 提示。
SPLIT_BOUNDARY = re.compile(r'"\s*\n?\s*"')


def collapse_literals(text):
    """去掉相邻两个字面量之间的边界 ⇒ 把被拆开的名字拼回来。"""
    return SPLIT_BOUNDARY.sub("", text)


def split_roots_in_text(text, current_root, retired):
    """文本里**被拆在拼接边界上**的根包名。

    返回 (退役根命中, 当前根命中)。
    ★ 判据是「拼回来才有、原文里没有」⇒ 只报真正的**拆开**形态。
    """
    collapsed = collapse_literals(text)
    hits_retired, hits_current = [], []
    for r in retired:
        for f in (r, r.replace(".", "/")):
            if f and f in collapsed and f not in text and f not in hits_retired:
                hits_retired.append(f)
    for f in (current_root, current_root.replace(".", "/")):
        if f and f in collapsed and f not in text:
            hits_current.append(f)
    return hits_retired, hits_current


def split_root_scan(current_root, retired):
    """扫全文里的「被拆开的根包名」⇒ 返回 (坏引用, 量具看不见的)。"""
    problems, blind = [], []
    if not current_root:
        return problems, blind
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md"):
            continue
        body = io.open(os.path.join(POSTS, name), "r", encoding="utf-8").read()
        hits_retired, hits_current = split_roots_in_text(body, current_root, retired)
        for f in hits_retired:
            problems.append((name, f, "这个名字被拆在相邻的两个字符串字面量之间 ⇒ "
                                      "按字面量搜搜不到，但它指向的是上游已经退役的根包名"))
        for f in hits_current:
            blind.append((name, f, "这个名字被拆在相邻的两个字符串字面量之间 ⇒ "
                                  "文章没错，但**按字面量搜的量具看不见它**"))
    return problems, blind


def selftest():
    """反向验：包名过期 ⇒ **必须被抓出来**。

    ★ 为什么要有它 ★ 这道门禁坏掉的时候**不会自己报红**：类名一个没改 ⇒
    末段照样查得到 ⇒ 全绿 ⇒ 读者照着文章里的路径去找，找不到任何东西。
    ⇒ 自检用夹具证明：**旧命名空间 ⇒ 报出来**、**新命名空间 ⇒ 放过**、
      **全限定名 + 方法名 ⇒ 不误报**、**第三方包 ⇒ 不归我管**。
    """
    pkg = {"io/github/maijunsec/aethercode/core/eval",
           "io/github/maijunsec/aethercode/core/engine"}
    cur = "io/github/maijunsec/aethercode"
    cases = [
        ("io.github.maijunsec.aethercode.core.eval.EvalRequest", None,
         "★ 改名之后的全限定名 ⇒ 放过"),
        ("io.github.maijunsec.aethercode.core.eval.EvalStatistics.compare", None,
         "★ 全限定名 + 方法名 ⇒ 放过"),
        ("io.github.maijunsec.aethercode.core.eval", None,
         "★ 纯包名 ⇒ 放过"),
        ("org.aethercode.core.eval.EvalRequest", "retired",
         "★ 改名前的全限定名 ⇒ **必须报出来**（根包名已退役）"),
        ("org.aethercode.core.eval", "retired",
         "★ 改名前的纯包名 ⇒ 必须报出来"),
        ("org.aethercode:aethercode-bridge", "retired",
         "★ 改名前的 groupId ⇒ 必须报出来"),
        ("io.github.maijunsec.aethercode.core.eval.NoSuchClass", None,
         "★ 包在、类名不在 ⇒ 包这一层放过（类名交给出处列那道）"),
        ("io.github.maijunsec.aethercode.core.nosuchpkg.NoSuchClass", "pkg",
         "★ 包不存在 ⇒ 必须报出来"),
        ("java.lang.String", None,
         "★ 第三方包 ⇒ 不归这道门禁管（不误报）"),
        ("org.slf4j.Logger", None,
         "★ 第三方包 ⇒ 不归这道门禁管（不误报）"),
    ]
    bad = 0
    for tok, want, why in cases:
        got = root_token_problem(tok, cur, pkg)
        if want == "retired":
            ok = got is not None and "已经不用了" in got
        elif want == "pkg":
            ok = got is not None and "没有这个包" in got
        else:
            ok = got is None
        if not ok:
            print("[FAIL] %s 期望 %s，实得 %s（%s）"
                  % (tok, want, got, why))
            bad += 1
    # ★ 跨拼接边界：被拆在相邻两个字面量之间的**退役根包名**必须被抓出来 ★
    #   （上游 R509 那轮的形状：按字面量搜一处都搜不到 ⇒ 223 处 / 92 个文件）
    split_cases = [
        ('CLASSIFIER_REL = ("aethercode/aethercode-core/src/main/java/org/"\n'
         '                  "aethercode/core/intent/IntentClassifier.java")',
         True, "★ 退役命名空间被拆在拼接边界上 ⇒ 必须抓到"),
        ("`org.aethercode.core.eval.EvalRequest`", False,
         "★ 退役命名空间**没有**被拆 ⇒ 不归这条判据管（普通扫描会抓到它）"),
        ('P = ("io.github.maijunsec." "aethercode.core.eval.EvalRequest")',
         False, "★ 新命名空间被拆开：文章没错 ⇒ 不算坏引用"),
    ]
    for text, want, why in split_cases:
        hits_retired, _hits_current = split_roots_in_text(
            text, cur, ["org.aethercode"])
        got = bool(hits_retired)
        if got != want:
            print("[FAIL] %s 期望抓到=%s，实得=%s（%s）"
                  % (text[:48].replace("\n", " "), want, got, why))
            bad += 1
    # 退出码语义：有 UNRESOLVED ⇒ 1；只有好路径 ⇒ 0
    if not bad:
        print("SELFTEST_OK：旧命名空间 ⇒ 报出来；新命名空间、全限定名+方法名 ⇒ 放过；"
              "第三方包 ⇒ 不误报；★ 被拆在拼接边界上的旧命名空间 ⇒ 也报出来")
    else:
        print("SELFTEST_FAIL：%d 项" % bad)
    return 1 if bad else 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if not os.path.isdir(REPO):
        print("上游仓不存在：%s" % REPO)
        return 2
    snap, idents, blob = head_sources()
    tree = head_tree()
    pkg_dirs = package_dirs(tree)
    current_root = repo_root(pkg_dirs)
    print("上游 HEAD 快照：%s" % snap)
    print("HEAD 文件数：%d    标识符数：%d    包目录数：%d"
          % (len(tree), len(idents), len(pkg_dirs)))
    print("本仓现在的根包名：%s（从 HEAD 的包目录推出来的）"
          % (current_root.replace("/", ".") if current_root else "?"))
    if current_root and current_root.replace("/", ".") not in KNOWN_ROOTS:
        print("  [提醒] 上游的根包名又变了（现在是 %s）⇒ 请把它补进 KNOWN_ROOTS 那张表"
              % current_root.replace("/", "."))
    print("已退役的根包名：%s" % ("、".join(retired_roots(current_root)) or "（无）"))

    rows = source_rows()
    bad = []
    checked = 0
    seen = set()
    for name, concl, src in rows:
        for tok in CODE_SPAN.findall(src):
            tok = tok.strip()
            if not tok or tok in ("无", "-"):
                continue
            checked += 1
            cand = tok.replace("\\", "/")
            # 0) 运行期目录（~/.aethercode/skills/ 之类）不是仓内路径，不归这道门禁管
            if cand.startswith("~") or cand.startswith(".aethercode/"):
                continue
            # 1) 模块名（aethercode-core / aethercode-workflows …）——按目录核
            if re.match(r"^aethercode(-[a-z0-9]+)+$", cand):
                if any(t.startswith("aethercode/" + cand + "/") for t in tree) or \
                        any(t.startswith(cand + "/") for t in tree):
                    continue
                bad.append((name, concl, tok, "上游 HEAD 没有这个模块目录"))
                continue
            # 2) 路径形态（含 / 或带文件后缀）
            if PATHISH.search(tok):
                if cand in tree:
                    continue
                if cand.startswith("aethercode/") and cand[len("aethercode/"):] in tree:
                    bad.append((name, concl, tok, "缺 aethercode/ 前缀"))
                    continue
                if "/" in cand:
                    head = cand.split("/")[0]
                    if any(t.startswith(head + "/") for t in tree):
                        continue
                    # TS 包在仓根，文章里常写「相对某个包」的路径（src/store/index.ts）
                    # ⇒ 按后缀匹配，让两个 TS 包都能命中
                    if any(t.endswith("/" + cand) for t in tree):
                        continue
                else:
                    # 裸文件名：在 HEAD 树里按 basename 找
                    if any(t.endswith("/" + cand) or t == cand for t in tree):
                        continue
                bad.append((name, concl, tok, "上游 HEAD 找不到这个路径"))
                continue
            # ★ 第三类：**字符串值**。它不是标识符（标识符正则不认连字符），
            #   所以按字面量在 HEAD 的文件内容里找 —— CI 作业名、配置里的键
            #   这些东西只能这样核。判据：**能当标识符就按标识符核，不能就按字面量核**。
            if "." not in tok and not IDENT.fullmatch(tok):
                if tok in blob:
                    continue
                bad.append((name, concl, tok, "上游 HEAD 的文件里找不到这个字符串值"))
                continue
            parts = [p for p in tok.split(".") if p and p != "*"]
            if not parts:
                continue
            last = parts[-1]
            ok = last in idents
            if ok and len(parts) >= 2:
                prev = parts[-2]
                # 全限定名的次末段是包名（aethercode.core.eval），只有类名形态才查
                if prev[:1].isupper() and prev not in idents:
                    ok = False
            # ★ **包名那一层也要核** ★
            #   上游把整个命名空间搬了家 ⇒ 类名一个没改、末段照样查得到 ⇒
            #   旧版门禁全绿，而文章里的 151 处逐字类路径已经指向不存在的包。
            #   ⇒ 判据：**本仓根包名开头**的点分串，它指的那个包必须在上游 HEAD 存在。
            #   ★ 只对**本仓的根包名**生效 ⇒ 第三方包（java.lang.String）不误报。
            why = root_token_problem(tok, current_root, pkg_dirs)
            if why is not None:
                bad.append((name, concl, tok, why))
                seen.add((name, tok))
                continue
            if not ok:
                bad.append((name, concl, tok, "上游 HEAD 源码里找不到这个符号"))

    # ---- 扫全文：出处列之外（散文 / 代码块）里的本仓类路径 ----
    body_problems, quoted = body_root_scan(current_root, pkg_dirs, seen)
    for name, lineno, tok, why in body_problems:
        bad.append((name, "（正文第 %d 行）" % lineno, tok, why))
    for name, lineno, tok, why in quoted:
        print("  [引述] %s:%d —— 判定为刻意引述旧形态（不计入问题）：%s" % (name, lineno, tok))

    # ---- 扫「被拆在拼接边界上的根包名」（上游 R509 那轮的形状）----
    retired = retired_roots(current_root)
    split_problems, split_blind = split_root_scan(current_root, retired)
    for name, tok, why in split_problems:
        bad.append((name, "（拼接边界）", tok, why))
    for name, tok, why in split_blind:
        print("  [量具看不见] %s —— %s：%s" % (name, tok, why))

    for name, concl, tok, why in bad:
        print("  [DIFF] %s —— %s" % (name, why))
        print("      出处串：%s" % tok)
        print("      对应结论：%s" % concl[:70])
    print("共核 %d 个出处 token，UNRESOLVED=%d" % (checked, len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
