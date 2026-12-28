(() => {
  'use strict';

  const DRAFT_KEY = 'fl_child_drafts_v2';
  function loadSavedDrafts() {
    try { return JSON.parse(localStorage.getItem(DRAFT_KEY) || '{}') || {}; } catch { return {}; }
  }
  function saveDrafts(obj) {
    try { localStorage.setItem(DRAFT_KEY, JSON.stringify(obj)); } catch {}
  }

  const S = {
    tab: 'practice',
    csrf: '',
    data: null,
    editingMood: false,
    pauseLeft: 0,
    pauseTimer: null,
    showHelpBox: false,
    helpDraft: '',
    showAllQuestions: false,
    focusOverride: null, // null=auto, true=force focus, false=show all
    lightMode: false,
    activeSetId: '',
    editingAutonomy: false,
    autonomyDraft: '',
    helperInput: '',
    helperReply: null,
    helperBusy: false,
    drafts: loadSavedDrafts(), // { `${psetId}:${itemId}`: string }
    reflections: {}, // { `${psetId}:${itemId}`: string }
    coachReplies: {}, // { `${psetId}:${itemId}`: {nudge, question} }
    coachBusy: {},
    submitBusy: {},
    inlineLabs: {}, // { `${psetId}:${itemId}`: { unbundled, commonDen, open } }
    voiceKey: '', // active recording question key
    voiceBusyKey: '', // active transcribing question key
    voiceRecorder: null,
    voiceChunks: [],
    helpBusy: false,
    autonomyBusy: false,
    lab: { active: 'borrow', unbundled: false, fracDen: 4, fracNum: 2, rectW: 4, rectH: 3, nlStart: -3, nlStep: 5 },
    unauth: false,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const cssEsc = (s) => (window.CSS && typeof window.CSS.escape === 'function') ? window.CSS.escape(String(s)) : String(s).replace(/["\\]/g, '\\$&');

  // Subpath-safe base: works at both `/child/` (LAN) and `/family/child/` (public HTTPS reverse proxy)
  const CHILD_BASE = (() => {
    const p = location.pathname || '/child/';
    if (p.endsWith('/index.html')) return p.slice(0, -'index.html'.length) || '/child/';
    return p.endsWith('/') ? p : (p + '/');
  })();
  const childUrl = (p) => {
    const s = String(p || '');
    if (s.startsWith('/child/')) return CHILD_BASE + s.slice('/child/'.length);
    return CHILD_BASE + s.replace(/^\/+/, '');
  };

  let toastTimer = null;
  function toast(msg) {
    const el = $('campToast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3400);
  }

  function speakWord(word, slow) {
    try {
      if (!window.speechSynthesis || !word) {
        toast('按音节慢慢读两遍，记词更稳！');
        return;
      }
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(String(word));
      u.lang = 'en-US';
      u.rate = slow ? 0.72 : 0.95;
      window.speechSynthesis.speak(u);
    } catch { toast('按音节轻声读两遍再拼写试试'); }
  }

  function formatPause(sec) {
    const m = Math.floor(sec / 60);
    const s = String(sec % 60).padStart(2, '0');
    return `⏸ 放松倒计时 ${m}:${s} · 喝口水、远眺放松一下，节奏由你定`;
  }

  function showUnauthScreen(msg) {
    S.unauth = true;
    const tabs = $('campTabs');
    if (tabs) tabs.hidden = true;
    const root = $('campRoot');
    if (root) {
      root.innerHTML = `<div class="camp-card camp-center"><h3>需要家长的专属链接</h3><p class="small">${esc(msg || '请家长在「营地与设置」里点一下生成专属链接，打开一次就会自动记住你。')}</p></div>`;
    }
  }

  function showLoadError(msg) {
    const root = $('campRoot');
    if (root) {
      root.innerHTML = `<div class="camp-card camp-center"><p>${esc(msg || '暂时没连上成长营地，等几秒再试一次吧。')}</p><button type="button" class="cbtn cbtn-primary" data-retry-boot>重新加载</button></div>`;
    }
  }

  async function fetchWithTimeout(url, opts, timeoutMs) {
    const ms = timeoutMs || 25000;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), ms) : null;
    const targetUrl = String(url || '').startsWith('/child/') ? childUrl(url) : url;
    try {
      return await fetch(targetUrl, Object.assign({ credentials: 'same-origin' }, opts || {}, ctrl ? { signal: ctrl.signal } : {}));
    } catch (err) {
      if (err && err.name === 'AbortError') throw new Error('等待有点久，再试一次吧');
      throw new Error('暂时连接不上家庭网络，稍后再试一次');
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function refreshChildCsrf() {
    const r = await fetchWithTimeout('/child/api/state', { method: 'GET' }, 20000);
    if (r.status === 401) { showUnauthScreen(); return false; }
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.csrf) { S.csrf = d.csrf; return true; }
    return false;
  }

  async function apiPost(url, body, _retried) {
    const timeoutMs = (url === '/child/api/practice/coach') ? 60000 : 25000;
    const r = await fetchWithTimeout(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Child-CSRF': S.csrf },
      body: JSON.stringify(body || {}),
    }, timeoutMs);
    const d = await r.json().catch(() => ({}));
    if (r.status === 401) {
      showUnauthScreen(d.error);
      throw new Error(d.error || '请通过家长的专属链接重新进入');
    }
    if (r.status === 403 && d.code === 'child_csrf_invalid' && !_retried) {
      if (await refreshChildCsrf()) return apiPost(url, body, true);
    }
    if (!r.ok) throw new Error(d.error || '操作没成功，再试一次');
    return d;
  }

  async function transcribeChildAudio(blob, lang, _retried) {
    const r = await fetchWithTimeout(`/child/api/transcribe?lang=${encodeURIComponent(lang || 'zh')}`, {
      method: 'POST',
      headers: { 'X-Child-CSRF': S.csrf, 'Content-Type': blob.type || 'audio/webm' },
      body: blob,
    }, 60000);
    const d = await r.json().catch(() => ({}));
    if (r.status === 401) {
      showUnauthScreen(d.error);
      throw new Error(d.error || '请通过家长的专属链接重新进入');
    }
    if (r.status === 403 && d.code === 'child_csrf_invalid' && !_retried) {
      if (await refreshChildCsrf()) return transcribeChildAudio(blob, lang, true);
    }
    if (!r.ok) throw new Error(d.error || '语音转文字没成功');
    return d;
  }

  async function withButtonBusy(btn, busyText, fn) {
    if (!btn || btn.disabled) return;
    const orig = btn.textContent;
    btn.disabled = true;
    if (busyText) btn.textContent = busyText;
    try {
      await fn();
    } finally {
      if (btn.isConnected) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  }

  async function toggleChildVoice(key, lang) {
    if (S.voiceBusyKey) return;
    if (S.voiceKey === key && S.voiceRecorder) {
      S.voiceRecorder.stop();
      return;
    }
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      const inp = document.querySelector(`[data-q-input="${cssEsc(key)}"]`);
      if (inp) inp.focus();
      toast('点键盘上的麦克风图标直接说出来，比打字快多啦！');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      S.voiceChunks = [];
      rec.ondataavailable = (ev) => { if (ev.data && ev.data.size) S.voiceChunks.push(ev.data); };
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        S.voiceKey = '';
        S.voiceRecorder = null;
        const blob = new Blob(S.voiceChunks, { type: rec.mimeType || 'audio/webm' });
        if (!blob.size) { render(); return; }
        S.voiceBusyKey = key;
        render();
        try {
          const d = await transcribeChildAudio(blob, lang);
          const liveInp = document.querySelector(`[data-q-input="${cssEsc(key)}"]`);
          const base = liveInp ? liveInp.value : (S.drafts[key] || '');
          S.drafts[key] = (base ? base + ' ' : '') + (d.text || '');
          saveDrafts(S.drafts);
          toast('语音已转成文字，核对一下就能提交啦！');
        } catch (e) {
          toast(e.message);
        } finally {
          S.voiceBusyKey = '';
          render();
        }
      };
      S.voiceRecorder = rec;
      S.voiceKey = key;
      rec.start();
      setTimeout(() => { if (S.voiceRecorder === rec && rec.state === 'recording') rec.stop(); }, 28000);
      render();
    } catch {
      toast('未打开麦克风权限，可直接用键盘自带语音输入');
    }
  }

  async function boot() {
    const hash = location.hash || '';
    const m = hash.match(/invite=([A-Za-z0-9_-]+)/);
    if (m) {
      try {
        const res = await fetchWithTimeout('/child/api/redeem', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ invite: m[1] }),
        }, 20000);
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.error || '邀请链接无效');
        S.csrf = d.csrf || '';
        history.replaceState(null, '', CHILD_BASE);
      } catch (e) {
        showUnauthScreen(e.message);
        return;
      }
    }
    try {
      await loadState();
    } catch (e) {
      toast(e.message);
      showLoadError(e.message);
    }
  }

  async function loadState() {
    const r = await fetchWithTimeout('/child/api/state', { method: 'GET' }, 25000);
    if (r.status === 401) {
      showUnauthScreen();
      return;
    }
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) {
      throw new Error(d.error || '成长营地加载失败，再试一次吧');
    }
    S.unauth = false;
    S.data = d;
    if (d.csrf) S.csrf = d.csrf;
    const focusItem = (d.motivation?.checkin || {}).focus_item_id || '';
    if (!S.activeSetId && focusItem) S.activeSetId = focusItem;
    $('childTitle').textContent = (d.child?.name || '我') + ' 的成长营地';
    $('campTabs').hidden = false;
    renderTabs();
    render();
  }

  function renderTabs() {
    const wins = (S.data?.motivation?.victories || []).length;
    document.querySelectorAll('.camp-tab').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.tab === S.tab);
      if (b.dataset.tab === 'wall') b.textContent = wins ? `我的成长墙 (${wins})` : '我的成长墙';
    });
  }

  function renderPieSVG(num, den, cx, cy, r) {
    let slices = '';
    const d = Math.max(1, Math.min(12, Number(den) || 4));
    const n = Math.max(0, Math.min(d, Number(num) || 0));
    for (let i = 0; i < d; i++) {
      const a1 = (i / d) * Math.PI * 2 - Math.PI / 2;
      const a2 = ((i + 1) / d) * Math.PI * 2 - Math.PI / 2;
      const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
      const x2 = cx + r * Math.cos(a2), y2 = cy + r * Math.sin(a2);
      const large = (a2 - a1) > Math.PI ? 1 : 0;
      const fill = i < n ? '#87c59e' : '#f3f7f4';
      slices += `<path d="M ${cx} ${cy} L ${x1.toFixed(1)} ${y1.toFixed(1)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)} Z" fill="${fill}" stroke="#2f654e" stroke-width="2"/>`;
    }
    return slices;
  }

  function renderNumberLineSVG(startVal, stepVal) {
    const start = Math.max(-8, Math.min(8, Number(startVal) || 0));
    const step = Math.max(-10, Math.min(10, Number(stepVal) || 0));
    const end = Math.max(-8, Math.min(8, start + step));
    const toX = (v) => 22 + ((v + 8) / 16) * 346;
    let ticks = '';
    for (let v = -8; v <= 8; v++) {
      const x = toX(v);
      const isZero = v === 0;
      ticks += `<line x1="${x.toFixed(1)}" y1="${isZero ? 44 : 49}" x2="${x.toFixed(1)}" y2="${isZero ? 66 : 61}" stroke="${isZero ? '#b4532a' : '#4a5e53'}" stroke-width="${isZero ? 2.5 : 1.5}"/>`;
      if (v % 2 === 0 || v === start || v === end) {
        ticks += `<text x="${x.toFixed(1)}" y="78" text-anchor="middle" font-size="11" font-weight="${isZero ? 700 : 500}" fill="${isZero ? '#b4532a' : '#4a5e53'}">${v}</text>`;
      }
    }
    const sx = toX(start), ex = toX(end), mx = (sx + ex) / 2;
    const arc = `<path d="M ${sx.toFixed(1)} 48 Q ${mx.toFixed(1)} 10 ${ex.toFixed(1)} 48" fill="none" stroke="#2f654e" stroke-width="2.5" stroke-dasharray="5 3"/>`;
    return `
      <svg class="lab-svg" viewBox="0 0 390 88" role="img" aria-label="数轴移动示意图">
        <line x1="16" y1="55" x2="374" y2="55" stroke="#2f654e" stroke-width="2"/>
        ${ticks}${arc}
        <circle cx="${sx.toFixed(1)}" cy="55" r="5" fill="#b4532a"/>
        <circle cx="${ex.toFixed(1)}" cy="55" r="5" fill="#2f654e"/>
        <text x="${mx.toFixed(1)}" y="20" text-anchor="middle" font-size="12" font-weight="700" fill="#1f4d3a">${step >= 0 ? '向右 +' + step : '向左 ' + step}</text>
      </svg>
    `;
  }

  function renderInlineLab(lab, qKey) {
    if (!lab || !lab.type) return '';
    const st = S.inlineLabs[qKey] || {};
    let body = '';

    if (lab.type === 'borrow') {
      const a = Math.max(11, Math.min(99, Number(lab.a) || 42));
      const b = Math.max(1, Math.min(a - 1, Number(lab.b) || 15));
      const tens = Math.floor(a / 10), ones = a % 10;
      const unb = Boolean(st.unbundled);
      const showT = unb ? tens - 1 : tens;
      const showO = unb ? ones + 10 : ones;
      let svgBundles = '';
      for (let i = 0; i < Math.min(showT, 8); i++) {
        svgBundles += `<g transform="translate(${10 + i * 30},14)"><rect width="24" height="54" rx="6" fill="#d9efe2" stroke="#2f654e" stroke-width="1.8"/><text x="12" y="32" text-anchor="middle" font-size="11" font-weight="700" fill="#1f4d3a">10</text></g>`;
      }
      let svgSingles = '';
      const baseX = 18 + Math.min(showT, 8) * 30;
      for (let j = 0; j < Math.min(showO, 19); j++) {
        const col = j % 5, row = Math.floor(j / 5);
        svgSingles += `<rect x="${baseX + col * 18}" y="${12 + row * 18}" width="12" height="14" rx="3" fill="${j >= ones ? '#fbe6b2' : '#e6f2eb'}" stroke="#2f654e" stroke-width="1.3"/>`;
      }
      body = `
        <div class="lab-controls">
          <strong>本题 ${a} − ${b} 拆捆演示</strong>
          <button type="button" class="cbtn cbtn-soft" data-inline-lab-toggle="${esc(qKey)}">${unb ? `↺ 合回 ${tens} 捆 + ${ones} 散` : '✂️ 拆开 1 捆十变 10 个一'}</button>
        </div>
        <svg class="lab-svg" viewBox="0 0 390 88" role="img" aria-label="本题退位减法拆捆图">${svgBundles}${svgSingles}</svg>
        <div class="small muted">${unb
          ? `十位剩 ${showT} 捆（${showT * 10}），个位变成 ${showO} 个一。现在先算 ${showO} − ${b % 10}，再算十位！`
          : `现在有 ${tens} 捆十和 ${ones} 个一。个位 ${ones} 不够减 ${b % 10}，点按钮拆开 1 捆观察变化！`}</div>
      `;
    } else if (lab.type === 'div_remainder') {
      const total = Math.max(4, Math.min(30, Number(lab.total) || 11));
      const group = Math.max(2, Math.min(8, Number(lab.group) || 3));
      const full = Math.floor(total / group);
      let dots = '';
      for (let i = 0; i < total; i++) {
        const gIdx = Math.floor(i / group);
        const pos = i % group;
        const isRem = gIdx >= full;
        const cx = isRem ? (18 + pos * 24) : (18 + (gIdx % 4) * 90 + (pos % 4) * 18);
        const cy = isRem ? 96 : (22 + Math.floor(gIdx / 4) * 34 + Math.floor(pos / 4) * 14);
        dots += `<circle cx="${cx}" cy="${cy}" r="6" fill="${isRem ? '#f2b880' : '#7ac097'}" stroke="#2f654e" stroke-width="1.5"/>`;
      }
      body = `
        <div class="small"><strong>把 ${total} 个物品每 ${group} 个分一组：</strong>绿色是刚好分满的完整组，橙色是盘外剩下的（不够再凑 ${group} 个）。</div>
        <svg class="lab-svg" viewBox="0 0 380 116" role="img" aria-label="有余数除法分组图">${dots}</svg>
        <div class="small muted">数一数：装满了几组？橙色多出几个（一定比 ${group} 小）？</div>
      `;
    } else if (lab.type === 'fraction') {
      const n1 = Number(lab.num1) || 1, d1 = Number(lab.den1) || 2;
      const n2 = Number(lab.num2) || 1, d2 = Number(lab.den2) || 4;
      const common = Boolean(st.commonDen);
      const lcd = Math.max(d1, d2);
      const showD1 = common ? lcd : d1;
      const showN1 = common ? Math.round((n1 / d1) * lcd) : n1;
      body = `
        <div class="lab-controls">
          <strong>双圆分数对比：${n1}/${d1} 与 ${n2}/${d2}</strong>
          ${d1 !== d2 ? `<button type="button" class="cbtn cbtn-soft" data-inline-lab-common="${esc(qKey)}">${common ? '↺ 还原原切法' : `✂️ 切成相同 ${lcd} 等份（通分）`}</button>` : ''}
        </div>
        <svg class="lab-svg" viewBox="0 0 280 120" style="max-width:280px" role="img" aria-label="双圆分数对比图">
          ${renderPieSVG(showN1, showD1, 68, 56, 44)}
          <text x="68" y="114" text-anchor="middle" font-size="13" font-weight="700" fill="#1f4d3a">${showN1}/${showD1}</text>
          <text x="140" y="62" text-anchor="middle" font-size="18" font-weight="700" fill="#2f654e">+</text>
          ${renderPieSVG(n2, d2, 212, 56, 44)}
          <text x="212" y="114" text-anchor="middle" font-size="13" font-weight="700" fill="#1f4d3a">${n2}/${d2}</text>
        </svg>
        <div class="small muted">每块切得一样大（分母相同）之后，只要把涂色块数直接相加就行！</div>
      `;
    } else if (lab.type === 'area') {
      const w = Math.max(2, Math.min(8, Number(lab.w) || 5));
      const h = Math.max(2, Math.min(6, Number(lab.h) || 3));
      const cell = 28;
      const svgW = w * cell + 28, svgH = h * cell + 28;
      let cells = '';
      for (let r = 0; r < h; r++) {
        for (let c = 0; c < w; c++) {
          cells += `<rect x="${14 + c * cell}" y="${14 + r * cell}" width="${cell}" height="${cell}" fill="#dff2e4" stroke="#8cb89b" stroke-width="1"/>`;
        }
      }
      body = `
        <div class="small"><strong>长 ${w}、宽 ${h} 示意图：</strong>橙线是外圈周长，绿格子是里面面积。</div>
        <svg class="lab-svg" viewBox="0 0 ${svgW} ${svgH}" style="max-width:${svgW}px" role="img" aria-label="周长面积图">
          ${cells}
          <rect x="14" y="14" width="${w * cell}" height="${h * cell}" fill="none" stroke="#b4532a" stroke-width="4" rx="2"/>
        </svg>
      `;
    } else if (lab.type === 'number_line') {
      body = `
        <div class="small"><strong>数轴演示：</strong>红点是起点 ${esc(lab.start)}，沿虚线箭头移动 ${esc(lab.step)} 格，看看绿点停在哪里！</div>
        ${renderNumberLineSVG(lab.start, lab.step)}
      `;
    } else if (lab.type === 'segment_bar') {
      const a = Math.max(1, Number(lab.a) || 40), b = Math.max(1, Number(lab.b) || 18);
      const maxV = Math.max(a, b, 1);
      const wA = Math.round((a / maxV) * 280), wB = Math.round((b / maxV) * 280);
      body = `
        <div class="small"><strong>应用题线段图：</strong>把文字变成两条横条，数量关系一眼看清！</div>
        <svg class="lab-svg" viewBox="0 0 370 86" role="img" aria-label="应用题线段图">
          <text x="6" y="26" font-size="12" fill="#4a5e53">${esc(lab.label_a || '总数')}</text>
          <rect x="74" y="12" width="${wA}" height="22" rx="6" fill="#d9efe2" stroke="#2f654e" stroke-width="1.8"/>
          <text x="${74 + wA / 2}" y="27" text-anchor="middle" font-size="12" font-weight="700" fill="#1f4d3a">${a}</text>
          <text x="6" y="64" font-size="12" fill="#4a5e53">${esc(lab.label_b || '变化')}</text>
          <rect x="74" y="50" width="${wB}" height="22" rx="6" fill="#fbe6b2" stroke="#b4532a" stroke-width="1.8"/>
          <text x="${74 + wB / 2}" y="65" text-anchor="middle" font-size="12" font-weight="700" fill="#744d0c">${b}</text>
        </svg>
      `;
    }

    if (!body) return '';
    return `
      <details class="q-lab-fold" data-inline-lab-details="${esc(qKey)}" ${st.open ? 'open' : ''}>
        <summary class="small">🧪 打开本题动手小实验（用本题数字演示）</summary>
        <div class="lab-stage" style="margin-top:8px">${body}</div>
      </details>
    `;
  }

  function renderMoodCard() {
    const mot = S.data?.motivation || {};
    const sig = mot.checkin || mot.today_signals || {};
    const older = mot.age_tier === 'older';
    const checked = Boolean(sig.mood_label) && !S.editingMood;
    const moods = mot.mood_options || [
      { value: 'ready', label: '😊 精力不错' },
      { value: 'calm', label: '🌤 平平淡淡' },
      { value: 'tired', label: '🌙 有点累' },
      { value: 'stuck', label: '🧩 有点卡壳' },
    ];
    const isTired = sig.mood === 'tired' || sig.mood === 'stuck';

    const pauseHTML = S.pauseLeft > 0
      ? `<div class="pause-banner" id="pauseBannerText">${esc(formatPause(S.pauseLeft))}</div>`
      : '';

    const helpHTML = S.showHelpBox ? `
      <form class="helper-form" data-help-form style="margin-top:10px;margin-bottom:0">
        <input type="text" id="helpNoteInput" value="${esc(S.helpDraft)}" placeholder="哪一题卡住了？写一句话告诉家长…" maxlength="120">
        <button type="submit" class="cbtn cbtn-primary">发给家长搭把手</button>
      </form>
    ` : '';

    const quickBar = `
      <div class="mood-done-acts" style="margin-top:8px">
        <button type="button" class="cbtn cbtn-soft" data-start-pause>⏸ 歇 3 分钟</button>
        <button type="button" class="cbtn cbtn-soft" data-toggle-help>✋ 请家长搭把手</button>
        ${checked ? '<button type="button" class="cbtn cbtn-soft" data-edit-mood>换一下状态</button>' : ''}
        ${isTired ? `<button type="button" class="cbtn cbtn-soft" data-toggle-light>${S.lightMode ? '✓ 已开启今晚轻量模式（先做第1步）' : '🌙 切到今晚轻量模式（先只做第1步）'}</button>` : ''}
      </div>
    `;

    return `
      <section class="camp-card" id="camp-mood-strip">
        <div id="camp-step-ask" ${checked ? 'hidden' : ''}>
          <h2 class="camp-h2">${older ? '开始前，今天状态怎么样？' : '今天开始前，感觉怎么样？'}</h2>
          <p class="small muted" style="margin:0">${esc(mot.welcome_cue || '没有对错，轻轻点一下，小营地会跟着你的节奏来。')}</p>
          <div class="mood-grid">
            ${moods.map((m) => `<button type="button" class="cbtn" data-mood="${esc(m.value)}">${esc(m.label)}</button>`).join('')}
          </div>
          ${quickBar}
        </div>
        <div id="camp-step-done" class="mood-done" ${checked ? '' : 'hidden'}>
          <div style="flex:1 1 240px">
            <div class="small"><strong>今天状态：${esc(sig.mood_label || '')}</strong> · ${esc(sig.mood_reply || mot.welcome_cue || '一步一步来，节奏由你掌控。')}</div>
            ${quickBar}
          </div>
        </div>
        ${pauseHTML}
        ${helpHTML}
      </section>
    `;
  }

  function renderQuestionBox(ps, q, older) {
    const key = ps.id + ':' + q.id;
    const draft = S.drafts[key] !== undefined ? S.drafts[key] : (q.answer || '');
    const reflDraft = S.reflections[key] !== undefined ? S.reflections[key] : (q.reflection || '');
    const coach = S.coachReplies[key];
    const moreHints = (q.revealed_hints || []).length < (q.hints_total || 0);
    const retryNudge = (!q.done && q.last_feedback) ? q.last_feedback : '';
    const coachBusy = Boolean(S.coachBusy[key]);
    const submitBusy = Boolean(S.submitBusy[key]);
    const isMath = q.answer_type === 'math' || q.answer_type === 'remainder' || ps.subject === '数学';
    const asrReady = Boolean(S.data?.asr?.configured);
    const isRec = S.voiceKey === key;
    const isVoiceBusy = S.voiceBusyKey === key;

    let doneBadge = '';
    if (q.done) {
      doneBadge = q.verified === 'auto_correct'
        ? '<span class="pill">✓ 验算通过</span>'
        : '<span class="pill is-soft">✓ 已提交 · 待共读核对</span>';
    }

    const audioBar = q.audio_text ? `
      <div class="q-acts" data-audio-bar>
        <button type="button" class="cbtn cbtn-soft" data-speak="${esc(q.audio_text)}">🔊 听发音</button>
        <button type="button" class="cbtn cbtn-soft" data-speak="${esc(q.audio_text)}" data-slow="1">🐢 慢速听写</button>
      </div>
    ` : '';

    const mathPad = (!q.done && isMath) ? `
      <div class="math-pad" aria-label="快捷数学符号">
        ${['+', '-', '×', '÷', '=', '/', '(', ')', '余'].map((sym) => `<button type="button" class="math-key" data-insert-sym="${esc(sym)}" data-target-key="${esc(key)}">${esc(sym)}</button>`).join('')}
      </div>
    ` : '';

    return `
      <div class="q-box${q.done ? ' is-done' : ''}" data-q-id="${esc(q.id)}">
        <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
          <span class="pill">${esc(q.role_label)}</span>
          ${doneBadge}
        </div>
        <p class="q-prompt">${esc(q.prompt)}</p>
        ${audioBar}
        ${renderInlineLab(q.lab_spec, key)}
        ${retryNudge ? `<div class="q-retry-nudge" role="status">💡 ${esc(retryNudge)}</div>` : ''}
        ${(q.revealed_hints || []).map((h, i) => `<div class="q-hint">💡 提示 ${i + 1}：${esc(h)}</div>`).join('')}
        ${coach ? `<div class="q-coach" data-coach-box><strong>${older ? '思路回应：' : '🌱 小伙伴回应：'}</strong>${esc(coach.nudge)}<br><strong>想一想：</strong>${esc(coach.question)}</div>` : ''}
        ${q.done ? `
          <div class="small muted">我的回答：${esc(q.answer)}</div>
          ${q.reflection ? `<div class="small muted">我的小发现：${esc(q.reflection)}</div>` : ''}
        ` : `
          <textarea rows="2" class="q-input" data-q-input="${esc(key)}" placeholder="${older ? '写下你的解题步骤或答案…' : '写下你的想法或答案，也可以语音说出来…'}">${esc(draft)}</textarea>
          ${mathPad}
          <details class="q-refl-fold">
            <summary class="small muted">（可选）记一句我的思路发现</summary>
            <input type="text" class="q-input" data-q-refl="${esc(key)}" value="${esc(reflDraft)}" placeholder="哪一步让你突然想通了？" style="margin-top:6px;min-height:36px;font-size:13px">
          </details>
          <div class="q-acts">
            <button type="button" class="cbtn cbtn-primary" data-q-submit="${esc(ps.id)}" data-item-id="${esc(q.id)}" ${submitBusy ? 'disabled' : ''}>${submitBusy ? '检查中…' : '✓ 提交这步'}</button>
            ${asrReady ? `<button type="button" class="cbtn${isRec ? ' is-rec' : ''}" data-q-voice="${esc(key)}" data-q-lang="${ps.subject === '英语' ? 'en' : 'zh'}" ${isVoiceBusy ? 'disabled' : ''}>${isVoiceBusy ? '转文字中…' : (isRec ? '⏹ 说完了' : '🎙️ 语音说思路')}</button>` : ''}
            <button type="button" class="cbtn" data-q-coach="${esc(ps.id)}" data-item-id="${esc(q.id)}" ${coachBusy ? 'disabled' : ''}>${coachBusy ? '思考中…' : '💬 聊聊我的思路'}</button>
            ${moreHints ? `<button type="button" class="cbtn" data-q-hint="${esc(ps.id)}" data-item-id="${esc(q.id)}">💡 给我一小步提示</button>` : ''}
          </div>
        `}
      </div>
    `;
  }

  function renderPracticeTab() {
    const psets = S.data?.practices || [];
    const mot = S.data?.motivation || {};
    const sig = mot.checkin || mot.today_signals || {};
    const isTired = sig.mood === 'tired' || sig.mood === 'stuck';
    const older = mot.age_tier === 'older';
    const wantFocus = Boolean(mot.focus_first_mode) || S.lightMode || isTired;
    const focusMode = S.focusOverride !== null ? S.focusOverride : (wantFocus && !S.showAllQuestions);
    const autoPicks = mot.autonomy_suggestions || ['自由阅读', '画画与手工', '科普小实验', '户外运动'];
    const pickedAuto = sig.autonomy_explore || '';

    const activeSets = psets.filter((p) => p.status !== 'completed');
    let selectedSet = null;
    if (focusMode && psets.length) {
      selectedSet = psets.find((p) => p.id === S.activeSetId) || activeSets[0] || psets[0];
    }

    const orderPicker = (focusMode && activeSets.length > 1) ? `
      <div class="camp-card" style="padding:12px 14px">
        <div class="small muted" style="margin-bottom:6px">今天想先做哪一组？（你来决定顺序）</div>
        <div class="chip-row" style="margin:0">
          ${activeSets.map((p) => `<button type="button" class="chip${selectedSet && p.id === selectedSet.id ? ' is-active' : ''}" data-pick-focus-set="${esc(p.id)}">${esc(p.subject)} · ${esc(p.title.slice(0, 14))}</button>`).join('')}
        </div>
      </div>
    ` : '';

    const setsToRender = (focusMode && selectedSet) ? [selectedSet] : psets;

    const psetsHTML = setsToRender.length ? setsToRender.map((ps) => {
      const items = ps.items || [];
      let visibleItems = items;
      let focusNote = '';
      if (focusMode && ps.status !== 'completed' && items.length > 1) {
        const nextIdx = items.findIndex((q) => !q.done);
        const targetIdx = nextIdx >= 0 ? nextIdx : 0;
        visibleItems = S.lightMode ? [items[0]] : [items[targetIdx]];
        const dots = items.map((q, idx) => (q.done ? '●' : (idx === targetIdx ? '◉' : '○'))).join(' ');
        focusNote = `
          <div class="focus-bar">
            <span class="small"><strong>单题聚焦模式</strong> · 第 ${targetIdx + 1} / ${items.length} 步 &nbsp; ${dots}${S.lightMode ? '（轻量模式：今天只看第 1 步热身即可）' : ''}</span>
            <button type="button" class="cbtn cbtn-soft" data-toggle-show-all>展开全部题目</button>
          </div>
        `;
      } else if (items.length > 1 && ps.status !== 'completed') {
        focusNote = `
          <div class="focus-bar">
            <span class="small muted">当前已展开全部 ${items.length} 步</span>
            <button type="button" class="cbtn cbtn-soft" data-toggle-show-all>切换单题聚焦</button>
          </div>
        `;
      }

      let statusBanner = '';
      if (ps.status === 'completed') {
        statusBanner = `<p class="small" style="color:var(--accent);font-weight:600;margin:0">${older ? '✓ 这组巩固练习已全部通过，已记入成长墙。' : '🎉 这组巩固小步全部验证通过！已经点亮你的成长墙！'}</p>`;
      } else if (ps.status === 'submitted') {
        statusBanner = '<p class="small" style="color:var(--accent);font-weight:600;margin:0">✓ 已认真提交全部作答，等待和家长一起快速复盘核对。</p>';
      } else {
        statusBanner = `<p class="small muted" style="margin:0">${esc(mot.help_prompt || '先从热身小步开始，卡住随时点提示或暂停。')}</p>`;
      }

      return `
        <section class="camp-card pset-card" data-practice-set="${esc(ps.id)}">
          <h2 class="camp-h2">
            ${older ? '' : '✨ '}${esc(ps.title)}
            <span class="pill">${esc(ps.subject)}</span>
            <span class="pill">${ps.done_count} / ${ps.total_count} 步</span>
          </h2>
          ${statusBanner}
          ${focusNote}
          ${visibleItems.map((q) => renderQuestionBox(ps, q, older)).join('')}
        </section>
      `;
    }).join('') : `
      <section class="camp-card camp-center">
        <p style="margin:0">今天还没有新派来的巩固题，去「学习小伙伴」拆拆难点，或者挑一件自己想探索的小事吧。</p>
      </section>
    `;

    const moreSetsBar = (focusMode && psets.length > 1) ? `
      <div style="text-align:center">
        <button type="button" class="cbtn cbtn-soft" data-toggle-show-all>查看全部 ${psets.length} 组练习</button>
      </div>
    ` : '';

    return `
      ${renderMoodCard()}
      ${orderPicker}
      ${psetsHTML}
      ${moreSetsBar}
      <section class="camp-card" id="study-autonomy">
        <h2 class="camp-h2">${older ? '🌟 今日自主探索安排' : '🌟 今天我自己想探索的小事'}</h2>
        ${pickedAuto && !S.editingAutonomy ? `
          <div class="mood-done">
            <span class="small" style="color:var(--accent);font-weight:600">✓ 今日自主探索：${esc(pickedAuto)}（已同步点亮成长墙）</span>
            <button type="button" class="cbtn cbtn-soft" data-edit-autonomy>换一个</button>
          </div>
        ` : `
          <div class="chip-row">${autoPicks.map((x) => `<button type="button" class="chip" data-autonomy="${esc(x)}">${esc(x)}</button>`).join('')}</div>
          <form class="helper-form" data-autonomy-form style="margin:0">
            <input type="text" id="autonomyCustomInput" value="${esc(S.autonomyDraft)}" maxlength="40" placeholder="也可以自己写一件想探索的小事…">
            <button type="submit" class="cbtn">定好这个</button>
          </form>
        `}
      </section>
      <p class="small muted" style="text-align:center;margin:0">${esc(mot.growth_note || '')}</p>
    `;
  }

  function renderVisualMicroLab() {
    const older = S.data?.motivation?.age_tier === 'older';
    const L = S.lab;
    let stage = '';
    if (L.active === 'borrow') {
      const bundles = L.unbundled ? 3 : 4;
      const singles = L.unbundled ? 12 : 2;
      let svgBundles = '';
      for (let i = 0; i < bundles; i++) {
        svgBundles += `<g transform="translate(${14 + i * 52},14)"><rect width="42" height="58" rx="8" fill="#d9efe2" stroke="#2f654e" stroke-width="2"/><text x="21" y="34" text-anchor="middle" font-size="13" font-weight="700" fill="#1f4d3a">10</text></g>`;
      }
      let svgSingles = '';
      for (let j = 0; j < singles; j++) {
        const col = j % 6, row = Math.floor(j / 6);
        svgSingles += `<rect x="${232 + col * 24}" y="${16 + row * 32}" width="16" height="24" rx="4" fill="${j >= 2 ? '#fbe6b2' : '#e6f2eb'}" stroke="#2f654e" stroke-width="1.5"/>`;
      }
      stage = `
        <div class="lab-controls">
          <strong>42 支铅笔怎么减 15？</strong>
          <button type="button" class="cbtn cbtn-primary" data-lab-toggle-borrow>${L.unbundled ? '↺ 合回 4 捆十 + 2 散支' : '✂️ 拆开 1 捆十变成 10 支散铅笔'}</button>
        </div>
        <svg class="lab-svg" viewBox="0 0 390 88" role="img" aria-label="退位减法拆捆示意图">${svgBundles}${svgSingles}</svg>
        <div class="small">${L.unbundled
          ? '拆开 1 捆后，十位剩下 <strong>3 捆（30）</strong>，散铅笔变成 <strong>12 支</strong>！现在拿走 1 捆和 5 支，先口算看看还剩几捆几支？'
          : '现在有 <strong>4 捆十（40）</strong>和 <strong>2 支散铅笔</strong>。2 支不够拿走 5 支，点上面按钮拆开 1 捆观察变化。'}</div>
      `;
    } else if (L.active === 'fraction') {
      const den = L.fracDen, num = Math.min(den, L.fracNum);
      stage = `
        <div class="lab-controls">
          <span>切几等份：</span>
          ${[2, 4, 8].map((d) => `<button type="button" class="chip${den === d ? ' is-active' : ''}" data-lab-den="${d}">${d} 份</button>`).join('')}
          <span>选几块：</span>
          <button type="button" class="chip" data-lab-num="-1">－</button>
          <strong>${num}/${den}</strong>
          <button type="button" class="chip" data-lab-num="1">＋</button>
        </div>
        <svg class="lab-svg" viewBox="0 0 140 124" style="max-width:140px" role="img" aria-label="分数等值切块图">${renderPieSVG(num, den, 70, 62, 50)}</svg>
        <div class="small">涂色部分占整体的 <strong>${num} / ${den}</strong>。切换 2 份 / 4 份 / 8 份，观察等值分数面积大小完全一致。</div>
      `;
    } else if (L.active === 'number_line') {
      stage = `
        <div class="lab-controls">
          <span>起点 ${L.nlStart}</span>
          <button type="button" class="chip" data-lab-nls="-1">－</button>
          <button type="button" class="chip" data-lab-nls="1">＋</button>
          <span>移动 ${L.nlStep >= 0 ? '+' + L.nlStep : L.nlStep}</span>
          <button type="button" class="chip" data-lab-nlstep="-1">－</button>
          <button type="button" class="chip" data-lab-nlstep="1">＋</button>
        </div>
        ${renderNumberLineSVG(L.nlStart, L.nlStep)}
        <div class="small">从 <strong>${L.nlStart}</strong> 移动 <strong>${L.nlStep >= 0 ? '+' + L.nlStep : L.nlStep}</strong> 格，停在 <strong>${L.nlStart + L.nlStep}</strong>（向右是加，向左是减）。</div>
      `;
    } else {
      const w = L.rectW, h = L.rectH;
      const cell = 30;
      const svgW = w * cell + 28, svgH = h * cell + 28;
      let cells = '';
      for (let r = 0; r < h; r++) {
        for (let c = 0; c < w; c++) {
          cells += `<rect x="${14 + c * cell}" y="${14 + r * cell}" width="${cell}" height="${cell}" fill="#dff2e4" stroke="#8cb89b" stroke-width="1"/>`;
        }
      }
      const peri = 2 * (w + h), area = w * h;
      stage = `
        <div class="lab-controls">
          <span>长 ${w} 米</span>
          <button type="button" class="chip" data-lab-rw="-1">－</button>
          <button type="button" class="chip" data-lab-rw="1">＋</button>
          <span>宽 ${h} 米</span>
          <button type="button" class="chip" data-lab-rh="-1">－</button>
          <button type="button" class="chip" data-lab-rh="1">＋</button>
        </div>
        <svg class="lab-svg" viewBox="0 0 ${svgW} ${svgH}" style="max-width:${svgW}px" role="img" aria-label="周长和面积示意图">
          ${cells}
          <rect x="14" y="14" width="${w * cell}" height="${h * cell}" fill="none" stroke="#b4532a" stroke-width="4" rx="2"/>
        </svg>
        <div class="small">
          <span style="color:#b4532a;font-weight:700">外圈边界长度（周长）= ${peri} 米</span> ·
          <span style="color:#2f654e;font-weight:700">内部覆盖格数（面积）= ${area} 平方米</span>
        </div>
      `;
    }

    return `
      <section class="camp-card" data-visual-lab>
        <h2 class="camp-h2">🧪 ${older ? '可视化数学小实验' : '动手小实验室（亲眼看见原理）'}</h2>
        <div class="lab-tabs">
          ${older ? '' : `<button type="button" class="chip${L.active === 'borrow' ? ' is-active' : ''}" data-lab-tab="borrow">退位减法拆捆</button>`}
          <button type="button" class="chip${L.active === 'fraction' ? ' is-active' : ''}" data-lab-tab="fraction">分数等值演示</button>
          <button type="button" class="chip${L.active === 'area' ? ' is-active' : ''}" data-lab-tab="area">周长 vs 面积</button>
          <button type="button" class="chip${L.active === 'number_line' ? ' is-active' : ''}" data-lab-tab="number_line">正负数轴</button>
        </div>
        <div class="lab-stage">${stage}</div>
      </section>
    `;
  }

  function renderHelperTab() {
    const older = S.data?.motivation?.age_tier === 'older';
    if (older && S.lab.active === 'borrow') S.lab.active = 'fraction';
    const r = S.helperReply;
    let resHTML = '';
    if (r) {
      const c = r.card || {};
      if (r.intent === 'english_word') {
        const ph = (c.phonics || []).map((p) => `<span class="pill is-soft">${esc(p.chunk)} ${esc(p.sound)}</span>`).join(' ');
        resHTML = `
          <div class="helper-box" id="child-helper-result">
            <div>${esc(r.reply)}</div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <strong style="font-size:18px">${esc(c.word)}</strong>
              ${c.ipa ? `<span class="small muted">${esc(c.ipa)}</span>` : ''}
              ${c.meaning ? `<span class="small muted">${esc(c.meaning)}</span>` : ''}
              <span class="syl-pill">${esc(c.syllables)}</span>
            </div>
            ${ph ? `<div style="display:flex;gap:6px;flex-wrap:wrap">${ph}</div>` : ''}
            <div class="q-acts">
              <button type="button" class="cbtn" data-speak="${esc(c.word)}">🔊 听发音</button>
              <button type="button" class="cbtn" data-speak="${esc(c.word)}" data-slow="1">🐢 慢速听</button>
            </div>
            <div class="small">💡 ${esc(c.memory_tip)}</div>
            <div class="small muted">例句：${esc(c.sentence)}</div>
          </div>
        `;
      } else {
        resHTML = `
          <div class="helper-box" id="child-helper-result">
            <div>${esc(r.reply)}</div>
            <div class="small"><strong>核心思路：</strong>${esc(c.life_analogy)}</div>
            <div class="small"><strong>先试一小步：</strong>${esc(c.micro_step)}</div>
          </div>
        `;
      }
    }

    return `
      <section class="camp-card" id="study-helper">
        <h2 class="camp-h2">✦ ${older ? '学科拆解助手' : '学习小伙伴帮帮忙'}</h2>
        <p class="small muted" style="margin-top:0">记不住英语单词、语文易错字词/古诗，或数学概念卡住？写下来拆成小步！</p>
        <form class="helper-form" data-helper-form>
          <input type="text" id="child-helper-input" value="${esc(S.helperInput)}" maxlength="120" placeholder="输入英语单词、语文易错字/阅读，或数学概念…">
          <button type="submit" class="cbtn cbtn-primary" id="child-helper-btn" ${S.helperBusy ? 'disabled' : ''}>${S.helperBusy ? '拆解中…' : '帮我拆小步'}</button>
        </form>
        <div class="chip-row">
          <button type="button" class="chip" data-helper-quick="library">拆单词 library</button>
          <button type="button" class="chip" data-helper-quick="形近字怎么分">语文形近字辨析</button>
          <button type="button" class="chip" data-helper-quick="阅读理解怎么做">阅读理解三步法</button>
          <button type="button" class="chip" data-helper-quick="${older ? '异分母分数通分' : '退位减法'}">${older ? '分数通分' : '退位减法'}</button>
        </div>
        ${resHTML}
      </section>
      ${renderVisualMicroLab()}
    `;
  }

  function renderWallTab() {
    const mot = S.data?.motivation || {};
    const wins = mot.victories || [];
    const older = mot.age_tier === 'older';
    return `
      <section class="camp-card" id="camp-growth">
        <h2 class="camp-h2">🌱 ${older ? '我的攻克记录与成长档案' : '我攻克过的卡点与成长脚印'}</h2>
        <p class="small muted" style="margin-top:0">${older ? '记录每一次真正理顺卡点和自主探索的足迹，不排名、不打分。' : '每一次从卡壳到想通，都是扎扎实实的进步脚印。'}</p>
        ${wins.length ? wins.map((v) => `
          <article class="victory-item">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              <span class="pill">${esc(v.badge_label || v.badge || '成长脚印')}</span>
              <strong>${esc(v.title)}</strong>
              <span class="small muted">${esc(v.day)}</span>
            </div>
            <p class="small muted" style="margin:4px 0 0">${esc(v.encouragement || v.message || '')}</p>
          </article>
        `).join('') : '<p class="small muted">完成 1 组巩固小练习或定下今日自主探索，这里就会亮起你的第一个成长脚印！</p>'}
      </section>
    `;
  }

  function render() {
    if (S.unauth || !S.data) return;
    const root = $('campRoot');
    if (S.tab === 'helper') root.innerHTML = renderHelperTab();
    else if (S.tab === 'wall') root.innerHTML = renderWallTab();
    else root.innerHTML = renderPracticeTab();
  }

  async function askHelper(text) {
    if (S.helperBusy) return;
    const domInp = $('child-helper-input');
    const raw = text !== undefined ? text : (domInp ? domInp.value : S.helperInput);
    const q = String(raw || '').trim();
    if (!q) {
      toast('先写一个英语单词、语文易错字或数学概念吧');
      return;
    }
    S.helperInput = q;
    S.helperBusy = true;
    render();
    try {
      S.helperReply = await apiPost('/child/api/helper', { text: q });
    } catch (e) {
      toast(e.message);
    } finally {
      S.helperBusy = false;
      render();
    }
  }

  document.addEventListener('click', async (ev) => {
    const t = ev.target.closest('button');
    if (!t) return;

    if (t.dataset.retryBoot !== undefined) {
      await withButtonBusy(t, '加载中…', async () => { await boot(); });
      return;
    }
    if (t.dataset.tab) {
      S.tab = t.dataset.tab;
      renderTabs();
      render();
      return;
    }
    if (t.dataset.mood) {
      const moodVal = t.dataset.mood;
      await withButtonBusy(t, '记录中…', async () => {
        try {
          S.data = await apiPost('/child/api/event', { kind: 'mood', mood: moodVal, request_key: 'mood-' + Date.now() });
          S.editingMood = false;
          if (moodVal === 'tired' || moodVal === 'stuck') {
            S.showAllQuestions = false;
            S.focusOverride = true;
          }
          renderTabs();
          render();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.editMood !== undefined) { S.editingMood = true; render(); return; }
    if (t.dataset.toggleLight !== undefined) {
      S.lightMode = !S.lightMode;
      S.showAllQuestions = false;
      S.focusOverride = S.lightMode ? true : null;
      render();
      toast(S.lightMode ? '已切到轻量模式：先做第 1 步热身就好' : '已恢复常规节奏');
      return;
    }
    if (t.dataset.toggleShowAll !== undefined) {
      const mot = S.data?.motivation || {};
      const sig = mot.checkin || mot.today_signals || {};
      const autoFocus = Boolean(mot.focus_first_mode) || S.lightMode || sig.mood === 'tired' || sig.mood === 'stuck';
      const curFocus = S.focusOverride !== null ? S.focusOverride : (autoFocus && !S.showAllQuestions);
      S.focusOverride = !curFocus;
      S.showAllQuestions = !S.focusOverride;
      render();
      return;
    }
    if (t.dataset.pickFocusSet) {
      S.activeSetId = t.dataset.pickFocusSet;
      render();
      apiPost('/child/api/event', { kind: 'focus_order', item_id: S.activeSetId, request_key: 'focus-' + Date.now() })
        .catch(() => { toast('已切换当前练习顺序'); });
      return;
    }
    if (t.dataset.startPause !== undefined) {
      try {
        S.data = await apiPost('/child/api/event', { kind: 'pause', text: '歇 3 分钟', request_key: 'pause-' + Date.now() });
      } catch {
        toast('已开始 3 分钟本地放松倒计时');
      }
      S.pauseLeft = 180;
      clearInterval(S.pauseTimer);
      render();
      S.pauseTimer = setInterval(() => {
        S.pauseLeft = Math.max(0, S.pauseLeft - 1);
        const banner = $('pauseBannerText');
        if (S.pauseLeft === 0) {
          clearInterval(S.pauseTimer);
          S.pauseTimer = null;
          if (banner) banner.remove();
        } else if (banner) {
          banner.textContent = formatPause(S.pauseLeft);
        }
      }, 1000);
      return;
    }
    if (t.dataset.toggleHelp !== undefined) { S.showHelpBox = !S.showHelpBox; render(); return; }
    if (t.dataset.editAutonomy !== undefined) { S.editingAutonomy = true; render(); return; }
    if (t.dataset.autonomy) {
      const pick = t.dataset.autonomy;
      await withButtonBusy(t, '记录中…', async () => {
        try {
          S.data = await apiPost('/child/api/event', { kind: 'autonomy_explore', text: pick, request_key: 'auto-' + Date.now() });
          S.editingAutonomy = false;
          toast('已记下今天的自主探索，成长墙也亮起来了！');
          renderTabs();
          render();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.insertSym && t.dataset.targetKey) {
      const k = t.dataset.targetKey;
      const sym = t.dataset.insertSym;
      const inp = document.querySelector(`[data-q-input="${cssEsc(k)}"]`);
      const cur = inp ? inp.value : (S.drafts[k] || '');
      S.drafts[k] = cur + sym;
      saveDrafts(S.drafts);
      if (inp) { inp.value = S.drafts[k]; inp.focus(); }
      return;
    }
    if (t.dataset.qVoice) {
      await toggleChildVoice(t.dataset.qVoice, t.dataset.qLang || 'zh');
      return;
    }
    if (t.dataset.inlineLabToggle) {
      const k = t.dataset.inlineLabToggle;
      const prev = S.inlineLabs[k] || {};
      S.inlineLabs[k] = Object.assign({}, prev, { unbundled: !prev.unbundled, open: true });
      render();
      return;
    }
    if (t.dataset.inlineLabCommon) {
      const k = t.dataset.inlineLabCommon;
      const prev = S.inlineLabs[k] || {};
      S.inlineLabs[k] = Object.assign({}, prev, { commonDen: !prev.commonDen, open: true });
      render();
      return;
    }
    if (t.dataset.qHint) {
      const psid = t.dataset.qHint, iid = t.dataset.itemId;
      await withButtonBusy(t, '展开提示…', async () => {
        try {
          S.data = await apiPost('/child/api/practice/hint', { practice_set_id: psid, item_id: iid });
          render();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.qCoach) {
      const key = t.dataset.qCoach + ':' + t.dataset.itemId;
      if (S.coachBusy[key]) return;
      const liveInp = document.querySelector(`[data-q-input="${cssEsc(key)}"]`);
      const liveVal = liveInp ? liveInp.value : (S.drafts[key] || '');
      S.drafts[key] = liveVal;
      saveDrafts(S.drafts);
      const thought = liveVal.trim() || '我还在想第一步该怎么做';
      S.coachBusy[key] = true;
      render();
      try {
        S.coachReplies[key] = await apiPost('/child/api/practice/coach', {
          practice_set_id: t.dataset.qCoach, item_id: t.dataset.itemId, thought,
        });
      } catch (e) {
        toast(e.message);
      } finally {
        S.coachBusy[key] = false;
        render();
      }
      return;
    }
    if (t.dataset.qSubmit) {
      const key = t.dataset.qSubmit + ':' + t.dataset.itemId;
      if (S.submitBusy[key]) return;
      const liveInp = document.querySelector(`[data-q-input="${cssEsc(key)}"]`);
      const liveRefl = document.querySelector(`[data-q-refl="${cssEsc(key)}"]`);
      const ans = String(liveInp ? liveInp.value : (S.drafts[key] || '')).trim();
      const refl = String(liveRefl ? liveRefl.value : (S.reflections[key] || '')).trim();
      S.drafts[key] = ans;
      S.reflections[key] = refl;
      saveDrafts(S.drafts);
      if (!ans) { toast('先写下你的想法或答案再提交'); return; }
      S.submitBusy[key] = true;
      render();
      try {
        const res = await apiPost('/child/api/practice/submit', { practice_set_id: t.dataset.qSubmit, item_id: t.dataset.itemId, answer: ans, reflection: refl });
        S.data = res;
        if (res.verified_correct === false) {
          toast(res.feedback || '这一步结果还差一点点，看看提示再改一次试试！');
        } else {
          delete S.drafts[key];
          saveDrafts(S.drafts);
          if (res.just_completed_set) toast('🎉 这组巩固练习全部验证通过，已点亮成长墙！');
          else if (res.submitted_for_parent) toast('✓ 已全部认真提交，等和家长一起快速复盘核对！');
          else toast(res.feedback || '✓ 这一步完成，继续下一小步！');
        }
        renderTabs();
      } catch (e) {
        toast(e.message);
      } finally {
        S.submitBusy[key] = false;
        render();
      }
      return;
    }
    if (t.dataset.labTab) { S.lab.active = t.dataset.labTab; render(); return; }
    if (t.dataset.labToggleBorrow !== undefined) { S.lab.unbundled = !S.lab.unbundled; render(); return; }
    if (t.dataset.labDen) {
      const nextDen = Number(t.dataset.labDen);
      const ratio = S.lab.fracNum / S.lab.fracDen;
      S.lab.fracDen = nextDen;
      S.lab.fracNum = Math.max(1, Math.min(nextDen, Math.round(ratio * nextDen)));
      render();
      return;
    }
    if (t.dataset.labNum) { S.lab.fracNum = Math.max(1, Math.min(S.lab.fracDen, S.lab.fracNum + Number(t.dataset.labNum))); render(); return; }
    if (t.dataset.labRw) { S.lab.rectW = Math.max(2, Math.min(5, S.lab.rectW + Number(t.dataset.labRw))); render(); return; }
    if (t.dataset.labRh) { S.lab.rectH = Math.max(2, Math.min(4, S.lab.rectH + Number(t.dataset.labRh))); render(); return; }
    if (t.dataset.labNls) { S.lab.nlStart = Math.max(-6, Math.min(6, S.lab.nlStart + Number(t.dataset.labNls))); render(); return; }
    if (t.dataset.labNlstep) { S.lab.nlStep = Math.max(-6, Math.min(6, S.lab.nlStep + Number(t.dataset.labNlstep))); render(); return; }
    if (t.dataset.helperQuick) { await askHelper(t.dataset.helperQuick); return; }
    if (t.dataset.speak) { speakWord(t.dataset.speak, t.dataset.slow === '1'); }
  });

  // Prevent Chinese IME Enter confirmation from prematurely submitting forms
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && (ev.isComposing || ev.keyCode === 229) && ev.target.matches('input[type="text"]')) {
      ev.preventDefault();
    }
  });

  document.addEventListener('toggle', (ev) => {
    const k = ev.target?.dataset?.inlineLabDetails;
    if (k) {
      S.inlineLabs[k] = Object.assign({}, S.inlineLabs[k] || {}, { open: ev.target.open });
    }
  }, true);

  document.addEventListener('input', (ev) => {
    if (ev.target.dataset.qInput) {
      S.drafts[ev.target.dataset.qInput] = ev.target.value;
      saveDrafts(S.drafts);
    }
    if (ev.target.dataset.qRefl) S.reflections[ev.target.dataset.qRefl] = ev.target.value;
    if (ev.target.id === 'child-helper-input') S.helperInput = ev.target.value;
    if (ev.target.id === 'helpNoteInput') S.helpDraft = ev.target.value;
    if (ev.target.id === 'autonomyCustomInput') S.autonomyDraft = ev.target.value;
  });

  document.addEventListener('submit', async (ev) => {
    if (ev.target.matches('[data-helper-form]')) {
      ev.preventDefault();
      await askHelper();
    } else if (ev.target.matches('[data-help-form]')) {
      ev.preventDefault();
      if (S.helpBusy) return;
      const liveVal = $('helpNoteInput')?.value ?? S.helpDraft;
      const val = String(liveVal || '').trim() || '这一题需要搭把手';
      const btn = ev.target.querySelector('button[type="submit"]');
      S.helpBusy = true;
      await withButtonBusy(btn, '发送中…', async () => {
        try {
          S.data = await apiPost('/child/api/event', { kind: 'help_request', text: val, request_key: 'help-' + Date.now() });
          S.showHelpBox = false;
          S.helpDraft = '';
          toast('已经发给家长来搭把手啦！');
          render();
        } catch (e) { toast(e.message); }
      });
      S.helpBusy = false;
    } else if (ev.target.matches('[data-autonomy-form]')) {
      ev.preventDefault();
      if (S.autonomyBusy) return;
      const liveVal = $('autonomyCustomInput')?.value ?? S.autonomyDraft;
      const val = String(liveVal || '').trim();
      if (!val) { toast('写一件今天想探索的小事吧'); return; }
      const btn = ev.target.querySelector('button[type="submit"]');
      S.autonomyBusy = true;
      await withButtonBusy(btn, '保存中…', async () => {
        try {
          S.data = await apiPost('/child/api/event', { kind: 'autonomy_explore', text: val, request_key: 'auto-' + Date.now() });
          S.editingAutonomy = false;
          S.autonomyDraft = '';
          toast('已记下今天的自主探索，成长墙也亮起来了！');
          renderTabs();
          render();
        } catch (e) { toast(e.message); }
      });
      S.autonomyBusy = false;
    }
  });

  window.addEventListener('error', () => {
    toast('小营地刚才晃了一下，再点一次或刷新就好啦');
  });
  window.addEventListener('unhandledrejection', () => {
    toast('刚才没保存成功，再试一次吧');
  });

  boot();
})();
