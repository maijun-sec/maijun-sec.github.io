# maijun blog

站点源码仓库。产物发布在 <https://maijun-sec.github.io>。

> 站点方向：程序分析、AI Agent、软件供应链安全、网络流量分析 四个分类。
> 站点名与描述都在 `_config.yml` 里（`title` / `description`），改这两处即可换名字。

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
├── _data/                 # 站点数据：导航栏、作者、分类表、许可、i18n 词典、主题变量
│   └── categories.yml     # 站点自有：分类注册表（分类的顺序与描述以它为准）
├── _includes/             # 主题的模板片段（来自 TeXt Theme）
│   ├── masthead.html      # 站点自有：通栏报头（大站名 + 副标题 + 导航）
│   ├── article-list.html  # 主题原版 + 站点自有：条目挂过滤元数据（data-post-*）、
│   │                      #   归档页的年份分组折成 <details>（fold_by_year 开关）
│   ├── scripts/
│   │   ├── archieve.js    # 站点自有：归档页的标签筛选（折起的年份命中时要展开）
│   │   └── site/
│   │       ├── filter.js  # 站点自有：主页过滤脚本（?tag= / ?category= / ?year= / ?month=）
│   │       └── nav-fold.js # 站点自有：侧栏「按时间」按年折叠（展开/收起该年的月份）
│   └── sidebar/
│       ├── toc.html       # 主题原版 + 站点自有：多挂了一行 site-nav.html
│       └── site-nav.html  # 站点自有：左侧栏「按时间/按分类/按标签」三段导航
├── _layouts/              # 主题的页面布局（来自 TeXt Theme）
│   ├── page.html          # 主题原版 + 站点自有：报头/页脚挂在两栏之外、撤掉原细顶栏
│   ├── archive.html       # 站点自有：归档页布局（年份分组按年折叠）
│   └── taxonomy.html      # 站点自有：时间轴/分类/标签三种索引页共用一个布局
├── _sass/                 # 主题的样式源码（来自 TeXt Theme）
│   └── custom.scss        # 站点自有：侧边栏与索引页的样式（主题最后一个 @import）
├── assets/                # 主题的静态资源 + 本站图片
├── _posts/                # 文章（YAML front matter + Markdown）
├── about.md               # 关于页
├── archive.html           # 归档页（主题自带：按年分组 + 标签筛选）
├── timeline.html          # 按时间浏览（年 → 月）
├── categories.html        # 按分类浏览
├── tags.html              # 按标签浏览
├── index.html             # 首页（站点自有：引入主页过滤脚本）
├── 404.html               # 404 页
└── tools/
    ├── new_post.py        # 新文章脚手架
    ├── validate_site.py   # 静态校验器（push 前跑）
    ├── check_build.py     # 构建产物验收器（含站内链接悬空检测）
    ├── blind_review_check.py  # 文章体检：行号残留 / 乱码 / 内部编号 / 参考资料小节
    ├── check_product.py   # 产物内容验收：关键句、分类标签计数、索引页条目、索引页正文里的字面 markdown 标记
    ├── check_repo_paths.py    # 文章里引用的 AetherCode 仓内路径是否存在（口径：TS 包在仓根、Java 模块在 aethercode/ 下）
    ├── check_code_blocks.py   # 代码块是否忠实于源码（比对 AetherCode 仓 HEAD / Dependency-Track 固定快照，不受未提交改动影响）
    ├── head_snapshot.py    # 上游 HEAD 源码快照的**共用导出器**（各门禁独占前缀 + 完整性标记 + 整体改名落位）
    ├── check_blog_constants.py # 文章里引用的上游常量与工具池计数，是否与 AetherCode 仓 HEAD 的真定义一致
    ├── check_eval_closure.py  # 评测篇的可达性闭包数字（主源码文件数 / 闭包内文件数 / 哪些类在跑），与上游 HEAD 对齐
    ├── check_fence_breaks.py  # 代码围栏是否成对闭合（按 kramdown 的闭合规则）
    ├── check_dimension_counts.py  # 侧栏写的维度计数 == 主页里真能过滤出来的条数（分类/标签/年/月）
    ├── check_sidebar_fold.py  # 侧栏、时间轴与归档页的按年折叠接线自洽（按钮 / 锚点 / 默认展开的那一年 / 筛选时展开命中年份）
    ├── fetch_dependency_track.py # 取 Dependency-Track 固定 commit 的源码快照，供上面那个门禁比对
    ├── wait_deploy.py     # 轮询线上，等 GitHub Pages 重建生效（判据：线上与本地构建逐字一致）
    ├── verify_online.py   # 线上验收：每一页与本地构建逐字一致（页面清单自动发现）
    ├── verify_online_claims.py # 线上验收：本轮修正的断言（旧写法消失 / 新写法出现）
    ├── check_claims_reachable.py # 断言可达性：每条「必须消失」当年是否真存在过（防空转断言）
    ├── check_repo_refs.py  # 「本文引用的来源」里的出处 token 是否都能在仓里定位
    ├── check_gap_items.py  # 12 篇登记文章的「还没到位的」清单读数（条数 / 三态）
    ├── check_upstream_counts.py # 「数出来的数」与否定式断言：期望值不进本仓，回上游 HEAD 重算对拍
    ├── check_skill_sample.py # 技能目录块那组实测数：按上游实现复算，再与文章正文对拍
    ├── check_claim_markers.py # 断言串里带 markdown 标记（反引号）⇒ 「必须消失」那半边是隐形的
    └── check_claim_counts.py # 断言规模从 CLAIMS 现算（对外陈述只引用它的输出）+ 结构体检 + 本地核对
```

---

## 页面结构与侧边栏

### 整体结构

```
┌──────────────────────────────────────────────┐
│  通栏报头：站名 + 副标题 + 导航 + 搜索          │  ← masthead.html
├────────────┬─────────────────────────────────┤
│  左导航     │  正文                            │  ← sidebar/toc.html + site-nav.html
│  悬浮卡片   │  （右侧还有文章目录，≥1024px）      │
│  列宽 300px │                                 │
├────────────┴─────────────────────────────────┤
│  通栏页脚：作者链接 + 版权                       │  ← footer.html
└──────────────────────────────────────────────┘
```

整页是**上中下三段**：上 = 通栏报头，中 = 左导航 + 正文，下 = 通栏页脚。
报头和页脚都挂在 `_layouts/page.html` 的 `.page__viewport` **之外**（两栏之外），
所以它们横跨整个页面宽度；主题原来那条「logo + 小站名」的细顶栏已经撤掉。

### 通栏页脚（偏离主题默认）

主题原版的页脚在**正文列内部**（`.page__main-inner` 里），灰底只盖住右半边，
底部看着像被切掉一块。站点把它移到两栏之外（`.page__viewport` 之后），成为独立的第三段：

- ≥700px：页脚是一条钉在视口底部的通栏灰底，**内容跟正文列对齐**
  （`.footer` 加 `padding-left: $site-nav-rail`，灰底仍铺满整行 —— padding 在元素背景之内）；
- <700px：左栏是抽屉、不占列，页脚内容居中在整宽上，中间段改成「内容多高就多高」，
  页脚跟在**文末**，而不是压在正文尾巴上。

### 左侧栏是悬浮卡片（偏离主题默认）

主题原版的左栏是**贴边整列**：整列白底 + 一条右侧分隔线，看起来像一块焊在屏幕边上的板子。
本站改成**悬浮在左侧的卡片**（`_sass/custom.scss`）：

- 整列去掉底色和分隔线（`background: transparent` + `border-right-width: 0`）；
- 真正的卡片是里面的 `.sidebar-toc`，往里缩 `1.5rem / 1rem`，四周留白，
  圆角 12px + 细边框 + 一层很轻的阴影；
- 列宽由 `$site-nav-rail` 统一控制（当前 300px = 卡片 260px + 外边距），
  报头的左缩进和抽屉位移都引用它，**改这一处三处一起变**；
- 700px 以下进抽屉时，卡片改为贴住屏幕左边、只保留右侧圆角（`margin-left: 0`）。

改宽度时只动 `$site-nav-rail`，不要在别处再写死数字。

### 左侧栏的三维度导航

左侧栏在**全站**开启（`_config.yml` 的 `defaults` 里 `sidebar: true`，页面可用 `sidebar: false` 关掉），
由 `_includes/sidebar/site-nav.html` 渲染三段：

| 段 | 数据来源 | 落到哪 |
| --- | --- | --- |
| 按时间 | `site.posts` 按年 → 月分组 | `/?year=2026`、`/?year=2026&month=11` |
| 按分类 | `_data/categories.yml`（注册表）+ `site.categories`（计数） | `/?category=程序分析` |
| 按标签 | `site.tags` | `/?tag=数据流分析` |

三段都指向**主页并带过滤参数**，客户端把不匹配的条目隐藏掉 ——
不再跳到 `/timeline.html`、`/categories.html`、`/tags.html` 这些独立索引页。
（这些独立索引页还在，顶栏的「归档」「分类」「标签」仍指向 `/archive.html`、
`/categories.html`、`/tags.html`；要彻底去掉见文末「已知取舍」。）

过滤的实现分三处：

- `_includes/article-list.html`：给每个条目挂上
  `data-post-tags` / `data-post-categories` / `data-post-year` / `data-post-month`
  （用 `data-post-*` 而不是主题的 `data-tags`，免得和主题归档页的过滤脚本撞名）；
- `_includes/scripts/site/filter.js`：读 `?tag=` / `?category=` / `?year=` / `?month=`，
  过滤条目、挂一条「正在显示什么 + 显示全部」的提示条、无结果时给空态、
  并把左侧栏里当前生效的那一项标成高亮；
- `index.html`（站点自有）：引入上面那个脚本。`home` 布局把页面内容放在文章列表之后，
  所以脚本执行时列表已经在 DOM 里（脚本内部也等 `DOMContentLoaded`，两重保险）。

> ★ **`paginate` 必须 ≥ 全站文章数，否则过滤一定漏**（2026-12-07 加了门禁）
>
> 客户端过滤只看得到**当前这一页**的条目，而主页是分页的。
> 文章总数一旦越过 `paginate`，被挤到第二页的那些就再也过滤不出来 ——
> 形态是「侧栏写着程序分析 5 篇，点进去只显示 2 篇」，
> 而且**构建不报错、其它门禁全绿**，只有人点进去才发现。
>
> `paginate` 原本是 8。文章数到 11 之后主页只剩 8 篇，
> 而侧边栏的分类 / 标签入口是在首页上点的 —— 新文章落在第 2 页，
> 用户在首页按分类过滤时根本看不到它。于是它被一路抬上来：
> 20 → 30 → 40 → **60**。
>
> ★ 但「记得抬」是**靠记忆维持的约束**：谁记得住、谁记得住下一次。
> 所以它现在有门禁盯着：`tools/check_dimension_counts.py`
> ① 断言主页条目数 == 全站文章数（主页必须是完整列表）；
> ② 逐条比对侧栏每一行的计数与主页里**真能过滤出来**的条数，
> 分类 / 标签 / 年 / 月四个维度全查。
> 文章数逼近 `paginate` 时门禁会红，直接告诉你该把它提到多少。

三个索引页由 `_layouts/taxonomy.html` 一个布局渲染三种模式
（`page.taxonomy: timeline | categories | tags`）。

> ★ **这三个页面是 `.html` ⇒ 它们的正文不走 Markdown 转换** ★
>
> `.md` 文件会被 kramdown 处理，`.html` 只会过 Liquid ——
> 所以正文里写 `**加粗**` 会**原样显示**（页面上读起来是「标签是文章涉及的**主题词**」），
> 反引号同理。
> ⇒ 这几个页面要加粗就写 `<strong>`，要行内代码就写 `<code>`。
> ⇒ `tools/check_product.py` 会查**源文件**的正文里有没有字面 markdown 标记 ——
> 这种坏法构建不报错、别的门禁全绿，只有打开页面才看得见。

**分类与标签是两套正交的维度**：分类 = 文章属于哪个方向（少、事先定义、长期稳定），
标签 = 文章涉及哪些主题词（多、随内容增长）。文章 front matter 里的 `categories`
必须写注册表里已有的名字，否则它不会出现在分类索引里。

新增一个分类：

1. 在 `_data/categories.yml` 加一条（`name` 是文章里要用的中文名，`slug` 是锚点用的英文短横线）；
2. 文章 front matter 写 `categories: [新分类名]`（**必须是列表**）；
3. 重新构建 —— 侧边栏和 `/categories.html` 自动多出一项，**不用改任何模板**。

侧边栏的每一项都带文章数，链接指向主页的对应过滤参数；
`tools/check_build.py` 会检查这些站内链接有没有悬空。

### 「按时间」按年折叠

「按时间」是一棵 **年 → 月** 的树。文章一多侧栏就被拖得很长，所以三处按年分组都做成可折叠：

| 位置 | 实现 | 为什么这么实现 |
| --- | --- | --- |
| 左侧栏「按时间」 | 年份行里一个 `<button>`，控制该年月份子列表的 `hidden` 属性（`_includes/scripts/site/nav-fold.js`） | 年份那一行本身是过滤链接（`/?year=2026`），按钮与链接分开 —— 展开/收起与跳转互不干扰 |
| 时间轴页 `/timeline.html` | 原生 `<details>` / `<summary>`（`_layouts/taxonomy.html`） | 不依赖脚本：没 JS 也能折、键盘可达、浏览器自带语义 |
| 归档页 `/archive.html` | 同上（`_layouts/archive.html` 把 `fold_by_year` 打开，分组结构在 `_includes/article-list.html`） | 归档页本来就在按年分组，顺手与另外两处统一口径 |

三处默认口径一致：**只展开最新的一年**，更早的年份折起。
侧栏的展开状态记在 `localStorage` 里，换一页回来还是折着的；
深链优先于本地偏好 —— 地址栏带 `#y2026-m11` 时那一处会被展开，
否则浏览器会滚到一个看不见的位置。

★ **归档页多一层交叉**：它还带标签筛选（`_includes/scripts/archieve.js`），
而**折起来的内容看不见** ⇒ 筛选命中旧年份的条目时，用户会以为「那篇文章不见了」。
⇒ 所以带标签筛选时，脚本会把**有命中条目的那几年**展开；
「Show All」不动折叠状态（默认口径仍是只展开最新的一年）。
筛选脚本按 `section` 找分组 ⇒ 年份的 `<section>` 保留在外层，`<details>` 放在它里面，
隐藏分组时连年份标题一起隐藏，不会留下空壳年份。

`tools/check_sidebar_fold.py` 盯着这些不变量：折叠按钮在不在、
`aria-expanded` 与 `hidden` 是否自洽、`aria-controls` 指的 id 是否存在、
默认展开的是不是最新的一年、时间轴页每个年份列出的篇数与月份锚点是否与文章对得上、
归档页的年份分组是不是 `<details>`、它列的篇数与文章对不对得上、
以及**筛选脚本里「展开命中年份」的那段逻辑还在不在**。

### 断点：左导航常驻

主题把 `lg`(1024px) 以下一律当成「抽屉模式」——左侧栏收进汉堡按钮，
窄窗口下就看不到左导航了。**本站把左导航改成 700px 以上常驻**，
700px 以下（手机）才用抽屉。实现方式是在 `_sass/custom.scss` 里覆盖主题的抽屉规则：

- 覆盖必须与主题规则的**选择器特异性**对齐（例：`.layout--page.layout--page--sidebar .page__main`），
  否则主题那条会赢；
- 覆盖块必须排在主题规则**之后**（`custom.scss` 是 `main.scss` 最后一个 `@import`，天然满足）；
- 同理，站内自定义的抽屉位移规则要排在覆盖块**之前**，否则 700~1023px 这一段左栏会被推出屏幕。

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

# 3. 登记（**漏了这步，第 5 步必红**）
#    在 tools/check_product.py 的 CHECKS 里加一条：键 = 文章的发布路径
#    （/2026/12/21/<slug>/，由 front matter 的 date + 文件名里的 slug 决定，
#      不是文件名里的日期），值 = 若干条**散文里不带 markdown 标记**的关键句。
#    那道门禁断言「索引页文章链接数 == len(CHECKS)」，新文章不登记就会报
#    「分类条目合计 51 != 50」「索引页文章链接 51 != 50」——看不出该做什么。

# 4. 校验（push 前必跑）
python tools/validate_site.py
python tools/blind_review_check.py   # 文章正文体检
python tools/check_fence_breaks.py   # 代码围栏是否成对闭合
python tools/check_repo_paths.py     # 引用的 AetherCode 仓内路径是否存在
python tools/check_code_blocks.py    # 代码块是否忠实于 AetherCode 仓 HEAD 的源码
python tools/check_blog_constants.py # 文章里的常量与工具池计数是否与上游 HEAD 一致
python tools/check_eval_closure.py  # 评测篇的闭包数字（文件数 / 在跑的类）是否与上游 HEAD 一致
python tools/check_claims_reachable.py # 每条断言是不是活的（空转断言会报 VACUOUS）
python tools/check_repo_refs.py    # 出处小节里的每个 token 是否都能在仓里定位
python tools/check_gap_items.py   # 登记文章的缺口清单读数（条数 / 三态）
python tools/check_claim_markers.py # 断言串里有没有 markdown 标记（带标记的「必须消失」是隐形的）

# 5. 构建 + 验收
bundle exec jekyll build
python tools/check_build.py
python tools/check_product.py

# 6. 提交并推送
git add -A && git commit -m "post: 数据流分析的合流规则" && git push origin master

# 7. 等 Pages 重建 + 线上验收
python tools/wait_deploy.py             # 默认探测首页；可带页面路径，如 wait_deploy.py 2026/12/02/xxx/
python tools/verify_online.py           # 逐页核对全部页面
```

> `--categories` 只能填 `_data/categories.yml` 里已有的分类名（程序分析 / AI Agent /
> 软件供应链安全 / 网络流量分析）。填了注册表之外的名字，文章能发出来，但**不会**出现在分类索引里。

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

★ **门禁清单的「唯一一份」是 `tools/run_all_gates.py`** —— 跑它会逐道列出并说清「跑了多少道、绿几道」，少一道不会有人发现。
下面这张表是**每道门禁在做什么**的说明，**不是清单本体**；新增门禁请加到 `run_all_gates.py` 的 `LOCAL_GATES` / `ONLINE_GATES` 里。
（★ 本轮实测：这两份清单**已经漂过一次** —— `verify_online_claims.py` 只在下面这张表里，不在 `run_all_gates.py` 的线上清单里 ⇒ 「线上断言逐条核验」那一层**从来没被自动跑过**。现已补上。）

| 工具 | 查什么 | 何时跑 |
| --- | --- | --- |
| `tools/validate_site.py` | 配置、front matter、layout/include 引用、`site.data` 键、Sass 兼容、BOM、插件白名单、Gemfile 平台符号、MathJax 的 `$` 配对 | 每次改完立刻跑 |
| `bundle exec jekyll build` | Liquid 渲染、Sass 编译、分页、插件行为 | 推送前跑 |
| `tools/check_build.py` | 产物里该有的页面有没有、文章 URL 对不对、CSS 是否真编译、**站内链接有没有悬空** | 构建后跑 |
| `tools/blind_review_check.py` | 文章正文里的**行号引用**、乱码、内部迭代编号（`R###` / `Lesson ###`）、「参考资料 / 延伸阅读」小节 | 改完文章跑 |
| `tools/check_product.py` | 产物里文章标题与摘要是否正常、**关键句是否真的落到 HTML**、分类/标签计数、索引页条目数、**索引页正文里有没有字面 markdown 标记**（`.html` 页面不走 Markdown 转换，`**加粗**` 会原样显示） | 构建后跑 |
| `tools/check_repo_paths.py` | 文章里引用的 AetherCode 仓内路径是否真实存在（TS 包在仓根、Java 模块在 `aethercode/` 下，前缀写错就报）。★ **这道门禁曾经永远 `exit(0)`** ⇒ 它只把报告打出来，从不改退出码 ⇒ 上游 2026-12-24 那一轮（R509）把整个命名空间搬了家（`org.aethercode` → `io.github.maijunsec.aethercode`，9290 处逐字替换、57 个包目录 `git mv` 搬迁），我方十篇文章里 **3 处逐字源码目录路径**因此指向了不存在的目录 —— 而**门禁全绿**。⇒ 现在 **UNRESOLVED 与 MISSING_PREFIX 都让门禁红**，并明说「这次是路径过期了，不是文章说错了」；`--selftest` 用夹具证明**改名前后两条路径**（前者绿、后者红），且「有 UNRESOLVED ⇒ exit 1」 | 引用源码路径后跑 |
| `tools/check_code_blocks.py` | 代码块是否忠实于 AetherCode 仓 **HEAD** 的源码；比对 HEAD 而非工作区，别人正在改的未提交源码不会造成假红。加 `AETHERCODE_SRC=worktree` 则改比工作区 —— 用来预判「别人尚未提交的改动会打掉哪几篇文章」。文章 front matter 写 `code_source: dependency-track` 时改比 Dependency-Track 的**固定 commit 快照**（用 `tools/fetch_dependency_track.py` 取）；本地缺快照时明确列出「未校验」的块，不静默放过。除判真假，还报**紧邻省略**：块内相邻两行之间少了源码行，且被省掉的那行带行为（赋值 / 分支 / 返回）时提示人工确认 —— 省略 javadoc 与字段声明不算 | 引用源码后跑 |
| `tools/fetch_dependency_track.py` | 从 `codeload.github.com` 流式下载 Dependency-Track 某个固定 commit 的源码，只解出需要的部分（策略引擎那几个包），落地本地缓存目录 | 给依赖-track 源码的文章引用代码块之前跑一次 |
| `tools/head_snapshot.py` | **不是门禁，是三道门禁共用的「上游 HEAD 快照导出器」**（`check_code_blocks` / `check_repo_refs` / `check_upstream_counts`）。它定下五条规矩：① 每道门禁**独占**一个目录前缀，清旧快照只清自己前缀下的；② 快照目录**只读、只整体替换**（解到带进程号的临时目录再改名落位）⇒ 并发读者看到的永远是完整的一份；③ 目录内写完整性标记 ⇒「目录在、标记不在」= 半截快照，重解不当真；④ 只清「一小时前动过」的旧快照 ⇒ 不从并发读者脚下抽地毯；⑤ 临时目录带进程号 ⇒ 同一道门禁并发跑两次互不删。★ 这五条是被两次真实事故逼出来的：一次是**前缀相同**导致「清旧快照」把另一道门禁**正在解**的快照删到只剩 30 个文件（2795 个源文件只剩 30 个），而那个目录**已经存在** ⇒ 下一个门禁直接拿来用 ⇒ **静默地拿一份残缺快照去重算上游的数字**，报出一堆假的「文章对不上上游」；另一次是**同一台机器上两个会话同时跑同一道门禁**，一边 `rmtree`、另一边正走在目录里 ⇒ 读一半文件没了（`FileNotFoundError`）。★ 顺带把快照从 284 MB 降到约 30 MB（只导门禁真会读的扩展名 —— 上游跟踪着 218 MB 的 PDF）。★ **第六条规矩（2026-12-24 补）**：`find_head_file(repo, 模块, 文件名)` —— **钉上游文件只写「模块 + 文件名」，不写包目录** ⇒ 上游 R509 把 57 个包目录 `git mv` 搬了家（`org.aethercode` → `io.github.maijunsec.aethercode`）⇒ 任何写死包目录的钉子都会在那天**静默地量不到东西**，而「量不到」与「那个东西不存在」是**两个不同的结论** ⇒ 现在按模块 + 文件名定位，且**找不到必须报出来** | 由上面三道门禁自动调用 |
| `tools/check_blog_constants.py` | 文章里写死的**上游常量与工具池计数**，是否等于 AetherCode 仓 **HEAD** 里的真定义（编译器认的那份）。上游仓里可能同时存在「真定义」与「注释里写死的第二份数」——两者对不上时，博客该信真定义。比对 HEAD 而非工作区，别人正在改的未提交源码不会造成假红。表里每一条还要求**该常量名必须仍出现在某篇文章里**，否则报「表里有多余条目」——文章删了引用，表也要跟着删，免得两张表各自腐烂 | 文章里写了上游的数字就跑 |
| `tools/check_eval_closure.py` | 评测篇 §4.8 的**可达性闭包**数字：主源码文件总数、闭包内文件数、以及哪些类的构造点落在闭包内（「在跑」vs「类存在但没在跑」）。这个数**上游每加一个文件、每改一条 import 就变一次**，而正文里的数字不会跟着动 ⇒ 必须机器盯着。边规则是三条精确的：import 语句、带包前缀的全限定名写法、同包内不写 import 的引用（只按简单名匹配会把重名类全连上）。比 HEAD 不比工作区 | 改了评测篇、或上游动了源码结构后跑 |
| `tools/check_fence_breaks.py` | 代码围栏是否成对闭合（按 kramdown 的闭合规则：闭合围栏必须独占一行） | 改完文章跑 |
| `tools/check_dimension_counts.py` | 侧栏写的**维度计数**（分类 / 标签 / 年 / 月）是否等于主页里**真能过滤出来**的条数；顺带断言主页条目数 == 全站文章数（也就是 `paginate` 没被越过）。客户端过滤只看当前页，越过分页线就会漏 —— 这道门禁是那道漏的**可执行断言**，取代「记得抬 `paginate`」 | 改了 `paginate`、加了文章、改了侧栏结构后跑 |
| `tools/wait_deploy.py` | 轮询线上，等 Pages 把新提交构建出来（判据：线上与本地构建逐字一致） | 推送后跑 |
| `tools/verify_online.py` | 线上每一页与本地构建逐字一致；分类/标签计数、首页条目数 | 部署生效后跑 |
| `tools/verify_online_claims.py` | 线上文章页里**旧写法已消失、新写法已出现**（只抓文章页，不抓索引页）；断言打在**去标签正文**上 —— Jekyll 用 Rouge 给代码块做语法高亮，一行 Java 被切成几十个 `<span>`，裸字符串在原始 HTML 里不连续 | 部署生效后跑 |
| `tools/check_claims_reachable.py` | 断言**是不是活的**：`verify_online_claims.py` 的「必须消失」那一半如果写错了（比如把两个片段拼在一起、或引用了一个正文刻意保留的旧说法），**永远不会触发**——门禁显示全绿，其实没在咬。本门禁查两件事：(1) 每条「必须消失」在**该页面某个历史版本的渲染形态**里真实出现过吗（判定按渲染形态：去 markdown 强调与反引号，并把散文里的直引号按 kramdown 的规则转成智能引号）；(2) 「必须出现」在**本地构建产物**里存在吗、「必须消失」在产物里已消失吗——不用等部署就能跑 | 改完断言、构建后跑 |
| `tools/check_repo_refs.py` | 「本文引用的来源」小节里写的每个**出处 token**（类名、方法名、文件路径、文献标识）是否都能在目标仓里定位 —— 段落里的「出处」列写得对不对，机器查不了，但**引用的东西存不存在**查得了。token 解析不出来就报，不静默放过。★ **现在也核包名**（以前只核末段）：上游 R509 把整个命名空间搬了家 ⇒ **类名一个没改、末段照样查得到** ⇒ 旧版门禁全绿，而文章里 151 处逐字类路径已经指向不存在的包。⇒ 判据改成「**以本仓根包名开头**的点分串，它指的那个包必须在上游 HEAD 真实存在」：**现在的根包名从上游 HEAD 的包目录里推出来**（所有包目录的最长公共前缀 ⇒ 上游再改名这道门禁立刻知道新根是什么），**以前用过的根包名写死在 `KNOWN_ROOTS` 里**（表里那些不是当前根的 ⇒ 已退役 ⇒ 文章里再写就是过期引用）。★ **只有本仓的根包名开头才归这道门禁管** ⇒ 第三方包（`java.lang.String`、`org.slf4j.Logger`）不误报；★ **包段按「小写段 = 包、大写段 = 类/方法」切分**（把类名当包会查不出来）；★ **扫全文，不只扫出处列** —— 那 151 处里有 **14 处**在**散文与代码块**里（互操作篇的 `…bridge.BridgeClient`、工具调用篇代码块里的 `…core.profile.Profile`…）⇒ 只扫出处列就看不见它们；★ 正文**刻意引述**旧形态时，行里带「改名前 / 旧命名空间 / 旧包名」就算引述（放过，但**照样打印出来**，不静默）；`--selftest` 证明「旧命名空间 ⇒ 报出来、新命名空间与「全限定名+方法名」⇒ 放过、第三方包 ⇒ 不误报」 | 改完来源小节跑 |
| `tools/check_gap_items.py` | 上游登记表 §2.1 那张逐篇表（条数 / 已修 / 部分修 / 未修）是**从博客正文里读出来的**，而 12 篇的清单写法各不相同（编号式、删除线式、中文序号式、表格式）⇒ 「这一条算已修还是未修」本来是**读的人判断**的。本门禁把每篇的清单抽出来，给出条数与三态读数，用来**核对上游那张表**。★ 本门禁**不硬编码任何计数**（硬编码就是第二份会漂的数）；★「部分修」只认字面标记，不猜语义——猜语义的那版把「美元口径已经分叉」「没有接进生产路径」这两条**仍然开着**的项误判成已修；★ 中文粗体形态（`**一、……**`）也认**前导标签**（`**（部分修好）一、……**`），标签写在标题开头；★ **已声明的分叉**：上游 §2.1 那一列数的是**我方的标签**，上游不在我方翻标签之前改它 ⇒ 我方先翻 ⇒ 两边短暂对不上。机制留在 `check_gap_items.py` 里（声明写进 `tools/gap_declared_divergence.json`，门禁**只在博客实际读数与声明逐项相等时**才把它们折进来 ⇒ 改那一格的状态仍然红、改别的篇也仍然红 ⇒ **不是恒绿豁免**；自检里有反向验）；★ **2026-12-11 那份声明已撤**（上游把两格都跟上了 ⇒ 门禁提示「这条声明可以撤了」⇒ 删掉即可）⇒ **机制留着、清单暂时没有**：上游下次再点名要我方翻哪一格时，按同样的格式重新建一份那个文件即可 | 改了任何一篇的「还没到位的」清单后跑 |
| `tools/check_claim_markers.py` | 断言串里**带 markdown 标记**（反引号）会怎样：`check_claims_reachable.py` 的「当下性」那半边是拿**渲染后的正文**（去标签）比对的，而渲染出来**没有反引号** ⇒ 一条带反引号的「必须消失」**永远匹配不上**，是一条**隐形的**空转断言：门禁全绿，其实没在咬。（「必须出现」那半边反而会报 MISSING，所以危险的方向只有「必须消失」。）本门禁把这类串揪出来。★ 实测抓到 3 条，其中一条去掉反引号后**立刻报 PRESENT** —— 它打在了正文**刻意引述**的旧句式上（那一条的条目标题就是那句旧缺口，后面紧跟着「现在……有真正的软删」）⇒ 断言该从引述上挪开 | 改完断言后跑 |
| `tools/check_upstream_counts.py` | 文章里有一批数**不是上游的常量，而是「数出来」的**（36 个静态工具、11 次 `setPrice`、46 个 Java 文件、31 个计数器）⇒ 上游加一个工具、改一次价格表，文章里的数就悄悄过期，而没有任何门禁会红。判据：**期望值不进本仓** —— 从文章正文把数抽出来，回上游 HEAD 重算，两边对拍（数字只有一份，在文章里；真值取上游源码认的那份）。另一半盯否定式断言：剥注释后只认**贴着符号**的调用，不认「同一行里出现过就算」；并检查「没有调用方」那句有没有被 `src/main` / `主代码` / `单测` 罩住。★ 第四十三轮加了**正面断言**：否定式断言只能钉住「**没有**调用方」，而一个类**从「没有调用方」翻成「有调用方」**时（`CommandAllowlist` 被接到生产路径上）否定式那条只能删 —— 删完之后**没有任何门禁钉住新的事实**：下一个人把文章改回「没接线」，门禁照样全绿 ⇒ 正面断言把「它现在在跑」也变成机器可复跑的检查（上游事实 + 文章说法两件事一起查）。★ 第四十四轮又加了**双向集合对账**：把文章点名的那个集合与上游的集合**两边都比** —— 上游多一个计数器、或者文章多写一个不存在的符号，两边都会红。★ 这一类事实**任何单数断言都看不见**：文章说 41、上游说 42，两边各自都对，只是清单已经不同了。★ 同时把**子集划分**改成按**上游自己写的批次标记**（`MetricsCollector` 每个计数器上面的 javadoc 里第一个 `Rxxx` 就是它的批次归属），不再自己写正则白名单 —— 手写白名单算不出上游新加的那一组（实测：算不出记忆侧那三个 `memoryXxx`），门禁是绿的而文章已经过期 | 改完带数字的段落跑 |
| `tools/check_skill_sample.py` | 技能篇 §3.4 / §3.5 那一组数（描述原文 20,738、截断后 3,113、目录块 4,792、正文合计 30,259、丢掉 17,625、27.1% 的标签开销……）是**从一台机器上的一个样本数出来的**，而那个样本里有**上游自己的测试残留** ⇒ 上游每跑一轮测试，这个样本就可能增删几个技能目录，**这个数会自己漂**，而它既不是上游的常量、也不在上一道门禁的覆盖里（实测：上游在 2026-12-06 的重读里量到「20,738 → 20,742」）。本门禁按**上游自己的实现**（`Frontmatter.parse` 的块标量拼接与 `stripQuotes`、`SkillRegistry.renderSystemPromptBlock` 的 240 字符截断、`escapeXml`）复算这个样本，再与**文章正文里写的数**对拍；另有一半是**真常量**（240 / 237 / 59）直接对上游 HEAD 核，不依赖样本。★ 期望值不进本仓 —— 数字只有一份，在文章里；★ 样本取不到 ⇒ 报 NOT MEASURED 并**跳过**，不假红；★ `--selftest` 用夹具证明它**会红** | 改完技能篇的实测段落跑 |
| `tools/check_claim_counts.py` | 断言的**规模**（条目 / 必须出现 / 必须消失 / 断言元素合计 / 全局去重后）从 `CLAIMS` **现算**。★ 起因是上游指出一封对外信里写的「断言总数 677 → 687」**在任何口径里都不存在** ⇒ 真因不是算错，是**那个数本来就不该手写** —— 手写的数没有第二份可以核 ⇒ 谁都核不了 ⇒ 只能信。⇒ 于是把「手写」这个场合去掉：**对外陈述断言规模时只引用本门禁的输出**。★ 期望值不进本仓（这五个数会随文章一起变，写死就是第二份会漂的数）；★ 另做三件事：结构体检（两个列表都空 / 空串）、**同页自相矛盾**检测、以及**本地核对**（「必须出现」在文章里命中吗、「必须消失」在文章里已消失吗 —— 不用等部署）；★ 顺带报一类**隐形空转断言**：串里含 **ASCII 直双引号**的，若不在代码块里 ⇒ kramdown 的 smart quotes 会把它渲染成中文弯引号 ⇒ **线上永远匹配不上**；★ `--selftest` 用 6 种坏夹具证明它**会红** | 改完断言后跑 |

**门禁变红先分清是谁变了。** `check_code_blocks.py` 比的是 **AetherCode 仓的 HEAD**；别的会话往那个仓提交了新代码，这边就会变红——**这通常意味着文章引的源码变了，要改文章跟上，不是改门禁**。`check_blog_constants.py` 同理：上游把某个阈值改了，这边立刻报 `DIFF`，**要改的是文章里那个数**（外加门禁表里对应那一行）。改完记得把 `verify_online_claims.py` 的断言一起同步，两条纪律各管一头：

- 断言要写成**渲染后的形态**（打在去标签正文上）：markdown 的 `*D*` 渲染成 `<em>D</em>`、直双引号被 kramdown 的 smart quotes 换成弯引号——照抄源码形态会永远匹配不上，而且「必须消失」那种会**空过**（看着绿，其实没在咬）。
- 断言要打在**旧句式**上，不能打在正文刻意引述的词组上：正文为了讲清楚「我们以前写错过」而保留的旧句子，既不能当「必须出现」，也不能当「必须消失」。
- 断言还要**能触发**：一条「必须消失」如果当年就不存在（拼错了、或指的是正文刻意保留的旧说法），它永远匹配不上——这是**空过**，看着绿，其实没在咬。`check_claims_reachable.py` 查的就是这个：**拿改动前的版本确认那条串当时确实存在**。

**门禁全绿 ≠ 事实还成立。** 上面这些门禁核的是「代码块忠实」「旧写法消失、新写法出现」，**核不了「这句话本身还是不是真的」**——只有两处例外：`check_blog_constants.py` 拿上游 HEAD 的真定义核文章里的数，`check_eval_closure.py` 重算评测篇的可达性闭包；但**它们只覆盖各自表里列出来的那几十个数**，表外的数字、别的篇的现状断言，照旧没人管。文章里凡是断言 AetherCode 现状的句子（「仍然没修好」「仍然是 0」「这条没关掉」），**发布前要对着 AetherCode 仓 HEAD 重新核一遍**——上游一轮提交就能让这些句子同时过期，而十道门禁照样全绿。推论过程也一样：文章里那套「四步链条」在缺陷修掉之后只剩前三步有意义，得标成「改之前的状态」。

**修掉一个缺陷，不等于消除了它的成因**——修法本身可能留下新的残留。本轮就遇到一次：上游把「换模型后子 agent 用旧 client 执行、按新 modelId 计价」修掉了，**但工具执行器里那个 client 字段不是 `volatile`**（同一个类里另外几个运行时改写的字段都是），跨线程不保证立刻可见，原来的现象仍可能复现，只是从「每次必现」变成「偶现」。文章里写「已修」时，顺带看一眼**修法有没有把成因一起消掉**。

静态校验器**查不出**渲染期问题——那是构建器的活。
（Mermaid 与 MathJax 是**第三种**：连构建器也不出结果，只有浏览器出——见坑 10。）

内容类问题**前两个工具也查不出**——「文章写了什么」不是配置问题：
`blind_review_check.py` 在**源 Markdown 上逐行**查（不能查渲染后的 HTML，跨行会假阴性），
`check_product.py` 查产物里该出现的句子在不在。

> `blind_review_check.py` 对**真实运行时日志**里的编号是放行的，
> 例如 `R388b: branch {} already exists` 这种——那是日志原文，不是内部术语。

**Pages 重建有延迟**，推送完不等于线上已更新。
判断「线上更新了没」只有一个可靠判据：**线上页面与本地 `_site` 构建产物逐字一致**
（`wait_deploy.py` / `verify_online.py` 都用这个）。
两个具体的坑——硬编码特征串会给出假的通过、字节数与哈希永远对不上——见下面的「坑 8」。

---

## 主题升级

主题文件以「普通方式安装」整体入库，`theme` 远端保留着，随时可升：

```bash
# 新克隆的仓库需要先补上主题远端
git remote add theme https://github.com/kitian616/jekyll-TeXt-theme.git

git fetch theme master

# 先把站点自有的文件备份出来（下面这一条 checkout 会覆盖它们）
cp _sass/custom.scss /tmp/custom.scss.bak
cp _includes/sidebar/toc.html /tmp/sidebar-toc.html.bak
cp _includes/article-list.html /tmp/article-list.html.bak
cp _layouts/page.html /tmp/page.html.bak

git checkout theme/master -- _layouts _includes _sass assets
git checkout theme/master -- _data/locale.yml _data/variables.yml   # 主题数据文件

# 还原站点自有的部分
cp /tmp/custom.scss.bak _sass/custom.scss
cp /tmp/sidebar-toc.html.bak _includes/sidebar/toc.html
cp /tmp/article-list.html.bak _includes/article-list.html
cp /tmp/page.html.bak _layouts/page.html

python tools/validate_site.py
```

> `_includes/masthead.html`、`_includes/sidebar/site-nav.html`、`_includes/scripts/site/filter.js`、
> `_layouts/taxonomy.html`、`index.html` 是**站点新建**的文件，
> `git checkout theme/master` 不会碰它们；但 `_includes/article-list.html` 是主题文件、
> 上面加过过滤元数据，必须备份还原。

⚠️ **升级主题时不要覆盖这些站点自有文件**：

| 文件 | 说明 |
| --- | --- |
| `_data/navigation.yml` | 顶部导航（本站加了「分类」「标签」两项） |
| `_data/authors.yml` | 作者信息 |
| `_data/categories.yml` | 分类注册表 |
| `_layouts/page.html` | 主题原版 + 报头/页脚挂在两栏之外、撤掉原细顶栏 |
| `_layouts/taxonomy.html` | 时间轴/分类/标签索引页布局（站点新建；时间轴页按年折叠） |
| `_includes/masthead.html` | 通栏报头（站点新建） |
| `_includes/article-list.html` | 主题原版 + 条目挂 `data-post-*` 过滤元数据 |
| `_includes/scripts/site/filter.js` | 主页过滤脚本（站点新建） |
| `_includes/scripts/site/nav-fold.js` | 侧栏「按时间」按年折叠脚本（站点新建） |
| `_includes/sidebar/toc.html` | 主题原版 + 多了挂载 `sidebar/site-nav.html` 的一行 |
| `_includes/sidebar/site-nav.html` | 侧边栏三段式导航（站点新建；「按时间」按年折叠） |
| `_sass/custom.scss` | 报头/悬浮卡片侧边栏/索引页样式 + 断点覆盖（主题的同名文件只是个空壳） |
| `index.html` | 首页（站点自有：引入主页过滤脚本） |

主题升级后**必须**跑 `python tools/validate_site.py` 和 `bundle exec jekyll build`：
`validate_site.py` 会报出 include / layout 引用是否还成立，
`check_build.py` 会报出侧边栏里的链接有没有悬空。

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

### 8. 判断「线上更新了没」只能逐字比对

推送成功 ≠ 线上已更新（Pages 要重建），但**判据用错会得到假的通过**。
可靠判据只有一个：线上页面与本地 `_site` 构建产物逐字一致
（`tools/wait_deploy.py` / `tools/verify_online.py` 就是干这个的）。

两个具体坑：

- **硬编码的「特征串」不能当判据。** 上一轮提交上线后那些特征串就一直在线上，
  下一轮线上还是旧版本也会立刻报 OK。本仓库实测踩到过一次：
  分类改名那轮线上字符数比本地少 2 个字，脚本却先返回了 `DEPLOY_OK=True`。
- **字节数和哈希不能当判据。** 本地构建产物混着主题模板带进来的 CRLF，
  Pages 在 Linux 上重建出来的是 LF —— 每页字节数差 983 字节（实测），
  哈希永远不等。把 `\r\n` 归一化成 `\n` 之后，全文逐字相同。

### 9. 文章的 `date` 不能比当前时间晚

Jekyll **不会**给 `date` 在未来的文章生成页面：构建**报成功**，产物里就是没有这一篇，
没有任何警告。实测踩到过：三篇文章的 `date` 写成 17:30 / 18:20 / 19:10，
而当时系统时钟是 17:16 —— 构建成功、四个校验器全绿，但 `_site/` 里一篇都没多出来。

写新文章时把 `date` 定在**当时系统时钟之前**（同一分钟内最保险）。
写完顺手确认产物里确实多了那一页：

```bash
ls _site/2026/12/04/
```

### 10. Mermaid 与 MathJax 在**运行期**渲染——静态产物里没有结果，是正常的

全站的配图都是 Mermaid（源码是各篇 `_posts/*.md` 里的 `mermaid` 代码块），公式走 MathJax。
两者都**不在构建期出结果**：`_site/**/*.html` 里保留的是**源码块**
（`<pre><code class="language-mermaid">` 与 `$...$` 原样），
SVG 与公式 DOM 是**页面在浏览器里打开之后**才生成的。

⇒ ★ **拿 grep 去产物里找 `<svg>` / `class="MathJax"`，找到 0 个不代表渲染坏了** ——
那只是查错了阶段：拿运行期产物去量构建期产物。
（实测踩到过：静态产物里 `data-processed="true"`、`id="mermaid-…"` 都数到 0 个，看着像构建失败；
其实**本来就该是 0 个**，浏览器里五张图全都渲染正常。）

⇒ 验渲染只有一条路：**用浏览器打开产物页面**，看三件事——

1. 控制台无报错（Mermaid 的语法错误会打到 console）；
2. `svg[id^="mermaid"]` 的**个数**等于该篇 `mermaid` 代码块的个数；
3. 每张图里节点与边的文字，和源码里的**逐字一致**。

主题用的是 mermaid **8.0.0-rc.8**（CDN，见 `_data/variables.yml`）：它在**原 `<code class="language-mermaid">` 里就地渲染**，
并给它打上 `data-processed="true"` ⇒ 在 DOM 里找的是 `<code>`，不是 `<div class="mermaid">`。

### 11. mermaid 8.0.0-rc.8 的样式能力是有边界的

想给图上色时，**先按这张表确认能不能写**，别写完才发现解析报错：

| 能用 | 不能用 |
| --- | --- |
| `classDef` + `class`（按角色分色） | `%%{init: …}%%` 指令、`themeVariables`（这个版本都没有） |
| `style <节点> …`（单个节点） | `default` 语句 |
| `linkStyle <n> …`（给边分色、加粗） | `subgraph <id>[标题]`（**只认没有 id 的 `subgraph 标题`**） |
| 形状：`["x"]`、`[x]`、`((x))`、`[/x/]`、`>x]` | 形状：`([x])` 体育场、`[[x]]` 子程序、`{{x}}` 六边形 |
| 节点内 `<br/>` 换行 | 给 `subgraph` 上色（没有 id ⇒ `style` 够不着它） |

两条实测结论：

- ★ **`linkStyle` 的索引就是边的定义顺序**（第 0 条边就是源码里第一条）。
  曾经按「边在图里的位置」数过，结果 call / return 两条边染错色——**数边要按源码顺序数**。
- ★ **没有 id 的 `subgraph` 会带一个默认淡黄色的 cluster 底**（主题没有覆盖 mermaid 的 cluster 样式），
  想要「分区」的效果时，先考虑用**节点配色**表达同样的信息，而不是加 subgraph。

---

## 已知取舍

**主页过滤是客户端做的，只对当前这一页生效。** 这条限制本身没变，
但它**不再静默**：`_config.yml` 的 `paginate`（当前 60）必须 ≥ 全站文章数，
主页才是完整列表、过滤才不漏；`tools/check_dimension_counts.py` 门禁会逐条比对
「侧栏写的计数」与「主页里真能过滤出来的条数」，文章数逼近 `paginate` 时它会红
并告诉你该把 `paginate` 提到多少。

真正的服务端过滤（按维度各生成一个页面，Jekyll 的 collection 或
`jekyll-redirect-from` 之类的生成器，URL 形如 `/category/程序分析/`）
仍然没做 —— 因为用户明确要的是「过滤后的主页」，而不是另一套路由。
现在这条约束靠门禁维持，不靠记忆。

**`/timeline.html`、`/categories.html`、`/tags.html` 三个索引页还留着**，
顶栏的「分类」「标签」仍指向它们（左侧栏已经改指过滤后的主页）。
它们是「一眼看全部分类/标签」的全量视图，跟侧边栏的「快速筛某一类」不冲突。
要去掉的话：删这三个文件 + `_layouts/taxonomy.html`，并把 `_data/navigation.yml`
里的「分类」「标签」两项改成指向主页的过滤链接。

---

## 关于旧站

2022 年的旧站是 Hexo 产物，原始 markdown 源码已丢失，历史里只剩编译后的 HTML。
2026-11 起本站重建为 Jekyll + TeXt Theme，旧内容保留在 git 历史中
（`git log --oneline` 可回溯，`git show HEAD~N:path` 可取回旧文件）。

---

## 协议

文章内容采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
主题代码遵循 TeXt Theme 的 MIT 协议。
