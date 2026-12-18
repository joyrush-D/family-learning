/* 一起成长 · 微信与小程序适配层
 *
 * 定位：只做「环境识别 + 安全区/字号/滚动 + 分享桥接」，不碰任何业务逻辑，
 *       也不改动现有页面结构。现有 app.js / calendar.js / reading.js 不需要知道这个文件存在。
 *
 * 它做四件事：
 *   1. 判断当前是否在微信内置浏览器或小程序 web-view 中，是则给 <html> 加 wx-embed 类，
 *      让 wechat-adapter.css 生效（桌面与家庭局域网访问完全不受影响）。
 *   2. 在小程序 web-view 中按需加载微信 JSSDK，用 wx.miniProgram.postMessage 把
 *      当前页面路径和分享标题回传给小程序，供分享卡片使用。
 *   3. 提供一个分享入口：优先系统分享，其次复制链接，并提示可用微信右上角菜单。
 *   4. 暴露 window.FamilyWechat，便于脚本化冒烟测试与后续扩展。
 *
 * 说明：小程序 web-view 里拿不到 wx.login，也不支持 wx.requestPayment，
 *       所以本文件不涉及登录态与支付，登录继续沿用网页端的家庭账号体系。
 */
(function () {
  'use strict';

  var SDK = 'https://res.wx.qq.com/open/js/jweixin-1.6.0.js';

  var env = {
    wechat: false,   // 微信内置浏览器
    mini: false,     // 小程序 web-view
    sdkReady: false  // JSSDK 是否已加载，wx.miniProgram 可用
  };

  function detect() {
    try {
      var ua = navigator.userAgent || '';
      env.wechat = /MicroMessenger/i.test(ua);
      // 小程序 web-view 的 UA 里带 miniProgram；iOS 还会把 __wxjs_environment 挂在 window 上。
      env.mini = /miniProgram/i.test(ua) || window.__wxjs_environment === 'miniprogram';
    } catch (err) {
      env.wechat = false;
      env.mini = false;
    }
    return env;
  }

  function embed() {
    return env.wechat || env.mini;
  }

  // 只接受站内相对路径，避免把外部地址回传给小程序。
  function currentPath(page) {
    var name = page || (document.body && document.body.dataset ? document.body.dataset.page : '');
    if (name === 'home') {
      var grove = document.querySelector && document.querySelector('.grove3');
      var tab = grove && grove.dataset ? grove.dataset.tab : '';
      if (tab === 'wrong' || tab === 'learning') return '/?tab=' + encodeURIComponent(tab);
      return '/';
    }
    return name ? '/?page=' + encodeURIComponent(name) : '/';
  }

  var posted = { path: '', title: '' };

  function post(payload) {
    if (!env.mini || !env.sdkReady) return false;
    try {
      if (window.wx && window.wx.miniProgram && window.wx.miniProgram.postMessage) {
        window.wx.miniProgram.postMessage({ data: payload });
        return true;
      }
    } catch (err) {
      /* postMessage 失败不影响页面使用，静默忽略。 */
    }
    return false;
  }

  // 回传当前页面路径：小程序只在分享/销毁/跳转时才收取，所以这条消息是「最后一次生效」。
  function syncPath() {
    var path = currentPath();
    if (path === posted.path) return false;
    posted.path = path;
    return post({ type: 'family-path', path: path });
  }

  function syncShare(title, imageUrl) {
    if (typeof title === 'string' && title) posted.title = title;
    return post({ type: 'family-share', title: title || '', imageUrl: imageUrl || '' });
  }

  function loadSdk(callback) {
    if (!env.mini || window.wx) {
      env.sdkReady = !!(window.wx && window.wx.miniProgram);
      callback && callback(env.sdkReady);
      return;
    }
    var script = document.createElement('script');
    script.src = SDK;
    script.async = true;
    script.onload = function () {
      env.sdkReady = !!(window.wx && window.wx.miniProgram);
      callback && callback(env.sdkReady);
    };
    script.onerror = function () {
      // 加载失败只是拿不到「分享到当前页」的能力，页面本身照常可用。
      env.sdkReady = false;
      callback && callback(false);
    };
    document.head.appendChild(script);
  }

  // ---------- 分享 ----------

  function toast(message) {
    var tip = document.createElement('div');
    tip.className = 'wx-share-toast';
    tip.setAttribute('role', 'status');
    tip.textContent = message;
    document.body.appendChild(tip);
    setTimeout(function () {
      if (tip.parentNode) tip.parentNode.removeChild(tip);
    }, 2600);
  }

  function copyLink(url) {
    // 优先用异步剪贴板 API，失败时退回 execCommand，最后提示手动复制。
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(
        function () { toast('链接已复制，可粘贴到微信聊天里。'); },
        function () { legacyCopy(url); }
      );
      return;
    }
    legacyCopy(url);
  }

  function legacyCopy(url) {
    try {
      var area = document.createElement('textarea');
      area.value = url;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(area);
      toast(ok ? '链接已复制，可粘贴到微信聊天里。' : '请长按地址栏复制：' + url);
    } catch (err) {
      toast('请长按地址栏复制：' + url);
    }
  }

  function share(options) {
    var data = options || {};
    var title = data.title || document.title || '一起成长 · 家庭学习助手';
    var url = data.url || location.href;
    // 先把标题推给小程序，这样从右上角菜单分享时卡片是最新标题。
    syncShare(title, data.imageUrl || '');
    syncPath();

    if (navigator.share) {
      navigator.share({ title: title, text: data.text || '', url: url }).catch(function () {
        // 用户取消分享不算失败，不提示。
      });
      return 'system';
    }
    if (env.mini || env.wechat) {
      // 微信内无法用脚本直接调起分享面板，引导用右上角菜单。
      copyLink(url);
      return 'copy';
    }
    copyLink(url);
    return 'copy';
  }

  // ---------- 挂载 ----------

  function mount() {
    document.documentElement.classList.add('wx-embed');

    var fab = document.createElement('button');
    fab.type = 'button';
    fab.className = 'wx-share-fab';
    fab.id = 'wxShareFab';
    fab.textContent = '分享';
    fab.addEventListener('click', function () {
      // 标题按当前页面给一个可读的默认值，不读取任何家庭或孩子私有信息。
      var page = document.body && document.body.dataset ? document.body.dataset.page : '';
      var grove = document.querySelector && document.querySelector('.grove3');
      var tab = page === 'home' && grove && grove.dataset ? grove.dataset.tab : '';
      var names = { reading: '阅读与作品', home: '今天待办', calendar: '日历与课表', tasks: '收集箱', wrong: '错题本', learning: '学习进展', more: '更多' };
      share({ title: '一起成长 · ' + (names[tab] || names[page] || '家庭学习助手') });
    });
    document.body.appendChild(fab);

    // 现有页面切换时只改 body.dataset.page，不触发 popstate，这里用 MutationObserver 跟随。
    if (window.MutationObserver && document.body) {
      var observer = new MutationObserver(function () { syncPath(); });
      observer.observe(document.body, { attributes: true, attributeFilter: ['data-page'] });
    }
    syncPath();
  }

  function start() {
    detect();
    if (!embed()) return; // 桌面与局域网访问到此为止，不做任何事。
    loadSdk(function () {
      syncPath();
    });
    if (document.body) mount();
    else document.addEventListener('DOMContentLoaded', mount);
  }

  // 暴露给冒烟测试与后续扩展；页面本身不依赖它。
  window.FamilyWechat = {
    env: env,
    detect: detect,
    embed: embed,
    currentPath: currentPath,
    syncPath: syncPath,
    syncShare: syncShare,
    share: share,
    start: start
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
