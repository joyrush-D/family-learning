(() => {
  'use strict';

  const S = {
    tab: new URLSearchParams(location.search).get('tab') || 'today',
    childId: new URLSearchParams(location.search).get('child_id') || '',
    data: null,
    token: '',
    asst: {
      text: '',
      attachments: [], // [{id, name, url, mime}]
      uploading: false,
      recording: false,
      busy: false,
      confirming: false,
      reply: null,
      draftKey: '',
      okMsg: '',
      err: '',
    },
    inviteUrl: '',
    recorder: null,
    recChunks: [],
  };

  function syncUrl() {
    try {
      const q = new URLSearchParams();
      if (S.tab && S.tab !== 'today') q.set('tab', S.tab);
      if (S.childId) q.set('child_id', S.childId);
      const next = q.toString() ? `${location.pathname}?${q.toString()}` : location.pathname;
      history.replaceState(null, '', next);
    } catch {}
  }

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  let toastTimer = null;
  function toast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
  }

  function speakWord(word, slow) {
    try {
      if (!window.speechSynthesis || !word) {
        toast('当前浏览器暂不支持语音朗读，可按音节带孩子拼读');
        return;
      }
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(String(word));
      u.lang = 'en-US';
      u.rate = slow ? 0.72 : 0.95;
      window.speechSynthesis.speak(u);
    } catch {
      toast('当前浏览器暂不支持语音朗读');
    }
  }

  async function apiGet(url) {
    const r = await fetch(url, { credentials: 'same-origin' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `请求失败 (${r.status})`);
    return d;
  }

  async function apiPost(url, body) {
    const r = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Family-Token': S.token },
      body: JSON.stringify(body || {}),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `操作失败 (${r.status})`);
    return d;
  }

  async function uploadPhoto(file) {
    if (!file) return;
    S.asst.uploading = true;
    S.asst.err = '';
    render();
    try {
      const r = await fetch('/api/upload', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'X-Family-Token': S.token,
          'X-Filename': encodeURIComponent(file.name || 'paper.jpg'),
        },
        body: file,
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || '照片上传失败');
      S.asst.attachments.push({ id: d.id, name: d.name, url: d.url, mime: d.mime });
      toast('试卷照片已附好，直接说一句错题或点发送即可');
    } catch (e) {
      S.asst.err = e.message;
    } finally {
      S.asst.uploading = false;
      render();
    }
  }

  async function toggleVoiceRecord() {
    if (S.asst.recording && S.recorder) {
      S.recorder.stop();
      return;
    }
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      const inp = document.querySelector('[data-asst-input]');
      if (inp) inp.focus();
      toast('当前为局域网 HTTP 直连，请直接点手机键盘麦克风语音输入（识别更快）');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      S.recChunks = [];
      rec.ondataavailable = (ev) => { if (ev.data && ev.data.size) S.recChunks.push(ev.data); };
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        S.asst.recording = false;
        S.recorder = null;
        const blob = new Blob(S.recChunks, { type: rec.mimeType || 'audio/webm' });
        if (!blob.size) { render(); return; }
        S.asst.busy = true;
        render();
        try {
          const r = await fetch('/api/transcribe', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'X-Family-Token': S.token, 'Content-Type': blob.type || 'audio/webm' },
            body: blob,
          });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.error || '语音转写失败');
          S.asst.text = (S.asst.text ? S.asst.text + ' ' : '') + (d.text || '');
          toast('语音已转文字，确认无误点发送即可');
        } catch (e) {
          S.asst.err = e.message;
        } finally {
          S.asst.busy = false;
          render();
        }
      };
      S.recorder = rec;
      S.asst.recording = true;
      S.asst.err = '';
      rec.start();
      render();
    } catch {
      toast('未获取麦克风权限，可直接用系统语音输入法输入');
    }
  }

  async function loadDay() {
    const q = new URLSearchParams();
    if (S.childId) q.set('child_id', S.childId);
    const d = await apiGet('/api/day' + (q.toString() ? '?' + q.toString() : ''));
    S.data = d;
    S.token = d.token || '';
    if (d.child && d.child.id) S.childId = d.child.id;
    renderHeader();
    render();
  }

  async function askAssistant(overrideText) {
    const text = (overrideText !== undefined ? overrideText : S.asst.text).trim();
    const attIds = S.asst.attachments.map((a) => a.id);
    if (!text && !attIds.length) {
      S.asst.err = '先拍张试卷，或语音/输入一句告诉我发生了什么';
      render();
      return;
    }
    S.asst.text = text;
    S.asst.busy = true;
    S.asst.err = '';
    S.asst.okMsg = '';
    render();
    try {
      const res = await apiPost('/api/assistant/ask', {
        child_id: S.childId,
        text,
        attachments: attIds,
      });
      S.asst.reply = res;
      S.asst.draftKey = 'asst_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
    } catch (e) {
      S.asst.err = e.message;
    } finally {
      S.asst.busy = false;
      render();
    }
  }

  async function confirmAssistant(which) {
    const act = which === 'secondary' ? S.asst.reply?.secondary_action : S.asst.reply?.confirm_action;
    if (!act || S.asst.confirming) return;
    S.asst.confirming = true;
    S.asst.err = '';
    render();
    try {
      const reqKey = (S.asst.draftKey || ('asst_' + Date.now())) + '_' + (which || 'primary');
      const res = await apiPost('/api/assistant/confirm', {
        action: act.action,
        payload: act.payload,
        request_key: reqKey,
      });
      S.asst.okMsg = res.message || '已保存完成';
      S.asst.text = '';
      S.asst.attachments = [];
      toast(S.asst.okMsg);
      await loadDay();
    } catch (e) {
      S.asst.err = e.message;
      render();
    } finally {
      S.asst.confirming = false;
      render();
    }
  }

  function printWorksheet(mode, psetId) {
    // wrong-notebook inspired dual print: 'student' hides all parent_reference & adds writing space; 'parent' prints answer key
    const allPsets = S.data?.practice_sets || [];
    const psets = psetId
      ? allPsets.filter((p) => p.id === psetId)
      : allPsets.filter((p) => p.status !== 'completed').slice(0, 4);
    const targetSets = psets.length ? psets : allPsets.slice(0, 2);
    const childName = S.data?.child?.name || '孩子';
    const day = S.data?.today || '';
    let el = document.getElementById('printSheetArea');
    if (!el) {
      el = document.createElement('section');
      el.id = 'printSheetArea';
      el.className = 'print-sheet';
      document.body.appendChild(el);
    }
    const isParent = mode === 'parent';
    const blocks = targetSets.map((ps) => `
      <h3>${esc(ps.subject)} · ${esc(ps.title)}（${esc(ps.day)}）</h3>
      ${(ps.items || []).map((q, idx) => `
        <div class="print-q">
          <div><strong>第 ${idx + 1} 步（${esc(q.role_label)}）：</strong>${esc(q.prompt)}</div>
          ${isParent
            ? `<div style="margin-top:6px;color:#2c5e4a"><strong>家长核对参考：</strong>${esc(q.parent_reference || '重点听孩子讲清思路')}</div>`
            : '<div class="print-blank-space"></div>'}
        </div>
      `).join('')}
    `).join('');
    el.innerHTML = `
      <h2 style="margin:0 0 6px">${isParent ? '家长核对参考页' : '阶梯巩固小练习（空白卷）'}</h2>
      <div style="font-size:13px;color:#555;margin-bottom:14px">孩子：${esc(childName)} &nbsp;&nbsp; 日期：${esc(day)}${isParent ? ' &nbsp;&nbsp; （仅家长核对用，请勿直接给孩子抄写）' : ' &nbsp;&nbsp; 慢慢想，先做热身超小步！'}</div>
      ${blocks || '<p>暂无可打印的巩固练习。</p>'}
    `;
    document.body.classList.add('is-print-sheet');
    window.print();
    setTimeout(() => document.body.classList.remove('is-print-sheet'), 300);
  }

  function renderHeader() {
    const sw = $('childSwitcher');
    const kids = S.data?.children || [];
    if (sw) {
      sw.innerHTML = kids.map((c) => (
        `<button type="button" class="child-pill${c.id === S.childId ? ' is-active' : ''}" data-pick-child="${esc(c.id)}">${esc(c.name)}</button>`
      )).join('');
    }
    document.querySelectorAll('.nav-tab').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.tab === S.tab);
    });
  }

  function renderPracticePreview(items) {
    if (!items || !items.length) return '';
    return `<div class="practice-list" data-practice-preview>${items.map((q, idx) => `
      <div class="practice-q">
        <div class="practice-q-top">
          <span class="badge">${esc(q.role_label || ('第 ' + (idx + 1) + ' 步'))}</span>
        </div>
        <p>${esc(q.prompt)}</p>
        ${q.parent_reference ? `<details class="practice-ref"><summary>家长核对参考（孩子端不可见）</summary><p>${esc(q.parent_reference)}</p></details>` : ''}
      </div>
    `).join('')}</div>`;
  }

  function renderAssistantReply() {
    const res = S.asst.reply;
    if (!res) return '';
    const c = res.card || {};
    let body = '';

    if (c.kind === 'wrong_practice') {
      const thumbs = (c.attachments || []).length
        ? `<div class="photo-strip">${c.attachments.map((a) => `<a href="${esc(a.url)}" target="_blank" rel="noopener"><img src="${esc(a.url)}" alt="${esc(a.name)}"></a>`).join('')}</div>`
        : '';
      const srcBadge = c.practice_source === 'llm'
        ? '<span class="badge">AI 识图出题</span>'
        : '<span class="badge is-soft">本地模板出题 · 请核对题面</span>';
      body = `
        <div class="row-meta">
          <span class="badge is-warm">${esc(c.subject)}</span>
          <strong>${esc(c.title)}</strong>
          ${srcBadge}
          ${(c.tags || []).map((t) => `<span class="badge is-soft">${esc(t)}</span>`).join('')}
        </div>
        ${c.child_tired_today ? '<div class="small" style="color:var(--warm)">🌙 孩子今天在营地反馈有点累，已默认优先推荐「先存错题，明天再练」。</div>' : ''}
        ${thumbs}
        ${renderPracticePreview(c.practice_items)}
        <div class="small muted">${esc(c.fsrs_hint || '')}</div>
      `;
    } else if (c.kind === 'english_words') {
      body = `
        ${(c.words || []).map((w) => `
          <div class="word-card">
            <div class="word-top">
              <strong>${esc(w.word)}</strong>
              ${w.meaning ? `<span class="small muted">${esc(w.meaning)}</span>` : ''}
              <span class="syl-pill">${esc(w.syllables)}</span>
              <button type="button" class="btn btn-quiet" data-speak="${esc(w.word)}">🔊 读一遍</button>
              <button type="button" class="btn btn-quiet" data-speak="${esc(w.word)}" data-slow="1">🐢 慢速读</button>
            </div>
            <p class="small">💡 ${esc(w.memory_tip)}</p>
            <p class="small muted">例句：${esc(w.sentence)}</p>
          </div>
        `).join('')}
        ${renderPracticePreview(c.practice_items)}
      `;
    } else if (c.kind === 'math_concept') {
      body = `
        <div class="script-box">
          <strong>先退回前置概念：</strong>${esc(c.prereq_name)}<br>
          <strong>🌱 生活例子：</strong>${esc(c.life_analogy)}<br>
          <strong>热身超小步：</strong>${esc(c.micro_step)}
        </div>
        ${renderPracticePreview(c.practice_items)}
      `;
    } else if (c.kind === 'draft_progress') {
      body = `
        <div class="row-meta"><span class="badge">${esc(c.subject)} · ${esc(c.category)}</span><strong>${esc(c.title)}</strong></div>
        ${c.praise_script ? `<div class="script-box">💬 可这样夸孩子：${esc(c.praise_script)}</div>` : ''}
      `;
    } else if (c.kind === 'lighten_plan') {
      body = `
        <div class="script-box">💬 可以先这样对孩子说：${esc(c.say_to_child || '')}</div>
        <div class="small muted">当前到期家庭复习 ${esc(c.due_review_count || 0)} 项</div>
      `;
    } else if (c.kind === 'inbox_digest') {
      const chs = (c.channels || []).map((ch) => `<span class="badge${ch.status === 'ok' ? '' : ' is-warm'}">${esc(ch.platform_label)} · ${esc(ch.name)}（${ch.status === 'ok' ? ('同步至 ' + esc(ch.last_message_time || '最新')) : '待恢复'}）</span>`).join(' ');
      const hls = (c.highlights || []).length
        ? `<div class="item-list">${c.highlights.map((h) => `
            <div class="row-item">
              <div class="row-main">
                <div class="row-title">${esc(h.title)}</div>
                <div class="row-meta"><span class="badge is-soft">${esc(h.subject)}</span><span>${esc(h.channel)}</span>${h.sender ? `<span>${esc(h.sender)}</span>` : ''}${h.time ? `<span>${esc(h.time)}</span>` : ''}${h.due ? `<span class="badge is-warm">截止 ${esc(h.due)}</span>` : ''}</div>
                ${h.body && h.body !== h.title ? `<p class="row-body">${esc(h.body)}</p>` : ''}
              </div>
              ${h.kind === 'notice' ? `<div class="row-acts"><button type="button" class="btn btn-primary" data-notice-act="accept" data-notice-id="${esc(h.id)}">加入今日</button><button type="button" class="btn btn-quiet" data-notice-act="dismiss" data-notice-id="${esc(h.id)}">忽略</button></div>` : ''}
            </div>
          `).join('')}</div>`
        : '<p class="small muted">近 48 小时暂未发现新的群作业或重要通知。</p>';
      body = `<div class="row-meta">${chs}</div>${hls}`;
    } else if (c.kind === 'quick_hints') {
      body = `<div class="asst-starters">${(c.examples || []).map((ex) => `<button type="button" class="starter-chip" data-starter="${esc(ex)}">${esc(ex)}</button>`).join('')}</div>`;
    }

    const showActs = !S.asst.okMsg && (res.confirm_action || res.secondary_action);
    const actsHTML = showActs ? `
      <div class="asst-actions">
        ${res.confirm_action ? `<button type="button" class="btn btn-primary" data-confirm="primary" ${S.asst.confirming ? 'disabled' : ''}>${S.asst.confirming ? '正在保存…' : '✓ ' + esc(res.confirm_action.label)}</button>` : ''}
        ${res.secondary_action ? `<button type="button" class="btn" data-confirm="secondary" ${S.asst.confirming ? 'disabled' : ''}>${esc(res.secondary_action.label)}</button>` : ''}
      </div>
    ` : '';

    return `
      <div class="asst-reply" data-assistant-reply>
        <div class="asst-reply-head">
          <p>${esc(res.reply || '')}</p>
          <button type="button" class="btn btn-quiet" data-clear-reply>收起</button>
        </div>
        ${body}
        ${actsHTML}
        ${S.asst.okMsg ? `<p class="asst-ok" role="status">✓ ${esc(S.asst.okMsg)}</p>` : ''}
      </div>
    `;
  }

  function renderTodayTab() {
    const d = S.data;
    const asrReady = Boolean(d.asr?.configured);
    const alerts = d.sources_health?.alerts || [];
    const mot = d.motivation;
    const guard = mot?.overload_guard || {};
    const sig = mot?.today_signals || {};
    const starters = [
      ['📣 汇总今天群通知', '汇总今天微信和QQ群通知'],
      ['错题 + 出巩固题', '数学 42-15 算成 37 了，忘退位'],
      ['单词记不住', '英语单词 library 记不住'],
      ['概念听不懂', '数学退位减法听不懂怎么讲'],
      ['记好表现', '今天自己主动背完了古诗'],
      ['今晚太累帮减量', '今晚孩子有点累，帮我减点量'],
    ];

    const banners = [];
    if (alerts.length) {
      banners.push(`<div class="alert-strip" data-source-alert><span>⚠️ ${esc(alerts[0])}</span><button type="button" class="btn btn-quiet" data-goto-tab="settings">去查看 ›</button></div>`);
    }
    if (guard.level === 'high' || guard.level === 'caution' || sig.mood_label || (sig.help_requests || []).length) {
      const parts = [];
      if (sig.mood_label) parts.push('孩子今日心情：' + sig.mood_label);
      if ((sig.help_requests || []).length) parts.push('求助：' + sig.help_requests[sig.help_requests.length - 1].text);
      if (guard.level === 'high' || guard.level === 'caution') parts.push(guard.suggestion || '');
      banners.push(`<div class="alert-strip ${guard.level === 'high' ? '' : 'is-calm'}" data-motivation-guard><span>🌿 ${esc(parts.join(' · '))}</span><button type="button" class="btn btn-quiet" data-goto-tab="learning">看成长动力 ›</button></div>`);
    }

    const openTasks = d.tasks?.open || [];
    const olderTasks = d.tasks?.older || [];
    const doneTasks = d.tasks?.done || [];
    const dig = d.digest || { channels: [], highlights: [], today_message_count: 0, recent_48h_message_count: 0 };
    const notices = d.notices || [];
    const msgs = d.recent_messages || [];
    const psets = d.practice_sets || [];
    const dueReviews = d.due_reviews || [];
    const dueFsrs = d.due_fsrs || [];
    const activeChildName = d.child?.name || '当前孩子';
    const micSupported = Boolean(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

    function renderPracticeSetCard(ps) {
      const resps = ps.child_responses || {};
      const statusMap = {
        completed: ['已完成 ✓', 'badge'],
        submitted: ['已提交 · 待家长核对', 'badge is-warm'],
        needs_retry: ['还有卡点 · 建议再练', 'badge is-warm'],
        in_progress: ['孩子练习中', 'badge is-soft'],
        assigned: ['待孩子开始', 'badge is-soft'],
      };
      const [stLabel, stCls] = statusMap[ps.status] || ['进行中', 'badge is-soft'];
      const hasAnyAttempt = (ps.items || []).some((q) => {
        const r = resps[q.id] || {};
        return Boolean(r.answer || r.last_attempt || r.hints_used);
      });
      const prevRev = ps.parent_review;
      const reviewItemsHTML = (ps.items || []).map((q, idx) => {
        const r = resps[q.id] || {};
        const childAns = r.answer || r.last_attempt || '';
        const verTxt = r.verified === 'auto_correct' ? '自动验算通过' : (r.verified === 'needs_retry' ? '曾试答待修改' : (r.done ? '待家长核对' : '尚未作答'));
        return `
          <div class="practice-q">
            <div class="practice-q-top">
              <span class="badge is-soft">第 ${idx + 1} 步 · ${esc(q.role_label)}</span>
              <span class="small muted">${esc(verTxt)}${r.hints_used ? ` · 用了 ${r.hints_used} 次提示` : ''}${r.attempts ? ` · 尝试 ${r.attempts} 次` : ''}</span>
            </div>
            <p>${esc(q.prompt)}</p>
            <div class="child-ans-box"><strong>孩子作答：</strong>${childAns ? esc(childAns) : '<span class="muted">（暂未填写）</span>'}</div>
            ${r.reflection ? `<div class="small muted" style="margin-top:4px">孩子自反思：${esc(r.reflection)}</div>` : ''}
            ${q.parent_reference ? `<div class="small" style="margin-top:4px;color:var(--accent)"><strong>家长核对参考：</strong>${esc(q.parent_reference)}</div>` : ''}
          </div>
        `;
      }).join('');

      return `
        <div class="row-item${ps.status === 'completed' ? ' is-done' : ''}" style="flex-direction:column;align-items:stretch" data-parent-pset="${esc(ps.id)}">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap">
            <div class="row-main">
              <div class="row-title">${esc(ps.title)}</div>
              <div class="row-meta">
                <span class="badge is-soft">${esc(ps.subject)}</span>
                <span class="${stCls}">${esc(stLabel)}</span>
                <span>${esc(ps.day)}</span>
                <span>进度：${ps.done_count} / ${ps.total_count} 题</span>
                ${prevRev ? `<span>· ${esc(prevRev.label)}</span>` : ''}
              </div>
            </div>
            <div class="row-acts">
              <button type="button" class="btn btn-quiet" data-print-sheet="student" data-print-pset="${esc(ps.id)}">🖨 本组空白卷</button>
              <button type="button" class="btn btn-quiet" data-print-sheet="parent" data-print-pset="${esc(ps.id)}">🗝 参考页</button>
            </div>
          </div>
          <details class="fold" style="margin-top:8px" ${ps.status === 'submitted' ? 'open' : ''}>
            <summary>${hasAnyAttempt ? '核对孩子作答与一键回标（驱动 FSRS 记忆曲线）' : '查看题目、参考答案或线下核对回标'}</summary>
            <div class="fold-body">
              ${reviewItemsHTML}
              <div class="row-acts" style="padding-top:4px">
                <button type="button" class="btn btn-primary" data-review-pset="${esc(ps.id)}" data-verdict="independent_pass">✓ 独立做对</button>
                <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="helped_pass">💡 提示/讲解后懂了</button>
                <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="still_wrong">🔁 还有卡点（缩短间隔）</button>
              </div>
            </div>
          </details>
        </div>
      `;
    }

    return `
      ${banners.join('')}

      <section class="asst-hero" data-assistant-bar aria-label="拍照与语音交互小助手">
        <div class="asst-hero-sub">
          <span><strong>成长小助手</strong> · 正在为 <span class="badge">${esc(activeChildName)}</span> 记录 · 拍试卷 + 语音/一句话自动出巩固题</span>
          <span class="small muted">${d.llm?.configured ? 'AI 识图出题就绪' : '本地极速模式'}</span>
        </div>
        <form class="asst-bar" data-asst-form>
          <input type="file" id="asstPhotoInput" accept="image/*,.heic,.heif,application/pdf" multiple hidden>
          <button type="button" class="asst-icon-btn" id="asstPhotoBtn" title="拍试卷、选照片或 PDF" aria-label="拍试卷、选照片或 PDF" ${S.asst.uploading ? 'disabled' : ''}>📷</button>
          <input type="text" class="asst-input" data-asst-input value="${esc(S.asst.text)}" maxlength="800"
            placeholder="拍张试卷，或语音/输入一句（支持手机键盘语音输入）…" ${S.asst.busy ? 'disabled' : ''}>
          ${asrReady ? `<button type="button" class="asst-icon-btn${S.asst.recording ? ' is-rec' : ''}" id="asstMicBtn" title="${micSupported ? '点击录音转文字' : '局域网 HTTP 模式：点此聚焦并使用手机键盘语音输入'}" aria-label="语音输入">${S.asst.recording ? '⏹' : '🎙️'}</button>` : ''}
          <button type="submit" class="btn btn-primary asst-send" ${S.asst.busy ? 'disabled' : ''}>${S.asst.busy ? '整理中…' : '发送'}</button>
        </form>
        ${S.asst.attachments.length ? `
          <div class="asst-thumbs" data-asst-thumbs>
            ${S.asst.attachments.map((a) => `
              <div class="asst-thumb">
                ${a.mime === 'application/pdf' ? '<div style="display:flex;align-items:center;justify-content:center;height:100%;font-size:12px;font-weight:700;color:var(--accent)">PDF</div>' : `<img src="${esc(a.url)}" alt="${esc(a.name)}">`}
                <button type="button" data-rm-att="${esc(a.id)}" aria-label="移除原件">×</button>
              </div>
            `).join('')}
          </div>
        ` : ''}
        ${S.asst.reply ? '' : `<div class="asst-starters">${starters.map(([lb, ex]) => `<button type="button" class="starter-chip" data-starter="${esc(ex)}">${esc(lb)}</button>`).join('')}</div>`}
        ${S.asst.err ? `<p class="asst-err" role="status">${esc(S.asst.err)}</p>` : ''}
        ${renderAssistantReply()}
      </section>

      ${psets.length ? `
        <section class="card" data-assigned-practices>
          <div class="card-head">
            <h2 class="card-title">派给孩子的巩固新题 <span class="badge">${psets.length} 组</span></h2>
            <div class="row-acts">
              <button type="button" class="btn btn-quiet" data-print-sheet="student">🖨 打印未完空白卷</button>
              <button type="button" class="btn btn-quiet" data-print-sheet="parent">🗝 家长参考页</button>
            </div>
          </div>
          <div class="item-list">
            ${psets.slice(0, 6).map(renderPracticeSetCard).join('')}
          </div>
        </section>
      ` : ''}

      ${(dueFsrs.length || dueReviews.length) ? `
        <section class="card" data-due-reviews>
          <div class="card-head">
            <h2 class="card-title">今日 10 分钟到期轻复测 <span class="badge is-warm">${dueFsrs.length + dueReviews.length} 项</span></h2>
            ${dueReviews.length ? '<button type="button" class="btn btn-quiet" data-starter="今晚孩子有点累，帮我减点量">太累了？一键顺延</button>' : '<span class="small muted">按 FSRS-5 记忆曲线自动排出</span>'}
          </div>
          <div class="item-list">
            ${dueFsrs.map((f) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(f.title)}</div>
                  <div class="row-meta">
                    <span class="badge is-soft">${esc(f.subject)}</span>
                    <span class="badge is-warm">${esc(f.stage_label)}</span>
                    <span>原记录 ${esc(f.day)}</span>
                  </div>
                  ${f.reason ? `<p class="row-body small muted">${esc(f.reason)}</p>` : ''}
                </div>
                <div class="row-acts">
                  <button type="button" class="btn btn-primary" data-gen-practice="${f.record_id}">出新题复测</button>
                </div>
              </div>
            `).join('')}
            ${dueReviews.map((r) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(r.title)}</div>
                  <div class="row-meta"><span class="badge is-warm">日历复习</span><span>${esc(r.day)} ${esc(r.start_time || '')}</span></div>
                </div>
              </div>
            `).join('')}
          </div>
        </section>
      ` : ''}

      <section class="card" data-inbox-digest>
        <div class="card-head">
          <h2 class="card-title">📣 微信 &amp; QQ 群通知实时汇总 <span class="badge">今日 ${dig.today_message_count || 0} 条 · 近48h ${dig.recent_48h_message_count || 0} 条</span></h2>
          <button type="button" class="btn btn-quiet" data-starter="汇总今天微信和QQ群通知">重新汇总</button>
        </div>
        ${(dig.channels || []).length ? `
          <div class="row-meta" style="margin-bottom:10px">
            ${dig.channels.map((ch) => `
              <span class="badge${ch.status === 'ok' ? '' : ' is-warm'}">
                ${esc(ch.platform_label)} · ${esc(ch.name)}：${ch.status === 'ok' ? ('已同步 ' + esc(ch.last_message_time || '实时')) : '待扫码恢复'}（${ch.msg_count}条）
              </span>
            `).join('')}
          </div>
        ` : ''}
        ${(dig.highlights || []).length ? `
          <div class="item-list">
            ${dig.highlights.slice(0, 6).map((h) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(h.title)}</div>
                  <div class="row-meta">
                    <span class="badge is-soft">${esc(h.subject)}</span>
                    <span>${esc(h.channel)}</span>
                    ${h.sender ? `<span>${esc(h.sender)}</span>` : ''}
                    ${h.time ? `<span>${esc(h.time)}</span>` : ''}
                    ${h.due ? `<span class="badge is-warm">截止 ${esc(h.due)}</span>` : ''}
                  </div>
                  ${h.body && h.body !== h.title ? `<p class="row-body">${esc(h.body)}</p>` : ''}
                  ${(h.attachments || []).length ? `<div class="photo-strip">${h.attachments.map((a) => `<a href="${esc(a.url)}" target="_blank" rel="noopener">${a.mime && a.mime.startsWith('image/') ? `<img src="${esc(a.url)}" alt="${esc(a.name)}">` : `<span class="small" style="padding:6px;display:block">📎 ${esc(a.name)}</span>`}</a>`).join('')}</div>` : ''}
                </div>
                ${h.kind === 'notice' ? `
                  <div class="row-acts">
                    <button type="button" class="btn btn-primary" data-notice-act="accept" data-notice-id="${esc(h.id)}">加入今日</button>
                    <button type="button" class="btn btn-quiet" data-notice-act="dismiss" data-notice-id="${esc(h.id)}">忽略</button>
                  </div>
                ` : ''}
              </div>
            `).join('')}
          </div>
        ` : '<p class="small muted">近 48 小时暂无新的微信/QQ 群老师通知。</p>'}
        ${msgs.length ? `
          <details class="fold" style="margin-top:10px">
            <summary>展开全部最近群消息原文（${msgs.length} 条）</summary>
            <div class="fold-body">
              ${msgs.map((m) => `
                <div class="row-item">
                  <div class="row-main">
                    <div class="row-meta">
                      <span class="badge is-soft">${esc(m.platform_label)} · ${esc(m.group_name)}</span>
                      <span>${esc(m.sender)}</span>
                      <span>${esc(m.time)}</span>
                    </div>
                    <p class="row-body">${esc(m.text)}</p>
                  </div>
                </div>
              `).join('')}
            </div>
          </details>
        ` : ''}
      </section>

      <section class="card" data-today-tasks>
        <div class="card-head">
          <h2 class="card-title">今日与近期要做的事 <span class="badge">${openTasks.length} 项</span></h2>
          <span class="small muted">只突出近 7 天重点，不刷屏</span>
        </div>
        ${openTasks.length ? `
          <div class="item-list">
            ${openTasks.map((t) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(t.title)}</div>
                  <div class="row-meta">
                    <span class="badge is-soft">${esc(t.subject)}</span>
                    ${t.overdue ? '<span class="badge is-warm">已逾期</span>' : ''}
                    ${t.due ? `<span>截止 ${esc(t.due)}</span>` : ''}
                    <span>${esc(t.source)}</span>
                  </div>
                  ${t.action ? `<p class="row-body">${esc(t.action)}</p>` : ''}
                </div>
                <div class="row-acts">
                  <button type="button" class="btn" data-task-done="${esc(t.id)}">✓ 完成</button>
                </div>
              </div>
            `).join('')}
          </div>
        ` : '<p class="small muted">近 7 天没有未完成事项，可轻松安排巩固或自主探索。</p>'}

        ${olderTasks.length ? `
          <details class="fold" style="margin-top:12px">
            <summary>更早的历史未完事项（${olderTasks.length} 项）</summary>
            <div class="fold-body">
              ${olderTasks.map((t) => `
                <div class="row-item">
                  <div class="row-main">
                    <div class="row-title">${esc(t.title)}</div>
                    <div class="row-meta"><span class="badge is-soft">${esc(t.subject)}</span><span>原截止 ${esc(t.due)}</span></div>
                  </div>
                  <div class="row-acts"><button type="button" class="btn btn-quiet" data-task-done="${esc(t.id)}">✓ 归档完成</button></div>
                </div>
              `).join('')}
            </div>
          </details>
        ` : ''}

        ${doneTasks.length ? `
          <details class="fold" style="margin-top:12px">
            <summary>已完成事项（${doneTasks.length} 项）</summary>
            <div class="fold-body">
              ${doneTasks.map((t) => `<div class="row-item is-done"><div class="row-main"><div class="row-title">✓ ${esc(t.title)}</div></div><button type="button" class="btn btn-quiet" data-task-reopen="${esc(t.id)}">恢复</button></div>`).join('')}
            </div>
          </details>
        ` : ''}
      </section>
    `;
  }

  function renderLearningTab() {
    const d = S.data;
    const L = d.learning || {};
    const wrong = L.wrong || [];
    const prog = L.progress || [];
    const mot = d.motivation || {};
    const cat = mot.catalog || {};
    const p = mot.profile || {};
    const cues = mot.praise_cues || [];

    return `
      <section class="card" id="learningWrongCard">
        <div class="card-head">
          <h2 class="card-title">错题本与复习优先级 <span class="badge">${wrong.length} 道</span></h2>
          <button type="button" class="btn btn-quiet" onclick="window.print()">🖨 打印错题</button>
        </div>
        ${wrong.length ? `
          <div class="item-list" id="groveLearningList">
            ${wrong.map((w) => `
              <article class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(w.title)}</div>
                  <div class="row-meta">
                    <span class="badge is-soft">${esc(w.subject)}</span>
                    <span>${esc(w.day)}</span>
                    ${w.review_plan ? `<span class="badge${w.review_plan.due_now ? ' is-warm' : ''}">${esc(w.review_plan.stage_label || '按节奏复测')}</span>` : ''}
                    ${(w.tags || []).map((t) => `<span class="badge is-soft">${esc(t)}</span>`).join('')}
                  </div>
                  ${w.review_plan && w.review_plan.reason ? `<p class="small muted" style="margin:4px 0 0">${esc(w.review_plan.reason)}</p>` : ''}
                  ${w.note ? `<p class="row-body">${esc(w.note)}</p>` : ''}
                  ${(w.attachments || []).length ? `<div class="photo-strip">${w.attachments.map((a) => `<a href="${esc(a.url)}" target="_blank" rel="noopener"><img src="${esc(a.url)}" alt="${esc(a.name)}"></a>`).join('')}</div>` : ''}
                </div>
                <div class="row-acts">
                  <button type="button" class="btn btn-primary" data-gen-practice="${w.id}">出巩固新题派给孩子</button>
                </div>
              </article>
            `).join('')}
          </div>
        ` : '<p class="small muted">还没有错题记录——去首页「成长小助手」拍张试卷或说一句就能记下来并自动出巩固题。</p>'}
      </section>

      <section class="card" data-motivation-panel>
        <div class="card-head">
          <h2 class="card-title">成长动力与隐形适配 <span class="badge">SDT × 成长型思维</span></h2>
        </div>
        <p class="small muted" data-mot-implicit-hint>💡 ${esc(mot.implicit_hint || '已默认启用温和起步适配，系统随日常轻互动静默调整，无需填表。')}</p>
        ${cues.length ? `
          <div class="item-list" style="margin:10px 0">
            ${cues.map((c) => `
              <div class="script-box">
                <div class="small muted">${esc(c.focus)} · ${esc(c.evidence)}</div>
                <div>${esc(c.script)}</div>
              </div>
            `).join('')}
          </div>
        ` : ''}
        <details class="fold" data-motivation-prefs>
          <summary>手动微调气质偏好（平时系统隐形适配，无需填表）</summary>
          <div class="fold-body">
            ${['sensitivity_care', 'curiosity_style', 'structure_need', 'social_energy'].filter((k) => cat[k]).map((k) => `
              <div class="pref-row">
                <div><strong>${esc(cat[k].label)}</strong><div class="small muted">${esc(cat[k].hint)}</div></div>
                <div class="pref-pills">
                  ${(cat[k].options || []).map((o) => `<button type="button" class="pref-pill${p[k] === o.value ? ' is-on' : ''}" data-mot-key="${esc(k)}" data-mot-val="${esc(o.value)}">${esc(o.label)}</button>`).join('')}
                </div>
              </div>
            `).join('')}
          </div>
        </details>
      </section>

      ${prog.length ? `
        <section class="card">
          <div class="card-head"><h2 class="card-title">学习进展与自主探索 <span class="badge">${prog.length} 条</span></h2></div>
          <div class="item-list">
            ${prog.slice(0, 15).map((r) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(r.title)}</div>
                  <div class="row-meta"><span class="badge is-soft">${esc(r.subject)} · ${esc(r.category)}</span><span>${esc(r.day)}</span></div>
                  ${r.note ? `<p class="row-body">${esc(r.note)}</p>` : ''}
                </div>
              </div>
            `).join('')}
          </div>
        </section>
      ` : ''}
    `;
  }

  function renderSettingsTab() {
    const d = S.data;
    const sources = d.sources_health?.sources || [];
    const childName = d.child?.name || '当前孩子';
    return `
      <section class="card">
        <div class="card-head">
          <h2 class="card-title">孩子「成长营地」专属入口</h2>
          <div class="row-acts">
            <button type="button" class="btn btn-primary" id="genInviteBtn">为 ${esc(childName)} 生成专属链接</button>
            <button type="button" class="btn btn-quiet" id="revokeChildBtn">停用并吊销会话</button>
          </div>
        </div>
        <p class="small muted">孩子在平板或手机上点开此专属链接，即可看到家长派出的阶梯巩固题、学习小伙伴和自己的成长墙（严格隔离，看不到家长私密备注和参考答案）。</p>
        ${S.inviteUrl ? `
          <div class="invite-box" data-invite-box>
            <div><strong>已生成专属进入链接（7 天有效）：</strong></div>
            <div style="margin:6px 0"><a href="${esc(S.inviteUrl)}" target="_blank" rel="noopener">${esc(S.inviteUrl)}</a></div>
            <button type="button" class="btn" data-copy-invite>复制链接</button>
          </div>
        ` : ''}
      </section>

      <section class="card">
        <div class="card-head">
          <h2 class="card-title">微信群 & QQ 群自动采集状态</h2>
          <span class="badge">${sources.length} 个来源</span>
        </div>
        ${sources.length ? `
          <div class="item-list">
            ${sources.map((s) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(s.platform_label)} · ${esc(s.name)}</div>
                  <div class="row-meta">
                    <span class="badge${s.status === 'ok' ? '' : ' is-warm'}">${s.status === 'ok' ? '实时同步正常' : (s.status === 'disabled' ? '已停用' : '需要处理')}</span>
                    <span>已采 ${s.msg_count} 条</span>
                    ${s.last_success ? `<span>最近成功 ${esc(s.last_success.slice(0, 16).replace('T', ' '))}</span>` : ''}
                  </div>
                  ${s.alert ? `<p class="row-body" style="color:var(--warm)">${esc(s.alert)}</p>` : ''}
                </div>
              </div>
            `).join('')}
          </div>
        ` : '<p class="small muted">当前为独立/合成环境，尚未绑定微信或 QQ 群来源。</p>'}
      </section>

      <section class="card">
        <div class="card-head">
          <h2 class="card-title">语音转写与 AI 引擎状态</h2>
        </div>
        <div class="row-meta">
          <span class="badge${d.asr?.configured ? '' : ' is-soft'}">本地语音转写 ASR：${d.asr?.configured ? '已就绪' : '未配置（可直接用系统语音输入法）'}</span>
          <span class="badge${d.llm?.configured ? '' : ' is-soft'}">视觉识图与出题模型：${d.llm?.configured ? '已就绪' : '未配置（已启用本地脚手架）'}</span>
          <span class="badge is-soft">架构版本：v${esc(d.version || '2.0.0')}</span>
        </div>
      </section>
    `;
  }

  function render() {
    const root = $('appRoot');
    if (!root || !S.data) return;
    if (S.tab === 'learning') root.innerHTML = renderLearningTab();
    else if (S.tab === 'settings') root.innerHTML = renderSettingsTab();
    else root.innerHTML = renderTodayTab();
  }

  // Event delegation (clean, single listener, zero memory leaks)
  document.addEventListener('click', async (ev) => {
    const t = ev.target.closest('button');
    if (!t) return;

    if (t.dataset.tab) {
      S.tab = t.dataset.tab;
      syncUrl();
      renderHeader();
      render();
      return;
    }
    if (t.dataset.gotoTab) {
      S.tab = t.dataset.gotoTab;
      syncUrl();
      renderHeader();
      render();
      return;
    }
    if (t.dataset.pickChild) {
      S.childId = t.dataset.pickChild;
      syncUrl();
      S.asst.reply = null;
      S.asst.okMsg = '';
      S.inviteUrl = '';
      await loadDay();
      return;
    }
    if (t.id === 'asstPhotoBtn') {
      $('asstPhotoInput')?.click();
      return;
    }
    if (t.id === 'asstMicBtn') {
      await toggleVoiceRecord();
      return;
    }
    if (t.dataset.rmAtt) {
      S.asst.attachments = S.asst.attachments.filter((a) => a.id !== t.dataset.rmAtt);
      render();
      return;
    }
    if (t.dataset.starter) {
      S.tab = 'today';
      renderHeader();
      await askAssistant(t.dataset.starter);
      return;
    }
    if (t.dataset.confirm) {
      await confirmAssistant(t.dataset.confirm);
      return;
    }
    if (t.dataset.clearReply !== undefined) {
      S.asst.reply = null;
      S.asst.okMsg = '';
      S.asst.err = '';
      render();
      return;
    }
    if (t.dataset.speak) {
      speakWord(t.dataset.speak, t.dataset.slow === '1');
      return;
    }
    if (t.dataset.taskDone || t.dataset.taskReopen) {
      const id = t.dataset.taskDone || t.dataset.taskReopen;
      const st = t.dataset.taskDone ? '已完成' : '待跟进';
      try {
        await apiPost('/api/task/status', { task_id: id, status: st });
        toast(st === '已完成' ? '已标记完成' : '已恢复待办');
        await loadDay();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.noticeAct) {
      try {
        await apiPost('/api/notice/action', { item_id: t.dataset.noticeId, action: t.dataset.noticeAct });
        toast(t.dataset.noticeAct === 'accept' ? '已加入今日事项' : '已忽略');
        await loadDay();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.genPractice) {
      t.disabled = true;
      try {
        const res = await apiPost('/api/practice/generate', { child_id: S.childId, record_id: Number(t.dataset.genPractice) });
        toast(`已生成 ${res.items_count} 道巩固新题并派到孩子成长营地！`);
        await loadDay();
      } catch (e) {
        toast(e.message);
        t.disabled = false;
      }
      return;
    }
    if (t.dataset.reviewPset && t.dataset.verdict) {
      t.disabled = true;
      try {
        const res = await apiPost('/api/practice/review', {
          child_id: S.childId,
          practice_set_id: t.dataset.reviewPset,
          verdict: t.dataset.verdict,
        });
        toast(`已核定：${res.label}（已同步更新复习曲线）`);
        await loadDay();
      } catch (e) {
        toast(e.message);
        t.disabled = false;
      }
      return;
    }
    if (t.dataset.motKey) {
      try {
        // Send ONLY whitelisted motivation preference fields (never configured/updated_at/version!)
        const p = S.data?.motivation?.profile || {};
        const payload = {
          child_id: S.childId,
          curiosity_style: p.curiosity_style || 'why_first',
          structure_need: p.structure_need || 'step_by_step',
          social_energy: p.social_energy || 'teach_back',
          sensitivity_care: p.sensitivity_care || 'gentle_start',
          autonomy_pick: p.autonomy_pick || '自由阅读',
          [t.dataset.motKey]: t.dataset.motVal,
        };
        await apiPost('/api/motivation/profile', payload);
        toast('偏好已更新');
        await loadDay();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.id === 'genInviteBtn') {
      try {
        const res = await apiPost('/api/child/invite', { child_id: S.childId });
        const isLoop = location.hostname === '127.0.0.1' || location.hostname === 'localhost';
        S.inviteUrl = (isLoop && res.share_url) ? res.share_url : (location.origin + res.path);
        render();
        toast('专属链接已生成');
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.id === 'revokeChildBtn') {
      try {
        await apiPost('/api/child/revoke', { child_id: S.childId });
        S.inviteUrl = '';
        render();
        toast('已停用并吊销该孩子的营地会话，随时可重新生成链接开启');
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.printSheet) {
      printWorksheet(t.dataset.printSheet, t.dataset.printPset || '');
      return;
    }
    if (t.dataset.copyInvite !== undefined && S.inviteUrl) {
      try {
        await navigator.clipboard.writeText(S.inviteUrl);
        toast('已复制到剪贴板');
      } catch { toast('请长按或选中上方链接复制'); }
    }
  });

  document.addEventListener('change', async (ev) => {
    if (ev.target.id === 'asstPhotoInput') {
      const files = Array.from(ev.target.files || []).slice(0, 4);
      for (const f of files) await uploadPhoto(f);
      ev.target.value = '';
    }
  });

  document.addEventListener('input', (ev) => {
    if (ev.target.matches('[data-asst-input]')) S.asst.text = ev.target.value;
  });

  document.addEventListener('submit', async (ev) => {
    if (ev.target.matches('[data-asst-form]')) {
      ev.preventDefault();
      await askAssistant();
    }
  });

  // Paste screenshot/photo directly into assistant bar
  document.addEventListener('paste', async (ev) => {
    if (S.tab !== 'today') return;
    const items = Array.from(ev.clipboardData?.items || []);
    const imgItem = items.find((i) => i.type && i.type.startsWith('image/'));
    if (imgItem) {
      const file = imgItem.getAsFile();
      if (file) await uploadPhoto(file);
    }
  });

  loadDay().catch((e) => {
    const root = $('appRoot');
    if (root) root.innerHTML = `<div class="card"><p class="asst-err">${esc(e.message)}</p></div>`;
  });
})();
