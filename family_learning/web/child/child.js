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
          const moreHints = (q.revealed_hints || []).length < (q.hints_total || 0);
          return `
            <div class="q-box${q.done ? ' is-done' : ''}" data-q-id="${esc(q.id)}">
              <div><span class="pill">${esc(q.role_label)}</span> ${q.done ? '<span class="pill">✓ 已完成</span>' : ''}</div>
              <p class="q-prompt">${esc(q.prompt)}</p>
              ${(q.revealed_hints || []).map((h, i) => `<div class="q-hint">💡 提示 ${i + 1}：${esc(h)}</div>`).join('')}
              ${q.done ? `
                <div class="small muted">我的回答：${esc(q.answer)}</div>
              ` : `
                <input type="text" class="q-input" data-q-input="${esc(key)}" value="${esc(draft)}" placeholder="写下你的想法或答案…">
                <div class="q-acts">
                  <button type="button" class="cbtn cbtn-primary" data-q-submit="${esc(ps.id)}" data-item-id="${esc(q.id)}">✓ 提交这步</button>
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
              <span class="pill">${esc(v.badge || '成长脚印')}</span>
              <strong>${esc(v.title)}</strong>
              <span class="small muted">${esc(v.day)}</span>
            </div>
            <p class="small muted" style="margin:4px 0 0">${esc(v.message)}</p>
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
    if (t.dataset.qSubmit) {
      const key = t.dataset.qSubmit + ':' + t.dataset.itemId;
      const ans = (S.drafts[key] || '').trim();
      if (!ans) { toast('先写下你的想法或答案哦'); return; }
      try {
        S.data = await apiPost('/child/api/practice/submit', { practice_set_id: t.dataset.qSubmit, item_id: t.dataset.itemId, answer: ans });
        if (S.data.just_completed_set) toast('🎉 太棒了！这组巩固练习全部完成，已点亮成长墙！');
        else toast('✓ 这步完成啦，继续下一小步！');
        renderTabs();
        render();
      } catch (e) { toast(e.message); }
      return;
    }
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
