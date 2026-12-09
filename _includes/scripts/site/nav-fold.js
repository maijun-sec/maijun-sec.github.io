/* 站点自有：左侧栏「按时间」按年折叠
   ------------------------------------------------------------
   侧栏的「按时间」是一棵 年 → 月 的树（_includes/sidebar/site-nav.html）。
   以前月份永远全展开，文章一多侧栏就被拖得很长。

   这里给每个年份加一个折叠按钮：
   - 按钮是 <button> 而不是 <a>：年份那一行本身是过滤入口（/?year=2026），
     按钮只管展开/收起该年的月份，两件事互不干扰
     （把 <a> 塞进 <summary> 会同时触发跳转与展开，所以侧栏不用 details）。
   - 展开状态记在 localStorage 里，换一页再回来还是折着的。
   - 没有 JS 时年份行照常显示，只是月份恒展开（渐进增强，不影响可用性）。

   服务端先给一个默认值：最新的一年展开，更早的年份折起；
   脚本再用 localStorage 里的偏好覆盖它。两者口径一致 ——
   「没存过偏好」与「最新的一年」展开，是同一件事。
   ------------------------------------------------------------ */
(function () {
  'use strict';

  var STORE_KEY = 'site-nav-fold-v1';

  function loadStore() {
    try {
      var raw = window.localStorage.getItem(STORE_KEY);
      var obj = raw ? JSON.parse(raw) : null;
      return (obj && typeof obj === 'object') ? obj : {};
    } catch (e) {
      /* 隐私模式 / file:// 下 localStorage 可能抛异常 —— 没有偏好而已，不影响折叠 */
      return {};
    }
  }

  function saveStore(store) {
    try {
      window.localStorage.setItem(STORE_KEY, JSON.stringify(store));
    } catch (e) {
      /* 存不进去就只是这次不记偏好 */
    }
  }

  function labelFor(year, open) {
    return (open ? '折叠 ' : '展开 ') + year + ' 年的月份';
  }

  function apply(btn, list, open) {
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) {
      list.removeAttribute('hidden');
    } else {
      list.setAttribute('hidden', '');
    }
    var label = labelFor(btn.getAttribute('data-year') || '', open);
    btn.setAttribute('aria-label', label);
    btn.setAttribute('title', label);
  }

  /* 深链：地址栏带 #y2026-m11 这种锚点时，若它落在**折起来**的年份里，
     把那一处展开 —— 否则浏览器滚过去的是一个看不见的位置。
     侧栏的月份（hidden 属性）与时间轴的年份（<details>）两种折叠都管。 */
  function revealHashTarget() {
    var hash = (window.location.hash || '').replace(/^#/, '');
    if (!hash) return;

    var target = null;
    try {
      target = document.getElementById(hash);
    } catch (e) {
      target = null;
    }
    if (!target) return;

    var node = target;
    while (node && node !== document.documentElement) {
      if (node.tagName === 'DETAILS' && !node.open) {
        node.open = true;
      }
      if (node.classList && node.classList.contains('site-nav__sublist')
          && node.hasAttribute('hidden')) {
        var btn = document.querySelector('.site-nav__fold[aria-controls="' + node.id + '"]');
        if (btn) {
          /* 走 apply：标签文案也要跟着翻，光改 aria-expanded 会留下「说展开其实展开着」 */
          apply(btn, node, true);
        } else {
          node.removeAttribute('hidden');
        }
      }
      node = node.parentNode;
    }
  }

  function run() {
    var groups = document.querySelectorAll('.site-nav__item--year');

    if (groups.length) {
      var store = loadStore();

      Array.prototype.forEach.call(groups, function (item) {
        var btn = item.querySelector('.site-nav__fold');
        var list = item.querySelector('.site-nav__sublist');
        if (!btn || !list) return;

        var year = btn.getAttribute('data-year') || '';

        /* 有偏好就用偏好，没有就沿用服务端给的状态（最新的一年展开） */
        if (Object.prototype.hasOwnProperty.call(store, year)) {
          apply(btn, list, !!store[year]);
        }

        btn.addEventListener('click', function (e) {
          e.preventDefault();
          e.stopPropagation();
          var open = btn.getAttribute('aria-expanded') === 'true';
          apply(btn, list, !open);
          store[year] = !open;
          saveStore(store);
        });
      });
    }

    /* 最后再处理锚点：深链要压过本地偏好 —— 用户是冲着那个锚点来的 */
    revealHashTarget();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
})();
