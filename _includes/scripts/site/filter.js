/* 站点自有：主页过滤
   ------------------------------------------------------------
   左侧栏的三个维度（按时间 / 按分类 / 按标签）不再跳到独立的索引页，
   而是指向主页并带上查询参数：
       /?year=2026              按年
       /?year=2026&month=11     按月
       /?category=程序分析        按分类
       /?tag=数据流分析           按标签
   这个脚本读出参数，把首页列表里不匹配的条目隐藏，并在列表上方挂一条提示。

   过滤元数据来自 _includes/article-list.html 给每个条目挂的
   data-post-tags / data-post-categories / data-post-year / data-post-month。

   ⚠️ 限制：客户端过滤只作用于**当前这一页**的条目（分页由 Jekyll 生成）。
     文章数超过 paginate（_config.yml 的 paginate，当前 60）时，翻到后面的页
     再过滤就只剩那一页的条目。
     ⇒ 「paginate ≥ 全站文章数」这条约束由 tools/check_dimension_counts.py 断言，
       越线时门禁会红并告诉你该把 paginate 提到多少。
     真要严格，得改成服务端过滤（另开按维度生成的页面）。
   ------------------------------------------------------------ */
(function () {
  'use strict';

  var KEYS = ['tag', 'category', 'year', 'month'];

  function parse(search) {
    var out = {};
    var s = (search || '').replace(/^[?#]/, '');
    if (!s) return out;
    s.split('&').forEach(function (kv) {
      if (!kv) return;
      var i = kv.indexOf('=');
      var k = i < 0 ? kv : kv.slice(0, i);
      var v = i < 0 ? '' : kv.slice(i + 1);
      try {
        out[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, ' '));
      } catch (e) {
        out[k] = v;
      }
    });
    return out;
  }

  function current() {
    var p = parse(window.location.search);
    var f = {};
    KEYS.forEach(function (k) { f[k] = (p[k] || '').trim(); });
    return f;
  }

  function sameFilter(a, b) {
    return KEYS.every(function (k) { return (a[k] || '') === (b[k] || ''); });
  }

  function run() {
    var f = current();
    if (!KEYS.some(function (k) { return f[k]; })) return;

    var list = document.querySelector('.js-article-content .article-list');
    if (!list) return;

    var items = Array.prototype.slice.call(list.querySelectorAll('.item'));

    function hasAttr(item, name, value) {
      var raw = item.getAttribute(name) || '';
      return raw.split(',').some(function (x) { return x.trim() === value; });
    }

    var shown = 0;
    items.forEach(function (item) {
      var ok = true;
      if (f.tag) ok = ok && hasAttr(item, 'data-post-tags', f.tag);
      if (f.category) ok = ok && hasAttr(item, 'data-post-categories', f.category);
      if (f.year) ok = ok && (item.getAttribute('data-post-year') === f.year);
      if (f.month) ok = ok && (item.getAttribute('data-post-month') === f.month);
      if (ok) { shown += 1; } else { item.classList.add('d-none'); }
    });

    /* 提示条：正在显示什么 + 一键回到全部 */
    var labels = [];
    if (f.category) labels.push('分类「' + f.category + '」');
    if (f.tag) labels.push('标签「' + f.tag + '」');
    if (f.year) labels.push(f.year + ' 年');
    if (f.month) labels.push(parseInt(f.month, 10) + ' 月');

    var bar = document.createElement('div');
    bar.className = 'filter-bar';

    var label = document.createElement('span');
    label.className = 'filter-bar__label';
    label.textContent = '正在显示：' + labels.join(' + ') + '（' + shown + ' 篇）';
    bar.appendChild(label);

    var reset = document.createElement('a');
    reset.className = 'filter-bar__reset';
    reset.href = window.location.pathname;
    reset.textContent = '显示全部';
    bar.appendChild(reset);

    list.parentNode.insertBefore(bar, list);

    if (shown === 0) {
      var empty = document.createElement('p');
      empty.className = 'filter-empty';
      empty.textContent = '没有符合这个条件的文章。';
      list.parentNode.insertBefore(empty, list.nextSibling);
    }

    /* 分页条对过滤后的结果没意义，藏掉 */
    var pager = document.querySelector('.layout--home');
    if (pager && pager.children.length) pager.classList.add('d-none');

    /* 左侧栏里标出当前生效的那一项 */
    Array.prototype.forEach.call(document.querySelectorAll('.site-nav__link'), function (a) {
      var href = a.getAttribute('href') || '';
      var qi = href.indexOf('?');
      if (qi < 0) return;
      var lp = parse(href.slice(qi + 1));
      var lf = {};
      KEYS.forEach(function (k) { lf[k] = (lp[k] || '').trim(); });
      if (!sameFilter(lf, f)) return;
      var row = a.closest ? a.closest('.site-nav__row') : null;
      if (row) row.classList.add('is-active');
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
})();
