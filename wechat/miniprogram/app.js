// 小程序外壳入口。业务仍在 web-view 内的现有 H5，这里只做三件事：
//   1. 记录环境信息（微信版本、机型、安全区），供页面做布局兜底；
//   2. 暴露一个全局的分享默认值，避免每个页面重复写；
//   3. 域名未配置时给出明确提示，而不是白屏。
const { CONFIG, configured } = require('./utils/config');

App({
  globalData: {
    configured: configured(),
    // H5 通过 wx.miniProgram.postMessage 回传的分享信息（只有特定时机能收到，见 webview 页注释）。
    shareOverride: null,
    systemInfo: null
  },

  onLaunch() {
    if (!this.globalData.configured) {
      console.error('[reading-camp] 未配置 h5BaseUrl，请修改 utils/config.js 后重新编译');
    }
    try {
      const info = wx.getSystemInfoSync();
      this.globalData.systemInfo = {
        // safeArea 用于底部安全区，刘海屏和手势条机型都需要。
        safeArea: info.safeArea || null,
        windowHeight: info.windowHeight || 0,
        platform: info.platform || '',
        version: info.version || ''
      };
    } catch (err) {
      // 获取失败不影响使用，页面会退回 CSS 的 env(safe-area-inset-bottom)。
      this.globalData.systemInfo = null;
    }
  },

  // 统一分享默认值；页面可返回自己的对象覆盖。
  defaultShare() {
    const override = this.globalData.shareOverride || {};
    return {
      title: override.title || CONFIG.share.title,
      imageUrl: override.imageUrl || CONFIG.share.imageUrl
    };
  }
});
