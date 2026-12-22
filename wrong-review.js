// 试卷错题集：拍照/选图 → 模型标注 → 原图同屏核对 → 保存为学习记录。
// 只在家长点击时调用模型；保存前一切都是草稿，刷新不保留。
(() => {
'use strict';
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const uid = () => crypto.randomUUID ? crypto.randomUUID().replace(/-/g, '') : Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
const KIND_LABEL = {wrong_item: '错题', handwriting: '手写区域', layout: '版面'};
const KIND_COLOR = {wrong_item: '#dc2626', handwriting: '#2563eb', layout: '#16a34a'};
let ctx, root, busy = false;
let state, childID = '';
const drafts = new Map();

// ---- 批量导入照片（PRD 5.1 W1）：当前孩子一次多选 → 原件按原上传守卫保存（逐张派生提交标识）→ 登记批次 →
// 产品后台读图/组卷/检查 → 按科目每卷结果。本页只读取结果，打开/刷新不调用模型。
const BATCH_MAX = 30;
const BATCH_STATE = {queued: '排队中，产品后台会自动处理', running: '正在读取和检查', needs_attention: '部分步骤未完成', done: '已完成'};
const batchStates = new Map();
let pollTimer = 0;

function bstate() {
  if (!batchStates.has(childID)) batchStates.set(childID, {batches: null, error: '', status: '', pending: null, open: '', busy: false, records: new Set()});
  return batchStates.get(childID);
}

function pageNo(batch, page) { return page ? batch.pages.findIndex(p => p.page_id === page.page_id) + 1 : 0; }

function thumb(page) {
  return page ? `<img class="pb-thumb" src="${ctx.endpoint('/upload/')}${encodeURIComponent(page.upload_id)}" alt="" loading="lazy">` : '';
}

function batchHTML() {
  const b = bstate();
  const list = b.batches === null ? '<p class="small muted">正在读取已导入的照片…</p>'
    : b.batches.length ? b.batches.map(batchCardHTML).join('') : '<p class="small muted">还没有导入的照片。</p>';
  return `<section class="card pb-import" data-batch-root>
    <div class="pb-import-head"><div><h2>导入照片</h2>
      <p class="small muted">为${esc(state.child)}一次选最多${BATCH_MAX}张作业/试卷照片，不同科目、乱序或同一份的多页都可以一起选；系统在后台自动分科、分卷、排页和检查，不用先填科目、题号或建作业。</p></div>
      <label class="filebutton pb-pick">选择照片<input type="file" accept="image/jpeg,image/png,image/webp" multiple data-batch-pick ${b.busy ? 'disabled' : ''}></label></div>
    <p class="small ${b.error ? 'error' : 'muted'}" role="status" data-batch-status>${esc(b.error || b.status)}</p>
    ${b.pending && !b.busy ? '<div class="wrong-actions"><button type="button" data-batch-retry>用同一提交标识重试未完成部分</button></div>' : ''}
    <div data-batch-list>${list}</div>
  </section>`;
}

function batchCardHTML(batch) {
  const papers = [...batch.papers].sort((a, b) => a.subject.localeCompare(b.subject, 'zh'));
  const find = id => batch.pages.find(p => p.page_id === id);
  const wait = [...batch.pages.filter(p => ['unreadable', 'unsupported'].includes(p.status)).map(p => [p, p.reason]),
                ...batch.pending.map(p => [find(p.page_id), p.reason])];
  const dup = batch.pages.filter(p => p.status === 'duplicate');
  const progress = batch.state === 'done' ? '' : `（${batch.progress.done}/${batch.progress.total || '…'}步）`;
  return `<article class="pb-batch" data-batch-id="${esc(batch.id)}" data-batch-state="${esc(batch.state)}">
    <header><strong>${esc(batch.created.slice(0, 16).replace('T', ' '))} 导入 · ${batch.pages.length}张</strong><span class="small">${esc(BATCH_STATE[batch.state] || batch.state)}${progress}</span></header>
    ${batch.can_continue ? `<div class="pb-failed"><p class="small error">${batch.progress.failed.map(f => esc(f.error || '处理失败')).join('；')}</p>
      <p class="small muted">已完成的部分保留，只重做未完成的步骤。</p>
      <div class="wrong-actions"><button type="button" data-batch-continue="${esc(batch.id)}" data-batch-version="${batch.version}">继续失败部分</button></div></div>` : ''}
    ${papers.map(p => paperHTML(batch, p)).join('')}
    ${wait.length ? `<div class="pb-wait"><strong>待补的页</strong><ul>${wait.map(([p, r]) => `<li>${thumb(p)}第${pageNo(batch, p)}张：${esc(r || '待补')}</li>`).join('')}</ul></div>` : ''}
    ${dup.length ? `<p class="small muted">${dup.map(p => `第${pageNo(batch, p)}张与第${pageNo(batch, find(p.duplicate_of))}张是同一张照片，只读一次`).join('；')}</p>` : ''}
    ${batch.stale.length ? `<p class="small muted">${batch.stale.map(s => esc(s.subject + ' ' + s.title + '：' + s.reason)).join('；')}</p>` : ''}
  </article>`;
}

function paperHTML(batch, paper) {
  const c = paper.counts, open = bstate().open;
  const counts = paper.checked ? `AI判错${c.wrong}处 · 疑似${c.suspected}处 · 未判定${c.unknown}题 · 与参考一致${c.correct}题` : paper.note ? '' : '检查中';
  return `<section class="pb-paper" data-paper-id="${esc(paper.paper_id)}">
    <h3>${esc(paper.subject)} · ${esc(paper.title || '未识别标题')}</h3>
    <p class="small">${paper.pages.length}页${counts ? ' · ' + counts : ''}${paper.unlocated ? ` · ${paper.unlocated}处未定位到原图题框` : ''}</p>
    ${paper.note ? `<p class="small muted">${esc(paper.note)}</p>` : ''}
    ${paper.coverage ? `<p class="small muted">${esc(paper.coverage)}</p>` : ''}
    ${(paper.segment_coverage || []).filter(s => s.model_coverage).map(s => `<p class="small muted">检查说明（模型自述，未核）：${esc(s.model_coverage)}</p>`).join('')}
    ${paper.unchecked_questions.length ? `<p class="small error" data-paper-unchecked>明确未检查：${esc(paper.unchecked_questions.join('、'))}</p>` : ''}
    ${paper.unchecked_pages.length ? `<p class="small muted">尚未检查：${paper.unchecked_pages.map(id => '第' + pageNo(batch, batch.pages.find(p => p.page_id === id)) + '张').join('、')}</p>` : ''}
    <ul class="pb-questions">${paper.questions.filter(q => q.state !== 'correct').map(q => questionHTML(batch, q, open === q.key)).join('')}</ul>
  </section>`;
}

function questionHTML(batch, q, isOpen) {
  const page = batch.pages.find(p => p.page_id === q.page_id);
  const saved = q.record_id ? `<p class="small">已记入错题${q.chosen ? '（家长选择纳入练习）' : '（AI判断）'}${q.followups.length ? ' · ' + q.followups.map(f => esc((f.followup_kind || '跟进') + ' ' + f.day)).join('、') : ''}</p>
      <div class="wrong-actions"><button type="button" data-followup="${q.record_id}" data-followup-kind="订正">记订正 / 复测</button></div>`
    : q.state === 'suspected' ? `<div class="wrong-actions"><button type="button" data-batch-include="${esc(q.key)}" data-batch-id="${esc(batch.id)}" data-batch-version="${batch.version}">纳入练习</button></div>` : '';
  return `<li class="pb-q" data-state="${esc(q.state)}" data-question-key="${esc(q.key)}">
    <button type="button" class="pb-q-head" data-batch-open="${esc(q.key)}" aria-expanded="${isOpen}"><span class="pb-tag">${esc(q.state_word)}</span>${esc(q.label)}${q.located ? '' : '<span class="small muted">· 未定位</span>'}</button>
    ${isOpen ? `<div class="pb-q-body">
      ${page && q.box ? `<div class="pb-figure"><img src="${ctx.endpoint('/upload/')}${encodeURIComponent(page.upload_id)}" alt="原图第${pageNo(batch, page)}张"><span class="pb-box" data-batch-box style="${boxStyle({...q.box, kind: 'wrong_item'})}"></span></div>`
        : '<p class="small muted">没有可靠对应的原图题框，未定位；原图已关联到这道题。</p>'}
      ${q.question ? `<p><b>题面</b> ${esc(q.question)}</p>` : ''}
      <p><b>原答</b> ${esc(q.student_answer || '未能确认')}</p>
      ${q.answer ? `<p><b>参考</b> ${esc(q.answer)}</p>` : ''}
      ${q.error_reason ? `<p><b>依据</b> ${esc(q.error_reason)}</p>` : ''}
      ${q.uncertainty || q.conflict ? `<p class="small muted">不确定：${esc([q.conflict, q.uncertainty].filter(Boolean).join('；'))}</p>` : ''}
      <p class="small muted">署名：AI判断，未经老师或家长核定；不代表掌握程度。${q.current?.corrected ? '以上题面/原答是AI原识别，只作历史。' : ''}</p>
      ${q.current?.corrected ? `<p data-batch-current><b>家长更正（当前）</b> 题面：${esc(q.current.question ?? '整段更正，见原错题')} · 孩子原答：${esc(q.current.student_answer ?? '见原错题')}</p>` : ''}
      ${q.record_id || q.state === 'suspected' ? `<details class="pb-fix" data-batch-fix-form><summary>改识别：对照上面原图分别改题面和孩子原答</summary>
        <label>题面<input data-batch-fix-q value="${esc(q.current?.question ?? q.question)}"></label>
        <label>孩子原答<input data-batch-fix-a value="${esc(q.current?.student_answer ?? q.student_answer)}"></label>
        <p class="small muted">修正识别错处，不是孩子订正；原图和AI原识别保留为历史。</p><p class="error" role="alert" data-batch-fix-msg></p>
        <button type="button" data-batch-fix="${esc(q.key)}" data-batch-id="${esc(batch.id)}" data-batch-version="${batch.version}">${q.record_id ? '保存更正' : '纳入并保存更正'}</button></details>` : ''}${saved}
    </div>` : ''}
  </li>`;
}

function paintBatch() {
  const el = root?.querySelector('[data-batch-root]');
  if (el) el.outerHTML = batchHTML();
  wireBatchPick();
}

// 批量“选择照片”输入直接绑定处理并记住打开时的孩子：选择框打开期间批量区被重绘（paintBatch 整块替换）把这个输入拆下，
// 选中的照片仍按原导入流程（原批次身份与同号提交）导入；孩子已切换则不导入，不串孩子。
function wireBatchPick() {
  const owner = childID;
  for (const input of root?.querySelectorAll('[data-batch-pick]') || []) {
    input.onchange = e => {
      e.stopPropagation();
      const files = [...(input.files || [])];
      input.value = '';
      if (owner !== childID) return;
      if (files.length && !bstate().busy) importPhotos(files);
    };
  }
}

function schedulePoll() {
  clearTimeout(pollTimer);
  const b = bstate();
  if (root?.isConnected && (b.batches || []).some(x => ['queued', 'running'].includes(x.state))) pollTimer = setTimeout(loadBatches, 2500);
}

async function loadBatches() {
  const b = bstate(), id = childID;
  if (!id || !root?.isConnected) return;
  try {
    const r = await ctx.apiFetch('/api/photo-batches?child_id=' + encodeURIComponent(id), {headers: {'X-Family-Token': ctx.token}});
    const out = await r.json();
    if (!r.ok) throw new Error(out.error || ('HTTP ' + r.status));
    if (id !== childID) return;
    b.batches = out.batches;
    if (b.error.startsWith('读取导入结果失败')) b.error = '';
    const ids = out.batches.flatMap(x => x.papers.flatMap(p => p.questions.map(q => q.record_id).filter(Boolean)));
    // 已完成（非排队/处理中）批次的已记原错题与逐卷依据版本：编号相同而依据变了（如第1版→第2版）也要读回原记录。
    const prints = {};
    for (const x of out.batches) if (!['queued', 'running'].includes(x.state))
      prints[x.id] = x.papers.flatMap(p => p.questions.filter(q => q.record_id).map(q => `${x.version}|${p.paper_id}|${p.based_on_version ?? 0}|${q.record_id}`)).sort().join(',');
    const fresh = ids.filter(i => !b.records.has(i));
    // 空指纹也是有效的已完成状态（新版本里没有任何已记原错题，旧错题依据已变）：非空→空、或第一次见到，也读回一次。
    const changed = Object.entries(prints).some(([k, v]) => (b.prints || {})[k] !== v);
    paintBatch();
    // 经原记录读取入口读回一次（原“记订正 / 复测”链与记录卡片的依据都来自它）；读回成功才记已同步，进行中不重入。
    if ((fresh.length || changed) && !b.syncing) {
      b.syncing = true;
      try {
        await ctx.reload?.();
        fresh.forEach(i => b.records.add(i)); b.prints = {...(b.prints || {}), ...prints};
        if (b.error.startsWith('原错题记录暂未读回')) { b.error = ''; paintBatch(); }
      } catch (e) {
        b.error = '原错题记录暂未读回（' + (e.message || '读取失败') + '）；导入结果已保存，稍后回到本页会再读。';
        paintBatch();
      } finally { b.syncing = false; }
    }
  } catch (e) {
    b.error = '读取导入结果失败，可刷新重试：' + (e.message || '网络错误');
    paintBatch();
  }
  schedulePoll();
}

function updateBatch(view) {
  const b = bstate();
  b.batches = [view, ...(b.batches || []).filter(x => x.id !== view.id)].sort((x, y) => y.created.localeCompare(x.created));
}

async function postBatch(path, body) {
  const r = await ctx.apiFetch(path, {method: 'POST', headers: {'X-Family-Token': ctx.token, 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const out = await r.json();
  if (!r.ok) { const error = new Error(out.error || ('HTTP ' + r.status)); error.refused = true; throw error; }
  return out;
}

async function importPhotos(files) {
  const b = bstate();
  if (files.length > BATCH_MAX) { b.error = `每批最多${BATCH_MAX}张，本次选了${files.length}张；请分批导入。`; return paintBatch(); }
  b.pending = {key: 'pb' + uid(), child: childID, files, uploads: files.map(() => null)};
  return runImport();
}

async function runImport() {
  const b = bstate(), job = b.pending;
  if (!job) return;
  b.busy = true; b.error = '';
  let failed = 0, last = '';
  for (let i = 0; i < job.files.length; i++) {
    if (job.uploads[i]) continue;
    const file = job.files[i];
    b.status = `正在保存原件 ${i + 1}/${job.files.length}…`; paintBatch();
    try {
      if (!file.size || file.size > 20 * 1024 * 1024) throw new Error('为空或超过20MB');
      const r = await ctx.apiFetch('/api/upload', {method: 'POST', headers: {'X-Family-Token': ctx.token, 'X-File-Name': encodeURIComponent(file.name),
        'X-Request-Key': job.key + '-' + String(i + 1).padStart(2, '0'), 'Content-Type': 'application/octet-stream'}, body: file});
      const out = await r.json();
      if (!r.ok) throw new Error(out.error || ('HTTP ' + r.status));
      job.uploads[i] = out.attachment.id;
    } catch (e) { failed++; last = file.name + '：' + (e.message || '上传失败'); }
  }
  if (failed) {
    b.busy = false; b.status = '';
    b.error = `${failed}张照片未保存（${last}）；已保存的原件保留，可用同一提交标识重试。`;
    return paintBatch();
  }
  b.status = '原件已保存，正在登记这一批…'; paintBatch();
  let view = null;
  for (let attempt = 0; attempt < 2 && !view; attempt++) {
    try { view = await postBatch('/api/photo-batch/create', {child_id: job.child, request_key: job.key, uploads: job.uploads}); }
    catch (e) {
      if (e.refused) { b.busy = false; b.status = ''; b.error = e.message; return paintBatch(); }
      b.status = '没有收到登记回执，正在用同一提交标识查询…'; paintBatch();
    }
  }
  b.busy = false;
  if (!view) { b.status = ''; b.error = '没有收到登记回执；原件已保存，可用同一提交标识重试，不会重复建批次。'; return paintBatch(); }
  b.pending = null;
  b.status = view.replayed ? '已找到这一批（同一提交标识），没有重复登记。' : '已登记，产品后台会自动读图、分卷和检查；离开本页也会继续，回来即可看到结果。';
  updateBatch(view);
  paintBatch();
  schedulePoll();
}

// 批次题的识别更正：已纳入就更正同一条原错题；未纳入的疑似题沿原纳入链只创建一次，再在同一次点击里更正。
async function batchFix(t) {
  const b = bstate(), key = t.dataset.batchFix, form = t.closest('[data-batch-fix-form]'), msg = form.querySelector('[data-batch-fix-msg]');
  const question = form.querySelector('[data-batch-fix-q]').value, answer = form.querySelector('[data-batch-fix-a]').value;
  const find = view => (view?.papers || []).flatMap(p => p.questions).find(x => x.key === key);
  let batch = (b.batches || []).find(x => x.id === t.dataset.batchId), q = find(batch);
  t.disabled = true;
  try {
    if (!q?.record_id) {
      batch = await postBatch('/api/photo-batch/include', {batch_id: t.dataset.batchId, version: Number(t.dataset.batchVersion), question_key: key});
      updateBatch(batch); q = find(batch);
      if (!q?.record_id) throw new Error('这道题没能纳入');
    }
    const cur = q.current || {}, body = {record_id: q.record_id, child: state.child, expected_created: cur.record_created};
    if (question !== (cur.question ?? q.question)) body.question = question;
    if (answer !== (cur.student_answer ?? q.student_answer)) body.answer = answer;
    if (Object.keys(body).length > 3) {
      const got = await manualJSON('/api/wrong/correct', body);
      if (!got.ok) throw new Error(got.lost ? '没有收到结果，不确定是否已保存；可再点一次（同一版本只会改一次）' : got.out.error || ('没有保存（' + got.status + '）'));
    }
    b.error = '';
    await loadBatches();
  } catch (e) { msg.textContent = (e.message || '没有保存') + '；改动保留。'; t.disabled = false; }
}

async function batchAction(button, path, body) {
  const b = bstate();
  button.disabled = true;
  try { updateBatch(await postBatch(path, body)); b.error = ''; }
  catch (e) { b.error = (e.message || '操作失败') + '；原批次和原图保留，可刷新后重试。'; }
  paintBatch();
  await loadBatches();
}

function freshState() {
  return {child: '', day: new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10),
          subject: '', ids: [], draft: null, review: [], error: '', generation: 0,
          saveKey: '', uploadStatus: {type: '', text: ''}};
}

function imageUploads() {
  return (ctx.uploads || []).filter(a => ['image/jpeg', 'image/png', 'image/webp'].includes(a.mime));
}

function html() {
  return `<div class="wrong-wrap">
    <div class="wrong-heading"><h2>照片：整批自动框题，或单张框题核对</h2></div>
    ${batchHTML()}
    <section class="card wrong-setup">
      <h3 class="pb-manual">单张框题核对（1–3张）</h3>
      <div class="formrow">
        <label>发生日期<input data-wrong-day type="date" value="${esc(state.day)}" required></label>
        <label>科目（可选）<input data-wrong-subject maxlength="80" value="${esc(state.subject)}" placeholder="数学、语文…"></label>
      </div>
      <div class="wrong-capture">
        <label class="filebutton">拍试卷<input type="file" accept="image/*" capture="environment" data-wrong-camera ${busy ? 'disabled' : ''}></label>
        <label class="filebutton">从手机相册/电脑选图<input type="file" accept="image/jpeg,image/png,image/webp" multiple data-wrong-pick ${busy ? 'disabled' : ''}></label>
        <p class="small muted">每张最多20MB、本批合计不超过20MB；照片先存为家庭私有原件。</p>
        <p class="small ${state.uploadStatus.type === 'ok' ? 'muted' : (state.uploadStatus.text ? 'error' : 'muted')}" data-wrong-upload-status role="status">${esc(state.uploadStatus.text)}</p>
      </div>
      <div data-wrong-pool></div>
      <div class="wrong-actions">
        <button type="button" class="primary" data-wrong-annotate ${busy ? 'disabled' : ''}>框出疑似错题</button>
      </div>
      <p class="error" data-wrong-error role="alert">${esc(state.error)}</p>
    </section>
    <div data-wrong-result></div>
    <p class="small muted">点“框出疑似错题”才读所选照片；框选与转写可能有误，保存前请核对。</p>
  </div>`;
}

function poolHTML() {
  const all = imageUploads().slice(0, 40);
  if (!all.length) return '<p class="small muted">还没有可用照片，先拍照或选图。</p>';
  return `<p class="small muted">勾选本次要整理的照片（最多3张）：</p><div class="wrong-pool">${all.map(a => `
    <label class="wrong-thumb ${state.ids.includes(a.id) ? 'selected' : ''}">
      <input type="checkbox" value="${esc(a.id)}" ${state.ids.includes(a.id) ? 'checked' : ''}>
      <img src="${ctx.endpoint('/upload/')}${encodeURIComponent(a.id)}" alt="${esc(a.name)}" loading="lazy">
      <span>${esc(a.name)}</span>
    </label>`).join('')}</div>`;
}

function boxStyle(box) {
  return `left:${box.x / 10}%;top:${box.y / 10}%;width:${box.w / 10}%;height:${box.h / 10}%;border-color:${KIND_COLOR[box.kind] || '#888'}`;
}

function resultHTML() {
  const d = state.draft;
  if (!d) return '';
  const othersCount = d.pages.reduce((n, p) => n + p.regions.filter(r => r.kind !== 'wrong_item').length, 0);
  return `<section class="card wrong-review">
    <h2>核对错题（${state.review.length} 处疑似）</h2>
    ${(d.uncertainties || []).length ? `<div class="wrong-uncertain"><strong>模型标注的不确定处：</strong><ul>${d.uncertainties.map(u => `<li>${esc(u)}</li>`).join('')}</ul></div>` : ''}
    ${d.pages.map(p => `
      <figure class="wrong-page">
        <figcaption>第${p.page}页 · ${esc(p.attachment.name)}</figcaption>
        <div class="wrong-canvas"><img src="${ctx.endpoint('/upload/')}${encodeURIComponent(p.attachment.id)}" alt="第${p.page}页试卷原件">
          ${p.regions.map(r => `<span class="wrong-box ${r.uncertain ? 'uncertain' : ''}" style="${boxStyle(r)}" title="${esc(KIND_LABEL[r.kind])} ${esc(r.label || '')}"></span>`).join('')}
        </div>
      </figure>`).join('')}
    <div class="wrong-items">
      ${state.review.map(item => `
        <article class="wrong-item" data-wrong-uid="${esc(item.uid)}">
          <header><label class="wrong-keep"><input type="checkbox" data-wrong-keep ${item.keep ? 'checked' : ''}> 保存这条（第${item.page}页）</label>
            <span class="wrong-badge" style="background:${KIND_COLOR.wrong_item}">疑似错题${item.uncertain ? ' · 待核对' : ''}</span></header>
          <div class="formrow"><label>题号/位置<input data-wrong-field="label" maxlength="80" value="${esc(item.label)}"></label></div>
          <label>题面转写（可改）<textarea data-wrong-field="text" maxlength="2000">${esc(item.text)}</textarea></label>
          <div class="formrow">
            <label>学生原答<input data-wrong-field="answer" maxlength="1000" value="${esc(item.answer)}"></label>
            <label>订正/正确答案<input data-wrong-field="correction" maxlength="1000" value="${esc(item.correction)}"></label>
          </div>
          <div class="formrow">
            <label>知识点候选（可改或清空）<input data-wrong-field="topic_hint" maxlength="60" value="${esc(item.topic_hint)}"></label>
            <label>错误类型候选（可改或清空）<input data-wrong-field="error_hint" maxlength="40" value="${esc(item.error_hint)}"></label>
          </div>
          <p class="small muted">候选仅供后续核对，不是对孩子能力的结论。</p>
          <label>家长备注（可选）<textarea data-wrong-field="note" maxlength="1000" placeholder="例如：让孩子先讲错在哪，不直接判原因。">${esc(item.note)}</textarea></label>
        </article>`).join('') || '<p>这一页没有标出疑似错题；如确认漏标，可直接用上方“记录反馈”手动记。</p>'}
    </div>
    ${othersCount ? `<details class="wrong-others"><summary>模型标出的手写区域与版面块（${othersCount}，仅供对照，不保存）</summary>
      ${d.pages.map(p => `<p class="small">第${p.page}页：${p.regions.filter(r => r.kind !== 'wrong_item').map(r => KIND_LABEL[r.kind] + (r.label ? '·' + r.label : '')).join('，') || '无'}</p>`).join('')}</details>` : ''}
    <p class="error" data-wrong-save-error role="alert"></p>
    <div class="wrong-actions">
      <button type="button" class="primary" data-wrong-save ${state.review.length ? '' : 'disabled'}>保存勾选的错题为学习记录</button>
      <button type="button" data-wrong-discard>放弃这批草稿</button>
    </div>
  </section>`;
}

function findItem(uid) {
  return state.review.find(item => item.uid === uid) || null;
}

function setError(msg) {
  state.error = msg || '';
  root.querySelectorAll('[data-wrong-error], [data-wrong-save-error]').forEach(el => { el.textContent = ''; });
  const el = root.querySelector('[data-wrong-save-error]') || root.querySelector('[data-wrong-error]');
  if (el) el.textContent = state.error;
}

function remember() {
  state.child = root.querySelector('[data-wrong-child]')?.value || '';
  state.day = root.querySelector('[data-wrong-day]')?.value || state.day;
  state.subject = root.querySelector('[data-wrong-subject]')?.value || '';
  state.ids = [...root.querySelectorAll('[data-wrong-pool] input:checked')].map(i => i.value);
  root.querySelectorAll('.wrong-item').forEach(card => {
    const item = findItem(card.dataset.wrongUid);
    if (!item) return;
    card.querySelectorAll('[data-wrong-field]').forEach(inp => { item[inp.dataset.wrongField] = inp.value; });
    item.keep = card.querySelector('[data-wrong-keep]').checked;
  });
}

function rerenderResult() {
  root.querySelector('[data-wrong-result]').innerHTML = resultHTML();
}

async function uploadFiles(files) {
  if (!files || !files.length) return;
  remember();
  busy = true;
  state.uploadStatus = {type: '', text: files.length > 1 ? `正在上传 0/${files.length}…` : '正在上传…'};
  paint();
  const status = root.querySelector('[data-wrong-upload-status]');
  let saved = 0, failed = 0;
  const failedNames = [];
  try {
    for (const file of files) {
      if (file.size > 20 * 1024 * 1024 || !file.size) {
        failed++;
        failedNames.push(file.name + '（为空或超过20MB）');
        state.uploadStatus = {type: 'error', text: '跳过（为空或超过20MB）：' + file.name};
        status.textContent = state.uploadStatus.text;
        status.classList.remove('muted'); status.classList.add('error');
        continue;
      }
      status.textContent = '正在上传：' + file.name;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 120000);
      try {
        const r = await ctx.apiFetch('/api/upload', {signal: controller.signal, method: 'POST',
          headers: {'X-Family-Token': ctx.token, 'X-File-Name': encodeURIComponent(file.name), 'Content-Type': 'application/octet-stream'}, body: file});
        const out = await r.json();
        if (!r.ok) throw new Error(out.error || ('上传失败（' + r.status + '）'));
        if (!state.ids.includes(out.attachment.id) && state.ids.length < 3) state.ids.push(out.attachment.id);
        ctx.uploads = ctx.uploads || [];
        if (!ctx.uploads.some(a => a.id === out.attachment.id)) ctx.uploads.unshift(out.attachment);
        saved++;
      } catch (e) {
        failed++;
        const reason = e.name === 'AbortError' ? '上传超时'
          : (e.message || ('上传失败（HTTP）'));
        failedNames.push(file.name + '（' + reason + '）');
        const msg = '上传失败：' + file.name + '（' + reason + '）';
        state.uploadStatus = {type: 'error', text: msg};
        status.textContent = msg;
        status.classList.remove('muted'); status.classList.add('error');
      }
      finally { clearTimeout(timer); }
    }
    if (saved && !failed) {
      state.uploadStatus = {type: 'ok', text: `照片已保存为私有原件（本批 ${saved} 张），请勾选后标注。`};
    } else if (saved) {
      state.uploadStatus = {type: 'error', text: `本批 ${saved} 张已保存为私有原件，${failed} 张失败/跳过：${failedNames.join('，')}；成功的照片已保留，可重新选择失败的照片。`};
    } else {
      state.uploadStatus = {type: 'error', text: `本批 ${failed} 张照片上传失败/跳过：${failedNames.join('，')}；未成功保存的照片不会进入标注，可重新选择后重试。`};
    }
  } finally {
    busy = false;
    paint();
  }
}

async function annotate() {
  if (state.saveKey) return setError('上次保存结果尚未核对，请先用原内容重试保存。');
  remember();
  if (!state.child) return setError('请先选择孩子。');
  if (!state.day) return setError('请填写发生日期。');
  if (!state.ids.length || state.ids.length > 3) return setError('请选择1到3张照片。');
  busy = true; setError('');
  lock();
  const gen = ++state.generation;
  root.querySelector('[data-wrong-annotate]').disabled = true;
  root.querySelector('[data-wrong-result]').innerHTML = '<p class="note">模型正在框选并转写，通常需要半分钟左右，本页会保留…</p>';
  try {
    const r = await ctx.apiFetch('/api/wrong/annotate', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Family-Token': ctx.token},
      body: JSON.stringify({child: state.child, subject_hint: state.subject, attachments: state.ids})});
    const out = await r.json();
    if (!r.ok) throw new Error(out.error || '标注失败');
    if (gen !== state.generation) return;
    // A new annotation draft starts a new idempotency key; an uncertain write of
    // an earlier draft must never be replayed against different model output.
    state.saveKey = '';
    state.draft = out;
    state.review = out.pages.flatMap(p => p.regions.filter(r => r.kind === 'wrong_item')
      .map(r => ({uid: uid(), page: p.page, attachment: p.attachment.id, uncertain: !!r.uncertain, keep: true,
                  label: r.label || '', text: r.text || '', answer: r.answer || '', correction: r.correction || '', note: '',
                  topic_hint: r.topic_hint || '', error_hint: r.error_hint || ''})));
    rerenderResult();
  } catch (e) {
    if (gen === state.generation) root.querySelector('[data-wrong-result]').innerHTML = '';
    setError(e.message || '标注暂不可用，可先用记录反馈手动记。');
  } finally {
    busy = false;
    paint();
  }
}

async function save() {
  remember();
  const items = state.review.filter(item => item.keep)
    .map(item => ({attachment: item.attachment, label: item.label || '', text: item.text || '',
                  answer: item.answer || '', correction: item.correction || '', note: item.note || '',
                  topic_hint: item.topic_hint || '', error_hint: item.error_hint || ''}))
    .filter(r => r.label || r.text || r.answer || r.correction);
  if (!items.length) return setError('没有勾选要保存的错题；可放弃草稿或重新勾选。');
  busy = true; setError('');
  // One key per review draft: failed/aborted POSTs (possibly already written
  // server-side) are retried with the same key so save_record replays instead
  // of duplicating. Cleared only on success, discard or a new annotation.
  if (!state.saveKey) state.saveKey = uid().slice(0, 32);
  lock();
  try {
    const r = await ctx.apiFetch('/api/wrong/save', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Family-Token': ctx.token},
      body: JSON.stringify({child: state.child, day: state.day, subject: state.subject,
                            request_key: state.saveKey, items})});
    const out = await r.json();
    if (!r.ok) {
      if (r.status >= 400 && r.status < 500 && ![401, 403, 408, 409, 429].includes(r.status)) state.saveKey = '';
      throw new Error(out.error || '保存失败');
    }
    state.saveKey = '';
    state.draft = null; state.review = []; state.ids = [];
    paint();
    let refreshed=true;try{await ctx.reload?.()}catch{refreshed=false}
    root.querySelector('[data-wrong-result]').innerHTML =
      `<div class="note wrong-saved">已保存 ${out.count} 条错题学习记录，并关联照片原件。<br>可打开原记录关联任务，继续记订正和复测；记录不代表掌握结论。${refreshed?(out.saved||[]).map(r=>`<button type="button" data-record="${esc(r.id)}">关联任务 / 查看原记录</button>`).join(''):'<p>记录已保存，列表暂未更新；请刷新后查看原记录。</p>'}</div>`;
  } catch (e) { setError(e.message || '保存未完成，草稿仍在，请重试。'); }
  finally { busy = false; lock(); }
}

function lock() {
  root.querySelectorAll('input,select,textarea,button').forEach(el => {
    if (el.closest('[data-manual-root]') && !el.matches('[data-wrong-child]')) return;  // 人工录入面板自管禁用状态；孩子切换仍按原锁定
    el.disabled = busy || !!state.saveKey && el.matches('[data-wrong-child],[data-wrong-pick],[data-wrong-camera],[data-wrong-annotate],[data-wrong-discard]') || el.hasAttribute('data-wrong-save') && !state.review.length;
  });
}


// ---- 人工录入（AC13）：当前孩子，不拍照、没有原作业/题号也能先记错题或学习进展；口述先存原音，点“转写”才调用原 /api/transcribe，
// 得到可改草稿再由家长选择填入。错题走 /api/wrong/save，普通进展走原 /api/record（不算错题）。列表读服务端 learning_view 同一推导状态。
const MANUAL_EMPTY = () => ({kind: 'wrong', subject: '', day: '', text: '', answer: '', correction: '', unknown: '', observation: '', draft: '', late: '',
  audio: null, audioKey: '', audioID: '', audioRecorded: false, transcribing: false, voice: '', key: '', msg: '', busy: false,
  reading: false, readMsg: '', readHold: null, readMarks: '', readUsed: false,
  list: null, listError: '', today: '', fSubject: '', fDay: '', fState: '', fix: null});
// 换图、换框或清框：上一框的读图提示、待替换结果与批改说明都作废（已填进两栏的文字是家长可见的输入，不擦）。
const READ_RESET = {readMsg: '', readHold: null, readMarks: ''};
const manualDrafts = new Map();
// 本条口述从点“口述”等麦克风（{state:'asking'}）、录音中，到这一段收尾（停止后 onstop 把原音交回草稿，或出错、开不起来）为止都不为空：
// 这期间不能保存、换孩子或另起录音。
let recorder = null;
function mstate() { if (!manualDrafts.has(childID)) manualDrafts.set(childID, MANUAL_EMPTY()); return manualDrafts.get(childID); }
// 正在读的那一框：只有同一张照片、同一个框的读取挡住再读和保存；换图/换框后旧读取作废，新框可以另读。
const readingNow = m => !!m.reading && m.reading.photo === m.photo && m.reading.region === m.region;
function readHTML(m) {
  return (m.readMsg ? `<p class="small" data-manual-read-status role="status">${esc(m.readMsg)}</p>` : '')
    + (m.readHold ? '<div class="wrong-manual-draft"><button type="button" data-manual-read-apply>用读到的替换</button></div>' : '')
    + (m.readMarks ? `<p class="small muted" data-manual-read-marks>照片上的批改/订正痕迹（只供对照，未填入）：${esc(m.readMarks)}</p>` : '');
}
const QUICK_SUBJECTS = ['数学', '语文', '英语', '科学', '阅读'];
function manualHTML() {
  const m = mstate(), wrong = m.kind === 'wrong', more = m.more || [m.correction, m.unknown].some(v => String(v || '').trim());
  const lockAll = m.busy || m.transcribing ? 'disabled' : '', reading = readingNow(m);
  const area = (k, label, rows = 2) => `<textarea data-manual-field="${k}" rows="${rows}" maxlength="1000" aria-label="${label}" placeholder="${label}" ${lockAll}>${esc(m[k])}</textarea>`;
  // 有照片时题面与孩子原答分两栏、各带名字：读出的草稿或手写都在原栏里就地改（同一输入，保存规则不变）。
  const field = (k, label, rows) => `<label class="wrong-manual-field"><span class="small">${label}</span>${area(k, label, rows)}</label>`;
  const questionFields = m.photoURL ? `<div class="wrong-manual-pair">${field('text', '题面', 2)}${field('answer', '孩子原答', 2)}</div>`
    : area('text', '这道题（写一句也行）') + area('answer', '孩子原答（可不填）', 1);
  const subjectPills = `<div class="wrong-manual-subjects" role="group" aria-label="快捷选科">${QUICK_SUBJECTS.map(s => `<button type="button" class="wrong-subj-pill${m.subject === s ? ' is-on' : ''}" data-manual-subject-pick="${s}" aria-pressed="${m.subject === s}" ${lockAll}>${s}</button>`).join('')}</div>`;
  const msgClass = String(m.msg || '').startsWith('已保存') ? 'wrong-manual-ok' : 'error';
  return `<div class="wrong-manual-layout"><section class="card wrong-manual" data-manual>
<div class="wrong-manual-head"><h2>记一笔</h2><select data-wrong-child required aria-label="孩子">${(ctx.children || []).map(c => `<option value="${esc(c.name)}" ${state.child === c.name ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}</select><div class="wrong-manual-kinds" data-manual-kinds><button type="button" data-manual-kind="wrong" aria-pressed="${wrong}" class="${wrong ? 'primary' : ''}" ${lockAll}>错题</button><button type="button" data-manual-kind="progress" aria-pressed="${!wrong}" class="${wrong ? '' : 'primary'}" ${lockAll}>学习进展</button></div></div>
${subjectPills}
<div class="wrong-manual-row"><input data-manual-field="subject" value="${esc(m.subject)}" maxlength="80" placeholder="科目（点上面快选，或手填）" aria-label="科目" ${lockAll}><input type="date" data-manual-field="day" value="${esc(m.day || m.today)}" aria-label="发生日" ${lockAll}></div>
${m.photoURL && !wrong ? `<figure class="wrong-manual-compare" data-manual-photo-preview><img class="wrong-manual-original" src="${m.photoURL}" alt="所选原图"><figcaption class="small muted">原图随这条进展原样保存。</figcaption></figure>` : ''}${m.photoURL && wrong ? `<figure class="wrong-manual-compare" data-manual-photo-preview><div class="task-wrong-stage" data-manual-stage><img class="wrong-manual-original" src="${m.photoURL}" alt="所选原图（可拖动框出这一道题）" draggable="false">${m.region ? `<span class="task-wrong-box new" data-manual-region style="left:${m.region.x * 100}%;top:${m.region.y * 100}%;width:${m.region.width * 100}%;height:${m.region.height * 100}%"></span>` : ''}</div><figcaption class="small muted" data-manual-region-status>${esc(m.regionMsg || (m.region ? '已框出这道题；保存时记原图和范围，原图不变。可点“读这道题”得到可改草稿，也可直接手填。' : '可在图上拖动框出这一道题，对照写题面和孩子原答；不框也能保存。'))}</figcaption>${m.region ? `<div class="wrong-manual-actions"><button type="button" data-manual-region-clear>清除框</button><button type="button" data-manual-read ${reading || m.busy || m.transcribing ? 'disabled' : ''}>${reading ? '正在读这道题…' : '读这道题'}</button></div>` : ''}</figure>${m.region ? focusHTML('data-manual-crop', 'new') : ''}<div data-manual-read-area>${readHTML(m)}</div>` : ''}${wrong ? questionFields : area('observation', '看到的进展或观察', 3)}
${wrong && more ? area('correction', '订正 / 正确做法（可不填）', 1) + area('unknown', '看不清或拿不准时写原因：先存为待核，不算答错', 1) : ''}
${m.draft || m.late ? `<div class="wrong-manual-draft">${area('draft', '转写草稿（可改）', 3)}${m.late ? '<button type="button" data-manual-late>用新转写替换草稿</button>' : ''}${wrong ? '<button type="button" data-manual-fill="text">填入题面</button><button type="button" data-manual-fill="answer">填入原答</button>' : '<button type="button" data-manual-fill="observation">填入观察</button>'}</div>` : ''}
${m.photo ? `<p class="small muted" data-manual-photo-name>照片（原图原样保留）：${esc(m.photo.name)} <button type="button" data-manual-photo-clear>不用这张</button></p>` : ''}${m.audio ? `<p class="small muted" data-manual-audio-name>${m.audioRecorded ? '本次录音' : '所选音频（未经本页录音）'}：${esc(m.audio.name)}</p>` : ''}${m.voice ? `<p class="small" data-manual-voice>${esc(m.voice)}</p>` : ''}
<div class="wrong-manual-actions"><button type="button" data-manual-record ${m.transcribing || m.busy && !recorder || recorder && recorder.state !== 'recording' ? 'disabled' : ''}>${recorder && recorder.state !== 'asking' ? '停止录音' : '口述'}</button><label class="button">照片<input type="file" accept="image/jpeg,image/png,image/webp" data-manual-photo hidden ${lockAll}></label><label class="button">选音频<input type="file" accept="audio/*" data-manual-audio hidden ${lockAll}></label>${m.audio ? `<button type="button" data-manual-transcribe ${m.transcribing || recorder ? 'disabled' : ''}>${m.transcribing ? '转写中…' : '转写'}</button>` : ''}${wrong && !more ? '<button type="button" data-manual-more>订正/看不清…</button>' : ''}<button type="button" class="primary" data-manual-save ${m.busy || m.transcribing || reading || recorder ? 'disabled' : ''}>${m.key ? '用同一次提交重试' : '保存'}</button></div>
<p class="${msgClass}" role="alert" data-manual-msg>${esc(m.msg)}</p></section>
${entryOnly ? '' : manualListHTML()}</div>`;
}
function noteLine(note, prefix) { const lines = String(note || '').split('\n').filter(l => l.startsWith(prefix)); return lines.length === 1 ? lines[0].slice(prefix.length) : null; }
// ---- 识别更正草稿：错题列表与主卡就地两处共用一套规则（Mac RecognitionDraft 同规则）。服务端 merge_note 只替换唯一的
// “题面：/学生原答：”标注行；拆不开（标注后紧跟未标注的原话、重复标注）或新值多行时 409/400 whole_note_required 零写。
// 这时题面/原答草稿原样留在表上、只读可见，原正文一字不改给出对照，整段编辑从原正文起，由家长亲手把草稿改进去：
// 不猜拆分、不替家长改未标注的原话。与原文相同的整段/两栏不发（不当成功）；有未保存的更正时不核定；取消先确认。
const FIX_FIELDS = [['question', '题面', '题面：'], ['answer', '孩子原答', '学生原答：']];
// created 是打开时读到的版本：保存只按它核对（之后列表重读也不换成新版本），别处已改过就 409 零写、不覆盖。
function fixDraft(id, full, created) {
  full = String(full || '');
  const q = noteLine(full, '题面：'), a = noteLine(full, '学生原答：');
  // 两行都还没有（如零文字框题）：仍给两栏，保存时把填写的行加在完整原文前面整段提交。
  const compose = !full.split('\n').some(l => l.startsWith('题面：') || l.startsWith('学生原答：'));
  return {id, full, created, compose, orig: {question: q ?? '', answer: a ?? ''}, question: q ?? '', answer: a ?? '',
    whole: !compose && q === null && a === null ? full : null, msg: '', busy: false};
}
// 与原文不同的栏（与服务端同样去首尾空白再比）；整段编辑时它们就是只读列出、尚未写入的草稿。
const fixFields = fx => FIX_FIELDS.filter(([k]) => String(fx[k]).trim() !== fx.orig[k].trim());
// 整段与原文比较时按服务端整段保存同一规则去掉首尾空行。
const fixWholeChanged = fx => fx.whole !== null && String(fx.whole).replace(/^\n+|\n+$/g, '') !== fx.full;
const fixDirty = fx => !!fx && (fixFields(fx).length > 0 || fixWholeChanged(fx));
// 这次真正要发的更正；与原文相同时为 null（不发、不当成功）。整段编辑时只发整段，两栏草稿不再单独发。
function fixEdits(fx) {
  if (fx.whole !== null) return fixWholeChanged(fx) ? {whole_note: fx.whole} : null;
  const changed = fixFields(fx);
  if (!changed.length) return null;
  if (fx.compose) return {whole_note: changed.map(([k, , prefix]) => prefix + String(fx[k]).trim()).concat(fx.full.split('\n')).join('\n')};
  return Object.fromEntries(changed.map(([k]) => [k, fx[k]]));
}
const fixNothing = fx => fx.whole === null ? '没有改动。' : fixFields(fx).length
  ? '整段正文还和原文一样，没有保存：请把上面的草稿亲手改进整段正文，再点“保存更正”。' : '整段正文和原文一样，没有改动。';
// 409/400 whole_note_required：零写。草稿不动；整段编辑从原正文起（已在整段编辑时保留家长写好的整段）。
function fixRefused(fx, got) {
  if (fx.whole === null) fx.whole = fx.full;
  fx.msg = (got.out.error || '原文无法无损只改一栏') + '。你的草稿还在、没有写入；请把它亲手改进整段正文再保存。';
}
function fixFieldsHTML(fx, off) {
  if (fx.whole === null) return FIX_FIELDS.map(([k, label]) => `<label>${label}<input data-manual-fixfield="${k}" value="${esc(fx[k])}"${off}></label>`).join('');
  const drafts = fixFields(fx);
  return `${drafts.length ? `<div class="wrong-fix-draft" data-fix-draft><p class="small"><b>你的更正草稿（还没保存）</b></p>${drafts.map(([k, label]) => `<p class="small" data-fix-draft-field="${k}">${label}：${esc(fx[k])}</p>`).join('')}</div>` : ''}<div class="wrong-fix-original" data-fix-original><p class="small muted">原正文（未改动，供对照）</p><pre tabindex="0" aria-label="原正文（未改动，供对照）">${esc(fx.full)}</pre></div><label>整段编辑（原文无法无损拆分${drafts.length ? '：把草稿亲手改进正文' : ''}）<textarea data-manual-fixfield="whole" rows="5"${off}>${esc(fx.whole)}</textarea></label>`;
}
// 换开另一条的更正表前：正在保存的不换；有未保存的更正先确认（默认留下）。同一条再开沿用原草稿。
function fixReplace(m, id) {
  if (!m.fix || m.fix.id === id) return true;
  if (m.fix.busy || fixDirty(m.fix) && !confirm('另一条识别更正还没保存。确定放弃它吗？')) return false;
  m.fix = null;
  return true;
}
function manualListHTML() {
  const m = mstate();
  if (m.listError) return `<section class="card" data-manual-list><p class="error">${esc(m.listError)}</p><button type="button" data-manual-reload>重新读取</button></section>`;
  if (!m.list) return '<section class="card" data-manual-list><p class="small muted">正在读取错题与进展…</p></section>';
  const subjects = m.list.map(x => x.subject), keep = e => (!m.fSubject || e.subject === m.fSubject) && (!m.fDay || e.day === m.fDay) &&
    (!m.fState || (m.fState === '进展' ? e.kind === 'progress' : m.fState === '已订正/复测' ? ['已订正', '已复测'].includes(e.state) : e.state === m.fState));
  const rows = m.list.flatMap(x => [...x.evidence, ...(x.progress || [])]).filter(keep).sort((a, b) => b.day.localeCompare(a.day) || b.record_id - a.record_id);
  return `<section class="card" data-manual-list><h2>错题与进展</h2><div class="toolbar wrong-manual-filters"><select data-manual-filter="fSubject" aria-label="科目"><option value="">全部科目</option>${subjects.map(v => `<option ${v === m.fSubject ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select><input type="date" data-manual-filter="fDay" value="${esc(m.fDay)}" aria-label="记录日"><select data-manual-filter="fState" aria-label="状态"><option value="">全部状态</option>${['待订正', '待核', '不算错', '已订正/复测', '进展'].map(v => `<option ${v === m.fState ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
${rows.map(e => `<article class="task wrong-manual-card" data-manual-entry="${e.record_id}"><span class="chip">${esc(e.subject)} · ${esc(e.day)}</span>${e.kind === 'progress' ? '<span class="chip">进展</span>' : `<span class="chip ${e.state === '待订正' ? 'amber' : ''}">${esc(e.state)}</span>`}${cardBody(e)}${e.kind === 'wrong' ? fixHTML(e) : ''}</article>`).join('') || '<p class="small muted">没有符合筛选的记录。</p>'}</section>`;
}
// 卡片主内容只给家长看的内容：题面/原答/订正/备注与待核原因；来源与系统说明（家长人工记录、判断来源、原图位置等）不放在主内容。
const SYSTEM_LINES = ['家长人工选图记录', '家长人工记录', '家长从原作业直接记录', '家长对照原作答记录', '由照片标注生成', '判断来源：', '原图：', '待核（未判定', '识别已更正（家长）'];
function cardBody(e) {
  const lines = String(e.full_note || e.note || '').split('\n').filter(l => l.trim() && !SYSTEM_LINES.some(x => l.startsWith(x)));
  if (e.kind === 'progress') return `<p>${esc(lines.join('\n') || e.title)}</p>`;
  const pending = e.state === '待核' ? String(e.next || '').replace(/^待核：/, '').split('。')[0] : '';
  return `<p class="small"><b>${esc(e.state === '待核' ? e.title : String(e.title || '').replace(/^【待核】/, ''))}</b></p>${lines.map(l => `<p class="small">${esc(l)}</p>`).join('')}${pending ? `<p class="small" data-manual-pending>待核：${esc(pending)}（核对前不算答错）</p>` : e.state === '待订正' ? '<p class="small muted">家长记为错题，待订正。</p>' : ''}`;
}
function fixHTML(e) {
  const m = mstate(), fx = m.fix && m.fix.id === e.record_id ? m.fix : null;
  const verdict = e.state === '待核' ? `<button type="button" data-manual-verdict="wrong" data-manual-record="${e.record_id}">核对：仍是错题</button><button type="button" data-manual-verdict="not_wrong" data-manual-record="${e.record_id}">识别误差，不算错</button>` : '';
  if (!fx) return `<div class="toolbar">${verdict}<button type="button" data-manual-fix="${e.record_id}">改识别（题面/原答）</button></div>${m.verdictMsg && m.verdictMsg.id === e.record_id ? `<p class="error" role="alert">${esc(m.verdictMsg.text)}</p>` : ''}`;
  const originals = (e.attachments || []).map(id => `<img class="wrong-manual-original" src="${ctx.endpoint('/upload/')}${encodeURIComponent(id)}" alt="原图" onerror="this.remove()">`).join('');
  const off = fx.busy ? ' disabled' : '';  // 保存进行中整张表冻结：回执回来前不再发、不取消、不收输入
  return `<div class="wrong-manual-fix" data-manual-fix-form>${originals || '<p class="small muted">这条没有原图。</p>'}<p class="small muted">修正识别错处，不是孩子订正；原图、旧文字和修改历史都保留，旧知识点判断改为历史。</p>${fixFieldsHTML(fx, off)}<p class="error" role="alert">${esc(fx.msg)}</p><div class="toolbar"><button type="button" data-manual-fix-cancel${off}>取消</button><button type="button" class="primary" data-manual-fix-save${off}>保存更正</button></div></div>`;
}
let cropMod = null;
const cropModule = () => cropMod ||= import(ctx.endpoint('/vendor/wrong-notebook/image-crop.js'));
// 选中题目 · 原图放大：从本页正显示的同一张原图（同一 img 元素、浏览器已按原图方向解码）就地画出所选范围的原像素，
// 取整与 wrong-notebook cropImageRegions 相同（左上为原点）；按本栏宽度放大、等比不变形，限高200、至多源像素8倍。
// 只在页面内存里画，不另存裁片、不上传、不改原图或范围、不调用模型。每次重绘都从当前原图与当前框重画：
// 没有当前框、原图读不出、换图/清框后旧放大图随旧元素一起消失；读不出时保持隐藏，不影响保存。
const FOCUS_MAX_H = 200, FOCUS_MAX_ZOOM = 8;
function focusHTML(attr, kind) {
  return `<figure class="wrong-manual-crop ${kind}" ${attr} hidden><figcaption class="small">选中题目 · 原图放大</figcaption><canvas role="img" aria-label="选中题目：原图所选范围放大"></canvas></figure>`;
}
function drawFocus(fig, img, region) {
  const canvas = fig?.querySelector('canvas');
  if (!canvas || !img || !region) return;
  const show = () => {
    const nw = img.naturalWidth, nh = img.naturalHeight;
    if (!fig.isConnected || !img.isConnected || !nw || !nh) return;
    const sx = Math.min(nw - 1, Math.max(0, Math.round(region.x * nw))), sy = Math.min(nh - 1, Math.max(0, Math.round(region.y * nh)));
    const w = Math.max(1, Math.min(nw - sx, Math.round(region.width * nw))), h = Math.max(1, Math.min(nh - sy, Math.round(region.height * nh)));
    const pen = canvas.getContext('2d');
    if (!pen) return;
    canvas.width = w; canvas.height = h;
    try { pen.drawImage(img, sx, sy, w, h, 0, 0, w, h); } catch { return; }
    canvas.style.width = `min(100%, ${Math.max(1, Math.round(Math.min(FOCUS_MAX_H * w / h, FOCUS_MAX_ZOOM * w)))}px)`;
    fig.dataset.cropSource = [sx, sy, w, h].join(',');
    fig.dataset.cropNatural = nw + ',' + nh;
    fig.hidden = false;
  };
  if (img.complete && img.naturalWidth) show(); else img.addEventListener('load', show, {once: true});
}
// 与原作业框题同一组件与同一规则（regionFromPoints、至少16像素）；只记原图和范围，不裁新图、不调用模型。
// 拖框进行中（按下未松开）推迟面板重绘，松开后补绘：迟到的读回/重载不会在拖动途中替换舞台而丢掉这次框选。
function wireManualStage() {
  const stage = root?.querySelector('[data-manual-stage]');
  if (!stage) return;
  const img = stage.querySelector('img');
  drawFocus(root.querySelector('[data-manual-crop]'), img, mstate().region);
  const point = e => { const b = img.getBoundingClientRect(); return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height]; };
  stage.onpointerdown = e => {
    const m = mstate();
    if (e.button > 0 || m.busy || m.transcribing) return;
    m.dragStart = point(e); stage.setPointerCapture?.(e.pointerId); e.preventDefault();
  };
  stage.onpointerup = async e => {
    const m = mstate(), a = m.dragStart;
    if (!a) return;
    const end = point(e);
    m.dragStart = null;
    const {regionFromPoints} = await cropModule(), box = regionFromPoints(...a, ...end);
    if (box.width * img.naturalWidth < 16 || box.height * img.naturalHeight < 16) { m.regionMsg = '框选太小，请框住整道题；不框也可以保存。'; return manualPaint(); }
    m.region = {x: box.x, y: box.y, width: box.width, height: box.height, natural_width: img.naturalWidth, natural_height: img.naturalHeight};
    Object.assign(m, READ_RESET); m.rev = (m.rev || 0) + 1; m.regionMsg = ''; m.key = ''; manualPaint();
  };
}
// 文件选择直接绑在每个文件输入上，并捕获绘制时的同一草稿与孩子：选择框打开期间父页重绘把这个输入拆下，
// 选中的文件仍放回原草稿（原孩子），不会被吞掉，也不会挂到之后切换的另一个孩子。
function wireManualFiles(host) {
  if (!host) return;
  const m = mstate(), owner = childID;
  for (const input of host.querySelectorAll('[data-manual-photo],[data-manual-audio]')) {
    input.onchange = e => { e.stopPropagation(); pickInto(m, owner, input); };
  }
}
function pickInto(m, owner, input) {
  const file = input.files?.[0];
  input.value = '';
  const here = () => owner === childID && mstate() === m;
  if (!file) return;
  if (m.busy || m.transcribing) { if (here()) manualPaint(); return; }
  m.rev = (m.rev || 0) + 1;
  if (input.matches('[data-manual-photo]')) {
    // 预览用本地 data: 地址（CSP img-src 只许 'self' data:）；原图仍按原上传保存。
    Object.assign(m, {photo: file, photoKey: uid(), photoID: '', photoURL: '', region: null, regionMsg: '', readUsed: false}, READ_RESET); m.key = '';
    const reader = new FileReader();
    reader.onload = () => { if (m.photo === file && /^data:image\//i.test(String(reader.result))) { m.photoURL = String(reader.result); if (here()) manualPaint(); } };
    reader.onerror = () => { if (m.photo === file) { m.regionMsg = '这张照片无法预览，仍可保存原图；也可换一张。'; if (here()) manualPaint(); } };
    reader.readAsDataURL(file);
  } else {
    Object.assign(m, {audio: file, audioKey: uid(), audioID: '', audioRecorded: false, voice: '已选音频；点“转写”得到可改草稿。'});
  }
  if (here()) manualPaint();
}
function manualPaint() { if (mstate().dragStart) return; const old = root.querySelector('[data-manual-root]'); if (old) { old.innerHTML = manualHTML(); wireManualStage(); wireManualFiles(old); } }
// 读这道题的几次更新（点读、原图存好开始读、读回或失败）只改读图提示、读/保存按钮和这次确实填入的空栏：读的时候两栏照常可写，
// 整块重绘会换掉家长正在用的输入框，焦点、光标和拼音合成都会丢，下一个键也落空。新内容仍取自同一份 manualHTML（惰性 template，不加载图片）。
function readPaint(put = []) {
  const host = root?.querySelector('[data-manual-root]');
  if (!host) return;
  const next = document.createElement('template');
  next.innerHTML = manualHTML();
  for (const sel of ['[data-manual-read]', '[data-manual-save]']) {
    const el = host.querySelector(sel), want = next.content.querySelector(sel);
    if (el && want) { el.disabled = want.disabled; if (el.textContent !== want.textContent) el.textContent = want.textContent; }
  }
  const area = host.querySelector('[data-manual-read-area]'), fresh = next.content.querySelector('[data-manual-read-area]');
  if (area && fresh && area.innerHTML !== fresh.innerHTML) area.replaceChildren(...fresh.childNodes);  // 提示/替换/批改说明，里面没有输入框
  for (const k of put) {
    // 看不清原因填进了还没展开的栏：按原位置补上“订正/看不清”两栏（新栏，没有人在里面输入）
    if (k === 'unknown' && !host.querySelector('[data-manual-field="unknown"]')) {
      const add = next.content.querySelectorAll('[data-manual-field="correction"],[data-manual-field="unknown"]'), pair = host.querySelector('.wrong-manual-pair');
      if (pair && add.length === 2) { pair.after(...add); host.querySelector('[data-manual-more]')?.remove(); }
    }
    const el = host.querySelector(`[data-manual-field="${k}"]`);
    if (el && !el.value.trim()) el.value = mstate()[k];  // 页面上这一栏也空着才写：已打的字、正在合成的拼音都不动
  }
}
async function manualJSON(path, body, timeout = 25000) {
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), timeout);
  try {
    const r = await ctx.apiFetch(path, body === undefined ? {headers: {'X-Family-Token': ctx.token}, signal: controller.signal} :
      {method: 'POST', signal: controller.signal, headers: {'X-Family-Token': ctx.token, 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const out = await r.json().catch(() => ({}));
    return {ok: r.ok, status: r.status, out};
  } catch (error) { return {ok: false, status: 0, out: {}, lost: true}; } finally { clearTimeout(timer); }
}
async function manualLoad() {
  const m = mstate(), id = childID, form = root?.querySelector('[data-manual-root]');
  const got = await manualJSON('/api/day?child_id=' + encodeURIComponent(id));
  const target = manualDrafts.get(id);
  if (!target) return;
  if (got.ok && got.out.learning) { target.list = got.out.learning.subjects; target.today = got.out.today || ''; target.listError = ''; }
  else target.listError = '错题与进展暂时读不到（' + (got.status || '未连上') + '）；已记内容不受影响。';
  if (id !== childID || mstate() !== m) return;
  // “更多→试卷错题集”独立页：列表就在这块面板里，读回后照原样整块重绘，列表随之更新。
  if (!entryOnly) return manualPaint();
  // 主页只显示录入区（列表是主卡）：后台读回只影响默认日期。不整块重绘——那会拆掉家长正在打字、拼音合成的输入框（焦点、光标和后面的按键都丢），
  // 也会拆下正在操作的选图/拖框控件；只在这份草稿的表单仍是发出读取时那一个时，把服务的今天就地填进家长还没定过的日期栏。
  if (form?.isConnected) manualFillDay(form, m);
}
// 默认日期（服务的今天）只就地改日期栏的值：不重绘、不移焦点；家长已定的日期、正在这一栏里输了一半的都不改写。
// 家长正在这一栏里时先不动，等离开这一栏再看一次。
function manualFillDay(form, m, leaving = false) {
  const el = form.querySelector('[data-manual-field="day"]');
  if (!el || m.day || !m.today || el.value === m.today || el.validity.badInput) return;
  if (leaving || el !== document.activeElement) el.value = m.today;
  else el.addEventListener('blur', () => { if (form.isConnected && mstate() === m) manualFillDay(form, m, true); }, {once: true});
}
async function manualUpload(m, kind = 'audio') {
  // 同一次选取沿用同一上传标识：回执丢失后重传读回原件，不另存一份。
  if (m[kind + 'ID']) return m[kind + 'ID'];
  if (!m[kind + 'Key']) m[kind + 'Key'] = uid();
  const file = m[kind];
  const r = await ctx.apiFetch('/api/upload', {method: 'POST', headers: {'X-Family-Token': ctx.token, 'X-File-Name': encodeURIComponent(file.name),
    'Content-Type': 'application/octet-stream', 'X-Request-Key': m[kind + 'Key']}, body: file}).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  if (!r || !r.ok || !out.attachment?.id) throw new Error(out.error || (kind === 'photo' ? '照片没有保存成功' : '原音没有保存成功'));
  // 上传期间家长换了文件（读这道题时不锁选图）：这份回执属于原来那张，不记到新选的文件上。
  if (m[kind] !== file) throw new Error(kind === 'photo' ? '照片已换' : '录音已换');
  m[kind + 'ID'] = out.attachment.id;
  return m[kind + 'ID'];
}
// 读这道题（AC13）：家长明确点这一下才发一次读图请求；先按同一上传标识存原图（与保存共用这一份原件）。
// 点选、拖框、换孩、重开、失败都不调用模型，失败不自动重试。结果只回到当初那份草稿（原孩子、同一张照片、同一个框），
// 照片或框已换就作废；空栏直接填入，家长已写的栏不覆盖、读到的另放“用读到的替换”；看不清的原因只在“看不清原因”
// 空着时填入（这样保存即待核，不算答错）；批改痕迹只作说明，不进题面或原答。都只是草稿，保存仍走原手记规则。
// 读的过程中两栏照常可写：开始、原图存好、读回或失败都只经 readPaint 局部更新，不整块重绘。
async function manualRead() {
  const m = mstate(), owner = childID, child = state.child, asked = {photo: m.photo, region: m.region};
  if (!asked.photo || !asked.region || readingNow(m) || m.busy || m.transcribing) return;
  const here = () => owner === childID && mstate() === m, same = () => m.photo === asked.photo && m.region === asked.region;
  Object.assign(m, READ_RESET, {reading: asked, readMsg: '正在保存原图…'}); readPaint();
  let id = '', got = null, failed = '', put = [];
  try { id = await manualUpload(m, 'photo'); } catch (error) { failed = error.message; }
  if (id && same()) {
    m.readMsg = '正在读这道题（通常半分钟左右）…'; if (here()) readPaint();
    got = await manualJSON('/api/wrong/read', {child, attachment: id, region: asked.region}, 175000);
  }
  if (m.reading === asked) m.reading = null;
  if (!same()) { if (got && !readingNow(m)) m.readMsg = '照片或框已改，这次读到的没有采用；可再点“读这道题”。'; }
  else if (failed) m.readMsg = failed + '；没有读取。可再点“读这道题”，或直接手填。';
  else if (got.ok && got.out.attachment === id && got.out.question && got.out.answer) put = applyRead(m, got.out);
  else m.readMsg = (got.lost ? '没有收到读取结果' : got.out.error || '没有读出（' + got.status + '）') + '；不会自动重试。原图和框都在，可再点“读这道题”，或直接手填。';
  if (here()) readPaint(put);
}
// 返回这次真正填入的栏（原来是空的），只有这些栏在页面上跟着改。
function applyRead(m, out) {
  const filled = v => String(v || '').trim(), hold = {}, put = [];
  for (const [k, v] of [['text', out.question.text], ['answer', out.answer.text]]) {
    if (!v) continue;
    if (!filled(m[k])) { m[k] = v; put.push(k); } else if (m[k].trim() !== v) hold[k] = v;
  }
  const unclear = [out.question.unclear && '题面：' + out.question.unclear, out.answer.unclear && '原答：' + out.answer.unclear].filter(Boolean).join('；');
  if (unclear && !filled(m.unknown)) { m.unknown = unclear; m.more = true; put.push('unknown'); }
  Object.assign(m, {readHold: Object.keys(hold).length ? hold : null, readMarks: out.marks || '', readUsed: m.readUsed || put.length > 0, rev: (m.rev || 0) + 1});
  m.readMsg = m.readHold ? '读到了，但你已写的栏没有被覆盖；需要时点“用读到的替换”。'
    : unclear ? '已读出草稿；看不清的地方已写进“看不清原因”，这样保存会先存为待核，不算答错。请对照放大图改好再保存。'
    : put.length ? '已读出草稿：请对照放大图核对题面和孩子原答，改好再保存。' : '这一框没有读出文字；可以直接手填，或换个框再读。';
  return put;
}
async function manualTranscribe() {
  const m = mstate(), asked = m.audio;
  m.transcribing = true; m.voice = '正在保存原音…'; manualPaint();
  try {
    const id = await manualUpload(m);
    m.voice = '原音已保存，正在转写（最长约两分半）…'; manualPaint();
    const got = await manualJSON('/api/transcribe', {attachment: id}, 145000);
    if (m.audio !== asked) return;
    const text = String(got.out.text || '').trim();
    if (!got.ok) m.voice = '转写没有完成（不会自动重试）：' + (got.out.error || (got.lost ? '没有收到结果' : got.status)) + '；原音已保存，可再点“转写”或直接手填。';
    else if (!text) m.voice = '没有转写出文字；原音已保存，可直接手填。';
    else if (!m.draft) { m.draft = text; m.voice = '转写是待核文字：改好后选择填入。'; }
    else { m.late = text; m.voice = '新转写已到，没有覆盖你改过的草稿。'; }
  } catch (error) { m.voice = error.message + '；可再点“转写”，或直接手填。'; }
  finally { m.transcribing = false; manualPaint(); }
}
async function manualRecord() {
  const m = mstate();
  if (recorder) { if (recorder.state === 'recording') recorder.stop(); return; }  // 等麦克风、等原音交回时再点不起作用
  if (m.busy || m.transcribing) return;  // 保存或转写进行中不另起录音：这时录下的原音不属于已发出的这一条，保存后清表单也会把它清掉
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { m.voice = '这个浏览器不能录音；可选已有音频或直接手填。'; return manualPaint(); }
  // 从等麦克风起就算本条在录：授权回来前也不能保存这一条或换孩子，原音只归点“口述”的这一条。
  const asking = {state: 'asking'};
  recorder = asking; m.voice = '正在打开麦克风…'; manualPaint();
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({audio: true}); }
  catch { recorder = null; m.voice = '没有麦克风权限；可选已有音频或直接手填。'; return manualPaint(); }
  const type = ['audio/webm', 'audio/mp4', 'audio/ogg'].find(t => MediaRecorder.isTypeSupported?.(t)) || '';
  const chunks = [], owner = m;
  let rec, timer, ended = false;
  // 这一段只收尾一次：开不起来、录音出错（浏览器随后照规范还会送来残段和 stop）或正常停止，先到的那个收尾，这一段之后的事件都不再算。
  // 收尾时放开麦克风，只清这一段自己的录音标记：迟到的旧事件清不掉下一段的标记，也换不掉它的原音。
  // 出错或一点没录到：不贴残段、不换掉这一条原来已选或录好的原音，明说没录成；已写的内容照常可存，也可再点“口述”重录。
  const end = how => {
    if (ended) return;
    ended = true; clearTimeout(timer);
    stream.getTracks().forEach(t => t.stop());
    try { if (rec && rec.state !== 'inactive') rec.stop(); } catch {}
    if (recorder === asking || recorder === rec) recorder = null;
    if (how === 'start') owner.voice = '没能开始录音；可选已有音频或直接手填。';
    else if (how === 'error' || !chunks.length) owner.voice = (how === 'error' ? '录音失败' : '没有录到声音') + '，这段没有保留' + (owner.audio ? '，原来的音频仍在' : '') + '；已写的内容都在，可直接保存，或再点“口述”重录。';
    else {
      const kind = rec.mimeType || type, ext = kind.includes('mp4') ? 'm4a' : kind.includes('ogg') ? 'ogg' : 'webm';
      Object.assign(owner, {audio: new File(chunks, '口述.' + ext, {type: kind}), audioKey: uid(), audioID: '', audioRecorded: true, voice: '已录好；点“转写”得到可改草稿。'});
    }
    manualPaint();
  };
  try { rec = new MediaRecorder(stream, type ? {mimeType: type} : undefined); } catch { return end('start'); }
  rec.ondataavailable = e => { if (!ended && e.data?.size) chunks.push(e.data); };
  rec.onerror = () => end('error');
  rec.onstop = () => end('stop');
  recorder = rec;
  try { rec.start(); } catch { return end('start'); }
  if (ended) return;
  timer = setTimeout(() => rec.state === 'recording' && rec.stop(), 180000);
  m.voice = '正在录音（最长3分钟），再点一次停止；录好后再保存。'; manualPaint();
}
async function manualSave() {
  const m = mstate(), wrong = m.kind === 'wrong', filled = v => String(v || '').trim();
  if (readingNow(m)) return;  // 这一框还在读：读完（或换框/换图）再存，不让迟到的草稿改到已发出的保存
  // 口述还没交回原音（等麦克风、录音中或停止后 onstop 未到）：先不存，免得这一条缺了原音、清空后的下一条又被贴上它。
  if (recorder) { m.msg = '口述还没录好：停止录音、看到“本次录音”后再保存；已写的内容都在。'; return manualPaint(); }
  // 附了照片并已框出一道题：零文字也可先存为待核；整张图不框又没文字时提示框题或说/写一句。
  if (wrong ? ![m.text, m.answer, m.correction, m.unknown].some(filled) && !(m.photo && m.region) : !filled(m.observation)) { m.msg = wrong ? (m.photo ? '请在照片上框出这一道题，或说/写一句再保存。' : '请至少写题面、孩子原答、订正或看不清的原因之一。') : '请写下看到的进展或观察。'; return manualPaint(); }
  m.busy = true; m.msg = ''; if (!m.key) m.key = uid(); const startRev = m.rev || 0; manualPaint();
  try {
    const audio = m.audio ? await manualUpload(m) : '', photo = m.photo ? await manualUpload(m, 'photo') : '', day = m.day || m.today;
    const body = wrong ? {child: state.child, day, subject: filled(m.subject), request_key: m.key, manual: true,
      items: [Object.assign({text: m.text, answer: m.answer, correction: m.correction}, filled(m.unknown) ? {unknown_reason: m.unknown} : {}, audio ? {audio} : {}, photo ? {attachment: photo} : {}, photo && m.region ? {region: m.region} : {}, photo && m.readUsed ? {region_read: true} : {})]}
      : {child: state.child, day, category: '学习进展', subject: filled(m.subject), title: filled(m.observation).slice(0, 30), note: filled(m.observation), attachments: [photo, audio].filter(Boolean), request_key: m.key};
    const got = await manualJSON(wrong ? '/api/wrong/save' : '/api/record', body);
    if (got.ok) {
      // 同一草稿对象就地重置（迟到的读图/转写回调仍指向它）；保存期间若家长又有新输入（版本变了），保留新输入不擦掉。
      if ((m.rev || 0) === startRev) {
        const keep = {list: m.list, today: m.today, kind: m.kind, subject: m.subject, fSubject: m.fSubject, fDay: m.fDay, fState: m.fState, homeKind: m.homeKind, rev: m.rev};
        for (const k of Object.keys(m)) delete m[k];
        Object.assign(m, MANUAL_EMPTY(), keep, {msg: '已保存。'});
      } else { m.key = ''; m.msg = '已保存上一条；新输入仍保留。'; }
      m.busy = false; manualPaint(); manualLoad(); ctx.reload?.(); return;
    }
    m.msg = got.lost ? '没有收到保存结果，不确定是否已保存；输入和这次提交标识都保留，请点“用同一次提交重试”。'
      : (got.out.error || ('没有保存（' + got.status + '）')) + '；输入已保留。';
    if (got.status === 409 || got.status === 400) m.key = '';
  } catch (error) { m.msg = error.message + '；输入已保留，可以重试。'; }
  finally { if (m.busy) { m.busy = false; manualPaint(); } }
}
async function manualFixSave() {
  const m = mstate(), fx = m.fix;
  if (!fx || fx.busy) return;
  const edits = fixEdits(fx);
  if (!edits) { fx.msg = fixNothing(fx); return manualPaint(); }
  fx.busy = true; fx.msg = ''; manualPaint();
  const got = await manualJSON('/api/wrong/correct', Object.assign({record_id: fx.id, child: state.child, expected_created: fx.created}, edits));
  fx.busy = false;
  if (got.ok) { if (m.fix === fx) m.fix = null; ctx.reload?.(); return manualLoad(); }
  if (got.out.code === 'whole_note_required') fixRefused(fx, got);
  else fx.msg = got.lost ? '没有收到结果，不确定是否已保存；改动保留，可再点“保存更正”（同一版本只会改一次）。' : (got.out.error || ('没有保存（' + got.status + '）')) + '；改动保留。';
  manualPaint();
}
// 家长对待核题的明确核定（同一原记录、同版本CAS）：仍是错题 → 待订正；识别误差 → 不算错。不是孩子订正。
async function manualVerdict(t) {
  const m = mstate(), id = Number(t.dataset.manualRecord), entry = m.list.flatMap(x => x.evidence).find(e => e.record_id === id);
  if (m.fix?.id === id) return;  // 同一条的更正表开着时不显示核定；过期/强制点击也不发，免得只存核定、丢掉更正
  t.disabled = true;
  const got = await manualJSON('/api/wrong/correct', {record_id: id, child: state.child, expected_created: entry.created, verdict: t.dataset.manualVerdict});
  m.verdictMsg = got.ok ? null : {id, text: got.lost ? '没有收到结果，不确定是否已保存；可再点一次（同一版本只会记一次）。' : (got.out.error || ('没有保存（' + got.status + '）'))};
  if (got.ok) { ctx.reload?.(); return manualLoad(); }
  manualPaint();
}
function manualClick(t) {
  const m = mstate();
  if (t.dataset.manualVerdict) return manualVerdict(t);
  if ((m.busy || m.transcribing) && !t.hasAttribute('data-manual-record')) return;
  if (t.dataset.manualKind || t.dataset.manualSubjectPick || t.dataset.manualFill || t.hasAttribute('data-manual-late') || t.hasAttribute('data-manual-photo-clear') || t.hasAttribute('data-manual-region-clear') || t.hasAttribute('data-manual-more')) m.rev = (m.rev || 0) + 1;
  if (t.dataset.manualSubjectPick) {
    const picked = t.dataset.manualSubjectPick;
    m.subject = m.subject === picked ? '' : picked;
    if (!busy && !state.saveKey && m.subject) {
      const twin = root?.querySelector('[data-wrong-subject]');
      if (twin) { twin.value = m.subject; state.subject = m.subject; }
    }
    return manualPaint();
  }
  if (t.dataset.manualKind) { m.kind = t.dataset.manualKind; m.key = ''; return manualPaint(); }
  if (t.hasAttribute('data-manual-more')) { m.more = true; return manualPaint(); }
  if (t.hasAttribute('data-manual-photo-clear')) { Object.assign(m, {photo: null, photoKey: '', photoID: '', photoURL: '', region: null, regionMsg: '', readUsed: false}, READ_RESET); m.key = ''; return manualPaint(); }
  if (t.hasAttribute('data-manual-region-clear')) { Object.assign(m, READ_RESET); m.region = null; m.regionMsg = ''; m.key = ''; return manualPaint(); }
  if (t.hasAttribute('data-manual-read')) return manualRead();
  if (t.hasAttribute('data-manual-read-apply')) {
    if (m.readHold) Object.assign(m, m.readHold, {readHold: null, readUsed: true, rev: (m.rev || 0) + 1, readMsg: '已换成读到的草稿：请对照放大图核对后再保存。'});
    return manualPaint();
  }
  if (t.hasAttribute('data-manual-record')) return manualRecord();
  if (t.hasAttribute('data-manual-transcribe')) return manualTranscribe();
  if (t.hasAttribute('data-manual-late')) { m.draft = m.late; m.late = ''; return manualPaint(); }
  if (t.dataset.manualFill) { m[t.dataset.manualFill] = m.draft; return manualPaint(); }
  if (t.hasAttribute('data-manual-save')) return manualSave();
  if (t.hasAttribute('data-manual-reload')) { m.listError = ''; m.list = null; manualPaint(); return manualLoad(); }
  if (t.dataset.manualFix) {
    const e = (m.list || []).flatMap(x => x.evidence).find(x => x.record_id === Number(t.dataset.manualFix));
    if (!e || !fixReplace(m, e.record_id)) return;
    if (!m.fix) m.fix = fixDraft(e.record_id, e.full_note || e.note, e.created);
    return manualPaint();
  }
  if (t.hasAttribute('data-manual-fix-cancel')) {
    if (!m.fix || m.fix.busy || fixDirty(m.fix) && !confirm('这条识别更正还没保存。确定放弃吗？')) return;
    m.fix = null; return manualPaint();
  }
  if (t.hasAttribute('data-manual-fix-save')) return manualFixSave();
}
function manualInput(e) {
  const m = mstate();
  if (m.busy || m.transcribing) { if (e.target.type === 'file') e.target.value = ''; return manualPaint(); }  // 进行中：不接受新输入（控件已禁用）
  m.rev = (m.rev || 0) + 1;
  if (e.target.dataset.manualField) {
    const k = e.target.dataset.manualField;
    m[k] = e.target.value;
    if (k === 'subject') {
      for (const b of root?.querySelectorAll('[data-manual-subject-pick]') || []) {
        const on = b.dataset.manualSubjectPick === m.subject;
        b.classList.toggle('is-on', on); b.setAttribute('aria-pressed', String(on));
      }
    }
    // 同一孩子的科目/日期只填一次：照片流程空闲时同步到单张框题的同名输入（原输入仍在，可单独改）。
    if ((k === 'subject' || k === 'day') && !busy && !state.saveKey) {
      const twin = root.querySelector(k === 'day' ? '[data-wrong-day]' : '[data-wrong-subject]');
      if (twin && e.target.value) { twin.value = e.target.value; state[k] = e.target.value; }
    }
  }
  else if (e.target.dataset.manualFixfield && m.fix) { if (!m.fix.busy) m.fix[e.target.dataset.manualFixfield] = e.target.value; }
  else if (e.target.dataset.manualFilter) { m[e.target.dataset.manualFilter] = e.target.value; const box = root.querySelector('[data-manual-list]'); if (box) box.outerHTML = manualListHTML(); }
  else if (e.target.matches('[data-manual-photo]')) {
    const file = e.target.files?.[0]; e.target.value = '';
    if (file) {
      // 预览用本地 data: 地址（页面 CSP img-src 只许 'self' data:，不放宽为 blob:）；原图仍按原上传保存。
      Object.assign(m, {photo: file, photoKey: uid(), photoID: '', photoURL: '', region: null, regionMsg: '', readUsed: false}, READ_RESET); m.key = ''; manualPaint();
      const reader = new FileReader();
      reader.onload = () => { if (m.photo === file && /^data:image\//i.test(String(reader.result))) { m.photoURL = String(reader.result); manualPaint(); } };
      reader.onerror = () => { if (m.photo === file) { m.regionMsg = '这张照片无法预览，仍可保存原图；也可换一张。'; manualPaint(); } };
      reader.readAsDataURL(file);
    }
  }
  else if (e.target.matches('[data-manual-audio]')) { const file = e.target.files?.[0]; e.target.value = ''; if (file) { Object.assign(m, {audio: file, audioKey: uid(), audioID: '', audioRecorded: false, voice: '已选音频；点“转写”得到可改草稿。'}); manualPaint(); } }
}
function paint() {
  root.innerHTML = '<div data-manual-root></div>' + html();
  root.querySelector('[data-manual-root]').innerHTML = manualHTML();
  wireManualStage(); wireManualFiles(root.querySelector('[data-manual-root]')); wireBatchPick();
  root.querySelector('[data-wrong-pool]').innerHTML = poolHTML();
  if (state.draft) rerenderResult();
  lock();
}

function onClick(e) {
  const t = e.target.closest('button');
  if (t && t.closest('[data-manual-root]')) { e.stopPropagation(); return manualClick(t); }
  if (busy) return;
  if (!t) return;
  if (t.dataset.batchFix) return batchFix(t);
  if (t.hasAttribute('data-batch-retry')) return runImport();
  if (t.dataset.batchContinue) return batchAction(t, '/api/photo-batch/continue', {batch_id: t.dataset.batchContinue, version: Number(t.dataset.batchVersion)});
  if (t.dataset.batchInclude) return batchAction(t, '/api/photo-batch/include', {batch_id: t.dataset.batchId, version: Number(t.dataset.batchVersion), question_key: t.dataset.batchInclude});
  if (t.dataset.batchOpen) { const b = bstate(); b.open = b.open === t.dataset.batchOpen ? '' : t.dataset.batchOpen; return paintBatch(); }
  if (t.hasAttribute('data-wrong-annotate')) return annotate();
  if (t.hasAttribute('data-wrong-save')) return save();
  if (t.hasAttribute('data-wrong-discard')) { state.saveKey = ''; state.draft = null; state.review = []; state.generation++; paint(); }
}

function onChange(e) {
  if (e.target.closest('[data-manual-root]') && !e.target.matches('[data-wrong-child]')) return manualInput(e);
  if (busy) return;
  if (e.target.matches('[data-wrong-child]')) {
    const owner = ctx.children.find(c => c.name === e.target.value);
    e.target.value = state.child;
    if (!owner || !canSwitch() || ctx.onChildChanged?.(owner.id) === false) return;
    childID = owner.id;
    state = drafts.get(childID) || freshState();
    drafts.set(childID, state);
    state.child = owner.name;
    paint();
    loadBatches();
    manualLoad();
    return;
  }
  if (e.target.matches('[data-batch-pick]')) {
    const files = [...(e.target.files || [])];
    e.target.value = '';
    if (files.length && !bstate().busy) importPhotos(files);
    return;
  }
  if (e.target.matches('[data-wrong-camera], [data-wrong-pick]')) {
    const files = [...(e.target.files || [])];
    e.target.value = '';
    if (files.length) uploadFiles(files);
    return;
  }
  if (e.target.closest('[data-wrong-pool]')) {
    remember();
    root.querySelectorAll('.wrong-thumb').forEach(l => {
      const cb = l.querySelector('input');
      l.classList.toggle('selected', cb.checked);
    });
    return;
  }
  if (e.target.matches('[data-wrong-day],[data-wrong-subject]')) remember();
}

function canSwitch() {
  if (busy || state?.saveKey || batchStates.get(childID)?.busy || recorder || mstate().busy || mstate().transcribing) {
    if (root?.isConnected) setError('请先完成上传、标注或核对上次保存，再切换孩子。');
    return false;
  }
  if (root?.isConnected) remember();
  return true;
}

function mount(options) {
  entryOnly = false;
  if (root?.isConnected && !busy) remember();
  let owner = options.children?.find(c => c.id === options.child_id) || options.children?.[0];
  if ((busy || state?.saveKey) && childID && owner?.id !== childID) {
    owner = options.children?.find(c => c.id === childID);
    options.onChildChanged?.(childID);
  }
  ctx = options;
  root = options.root;
  childID = owner?.id || childID;
  state = drafts.get(childID) || freshState();
  drafts.set(childID, state);
  state.child = owner?.name || state.child;
  paint();
  loadBatches();
  manualLoad();
  root.addEventListener('click', onClick);
  root.addEventListener('change', onChange);
  root.addEventListener('input', e => {
    if (e.target.closest('[data-manual-root]')) { if (e.target.type !== 'file') manualInput(e); return; }
    if (busy) return;
    if (e.target.matches('[data-wrong-field],[data-wrong-keep]')) remember();
  });
  root.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && e.target.closest('[data-manual-root]')) {
      e.preventDefault();
      const saveBtn = root?.querySelector('[data-manual-save]:not(:disabled)');
      if (saveBtn) manualSave();
    }
  });
}

function manualDirty() {
  return [...manualDrafts.values()].some(m => m.busy || m.transcribing || m.fix || m.audio || m.photo ||
    ['text', 'answer', 'correction', 'unknown', 'observation', 'draft'].some(k => String(m[k] || '').trim()));
}
// 主卡就地更正的草稿留在本页（换页、主页重绘后仍在）：离开整页前同样先问。
window.addEventListener('beforeunload', e => { if ((root?.isConnected && (manualDirty() || recorder)) || inlineDirty()) { e.preventDefault(); e.returnValue = ''; } });

// 主页“错题本/学习进展”主模式里的同一短录入与列表（同一组件、同一保存规则）；类型按入口默认：学习进展里默认记进展。
let homeRoot = null, entryOnly = false;
function mountManual(options) {
  entryOnly = true;  // 主页：列表就是原错题/学习进展卡片，每条只显示一次
  const owner = options.children?.find(c => c.id === options.child_id) || options.children?.[0];
  ctx = options; root = homeRoot = options.root;
  childID = owner?.id || childID;
  state = drafts.get(childID) || freshState(); drafts.set(childID, state);
  state.child = owner?.name || state.child;
  const m = mstate(), dirty = ['text', 'answer', 'correction', 'unknown', 'observation', 'draft'].some(k => String(m[k] || '').trim()) || m.audio || m.photo || m.busy;
  if (options.kind && !dirty && m.homeKind !== options.kind) { m.kind = options.kind; m.homeKind = options.kind; m.key = ''; }
  root.innerHTML = '<div data-manual-root></div>';
  root.addEventListener('click', e => { const t = e.target.closest('button'); if (t && t.closest('[data-manual-root]')) { e.stopPropagation(); manualClick(t); } });
  root.addEventListener('change', e => {
    if (!e.target.closest('[data-manual-root]')) return;
    if (e.target.matches('[data-wrong-child]')) {
      const next = ctx.children.find(c => c.name === e.target.value), m2 = mstate();
      e.target.value = state.child;
      if (next && !m2.busy && !m2.transcribing && !recorder) ctx.onChildChanged?.(next.id);
      return;
    }
    manualInput(e);
  });
  root.addEventListener('input', e => { if (e.target.closest('[data-manual-root]') && e.target.type !== 'file' && !e.target.matches('[data-wrong-child]')) manualInput(e); });
  root.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && e.target.closest('[data-manual-root]')) {
      e.preventDefault();
      const saveBtn = root?.querySelector('[data-manual-save]:not(:disabled)');
      if (saveBtn) manualSave();
    }
  });
  // 先绑定监听再绘制：绘制出错也不会留下没有监听的录入区。
  manualPaint();
  manualLoad();
}
// 主错题卡“改识别 / 核对”：打开同一记录的原图对照更正（列表还没读到就先读再开）。
async function openFix(id) {
  const m = mstate();
  if (!m.list) await manualLoad();
  const e = (mstate().list || []).flatMap(x => x.evidence).find(x => x.record_id === id);
  if (!e || !fixReplace(mstate(), id)) return;  // 同一条再开沿用原草稿；别条有未保存的更正先问
  if (!mstate().fix) mstate().fix = fixDraft(id, e.full_note || e.note, e.created);
  mstate().fState = ''; mstate().fDay = ''; mstate().fSubject = '';
  manualPaint();
  root?.querySelector(`[data-manual-entry="${id}"]`)?.scrollIntoView({block: 'center'});
}

// 主卡就地更正的草稿按孩子＋记录编号留在本页：主页重绘（筛选、别处保存后的重读、定时刷新）会把表拆掉，
// 同一条重开读回同一份未保存的更正和进行中的提交；只有保存成功或家长确认放弃才清掉。
const inlineDrafts = new Map();
const inlineDirty = () => [...inlineDrafts.values()].some(fx => fx.busy || fixDirty(fx));
// 主错题卡内就地“改识别 / 核对”：取共用原记录（完整正文、版本、原件与已存范围），原图对照分别改题面/孩子原答，
// 待核时可明确核定；保存沿 /api/wrong/correct 同一版本CAS。按钮只由这里处理，不冒泡给通用记录按钮。
function openFixInline(host, id, stateWord) {
  // 这张卡的更正表已经开着（含保存/核定进行中）：再点“改识别 / 核对”不重开，草稿和这次提交都不动；关闭仍用“取消”。
  if (host.querySelector('[data-inline-fix]')) return;
  const rec = (ctx.records || []).find(r => r.id === id);
  if (!rec) { host.innerHTML = '<p class="error">这条原记录还没读到，请刷新后再试。</p>'; return; }
  const key = childID + ':' + id, full = rec.note || '';
  let fx = inlineDrafts.get(key);
  if (fx && !fx.busy && !fixDirty(fx)) fx = null;  // 没有未保存的内容：按现在的原记录重开
  if (!fx) inlineDrafts.set(key, fx = fixDraft(id, full, rec.created));
  else if (!fx.busy && (fx.created !== rec.created || fx.full !== full)) {
    // 草稿打开后这条有了新版本：旧草稿不套到新版本上（不覆盖别处的更正），保存仍按草稿打开时的版本核对——
    // 上次那次若已生效就确认为同一次，别处改过则 409 零写。
    fx.msg = '这条记录在你打开草稿后有了新版本：保存仍按打开时的版本核对，不会覆盖别处的更正；被拒绝时请记下草稿，点“取消”后重开。';
  }
  const region = rec.wrong_region && rec.wrong_region.current ? rec.wrong_region : null;
  const photo = region ? region.upload_id : (rec.attachments || [])[0];
  // 核定只写核定（服务端与更正分开、同版本CAS）：两栏或整段与原文不同（含整段合并前留着的题面/原答草稿）即有未保存的更正，
  // 这时核定不可用，免得只存核定、清掉更正；改回原样即恢复。保存/核定进行中整张表冻结，回执回来前不再发、不取消、不收输入。
  const held = () => fx.busy || fixDirty(fx);
  const paint = () => {
    const off = fx.busy ? ' disabled' : '', hold = held() ? ' disabled' : '';
    host.innerHTML = `<div class="wrong-manual-fix" data-manual-fix-form data-inline-fix="${id}">${photo ? `<div class="task-wrong-stage" data-inline-stage><img class="wrong-manual-original" src="${ctx.endpoint('/upload/')}${encodeURIComponent(photo)}" alt="原图" onerror="this.remove()">${region ? `<span class="task-wrong-box saved" data-inline-region style="left:${region.x * 100}%;top:${region.y * 100}%;width:${region.width * 100}%;height:${region.height * 100}%"></span>` : ''}</div>` : '<p class="small muted">这条没有原图。</p>'}${photo && region ? focusHTML('data-inline-crop', 'saved') : ''}
<p class="small muted">修正识别错处，不是孩子订正；原图和修改历史保留。</p>
${stateWord === '待核' ? `<div class="toolbar"><button type="button" data-inline-verdict="wrong"${hold}>核对：仍是错题</button><button type="button" data-inline-verdict="not_wrong"${hold}>识别误差，不算错</button></div><p class="small muted" data-inline-verdict-held${fixDirty(fx) && !fx.busy ? '' : ' hidden'}>有未保存的更正：请先点“保存更正”，再核对。</p>` : ''}
${fixFieldsHTML(fx, off)}
<p class="error" role="alert">${esc(fx.msg)}</p><div class="toolbar"><button type="button" data-manual-fix-cancel${off}>取消</button><button type="button" class="primary" data-manual-fix-save${off}>保存更正</button></div></div>`;
    // 只放大服务端判定为当前依据的原框（region 已按 current 取舍）；依据已变的旧框只作历史，不出现放大图。
    drawFocus(host.querySelector('[data-inline-crop]'), host.querySelector('[data-inline-stage] img'), region);
  };
  // 回执回来时画在这条最近一次打开的表上（重绘后重开的新表），不画到已被拆掉的旧表。
  fx.paint = paint; fx.host = host;
  // 打字时只对齐核定按钮与提示，不重绘表单：焦点、光标和输入法组字都不动。
  const sync = () => {
    host.querySelectorAll('[data-inline-verdict]').forEach(b => { b.disabled = held(); });
    const note = host.querySelector('[data-inline-verdict-held]');
    if (note) note.hidden = !fixDirty(fx) || fx.busy;
  };
  const send = async body => {
    if (fx.busy) return;
    fx.busy = true; fx.msg = ''; paint();
    const got = await manualJSON('/api/wrong/correct', Object.assign({record_id: id, child: state.child, expected_created: fx.created}, body));
    fx.busy = false;
    if (got.ok) { if (inlineDrafts.get(key) === fx) inlineDrafts.delete(key); fx.host.innerHTML = ''; return ctx.reload?.(); }
    if (got.out.code === 'whole_note_required') fixRefused(fx, got);
    else fx.msg = got.lost ? '没有收到结果，不确定是否已保存；改动保留，可再点一次（同一版本只会改一次）。' : (got.out.error || ('没有保存（' + got.status + '）')) + '；改动保留。';
    fx.paint();
  };
  paint();
  host.onclick = e => {
    const t = e.target.closest('button');
    if (!t) return;
    e.stopPropagation();
    if (fx.busy) return;  // 进行中：取消、核定、保存都等这次回执，不重复写，回执也不会盖掉之后的输入
    if (t.hasAttribute('data-manual-fix-cancel')) {
      // 有未保存的更正先确认，默认留下（表和草稿都不动）。
      if (fixDirty(fx) && !confirm('这条识别更正还没保存。确定放弃吗？')) return;
      if (inlineDrafts.get(key) === fx) inlineDrafts.delete(key);
      host.innerHTML = ''; return;
    }
    // 有未保存的更正：过期或强制触发的核定点击同样不发，只把按钮对齐当前输入（不重绘）。
    if (t.dataset.inlineVerdict) return held() ? sync() : send({verdict: t.dataset.inlineVerdict});
    if (t.hasAttribute('data-manual-fix-save')) {
      const edits = fixEdits(fx);
      if (!edits) { fx.msg = fixNothing(fx); return paint(); }  // 与原文相同：不发，不当成功
      return send(edits);
    }
  };
  host.oninput = e => { const k = e.target.dataset.manualFixfield; if (!k || fx.busy) return; fx[k] = e.target.value; sync(); };
}

window.FamilyWrongReview = {mount, canSwitch, mountManual, openFix, openFixInline};
})();
