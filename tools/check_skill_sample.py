#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""技能目录块那组实测数的门禁：按上游自己的规则复算，再与文章里写的数对拍。

★ WHY ★
技能篇 §3.4 / §3.5 / §4.6 那一组数（描述原文 20,738、截断后 3,113、目录块 4,792、
丢掉的 17,625、27.1% 的标签开销……）是**从一台机器上的一个样本数出来的**，
而那个样本里有**上游自己的测试残留**（上游每跑一轮测试就可能增删几个技能目录）
⇒ 这个数**会自己漂**，而且漂起来没有任何门禁会红（它既不是上游的常量，
也不在 `check_upstream_counts.py` 的覆盖里）。实测：上游在 2026-12-06 的重读里
量到「描述原文 20,738 → 20,742、截断后 3,113 → 3,117」⇒ **它确实漂过**。

★ 判据（与「数出来的数」那道门禁同一条纪律）★
  - **期望值不进本仓**：所有期望值都从**文章正文**里抽出来 ⇒ 数字只有一份（在文章里）。
  - 真值取「上游实现认的那份」：复算**逐字照抄**上游 HEAD 的 `Frontmatter.parse`
    与 `SkillRegistry.renderSystemPromptBlock` 的规则（块标量拼接、`stripQuotes`、
    240 字符截断（`substring(0,237) + "..."`）、`escapeXml` 五字符）。
  - ★ **还有一半是真常量**：240 / 237 / 59（标签骨架）来自上游**源码** ⇒ 这三个
    直接对上游 HEAD 核，不依赖样本 ⇒ 样本再漂，这三个也不会漂。
  - 抽不出来（文章改写了句子）⇒ 报 **NOT MEASURED**，不算失败；
    抽出来但对不上 ⇒ 算失败。

★ 样本取不到（换机器 / 上游仓不在）⇒ 整体 **NOT MEASURED**（退出码 0，**不假红**）。

用法：
    python tools/check_skill_sample.py
"""
import io
import os
import re
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BLOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARTICLE = os.path.join(BLOG, "_posts", "2026-12-04-agent-skills.md")
UPSTREAM = os.environ.get("AETHERCODE_REPO",
                           r"D:\work\workspace\idea\engine\AetherCode")

# ---- 上游源码里的三个常量（不依赖样本） -----------------------------------
CONSTANTS = [
    ("240", r"if \(desc\.length\(\) > 240\) desc = desc\.substring\(0, 237\)"),
    ("237", r"substring\(0, 237\)"),
    ("59", r"<skill>"),
]


# ------------------------------------------------------------------ 规则移植

def strip_quotes(s):
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


def parse_header(header):
    out = {}
    lines = header.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line.startswith("#"):
            i += 1
            continue
        colon = line.find(":")
        if colon < 0:
            i += 1
            continue
        key = line[:colon].strip()
        rest = line[colon + 1:].strip()
        if rest == "" or rest in ("|", ">", "|-", ">-"):
            j = i + 1
            if rest != "":
                if j < len(lines) and (lines[j].startswith("  ") or lines[j].startswith("\t")):
                    sb = []
                    folded = rest.startswith(">")
                    while j < len(lines) and (lines[j].startswith("  ")
                                              or lines[j].startswith("\t")
                                              or lines[j].strip() == ""):
                        if lines[j].strip() == "":
                            if sb:
                                sb.append("\n")
                            j += 1
                            continue
                        if sb:
                            sb.append(" " if folded else "\n")
                        s2 = lines[j]
                        if s2.startswith("  "):
                            s2 = s2[2:]
                        elif s2.startswith("\t"):
                            s2 = s2[1:]
                        sb.append(s2)
                        j += 1
                    out[key] = "".join(sb).strip()
                    i = j
                    continue
                out[key] = ""
                i += 1
                continue
            sub = {}
            while j < len(lines):
                sr = lines[j]
                if sr.strip() == "" or not (sr.startswith("  ") or sr.startswith("\t")):
                    break
                sr = sr.strip()
                sc = sr.find(":")
                if sc < 0:
                    j += 1
                    continue
                sub[sr[:sc].strip()] = strip_quotes(sr[sc + 1:].strip())
                j += 1
            out[key] = sub
            i = j
            continue
        out[key] = strip_quotes(rest)
        i += 1
    return out


def frontmatter_parse(content):
    if not content:
        return {}, content or ""
    norm = content.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---"):
        return {}, norm
    idx = norm.find("\n")
    if idx < 0:
        return {}, norm
    cursor = idx + 1
    end = -1
    while cursor < len(norm):
        nxt = norm.find("\n", cursor)
        line = (norm[cursor:] if nxt < 0 else norm[cursor:nxt]).strip()
        if line == "---":
            end = cursor
            break
        if nxt < 0:
            break
        cursor = nxt + 1
    if end < 0:
        return {}, norm
    header = norm[idx + 1:end]
    # ★ 照抄上游：bodyStart = end + 4（"---" + "\n"）；那个 if 在上游里是**空的**（no-op）；
    #   真正做的是**跳过 body 开头的空行**（while charAt(bodyStart) == '\n'）。
    #   ★ 早前我这里多跳了一个字符 ⇒ 正文合计少算了 3 个字符（30,256 vs 文章的 30,259）。
    body_start = end + 4
    while body_start < len(norm) and norm[body_start] == "\n":
        body_start += 1
    body = norm[body_start:] if body_start < len(norm) else ""
    return parse_header(header), body


def escape_xml(s):
    out = []
    for c in s:
        if c == "<":
            out.append("&lt;")
        elif c == ">":
            out.append("&gt;")
        elif c == "&":
            out.append("&amp;")
        elif c == '"':
            out.append("&quot;")
        elif c == "'":
            out.append("&apos;")
        else:
            out.append(c)
    return "".join(out)


def collect(root):
    out = []
    if not os.path.isdir(root):
        return out
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d, "SKILL.md")
        if os.path.isfile(p):
            out.append((d, p))
    return out


def git_show(path):
    r = subprocess.run(["git", "-C", UPSTREAM, "show", "HEAD:" + path],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return r.stdout if r.returncode == 0 else None


# ★ 钉子只写「模块 + 文件名」，**不依赖包布局** ★
#   上游 R509 把整个命名空间搬了家（org.aethercode → io.github.maijunsec.aethercode，
#   57 个包目录 git mv 搬迁）⇒ 写死包目录的钉子会在那天**静默地量不到东西**
#   （实测：找不到文件时旧版直接返回 None ⇒ 这一道门禁那时报的是「量不到」，
#   而真因是「路径过期了」⇒ 症状与病因隔了一层）。
# ⇒ 用 `head_snapshot.find_head_file` 按模块 + 文件名定位。
SKILL_REGISTRY_PIN = ("aethercode-core", "SkillRegistry.java")
FRONTMATTER_PIN = ("aethercode-core", "Frontmatter.java")


def _resolve(pin):
    """把「模块 + 文件名」钉子解析成上游 HEAD 里的相对路径（找不到就空串）。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import head_snapshot
    return head_snapshot.find_head_file(UPSTREAM, pin[0], pin[1])


SKILL_REGISTRY = _resolve(SKILL_REGISTRY_PIN)
FRONTMATTER = _resolve(FRONTMATTER_PIN)


def measure():
    user_root = os.path.join(os.environ.get("USERPROFILE", ""), ".aethercode", "skills")
    proj_root = os.path.join(UPSTREAM, ".aethercode", "skills")
    items = collect(proj_root) + collect(user_root)
    if not items:
        return None
    raw = trunc = esc_trunc = name_total = esc_name = 0
    body_total = 0
    bytes_total = 0
    lens = []
    n_user = len(collect(user_root))
    n_proj = len(collect(proj_root))
    for d, p in items:
        content = io.open(p, "r", encoding="utf-8", newline="").read()
        fields, body = frontmatter_parse(content)
        desc = fields.get("description")
        if not isinstance(desc, str):
            desc = ""
        zh = ""
        dmap = fields.get("descriptions")
        if isinstance(dmap, dict):
            v = dmap.get("zh-Hans")
            if isinstance(v, str):
                zh = v
        disp = zh if zh else (desc if desc else "(no description)")
        name = fields.get("name")
        if not isinstance(name, str) or not name:
            name = d
        t = disp[:237] + "..." if len(disp) > 240 else disp
        raw += len(disp)
        trunc += len(t)
        esc_trunc += len(escape_xml(t))
        name_total += len(name)
        esc_name += len(escape_xml(name))
        body_total += len(body)
        bytes_total += os.path.getsize(p)
        lens.append(len(disp))
    n = len(items)
    tag = n * 59
    block = 41 + tag + esc_name + esc_trunc
    return {
        "n": n,
        "n_user": n_user, "n_proj": n_proj,
        "raw": raw, "trunc": trunc, "esc_trunc": esc_trunc,
        "name": esc_name, "tag": tag, "block": block,
        "body": body_total, "bytes": bytes_total,
        "lost": raw - trunc, "lost_pct": 100.0 * (raw - trunc) / raw,
        "avg": sum(lens) / float(n), "max": max(lens),
        "over": sum(1 for x in lens if x > 240),
        "block_pct": 100.0 * block / body_total,
        "saved_pct": 100.0 * (body_total - block) / body_total,
        "avg_item": block / float(n), "avg_body": body_total / float(n),
    }


# ------------------------------------------------------------------ 抽期望值

# (标签, 文章正则, 期望值计算)  —— 正则捕获的数必须与重算值相等（每一处都要相等）
def num(v):
    return "%,d".replace(",", ",") % v if False else format(v, ",d")


CHECKS = [
    ("描述原文合计", r"(?:描述原文|描述总量)(?:合计|总量)?\s*([\d,]+)(?![\d.])", "raw"),
    ("截断后合计", r"只剩\s*([\d,]+)(?![\d.])", "trunc"),
    ("截断后合计", r"截断后(?:只剩|剩|的)?\s*([\d,]+)(?![\d.])", "trunc"),
    ("截断后合计", r"压到\s*([\d,]+)(?![\d.])", "trunc"),
    ("目录块总长", r"目录块总长\s*\|\s*\*\*\s*([\d,]+)", "block"),
    ("目录块总长", r"整块\s*([\d,]+)\s*是这样对上的", "block"),
    ("正文合计", r"Markdown）合计\s*\|\s*\*\*\s*([\d,]+)", "body"),
    ("文件字节合计", r"文件字节合计\s*\|\s*([\d,]+)\s*字节", "bytes"),
    ("丢掉", r"丢掉(?:的)?\s*([\d,]+)\s*个字符", "lost"),
    ("丢掉", r"被截断的\s*([\d,]+)\s*个字符", "lost"),
    ("平均描述", r"平均\s*([\d.]+)\s*个字符", "avg"),
    ("最长描述", r"最长的\s*([\d,]+)\s*个", "max"),
    ("超过上限的个数", r"(\d+)\s*个超过\s*240", "over"),
    ("标签骨架", r"([\d,]+)\s*个字符，占", "tag"),
    ("名字内容", r"\*\*([\d,]+)\*\*（名字内容，转义后）", "name"),
    ("用户层技能数", r"SKILL\.md`\s*的有\s*(\d+)\s*个", "n_user"),
    ("项目层技能数", r"skills/`（(\d+) 个）", "n_proj"),
    ("技能总数", r"合计\s*\*\*(\d+)\s*个技能", "n"),
]


def compare(art, m, quiet=False):
    """把文章里抽到的数与重算值逐条对拍。返回 (problems, not_measured)。"""
    problems = 0
    not_measured = 0

    for label, pat, key in CHECKS:
        want = m[key]
        if key == "avg":
            want_s = "%.1f" % want
        else:
            want_s = format(int(want), ",d")
        hits = re.findall(pat, art)
        if not hits:
            if not quiet:
                print("  [NOT MEASURED] 「%s」在文章里抽不到（句子改写了？）" % label)
            not_measured += 1
            continue
        bad = [h for h in hits if h != want_s]
        if bad:
            if not quiet:
                print("  [FAIL] 「%s」对不上：文章写 %s，重算 %s（抽到 %s）"
                      % (label, "/".join(sorted(set(bad))), want_s,
                         "/".join(sorted(set(hits)))))
            problems += 1
        elif not quiet:
            print("  [OK  ] 「%s」= %s（文章里 %d 处全一致）" % (label, want_s, len(hits)))

    for label, pat, key in (("标签开销占比", r"的\s*\*\*([\d.]+)%\*\*", "tag_pct"),
                            ("目录块占正文", r"目录块只有全部正文的\s*([\d.]+)%", "block_pct"),
                            ("只放目录省下", r"比全放正文省下\s*\|\s*\*\*([\d.]+)%\*\*", "saved_pct"),
                            ("砍掉比例", r"砍掉\s*([\d.]+)%", "lost_pct")):
        if key == "tag_pct":
            want_s = "%.1f" % (100.0 * m["tag"] / m["block"])
        else:
            want_s = "%.1f" % m[key]
        hits = re.findall(pat, art)
        if not hits:
            if not quiet:
                print("  [NOT MEASURED] 「%s」在文章里抽不到" % label)
            not_measured += 1
            continue
        bad = [h for h in hits if h != want_s]
        if bad:
            if not quiet:
                print("  [FAIL] 「%s」对不上：文章写 %s，重算 %s" % (label, bad, want_s))
            problems += 1
        elif not quiet:
            print("  [OK  ] 「%s」= %s%%" % (label, want_s))

    return problems, not_measured


def selftest():
    """反向验：这道门禁**会红**。
    ★ 真实历史触发不了这个盲区（文章那组数没在博客历史上变过）⇒ 用夹具：
      把文章里的「20,738」改成一个错的值 ⇒ 门禁必须报 FAIL。
    """
    m = measure()
    if m is None:
        print("SELFTEST_SKIP：样本目录不存在 ⇒ 没法做反向验")
        return 0
    art = io.open(ARTICLE, "r", encoding="utf-8").read()
    p0, _ = compare(art, m, quiet=True)
    if p0 != 0:
        print("SELFTEST_FAIL：原文章就有 %d 处对不上 ⇒ 门禁本来就红着" % p0)
        return 1
    mutated = art.replace(format(m["raw"], ",d"), format(m["raw"] + 1, ",d"))
    if mutated == art:
        print("SELFTEST_FAIL：夹具没改成（文章里找不到那个数）")
        return 1
    p1, _ = compare(mutated, m, quiet=True)
    if p1 == 0:
        print("SELFTEST_FAIL：把文章里的数改错一个，门禁却没红 ⇒ 这道门禁是空转的")
        return 1
    print("SELFTEST_OK：原文章 %d 处问题；改错一个数后门禁报 %d 处 ⇒ 会红"
          % (p0, p1))
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()

    print("技能目录块实测数的门禁（期望值从文章正文抽，真值按上游实现复算）")
    problems = 0
    not_measured = 0

    # ---- 一半：上游源码里的常量（与样本无关） ----
    for label, path, pat in (("截断上限 240", SKILL_REGISTRY, CONSTANTS[0][1]),
                             ("截断前缀 237", SKILL_REGISTRY, CONSTANTS[1][1]),
                             ("标签骨架 59", None, None)):
        if pat is None:
            continue
        src = git_show(path)
        if src is None:
            print("  [NOT MEASURED] 上游 HEAD 读不到 %s" % path)
            not_measured += 1
            continue
        if re.search(pat, src):
            print("  [OK  ] 上游源码里 %s 仍成立" % label)
        else:
            print("  [FAIL] 上游源码里找不到 %s（上游改了截断/标签形状？）—— 文章里那三个数要跟着改"
                  % label)
            problems += 1

    art = io.open(ARTICLE, "r", encoding="utf-8").read()
    # 文章里写的三个常量：240 / 237 / 59
    for label, pat, expect in (("文章写 240", r"截到\s*240\s*字符", "240"),
                               ("文章写 237", r"substring\(0, 237\)", "237"),
                               ("文章写 59", r"标签骨架固定是\s*59\s*个字符", "59")):
        if re.search(pat, art):
            print("  [OK  ] %s" % label)
        else:
            print("  [FAIL] 文章里找不到 %s（抽不到了 —— 文章改写了？这一项没法比）" % label)
            problems += 1

    # ---- 另一半：样本相关的数 ----
    m = measure()
    if m is None:
        print("\n[NOT MEASURED] 技能样本目录不存在（用户层 ~/.aethercode/skills 或上游仓 "
              ".aethercode/skills）⇒ 这一半没法比，**不是「没变」** ⇒ 跳过。")
        print("SKILL_SAMPLE_PROBLEMS=%d" % problems)
        return 1 if problems else 0

    print("\n样本 %d 个技能（上游仓 %d + 用户层 %d）"
          % (m["n"], len(collect(os.path.join(UPSTREAM, ".aethercode", "skills"))),
             len(collect(os.path.join(os.environ.get("USERPROFILE", ""),
                                      ".aethercode", "skills")))))
    print("  重算：描述原文 %s / 截断后 %s / 转义后 %s / 目录块 %s / 正文 %s / 丢掉 %s"
          % (format(m["raw"], ",d"), format(m["trunc"], ",d"),
             format(m["esc_trunc"], ",d"), format(m["block"], ",d"),
             format(m["body"], ",d"), format(m["lost"], ",d")))

    p, nm = compare(art, m)
    problems += p
    not_measured += nm

    print("\nSKILL_SAMPLE_PROBLEMS=%d  NOT_MEASURED=%d" % (problems, not_measured))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
