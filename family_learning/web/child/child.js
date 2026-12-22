(() => {
  'use strict';

  const S = {
    tab: 'practice',
    csrf: '',
    data: null,
    editingMood: false,
    pauseLeft: 0,
    pauseTimer: null,
    showHelpBox: false,
    helperInput: '',
    helperReply: null,
    helperBusy: false,
    drafts: {}, // { `${psetId}:${itemId}`: string }
    reflections: {}, // { `${psetId}:${itemId}`: string } (Mahara optional reflection)
    coachReplies: {}, // { `${psetId}:${itemId}`: {nudge, question} }
    lab: { active: 'borrow', unbundled: false, fracDen: 4, fracNum: 2, rectW: 4, rectH: 3 },
    unauth: false,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  let toastTimer = null;
  function toast(msg) {
    const el = $('campToast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
  }

  function speakWord(word, slow) {
    try {
      if (!window.speechSynthesis || !word) {
        toast('按音节拍手拼读两遍，记词超快！');
        return;
      }
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(String(word));
      u.lang = 'en-US';
      u.rate = slow ? 0.72 : 0.95;
      window.speechSynthesis.speak(u);
    } catch { toast('按音节拍手拼读两遍吧'); }
  }

  async function apiPost(url, body) {
    const r = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Child-CSRF': S.csrf },
      body: JSON.stringify(body || {}),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || '操作没成功，再试一次');
    return d;
  }

  async function boot() {
    const hash = location.hash || '';
    const m = hash.match(/invite=([A-Za-z0-9_-]+)/);
    if (m) {
      try {
        const res = await fetch('/child/api/redeem', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ invite: m[1] }),
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.error || '邀请链接无效');
        S.csrf = d.csrf || '';
        history.replaceState(null, '', '/child/');
      } catch (e) {
        S.unauth = true;
        $('campRoot').innerHTML = `<div class="camp-card camp-center"><p>${esc(e.message)}</p></div>`;
        return;
      }
    }
    await loadState();
  }

  async function loadState() {
    const r = await fetch('/child/api/state', { credentials: 'same-origin' });
    if (r.status === 401) {
      S.unauth = true;
      $('campTabs').hidden = true;
      $('campRoot').innerHTML = '<div class="camp-card camp-center"><h3>需要家长的专属链接</h3><p class="small">请家长在「营地与设置」里点一下生成专属链接，打开一次就会自动记住你啦。</p></div>';
      return;
    }
    const d = await r.json();
    S.data = d;
    if (d.csrf) S.csrf = d.csrf;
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

  function renderMoodCard() {
    const sig = S.data?.motivation?.today_signals || {};
    const checked = Boolean(sig.mood_label) && !S.editingMood;
    const moods = [
      ['ready', '😊 精力不错'],
      ['calm', '🌤 平平淡淡'],
      ['tired', '🌙 有点累'],
      ['stuck', '🧩 有点卡壳'],
    ];

    const pauseHTML = S.pauseLeft > 0
      ? `<div class="pause-banner">⏸ 放松倒计时 ${Math.floor(S.pauseLeft / 60)}:${String(S.pauseLeft % 60).padStart(2, '0')} · 喝口水、伸个懒腰，等会儿再回来！</div>`
      : '';

    const helpHTML = S.showHelpBox ? `
      <form class="helper-form" data-help-form style="margin-top:10px;margin-bottom:0">
        <input type="text" id="helpNoteInput" placeholder="哪一题卡住了？写一句话告诉家长…" maxlength="120">
        <button type="submit" class="cbtn cbtn-primary">发给家长搭把手</button>
      </form>
    ` : '';

    return `
      <section class="camp-card" id="camp-mood-strip">
        <div id="camp-step-ask" ${checked ? 'hidden' : ''}>
          <h2 class="camp-h2">今天开始前，感觉怎么样？</h2>
          <p class="small muted" style="margin:0">没有对错，轻轻点一下就行，小营地会跟着你的节奏来。</p>
          <div class="mood-grid">
            ${moods.map(([code, label]) => `<button type="button" class="cbtn" data-mood="${code}">${label}</button>`).join('')}
          </div>
        </div>
        <div id="camp-step-done" class="mood-done" ${checked ? '' : 'hidden'}>
          <span class="small"><strong>今天状态：${esc(sig.mood_label || '')}</strong> · 一步一步来，做完一小步就很棒！</span>
          <div class="mood-done-acts">
            <button type="button" class="cbtn cbtn-soft" data-edit-mood>换一下状态</button>
            <button type="button" class="cbtn cbtn-soft" data-start-pause>⏸ 歇 3 分钟</button>
            <button type="button" class="cbtn cbtn-soft" data-toggle-help>✋ 请家长搭把手</button>
          </div>
        </div>
        ${pauseHTML}
        ${helpHTML}
      </section>
    `;
  }

  function renderPracticeTab() {
    const psets = S.data?.practices || [];
    const mot = S.data?.motivation || {};
    const autoPicks = mot.autonomy_suggestions || ['自由阅读', '画画与手工', '科普小实验', '户外运动'];
    const pickedAuto = mot.today_signals?.autonomy_explore || '';

    const psetsHTML = psets.length ? psets.map((ps) => `
      <section class="camp-card pset-card" data-practice-set="${esc(ps.id)}">
        <h2 class="camp-h2">
          ✨ ${esc(ps.title)}
          <span class="pill">${esc(ps.subject)}</span>
          <span class="pill">${ps.done_count} / ${ps.total_count} 步</span>
        </h2>
        ${ps.status === 'completed'
          ? '<p class="small" style="color:var(--accent);font-weight:600;margin:0">🎉 这组巩固小步全部闯关成功！已经点亮你的成长墙啦！</p>'
          : '<p class="small muted" style="margin:0">先从最轻松的热身超小步开始，卡住随时点「给我一小步提示」。</p>'}
        ${(ps.items || []).map((q) => {
          const key = ps.id + ':' + q.id;
          const draft = S.drafts[key] !== undefined ? S.drafts[key] : (q.answer || '');
          const reflDraft = S.reflections[key] || '';
          const coach = S.coachReplies[key];
          const moreHints = (q.revealed_hints || []).length < (q.hints_total || 0);
          return `
            <div class="q-box${q.done ? ' is-done' : ''}" data-q-id="${esc(q.id)}">
              <div><span class="pill">${esc(q.role_label)}</span> ${q.done ? '<span class="pill">✓ 已完成</span>' : ''}</div>
              <p class="q-prompt">${esc(q.prompt)}</p>
              ${(q.revealed_hints || []).map((h, i) => `<div class="q-hint">💡 提示 ${i + 1}：${esc(h)}</div>`).join('')}
              ${coach ? `<div class="q-coach" data-coach-box><strong>🌱 小伙伴回应：</strong>${esc(coach.nudge)}<br><strong>想一想：</strong>${esc(coach.question)}</div>` : ''}
              ${q.done ? `
                <div class="small muted">我的回答：${esc(q.answer)}</div>
              ` : `
                <input type="text" class="q-input" data-q-input="${esc(key)}" value="${esc(draft)}" placeholder="写下你的想法或答案…">
                <input type="text" class="q-input" data-q-refl="${esc(key)}" value="${esc(reflDraft)}" placeholder="（可选）记一句我的小发现：哪一步让我突然懂了？" style="min-height:36px;font-size:13px">
                <div class="q-acts">
                  <button type="button" class="cbtn cbtn-primary" data-q-submit="${esc(ps.id)}" data-item-id="${esc(q.id)}">✓ 提交这步</button>
                  <button type="button" class="cbtn" data-q-coach="${esc(ps.id)}" data-item-id="${esc(q.id)}">💬 聊聊我的思路</button>
                  ${moreHints ? `<button type="button" class="cbtn" data-q-hint="${esc(ps.id)}" data-item-id="${esc(q.id)}">💡 给我一小步提示</button>` : ''}
                </div>
              `}
            </div>
          `;
        }).join('')}
      </section>
    `).join('') : `
      <section class="camp-card camp-center">
        <p style="margin:0">今天还没有新派来的巩固题，去「学习小伙伴」拆拆单词或挑一件好奇小事探索吧！</p>
      </section>
    `;

    return `
      ${renderMoodCard()}
      ${psetsHTML}
      <section class="camp-card" id="study-autonomy">
        <h2 class="camp-h2">🌟 今天我自己想探索的小事</h2>
        ${pickedAuto
          ? `<p class="small" style="color:var(--accent);font-weight:600;margin:0">✓ 今天留给自己的好奇心：${esc(pickedAuto)}</p>`
          : `<div class="chip-row">${autoPicks.map((x) => `<button type="button" class="chip" data-autonomy="${esc(x)}">${esc(x)}</button>`).join('')}</div>`}
      </section>
    `;
  }

  function renderVisualMicroLab() {
    // WeduLab / wy51ai/edulab inspired zero-dependency inline SVG math micro-labs (Predict -> Play -> Explain)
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
          ? '看！拆开 1 捆后，十位剩下 <strong>3 捆（30）</strong>，散铅笔变成 <strong>12 支</strong>！现在拿走 1 捆和 5 支，一眼看出还剩 2 捆 7 支（27）！'
          : '现在有 <strong>4 捆十（40）</strong>和 <strong>2 支散铅笔</strong>。2 支不够拿走 5 支，点上面按钮拆开 1 捆看看！'}</div>
      `;
    } else if (L.active === 'fraction') {
      const den = L.fracDen, num = Math.min(den, L.fracNum);
      const cx = 70, cy = 62, r = 50;
      let slices = '';
      for (let i = 0; i < den; i++) {
        const a1 = (i / den) * Math.PI * 2 - Math.PI / 2;
        const a2 = ((i + 1) / den) * Math.PI * 2 - Math.PI / 2;
        const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
        const x2 = cx + r * Math.cos(a2), y2 = cy + r * Math.sin(a2);
        const large = (a2 - a1) > Math.PI ? 1 : 0;
        const fill = i < num ? '#87c59e' : '#f3f7f4';
        slices += `<path d="M ${cx} ${cy} L ${x1.toFixed(1)} ${y1.toFixed(1)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)} Z" fill="${fill}" stroke="#2f654e" stroke-width="2"/>`;
      }
      stage = `
        <div class="lab-controls">
          <span>切几等份：</span>
          ${[2, 4, 8].map((d) => `<button type="button" class="chip${den === d ? ' cbtn-primary' : ''}" data-lab-den="${d}">${d} 份</button>`).join('')}
          <span>选几块：</span>
          <button type="button" class="chip" data-lab-num="-1">－</button>
          <strong>${num}/${den}</strong>
          <button type="button" class="chip" data-lab-num="1">＋</button>
        </div>
        <svg class="lab-svg" viewBox="0 0 320 124" role="img" aria-label="分数披萨切块图">
          ${slices}
          <text x="150" y="54" font-size="16" font-weight="700" fill="#1e3127">涂色占整个披萨的 ${num} / ${den}</text>
          <text x="150" y="80" font-size="13" fill="#4a5e53">试试把 1/2 切成 4 份（2/4）和 8 份（4/8）！</text>
        </svg>
      `;
    } else {
      const w = L.rectW, h = L.rectH;
      const cell = 28;
      let cells = '';
      for (let r = 0; r < h; r++) {
        for (let c = 0; c < w; c++) {
          cells += `<rect x="${24 + c * cell}" y="${16 + r * cell}" width="${cell}" height="${cell}" fill="#dff2e4" stroke="#8cb89b" stroke-width="1"/>`;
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
        <svg class="lab-svg" viewBox="0 0 360 156" role="img" aria-label="周长和面积示意图">
          ${cells}
          <rect x="24" y="16" width="${w * cell}" height="${h * cell}" fill="none" stroke="#b4532a" stroke-width="4" rx="2"/>
          <text x="200" y="48" font-size="14" font-weight="700" fill="#b4532a">外圈红栅栏（周长）= ${peri} 米</text>
          <text x="200" y="78" font-size="14" font-weight="700" fill="#2f654e">里面绿草砖（面积）= ${area} 块</text>
          <text x="200" y="106" font-size="12" fill="#4a5e53">外圈算一圈长度，里面数铺满多少块！</text>
        </svg>
      `;
    }

    return `
      <section class="camp-card" data-visual-lab>
        <h2 class="camp-h2">🧪 动手小实验室（亲眼看见原理）</h2>
        <div class="lab-tabs">
          <button type="button" class="chip${L.active === 'borrow' ? ' cbtn-primary' : ''}" data-lab-tab="borrow">退位减法拆捆</button>
          <button type="button" class="chip${L.active === 'fraction' ? ' cbtn-primary' : ''}" data-lab-tab="fraction">分数切披萨</button>
          <button type="button" class="chip${L.active === 'area' ? ' cbtn-primary' : ''}" data-lab-tab="area">周长 vs 面积</button>
        </div>
        <div class="lab-stage">${stage}</div>
      </section>
    `;
  }

  function renderHelperTab() {
    const r = S.helperReply;
    let resHTML = '';
    if (r) {
      const c = r.card || {};
      if (r.intent === 'english_word') {
        resHTML = `
          <div class="helper-box" id="child-helper-result">
            <div>${esc(r.reply)}</div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <strong style="font-size:18px">${esc(c.word)}</strong>
              ${c.meaning ? `<span class="small muted">${esc(c.meaning)}</span>` : ''}
              <span class="syl-pill">${esc(c.syllables)}</span>
            </div>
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
            <div class="small"><strong>🌱 生活小例子：</strong>${esc(c.life_analogy)}</div>
            <div class="small"><strong>✨ 热身超小步：</strong>${esc(c.micro_step)}</div>
          </div>
        `;
      }
    }

    return `
      <section class="camp-card" id="study-helper">
        <h2 class="camp-h2">✦ 学习小伙伴帮帮忙</h2>
        <p class="small muted" style="margin-top:0">记不住英语单词，或者数学概念有点糊涂？写下来我陪你拆小步！</p>
        <form class="helper-form" data-helper-form>
          <input type="text" id="child-helper-input" value="${esc(S.helperInput)}" maxlength="120" placeholder="输入英语单词（如 library）或数学概念（如 退位减法）">
          <button type="submit" class="cbtn cbtn-primary" id="child-helper-btn" ${S.helperBusy ? 'disabled' : ''}>${S.helperBusy ? '想一想…' : '帮我拆小步'}</button>
        </form>
        <div class="chip-row">
          <button type="button" class="chip" data-helper-quick="library">拆单词 library</button>
          <button type="button" class="chip" data-helper-quick="because">拆单词 because</button>
          <button type="button" class="chip" data-helper-quick="退位减法">讲讲退位减法</button>
          <button type="button" class="chip" data-helper-quick="有余数除法">讲讲有余数除法</button>
        </div>
        ${resHTML}
      </section>
      ${renderVisualMicroLab()}
    `;
  }

  function renderWallTab() {
    const wins = S.data?.motivation?.victories || [];
    return `
      <section class="camp-card" id="camp-growth">
        <h2 class="camp-h2">🌱 我攻克过的卡点与成长脚印</h2>
        <p class="small muted" style="margin-top:0">每一次从卡壳到想通，你的大脑都长出了更结实的新连接。</p>
        ${wins.length ? wins.map((v) => `
          <article class="victory-item">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              <span class="pill">${esc(v.badge_label || v.badge || '成长脚印')}</span>
              <strong>${esc(v.title)}</strong>
              <span class="small muted">${esc(v.day)}</span>
            </div>
            <p class="small muted" style="margin:4px 0 0">${esc(v.encouragement || v.message || '')}</p>
          </article>
        `).join('') : '<p class="small muted">完成 1 组巩固小练习或探索小事，这里就会亮起你的第一个成长脚印！</p>'}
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
    const q = (text !== undefined ? text : S.helperInput).trim();
    if (!q) return;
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

    if (t.dataset.tab) {
      S.tab = t.dataset.tab;
      renderTabs();
      render();
      return;
    }
    if (t.dataset.mood) {
      try {
        S.data = await apiPost('/child/api/event', { kind: 'mood', mood: t.dataset.mood, request_key: 'mood-' + Date.now() });
        S.editingMood = false;
        renderTabs();
        render();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.editMood !== undefined) {
      S.editingMood = true;
      render();
      return;
    }
    if (t.dataset.startPause !== undefined) {
      try {
        S.data = await apiPost('/child/api/event', { kind: 'pause', text: '歇 3 分钟', request_key: 'pause-' + Date.now() });
      } catch {}
      S.pauseLeft = 180;
      clearInterval(S.pauseTimer);
      S.pauseTimer = setInterval(() => {
        S.pauseLeft = Math.max(0, S.pauseLeft - 1);
        if (S.pauseLeft === 0) clearInterval(S.pauseTimer);
        render();
      }, 1000);
      render();
      return;
    }
    if (t.dataset.toggleHelp !== undefined) {
      S.showHelpBox = !S.showHelpBox;
      render();
      return;
    }
    if (t.dataset.autonomy) {
      try {
        S.data = await apiPost('/child/api/event', { kind: 'autonomy_explore', text: t.dataset.autonomy, request_key: 'auto-' + Date.now() });
        toast('已留好今天的自主探索小格！');
        renderTabs();
        render();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.qHint) {
      try {
        S.data = await apiPost('/child/api/practice/hint', { practice_set_id: t.dataset.qHint, item_id: t.dataset.itemId });
        render();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.qCoach) {
      const key = t.dataset.qCoach + ':' + t.dataset.itemId;
      const thought = (S.drafts[key] || '').trim() || '我还在想第一步该怎么做';
      try {
        S.coachReplies[key] = await apiPost('/child/api/practice/coach', {
          practice_set_id: t.dataset.qCoach, item_id: t.dataset.itemId, thought,
        });
        render();
      } catch (e) { toast(e.message); }
      return;
    }
    if (t.dataset.qSubmit) {
      const key = t.dataset.qSubmit + ':' + t.dataset.itemId;
      const ans = (S.drafts[key] || '').trim();
      const refl = (S.reflections[key] || '').trim();
      if (!ans) { toast('先写下你的想法或答案哦'); return; }
      try {
        S.data = await apiPost('/child/api/practice/submit', { practice_set_id: t.dataset.qSubmit, item_id: t.dataset.itemId, answer: ans, reflection: refl });
        if (S.data.just_completed_set) toast('🎉 太棒了！这组巩固练习全部完成，已点亮成长墙！');
        else toast('✓ 这步完成啦，继续下一小步！');
        renderTabs();
        render();
      } catch (e) { toast(e.message); }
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
    if (t.dataset.helperQuick) {
      await askHelper(t.dataset.helperQuick);
      return;
    }
    if (t.dataset.speak) {
      speakWord(t.dataset.speak, t.dataset.slow === '1');
    }
  });

  document.addEventListener('input', (ev) => {
    if (ev.target.dataset.qInput) S.drafts[ev.target.dataset.qInput] = ev.target.value;
    if (ev.target.dataset.qRefl) S.reflections[ev.target.dataset.qRefl] = ev.target.value;
    if (ev.target.id === 'child-helper-input') S.helperInput = ev.target.value;
  });

  document.addEventListener('submit', async (ev) => {
    if (ev.target.matches('[data-helper-form]')) {
      ev.preventDefault();
      await askHelper();
    } else if (ev.target.matches('[data-help-form]')) {
      ev.preventDefault();
      const val = ($('helpNoteInput')?.value || '').trim() || '这一题需要搭把手';
      try {
        S.data = await apiPost('/child/api/event', { kind: 'help_request', text: val, request_key: 'help-' + Date.now() });
        S.showHelpBox = false;
        toast('已经悄悄告诉家长来搭把手啦！');
        render();
      } catch (e) { toast(e.message); }
    }
  });

  boot();
})();
