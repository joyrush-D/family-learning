// Disposable synthetic family only (demo.py in a temporary store); no real accounts and no product model calls.
// Optional PLAYWRIGHT_MODULE, PLAYWRIGHT_CHANNEL and FAMILY_TEST_PYTHON.
// The ordinary standalone wrong card's 知识点与练习 re-opens the same-record topic panel on the same page. The browser stubs
// POST /api/topic/state (a saved current topic, then the backend's own 409 pending_review refusal), so this checks only how the
// panel uses an authoritative refusal: nothing old drawn while re-reading or after it, no write, retained resend kept.
// The backend gate itself (pending, 不算错, other child) is exercised by the actual fixed-pack run, not here.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const net = require('node:net');
const os = require('node:os');
const fs = require('node:fs');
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
  const store = fs.mkdtempSync(path.join(os.tmpdir(), 'synthetic-topic-reopen-'));
  env.FAMILY_DATA = store;
  // Only the learning projection is told the fixed pack is installed (so the card offers its entry); every topic read is stubbed.
  const launch = `import sys, runpy
import app, family_llm, family_taxonomy
def forbidden(*a, **k):
    sys.stderr.write('PRODUCT_MODEL_CALL\\n'); raise AssertionError('synthetic QA must never call a product model')
family_llm._chat_json = forbidden
family_taxonomy.pack_status = lambda *a, **k: {'installed': True, 'sha': family_taxonomy.TAXONOMY_SHA, 'review_status': '', 'problems': [], 'message': ''}
prepare = app.prepare_assets
def seeded():
    app.save_record(dict(child='示例星星', day='2026-12-01', category='学习进展', subject='数学', title='虚构单独错题', note='题面：(-8)－5=?\\n学生原答：3', source='错题照片核对'))
    prepare()
app.prepare_assets = seeded
sys.argv = ['demo.py', '--port', sys.argv[1]]
runpy.run_path('demo.py', run_name='__main__')`;
  const child = spawn(process.env.FAMILY_TEST_PYTHON || 'python3', ['-c', launch, String(port)],
    {cwd: __dirname, env, stdio: ['ignore', 'pipe', 'pipe']});
  let err = '';
  child.stdout.resume();
  child.stderr.on('data', b => err += String(b));
  const url = 'http://127.0.0.1:' + port + '/';
  const stop = async () => {
    if (child.exitCode === null && child.signalCode === null) {
      const end = once(child, 'exit');
      child.kill('SIGINT');
      await Promise.race([end, delay(2500)]);
      if (child.exitCode === null && child.signalCode === null) { child.kill('SIGKILL'); await end; }
    }
    fs.rmSync(store, {recursive: true, force: true});
  };
  try {
    await eventually(async () => {
      if (child.exitCode !== null) throw Error(err || 'Demo exited');
      try { return (await fetch(url, {signal: AbortSignal.timeout(400)})).ok; } catch { return false; }
    }, 'synthetic server');
    return {url, stop, stderr: () => err};
  } catch (e) { await stop(); throw e; }
}

const PENDING = {error: '这道题还待核（未判定），先核对题面与原答再诊断', code: 'pending_review'};
// A saved current topic with one paused diagnosis (no graph, so no engine is needed): its knowledge point, 重新诊断 and the
// family-review approval are exactly the old "current" content a refused re-read must not show.
function saved(id) {
  return {ok: true, record: {id, day: '2026-12-01', subject: '数学', title: '虚构单独错题', note: '题面：(-8)－5=?\n学生原答：3', basis: 'synthetic-basis'},
    links: [{topic_id: 'cnm_012', state: 'confirmed', basis: 'current', pack_sha: '', note: '', created_at: '2026-12-01T10:00:00'}],
    diagnoses: [{id: 1, topic_id: 'cnm_012', opts: {limit: 8, seed: 'synthetic'}, state: 'paused', version: 2, summary: null,
      items: [{seq: 1, topic_id: 'cnm_012', qid: 'cnm_012_q1', kind: 'answer', answer: '3', verdict: 'wrong', engine_result: 'wrong', help: ''}],
      retries: [], shown: ['cnm_012_q1'], retry_offer: null, pack_sha: '', engine_sha256: '', void: null, basis: 'current'}],
    seen_qids: ['cnm_012_q1'], original_identity: {status: 'no_topic', qids: []}, reviews: [], diagnosis_hints: [],
    pack: {installed: true, sha: '', review_status: '', problems: [], message: ''}, deeptutor: {available: true, message: ''},
    topics: {cnm_012: {id: 'cnm_012', name: '虚构旧知识点', grade: 7, semester: '上', chapter: '虚构章节'}}};
}
const OLD = ['[data-topic-linked]', '[data-topic-start]', '[data-topic-resume]', '[data-topic-retry]', '[data-topic-item]',
  '[data-topic-review-save]', '[data-topic-confirm]', '[data-topic-source]'];

(async () => {
  let browser;
  try {
    browser = await chromium.launch({headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? {channel: process.env.PLAYWRIGHT_CHANNEL} : {})});
    for (const width of [1440, 360]) {
      const host = await server();
      const p = await browser.newPage({viewport: {width, height: 900}});
      const errors = [], posts = [], reads = [];
      p.on('pageerror', e => errors.push(String(e)));
      p.on('dialog', d => d.accept());  // closing with a retained unsent submission asks first
      p.on('request', r => { const u = new URL(r.url()); if (r.method() === 'POST' && u.pathname.startsWith('/api/')) posts.push(u.pathname); });
      let mode = 'saved', hold = null;
      // Each read's answer is fixed when it is sent (as the backend answered at that moment); a held read is delivered later.
      await p.route('**/api/topic/state', async route => {
        const body = route.request().postDataJSON(), m = mode, h = hold;
        reads.push(body);
        if (h) await h;
        if (m === 'pending') return route.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify(PENDING)});
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(saved(body.record_id))});
      });
      try {
        await p.goto(host.url);
        await p.locator('[data-grove-tab="wrong"]').first().click();
        const card = p.locator('[data-wrong-record]', {hasText: '虚构单独错题'});
        const entry = card.locator('[data-grove-wrong-topic]');
        await entry.waitFor();
        assert.equal((await entry.innerText()).trim(), '知识点与练习');
        const rid = Number(await card.getAttribute('data-wrong-record'));
        const dialog = p.locator(`dialog.record-topic[data-record-topic="${rid}"]`), box = dialog.locator(`[data-topic-diagnosis="${rid}"]`);
        const close = async () => { await dialog.locator('[data-record-topic-close]').click(); await dialog.waitFor({state: 'detached'}); };
        const none = async label => { for (const sel of OLD) assert.equal(await box.locator(sel).count(), 0, label + ': ' + sel); };

        // First open by keyboard from the ordinary card: the saved current topic for the same child and record.
        await entry.focus();
        await p.keyboard.press('Enter');
        await box.locator('[data-topic-linked]', {hasText: '虚构旧知识点'}).waitFor();
        assert.equal(await box.locator('[data-topic-start]').count(), 1);
        assert.deepEqual(reads.at(-1), {child_id: 'child-1', record_id: rid});
        await close();

        // Warm re-open after the record became pending elsewhere: while re-reading nothing old is drawn; the refusal shows only
        // its reason and that the page's original question needs a refresh; the only request is the read itself.
        mode = 'pending'; posts.length = 0;
        let release; hold = new Promise(r => { release = r; });
        await entry.click();
        await box.locator('[data-topic-status]', {hasText: '正在读取'}).waitFor();
        await none('nothing old while re-reading');
        release(); hold = null;
        await box.locator('[data-topic-status]', {hasText: '待核'}).waitFor();
        await none('refused re-read shows no old current state');
        assert.equal(await box.locator('[data-topic-refresh]').count(), 1);
        assert.doesNotMatch(await box.innerText(), /虚构旧知识点|继续诊断|独立再试|重新诊断|批准并放进日历/);
        assert.deepEqual(posts, ['/api/topic/state'], 'the refused warm open wrote nothing');
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, 'no horizontal overflow');
        await close();

        // Ordering: read A (still a valid 200 when sent) is held, the loading panel is closed (nothing unsaved), the record becomes
        // pending elsewhere and the same card re-opens: B's 409 is shown; A's 200 delivered afterwards must not bring back the
        // old knowledge point or actions, nor drop the reason and refresh note. Re-opening writes nothing.
        mode = 'saved'; posts.length = 0;
        let releaseA; hold = new Promise(r => { releaseA = r; });
        const sentA = reads.length;
        await entry.click();
        await box.locator('[data-topic-status]', {hasText: '正在读取'}).waitFor();
        await eventually(async () => reads.length === sentA + 1, 'read A sent');
        await close();
        hold = null; mode = 'pending';
        await entry.click();
        await box.locator('[data-topic-refresh]').waitFor();
        await none('B refused');
        const lateA = p.waitForResponse(r => new URL(r.url()).pathname === '/api/topic/state' && r.status() === 200);
        releaseA();
        await lateA;
        await delay(400);
        await none('late earlier A after the newer refusal');
        assert.equal(await box.locator('[data-topic-refresh]').count(), 1, 'refresh note stays');
        assert.match(await box.locator('[data-topic-status]').innerText(), /待核/, 'the refusal reason stays');
        assert.deepEqual(posts, ['/api/topic/state', '/api/topic/state'], 're-opening wrote nothing');
        assert.equal(reads.length, sentA + 2);
        await close();

        // Eligible again: the ordinary same-record re-open reads and shows the fresh state, without the refresh note.
        mode = 'saved';
        await entry.click();
        await box.locator('[data-topic-linked]', {hasText: '虚构旧知识点'}).waitFor();
        assert.equal(await box.locator('[data-topic-refresh]').count(), 0);

        if (width === 1440) {
          // A save whose reply is lost stays retained for an explicit resend across a refused re-open; the resend is refused by
          // the backend (409) and the panel then shows no old state either.
          let starts = 0;
          await p.route('**/api/topic/diagnosis/start', route => starts++ === 0 ? route.abort() :
            route.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify(PENDING)}));
          await box.locator('[data-topic-start]').click();
          await box.locator('[data-topic-resend]').waitFor();
          await close();
          mode = 'pending';
          await entry.click();
          await box.locator('[data-topic-refresh]').waitFor();
          await none('retained resend under a refused re-open');
          assert.equal(await box.locator('[data-topic-resend]').count(), 1, 'the unsent submission is kept');
          await box.locator('[data-topic-resend]').click();
          await eventually(async () => starts === 2 && await box.locator('[data-topic-resend]').count() === 0, 'resend refused by the backend');
          await box.locator('[data-topic-refresh]').waitFor();
          await none('after the refused resend');
          assert.equal(starts, 2);
        }
        assert.deepEqual(errors, []);
        assert.doesNotMatch(host.stderr(), /PRODUCT_MODEL_CALL/);
        console.log(`ok - ${width}: warm re-open refused (409) shows no old current state; a late earlier 200 cannot override it; ordinary re-open intact`);
      } finally {
        await p.close();
        await host.stop();
      }
    }
  } finally {
    if (browser) await browser.close();
  }
})().catch(e => { console.error(e); process.exit(1); });
