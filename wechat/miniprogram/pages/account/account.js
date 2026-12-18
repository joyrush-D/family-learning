// 登录说明页。一期不做微信登录：web-view 内的页面拿不到 wx.login，
// 沿用网页端家庭账号体系，是最省事也最安全的做法（家庭数据不进微信身份体系）。
const { CONFIG, configured, absoluteUrl } = require('../../utils/config');

Page({
  data: {
    loginEnabled: CONFIG.share.enableWechatLogin
  },

  // 重新打开登录页：直接跳到网页的登录入口，由 H5 自己处理登录与跳转。
  reopen() {
    if (!configured()) {
      wx.showToast({ title: '请先配置网页地址', icon: 'none' });
      return;
    }
    wx.navigateTo({
      url: '/pages/webview/webview?p=' + encodeURIComponent('/'),
      fail: () => wx.showToast({ title: '打开失败，请重试', icon: 'none' })
    });
  },

  // 二期预留：原生页拿 code → 自己的后端换票 → 票据带进 H5 换会话。
  // 现在只提示未启用，不做任何网络请求。
  wechatLogin() {
    wx.showToast({ title: '微信登录尚未启用', icon: 'none' });
  },

  onShareAppMessage() {
    const base = getApp().defaultShare();
    return { title: base.title, path: '/pages/index/index' };
  }
});
