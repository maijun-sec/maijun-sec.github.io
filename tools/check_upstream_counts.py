#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核文章里那些**从上游源码数出来的数**，与 AetherCode 仓 HEAD 对齐。

为什么要有这道门禁
------------------
`check_blog_constants.py` 核的是**上游常量**（`MAX_RECALL = 5` 这种）。
但文章里还有另一类数：它们不是某个常量，而是**数出来**的 ——
「36 个静态工具」「11 次 `setPrice`」「46 个 Java 文件」「31 个计数器」。
这类数最容易悄悄过期：上游加一个工具、改一次价格表，文章里的数就过期了，
而**没有任何门禁会红** —— 因为它们既不是常量，也不进任何清单。

★ 这道门禁的关键设计：**期望值不在本仓**。
门禁从**文章正文**里把那个数抽出来，再去上游 HEAD **重算**一遍，两者对拍。
⇒ 数字只有一份（在文章里），真值取「上游源码认的那份」。
⇒ 上游一变，门禁立刻红，文章必须跟着改。

另一半是**否定式断言**（「X 没有生产调用方」「X 只剩测试在用」）。
这类结论最容易**假阴性**（grep 没找到 ≠ 真没有），所以门禁：
  ① **先剥注释**（javadoc 里提到某个类不算调用）；
  ② 只认**贴着符号的调用**（`new X(` / `X.foo(`），
     不认「同一行里出现过 X 就算调用」—— 那会把 `X h = registry.get(...)`
     这种**拿 X 当类型**的写法误判成调用；
  ③ 检查**句级限定词**：如果某个符号在测试里确实有人调，
     那么文章说它「没有调用方」的那一句**必须限定在生产路径上**，
     否则「没有任何调用方」就是一句**说得太绝对**的话。

用法
----
    python tools/check_upstream_counts.py
    python tools/check_upstream_counts.py --selftest     # 反向验：改坏一个数必须红

环境变量
--------
    AETHERCODE_REPO    覆盖 AetherCode 仓路径
"""
import io
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import head_snapshot

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BLOG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(BLOG_ROOT, "_posts")
REPO = os.environ.get("AETHERCODE_REPO",
                       r"D:\work\workspace\idea\engine\AetherCode")
# ★ 两个界面包的前缀 ★ 「用户点得到」要判的是**第四层**：那个界面组件有没有被
#   别的**生产界面** import。两个界面各画各的 ⇒ 只扫桌面端会漏掉 TUI 那一侧。
TS_ROOTS = ("aethercode-desktop/src/", "aethercode-tui/src/")
# ★ 这道门禁**独占**的快照目录前缀 ★（详见 tools/head_snapshot.py）
SNAP_PREFIX = "aethercode_head_src_uc_"
# ★ 快照只导**这道门禁真的会读**的扩展名 ★
#   .java / .ts / .tsx  —— 源码本体与「谁 import 谁」
#   .json               —— public-surface.json（RPC 面清单）、evals/catalog.json
#   .xml                —— pom.xml（quickjs 挂载点的次数）
#   .py                 —— scripts/check-desktop-rpc-surface.py（桌面端 RPC 分节）
#   ⇒ 上游跟踪着 218 MB 的 PDF 与 16.9 MB 的 jsonl，整包导会把临时盘塞满；
#     限定后约 30 MB。
SNAP_EXTS = (".java", ".ts", ".tsx", ".json", ".xml", ".py")

# ───────────────────────── 中文数字 ─────────────────────────
CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
CN_RE = "|".join(sorted(CN_NUM, key=len, reverse=True))
# 一个「数」：阿拉伯数字（含千分位）或中文数字。
# ★ 中文数字的两个边界**都不能**用 `\w` —— 中文汉字本身就是 \w：
#   「出现在三处」里「三」前面是「在」（左边界被挡），
#   「一共七档」里「七」后面是「档」（右边界被挡）⇒ 两头都要用「非拉丁、非数字」。
NUM_RE = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?![\w])"
                    r"|(?<![0-9A-Za-z])(" + CN_RE + r")(?![0-9A-Za-z])")


def num_value(tok):
    if tok[0].isdigit():
        return float(tok.replace(",", ""))
    return CN_NUM.get(tok)


def strip_comments(src):
    """剥掉行注释与块注释（保留字符串字面量里的内容）。"""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == '"' or c == "'":
            q = c
            out.append(c)
            i += 1
            while i < n:
                out.append(src[i])
                if src[i] == "\\":
                    if i + 1 < n:
                        out.append(src[i + 1])
                        i += 2
                        continue
                elif src[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


# ───────────────────────── 上游快照 ─────────────────────────
class Snapshot(object):
    def __init__(self, files):
        self.files = files
        self.main = {k: v for k, v in files.items()
                     if "/src/main/" in k and k.endswith((".java", ".ts", ".tsx"))}
        self.stripped_main = {k: strip_comments(v) for k, v in self.main.items()}
        self.stripped_all = {k: strip_comments(v) for k, v in files.items()
                             if k.endswith((".java", ".ts", ".tsx"))}

    def main_java(self, suffix):
        for k, v in self.main.items():
            if k.endswith(suffix):
                return v
        return ""


def load_snapshot():
    """把上游 HEAD 导成一份源码快照，返回 (SHA, Snapshot)。

    ★ 导出交给 `tools/head_snapshot.py` ★
      这道门禁要重算的是「文章里的数 vs 上游 HEAD 的数」⇒ 快照**必须完整**：
      缺一个文件，那个数就重算不出来（返回 None），而门禁会把 None 当成
      「上游重算失败」报 MISS —— 于是**残缺的快照会伪装成一堆文章失配**。
      ⇒ 早先真的踩到过：另两道门禁的「清旧快照」按前缀删目录，
        把这道门禁**正在解**的快照删了个空（2795 个源文件只剩 30 个），
        而目录**已经存在** ⇒ 下一个门禁直接拿来用。
        现在三道门禁各用各的前缀，且解完写标记 ⇒ 半截快照会被重解。
    """
    sha = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                         capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout.strip()
    out = head_snapshot.export_head_snapshot(REPO, SNAP_PREFIX, SNAP_EXTS)
    files = {}
    for root, dirs, fs in os.walk(out):
        for f in fs:
            # ★ 跳过点文件 ★ 快照目录里有一个 `.snapshot-complete` 标记文件
            #   （完整性标记）—— 它不是上游的源码，不能进文件表。
            if f.startswith("."):
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, out).replace(os.sep, "/")
            try:
                files[rel] = io.open(p, "r", encoding="utf-8",
                                     errors="replace").read()
            except OSError:
                pass
    return sha, Snapshot(files)


def sum_or_none(*vals):
    """有一项算不出来（None）就整体返回 None，否则求和。

    ★ 为什么要有这个 ★
      重算器在「上游找不到那个东西」时返回 None（**算不出来**），
      而 `None + None` 在 Python 里直接抛 `TypeError` ⇒ 整道门禁**崩掉**，
      崩在第几道断言上取决于快照的完整度 ⇒ 报出来的信息完全没用。
      ⇒ 现在：算不出来 ⇒ 报 `[MISS] 上游重算失败`（**红，但说清是「算不出来」**），
        而不是崩。★ 门禁崩掉比门禁红更坏 —— 崩了就没有别的读数可看。
    """
    if any(v is None for v in vals):
        return None
    return sum(vals)


# ───────────────────────── 上游重算器 ─────────────────────────
def up_tool_pool(S, suffix, method_re):
    src = strip_comments(S.main_java(suffix))
    m = re.search(method_re, src)
    if not m:
        return None
    i = src.find("List.of(", m.end())
    if i < 0:
        return None
    j = i + len("List.of(")
    depth, in_str = 1, None
    while j < len(src):
        ch = src[j]
        if in_str:
            if ch == in_str:
                in_str = None
        elif ch in "\"'":
            in_str = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    body = src[i + len("List.of("):j]
    depth, in_str, parts, cur = 0, None, [], []
    for ch in body:
        if in_str:
            cur.append(ch)
            if ch == in_str:
                in_str = None
            continue
        if ch in "\"'":
            in_str = ch
            cur.append(ch)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return len([p for p in parts if p.strip()])


def up_quickjs_java(S):
    return len([k for k in S.files
                if "/aethercode-partner-quickjs/src/main/" in k
                and k.endswith(".java")])


def up_quickjs_pkg_info(S):
    return len([k for k in S.files
                if "/aethercode-partner-quickjs/src/main/" in k
                and k.endswith("package-info.java")])


def up_quickjs_pom_mentions(S):
    n = 0
    for k, v in S.files.items():
        if k.endswith("pom.xml"):
            n += len(re.findall(r"aethercode-partner-quickjs", v))
    return n


def up_metrics_counters(S):
    src = S.main_java("/MetricsCollector.java")
    fields = re.findall(r"AtomicLong\s+(\w+)\s*=\s*new\s+AtomicLong", src)
    return len([f for f in fields if not f.startswith("_")])


def up_metrics_subset(S, pattern):
    src = S.main_java("/MetricsCollector.java")
    fields = re.findall(r"AtomicLong\s+(\w+)\s*=\s*new\s+AtomicLong", src)
    return len([f for f in fields if re.search(pattern, f, re.I)])


def up_metrics_groups(S):
    """按上游**自己写的批次标记**（R718 / R419q / R420r …）给计数器分组。

    ★ 为什么按上游的标记分组，而不是自己写正则白名单：
      上游每加一个计数器，**必须**在它上面写一段说明，
      而那段说明里的第一个 `R\\d+` 就是它的批次归属
      （`R718-L1` 归 `R718`，`R420r (B23)` 归 `R420r`）。
      ⇒ 用上游自己的标记分组，**上游加计数器时这道门禁会自动红**；
      用自己写的正则白名单 ⇒ 上游改个名字就漏
      （第四十四轮实测：正则 `l1|l2|l3|l4|l5|compact|anchor`
        算不出记忆侧那三个 `memoryXxx`，文章因此写成了 12）。

    返回 {标记: [字段名…]}；**没有**批次标记的字段归在 `_unmarked`
    （上游只在每个分组的**第一个**字段上写注释，后面几个同组字段靠继承）。
    """
    src = S.main_java("/MetricsCollector.java")
    groups = {}
    buf = []
    for ln in src.splitlines():
        s = ln.strip()
        m = re.search(r"AtomicLong\s+(\w+)\s*=\s*new\s+AtomicLong", s)
        if m:
            gm = re.search(r"\b(R\d+[a-z]?)\b", "\n".join(buf))
            key = gm.group(1) if gm else "_unmarked"
            groups.setdefault(key, []).append(m.group(1))
            buf = []
            continue
        if s == "":
            continue          # ★ 空行**不**打断注释缓冲
        if s.startswith("/*") or s.startswith("//"):
            buf.append(s)
            continue
        if buf and (s.startswith("*") or s.endswith("*/")):
            buf.append(s)
            continue
        buf = []              # 其它代码行 ⇒ 打断
    return groups


def up_metrics_group(S, marker):
    """某一批次标记下的计数器个数。"""
    return len(up_metrics_groups(S).get(marker, []))


def up_metrics_unmarked(S):
    """没有批次标记的计数器个数（turn 层 + token 层）。"""
    return len(up_metrics_groups(S).get("_unmarked", []))


def up_metrics_fields(S):
    """上游 `MetricsCollector` 里的全部计数器字段名（按出现顺序）。"""
    src = S.main_java("/MetricsCollector.java")
    return re.findall(r"AtomicLong\s+(\w+)\s*=\s*new\s+AtomicLong", src)


def up_ts_importers(S, rel):
    """桌面端**生产源码**里 import 了目标 TS/TSX 文件的位置集合。

    ★ 为什么要有这一层 ★
      上面那些否定式断言判的是「Java 类在 `src/main` 里有没有调用点」，
      而「**用户点得到**」要判的是**另一层**：那个界面组件有没有被**别的生产界面** import。
      ★ 这正是栽过的地方：按钮组件内部把方法名改对了、传输也换对了，
        而**组件本身没有任何渲染点** ⇒ 用户在界面上找不到 ⇒ 门禁全绿而功能不可用。
      ⇒ 所以「可达」要分四层，第四层是「**它被谁渲染了**」。

    测试目录与 `*.test.ts(x)` / `*.e2e.test.tsx` 一律不算生产引用
    （判法与上游自己那条门禁一致：mock 是测试替身，不算「有生产消费者」）。

    ★ 扫两个包 ★ 桌面端 `aethercode-desktop/src/` 与 TUI `aethercode-tui/src/`
      —— 两个界面各画各的，光扫桌面端会漏掉 TUI 那一侧的渲染点。
    """
    out = set()
    for k, v in S.files.items():
        if not any(k.startswith(r) for r in TS_ROOTS):
            continue
        if not (k.endswith(".ts") or k.endswith(".tsx")):
            continue
        base = k.rsplit("/", 1)[-1]
        if ("__tests__" in k or base.endswith(".test.ts")
                or base.endswith(".test.tsx") or base.endswith(".e2e.test.tsx")):
            continue
        d = k.rsplit("/", 1)[0] if "/" in k else ""
        for m in re.finditer(r"""from\s+['"]([^'"]+)['"]""", v):
            spec = m.group(1)
            if not spec.startswith("."):
                continue
            cand = os.path.normpath(os.path.join(d, spec)).replace("\\", "/")
            # ★ ESM 把编译产物当后缀 ★ TUI 侧写的是 `./StatusBar.js`，
            #   指的却是源码里的 `./StatusBar.tsx` ⇒ 不换掉那个 `.js` 就永远匹配不上，
            #   「有没有生产渲染点」会被误判成 0 个。
            stems = {cand}
            for js in (".js", ".mjs", ".cjs"):
                if cand.endswith(js):
                    stems.add(cand[:-len(js)])
            for s in stems:
                for suffix in ("", ".ts", ".tsx", "/index.ts", "/index.tsx"):
                    if s + suffix == rel:
                        out.add(k)
                        break
    return out


def up_setprice_in_tracker(S):
    """CostTracker 自己那张硬编码价格表里的 setPrice 次数。

    ★ 只数**调用**：调用都在行首（`        setPrice("x", a, b);`），
      而方法声明是 `public void setPrice(...)` —— 用「行首」把它排除掉，
      否则声明会被数进去（实测：12 = 11 次调用 + 1 个声明）。
    """
    src = strip_comments(S.main_java("/CostTracker.java"))
    return len(re.findall(r"(?m)^[ \t]*setPrice\s*\(", src))


def up_setprice_outside_tracker(S):
    n = 0
    for k, v in S.stripped_main.items():
        if k.endswith("/CostTracker.java"):
            continue
        n += len(re.findall(r"\.setPrice\s*\(", v))
    return n


def pin_match(path, pin):
    """一条上游文件路径符不符合这个「钉子」？

    ★ 钉子写成 `<模块>/**/<文件名>` ⇒ **不依赖包布局** ★
    ★ 为什么 ★ 上游 2026-12-24 那一轮（R509）把整个命名空间搬了家：
      `org.aethercode` → `io.github.maijunsec.aethercode`，9290 处逐字替换、
      57 个包目录 `git mv` 搬迁 ⇒ 任何**写死包目录**的钉子都会在那天**量不到东西**，
      而「量不到」与「那个东西不存在」是**两个不同的结论** ——
      旧版把两者混成同一个 ⇒ 门禁报的是症状，病因隔了一层。
    ⇒ 所以：① 钉子只写模块 + 文件名；② 找不到钉子指向的文件 ⇒ **报「量不到」**。
    """
    pin = pin.replace("\\", "/")
    base = pin.rsplit("/", 1)[-1]
    if not base or base == "**":
        return False
    if not path.replace("\\", "/").endswith("/" + base):
        return False
    mod = pin.split("/")[0]
    if mod and mod != "**":
        return ("/" + mod + "/") in path.replace("\\", "/")
    return True


def pin_resolve(S, pin):
    """在快照里按钉子找文件（返回快照的键）；找不到返回 None。"""
    for k in S.files:
        if pin_match(k, pin):
            return k
    return None


def up_sample_size(S, pin):
    """那个测试文件里写的 `sampleSize` 是多少（钉子定位文件）。"""
    key = pin_resolve(S, pin)
    if key is None:
        return None
    src = S.files.get(key, "")
    m = re.search(r"int\s+sampleSize\s*=\s*(\d+)", src)
    return int(m.group(1)) if m else None


def up_catalog_count(S):
    for k, v in S.files.items():
        if k.endswith("evals/catalog.json"):
            try:
                d = json.loads(v)
            except ValueError:
                return None
            if isinstance(d, dict):
                items = d.get("evals") or d.get("evaluations") or []
            elif isinstance(d, list):
                items = d
            else:
                items = []
            return len(items)
    return None


def up_const(S, suffix, name):
    src = strip_comments(S.main_java(suffix))
    m = re.search(r"\bint\s+%s\s*=\s*(\d+)" % re.escape(name), src)
    return int(m.group(1)) if m else None


def up_permission_modes(S):
    src = strip_comments(S.main_java("/PermissionMode.java"))
    m = re.search(r"enum\s+PermissionMode\s*\{(.*)\}", src, re.S)
    if not m:
        return None
    return len(re.findall(r"^\s*([A-Z][A-Z0-9_]*)\s*[,;]?\s*$",
                          m.group(1), re.M))


def up_status_words(S, suffix):
    """代码里那个 equals 链上的 status 取值个数（剥注释后）。"""
    src = strip_comments(S.main_java(suffix))
    cands = re.findall(r"\w+\.equals\(\"(\w+)\"\)", src)
    return len(set(cands))


def up_spawn_agent_traces(S):
    """`AgentTool` 的**模型看得见的**字符串里，落着的内部迭代痕迹处数。

    ★ 只数**字符串字面量**里的（先剥注释）——
      注释里那句「prior round will introduce …」是给我们自己看的，
      模型读不到 ⇒ 不算。
    ★ 两种痕迹都算：「Prior round:」这种英文标记，
      与 `R362:` 这种**以内部迭代编号开头**的参数描述。
    ★ 为什么要单独数它：文章说「`spawn_agent` 的描述里有内部迭代痕迹」，
      而模型读的是**整份 schema**（工具描述 + 每个参数的描述）⇒
      只数工具描述那一处会少数几处。
    """
    src = strip_comments(S.main_java("/task/AgentTool.java"))
    return (len(re.findall(r"Prior round", src))
            + len(re.findall(r"\bR\d+:", src)))


def up_task_method_names(S):
    """`TaskMethods` 声明的 `task/*` 方法名个数。

    ★ 为什么数它 ★ 互操作篇说「守护进程一条传输都不应答 `task/*`」，
      而 `TaskMethods.registerAll` 确实声明了一批 `task/*` 名字 ——
      这个数是「声明了但没人接线」那半边的具体数字。
    """
    src = S.main_java("/TaskMethods.java")
    return len(set(re.findall(r'"(task/[A-Za-z]+)"', src)))


def up_rpc_method_names(S):
    """守护进程**实服务**的 RPC 方法名个数（上游公开面清单里那一类）。

    ★ 为什么数它 ★ 互操作篇 §4.8 与评测篇的来源表都写着这个数，
      而它是**会动的**：上游每加一个端点就 +1 ⇒ 文章里的数会悄悄过期。
      （实测：上游给记忆侧补了 `memory/forget`（R427）与
      `memory/setSensitivity`（R425）两个入口 ⇒ 164 → 166，
      而文章还写着 164 —— 这一条**过了好几轮都没被发现**，
      因为没有任何门禁重算它。）

    ⇒ 真值取上游**自己提交的那份清单**（`public-surface.json` 的
      `rpc_method_names` 那一类）—— 那份清单就是「下游文档可以 diff 的
      那份事实源」，比我们自己重扫源码更权威，也不会因为上游改了注释
      而算错。
    """
    raw = S.files.get("public-surface.json", "")
    if not raw:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return None
    cats = doc.get("categories", doc)
    names = cats.get("rpc_method_names")
    if not names:
        return None
    return len(names)


def up_rpc_method_names_not_served(S):
    """上游清单里「声明了但没人接线」那一类的个数。

    ★ 为什么单独算它 ★ 它和上面那个数是**一对但不相交**：服务面是
      「有人应答的」，这一类是「声明了却每条传输都答 `-32601` 的」
      ⇒ 两者**相加**才是守护进程声明过的全部。
      ★ 上游把 `theme/*` × 6 与 `context/info` 连同声明它们的两个类一起
        撤下了（那两类在生产里从没被构造过）⇒ 这一类从 19 缩到 **12**，
        剩下十二条全是 `task/*`。
    """
    raw = S.files.get("public-surface.json", "")
    if not raw:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return None
    cats = doc.get("categories", doc)
    names = cats.get("rpc_method_names_not_served")
    if not names:
        return None
    return len(names)


def up_desktop_rpc_sections(S):
    """上游那道桌面端 RPC 面门禁的**检查小节**个数（①~⑧）。"""
    src = S.files.get("scripts/check-desktop-rpc-surface.py", "")
    return len(re.findall(r'print\("([①-⑩])', src))


def up_desktop_rpc_invariants(S):
    """其中**自动判定**的不变量条数。

    ★ 为什么扣掉一节 ★ 第 ⑥ 节（模板拼接的调用点）自己写着「必须人工判」，
      它不是一条会红的不变量 ⇒ 文章说「7 条自动判定的不变量」时，
      真值就是「小节数减去人工的那几节」。
    ★ 不写死「⑥ 是人工的」—— 判据是**小节标题里有没有「人工」两个字**，
      上游把它改成自动判定时，这个数自己会跟着变。
    """
    src = S.files.get("scripts/check-desktop-rpc-surface.py", "")
    secs = re.findall(r'print\("([①-⑩])([^"]*)"', src)
    return len([1 for _, txt in secs if "人工" not in txt])


def up_same_named_types(S, name):
    """`src/main` 里有几个**同名**的类型（按文件基名去重）。

    ★ 为什么要有它 ★ 上游有**两个**叫 `AgentRuntime` 的类型：
      `io.github.maijunsec.aethercode.orchestration.runtime.AgentRuntime`（泛型运行时，
      唯一构造点在它自己的 Builder 里，生产路径走不到）与
      `io.github.maijunsec.aethercode.talon.interfaces.AgentRuntime`（**另一个包里的接口**，
      而 talon 是闭包那五个根模块之一 ⇒ **那条路是活的**）。
      ⇒ 文章里不限定是哪一个，读的人会把两件事混起来
      ⇒ 这个数得能重算：上游加/删一个同名类型，门禁立刻红。
    """
    return len(set(k for k in S.main
                   if os.path.basename(k) == name + ".java"))


def up_desktop_rpc_layer2(S):
    """store 用的**第二层** RPC 面（`src/lib/methods.ts`）里的方法名个数。

    ★ 为什么单独数 ★ 桌面端有两层 RPC 调用：`src/rpc/client.ts` 的
      `client.call('X')` 与 `src/lib/methods.ts` 的 `this.call('X')`。
      文章说「第二层有 94 个方法，全都在守护进程的服务面里」⇒ 这个数要能被重算。
    """
    src = S.files.get("aethercode-desktop/src/lib/methods.ts", "")
    return len(set(re.findall(r"this\.call\(\s*['\"]([^'\"]+)['\"]", src)))


# ───────────────────────── 文章侧取数 ─────────────────────────
def extract_numbers(post_path, anchor, direction):
    """在文章里找锚点，取锚点旁边的那个数。

    返回 [(行号, 值)]；锚点一次都没出现 ⇒ 返回 None（锚点失效）。
    """
    body = io.open(post_path, "r", encoding="utf-8").read()
    hits = []
    for i, ln in enumerate(body.splitlines(), 1):
        if anchor not in ln:
            continue
        start = 0
        while True:
            j = ln.find(anchor, start)
            if j < 0:
                break
            start = j + 1
            a0, a1 = j, j + len(anchor)
            best = None
            inside = []
            for m in NUM_RE.finditer(ln):
                tok = m.group(1) or m.group(2)
                val = num_value(tok)
                if val is None:
                    continue
                if direction == "in":
                    # ★ 第四十四轮：锚点**内**取值。
                    #   为什么要有这个方向：文章里常写「保真探针 2 个」，
                    #   而「保真探针」这个锚点在同一篇里还出现在
                    #   「早先……的**三个**计数器」那种句子里 ——
                    #   `NUM_RE` 连中文数字一起匹配 ⇒ 取「锚点旁边的数」
                    #   会把中文数字也吸进来（实测：3 与 10 同时命中 ⇒ 判红）。
                    #   把「2 个」整段当锚点、从锚点**内部**取数，
                    #   就只命中真正写着这个数的那一句。
                    if a0 <= m.start() and m.end() <= a1:
                        inside.append(val)
                elif direction == "before":
                    if m.end() <= a0:
                        gap = a0 - m.end()
                        if gap <= 14 and (best is None or gap < best[0]):
                            best = (gap, val)
                else:
                    if m.start() >= a1:
                        gap = m.start() - a1
                        if gap <= 14 and (best is None or gap < best[0]):
                            best = (gap, val)
            if direction == "in":
                # 锚点内若有多个数 ⇒ 全部记下来 ⇒ 取值集合会出现两个值 ⇒ 报红
                #（歧义要暴露，不能悄悄取第一个）。
                for v in inside:
                    hits.append((i, v))
                continue
            if best is not None:
                hits.append((i, best[1]))
    return hits or None


# ───────────────────────── 两张表 ─────────────────────────
# (标签, 文章, 锚点(不含数字), 方向, 上游重算器)
COUNT_CHECKS = [
    ("沙箱篇 §4.9 quickjs 模块的 Java 文件数",
     "2026-12-04-agent-sandbox-isolation.md", "个 Java 文件", "before",
     up_quickjs_java),
    ("沙箱篇 §4.9 其中 package-info.java 的个数",
     "2026-12-04-agent-sandbox-isolation.md", "个是 `package-info.java`", "before",
     up_quickjs_pkg_info),
    ("沙箱篇 §4.9 该模块的文件全在 src/main 下面",
     "2026-12-04-agent-sandbox-isolation.md", "个文件全在 `src/main` 下面", "before",
     up_quickjs_java),
    ("沙箱篇 §4.9 该模块在 pom 里出现几处",
     "2026-12-04-agent-sandbox-isolation.md", "出现在", "after",
     up_quickjs_pom_mentions),
    ("观测篇 §4.2 MetricsCollector 的计数器总数",
     "2026-12-04-agent-observability-cost.md", "个计数器，完整清单", "before",
     up_metrics_counters),
    ("观测篇 §4.4 CostTracker 里的 setPrice 次数",
     "2026-12-04-agent-observability-cost.md", "次 `setPrice`", "before",
     up_setprice_in_tracker),
    ("观测篇 §4.4 src/main 下 CostTracker 之外的 setPrice 次数",
     "2026-12-04-agent-observability-cost.md", "处外部的 `setPrice` 调用", "before",
     up_setprice_outside_tracker),
    ("评测篇 §4.2 基准报告测试取的题数",
     "2026-12-04-agent-evaluation.md", "道题**（`BenchmarkReportTest`）", "before",
     lambda S: up_sample_size(
         S, "aethercode-evals/**/BenchmarkReportTest.java")),
    ("评测篇 §4.2 接真模型的变体取的题数",
     "2026-12-04-agent-evaluation.md", "道**（`BenchmarkReportRealLlmTest`）", "before",
     lambda S: up_sample_size(
         S, "aethercode-evals/**/BenchmarkReportRealLlmTest.java")),
    ("评测篇 §4.9 评测清单的条数",
     "2026-12-04-agent-evaluation.md", "条评测，每条点名", "before",
     up_catalog_count),
    ("权限篇 §4.2 权限模式的档数",
     "2026-12-04-agent-permission.md", "会话级的姿态，一共", "after",
     up_permission_modes),
    ("权限篇 §4.2 模式为什么要有七档",
     "2026-12-04-agent-permission.md", "模式要有", "after",
     up_permission_modes),
    ("分解篇 §4.2 软阈值的步数",
     "2026-12-04-task-decomposition.md", "步不会停", "before",
     lambda S: up_const(S, "/TodoRunController.java", "DEFAULT_SOFT_THRESHOLD")),
    ("分解篇 §4.2 连撞几次才升级问人",
     "2026-12-04-task-decomposition.md", "次才升级问人", "before",
     lambda S: up_const(S, "/TodoRunController.java",
                        "DEFAULT_MAX_BUMPS_BEFORE_USER")),
    ("分解篇 §4.10 计数器总数",
     "2026-12-04-task-decomposition.md", "计数器一共", "after",
     up_metrics_counters),
    # ★ 锚点选「会话侧一共」而不是「会话侧一共 12 个」：
    #   `NUM_RE` 连**中文数字**一起匹配（`NUM_RE` 的中文分支），
    #   「一」在锚点里会被读成 1 ⇒ 锚点内取值会得到 {1, 12} 两个值 ⇒ 判红。
    #   ⇒ 锚点里避开中文数字，用 `after` 方向取它后面那个数。
    ("记忆压缩篇 §3.6 每一层都留了计数器（会话侧个数）",
     "2026-12-04-memory-compression.md", "会话侧一共", "after",
     lambda S: up_metrics_group(S, "R718") + up_metrics_group(S, "R719")),
    ("记忆压缩篇 §4.9 会话压缩这一路的计数器个数",
     "2026-12-04-memory-compression.md", "个计数器：L1 的", "before",
     lambda S: up_metrics_group(S, "R718") + up_metrics_group(S, "R719")),
    ("记忆压缩篇 §4.9 记忆侧压缩的计数器个数",
     "2026-12-04-memory-compression.md", "记忆侧压缩是另一条路，另有", "after",
     lambda S: up_metrics_group(S, "R420r")),
    ("记忆压缩篇 §4.9 压缩这一路合计的计数器个数",
     "2026-12-04-memory-compression.md", "压缩这一路合计", "after",
     lambda S: (up_metrics_group(S, "R718") + up_metrics_group(S, "R719")
                + up_metrics_group(S, "R420r"))),
    ("记忆压缩篇 §4.9 MetricsCollector 计数器总数",
     "2026-12-04-memory-compression.md", "全表见观测成本篇 4.2", "before",
     up_metrics_counters),
    # ★ 评测篇 §3.2 那行把 41 个计数器按**上游自己的批次标记**分了类。
    #   锚点用「X 个」整段 + `in` 方向：正文（§3.2）与来源表各写了一遍，
    #   而来源表那遍用「X / Y /」的分隔法 ⇒ 用「X 个」才能只命中正文那一遍。
    ("评测篇 §3.2 L1~L5 压缩那一组的个数",
     "2026-12-04-agent-evaluation.md", "L1~L5 压缩 11 个", "in",
     lambda S: up_metrics_group(S, "R718")),
    ("评测篇 §3.2 anchor / idle / permissionAutoApprovals 那一组",
     "2026-12-04-agent-evaluation.md", "permissionAutoApprovals 3 个", "in",
     lambda S: (up_metrics_group(S, "R719") + up_metrics_group(S, "R727")
                + up_metrics_group(S, "R729"))),
    ("评测篇 §3.2 保真探针那一组",
     "2026-12-04-agent-evaluation.md", "保真探针 2 个", "in",
     lambda S: up_metrics_group(S, "R419q")),
    ("评测篇 §3.2 拆分相关那一组",
     "2026-12-04-agent-evaluation.md", "拆分相关 10 个", "in",
     lambda S: up_metrics_group(S, "R419r") + up_metrics_group(S, "R420t")),
    ("评测篇 §3.2 记忆侧压缩那一组",
     "2026-12-04-agent-evaluation.md", "记忆侧压缩 3 个", "in",
     lambda S: up_metrics_group(S, "R420r")),
    ("工具篇 §4.1 静态工具合计",
     "2026-12-04-agent-tool-calling.md", "个静态工具", "before",
     lambda S: sum_or_none(
         up_tool_pool(S, "/StandardTools.java",
                      r"public static List<Tool> all\(\)"),
         up_tool_pool(S, "/PaperCompatTools.java",
                      r"public List<Tool> buildAll\(\)"),
         up_tool_pool(S, "/WorkingMemoryTools.java",
                      r"public static List<Tool> all\(\)"))),
    ("工具篇 §4.1 标准工具的个数",
     "2026-12-04-agent-tool-calling.md", "个标准工具 + ", "before",
     lambda S: up_tool_pool(S, "/StandardTools.java",
                            r"public static List<Tool> all\(\)")),
    ("工具篇 §4.1 论文兼容工具的个数",
     "2026-12-04-agent-tool-calling.md", "个论文兼容工具 + ", "before",
     lambda S: up_tool_pool(S, "/PaperCompatTools.java",
                            r"public List<Tool> buildAll\(\)")),
    ("工具篇 §4.1 工作记忆工具的个数",
     "2026-12-04-agent-tool-calling.md", "个工作记忆工具）", "before",
     lambda S: up_tool_pool(S, "/WorkingMemoryTools.java",
                            r"public static List<Tool> all\(\)")),
    ("工具篇 §4.6 sub_todo_write 的 status（代码）",
     "2026-12-04-agent-tool-calling.md", "**加上 cancelled**", "after",
     lambda S: up_status_words(S, "/SubTodoWriteTool.java")),
    # ★ 模型看得见的内部迭代痕迹有几处 ★ 文章说「五处」，
    #   真值取上游那份**剥掉注释后**的字符串字面量（工具描述 + 每个参数的描述）。
    # ★ 锚点为什么带 `**` ★ 门禁读的是**原始 markdown**，不是渲染后的页面 ⇒
    #   「处内部迭代痕迹」在原文里被 `**` 隔开、**根本不是连续串**（渲染后才连续）
    #   ⇒ 锚点必须选原文里就连续的那一段。
    # ★ 方向为什么是 `in` ★ 「五处**内部迭代痕迹」整段当锚点、从锚点**内部**取数：
    #   这样只有真正写着那个数的那两句会被读到（§3.1 与 §4.9），
    #   同一篇里其它提到「内部迭代痕迹」的地方（§4.7 的那句、§五 的建议句）不受影响。
    ("工具篇 §3.1 / §4.9 spawn_agent 模型可见的内部迭代痕迹处数",
     "2026-12-04-agent-tool-calling.md", "0 处**内部迭代痕迹", "in",
     up_spawn_agent_traces),
    # ★ §4.7 那一处换了个说法（「…… —— 一共五处。」）⇒ 单独一条，
    #   锚点取「迭代痕迹 —— 一共」、方向 `after` ⇒ 只取锚点**后面**那个数
    #   （锚点里那个「一」在「一共」里，不在锚点之后 ⇒ 不会被取到）。
    ("工具篇 §4.7 spawn_agent 模型可见的内部迭代痕迹处数",
     "2026-12-04-agent-tool-calling.md", "迭代痕迹 —— 一共", "after",
     up_spawn_agent_traces),
    # ★ 第四十八轮补上的四条（互操作篇 §4.8 第 15 条）★
    #   那条从「部分修好」翻成「已修」之后，它引用的每个数都得能被重算。
    ("互操作篇 §4.8 守护进程声明的 task/* 方法名个数",
     "2026-12-04-agent-interop-protocols.md", "个 `task/*` 名字", "before",
     up_task_method_names),
    # ★ 第五十三轮补上的两条 ★ 服务面那个数**会动**（上游每加一个端点就 +1），
    #   而它过了好几轮都没人发现过期 ⇒ 现在让门禁从上游自己那份清单重算。
    ("互操作篇 §4.8 守护进程实服务的 RPC 方法名个数",
     "2026-12-04-agent-interop-protocols.md", "RPC 方法名一共", "after",
     up_rpc_method_names),
    ("评测篇 来源表里 rpc_method_names 的个数",
     "2026-12-04-agent-evaluation.md", "`rpc_method_names`，", "after",
     up_rpc_method_names),
    ("评测篇 来源表里 rpc_method_names_not_served 的个数",
     "2026-12-04-agent-evaluation.md", "`rpc_method_names_not_served`，", "after",
     up_rpc_method_names_not_served),
    ("互操作篇 §4.8 上游那道 RPC 面门禁的检查小节数",
     "2026-12-04-agent-interop-protocols.md", "个检查小节", "before",
     up_desktop_rpc_sections),
    ("互操作篇 §4.8 那道门禁里自动判定的不变量条数",
     "2026-12-04-agent-interop-protocols.md", "条是自动判定的", "before",
     up_desktop_rpc_invariants),
    ("任务拆分篇 §4.7 上游同名 `AgentRuntime` 的类型个数",
     "2026-12-04-task-decomposition.md", "叫 `AgentRuntime` 的类型", "before",
     lambda S: up_same_named_types(S, "AgentRuntime")),
    # ★ 分解篇 §4.6 的「今天还剩两座孤岛」 ★
    #   ★ 这个数**不是**从上游源码算出来的 —— 「孤岛」是**编辑判断**：
    #     一套拆分器算不算孤岛，看的是它有没有接到主引擎 / 模型决策路径上，
    #     那要「可达性闭包 + 构造点 + 谁装配了那个工厂」三层一起判。
    #     纯「有没有构造点」的算法**会算错**：`SubagentOrchestrator` 在
    #     `src/main` 里有构造点（`AetherCodeSubagents`），却仍然没人装配那个工厂
    #     ⇒ 按构造点算它就是「已接线」，而文章说它仍是孤岛。
    #   ⇒ 所以这里的期望值写死成 2，作用是**钉住文章里那个数**
    #     （有人把「两座孤岛」改成「三座孤岛」而没重新推导 ⇒ 门禁红）。
    #   ⇒ 上游那侧的三个事实由三条机械断言各自钉住，缺一不可：
    #     POS（`DagPlan` 在生产路径上）/ NEG（`PlanExecutor.executeDag` 没有）
    #     / CONSTR_SITE（`DagPlan` 的生产构造点在 `AetherCodeEngine` 里）。
    #     上游一旦动了这三样中的任何一样，那三条会先红 ⇒ 逼着人回来重推这个数。
    ("分解篇 §4.6 今天还剩的孤岛数",
     "2026-12-04-task-decomposition.md", "座孤岛", "before",
     lambda S: 2),
    ("互操作篇 §4.8 store 那层 RPC 面的方法名个数",
     "2026-12-04-agent-interop-protocols.md", "`src/lib/methods.ts` 里那", "after",
     up_desktop_rpc_layer2),
]

# 否定式断言：符号在生产路径上有没有调用方
# (标签, 类名, 方法名 or None, 判据, 文章文件)
#   "prod" —— src/main 里没有调用点
#   "none" —— 全仓（含测试）都没有调用点
NEG_CHECKS = [
    ("成本归属类没有生产调用方", "CostAttribution", None, "prod",
     "2026-12-04-agent-observability-cost.md"),
    ("成本导出类没有生产调用方", "CostExporter", None, "prod",
     "2026-12-04-agent-observability-cost.md"),
    ("预算闸门没有生产调用方", "CostBudget", None, "prod",
     "2026-12-04-agent-observability-cost.md"),
    ("MCP 健康检查没有生产调用方", "McpHealthCheck", None, "prod",
     "2026-12-04-agent-interop-protocols.md"),
    ("MCP 健康看板没有生产调用方", "McpHealthDashboard", None, "prod",
     "2026-12-04-agent-interop-protocols.md"),
    ("MCP 工具缓存没有生产调用方", "McpToolCache", None, "prod",
     "2026-12-04-agent-interop-protocols.md"),
    ("MCP 授权缓存没有生产调用方", "McpAuthCache", None, "prod",
     "2026-12-04-agent-interop-protocols.md"),
    ("MCP 提示词没有生产调用方", "McpPrompts", None, "prod",
     "2026-12-04-agent-interop-protocols.md"),
    ("记忆工具没有生产调用方", "MemoryTools", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("记忆快照同步没有生产调用方", "MemorySnapshotSync", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("选择性遗忘策略没有生产调用方", "SelectiveForgettingPolicy", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("记忆批评器没有生产调用方", "MemoryCriticAgent", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("图记忆存储没有生产调用方", "GraphMemoryStore", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("动态链接器没有生产调用方", "DynamicLinker", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("记忆共享没有生产调用方", "MemoryShare", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("团队记忆同步没有生产调用方", "TeamMemorySync", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("任务记忆存储没有生产调用方", "TaskMemoryStore", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("启发式抽取器没有生产调用方", "HeuristicExtractor", None, "prod",
     "2026-12-04-agent-memory.md"),
    ("工作流评测器没有生产调用方", "WorkflowEval", None, "prod",
     "2026-12-04-agent-evaluation.md"),
    ("启发式验证器没有生产调用方", "HeuristicVerifier", None, "prod",
     "2026-12-04-agent-evaluation.md"),
    ("规则验证器没有生产调用方", "RuleVerifier", None, "prod",
     "2026-12-04-agent-evaluation.md"),
    ("模式验证器没有生产调用方", "SchemaVerifier", None, "prod",
     "2026-12-04-agent-evaluation.md"),
    ("人工验证器没有生产调用方", "HumanVerifier", None, "prod",
     "2026-12-04-agent-evaluation.md"),
    ("模型注册表没有生产调用方", "ModelRegistry", None, "prod",
     "2026-12-04-agent-observability-cost.md"),
    ("解释器中间件没有生产构造点", "CodeInterpreterMiddleware", None, "prod",
     "2026-12-04-agent-sandbox-isolation.md"),
    ("蜂群协调器没有构造点", "SwarmCoordinator", None, "none",
     "2026-12-04-agent-observability-cost.md"),
    ("按作用域召回只剩测试在用", "MemoryRecall", "recall", "prod",
     "2026-12-04-agent-memory.md"),
    ("工作流引擎只剩测试在用", "WorkflowEngine", "forCwd", "prod",
     "2026-12-04-agent-skills.md"),
    ("默认工作流服务没有调用点", "DefaultWorkflowService", "with", "none",
     "2026-12-04-agent-skills.md"),
    ("内置档案装载没有生产调用点", "BuiltinProfiles",
     "ensureBuiltinProfilesLoaded", "prod",
     "2026-12-04-agent-reasoning-budget.md"),
    ("模型档案分叉没有生产调用点", "HarnessProfile", "harnessProfileForModel",
     "prod", "2026-12-04-agent-reasoning-budget.md"),
    ("技能市场没有生产调用方", "SkillMarketplace", "fromDirs", "prod",
     "2026-12-04-agent-skills.md"),
    # ★ 第四十八轮补上的六条 ★
    #   上游那封（第 31 封）重核过这六个符号，结论是「全部仍然成立」，
    #   但我方**一条门禁都没覆盖** ⇒ 上游把它们接上生产路径时，
    #   我方文章会**静默过期**（门禁照样全绿，因为没人钉）。
    #   ⇒ 这里逐条钉住；判据一律「剥注释后 src/main 里没有调用点」。
    #   ★ 前四个是**泛型类** ⇒ 这四条同时也是「泛型盲点」的活体探针：
    #     旧正则对 `SelfCorrectionLoop` / `AgentRuntime` 一个调用点都看不见。
    ("子智能体池没有生产调用方", "SubagentPool", None, "prod",
     "2026-12-04-task-decomposition.md"),
    ("熔断保护的子智能体池没有生产调用方", "BreakerGuardedPool", None, "prod",
     "2026-12-04-task-decomposition.md"),
    ("智能体运行时没有生产调用方", "AgentRuntime", None, "prod",
     "2026-12-04-task-decomposition.md"),
    ("自纠正环没有生产调用方", "SelfCorrectionLoop", None, "prod",
     "2026-12-04-agent-tool-calling.md"),
    # ★ 这两个是**方法级**：
    #   `AetherCodeSubagents.orchestrator` 那个工厂**全仓没有任何调用方**
    #   （连测试都没调）⇒ 文章说「那个工厂没人装配」是字面意义上的准确。
    ("子智能体工厂没有调用方", "AetherCodeSubagents", "orchestrator", "prod",
     "2026-12-04-task-decomposition.md"),
    ("评测系统注入智能体运行时的 setter 没有生产调用方",
     "DeepAgentsSystem", "setAgentRuntime", "prod",
     "2026-12-04-task-decomposition.md"),
    # ★ 第四十九轮（第二封）★ 依赖图那一套**一半**接线了：`DagPlan` 进了生产，
    #   `PlanExecutor` 还没有 ⇒ 用「类名 + 方法名」限定，
    #   免得 `TaskDecoupledPlanner.executeDag`（**同名另一个类的方法**）
    #   被算到它头上（上游第 31 封 §八第 2 条点名的正是这个坑）。
    ("依赖图引擎的执行器没有生产调用方", "PlanExecutor", "executeDag", "prod",
     "2026-12-04-task-decomposition.md"),
    # ★ 第四十九轮（第三封）★ 任务统计链整条休眠 —— 判定要按**符号**分桶：
    #   全仓还有三个带 `SessionSummary` 字样的东西（协议层 `SessionListResult.SessionSummary`
    #   那个嵌套 record、记忆侧的 `R280DeriveSessionSummary`、桌面端 TS 的 interface）。
    #   ⇒ 名字级搜索里，记忆侧那个 `R280DeriveSessionSummary.fromTranscript(` **不会**命中：
    #     `SessionSummary` 前面是字母，`\b` 不成立 ⇒ 这条否定式断言是干净的。
    ("任务会话摘要没有生产调用方", "SessionSummary", None, "prod",
     "2026-12-04-task-decomposition.md"),
]

# 正面断言：符号**确实**在生产路径上，而且文章里也这么写了。
# ★ 为什么要有这一类 ★
#   否定式断言（NEG_CHECKS）只能钉住「没有调用方」。当一个类**从没有调用方
#   变成有调用方**（R420s 把 `CommandAllowlist` 接到生产路径上），
#   否定式那条只能删掉 —— 删掉之后**没有任何门禁钉住新的事实**：
#   下一个人把文章改回「没接线」，门禁照样全绿。
#   ⇒ 正面断言把「它现在在跑」也变成机器可复跑的检查。
# (标签, 类名, 方法名 or None, 文章文件, 文章里必须出现的那句话的一个片段)
POS_CHECKS = [
    ("命令白名单在生产路径上", "CommandAllowlist", None,
     "2026-12-04-agent-sandbox-isolation.md", "生产路径上跑的那一套"),
    ("命令白名单在权限篇那张「在跑」表里", "CommandAllowlist", None,
     "2026-12-04-agent-permission.md", "BashTool.buildDenylist"),
    # ★ 第四十九轮（第二封）：`DagPlan` 从「没有生产调用方」翻成「在生产路径上」★
    #   上游的 SDK 引擎 `AetherCodeEngine.buildPlanSection` 里
    #   `DagPlan.fromTodoGraph(graph)` 把它造出来，`plan.readySteps(...)` 的结果
    #   经 `QueryEngine.setPlanSection(...)` 进了跑模型那一轮的 prompt
    #   ⇒ 分解篇 §4.6 里「一套都没在生产路径上」那句现在与 §4.10 那句
    #     「`DagPlan` 现在接上了生产」自相矛盾 ⇒ 文章改成分层写法。
    ("依赖图引擎接上了生产路径", "DagPlan", None,
     "2026-12-04-task-decomposition.md", "接上了生产"),
    # ★ 第四十九轮（第三封）★ 子任务粒度**有**判据，只是按重试次数给 ——
    #   `GoalStack.diagnose` 在同一目标重试 ≥ 2 次时判 `WRONG_DECOMPOSITION`，
    #   生产调用方是 `TodoRunController`（它自己也有一个**同名**的私有
    #   `diagnose(ActiveGoal)`，但那不是本条要认的那个）。
    ("粒度判据接上了生产路径", "GoalStack", "diagnose",
     "2026-12-04-task-decomposition.md", "重试"),
    # ★ 同上：守护进程启动时从 `~/.aethercode/agents.yaml` **读回**子智能体配额 ——
    #   `DaemonRunner` 调 `AgentQuotaStore.loadFromHome()`。
    #   ⇒ 只认桌面端那个配额药丸是不对的（改文件才是无人值守场景的现实入口）。
    ("守护进程启动时读回 agents.yaml 的配额", "AgentQuotaStore", "loadFromHome",
     "2026-12-04-task-decomposition.md", "agents.yaml"),
]

# ───────────────────────── 集合对账 ─────────────────────────
# ★ 为什么需要它：上面那些断言核的是**一个数**，
#   而「上游多了一个计数器」这种事实，**任何单数断言都看不见** ——
#   文章说 41、上游说 42，两边各自都对，只是清单已经不同了。
#   ⇒ 只有把「文章点名的那个集合」与「上游的集合」**双向**比一遍才逮得住：
#     · 上游有、文章没有 ⇒ 红（文章漏了新事实）
#     · 文章有、上游没有 ⇒ 红（文章写了个不存在的东西）
#   这条门禁是纯集合比较，不含任何期望值 ⇒ 它自己不会过期。
#
# (标签, 文章文件, 文章侧重算器(正文) -> 集合, 上游侧重算器(S) -> 集合)
SET_CHECKS = [
    ("观测篇 §4.2 的计数器清单 vs 上游 MetricsCollector 的字段",
     "2026-12-04-agent-observability-cost.md",
     lambda body: set(re.findall(
         r"^\|\s*\d+\s*\|\s*`([A-Za-z0-9_]+)`\s*\|", body, re.M)),
     lambda S: set(up_metrics_fields(S))),
    # ★ 压缩篇有两处**列举同一组计数器**（§3.6 与 §4.9）。
    #   「数」对了但「名字」写错，单数断言看不见 ⇒ 各拉一次集合来对账。
    ("压缩篇 §3.6 列举的计数器 vs 上游会话侧那 12 个",
     "2026-12-04-memory-compression.md",
     lambda body: set(re.findall(
         r"`([A-Za-z0-9_]+)`",
         (re.search(r"会话侧一共 12 个.*?。", body, re.S) or
          re.match(r"$^", "")).group(0))),
     lambda S: set(up_metrics_groups(S).get("R718", []))
               | set(up_metrics_groups(S).get("R719", []))),
    ("压缩篇 §4.9 列举的会话侧计数器 vs 上游会话侧那 12 个",
     "2026-12-04-memory-compression.md",
     lambda body: set(re.findall(
         r"`([A-Za-z0-9_]+)`",
         (re.search(r"个计数器：L1 的.*?记忆侧压缩是另一条路", body, re.S) or
          re.match(r"$^", "")).group(0))),
     lambda S: set(up_metrics_groups(S).get("R718", []))
               | set(up_metrics_groups(S).get("R719", []))),
]

# ── 构造点归属：某个类的生产构造点落在**哪个文件**里 ──
# ★ 为什么要有它 ★
#   「这个类在生产路径上有构造点」只说「有」不说「在哪」，
#   上游把构造点从 A 搬到 B 时**门禁不会红**，而文章里那句
#   「A 里的 `new X(...)`」就悄悄过期了。
#   ⇒ **搬走构造点比删掉构造点更难被发现**：删掉会让「有构造点」变假（好发现），
#     搬走只让「在哪」变假（没人看）。
#   （第四十八轮实测：评测篇那张表把 `CostLedger` 的构造点写成
#     `AetherCodeMethods.evalRunTest`，实际在 `AgentRunner.runInSandbox`。）
#
# 判据（两件事都要成立）：
#   ① 上游 src/main 里，该类**确实**有构造点落在那个文件里；
#   ② 文章里**确实**提到了那个文件（按基名去扩展名后匹配）。
# ⇒ 只查 ① 是「上游事实」，只查 ② 是「文章自说自话」；两件事一起查才既钉住上游、又钉住文章。
#
# (标签, 类名, 必须含生产构造点的文件（相对上游仓根）, 文章文件)
CONSTR_SITE_CHECKS = [
    ("成本账本的生产构造点在评测运行器里", "CostLedger",
     "aethercode-core/**/AgentRunner.java",
     "2026-12-04-agent-evaluation.md"),
    ("请求对象的生产构造点在协议层", "EvalRequest",
     "aethercode-protocol/**/AetherCodeMethods.java",
     "2026-12-04-agent-evaluation.md"),
    ("结果对象的生产构造点在评测运行器里", "EvalResult",
     "aethercode-core/**/AgentRunner.java",
     "2026-12-04-agent-evaluation.md"),
    ("结果对象的生产构造点在协议层", "EvalResult",
     "aethercode-protocol/**/AetherCodeMethods.java",
     "2026-12-04-agent-evaluation.md"),
    ("聚合器的生产构造点在协议层", "ScoreAggregator",
     "aethercode-protocol/**/AetherCodeMethods.java",
     "2026-12-04-agent-evaluation.md"),
    ("判官客户端的生产构造点在评测运行器里", "JudgeClient",
     "aethercode-core/**/AgentRunner.java",
     "2026-12-04-agent-evaluation.md"),
    ("判官客户端的生产构造点在协议层", "JudgeClient",
     "aethercode-protocol/**/AetherCodeMethods.java",
     "2026-12-04-agent-evaluation.md"),
    ("确定性校验器的生产构造点在评测运行器里", "DeterministicEvaluator",
     "aethercode-core/**/AgentRunner.java",
     "2026-12-04-agent-evaluation.md"),
    ("评测运行器的生产构造点在协议层", "AgentRunner",
     "aethercode-protocol/**/AetherCodeMethods.java",
     "2026-12-04-agent-evaluation.md"),
    ("评估轨迹记录器的生产构造点在评测引擎里", "TraceRecorder",
     "aethercode-core/**/EvalEngines.java",
     "2026-12-04-agent-evaluation.md"),
    # ★ 第四十九轮（第二封）★ `DagPlan` 的生产构造点归属 —— 上一轮栽过的坑
    #   （把 `CostLedger` 的构造点写在协议层，实际在评测运行器里）同一类：
    #   只说「有构造点」不说「在哪」是半条 ⇒ 这里钉住**文件**。
    ("依赖图引擎的生产构造点在 SDK 引擎里", "DagPlan",
     "aethercode-sdk/**/AetherCodeEngine.java",
     "2026-12-04-task-decomposition.md"),
]

# ── L4 判定：界面可达（组件在生产界面里有没有渲染点）──
# ★ 为什么单独一组：NEG_CHECKS 判的是「Java 类在 src/main 里有没有调用点」，
#   「用户点得到」要判的是**第四层**——那个界面组件有没有被别的生产界面 import。
#   ★ 这一层是栽过的地方：组件内部把方法名改对了、传输也换对了、门禁也全绿，
#     而**组件本身没有任何渲染点** ⇒ 用户在界面上找不到那个按钮。
#
# ★ 第四十八轮：这一组**空了** ★
#   原来这里钉的是「桌面端那三个按钮的组件没有渲染点」，
#   而上游把那三个按钮挂上了（新增 `RunControlBar`，渲染链
#   `main.tsx → App.tsx → RunControlBar.tsx → SessionControl.tsx`）
#   ⇒ 文章改成「已经画在界面上了」⇒ 那条否定式断言**该退休**，
#     它的位置换到下面的 `L4_REACH_CHECKS`（方向相反）。
#   ⇒ 文章现在**没有**任何「某个界面组件没有渲染点」的说法 ⇒ 这一组暂时为空。
#   ⇒ 但「取法分得清『有』与『没有』」这件事仍然要有人盯 ⇒ 它的**反向验**
#     还在（探针换成一个确实没人 import 的组件，见 main() 末尾）。
# ── 上游源码**逐字**断言：那个文件里必须有这一句 ──
# ★ 为什么需要它 ★
#   上面那些断言认的是「**类名紧贴方法名**」的调用：`X.foo(`。
#   但上游大量写成**变量调用** —— `memoryLifecycle.setActiveSessionId(...)`、
#   `forgettingPolicy.prune(...)`、`lifecycle.forget(...)`
#   ⇒ 类名不会紧贴方法名 ⇒ 那些机制**认不出**这类调用点
#   ⇒ 一个**真的接上了**的接线会被判成「没接上」⇒ **假绿**。
#   （实测：会话 id 统一、硬删入口这两处，都是变量调用。）
# ⇒ 所以补这一组：**按文件 + 逐字**认「这一行在不在」。
#   它不替代调用点判定，只是把「上游源码里确实有这一句」也钉住，
#   两边一起才既钉住上游、又钉住文章。
#
# (标签, 目标文件（相对上游仓根，按**后缀**匹配）, 上游该文件里必须逐字出现的那句,
#  文章文件, 文章里必须出现的那句话的一个片段)
SRC_LITERAL_CHECKS = [
    # ★ 会话 id 在写入侧与过滤侧之间统一了 ——
    #   引擎把**当前会话**的 id 推给记忆生命周期，写入时记的就是过滤时排除的那个。
    ("会话 id 在写入侧与过滤侧之间统一了",
     "aethercode-sdk/**/AetherCodeEngine.java",
     "memoryLifecycle.setActiveSessionId(appState.sessionId());",
     "2026-12-04-agent-memory.md", "写入侧与过滤侧现在读同一个值"),
    # ★ 硬删那一档有了生产调用点 —— 它在生命周期里的硬删分支里。
    ("硬删那一档接上了生产路径",
     "aethercode-memory/**/MemoryLifecycle.java",
     "forgettingPolicy.prune(target, at, cut)",
     "2026-12-04-agent-memory.md", "硬删那一档也接上了"),
    # ★ 而且硬删**有入口**：那个 JSON-RPC 的 mode 传 hard。
    ("硬删有生产入口（memory/forget）",
     "aethercode-protocol/**/HttpJsonRpcServer.java",
     'case "memory/forget"',
     "2026-12-04-agent-memory.md", "也接上了生产路径"),
    # ★ 衰减的「按条目数节流」现在真的在 —— 它是**传进去的预算参数**。
    ("衰减的节流接上了",
     "aethercode-memory/**/MemoryLifecycle.java",
     "runDecayPass(userStore, false, now, config.decayMaxItems)",
     "2026-12-04-agent-memory.md", "现在是周期任务传给衰减那一趟的"),
    # ★ Tier 3 的「每 session 至多一次」闸门：预算键取的是**活动会话 id**。
    ("Tier 3 的一次性闸门接上了",
     "aethercode-memory/**/MemoryLifecycle.java",
     "strategyBudgetAvailable(budgetKey)",
     "2026-12-04-agent-memory.md", "闸门落在写侧那一段策略蒸馏里"),
    # ★ 敏感度过滤进了召回路径 —— 标了默认隐藏的条目不进提示词。
    ("敏感度过滤进了召回路径",
     "aethercode-memory/**/MemoryLifecycle.java",
     "it.sensitivity().isHiddenByDefault()",
     "2026-12-04-agent-memory.md", "召回路径会看条目的敏感度档"),
    # ★ 软删有它自己的审计动作，而且**一个条目一行**。
    #   ★ 上游 R490（记忆衰减覆盖全部项目作用域）给这条调用加了第一个参数
    #   （记忆作用域），所以 pin 从两参改成三参 —— **pin 跟的是「软删要写一条
    #   审计」这件事，不是那个签名的拼写**（上游自己的教训：pin 要对拼写宽容）。
    ("软删一个条目一行审计",
     "aethercode-memory/**/MemoryLifecycle.java",
     'auditTombstones(MemoryScope.USER, "user", userReport.tombstonedIds());',
     "2026-12-04-agent-memory.md", "软删有它自己的 `tombstone` 动作"),
]

# (标签, 目标文件（相对上游仓根）, 文章文件, 文章里必须有的那句话的一个片段)
L4_CHECKS = []

# ── L4 判定（反向）：文章声称那批数画在界面上了 ⇒ 那个组件必须真有生产渲染点 ──
# ★ 与上面 L4_CHECKS 方向相反 ★
#   那一组判的是「文章说它**没有**渲染点 ⇒ 上游必须确实没有」；
#   这一组判的是「文章说它**已经画在界面上了** ⇒ 上游必须确实有生产 import 方」。
# ★ 为什么这道不能省 ★ 上游自己那道门禁（`check-decomposition-gauges.py` 的
#   第 21 条）验的是**文件里有没有画**：那八个格子的字符串在面板文件里、
#   `decompositionChipParts` 在状态行文件里，就算过 ⇒ **它不验那个组件有没有被渲染**。
#   ⇒ 把面板从父组件的 import 列表里删掉（面板文件里一个字都不用改），
#     上游那道门禁照样全绿，而界面上那八个格子就消失了。
L4_REACH_CHECKS = [
    ("桌面端 token 面板（Decomposition 区在那儿）必须有生产渲染点",
     "aethercode-desktop/src/components/TokenUsage.tsx",
     "2026-12-04-task-decomposition.md",
     "Decomposition"),
    ("TUI 状态行那枚分解 chip 所在的组件必须有生产渲染点",
     "aethercode-tui/src/components/StatusBar.tsx",
     "2026-12-04-task-decomposition.md",
     "sub 12 ✗3 ag 5"),
    # ★ 第四十八轮补上的两条 ★ 那三个按钮挂上去之后，
    #   方向从「没有渲染点」翻成「有渲染点」⇒ 这两条是新事实的门禁。
    ("桌面端 Continue / Pause / Stop 那三个按钮必须有生产渲染点",
     "aethercode-desktop/src/components/session/SessionControl.tsx",
     "2026-12-04-agent-interop-protocols.md",
     "RunControlBar.tsx → SessionControl.tsx"),
    ("TUI 那三个按钮必须有生产渲染点",
     "aethercode-tui/src/components/session/SessionControl.tsx",
     "2026-12-04-agent-interop-protocols.md",
     "StatusBar.tsx"),
]

# 「没有任何调用方」这类说法，若上游其实**测试里有人调**，文章必须限定在生产路径上。
#
# ★ 限定词分三类：
#   ① **分句内**的管辖词（`src/main` / `主代码` / `单测` / `测试`）——
#      「全仓 `src/main` 里 X 没有调用者」里的 `src/main` 就在这个分句里；
#      「除了它自己的单测之外没有任何调用方」里的「单测」也在这个分句里。
#   ② **同句更早处**的管辖词（`src/main` / `主代码`）——
#      「全仓 `src/main` 里 A 没有调用者，B 也没有调用者」⇒ `src/main` 管辖着 B。
#   ③ **不算**管辖词的：「**生产路径上**唯一的构造点……，而 `fromDirs` 没有任何调用方」
#      里的「生产路径上」管的是**构造点**，不是 `fromDirs` 的调用方 ⇒ 不算数。
CLAUSE_QUALIFIER = ("主代码", "src/main", "src/test", "单测", "单元测试", "测试")
SCOPE_QUALIFIER = ("主代码", "src/main", "src/test")
OVERCLAIM = re.compile(r"(没有任何调用方|没有任何调用者|没有调用方|没有调用者|"
                       r"没有外部调用方|没人调|没人调用|没有任何人调)")


def decl_files(S, cls):
    return [k for k in S.files
            if os.path.basename(k) in (cls + ".java", cls + ".ts", cls + ".tsx")]


# ───────────────────────── 类型参数（泛型） ─────────────────────────
# ★ 为什么单独立一组 ★
#   上游有两种写法是**旧正则看不见**的：
#     ① `new SelfCorrectionLoop<>(...)`   —— 菱形泛型构造
#     ② `AgentRuntime.<String>builder()`   —— 带显式类型参数的静态调用
#   旧正则 `new X\s*\(` / `X\s*\.\s*\w+\s*\(` 两者都匹配不上
#   ⇒ 一个类**真的被接到生产路径上**时，否定式断言仍然全绿 ⇒ **假绿**。
#   （第四十八轮实测：上游 `SelfCorrectionLoop` 的构造**全部**是 `new SelfCorrectionLoop<>(`，
#     `AgentRuntime` 的构造**全部**是 `AgentRuntime.<T>builder()`
#     ⇒ 旧正则对这两个类**一个调用点都看不见**。）
#   ⇒ 放宽只**增加**检出能力，不放宽任何判定口径（仍然是「贴着符号的调用」）。
#   ⇒ 放宽后对既有 32 条否定式断言**逐条对拍**：判定与命中文件集合**全同**（零波及）。
#
# 匹配深度：类型参数里允许**一层嵌套**（`<String, List<Integer>>`），
#   再深的（`<Map<String, List<Integer>>>`）不覆盖 —— 上游没有那种写法，
#   而放宽得越深越容易把比较表达式误当成类型参数。
TYPE_ARGS = r"(?:\s*<[^<>]*(?:<[^<>]*>[^<>]*)*>)?"


def call_sites(S, cls, method, scope):
    """剥注释后，符号的调用点（文件集合）。

    ★ 只认**贴着符号的调用**：`new X(` / `X.foo(`。
      不认「同一行里出现过 X 就算」—— 那会把
      `X h = registry.get(...)` 这种**拿 X 当类型**的写法误判成调用。
    """
    pool = S.stripped_main if scope == "prod" else S.stripped_all
    skip = set(decl_files(S, cls))
    if method:
        pat = re.compile(r"\b%s\s*\.\s*%s%s\s*\("
                         % (re.escape(cls), TYPE_ARGS, re.escape(method)))
    else:
        # ★ 第四十三轮：允许**带包前缀**的构造 ——
        #   `new io.github.maijunsec.aethercode.permission.CommandAllowlist()` 原来匹配不上
        #   `new\s+CommandAllowlist\s*\(` ⇒ 只靠「全限定名构造」活着的一个类
        #   会被判成「没有生产调用点」⇒ **假绿**。
        #   ★ 这次 `CommandAllowlist` 之所以还能被认出来，是**碰巧**：
        #     它在 `BashTool` 里还有 `CommandAllowlist.Rule(` 这种**带方法名**的
        #     形态，被模式的另一半捞到了 ⇒ 一旦那行改成不点方法名，它就会漏。
        #   ⇒ `new` 后面允许一段包限定名 `(?:[\w]+\.)*`。
        # ★ 第四十八轮：再补**类型参数** ——
        #   `new SelfCorrectionLoop<>(...)` 与 `AgentRuntime.<String>builder()`
        #   这两种写法旧正则一个都看不见 ⇒ 泛型类**永远**判成「没有调用点」。
        #   ⇒ 放宽后对既有 32 条否定式断言**逐条对拍**：判定与集合**全同**（零波及）。
        pat = re.compile(r"(?:new\s+(?:[\w]+\.)*%s%s\s*\(|"
                         r"\b%s\s*\.\s*%s\w+\s*\()"
                         % (re.escape(cls), TYPE_ARGS, re.escape(cls), TYPE_ARGS))
    return set(k for k, v in pool.items()
               if k not in skip and pat.search(v))


def constr_files(S, cls):
    """该类在 src/main 里的**生产构造点**落在哪些文件里。

    ★ 认两种写法 ★ `new X(...)`（含包前缀与菱形泛型）与 `X.builder()` /
      `X.ofXxx(...)` / `X.fromXxx(...)` —— 静态工厂也是构造点。
    ★ 第四十九轮（第二封）★ 补 `from[A-Z]\w*` ★
      旧模式只认 `of[A-Z]\w*` ⇒ **`X.fromXxx(...)` 一个都认不出**
      （`from` 的第三、四位是小写，撞不上 `of`+大写那个分支）。
      而上游 `fromXxx` 静态工厂极常见（`DagPlan.fromTodoGraph` /
      `PosixFilePermissions.fromString` / `TalonConfig.fromEnv` /
      `SubAgentModel.fromModel` …）⇒ 只靠 `new` 或 `ofXxx` 认构造点，
      那个类就会被判成「生产路径上没被造过」⇒ **假绿**。
      ⇒ 放宽只**增加**检出能力：构造点集合只会变大，
        「归属」判定是「要求文件 ∈ 集合」⇒ 既有 10 条判定**只会从不含变含**，
        而既有判定本来就全是「含」⇒ 零波及。
      ⇒ 裸 `X.of(` 这次**不加**：这批类在 `src/main` 里 0 处用它，
        加一个没有证据支撑的分支只会多一分误判面。
    """
    pats = [re.compile(r"new\s+(?:[\w]+\.)*%s%s\s*\(" % (re.escape(cls), TYPE_ARGS)),
            re.compile(r"\b%s\s*\.\s*%s(?:builder|of[A-Z]\w*|from[A-Z]\w*)\s*\("
                       % (re.escape(cls), TYPE_ARGS))]
    return set(k for k, v in S.stripped_main.items()
               if any(p.search(v) for p in pats))


def pos_problems(S, cls, method, post, phrase):
    """正面断言的问题列表（空 = 通过）。

    两件事**都要**成立：
      ① 上游 src/main 里**确实**有调用点（剥注释后）；
      ② 文章里**确实**这么写了。
    ⇒ 只查 ① 是「上游事实」，只查 ② 是「文章自说自话」；两件事一起查，
      才既钉住上游、又钉住文章。
    """
    bad = []
    if not call_sites(S, cls, method, "prod"):
        bad.append("上游 src/main 里没有 %s 的调用点" % cls)
    path = os.path.join(POSTS, post)
    if not os.path.exists(path):
        bad.append("找不到文章 %s" % post)
    else:
        body = io.open(path, "r", encoding="utf-8").read()
        if phrase not in body:
            bad.append("文章里没有这句话：%s" % phrase)
    return bad


def src_literal_problems(S, rel, needle, post, phrase):
    """「上游源码逐字」这一条的问题列表（空 = 通过）。

    两件事**都要**成立：
      ① 上游 src/main 里那个文件**逐字**有这一句（剥注释后）；
      ② 文章里**确实**这么写了。
    """
    bad = []
    hits = [k for k, v in S.stripped_main.items()
            if pin_match(k, rel)
            and needle in v]
    if not hits:
        bad.append("上游 src/main 里 %s 没有这一句：%s" % (rel, needle))
    path = os.path.join(POSTS, post)
    if not os.path.exists(path):
        bad.append("找不到文章 %s" % post)
    else:
        body = io.open(path, "r", encoding="utf-8").read()
        if phrase not in body:
            bad.append("文章里没有这句话：%s" % phrase)
    return bad


def overclaim_sentences(post_path, token):
    """文章里提到 token 且说着「没有调用方」的**分句**（没被管辖词罩住的）。

    ★ 管辖词必须在**同一句里、且在该分句之前**才算数。
      「全仓 `src/main` 里 A 没有调用者，B 也没有调用者」⇒ `src/main` 管辖着 B ⇒ 放过；
      「**生产路径上**唯一的构造点……，而 `fromDirs` 没有任何调用方」⇒
      「生产路径上」管的是**构造点**，不是 `fromDirs` 的调用方 ⇒ 报出来。
    """
    body = io.open(post_path, "r", encoding="utf-8").read()
    out = []
    for i, ln in enumerate(body.splitlines(), 1):
        if token not in ln:
            continue
        for sent in re.split(r"[。；]", ln):
            if token not in sent:
                continue
            pos = 0
            for clause in re.split(r"[，、：]", sent):
                if token in clause and OVERCLAIM.search(clause):
                    before = sent[:pos]
                    if (any(q in clause for q in CLAUSE_QUALIFIER)
                            or any(q in before for q in SCOPE_QUALIFIER)):
                        pass
                    else:
                        out.append((i, clause.strip()))
                pos += len(clause) + 1
    return out


def main():
    if not os.path.isdir(REPO):
        print("AetherCode 仓不存在：%s" % REPO)
        return 2
    sha, S = load_snapshot()
    print("比对对象：AetherCode 仓 HEAD  %s" % sha[:12])
    print("快照 java/ts 文件：%d（src/main %d）\n"
          % (len(S.stripped_all), len(S.main)))
    selftest = "--selftest" in sys.argv
    fail = 0

    print("── 计数（文章里的数 vs 上游 HEAD 重算）")
    for label, post, anchor, direction, fn in COUNT_CHECKS:
        want = fn(S)
        p = os.path.join(POSTS, post)
        if want is None:
            print("  [MISS] %-52s 上游重算失败" % label[:52])
            fail += 1
            continue
        got = extract_numbers(p, anchor, direction)
        if not got:
            print("  [MISS] %-52s 锚点「%s」在文章里找不到" % (label[:52], anchor))
            fail += 1
            continue
        vals = set(v for _, v in got)
        ok = len(vals) == 1 and abs(list(vals)[0] - want) < 1e-9
        if not ok:
            fail += 1
        print("  [%s] %-52s 文章 %s / 上游 %s   %s"
              % ("OK  " if ok else "DIFF", label[:52],
                 ",".join("%g" % v for v in sorted(vals)), "%g" % want,
                 ("行 " + ",".join(str(i) for i, _ in got)) if ok else ""))
        if selftest and ok:
            bad = list(vals)[0] + 1
            print("        (selftest：把 %g 改成 %g ⇒ 应当报红)"
                  % (list(vals)[0], bad))

    print("\n── 否定式断言（剥注释后有没有调用点）")
    # ★ 缓存：同一个符号要查两个 scope、两个循环各查一次 ⇒ 不缓存就是
    #   33 × 4 次全仓扫描（实测 163 秒）。缓存后只剩 33 × 2 次。
    _sites = {}

    def sites(cls, method, scope):
        key = (cls, method, scope)
        if key not in _sites:
            _sites[key] = call_sites(S, cls, method, scope)
        return _sites[key]

    for label, cls, method, scope, post in NEG_CHECKS:
        prod = sites(cls, method, "prod")
        allc = sites(cls, method, "none")
        tests = allc - prod
        ok = not allc if scope == "none" else not prod
        if not ok:
            fail += 1
        extra = ""
        if tests:
            extra = "（测试里有 %d 处调用）" % len(tests)
        print("  [%s] %-52s %s%s"
              % ("OK  " if ok else "DIFF", label[:52],
                 "无调用点" if ok else "有调用点：" + "、".join(sorted(allc)[:3]),
                 extra))

    print("\n── 正面断言（上游确实在生产路径上，文章里也这么写）")
    for label, cls, method, post, phrase in POS_CHECKS:
        bad = pos_problems(S, cls, method, post, phrase)
        if bad:
            fail += 1
        print("  [%s] %-46s %s"
              % ("OK  " if not bad else "DIFF", label[:46],
                 "上游有生产调用点，文章也这么写" if not bad else "；".join(bad)))

    print("\n── 上游源码逐字断言（那个文件里必须有这一句）")
    for label, rel, needle, post, phrase in SRC_LITERAL_CHECKS:
        bad = src_literal_problems(S, rel, needle, post, phrase)
        if bad:
            fail += 1
        print("  [%s] %-46s %s"
              % ("OK  " if not bad else "DIFF", label[:46],
                 "上游那句在，文章也这么写" if not bad else "；".join(bad)))

    print("\n── 集合对账（文章点名的集合 vs 上游的集合，双向）")
    for label, post, doc_fn, up_fn in SET_CHECKS:
        want = up_fn(S)
        path = os.path.join(POSTS, post)
        body = io.open(path, "r", encoding="utf-8").read()
        got = doc_fn(body)
        only_up = sorted(want - got)
        only_doc = sorted(got - want)
        ok = not only_up and not only_doc
        if not ok:
            fail += 1
        print("  [%s] %-52s 文章 %d 个 / 上游 %d 个%s"
              % ("OK  " if ok else "DIFF", label[:52], len(got), len(want),
                 "" if ok else
                 ("；上游多出 %s；文章多出 %s"
                  % ("、".join(only_up[:6]), "、".join(only_doc[:6])))))

    print("\n── 构造点归属（那个类的生产构造点落在哪个文件里）")
    for label, cls, rel, post in CONSTR_SITE_CHECKS:
        files = constr_files(S, cls)
        # ★ 用**后缀**比，不比整条路径 ★ 快照里的键是相对仓根的，
        #   而 Java 模块在仓根的 `aethercode/` 下面（桌面端那个包才在仓根）
        #   ⇒ 写整条路径会在目录布局一变时就假红。
        ok_up = any(pin_match(f, rel) for f in files)
        stem = os.path.basename(rel)
        stem = stem[:-len(".java")] if stem.endswith(".java") else stem
        path = os.path.join(POSTS, post)
        body = io.open(path, "r", encoding="utf-8").read() if os.path.exists(path) else ""
        ok_doc = stem in body
        ok = ok_up and ok_doc
        if not ok:
            fail += 1
        print("  [%s] %-46s 上游 %d 个文件里有构造点（%s）；文章提到「%s」：%s"
              % ("OK  " if ok else "DIFF", label[:46], len(files),
                 "含" if ok_up else "**不含**", stem, "是" if ok_doc else "**否**"))
        if not ok_up:
            print("        └ 实际在：%s"
                  % "、".join(sorted(x.replace("\\", "/").split("/AetherCode/")[-1]
                                     for x in files)[:4]))

    print("\n── L4 判定（界面可达：那个组件在生产界面里有没有渲染点）")
    for label, rel, post, phrase in L4_CHECKS:
        importers = up_ts_importers(S, rel)
        path = os.path.join(POSTS, post)
        body = io.open(path, "r", encoding="utf-8").read() if os.path.exists(path) else ""
        ok_up = not importers
        ok_doc = phrase in body
        ok = ok_up and ok_doc
        if not ok:
            fail += 1
        print("  [%s] %-46s 上游生产 import 方 %d 个；文章%s"
              % ("OK  " if ok else "DIFF", label[:46], len(importers),
                 "也这么写" if ok_doc else "**没有**那句话"))
        if importers:
            print("        └ import 方：%s" % "、".join(sorted(importers)[:4]))

    print("\n── L4 判定（反向：文章说它画在界面上了 ⇒ 上游必须真有生产渲染点）")
    for label, rel, post, phrase in L4_REACH_CHECKS:
        importers = up_ts_importers(S, rel)
        path = os.path.join(POSTS, post)
        body = io.open(path, "r", encoding="utf-8").read() if os.path.exists(path) else ""
        ok_up = bool(importers)
        ok_doc = phrase in body
        ok = ok_up and ok_doc
        if not ok:
            fail += 1
        print("  [%s] %-46s 上游生产 import 方 %d 个；文章%s"
              % ("OK  " if ok else "DIFF", label[:46], len(importers),
                 "也这么写" if ok_doc else "**没有**那句话"))
        if importers:
            print("        └ import 方：%s" % "、".join(sorted(importers)[:4]))

    print("\n── 「没有调用方」说得太绝对吗（上游测试里有人调 ⇒ 文章必须限定生产路径）")
    for label, cls, method, scope, post in NEG_CHECKS:
        prod = sites(cls, method, "prod")
        allc = sites(cls, method, "none")
        if prod or not (allc - prod):
            continue
        token = method or cls
        bad = overclaim_sentences(os.path.join(POSTS, post), token)
        if bad:
            fail += 1
            for i, seg in bad[:3]:
                print("  [DIFF] %-40s %s:%d" % (label[:40], os.path.basename(post), i))
                print("         %s" % seg[:160])
        else:
            print("  [OK  ] %-40s 测试里有人调，但文章的说法已限定在生产路径上"
                  % label[:40])

    # ★ 正面断言的反向验：换一句文章里没有的话，必须能报出红 ——
    #   不然这道检查也是空转的（与本门禁一贯的纪律一致）。
    if selftest:
        fake_bad = pos_problems(S, "CommandAllowlist", None,
                                "2026-12-04-agent-sandbox-isolation.md",
                                "这句话文章里没有")
        if not fake_bad:
            print("  [FAIL] 正面断言对着一句文章里没有的话却没报红 —— 这道检查是空转的")
            fail += 1
        else:
            print("  [OK  ] 正面断言反向验：缺那句话时会红")

    # ★ 集合对账的反向验：把文章清单里的**一个**符号去掉，
    #   两边必须立刻不等 ⇒ 否则这道检查也是空转的。
    #   ★ 只做「文章少一个」（模拟上游新加了一个计数器而文章没跟上），
    #     另一个方向（文章多写一个）由上面的差集打印本身覆盖。
    if selftest:
        for label, post, doc_fn, up_fn in SET_CHECKS:
            want = up_fn(S)
            body = io.open(os.path.join(POSTS, post), "r", encoding="utf-8").read()
            got = doc_fn(body)
            if not got:
                print("  [FAIL] 集合对账反向验：文章清单一个符号都没抽到 —— 这道检查是空转的")
                fail += 1
                break
            dropped = set(got) - {sorted(got)[0]}
            if not (want - dropped):
                print("  [FAIL] 集合对账反向验：去掉一个符号后两边仍相等 —— 这道检查是空转的")
                fail += 1
            else:
                print("  [OK  ] 集合对账反向验：去掉「%s」后报出「上游多出 %d 个」"
                      % (sorted(got)[0], len(want - dropped)))
            break

    # ★ L4 判定的反向验：换一个**确实有**生产 import 方的文件
    #   （桌面端那个 RPC 方法清单模块，被生产代码 import），
    #   这道检查必须能报出「有 import 方」⇒ 否则它是空转的。
    if selftest:
        for label, rel, post, phrase in L4_CHECKS:
            probe = "aethercode-desktop/src/rpc/mutations.ts"
            importers = up_ts_importers(S, probe)
            if not importers:
                print("  [FAIL] L4 反向验：探针文件「%s」没有生产 import 方 —— "
                      "这说明这条判定的取法本身坏了" % probe)
                fail += 1
            else:
                print("  [OK  ] L4 反向验：探针文件有 %d 个生产 import 方，会被报出来"
                      % len(importers))
            break

    # ★ L4「可达」方向的反向验 ★ 上面那道「必须有生产 import 方」的检查，
    #   只有在取法**能分辨「有」与「没有」**时才有证明力 ⇒ 拿一个**确实**没有
    #   生产 import 方的文件当探针，必须被报成 0 个。
    #   ★ 探针换过 ★ 原来用的是那三个按钮的组件（`SessionControl.tsx`），
    #     而上游把那三个按钮挂上了（第四十八轮）⇒ 它现在**有** 1 个生产 import 方
    #     ⇒ 老探针会假红 ⇒ 换成桌面端那个**至今没人 import** 的图表组件。
    #   ★ 一旦上游把它也挂上了，这条反向验会红 —— 那时要换的是**探针**。
    if selftest:
        probe = "aethercode-desktop/src/components/TokenChart.tsx"
        importers = up_ts_importers(S, probe)
        if importers:
            print("  [FAIL] L4 可达反向验：探针文件「%s」本该 0 个生产 import 方，却报出 %d 个"
                  % (probe, len(importers)))
            fail += 1
        else:
            print("  [OK  ] L4 可达反向验：探针文件确实 0 个生产 import 方 —— 取法分得清「有 / 没有」")

    # ★ 构造点归属的反向验 ★
    #   「构造点归属」这道检查只有在取法**分得清「在那个文件里」与「不在」**
    #   时才有证明力 ⇒ 拿一个**确实不在**的组合当探针，必须被报成「不含」。
    #   ★ 探针用的是第四十八轮实测出来的那一处过期：
    #     `CostLedger` 的构造点**不在**协议层那个文件里（在评测运行器里）。
    if selftest:
        probe_cls = "CostLedger"
        probe_rel = "aethercode-protocol/**/AetherCodeMethods.java"
        files = constr_files(S, probe_cls)
        hit = any(pin_match(f, probe_rel) for f in files)
        if hit:
            print("  [FAIL] 构造点归属反向验：探针（%s × 协议层）本该「不含」，却报成「含」 —— "
                  "取法分不清" % probe_cls)
            fail += 1
        else:
            print("  [OK  ] 构造点归属反向验：探针（%s × 协议层）确实不含 —— 取法分得清"
                  % probe_cls)

    # ★ 泛型盲点的反向验 ★
    #   「放宽后的正则看得见泛型构造」这件事本身必须**可证伪**，
    #   否则「放宽」只是一句自我安慰 ⇒ 拿上游**真实存在**的两种泛型写法当探针：
    #     ① `new SelfCorrectionLoop<>(...)`  —— 菱形泛型构造
    #     ② `AgentRuntime.<String>builder()`  —— 带显式类型参数的静态调用
    #   判据：**旧正则一个都看不见，新正则都看得见** ⇒ 取法分得清。
    #   ★ 一旦上游把这两个类改回不带类型参数的写法，这条反向验会红
    #     —— 那时要改的是**探针**，不是「放宽」这件事本身。
    if selftest:
        probes = [
            ("菱形泛型构造", "SelfCorrectionLoop", "new"),
            ("带类型参数的静态调用", "AgentRuntime", "static"),
        ]
        for what, cls, kind in probes:
            if kind == "new":
                old_p = re.compile(r"\bnew\s+(?:[\w]+\.)*%s\s*\(" % re.escape(cls))
                new_p = re.compile(r"\bnew\s+(?:[\w]+\.)*%s%s\s*\("
                                   % (re.escape(cls), TYPE_ARGS))
            else:
                old_p = re.compile(r"\b%s\s*\.\s*\w+\s*\(" % re.escape(cls))
                new_p = re.compile(r"\b%s\s*\.\s*%s\w+\s*\("
                                   % (re.escape(cls), TYPE_ARGS))
            o = sum(len(old_p.findall(v)) for v in S.stripped_all.values())
            n = sum(len(new_p.findall(v)) for v in S.stripped_all.values())
            if not (o == 0 and n > 0):
                print("  [FAIL] 泛型盲点反向验（%s / %s）：旧正则命中 %d 处、新正则命中 %d 处 —— "
                      "取法分不清「有 / 没有」" % (what, cls, o, n))
                fail += 1
            else:
                print("  [OK  ] 泛型盲点反向验（%s / %s）：旧正则 0 处、新正则 %d 处 —— "
                      "取法分得清" % (what, cls, n))

    print("\nUPSTREAM_COUNT_PROBLEMS=%d" % fail)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
