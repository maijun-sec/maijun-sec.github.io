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
  - ★ **字符串值形态**（第三十九轮补上）→ 一个带连字符的串（`eval-merge-gate`
    这种 CI 作业名）**不是标识符**：标识符的正则会把连字符当分隔符切碎，
    于是它永远查不到 ⇒ 只能按**字面量**在 HEAD 的文件内容里找。
    ★ 这正是本文 §4.11 讲的同一件事：**「符号」与「字符串值」是两类** ——
    前者按名字核，后者按原样核；只核前者 ⇒ **CI 配置里的那些名字没人管**。
    ⇒ 所以快照里加了 `.yml` / `.yaml`（CI 与配置就在那儿）。
  - 比 **HEAD** 不比工作区：上游有别的会话在并行改代码，比工作区会假红。

上游快照用 `git archive` 导出（限定源码扩展名，否则上游跟踪的 PDF/数据集会把管道灌满）。
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG, "_posts")
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")
# ★ 代码文件（标识符索引从这里来）与**配置文件**（字符串值索引从这里来）是两类。
CODE_EXTS = (".java", ".ts", ".tsx")
CONF_EXTS = (".yml", ".yaml")
EXTS = CODE_EXTS + CONF_EXTS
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
    """HEAD 的源码快照目录（标识符索引 + 字符串值索引）。"""
    sha = head_sha()
    # ★ 目录名带版本号：**快照的内容规则变了**（加了 .yml/.yaml），
    #   而缓存键只有 SHA ⇒ 不换目录名就会拿一份**旧的**快照来用。
    out = os.path.join(tempfile.gettempdir(),
                       "aethercode_head_src_v2_" + (sha[:12] or "nosha"))
    if not os.path.isdir(out):
        tmp = out + ".tmp"
        os.makedirs(tmp, exist_ok=True)
        # ★ 第四十三轮：先落成 tar 文件再解 ——
        #   原来用 `Popen(stdout=PIPE)` 边读边解、读完再 `p.wait()` ——
        #   实测在 Windows 上**挂死**（管道写满时 git 侧阻塞，tarfile 读到
        #   结束标记就停 ⇒ 两边互相等；快照目录停在 `.tmp` 上不动）。
        #   ⇒ 改成 `git archive -o <tar>`，再从文件解（实测 1.7 秒）。
        tarpath = out + ".tar"
        subprocess.run(["git", "-C", REPO, "archive", "--format=tar",
                        "-o", tarpath, "HEAD",
                        "--", "*.java", "*.ts", "*.tsx", "*.yml", "*.yaml"],
                       check=True)
        with tarfile.open(tarpath, "r:") as tf:
            for m in tf:
                if not m.isfile() or not m.name.endswith(EXTS):
                    continue
                f = tf.extractfile(m)
                if f is None:
                    continue
                dst = os.path.join(tmp, m.name.replace("/", os.sep))
                d = os.path.dirname(dst)
                if d and not os.path.isdir(d):
                    os.makedirs(d, exist_ok=True)
                with open(dst, "wb") as g:
                    shutil.copyfileobj(f, g)
        try:
            os.remove(tarpath)
        except OSError:
            pass
        if not os.path.isdir(out):
            os.replace(tmp, out)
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


def main():
    if not os.path.isdir(REPO):
        print("上游仓不存在：%s" % REPO)
        return 2
    snap, idents, blob = head_sources()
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
            # ★ 第三类：**字符串值**。它不是标识符（标识符正则不认连字符），
            #   所以按字面量在 HEAD 的文件内容里找 —— CI 作业名、配置里的键
            #   这些东西只能这样核。判据：**能当标识符就按标识符核，不能就按字面量核**。
            if "." not in tok and not IDENT.fullmatch(tok):
                if tok in blob:
                    continue
                bad.append((name, concl, tok, "上游 HEAD 的文件里找不到这个字符串值"))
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
