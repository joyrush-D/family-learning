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
      deinkedUrl: '', // client-side Canvas red/blue ink erased preview
      okMsg: '',
      err: '',
    },
    paperPhotoTarget: '', // practice_set_id awaiting 📷 拍回批改卷 upload
    paperUploading: false,
    paperGrades: {}, // { psetId: { verdict, summary, item_results, source, llm_error } }
    modelTestResult: null, // { ok, message, error }
    refreshingInbox: false,
    pickingChild: false,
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

  // Subpath-safe URL resolver: works seamlessly both at `/` (LAN) and `/family/` (public HTTPS reverse proxy)
  const APP_BASE = (() => {
    const p = location.pathname || '/';
    if (p.endsWith('/index.html')) return p.slice(0, -'index.html'.length) || '/';
    return p.endsWith('/') ? p : (p + '/');
  })();
  const appUrl = (p) => APP_BASE + String(p || '').replace(/^\/+/, '');
  const assetUrl = (u) => {
    const s = String(u || '');
    return s.startsWith('/upload/') ? appUrl(s) : s;
  };
  const safeHttpUrl = (u) => /^https?:\/\//i.test(String(u || '').trim()) ? String(u).trim() : '';
  function linkifyEsc(text) {
    const s = String(text ?? '');
    const re = /https?:\/\/[^\s<>"'，。；！？、）】》]+/gi;
    let out = '', last = 0, m;
    while ((m = re.exec(s)) !== null) {
      out += esc(s.slice(last, m.index));
      const clean = m[0].replace(/[.,;:!?)\]\}，。；！？、）】》]+$/, '');
      const trail = m[0].slice(clean.length);
      out += `<a href="${esc(clean)}" target="_blank" rel="noopener noreferrer" style="color:var(--accent);text-decoration:underline;word-break:break-all">${esc(clean)}</a>${esc(trail)}`;
      last = m.index + m[0].length;
    }
    return out + esc(s.slice(last));
  }

  let toastTimer = null;
  function toast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3400);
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

  let _redirectingLogin = false;
  function handleParentUnauth() {
    if (_redirectingLogin) return;
    _redirectingLogin = true;
    toast('家长登录已过期，正在跳转到登录页…');
    setTimeout(() => { location.href = appUrl('/login'); }, 600);
  }

  async function fetchWithTimeout(url, opts, timeoutMs) {
    const ms = timeoutMs || 25000;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), ms) : null;
    const targetUrl = String(url || '').startsWith('/') ? appUrl(url) : url;
    try {
      return await fetch(targetUrl, Object.assign({ credentials: 'same-origin' }, opts || {}, ctrl ? { signal: ctrl.signal } : {}));
    } catch (err) {
      if (err && err.name === 'AbortError') throw new Error('等待响应超时，请检查家庭网络后重试');
      throw new Error('暂时连接不上家庭服务，请检查网络后重试');
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function timeoutForUrl(url) {
    const u = String(url || '');
    if (
      u.startsWith('/api/assistant/ask') || u.startsWith('/api/upload') ||
      u.startsWith('/api/transcribe') || u.startsWith('/api/inbox/refresh') ||
      u.startsWith('/api/practice/generate') || u.startsWith('/api/practice/review-photo')
    ) return 75000;
    return 25000;
  }

  async function apiGet(url) {
    const r = await fetchWithTimeout(url, { method: 'GET' }, 25000);
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.code === 'parent_unauthenticated') {
      handleParentUnauth();
      throw new Error(d.error || '请先登录家长端');
    }
    if (!r.ok) throw new Error(d.error || `请求失败 (${r.status})`);
    return d;
  }

  async function refreshCsrfToken() {
    const q = new URLSearchParams();
    if (S.childId) q.set('child_id', S.childId);
    const d = await apiGet('/api/day' + (q.toString() ? '?' + q.toString() : ''));
    if (d && d.token) S.token = d.token;
    return S.token;
  }

  async function apiPost(url, body, extraHeaders, _retried) {
    const r = await fetchWithTimeout(url, {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json', 'X-Family-Token': S.token }, extraHeaders || {}),
      body: JSON.stringify(body || {}),
    }, timeoutForUrl(url));
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.code === 'parent_unauthenticated') {
      handleParentUnauth();
      throw new Error(d.error || '请先登录家长端');
    }
    // Seamlessly recover from stale CSRF token after a server restart/upgrade without forcing manual reload!
    if (r.status === 403 && d.code === 'csrf_invalid' && !_retried) {
      await refreshCsrfToken();
      return apiPost(url, body, extraHeaders, true);
    }
    if (!r.ok) throw new Error(d.error || `操作失败 (${r.status})`);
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

  // Zero-dependency client-side Canvas red/blue pen ink erasure & optional bbox crop (wrong-notebook inspired)
  async function generateDeinkedPreview(imgUrl, bbox) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        const hasBox = Array.isArray(bbox) && bbox.length === 4 && bbox[2] > bbox[0] && bbox[3] > bbox[1];
        const sx = hasBox ? Math.floor((bbox[0] / 1000) * img.naturalWidth) : 0;
        const sy = hasBox ? Math.floor((bbox[1] / 1000) * img.naturalHeight) : 0;
        const sw = hasBox ? Math.max(40, Math.floor(((bbox[2] - bbox[0]) / 1000) * img.naturalWidth)) : img.naturalWidth;
        const sh = hasBox ? Math.max(40, Math.floor(((bbox[3] - bbox[1]) / 1000) * img.naturalHeight)) : img.naturalHeight;
        const scale = Math.min(1, 1400 / Math.max(sw, sh, 1));
        const cw = Math.max(1, Math.round(sw * scale));
        const ch = Math.max(1, Math.round(sh * scale));
        const cv = document.createElement('canvas');
        cv.width = cw;
        cv.height = ch;
        const ctx = cv.getContext('2d');
        ctx.drawImage(img, sx, sy, sw, sh, 0, 0, cw, ch);
        const idata = ctx.getImageData(0, 0, cw, ch);
        const px = idata.data;
        for (let i = 0; i < px.length; i += 4) {
          const r = px[i], g = px[i + 1], b = px[i + 2];
          // Lighten red/pink pen marks and blue ink marks while preserving black printed question text
          const isRedInk = r > 115 && (r - g) > 36 && (r - b) > 30;
          const isBlueInk = b > 105 && (b - r) > 32 && (b - g) > 15;
          if (isRedInk || isBlueInk) {
            px[i] = 252; px[i + 1] = 252; px[i + 2] = 252;
          }
        }
        ctx.putImageData(idata, 0, 0);
        resolve(cv.toDataURL('image/jpeg', 0.88));
      };
      img.onerror = () => reject(new Error('原图加载失败'));
      img.src = imgUrl;
    });
  }

  async function uploadRawFile(file, _retried) {
    const r = await fetchWithTimeout('/api/upload', {
      method: 'POST',
      headers: {
        'X-Family-Token': S.token,
        'X-Filename': encodeURIComponent(file.name || 'paper.jpg'),
      },
      body: file,
    }, 75000);
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.code === 'parent_unauthenticated') {
      handleParentUnauth();
      throw new Error(d.error || '请先登录家长端');
    }
    if (r.status === 403 && d.code === 'csrf_invalid' && !_retried) {
      await refreshCsrfToken();
      return uploadRawFile(file, true);
    }
    if (!r.ok) throw new Error(d.error || '文件上传失败');
    return d;
  }

  async function transcribeRawBlob(blob, _retried) {
    const r = await fetchWithTimeout('/api/transcribe', {
      method: 'POST',
      headers: { 'X-Family-Token': S.token, 'Content-Type': blob.type || 'audio/webm' },
      body: blob,
    }, 75000);
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.code === 'parent_unauthenticated') {
      handleParentUnauth();
      throw new Error(d.error || '请先登录家长端');
    }
    if (r.status === 403 && d.code === 'csrf_invalid' && !_retried) {
      await refreshCsrfToken();
      return transcribeRawBlob(blob, true);
    }
    if (!r.ok) throw new Error(d.error || '语音转写失败');
    return d;
  }

  async function uploadPhoto(file) {
    if (!file || S.asst.uploading) return;
    S.asst.uploading = true;
    S.asst.err = '';
    render();
    try {
      const d = await uploadRawFile(file);
      S.asst.attachments.push({ id: d.id, name: d.name, url: d.url, mime: d.mime });
      toast(d.mime === 'application/pdf' ? 'PDF 原件已附好，将自动读前 3 页' : '试卷照片已附好，直接说一句或点发送即可');
    } catch (e) {
      S.asst.err = e.message;
      toast(e.message);
    } finally {
      S.asst.uploading = false;
      render();
    }
  }

  async function uploadPaperReviewPhoto(psetId, file) {
    if (!file || !psetId || S.paperUploading) return;
    S.paperUploading = true;
    toast('正在上传并核对批改卷照片…');
    try {
      const d = await uploadRawFile(file);
      const res = await apiPost('/api/practice/review-photo', {
        child_id: S.childId,
        practice_set_id: psetId,
        attachments: [d.id],
      });
      S.paperGrades[psetId] = res;
      if (res.llm_error) {
        toast('照片视觉核对失败，请更新 API Key 或在下方对照原图手动点选结果');
      } else if (!res.verdict) {
        toast('批改卷原图已附好（未预选结果），请对照原图手动选择本次掌握情况');
      } else if (res.verdict === 'independent_pass') {
        toast('已读完批改卷照片：请确认孩子已口头讲清思路后再勾选回写日历');
      } else {
        toast('已读完批改卷照片，确认下方结果即可一键回写日历！');
      }
      render();
    } catch (e) {
      toast(e.message);
    } finally {
      S.paperUploading = false;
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
          const d = await transcribeRawBlob(blob);
          const domInput = document.querySelector('[data-asst-input]');
          const curTxt = domInput ? domInput.value : S.asst.text;
          S.asst.text = (curTxt ? curTxt + ' ' : '') + (d.text || '');
          toast('语音已转文字，确认无误点发送即可');
        } catch (e) {
          S.asst.err = e.message;
          toast(e.message);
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
    if (S.asst.busy) return;
    const domInput = document.querySelector('[data-asst-input]');
    const rawVal = overrideText !== undefined ? overrideText : (domInput ? domInput.value : S.asst.text);
    const text = String(rawVal || '').trim();
    const attIds = S.asst.attachments.map((a) => a.id);
    if (!text && !attIds.length) {
      S.asst.err = '先拍张试卷，或语音/输入一句告诉我发生了什么';
      toast(S.asst.err);
      render();
      return;
    }
    S.asst.text = text;
    S.asst.busy = true;
    S.asst.err = '';
    S.asst.okMsg = '';
    S.asst.deinkedUrl = '';
    render();
    try {
      const res = await apiPost('/api/assistant/ask', {
        child_id: S.childId,
        text,
        attachments: attIds,
      });
      S.asst.reply = res;
      S.asst.draftKey = 'asst_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
      if (res.intent === 'inbox_summary') {
        toast('已汇总今日及近 48 小时微信/QQ 群通知');
      }
    } catch (e) {
      S.asst.err = e.message;
      toast(e.message);
    } finally {
      S.asst.busy = false;
      render();
      const repEl = document.querySelector('[data-assistant-reply]');
      if (repEl) repEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  function syncMistakeDraftsFromDom() {
    const ms = S.asst.reply?.card?.mistakes;
    if (!Array.isArray(ms)) return;
    document.querySelectorAll('[data-toggle-mistake]').forEach((el) => {
      const idx = Number(el.dataset.toggleMistake);
      if (ms[idx]) ms[idx].selected = Boolean(el.checked);
    });
    document.querySelectorAll('[data-edit-m-subj]').forEach((el) => {
      const idx = Number(el.dataset.editMSubj);
      if (ms[idx]) ms[idx].subject = el.value;
    });
    document.querySelectorAll('[data-edit-m-title]').forEach((el) => {
      const idx = Number(el.dataset.editMTitle);
      if (ms[idx]) ms[idx].title = el.value.trim() || ms[idx].title;
    });
    document.querySelectorAll('[data-edit-q-prompt]').forEach((el) => {
      const [mIdx, qIdx] = el.dataset.editQPrompt.split(':').map(Number);
      if (ms[mIdx] && ms[mIdx].practice_items && ms[mIdx].practice_items[qIdx]) {
        ms[mIdx].practice_items[qIdx].prompt = el.value.trim() || ms[mIdx].practice_items[qIdx].prompt;
      }
    });
  }

  function buildEditedConfirmPayload(act) {
    syncMistakeDraftsFromDom();
    const res = S.asst.reply;
    const c = res?.card || {};
    if (c.kind === 'wrong_practice' && Array.isArray(c.mistakes) && c.mistakes.length) {
      const selected = c.mistakes.filter((m) => m.selected !== false);
      if (!selected.length) {
        throw new Error('请至少勾选 1 道错题再保存');
      }
      if (act.action === 'save_multi_and_assign' || act.action === 'save_multi_wrong' || selected.length > 1) {
        return {
          action: act.action.includes('assign') ? 'save_multi_and_assign' : 'save_multi_wrong',
          payload: Object.assign({}, act.payload, { mistakes: selected }),
        };
      }
      if (selected.length === 1) {
        const m = selected[0];
        return {
          action: act.action,
          payload: Object.assign({}, act.payload, {
            subject: m.subject,
            title: m.title,
            note: m.note || `题面与情况：${m.summary}\n认知错因：${m.error_cause_label || ''}`,
            practice_items: m.practice_items,
          }),
        };
      }
    }
    return { action: act.action, payload: act.payload };
  }

  async function confirmAssistant(which) {
    const act = which === 'secondary' ? S.asst.reply?.secondary_action : S.asst.reply?.confirm_action;
    if (!act || S.asst.confirming) return;
    let built;
    try {
      built = buildEditedConfirmPayload(act);
    } catch (e) {
      S.asst.err = e.message;
      toast(e.message);
      render();
      return;
    }
    if (built.action === 'review_practice_set' && built.payload?.verdict === 'independent_pass') {
      const oralAsst = document.querySelector('[data-oral-check-asst]');
      if (!oralAsst || !oralAsst.checked) {
        toast('先请孩子口头讲一遍思路并勾选上方确认，再标「独立做对」（确认不是蒙的）');
        if (oralAsst) oralAsst.focus();
        return;
      }
      built = { action: built.action, payload: Object.assign({}, built.payload, { oral_explained: true }) };
    }
    S.asst.confirming = true;
    S.asst.err = '';
    render();
    try {
      const reqKey = (S.asst.draftKey || ('asst_' + Date.now())) + '_' + (which || 'primary');
      const res = await apiPost('/api/assistant/confirm', {
        action: built.action,
        payload: built.payload,
        request_key: reqKey,
      });
      S.asst.okMsg = res.message || '已保存完成';
      S.asst.text = '';
      S.asst.attachments = [];
      toast(S.asst.okMsg);
      await loadDay();
    } catch (e) {
      S.asst.err = e.message;
      toast(e.message);
      render();
    } finally {
      S.asst.confirming = false;
      render();
    }
  }

  function collectTranscriptFromDom() {
    const items = S.asst.reply?.card?.items;
    if (!Array.isArray(items)) return [];
    const out = [];
    document.querySelectorAll('[data-transcribe-row]').forEach((row) => {
      const idx = Number(row.dataset.transcribeRow);
      const base = items[idx] || {};
      const item_no = (row.querySelector('[data-tr-no]')?.value || base.item_no || `第${idx + 1}题`).trim();
      const subject = (row.querySelector('[data-tr-subj]')?.value || base.subject || '数学').trim();
      const question_text = (row.querySelector('[data-tr-q]')?.value || '').trim();
      const child_written = (row.querySelector('[data-tr-w]')?.value || '').trim();
      if (question_text || child_written) {
        out.push({ item_no, subject, question_text, child_written, bbox: base.bbox || [] });
      }
    });
    return out;
  }

  async function confirmTranscriptAndGenerate() {
    if (S.asst.busy) return;
    const confirmed = collectTranscriptFromDom();
    if (!confirmed.length) {
      S.asst.err = '请至少填写 1 道已核对的题目或孩子手写答案再继续';
      toast(S.asst.err);
      render();
      return;
    }
    const cardAtts = (S.asst.reply?.card?.attachments || []).map((a) => a.id);
    const attIds = cardAtts.length ? cardAtts : S.asst.attachments.map((a) => a.id);
    S.asst.busy = true;
    S.asst.err = '';
    S.asst.okMsg = '';
    render();
    try {
      const res = await apiPost('/api/assistant/ask', {
        child_id: S.childId,
        text: S.asst.reply?.card?.user_note || '',
        attachments: attIds,
        confirmed_transcript: confirmed,
      });
      S.asst.reply = res;
      S.asst.draftKey = 'asst_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
      toast('已按你核对的手写原答生成 15 分钟巩固题与家长小抄！');
    } catch (e) {
      S.asst.err = e.message;
      toast(e.message);
    } finally {
      S.asst.busy = false;
      render();
      const repEl = document.querySelector('[data-assistant-reply]');
      if (repEl) repEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  function printWorksheet(mode, psetId) {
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
      <h3>${esc(ps.short_code || '')} · ${esc(ps.subject)} · ${esc(ps.title)}（${esc(ps.day)}）</h3>
      ${isParent
        ? `<div style="font-size:12.5px;color:#2c5e4a;background:#f2f7f3;padding:8px 10px;border-radius:8px;margin-bottom:10px">
            <strong>⏱ 约 15 分钟分段节奏：</strong>先带看例题（3 分钟）→ 引导练习（6 分钟）→ 独立做并自己检查（6 分钟）。<strong>到点就停，没做完留到下一次！</strong>
            ${ps.meta && ps.meta.adaptive_basis ? `<div style="margin-top:4px;color:#465a50">🎯 本次选题依据：${esc(ps.meta.adaptive_basis)}</div>` : ''}
          </div>`
        : '<div style="font-size:12px;color:#444;margin-bottom:8px">做完回传核对： [ ] 独立做对（已口头讲清思路） &nbsp;&nbsp; [ ] 提示/讲解后懂了 &nbsp;&nbsp; [ ] 还有卡点需再练（可对小助手说“打印卷 ' + esc(ps.short_code || '') + ' 独立全对”或拍照回传）</div>'}
      ${(ps.items || []).map((q, idx) => `
        <div class="print-q">
          <div><strong>${isParent && q.stage_title ? esc(q.stage_title) : ('第 ' + (idx + 1) + ' 步（' + esc(q.role_label) + '）')}：</strong>${esc(q.prompt)}</div>
          ${isParent
            ? `<div style="margin-top:6px;color:#7a4b12"><strong>💬 家长引导问句：</strong>${esc(q.coach_question || '先听孩子说说第一步的想法')}</div>
               <div style="margin-top:4px;color:#2c5e4a"><strong>🗝 家长核对参考：</strong>${esc(q.parent_reference || '重点听孩子讲清思路')}</div>`
            : '<div class="print-blank-space"></div>'}
        </div>
      `).join('')}
      ${isParent ? '<div style="font-size:12px;color:#555;margin-top:8px">做完记录区分：① 独立做对 → 请孩子口头讲一遍思路，确认不是蒙的再入日历；② 提示后做对 → 不视作已会，明日换新数字再练同型；③ 还有卡点 → 保持同难度换例题不加难。</div>' : ''}
    `).join('');
    el.innerHTML = `
      <h2 style="margin:0 0 6px">${isParent ? '家长 15 分钟陪练小抄（含引导问句与参考）' : '15 分钟巩固小练习（孩子空白卷）'}</h2>
      <div style="font-size:13px;color:#555;margin-bottom:14px">孩子：${esc(childName)} &nbsp;&nbsp; 日期：${esc(day)}${isParent ? ' &nbsp;&nbsp; （仅家长陪练用，请勿直接给孩子看答案）' : ' &nbsp;&nbsp; 慢慢想，到 15 分钟就停！'}</div>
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

  function renderPracticePreview(items, mIdx) {
    if (!items || !items.length) return '';
    return `<div class="practice-list" data-practice-preview>${items.map((q, idx) => `
      <div class="practice-q">
        <div class="practice-q-top">
          <span class="badge">${esc(q.stage_title || q.role_label || ('第 ' + (idx + 1) + ' 步'))}</span>
          ${q.lab_spec ? '<span class="badge is-soft">🧪 含本题动手实验</span>' : ''}
          ${q.audio_text ? '<span class="badge is-soft">🔊 含听写朗读</span>' : ''}
        </div>
        ${mIdx !== undefined
          ? `<textarea rows="2" class="edit-mini" data-edit-q-prompt="${mIdx}:${idx}">${esc(q.prompt)}</textarea>`
          : `<p>${esc(q.prompt)}</p>`}
        ${(q.coach_question || q.parent_reference) ? `<details class="practice-ref"><summary>家长陪练引导问句与参考（孩子端不可见）</summary>${q.coach_question ? `<p style="color:#7a4b12"><strong>💬 引导问句：</strong>${esc(q.coach_question)}</p>` : ''}${q.parent_reference ? `<p><strong>🗝 核对参考：</strong>${esc(q.parent_reference)}</p>` : ''}</details>` : ''}
      </div>
    `).join('')}</div>`;
  }

  function renderAssistantReply() {
    const res = S.asst.reply;
    if (!res) return '';
    const c = res.card || {};
    let body = '';

    if (c.kind === 'photo_transcribe') {
      const subjs = ['数学', '语文', '英语', '科学', '综合'];
      const items = Array.isArray(c.items) ? c.items : [];
      const thumbs = (c.attachments || []).length
        ? `<div class="photo-strip">${c.attachments.map((a) => `<a href="${esc(assetUrl(a.url))}" target="_blank" rel="noopener">${a.mime && a.mime.startsWith('image/') ? `<img src="${esc(assetUrl(a.url))}" alt="${esc(a.name)}">` : `<span class="small" style="padding:6px;display:block">📄 PDF</span>`}</a>`).join('')}</div>`
        : '';
      body = `
        <div class="row-meta">
          <span class="badge is-warm">第 1 步 · 先核对孩子手写原答（暂不判对错）</span>
          <span class="badge is-soft">${c.source === 'llm' ? '视觉原样转写' : '本地核对模板'}</span>
        </div>
        ${c.llm_error ? `<div class="alert-strip" data-llm-card-error style="margin:6px 0"><span>⚠️ ${esc(c.llm_error)}</span><button type="button" class="btn btn-quiet" data-goto-tab="settings">去更新 API Key ›</button></div>` : ''}
        ${thumbs}
        <div class="item-list" data-transcribe-card>
          ${items.map((it, idx) => `
            <div class="mistake-draft-card" data-transcribe-row="${idx}">
              <div class="mistake-draft-head">
                <input type="text" class="edit-mini" data-tr-no="${idx}" value="${esc(it.item_no || ('第' + (idx + 1) + '题'))}" style="width:92px" placeholder="题号">
                <select class="edit-select" data-tr-subj="${idx}">
                  ${subjs.map((s) => `<option value="${s}" ${it.subject === s ? 'selected' : ''}>${s}</option>`).join('')}
                </select>
                ${items.length > 1 ? `<button type="button" class="btn btn-quiet" data-tr-del="${idx}">删除</button>` : ''}
              </div>
              ${it.unclear_flag ? `<div class="alert-strip" style="padding:6px 10px;font-size:12.5px">⚠️ ${esc(it.unclear_note || ((it.item_no || '本题') + ' 有字迹看不清，请对照原图确认'))}</div>` : ''}
              <label class="small muted">题目原文（可核对修改）
                <textarea rows="2" class="edit-mini" data-tr-q="${idx}" placeholder="如：42 - 15 = ?">${esc(it.question_text || '')}</textarea>
              </label>
              <label class="small muted">孩子实际写的答案（保留原写法，不要替孩子改对）
                <input type="text" class="edit-mini" data-tr-w="${idx}" value="${esc(it.child_written || '')}" placeholder="如：37（或留空表示未写）">
              </label>
            </div>
          `).join('')}
        </div>
        <div class="asst-actions">
          <button type="button" class="btn btn-primary" data-tr-confirm ${S.asst.busy ? 'disabled' : ''}>${S.asst.busy ? '生成中…' : '✓ 核对无误 → 判定并生成 15 分钟巩固题'}</button>
          <button type="button" class="btn btn-quiet" data-tr-add>+ 补一题</button>
        </div>
      `;
    } else if (c.kind === 'wrong_practice') {
      const mistakes = Array.isArray(c.mistakes) && c.mistakes.length ? c.mistakes : [{
        id: 'm1', selected: true, subject: c.subject, title: c.title, summary: c.summary,
        error_cause_label: c.error_cause_label || '', bbox: [], tags: c.tags || [], practice_items: c.practice_items || [],
      }];
      const firstImg = (c.attachments || []).find((a) => a.mime && a.mime.startsWith('image/'));
      const thumbs = (c.attachments || []).length
        ? `<div class="photo-strip">${c.attachments.map((a) => `<a href="${esc(assetUrl(a.url))}" target="_blank" rel="noopener">${a.mime && a.mime.startsWith('image/') ? `<img src="${esc(assetUrl(a.url))}" alt="${esc(a.name)}">` : `<span class="small" style="padding:6px;display:block">📄 PDF</span>`}</a>`).join('')}</div>`
        : '';
      const srcBadge = c.practice_source === 'llm'
        ? '<span class="badge">AI 识图出题</span>'
        : '<span class="badge is-soft">本地模板出题 · 可直接改字</span>';
      const subjs = ['数学', '语文', '英语', '科学', '综合'];
      body = `
        <div class="row-meta">${srcBadge}${mistakes.length > 1 ? `<span class="badge is-warm">一拍拆出 ${mistakes.length} 道错题</span>` : ''}${firstImg ? `<button type="button" class="btn btn-quiet" data-deink-img="${esc(assetUrl(firstImg.url))}">✨ 去红/蓝笔手写预览</button>` : ''}</div>
        ${c.llm_error ? `<div class="alert-strip" data-llm-card-error style="margin:6px 0"><span>⚠️ ${esc(c.llm_error)}</span><button type="button" class="btn btn-quiet" data-goto-tab="settings">去更新 API Key ›</button></div>` : ''}
        ${c.child_tired_today ? '<div class="small" style="color:var(--warm)">🌙 孩子今天在营地反馈有点累，已默认优先推荐「先存错题，明天再练」。</div>' : ''}
        ${thumbs}
        ${S.asst.deinkedUrl ? `<div class="deink-box"><div class="small muted" style="margin-bottom:4px">去手写淡化预览（可右键保存或截图留白卷）：</div><img src="${esc(S.asst.deinkedUrl)}" alt="去手写预览" style="max-height:220px;border-radius:8px;border:1px solid var(--line)"></div>` : ''}
        <div class="item-list" data-editable-mistakes>
          ${mistakes.map((m, mIdx) => `
            <div class="mistake-draft-card${m.selected === false ? ' is-dim' : ''}" data-mistake-idx="${mIdx}">
              <div class="mistake-draft-head">
                ${mistakes.length > 1 ? `<label class="small" style="display:flex;align-items:center;gap:4px;cursor:pointer"><input type="checkbox" data-toggle-mistake="${mIdx}" ${m.selected !== false ? 'checked' : ''}> 选中第 ${mIdx + 1} 题</label>` : ''}
                <select class="edit-select" data-edit-m-subj="${mIdx}">
                  ${subjs.map((s) => `<option value="${s}" ${m.subject === s ? 'selected' : ''}>${s}</option>`).join('')}
                </select>
                ${m.error_cause_label ? `<span class="badge is-soft">错因：${esc(m.error_cause_label)}</span>` : ''}
                ${firstImg && m.bbox && m.bbox.length === 4 ? `<button type="button" class="btn btn-quiet" data-deink-img="${esc(assetUrl(firstImg.url))}" data-deink-bbox="${esc(m.bbox.join(','))}">✂️ 裁本题去手写</button>` : ''}
              </div>
              <input type="text" class="edit-mini" data-edit-m-title="${mIdx}" value="${esc(m.title)}" placeholder="错题标题（可直接微调）">
              ${renderPracticePreview(m.practice_items, mIdx)}
            </div>
          `).join('')}
        </div>
        <div class="small muted">${esc(c.fsrs_hint || '')}</div>
      `;
    } else if (c.kind === 'paper_review_preview') {
      body = `
        <div class="script-box">
          <div><span class="badge">${esc(c.short_code)}</span> <span class="badge is-soft">${esc(c.subject)}</span> <strong>${esc(c.title)}</strong></div>
          <div class="small" style="margin-top:6px">预选核定：<strong>${esc(c.verdict_label)}</strong></div>
          <div class="small muted" style="margin-top:4px">你的口述记录：${esc(c.note)}</div>
          ${c.verdict === 'independent_pass' ? `<label class="small" style="display:flex;align-items:center;gap:6px;cursor:pointer;margin-top:8px"><input type="checkbox" data-oral-check-asst><strong>已请孩子口头讲一遍思路（标「独立做对」前请确认不是蒙的）</strong></label>` : ''}
        </div>
      `;
    } else if (c.kind === 'english_words') {
      body = `
        ${(c.words || []).map((w) => `
          <div class="word-card">
            <div class="word-top">
              <strong>${esc(w.word)}</strong>
              ${w.ipa ? `<span class="small muted">${esc(w.ipa)}</span>` : ''}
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
      const ai = c.ai_summary;
      const aiHTML = ai ? `
        <div class="script-box" data-ai-inbox-summary>
          <div class="row-meta" style="margin-bottom:6px">
            <span class="badge">✨ AI 晚间速览</span>
            ${c.generated_at ? `<span class="small muted">刚刚整理于 ${esc(c.generated_at)}</span>` : ''}
            ${c.unread_media_count ? `<span class="badge is-warm">📎 ${c.unread_media_count} 条群图片/文件待回群查看</span>` : ''}
          </div>
          ${(ai.urgent_actions || []).length ? `<div class="small" style="margin-top:4px"><strong>🔴 今明急办/带物签字：</strong><ul style="margin:4px 0 6px;padding-left:18px">${ai.urgent_actions.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
          ${(ai.homework_list || []).length ? `<div class="small" style="margin-top:4px"><strong>📚 今日/近期作业清单：</strong><ul style="margin:4px 0 6px;padding-left:18px">${ai.homework_list.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
          ${(ai.other_reminders || []).length ? `<div class="small" style="margin-top:4px"><strong>📌 其他提醒：</strong><ul style="margin:4px 0 0;padding-left:18px">${ai.other_reminders.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
        </div>
      ` : '';
      const hls = (c.highlights || []).length
        ? `<div class="item-list">${c.highlights.map((h) => `
            <div class="row-item">
              <div class="row-main">
                <div class="row-title">${esc(h.title)}</div>
                <div class="row-meta">${h.urgency_label ? `<span class="badge${h.urgency === 'urgent' ? ' is-warm' : ' is-soft'}">${esc(h.urgency_label)}</span>` : ''}<span class="badge is-soft">${esc(h.subject)}</span><span>${esc(h.channel)}</span>${h.sender ? `<span>${esc(h.sender)}</span>` : ''}${h.time ? `<span>${esc(h.time)}</span>` : ''}${h.due ? `<span class="badge is-warm">截止 ${esc(h.due)}</span>` : ''}</div>
                ${h.body && h.body !== h.title ? `<p class="row-body">${esc(h.body)}</p>` : ''}
              </div>
              ${h.kind === 'notice' ? `<div class="row-acts"><button type="button" class="btn btn-primary" data-notice-act="accept" data-notice-id="${esc(h.id)}">加入今日</button><button type="button" class="btn btn-quiet" data-notice-act="dismiss" data-notice-id="${esc(h.id)}">忽略</button></div>` : ''}
            </div>
          `).join('')}</div>`
        : '<p class="small muted">近 48 小时暂未发现新的群作业或重要通知。</p>';
      body = `<div class="row-meta">${chs}${!ai && c.generated_at ? `<span class="small muted">更新于 ${esc(c.generated_at)}</span>` : ''}</div>${aiHTML}${hls}`;
    } else if (c.kind === 'link_note') {
      const safeU = safeHttpUrl(c.url);
      body = `
        <div class="script-box" data-link-card>
          <div class="row-meta" style="margin-bottom:6px">
            <span class="badge">${c.is_self_entry ? '🔗 家庭入口链接' : (c.readable ? '🔗 已读取网页标题' : '🔗 已识别链接')}</span>
            ${c.host ? `<span class="badge is-soft">${esc(c.host)}</span>` : ''}
            ${c.subject ? `<span class="badge is-soft">${esc(c.subject)}</span>` : ''}
          </div>
          <div><strong>${esc(c.title || '网页链接')}</strong></div>
          ${c.excerpt ? `<p class="small muted" style="margin:6px 0 0">${esc(c.excerpt)}</p>` : ''}
          ${safeU ? `<div class="small" style="margin-top:8px;word-break:break-all"><a href="${esc(safeU)}" target="_blank" rel="noopener noreferrer" style="color:var(--accent);text-decoration:underline">${esc(safeU)}</a></div>` : ''}
        </div>
      `;
    } else if (c.kind === 'quick_hints') {
      body = `<div class="asst-starters">${(c.examples || []).map((ex) => `<button type="button" class="starter-chip" data-starter-fill="${esc(ex)}">${esc(ex)}</button>`).join('')}</div>`;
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
        ${S.asst.err ? `<p class="asst-err" role="status">${esc(S.asst.err)}</p>` : ''}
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
    // Direct actions vs fill-and-focus templates (prevents accidental fake 42-15 AI calls!)
    const starters = [
      { label: '📣 汇总群通知', run: '汇总今天微信和QQ群通知' },
      { label: '📷 拍卷拆多题', photo: true },
      { label: '记错题模板', fill: '1. 数学 ；2. 英语 ' },
      { label: '回传纸卷结果', fill: '打印卷 做完了，独立全对' },
      { label: '记好表现', fill: '今天自己主动完成了' },
      { label: '今晚太累帮减量', run: '今晚孩子有点累，帮我减点量' },
    ];

    const banners = [];
    for (const al of alerts.slice(0, 4)) {
      banners.push(`<div class="alert-strip" data-source-alert><span>⚠️ ${esc(al)}</span><button type="button" class="btn btn-quiet" data-goto-tab="settings">去查看 ›</button></div>`);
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
    const olderTotal = d.tasks?.older_total ?? olderTasks.length;
    const doneTasks = d.tasks?.done || [];
    const dig = d.digest || { channels: [], highlights: [], today_message_count: 0, recent_48h_message_count: 0, unread_media_count: 0 };
    const notices = d.notices || [];
    const msgs = d.recent_messages || [];
    const psets = d.practice_sets || [];
    const dueReviews = d.due_reviews || [];
    const upcomingReviews = d.upcoming_reviews || [];
    const dueFsrs = d.due_fsrs || [];
    const activeChildName = d.child?.name || '当前孩子';
    const micSupported = Boolean(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

    function renderPracticeSetCard(ps) {
      const resps = ps.child_responses || {};
      const statusMap = {
        completed: ['已完成 ✓', 'badge'],
        submitted: ['已提交 · 待家长核对', 'badge is-warm'],
        needs_retry: ['还有卡点 · 保持难度再练', 'badge is-warm'],
        in_progress: ['孩子练习中', 'badge is-soft'],
        assigned: ['待孩子开始', 'badge is-soft'],
      };
      const [stLabel, stCls] = statusMap[ps.status] || ['进行中', 'badge is-soft'];
      const hasAnyAttempt = (ps.items || []).some((q) => {
        const r = resps[q.id] || {};
        return Boolean(r.answer || r.last_attempt || r.hints_used);
      });
      const prevRev = ps.parent_review;
      const pmeta = ps.meta || {};
      const pgrade = S.paperGrades[ps.id];

      const reviewItemsHTML = (ps.items || []).map((q, idx) => {
        const r = resps[q.id] || {};
        const childAns = r.answer || r.last_attempt || '';
        const verTxt = r.verified === 'auto_correct' ? '自动验算通过' : (r.verified === 'needs_retry' ? '曾试答待修改' : (r.done ? '待家长核对' : '尚未作答'));
        return `
          <div class="practice-q">
            <div class="practice-q-top">
              <span class="badge is-soft">${esc(q.stage_title || ('第 ' + (idx + 1) + ' 步 · ' + q.role_label))}</span>
              <span class="small muted">${esc(verTxt)}${r.hints_used ? ` · 用了 ${r.hints_used} 次提示` : ''}${r.attempts ? ` · 尝试 ${r.attempts} 次` : ''}</span>
            </div>
            <p>${esc(q.prompt)}</p>
            ${q.coach_question ? `<div class="small" style="margin-top:4px;color:#7a4b12"><strong>💬 家长引导问句：</strong>${esc(q.coach_question)}</div>` : ''}
            <div class="child-ans-box"><strong>孩子作答：</strong>${childAns ? esc(childAns) : '<span class="muted">（暂未填写）</span>'}</div>
            ${r.reflection ? `<div class="small muted" style="margin-top:4px">孩子自反思：${esc(r.reflection)}</div>` : ''}
            ${q.parent_reference ? `<div class="small" style="margin-top:4px;color:var(--accent)"><strong>🗝 家长核对参考：</strong>${esc(q.parent_reference)}</div>` : ''}
          </div>
        `;
      }).join('');

      const nextStepBox = (prevRev && prevRev.next_step) ? `
        <div class="script-box" data-next-step-box style="margin-top:8px">
          <div><strong>📅 下一步安排：</strong>${esc(prevRev.next_step.summary)}</div>
          ${prevRev.next_step.button_label && prevRev.next_step.record_id ? `
            <div class="row-acts" style="margin-top:6px">
              <button type="button" class="btn btn-primary" data-gen-practice="${prevRev.next_step.record_id}" data-gen-mode="${esc(prevRev.next_step.mode || '')}">${esc(prevRev.next_step.button_label)}</button>
            </div>
          ` : ''}
        </div>
      ` : '';

      const gradePreviewHTML = pgrade ? `
        <div class="script-box" data-paper-grade-box>
          <div><strong>📷 批改卷照片核对：</strong>${esc(pgrade.summary)}</div>
          ${pgrade.llm_error ? `<div class="alert-strip" style="margin:6px 0;padding:6px 10px;font-size:12.5px"><span>⚠️ ${esc(pgrade.llm_error)}</span><button type="button" class="btn btn-quiet" data-goto-tab="settings">去更新 API Key ›</button></div>` : ''}
          ${(pgrade.item_results || []).length ? `<div class="small muted" style="margin-top:4px">${pgrade.item_results.map((ir) => `${esc(ir.item_id)}: ${esc(ir.observed_answer || ir.note)} (${esc(ir.status)})`).join(' · ')}</div>` : ''}
          ${(!pgrade.verdict || pgrade.verdict === 'independent_pass') ? `
            <label class="small" style="display:flex;align-items:center;gap:6px;cursor:pointer;margin-top:8px">
              <input type="checkbox" data-oral-check-photo="${esc(ps.id)}">
              <strong>已请孩子口头讲一遍思路（照片只能看书面结果，标「独立做对」前请确认不是蒙的）</strong>
            </label>
          ` : ''}
          <div class="row-acts" style="margin-top:6px">
            ${pgrade.verdict === 'independent_pass' ? `
              <button type="button" class="btn btn-primary" data-review-pset="${esc(ps.id)}" data-verdict="independent_pass" data-oral-source="photo">✓ 确认「独立做对」并排日历</button>
              <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="helped_pass">💡 改标「提示后懂了」</button>
              <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="still_wrong">🔁 改标「还有卡点」</button>
            ` : (pgrade.verdict ? `
              <button type="button" class="btn btn-primary" data-review-pset="${esc(ps.id)}" data-verdict="${esc(pgrade.verdict)}">✓ 按照片建议一键回写并排日历</button>
            ` : `
              <button type="button" class="btn btn-primary" data-review-pset="${esc(ps.id)}" data-verdict="independent_pass" data-oral-source="photo">✓ 独立做对（排入日历）</button>
              <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="helped_pass">💡 提示后懂了（明日换新数）</button>
              <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="still_wrong">🔁 还有卡点（保难度再练）</button>
            `)}
          </div>
        </div>
      ` : '';

      return `
        <div class="row-item${ps.status === 'completed' ? ' is-done' : ''}" style="flex-direction:column;align-items:stretch" data-parent-pset="${esc(ps.id)}">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap">
            <div class="row-main">
              <div class="row-title">${esc(ps.title)}</div>
              <div class="row-meta">
                ${ps.short_code ? `<span class="badge is-soft">${esc(ps.short_code)}</span>` : ''}
                <span class="badge is-soft">${esc(ps.subject)}</span>
                <span class="${stCls}">${esc(stLabel)}</span>
                <span>${esc(ps.day)}</span>
                <span>进度：${ps.done_count} / ${ps.total_count} 题</span>
                ${ps.hints_used_total ? `<span>· 共用提示 ${ps.hints_used_total} 次</span>` : ''}
                ${prevRev ? `<span>· ${esc(prevRev.label)}</span>` : ''}
              </div>
              ${pmeta.adaptive_basis ? `<div class="small muted" style="margin-top:4px">🎯 ${esc(pmeta.adaptive_basis)}</div>` : ''}
            </div>
            <div class="row-acts">
              <button type="button" class="btn btn-quiet" data-paper-photo="${esc(ps.id)}">📷 拍回批改卷</button>
              <button type="button" class="btn btn-quiet" data-print-sheet="student" data-print-pset="${esc(ps.id)}">🖨 孩子空白卷</button>
              <button type="button" class="btn btn-quiet" data-print-sheet="parent" data-print-pset="${esc(ps.id)}">📋 家长15分钟小抄</button>
            </div>
          </div>
          ${gradePreviewHTML}
          ${nextStepBox}
          <details class="fold" style="margin-top:8px" ${ps.status === 'submitted' ? 'open' : ''}>
            <summary>${hasAnyAttempt ? '核对孩子作答、看 15 分钟引导小抄与回写日历' : '展开家长 15 分钟陪练小抄（含引导问句）或线下核对'}</summary>
            <div class="fold-body">
              <div class="small muted" style="background:var(--surface-soft);padding:6px 10px;border-radius:8px">⏱ <strong>约 15 分钟节奏</strong>：先带看例题 → 再引导练 → 最后独立做并自己检查。<strong>到点就停，没做完留到下一次。</strong></div>
              ${reviewItemsHTML}
              <label class="small" style="display:flex;align-items:center;gap:6px;cursor:pointer;padding-top:4px">
                <input type="checkbox" data-oral-check="${esc(ps.id)}" ${prevRev && prevRev.oral_explained ? 'checked' : ''}>
                <strong>已请孩子口头讲一遍思路（标「独立做对」前请确认不是蒙的）</strong>
              </label>
              <div class="row-acts" style="padding-top:2px">
                <button type="button" class="btn btn-primary" data-review-pset="${esc(ps.id)}" data-verdict="independent_pass">✓ 独立做对（排入日历）</button>
                <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="helped_pass">💡 提示后懂了（明日换新数）</button>
                <button type="button" class="btn" data-review-pset="${esc(ps.id)}" data-verdict="still_wrong">🔁 还有卡点（保难度再练）</button>
              </div>
            </div>
          </details>
        </div>
      `;
    }

    return `
      ${banners.join('')}

      <input type="file" id="paperReturnInput" accept="image/*,.heic,.heif" hidden>

      <section class="asst-hero" data-assistant-bar aria-label="拍照与语音交互小助手">
        <div class="asst-hero-sub">
          <span><strong>成长小助手</strong> · 正在为 <span class="badge">${esc(activeChildName)}</span> 记录 · 一拍多错题 + 语音/一句话</span>
          ${d.llm?.alert
            ? '<button type="button" class="badge is-warm" style="border:none;cursor:pointer" data-goto-tab="settings" data-llm-status-warn>⚠️ AI 密钥异常 · 点此更新</button>'
            : `<span class="small muted">${d.llm?.configured ? 'AI 识图出题就绪' : '本地极速模式'}</span>`}
        </div>
        <form class="asst-bar" data-asst-form>
          <input type="file" id="asstPhotoInput" accept="image/*,.heic,.heif,application/pdf" multiple hidden>
          <button type="button" class="asst-icon-btn" id="asstPhotoBtn" title="拍试卷、选照片或 PDF" aria-label="拍试卷、选照片或 PDF" ${S.asst.uploading ? 'disabled' : ''}>📷</button>
          <input type="text" class="asst-input" data-asst-input value="${esc(S.asst.text)}" maxlength="2000"
            placeholder="拍张整页试卷，或语音说一句（支持一次说多道错题、贴链接或回传打印卷）…" ${S.asst.busy ? 'disabled' : ''}>
          ${asrReady ? `<button type="button" class="asst-icon-btn${S.asst.recording ? ' is-rec' : ''}" id="asstMicBtn" title="${micSupported ? '点击录音转文字' : '局域网 HTTP 模式：点此聚焦并使用手机键盘语音输入'}" aria-label="语音输入">${S.asst.recording ? '⏹' : '🎙️'}</button>` : ''}
          <button type="submit" class="btn btn-primary asst-send" ${S.asst.busy ? 'disabled' : ''}>${S.asst.busy ? '整理中…' : '发送'}</button>
        </form>
        ${S.asst.attachments.length ? `
          <div class="asst-thumbs" data-asst-thumbs>
            ${S.asst.attachments.map((a) => `
              <div class="asst-thumb">
                ${a.mime === 'application/pdf' ? '<div style="display:flex;align-items:center;justify-content:center;height:100%;font-size:12px;font-weight:700;color:var(--accent)">PDF</div>' : `<img src="${esc(assetUrl(a.url))}" alt="${esc(a.name)}">`}
                <button type="button" data-rm-att="${esc(a.id)}" aria-label="移除原件">×</button>
              </div>
            `).join('')}
          </div>
        ` : ''}
        ${S.asst.reply ? '' : `<div class="asst-starters">${starters.map((st) => {
          if (st.photo) return `<button type="button" class="starter-chip" data-starter-photo>${esc(st.label)}</button>`;
          if (st.fill) return `<button type="button" class="starter-chip" data-starter-fill="${esc(st.fill)}">${esc(st.label)}</button>`;
          return `<button type="button" class="starter-chip" data-starter="${esc(st.run)}">${esc(st.label)}</button>`;
        }).join('')}</div>`}
        ${S.asst.err && !S.asst.reply ? `<p class="asst-err" role="status">${esc(S.asst.err)}</p>` : ''}
        ${renderAssistantReply()}
      </section>

      ${psets.length ? `
        <section class="card" data-assigned-practices>
          <div class="card-head">
            <h2 class="card-title">派给孩子的 15 分钟巩固练习 <span class="badge">${psets.length} 组</span></h2>
            <div class="row-acts">
              <button type="button" class="btn btn-quiet" data-print-sheet="student">🖨 打印空白卷</button>
              <button type="button" class="btn btn-quiet" data-print-sheet="parent">📋 家长15分钟小抄</button>
            </div>
          </div>
          <div class="item-list">
            ${psets.slice(0, 6).map(renderPracticeSetCard).join('')}
          </div>
        </section>
      ` : ''}

      ${(dueFsrs.length || dueReviews.length || upcomingReviews.length) ? `
        <section class="card" data-due-reviews>
          <div class="card-head">
            <h2 class="card-title">📅 家庭复习日历与到期轻复测 <span class="badge${(dueFsrs.length + dueReviews.length) ? ' is-warm' : ''}">${dueFsrs.length + dueReviews.length} 项今日 · ${upcomingReviews.length} 项后续日历</span></h2>
            ${dueReviews.length ? '<button type="button" class="btn btn-quiet" data-starter="今晚孩子有点累，帮我减点量">太累了？一键顺延</button>' : '<span class="small muted">核定后自动回写家庭复习日历</span>'}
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
                  <button type="button" class="btn btn-primary" data-gen-practice="${f.record_id}">出 15 分钟复测</button>
                </div>
              </div>
            `).join('')}
            ${dueReviews.map((r) => `
              <div class="row-item" data-cal-review-row>
                <div class="row-main">
                  <div class="row-title">${esc(r.title)}</div>
                  <div class="row-meta"><span class="badge is-warm">日历到期复习</span><span>${esc(r.day)} ${esc(r.start_time || '')}</span></div>
                  ${r.note ? `<p class="row-body small muted">${esc(r.note)}</p>` : ''}
                </div>
                ${r.review && r.review.record_id ? `<div class="row-acts"><button type="button" class="btn btn-primary" data-gen-practice="${r.review.record_id}">出 15 分钟复测</button></div>` : ''}
              </div>
            `).join('')}
            ${upcomingReviews.map((r) => `
              <div class="row-item" data-cal-upcoming-row>
                <div class="row-main">
                  <div class="row-title">${esc(r.title)}</div>
                  <div class="row-meta"><span class="badge">📅 日历后续复习 · ${esc(r.day)}</span><span>${esc(r.start_time || '19:00')}</span></div>
                  ${r.note ? `<p class="row-body small muted">${esc(r.note)}</p>` : ''}
                </div>
              </div>
            `).join('')}
          </div>
        </section>
      ` : ''}

      <section class="card" data-inbox-digest>
        <div class="card-head">
          <h2 class="card-title">📣 微信 &amp; QQ 群通知分层汇总 <span class="badge">今日 ${dig.today_message_count || 0} 条 · 近48h ${dig.recent_48h_message_count || 0} 条</span></h2>
          <button type="button" class="btn btn-quiet" id="refreshInboxBtn" ${S.refreshingInbox ? 'disabled' : ''}>${S.refreshingInbox ? '拉取整理中…' : '↻ 重新汇总'}</button>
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
        ${dig.unread_media_count ? `<div class="alert-strip" style="margin-bottom:10px"><span>📎 近 48 小时群内有 ${dig.unread_media_count} 条图片/文件原件尚未自动读图，请回微信/QQ群核对或转拍给小助手。</span></div>` : ''}
        ${(dig.highlights || []).length ? `
          <div class="item-list">
            ${dig.highlights.slice(0, 8).map((h) => `
              <div class="row-item">
                <div class="row-main">
                  <div class="row-title">${esc(h.title)}</div>
                  <div class="row-meta">
                    ${h.urgency_label ? `<span class="badge${h.urgency === 'urgent' ? ' is-warm' : ' is-soft'}">${esc(h.urgency_label)}</span>` : ''}
                    <span class="badge is-soft">${esc(h.subject)}</span>
                    <span>${esc(h.channel)}</span>
                    ${h.sender ? `<span>${esc(h.sender)}</span>` : ''}
                    ${h.time ? `<span>${esc(h.time)}</span>` : ''}
                    ${h.due ? `<span class="badge is-warm">截止 ${esc(h.due)}</span>` : ''}
                    ${h.media_unread ? '<span class="badge is-warm">📎 含群图片/文件未自动读图</span>' : ''}
                  </div>
                  ${h.body && h.body !== h.title ? `<p class="row-body">${esc(h.body)}</p>` : ''}
                  ${(h.attachments || []).length ? `<div class="photo-strip">${h.attachments.map((a) => `<a href="${esc(assetUrl(a.url))}" target="_blank" rel="noopener">${a.mime && a.mime.startsWith('image/') ? `<img src="${esc(assetUrl(a.url))}" alt="${esc(a.name)}">` : `<span class="small" style="padding:6px;display:block">📎 ${esc(a.name)}</span>`}</a>`).join('')}</div>` : ''}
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
        ${notices.length > 6 ? `
          <details class="fold" style="margin-top:10px">
            <summary>展开近 7 天待确认通知（共 ${dig.pending_notice_count || notices.length} 条）</summary>
            <div class="fold-body">
              ${notices.map((n) => `
                <div class="row-item">
                  <div class="row-main">
                    <div class="row-title">${esc(n.title)}</div>
                    <div class="row-meta"><span class="badge is-soft">${esc(n.subject)}</span>${n.due ? `<span class="badge is-warm">截止 ${esc(n.due)}</span>` : ''}<span>${esc(n.created)}</span></div>
                  </div>
                  <div class="row-acts">
                    <button type="button" class="btn btn-primary" data-notice-act="accept" data-notice-id="${esc(n.id)}">加入今日</button>
                    <button type="button" class="btn btn-quiet" data-notice-act="dismiss" data-notice-id="${esc(n.id)}">忽略</button>
                  </div>
                </div>
              `).join('')}
            </div>
          </details>
        ` : ''}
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
                  ${t.action ? `<p class="row-body">${linkifyEsc(t.action)}</p>` : ''}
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
            <summary>更早的历史归档事项（共 ${olderTotal} 项，已自动折叠不占今日清单）</summary>
            <div class="fold-body">
              ${olderTasks.map((t) => `
                <div class="row-item">
                  <div class="row-main">
                    <div class="row-title">${esc(t.title)}</div>
                    <div class="row-meta"><span class="badge is-soft">${esc(t.subject)}</span><span>${esc(t.effective_day ? ('记录/截止 ' + t.effective_day) : ('原截止 ' + (t.due || '历史归档')))}</span></div>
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
            ${wrong.map((w) => {
              const kc = w.knowledge_card || null;
              const lp = w.last_practice || null;
              const cr = w.calendar_review || null;
              return `
              <article class="row-item" style="flex-direction:column;align-items:stretch" data-wrong-card="${w.id}">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap">
                  <div class="row-main">
                    <div class="row-title">${esc(w.title)}</div>
                    <div class="row-meta">
                      <span class="badge is-soft">${esc(w.subject)}</span>
                      <span>${esc(w.day)}</span>
                      ${w.review_plan ? `<span class="badge${w.review_plan.due_now ? ' is-warm' : ''}">${esc(w.review_plan.stage_label || '按节奏复测')}</span>` : ''}
                      ${cr ? `<span class="badge">📅 日历复习 ${esc(cr.day)}</span>` : ''}
                      ${lp && lp.verdict_label ? `<span class="badge is-soft">上次：${esc(lp.verdict_label)}${lp.hints_used ? `（提示${lp.hints_used}次）` : ''}</span>` : ''}
                      ${(w.tags || []).map((t) => `<span class="badge is-soft">${esc(t)}</span>`).join('')}
                    </div>
                    ${w.review_plan && w.review_plan.reason ? `<p class="small muted" style="margin:4px 0 0">${esc(w.review_plan.reason)}</p>` : ''}
                    ${w.note ? `<p class="row-body">${linkifyEsc(w.note)}</p>` : ''}
                    ${(w.attachments || []).length ? `<div class="photo-strip">${w.attachments.map((a) => `<a href="${esc(assetUrl(a.url))}" target="_blank" rel="noopener"><img src="${esc(assetUrl(a.url))}" alt="${esc(a.name)}"></a>`).join('')}</div>` : ''}
                  </div>
                  <div class="row-acts">
                    <button type="button" class="btn btn-primary" data-gen-practice="${w.id}">出 15 分钟巩固题与小抄</button>
                  </div>
                </div>
                ${kc ? `
                  <details class="fold" style="margin-top:8px" data-knowledge-fold="${w.id}">
                    <summary>📖 打开知识点与前置概念：${esc(kc.concept)}</summary>
                    <div class="fold-body">
                      <div class="script-box">
                        <div><strong>对应知识点：</strong>${esc(kc.concept)}</div>
                        <div style="margin-top:4px"><strong>退回前置概念：</strong>${esc(kc.prereq_name)}</div>
                        ${kc.prereq_why ? `<div class="small muted" style="margin-top:2px">${esc(kc.prereq_why)}</div>` : ''}
                        ${kc.life_analogy ? `<div style="margin-top:6px"><strong>🌱 生活例子：</strong>${esc(kc.life_analogy)}</div>` : ''}
                        ${kc.micro_step ? `<div style="margin-top:6px"><strong>热身超小步：</strong>${esc(kc.micro_step)}</div>` : ''}
                        ${kc.check_prompt ? `<div class="small" style="margin-top:6px;color:var(--accent)"><strong>🎤 检核问句：</strong>${esc(kc.check_prompt)}</div>` : ''}
                      </div>
                    </div>
                  </details>
                ` : ''}
              </article>
            `;
            }).join('')}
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

      ${prog.length ? (() => {
        const cutoff30d = (() => {
          const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(d.today || '');
          if (!m) return '';
          const dtObj = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]) - 30);
          const y = dtObj.getFullYear();
          const mo = String(dtObj.getMonth() + 1).padStart(2, '0');
          const da = String(dtObj.getDate()).padStart(2, '0');
          return `${y}-${mo}-${da}`;
        })();
        const recentProg = cutoff30d ? prog.filter((r) => (r.day || '') >= cutoff30d) : prog;
        const archivedProg = cutoff30d ? prog.filter((r) => !r.day || r.day < cutoff30d) : [];
        const renderProgRow = (r) => `
          <div class="row-item">
            <div class="row-main">
              <div class="row-title">${esc(r.title)}</div>
              <div class="row-meta"><span class="badge is-soft">${esc(r.subject)} · ${esc(r.category)}</span><span>${esc(r.day)}</span></div>
              ${r.note ? `<p class="row-body">${linkifyEsc(r.note)}</p>` : ''}
            </div>
          </div>
        `;
        return `
          <section class="card">
            <div class="card-head">
              <h2 class="card-title">学习进展与自主探索 <span class="badge">近 30 天 ${recentProg.length} 条</span></h2>
              ${archivedProg.length ? `<span class="small muted">历史归档 ${archivedProg.length} 条</span>` : ''}
            </div>
            ${recentProg.length
              ? `<div class="item-list">${recentProg.slice(0, 15).map(renderProgRow).join('')}</div>`
              : '<p class="small muted">近 30 天暂无新记入的学习进展——可在首页「成长小助手」随口说一句好表现或拍张试卷照，随时开启新记录。</p>'}
            ${archivedProg.length ? `
              <details class="fold" style="margin-top:10px">
                <summary>展开更早的历史进展归档（${archivedProg.length} 条 · ${esc((archivedProg[0]?.day || '').slice(0, 7))} 等）</summary>
                <div class="fold-body">${archivedProg.slice(0, 20).map(renderProgRow).join('')}</div>
              </details>
            ` : ''}
          </section>
        `;
      })() : ''}
    `;
  }

  function renderSettingsTab() {
    const d = S.data;
    const sources = d.sources_health?.sources || [];
    const childName = d.child?.name || '当前孩子';
    const m = d.model || {};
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
          <h2 class="card-title">微信群 &amp; QQ 群自动采集状态</h2>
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
          <h2 class="card-title">语音转写、AI 引擎与账号</h2>
          ${d.auth_enabled ? '<button type="button" class="btn btn-quiet" id="parentLogoutBtn">退出家长登录</button>' : ''}
        </div>
        ${d.llm?.alert ? `<div class="alert-strip" style="margin-bottom:10px"><span>⚠️ ${esc(d.llm.alert)}</span></div>` : ''}
        <div class="row-meta" style="margin-bottom:10px">
          <span class="badge${d.asr?.configured ? '' : ' is-soft'}">本地语音转写 ASR：${d.asr?.configured ? '已就绪' : '未配置（可直接用系统语音输入法）'}</span>
          <span class="badge${d.llm?.alert ? ' is-warm' : (d.llm?.configured ? '' : ' is-soft')}">视觉识图与出题模型：${d.llm?.alert ? '鉴权/连接异常（需更新密钥）' : (d.llm?.configured ? (esc(m.model || '已就绪')) : '未配置（已启用本地脚手架）')}</span>
          <span class="badge is-soft">架构版本：v${esc(d.version || '2.3.1')}</span>
        </div>
        ${m.origin !== 'environment' ? `
          <details class="fold" ${d.llm?.alert ? 'open' : ''}>
            <summary>配置视觉识图与出题 AI 模型（密钥仅存本机 private/model.json）</summary>
            <form class="fold-body" data-model-form>
              <label class="small">接口地址（Base URL）<input type="text" inputmode="url" class="edit-mini" name="base_url" value="${esc(m.base_url || '')}" placeholder="https://api.openai.com/v1"></label>
              <label class="small">主模型名（视觉识图/出题）<input type="text" class="edit-mini" name="model" value="${esc(m.model || '')}" placeholder="gpt-4o / qwen-vl-max"></label>
              <label class="small">轻模型名（群通知/苏格拉底，可选）<input type="text" class="edit-mini" name="light_model" value="${esc(m.light_model || '')}" placeholder="可选"></label>
              <label class="small">API Key（留空保持原密钥不变）<input type="password" class="edit-mini" name="api_key" value="" placeholder="${m.has_api_key ? '已配置密钥（留空不修改）' : '填写 API Key'}"></label>
              <div class="row-acts">
                <button type="submit" class="btn btn-primary">保存模型配置</button>
                <button type="button" class="btn" id="testModelBtn">🔌 测试模型连接</button>
              </div>
              ${S.modelTestResult ? `<p class="${S.modelTestResult.ok ? 'asst-ok' : 'asst-err'}" role="status" data-model-test-result>${esc(S.modelTestResult.ok ? ('✓ ' + S.modelTestResult.message) : ('⚠️ ' + S.modelTestResult.error))}</p>` : ''}
            </form>
          </details>
        ` : `
          <p class="small muted">当前模型由环境变量管理。</p>
          <div class="row-acts" style="margin-top:8px"><button type="button" class="btn" id="testModelBtn">🔌 测试模型连接</button></div>
          ${S.modelTestResult ? `<p class="${S.modelTestResult.ok ? 'asst-ok' : 'asst-err'}" role="status" data-model-test-result>${esc(S.modelTestResult.ok ? ('✓ ' + S.modelTestResult.message) : ('⚠️ ' + S.modelTestResult.error))}</p>` : ''}
        `}
      </section>
    `;
  }

  function foldIdentity(el) {
    if (!el) return '';
    const pset = el.closest('[data-parent-pset]')?.dataset?.parentPset || '';
    const sum = (el.querySelector('summary')?.textContent || '').trim().slice(0, 40);
    return pset ? (pset + ':' + sum) : sum;
  }

  function render() {
    const root = $('appRoot');
    if (!root || !S.data) return;
    // Preserve any user-expanded <details> folds across state refreshes
    const openFolds = new Set();
    root.querySelectorAll('details[open]').forEach((d) => {
      const k = foldIdentity(d);
      if (k) openFolds.add(k);
    });
    if (S.tab === 'learning') root.innerHTML = renderLearningTab();
    else if (S.tab === 'settings') root.innerHTML = renderSettingsTab();
    else root.innerHTML = renderTodayTab();
    if (openFolds.size) {
      root.querySelectorAll('details').forEach((d) => {
        if (openFolds.has(foldIdentity(d))) d.open = true;
      });
    }
  }

  function renderLoadError(msg) {
    const root = $('appRoot');
    if (root) {
      root.innerHTML = `<div class="card"><p class="asst-err" role="status">${esc(msg)}</p><button type="button" class="btn btn-primary" data-retry-load>重新加载</button></div>`;
    }
  }

  // Event delegation
  document.addEventListener('click', async (ev) => {
    const t = ev.target.closest('button');
    if (!t) return;

    if (t.dataset.retryLoad !== undefined) {
      await withButtonBusy(t, '加载中…', async () => {
        try { await loadDay(); } catch (e) { toast(e.message); renderLoadError(e.message); }
      });
      return;
    }
    if (t.dataset.tab) { S.tab = t.dataset.tab; syncUrl(); renderHeader(); render(); return; }
    if (t.dataset.gotoTab) { S.tab = t.dataset.gotoTab; syncUrl(); renderHeader(); render(); return; }
    if (t.dataset.pickChild) {
      if (S.pickingChild || t.dataset.pickChild === S.childId) return;
      const prevChild = S.childId;
      S.pickingChild = true;
      S.childId = t.dataset.pickChild;
      syncUrl();
      renderHeader();
      try {
        S.asst.reply = null; S.asst.okMsg = ''; S.asst.err = ''; S.inviteUrl = '';
        await loadDay();
      } catch (e) {
        S.childId = prevChild;
        syncUrl();
        renderHeader();
        toast(e.message);
      } finally {
        S.pickingChild = false;
      }
      return;
    }
    if (t.id === 'asstPhotoBtn' || t.dataset.starterPhoto !== undefined) { $('asstPhotoInput')?.click(); return; }
    if (t.id === 'asstMicBtn') { await toggleVoiceRecord(); return; }
    if (t.dataset.rmAtt) { S.asst.attachments = S.asst.attachments.filter((a) => a.id !== t.dataset.rmAtt); render(); return; }
    if (t.dataset.starterFill) {
      S.tab = 'today'; renderHeader();
      S.asst.text = t.dataset.starterFill;
      S.asst.err = '';
      S.asst.okMsg = '';
      render();
      const inp = document.querySelector('[data-asst-input]');
      if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
      return;
    }
    if (t.dataset.starter) { S.tab = 'today'; renderHeader(); await askAssistant(t.dataset.starter); return; }
    if (t.id === 'refreshInboxBtn') {
      if (S.refreshingInbox) return;
      S.refreshingInbox = true; render();
      try {
        const res = await apiPost('/api/inbox/refresh', {});
        toast(res.processed ? `已新整理 ${res.processed} 条群消息，提炼 ${res.created} 条通知` : '微信/QQ 群通知已是最新');
        await loadDay();
      } catch (e) { toast(e.message); }
      finally { S.refreshingInbox = false; render(); }
      return;
    }
    if (t.dataset.deinkImg) {
      const bbox = t.dataset.deinkBbox ? t.dataset.deinkBbox.split(',').map(Number) : null;
      await withButtonBusy(t, '处理中…', async () => {
        try {
          S.asst.deinkedUrl = await generateDeinkedPreview(t.dataset.deinkImg, bbox);
          toast('已生成去红/蓝笔手写预览！');
          render();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.paperPhoto) {
      S.paperPhotoTarget = t.dataset.paperPhoto;
      $('paperReturnInput')?.click();
      return;
    }
    if (t.dataset.trConfirm !== undefined) { await confirmTranscriptAndGenerate(); return; }
    if (t.dataset.trAdd !== undefined) {
      const items = S.asst.reply?.card?.items;
      if (Array.isArray(items) && items.length < 6) {
        const synced = collectTranscriptFromDom();
        S.asst.reply.card.items = synced.map((x, i) => Object.assign({}, items[i] || {}, x));
        S.asst.reply.card.items.push({
          id: 't' + (S.asst.reply.card.items.length + 1),
          item_no: `第${S.asst.reply.card.items.length + 1}题`,
          subject: '数学', question_text: '', child_written: '', unclear_flag: false, unclear_note: '', bbox: [],
        });
        render();
      }
      return;
    }
    if (t.dataset.trDel !== undefined) {
      const idx = Number(t.dataset.trDel);
      const items = S.asst.reply?.card?.items;
      if (Array.isArray(items) && items.length > 1) {
        const synced = collectTranscriptFromDom();
        synced.splice(idx, 1);
        S.asst.reply.card.items = synced;
        render();
      }
      return;
    }
    if (t.dataset.confirm) { await confirmAssistant(t.dataset.confirm); return; }
    if (t.dataset.clearReply !== undefined) { S.asst.reply = null; S.asst.okMsg = ''; S.asst.err = ''; S.asst.deinkedUrl = ''; render(); return; }
    if (t.dataset.speak) { speakWord(t.dataset.speak, t.dataset.slow === '1'); return; }
    if (t.dataset.taskDone || t.dataset.taskReopen) {
      const id = t.dataset.taskDone || t.dataset.taskReopen;
      const st = t.dataset.taskDone ? '已完成' : '待跟进';
      await withButtonBusy(t, '保存中…', async () => {
        try {
          await apiPost('/api/task/status', { task_id: id, status: st });
          toast(st === '已完成' ? '已标记完成' : '已恢复待办');
          await loadDay();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.noticeAct) {
      const act = t.dataset.noticeAct;
      const nid = t.dataset.noticeId;
      await withButtonBusy(t, '处理中…', async () => {
        try {
          await apiPost('/api/notice/action', { item_id: nid, action: act });
          toast(act === 'accept' ? '已加入今日事项' : '已忽略');
          await loadDay();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.genPractice) {
      const rid = Number(t.dataset.genPractice);
      const mode = t.dataset.genMode || '';
      await withButtonBusy(t, '出题中…', async () => {
        try {
          const res = await apiPost('/api/practice/generate', { child_id: S.childId, record_id: rid, mode });
          toast(res.adaptive_basis ? `已生成 ${res.items_count} 道 15 分钟巩固题：${res.adaptive_basis}` : `已生成 ${res.items_count} 道巩固新题并派到孩子成长营地！`);
          S.tab = 'today'; syncUrl(); renderHeader();
          await loadDay();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.reviewPset && t.dataset.verdict) {
      const psetId = t.dataset.reviewPset;
      const verdict = t.dataset.verdict;
      const oralSelector = t.dataset.oralSource === 'photo'
        ? `[data-oral-check-photo="${psetId}"]`
        : `[data-oral-check="${psetId}"]`;
      const oralBox = document.querySelector(oralSelector) || document.querySelector(`[data-oral-check="${psetId}"]`);
      const oralChecked = Boolean(oralBox && oralBox.checked);
      if (verdict === 'independent_pass' && !oralChecked) {
        toast('先请孩子口头讲一遍思路并勾选上方确认，再标「独立做对」（确认不是蒙的）');
        if (oralBox) oralBox.focus();
        return;
      }
      await withButtonBusy(t, '回写中…', async () => {
        try {
          const res = await apiPost('/api/practice/review', {
            child_id: S.childId,
            practice_set_id: psetId,
            verdict,
            oral_explained: oralChecked,
          });
          delete S.paperGrades[psetId];
          toast((res.next_step && res.next_step.summary) ? res.next_step.summary : `已核定：${res.label}（已同步更新复习日历）`);
          await loadDay();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.motKey) {
      const mKey = t.dataset.motKey;
      const mVal = t.dataset.motVal;
      await withButtonBusy(t, '更新中…', async () => {
        try {
          const p = S.data?.motivation?.profile || {};
          const payload = {
            child_id: S.childId,
            curiosity_style: p.curiosity_style || 'why_first',
            structure_need: p.structure_need || 'step_by_step',
            social_energy: p.social_energy || 'teach_back',
            sensitivity_care: p.sensitivity_care || 'gentle_start',
            autonomy_pick: p.autonomy_pick || '自由阅读',
            [mKey]: mVal,
          };
          await apiPost('/api/motivation/profile', payload);
          toast('偏好已更新');
          await loadDay();
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.id === 'genInviteBtn') {
      await withButtonBusy(t, '生成中…', async () => {
        try {
          const res = await apiPost('/api/child/invite', { child_id: S.childId });
          const isLoop = location.hostname === '127.0.0.1' || location.hostname === 'localhost';
          S.inviteUrl = (isLoop && res.share_url) ? res.share_url : (location.origin + appUrl(res.path));
          render();
          toast('专属链接已生成');
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.id === 'revokeChildBtn') {
      await withButtonBusy(t, '吊销中…', async () => {
        try {
          await apiPost('/api/child/revoke', { child_id: S.childId });
          S.inviteUrl = '';
          render();
          toast('已停用并吊销该孩子的营地会话，随时可重新生成链接开启');
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.id === 'testModelBtn') {
      await withButtonBusy(t, '测试中…', async () => {
        try {
          const res = await apiPost('/api/settings/model/test', {});
          S.modelTestResult = res;
          toast(res.ok ? res.message : res.error);
          await loadDay();
        } catch (e) {
          S.modelTestResult = { ok: false, error: e.message };
          toast(e.message);
          render();
        }
      });
      return;
    }
    if (t.id === 'parentLogoutBtn') {
      await withButtonBusy(t, '退出中…', async () => {
        try {
          await apiPost('/api/parent/logout', {}, { 'X-Family-Login': '1' });
          location.href = appUrl('/login');
        } catch (e) { toast(e.message); }
      });
      return;
    }
    if (t.dataset.printSheet) { printWorksheet(t.dataset.printSheet, t.dataset.printPset || ''); return; }
    if (t.dataset.copyInvite !== undefined && S.inviteUrl) {
      try { await navigator.clipboard.writeText(S.inviteUrl); toast('已复制到剪贴板'); }
      catch { toast('请长按或选中上方链接复制'); }
    }
  });

  // Prevent Chinese IME Enter confirmation from prematurely submitting forms
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && (ev.isComposing || ev.keyCode === 229) && ev.target.matches('input[type="text"], input[type="url"]')) {
      ev.preventDefault();
    }
  });

  document.addEventListener('change', async (ev) => {
    const el = ev.target;
    if (el.id === 'asstPhotoInput') {
      const files = Array.from(el.files || []).slice(0, 4);
      for (const f of files) await uploadPhoto(f);
      el.value = '';
    } else if (el.id === 'paperReturnInput') {
      const f = (el.files || [])[0];
      const target = S.paperPhotoTarget;
      el.value = '';
      S.paperPhotoTarget = '';
      if (f && target) await uploadPaperReviewPhoto(target, f);
    } else if (el.dataset.toggleMistake !== undefined) {
      const idx = Number(el.dataset.toggleMistake);
      const ms = S.asst.reply?.card?.mistakes;
      if (ms && ms[idx]) {
        ms[idx].selected = el.checked;
        el.closest('[data-mistake-idx]')?.classList.toggle('is-dim', !el.checked);
      }
    } else if (el.dataset.editMSubj !== undefined) {
      const idx = Number(el.dataset.editMSubj);
      const ms = S.asst.reply?.card?.mistakes;
      if (ms && ms[idx]) ms[idx].subject = el.value;
    }
  });

  document.addEventListener('input', (ev) => {
    const el = ev.target;
    if (el.matches('[data-asst-input]')) S.asst.text = el.value;
    if (el.dataset.editMTitle !== undefined) {
      const idx = Number(el.dataset.editMTitle);
      const ms = S.asst.reply?.card?.mistakes;
      if (ms && ms[idx]) ms[idx].title = el.value;
    }
    if (el.dataset.editQPrompt !== undefined) {
      const [mIdx, qIdx] = el.dataset.editQPrompt.split(':').map(Number);
      const ms = S.asst.reply?.card?.mistakes;
      if (ms && ms[mIdx] && ms[mIdx].practice_items && ms[mIdx].practice_items[qIdx]) {
        ms[mIdx].practice_items[qIdx].prompt = el.value;
      }
    }
  });

  document.addEventListener('submit', async (ev) => {
    if (ev.target.matches('[data-asst-form]')) {
      ev.preventDefault();
      await askAssistant();
    } else if (ev.target.matches('[data-model-form]')) {
      ev.preventDefault();
      const btn = ev.target.querySelector('button[type="submit"]');
      const fd = new FormData(ev.target);
      const obj = {};
      for (const [k, v] of fd.entries()) obj[k] = String(v || '').trim();
      await withButtonBusy(btn, '保存中…', async () => {
        try {
          await apiPost('/api/settings/model', obj);
          S.modelTestResult = null;
          toast('AI 模型配置已保存，请点击「测试模型连接」验证接口是否可用');
          await loadDay();
        } catch (e) { toast(e.message); }
      });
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

  // Global safety net: never let an unexpected runtime error fail silently
  window.addEventListener('error', () => {
    toast('页面刚才遇到一点小异常，可重试或刷新页面');
  });
  window.addEventListener('unhandledrejection', () => {
    toast('刚才的操作未完成，请重试或刷新页面');
  });

  loadDay().catch((e) => {
    toast(e.message);
    renderLoadError(e.message);
  });
})();
