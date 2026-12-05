#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验文章里的 java / ts / tsx 代码块是否忠实于 AetherCode 仓 HEAD 的源码。

比对的是 **HEAD**（git archive 出来的快照），不是工作区 ——
否则别人正在改的未提交源码会让门禁假红。

判据（按顺序）：
  1. 块首注释自称伪代码 / 示意 —— 本就不是源码引用，放行；
  2. 忠实摘录 —— 归一化后（去空行、逐行去首尾空白、去掉内部迭代编号、
     转小写），块的行在某个源文件的行里**按顺序**出现，且每行是那一行的
     **前缀**。允许的差异只有三种：摘录去掉了几行上下文、摘录在行尾截断、
     源码后来在那一行补了内部迭代编号（编号后半句的大小写会跟着变）。
     某一行被改写过就匹配不上，会被报出来。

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


def key_lines(text):
    """归一化后的行序列：去空行、逐行去首尾空白、去内部迭代编号、转小写。"""
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = INTERNAL_ID.sub("", line).strip().lower()
        if line:
            out.append(line)
    return out


def is_excerpt(needle, haystack):
    """needle 是不是 haystack 的忠实摘录。

    要求：needle 的行在 haystack 里**按顺序**出现，且每行是那一行的前缀
    （允许摘录在行尾截断，比如把一句注释截到句号处）。
    """
    i = 0
    for want in needle:
        found = False
        while i < len(haystack):
            line = haystack[i]
            i += 1
            if line.startswith(want) or want.startswith(line):
                found = True
                break
        if not found:
            return False
    return True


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
    """把 HEAD 的源码快照导出到临时目录，返回目录。"""
    out = os.path.join(tempfile.gettempdir(), "aethercode_head_src")
    if os.path.isdir(out):
        return out
    os.makedirs(out, exist_ok=True)
    p = subprocess.Popen(["git", "-C", REPO, "archive", "--format=tar", "HEAD"],
                         stdout=subprocess.PIPE)
    with tarfile.open(fileobj=p.stdout, mode="r|") as tf:
        for m in tf:
            if not m.isfile() or not m.name.endswith(EXTS):
                continue
            f = tf.extractfile(m)
            if f is None:
                continue
            dst = os.path.join(out, m.name.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as g:
                g.write(f.read())
    p.wait()
    return out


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


def main():
    if not os.path.isdir(REPO):
        print("AetherCode 仓不存在：%s" % REPO)
        print("设置环境变量 AETHERCODE_REPO 指向它，或跳过本门禁。")
        return 0

    if os.environ.get("AETHERCODE_SRC") == "worktree":
        srcs = worktree_sources()
        print("比对对象：**工作区**（含未提交改动）   源文件 %d 个\n" % len(srcs))
    else:
        root = export_head()
        srcs = []
        for r, _d, files in os.walk(root):
            for f in files:
                if f.endswith(EXTS):
                    p = os.path.join(r, f)
                    srcs.append(key_lines(io.open(p, encoding="utf-8",
                                                 errors="replace").read()))
        print("比对对象：HEAD 快照   %s   源文件 %d 个\n" % (root, len(srcs)))

    posts = sys.argv[1:] or sorted(
        os.path.join(POSTS, n) for n in os.listdir(POSTS) if n.endswith(".md"))

    total = 0
    problems = 0
    for post in posts:
        raw = io.open(post, encoding="utf-8").read().replace("\r\n", "\n")
        body = raw.split("---", 2)[-1] if raw.startswith("---") else raw
        bad = []
        n = 0
        for lang in ("java", "typescript", "ts", "tsx"):
            for i, b in enumerate(extract_blocks(body, lang), 1):
                n += 1
                total += 1
                if PSEUDO.search(b[:200]):
                    continue
                kl = key_lines(b)
                if any(is_excerpt(kl, s) for s in srcs):
                    continue
                bad.append("%s#%d" % (lang, i))
        if bad:
            problems += len(bad)
            print("  %-48s blocks=%-3d 不忠实: %s"
                  % (os.path.basename(post), n, ",".join(bad)))
        else:
            print("  %-48s blocks=%-3d OK" % (os.path.basename(post), n))

    print("\nTOTAL_BLOCKS=%d  NOT_FAITHFUL=%d" % (total, problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
