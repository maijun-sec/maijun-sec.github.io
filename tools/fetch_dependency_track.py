#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""取回 Dependency-Track 固定 commit 的源码快照，供代码块门禁比对。

v5 系列的文章会引用 Dependency-Track 的 Java 源码（例如 CEL 的
`policy/cel/compat` 包）。门禁要能验证「文章里的代码块逐字忠实于
源码」，就得有源码可比 —— 而且必须比**固定 commit** 的快照，否则
上游一提交，昨天的门禁结论就作废了。

只取文章会引用的那一小片源码（`policy/` 包与 `PolicyCondition`），
不是整个仓：打包下载是整仓的 tarball，但解压时只落需要的路径。

用法:
    python tools/fetch_dependency_track.py
    python tools/fetch_dependency_track.py --sha <40 位 SHA> --out <目录>
    python tools/fetch_dependency_track.py --print-dir
"""
from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

# v5 系列文章的引用基准。改这个值等于换一版源码快照。
DEFAULT_SHA = "433d2c711209aaf5f78cd7b22abd03102ffdf071"

# 只要这几片源码：CEL 引擎与兼容层、策略条件模型。
KEEP_PREFIXES = (
    "apiserver/src/main/java/org/dependencytrack/policy/",
)
KEEP_EXACT = (
    "apiserver/src/main/java/org/dependencytrack/model/PolicyCondition.java",
)

TARBALL = "https://codeload.github.com/DependencyTrack/dependency-track/tar.gz/%s"

# codeload 直连可用；走代理反而 404（与 api.github.com 同理）。
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def default_out(sha: str) -> str:
    return os.path.join(tempfile.gettempdir(), "dt_src_" + sha[:12])


def keep(name: str) -> bool:
    if not name.endswith(".java"):
        return False
    return name.startswith(KEEP_PREFIXES) or name in KEEP_EXACT


def fetch(sha: str, out: str) -> int:
    marker = os.path.join(out, ".sha")
    if os.path.isdir(out) and os.path.isfile(marker):
        got = io.open(marker, encoding="utf-8").read().strip()
        if got == sha:
            return count(out)
        shutil.rmtree(out, ignore_errors=True)
    tmp = out + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    url = TARBALL % sha
    print("下载 %s" % url)
    with OPENER.open(url, timeout=600) as r:
        with tarfile.open(fileobj=r, mode="r|gz") as tf:
            for m in tf:
                if not m.isfile():
                    continue
                # tarball 里的路径是 <repo>-<sha>/<repo path>
                rel = m.name.split("/", 1)[1] if "/" in m.name else m.name
                if not keep(rel):
                    continue
                dst = os.path.join(tmp, rel.replace("/", os.sep))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                f = tf.extractfile(m)
                if f is None:
                    continue
                with open(dst, "wb") as g:
                    g.write(f.read())
    with io.open(os.path.join(tmp, ".sha"), "w", encoding="utf-8") as g:
        g.write(sha)
    shutil.rmtree(out, ignore_errors=True)
    os.replace(tmp, out)
    return count(out)


def count(out: str) -> int:
    n = 0
    for _r, _d, files in os.walk(out):
        n += sum(1 for f in files if f.endswith(".java"))
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", default=DEFAULT_SHA)
    ap.add_argument("--out", default=None)
    ap.add_argument("--print-dir", action="store_true")
    args = ap.parse_args()
    out = args.out or default_out(args.sha)
    if args.print_dir:
        print(out)
        return 0
    n = fetch(args.sha, out)
    print("源码快照: %s（%d 个 java 文件，commit %s）" % (out, n, args.sha[:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
