#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把上游 HEAD 导出成一份**只读快照目录**，给各道门禁用。

★ 为什么要单独一个文件 ★
三道门禁都要「上游 HEAD 的源码快照」，而这些快照都落在**同一个临时目录**里。
早先三道门禁各写各的目录名，但**前缀相同**（都叫 `aethercode_head_src_…`），
而其中一道自带「清旧快照」的动作 —— 它按**前缀**删目录 ⇒
**把别的门禁正在解、或者正在读的那份也删了**。

★ 实测形态（本轮真踩到了，而且是两回）★
  【第一回】`check_code_blocks.py` 清旧快照时把 `check_upstream_counts.py`
  正在解的 `.tmp` 目录删了个空；解的那边继续往下写，目录被 `os.makedirs`
  重新建起来，于是最后目录里只剩**零星 30 个文件**（2795 个源文件只剩 30 个）。
  ★ 而那个目录**已经存在** ⇒ 下一个门禁认为「快照是现成的」⇒ 直接拿来用。
  ⇒ 后果不是「报错」，是**静默地拿一份残缺的快照去重算上游的数字**：
    所有重算返回 None/0 ⇒ 门禁报出一堆「文章里的数对不上上游」——
    **假的红**，而且红得毫无道理。

  【第二回】**两个会话在同一台机器上同时跑同一道门禁**（本机实测：
    一个 `run_all_gates.py` 与我这边同时跑 `check_code_blocks.py`）⇒
    两边抢同一个快照目录 ⇒ 一边 `rmtree`、另一边正走在目录里 ⇒
    `FileNotFoundError: .../LogViewer.tsx`（**读一半文件没了**）。

⇒ 所以这里定下五条规矩，三道门禁都照这五条走：

① **每道门禁一个自己的前缀**（`prefix` 参数）——
   清旧快照只清**自己前缀下**的目录 ⇒ 不再互相删。
   目录名仍然带 HEAD 的 SHA：上游一提交，缓存就不是旧快照了。

② **快照目录永远只读、永远整体替换**——
   新的快照一律解到**带进程号**的临时目录，解完再**整体改名**落位。
   ⇒ 并发的读者看到的永远是**一份完整快照**，不会读到「解到一半」的样子。
   ⇒ 谁都不会去 `rmtree` 一份**已经完整**的快照。

③ **标记写在快照目录**里面**（`.snapshot-complete`）——
   目录与标记**同时**出现（改名是原子的）⇒
   「目录在、标记不在」= 半截快照 ⇒ 重解，不当真的用。

④ **清旧快照只清「一小时前动过」的目录**——
   上游一提交就多一份快照，但刚建的那份**可能正被别人读着**
   ⇒ 不从并发读者脚下抽地毯。

⑤ **临时目录带进程号** ⇒ 同一道门禁并发跑两次各写各的，互不删。

★ 顺带解决的两件事 ★
  · **体积**：上游跟踪着 218 MB 的 PDF 与 16.9 MB 的 jsonl，
    整包 `git archive` 是 284 MB（实测），解出来把临时盘塞满。
    ⇒ 只导**门禁真的要读**的扩展名，284 MB → 约 30 MB。
  · **死锁**：早先 `Popen(stdout=PIPE)` 边读边解在 Windows 上会挂死
    （管道写满 → git 侧阻塞；tarfile 读到结束标记就停 ⇒ 互相等）。
    ⇒ 统一改成「先 `git archive -o <tar>` 落成文件，再从文件解」。
"""
import os
import shutil
import subprocess
import tarfile
import tempfile
import time

# 快照里的标记文件（**放在目录里面** ⇒ 目录与标记同时出现）
MARKER_NAME = ".snapshot-complete"
# 临时目录的中间标记（带进程号）
TMP_MARK = ".tmp."
# 清旧快照时「多老才算旧」—— 刚动过的那份可能正被别人读着
STALE_SECONDS = 3600


def head_sha(repo):
    """上游 HEAD 的完整 SHA（拿不到就返回空串）。"""
    r = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "").strip()


def is_complete(snapshot_dir):
    """这份快照是不是**解完了**的（有标记）。"""
    return os.path.isfile(os.path.join(snapshot_dir, MARKER_NAME))


# ★ 上游 HEAD 里按「模块 + 文件名」找文件 —— **不依赖包布局** ★
#
# ★ 为什么要有它 ★
# 上游 2026-12-24 那一轮（R509）把整个命名空间搬了家：
# `org.aethercode` → `io.github.maijunsec.aethercode`，9290 处逐字替换，
# 57 个包目录 `git mv` 搬迁。⇒ 任何**写死包目录**的门禁都会在那天**静默地量不到东西**
#   （实测：`check_blog_constants.py` 报「静态工具合计 期望 36 实际 0」
#    —— 门禁是红的，但它报的是「文章里的数对不上上游」，
#    而真因是「**那个文件我找不到**」⇒ 报的是症状，不是病）。
# ⇒ 规则：**钉子只写「模块 + 文件名」**；包布局再变，门禁不必改。
# ⇒ 找不到时**必须报出来**（找不到 ≠ 那个类没有构造点 ⇒ 那是两个不同的结论）。

# 已知的模块名（上游仓里 Java 模块都在 aethercode/ 下面，TS 包在仓根）
_MODULE_HINTS = ("aethercode-core", "aethercode-protocol", "aethercode-sdk",
                  "aethercode-hooks", "aethercode-memory", "aethercode-compact",
                  "aethercode-orchestration", "aethercode-workflows",
                  "aethercode-evals", "aethercode-cli", "aethercode-tools",
                  "aethercode-code", "aethercode-permission", "aethercode-talon",
                  "aethercode-acp", "aethercode-partner-quickjs",
                  "aethercode-examples", "aethercode-sdd", "aethercode-a2a-deepagent-bridge",
                  "aethercode-desktop", "aethercode-tui")


def head_files(repo, ref="HEAD"):
    """上游某个基线（默认 HEAD）的跟踪文件清单（相对仓根，斜杠分隔）。"""
    r = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", ref],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    return (r.stdout or "").split()


def module_of(path):
    """从一条仓内路径里认出模块名（认不出就返回空串）。"""
    for seg in path.split("/"):
        if seg in _MODULE_HINTS:
            return seg
    return ""


def find_head_file(repo, module, basename, ref="HEAD"):
    """在上游某个基线（默认 HEAD）里按「模块 + 文件名」找一条文件，返回**相对仓根**的路径。

    ★ 优先 src/main，其次 src/test ★
    （生产构造点的钉子要在 src/main 里；找不到同名测试文件是常态，
      所以必须先挑 main，否则会拿测试文件冒充生产文件。）

    返回空串 = **没找到** ⇒ 调用方必须把它当成「量不到」报出来，
    不能当成「那个东西不存在」。
    """
    files = head_files(repo, ref)
    hits = [f for f in files
            if f.endswith("/" + basename) and (not module or ("/" + module + "/") in f)]
    if not hits:
        return ""
    main_hits = [f for f in hits if "/src/main/" in f]
    if main_hits:
        hits = main_hits
    else:
        test_hits = [f for f in hits if "/src/test/" in f]
        if test_hits:
            hits = test_hits
    hits.sort()
    return hits[0]


def _git_pathspec(exts):
    """把扩展名列表转成 git pathspec。

    ★ git 的 pathspec 里不含斜杠的通配是按「任意层级的文件名」匹配的 ⇒
      `*.java` 能覆盖 `a/b/c/Some.java`，不必写成 `**/*.java`。
    """
    return ["*%s" % e for e in exts]


def export_head_snapshot(repo, prefix, exts):
    """导出 HEAD 的快照，返回快照目录。

    参数
      repo   上游仓路径
      prefix **本门禁独占**的目录前缀（清旧快照只看自己前缀下的）
      exts   要导出的扩展名元组（只导门禁真的会读的那些）
    """
    sha = head_sha(repo) or "nosha"
    root = tempfile.gettempdir()
    out = os.path.join(root, prefix + sha[:12])

    # ① 已经有**完整**的快照 ⇒ 直接用。
    #    ★ 不碰它 ★ 另一个进程可能正在读它（同一台机器上常有两边同时跑门禁）。
    if os.path.isdir(out) and is_complete(out):
        prune_snapshots(prefix, keep=out)
        return out

    # ② 目录在但**没有标记** ⇒ 只可能是旧版代码留下的半截快照 ⇒ 删掉重建。
    #    （新版不会产生这种目录：解到 tmp 再整体改名，标记跟着一起出现。）
    if os.path.isdir(out):
        shutil.rmtree(out, ignore_errors=True)

    tmp = out + TMP_MARK + str(os.getpid())
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    tarpath = out + ".tar." + str(os.getpid())
    try:
        subprocess.run(["git", "-C", repo, "archive", "--format=tar",
                        "-o", tarpath, "HEAD", "--"] + _git_pathspec(exts),
                       check=True)
        with tarfile.open(tarpath, "r:") as tf:
            for m in tf:
                if not m.isfile() or not m.name.endswith(tuple(exts)):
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
        # ★ 标记写在**目录里面** ⇒ 目录与标记**同时**出现（改名是原子的）
        with open(os.path.join(tmp, MARKER_NAME), "w", encoding="utf-8") as g:
            g.write((sha or "") + "\n")
    finally:
        try:
            os.remove(tarpath)
        except OSError:
            pass

    # ★ 整体改名落位 ⇒ 并发的读者要么看到「没有这份快照」，要么看到「完整的一份」，
    #   **不会**看到解了一半的样子。
    try:
        os.replace(tmp, out)
    except OSError:
        # 另一个进程抢先落位了同一份快照 ⇒ 用它那份（内容一样），把自己那份清掉
        shutil.rmtree(tmp, ignore_errors=True)
        if not is_complete(out):
            raise
    prune_snapshots(prefix, keep=out)
    return out


def prune_snapshots(prefix, keep):
    """删掉**本门禁前缀下**除 `keep` 以外的旧快照。

    ★ 范围只限自己的前缀 ★
      早先这里按 `aethercode_head_src_` 这个前缀删 ⇒ 把别的门禁的快照
      （以及它们**正在解**的 `.tmp`）一起删了 —— 详见本文件开头的「实测形态」。

    ★ 只删「一小时前动过」的 ★
      上游每提交一次就多一份快照（每个约 30 MB），不清理的话几十轮就能堆不少；
      但**刚建的那份可能正被别人读着** ⇒ 刚从别人脚下抽地毯会读出
      `FileNotFoundError`（实测第二回就是这样炸的）⇒ 一小时内动过的一律放过。
    """
    root = tempfile.gettempdir()
    keep_abs = os.path.abspath(keep)
    now = time.time()
    for name in os.listdir(root):
        if not name.startswith(prefix):
            continue
        path = os.path.join(root, name)
        if os.path.abspath(path) == keep_abs:
            continue
        if not os.path.isdir(path):
            continue
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age < STALE_SECONDS:
            continue
        shutil.rmtree(path, ignore_errors=True)


# ───────────────────────── 自检 ─────────────────────────
def selftest():
    """证明这套规矩**真的**挡得住那两种事故（而不是「看着像挡住了」）。

    ★ 为什么要自检 ★
      这套规矩的价值全在「出事的时候它挡住了」——
      而出事是**偶发**的（要另一道门禁同时在跑才会发生）⇒
      等真出事再发现它没挡住，代价是**一轮假的红**。
      ⇒ 所以把它拆成**能主动触发的四件事**，逐条验：

      ① **半截快照不会被当真**：目录在、标记不在 ⇒ `is_complete()` 判否；
      ② **导出器会重解它**（而不是复用那份残缺的）：把标记删掉再导出 ⇒
         导出后标记**又回来了**、且目录里的文件数**变多了**；
      ③ **前缀隔离**：用 A 前缀导出后，B 前缀的「清旧快照」**删不掉** A 的；
      ④ **完整的快照不会被清掉**：自己那份在清旧之后**还在**。
    """
    root = tempfile.gettempdir()
    probe = "aethercode_head_src_selftest_"
    a_dir = os.path.join(root, probe + "a")
    b_dir = os.path.join(root, probe + "b")
    for p in (a_dir, b_dir):
        shutil.rmtree(p, ignore_errors=True)

    ok = True

    # ① 手工造一份「半截快照」（目录在、标记不在）
    os.makedirs(a_dir, exist_ok=True)
    with open(os.path.join(a_dir, "x.java"), "w", encoding="utf-8") as g:
        g.write("class X {}\n")
    if is_complete(a_dir):
        print("  [FAIL] ① 半截快照被判成完整的")
        ok = False
    else:
        print("  [OK  ] ① 目录在、标记不在 ⇒ 判成半截")

    # ② 导出器会重解它（标记回来、文件变多）
    out = export_head_snapshot(REPO_FOR_SELFTEST, probe + "a", (".java",))
    if not is_complete(out):
        print("  [FAIL] ② 重解之后标记仍不在")
        ok = False
    else:
        n = sum(len(fs) for _, _, fs in os.walk(out))
        if n <= 1:
            print("  [FAIL] ② 重解之后文件数仍只有 %d 个（还是那份残缺的）" % n)
            ok = False
        else:
            print("  [OK  ] ② 重解之后标记回来了、文件数 %d 个（> 1）" % n)

    # ③ 前缀隔离：B 的清旧快照删不掉 A 的
    keep_b = b_dir
    os.makedirs(b_dir, exist_ok=True)
    prune_snapshots(probe + "b", keep=keep_b)
    if not os.path.isdir(out):
        print("  [FAIL] ③ B 前缀的清旧快照把 A 的删了")
        ok = False
    else:
        print("  [OK  ] ③ 前缀隔离：B 清旧快照，A 还在")

    # ④ 自己那份不会被自己的清旧删掉
    prune_snapshots(probe + "a", keep=out)
    if not os.path.isdir(out) or not is_complete(out):
        print("  [FAIL] ④ 自己的清旧快照把自己那份删了")
        ok = False
    else:
        print("  [OK  ] ④ 完整的快照清旧之后还在、标记还在")

    shutil.rmtree(a_dir, ignore_errors=True)
    shutil.rmtree(b_dir, ignore_errors=True)
    # ★ 导出器落位的那个目录**带 SHA**，不在上面那两个名字里 ⇒ 也要清 ★
    shutil.rmtree(out, ignore_errors=True)
    print("SELFTEST_OK" if ok else "SELFTEST_FAILED")
    return 0 if ok else 1


# 自检要导一份真的快照 ⇒ 需要上游仓路径
REPO_FOR_SELFTEST = os.environ.get(
    "AETHERCODE_REPO", r"D:\work\workspace\idea\engine\AetherCode")

if __name__ == "__main__":
    import sys
    sys.exit(selftest())

