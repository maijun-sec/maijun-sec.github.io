#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核我逐字引用的上游「公开面 token」还在不在。

★ 这道门禁补的是 `check_repo_refs.py` 补不了的那一类 ★
`check_repo_refs.py` 核的是**标识符**（类名 / 方法名）—— 那些是源码里的**名字**。
但文章里还逐字引用了一类**字符串值**：快照键名（`subTasksStarted`）、RPC 名
（`eval/compare`）、退出码（`EXIT_HARNESS_ABSENT`）、报告字段名（`notApplicableMetrics`）、
CLI 选项（`--harness-root`）。

★ 为什么这一类特别危险 ★
一个键从 "subTasksStarted" 改成 "subTaskCount"，**文章照样编译、门禁之外的一切照样跑得
过去**，只是那行引用变成了「上游已经不存在的写法」。两轮里撞上两次（`MetricsCollector`
把三个快照键提成常量、`Cli.listKnownEvals()` 从空桩变成真身）。

判据（两道）：

  ① **字符串级存在**：每个 token 必须在上游 HEAD 的源码里**原样出现**。
     （读**已提交的 HEAD**，不读工作区——上游并发推进，工作区是中间态。）

  ② **公开面清单覆盖**：上游若已把 `public-surface.json` 提交（R420c 在做这件事），
     那么我的每个 token 还必须在**那份清单**里——那份清单是「下游文档可以 diff 的那份
     事实源」。清单里没有我引用的名字 ⇒ 要么上游漏登记了，要么我已经引了一个不该引的
     名字；两种都要说出来。

  ★ 清单还没提交时，② 打印一条 INFO 而不是静默跳过——「这道检查现在没在跑」必须看得见。

另外维护一份「上游已知缺口」表（`tools/public_surface_known_gaps.txt`）：清单还没覆盖、
但**我确实引用**、且**已转给上游**的 token。★ 这张表**双向防腐烂**：表里每一条都必须在
清单里**确实还没有**——上游一旦补上了，这条就变成过期条目，门禁会报出来让我删。
★ **表里两种行，门禁分得开**：(A) 等上游补 ⇒ 报 [GAP ]；(B) **上游已裁定不进清单**
  ⇒ 报 [OUT ]，是**长期行、不是待办**。★ (B) 的行**不能删** —— 删了 token 清单就
  不再盯这个字符串在源码里还在 ⇒ **撤掉一行不是清待办，是关一盏灯**。
★ **每条必须占一行**（续行会被当成另一条 ⇒ 凭空条目），且每条都必须在 token 清单里
  ⇒ 门禁报 [PHANTOM]。
★ **第二十三轮**：上游 R420f（`876a6709`）把清单从 7 类扩出**工具名 / RPC 别名 /
报告字段名 / Harbor 退出码**四类 ⇒ 我那 21 条缺口全被覆盖。
★ **后续**：R420g 把「报告与 run 元数据字段名」拆成**报告字段名**（人选 ⇒ 单向核）与
**run 元数据键**（闭合集、只写在一处 ⇒ 双向核）两类；R420i 又加了**检查种类**一类
⇒ **类别数一轮之间就会变 ⇒ 这份门禁与文章都不写总数，只点名类别。**
★ **第二十四轮**：上游裁定会话侧的两个压缩保真探针**不在范围内** ⇒ 它们**回到** token
清单里（散文与计数表里的引用没人核 = 一盏被关掉的灯），但对应的缺口表两行标成
(B)「已裁定」⇒ 长期行，门禁不再把它们当待办。
"""
import io
import json
import os
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")
TOKENS = os.path.join(BLOG, "tools", "blog_surface_tokens.txt")
GAPS = os.path.join(BLOG, "tools", "public_surface_known_gaps.txt")
MANIFEST = "public-surface.json"


def read_lines(path):
    out = []
    if not os.path.exists(path):
        return out
    for ln in io.open(path, encoding="utf-8").read().splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        out.append(s)
    return out


def head_has(tokens):
    """上游 HEAD 的源码里，这些 token 有没有原样出现。"""
    if not tokens:
        return set()
    args = ["git", "-C", REPO, "grep", "-F", "-o", "-I"]
    for t in tokens:
        args += ["-e", t]
    args += ["HEAD", "--", "*.java", "*.ts", "*.tsx", "*.md", "*.json"]
    p = subprocess.run(args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    if p.returncode not in (0, 1):
        print("[FAIL] git grep 失败: %s" % (p.stderr or "").strip()[:200])
        return None
    found = set()
    for ln in (p.stdout or "").splitlines():
        # 输出形如  HEAD:path:line:matched-part
        idx = ln.rfind(":")
        if idx > 0:
            found.add(ln[idx + 1:])
    return found


def head_manifest():
    """上游 HEAD 里的 public-surface.json（没有就返回 None）。"""
    p = subprocess.run(["git", "-C", REPO, "show", "HEAD:" + MANIFEST],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout)
    except ValueError:
        print("[FAIL] 上游的 %s 不是合法 JSON" % MANIFEST)
        return None


def manifest_strings(doc):
    """清单里所有的字符串（键与值），递归。"""
    out = set()

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                out.add(k)
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            out.add(node)

    walk(doc.get("categories", {}))
    return out


tokens = read_lines(TOKENS)
if not tokens:
    print("[FAIL] token 清单是空的: %s" % TOKENS)
    sys.exit(1)

gaps = read_lines(GAPS)
gap_reason = {}
for g in gaps:
    # ★ 一行一条：`token —— 理由`。**续行会被当成另一条**（它的第一个词被当 token）
    #   ⇒ 表里会多出凭空的条目。下面的 [PHANTOM] 检查就是盯这件事的。
    left, _, right = g.partition("——")
    parts = left.split()
    gap_reason[parts[0] if parts else left] = right.strip()
gap_tokens = set(gap_reason)

fail = 0

# ① 字符串级存在
found = head_has(tokens)
if found is None:
    sys.exit(1)
missing = [t for t in tokens if t not in found]
print("== ① 字符串级存在（上游 HEAD 源码里原样出现）==")
for t in tokens:
    ok = t in found
    if not ok:
        fail += 1
    print("  [%s] %s" % ("OK  " if ok else "MISS", t))

# ② 公开面清单覆盖
doc = head_manifest()
if doc is None:
    print("\n== ② 公开面清单覆盖 ==\n"
          "  [INFO] 上游 HEAD 里还没有 %s —— 这道检查**现在没在跑**（他们在做 R420c）\n"
          "         ⇒ 清单提交后，这道门禁会自动开始咬人。" % MANIFEST)
    mset = None
else:
    mset = manifest_strings(doc)
    print("\n== ② 公开面清单覆盖（上游已提交 %s）==" % MANIFEST)
    uncovered = []
    for t in tokens:
        if t in mset:
            print("  [OK  ] %s" % t)
        elif t in gap_tokens:
            # ★ 两种行要分开报：(A) 等上游补 vs (B) 上游已裁定不补。
            #   上游的原话是「别让它们永远挂在『等他们补』那个桶里」—— 一个
            #   **已经回答的问题**不该留在待办里；但**行要留着**，因为 token 清单
            #   还得盯着这个字符串在源码里还在 ⇒ 撤掉行不是清待办，是关一盏灯。
            if "已裁定" in gap_reason.get(t, ""):
                print("  [OUT ] %s  （上游已裁定不在公开面清单里 ⇒ 长期行，不是待办）" % t)
            else:
                print("  [GAP ] %s  （上游清单未覆盖，已转给上游；上游补上后本条要删）" % t)
        else:
            uncovered.append(t)
            fail += 1
            print("  [MISS] %s  （我引用了它，但它不在上游的公开面清单里）" % t)
    if uncovered:
        print("  ⇒ %d 个 token 我在引用、上游清单里没有。" % len(uncovered))

    # ★ 已知缺口表**双向防腐烂**：表里每一条都必须在清单里确实还没有
    stale = [g for g in gap_tokens if g in mset]
    if stale:
        fail += 1
        print("\n  [STALE] 已知缺口表里这 %d 条上游已经补上了，表要更新：" % len(stale))
        for s in stale:
            print("           %s" % s)

    # ★ 缺口表里的每一条都必须在 **token 清单**里 —— 否则它是**凭空条目**。
    #   最常见的成因：一条写成了多行（续行被当成另一条，它的第一个词成了 token）。
    phantom = sorted(g for g in gap_tokens if g not in tokens)
    if phantom:
        fail += 1
        print("\n  [PHANTOM] 已知缺口表里这 %d 条不在 token 清单里 ⇒ 凭空条目："
              % len(phantom))
        for p in phantom:
            print("           %s" % p)
        print("           ⇒ 常见成因：一条写成了多行（续行会被当成另一条）。每条必须占一行。")

print("\nPUBLIC_SURFACE_PROBLEMS=%d" % fail)
sys.exit(1 if fail else 0)
