// 记一笔“读这道题”（AC13）：错题本主页同一短录入，选图→框出一道→家长明确点“读这道题”才读一次→题面/孩子原答两栏就地改→原手记保存→筛选重开。
// 全虚构：程序生成的色块小图，另有页面画布编码、写入 Exif 方向 6 的竖存 JPEG。后台照常在本机按显示方向裁出这一框；
// 只把既有模型传输换成固定假回执（按裁片左上角像素给 5＋2/3、5－2/8、5□2 待核、失败、7－4/3、8□3 待核、先失败再读到 6＋1/9），每次调用记一行并留下收到的图，
// 不配置、不调用任何实际产品模型。无头 Chromium，不开窗口。可选 PLAYWRIGHT_MODULE、PLAYWRIGHT_CHANNEL、FAMILY_TEST_PYTHON、MANUAL_UI_PROOF_DIR。
// I–K 用真实按键与浏览器拼音合成（CDP Input.imeSetComposition），在扣住的上传/读回之间核同一个输入框的焦点、光标和合成不被读图更新拆掉。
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
  // 假模型只替换既有模型传输（_chat_json）：选图、框选、本机裁片和读题请求都照常走；它只看实际交来的那张图。
  // PNG 首行首像素在任何滤波下都不经预测：左上角灰度认出是哪张虚构图（竖存 JPEG 的框左上是白底），给对应回执。
  const launch = `import app, base64, runpy, struct, sys, zlib
app.family_llm.configuration=lambda *a,**k:('https://example.invalid','synthetic')
import family_llm
counter = sys.argv[2]
RECEIPTS = {0x40: (('5＋2', ''), ('3', ''), '算式旁有红叉'), 0x44: (('5－2', ''), ('8', ''), ''),
            0x48: (('5□2', '运算符被笔画盖住，看不清是＋还是－'), ('3', ''), ''), 0x50: (('7－4', ''), ('3', ''), ''),
            0x54: (('6＋1', ''), ('9', ''), ''), 0xff: (('8□3', '竖画很淡，看不清是＋还是－'), ('5', ''), '')}
def chat_json(messages, schema, name, timeout=60, **kw):
    images = [p for p in messages[1]['content'] if p['type'] == 'image_url']
    data = base64.b64decode(images[0]['image_url']['url'].split(',', 1)[1])
    pos, kinds, idat = 8, [], b''
    while pos < len(data):
        size, kind = struct.unpack('>I', data[pos:pos + 4])[0], data[pos + 4:pos + 8].decode('ascii')
        kinds.append(kind)
        if kind == 'IDAT': idat += data[pos + 8:pos + 8 + size]
        pos += 12 + size
    left = zlib.decompress(idat)[1]
    with open(counter, 'a+') as f:
        f.write('%s %d %d %d %d %d %s\\n' % (name, len(images), left, *struct.unpack('>II', data[16:24]), len(data), ','.join(sorted(set(kinds)))))
        f.seek(0); seen = [int(line.split()[2]) for line in f.read().splitlines()]; index = len(seen)
    with open('%s.%d.png' % (counter, index), 'wb') as f: f.write(data)
    # 0x4c 每次都失败；0x54 只有第一次失败，家长再点一次就读到（核失败后的一次重试）
    if left == 0x4c or left == 0x54 and seen.count(0x54) == 1: raise family_llm.LLMDraftError('模型服务连接失败或超时；原件未改动，请重试或手动记录')
    (q, qu), (a, au), marks = RECEIPTS[0xff if left > 200 else left]
    return dict(question=dict(text=q, unclear=qu), answer=dict(text=a, unclear=au), marks=marks)
family_llm._chat_json = chat_json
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

// 每张虚构图左半的灰度不同（假模型据此认图）；240 宽那张仍是 0x40，放大图逐点核对不变。
const LEFT = {240: 0x40, 250: 0x40, 260: 0x44, 280: 0x48, 300: 0x4c, 220: 0x50, 270: 0x54};
function pngOf(w, h, left = LEFT[w] ?? 0x40) {
  const crc = buf => zlib.crc32(buf) >>> 0;
  const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const body = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4); c.writeUInt32BE(crc(body)); return Buffer.concat([len, body, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  // 左右两半不同灰度：放大图取的是原图对应范围的真实像素，可逐点核对。
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(Math.floor(w / 2) * 3, left), Buffer.alloc((w - Math.floor(w / 2)) * 3, 0xd0)]);
  const raw = Buffer.concat(Array.from({length: h}, () => row));
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
const sha = b => crypto.createHash('sha256').update(b).digest('hex');

// 横向显示 480×320 的虚构题图（与外部虚构样张同一版面：右侧绿色题块里有不对称的横画与极淡竖画，框外左上红块、下方紫块），
// 按 Exif 方向 6 竖存：文件原像素 320×480，显示 (u, v) 存在 (x = v, y = 479 − u)。JPEG 由空白页画布编码，再紧跟 APP0 插入只含方向 6 的 Exif。
async function rotatedJPEG(browser) {
  const q = await browser.newPage();
  try {
    await q.setContent('<html></html>');
    const jpeg = Buffer.from(await q.evaluate(() => {
      const c = document.createElement('canvas'); c.width = 320; c.height = 480;
      const g = c.getContext('2d');
      const fill = (color, u0, v0, u1, v1) => { g.fillStyle = color; g.fillRect(v0, 480 - u1, v1 - v0, u1 - u0); };
      fill('#ffffff', 0, 0, 480, 320);
      fill('rgb(20,158,69)', 286, 94, 450, 216);
      fill('#ffffff', 316, 133, 339, 135);
      fill('rgb(145,199,158)', 327, 129, 328, 140);
      fill('rgb(224,18,31)', 30, 32, 78, 90);
      fill('rgb(122,33,189)', 190, 230, 231, 281);
      return c.toDataURL('image/jpeg', 0.95).split(',')[1];
    }), 'base64');
    assert.equal(jpeg.readUInt16BE(2), 0xffe0, 'canvas JPEG starts with JFIF APP0');
    const tiff = Buffer.from([0x4d, 0x4d, 0, 42, 0, 0, 0, 8, 0, 1, 0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, 6, 0, 0, 0, 0, 0, 0]);
    const body = Buffer.concat([Buffer.from('Exif\0\0', 'latin1'), tiff]);
    const app1 = Buffer.concat([Buffer.from([0xff, 0xe1, (body.length + 2) >> 8, (body.length + 2) & 255]), body]);
    const app0End = 4 + jpeg.readUInt16BE(4);
    return Buffer.concat([jpeg.subarray(0, app0End), app1, jpeg.subarray(app0End)]);
  } finally { await q.close(); }
}

// 用浏览器自己的 PNG 解码（与 sips 和后台无关）核对假模型收到的那张图：自然尺寸即文件宽高（没有方向标记可转），
// 各色块按最近色归类，返回绿色题块与题块内亮横画的范围、框外红/紫色像素数。
async function inspectCrop(browser, bytes) {
  const q = await browser.newPage();
  try {
    await q.setContent('<html></html>');
    return await q.evaluate(async b64 => {
      const i = new Image(); i.src = 'data:image/png;base64,' + b64; await i.decode();
      const c = document.createElement('canvas'); c.width = i.naturalWidth; c.height = i.naturalHeight;
      const g = c.getContext('2d'); g.drawImage(i, 0, 0);
      const d = g.getImageData(0, 0, c.width, c.height).data;
      const palette = {white: [255, 255, 255], green: [20, 158, 69], red: [224, 18, 31], purple: [122, 33, 189]};
      const near = (r, gg, b) => Object.entries(palette).sort((x, y) => ((x[1][0] - r) ** 2 + (x[1][1] - gg) ** 2 + (x[1][2] - b) ** 2) - ((y[1][0] - r) ** 2 + (y[1][1] - gg) ** 2 + (y[1][2] - b) ** 2))[0][0];
      const box = () => ({x0: Infinity, y0: Infinity, x1: -1, y1: -1});
      const grow = (o, x, y) => { o.x0 = Math.min(o.x0, x); o.y0 = Math.min(o.y0, y); o.x1 = Math.max(o.x1, x); o.y1 = Math.max(o.y1, y); };
      const green = box(), mark = box(); let foreign = 0;
      for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) {
        const o = (y * c.width + x) * 4, kind = near(d[o], d[o + 1], d[o + 2]);
        if (kind === 'red' || kind === 'purple') foreign++;
        if (kind === 'green') grow(green, x, y);
      }
      for (let y = green.y0 + 3; y <= green.y1 - 3; y++) for (let x = green.x0 + 3; x <= green.x1 - 3; x++) {
        const o = (y * c.width + x) * 4;
        if (Math.min(d[o], d[o + 1], d[o + 2]) > 200) grow(mark, x, y);
      }
      return {width: i.naturalWidth, height: i.naturalHeight, green, mark, foreign};
    }, bytes.toString('base64'));
  } finally { await q.close(); }
}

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
      const modelCalls = async () => (await fs.readFile(counter, 'utf8')).split('\n').filter(Boolean).map(l => {
        const [task, images, left, width, height, bytes, chunks] = l.split(' ');
        return {task, images: +images, left: +left, width: +width, height: +height, bytes: +bytes, chunks: chunks.split(',')};
      });
      const sentImage = async n => fs.readFile(`${counter}.${n}.png`);
      try {
        await p.goto(host.url);
        await p.locator('[data-grove-tab="wrong"]').first().click();
        const panel = p.locator('[data-grove-manual-root] [data-manual]');
        await panel.locator('[data-manual-kind="wrong"][aria-pressed="true"]').waitFor();
        const field = k => panel.locator(`[data-manual-field="${k}"]`);
        const stage = panel.locator('[data-manual-stage]');
        const pick = async (w, name, idle = true, file = {bytes: pngOf(w, 160), mimeType: 'image/png', natural: [w, 160]}) => {
          if (idle) await p.waitForLoadState('networkidle');  // 可操作：没有进行中的读回/重渲染，再选文件（读取被挡住时不等）
          await panel.locator('[data-manual-photo]').setInputFiles({name, mimeType: file.mimeType, buffer: file.bytes});
          await eventually(async () => (await stage.locator('img').count()) === 1
            && String(await stage.locator('img').evaluate(i => [i.naturalWidth, i.naturalHeight])) === String(file.natural), 'photo decoded');
          return file.bytes;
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
        // 同一个输入框（按元素句柄，不重新查找）此刻是否仍在页面上、仍是焦点，以及值和光标
        const focusOf = el => el.evaluate(e => ({connected: e.isConnected, focused: e === document.activeElement, value: e.value, caret: [e.selectionStart, e.selectionEnd]}));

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
        // 模型只收到本机裁好的这一框：一次读题任务、一张图，尺寸就是所框原像素（框边向外取整，至多多2像素），只有像素块，不是原图
        assert.deepEqual([calls[0].task, calls[0].images, calls[0].left], ['family_wrong_region_read', 1, 0x40]);
        assert.ok(calls[0].width - sw >= 0 && calls[0].width - sw <= 2 && calls[0].height - sh >= 0 && calls[0].height - sh <= 2, JSON.stringify([calls[0], shown.src]));
        assert.ok(calls[0].width < 240 && calls[0].height < 160 && sha(await sentImage(1)) !== sha(photoA), 'a crop of the framed question, not the original photo');
        assert.deepEqual(calls[0].chunks, ['IDAT', 'IEND', 'IHDR']);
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
        // 小宇这边正用键盘填科目：星星迟到的读回既不写进小宇的栏，也不拆掉这个输入框、不抢焦点
        await field('subject').click();
        await p.keyboard.type('科学');
        const otherChild = await field('subject').elementHandle();
        release();
        await eventually(async () => (await modelCalls()).length === before + 1, 'held read reached the fake once');
        await delay(300);
        assert.equal(await field('text').inputValue(), '');
        assert.equal(await field('answer').inputValue(), '');
        assert.equal(await panel.locator('[data-manual-stage]').count(), 0, 'no photo crossed to the other child');
        assert.deepEqual(await focusOf(otherChild), {connected: true, focused: true, value: '科学', caret: [2, 2]}, 'the other child keeps its field, focus and text');
        await field('subject').fill('');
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

        // H. 手机竖存的 JPEG（文件 320×480、Exif 方向 6；页面按方向显示成横向 480×320）：按显示画面框同一题，
        //    后台本机转正后只把这一框发给模型（以前这里是 409、读不到）。框外红/紫色块不在其中，题块与不对称横画在原位；
        //    保存待核，重开同一原框，原图字节不变。
        before = (await modelCalls()).length;
        const rotated = await rotatedJPEG(browser);
        await pick(480, '虚构竖存.jpg', true, {bytes: rotated, mimeType: 'image/jpeg', natural: [480, 320]});
        await frame([281 / 480, 90 / 320], [457 / 480, 220 / 320]);
        await panel.locator('[data-manual-read]').click();
        await eventually(async () => await field('text').inputValue() === '8□3', 'rotated photo read');
        assert.equal(await field('answer').inputValue(), '5');
        assert.match(await field('unknown').inputValue(), /竖画很淡/);
        const asked = requests[requests.length - 1].region;
        assert.deepEqual([asked.natural_width, asked.natural_height], [480, 320], 'the page frames the photo as displayed');
        const turned = (await modelCalls()).slice(before);
        assert.equal(turned.length, 1);
        assert.deepEqual([turned[0].task, turned[0].images, turned[0].chunks], ['family_wrong_region_read', 1, ['IDAT', 'IEND', 'IHDR']]);
        const seen = await inspectCrop(browser, await sentImage(before + 1));
        assert.deepEqual([seen.width, seen.height], [turned[0].width, turned[0].height], 'no orientation tag left to turn the crop again');
        assert.ok(Math.abs(seen.width - 176) <= 3 && Math.abs(seen.height - 130) <= 3, JSON.stringify(seen));
        assert.equal(seen.foreign, 0, 'no red or purple pixels from outside the frame');
        const near = (got, want) => Object.keys(want).every(k => Math.abs(got[k] - want[k]) <= 3);
        assert.ok(near(seen.green, {x0: 5, y0: 4, x1: 168, y1: 125}), 'question block in place: ' + JSON.stringify(seen.green));
        assert.ok(near(seen.mark, {x0: 35, y0: 43, x1: 57, y1: 44}), 'asymmetric mark upright and unmirrored: ' + JSON.stringify(seen.mark));
        await proof(p, `region-read-${width}-rotated`);
        await panel.locator('[data-manual-save]').click();
        const turnedCard = p.locator('[data-wrong-record][data-wrong-state="待核"]', {hasText: '8□3'});
        await turnedCard.waitFor();
        await turnedCard.locator('[data-grove-recognize]').click();
        await turnedCard.locator('[data-inline-region]').waitFor();
        const turnedSrc = await turnedCard.locator('[data-inline-stage] img').getAttribute('src');
        assert.equal(sha(await (await p.request.get(new URL(turnedSrc, host.url).href)).body()), sha(rotated), 'the rotated original bytes are kept');
        await turnedCard.locator('[data-manual-fix-cancel]').click();
        assert.equal((await modelCalls()).length, before + 1, 'saving and reopening never read');

        // I. 真实键盘与焦点（读图两次异步更新）：点“读这道题”后原图上传被扣住，家长已在题面用键盘打出 5-，焦点就在题面；
        //    放行上传：页面进入“正在读”，读图请求也已送到后台（假模型已读完），只扣住给页面的读回——还是原来那个输入框、仍有焦点，
        //    不重新点、不等重绘，直接再按 2；放行读回：题面精确是 5-2（读到的 5＋2 只放进“用读到的替换”），空着的原答自动填 3，
        //    焦点与光标仍在原处；保存后列表里就是 5-2 / 3。
        const latch = () => { let open; const shut = new Promise(r => open = r); return {shut, open}; };
        let upGate = latch(), upSeen = latch(), backGate = latch(), backSeen = latch(), uploads = 0;
        await p.route('**/api/upload', async route => { uploads++; upSeen.open(); await upGate.shut; return route.continue(); });
        await p.route('**/api/wrong/read', async route => { const resp = await route.fetch(); backSeen.open(); await backGate.shut; return route.fulfill({response: resp}); });
        before = (await modelCalls()).length;
        let asks = requests.length;
        await pick(250, '虚构键盘.png');
        await frame([0.1, 0.2], [0.6, 0.7]);
        await panel.locator('[data-manual-read]').click();
        await upSeen.shut;  // 原图上传已发出、被扣住：确定处在“正在保存原图”这一段
        assert.match(await status(), /正在保存原图/);
        await field('text').click();
        await p.keyboard.type('5-');
        const typed = await field('text').elementHandle();
        assert.deepEqual(await focusOf(typed), {connected: true, focused: true, value: '5-', caret: [2, 2]});
        upGate.open();
        await backSeen.shut;  // 上传已送达、页面已改成“正在读”，读图请求已在后台读完；读回仍扣着
        assert.match(await status(), /正在读这道题/);
        assert.deepEqual([requests.length, (await modelCalls()).length], [asks + 1, before + 1]);
        assert.deepEqual(await focusOf(typed), {connected: true, focused: true, value: '5-', caret: [2, 2]}, 'the upload finishing keeps the same field, focus and caret');
        assert.equal(await panel.locator('[data-manual-save][disabled]').count(), 1, 'this box is being read: no save yet');
        await p.keyboard.press('2');
        assert.equal((await focusOf(typed)).value, '5-2', 'the next key lands in the same field without refocusing');
        backGate.open();
        await eventually(async () => await field('answer').inputValue() === '3', 'the empty answer is filled by the receipt');
        assert.deepEqual(await focusOf(typed), {connected: true, focused: true, value: '5-2', caret: [3, 3]}, 'the receipt keeps the same field, focus and caret');
        assert.equal(await field('text').inputValue(), '5-2', 'the typed question is not replaced by the read 5＋2');
        assert.match(await status(), /没有被覆盖/);
        assert.equal(await panel.locator('[data-manual-read-apply]').count(), 1);
        assert.match(await panel.locator('[data-manual-read-marks]').innerText(), /红叉/);
        await p.keyboard.type('=');  // 读回之后接着打字仍进同一个输入框（读回当刻已核为精确 5-2）
        assert.equal((await focusOf(typed)).value, '5-2=');
        await p.keyboard.press('Backspace');
        assert.equal(uploads, 1);
        await panel.locator('[data-manual-save]').click();
        await panel.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        const keyed = p.locator('[data-wrong-record]', {hasText: '题面：5-2'});
        await keyed.waitFor();
        assert.equal(await keyed.count(), 1);
        assert.match(await keyed.innerText(), /学生原答：3/);

        // J. 读图失败后的一次重试（同一张照片、同一框）：第一次读回扣住时，家长在题面用键盘打 61、把光标移到中间，用拼音合成 jian；
        //    失败回执到达只改提示和按钮：还是同一个输入框、焦点、光标，拼音仍在合成，选字后是 6减1。再点一次“读这道题”
        //    （原图不重传：同一原件、同一框），这次读回扣住时家长在原答里写 4；读回到达，两栏都是家长写的，都不被覆盖
        //    （读到的 6＋1/9 另放“用读到的替换”），焦点与光标留在原答。假模型正好两次：失败不自动重试。
        backGate = latch(); backSeen = latch();
        before = (await modelCalls()).length; asks = requests.length;
        const uploadsBefore = uploads;
        await pick(270, '虚构重试.png');
        await frame([0.1, 0.1], [0.5, 0.5]);
        await panel.locator('[data-manual-read]').click();
        await backSeen.shut;  // 第一次读：后台已失败，页面还没收到
        await field('text').click();
        await p.keyboard.type('61');
        await p.keyboard.press('ArrowLeft');
        const composing = await field('text').elementHandle();
        await composing.evaluate(el => { window.composition = []; for (const k of ['compositionstart', 'compositionend']) el.addEventListener(k, e => window.composition.push(k + ':' + e.data)); });
        const ime = await p.context().newCDPSession(p);
        await ime.send('Input.imeSetComposition', {text: 'jian', selectionStart: 4, selectionEnd: 4});
        assert.deepEqual(await focusOf(composing), {connected: true, focused: true, value: '6jian1', caret: [5, 5]});
        backGate.open();
        await eventually(async () => /不会自动重试/.test(await status()), 'the failure is shown');
        assert.equal(await panel.locator('[data-manual-read]:not([disabled])').count(), 1, 'the same box can be read again');
        assert.deepEqual(await focusOf(composing), {connected: true, focused: true, value: '6jian1', caret: [5, 5]}, 'the failure keeps the same field, focus, caret and the pinyin being composed');
        await ime.send('Input.insertText', {text: '减'});
        assert.deepEqual(await focusOf(composing), {connected: true, focused: true, value: '6减1', caret: [2, 2]});
        assert.deepEqual(await p.evaluate(() => window.composition), ['compositionstart:', 'compositionend:减'], 'one uninterrupted composition');
        backGate = latch(); backSeen = latch();
        await panel.locator('[data-manual-read]').click();
        await backSeen.shut;
        await field('answer').click();
        await p.keyboard.type('4');
        const answered = await field('answer').elementHandle();
        backGate.open();
        await eventually(async () => /没有被覆盖/.test(await status()), 'the retried read arrived');
        assert.deepEqual(await focusOf(answered), {connected: true, focused: true, value: '4', caret: [1, 1]}, 'the retry receipt keeps the answer field, focus and caret');
        assert.equal(await field('text').inputValue(), '6减1', 'the typed question is not replaced by the read 6＋1');
        assert.equal(await panel.locator('[data-manual-read-apply]').count(), 1);
        assert.equal((await modelCalls()).length, before + 2, 'one failure and one explicit retry, never an automatic one');
        assert.equal(requests.length, asks + 2);
        assert.deepEqual(requests[asks + 1], requests[asks], 'the retry reads the same uploaded original and the same box');
        assert.equal(uploads, uploadsBefore + 1, 'the original is uploaded once for both reads');
        await ime.detach();
        await panel.locator('[data-manual-save]').click();
        await panel.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        const retried = p.locator('[data-wrong-record]', {hasText: '题面：6减1'});
        await retried.waitFor();
        assert.match(await retried.innerText(), /学生原答：4/);

        // K. 读取中把同一张照片重新选一次、在同一位置重新框（原来那份照片与框都已失效）：旧读回作废，空着的原答也不被它填；
        //    家长此时在新框的题面用键盘打字，旧读回到达不拆这个输入框、不抢焦点，新框可以另读。
        backGate = latch(); backSeen = latch();
        before = (await modelCalls()).length;
        const samePhoto = await pick(220, '虚构同图.png');
        await frame([0.1, 0.1], [0.5, 0.5]);
        await panel.locator('[data-manual-read]').click();
        await backSeen.shut;
        await pick(220, '虚构同图.png', false, {bytes: samePhoto, mimeType: 'image/png', natural: [220, 160]});
        await frame([0.1, 0.1], [0.5, 0.5]);
        await field('text').click();
        await p.keyboard.type('7-4');
        const reframed = await field('text').elementHandle();
        backGate.open();
        await eventually(async () => /没有采用/.test(await status()), 'the receipt for the earlier pick is dropped');
        assert.deepEqual(await focusOf(reframed), {connected: true, focused: true, value: '7-4', caret: [3, 3]}, 'the dropped receipt keeps the field, focus and caret');
        assert.equal(await field('answer').inputValue(), '', 'a receipt for the photo as first picked never fills the re-picked one');
        assert.equal(await panel.locator('[data-manual-read]:not([disabled])').count(), 1, 'the new box can be read');
        assert.equal((await modelCalls()).length, before + 1);
        await p.unroute('**/api/upload');
        await p.unroute('**/api/wrong/read');
        await clearPhoto();
        await field('text').fill('');

        await proof(p, `region-read-${width}-list`);
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, 'no horizontal overflow');
        assert.deepEqual(errors, []);
        console.log(`PASS region read ${width}: ${(await modelCalls()).length} fake reads, ${requests.length} read requests, 0 product model calls`);
      } finally { await p.close(); await host.stop(); }
    }
  } finally { await browser?.close(); await fs.rm(scratch, {recursive: true, force: true}); }
})().catch(e => { console.error(e); process.exit(1); });
