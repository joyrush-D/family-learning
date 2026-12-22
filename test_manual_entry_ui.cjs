// Disposable synthetic family only. Optional PLAYWRIGHT_MODULE, PLAYWRIGHT_CHANNEL,
// FAMILY_TEST_PYTHON and MANUAL_UI_PROOF_DIR; no real accounts or model calls.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const net = require('node:net');
const fs = require('node:fs/promises');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

async function eventually(check, label, timeout = 12000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) { if (await check()) return; await delay(50); }
  throw Error('Timed out: ' + label);
}

async function server() {
  const socket = net.createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const env = {...process.env};
  for (const k of Object.keys(env)) if (k.startsWith('FAMILY_')) delete env[k];
  const launch = `import app, runpy, sys
app.family_llm.configuration=lambda *a,**k:('https://example.invalid','synthetic')
import family_wrong_questions as fwq
def annotate(images, subject_hint='', timeout=90, **kw):
    assert 1 <= len(images) <= 3
    return {'pages': [
      {'page': 1, 'regions': [
        {'kind':'layout','box':{'x':10,'y':5,'w':900,'h':70},'label':'卷头','text':'虚构数学小测','answer':'','correction':'','uncertain':False},
        {'kind':'wrong_item','box':{'x':30,'y':200,'w':700,'h':120},'label':'第2题','text':'42 - 17 =','answer':'35','correction':'25','uncertain':False},
        {'kind':'wrong_item','box':{'x':30,'y':430,'w':690,'h':120},'label':'第4题','text':'81 ÷ 9 =','answer':'8','correction':'9','uncertain':True,'topic_hint':'整除','error_hint':'商算错'},
      ]},
      {'page': 2, 'regions': [
        {'kind':'wrong_item','box':{'x':40,'y':500,'w':400,'h':150},'label':'第3题','text':'chuāng wài','answer':'窗处','correction':'窗外','uncertain':True},
      ]}], 'uncertainties': ['第2页转写请对照原图']}
fwq.annotate_pages = annotate
sys.argv = ['demo.py', '--port', sys.argv[1]]
runpy.run_path('demo.py', run_name='__main__')`;
  const child = spawn(process.env.FAMILY_TEST_PYTHON || 'python3', ['-c', launch, String(port)],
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

const png = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64');

async function fit(p) {
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
}
async function proof(p, name) {
  if (process.env.MANUAL_UI_PROOF_DIR) {
    await fs.mkdir(process.env.MANUAL_UI_PROOF_DIR, {recursive: true});
    await p.screenshot({path: path.join(process.env.MANUAL_UI_PROOF_DIR, name + '.png'), fullPage: true});
  }
}


function pngOf(w, h) {
  const zlib = require('node:zlib');
  const crc = buf => zlib.crc32(buf) >>> 0;
  const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const body = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4); c.writeUInt32BE(crc(body)); return Buffer.concat([len, body, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.concat(Array.from({length: h}, () => Buffer.concat([Buffer.from([0]), Buffer.alloc(w * 3, 0xee)])));
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

const wav = Buffer.concat([Buffer.from('RIFF'), Buffer.from([36, 0, 0, 0]), Buffer.from('WAVEfmt '), Buffer.from([16, 0, 0, 0]),
  Buffer.from('01000100401f0000803e000002001000', 'hex'), Buffer.from('data'), Buffer.alloc(4)]);

(async () => {
  let browser;
  try {
    browser = await chromium.launch({headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? {channel: process.env.PLAYWRIGHT_CHANNEL} : {})});
    for (const width of [360, 1440]) {
      const host = await server();
      const p = await browser.newPage({viewport: {width, height: 900}});
      const errors = [];
      p.on('pageerror', e => errors.push(e.message));
      try {
        await p.goto(host.url);
        // 主页当前孩子的主模式“学习进展”：同一短录入默认记进展；模拟转写回执（不调用ASR、不证明转写质量），503 不自动重试
        await p.locator('[data-grove-tab="learning"]').first().click();
        const panel = p.locator('[data-grove-manual-root] [data-manual]');
        await panel.locator('[data-manual-kind="progress"][aria-pressed="true"]').waitFor();
        let calls = 0;
        await p.route('**/api/transcribe', route => { calls++; return calls === 1 ? route.fulfill({status: 503, json: {error: '转写服务暂不可用'}})
          : route.fulfill({json: {text: '今天分数应用题在提示后能解释单位1'}}); });
        await p.waitForLoadState('networkidle');  // 可操作：页面没有进行中的读回/重渲染，再选文件
        await panel.locator('[data-manual-audio]').setInputFiles({name: '虚构口述.wav', mimeType: 'audio/wav', buffer: wav});
        await panel.locator('[data-manual-transcribe]').click();
        await panel.locator('[data-manual-voice]', {hasText: '不会自动重试'}).waitFor();
        await delay(300);
        assert.equal(calls, 1);
        await panel.locator('[data-manual-transcribe]').click();
        await panel.locator('[data-manual-field="draft"]').waitFor();
        assert.equal(calls, 2);
        await panel.locator('[data-manual-fill="observation"]').click();
        assert.match(await panel.locator('[data-manual-field="observation"]').inputValue(), /单位1/);
        await panel.locator('[data-manual-field="subject"]').fill('数学');
        // 进展同时附一张虚构照片（与上面已选的原音一起作为同一原记录的原件）
        const progressPhoto = pngOf(120, 90);
        await p.waitForLoadState('networkidle');  // 可操作：页面没有进行中的读回/重渲染，再选文件
        await panel.locator('[data-manual-photo]').setInputFiles({name: '虚构进展.png', mimeType: 'image/png', buffer: progressPhoto});
        await panel.locator('[data-manual-photo-preview] img').waitFor();
        await panel.locator('[data-manual-save]').click();
        await p.locator('[data-progress-record]', {hasText: '解释单位1'}).waitFor();
        assert.equal(await p.locator('[data-progress-record]', {hasText: '解释单位1'}).count(), 1, 'one progress card');
        // 刷新后在同一主卡重开两份原件，并与上传原文件逐字节比对
        await p.reload();
        await p.locator('[data-grove-tab="learning"]').first().click();
        const progressCard = p.locator('[data-progress-record]', {hasText: '解释单位1'});
        await progressCard.locator('[data-progress-originals] .upload-item').nth(1).waitFor();
        const hrefs = await progressCard.locator('[data-progress-originals] .upload-name a').evaluateAll(as => as.map(a => a.href));
        assert.equal(hrefs.length, 2);
        const digest = b => require('node:crypto').createHash('sha256').update(b).digest('hex');
        const got = [];
        for (const href of hrefs) got.push(digest(await (await p.request.get(href)).body()));
        assert.deepEqual(got.sort(), [digest(progressPhoto), digest(wav)].sort());
        assert.equal(await progressCard.locator('[data-progress-originals] audio').count(), 1, 'the original audio plays in place');
        await proof(p, `manual-${width}-learning`);
        // 主模式“错题本”：默认记错题；普通进展不进错题本
        await p.locator('[data-grove-tab="wrong"]').first().click();
        await panel.locator('[data-manual-kind="wrong"][aria-pressed="true"]').waitFor();
        assert.equal(await p.locator('[data-wrong-record]', {hasText: '解释单位1'}).count(), 0);
        // 文字错题：服务器真的已存（先核HTTP 200与服务器ID）后才模拟回执丢失；同一次提交重试只留一条
        let savedID = null;
        await p.route('**/api/wrong/save', async route => {
          if (savedID !== null) return route.continue();
          const resp = await route.fetch(), out = await resp.json();
          assert.equal(resp.status(), 200, JSON.stringify(out));
          savedID = out.saved[0].id;
          return route.abort();
        });
        await panel.locator('[data-manual-field="subject"]').fill('数学');
        await panel.locator('[data-manual-field="text"]').fill('5＋2');
        await panel.locator('[data-manual-field="answer"]').fill('3');
        await panel.locator('[data-manual-save]').click();
        await panel.locator('[data-manual-msg]', {hasText: '没有收到保存结果'}).waitFor();
        assert.ok(savedID, 'the server saved before the receipt was dropped');
        assert.equal(await panel.locator('[data-manual-field="text"]').inputValue(), '5＋2');
        await panel.locator('[data-manual-save]', {hasText: '用同一次提交重试'}).click();
        await panel.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        await p.unroute('**/api/wrong/save');
        const card = p.locator(`[data-wrong-record="${savedID}"]`);
        await card.waitFor();
        assert.equal(await p.locator('[data-wrong-record]', {hasText: '5＋2'}).count(), 1, 'one card per record');
        // 刷新重开同一ID；主卡就地改识别：只改题面，原答不动 → 待核；家长明确核定“仍是错题” → 待订正；不弹通用记录表单
        await p.reload();
        await p.locator('[data-grove-tab="wrong"]').first().click();
        await card.waitFor();
        await card.locator('[data-grove-recognize]').click();
        await card.locator('[data-inline-fix] [data-manual-fixfield="question"]').fill('5－2');
        assert.equal(await card.locator('[data-inline-fix] [data-manual-fixfield="answer"]').inputValue(), '3');
        await card.locator('[data-inline-fix] [data-manual-fix-save]').click();
        await p.locator(`[data-wrong-record="${savedID}"][data-wrong-state="待核"]`).waitFor();
        assert.match(await card.innerText(), /题面：5－2/);
        assert.match(await card.innerText(), /学生原答：3/);
        await card.locator('[data-grove-recognize]').click();
        await card.locator('[data-inline-verdict="wrong"]').click();
        await p.locator(`[data-wrong-record="${savedID}"][data-wrong-state="待订正"]`).waitFor();
        assert.equal(await p.locator('#recordDialog[open]').count(), 0, 'the generic record dialog does not open');
        // 模糊未知：原因保存可见，不算答错；按状态筛选；家长核定“识别误差，不算错”
        await panel.locator('[data-manual-field="text"]').fill('5 ? 2');
        await panel.locator('[data-manual-more]').click();
        await panel.locator('[data-manual-field="unknown"]').fill('运算符号模糊');
        await panel.locator('[data-manual-save]').click();
        const pend = p.locator('[data-wrong-record][data-wrong-state="待核"]', {hasText: '运算符号模糊'});
        await pend.waitFor();
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('待核');
        await eventually(async () => await p.locator('[data-wrong-record]').count() === 1, 'pending filter');
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('');
        await eventually(async () => await p.locator('[data-wrong-record]').count() === 2, 'all states');
        await pend.locator('[data-grove-recognize]').click();
        await pend.locator('[data-inline-verdict="not_wrong"]').click();
        // 核定后待核原因只留在修改历史，卡片按题面找到同一条
        await p.locator('[data-wrong-record][data-wrong-state="不算错"]', {hasText: '5 ? 2'}).waitFor();
        // 保存进行中不可编辑：一次保存回执被挡住期间，文字与选图都禁用；回执到后保存结束、可再选图
        let releaseSave;
        const saveGate = new Promise(r => releaseSave = r);
        await p.route('**/api/wrong/save', async route => { await saveGate; return route.continue(); });
        await panel.locator('[data-manual-field="text"]').fill('7−1');
        await panel.locator('[data-manual-field="answer"]').fill('8');
        await panel.locator('[data-manual-save]').click();
        await eventually(async () => await panel.locator('[data-manual-photo]').isDisabled() && await panel.locator('[data-manual-field="text"]').isDisabled(), 'inputs locked while saving');
        releaseSave();
        await panel.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        await p.unroute('**/api/wrong/save');
        await p.locator('[data-wrong-record]', {hasText: '7−1'}).waitFor();
        await panel.locator('[data-manual-save]:not([disabled])').waitFor();
        await eventually(async () => !(await panel.locator('[data-manual-photo]').isDisabled()), 'photo input usable after save');
        // 照片：同一短录入内显示原图，拖框选一道题，对照分别写题面/孩子原答；主卡重开回同一范围，只改原答
        await p.waitForLoadState('networkidle');  // 可操作：页面没有进行中的读回/重渲染，再选文件
        await panel.locator('[data-manual-photo]').setInputFiles({name: '虚构题图.png', mimeType: 'image/png', buffer: pngOf(240, 160)});
        const stage = panel.locator('[data-manual-stage]');
        await stage.locator('img').waitFor();
        await eventually(async () => (await stage.locator('img').evaluate(i => i.naturalWidth)) === 240, 'photo decoded');
        await stage.locator('img').scrollIntoViewIfNeeded();  // 可操作：原图在视口内再按坐标拖框
        const bb = await stage.locator('img').boundingBox();
        await p.mouse.move(bb.x + bb.width * 0.1, bb.y + bb.height * 0.2);
        await p.mouse.down();
        await p.mouse.move(bb.x + bb.width * 0.6, bb.y + bb.height * 0.7, {steps: 4});
        await p.mouse.up();
        await panel.locator('[data-manual-region]').waitFor();
        await panel.locator('[data-manual-field="text"]').fill('9−4');
        await panel.locator('[data-manual-field="answer"]').fill('6');
        await proof(p, `manual-${width}-photo-frame`);
        await panel.locator('[data-manual-save]').click();
        const photoCard = p.locator('[data-wrong-record]', {hasText: '9−4'});
        await photoCard.waitFor();
        await photoCard.locator('[data-grove-recognize]').click();
        await photoCard.locator('[data-inline-region]').waitFor();
        assert.equal(await photoCard.locator('[data-inline-fix] [data-manual-fixfield="question"]').inputValue(), '9−4');
        await photoCard.locator('[data-inline-fix] [data-manual-fixfield="answer"]').fill('5');
        await photoCard.locator('[data-inline-fix] [data-manual-fix-save]').click();
        await p.locator('[data-wrong-record]', {hasText: '学生原答：5'}).waitFor();
        assert.match(await p.locator('[data-wrong-record]', {hasText: '学生原答：5'}).innerText(), /9−4/);
        // 零文字照片题（零模型）：同一主入口选照片、框出一道、不填题面/原答直接保存 → 待核；原卡原框重开
        await p.waitForLoadState('networkidle');  // 可操作：页面没有进行中的读回/重渲染，再选文件
        await panel.locator('[data-manual-photo]').setInputFiles({name: '虚构整页.png', mimeType: 'image/png', buffer: pngOf(200, 150)});
        await stage.locator('img').waitFor();
        await eventually(async () => (await stage.locator('img').evaluate(i => i.naturalWidth)) === 200, 'second photo decoded');
        await stage.locator('img').scrollIntoViewIfNeeded();  // 可操作：原图在视口内再按坐标拖框
        const bb2 = await stage.locator('img').boundingBox();
        await p.mouse.move(bb2.x + bb2.width * 0.2, bb2.y + bb2.height * 0.2);
        await p.mouse.down();
        await p.mouse.move(bb2.x + bb2.width * 0.7, bb2.y + bb2.height * 0.6, {steps: 4});
        await p.mouse.up();
        await panel.locator('[data-manual-region]').waitFor();
        assert.equal(await panel.locator('[data-manual-field="text"]').inputValue(), '');
        assert.equal(await panel.locator('[data-manual-field="answer"]').inputValue(), '');
        const beforeFramed = await p.locator('[data-wrong-record]').count();
        await panel.locator('[data-manual-save]').click();
        await eventually(async () => await p.locator('[data-wrong-record]').count() === beforeFramed + 1, 'framed photo saved');
        const framedCard = p.locator('[data-wrong-record][data-wrong-state="待核"]', {hasText: '尚未核字'});
        await framedCard.waitFor();
        const framedID = await framedCard.getAttribute('data-wrong-record');
        await p.reload();
        await p.locator('[data-grove-tab="wrong"]').first().click();
        const reopened = p.locator(`[data-wrong-record="${framedID}"]`);
        await reopened.waitFor();
        await reopened.locator('[data-grove-recognize]').click();
        await reopened.locator('[data-inline-region]').waitFor();
        // 重开补核：同一原框旁直接填题面和原答（不要求先整段改）
        await reopened.locator('[data-inline-fix] [data-manual-fixfield="question"]').fill('8−3');
        await reopened.locator('[data-inline-fix] [data-manual-fixfield="answer"]').fill('4');
        await reopened.locator('[data-inline-fix] [data-manual-fix-save]').click();
        await p.locator(`[data-wrong-record="${framedID}"]`, {hasText: '学生原答：4'}).waitFor();
        assert.match(await p.locator(`[data-wrong-record="${framedID}"]`).innerText(), /题面：8−3/);
        // 竞态反例（自然生命周期，不等空闲）：保存触发的后台读回被有界挡住；家长已点“照片”打开选择框（选择框持有旧输入），
        // 此时放行读回，父页真实重绘把旧输入拆下；之后才选定照片——照片仍进入同一草稿，可框题、保存、重开，原图字节不变。
        let releaseState, held = false;
        const stateGate = new Promise(r => releaseState = r);
        await p.route('**/api/state*', async route => { if (!held) { held = true; await stateGate; } return route.continue(); });
        await panel.locator('[data-manual-field="text"]').fill('6−2');
        await panel.locator('[data-manual-field="answer"]').fill('3');
        await panel.locator('[data-manual-save]').click();
        await eventually(async () => held, 'the reload after saving is held');
        await panel.locator('[data-manual-save]:not([disabled])').waitFor();
        const [chooser] = await Promise.all([p.waitForEvent('filechooser'), panel.locator('label.button', {hasText: '照片'}).click()]);
        releaseState();
        await eventually(async () => !(await chooser.element().evaluate(el => el.isConnected)), 'the parent repaint detached the chooser input');
        await p.unroute('**/api/state*');
        const racePhoto = pngOf(180, 120);
        await chooser.setFiles({name: '虚构竞态.png', mimeType: 'image/png', buffer: racePhoto});
        await panel.locator('[data-manual-photo-name]', {hasText: '虚构竞态.png'}).waitFor();
        await eventually(async () => (await stage.locator('img').count()) === 1 && (await stage.locator('img').evaluate(i => i.naturalWidth)) === 180, 'race photo decoded');
        await stage.locator('img').scrollIntoViewIfNeeded();
        const bb3 = await stage.locator('img').boundingBox();
        await p.mouse.move(bb3.x + bb3.width * 0.15, bb3.y + bb3.height * 0.15);
        await p.mouse.down();
        await p.mouse.move(bb3.x + bb3.width * 0.65, bb3.y + bb3.height * 0.65, {steps: 4});
        await p.mouse.up();
        await panel.locator('[data-manual-region]').waitFor();
        await panel.locator('[data-manual-field="text"]').fill('4+4');
        await panel.locator('[data-manual-save]').click();
        const raceCard = p.locator('[data-wrong-record]', {hasText: '4+4'});
        await raceCard.waitFor();
        await raceCard.locator('[data-grove-recognize]').click();
        await raceCard.locator('[data-inline-region]').waitFor();
        const raceSrc = await raceCard.locator('[data-inline-stage] img').getAttribute('src');
        const sha = b => require('node:crypto').createHash('sha256').update(b).digest('hex');
        assert.equal(sha(await (await p.request.get(new URL(raceSrc, host.url).href)).body()), sha(racePhoto), 'the original photo bytes are kept');
        await raceCard.locator('[data-manual-fix-cancel]').click();
        await proof(p, `manual-${width}-list`);
        // AC13 改识别错处·拆不开时亲手合并（同一原记录）：题面后紧跟家长原样记下的未标注原话（合法的两行原题），孩子原答“3”，写了待核原因。
        // 主卡就地只改题面为“5－2” → 服务端 409 whole_note_required 零写：草稿“5－2”仍在表上、原正文原样给出、整段从原文起；
        // 整段没改再点保存不发、不当成功；有未保存的更正时核定不可用；取消先确认、默认留下；主页重绘后同一条重开读回同一份草稿；
        // 家长把草稿亲手改进整段后保存 → 同一记录编号，原答“3”与未标注原话不变；刷新重开没有残留草稿，干净时核定照常明确可用。
        const readRecord = async id => (await (await fetch(host.url + 'api/state')).json()).records.find(r => r.id === id);
        await panel.locator('[data-manual-field="text"]').fill('5＋2\n老师写的未标记原话');
        await panel.locator('[data-manual-field="answer"]').fill('3');
        if (await panel.locator('[data-manual-more]').count()) await panel.locator('[data-manual-more]').click();
        await panel.locator('[data-manual-field="unknown"]').fill('减号像加号，待核');
        await panel.locator('[data-manual-save]').click();
        const legacy = p.locator('[data-wrong-record][data-wrong-state="待核"]', {hasText: '老师写的未标记原话'});
        await legacy.waitFor();
        const legacyID = Number(await legacy.getAttribute('data-wrong-record'));
        const legacyCard = p.locator(`[data-wrong-record="${legacyID}"]`), fix = legacyCard.locator('[data-inline-fix]');
        const original = await readRecord(legacyID);
        assert.match(original.note, /^题面：5＋2\n老师写的未标记原话\n学生原答：3\n/);
        let corrects = 0;
        await p.route('**/api/wrong/correct', route => { corrects++; return route.continue(); });
        await legacyCard.locator('[data-grove-recognize]').click();
        assert.equal(await fix.locator('[data-manual-fixfield="question"]').inputValue(), '5＋2');
        await fix.locator('[data-manual-fixfield="question"]').fill('5－2');
        await fix.locator('[data-manual-fix-save]').click();
        await fix.locator('[data-fix-draft-field="question"]', {hasText: '5－2'}).waitFor();
        assert.equal(corrects, 1);
        assert.match(await fix.locator('[role="alert"]').innerText(), /未标注的原话[\s\S]*草稿还在/);
        assert.equal(await fix.locator('[data-fix-draft-field="answer"]').count(), 0, 'the unchanged answer is not a draft');
        assert.equal(await fix.locator('[data-fix-original] pre').textContent(), original.note, 'the original body is shown unaltered');
        assert.equal(await fix.locator('[data-manual-fixfield="whole"]').inputValue(), original.note, 'whole editing starts from the original');
        assert.ok(await fix.locator('[data-inline-verdict="wrong"]').isDisabled() && await fix.locator('[data-inline-verdict="not_wrong"]').isDisabled());
        assert.ok(await fix.locator('[data-inline-verdict-held]').isVisible());
        assert.equal((await readRecord(legacyID)).created, original.created, 'the refused field edit wrote nothing');
        await fit(p);
        const bodyWidth = await legacyCard.locator('.grove-wrong-body').evaluate(el => el.getBoundingClientRect().width);
        assert.ok(bodyWidth >= 240, 'the card body stays readable beside the open editor: ' + bodyWidth);
        await proof(p, `manual-${width}-recognize-merge`);
        await fix.locator('[data-manual-fix-save]').click();  // 整段还是原文：不发、不当成功，表不关
        await fix.locator('[role="alert"]', {hasText: '整段正文还和原文一样'}).waitFor();
        assert.equal(corrects, 1);
        const asked = [];
        p.once('dialog', d => { asked.push(d.message()); d.dismiss(); });
        await fix.locator('[data-manual-fix-cancel]').click();
        await eventually(async () => asked.length === 1, 'cancel asks before dropping the draft');
        assert.match(asked[0], /还没保存/);
        assert.equal(await fix.locator('[data-fix-draft-field="question"]').count(), 1, 'kept on cancel by default');
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('待核');
        await eventually(async () => await fix.count() === 0, 'the home repaint dropped the inline form');
        await p.locator('[data-grove-wrong-filter="state"]').selectOption('');
        await legacyCard.locator('[data-grove-recognize]').click();
        await fix.locator('[data-fix-draft-field="question"]', {hasText: '5－2'}).waitFor();
        assert.equal(await fix.locator('[data-manual-fixfield="whole"]').inputValue(), original.note);
        assert.ok(await fix.locator('[data-inline-verdict="wrong"]').isDisabled());
        const merged = original.note.replace('题面：5＋2', '题面：5－2');
        await fix.locator('[data-manual-fixfield="whole"]').fill(merged);
        await fix.locator('[data-manual-fix-save]').click();
        await eventually(async () => (await readRecord(legacyID)).created !== original.created, 'the hand-merged correction is saved');
        assert.equal(corrects, 2);
        const fixed = await readRecord(legacyID);
        assert.ok(fixed.note.startsWith(merged + '\n识别已更正（家长）：'), fixed.note);
        assert.deepEqual(fixed.attachments, original.attachments);
        await legacyCard.filter({hasText: '题面：5－2'}).waitFor();
        await p.reload();
        await p.locator('[data-grove-tab="wrong"]').first().click();
        await legacyCard.locator('[data-grove-recognize]').click();
        assert.equal(await fix.locator('[data-manual-fixfield="question"]').inputValue(), '5－2', 'reopens the saved record without an old draft');
        assert.equal(await fix.locator('[data-manual-fixfield="answer"]').inputValue(), '3');
        assert.equal(await fix.locator('[data-fix-draft]').count(), 0);
        await fix.locator('[data-inline-verdict="wrong"]:not([disabled])').click();
        await p.locator(`[data-wrong-record="${legacyID}"][data-wrong-state="待订正"]`).waitFor();
        assert.equal(corrects, 3);
        // 草稿开着时同一条在别处有了新版本（另一会话核定）：本页另一条保存触发的重读把就地表拆掉；重开读回原草稿并说明有新版本，
        // 保存仍按打开时的版本核对 → 409 零写、不覆盖；家长确认放弃后再开，按新版本。
        await legacyCard.locator('[data-grove-recognize]').click();
        await fix.locator('[data-manual-fixfield="answer"]').fill('4');
        const opened = await readRecord(legacyID), stateToken = (await (await fetch(host.url + 'api/state')).json()).token;
        const verdictElsewhere = await fetch(host.url + 'api/wrong/correct', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Family-Token': stateToken},
          body: JSON.stringify({record_id: legacyID, child: opened.child, expected_created: opened.created, verdict: 'not_wrong'})});
        assert.equal(verdictElsewhere.status, 200, await verdictElsewhere.text());
        await panel.locator('[data-manual-field="text"]').fill('6÷2');
        await panel.locator('[data-manual-save]').click();
        await p.locator('[data-wrong-record]', {hasText: '6÷2'}).waitFor();
        await eventually(async () => await fix.count() === 0, 'the reload after another save dropped the inline form');
        await legacyCard.locator('[data-grove-recognize]').click();
        await fix.locator('[role="alert"]', {hasText: '有了新版本'}).waitFor();
        assert.equal(await fix.locator('[data-manual-fixfield="answer"]').inputValue(), '4', 'the unsaved draft is read back');
        await fix.locator('[data-manual-fix-save]').click();
        await fix.locator('[role="alert"]', {hasText: '已被改过'}).waitFor();
        assert.equal(corrects, 4);
        const elsewhereNote = (await readRecord(legacyID)).note;
        assert.match(elsewhereNote, /学生原答：3\n/, 'the newer version elsewhere is not overwritten');
        assert.match(elsewhereNote, /识别误差，不算错题/);
        p.once('dialog', d => d.accept());
        await fix.locator('[data-manual-fix-cancel]').click();
        await eventually(async () => await fix.count() === 0, 'dropped only after confirming');
        await legacyCard.locator('[data-grove-recognize]').click();
        assert.equal(await fix.locator('[data-manual-fixfield="answer"]').inputValue(), '3', 'reopens on the newer version');
        assert.equal(await fix.locator('[role="alert"]').innerText(), '');
        await fix.locator('[data-manual-fix-cancel]').click();  // 干净的表：不问，直接收起
        await eventually(async () => await fix.count() === 0, 'a clean form closes without asking');
        await p.unroute('**/api/wrong/correct');
        // 同一规则在“更多→试卷错题集”的错题列表更正表：只改孩子原答被服务端以 400 whole_note_required 拒绝（新值多行的同一零写守卫；
        // 网页单行栏打不出多行，这一次回执由测试接管），原答草稿仍在、原正文原样、整段不改不发；换开另一条和取消都先确认、默认留下；
        // 亲手合并后真实保存同一记录。列表随后重读也仍按打开时的版本核对：另一会话已改过就 409 零写、不覆盖，草稿留着。
        await p.locator('nav [data-page="more"]').click();
        await p.locator('.more-links [data-page="wrong"]').click();
        const listPanel = p.locator('#wrongRoot [data-manual]'), list = p.locator('#wrongRoot [data-manual-list]');
        await listPanel.locator('[data-manual-save]').waitFor();
        await p.waitForLoadState('networkidle');
        await listPanel.locator('[data-manual-kind="wrong"]').click();
        await listPanel.locator('[data-manual-field="text"]').fill('8－3\n老师圈出的未标注原话');
        await listPanel.locator('[data-manual-field="answer"]').fill('5');
        await listPanel.locator('[data-manual-save]').click();
        const listed = list.locator('[data-manual-entry]', {hasText: '老师圈出的未标注原话'});
        await listed.waitFor();
        const listID = Number(await listed.getAttribute('data-manual-entry'));
        const entry = list.locator(`[data-manual-entry="${listID}"]`), form = entry.locator('[data-manual-fix-form]');
        const listOriginal = await readRecord(listID);
        let listCalls = 0, refuseNext = true;
        await p.route('**/api/wrong/correct', route => {
          listCalls++;
          if (!refuseNext) return route.continue();
          refuseNext = false;
          return route.fulfill({status: 400, json: {error: '孩子原答请写成一行；多行内容请用整段编辑', code: 'whole_note_required'}});
        });
        await entry.locator(`[data-manual-fix="${listID}"]`).click();
        assert.equal(await form.locator('[data-manual-fixfield="answer"]').inputValue(), '5');
        await form.locator('[data-manual-fixfield="answer"]').fill('6');
        await form.locator('[data-manual-fix-save]').click();
        await form.locator('[data-fix-draft-field="answer"]', {hasText: '6'}).waitFor();
        assert.equal(listCalls, 1);
        assert.match(await form.locator('[role="alert"]').innerText(), /写成一行[\s\S]*草稿还在/);
        assert.equal(await form.locator('[data-fix-draft-field="question"]').count(), 0);
        assert.equal(await form.locator('[data-fix-original] pre').textContent(), listOriginal.note);
        assert.equal(await form.locator('[data-manual-fixfield="whole"]').inputValue(), listOriginal.note);
        assert.equal((await readRecord(listID)).created, listOriginal.created);
        await form.locator('[data-manual-fix-save]').click();
        await form.locator('[role="alert"]', {hasText: '整段正文还和原文一样'}).waitFor();
        assert.equal(listCalls, 1);
        const asked2 = [];
        p.once('dialog', d => { asked2.push(d.message()); d.dismiss(); });
        await list.locator('[data-manual-fix]').first().click();  // 另一条的“改识别”（开着的这条没有这个按钮）
        await eventually(async () => asked2.length === 1, 'switching to another record asks first');
        assert.match(asked2[0], /另一条识别更正还没保存/);
        p.once('dialog', d => { asked2.push(d.message()); d.dismiss(); });
        await form.locator('[data-manual-fix-cancel]').click();
        await eventually(async () => asked2.length === 2, 'cancel asks first');
        assert.equal(await form.locator('[data-fix-draft-field="answer"]').count(), 1, 'the draft stays on both');
        await fit(p);
        await proof(p, `manual-${width}-list-merge`);
        const listMerged = listOriginal.note.replace('学生原答：5', '学生原答：6');
        await form.locator('[data-manual-fixfield="whole"]').fill(listMerged);
        await form.locator('[data-manual-fix-save]').click();
        await eventually(async () => (await readRecord(listID)).created !== listOriginal.created, 'the list merge is saved');
        assert.equal(listCalls, 2);
        const listFixed = await readRecord(listID);
        assert.ok(listFixed.note.startsWith(listMerged + '\n'), listFixed.note);
        await entry.filter({hasText: '学生原答：6'}).waitFor();
        await entry.locator(`[data-manual-fix="${listID}"]`).click();
        await form.locator('[data-manual-fixfield="answer"]').fill('7');
        const token = (await (await fetch(host.url + 'api/state')).json()).token;
        const elsewhere = await fetch(host.url + 'api/wrong/correct', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Family-Token': token},
          body: JSON.stringify({record_id: listID, child: listFixed.child, expected_created: listFixed.created, answer: '9'})});
        assert.equal(elsewhere.status, 200, await elsewhere.text());
        await p.locator('nav [data-page="more"]').click();  // 重进本页：列表重读到另一会话的新版本，开着的更正表与草稿留着
        await p.locator('.more-links [data-page="wrong"]').click();
        await entry.filter({hasText: '学生原答：9'}).waitFor();
        assert.equal(await form.locator('[data-manual-fixfield="answer"]').inputValue(), '7');
        await form.locator('[data-manual-fix-save]').click();
        await form.locator('[role="alert"]', {hasText: '已被改过'}).waitFor();
        assert.match((await readRecord(listID)).note, /学生原答：9\n/, 'the newer version elsewhere is not overwritten');
        assert.equal(await form.locator('[data-manual-fixfield="answer"]').inputValue(), '7', 'the draft is kept after the conflict');
        p.once('dialog', d => d.accept());
        await form.locator('[data-manual-fix-cancel]').click();
        await eventually(async () => await form.count() === 0, 'dropped only after confirming');
        assert.equal(listCalls, 3);
        await p.unroute('**/api/wrong/correct');
        // 面板级重绘反例（旧代码会吞文件）：在“更多→试卷错题集”的同一短录入里，挡住挂载后的读回 /api/day；
        // 家长打开照片选择框后放行，读回只重绘录入面板、把选择框持有的输入从面板上拆下；之后选定照片仍进入同一草稿。
        let releaseDay, dayHeld = false;
        const dayGate = new Promise(r => releaseDay = r);
        await p.route('**/api/day?*', async route => { if (!dayHeld) { dayHeld = true; await dayGate; } return route.continue(); });
        await p.locator('nav [data-page="more"]').click();
        await p.locator('.more-links [data-page="wrong"]').click();
        const morePanel = p.locator('#wrongRoot [data-manual]');
        await morePanel.locator('[data-manual-save]').waitFor();
        await eventually(async () => dayHeld, 'the more-page read-back is held');
        const [moreChooser] = await Promise.all([p.waitForEvent('filechooser'), morePanel.locator('label.button', {hasText: '照片'}).click()]);
        releaseDay();
        await eventually(async () => !(await moreChooser.element().evaluate(el => el.isConnected)), 'the panel repaint detached the chooser input');
        await p.unroute('**/api/day?*');
        await moreChooser.setFiles({name: '虚构面板重绘.png', mimeType: 'image/png', buffer: pngOf(160, 100)});
        await morePanel.locator('[data-manual-photo-name]', {hasText: '虚构面板重绘.png'}).waitFor();
        await morePanel.locator('[data-manual-photo-clear]').click();
        // 批量导入同类反例：重新进入“试卷错题集”，首次批次读回被挡住；打开批量“选择照片”选择框后放行，paintBatch 整块重绘拆下该输入；
        // 之后选定照片仍按原导入流程发起一次创建（原同号身份），不被静默吞掉。
        let releaseBatches, batchesHeld = false, creates = 0;
        const batchesGate = new Promise(r => releaseBatches = r);
        await p.route('**/api/photo-batches?*', async route => { if (!batchesHeld) { batchesHeld = true; await batchesGate; } return route.continue(); });
        await p.route('**/api/photo-batch/create', route => { creates++; return route.continue(); });
        await p.locator('nav [data-page="more"]').click();
        await p.locator('.more-links [data-page="wrong"]').click();
        await eventually(async () => batchesHeld, 'the first batch read-back is held');
        const [batchChooser] = await Promise.all([p.waitForEvent('filechooser'), p.locator('label.pb-pick').click()]);
        releaseBatches();
        await eventually(async () => !(await batchChooser.element().evaluate(el => el.isConnected)), 'the batch repaint detached the chooser input');
        await p.unroute('**/api/photo-batches?*');
        await batchChooser.setFiles([{name: '虚构批量1.png', mimeType: 'image/png', buffer: pngOf(200, 140)}]);
        await eventually(async () => creates === 1, 'the chosen batch photo was imported once');
        await p.unroute('**/api/photo-batch/create');
        await fit(p);
        assert.deepEqual(errors, []);
        console.log(`PASS manual entry ${width}`);
      } finally { await p.close(); await host.stop(); }
    }
  } finally { await browser?.close(); }
})().catch(e => { console.error(e); process.exit(1); });
