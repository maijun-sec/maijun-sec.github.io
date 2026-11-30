# 程序静态分析技术笔记

站点源码仓库。产物发布在 <https://maijun-sec.github.io>。

主题：[TeXt Theme](https://github.com/kitian616/jekyll-TeXt-theme) v2.2.6（MIT）。
引入自 `master` 分支 commit `e8b5d36`（*Revert Sass @use changes for GitHub Pages compatibility*）——
该提交正是为 GitHub Pages 的 sassc 兼容而做的回退。
构建方式：**GitHub Pages 原生编译** —— push 到 `master` 分支，GitHub 自动编译发布。

---

## 目录结构

```
.
├── _config.yml            # 站点配置（标题、URL、作者、插件、默认值）
├── Gemfile                # 声明 github-pages gem（Pages 构建用）
├── _data/                 # 站点数据：导航栏、作者、许可、i18n 词典、主题变量
├── _includes/             # 主题的模板片段（来自 TeXt Theme）
├── _layouts/              # 主题的页面布局（来自 TeXt Theme）
├── _sass/                 # 主题的样式源码（来自 TeXt Theme）
├── assets/                # 主题的静态资源 + 本站图片
├── _posts/                # 文章（YAML front matter + Markdown）
├── about.md               # 关于页
├── archive.html           # 归档页
├── index.html             # 首页
├── 404.html               # 404 页
└── tools/
    ├── new_post.py        # 新文章脚手架
    └── validate_site.py   # 静态校验器（push 前跑）
```

---

## 写一篇新文章

```bash
# 1. 生成骨架（标题含中文时用 --slug 指定 URL 名）
python tools/new_post.py "数据流分析的合流规则" \
    --slug join-rule-design \
    --tags "数据流分析,精度" \
    --categories "程序分析"

# 2. 写正文
#    _posts/2026-11-30-join-rule-design.md

# 3. 校验（push 前必跑）
python tools/validate_site.py

# 4. 提交并推送
git add -A && git commit -m "post: 数据流分析的合流规则" && git push origin master
```

> **关于推送凭据**：本仓库的 `origin` 远端用的是 **HTTPS**（`https://github.com/maijun-sec/maijun-sec.github.io.git`），
> 不是 SSH。原因是这台机器上的两把 SSH 密钥（`id_ed25519` / `id_ed25519_cmdcapture`）
> 分别是 `maijun-sec/Plumb` 和 `maijun-sec/CommandCapture` 两个仓库的 deploy key，
> **对本仓库没有写权限**——直接 `git push` 会报
> `Permission to maijun-sec/maijun-sec.github.io.git denied to deploy key`
> （这条文案有误导性：它指的是「你的密钥是 deploy key，而它无权访问本仓库」，
> 并不是说本仓库配了 deploy key）。
>
> HTTPS 走 Windows 凭据管理器里已存的 GitHub 凭据，可直接推送。
> 若哪天推送失败，先执行 `git remote -v` 确认远端协议，再看
> `cmdkey /list` 里 `git:https://github.com` 那条凭据是否还在。
>
> **另一个坑：到 github.com 的链路本身不稳定。**
> 症状是 `Failed to connect to github.com port 443 after 21000 ms`。
> 实测是**两件事叠加**：
> 1. **DNS 轮换**：同一时刻 `github.com` 会解析到 `57.155.223.240` / `20.6.7.17` /
>    `20.27.177.113` 等不同 IP，其中一部分根本不通；
> 2. **链路丢包**：即使是真实 IP，同一个 IP 连上去一次成功（0.1s）、下一次就超时。
>
> 本机**没有配置任何系统代理**（WinINET / WinHTTP 均为直连），改 hosts 需要管理员权限，
> Git 2.40 也不支持 `http.curloptResolve`。
> ⇒ **唯一有效的对策就是重试**，推送脚本天然带重试即可：
>
> ```powershell
> 1..25 | ForEach-Object {
>   git push origin master
>   if ($LASTEXITCODE -eq 0) { break }
>   Start-Sleep 6
> }
> ```
>
> 判据：**只有 `github.com` 不通，而 `api.github.com` 与 Pages CDN 正常** ⇒ 是这个问题，不是断网。
> `api.github.com` 始终稳定，可用 REST API 核实远端状态而不必依赖 `git ls-remote`：
>
> ```powershell
> $h = @{ 'User-Agent'='mcode'; 'Accept'='application/vnd.github+json' }
> (Invoke-RestMethod 'https://api.github.com/repos/maijun-sec/maijun-sec.github.io/commits?sha=master' -Headers $h).Count
> ```

骨架里已经预置了三个小节，对应本站的写作三问：

| 小节 | 回答什么 |
| --- | --- |
| 问题是什么 | 现象、触发条件、为什么值得写 |
| 朴素做法会在哪里失效 | 常见写法，以及它失效的具体位置 |
| 工程解法与代价 | 可落地的做法，以及它的开销、边界与不适用场景 |

草稿用 `--draft`，文件名带 `.draft` 后缀，Jekyll 不会发布。

---

## 本地构建与预览

本仓库的 `Gemfile` 用的是 `github-pages` gem —— **和 GitHub Pages 线上跑的是同一套**
（Jekyll 3.9/3.10 + libsass 系），所以本地构建结果与线上基本等价。

### 方式一：WSL（Linux 内）—— 本机实测跑通的路径

```bash
# 一次性准备
sudo apt-get install -y ruby-full ruby-dev build-essential libssl-dev libyaml-dev zlib1g-dev
gem install bundler --no-document

# 关键：rubygems.org 直连在国内只有 ~10KB/s，必须走镜像（USTC 实测 3.4MB/s）
bundle config set --global mirror.https://rubygems.org https://mirrors.ustc.edu.cn/rubygems

# 装依赖（首次约 10 分钟，之后秒级）
cd /mnt/c/path/to/maijun-sec.github.io
bundle install

# 构建，产物在 _site/
bundle exec jekyll build

# 本地预览：<http://localhost:4000/>
bundle exec jekyll serve
```

### 方式二：Windows 原生

```powershell
winget install RubyInstallerTeam.Ruby.3.3
# 装完后重开终端，再执行：
bundle config set --global mirror.https://rubygems.org https://mirrors.ustc.edu.cn/rubygems
bundle install
bundle exec jekyll build
```

> **国内务必配镜像。** 不配的话 `bundle install` 会卡在
> `index.rubygems.org` 上表现为「进程活着但 CPU 0%、无网络连接」——
> 看起来像死锁，实际是在等 TCP 超时。

构建失败时加 `--trace`：

```bash
bundle exec jekyll build --trace
```

它会打印 Liquid 模板出错的**确切文件与行号**——这是定位渲染期问题唯一可靠的办法。

### 校验器与构建器的分工

两者查的不是同一类问题，缺一不可：

| 工具 | 查什么 | 何时跑 |
| --- | --- | --- |
| `tools/validate_site.py` | 配置、front matter、layout/include 引用、`site.data` 键、Sass 兼容、BOM、插件白名单、Gemfile 平台符号、MathJax 的 `$` 配对 | 每次改完立刻跑 |
| `bundle exec jekyll build` | Liquid 渲染、Sass 编译、分页、插件行为 | 推送前跑 |
| `tools/check_build.py` | 产物里该有的页面有没有、文章 URL 对不对、CSS 是否真编译、**站内链接有没有悬空** | 构建后跑 |

静态校验器**查不出**渲染期问题——那是构建器的活。

---

## 主题升级

主题文件以「普通方式安装」整体入库，`theme` 远端保留着，随时可升：

```bash
# 新克隆的仓库需要先补上主题远端
git remote add theme https://github.com/kitian616/jekyll-TeXt-theme.git

git fetch theme master
git checkout theme/master -- _layouts _includes _sass assets
git checkout theme/master -- _data/locale.yml _data/variables.yml   # 主题数据文件
python tools/validate_site.py
```

⚠️ 升级时**不要**覆盖本站改过的 `_data/navigation.yml`、`_data/authors.yml`——这两个是站点自己的。

---

## 几个必须知道的坑

### 1. 不要设置 `theme:` gem

本站是「普通方式安装」（主题文件已整体入库）。

```yaml
theme: jekyll-text-theme   # ❌ 不要这样
```

GitHub Pages 的安全模式**不允许加载仓库外的 gem**，这样写会让构建直接失败。

### 2. 插件必须在 Pages 白名单内

可用：`jekyll-feed`、`jekyll-paginate`、`jekyll-sitemap`、`jemoji`。
不在白名单的插件构建时会被静默忽略。`tools/validate_site.py` 会检查这一点。

### 3. Sass 只能用 `@import`，不能用 `@use`

Pages 用的是 `sassc`，不支持 `@use`。主题 master 上的
`Revert Sass @use changes for GitHub Pages compatibility` 就是为此。校验器会扫描 `_sass/`。

### 4. 文件必须是无 BOM 的 UTF-8

**BOM 会让 Jekyll 认不出 front matter**，整篇正文会被当普通内容渲染掉。

PowerShell 5.1 的 `Out-File -Encoding UTF8` 和 `Set-Content -Encoding UTF8` **都会写 BOM**，
改文件时别用它们。校验器会检查并报出来。

### 5. `tags` / `categories` 必须写成列表

```yaml
tags: 数据流分析, 精度     # ❌ 这是一个字符串，Jekyll 不会拆
tags: [数据流分析, 精度]   # ✅
```

### 6. `permalink` 被本站改过，升级主题时别覆盖

主题默认是 `permalink: date`，而 Jekyll 的 `date` 样式是
`/:categories/:year/:month/:day/:title/` —— **会把分类拼进 URL**。
主题并没有分类索引页，分类进路径既没有入口，又污染链接。

本站改成：

```yaml
permalink: /:year/:month/:day/:title/
```

这同时和旧站（Hexo）的 URL 形式保持一致。

### 7. 推送前先跑校验器

```bash
python tools/validate_site.py
```

它能在没有 Ruby 的环境里抓出大部分「构建前就能发现」的问题：
front matter 缺失/语法错误、layout 不存在、include 找不到、`site.data` 键不存在、
BOM、`@use`、插件越界、文件名与日期非法。

---

## 关于旧站

2022 年的旧站是 Hexo 产物，原始 markdown 源码已丢失，历史里只剩编译后的 HTML。
2026-11 起本站重建为 Jekyll + TeXt Theme，旧内容保留在 git 历史中
（`git log --oneline` 可回溯，`git show HEAD~N:path` 可取回旧文件）。

---

## 协议

文章内容采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
主题代码遵循 TeXt Theme 的 MIT 协议。
