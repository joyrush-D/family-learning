// 承载现有 H5 的页面。
//
// 关于 bindmessage：小程序只在「分享、组件销毁、页面跳转」这几个时机才把 H5 累积的
// postMessage 一次性推给小程序，实时通信做不到。因此这里只用来带走两类低频信息：
//   1. H5 当前路径（用于分享卡片回到同一页）
//   2. 分享标题（由 H5 侧按当前书/任务填）
// 其余业务状态仍由 H5 自己保存，避免双端状态不一致。
const { CONFIG, configured, absoluteUrl, safePath } = require('../../utils/config');

Page({
  data: {
    url: '',
    loading: true,
    // 当前 H5 路径，进入时用页面参数，之后以 H5 回传的为准。
    path: ''
  },

  onLoad(query) {
    if (!configured()) {
      this.setData({ url: '', loading: false });
      wx.showModal({
        title: '还不能使用',
        content: '请先在 utils/config.js 配置已备案的 HTTPS 域名，并在小程序后台登记为业务域名。',
        showCancel: false
      });
      return;
    }
    const path = safePath(query && query.p ? decodeURIComponent(query.p) : '');
    this.setData({ url: absoluteUrl(path), path, loading: true });
    wx.setNavigationBarTitle({ title: '一起成长' });
  },

  onMessage(event) {
    const messages = (event && event.detail && event.detail.data) || [];
    const app = getApp();
    for (const item of messages) {
      if (!item || typeof item !== 'object') continue;
      if (item.type === CONFIG.messageType.path && typeof item.path === 'string') {
        // 只接受站内相对路径，避免被 H5 带到别的站点。
        this.setData({ path: safePath(item.path) });
      }
      if (item.type === CONFIG.messageType.share) {
        app.globalData.shareOverride = {
          title: typeof item.title === 'string' && item.title ? item.title : '',
          imageUrl: typeof item.imageUrl === 'string' ? item.imageUrl : ''
        };
      }
    }
    // 收到第一条消息说明 H5 已经跑起来，可以收掉加载态。
    if (this.data.loading) this.setData({ loading: false });
  },

  // web-view 的 bindload 在部分基础库不触发，只作为兜底。
  onLoadSuccess() {
    if (this.data.loading) this.setData({ loading: false });
  },

  // 分享卡片带回当前 H5 路径，好友点开落到同一个页面。
  onShareAppMessage() {
    const base = getApp().defaultShare();
    const path = this.data.path || CONFIG.defaultPath;
    return {
      title: base.title,
      imageUrl: base.imageUrl,
      path: CONFIG.sharePage + '?p=' + encodeURIComponent(path)
    };
  },

  onShareTimeline() {
    const base = getApp().defaultShare();
    const path = this.data.path || CONFIG.defaultPath;
    return {
      title: base.title,
      imageUrl: base.imageUrl,
      query: 'p=' + encodeURIComponent(path)
    };
  }
});
