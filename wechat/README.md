# 一起成长 · 微信端发布方案与交付说明

把现有网页版（学校阅读项目：书单、阅读作品、印章与兑现）最快做到「可发布」的微信端形态。
**不改变任何业务功能、不改页面视觉、不引入付费依赖**，现有页面和接口原样复用。

---

## 0. 一句话结论

推荐 **「原生外壳 + web-view 承载现有 H5」**，而不是重写原生小程序。
小程序只新增 4 个原生页面（入口 / 承载 / 登录说明 / 关于），业务全部走现有网页。
工时从「数周重写」降到「配好域名即可提审」，视觉与业务逻辑零改动。

唯一的硬门槛在**域名和主体**，不在代码（见 §1.4）。

---

## 1. 方案选型

### 1.1 两条路线对比

| 维度 | A. WebView 套壳（本次交付） | B. 改造为原生小程序 |
|---|---|---|
| 工时 | **1–2 人天**（壳 + 适配层，本次已完成） | 15–25 人天，且每次网页版迭代要同步改两套 |
| 改动范围 | 新增壳与适配层；网页端只加了 2 行引用 | `app.js` 168KB + 10 个模块共 420KB 模板字符串渲染、几十个 `<dialog>` 表单全部要重写成 WXML/WXSS |
| 首屏性能 | 中小屏约 2–4s（小程序启动 + H5 首屏） | 约 1–1.5s |
| 资源体积 | JS 420KB / gzip 136KB（已有 gzip 缓存，二次打开明显快） | 分包后可更低，但需拆分 |
| 视觉一致性 | **100% 一致**，就是同一个页面 | 需要逐屏还原，必然有偏差 |
| 审核风险 | **中**：纯网页打包是常见驳回理由 | 低 |
| 后续维护 | 网页版改一次，两端同时生效 | 两套代码长期并行 |
| 付费依赖 | 无 | 无 |

### 1.2 能力限制对比（这一节决定了很多取舍）

| 能力 | A. WebView 套壳 | B. 原生小程序 |
|---|---|---|
| 微信登录 `wx.login` | **web-view 内不可用**。只能由原生页拿 code，再由自有后端换成票据 | 完整可用 |
| 支付 `wx.requestPayment` | **web-view 内不可用** | 完整可用 |
| 分享 | web-view **页面**可用 `onShareAppMessage` / `onShareTimeline`；H5 内部的 JS-SDK 自定义分享需公众号 + 签名，门槛高 | 完整可用 |
| 微信 JS-SDK 其他接口 | web-view 内需引入 JSSDK 才能用 `wx.miniProgram.*` | 不适用 |
| 后台接口 | H5 直连现有 Python 应用，**合法域名不用在小程序后台再配一遍** | 每个接口域名都要配 request 合法域名 |

本项目**没有支付**，所以套壳最大的短板（支付）不影响；登录继续用现有家庭账号，也不依赖微信身份。
这两点让 A 路线的代价大幅下降。

### 1.3 推荐方案与理由

推荐 A，并且在 A 内部做了三处「防驳回」设计：

1. **启动页是原生页，不是 web-view 页** —— 首页提供入口、状态提示与说明，不是一进来就是空白网页。
2. **保留 3 个原生页面**（首页 / 登录说明 / 关于与数据说明），web-view 只承载业务，避免被判定为「整个小程序只有一个网页」。
3. **H5 侧适配层只在微信环境生效** —— 桌面和家庭局域网访问一条规则都不命中，现有体验零变化（有回归测试保证）。

理由汇总：业务与视觉零改动（满足约束）> 首屏慢 1–2 秒；维护成本是长期项，比一次性性能收益更重要；
本项目不需要微信登录与支付，套壳的能力缺口刚好落在用不上的地方。

### 1.4 硬门槛：不满足就上不了（与代码无关）

| 门槛 | 说明 |
|---|---|
| **非个人主体小程序** | 个人类型小程序不支持使用 `web-view` 组件。需要用企业 / 个体工商户 / 组织主体的 AppID。 |
| **已 ICP 备案的公网 HTTPS 域名** | web-view 只接受 https、不接受 IP、不接受自签证书；域名必须已在小程序后台登记为「业务域名」（登记时需下载校验文件放到站点根目录）。 |
| **类目与内容匹配** | 教育相关类目在部分主体下需要资质。请在 mp 后台按实际主体核对可选类目，不要想当然。 |

如果你的域名还没备案，或者只有个人主体，那**先发「微信内 H5」**（把 HTTPS 地址直接发到群里、收藏或挂在公众号菜单），不需要 AppID、不需要审核、当天可用；
本文交付的适配层对这条路径同样生效，备案完成后再把小程序壳填域名提审即可，不用返工。

---

## 2. 已交付的项目结构

```
wechat/
├── README.md                      本文件
├── miniprogram/                   微信小程序壳（用微信开发者工具打开这一层）
│   ├── app.json                   页面路由、窗口、安全区与 sitemap
│   ├── app.js / app.wxss          启动检查、分享默认值、全局样式
│   ├── project.config.json        AppID 占位，需替换
│   ├── sitemap.json               不索引家庭私有内容
│   ├── utils/config.js            ★ 唯一要改的配置：H5 域名、默认路径、分享默认值
│   ├── utils/request.js           wx.*  Promise 封装；微信登录开关默认关闭
│   └── pages/
│       ├── index/     原生入口首页（书单 / 今天 / 日历入口）
│       ├── webview/   承载现有 H5，收 H5 回传的路径与分享标题
│       ├── account/   登录说明、常见打不开的原因
│       └── about/     关于与数据说明
├── h5/
│   ├── wechat-adapter.js          环境识别、安全区、分享桥接（只在微信内生效）
│   └── wechat-adapter.css         安全区 / 字号锁定 / 滚动 / 点击区（只在微信内生效）
└── tools/
    ├── check_miniprogram.js       本地构建校验（无开发者工具也能跑）
    └── smoke_h5.js                四条核心路径冒烟测试
```

---

## 3. 需要你改的地方（只有两处）

**① 域名** —— `wechat/miniprogram/utils/config.js`：

```js
h5BaseUrl: 'https://REPLACE_WITH_YOUR_DOMAIN',   // 改成已备案的 HTTPS 域名
```

**② AppID** —— `wechat/miniprogram/project.config.json`：

```json
"appid": "REPLACE_WITH_YOUR_APPID",
```

未配置域名时首页会明确提示并禁用入口，不会白屏（这是故意的，方便排查）。

---

## 4. 移动端适配做了什么

原则是**只做「不挡住内容、不误触、不缩放」，不动配色与排版**：

- **安全区**：`viewport-fit=cover` + `env(safe-area-inset-*)`，处理刘海屏、手势条、小程序右上角胶囊；
  弹窗底部按钮、`#toast`、分享按钮都做了避让。
- **字号**：`text-size-adjust: 100%` 锁住微信「字体大小」设置；输入框强制 ≥16px，避免 iOS 聚焦时整页放大。
- **滚动**：`-webkit-overflow-scrolling: touch` 走系统惯性滚动；`overscroll-behavior-y: contain` 避免下拉露出「该网页由…提供」。
- **点击**：去掉触屏点击高亮；触屏下取消 hover 残留；长按封面与标题不弹系统菜单（输入框内保留，方便复制）。
- **窄屏**：`pre` / 原文 / 表格在 ≤420px 时内部横向滚动，不撑破整页。
- **性能**：不新增任何前端库，不新增字体与图片；现有 JS 已是单文件合并 + gzip 缓存（136KB gzip）。

**没有做**的：不重写任何页面、不改配色与间距、不引入 UI 框架、不改业务接口。

---

## 5. 登录与用户体系：如何复用现有账号

**一期（本次交付）：完全复用网页端账号体系，不做微信登录。**

- 打开后网页会先显示家庭登录页，用家里一直在用的**家庭账号 + 密码**登录；
  登录在这台设备保持约半年，之后会提示重新登录，已填写内容保留在页面上。
- 小程序不保存密码、不读取微信昵称，不把孩子资料接入微信身份体系。
- 退出走网页端「更多 → 退出这台设备」。
- 后端鉴权沿用现有 Cookie `family_parent_session` 与 `X-Family-Token` 头，接口一行没改。

**为什么不在一期做微信登录**：web-view 内拿不到 `wx.login`，必须原生页拿 code → 自有后端换票据 → 票据带进 H5 换会话，
需要新增后端接口；而家庭数据的访问控制本身就是账号密码，接微信身份属于额外风险，收益不大。

**二期如果要做（未启用，已预留开关）**：

1. 原生页 `wx.login()` 拿 code → 你自己的后端用 `appid + secret + code` 换 openid；
2. 后端把 openid 与家庭账号做一次绑定（需家长在家庭设置里确认，不要静默绑定）；
3. 签发**一次性、短时效**登录票据，作为 URL 参数带进 web-view；
4. H5 用票据换取会话 Cookie 后立刻从 URL 中清除（避免票据留在分享链接里）。
5. 打开 `utils/config.js` 的 `enableWechatLogin`，并实现 `utils/request.js` 里的请求。

无论哪种方式，**孩子账号与家长账号保持分离**，现有的孩子邀请 / 会话机制不动。

---

## 6. 验证：步骤与结果清单

### 6.1 本地构建校验（小程序）

```bash
node wechat/tools/check_miniprogram.js
```

| 检查项 | 结果 |
|---|---|
| 7 个 JSON 配置可解析 | 通过 |
| 7 个 JS 语法可解析 | 通过 |
| app.json 声明的 4 个页面，js/json/wxml/wxss 齐全 | 通过 |
| 无孤儿页面、启动页不是 web-view 页、sitemapLocation 有效 | 通过 |
| web-view 未硬编码地址 | 通过 |
| AppID / 域名占位符提醒 | 已提示（发布前需替换） |

> 说明：真机编译与真机预览必须在**微信开发者工具**里做（本环境无法安装）。上面的脚本覆盖了能静态查出的全部问题，
> 填补后工具里应能直接编译通过。

### 6.2 H5 核心路径冒烟

```bash
node --test wechat/tools/smoke_h5.js
node --test test_reading_ui.js     # 回归：阅读模块原有测试 5/5 通过
```

| # | 路径 | 断言 | 结果 |
|---|---|---|---|
| 1 | 首页书单进入 | 首页阅读卡片含 `data-page="reading"` 入口并显示进行中约定数 | 通过 |
| 2 | 阅读页书单渲染 | 书架 `reading-shelf`、四个视图切换、新建入口、印章小铺均在 | 通过 |
| 3 | 阅读页翻页 | 切到「已完成」不再显示进行中的书并给空态；切「全部」能看到 | 通过 |
| 4 | 进度记录与提交 | POST `/api/reading/submit`，带 `X-Family-Token` 与 `request_key`；失败时**保留同一请求编号且不重发** | 通过 |
| 5 | 分享（小程序内） | `wx.miniProgram.postMessage` 收到 `family-path` 与 `family-share`；换页后回传新路径；生成分享入口 | 通过 |
| 6 | 分享降级（微信内） | 无系统分享时复制链接并给家长提示，不静默失败 | 通过 |
| 7 | 回归：非微信环境 | 不加 `wx-embed` 类、不插入按钮 —— 桌面视觉不变 | 通过 |
| 8 | 适配样式 | 括号配对；不存在作用于非微信环境的全局样式 | 通过 |

### 6.3 网页端服务冒烟（真实启动）

```bash
FAMILY_DATA=<临时目录> PORT=8791 python3 app.py
curl -i http://127.0.0.1:8791/wechat-adapter.js
```

| 检查 | 结果 |
|---|---|
| `app.py` 语法（改动了 STATIC） | 通过 |
| `/` 首页含新增的 css/js 引用 | 通过 |
| `/wechat-adapter.js` → 200 `text/javascript` | 通过 |
| `/wechat-adapter.css` → 200 `text/css` | 通过 |
| `/`、`/app.bundle.js`、`/ui.css` 原有资源仍 200 | 通过 |

### 6.4 还需要在真机上做（本环境做不到，属于待办）

- 微信开发者工具：导入 `wechat/miniprogram` → 编译 → 真机预览。
- iPhone / Android 微信内：打开、登录、书单、提交作品、分享卡片、后台切回。
- 弱网与首次打开：确认加载态遮罩不会出现长时间空屏。

---

## 7. 发布清单

### 7.1 需要你准备的东西

| 项目 | 要求 | 状态 |
|---|---|---|
| 小程序 AppID | **非个人主体**（个人主体不支持 web-view） | 待你提供，填 `project.config.json` |
| HTTPS 域名 | 已 ICP 备案、证书有效、公网可达；**不能是 IP / 自签 / 局域网证书** | 待你提供，填 `utils/config.js` |
| 业务域名登记 | mp 后台「开发 → 开发管理 → 开发设置 → 业务域名」，需放校验文件到站点根目录 | 待配置 |
| 服务器与反向代理 | 现有应用跑在家庭电脑，公网入口需反代。反代会带 `X-Forwarded-*` 头，应用此时**要求配置了非局域网的 `base_url` 并开启家庭认证**，否则返回 403 | 待部署 |
| Host 白名单 | 应用只接受 `base_url` 的主机名或环境变量 `FAMILY_HOST`；反代务必透传正确 `Host` | 待核对 |
| 测试账号 | 一个家长账号 + 一个孩子档案 + 1–2 条阅读约定（**不要用真实孩子的姓名、照片、录音**） | 待准备 |
| 小程序名称 / 简介 / 类目 | 与阅读、家庭教育相关；类目按主体实际可选范围选 | 待填 |
| 隐私协议 | 小程序后台需配置；本项目不采集微信身份、不上传家庭数据 | 待填 |

### 7.2 后端接口清单（供反代与域名白名单核对）

现有应用是单服务，所有接口同域，小程序侧**不需要**再配 request 合法域名。

| 接口 | 方法 | 用途 |
|---|---|---|
| `/login`、`/api/parent/login`、`/api/parent/logout` | GET / POST | 家庭账号登录、退出这台设备 |
| `/api/state` | GET | 首页与全局快照（含 `reading`、`token`） |
| `/api/reading/create` `edit` `start` `submit` `confirm` `request_more` `pause` `resume` `revoke` | POST | 阅读约定与作品全流程 |
| `/api/reading/reserve` `fulfill` `cancel_redemption` `correct_redemption` | POST | 印章兑换与更正 |
| `/api/reading/feedback` | POST | 作品反馈（需家庭已配置模型，未配置时不影响人工核对） |
| `/api/upload` | POST | 作品原件（照片 / 录音 / 文件），单份 ≤20MB |
| `/upload/<id>` | GET | 读取已保存原件 |
| `/api/task`、`/api/task/new`、`/api/record` | POST | 事项与成长记录（阅读任务可关联学校事项） |
| `/api/calendar*`、`/api/agent*`、`/api/study*`、`/api/goals*`、`/api/teachers*`、`/api/settings*` | GET / POST | 日历、消息来源、作业计时、目标、老师档案、家庭设置 |
| `/child`、`/child/*`、`/api/child-access/*` | GET / POST | 孩子端独立入口与会话（与家长会话分离） |
| `/calendar.ics` | GET | 家庭日历订阅，走 Basic 认证 |

写操作都要求 `child_id` + `request_key` 幂等编号，`X-Family-Token` 或会话 Cookie 鉴权；**接口本身一个都没改**。

### 7.3 开发版 → 体验版 → 提交审核

**① 开发版**
1. 微信开发者工具 → 导入项目 → 目录选 `wechat/miniprogram`，填 AppID。
2. 先跑一遍 `node wechat/tools/check_miniprogram.js`，确认无 `[错误]`。
3. 填 `utils/config.js` 的 `h5BaseUrl`；本地调试可临时关 `urlCheck`，**上传前务必改回 `true`**。
4. 编译 → 真机预览，按 §6.4 清单走一遍。

**② 体验版**
5. 开发者工具「上传」，填版本号与备注（建议：`一起成长 1.0.0 首个体验版`）。
6. mp 后台「版本管理 → 开发版本 → 选为体验版本」。
7. 把体验成员加上自己和孩子另一位家长；用体验版二维码在**微信里**（不是开发者工具）走完整流程：
   登录 → 书单 → 打开一本 → 提交作品 → 家长确认发章 → 分享卡片 → 杀进程重进。
8. 确认「业务域名」已登记，否则 web-view 会提示不支持打开。

**③ 提交审核**
9. mp 后台「版本管理 → 提交审核」；填写测试账号（家长账号/密码）与完整操作路径。
10. 类目按主体实际可选范围选择，与「阅读 / 家庭教育」相符。
11. 补充材料里说明：家庭私有数据、不含支付、不含社交互动、不采集微信身份。
12. 审核通过后「发布」，可先选**分阶段发布**观察一天。

### 7.4 注意事项（都是常见驳回/翻车点）

- **别做成纯套壳**：本方案已保留 3 个原生页 + 原生启动页。若后续要再加页面，不要让小程序退化成「只有 web-view」。
- **别把 `urlCheck` 留在 false 上传**：线上域名错误不会在开发期暴露。
- **别用局域网地址或自签证书**填 `h5BaseUrl`：小程序 web-view 一律拒绝。
- **审核时务必提供可用测试账号**：审核员打不开登录页是最常见的驳回原因。
- **分享卡片不要用家庭内容**：默认标题是「一起成长 · 家庭学习助手」，不读取孩子称呼或家庭私密记录；H5 回传的标题也是通用文案。
- **隐私**：分享链接里不要带登录票据；web-view 的 URL 只用站内相对路径（代码里已做 `safePath` 校验）。
- **公网入口务必开启家庭认证**，并确认反代透传的 Host 与 `base_url` 一致，否则整站 403。

---

## 8. 文件清单

### 新增（18 个）

| 文件 | 作用 |
|---|---|
| `wechat/README.md` | 本文件 |
| `wechat/miniprogram/app.json` | 页面路由、窗口、sitemap、按需注入 |
| `wechat/miniprogram/app.js` | 启动检查、系统信息、分享默认值 |
| `wechat/miniprogram/app.wxss` | 原生页全局样式与 CSS 变量 |
| `wechat/miniprogram/project.config.json` | 项目配置（AppID 占位） |
| `wechat/miniprogram/sitemap.json` | 不索引家庭私有内容 |
| `wechat/miniprogram/utils/config.js` | ★ 域名与分享配置 |
| `wechat/miniprogram/utils/request.js` | wx.* Promise 封装、微信登录开关 |
| `wechat/miniprogram/pages/index/*` | 原生入口首页（js/json/wxml/wxss） |
| `wechat/miniprogram/pages/webview/*` | web-view 承载页（js/json/wxml/wxss） |
| `wechat/miniprogram/pages/account/*` | 登录说明页（js/json/wxml/wxss） |
| `wechat/miniprogram/pages/about/*` | 关于页（js/json/wxml/wxss） |
| `wechat/h5/wechat-adapter.js` | 环境识别 + 路径/分享桥接 |
| `wechat/h5/wechat-adapter.css` | 安全区 / 字号 / 滚动 / 点击区 |
| `wechat/tools/check_miniprogram.js` | 本地构建校验 |
| `wechat/tools/smoke_h5.js` | 核心路径冒烟测试 |

### 修改（2 个，都是加引用，未动业务逻辑）

| 文件 | 改动 |
|---|---|
| `index.html` | viewport 增加 `viewport-fit=cover`；新增 `wechat-adapter.css` 与 `wechat-adapter.js` 两行引用 |
| `app.py` | `STATIC` 增加 `/wechat-adapter.js`、`/wechat-adapter.css` 两个静态资源映射 |

### 未改动

业务模块（`app.js`、`reading.js`、`family_reading.py`、`family_access.py` 等）、数据库结构、接口契约、页面视觉，全部未动。

---

## 9. 剩余待办

1. **域名备案 + 公网 HTTPS 反代**（硬门槛，未完成则只能先发微信内 H5）。
2. **非个人主体 AppID**；确认教育相关类目与资质要求。
3. **真实设备验收**：微信开发者工具编译、iPhone/Android 微信内完整走通、弱网与后台切回（本环境无法执行）。
4. `.gitignore` 放行：`wechat/` 下的源码路径（不含真实域名与 AppID 配置；`project.private.config.json` 保持忽略）。
5. 可选：小程序 `tabBar`（需要准备图标资源，本次未加）、微信登录二期（开关已预留，需新增后端接口）。
6. 可选：若要自定义 H5 分享标题与缩略图，需要公众号 JS-SDK 签名（需备案域名 + 后端签名接口），当前用的是通用标题 + 系统分享/复制链接。
