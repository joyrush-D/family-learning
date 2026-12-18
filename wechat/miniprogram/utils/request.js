// 现有网页版的所有业务接口都在同一个 Python 应用里，小程序外壳本身不调用业务接口：
// 业务请求由 web-view 内的 H5 发起，因此这里不配置 request 合法域名。
//
// 本文件只在下面两种场景会被用到，都默认关闭：
//   1. 二期接入微信登录：原生页 wx.login 拿到 code 后，用它换取一次性登录票据；
//   2. 需要服务端校验域名归属或拉取配置时。
// 打开开关前，请先把接口域名加到小程序后台的 request 合法域名列表。
const { CONFIG } = require('./config');

// 把回调式 wx.* API 包成 Promise，避免回调嵌套。
function promisify(api) {
  return (options = {}) => new Promise((resolve, reject) => {
    wx[api]({
      ...options,
      success: (res) => resolve(res),
      fail: (err) => reject(err)
    });
  });
}

const login = promisify('login');
const request = promisify('request');

// 微信登录：只拿 code，不做任何业务写操作。code 需由你自己的后端换取 openid。
async function wechatCode() {
  if (!CONFIG.share.enableWechatLogin) return null;
  try {
    const res = await login({ timeout: 10000 });
    return res && res.code ? res.code : null;
  } catch (err) {
    console.warn('[reading-camp] wx.login 失败，沿用网页账号登录', err);
    return null;
  }
}

module.exports = { promisify, login, request, wechatCode };
