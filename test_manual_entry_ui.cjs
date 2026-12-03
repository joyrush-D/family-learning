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
        // 从主页当前孩子的主模式“学习进展”进入：同一短录入默认记进展
        await p.locator('[data-grove-tab="learning"]').first().click();
        await p.locator('[data-grove-manual-root] [data-manual-kind="progress"][aria-pressed="true"]').waitFor();
        // 再切到主模式“错题本”：同一短录入默认记错题
        await p.locator('[data-grove-tab="wrong"]').first().click();
        await p.locator('[data-grove-manual-root] [data-manual-kind="wrong"][aria-pressed="true"]').waitFor();
        const panel = p.locator('[data-grove-manual-root] [data-manual]');
        await panel.locator('[data-manual-save]').waitFor();
        await p.locator('[data-manual-list] h2').waitFor();
        await proof(p, `manual-${width}-open`);
        // 1 无照片/作业/题号的错题；OCR式误写“5＋2”，孩子原答3
        await panel.locator('[data-manual-field="subject"]').fill('数学');
        await panel.locator('[data-manual-field="text"]').fill('5＋2');
        await panel.locator('[data-manual-field="answer"]').fill('3');
        // 丢回执：服务端已存，浏览器没收到；同一次提交重试只留一条
        let drops = 0;
        await p.route('**/api/wrong/save', async route => { if (drops++ === 0) { await route.fetch(); return route.abort(); } return route.continue(); });
        await panel.locator('[data-manual-save]').click();
        await p.locator('[data-manual-msg]', {hasText: '没有收到保存结果'}).waitFor();
        assert.equal(await panel.locator('[data-manual-field="text"]').inputValue(), '5＋2');
        await panel.locator('[data-manual-save]', {hasText: '用同一次提交重试'}).click();
        await p.locator('[data-manual-msg]', {hasText: '已保存'}).waitFor();
        await p.unroute('**/api/wrong/save');
        const entry = p.locator('[data-manual-entry]', {hasText: '5＋2'});
        await entry.waitFor();
        assert.equal(await p.locator('[data-manual-entry]').count(), 1);
        // 主页错题卡同一条记录（刷新后同一ID）可直接打开同题识别更正
        await p.reload();
        await p.locator('[data-grove-tab="wrong"]').first().click();
        const card = p.locator('[data-wrong-record]', {hasText: '5＋2'});
        await card.waitFor();
        const recordId = await card.getAttribute('data-wrong-record');
        await card.locator('[data-grove-recognize]').click();
        await p.locator(`[data-manual-entry="${recordId}"] [data-manual-fixfield="question"]`).waitFor();
        await p.locator('[data-manual-fix-cancel]').click();
        // 2 改识别：只改题面，孩子原答不动
        await entry.locator('[data-manual-fix]').click();
        await p.locator('[data-manual-fixfield="question"]').fill('5－2');
        assert.equal(await p.locator('[data-manual-fixfield="answer"]').inputValue(), '3');
        await p.locator('[data-manual-fix-save]').click();
        const fixed = p.locator('[data-manual-entry]', {hasText: '题面：5－2'});
        await fixed.waitFor();
        assert.match(await fixed.innerText(), /学生原答：3/);
        // 识别更正后先回到待核、不算当前答错；家长明确核定“仍是错题”才回到待订正（不是孩子订正）
        await fixed.locator('.chip', {hasText: '待核'}).waitFor();
        await fixed.locator('[data-manual-verdict="wrong"]').click();
        await p.locator('[data-manual-entry]', {hasText: '题面：5－2'}).locator('.chip', {hasText: '待订正'}).waitFor();
        // 3 模糊未知：保存原因，列表为待核
        await panel.locator('[data-manual-field="text"]').fill('5 ? 2');
        await panel.locator('[data-manual-more]').click();
        await panel.locator('[data-manual-field="unknown"]').fill('运算符号模糊');
        await panel.locator('[data-manual-save]').click();
        const pending = p.locator('[data-manual-entry]', {hasText: '运算符号模糊'});
        await pending.waitFor();
        assert.match(await pending.innerText(), /待核/);
        // 4 学习进展 + 模拟转写回执（不调用ASR，不证明转写质量）；503 不自动重试
        let calls = 0;
        await p.route('**/api/transcribe', route => { calls++; return calls === 1 ? route.fulfill({status: 503, json: {error: '转写服务暂不可用'}})
          : route.fulfill({json: {text: '今天分数应用题在提示后能解释单位1'}}); });
        await p.locator('[data-manual-kind="progress"]').click();
        await p.locator('[data-manual-audio]').setInputFiles({name: '虚构口述.wav', mimeType: 'audio/wav', buffer: wav});
        await p.locator('[data-manual-transcribe]').click();
        await p.locator('[data-manual-voice]', {hasText: '不会自动重试'}).waitFor();
        await delay(300);
        assert.equal(calls, 1);
        await p.locator('[data-manual-transcribe]').click();
        await p.locator('[data-manual-field="draft"]').waitFor();
        assert.equal(calls, 2);
        await p.locator('[data-manual-fill="observation"]').click();
        assert.match(await p.locator('[data-manual-field="observation"]').inputValue(), /单位1/);
        await proof(p, `manual-${width}-voice-draft`);
        await panel.locator('[data-manual-save]').click();
        await p.locator('[data-manual-entry]', {hasText: '解释单位1'}).waitFor();
        await p.locator('[data-manual-filter="fState"]').selectOption('进展');
        await eventually(async () => await p.locator('[data-manual-entry]').count() === 1, 'progress filter');
        await p.locator('[data-manual-filter="fState"]').selectOption('待核');
        await eventually(async () => await p.locator('[data-manual-entry]').count() === 1 && /运算符号模糊/.test(await p.locator('[data-manual-entry]').innerText()), 'pending filter');
        // 待核题明确核定“识别误差，不算错”：不再待核，单独在“不算错”里
        await p.locator('[data-manual-entry]', {hasText: '运算符号模糊'}).locator('[data-manual-verdict="not_wrong"]').click();
        await p.locator('[data-manual-filter="fState"]').selectOption('不算错');
        await eventually(async () => await p.locator('[data-manual-entry]').count() === 1, 'not-wrong filter');
        await p.locator('[data-manual-filter="fState"]').selectOption('');
        await proof(p, `manual-${width}-list`);
        await fit(p);
        assert.deepEqual(errors, []);
        console.log(`PASS manual entry ${width}`);
      } finally { await p.close(); await host.stop(); }
    }
  } finally { await browser?.close(); }
})().catch(e => { console.error(e); process.exit(1); });
