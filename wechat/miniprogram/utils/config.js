// 唯一需要改动的配置文件：把 h5BaseUrl 换成你自己的已备案 HTTPS 域名。
//
// 约束说明（发布前必须满足）：
//   1. 必须是 https:// 开头的公网域名，不能是 http、IP、localhost 或局域网地址。
//      小程序 web-view 不接受自签证书，家庭局域网证书只能在手机浏览器里用。
//   2. 域名必须已在 mp.weixin.qq.com → 开发 → 开发管理 → 开发设置 中登记为「业务域名」，
//      登记时微信会校验 ICP 备案与归属（需下载校验文件放到该域名根目录）。
//   3. 域名指向的仍是现有那套 Python 应用（app.py），不改动任何后端业务接口。
const CONFIG = {
  // 现有网页版的对外地址，结尾不要带斜杠。
  h5BaseUrl: 'https://REPLACE_WITH_YOUR_DOMAIN',

  // 首页默认进入的路径。现有网页是单页应用，用 query 选择页面或首页页签：
  //   /               今天待办（默认）
  //   /?tab=wrong     错题本
  //   /?tab=learning  学习进展
  //   /?page=calendar 日历与课表
  //   /?page=reading  阅读与作品
  defaultPath: '/',

  // 分享卡片落到哪个小程序页面。web-view 页面会把 H5 内部路径带在 p 参数里，
  // 好友点开卡片后直接回到同一个 H5 路径，而不是回到首页。
  sharePage: '/pages/webview/webview',

  // 分享卡片默认值，可由 H5 通过 wx.miniProgram.postMessage 覆盖。
  share: {
    title: '一起成长 · 家庭学习助手',
    imageUrl: '',
    // 一期不做微信登录与支付；如需启用，打开下面的开关并自行补齐后端。
    enableWechatLogin: false,
    enablePayment: false
  },

  // 与 H5 侧约定的小程序通信类型，改动需同时改 wechat/h5/wechat-adapter.js。
  messageType: {
    share: 'family-share',
    path: 'family-path'
  }
};

// 未配置域名时不要静默失败：真机打开会得到白屏，排查成本很高。
function configured() {
  return /^https:\/\/[a-z0-9.-]+(:\d+)?$/i.test(CONFIG.h5BaseUrl) &&
    CONFIG.h5BaseUrl.indexOf('REPLACE_WITH_YOUR_DOMAIN') === -1;
}

// 拼接 web-view 的完整地址。只允许同源路径，避免把外部链接塞进业务页面。
function absoluteUrl(path) {
  const base = CONFIG.h5BaseUrl.replace(/\/+$/, '');
  let tail = typeof path === 'string' && path ? path : CONFIG.defaultPath;
  if (!tail.startsWith('/')) tail = '/' + tail;
  return base + tail;
}

// 从小程序页面参数里还原 H5 路径，只接受站内相对路径。
function safePath(query) {
  const raw = typeof query === 'string' ? query : '';
  if (!raw || !raw.startsWith('/')) return CONFIG.defaultPath;
  if (raw.startsWith('//')) return CONFIG.defaultPath; // 防协议相对地址跳到别的站
  return raw;
}

module.exports = { CONFIG, configured, absoluteUrl, safePath };
