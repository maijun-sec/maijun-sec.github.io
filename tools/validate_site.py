#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
站点静态校验器 —— 在没有 Ruby/Jekyll 的环境里，提前发现构建前就能发现的错误。

用法:
    python tools/validate_site.py            # 校验当前仓库
    python tools/validate_site.py --root DIR # 指定站点根目录

检查项:
    1.  _config.yml 可解析、必需键存在
    2.  未误用 theme: gem（本站为「普通方式安装」，Pages 安全模式禁止仓库外 gem）
    3.  plugins 全部在 GitHub Pages 白名单内
    4.  所有页面/文章的 YAML front matter 可解析
    5.  layout: 引用的布局文件存在
    6.  {% include %} 引用的文件存在
    7.  site.data.<key> 引用的数据文件存在
    8.  authors.yml 中的作者键与文章的 author: 对得上
    9.  _sass 中不含 @use（Pages 的 sassc 不支持）
    10. 文章文件名符合 YYYY-MM-DD-slug.md
    11. assets/css/main.scss 带 front matter（否则不会被编译成 CSS）

退出码: 0 = 全部通过, 1 = 有 ERROR
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    print("需要 PyYAML: python -m pip install pyyaml", file=sys.stderr)
    raise SystemExit(2)

# GitHub Pages 支持的插件白名单（github-pages gem 内置）
PAGES_PLUGIN_WHITELIST = {
    "jekyll-coffeescript",
    "jekyll-commonmark-ghpages",
    "jekyll-default-layout",
    "jekyll-feed",
    "jekyll-gist",
    "jekyll-github-metadata",
    "jekyll-mentions",
    "jekyll-optional-front-matter",
    "jekyll-paginate",
    "jekyll-readme-index",
    "jekyll-redirect-from",
    "jekyll-relative-links",
    "jekyll-remote-theme",
    "jekyll-sitemap",
    "jekyll-titles-from-headings",
    "jemoji",
}

REQUIRED_CONFIG_KEYS = ["url", "title", "description", "lang", "timezone", "permalink", "plugins"]

FRONT_MATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*(\r?\n|\Z)", re.DOTALL)
# include 路径不含空格与 %, 用贪婪匹配并在空白/右花括号处自然截断
INCLUDE_RE = re.compile(r"\{%-?\s*include\s+([A-Za-z0-9_./-]+)")
DATA_RE = re.compile(r"site\.data\.([A-Za-z0-9_]+)")
POST_NAME_RE = re.compile(r"\A(\d{4})-(\d{2})-(\d{2})-(.+)\.(md|markdown|html)\Z")
PLATFORMS_RE = re.compile(r"platforms:\s*\[([^\]]*)\]")

# Bundler 认识的平台符号（bundler 2.5）。写成别的名字会让 bundle install
# 和 GitHub Pages 构建直接失败：`:x64_mswin` 是无效的，合法的是 `:mswin64`。
def _bundler_platforms() -> set[str]:
    names: set[str] = {
        "ruby", "mri", "rbx", "truffleruby", "jruby",
        "windows", "mswin", "mswin64", "mingw", "x64_mingw",
    }
    for base in ("ruby", "mri", "jruby", "windows", "mswin", "mswin64", "mingw", "x64_mingw"):
        for minor in range(18, 35):
            names.add(f"{base}_{minor}")
    return names


BUNDLER_PLATFORMS = _bundler_platforms()

LIQUID_SCAN_SUFFIXES = {".html", ".md", ".markdown"}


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


def split_front_matter(text: str) -> tuple[str | None, str]:
    """返回 (front_matter_yaml, 正文)。没有 front matter 时返回 (None, 全文)。"""
    m = FRONT_MATTER_RE.match(text)
    if not m:
        return None, text
    return m.group(1), text[m.end():]


BOM = "﻿"


def has_bom(text: str) -> bool:
    """UTF-8 BOM 会让 Jekyll 的 front matter 正则失配 —— 正文会被当成正文渲染掉。"""
    return text.startswith(BOM)


def load_yaml(raw: str, label: str, rep: Report):
    try:
        return yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        rep.check(False, f"{label}: YAML 解析失败 -> {exc}")
        return None


def collect_front_matter_files(root: Path, excluded: set[str] | None = None) -> list[Path]:
    excluded = excluded or set()
    files: list[Path] = []
    posts_dir = root / "_posts"
    if posts_dir.is_dir():
        files.extend(sorted(p for p in posts_dir.iterdir() if p.is_file()))
    for p in sorted(root.iterdir()):
        if p.is_file() and p.suffix.lower() in {".md", ".markdown", ".html"}:
            files.append(p)
    return [p for p in files if not is_excluded(rel(root, p), excluded)]


def build_exclude_set(cfg: dict) -> set[str]:
    """把 _config.yml 的 exclude 列表规范成便于匹配的集合。"""
    raw = cfg.get("exclude") or []
    if isinstance(raw, str):
        raw = [raw]
    out: set[str] = set()
    for item in raw:
        s = str(item).strip().lstrip("/")
        if s:
            out.add(s)
    return out


def is_excluded(path: str, excluded: set[str]) -> bool:
    """path 是相对仓库根的路径；判断它是否被 exclude 掉（支持通配与目录前缀）。"""
    for pat in excluded:
        if fnmatch.fnmatch(path, pat):
            return True
        if path == pat or path.startswith(pat.rstrip("/") + "/"):
            return True
    return False


def collect_liquid_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for sub in ("_layouts", "_includes"):
        d = root / sub
        if d.is_dir():
            files.extend(sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() in LIQUID_SCAN_SUFFIXES))
    posts_dir = root / "_posts"
    if posts_dir.is_dir():
        files.extend(sorted(p for p in posts_dir.iterdir() if p.is_file() and p.suffix.lower() in LIQUID_SCAN_SUFFIXES))
    return files


def rel(root: Path, p: Path) -> str:
    try:
        return str(p.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(p)


def main() -> int:
    ap = argparse.ArgumentParser(description="TeXt 站点静态校验器")
    ap.add_argument("--root", default=None, help="站点根目录（默认取脚本的上级目录）")
    args = ap.parse_args()

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    if not (root / "_config.yml").is_file():
        print(f"错误: {root} 下找不到 _config.yml", file=sys.stderr)
        return 2

    # Windows 控制台默认 GBK，强制 UTF-8 输出避免中文乱码
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    rep = Report()
    print(f"校验站点: {root}\n")

    # ---------- 1~3. _config.yml ----------
    cfg_path = root / "_config.yml"
    cfg_text = cfg_path.read_text(encoding="utf-8", errors="replace")
    rep.check(
        not has_bom(cfg_text),
        "_config.yml: 文件以 UTF-8 BOM 开头 —— 请用无 BOM 的 UTF-8 保存",
    )
    cfg_raw = cfg_text.lstrip(BOM)
    cfg = load_yaml(cfg_raw, "_config.yml", rep) or {}

    for key in REQUIRED_CONFIG_KEYS:
        rep.check(key in cfg, f"_config.yml: 缺少必需键 `{key}`")

    rep.check(
        "theme" not in cfg,
        "_config.yml: 不应设置 `theme:` —— 本站为「普通方式安装」，"
        "GitHub Pages 安全模式禁止加载仓库外的 gem（主题文件已整体入库）",
    )

    plugins = cfg.get("plugins") or []
    if isinstance(plugins, str):
        plugins = [plugins]
    for p in plugins:
        rep.check(
            p in PAGES_PLUGIN_WHITELIST,
            f"_config.yml: 插件 `{p}` 不在 GitHub Pages 白名单内，构建时会被忽略",
        )

    # ---------- 4~5. front matter 与 layout ----------
    layouts = {p.stem for p in (root / "_layouts").glob("*.html")} if (root / "_layouts").is_dir() else set()
    default_layouts = set()
    for d in (cfg.get("defaults") or []):
        vals = (d or {}).get("values") or {}
        if vals.get("layout"):
            default_layouts.add(str(vals["layout"]))

    authors_data: set[str] = set()
    authors_file = root / "_data" / "authors.yml"
    if authors_file.is_file():
        a = load_yaml(authors_file.read_text(encoding="utf-8"), "_data/authors.yml", rep)
        if isinstance(a, dict):
            authors_data = set(a.keys())

    fm_files = collect_front_matter_files(root, build_exclude_set(cfg))
    explicit_permalinks: dict[str, str] = {}
    for f in fm_files:
        r = rel(root, f)
        text = f.read_text(encoding="utf-8", errors="replace")
        if has_bom(text):
            rep.check(
                False,
                f"{r}: 文件以 UTF-8 BOM 开头 —— Jekyll 认不出 front matter，"
                f"整篇正文会被当普通内容渲染。保存时请用无 BOM 的 UTF-8",
            )
            text = text.lstrip(BOM)
        raw_fm, _ = split_front_matter(text)
        if raw_fm is None:
            rep.check(False, f"{r}: 缺少 YAML front matter")
            continue
        fm = load_yaml(raw_fm, r, rep)
        if fm is None:
            continue
        if not isinstance(fm, dict):
            rep.check(False, f"{r}: front matter 不是键值映射")
            continue

        if fm.get("permalink"):
            explicit_permalinks[str(fm["permalink"])] = r

        layout = fm.get("layout")
        if layout:
            rep.check(str(layout) in layouts, f"{r}: layout `{layout}` 在 _layouts/ 中不存在")
        elif f.parent.name == "_posts":
            rep.check(
                "article" in default_layouts,
                f"{r}: 文章未声明 layout，且 _config.yml 的 posts 默认值里也没有 article",
            )

        author = fm.get("author")
        if author and authors_data:
            rep.check(
                str(author) in authors_data,
                f"{r}: author `{author}` 在 _data/authors.yml 中不存在",
            )

        # tags/categories 必须是列表：写成 "a, b" 会被当成一个整体条目
        for key in ("tags", "categories"):
            val = fm.get(key)
            if isinstance(val, str):
                rep.check(
                    False,
                    f'{r}: `{key}` 是字符串而非列表 —— Jekyll 不会按逗号拆分，'
                    f'会生成一个名为 "{val}" 的条目。请写成 [{val}] 或 YAML 列表',
                )

        # 数学公式的行内 $ 必须配对，否则 MathJax 会把后续正文一起吞掉
        if fm.get("mathjax") is True:
            body = split_front_matter(text)[1]
            prose = re.sub(r"```[\s\S]*?```", "", body)      # 去掉围栏代码块
            prose = re.sub(r"`[^`\n]*`", "", prose)            # 去掉行内代码
            dollars = prose.count("$")
            rep.check(
                dollars % 2 == 0,
                f"{r}: 正文里有 {dollars} 个未配对的 $ —— MathJax 会把 $ 之后的正文"
                f"当成公式解析，导致整篇文章渲染错乱",
            )

        # ---------- 8. 文章文件名 ----------
        if f.parent.name == "_posts":
            m = POST_NAME_RE.match(f.name)
            if not rep.check(m is not None, f"{r}: 文章文件名应为 YYYY-MM-DD-slug.md"):
                continue
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
            rep.check(1 <= month <= 12, f"{r}: 月份非法 {month}")
            rep.check(1 <= day <= 31, f"{r}: 日期非法 {day}")

    # ---------- 6~7. include 与 site.data ----------
    for f in collect_liquid_files(root):
        r = rel(root, f)
        text = f.read_text(encoding="utf-8", errors="replace")
        for inc in set(INCLUDE_RE.findall(text)):
            target = root / "_includes" / inc
            if not target.exists():
                alt = root / "_includes" / (inc + ".html")
                rep.check(
                    alt.exists(),
                    f"{r}: `{{% include {inc} %}}` 在 _includes/ 中不存在",
                )
        for key in set(DATA_RE.findall(text)):
            rep.check(
                (root / "_data" / f"{key}.yml").exists(),
                f"{r}: 引用了 site.data.{key}，但 _data/{key}.yml 不存在",
            )

    # ---------- 9. sass 兼容 ----------
    sass_dir = root / "_sass"
    if sass_dir.is_dir():
        for f in sass_dir.rglob("*.scss"):
            if "@use" in f.read_text(encoding="utf-8", errors="replace"):
                rep.check(False, f"_sass/{rel(sass_dir, f)}: 含 `@use` —— GitHub Pages 的 sassc 不支持，需改用 @import")

    # ---------- 10. _data 全部可解析 ----------
    data_dir = root / "_data"
    if data_dir.is_dir():
        for f in sorted(data_dir.glob("*.yml")):
            load_yaml(f.read_text(encoding="utf-8", errors="replace"), f"_data/{f.name}", rep)

    # ---------- 11. Gemfile 的 platforms 符号必须合法 ----------
    # 写错平台名会让 bundle install 和 GitHub Pages 构建**直接失败**，
    # 而且报错信息离出错行很远，很容易查半天。
    gemfile = root / "Gemfile"
    if gemfile.is_file():
        gem_text = gemfile.read_text(encoding="utf-8", errors="replace")
        for group in PLATFORMS_RE.findall(gem_text):
            for sym in re.findall(r":([A-Za-z0-9_]+)", group):
                rep.check(
                    sym in BUNDLER_PLATFORMS,
                    f"Gemfile: platforms 里出现了无效的平台符号 `:{sym}`。"
                    f"合法的写法是 :mswin64（不是 :x64_mswin）。"
                    f"这会让 bundle install 与 Pages 构建直接失败",
                )

    # ---------- 12. main.scss ----------
    main_scss = root / "assets" / "css" / "main.scss"
    if main_scss.is_file():
        raw_fm, _ = split_front_matter(main_scss.read_text(encoding="utf-8", errors="replace"))
        rep.check(raw_fm is not None, "assets/css/main.scss: 缺少 front matter，Jekyll 不会把它编译成 CSS")
    else:
        rep.warn("assets/css/main.scss 不存在，站点将没有样式")

    # ---------- 13. 导航链接必须有显式 permalink 的页面对应 ----------
    # Jekyll 对「页面」也会套用全局 permalink 风格：设了自定义 permalink 之后，
    # archive.html 会被生成成 /archive/ 而不是 /archive.html，导航链接就悬空了。
    nav_urls: set[str] = set()
    nav_file = root / "_data" / "navigation.yml"
    if nav_file.is_file():
        nav = load_yaml(nav_file.read_text(encoding="utf-8", errors="replace"), "_data/navigation.yml", rep)
        if isinstance(nav, dict):
            for item in nav.get("header") or []:
                if not isinstance(item, dict):
                    continue
                u = str(item.get("url") or "")
                if u.startswith("/") and not u.endswith("/"):
                    nav_urls.add(u)
    paths_cfg = cfg.get("paths") or {}
    for key in ("archive", "rss"):
        u = str(paths_cfg.get(key) or "")
        if u.startswith("/") and u.endswith((".html", ".xml")):
            nav_urls.add(u)

    for u in sorted(nav_urls):
        rep.check(
            u in explicit_permalinks,
            f"导航/配置里的 `{u}` 没有对应「显式声明 permalink」的页面 —— "
            f"Jekyll 会按全局 permalink 风格改写页面 URL，链接会悬空。"
            f"请在该页面的 front matter 里写明 `permalink: {u}`",
        )

    # ---------- 汇总 ----------
    print(f"检查项: {rep.checks}   文章/页面: {len(fm_files)}")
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
    print("\nOK —— 静态校验全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
