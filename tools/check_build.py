#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
构建产物验收 —— 在推送前检查 `_site/` 里到底生成了什么。

用法:
    python tools/check_build.py            # 检查默认的 _site/
    python tools/check_build.py --site _site

检查项:
    1.  关键页面存在（首页 / 归档 / 关于 / 404 / feed / sitemap）
    2.  每篇文章都生成了对应 URL 的页面（按 permalink 规则推导）
    3.  CSS 编译成功且非空（assets/css/main.css）
    4.  没有残留的旧站产物（如 2022/ 路径）
    5.  站内链接不悬空：HTML 里所有指向 / 的 href/src 都能在 _site 找到
    6.  文章页里 MathJax / mermaid 的脚本注入到位
    7.  中文文案生效（归档 / 关于）

退出码: 0 = 全部通过, 1 = 有 ERROR
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
from pathlib import Path

# HTML 里可能出现的静态资源属性
ATTR_RE = re.compile(r'(?:href|src)\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)

# 这些路径不作为静态文件校验（外链、锚点、协议相对、动态路由）
SKIP_PREFIX = ("http://", "https://", "//", "mailto:", "tel:", "javascript:", "data:", "#")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.checks = 0

    def check(self, ok: bool, msg: str) -> bool:
        self.checks += 1
        if not ok:
            self.errors.append(msg)
        return ok

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


# ★ front matter 的 date —— 页面 URL 的日期取自它，不是文件名 ★
FM_DATE = re.compile(r"(?m)^date:\s*(\d{4})-(\d{2})-(\d{2})")


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def permalink_for(post: Path, root: Path) -> str:
    """按本站 permalink 规则 /:year/:month/:day/:title/ 推导文章 URL。

    ★ 日期取自 **front matter 的 date**，不是文件名 ★
    站点的 permalink 是 `/:year/:month/:day/:title/` ⇒ Jekyll 用 front matter
    的 date 生成路径；文件名里的日期只是命名习惯，与 URL 无关。
    （2026-12-09 实测：发布日期重排后文件名仍带旧日期，这里若按文件名算，
      门禁会把「页面找不到」当成「构建产物不对」报出来 —— 那是量具的错，
      不是文章的问题。口径要与 check_claims_reachable / check_claim_counts 一致。）
    """
    m = re.match(r"\A\d{4}-\d{2}-\d{2}-(.+)\.(md|markdown|html)\Z", post.name)
    if not m:
        return ""
    slug = m.group(1)
    fm = FM_DATE.search(read(post))
    if fm:
        y, mo, d = fm.group(1), fm.group(2), fm.group(3)
    else:
        y, mo, d = post.name[0:4], post.name[5:7], post.name[8:10]
    return f"/{y}/{mo}/{d}/{slug}/"


def resolve(site: Path, url_path: str) -> bool:
    """站内 URL 是否对应 _site 里的真实文件。"""
    clean = urllib.parse.unquote(url_path.split("?")[0].split("#")[0])
    if clean in ("", "/"):
        return (site / "index.html").exists()
    rel = clean.lstrip("/")
    cand = site / rel
    if cand.is_file():
        return True
    if cand.is_dir() and (cand / "index.html").exists():
        return True
    # 目录形式 /foo/ -> _site/foo.html 也算命中（Jekyll 的 permalink: pretty）
    if clean.endswith("/") and (site / (rel + ".html")).exists():
        return True
    if not clean.endswith("/") and (site / (rel + ".html")).exists():
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Jekyll 构建产物验收")
    ap.add_argument("--site", default="_site", help="构建产物目录")
    ap.add_argument("--root", default=".", help="仓库根目录（用于推导文章 URL）")
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    site = Path(args.site).resolve()
    root = Path(args.root).resolve()

    rep = Report()
    print(f"验收产物: {site}\n")

    if not site.is_dir():
        print(f"错误: {site} 不存在 —— 先跑 bundle exec jekyll build", file=sys.stderr)
        return 2

    # ---------- 1. 关键页面 ----------
    for rel in ("index.html", "archive.html", "about.html", "404.html", "feed.xml", "sitemap.xml"):
        rep.check((site / rel).exists(), f"缺少 {rel}")

    # ---------- 2. 文章页面 ----------
    posts_dir = root / "_posts"
    posts = sorted(p for p in posts_dir.iterdir() if p.is_file()) if posts_dir.is_dir() else []
    for post in posts:
        if post.name.endswith(".draft.md"):
            continue  # 草稿不发布
        url = permalink_for(post, root)
        if not url:
            rep.check(False, f"_posts/{post.name}: 文件名不符合 permalink 规则")
            continue
        rep.check(resolve(site, url), f"文章未生成页面: {url}  ({post.name})")

    # ---------- 3. CSS ----------
    css = site / "assets" / "css" / "main.css"
    if rep.check(css.is_file(), "缺少 assets/css/main.css（Sass 未编译）"):
        size = css.stat().st_size
        rep.check(size > 10_000, f"assets/css/main.css 只有 {size} 字节，Sass 可能没真正编译")
        content = read(css)
        for token in (".layout--page", ".article__content", ".button"):
            rep.check(token in content, f"assets/css/main.css 里找不到 `{token}`，样式可能不完整")

    # ---------- 4. 旧站残留 ----------
    stale = site / "2022"
    rep.check(not stale.exists(), "产物里仍有旧站的 2022/ 路径 —— 旧 Hexo 文件没清干净")
    for legacy in ("atom.xml", "search.xml"):
        rep.check(not (site / legacy).exists(), f"产物里仍有旧站的 {legacy}")

    # ---------- 5. 站内链接不悬空 ----------
    html_files = list(site.rglob("*.html"))
    broken: dict[str, int] = {}
    for f in html_files:
        for raw in ATTR_RE.findall(read(f)):
            if raw.startswith(SKIP_PREFIX) or raw.startswith("#"):
                continue
            if not raw.startswith("/"):
                continue  # 相对链接，跳过（多数是相对页面的锚点）
            if not resolve(site, raw):
                broken[raw] = broken.get(raw, 0) + 1
    for url, n in sorted(broken.items(), key=lambda kv: -kv[1])[:15]:
        rep.check(False, f"站内链接悬空 {n} 次: {url}")
    if not broken:
        rep.checks += 1

    # ---------- 6. Markdown 增强 ----------
    math_posts = [p for p in posts if "mathjax: true" in read(p)]
    if math_posts:
        sample = resolve_site(site, permalink_for(math_posts[0], root))
        body = read(sample) if sample else ""
        rep.check("MathJax" in body, "开了 mathjax 的文章页里没有 MathJax 脚本")
        rep.check("mermaid" in body.lower(), "开了 mermaid 的文章页里没有 mermaid 脚本")

    # ---------- 7. 中文文案 ----------
    archive = read(site / "archive.html")
    rep.check("归档" in archive, "归档页没有出现中文「归档」—— i18n 可能没生效")
    rep.check("关于" in read(site / "index.html") or "关于" in archive, "导航里没有中文「关于」")
    rep.check("数据流分析" in archive or "数据流分析" in read(site / "index.html"), "文章标签没有出现在列表页")

    # ---------- 汇总 ----------
    print(f"检查项: {rep.checks}   产物 HTML: {len(html_files)}   文章: {len(posts)}")
    if rep.warnings:
        print(f"\n警告 {len(rep.warnings)} 条:")
        for w in rep.warnings:
            print(f"  ! {w}")
    if rep.errors:
        print(f"\n错误 {len(rep.errors)} 条:")
        for e in rep.errors:
            print(f"  x {e}")
        print("\nFAILED")
        return 1
    print("\nOK —— 构建产物验收通过")
    return 0


def resolve_site(site: Path, url_path: str) -> Path | None:
    rel = url_path.strip("/")
    for cand in (site / rel / "index.html", site / (rel + ".html"), site / rel):
        if cand.is_file():
            return cand
    return None


if __name__ == "__main__":
    raise SystemExit(main())
