#!/usr/bin/env python3
"""核博客文章里引用的 AetherCode 仓内路径是否真实存在。

规则：
  - TS 包在仓库根（aethercode-tui / aethercode-desktop / ...），
    Java 模块在 aethercode/ 下（aethercode-evals / aethercode-workflows / ...）。
  - 一个路径 token 若「原样」不解析、但「加 aethercode/ 前缀」能解析，
    说明文章漏了前缀 —— 这是要报出来的口径不一致。
  - 两种都不解析的，单独列出来人工判：可能是文章在故意讲一个错的路径。

★ 这道门禁**曾经永远 exit(0)** ★
  它只把报告打出来，从不改退出码 ⇒ 上游 2026-12-24 那一轮（R509）把整个命名空间
  搬了家（org.aethercode → io.github.maijunsec.aethercode，57 个包目录 git mv 搬迁），
  我方十篇文章里 **3 处逐字源码目录路径**因此指向了不存在的目录 ——
  而**门禁全绿** ⇒ 读的人看不出文章已经坏了。
  ⇒ 现在：**UNRESOLVED 与 MISSING_PREFIX 都让门禁红**；
    并且找不到文件时要说清「是路径过期了」，不是「文章里的数对不上」。

★ ★ **「那 3 处」本身是这道门禁自己的口径造成的 —— 这一轮才量出来 ★
  上游那轮量的是「改名前后两棵树上，这道门禁报告里状态从 OK 挪到 UNRESOLVED 的处数」
  ⇒ 报出来 **3 处**（全在评测篇）。
  ⇒ ★ **我方复算：旧命名空间的斜杠形态其实有 5 处**（评测篇 3 ＋ tdd 篇 2）⇒
    ⇒ ★ **那 2 处 tdd 篇的目录路径，从头到尾没被这道门禁采集过** ——
    ★ **真因在 token 正则**：它要求**末段非空**（末段必须是「斜杠 + 至少一个字符」）
    ⇒ ★ **以 `/` 结尾的目录路径根本不是一个 token** ⇒ ★ **「量到的 3 处」是量具的形状，
    不是世界的形状** ⇒ ⇒ ★ **这正是上游那轮的形状**：「一道门禁只认识它被展示过的形状」。
  ⇒ **本轮修法**：① token 允许**结尾一个 `/`**（目录路径也算）·
    ② **通配符路径不再整条跳过**（它有自己的判据：只校验到第一段通配之前的那层目录）。
  ⇒ ★ 修好之后它当场翻出一条**真的坏出处**（tdd 篇漏了 `aethercode/` 前缀）⇒ 已修。
"""
import os
import re
import sys

REPO = r"D:\work\workspace\idea\engine\AetherCode"
POSTS = r"D:\work\workspace\idea\engine\maijun-sec.github.io\_posts"

# 任何以 aethercode 开头的路径 token（带模块名或目录前缀）
# ★ **末段可以是空的**（目录路径以 `/` 结尾）★
#   —— 旧版要求末段非空 ⇒ **以 `/` 结尾的目录路径从来不是一个 token**
#   ⇒ 上游那轮量到的「3 处」是量具的形状，不是世界的形状（详见文件头）。
TOKEN = re.compile(
    r"`((?:aethercode/)?aethercode(?:-[a-z0-9]+)+"
    r"(?:/[A-Za-z0-9_.*\-]+)+/?)`"
)


def resolves(rel: str) -> bool:
    p = os.path.join(REPO, rel.replace("/", os.sep))
    if os.path.exists(p):
        return True
    # 通配符段：只校验到**第一段通配之前的那一层目录**
    # ★ 修一处真 bug：原来直接拿「星号之前那一截」当目录去判
    #   （那一截含文件名的一部分，例如 `.../references/phase-`）⇒ 永远不是目录
    #   ⇒ 永远 False ⇒ **整段是死代码**（主流程原先还整条跳过通配 token）。
    #   ⇒ 现在要截到**最后一个斜杠之前**。
    if "*" in rel:
        pre = rel.split("*")[0]
        head = pre.rsplit("/", 1)[0] if "/" in pre else ""
        if not head:
            return False
        return os.path.isdir(os.path.join(REPO, head.replace("/", os.sep)))
    return False


def classify(tok: str) -> str:
    exact = resolves(tok)
    prefixed = resolves("aethercode/" + tok)
    if exact:
        return "OK"
    if prefixed:
        return "MISSING_PREFIX"
    return "UNRESOLVED"


def exit_code(by_status) -> int:
    """门禁的退出码。

    ★ **UNRESOLVED 与 MISSING_PREFIX 都是文章缺陷** ⇒ 必须红 ★
    （旧版永远返回 0 ⇒ 这道门禁量到的东西没人看）。
    """
    if by_status.get("UNRESOLVED") or by_status.get("MISSING_PREFIX"):
        return 1
    return 0


def selftest() -> int:
    """反向验：路径过期时**必须红**。

    ★ 为什么要有它 ★ 这道门禁坏掉的时候**不会自己报红**（它只打报告）
    ⇒ 「文章里的出处指向了不存在的目录」这件事会一直没人看见。
    ⇒ 自检用夹具证明：**过期路径 ⇒ exit 1**、**好路径 ⇒ exit 0**。
    """
    cases = [
        # (token, 期望状态, 这条在讲什么)
        ("aethercode/aethercode-evals/pom.xml", "OK", "真路径"),
        ("aethercode/aethercode-evals/src/test/java/io/github/maijunsec/aethercode/"
         "evals/benchmarks/BenchmarkReportTest.java", "OK",
         "★ 改名**之后**的路径：上游仓里确实有 ⇒ 绿"),
        ("aethercode/aethercode-evals/src/test/java/org/aethercode/evals/"
         "benchmarks/BenchmarkReportTest.java", "UNRESOLVED",
         "★ 改名**之前**的路径：上游仓里没有这个目录 ⇒ 必须红"
         "（这正是上游 R509 打断的那 3 处）"),
        # ★ 本轮补的：目录路径（末段为空）与通配路径 —— 旧版这两种形状**根本不是 token**
        ("aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/",
         "OK", "★ 目录路径（结尾一个 `/`）：上游仓里确实有这个目录 ⇒ 绿"),
        ("aethercode/aethercode-sdd/src/main/resources/skills/sdd/references/"
         "phase-*.md", "OK",
         "★ 通配路径：只校验到第一段通配之前的那层目录 ⇒ 绿"),
        ("aethercode-sdd/src/main/resources/skills/sdd/references/phase-*.md",
         "MISSING_PREFIX",
         "★ 通配路径漏了 `aethercode/` 前缀 ⇒ 必须报出来"
         "（★ 这条是我方文章里真有的坏出处，本轮量出来的）"),
    ]
    bad = 0
    for tok, want, why in cases:
        got = classify(tok)
        if got != want:
            print("[FAIL] %s 期望 %s 实得 %s（%s）" % (tok[:70], want, got, why))
            bad += 1
    # 退出码：有过期路径 ⇒ 1；只有好路径 ⇒ 0
    if exit_code({"UNRESOLVED": [1]}) != 1:
        print("[FAIL] 有 UNRESOLVED 却没让门禁红")
        bad += 1
    if exit_code({"MISSING_PREFIX": [1]}) != 1:
        print("[FAIL] 有 MISSING_PREFIX 却没让门禁红")
        bad += 1
    if exit_code({"OK": [1, 2, 3]}) != 0:
        print("[FAIL] 全是 OK 却把门禁判成红的")
        bad += 1
    if bad:
        print("SELFTEST_FAIL：%d 项" % bad)
        return 1
    print("SELFTEST_OK：路径过期 ⇒ 门禁会红（改名后的路径 / 改名前的路径 各一条）；"
          "好路径 ⇒ 绿")
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()

    rows = []
    for name in sorted(os.listdir(POSTS)):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(POSTS, name), encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                for m in TOKEN.finditer(line):
                    tok = m.group(1)
                    # ★ 通配符路径**不再整条跳过** ★
                    #   （它有自己的判据：只校验到第一段通配之前的那层目录；
                    #     旧版跳过它 ⇒ 一条漏了前缀的通配路径永远量不到）
                    rows.append((name, lineno, tok, classify(tok)))

    by_status = {}
    for r in rows:
        by_status.setdefault(r[3], []).append(r)

    for st in ("MISSING_PREFIX", "UNRESOLVED", "OK"):
        items = by_status.get(st, [])
        print(f"\n===== {st}  ({len(items)}) =====")
        for name, lineno, tok, _ in items:
            print(f"{name}:{lineno}  {tok}")

    print(f"\n总 token {len(rows)}  OK={len(by_status.get('OK', []))}  "
          f"MISSING_PREFIX={len(by_status.get('MISSING_PREFIX', []))}  "
          f"UNRESOLVED={len(by_status.get('UNRESOLVED', []))}")
    if by_status.get("UNRESOLVED"):
        print("⇒ 有出处指向了上游 HEAD 里不存在的路径 ⇒ **文章要改**"
              "（这次是命名空间搬迁那一类：路径过期了，不是文章说错了）")
    if by_status.get("MISSING_PREFIX"):
        print("⇒ 有出处漏了 aethercode/ 前缀 ⇒ **文章要改**")
    code = exit_code(by_status)
    print("PATH_PROBLEMS=%d" % (len(by_status.get("UNRESOLVED", []))
                                + len(by_status.get("MISSING_PREFIX", []))))
    return code


if __name__ == "__main__":
    sys.exit(main())
