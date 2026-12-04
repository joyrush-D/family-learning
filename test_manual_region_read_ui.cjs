// 记一笔“读这道题”（AC13）：错题本主页同一短录入，选图→框出一道→家长明确点“读这道题”才读一次→题面/孩子原答两栏就地改→原手记保存→筛选重开。
// 全虚构：程序生成的纯色小图；后台“读图”是固定假回执（按图宽给 5＋2/3、5－2/8、5□2 待核、失败、7－4/3），每次调用记一行到计数文件，
// 不配置、不调用任何实际产品模型。无头 Chromium，不开窗口。可选 PLAYWRIGHT_MODULE、PLAYWRIGHT_CHANNEL、FAMILY_TEST_PYTHON、MANUAL_UI_PROOF_DIR。
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const crypto = require('node:crypto');
const net = require('node:net');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const {setTimeout: delay} = require('node:timers/promises');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

async function eventually(check, label, timeout = 12000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) { if (await check()) return; await delay(50); }
  throw Error('Timed out: ' + label);
}

async function server(counter) {
  const socket = net.createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const env = {...process.env};
  for (const k of Object.keys(env)) if (k.startsWith('FAMILY_') || /API_KEY|OPENAI|ARK_|DOUBAO|VOLC/i.test(k)) delete env[k];
  const launch = `import app, runpy, struct, sys
app.family_llm.configuration=lambda *a,**k:('https://example.invalid','synthetic')
import family_llm, family_wrong_questions as fwq
counter = sys.argv[2]
RECEIPTS = {240: (('5＋2', ''), ('3', ''), '算式旁有红叉'), 260: (('5－2', ''), ('8', ''), ''),
            280: (('5□2', '运算符被笔画盖住，看不清是＋还是－'), ('3', ''), ''), 220: (('7－4', ''), ('3', ''), '')}
def read_region(image, box, timeout=90, **kw):
    width = struct.unpack('>I', image['data'][16:20])[0]
    with open(counter, 'a') as f: f.write('%d %d %d %d %d %d\\n' % (width, len(image['data']), box['x'], box['y'], box['w'], box['h']))
    if width == 300: raise family_llm.LLMDraftError('模型服务连接失败或超时；原件未改动，请重试或手动记录')
    (q, qu), (a, au), marks = RECEIPTS[width]
    return dict(question=dict(text=q, unclear=qu), answer=dict(text=a, unclear=au), marks=marks)
fwq.read_region = read_region
sys.argv = ['demo.py', '--port', sys.argv[1]]
runpy.run_path('demo.py', run_name='__main__')`;
  const child = spawn(process.env.FAMILY_TEST_PYTHON || 'python3', ['-c', launch, String(port), counter],
    {cwd: __dirname, env, stdio: ['ignore', 'pipe', 'pipe']});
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
    }, 'synthetic server');
    return {url, stop};
  } catch (e) { await stop(); throw e; }
}

function pngOf(w, h) {
  const crc = buf => zlib.crc32(buf) >>> 0;
  const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const body = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4); c.writeUInt32BE(crc(body)); return Buffer.concat([len, body, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  // 左右两半不同灰度：放大图取的是原图对应范围的真实像素，可逐点核对。
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(Math.floor(w / 2) * 3, 0x40), Buffer.alloc((w - Math.floor(w / 2)) * 3, 0xd0)]);
  const raw = Buffer.concat(Array.from({length: h}, () => row));
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
const sha = b => crypto.createHash('sha256').update(b).digest('hex');

async function proof(p, name) {
  if (process.env.MANUAL_UI_PROOF_DIR) {
    await fs.mkdir(process.env.MANUAL_UI_PROOF_DIR, {recursive: true});
    await p.screenshot({path: path.join(process.env.MANUAL_UI_PROOF_DIR, name + '.png'), fullPage: true});
  }
}

(async () => {
  let browser;
  const scratch = await fs.mkdtemp(path.join(os.tmpdir(), 'synthetic-region-read-'));
  try {
    browser = await chromium.launch({headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? {channel: process.env.PLAYWRIGHT_CHANNEL} : {})});
    for (const width of [360, 1440]) {
      const counter = path.join(scratch, `reads-${width}.txt`);
      await fs.writeFile(counter, '');
      const host = await server(counter);
      const p = await browser.newPage({viewport: {width, height: 900}});
      const errors = [], requests = [];
      p.on('pageerror', e => errors.push(e.message));
      p.on('request', r => { if (new URL(r.url()).pathname === '/api/wrong/read') requests.push(JSON.parse(r.postData() || '{}')); });
      const modelCalls = async () => (await fs.readFile(counter, 'utf8')).split('\n').filter(Boolean).map(l => l.split(' ').map(Number));
      try {
        await p.goto(host.url);
        await p.locator('[data-grove-tab="wrong"]').first().click();
        const panel = p.locator('[data-grove-manual-root] [data-manual]');
        await panel.locator('[data-manual-kind="wrong"][aria-pressed="true"]').waitFor();
        const field = k => panel.locator(`[data-manual-field="${k}"]`);
        const stage = panel.locator('[data-manual-stage]');
        const pick = async (w, name, idle = true) => {
          if (idle) await p.waitForLoadState('networkidle');  // 可操作：没有进行中的读回/重渲染，再选文件（读取被挡住时不等）
          const bytes = pngOf(w, 160);
          await panel.locator('[data-manual-photo]').setInputFiles({name, mimeType: 'image/png', buffer: bytes});
          await eventually(async () => (await stage.locator('img').count()) === 1 && (await stage.locator('img').evaluate(i => i.naturalWidth)) === w, 'photo decoded');
          return bytes;
        };
        // 只读当下有没有（不等元素出现）：没有框/提示时立即得到空值。
        const now = async (selector, read) => { const el = panel.locator(selector); return await el.count() ? read(el.first()) : null; };
        const frame = async (a, b) => {
          const before = await now('[data-manual-region]', el => el.getAttribute('style'));
          await stage.locator('img').scrollIntoViewIfNeeded();
          const bb = await stage.locator('img').boundingBox();
          await p.mouse.move(bb.x + bb.width * a[0], bb.y + bb.height * a[1]);
          await p.mouse.down();
          await p.mouse.move(bb.x + bb.width * b[0], bb.y + bb.height * b[1], {steps: 4});
          await p.mouse.up();
          await eventually(async () => {
            const after = await now('[data-manual-region]', el => el.getAttribute('style'));
            return after && after !== before;
          }, 'new frame drawn');
        };
        const status = async () => (await now('[data-manual-read-status]', el => el.innerText())) || '';
        const clearPhoto = async () => { await panel.locator('[data-manual-photo-clear]').click(); await stage.waitFor({state: 'detached'}); };

        // A. 原图 5−2、孩子写 3；假回执读成 5＋2/3。选图、拖框、放大都不读；明确点一次才读一次。只改题面，原答 3 与原图、范围原样。
        const photoA = await pick(240, '虚构减法.png');
        await field('subject').fill('数学');  // 页面已稳定（首次读回与重绘之后）再填，免得输入落在被替换的旧输入框上
        await frame([0.1, 0.2], [0.6, 0.7]);
        const crop = panel.locator('[data-manual-crop]');
        await crop.locator('canvas').waitFor();
        // 放大图是这张原图对应范围的原像素：所记源矩形与框一致，左半深灰、右半浅灰
        const shown = await crop.evaluate(f => ({src: f.dataset.cropSource, nat: f.dataset.cropNatural}));
        assert.equal(shown.nat, '240,160');
        const [sx, sy, sw, sh] = shown.src.split(',').map(Number);
        assert.ok(Math.abs(sx - 24) <= 2 && Math.abs(sy - 32) <= 2 && Math.abs(sw - 120) <= 3 && Math.abs(sh - 80) <= 3, shown.src);
        const px = await crop.locator('canvas').evaluate(c => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; return [d[0], d[(c.width - 1) * 4]]; });
        assert.deepEqual(px, [0x40, 0xd0], 'the zoom shows the real pixels of this region');
        assert.equal(requests.length, 0, 'picking, framing and zooming never read');
        assert.equal((await modelCalls()).length, 0);
        await proof(p, `region-read-${width}-framed`);
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => await field('text').inputValue() === '5＋2', 'question draft filled');
        assert.equal(await field('answer').inputValue(), '3');
        assert.equal(requests.length, 1);
        const calls = await modelCalls();
        assert.equal(calls.length, 1);
        assert.equal(calls[0][0], 240);
        assert.equal(calls[0][1], photoA.length, 'the original bytes were read, not a crop');
        assert.deepEqual(Object.keys(requests[0]).sort(), ['attachment', 'child', 'region']);
        assert.match(await panel.locator('[data-manual-read-marks]').innerText(), /红叉/);
        assert.doesNotMatch(await field('text').inputValue() + await field('answer').inputValue(), /红叉/, 'teacher marks stay out of both fields');
        assert.equal(await panel.locator('.wrong-manual-pair .wrong-manual-field').count(), 2);
        await field('text').fill('5－2');
        assert.deepEqual([await field('subject').inputValue(), await field('answer').inputValue()], ['数学', '3']);
        await proof(p, `region-read-${width}-draft`);
        // 保存回执丢失：服务器真的已存后才丢回执；同一次提交重试只留一条
        let savedID = null;
        await p.route('**/api/wrong/save', async route => {
          if (savedID !== null) return route.continue();
          const resp = await route.fetch(), out = await resp.json();
          assert.equal(resp.status(), 200, JSON.stringify(out));
          savedID = out.saved[0].id;
          return route.abort();
        });
        await panel.locator('[data-manual-save]').click();
        await panel.locator('[data-manual-msg]', {hasText: '没有收到保存结果'}).waitFor();
        assert.equal(await field('text').inputValue(), '5－2');
        await panel.locator('[data-manual-save]', {hasText: '用同一次提交重试'}).click();
        await panel.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        await p.unroute('**/api/wrong/save');
        const card = p.locator(`[data-wrong-record="${savedID}"]`);
        await card.waitFor();
        assert.equal(await p.locator('[data-wrong-record]', {hasText: '5－2'}).count(), 1, 'one card for one record');
        assert.match(await card.innerText(), /题面：5－2/);
        assert.match(await card.innerText(), /学生原答：3/);
        assert.equal(await card.getAttribute('data-wrong-state'), '待订正');
        // 筛选重开：科目/日期/状态，同一条只出现一次；刷新重开同一原框和原图字节，期间不再读
        await p.locator('[data-grove-wrong-filter="subject"]').selectOption('数学');
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('待订正');
        await eventually(async () => await p.locator('[data-wrong-record]', {hasText: '5－2'}).count() === 1, 'filtered once');
        await p.reload();
        await p.locator('[data-grove-tab="wrong"]').first().click();
        await card.waitFor();
        assert.equal(await p.locator(`[data-wrong-record="${savedID}"]`).count(), 1);
        await card.locator('[data-grove-recognize]').click();
        await card.locator('[data-inline-region]').waitFor();
        assert.equal(await card.locator('[data-inline-fix] [data-manual-fixfield="question"]').inputValue(), '5－2');
        assert.equal(await card.locator('[data-inline-fix] [data-manual-fixfield="answer"]').inputValue(), '3');
        const src = await card.locator('[data-inline-stage] img').getAttribute('src');
        assert.equal(sha(await (await p.request.get(new URL(src, host.url).href)).body()), sha(photoA), 'the original photo bytes are kept');
        await card.locator('[data-manual-fix-cancel]').click();
        assert.equal((await modelCalls()).length, 1, 'saving, retrying, filtering and reopening never read');

        // B. 只改原答反例：读成 5－2/8，题面不动、只把原答改回 3
        await pick(260, '虚构原答.png');
        await frame([0.15, 0.15], [0.7, 0.75]);
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => await field('answer').inputValue() === '8', 'answer draft filled');
        assert.equal(await field('text').inputValue(), '5－2');
        await field('answer').fill('3');
        await panel.locator('[data-manual-save]').click();
        await panel.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        await eventually(async () => await p.locator('[data-wrong-record]', {hasText: '题面：5－2'}).count() === 2, 'second record shown');
        assert.equal(await p.locator('[data-wrong-record]', {hasText: '学生原答：3'}).filter({hasText: '题面：5－2'}).count(), 2);
        assert.equal(await p.locator('[data-wrong-record]', {hasText: '学生原答：8'}).count(), 0, 'the misread answer was not saved');

        // C. 模糊保待核：□ 占位与原因进“看不清原因”，保存即待核、原因重开可见，不算答错
        await pick(280, '虚构模糊.png');
        await frame([0.1, 0.1], [0.6, 0.6]);
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => await field('text').inputValue() === '5□2', 'ambiguous draft filled');
        assert.match(await field('unknown').inputValue(), /运算符被笔画盖住/);
        await panel.locator('[data-manual-save]').click();
        const pending = p.locator('[data-wrong-record][data-wrong-state="待核"]', {hasText: '5□2'});
        await pending.waitFor();
        assert.match(await pending.innerText(), /运算符被笔画盖住/);
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('待核');
        await eventually(async () => await p.locator('[data-wrong-record]').count() === 1, 'pending filter shows the one pending record');
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('');
        await p.locator('[data-grove-wrong-filter="subject"]').selectOption('');

        // D. 换框、换图：读取进行中被挡住，家长换了框/图；迟到的回执作废，两栏不被填
        let release;
        const hold = () => new Promise(r => release = r);
        let gate = hold();
        await p.route('**/api/wrong/read', async route => { await gate; return route.continue(); });
        await pick(220, '虚构换框.png');
        await frame([0.1, 0.1], [0.5, 0.5]);
        let before = requests.length;
        const calledBefore = (await modelCalls()).length;
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => requests.length === before + 1, 'read sent');
        await panel.locator('[data-manual-save][disabled]').waitFor();  // 这一框在读：不能同时保存
        await frame([0.3, 0.3], [0.9, 0.9]);
        release();
        await eventually(async () => /没有采用/.test(await status()), 'stale box receipt dropped');
        assert.equal(await field('text').inputValue(), '');
        assert.equal(await field('answer').inputValue(), '');
        gate = hold();
        before = requests.length;
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => requests.length === before + 1, 'read sent again');
        await pick(240, '虚构换图.png', false);
        release();
        await eventually(async () => (await modelCalls()).length === calledBefore + 2, 'both held reads reached the fake once each');
        await delay(300);
        assert.equal(requests.length, before + 1, 'changing the box or the photo never sends a read by itself');
        assert.equal(await field('text').inputValue(), '');
        assert.equal(await field('answer').inputValue(), '');
        await clearPhoto();

        // E. 手动编辑后迟到回执：家长已写的题面不被覆盖（另给“用读到的替换”），空着的原答照常填入
        gate = hold();
        await pick(220, '虚构迟到.png');
        await frame([0.1, 0.1], [0.5, 0.5]);
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => await panel.locator('[data-manual-read][disabled]').count() === 1, 'reading');
        await field('text').fill('家长自己写的题面');
        release();
        await eventually(async () => await field('answer').inputValue() === '3', 'empty answer filled by the late receipt');
        assert.equal(await field('text').inputValue(), '家长自己写的题面');
        await panel.locator('[data-manual-read-apply]').click();
        assert.equal(await field('text').inputValue(), '7－4');
        await clearPhoto();
        await field('text').fill(''); await field('answer').fill('');

        // F. 换孩：示例星星读取进行中切到示例小宇；回执不进小宇的草稿，回到星星才在原草稿里
        gate = hold();
        await pick(220, '虚构换孩.png');
        await frame([0.1, 0.1], [0.5, 0.5]);
        before = (await modelCalls()).length;
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => await panel.locator('[data-manual-read][disabled]').count() === 1, 'reading before switch');
        // 主页顶部“当前孩子”切换（原入口）；录入区随之换成另一孩子自己的草稿
        await p.locator('[data-child-filter="child-2"]').first().click();
        await eventually(async () => await panel.locator('[data-wrong-child]').inputValue() === '示例小宇' && await panel.locator('[data-manual-stage]').count() === 0, 'switched child');
        release();
        await eventually(async () => (await modelCalls()).length === before + 1, 'held read reached the fake once');
        await delay(300);
        assert.equal(await field('text').inputValue(), '');
        assert.equal(await field('answer').inputValue(), '');
        assert.equal(await panel.locator('[data-manual-stage]').count(), 0, 'no photo crossed to the other child');
        await p.locator('[data-child-filter="child-1"]').first().click();
        await eventually(async () => await field('text').inputValue() === '7－4', 'the original child keeps its own read draft');
        assert.equal(await field('answer').inputValue(), '3');
        await p.unroute('**/api/wrong/read');
        await clearPhoto();
        await field('text').fill(''); await field('answer').fill('');

        // G. 读取失败：只读一次、不自动重试；两栏不动，仍可手填保存
        before = (await modelCalls()).length;
        await pick(300, '虚构失败.png');
        await frame([0.1, 0.1], [0.5, 0.5]);
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => /不会自动重试/.test(await status()), 'failure shown');
        await delay(500);
        assert.equal((await modelCalls()).length, before + 1, 'a failed read is not retried');
        assert.equal(await field('text').inputValue(), '');
        await field('text').fill('6－1');
        await field('answer').fill('4');
        await panel.locator('[data-manual-save]').click();
        await p.locator('[data-wrong-record]', {hasText: '6－1'}).waitFor();
        assert.equal(await p.locator('[data-wrong-record]', {hasText: '6－1'}).count(), 1);
        await proof(p, `region-read-${width}-list`);
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, 'no horizontal overflow');
        assert.deepEqual(errors, []);
        console.log(`PASS region read ${width}: ${(await modelCalls()).length} fake reads, ${requests.length} read requests, 0 product model calls`);
      } finally { await p.close(); await host.stop(); }
    }
  } finally { await browser?.close(); await fs.rm(scratch, {recursive: true, force: true}); }
})().catch(e => { console.error(e); process.exit(1); });
