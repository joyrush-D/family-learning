// 阅读营地 · H5 核心路径冒烟测试
// 运行：node wechat/tools/smoke_h5.js
//
// 与项目现有 test_*_ui.js 一样使用 node:test + vm，不装任何新依赖、不联网、不碰真实家庭资料。
// 覆盖用户要求的四条核心路径：
//   1. 首页书单进入      2. 阅读页翻页（视图切换）
//   3. 阅读进度记录与提交 4. 分享
// 外加一条回归：非微信环境下适配层完全不生效（保证桌面与家庭局域网访问视觉不变）。
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const PROJECT = path.resolve(__dirname, '..', '..');
const ADAPTER = fs.readFileSync(path.join(PROJECT, 'wechat', 'h5', 'wechat-adapter.js'), 'utf8');
const READING = fs.readFileSync(path.join(PROJECT, 'reading.js'), 'utf8');

// 一份虚构的阅读任务，只用于驱动渲染与提交路径。
const task = {
  id: 'read-synthetic-0001', child_id: 'child-synthetic', child: '示例孩子', version: 1,
  state: '进行中', resume_state: '', book: '城南旧事', edition: '示例出版社',
  scope: '第一章至第二章', method: '语音讲述', criteria: '讲清一个自己的发现',
  stamps: 1, source_task_id: '', planned_on: '2026-10-01', work_text: '', attachments: '[]',
  parent_note: '', started: '2026-09-30T20:00:00+08:00',
  created: '2026-09-30T20:00:00+08:00', updated: '2026-09-30T20:00:00+08:00',
  award: null, history: []
};

// ---- reading.js 的最小运行环境（沿用项目现有 UI 测试的搭法）----
function readingHarness(options = {}) {
  const elements = new Map();
  const calls = [];
  const storage = new Map();
  const context = {
    basePath: '/', crypto: { randomUUID: () => 'synthetic-request-key-0001' },
    data: {
      token: 'synthetic-token', children: [{ id: 'child-synthetic', name: '示例孩子' }],
      tasks: [], uploads: [], llm: { configured: false },
      reading: { tasks: [task], balances: [], redemptions: [] }
    },
    page: 'home', child: '', taskView: '全部',
    uploading: false, recorder: null, micPending: false, drafting: false, pendingIDs: [],
    AbortController, setTimeout, clearTimeout,
    esc: (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
    empty: (s) => '<p>' + s + '</p>',
    filters: () => '', selected: (list) => list,
    subjectFiledHTML: (list, _keyFn, cardFn) => list.map(cardFn).join(''),
    readingSubjectKey: (r) => r.subject || '语文',
    recordUploads: () => '', captureLock: () => {}, drawPending: () => {}, render: () => {},
    toast: () => {}, load: async () => {},
    $: (id) => {
      if (!elements.has(id)) {
        elements.set(id, {
          onclick: null, onsubmit: null, addEventListener() {}, classList: { add() {}, remove() {}, toggle() {} },
          set innerHTML(v) { this._html = v; }, get innerHTML() { return this._html || ''; }
        });
      }
      return elements.get(id);
    },
    sessionStorage: { getItem: (k) => storage.get(k) || null, setItem: (k, v) => storage.set(k, v), removeItem: (k) => storage.delete(k) },
    document: { addEventListener() {}, querySelectorAll: () => [] },
    apiFetch: async (url, init = {}) => {
      calls.push({ url, init });
      if (options.failStatus) return { ok: false, status: options.failStatus, json: async () => ({ error: '合成错误' }) };
      return { ok: true, status: 200, json: async () => ({ task }) };
    }
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(READING, context);
  return { context, calls, storage };
}

test('1 首页书单入口：首页阅读卡片有进入阅读营地的按钮', () => {
  const { context } = readingHarness();
  const html = context.readingHomeHTML();
  assert.match(html, /data-page="reading"/, '首页缺少进入阅读营地的入口');
  assert.match(html, /阅读约定/, '首页没有显示进行中的阅读约定数量');
});

test('2 阅读页书单渲染：书架与四个视图切换都在', () => {
  const { context } = readingHarness();
  const html = context.readingHTML();
  assert.match(html, /reading-shelf/, '阅读页没有渲染书架');
  for (const view of ['在读', '等我确认', '已完成', '全部']) {
    assert.match(html, new RegExp('data-reading-view="' + view + '"'), '缺少视图：' + view);
  }
  assert.match(html, /data-reading-new/, '缺少新建阅读约定的入口');
  assert.match(html, /印章小铺/, '缺少印章小铺');
});

test('3 阅读页翻页：切换视图后书架内容随之改变', () => {
  const { context } = readingHarness();
  const reading = context.readingHTML();
  assert.match(reading, /城南旧事/, '进行中的任务应出现在默认视图');
  // 切到「已完成」，当前没有已完成任务，应显示空态而不是仍显示进行中的书。
  vm.runInContext("readingView='已完成'", context);
  const done = context.readingHTML();
  assert.doesNotMatch(done, /城南旧事/, '切换视图后仍显示上一个视图的书');
  assert.match(done, /这里还没有阅读约定/, '空视图没有给出空态提示');
  // 切到「全部」应能看到这本书。
  vm.runInContext("readingView='全部'", context);
  assert.match(context.readingHTML(), /城南旧事/);
});

test('4 阅读进度记录与提交：带家庭凭据提交作品，失败保留同一请求编号', async () => {
  const { context, calls } = readingHarness();
  const result = await context.readingRequest('submit', {
    id: task.id, child_id: task.child_id, version: task.version,
    work_text: '我发现英子一直在看着大人说话。', attachments: []
  });
  assert.ok(result && result.task, '提交没有返回结果');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/api/reading/submit');
  assert.equal(calls[0].init.method, 'POST');
  assert.equal(calls[0].init.headers['X-Family-Token'], 'synthetic-token', '提交没有带上家庭会话凭据');
  const body = JSON.parse(calls[0].init.body);
  assert.equal(body.request_key, 'synthetic-request-key-0001');
  assert.equal(body.work_text, '我发现英子一直在看着大人说话。');

  // 保存失败时：同一请求编号不能重新生成，避免重复提交作品或重复发章。
  // readingPending 是 reading.js 里的 let 声明，取不到全局属性，只能在上下文里求值。
  const failing = readingHarness({ failStatus: 500 });
  await assert.rejects(failing.context.readingRequest('submit', { id: task.id, child_id: task.child_id, version: 1 }));
  assert.equal(failing.calls[0].url, '/api/reading/submit');
  const pending = vm.runInContext('readingPending', failing.context);
  assert.ok(pending, '保存失败后应保留待核对操作');
  assert.equal(pending.obj.request_key, 'synthetic-request-key-0001');
  assert.equal(failing.calls.length, 1, '失败后不应自动重发请求');
});

test('5 分享：小程序内把当前路径与标题回传，并给出分享入口', () => {
  const posted = [];
  const classList = new Set();
  const created = [];
  const context = {
    navigator: { userAgent: 'Mozilla/5.0 (iPhone) MicroMessenger/8.0 miniProgram', clipboard: null },
    location: { href: 'https://example.invalid/?page=reading' },
    __wxjs_environment: 'miniprogram',
    AbortController, setTimeout, console,
    wx: { miniProgram: { postMessage: (payload) => posted.push(payload.data) } },
    document: {
      readyState: 'complete',
      documentElement: { classList: { add: (c) => classList.add(c) } },
      body: { dataset: { page: 'reading' }, appendChild(el) { created.push(el); } },
      head: { appendChild() {} },
      createElement: (tag) => ({ tag, style: {}, setAttribute() {}, addEventListener() {}, classList: { add() {} } }),
      addEventListener() {}
    }
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(ADAPTER, context);

  assert.ok(classList.has('wx-embed'), '小程序内没有启用适配样式');
  assert.ok(context.FamilyWechat, '没有暴露 FamilyWechat');
  assert.equal(context.FamilyWechat.env.mini, true);
  assert.ok(created.some((el) => el.className === 'wx-share-fab'), '小程序内没有生成分享入口');

  // 路径应与当前页面一致（现有 SPA 用 body.dataset.page 标记页面，启动时已回传一次）。
  // 注：这里逐字段断言，不用 deepEqual —— 消息对象诞生在 vm 的另一个 realm，原型不同。
  assert.equal(context.FamilyWechat.currentPath(), '/?page=reading');
  assert.equal(posted[posted.length - 1].type, 'family-path');
  assert.equal(posted[posted.length - 1].path, '/?page=reading');
  // 相同路径不重复回传（小程序只在分享/销毁时才收取，重复消息没有意义）。
  assert.equal(context.FamilyWechat.syncPath(), false);
  // 家长切到日历后，再次回传的应是新路径。
  context.document.body.dataset.page = 'calendar';
  assert.equal(context.FamilyWechat.syncPath(), true, '换页后没有回传新路径');
  assert.equal(posted[posted.length - 1].type, 'family-path');
  assert.equal(posted[posted.length - 1].path, '/?page=calendar');

  // 首页在错题本/学习进展页签下也应回传对应路径，不泄露孩子称呼。
  context.document.body.dataset.page = 'home';
  context.document.querySelector = (sel) => sel === '.grove3' ? { dataset: { tab: 'wrong' } } : null;
  assert.equal(context.FamilyWechat.currentPath(), '/?tab=wrong');
  assert.equal(context.FamilyWechat.syncPath(), true);
  assert.equal(posted[posted.length - 1].path, '/?tab=wrong');

  // 分享标题也应回传，供小程序分享卡片使用。
  context.FamilyWechat.syncShare('一起成长 · 家庭学习助手', '');
  assert.equal(posted[posted.length - 1].type, 'family-share');
  assert.equal(posted[posted.length - 1].title, '一起成长 · 家庭学习助手');
});

test('6 分享降级：微信内没有系统分享时复制链接，不静默失败', async () => {
  const toasts = [];
  const context = {
    navigator: { userAgent: 'Mozilla/5.0 (iPhone) MicroMessenger/8.0', clipboard: { writeText: async () => {} } },
    location: { href: 'https://example.invalid/?page=reading' },
    setTimeout, console, AbortController,
    document: {
      readyState: 'complete',
      documentElement: { classList: { add() {} } },
      body: {
        dataset: { page: 'reading' },
        appendChild(el) { if (el.className === 'wx-share-toast') toasts.push(el.textContent); },
        removeChild() {}
      },
      head: { appendChild() {} },
      createElement: (tag) => ({ tag, style: {}, setAttribute() {}, addEventListener() {}, select() {}, value: '' }),
      addEventListener() {}, execCommand: () => true
    }
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(ADAPTER, context);

  const how = context.FamilyWechat.share({ title: '一起成长 · 家庭学习助手' });
  assert.equal(how, 'copy', '微信内应退回复制链接');
  // 剪贴板是异步的，提示会在下一个微任务出现。
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.ok(toasts.some((t) => t.includes('链接已复制')), '复制后没有给家长反馈');
});

test('7 回归：非微信环境不注入任何样式与按钮，桌面视觉保持不变', () => {
  const classList = new Set();
  const created = [];
  const context = {
    navigator: { userAgent: 'Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/126 Safari/537.36' },
    location: { href: 'http://127.0.0.1:8765/' },
    setTimeout, console, AbortController,
    document: {
      readyState: 'complete',
      documentElement: { classList: { add: (c) => classList.add(c) } },
      body: { dataset: { page: 'home' }, appendChild(el) { created.push(el); } },
      head: { appendChild() {} },
      createElement: (tag) => ({ tag, style: {}, setAttribute() {}, addEventListener() {}, classList: { add() {} } }),
      addEventListener() {}
    }
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(ADAPTER, context);

  assert.equal(classList.size, 0, '桌面环境不应加 wx-embed 类');
  assert.equal(created.length, 0, '桌面环境不应插入分享按钮');
  assert.equal(context.FamilyWechat.embed(), false);
});

test('8 适配样式只在 wx-embed 下生效，且括号配对', () => {
  const css = fs.readFileSync(path.join(PROJECT, 'wechat', 'h5', 'wechat-adapter.css'), 'utf8');
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  assert.equal((stripped.match(/{/g) || []).length, (stripped.match(/}/g) || []).length, 'CSS 括号不配对');
  // 除安全区兜底外，所有规则都应挂在 wx-embed 或组件类下，不能直接改全局。
  const globalRules = stripped.split('}').map((s) => s.trim()).filter((s) => s && !s.startsWith('@'))
    .filter((s) => !s.includes('wx-embed') && !s.includes('wx-share'));
  assert.deepEqual(globalRules, [], '存在不作用于微信环境的全局样式：' + globalRules.join(' | '));
});
