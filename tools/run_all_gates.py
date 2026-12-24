#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑全部门禁，并**说清跑了几道**。

★ 为什么要这个文件 ★
门禁清单以前只存在于我的记忆里 —— 每一轮重新回忆一遍，于是**漏掉过一道**
（`tools/verify_online.py`：线上**每一页**与本地产物逐字一致，页面清单从
`_site` 自动发现 ⇒ 比只比 43 篇文章更宽）。⇒ ★ **清单必须落在仓里、只有一份**，
而且要**能说出「我跑了几道」** —— 少一道不会有人发现，才是最坏的那种漏。

用法：
    python tools/run_all_gates.py            # 只跑本地门禁（快）
    python tools/run_all_gates.py --online   # 再跑线上那道（慢，约十几分钟）
"""
import io
import os
import subprocess
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))

# ★ **这份清单就是唯一一份** —— 新增门禁请加到这里，不要加在别处。
LOCAL_GATES = [
    ("公开面清单", "check_public_surface.py"),
    ("生产可达性闭包", "check_eval_closure.py"),
    ("代码块逐字一致", "check_code_blocks.py"),
    ("出处符号可解析", "check_repo_refs.py"),
    ("缺口清单三态读数", "check_gap_items.py"),
    ("断言可达性", "check_claims_reachable.py"),
    ("断言串标记", "check_claim_markers.py"),
    ("断言规模现算", "check_claim_counts.py"),
    ("出处路径可解析", "check_repo_paths.py"),
    ("博客常量", "check_blog_constants.py"),
    ("数出来的数 / 否定式断言", "check_upstream_counts.py"),
    ("技能样本实测数", "check_skill_sample.py"),
    ("围栏完整", "check_fence_breaks.py"),
    ("盲审（内部编号泄漏）", "blind_review_check.py"),
    ("站点静态校验", "validate_site.py"),
    ("维度计数一致", "check_dimension_counts.py"),
    ("按年折叠接线", "check_sidebar_fold.py"),
    ("构建产物验收", "check_build.py"),
    ("产物关键句 / 分类标签", "check_product.py"),
    # ★ 第四十六轮补进来的：这两道门禁**各自带一个反向自检**（`--selftest`），
    #   而自检原先**不在日常清单里** ⇒ ★ **「没人跑的反向验，红了也没人知道」**
    #   —— 这一形状与上游那轮发现的死针一模一样（他们那边红着十六轮没人察觉）。
    #   ⇒ 自检必须是**日常门禁的一部分**，不是「想起来才跑一次」。
    ("出处符号门禁·反向自检", "check_repo_refs.py", ["--selftest"]),
    ("出处路径门禁·反向自检", "check_repo_paths.py", ["--selftest"]),
    # ★ 第四十七轮补进来的：**文章里那些「上游现在是什么样」的断言**，
    #   逐条对着上游 HEAD 核 —— 这是上游那轮 `check-register-peer-claims.py`
    #   的镜像（他们核的是「对方文章写了什么」，我方核的是「上游现在是什么」）。
    #   ★ 门禁带一个反向自检：每条断言都必须能被改坏的上游文本弄红
    #   （改的是**上游那份文本**，不是断言 —— 断言被改坏，门禁当然会红，那不算证据）。
    ("上游现状断言", "check_upstream_claims.py"),
    ("上游现状断言·反向自检", "check_upstream_claims.py", ["--selftest"]),
]

ONLINE_GATES = [
    ("线上全站逐字一致", "verify_online.py"),
    # ★ 第四十四轮补进来的：这道「线上逐字核验断言」原先**不在清单里** ——
    #   清单里只有「线上每一页与本地产物逐字一致」，没有「文章里那句断言
    #   在线上页面上还成立」这一层 ⇒ 两者要一起进清单，缺一道不会有人发现。
    ("线上断言逐条核验", "verify_online_claims.py"),
]


def run(label, script, args=(), timeout=1800):
    path = os.path.join(HERE, script)
    if not os.path.exists(path):
        return label, script, "MISSING", "脚本不存在", 0.0
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, path] + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        out = (r.stdout or "") + (r.stderr or "")
        code = r.returncode
    except subprocess.TimeoutExpired:
        return label, script, "TIMEOUT", "超时", time.time() - t0
    tail = [ln.strip() for ln in out.strip().split("\n") if ln.strip()]
    detail = " / ".join(tail[-2:]) if tail else "(无输出)"
    return label, script, ("OK" if code == 0 else "FAIL"), detail, time.time() - t0


def main():
    online = "--online" in sys.argv
    groups = [("本地门禁", LOCAL_GATES)]
    if online:
        groups.append(("线上门禁", ONLINE_GATES))

    total = ok = 0
    rows = []
    for gname, gates in groups:
        print("===== %s（%d 道）" % (gname, len(gates)))
        for label, script, *rest in gates:
            label, script, status, detail, dt = run(label, script, args=rest[0] if rest else ())
            total += 1
            if status == "OK":
                ok += 1
            rows.append((gname, label, script, status, detail, dt))
            print("  [%5s] %-24s %-30s %5.1fs" % (status, label, script, dt))
            if status != "OK":
                print("           └ %s" % detail[:300])

    print("\n===== 汇总：跑了 %d 道，绿 %d 道，红 %d 道" % (total, ok, total - ok))
    if total != ok:
        print("红的那几道：")
        for g, label, script, status, detail, dt in rows:
            if status != "OK":
                print("  · [%s] %s（%s）" % (g, label, script))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
