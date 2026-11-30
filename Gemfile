source "https://rubygems.org"

# GitHub Pages 原生构建使用的官方 gem 集合。
# 主题文件已整体入库（普通方式安装），因此不需要 jekyll-text-theme 这个自定义主题 gem ——
# GitHub Pages 的安全模式不允许加载仓库外的 gem。
#
# 所用插件均在 Pages 白名单内：
#   jekyll-feed / jekyll-paginate / jekyll-sitemap / jemoji
gem "github-pages", group: :jekyll_plugins

# Windows 本地开发时需要（Pages 侧不需要）
gem "tzinfo-data"
# 注意：平台符号必须是 Bundler 认识的那些 —— :x64_mswin 是无效的，
# 合法写法是 :mswin64。写错会让 bundle install 和 Pages 构建直接失败。
gem "wdm", "~> 0.1.0", platforms: [:mingw, :x64_mingw, :mswin, :mswin64]
