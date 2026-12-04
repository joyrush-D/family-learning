// 记一笔（AC13）草稿与筛选的孩子/本条归属：主页「错题本 / 学习进展」原真实入口的同一短录入与错题本列表，Web 360/1440。
// 全虚构：demo.py 的两个示例孩子（示例星星 child-1、示例小宇 child-2）由真实 app 服务提供，错题经原 /api/wrong/save 记入；
// 产品模型传输换成一调用就报错的假函数（本测试不读图、不转写；转写失败只在页面内模拟回执）。每节一个新的无头浏览器上下文，不开窗口、不弹窗。
// A. 换到还没读到当日的另一个孩子并继续输入：扣住该孩子的 /api/day 读回，家长在科目/观察里用键盘与拼音输入；读回到达不拆这个输入框、
//    不抢焦点、不动光标和拼音合成，后续按键照常落入；家长没定日期时日期栏就地填上服务的今天，家长已定的、正在输入的日期都不改写；
//    读取失败日期留空不猜，补日期后照常保存；读回时已框好的照片和框原样；“更多→试卷错题集”独立页列表照常随读回更新。
// B. 错题本科目、日期、状态筛选只属于当前孩子（与学习进展同一方式）：前一个孩子选的值换孩后不带过去（不论新孩子有没有同名的值），
//    不再有效的旧值清掉，下拉显示的就是实际筛选；同一孩子三项可同时选、各自清除；看似同名（只差空白）的科目各自筛出自己的记录；
//    学习进展同名的科目、记录日筛选与错题本互不影响。
// C. 口述原音只属于本次录入：从点“口述”等麦克风、录音中、点停止后原音交回（onstop）前，保存按钮和真正的提交入口都不提交；交回后同一条
//    带这段原音，下一条不带；保存进行中不另起录音。原有：选已有音频、拒绝麦克风权限、转写失败手填、保存回执丢失后同一次提交重试、
//    录音中不能换孩子、文字手记。麦克风与 MediaRecorder 用页面内模拟（何时授权、何时交回原音由测试决定），不碰真实麦克风；
//    原音是虚构的 EBML/webm 文件头字节。本机可能没有 ffprobe：测试服务只对带“ fictional ”标记的虚构录音跳过外部 ffprobe 容器核验，
//    扩展名与 EBML/webm 文件头仍按原上传规则核对。
//    录音出错一类（C8–C11，模拟照规范 error → 残段 dataavailable → stop；残段不是可用录音）：明说录音失败，不贴残段、不上传不转写，
//    不换掉这一条原来已选或录好的原音，麦克风只放开一次；已写文字经原“保存”照常保存、重开仍在，也可再点“口述”重录；什么都没录到的
//    空段同样。一段只收尾一次：旧录音迟到的事件清不掉下一段的标记、换不掉原音，同一段重复的 stop 不再交回，出错后没再发 stop 也照样放开。
// 每节单独记通过与否（输出目录 RESULT.json），任一节失败退出码为 1。
// Usage: FAMILY_TEST_PYTHON=python3.12 PLAYWRIGHT_MODULE=/path/to/playwright [PLAYWRIGHT_CHANNEL=chrome] node test_manual_owner_ui.cjs [out-dir]
'use strict';
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const crypto = require('node:crypto');
const net = require('node:net');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const {setTimeout: delay} = require('node:timers/promises');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const out = process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'manual-owner-ui-'));
fs.mkdirSync(out, {recursive: true});

async function eventually(check, label, timeout = 10000) {
  const until = Date.now() + timeout; let last;
  while (Date.now() < until) { try { if (await check()) return; } catch (e) { last = e; } await delay(50); }
  throw Error('Timed out: ' + label + (last ? ' (' + last.message + ')' : ''));
}

async function server() {
  const socket = net.createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const env = {...process.env, PYTHONDONTWRITEBYTECODE: '1'};
  for (const k of Object.keys(env)) if (k.startsWith('FAMILY_') || /API_KEY|OPENAI|ARK_|DOUBAO|VOLC/i.test(k)) delete env[k];
  const launch = `import app, runpy, sys
app.family_llm.configuration=lambda *a,**k:('https://example.invalid','synthetic')
import family_llm
def no_model(*a, **k):
    raise family_llm.LLMDraftError('本测试不调用模型')
family_llm._chat_json = no_model
real_probe = app.container_mime
def probe(path, ext):
    # 只有本测试的虚构录音（webm 文件头后带 fictional 标记）跳过外部 ffprobe；其他文件照原规则核验
    if ext == '.webm' and b' fictional ' in path.read_bytes()[:4096]: return 'audio/webm'
    return real_probe(path, ext)
app.container_mime = probe
sys.argv = ['demo.py', '--port', sys.argv[1]]
runpy.run_path('demo.py', run_name='__main__')`;
  const child = spawn(process.env.FAMILY_TEST_PYTHON || 'python3', ['-c', launch, String(port)], {cwd: __dirname, env, stdio: ['ignore', 'pipe', 'pipe']});
  let err = '';
  child.stdout.resume();
  child.stderr.on('data', b => err += String(b));
  const url = 'http://127.0.0.1:' + port + '/';
  const stop = async () => {
    if (child.exitCode !== null || child.signalCode !== null) return;
    const end = once(child, 'exit');
    child.kill('SIGINT');
    await Promise.race([end, delay(2500)]);
    if (child.exitCode === null && child.signalCode === null) { child.kill('SIGKILL'); await end; }
  };
  try {
    await eventually(async () => {
      if (child.exitCode !== null) throw Error(err || 'Demo exited');
      try { return (await fetch(url, {signal: AbortSignal.timeout(400)})).ok; } catch { return false; }
    }, 'synthetic server', 15000);
    return {url, stop};
  } catch (e) { await stop(); throw e; }
}

function pngOf(w, h) {
  const crc = buf => zlib.crc32(buf) >>> 0;
  const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const body = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4); c.writeUInt32BE(crc(body)); return Buffer.concat([len, body, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.concat(Array.from({length: h}, () => Buffer.concat([Buffer.from([0]), Buffer.alloc(w * 3, 0xe0)])));
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
// 虚构“录音”：只有 EBML 文件头、webm 文档类型标记和区分用的标签，不是任何真实声音
const webm = label => Buffer.concat([Buffer.from([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x82, 0x84]), Buffer.from('webm fictional ' + label)]);
const wav = Buffer.concat([Buffer.from('RIFF'), Buffer.from([36, 0, 0, 0]), Buffer.from('WAVEfmt '), Buffer.from([16, 0, 0, 0]),
  Buffer.from('01000100401f0000803e000002001000', 'hex'), Buffer.from('data'), Buffer.alloc(4)]);
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
const key = () => crypto.randomBytes(12).toString('hex');

// 页面内模拟麦克风（在页面脚本之前装好）：getUserMedia 何时回、是否拒绝，录音何时交回原音（ondataavailable/onstop）都由测试决定。
function MIC() {
  const mic = window.__mic = {asks: 0, deny: false, gate: null, recorders: [], tracks: []};
  navigator.mediaDevices.getUserMedia = async () => {
    mic.asks++;
    if (mic.gate) await mic.gate;
    if (mic.deny) throw new DOMException('虚构：没有麦克风权限', 'NotAllowedError');
    const track = {live: true, stops: 0, stop() { this.live = false; this.stops++; }};
    mic.tracks.push(track);
    return {getTracks: () => [track]};
  };
  window.MediaRecorder = class {
    static isTypeSupported(t) { return t === 'audio/webm'; }
    constructor(stream, options) { this.stream = stream; this.mimeType = (options && options.mimeType) || 'audio/webm'; this.state = 'inactive'; this.stops = 0; mic.recorders.push(this); }
    start() { this.state = 'recording'; }
    stop() { this.stops++; this.state = 'inactive'; }  // 原音不在这里交回：等测试调用 deliver（真实浏览器里 onstop 也在之后才到）
  };
  mic.hold = () => { let open; mic.gate = new Promise(r => open = r); return () => { mic.gate = null; open(); }; };
  const data = (r, bytes) => bytes && r.ondataavailable && r.ondataavailable({data: new Blob([new Uint8Array(bytes)], {type: 'audio/webm'})});
  // 交回原音：dataavailable 再 stop（[] 是一段什么都没录到的空数据）；at 指定第几台录音机，默认最近一台——指向旧的那台就是迟到的旧事件
  mic.deliver = (bytes, at = mic.recorders.length - 1) => { const r = mic.recorders[at]; data(r, bytes); r.onstop && r.onstop(); };
  // 录音出错，照规范的次序：变为 inactive、error、已录的残段（dataavailable）、stop。残段不是可用的录音。
  // stop:false：出错后浏览器再没发 stop；recording:true：出错后仍停在 recording 的浏览器（要由页面自己停下）。
  mic.fail = (bytes, {at = mic.recorders.length - 1, stop = true, recording = false} = {}) => {
    const r = mic.recorders[at];
    if (!recording) r.state = 'inactive';
    r.onerror && r.onerror({error: new DOMException('虚构：编码失败', 'UnknownError')});
    data(r, bytes);
    if (stop) r.onstop && r.onstop();
  };
}

async function seed(url) {
  const st = await (await fetch(url + 'api/state')).json(), today = st.today, token = st.token;
  const post = async (route, body) => {
    const r = await fetch(url + route, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Family-Token': token}, body: JSON.stringify(body)});
    const o = await r.json(); assert.equal(r.status, 200, route + ' ' + JSON.stringify(o)); return o;
  };
  const day = n => { const d = new Date(today + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() - n); return d.toISOString().slice(0, 10); };
  const wrong = async (child, subject, d, item) => String((await post('api/wrong/save', {child, day: d, subject, request_key: key(), manual: true, items: [item]})).saved[0].id);
  const ids = {
    w1: await wrong('示例星星', '数学', day(0), {text: '虚构甲1：3＋4', answer: '6'}),
    w2: await wrong('示例星星', '数学', day(2), {text: '虚构甲2：8÷2', unknown_reason: '虚构：除号看不清'}),
    w3: await wrong('示例星星', '语文', day(1), {text: '虚构甲3：默写', answer: '春眠不觉晚'}),
    w4: await wrong('示例星星', '数学  拓展', day(0), {text: '虚构甲4：科目中间两个空格', answer: '1'}),
    w5: await wrong('示例星星', '数学 拓展', day(1), {text: '虚构甲5：科目中间一个空格', answer: '2'}),
    x1: await wrong('示例小宇', '语文', day(0), {text: '虚构乙1：组词', answer: '大'}),
    x2: await wrong('示例小宇', '语文', day(3), {text: '虚构乙2：拼音', unknown_reason: '虚构：声调看不清'}),
  };
  await post('api/record', {child: '示例星星', day: day(0), category: '学习进展', subject: '语文', title: '虚构订正', note: '虚构：已改正', related_record_id: Number(ids.w3), followup_kind: '订正', request_key: key()});
  return {today, day, ids};
}

(async () => {
  const report = {commit: process.env.CANDIDATE || '', started: new Date().toISOString(), sections: []};
  let browser;
  try {
    browser = await chromium.launch({headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? {channel: process.env.PLAYWRIGHT_CHANNEL} : {})});
    for (const width of [360, 1440]) {
      const host = await server();
      try {
        const {today, day, ids} = await seed(host.url);
        const state = async () => (await fetch(host.url + 'api/state')).json();
        const atts = r => Array.isArray(r.attachments) ? r.attachments : JSON.parse(r.attachments || '[]');
        const bytesOf = async id => Buffer.from(await (await fetch(host.url + 'upload/' + encodeURIComponent(id))).arrayBuffer());
        const recordWith = async text => { const rs = (await state()).records.filter(r => String(r.note || '').includes(text)); assert.equal(rs.length, 1, 'one record with ' + text + ': ' + rs.length); return rs[0]; };
        const section = async (name, fn) => {
          const context = await browser.newContext({viewport: {width, height: 900}, locale: 'zh-CN'});
          await context.addInitScript(MIC);
          const p = await context.newPage(); p.setDefaultTimeout(10000);
          const errors = [], dialogs = [], modelRoutes = [];
          p.on('pageerror', e => errors.push(e.message));
          p.on('dialog', d => { dialogs.push(d.message()); d.dismiss().catch(() => {}); });
          p.on('request', r => { const k = new URL(r.url()).pathname; if (['/api/wrong/read', '/api/wrong/annotate'].includes(k)) modelRoutes.push(k); });
          try {
            await fn(p);
            assert.deepEqual({errors, dialogs, modelRoutes}, {errors: [], dialogs: [], modelRoutes: []}, 'no page error, dialog or model read');
            report.sections.push({width, name, ok: true});
          } catch (e) {
            report.sections.push({width, name, ok: false, error: String(e.stack || e).slice(0, 2400)});
            await p.screenshot({path: path.join(out, `FAIL-${width}-${report.sections.length}.png`), fullPage: true}).catch(() => {});
          } finally { await context.close(); }
        };
        const proof = async (p, name) => { if (process.env.MANUAL_UI_PROOF_DIR) { fs.mkdirSync(process.env.MANUAL_UI_PROOF_DIR, {recursive: true}); await p.screenshot({path: path.join(process.env.MANUAL_UI_PROOF_DIR, `owner-${width}-${name}.png`), fullPage: true}); } };
        const panel = p => p.locator('[data-grove-manual-root] [data-manual]');
        const field = (p, k) => panel(p).locator(`[data-manual-field="${k}"]`);
        const toChild = async (p, id) => { await p.locator(`[data-child-filter="${id}"]`).first().click(); await p.locator(`[data-child-filter="${id}"][aria-pressed="true"]`).first().waitFor(); };
        const open = async (p, tab) => {
          await p.goto(host.url);
          await p.locator('.grove-tabs').waitFor();
          if (!await p.locator('[data-child-filter="child-1"][aria-pressed="true"]').count()) await toChild(p, 'child-1');
          await p.locator(`[data-grove-tab="${tab}"]`).first().click();
          await panel(p).locator(`[data-manual-kind="${tab === 'wrong' ? 'wrong' : 'progress'}"][aria-pressed="true"]`).waitFor();
          await p.waitForLoadState('networkidle');
        };
        // 同一个元素（按句柄，不重新查找）此刻是否仍在页面上、仍是焦点，以及值和光标
        const focusOf = el => el.evaluate(e => ({connected: e.isConnected, focused: e === document.activeElement, value: e.value, caret: [e.selectionStart, e.selectionEnd]}));
        const dateOf = el => el.evaluate(e => ({connected: e.isConnected, focused: e === document.activeElement, value: e.value, partial: e.validity.badInput}));
        // 扣住某个孩子录入区的当日读回（/api/day?child_id=…，不带 day）；放行后可等它真正送达页面
        const holdDay = async (p, child, fail = false) => {
          const match = u => u.pathname === '/api/day' && u.searchParams.get('child_id') === child && !u.searchParams.get('day');
          let release, seen; const gate = new Promise(r => release = r), asked = new Promise(r => seen = r);
          const response = p.waitForResponse(r => match(new URL(r.url())), {timeout: 30000});
          response.catch(() => {});  // 本节在等到之前就失败、页面关掉时不成为未处理的拒绝；arrived() 照常等它
          await p.route(match, async route => { seen(); await gate; return fail ? route.fulfill({status: 500, json: {error: '虚构：这一天暂时读不到'}}) : route.continue(); });
          return {asked, release: () => release(), arrived: async () => { await response; await delay(400); await p.unroute(match); }};
        };
        const saveAndWait = async (p, text) => {
          await panel(p).locator('[data-manual-save]').click();
          await eventually(async () => (await state()).records.some(r => String(r.note || '').includes(text)), 'saved: ' + text);
          await panel(p).locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
          await p.waitForLoadState('networkidle');
        };

        // ---------- B. 错题本筛选只属于当前孩子 ----------
        const wrongShown = async p => (await p.locator('.grove-wrongbook [data-wrong-record]').evaluateAll(a => a.map(x => x.dataset.wrongRecord))).sort();
        const expectWrong = async (p, want, label) => {
          const w = want.map(k => ids[k]).sort();
          try { await eventually(async () => JSON.stringify(await wrongShown(p)) === JSON.stringify(w), label, 6000); }
          catch (e) { throw Error(e.message + ' — want ' + want.join(',') + ' ' + w.join(',') + ' got ' + (await wrongShown(p)).join(',')); }
        };
        const wf = (p, k) => p.locator(`.grove-wrongbook [data-grove-wrong-filter="${k}"]`);
        // 三个下拉此刻的实际值与显示出来的选项文字
        const wbar = async p => p.locator('.grove-wrongbook [data-grove-wrong-filters] select').evaluateAll(s => Object.fromEntries(s.map(x => [x.dataset.groveWrongFilter, [x.value, x.selectedOptions[0] ? x.selectedOptions[0].textContent : '']])));
        const ALL = {subject: ['', '全部科目'], day: ['', '全部日期'], state: ['', '全部状态']};
        const pickWrong = async (p, k, v) => { await wf(p, k).selectOption({value: v}); await eventually(async () => await wf(p, k).inputValue() === v, 'wrong filter ' + k + '=' + JSON.stringify(v), 5000); };
        const wrongTab = async p => { await p.locator('[data-grove-tab="wrong"]').first().click(); await p.locator('.grove-wrongbook [data-grove-wrong-filters]').waitFor(); };

        await section('B1 前一个孩子选数学，换到只有语文错题的孩子：下拉回到全部科目、列表照样列出这个孩子的全部错题', async p => {
          await open(p, 'wrong');
          await expectWrong(p, ['w1', 'w2', 'w3', 'w4', 'w5'], 'child 1 unfiltered');
          await pickWrong(p, 'subject', '数学');
          await expectWrong(p, ['w1', 'w2'], 'child 1 数学');
          await toChild(p, 'child-2');
          await p.locator('.grove-wrongbook [data-grove-wrong-filters]').waitFor();
          assert.deepEqual(await wf(p, 'subject').locator('option').evaluateAll(o => o.map(x => x.value)), ['', '语文'], 'only this child\'s subjects');
          assert.deepEqual(await wbar(p), ALL, 'nothing carried over: every select shows and applies 全部');
          await expectWrong(p, ['x1', 'x2'], 'child 2 records are not hidden by the other child\'s 数学');
          assert.equal(await p.locator('[data-wrong-filter-empty]').count(), 0);
          await proof(p, 'B1-other-child');
        });

        await section('B2 旧日期/状态与同名值：换孩一律从全部开始（新孩子没有的值、恰好也有的同名值都不带过去），换回来也从全部开始', async p => {
          await open(p, 'wrong');
          await pickWrong(p, 'day', day(2)); await pickWrong(p, 'state', '待核');
          await expectWrong(p, ['w2'], 'child 1 day T-2 + 待核');
          await toChild(p, 'child-2');
          await p.locator('.grove-wrongbook [data-grove-wrong-filters]').waitFor();
          assert.deepEqual(await wbar(p), ALL, 'a date and state the other child does not have are not applied');
          await expectWrong(p, ['x1', 'x2'], 'child 2 all');
          await toChild(p, 'child-1');
          await p.locator('.grove-wrongbook [data-grove-wrong-filters]').waitFor();
          assert.deepEqual(await wbar(p), ALL, 'back to child 1: from 全部');
          await expectWrong(p, ['w1', 'w2', 'w3', 'w4', 'w5'], 'child 1 all again');
          // 同名值：今天、待订正、语文两个孩子都有；仍是前一个孩子的筛选，不带过去
          await pickWrong(p, 'subject', '语文'); await pickWrong(p, 'subject', '');
          await pickWrong(p, 'day', today); await pickWrong(p, 'state', '待订正');
          await expectWrong(p, ['w1', 'w4'], 'child 1 today + 待订正');
          await toChild(p, 'child-2');
          await p.locator('.grove-wrongbook [data-grove-wrong-filters]').waitFor();
          assert.deepEqual(await wbar(p), ALL, 'same-named date and state of the other child are not carried over');
          await expectWrong(p, ['x1', 'x2'], 'child 2 all, not only its today + 待订正 row');
          await pickWrong(p, 'subject', '语文'); await toChild(p, 'child-1');
          await p.locator('.grove-wrongbook [data-grove-wrong-filters]').waitFor();
          assert.deepEqual(await wbar(p), ALL, 'child 2\'s 语文 is not carried to child 1 either');
          await expectWrong(p, ['w1', 'w2', 'w3', 'w4', 'w5'], 'child 1 all');
        });

        await section('B3 同一孩子三项同时选、各自清除；无结果时三项选择照样显示；看似同名（只差空白）的科目各自筛出自己的记录', async p => {
          await open(p, 'wrong');
          await pickWrong(p, 'subject', '数学'); await expectWrong(p, ['w1', 'w2'], '数学');
          await pickWrong(p, 'state', '待核'); await expectWrong(p, ['w2'], '数学 + 待核');
          await pickWrong(p, 'day', day(2)); await expectWrong(p, ['w2'], '数学 + 待核 + T-2');
          assert.deepEqual(await wbar(p), {subject: ['数学', '数学'], day: [day(2), day(2)], state: ['待核', '待核']}, 'three conditions at once');
          await pickWrong(p, 'day', today); await expectWrong(p, [], '数学 + 待核 + today');
          await p.locator('[data-wrong-filter-empty]').waitFor();
          assert.deepEqual(await wbar(p), {subject: ['数学', '数学'], day: [today, today], state: ['待核', '待核']}, 'an empty result keeps all three choices');
          await pickWrong(p, 'state', ''); await expectWrong(p, ['w1'], '数学 + today');
          await pickWrong(p, 'subject', ''); await expectWrong(p, ['w1', 'w4'], 'today');
          await pickWrong(p, 'day', ''); await expectWrong(p, ['w1', 'w2', 'w3', 'w4', 'w5'], 'all cleared');
          await pickWrong(p, 'state', '已订正'); await expectWrong(p, ['w3'], '已订正');
          await pickWrong(p, 'state', '');
          const subjects = await wf(p, 'subject').locator('option').evaluateAll(o => o.map(x => x.value));
          assert.deepEqual([...subjects].sort(), ['', '数学', '数学  拓展', '数学 拓展', '语文'].sort(), 'each option value is the saved subject itself');
          await pickWrong(p, 'subject', '数学  拓展'); await expectWrong(p, ['w4'], 'two spaces');
          assert.equal(await wf(p, 'subject').inputValue(), '数学  拓展');
          await pickWrong(p, 'subject', '数学 拓展'); await expectWrong(p, ['w5'], 'one space');
          assert.equal(await wf(p, 'subject').inputValue(), '数学 拓展');
          await proof(p, 'B3-look-alike');
        });

        await section('B4 学习进展同名的科目、记录日筛选与错题本互不影响（两边各自保留）', async p => {
          await open(p, 'learning');
          const lf = k => p.locator(`.grove-learning-list [data-grove-learning-filter="${k}"]`);
          await lf('subject').selectOption({value: '数学'}); await eventually(async () => await lf('subject').inputValue() === '数学', 'learning 数学');
          await lf('day').selectOption({value: today}); await eventually(async () => await lf('day').inputValue() === today, 'learning today');
          await wrongTab(p);
          assert.deepEqual(await wbar(p), ALL, 'the learning filter does not filter the wrong book');
          await expectWrong(p, ['w1', 'w2', 'w3', 'w4', 'w5'], 'wrong book all');
          await pickWrong(p, 'subject', '语文'); await expectWrong(p, ['w3'], 'wrong book 语文');
          await p.locator('[data-grove-tab="learning"]').first().click(); await lf('subject').waitFor();
          assert.deepEqual([await lf('subject').inputValue(), await lf('day').inputValue()], ['数学', today], 'the wrong book filter does not change the learning filter');
          await wrongTab(p);
          assert.deepEqual((await wbar(p)).subject, ['语文', '语文']);
          await expectWrong(p, ['w3'], 'wrong book keeps its own 语文');
        });

        await section('B5 同一孩子的旧条件不再有效（待核那条已核定为仍是错题）时清掉它：下拉与列表一致，不再藏起记录', async p => {
          await open(p, 'wrong');
          await pickWrong(p, 'state', '待核'); await expectWrong(p, ['w2'], '待核');
          const card = p.locator(`[data-wrong-record="${ids.w2}"]`);
          await card.locator('[data-grove-recognize]').click();
          await card.locator('[data-inline-verdict="wrong"]').click();
          const stateOf = async id => ((await state()).today_view?.['child-1']?.wrong || []).flatMap(g => g.items).find(w => String(w.id) === String(id))?.state;
          await eventually(async () => await stateOf(ids.w2) === '待订正', 'the parent\'s verdict is saved: 待核 → 待订正');
          await p.waitForLoadState('networkidle');
          // 已空闲的页面上 waitForLoadState 立即返回，不等核定后页面自己的重新读取；先等这次读回（最多 6 秒），再照原样严格核对。
          await eventually(async () => JSON.stringify(await wbar(p)) === JSON.stringify(ALL), 'the page has re-read after the verdict', 6000).catch(() => {});
          assert.deepEqual(await wbar(p), ALL, 'the gone 待核 is cleared, not applied behind 全部状态');
          await expectWrong(p, ['w1', 'w2', 'w3', 'w4', 'w5'], 'all records shown');
          assert.equal(await p.locator('[data-wrong-filter-empty]').count(), 0);
        });

        // ---------- A. 换孩后当日读回迟到：不拆正在用的输入框 ----------
        await section('A1 错题本：换到还没读到当日的孩子，科目框里键盘与拼音输入中读回到达：同一输入框、焦点、光标与合成不变，日期就地填上', async p => {
          await open(p, 'wrong');
          const held = await holdDay(p, 'child-2');
          await toChild(p, 'child-2');
          await held.asked;
          await eventually(async () => await panel(p).locator('[data-wrong-child]').inputValue() === '示例小宇', 'the entry is the other child\'s');
          const date = await field(p, 'day').elementHandle(), form = await panel(p).elementHandle();
          assert.equal(await date.evaluate(e => e.value), '', 'the new child has no service day yet');
          await field(p, 'subject').click();
          await p.keyboard.type('Math');
          const subject = await field(p, 'subject').elementHandle();
          await subject.evaluate(el => { window.composition = []; for (const k of ['compositionstart', 'compositionend']) el.addEventListener(k, e => window.composition.push(k + ':' + e.data)); });
          const ime = await p.context().newCDPSession(p);
          await ime.send('Input.imeSetComposition', {text: 'shu', selectionStart: 3, selectionEnd: 3});
          assert.deepEqual(await focusOf(subject), {connected: true, focused: true, value: 'Mathshu', caret: [7, 7]});
          held.release();
          await held.arrived();
          assert.deepEqual(await dateOf(date), {connected: true, focused: false, value: today, partial: false}, 'the service day is filled into the same date field');
          assert.deepEqual(await focusOf(subject), {connected: true, focused: true, value: 'Mathshu', caret: [7, 7]}, 'the same field, focus, caret and pinyin composition');
          assert.equal(await form.evaluate(e => e.isConnected), true, 'the entry is not rebuilt');
          await ime.send('Input.insertText', {text: '数'});
          await ime.detach();
          await p.keyboard.type('s');
          assert.deepEqual(await focusOf(subject), {connected: true, focused: true, value: 'Math数s', caret: [6, 6]}, 'the next keys land in the same field');
          assert.deepEqual(await p.evaluate(() => window.composition), ['compositionstart:', 'compositionend:数'], 'one uninterrupted composition');
          assert.equal(await field(p, 'subject').inputValue(), 'Math数s', 'the field on the page is that same field');
          await proof(p, 'A1-kept-typing');
          await field(p, 'text').fill('虚构A1：9−5');
          await saveAndWait(p, '虚构A1：9−5');
          const r = await recordWith('虚构A1：9−5');
          assert.deepEqual([r.child, r.subject, r.day], ['示例小宇', 'Math数s', today], 'saved for this child with the typed subject and the service day');
        });

        await section('A2 家长先定了日期，读回迟到不改写它；正在打字的题面框照旧', async p => {
          await open(p, 'wrong');
          const held = await holdDay(p, 'child-2');
          await toChild(p, 'child-2'); await held.asked;
          await field(p, 'day').fill(day(4));
          await field(p, 'text').click();
          await p.keyboard.type('8-5');
          const text = await field(p, 'text').elementHandle(), date = await field(p, 'day').elementHandle();
          held.release(); await held.arrived();
          assert.deepEqual(await dateOf(date), {connected: true, focused: false, value: day(4), partial: false}, 'the named day stays');
          assert.deepEqual(await focusOf(text), {connected: true, focused: true, value: '8-5', caret: [3, 3]});
          await p.keyboard.type('=3');
          assert.equal((await focusOf(text)).value, '8-5=3');
          await saveAndWait(p, '8-5=3');
          assert.equal((await recordWith('8-5=3')).day, day(4), 'saved on the named day');
        });

        await section('A3 正在日期栏里（只点进去、或输了一半）时读回到达：不改写这一栏；只点进去没输的，离开后才填上服务的今天', async p => {
          await open(p, 'wrong');
          let held = await holdDay(p, 'child-2');
          await toChild(p, 'child-2'); await held.asked;
          await field(p, 'day').click();
          let date = await field(p, 'day').elementHandle();
          held.release(); await held.arrived();
          assert.deepEqual(await dateOf(date), {connected: true, focused: true, value: '', partial: false}, 'the date being edited is left alone');
          await field(p, 'subject').click();
          await eventually(async () => (await dateOf(date)).value === today, 'filled once the parent left the date field');
          assert.equal((await dateOf(date)).connected, true);
          // 输了一半：离开后也保留家长输入的那一半，不被今天盖掉
          await open(p, 'wrong');
          held = await holdDay(p, 'child-2');
          await toChild(p, 'child-2'); await held.asked;
          await field(p, 'day').click();
          await p.keyboard.type('2');
          date = await field(p, 'day').elementHandle();
          assert.deepEqual(await dateOf(date), {connected: true, focused: true, value: '', partial: true}, 'a half-typed date');
          held.release(); await held.arrived();
          assert.deepEqual(await dateOf(date), {connected: true, focused: true, value: '', partial: true}, 'the half-typed date is kept while typing');
          await field(p, 'text').click();
          await delay(300);
          assert.deepEqual(await dateOf(date), {connected: true, focused: false, value: '', partial: true}, 'and after leaving it');
          await field(p, 'day').fill(day(5));
          await field(p, 'text').fill('虚构A3：日期家长补全');
          await saveAndWait(p, '虚构A3：日期家长补全');
          assert.equal((await recordWith('虚构A3：日期家长补全')).day, day(5));
        });

        await section('A4 当日读取失败：日期留空不猜，正在输入的框照旧；不补日期保存时服务端要求日期、输入保留，补上后照常保存', async p => {
          await open(p, 'wrong');
          const held = await holdDay(p, 'child-2', true);
          await toChild(p, 'child-2'); await held.asked;
          await field(p, 'subject').click();
          await p.keyboard.type('科学');
          const subject = await field(p, 'subject').elementHandle(), date = await field(p, 'day').elementHandle();
          held.release(); await held.arrived();
          assert.deepEqual(await dateOf(date), {connected: true, focused: false, value: '', partial: false}, 'no guessed day');
          assert.deepEqual(await focusOf(subject), {connected: true, focused: true, value: '科学', caret: [2, 2]});
          await field(p, 'text').fill('虚构A4：读取失败后补日期');
          await panel(p).locator('[data-manual-save]').click();
          await panel(p).locator('[data-manual-msg]', {hasText: '日期'}).waitFor();
          assert.match(await panel(p).locator('[data-manual-msg]').innerText(), /输入已保留/);
          assert.equal(await field(p, 'text').inputValue(), '虚构A4：读取失败后补日期');
          await field(p, 'day').fill(day(6));
          await saveAndWait(p, '虚构A4：读取失败后补日期');
          const r = await recordWith('虚构A4：读取失败后补日期');
          assert.deepEqual([r.child, r.day, r.subject], ['示例小宇', day(6), '科学']);
        });

        await section('A5 读回到达时照片已选好、题已框好：原图与框原样（不重绘），日期就地填上；保存后重开同一原框与原图字节', async p => {
          await open(p, 'wrong');
          const held = await holdDay(p, 'child-2');
          await toChild(p, 'child-2'); await held.asked;
          const photo = pngOf(240, 160);
          await panel(p).locator('[data-manual-photo]').setInputFiles({name: '虚构A5.png', mimeType: 'image/png', buffer: photo});
          const stage = panel(p).locator('[data-manual-stage]');
          await eventually(async () => (await stage.locator('img').count()) === 1 && (await stage.locator('img').evaluate(i => i.naturalWidth)) === 240, 'photo decoded');
          await stage.locator('img').scrollIntoViewIfNeeded();
          const bb = await stage.locator('img').boundingBox();
          await p.mouse.move(bb.x + bb.width * 0.1, bb.y + bb.height * 0.2);
          await p.mouse.down();
          await p.mouse.move(bb.x + bb.width * 0.6, bb.y + bb.height * 0.7, {steps: 4});
          await p.mouse.up();
          await panel(p).locator('[data-manual-region]').waitFor();
          const img = await stage.locator('img').elementHandle(), region = await panel(p).locator('[data-manual-region]').elementHandle();
          const box = await region.getAttribute('style'), date = await field(p, 'day').elementHandle();
          held.release(); await held.arrived();
          assert.deepEqual([await img.evaluate(e => e.isConnected), await region.evaluate(e => e.isConnected), await region.getAttribute('style')], [true, true, box], 'the same photo and box');
          assert.equal((await dateOf(date)).value, today);
          await field(p, 'text').fill('虚构A5：框好的题');
          await saveAndWait(p, '虚构A5：框好的题');
          const card = p.locator('[data-wrong-record]', {hasText: '虚构A5：框好的题'});
          await card.locator('[data-grove-recognize]').click();
          await card.locator('[data-inline-region]').waitFor();
          const src = await card.locator('[data-inline-stage] img').getAttribute('src');
          assert.equal(sha(Buffer.from(await (await fetch(new URL(src, host.url))).arrayBuffer())), sha(photo), 'the original photo bytes');
        });

        await section('A6 学习进展：换孩后在“观察”里打字时读回到达，同一输入框继续接收按键，日期就地填上，进展照常保存', async p => {
          await open(p, 'learning');
          const held = await holdDay(p, 'child-2');
          await toChild(p, 'child-2'); await held.asked;
          await panel(p).locator('[data-manual-kind="progress"][aria-pressed="true"]').waitFor();
          await field(p, 'observation').click();
          await p.keyboard.type('Read');
          const obs = await field(p, 'observation').elementHandle(), date = await field(p, 'day').elementHandle();
          held.release(); await held.arrived();
          assert.deepEqual(await focusOf(obs), {connected: true, focused: true, value: 'Read', caret: [4, 4]});
          assert.deepEqual(await dateOf(date), {connected: true, focused: false, value: today, partial: false});
          await p.keyboard.type(' aloud A6');
          assert.equal((await focusOf(obs)).value, 'Read aloud A6');
          await saveAndWait(p, 'Read aloud A6');
          const r = await recordWith('Read aloud A6');
          assert.deepEqual([r.child, r.day, atts(r).length], ['示例小宇', today, 0]);
        });

        await section('A7 “更多→试卷错题集”独立页：在这里换到还没读到的孩子，录入区下方的错题与进展列表照常随读回更新', async p => {
          await open(p, 'wrong');
          await p.locator('nav [data-page="more"]').click();
          await p.locator('.more-links [data-page="wrong"]').click();
          const list = p.locator('#wrongRoot [data-manual-list]');
          await list.locator(`[data-manual-entry="${ids.w1}"]`).waitFor();
          await p.waitForLoadState('networkidle');
          const held = await holdDay(p, 'child-2');
          await p.locator('#wrongRoot [data-wrong-child]').selectOption('示例小宇');
          await held.asked;
          await list.filter({hasText: '正在读取错题与进展'}).waitFor();
          held.release(); await held.arrived();
          await list.locator(`[data-manual-entry="${ids.x1}"]`).waitFor();
          assert.equal(await list.locator(`[data-manual-entry="${ids.x2}"]`).count(), 1);
          assert.equal(await list.locator(`[data-manual-entry="${ids.w1}"]`).count(), 0, 'only this child\'s records');
        });

        // ---------- C. 口述原音只属于本次录入 ----------
        const voice = (p, text) => panel(p).locator('[data-manual-voice]', {hasText: text}).waitFor();
        const force = loc => loc.evaluate(b => { b.disabled = false; b.click(); });  // 真正的提交入口：按钮被强行点到时也不能提交
        const posted = p => { const n = {}; p.on('request', r => { if (r.method() === 'POST') { const k = new URL(r.url()).pathname; n[k] = (n[k] || 0) + 1; } });
          return {saves: () => (n['/api/record'] || 0) + (n['/api/wrong/save'] || 0) + (n['/api/upload'] || 0), count: k => n[k] || 0}; };
        const mic = (p, expr, arg) => p.evaluate(expr, arg);

        const ownRecording = async (p, kind) => {
          const post = posted(p), wrong = kind === 'wrong';
          await open(p, kind);
          const save = panel(p).locator('[data-manual-save]'), record = panel(p).locator('[data-manual-record]');
          const first = `虚构${wrong ? 'C2' : 'C1'}-${width}：这一条连同口述一起保存`, next = `虚构${wrong ? 'C2' : 'C1'}-${width}：下一条独立手记`;
          const fill = async text => { await field(p, wrong ? 'text' : 'observation').fill(text); if (wrong) await field(p, 'answer').fill('3'); };
          await fill(first);
          await record.click();
          await voice(p, '正在录音');
          const seen = {savableRecording: !(await save.isDisabled())};
          await force(save); await delay(400);
          seen.postsRecording = post.saves();
          await panel(p).locator('[data-manual-record]').click();  // 停止：录音机停了，原音还没交回
          await eventually(() => mic(p, () => window.__mic.recorders[0].stops === 1), 'the recorder was asked to stop');
          seen.savableStopping = !(await save.isDisabled());
          await force(save); await delay(400);
          seen.postsStopping = post.saves();
          const audio = webm((wrong ? 'C2-' : 'C1-') + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          seen.textWithAudio = await field(p, wrong ? 'text' : 'observation').inputValue();
          if (seen.textWithAudio === first) await saveAndWait(p, first);
          seen.formAfterSave = [await field(p, wrong ? 'text' : 'observation').inputValue(), await panel(p).locator('[data-manual-audio-name]').count()];
          await fill(next);
          await saveAndWait(p, next);
          const a = await recordWith(first), b = await recordWith(next);
          Object.assign(seen, {first: atts(a).length, next: atts(b).length});
          assert.deepEqual(seen, {savableRecording: false, postsRecording: 0, savableStopping: false, postsStopping: 0, textWithAudio: first, formAfterSave: ['', 0], first: 1, next: 0},
            'the audio belongs to the entry it was recorded for (no save while recording or before onstop; the next entry has none)');
          assert.equal(sha(await bytesOf(atts(a)[0])), sha(audio), 'the recorded original byte for byte');
          assert.equal(a.child, '示例星星');
        };
        await section('C1 学习进展：录音中、点停止后原音交回前，保存按钮与真正的提交入口都不提交；原音交回后这一条带着它保存，下一条不带', p => ownRecording(p, 'learning'));
        await section('C2 错题本：同样，录音只属于录它的这道错题', p => ownRecording(p, 'wrong'));

        await section('C3 点“口述”后麦克风还没打开（等授权）：同样不能保存、不能换孩子；打开后录好的原音仍属于这一条', async p => {
          const post = posted(p);
          await open(p, 'learning');
          const save = panel(p).locator('[data-manual-save]'), record = panel(p).locator('[data-manual-record]');
          const first = `虚构C3-${width}：等麦克风时写好的进展`, next = `虚构C3-${width}：下一条`;
          await field(p, 'observation').fill(first);
          await mic(p, () => { window.__openMic = window.__mic.hold(); });
          await record.click();
          await eventually(() => mic(p, () => window.__mic.asks === 1), 'asking for the microphone');
          const seen = {savableAsking: !(await save.isDisabled())};
          await force(save); await delay(400);
          seen.postsAsking = post.saves();
          await p.locator('[data-child-filter="child-2"]').first().click();
          await delay(300);
          seen.child = await panel(p).locator('[data-wrong-child]').inputValue();
          assert.deepEqual(seen, {savableAsking: false, postsAsking: 0, child: '示例星星'}, 'while the microphone is being opened: no save, no child switch');
          await mic(p, () => window.__openMic());
          await voice(p, '正在录音');
          await panel(p).locator('[data-manual-record]').click();
          const audio = webm('C3-' + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          if (await field(p, 'observation').inputValue() === first) await saveAndWait(p, first);
          await field(p, 'observation').fill(next);
          await saveAndWait(p, next);
          Object.assign(seen, {first: atts(await recordWith(first)).length, next: atts(await recordWith(next)).length});
          assert.deepEqual(seen, {savableAsking: false, postsAsking: 0, child: '示例星星', first: 1, next: 0});
        });

        await section('C4 保存进行中不另起录音（口述不可点、强点也不打开麦克风）；保存完成后表单清空、没有录音在进行', async p => {
          await open(p, 'learning');
          const save = panel(p).locator('[data-manual-save]'), record = panel(p).locator('[data-manual-record]');
          const first = `虚构C4-${width}：保存中的这一条`;
          await field(p, 'observation').fill(first);
          let open_; const gate = new Promise(r => open_ = r);
          await p.route('**/api/record', async route => { await gate; return route.continue(); });
          await save.click();
          await eventually(async () => await field(p, 'observation').isDisabled(), 'saving');
          const seen = {recordable: !(await record.isDisabled())};
          await force(record); await delay(400);
          seen.asks = await mic(p, () => window.__mic.asks);
          open_();
          await eventually(async () => (await state()).records.some(r => r.note === first), 'saved');
          await p.unroute('**/api/record');
          await panel(p).locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
          await p.waitForLoadState('networkidle');
          seen.label = (await panel(p).locator('[data-manual-record]').innerText()).trim();
          seen.attachments = atts(await recordWith(first)).length;
          assert.deepEqual(seen, {recordable: false, asks: 0, label: '口述', attachments: 0});
          // 之后照常可以录
          await field(p, 'observation').fill(`虚构C4-${width}：保存后再口述`);
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '正在录音');
          await panel(p).locator('[data-manual-record]').click();
          const audio = webm('C4-' + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await saveAndWait(p, `虚构C4-${width}：保存后再口述`);
          const r = await recordWith(`虚构C4-${width}：保存后再口述`);
          assert.equal(sha(await bytesOf(atts(r)[0])), sha(audio));
        });

        await section('C5 原有：选已有音频照常随这一条保存；拒绝麦克风权限后提示、仍可文字手记保存', async p => {
          await open(p, 'learning');
          await field(p, 'observation').fill(`虚构C5-${width}：选的已有音频`);
          await panel(p).locator('[data-manual-audio]').setInputFiles({name: '虚构口述.wav', mimeType: 'audio/wav', buffer: wav});
          await panel(p).locator('[data-manual-audio-name]', {hasText: '所选音频（未经本页录音）'}).waitFor();
          await saveAndWait(p, `虚构C5-${width}：选的已有音频`);
          let r = await recordWith(`虚构C5-${width}：选的已有音频`);
          assert.equal(atts(r).length, 1); assert.equal(sha(await bytesOf(atts(r)[0])), sha(wav));
          await mic(p, () => { window.__mic.deny = true; });
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '没有麦克风权限');
          assert.equal(await panel(p).locator('[data-manual-record]').innerText(), '口述');
          await field(p, 'observation').fill(`虚构C5-${width}：拒绝权限后手记`);
          await saveAndWait(p, `虚构C5-${width}：拒绝权限后手记`);
          r = await recordWith(`虚构C5-${width}：拒绝权限后手记`);
          assert.equal(atts(r).length, 0);
          assert.equal(await mic(p, () => window.__mic.recorders.length), 0, 'no recorder without permission');
        });

        await section('C6 原有：录好后转写失败照样手填；保存回执丢失时输入与原音都保留，用同一次提交重试只存一条、原音只上传一次', async p => {
          const post = posted(p);
          await open(p, 'wrong');
          await p.route('**/api/transcribe', route => route.fulfill({status: 503, json: {error: '虚构：转写暂不可用'}}));
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '正在录音');
          await panel(p).locator('[data-manual-record]').click();
          const audio = webm('C6-' + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await panel(p).locator('[data-manual-transcribe]').click();
          await voice(p, '不会自动重试');
          assert.match(await panel(p).locator('[data-manual-voice]').innerText(), /原音已保存[\s\S]*直接手填/);
          const text = `虚构C6-${width}：转写失败后手填`;
          await field(p, 'text').fill(text); await field(p, 'answer').fill('7');
          let savedID = null;
          await p.route('**/api/wrong/save', async route => {
            if (savedID !== null) return route.continue();
            const resp = await route.fetch(), body = await resp.json();
            assert.equal(resp.status(), 200, JSON.stringify(body)); savedID = body.saved[0].id;
            return route.abort();
          });
          await panel(p).locator('[data-manual-save]').click();
          await panel(p).locator('[data-manual-msg]', {hasText: '没有收到保存结果'}).waitFor();
          assert.ok(savedID, 'the server saved before the receipt was lost');
          assert.deepEqual([await field(p, 'text').inputValue(), await panel(p).locator('[data-manual-audio-name]').innerText()], [text, '本次录音：口述.webm'], 'the input and its audio are kept');
          await panel(p).locator('[data-manual-save]', {hasText: '用同一次提交重试'}).click();
          await panel(p).locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
          await p.unroute('**/api/wrong/save');
          const r = await recordWith(text);
          assert.equal(String(r.id), String(savedID), 'the same record');
          assert.equal(atts(r).length, 1); assert.equal(sha(await bytesOf(atts(r)[0])), sha(audio));
          assert.equal(post.count('/api/upload'), 1, 'the recording was uploaded once');
        });

        await section('C7 原有：录音中不能换孩子（顶部切换与录入区下拉都不换）；录好后可换，原音留在原孩子的草稿并随它保存', async p => {
          await open(p, 'learning');
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '正在录音');
          await p.locator('[data-child-filter="child-2"]').first().click();
          await eventually(async () => /请先核对当前保存或处理结果/.test(await p.locator('#toast').innerText()), 'the switch is refused');
          await panel(p).locator('[data-wrong-child]').selectOption('示例小宇');
          await delay(300);
          assert.equal(await panel(p).locator('[data-wrong-child]').inputValue(), '示例星星');
          assert.equal(await p.locator('[data-child-filter="child-1"][aria-pressed="true"]').count() > 0, true);
          await panel(p).locator('[data-manual-record]').click();
          const audio = webm('C7-' + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await toChild(p, 'child-2');
          await eventually(async () => await panel(p).locator('[data-wrong-child]').inputValue() === '示例小宇', 'switched after recording');
          assert.equal(await panel(p).locator('[data-manual-audio-name]').count(), 0, 'the other child\'s entry has no audio');
          await toChild(p, 'child-1');
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await field(p, 'observation').fill(`虚构C7-${width}：换孩回来后保存`);
          await saveAndWait(p, `虚构C7-${width}：换孩回来后保存`);
          const r = await recordWith(`虚构C7-${width}：换孩回来后保存`);
          assert.equal(r.child, '示例星星'); assert.equal(sha(await bytesOf(atts(r)[0])), sha(audio));
        });

        // ---------- 录音出错一类：残段不是录音，失败不写成功 ----------
        const FAILED = '录音失败，这段没有保留；已写的内容都在，可直接保存，或再点“口述”重录。';
        const FAILED_KEPT = '录音失败，这段没有保留，原来的音频仍在；已写的内容都在，可直接保存，或再点“口述”重录。';
        const voiceText = async p => (await panel(p).locator('[data-manual-voice]').innerText()).trim();
        const tracks = p => mic(p, () => window.__mic.tracks.map(t => t.stops));
        const recordState = async p => { const b = panel(p).locator('[data-manual-record]'); return [(await b.innerText()).trim(), await b.isDisabled()]; };

        await section('C8 学习进展：录音中编码出错（error → 残段 → stop）：明说录音失败，不贴残段、不转写，麦克风只放开一次；已写的短文字经原“保存”只记这条进展，重开仍在、没有附件；可换孩，也可再点“口述”照常重录', async p => {
          const post = posted(p);
          await open(p, 'learning');
          const note = `虚构C8-${width}：录音出错后仍要保存这句观察`, again = `虚构C8-${width}：出错后重录的一条`;
          await field(p, 'observation').fill(note);
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '正在录音');
          await mic(p, b => window.__mic.fail(b), [...webm('C8-residue-' + width)]);
          await voice(p, '录音失败');
          const seen = {voice: await voiceText(p), audio: await panel(p).locator('[data-manual-audio-name]').count(), transcribe: await panel(p).locator('[data-manual-transcribe]').count(),
            record: await recordState(p), savable: !(await panel(p).locator('[data-manual-save]').isDisabled()), text: await field(p, 'observation').inputValue(),
            tracks: await tracks(p), writes: post.saves() + post.count('/api/transcribe')};
          assert.deepEqual(seen, {voice: FAILED, audio: 0, transcribe: 0, record: ['口述', false], savable: true, text: note, tracks: [1], writes: 0},
            'the failed segment is not kept as a recording, the text is, and the microphone is released once');
          await proof(p, 'C8-voice-failed');
          // 录音已经收尾：可以换到另一个孩子（那边没有这段、也没有这条提示），换回来文字与提示仍在
          await toChild(p, 'child-2');
          await eventually(async () => await panel(p).locator('[data-wrong-child]').inputValue() === '示例小宇', 'switched after the failed recording');
          assert.deepEqual([await panel(p).locator('[data-manual-audio-name]').count(), await panel(p).locator('[data-manual-voice]').count()], [0, 0], 'the other child\'s entry is untouched');
          await toChild(p, 'child-1');
          await eventually(async () => await field(p, 'observation').inputValue() === note, 'the text is still in the first child\'s entry');
          assert.equal(await voiceText(p), FAILED);
          await saveAndWait(p, note);
          assert.deepEqual([post.count('/api/record'), post.count('/api/upload'), post.count('/api/transcribe')], [1, 0, 0], 'only the progress itself is written');
          const r = await recordWith(note);
          assert.deepEqual([r.child, atts(r).length], ['示例星星', 0]);
          // 出错后在同一页再点“口述”：照常录，这一条带上新录的原音
          await field(p, 'observation').fill(again);
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '正在录音');
          await panel(p).locator('[data-manual-record]').click();
          const audio = webm('C8-' + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await saveAndWait(p, again);
          const r2 = await recordWith(again);
          assert.equal(atts(r2).length, 1); assert.equal(sha(await bytesOf(atts(r2)[0])), sha(audio), 'the re-recorded original byte for byte');
          assert.deepEqual([post.count('/api/upload'), post.count('/api/transcribe'), await tracks(p)], [1, 0, [1, 1]], 'only the good recording was uploaded');
          // 重开：两条进展都在列表里，出错那条没有原件，重录那条有
          await open(p, 'learning');
          const card = p.locator(`[data-progress-record="${r.id}"]`), card2 = p.locator(`[data-progress-record="${r2.id}"]`);
          await card.waitFor(); await card2.waitFor();
          assert.ok((await card.innerText()).includes(note), 'the saved text after reopening');
          assert.deepEqual([await card.locator('[data-progress-originals]').count(), await card2.locator('[data-progress-originals]').count()], [0, 1]);
        });

        await section('C9 错题本：先选好的已有音频、框好的原图不被出错的一段换掉；保存只带原来所选的音频（字节一致）和原图、原框，残段不上传、不转写', async p => {
          const post = posted(p);
          await open(p, 'wrong');
          const text = `虚构C9-${width}：框好的题，口述出错`;
          await panel(p).locator('[data-manual-audio]').setInputFiles({name: '虚构C9.wav', mimeType: 'audio/wav', buffer: wav});
          await panel(p).locator('[data-manual-audio-name]', {hasText: '所选音频（未经本页录音）'}).waitFor();
          const photo = pngOf(240, 160);
          await panel(p).locator('[data-manual-photo]').setInputFiles({name: '虚构C9.png', mimeType: 'image/png', buffer: photo});
          const stage = panel(p).locator('[data-manual-stage]');
          await eventually(async () => (await stage.locator('img').count()) === 1 && (await stage.locator('img').evaluate(i => i.naturalWidth)) === 240, 'photo decoded');
          await stage.locator('img').scrollIntoViewIfNeeded();
          const bb = await stage.locator('img').boundingBox();
          await p.mouse.move(bb.x + bb.width * 0.1, bb.y + bb.height * 0.2);
          await p.mouse.down();
          await p.mouse.move(bb.x + bb.width * 0.6, bb.y + bb.height * 0.7, {steps: 4});
          await p.mouse.up();
          await panel(p).locator('[data-manual-region]').waitFor();
          const box = await panel(p).locator('[data-manual-region]').getAttribute('style');
          await field(p, 'text').fill(text); await field(p, 'answer').fill('5');
          await panel(p).locator('[data-manual-record]').click();
          await voice(p, '正在录音');
          await mic(p, b => window.__mic.fail(b), [...webm('C9-residue-' + width)]);
          await voice(p, '录音失败');
          const seen = {voice: await voiceText(p), audio: (await panel(p).locator('[data-manual-audio-name]').innerText()).trim(),
            box: await panel(p).locator('[data-manual-region]').getAttribute('style'), photo: await panel(p).locator('[data-manual-photo-name]').count(),
            text: [await field(p, 'text').inputValue(), await field(p, 'answer').inputValue()], record: await recordState(p), tracks: await tracks(p),
            writes: post.saves() + post.count('/api/transcribe')};
          assert.deepEqual(seen, {voice: FAILED_KEPT, audio: '所选音频（未经本页录音）：虚构C9.wav', box, photo: 1, text: [text, '5'], record: ['口述', false], tracks: [1], writes: 0},
            'the chosen audio, photo and box stay; the failed segment replaces nothing');
          await proof(p, 'C9-kept-chosen-audio');
          await saveAndWait(p, text);
          const r = await recordWith(text);
          assert.equal(atts(r).length, 2, 'the photo and the chosen audio');
          assert.deepEqual([sha(await bytesOf(atts(r)[0])), sha(await bytesOf(atts(r)[1]))], [sha(photo), sha(wav)], 'the original photo and the chosen audio, byte for byte');
          assert.deepEqual([post.count('/api/upload'), post.count('/api/transcribe')], [2, 0], 'no failed fragment uploaded');
          const card = p.locator('[data-wrong-record]', {hasText: text});
          await card.locator('[data-grove-recognize]').click();
          await card.locator('[data-inline-region]').waitFor();
          const src = await card.locator('[data-inline-stage] img').getAttribute('src');
          assert.equal(sha(Buffer.from(await (await fetch(new URL(src, host.url))).arrayBuffer())), sha(photo), 'reopened with the original photo and its box');
        });

        await section('C10 空段与旧事件：录好的一段之后，停止时什么都没录到不换掉它；下一段录音中，前面几段迟到的 stop、残段、error 清不掉它的标记（仍不能保存）、换不掉原音；保存只带最后录好的这段', async p => {
          const post = posted(p);
          await open(p, 'learning');
          const record = panel(p).locator('[data-manual-record]'), save = panel(p).locator('[data-manual-save]');
          const note = `虚构C10-${width}：几段录音之后保存`;
          await field(p, 'observation').fill(note);
          await record.click(); await voice(p, '正在录音'); await record.click();
          await mic(p, b => window.__mic.deliver(b), [...webm('C10-A-' + width)]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await record.click(); await voice(p, '正在录音'); await record.click();
          await mic(p, () => window.__mic.deliver([]));
          await voice(p, '没有录到声音');
          const seen = {empty: await voiceText(p), kept: (await panel(p).locator('[data-manual-audio-name]').innerText()).trim(), emptyRecord: await recordState(p)};
          await record.click(); await voice(p, '正在录音');
          await mic(p, b => { const m = window.__mic; m.deliver(b, 0); m.fail(b, {at: 1}); m.deliver(b, 1); m.fail(b, {at: 0, stop: false}); }, [...webm('C10-stale-' + width)]);
          await delay(300);
          Object.assign(seen, {whileRecording: [await recordState(p), await save.isDisabled(), await voiceText(p)]});
          await force(save); await delay(300);
          seen.writesWhileRecording = post.saves();
          await record.click();
          const last = webm('C10-C-' + width);
          await mic(p, b => window.__mic.deliver(b), [...last]);
          await voice(p, '已录好');
          seen.tracks = await tracks(p);
          assert.deepEqual(seen, {empty: '没有录到声音，这段没有保留，原来的音频仍在；已写的内容都在，可直接保存，或再点“口述”重录。', kept: '本次录音：口述.webm', emptyRecord: ['口述', false],
            whileRecording: [['停止录音', false], true, '正在录音（最长3分钟），再点一次停止；录好后再保存。'], writesWhileRecording: 0, tracks: [1, 1, 1]},
            'an empty segment keeps the earlier recording; stale events of earlier segments neither unlock nor replace the running one');
          await saveAndWait(p, note);
          const r = await recordWith(note);
          assert.equal(atts(r).length, 1); assert.equal(sha(await bytesOf(atts(r)[0])), sha(last), 'only the last good recording, byte for byte');
          assert.equal(post.count('/api/upload'), 1);
        });

        await section('C11 一段只交回一次：录好并已存原音（转写失败）后，同一段重复的 stop 不再交回、不重传；再录一段出错后浏览器没再发 stop 且仍在录：页面自己停下、放开麦克风，原来的音频仍在；保存只上传一次，重开仍在', async p => {
          const post = posted(p);
          await open(p, 'learning');
          await p.route('**/api/transcribe', route => route.fulfill({status: 503, json: {error: '虚构：转写暂不可用'}}));
          const record = panel(p).locator('[data-manual-record]');
          const note = `虚构C11-${width}：一段只交回一次`;
          await field(p, 'observation').fill(note);
          await record.click(); await voice(p, '正在录音'); await record.click();
          const audio = webm('C11-' + width);
          await mic(p, b => window.__mic.deliver(b), [...audio]);
          await panel(p).locator('[data-manual-audio-name]', {hasText: '本次录音'}).waitFor();
          await panel(p).locator('[data-manual-transcribe]').click();
          await voice(p, '不会自动重试');
          const afterTranscribe = await voiceText(p);
          await mic(p, b => window.__mic.deliver(b, 0), [...webm('C11-duplicate-' + width)]);
          await delay(300);
          const seen = {duplicate: (await voiceText(p)) === afterTranscribe, uploads: post.count('/api/upload')};
          await record.click(); await voice(p, '正在录音');
          await mic(p, b => window.__mic.fail(b, {stop: false, recording: true}), [...webm('C11-residue-' + width)]);
          await voice(p, '录音失败');
          Object.assign(seen, {failed: await voiceText(p), record: await recordState(p), savable: !(await panel(p).locator('[data-manual-save]').isDisabled()),
            stopped: await mic(p, () => window.__mic.recorders.map(r => [r.state, r.stops])), tracks: await tracks(p)});
          await mic(p, b => window.__mic.deliver(b, 1), [...webm('C11-late-' + width)]);
          await delay(300);
          Object.assign(seen, {afterLate: [await voiceText(p), (await panel(p).locator('[data-manual-audio-name]').innerText()).trim()]});
          assert.deepEqual(seen, {duplicate: true, uploads: 1, failed: FAILED_KEPT, record: ['口述', false], savable: true,
            stopped: [['inactive', 1], ['inactive', 1]], tracks: [1, 1], afterLate: [FAILED_KEPT, '本次录音：口述.webm']},
            'a repeated stop delivers nothing again; an error without stop still ends the segment once and keeps the earlier audio');
          await saveAndWait(p, note);
          await p.unroute('**/api/transcribe');
          const r = await recordWith(note);
          assert.equal(atts(r).length, 1); assert.equal(sha(await bytesOf(atts(r)[0])), sha(audio), 'the one good recording, byte for byte');
          assert.deepEqual([post.count('/api/upload'), post.count('/api/transcribe')], [1, 1], 'uploaded once (kept from the transcription), transcribed only when asked');
          await open(p, 'learning');
          await p.locator(`[data-progress-record="${r.id}"] [data-progress-originals]`).waitFor();
        });
      } finally { await host.stop(); }
    }
  } catch (e) { report.error = String(e.stack || e).slice(0, 3000); }
  finally {
    await browser?.close();
    report.passed = !report.error && report.sections.length === 46 && report.sections.every(s => s.ok);
    fs.writeFileSync(path.join(out, 'RESULT.json'), JSON.stringify(report, null, 1));
    for (const s of report.sections) console.log((s.ok ? 'PASS' : 'FAIL') + ' ' + s.width + ' ' + s.name + (s.ok ? '' : '\n  ' + s.error.split('\n').slice(0, 4).join('\n  ')));
    if (report.error) console.log('ERROR ' + report.error);
    console.log((report.passed ? 'PASS' : 'FAIL') + ' manual owner ' + path.join(out, 'RESULT.json'));
    process.exitCode = report.passed ? 0 : 1;
  }
})();
