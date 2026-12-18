// 原生首页：只负责把用户送到 web-view。业务与页面视觉仍由现有 H5 决定。
const { CONFIG, configured, safePath } = require('../../utils/config');

Page({
  data: {
    configured: false
  },

  onLoad() {
    this.setData({ configured: configured() });
  },

  onShow() {
    // 从 H5 返回时可能带回了新的分享信息，这里只重置配置状态，不清空全局分享覆盖。
    if (this.data.configured !== configured()) {
      this.setData({ configured: configured() });
    }
  },

  // 统一跳转：把 H5 路径编码进 p 参数，web-view 页再还原。
  open(path) {
    if (!this.data.configured) {
      wx.showToast({ title: '请先配置网页地址', icon: 'none' });
      return;
    }
    wx.navigateTo({
      url: '/pages/webview/webview?p=' + encodeURIComponent(safePath(path)),
      fail: (err) => {
        console.warn('[reading-camp] 跳转失败', err);
        wx.showToast({ title: '打开失败，请重试', icon: 'none' });
      }
    });
  },

  openToday() {
    this.open('/');
  },

  openWrong() {
    this.open('/?tab=wrong');
  },

  openLearning() {
    this.open('/?tab=learning');
  },

  openCalendar() {
    this.open('/?page=calendar');
  },

  openReading() {
    this.open('/?page=reading');
  },

  openAccount() {
    wx.navigateTo({ url: '/pages/account/account' });
  },

  openAbout() {
    wx.navigateTo({ url: '/pages/about/about' });
  },

  // 分享：卡片落到 web-view 页并带上默认路径，好友点开直接进书单。
  onShareAppMessage() {
    const base = getApp().defaultShare();
    return {
      title: base.title,
      imageUrl: base.imageUrl,
      path: CONFIG.sharePage + '?p=' + encodeURIComponent(CONFIG.defaultPath)
    };
  },

  onShareTimeline() {
    const base = getApp().defaultShare();
    return {
      title: base.title,
      query: 'p=' + encodeURIComponent(CONFIG.defaultPath),
      imageUrl: base.imageUrl
    };
  }
});
