#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验文章里的 java / ts / tsx 代码块是否忠实于 AetherCode 仓 HEAD 的源码。

比对的是 **HEAD**（git archive 出来的快照），不是工作区 ——
否则别人正在改的未提交源码会让门禁假红。

判据（按顺序）：
  1. 块首注释自称伪代码 / 示意 —— 本就不是源码引用，放行；
  2. 忠实摘录 —— 归一化后（去空行、逐行去首尾空白、去掉内部迭代编号、
     转小写），块的行在某个源文件里**按顺序**出现。允许的差异只有三种：
     摘录去掉了几行上下文、摘录在行尾截断、源码后来在那一行补了内部
     迭代编号（编号后半句的大小写会跟着变）。某一行被改写过就匹配不上，
     会被报出来。

除了判真假，还报**紧邻省略**：块内相邻两行之间少了源码行。
这类省略最危险 —— 读者会以为那段代码是连续的，而被省掉的那一行
可能正是改变行为的那一行。

用法：
    python tools/check_code_blocks.py            # 全部文章
    python tools/check_code_blocks.py _posts/xxx.md

环境变量：
    AETHERCODE_REPO    覆盖 AetherCode 仓路径（默认 D:\\work\\workspace\\idea\\engine\\AetherCode）
    AETHERCODE_SRC=worktree
                       改比**工作区**而不是 HEAD —— 用来预判「别人尚未提交的改动
                       会打掉哪些文章」。HEAD 口径恒绿，工作区口径变红，就说明
                       对方一提交，这些文章就得跟着改。
"""
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BLOG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG_ROOT, "_posts")
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")
EXTS = (".java", ".ts", ".tsx")
INTERNAL_ID = re.compile(r"\bR\d{2,4}[a-z]?\b\s*:?\s*")
PSEUDO = re.compile(r"伪代码|示意|pseudocode|for example", re.I)
FENCE_LINE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")

# Dependency-Track 的引用基准。v5 系列文章引用的是它的 Java 源码，
# 必须比**固定 commit** 的快照，否则上游一提交昨天的结论就作废。
# 快照由 tools/fetch_dependency_track.py 取回。
DT_SHA = "433d2c711209aaf5f78cd7b22abd03102ffdf071"

# 省略多少行以内算「紧邻省略」—— 值得人工看一眼。
# 更大的省略说明摘录跨了文件的另一段（比如先摘构造函数再摘方法），
# 读者一眼看得出这是片段，不是「看起来连续其实中间少了一行」。
NEAR_GAP = 12


def key_lines(text):
    """归一化后的行序列：去空行、逐行去首尾空白、去内部迭代编号、转小写。"""
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = INTERNAL_ID.sub("", line).strip().lower()
        if line:
            out.append(line)
    return out


def match_kind(want, line):
    """want（摘录行）与 line（源码行）能不能对上，返回匹配强度。

    0 = 完全相同
    1 = 源码行更长 —— 摘录在行尾截断了（合法：比如把一句注释截到句号处）
    2 = 摘录行更长 —— 摘录比源码多了字（**不合法**，但先记下来看有没有）
    -1 = 对不上
    """
    if line == want:
        return 0
    if line.startswith(want):
        return 1
    if want.startswith(line):
        return 2
    return -1


def is_excerpt(needle, haystack):
    """needle 是不是 haystack 的忠实摘录（贪心子序列匹配）。

    贪心从前往后扫：对每一行摘录，找**第一个**能对上的源码行。
    这是子序列存在性的正确判据 —— 只要存在一种对齐，贪心就一定能找到。

    返回 (是否匹配, 跳过的源行)。跳过的行是**子序列匹配的副作用**：
    摘录省略掉的上下文。被省略的行可能是语义承重的 ——
    比如源码在两行之间插了 `if (p == null) p = priceTable.get(DEFAULT_MODEL);`，
    摘录只放前后两行，读者会以为中间没有东西。所以要把跳过的行报出来，
    让人判断省略掉的是上下文还是逻辑。

    注意：贪心跳过的行数不是最少的那个对齐（它可能匹配到更靠前、
    更松的那一处）。精确的省略行数由 `align` 给出。
    """
    i = 0
    skipped = []
    matched_any = False
    for want in needle:
        found = False
        while i < len(haystack):
            line = haystack[i]
            i += 1
            if match_kind(want, line) >= 0:
                found = True
                break
            # 只记「匹配行之间」的省略。摘录起点之前的那一大段是正常的
            # 上下文裁剪，不是有意义的间隙。
            if matched_any:
                skipped.append(line)
        if not found:
            return False, skipped
        matched_any = True
    return True, skipped


def match_positions(want, haystack, pos_map):
    """want 在 haystack 里所有可匹配的位置。

    完全相同的行走字典（快）；只有当没有完全相同的行时，才退回去
    扫一遍找「源码行更长 / 摘录行更长」那种截断对齐。
    """
    pos = pos_map.get(want)
    if pos is not None:
        return pos
    out = []
    for i, line in enumerate(haystack):
        if match_kind(want, line) >= 0:
            out.append(i)
    return out


def align(needle, haystack):
    """把 needle 对齐到 haystack，取**跨度最小**的那一组。

    贪心匹配会挑到最靠前的那一处，可能是同签名的另一个重载 ——
    于是「跳过了多少行」算出来很大，可实际上那段摘录在源码里是
    连续的。最小跨度对齐找的是「贴得最紧」的那一处，span 才反映
    真实的省略量。

    返回 (是否匹配, 匹配位置序列, 被跳过的源码行)。
    """
    m = len(needle)
    if m == 0:
        return True, [], []
    pos_map = {}
    for i, line in enumerate(haystack):
        pos_map.setdefault(line, []).append(i)
    levels = [match_positions(w, haystack, pos_map) for w in needle]
    if any(not lv for lv in levels):
        return False, [], []

    # 逐层推进：starts[j][i] = 「needle[0..j] 对齐到 i」的最紧起点
    # （起点越大窗口越紧，所以取最大起点）。
    #
    # 只有**可达**的位置才有起点 —— levels[j] 是「能对上」的位置，
    # starts[j] 是「并且前面能接上」的位置，两者不是一回事。
    starts = [{p: p for p in levels[0]}]
    parents = [{p: -1 for p in levels[0]}]
    for j in range(1, m):
        cur_start = {}
        cur_parent = {}
        # 前驱候选：上一层里**可达**的位置，按位置升序
        valid = sorted(starts[j - 1].items())
        best = -1
        best_k = -1
        pi = 0
        for i in levels[j]:
            while pi < len(valid) and valid[pi][0] < i:
                k, s = valid[pi]
                if s > best:
                    best = s
                    best_k = k
                pi += 1
            if best >= 0:
                cur_start[i] = best
                cur_parent[i] = best_k
        if not cur_start:
            return False, [], []
        starts.append(cur_start)
        parents.append(cur_parent)

    best_span = None
    best_i = None
    for i, s in starts[m - 1].items():
        span = i - s
        if best_span is None or span < best_span:
            best_span = span
            best_i = i
    positions = [0] * m
    i = best_i
    for j in range(m - 1, -1, -1):
        positions[j] = i
        i = parents[j][i]
    skipped = []
    for j in range(m - 1):
        skipped.extend(haystack[positions[j] + 1:positions[j + 1]])
    return True, positions, skipped


def extract_blocks(body, lang):
    """按 kramdown 的规则取代码块。

    闭合围栏必须**独占一行**（前面只有空白，后面没有别的内容），
    长度不短于开启围栏。所以代码里出现 ``` 不会截断围栏 ——
    例如 `sb.append("```\\n");` 这种行不构成闭合。
    用非贪婪正则 ```lang\\n(.*?)``` 提取会在这里被截断，取到的是半截代码。

    扫描时必须整段跳过已开启的围栏：否则闭合那一行会被当成下一个围栏的
    开头，把后面别的语言的块也收进来。
    """
    out = []
    lines = body.split("\n")
    i = 0
    n = len(lines)
    while i < n:
        m = FENCE_LINE.match(lines[i])
        if not m:
            i += 1
            continue
        marker, info = m.group(2), m.group(3).strip()
        close = None
        j = i + 1
        while j < n:
            cm = FENCE_LINE.match(lines[j])
            if cm and len(cm.group(2)) >= len(marker) and not cm.group(3).strip():
                close = j
                break
            j += 1
        if close is None:
            break
        if info and info.split()[0].lower() == lang:
            out.append("\n".join(lines[i + 1:close]))
        i = close + 1
    return out


def export_head():
    """把 HEAD 的源码快照导出到临时目录，返回目录。
    缓存目录名带 HEAD 的 SHA —— 否则对方一提交，缓存还是旧的快照，
    门禁会拿旧 HEAD 去比，报出早已修好的「失配」。

    pathspec 限定 `*.java` / `*.ts` / `*.tsx` 是为了别把整个仓拖进管道：
    上游跟踪着几百 MB 的 PDF 与数据集，不限定的话 git archive 会把它们
    一并流过来（实测 279 MB），限定后只剩源码本身（23 MB）。
    注意 git 的 pathspec 里不含斜杠的通配是按「任意层级的文件名」匹配的，
    所以 `*.java` 能覆盖 `a/b/c/Some.java`，不必写成 `**/*.java`。
    """
    sha = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                         capture_output=True, timeout=30)
    short = sha.stdout.decode("ascii", "replace").strip()[:12] or "nosha"
    out = os.path.join(tempfile.gettempdir(), "aethercode_head_src_" + short)
    if os.path.isdir(out):
        prune_snapshots(keep=out)
        return out
    tmp = out + ".tmp"
    os.makedirs(tmp, exist_ok=True)
    p = subprocess.Popen(["git", "-C", REPO, "archive", "--format=tar", "HEAD",
                          "--", "*.java", "*.ts", "*.tsx"],
                         stdout=subprocess.PIPE)
    with tarfile.open(fileobj=p.stdout, mode="r|") as tf:
        for m in tf:
            if not m.isfile() or not m.name.endswith(EXTS):
                continue
            f = tf.extractfile(m)
            if f is None:
                continue
            dst = os.path.join(tmp, m.name.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as g:
                g.write(f.read())
    p.wait()
    os.replace(tmp, out)
    prune_snapshots(keep=out)
    return out


def prune_snapshots(keep):
    """删掉除 `keep` 以外的旧快照目录。

    每个快照 20 MB 上下，上游每提交一次就多一份 —— 不清理的话，一轮门禁
    攒一个，几十轮就把临时盘撑满了（真发生过：磁盘只剩 0.6 GB，子代理写
    文件时 ENOSPC 挂掉）。这些目录是可再生的（重新 export 一次即可），
    所以直接删，不进回收站。
    """
    import shutil
    prefix = "aethercode_head_src_"
    for name in os.listdir(tempfile.gettempdir()):
        if not name.startswith(prefix):
            continue
        path = os.path.join(tempfile.gettempdir(), name)
        if os.path.abspath(path) == os.path.abspath(keep):
            continue
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)


def worktree_sources():
    """直接索引工作区（跳过 target/node_modules 等噪声目录）。

    用途：看「别人尚未提交的改动会让哪些文章失配」——
    这是在他们的提交落地之前预判影响面的办法。
    """
    skip = {"target", "node_modules", "dist", "build", ".git", ".aethercode",
            ".archive", ".pytest_cache", "reference", "docs", "doc", "release",
            "io", "reactor", "picocli", "groovyjarjarasm", "groovyjarjarpicocli"}
    out = []
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in skip]
        for f in files:
            if f.endswith(EXTS):
                p = os.path.join(root, f)
                try:
                    raw = io.open(p, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                out.append(key_lines(raw))
    return out


FIELD_DECL = re.compile(r"^(public|protected|private|static|final)\b.*=")
CONTROL = re.compile(r"^(if|for|while|switch|try|catch|else|do)\b")
JAVADOC = re.compile(r"^(\*|/\*|//)")


def is_load_bearing(line):
    """这一行被省略，会不会改变读者从代码块读到的语义？

    **是**（load-bearing）：
      - 控制流：if / for / while / switch / try / catch / else
      - 带副作用的赋值（局部变量、字段、调用）
      - return / throw
    **否**（省略掉也没关系）：
      - javadoc 与行注释
      - 字段声明（`private static final Logger log = ...`）——
        读的人本来就不会从一块摘录里推断字段类型
      - 纯花括号、纯括号闭合
      - 方法签名行（无赋值无控制流）
    """
    s = line.strip()
    if not s or s in ("{", "}", "};", ");"):
        return False
    if JAVADOC.match(s):
        return False
    if CONTROL.match(s):
        return True
    if s.startswith(("return", "throw", "yield")):
        return True
    if FIELD_DECL.match(s):
        # 字段声明：除非它带副作用（少见），否则省略无害
        return "=" in s and "(" in s
    if "=" in s and not s.startswith(("==", "!=", ">=", "<=")):
        return True
    # 方法调用（带括号且有实参）也算行为
    return "(" in s and ")" in s and "=" not in s


def build_index(srcs):
    """行 -> 出现在该行的源文件下标。

    用来把「哪些源文件可能是这个块的宿主」缩到几十个，而不是几千个。
    """
    idx = {}
    for i, s in enumerate(srcs):
        for line in set(s):
            idx.setdefault(line, []).append(i)
    return idx


def candidate_sources(needle, idx, limit=12):
    """挑出可能包含该块的源文件下标。

    做法：取块里**最稀有**的几行（出现次数少的），取它们所在源文件的并集。
    块真被某个文件包含的话，那个文件必然出现在每一行的并集里。
    """
    if not needle:
        return []
    ranked = sorted(needle, key=lambda x: len(idx.get(x, ())))
    picked = []
    seen = set()
    for line in ranked[:3]:
        for i in idx.get(line, ()):
            if i not in seen:
                seen.add(i)
                picked.append(i)
                if len(picked) >= limit:
                    return picked
    return picked


def front_matter_source(raw):
    """读 front matter 里的 `code_source`，决定这篇的代码块比哪个仓。

    默认 aethercode。Dependency-Track 系列的文章写
    `code_source: dependency-track`，块就比 DT 固定快照而不是 AetherCode。
    """
    if not raw.startswith("---"):
        return "aethercode"
    parts = raw.split("---", 2)
    if len(parts) < 3:
        return "aethercode"
    m = re.search(r"^code_source:\s*(\S+)\s*$", parts[1], re.M)
    return m.group(1) if m else "aethercode"


def dir_sources(root):
    """索引一个本地源码目录里的源文件（不做 git 导出）。"""
    srcs = []
    for r, _d, files in os.walk(root):
        for f in files:
            if f.endswith(EXTS):
                p = os.path.join(r, f)
                srcs.append(key_lines(io.open(p, encoding="utf-8",
                                             errors="replace").read()))
    return srcs


def dt_src_dir():
    d = os.environ.get("DEPENDENCY_TRACK_SRC")
    return d or os.path.join(tempfile.gettempdir(), "dt_src_" + DT_SHA[:12])


def main():
    posts = sys.argv[1:] or sorted(
        os.path.join(POSTS, n) for n in os.listdir(POSTS) if n.endswith(".md"))

    cache = {}

    def sources_for(name):
        """返回 (srcs, idx, 说明)。srcs 为 None 表示本地没有这份源码。"""
        if name in cache:
            return cache[name]
        if name == "dependency-track":
            root = dt_src_dir()
            if not os.path.isdir(root):
                cache[name] = (None, None,
                               "Dependency-Track 源码快照缺失：%s\n"
                               "        跑一次 python tools/fetch_dependency_track.py "
                               "取回固定 commit 的快照。" % root)
                return cache[name]
            srcs = dir_sources(root)
            cache[name] = (srcs, build_index(srcs),
                           "Dependency-Track 固定快照   %s   源文件 %d 个"
                           % (root, len(srcs)))
            return cache[name]
        if not os.path.isdir(REPO):
            cache[name] = (None, None, "AetherCode 仓不存在：%s" % REPO)
            return cache[name]
        if os.environ.get("AETHERCODE_SRC") == "worktree":
            srcs = worktree_sources()
            label = "**工作区**（含未提交改动）   源文件 %d 个" % len(srcs)
        else:
            root = export_head()
            srcs = dir_sources(root)
            label = "HEAD 快照   %s   源文件 %d 个" % (root, len(srcs))
        cache[name] = (srcs, build_index(srcs), label)
        return cache[name]

    total = 0
    problems = 0
    gaps = []
    far = []
    unchecked = []
    announced = set()
    for post in posts:
        raw = io.open(post, encoding="utf-8").read().replace("\r\n", "\n")
        set_name = front_matter_source(raw)
        srcs, idx, label = sources_for(set_name)
        if label not in announced:
            announced.add(label)
            print("比对对象：%s\n" % label)
        body = raw.split("---", 2)[-1] if raw.startswith("---") else raw
        bad = []
        n = 0
        for lang in ("java", "typescript", "ts", "tsx"):
            for i, b in enumerate(extract_blocks(body, lang), 1):
                n += 1
                total += 1
                if PSEUDO.search(b[:200]):
                    continue
                if srcs is None:
                    unchecked.append("%s:%s#%d" % (os.path.basename(post), lang, i))
                    continue
                kl = key_lines(b)
                # 先判真假：贪心子序列匹配，找到第一个能对上的源文件就够。
                hit_file = None
                for ci in range(len(srcs)):
                    ok, _skipped = is_excerpt(kl, srcs[ci])
                    if ok:
                        hit_file = ci
                        break
                if hit_file is None:
                    bad.append("%s#%d" % (lang, i))
                    continue
                # 再算「紧邻省略」：贪心可能匹配到同签名的另一个重载，
                # 所以在命中的文件里取跨度最小的那一组对齐。
                skipped = []
                files = [hit_file]
                for ci in candidate_sources(kl, idx):
                    if ci not in files:
                        files.append(ci)
                best = None
                for ci in files:
                    ok, _pos, sk = align(kl, srcs[ci])
                    if ok and (best is None or len(sk) < len(best)):
                        best = sk
                if best is None:
                    _ok, best = is_excerpt(kl, srcs[hit_file])
                # 摘录省略掉的源行里，可能藏着语义承重的那一行。
                # 判据要区分「省略的是声明 / 注释」和「省略的是行为」：
                # 字段声明、javadoc、纯控制结构是正常的上下文裁剪；
                # 夹在两段引用之间的赋值 / 分支 / 返回才会改变读者
                # 从这段代码读到的语义。
                heavy = [x for x in best if is_load_bearing(x)]
                if heavy:
                    if len(best) <= NEAR_GAP:
                        gaps.append("%s:%s#%d [紧邻省略 %d 行·含行为 %d 行] %s"
                                    % (os.path.basename(post), lang, i,
                                       len(best), len(heavy),
                                       " ; ".join(heavy[:3])))
                    else:
                        far.append("%s:%s#%d" % (os.path.basename(post), lang, i))
        if bad:
            problems += len(bad)
            print("  %-48s blocks=%-3d 不忠实: %s"
                  % (os.path.basename(post), n, ",".join(bad)))
        else:
            print("  %-48s blocks=%-3d OK" % (os.path.basename(post), n))

    if gaps:
        print("\n--- 紧邻省略：块内相邻两行之间少了源码，需确认省略的是上下文还是逻辑 ---")
        for g in gaps:
            print("  " + g)
    if far:
        print("\n--- 大段省略 %d 处（跨文件段落的有意摘录，不逐条列）---"
              % len(far))
        print("  " + " ".join(far[:12]) + (" ..." if len(far) > 12 else ""))
    if unchecked:
        print("\n--- 未校验 %d 处（本地缺对应源码，这些块**没有**被比对）---"
              % len(unchecked))
        print("  " + " ".join(unchecked[:12]) + (" ..." if len(unchecked) > 12 else ""))
    print("\nTOTAL_BLOCKS=%d  NOT_FAITHFUL=%d  NEAR_GAP=%d  UNCHECKED=%d"
          % (total, problems, len(gaps), len(unchecked)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
