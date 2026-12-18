// 关于页。保留一个原生说明页，既方便家长核对数据来源，
// 也避免整个小程序只剩下 web-view 被判定为纯网页打包。
Page({
  data: {
    version: '1.0.0'
  },

  onShareAppMessage() {
    const base = getApp().defaultShare();
    return { title: base.title, path: '/pages/index/index' };
  }
});
