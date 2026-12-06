#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核「本文引用的来源」小节里引用的 AetherCode 仓内出处是否真实存在。

`check_repo_paths.py` 只核**路径**（`aethercode/...` 那种），而且读的是工作区。
本文引用的来源小节里还有另一半：**符号**——类名、方法名、枚举变体、常量。
上半截核不到，下半截就会烂：上游改名 / 删类，文章里的出处就指向一个不存在的东西，
而门禁全绿。

判据：
  - 只看**出处列里写着「AetherCode 仓」的行**（第三方项目那几行不归这道门禁管）。
  - 路径形态（含 `/` 或带文件后缀）→ 核它在上游 **HEAD** 的树里存在；
    `aethercode/xxx` 这种缺前缀的写法按 `check_repo_paths.py` 的口径单独报。
  - 符号形态 → 核标识符在上游 HEAD 的源码里出现过（末段必查；次末段是类名的也查）。
  - 比 **HEAD** 不比工作区：上游有别的会话在并行改代码，比工作区会假红。

上游快照用 `git archive` 导出（限定源码扩展名，否则上游跟踪的 PDF/数据集会把管道灌满）。
"""
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG, "_posts")
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")
EXTS = (".java", ".ts", ".tsx")
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CODE_SPAN = re.compile(r"`([^`]+)`")
PATHISH = re.compile(r"[/\\]|\.(java|ts|tsx|md|yml|yaml|xml|json|py|rs|sh|properties|pom)$")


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
    """HEAD 的源码快照目录（含全部标识符索引）。"""
    sha = head_sha()
    out = os.path.join(tempfile.gettempdir(), "aethercode_head_src_" + (sha[:12] or "nosha"))
    if not os.path.isdir(out):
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
        if not os.path.isdir(out):
            os.replace(tmp, out)
    idents = set()
    for root, dirs, files in os.walk(out):
        for f in files:
            if not f.endswith(EXTS):
                continue
            try:
                with io.open(os.path.join(root, f), "r", encoding="utf-8",
                            errors="replace") as fh:
                    idents.update(IDENT.findall(fh.read()))
            except OSError:
                pass
    return out, idents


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


def main():
    if not os.path.isdir(REPO):
        print("上游仓不存在：%s" % REPO)
        return 2
    snap, idents = head_sources()
    tree = head_tree()
    print("上游 HEAD 快照：%s" % snap)
    print("HEAD 文件数：%d    标识符数：%d" % (len(tree), len(idents)))

    rows = source_rows()
    bad = []
    checked = 0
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
            parts = [p for p in tok.split(".") if p]
            if not parts:
                continue
            last = parts[-1]
            ok = last in idents
            if ok and len(parts) >= 2:
                prev = parts[-2]
                # 全限定名的次末段是包名（aethercode.core.eval），只有类名形态才查
                if prev[:1].isupper() and prev not in idents:
                    ok = False
            if not ok:
                bad.append((name, concl, tok, "上游 HEAD 源码里找不到这个符号"))

    for name, concl, tok, why in bad:
        print("  [DIFF] %s —— %s" % (name, why))
        print("      出处串：%s" % tok)
        print("      对应结论：%s" % concl[:70])
    print("共核 %d 个出处 token，UNRESOLVED=%d" % (checked, len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.exit(main())
