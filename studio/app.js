/* Local Learning Studio (v1.0). Plain JS, no build step, no external resources.
 * Every string from the backend is rendered with textContent (never innerHTML).
 * Auth: HttpOnly session cookie + X-ULT-Studio header (see backend/studio.py). */
(function () {
  'use strict';
  const view = document.getElementById('view');
  const TZ = -new Date().getTimezoneOffset(); // minutes east of UTC

  // ------------------------------------------------------------ helpers
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k === 'style') { // CSSOM, not the style attribute: CSP style-src 'self' blocks inline style attributes
        for (const decl of String(v).split(';')) { const [p, val] = decl.split(':'); if (p && val) e.style.setProperty(p.trim(), val.trim()); }
      }
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (k === 'href') { if (/^(#\/|https:\/\/www\.(udemy|youtube|coursera)\.(com|org)\/)/.test(v)) e.setAttribute('href', v); }
      else e.setAttribute(k, v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
    // v2.0.1 accessibility: a control without a visible label gets its placeholder as accessible name
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName) && !e.hasAttribute('aria-label') && e.getAttribute('placeholder')) e.setAttribute('aria-label', e.getAttribute('placeholder'));
    return e;
  }
  const fmt = (t) => { if (t == null) return '--:--'; t = Math.max(0, Math.floor(t)); const hh = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60;
    return (hh ? `${hh}:${String(m).padStart(2, '0')}` : String(m).padStart(2, '0')) + ':' + String(s).padStart(2, '0'); };
  const date = (s) => (s ? new Date(s * 1000).toLocaleString('tr-TR') : '—');
  const pct = (x) => (x == null ? '—' : `%${Math.round(x * 100)}`);
  const state = (text, err) => h('div', { class: 'state' + (err ? ' err' : '') }, text);
  const loading = () => state('Yükleniyor…');

  class ApiError extends Error {}
  // Requests belong to the page that started them: navigating aborts them, so a slow response
  // from the previous page can never draw over the new one.
  let navCtl = new AbortController();
  const FRIENDLY = { 401: 'Oturum yok ya da süresi doldu', 403: 'Bu işleme izin verilmiyor', 404: 'Kayıt bulunamadı', 409: 'Çakışma ya da iptal',
    413: 'Gönderilen veri çok büyük', 415: 'Desteklenmeyen içerik türü', 422: 'Girdi doğrulanamadı', 429: 'Çok fazla istek; bir dakika sonra tekrar deneyin',
    500: 'Beklenmeyen sunucu hatası (Güvenlik → hata raporları)', 502: 'Yerel model hatası', 503: 'Servis şu an meşgul ya da kapalı', 504: 'Zaman aşımı' };
  let pending = 0;
  async function api(path, opts = {}) {
    pending += 1;
    const slow = setTimeout(startProgress, 800);
    try { return await apiInner(path, opts); } finally { pending -= 1; clearTimeout(slow); }
  }
  // v2.0.1: long requests show the progress of model jobs (live captions come first) with a cancel button
  let progTimer = null;
  const STATE_TR = { queued: 'sırada', generating: 'üretiyor', preempted: 'altyazı için duraklatıldı' };
  async function pollProgress() {
    const box = document.getElementById('llmprog');
    if (!box) return;
    let jobs = [];
    try { const r = await fetch('/api/os/llm/jobs', { credentials: 'same-origin', headers: { 'X-ULT-Studio': '1' } }); if (r.ok) jobs = (await r.json()).jobs; } catch (_) { /* offline */ }
    const active = jobs.filter((j) => ['queued', 'generating', 'preempted'].includes(j.state));
    if (!active.length && pending === 0) { clearInterval(progTimer); progTimer = null; box.replaceChildren(); box.hidden = true; return; }
    box.hidden = !active.length;
    box.replaceChildren(...active.map((j) => h('div', { class: 'job' }, h('b', { text: j.title }), ` · ${STATE_TR[j.state] || j.state} · ${j.tokens} token`,
      j.preemptions ? ` · ${j.preemptions} kez canlı altyazıya yer açtı` : '', ` · ${Math.round(j.elapsed_s)} sn`,
      h('button', { class: 'btn small', onclick: async () => { await fetch(`/api/os/llm/jobs/${j.id}/cancel`, { method: 'POST', credentials: 'same-origin', headers: { 'X-ULT-Studio': '1', 'Content-Type': 'application/json' }, body: '{}' }); pollProgress(); } }, 'İptal'))));
  }
  function startProgress() { if (!progTimer) { pollProgress(); progTimer = setInterval(pollProgress, 1000); } }
  async function apiInner(path, opts = {}) {
    const init = { method: opts.method || 'GET', credentials: 'same-origin', headers: { 'X-ULT-Studio': '1' }, signal: navCtl.signal };
    if (opts.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    const ct = r.headers.get('content-type') || '';
    const data = ct.includes('json') ? await r.json().catch((e) => { if (init.signal.aborted) throw e; return null; }) : await r.text();
    if (init.signal.aborted) throw new DOMException('navigation changed', 'AbortError');
    if (!r.ok) {
      const raw = (data && data.error && data.error.message) || `HTTP ${r.status}`;
      const e = new ApiError(FRIENDLY[r.status] ? `${FRIENDLY[r.status]} (${raw})` : raw);
      e.status = r.status; e.code = data && data.error && data.error.code; e.details = data && data.error && data.error.details;
      if (r.status === 401) showLogin();
      throw e;
    }
    return data;
  }
  function showLogin() {
    view.replaceChildren(h('div', { class: 'card' }, h('h3', { text: 'Oturum yok' }),
      h('p', {}, 'Studio\'ya güvenlik için yalnızca eklentiden girilir: tarayıcıdaki eklenti simgesi → ', h('b', { text: 'Studio\'yu aç' }), '.'),
      h('p', { class: 'muted small', text: 'Erişim anahtarı (token) bu sayfaya hiç gönderilmez; eklenti tek kullanımlık bir giriş kodu kullanır.' })));
  }
  function lessonLink(l, t) {
    const p = l.platform, path = l.url_path;
    if (!path) return null;
    if (p === 'udemy') return `https://www.udemy.com${path}${t != null ? `?start=${Math.floor(t)}` : ''}`;
    if (p === 'youtube') return `https://www.youtube.com${path}${t != null ? `&t=${Math.floor(t)}s` : ''}`;
    if (p === 'coursera') return `https://www.coursera.org${path}`;
    return null;
  }
  const LABEL_CLASS = { SOURCE_EXTRACTED: 'b-src_ex', SOURCE_PARAPHRASED: 'b-src_pa', AI_EXPLANATION: 'b-ai', UNVERIFIED: 'b-unv' };
  const badge = (l) => (l ? h('span', { class: `badge ${LABEL_CLASS[l] || ''}`, title: l, text: l }) : null);
  function table(cols, rows) {
    return h('div', { class: 'tablewrap' }, h('table', {}, h('thead', {}, h('tr', {}, cols.map((c) => h('th', { text: c })))),
      h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c) => h('td', {}, c)))))));
  }
  let navSeq = 0;
  async function guard(fn) {
    const seq = navSeq;
    view.replaceChildren(loading());
    try { await fn(); } catch (e) {
      if (e.status === 401 || e.name === 'AbortError' || seq !== navSeq) return; // a newer page owns the view
      view.replaceChildren(state(`Hata: ${e.message}`, true));
    }
  }
  function download(name, text, type) {
    const a = h('a', { download: name });
    a.href = URL.createObjectURL(new Blob([text], { type }));
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }
  async function lessonsSelect(onPick, selected) {
    const { lessons } = await api('/api/library/lessons');
    const sel = h('select', { 'aria-label': 'Ders', onchange: (e) => onPick(Number(e.target.value)) },
      h('option', { value: '', text: lessons.length ? 'Ders seçin…' : 'Kayıtlı ders yok' }),
      lessons.map((l) => h('option', { value: l.id, text: `${l.title || l.external_id} (${l.platform})`, selected: l.id === selected ? 'selected' : null })));
    return sel;
  }

  // -------------------------------------------------------------- pages
  const pages = {};

  pages.overview = () => guard(async () => {
    const [st, lib, plan, jobs] = await Promise.all([api('/api/status'), api('/api/library/lessons'),
      api(`/api/study/plan?tz_offset_min=${TZ}`), api('/api/library/notes-jobs?limit=5')]);
    const g = st.gpu || {};
    const running = jobs.jobs.filter((j) => ['queued', 'running', 'paused'].includes(j.status));
    view.replaceChildren(
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Model' }), h('div', { class: 'big', text: st.model.loaded ? 'Hazır' : 'Yüklü değil' }),
          h('div', { class: 'muted small', text: `${st.model.name} · ${st.model.size_vram_mib || '—'} MiB VRAM · Ollama ${st.ollama.version || '—'}` })),
        h('div', { class: 'card' }, h('h3', { text: 'GPU' }), h('div', { class: 'big', text: g.memory_used_mib != null ? `${g.memory_used_mib} / ${g.memory_total_mib} MiB` : '—' }),
          h('div', { class: 'muted small', text: g.temperature_c != null ? `${g.temperature_c} °C · kullanım %${g.utilization_pct}` : 'nvidia-smi yok' })),
        h('div', { class: 'card' }, h('h3', { text: 'Bugün tekrar' }), h('div', { class: 'big', text: String(plan.due_now + plan.later_today) }),
          h('div', { class: 'muted small' }, h('a', { href: '#/review', text: 'Günlük tekrara git →' }))),
        h('div', { class: 'card' }, h('h3', { text: 'Kütüphane' }), h('div', { class: 'big', text: `${lib.stats.lessons} ders` }),
          h('div', { class: 'muted small', text: `${lib.stats.segments} transkript satırı · ${lib.stats.lecture_notes} not · ${lib.stats.user_notes} kişisel not` }))),
      h('h2', { text: 'Son dersler' }),
      lib.lessons.length ? table(['Ders', 'Platform', 'Satır', 'İzleme', 'Not'], lib.lessons.slice(0, 8).map((l) => [
        h('a', { href: `#/lesson/${l.id}`, text: l.title || l.external_id }), l.platform, String(l.segments),
        `${Math.round(l.watch_seconds / 60)} dk`, l.notes_status || '—'])) : state('Henüz ders yok. Eklentiyle bir ders izleyin; transkript otomatik kaydedilir.'),
      h('h2', { text: 'Çalışan işler' }),
      running.length ? table(['İş', 'Ders', 'Durum', 'İlerleme'], running.map((j) => [String(j.id), j.title || j.external_id, j.status, progressText(j.progress)]))
        : state('Çalışan not işi yok.'));
  });

  function progressText(p) {
    if (!p) return '—';
    const parts = [p.phase, p.chunks_total ? `parça ${p.chunks_done || 0}/${p.chunks_total}` : null, p.checks_total ? `kontrol ${p.checks_done || 0}/${p.checks_total}` : null,
      p.preempted ? `${p.preempted} önalım` : null, p.waiting ? `bekliyor: ${p.waiting}` : null];
    return parts.filter(Boolean).join(' · ');
  }

  pages.library = () => guard(async () => {
    const { lessons } = await api('/api/library/lessons');
    if (!lessons.length) { view.replaceChildren(state('Kütüphane boş. Eklentiyle bir ders izlediğinizde burada görünür.')); return; }
    const q = h('input', { type: 'search', placeholder: 'Ders ya da kurs ara…' });
    const box = h('div');
    const render = () => {
      const f = q.value.toLowerCase();
      const groups = new Map();
      for (const l of lessons) {
        if (f && !`${l.title} ${l.course_slug} ${l.course_title || ''}`.toLowerCase().includes(f)) continue;
        const k = `${l.platform} · ${l.course_title || l.course_slug}`;
        if (!groups.has(k)) groups.set(k, []);
        groups.get(k).push(l);
      }
      box.replaceChildren(...[...groups].map(([k, ls]) => h('div', { class: 'card', style: 'margin:10px 0' }, h('h3', { text: k }),
        table(['Ders', 'Süre', 'Satır', 'İzleme', 'Notlar'], ls.map((l) => [h('a', { href: `#/lesson/${l.id}`, text: l.title || l.external_id }),
          fmt(l.duration_s), String(l.segments), `${Math.round(l.watch_seconds / 60)} dk`, l.notes_status || '—'])))));
      if (!groups.size) box.replaceChildren(state('Eşleşen ders yok.'));
    };
    q.addEventListener('input', render);
    render();
    view.replaceChildren(h('div', { class: 'row' }, q), box);
  });

  pages.lesson = (id, tab = 'detail') => guard(async () => {
    const l = await api(`/api/library/lessons/${Number(id)}`);
    const tabs = [['detail', 'Ders'], ['transcript', 'Transkript'], ['notes', 'Notlar'], ['mine', 'Kişisel notlar']];
    const link = lessonLink(l);
    const head = h('div', {}, h('h2', { text: l.title || `Ders ${l.external_id}` }),
      h('div', { class: 'muted', text: `${l.platform} · ${l.course_title || l.course_slug} · ${fmt(l.duration_s)} · izleme ${Math.round(l.watch_seconds / 60)} dk · ${l.segments.length} satır` }),
      h('div', { class: 'tabs' }, tabs.map(([k, t]) => h('a', { href: `#/lesson/${l.id}/${k}`, class: k === tab ? 'on' : null, text: t }))));
    const body = h('div');
    view.replaceChildren(head, body);
    if (tab === 'detail') {
      const st = await api(`/api/study/lessons/${l.id}/status`);
      body.append(h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Ders' }), link ? h('a', { href: link, target: '_blank', rel: 'noreferrer', text: 'Platformda aç ↗' }) : h('span', { class: 'muted', text: 'Bağlantı yok (yerel dosya ya da genel site)' })),
        h('div', { class: 'card' }, h('h3', { text: 'Notlar' }), h('div', { text: l.notes ? l.notes.status : 'yok' }),
          h('button', { class: 'btn', onclick: async () => { await api(`/api/library/lessons/${l.id}/notes`, { method: 'POST', body: { regenerate: !!(l.notes && l.notes.status === 'done') } }); location.hash = `#/lesson/${l.id}/notes`; } },
            l.notes && l.notes.status === 'done' ? 'Yeniden üret' : 'Notları üret')),
        h('div', { class: 'card' }, h('h3', { text: 'Öğrenme durumu' }), h('div', { class: 'big', text: pct(st.mastery) }),
          h('div', { class: 'muted small', text: `${st.cards} kart · quiz ${pct(st.quiz_accuracy)} · ${st.note}` }))),
        h('div', { class: 'row' }, h('button', { class: 'btn danger', onclick: async () => {
          if (!confirm('Bu ders, transkripti, notları, kartları ve quizleri kalıcı olarak silinsin mi?')) return;
          await api(`/api/library/lessons/${l.id}`, { method: 'DELETE' }); location.hash = '#/library';
        } }, 'Dersi sil')));
    } else if (tab === 'transcript') {
      if (!l.segments.length) { body.append(state('Transkript yok.')); return; }
      const q = h('input', { type: 'search', placeholder: 'Transkriptte ara…' });
      const list = h('div');
      const render = () => {
        const f = q.value.toLowerCase();
        const segs = l.segments.filter((s) => !f || s.en.toLowerCase().includes(f) || (s.tr || '').toLowerCase().includes(f));
        list.replaceChildren(table(['Zaman', 'İngilizce / Türkçe'], segs.map((s) => [
          link ? h('a', { href: lessonLink(l, s.start), target: '_blank', rel: 'noreferrer', text: fmt(s.start) }) : fmt(s.start),
          h('div', {}, h('div', { text: s.en }), s.tr ? h('div', { class: 'tr', text: s.tr }) : null)])));
      };
      q.addEventListener('input', render);
      render();
      body.append(h('div', { class: 'row' }, q), list);
    } else if (tab === 'notes') {
      renderNotes(l, body);
    } else {
      const input = h('input', { type: 'text', maxlength: '2000', placeholder: 'Yeni kişisel not (0. saniyeye)…' });
      body.append(h('div', { class: 'row' }, input, h('button', { class: 'btn primary', onclick: async () => {
        if (!input.value.trim()) return;
        await api(`/api/library/lessons/${l.id}/user-notes`, { method: 'POST', body: { t: 0, text: input.value } });
        pages.lesson(l.id, 'mine');
      } }, 'Ekle')),
      l.user_notes.length ? table(['Zaman', 'Not', ''], l.user_notes.map((n) => [fmt(n.t), n.text,
        h('button', { class: 'btn danger', onclick: async () => { await api(`/api/library/user-notes/${n.id}`, { method: 'DELETE' }); pages.lesson(l.id, 'mine'); } }, 'Sil')]))
        : state('Kişisel not yok. Video izlerken popup\'tan da ekleyebilirsiniz.'));
    }
  });

  function renderNotes(l, body) {
    const n = l.notes;
    if (!n) { body.append(state('Bu ders için not üretilmedi.')); return; }
    if (n.status !== 'done') { body.append(state(`Not işi: ${n.status} ${n.error || ''}`)); return; }
    const c = n.content || {};
    const exp = h('div', { class: 'row' },
      h('button', { class: 'btn', onclick: async () => download(`ders-${l.external_id}.md`, await api(`/api/library/lessons/${l.id}/export.md`), 'text/markdown') }, 'Markdown indir'));
    body.append(exp);
    if (c.labels_version) body.append(h('p', { class: 'muted small' }, 'Etiketler: ', badge('SOURCE_EXTRACTED'), ' birebir · ', badge('SOURCE_PARAPHRASED'),
      ' kaynakta bulundu + kontrol edildi · ', badge('AI_EXPLANATION'), ' transkriptte yok · ', badge('UNVERIFIED'), ' doğrulanamadı'));
    if (c.summary) body.append(h('div', { class: 'card' }, h('h3', { text: 'Özet' }), h('p', {}, c.summary, badge(c.summary_label))));
    const sec = (title, items, fn) => { if (items && items.length) body.append(h('div', { class: 'card', style: 'margin:10px 0' }, h('h3', { text: title }), h('ul', {}, items.map(fn)))); };
    const ev = (x) => (x && x.evidence ? h('div', { class: 'ev', text: `↳ ${fmt(x.evidence.t)} “${x.evidence.text}”` }) : null);
    const txt = (x) => (typeof x === 'string' ? x : x.text);
    sec('Öğrenme hedefleri', c.objectives, (x) => h('li', {}, txt(x), badge(x.label), ev(x)));
    sec('Önemli noktalar', c.key_points, (x) => h('li', {}, `[${fmt(x.t)}] ${x.text}`, badge(x.label), ev(x)));
    sec('Kavramlar', c.concepts, (x) => h('li', {}, h('b', { text: x.name }), `: ${x.explanation}`, badge(x.label), ev(x)));
    sec('Teknik terimler', c.terms, (x) => h('li', {}, `${x.en} → ${x.tr}`, badge(x.label)));
    sec('Formüller', c.formulas, (x) => h('li', {}, `${x.meaning}: `, h('code', { text: x.latex }), badge(x.label), ev(x)));
    sec('Kod', c.code, (x) => h('li', {}, h('pre', { text: x.code }), badge(x.label)));
    sec('Yapay zekâ açıklamaları (transkriptte yok, doğrulanmadı)', c.ai_explanations, (x) => h('li', {}, `${x.topic}: ${x.text}`, badge('AI_EXPLANATION')));
    sec('Doğrulanamayan öğeler', c.unverified, (x) => h('li', { class: 'muted' }, `${x.category}: ${x.text} — ${x.reason}`, badge('UNVERIFIED')));
  }

  pages.ask = () => guard(async () => {
    const q = h('input', { type: 'search', maxlength: '500', placeholder: 'Derslerime ve belgelerime sor… (ör. PID denetleyicide integral terimi ne işe yarar?)' });
    const gen = h('input', { type: 'checkbox' });
    const out = h('div');
    const ask = async () => {
      if (q.value.trim().length < 2) return;
      out.replaceChildren(state('Yerel model cevaplıyor (yalnızca bulunan kaynaklardan)…'));
      try {
        const r = await api('/api/knowledge/ask', { method: 'POST', body: { question: q.value, include_general: gen.checked } });
        const parts = [h('div', { class: 'card' }, h('h3', { text: 'Derslerinizden' }),
          !r.found ? h('p', { class: 'muted', text: 'Kütüphanenizde bu konuda kayıt bulunamadı. Kaynak uydurulmadı.' })
            : r.insufficient ? h('p', { class: 'muted', text: 'Bulunan kayıtlar soruyu cevaplamaya yetmiyor; model kaynak gösteremedi.' })
              : h('p', {}, r.course_answer, h('span', { class: 'badge b-src_pa', text: `Kaynak ${r.citations.map((c) => `[${c}]`).join(' ')}` })))];
        if (r.general_knowledge) parts.push(h('div', { class: 'card', style: 'margin-top:10px' }, h('h3', { text: 'Modelin genel bilgisi (derslerde yok, doğrulanmadı)' }), h('p', { text: r.general_knowledge })));
        if (r.sources.length) parts.push(h('h3', { text: 'Kaynaklar' }), sourcesTable(r.sources));
        parts.push(h('p', { class: 'muted small', text: `${r.ms} ms${r.keywords ? ` · arama kelimeleri: ${r.keywords}` : ''}` }));
        out.replaceChildren(...parts);
      } catch (e) { out.replaceChildren(state(`Hata: ${e.message}`, true)); }
    };
    q.addEventListener('keydown', (e) => { if (e.key === 'Enter') ask(); });
    view.replaceChildren(h('div', { class: 'row' }, q, h('button', { class: 'btn primary', onclick: ask }, 'Sor')),
      h('label', { class: 'muted small' }, gen, ' modelin genel bilgisini de ayrı bölümde göster'), out);
  });

  function sourcesTable(src) {
    return table(['#', 'Kaynak', 'Metin'], src.map((s) => [s.n ? `[${s.n}]` : '',
      s.kind === 'lesson' ? h('a', { href: `#/lesson/${s.lesson_id}/transcript`, text: `${s.source_title} · ${s.t_label}` }) : `📄 ${s.source_title}`,
      h('div', {}, h('div', { text: s.text.slice(0, 500) }), s.tr ? h('div', { class: 'tr', text: s.tr.slice(0, 300) }) : null)]));
  }

  pages.documents = () => guard(async () => {
    const { documents } = await api('/api/knowledge/documents');
    const file = h('input', { type: 'file', 'aria-label': 'Belge dosyası', accept: '.md,.txt,.py,.cpp,.hpp,.h,.c,.js,.ts,.yaml,.yml,.xml,.launch,.pdf' });
    const msg = h('p', { class: 'muted small' });
    file.addEventListener('change', async () => {
      const f = file.files[0];
      if (!f) return;
      const isPdf = /\.pdf$/i.test(f.name);
      const body = { title: f.name, kind: isPdf ? 'pdf' : /\.(md|markdown)$/i.test(f.name) ? 'markdown' : /\.txt$/i.test(f.name) ? 'text' : 'code' };
      if (isPdf) {
        const b = new Uint8Array(await f.arrayBuffer()); let bin = '';
        for (let i = 0; i < b.length; i += 0x8000) bin += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
        body.pdf_b64 = btoa(bin);
      } else body.text = await f.text();
      try { const r = await api('/api/knowledge/documents', { method: 'POST', body }); msg.textContent = `Eklendi: ${f.name} (${r.chunks} parça)`; pages.documents(); }
      catch (e) { msg.textContent = `Eklenemedi: ${e.code === 'duplicate_document' ? 'aynı içerik zaten ekli' : e.message}`; }
    });
    const q = h('input', { type: 'search', placeholder: 'Belgelerde ve derslerde ara…' });
    const res = h('div');
    q.addEventListener('keydown', async (e) => {
      if (e.key !== 'Enter' || !q.value.trim()) return;
      res.replaceChildren(loading());
      try { const r = await api(`/api/knowledge/search?q=${encodeURIComponent(q.value)}`); res.replaceChildren(r.hits.length ? sourcesTable(r.hits) : state('Eşleşme yok.')); }
      catch (err) { res.replaceChildren(state(`Hata: ${err.message}`, true)); }
    });
    view.replaceChildren(h('div', { class: 'row' }, file, msg),
      h('p', { class: 'muted small', text: 'Belgeler yalnızca bu bilgisayarda saklanır; içerikleri modele talimat olarak değil veri olarak verilir.' }),
      documents.length ? table(['Belge', 'Tür', 'Parça', 'Eklenme', ''], documents.map((d) => [d.title, d.kind, String(d.chunks), date(d.created_at),
        h('button', { class: 'btn danger', onclick: async () => { if (confirm(`"${d.title}" silinsin mi?`)) { await api(`/api/knowledge/documents/${d.id}`, { method: 'DELETE' }); pages.documents(); } } }, 'Sil')]))
        : state('Belge yok. Markdown, metin, kod ya da PDF ekleyebilirsiniz.'),
      h('h2', { text: 'Ara' }), h('div', { class: 'row' }, q), res);
  });

  pages.review = () => guard(async () => {
    const [due, plan] = await Promise.all([api('/api/study/due?limit=50'), api(`/api/study/plan?tz_offset_min=${TZ}`)]);
    const max = Math.max(1, ...plan.next_days.map((d) => d.count));
    const days = h('div', { class: 'card' }, h('h3', { text: 'Önümüzdeki 7 gün (yerel saat)' }),
      h('div', { class: 'days' }, plan.next_days.map((d) => h('div', { title: `${d.day === 0 ? 'bugün' : `+${d.day} gün`}: ${d.count}`, style: `height:${Math.round(100 * d.count / max)}%` }))),
      h('div', { class: 'muted small', text: `Şimdi ${plan.due_now} · bugün daha ${plan.later_today} · ${plan.next_days.map((d) => d.count).join(' / ')}` }));
    const area = h('div');
    view.replaceChildren(days, h('h2', { text: `Tekrar (${due.cards.length})` }), area);
    let i = 0;
    const next = () => {
      const c = due.cards[i];
      if (!c) { area.replaceChildren(state('Bugünlük tekrar bitti.')); return; }
      const back = h('div', { class: 'back', text: c.back, hidden: 'hidden' });
      const rates = h('div', { class: 'row', hidden: 'hidden' }, [['Tekrar', 1], ['Zor', 2], ['İyi', 3], ['Kolay', 4]].map(([t, r]) =>
        h('button', { class: 'btn', onclick: async () => { await api(`/api/study/cards/${c.id}/review`, { method: 'POST', body: { rating: r } }); i++; next(); } }, t)));
      const show = h('button', { class: 'btn primary', onclick: () => { back.hidden = false; rates.hidden = false; show.hidden = true; } }, 'Cevabı göster');
      area.replaceChildren(h('div', { class: 'card flash' }, h('div', { class: 'muted small', text: `${c.lesson_title || c.external_id} · ${c.kind} · ${i + 1}/${due.cards.length}` }),
        h('div', { class: 'front', text: c.front }), back, show, rates));
    };
    next();
  });

  pages.cards = (lid) => guard(async () => {
    const sel = await lessonsSelect((v) => { location.hash = `#/cards/${v}`; }, Number(lid));
    const out = h('div');
    view.replaceChildren(h('div', { class: 'row' }, sel, lid ? h('button', { class: 'btn primary', onclick: async () => {
      try { const r = await api(`/api/study/lessons/${lid}/cards`, { method: 'POST', body: {} }); alert(`${r.added} yeni kart`); pages.cards(lid); }
      catch (e) { alert(e.code === 'no_notes' ? 'Önce bu dersin notlarını üretin.' : e.message); }
    } }, 'Doğrulanmış notlardan kart oluştur') : null), out);
    if (!lid) { out.append(state('Bir ders seçin.')); return; }
    const { cards } = await api(`/api/study/lessons/${lid}/cards`);
    out.append(cards.length ? table(['Ön', 'Arka', 'Tür', 'Sonraki tekrar', 'Tekrar', 'Unutma', 'Kararlılık (gün)'], cards.map((c) => [c.front, c.back, c.kind,
      date(c.due), String(c.reps), String(c.lapses), c.stability ? c.stability.toFixed(1) : '—'])) : state('Bu derste kart yok.'));
  });

  pages.quiz = (lid) => guard(async () => {
    const sel = await lessonsSelect((v) => { location.hash = `#/quiz/${v}`; }, Number(lid));
    const area = h('div');
    view.replaceChildren(h('div', { class: 'row' }, sel, lid ? h('button', { class: 'btn primary', onclick: () => makeQuiz(lid, area) }, 'Quiz üret') : null), area,
      h('h2', { text: 'Yanlış cevaplar' }), await wrongList());
    if (!lid) area.append(state('Bir ders seçin; sorular yalnızca o dersin transkriptinden ve kaynak alıntısıyla üretilir.'));
  });

  async function makeQuiz(lid, area) {
    area.replaceChildren(state('Quiz hazırlanıyor (yerel model)…'));
    let q;
    try { q = await api(`/api/study/lessons/${lid}/quiz`, { method: 'POST', body: {} }); } catch (e) { area.replaceChildren(state(`Üretilemedi: ${e.message}`, true)); return; }
    area.replaceChildren(h('p', { class: 'muted', text: `${q.items.length} soru · transkriptte dayanağı olmayan ${q.dropped} soru atıldı` }));
    q.items.forEach((it, i) => {
      const fb = h('div', { class: 'small' });
      const reveal = (r) => fb.replaceChildren(h('b', { text: r.correct ? '✓ Doğru ' : '✗ Yanlış ' }), r.model_answer ? `Örnek cevap: ${r.model_answer} ` : (r.explanation || ''),
        h('div', { class: 'ev', text: `Kaynak ${fmt(r.t)}: “${r.source}”` }));
      const card = h('div', { class: 'card', style: 'margin:10px 0' }, h('div', { class: 'front', text: `${i + 1}. ${it.question}` }));
      if (it.type === 'mcq') {
        it.options.forEach((o, j) => card.append(h('button', { class: 'btn opt', onclick: async (e) => {
          const r = await api(`/api/study/quizzes/${q.quiz_id}/answers`, { method: 'POST', body: { item: i, choice: j } });
          card.querySelectorAll('.opt').forEach((b, k) => { b.disabled = true; if (k === r.answer_index) b.classList.add('right'); });
          if (!r.correct) e.target.classList.add('wrong');
          reveal(r);
        } }, o)));
      } else {
        const ans = h('div', { class: 'back', text: `Örnek cevap: ${it.model_answer}`, hidden: 'hidden' });
        const grade = h('div', { class: 'row', hidden: 'hidden' }, [['Doğru bildim', true], ['Bilemedim', false]].map(([t, ok]) =>
          h('button', { class: 'btn', onclick: async () => reveal(await api(`/api/study/quizzes/${q.quiz_id}/answers`, { method: 'POST', body: { item: i, self_correct: ok } })) }, t)));
        card.append(h('button', { class: 'btn', onclick: (e) => { e.target.hidden = true; ans.hidden = false; grade.hidden = false; } }, 'Cevabımı düşündüm, örnek cevabı göster'), ans, grade,
          h('div', { class: 'muted small', text: 'Açık uçlu cevabı siz değerlendirirsiniz; model sizi notlamaz.' }));
      }
      card.append(fb);
      area.append(card);
    });
  }

  async function wrongList() {
    const { answers } = await api('/api/study/wrong?limit=30');
    return answers.length ? table(['Ders', 'Soru', 'Seçtiğiniz', 'Doğru cevap', 'Kaynak'], answers.map((a) => [a.title || a.external_id, a.question,
      a.chosen || (a.graded_by === 'self' ? '(kendi değerlendirmeniz)' : '—'), a.correct_answer || '—', `${fmt(a.t)} “${a.source.slice(0, 120)}”`]))
      : state('Yanlış cevap yok.');
  }

  pages.analytics = () => guard(async () => {
    const [{ lessons }, hist] = await Promise.all([api('/api/library/lessons'), api('/api/study/history?limit=200')]);
    const sts = await Promise.all(lessons.slice(0, 30).map((l) => api(`/api/study/lessons/${l.id}/status`).then((s) => [l, s])));
    const measured = sts.filter(([, s]) => s.mastery != null);
    const byRating = [1, 2, 3, 4].map((r) => hist.reviews.filter((x) => x.rating === r).length);
    view.replaceChildren(
      h('p', { class: 'muted', text: 'Öğrenme durumu = quiz başarısı + tekrar performansı (FSRS) + öz değerlendirme. Bir yetkinlik ya da sınav notu değildir; izleme süresi tek başına sayılmaz.' }),
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Ölçülen ders' }), h('div', { class: 'big', text: `${measured.length} / ${lessons.length}` })),
        h('div', { class: 'card' }, h('h3', { text: 'Son 200 tekrar' }), h('div', { class: 'big', text: String(hist.reviews.length) }),
          h('div', { class: 'muted small', text: `Tekrar ${byRating[0]} · Zor ${byRating[1]} · İyi ${byRating[2]} · Kolay ${byRating[3]}` }))),
      h('h2', { text: 'Dersler' }),
      sts.length ? table(['Ders', 'Öğrenme durumu', 'Quiz', 'Hatırlama', 'Öz değerlendirme', 'Kart (bekleyen)'], sts.map(([l, s]) => [
        h('a', { href: `#/lesson/${l.id}`, text: l.title || l.external_id }),
        h('div', {}, s.mastery != null ? h('div', { class: 'bar' }, h('i', { style: `width:${Math.round(s.mastery * 100)}%` })) : null, s.mastery != null ? `${pct(s.mastery)} (${s.mastery_inputs.join('+')})` : 'ölçüm yok'),
        `${pct(s.quiz_accuracy)} (${s.quiz_answers})`, pct(s.retention_now), s.self_assessment ? `${s.self_assessment}/5` : '—', `${s.cards} (${s.due})`])) : state('Ders yok.'),
      h('h2', { text: 'Son tekrarlar' }),
      hist.reviews.length ? table(['Zaman', 'Kart', 'Ders', 'Puan', 'Sonraki aralık'], hist.reviews.slice(0, 30).map((r) => [date(r.at), r.front, r.title || '—',
        ['', 'Tekrar', 'Zor', 'İyi', 'Kolay'][r.rating], `${r.log.interval_days ?? '—'} gün`])) : state('Henüz tekrar yok.'));
  });

  pages.glossary = () => guard(async () => {
    const [learned, g] = await Promise.all([api('/api/study/terms'), api('/api/glossary')]);
    const q = h('input', { type: 'search', placeholder: 'Terim ara…' });
    const box = h('div');
    const all = (g.categories || []).flatMap((c) => c.terms.map((t) => ({ ...t, cat: c.label || c.id })));
    const render = () => {
      const f = q.value.toLowerCase();
      const L = learned.terms.filter((t) => !f || `${t.en} ${t.tr}`.toLowerCase().includes(f));
      const G = all.filter((t) => !f || `${t.en} ${t.tr}`.toLowerCase().includes(f)).slice(0, 300);
      box.replaceChildren(h('h2', { text: `Derslerinizde geçen terimler (${L.length})` }),
        L.length ? table(['İngilizce', 'Türkçe', 'Dersler'], L.map((t) => [t.en, t.tr, h('div', {}, t.lessons.map((x) => h('div', {}, h('a', { href: `#/lesson/${x.lesson_id}/transcript`, text: `${x.title} · ${fmt(x.t)}` }))))]))
          : state('Henüz yok: notlarda SOURCE_EXTRACTED etiketli terimler burada toplanır.'),
        h('h2', { text: `Çeviri sözlüğü (data/glossary.json, ${G.length})` }), table(['İngilizce', 'Türkçe', 'Kategori'], G.map((t) => [t.en, t.tr, t.cat])));
    };
    q.addEventListener('input', render);
    render();
    view.replaceChildren(h('div', { class: 'row' }, q), box);
  });

  let sysTimer = null;
  pages.system = () => {
    const tick = async () => {
      try {
        const s = await api('/api/system');
        if (location.hash !== '#/system') return;
        const m = s.memory_mib, g = s.gpu || {};
        const meter = (used, total) => h('div', { class: 'bar' }, h('i', { style: `width:${total ? Math.min(100, Math.round(100 * used / total)) : 0}%` }));
        view.replaceChildren(h('div', { class: 'grid' },
          h('div', { class: 'card' }, h('h3', { text: 'CPU' }), h('div', { class: 'big', text: s.loadavg[0].toFixed(2) }), h('div', { class: 'muted small', text: `yük ortalaması (1/5/15 dk: ${s.loadavg.join(' / ')}) · ${s.cpu_count} iş parçacığı` })),
          h('div', { class: 'card' }, h('h3', { text: 'RAM' }), h('div', { class: 'big', text: `${m.MemTotal - m.MemAvailable} / ${m.MemTotal} MiB` }), meter(m.MemTotal - m.MemAvailable, m.MemTotal), h('div', { class: 'muted small', text: `backend ${s.backend_rss_mib} MiB` })),
          h('div', { class: 'card' }, h('h3', { text: 'GPU / VRAM' }), h('div', { class: 'big', text: g.memory_used_mib != null ? `${g.memory_used_mib} / ${g.memory_total_mib} MiB` : '—' }),
            g.memory_total_mib ? meter(g.memory_used_mib, g.memory_total_mib) : null, h('div', { class: 'muted small', text: g.temperature_c != null ? `${g.temperature_c} °C · %${g.utilization_pct} · ${g.name || ''}` : 'nvidia-smi yok' })),
          h('div', { class: 'card' }, h('h3', { text: 'Disk' }), h('div', { class: 'big', text: `${s.disk_free_gib} GiB boş` }), h('div', { class: 'muted small', text: `toplam ${s.disk_total_gib} GiB` })),
          h('div', { class: 'card' }, h('h3', { text: 'Whisper' }), h('div', { class: 'big', text: s.asr.loaded || 'yüklü değil' }), h('div', { class: 'muted small', text: `${s.asr.device || '—'} ${s.asr.compute_type || ''} · RTF ${s.asr.counters.rtf ?? '—'} · OOM ${s.asr.counters.oom}` })),
          h('div', { class: 'card' }, h('h3', { text: 'GPU kuyruğu' }), h('div', { class: 'big', text: `${s.queue.busy_slots} meşgul` }), h('div', { class: 'muted small', text: `bekleyen canlı ${s.queue.waiting.live} · ön çeviri ${s.queue.waiting.prefetch} · önalım ${s.queue.preemptions} · not işi ${s.notes_jobs_running}` }))),
        h('p', { class: 'muted small', text: `3 sn'de bir yenilenir · ${new Date().toLocaleTimeString('tr-TR')}` }));
      } catch (e) { if (e.status !== 401) view.replaceChildren(state(`Hata: ${e.message}`, true)); }
    };
    view.replaceChildren(loading());
    tick();
    sysTimer = setInterval(tick, 3000);
  };

  pages.jobs = () => guard(async () => {
    const [{ jobs }, asr, st] = await Promise.all([api('/api/library/notes-jobs?limit=50'), api('/api/asr/status'), api('/api/status')]);
    view.replaceChildren(h('h2', { text: 'Not işleri' }),
      jobs.length ? table(['#', 'Ders', 'Durum', 'Kaynak', 'İlerleme', 'Güncelleme', ''], jobs.map((j) => [String(j.id), j.title || j.external_id, j.status + (j.error ? ` (${j.error})` : ''),
        j.origin, progressText(j.progress), date(j.updated_at),
        ['queued', 'running', 'paused'].includes(j.status) ? h('button', { class: 'btn danger', onclick: async () => { await api(`/api/library/notes/${j.id}`, { method: 'DELETE' }); setTimeout(pages.jobs, 500); } }, 'İptal') : '']))
        : state('Not işi yok.'),
      h('h2', { text: 'GPU kuyruğu' }), h('pre', { text: JSON.stringify(st.queue, null, 2) }),
      h('h2', { text: 'Ses tanıma oturumları' }),
      Object.keys(asr.sessions || {}).length ? h('pre', { text: JSON.stringify(asr.sessions, null, 2) }) : state('Etkin ses tanıma yok (yalnızca popup\'tan siz başlatırsınız).'));
  });

  pages.settings = () => guard(async () => {
    const s = await api('/api/settings/public');
    view.replaceChildren(h('p', { class: 'muted', text: 'Backend ayarları salt okunur gösterilir; değiştirmek için .env dosyası (README → Ayarlar) ve yeniden başlatma. Eklenti ayarları popup\'tadır.' }),
      table(['Ayar', 'Değer'], Object.entries(s).map(([k, v]) => [h('code', { text: k }), String(v)])),
      h('h2', { text: 'Görünüm' }), h('div', { class: 'row' }, ['auto', 'light', 'dark'].map((t) => h('button', { class: 'btn', onclick: () => setTheme(t) }, { auto: 'Sistem', light: 'Açık', dark: 'Koyu' }[t]))));
  });

  pages.security = () => guard(async () => {
    const s = await api('/api/security');
    const isoBox = h('div', {}, h('div', { class: 'state', text: 'Yalıtım sondası çalışıyor…' }));
    const rl = s.rate_limits;
    view.replaceChildren(
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Bağlantı' }), h('div', { text: s.bind }), h('div', { class: 'muted small', text: `İzinli Host: ${s.allowed_hosts.join(', ')}` })),
        h('div', { class: 'card' }, h('h3', { text: 'Erişim anahtarı' }), h('div', { text: `parmak izi ${s.token_fingerprint}` }), h('div', { class: 'muted small', text: 'Anahtarın kendisi hiçbir sayfada gösterilmez. Rotasyon: ./token.sh --rotate --yes' })),
        h('div', { class: 'card' }, h('h3', { text: 'Studio oturumları' }), h('div', { class: 'big', text: String(s.studio_sessions) }), h('div', { class: 'muted small', text: `bu istek: ${s.auth}` }))),
      h('h2', { text: 'İzinli kaynaklar (Origin)' }), h('pre', { text: s.allowed_origins.join('\n') }),
      h('h2', { text: 'Hız sınırları (60 sn pencere)' }), table(['Kategori', 'Sınır', 'Kullanılan', 'Engellenen'], Object.entries(rl.limits).map(([k, v]) => [k, String(v), String(rl.used[k] || 0), String(rl.blocked[k] || 0)])),
      h('h2', { text: 'İstek boyutu sınırları (bayt)' }), table(['Yol', 'Sınır'], Object.entries(s.body_limits).map(([k, v]) => [k, String(v)])),
      h('p', { class: 'muted small', text: `Ollama: ${s.ollama_url} · uzak Ollama: ${s.remote_ollama_allowed ? 'İZİNLİ' : 'kapalı'}` }),
      h('div', { class: 'row' },
        h('button', { class: 'btn', onclick: async () => { await api('/api/studio/logout', { method: 'POST', body: {} }); showLogin(); } }, 'Bu oturumu kapat'),
        h('button', { class: 'btn danger', onclick: async () => { if (confirm('Tüm Studio oturumları kapatılsın mı?')) { await api('/api/security/studio-logout-all', { method: 'POST', body: {} }); showLogin(); } } }, 'Tüm Studio oturumlarını kapat')),
      h('p', { class: 'muted small', text: 'Veri silme: Ders → "Dersi sil" (transkript, notlar, kartlar, quizler); Belgeler → "Sil". Tüm veriler data/ klasöründedir; yedek: ./backup.sh.' }),
      h('h2', { text: 'Kod çalıştırma yalıtımı' }), isoBox);
    // v2.0.1: kernel isolation probe (seccomp + Landlock); runs once per backend start, so it is loaded after the page
    const LABEL = { inet_socket: 'İnternet soketi', unix_socket: 'Unix soketi', read_home: 'Ev dizinini okuma', read_etc: '/etc/passwd okuma',
      write_home: 'Ev dizinine yazma', write_project: 'Proje dizinine yazma', exec: 'Program çalıştırma (exec)', fork: 'Süreç çatallama (fork)',
      subprocess: 'Alt süreç', write_tmp: 'Geçici dizine yazma', import_stdlib: 'Standart kütüphane', thread: 'İş parçacığı', numpy: 'numpy' };
    try {
      const iso = await api('/api/os/sandbox/isolation');
      fill(isoBox,
        h('div', { class: iso.verified ? 'notice' : 'state err', text: iso.verified
          ? `Doğrulandı: çekirdek yalıtımı (seccomp + Landlock ABI ${iso.landlock_abi}) uygulanıyor; kullanıcı kodu yalnızca bu yalıtımla çalışır.`
          : 'Yalıtım doğrulanamadı: kullanıcı kodu çalıştırılmaz (kapalı başarısızlık).' }),
        table(['Deneme', 'Sonuç'], Object.keys(LABEL).filter((k) => k in iso).map((k) => [LABEL[k], String(iso[k])])),
        h('p', { class: 'muted small', text: `Alternatifler: bwrap — ${(iso.alternatives || {}).bwrap || '?'}; firejail — ${(iso.alternatives || {}).firejail || '?'}. Ayrıntı: docs/SANDBOX_ISOLATION.md` }));
    } catch (e) { fill(isoBox, h('div', { class: 'state err', text: `Yalıtım durumu alınamadı: ${e.message}` })); }
  });

  pages.debug = () => guard(async () => {
    const [health, st] = await Promise.all([fetch('/health').then((r) => r.json()), api('/api/status')]);
    view.replaceChildren(h('h2', { text: '/health' }), h('pre', { text: JSON.stringify(health, null, 2) }),
      h('h2', { text: '/api/status' }), h('pre', { text: JSON.stringify(st, null, 2) }),
      h('p', { class: 'muted small', text: 'Eklenti tarafı teşhis: popup → Teşhis paneli. Udemy DOM teşhisi: tools/udemy_caption_probe.js.' }));
  });

  // ------------------------------------------------ v1.1+: module API (window.Studio)
  // Module pages live in /studio/modules/*.js and register themselves here.
  const leaveHooks = [];
  const PROV = { user: 'Kullanıcı', source: 'Kaynaklı', imported: 'İçe aktarıldı', model: 'Model (doğrulanmadı)', computed: 'Hesaplandı', scenario: 'Senaryo' };
  const PROV_CLASS = { user: '', source: 'b-src_ex', imported: 'b-unv', model: 'b-ai', computed: 'b-src_pa', scenario: 'b-ai' };
  const provBadge = (p) => (p ? h('span', { class: `badge ${PROV_CLASS[p] || ''}`, title: PROV[p] || p, text: PROV[p] || p }) : null);
  const schemaCache = {};
  let fieldSeq = 0;
  async function schemaOf(module) {
    if (!schemaCache[module]) schemaCache[module] = await api(`/api/os/${module}/schema`);
    return schemaCache[module];
  }
  function resolveRef(schema, prop) {
    if (prop && prop.$ref) return schema.$defs[prop.$ref.split('/').pop()];
    if (prop && prop.anyOf) { const nn = prop.anyOf.filter((x) => x.type !== 'null'); if (nn.length === 1) return { ...resolveRef(schema, nn[0]), nullable: true, title: prop.title, default: prop.default }; }
    return prop;
  }
  // A form generated from the entity's JSON schema. Complex values (lists of objects, dicts) are edited as JSON.
  function entityForm(module, kind, info, initial, onSaved, hidden = {}) {
    const schema = info.schema;
    const props = schema.properties || {};
    const required = new Set(schema.required || []);
    const inputs = {};
    const errs = {};
    const rows = [];
    for (const [name, raw] of Object.entries(props)) {
      if (name in hidden) continue;
      const p = resolveRef(schema, raw) || {};
      const v = initial ? initial[name] : (raw.default !== undefined ? raw.default : p.default);
      let el;
      const label = h('label', { class: 'small muted', text: `${name}${required.has(name) ? ' *' : ''}` });
      if (p.enum) {
        el = h('select', {}, (p.nullable ? [h('option', { value: '', text: '—' })] : []).concat(p.enum.map((x) => h('option', { value: x, text: x, selected: x === v ? 'selected' : null }))));
        el._get = () => (el.value === '' ? null : el.value);
      } else if (p.type === 'boolean') {
        el = h('input', { type: 'checkbox' }); el.checked = !!v; el._get = () => el.checked;
      } else if (p.type === 'integer' || p.type === 'number') {
        el = h('input', { type: 'text', inputmode: 'decimal', value: v == null ? '' : String(v) });
        el._get = () => { const t = el.value.trim().replace(',', '.'); if (t === '') return null; const n = Number(t); return Number.isNaN(n) ? t : n; };
      } else if (p.type === 'array' && p.items && (resolveRef(schema, p.items) || {}).type === 'string' && !(resolveRef(schema, p.items) || {}).enum) {
        el = h('input', { type: 'text', value: Array.isArray(v) ? v.join(', ') : '', placeholder: 'virgülle ayırın' });
        el._get = () => el.value.split(',').map((x) => x.trim()).filter(Boolean);
      } else if (p.type === 'array' || p.type === 'object') {
        el = h('textarea', { rows: '4' }); el.value = v == null ? (p.type === 'array' ? '[]' : '{}') : JSON.stringify(v, null, 1);
        el._get = () => { try { return JSON.parse(el.value || 'null'); } catch (_) { return el.value; } };
      } else if ((p.maxLength || 0) > 300 || ['text', 'notes', 'description', 'assumptions', 'body'].includes(name)) {
        el = h('textarea', { rows: '3' }); el.value = v == null ? '' : String(v); el._get = () => el.value;
      } else {
        el = h('input', { type: 'text', value: v == null ? '' : String(v) });
        el._get = () => (el.value === '' && p.nullable ? null : el.value);
      }
      const fid = `f${++fieldSeq}`;
      el.id = fid; label.setAttribute('for', fid);
      if (required.has(name)) el.setAttribute('aria-required', 'true');
      const errEl = h('div', { class: 'field-err small', id: `${fid}-err`, role: 'alert' });
      el.setAttribute('aria-describedby', `${fid}-err`);
      inputs[name] = el; errs[name] = errEl;
      rows.push(h('div', { class: 'field' }, label, el, errEl));
    }
    const msg = h('div', { class: 'small' });
    const save = h('button', { class: 'btn primary', type: 'button', onclick: async () => {
      const body = { ...hidden };
      for (const [k, el] of Object.entries(inputs)) { const val = el._get(); if (!(val === null && !initial && !required.has(k))) body[k] = val; }
      save.disabled = true; msg.textContent = 'Kaydediliyor…'; msg.className = 'small muted';
      for (const [k, el] of Object.entries(errs)) { el.textContent = ''; inputs[k].removeAttribute('aria-invalid'); }
      try {
        const res = initial ? await api(`/api/os/${module}/e/${kind}/${initial.id}`, { method: 'PUT', body })
          : await api(`/api/os/${module}/e/${kind}`, { method: 'POST', body });
        msg.textContent = 'Kaydedildi.'; formEl.dataset.dirty = '0'; onSaved && onSaved(res);
      } catch (e) {
        const general = [];
        for (const d of e.details || []) { // field-level messages next to the field
          const field = (d.loc || []).find((x) => x in errs);
          if (field) { errs[field].textContent = d.msg; inputs[field].setAttribute('aria-invalid', 'true'); } else general.push(`${(d.loc || []).join('.')}: ${d.msg}`);
        }
        msg.textContent = `Hata: ${e.message}${general.length ? ' — ' + general.join('; ') : ''}`; msg.className = 'small err-text';
      }
      save.disabled = false;
    } }, initial ? 'Güncelle' : 'Ekle');
    const formEl = h('div', { class: 'form card', 'data-dirty': '0', oninput: () => { formEl.dataset.dirty = '1'; } },
      h('div', { class: 'fgrid' }, rows), h('div', { class: 'row' }, save,
        h('button', { class: 'btn', type: 'button', onclick: () => { if (formEl.dataset.dirty !== '1' || confirm('Kaydedilmemiş değişiklikler silinsin mi?')) formEl.remove(); } }, 'Vazgeç'), msg));
    return formEl;
  }
  const cellText = (v) => (v == null ? '—' : Array.isArray(v) ? v.map((x) => (typeof x === 'object' ? JSON.stringify(x) : x)).join(', ') : typeof v === 'object' ? JSON.stringify(v) : String(v));
  // Generic list + create/edit/delete for one entity kind.
  async function crud(container, { module, kind, filters = {}, hidden = {}, columns, title, onOpen, emptyText }) {
    const sc = await schemaOf(module);
    const info = sc.kinds[kind];
    const cols = columns || info.list_columns || [];
    const formBox = h('div', {});
    const listBox = h('div', {});
    const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v != null)).toString();
    async function load() {
      const { items } = await api(`/api/os/${module}/e/${kind}${qs ? '?' + qs : ''}`);
      listBox.replaceChildren(items.length ? table(['Ad', ...cols, 'Kaynak', ''], items.map((it) => [
        onOpen ? h('button', { class: 'linkbtn', onclick: () => onOpen(it), text: it.title }) : it.title,
        ...cols.map((c) => cellText(it[c])), provBadge(it.provenance),
        h('span', { class: 'row nowrap' },
          h('button', { class: 'btn small', onclick: () => { formBox.replaceChildren(entityForm(module, kind, info, it, () => { formBox.replaceChildren(); load(); }, hidden)); formBox.scrollIntoView({ block: 'nearest' }); } }, 'Düzenle'),
          h('button', { class: 'btn small danger', onclick: async () => { if (confirm(`"${it.title}" silinsin mi? Bağlı alt kayıtlar da silinir.`)) { try { await api(`/api/os/${module}/e/${kind}/${it.id}`, { method: 'DELETE' }); load(); } catch (e) { alert(e.message); } } } }, 'Sil'))]))
        : state(emptyText || `Henüz ${info.label || kind} yok.`));
    }
    const csvIn = h('input', { type: 'file', accept: '.csv,text/csv', 'aria-label': `${info.label || kind} CSV dosyası`, class: 'visually-hidden' });
    csvIn.addEventListener('change', async () => {
      const f = csvIn.files[0]; if (!f) return;
      const note = h('div', { class: 'state', text: 'CSV doğrulanıyor…' }); formBox.replaceChildren(note);
      try {
        const r = await api(`/api/os/${module}/import-csv`, { method: 'POST', body: { kind, csv: await f.text(), parent: hidden } });
        formBox.replaceChildren(h('div', { class: 'notice', text: `${r.imported} kayıt eklendi ("içe aktarıldı" etiketiyle; öncesinde yedek alındı).` })); load();
      } catch (e) { formBox.replaceChildren(h('div', { class: 'state err' }, `CSV eklenmedi: ${e.message}`, (e.details || []).length ? h('ul', {}, e.details.slice(0, 10).map((d) => h('li', { text: typeof d === 'string' ? d : JSON.stringify(d) }))) : null)); }
      csvIn.value = '';
    });
    container.append(h('div', { class: 'row' }, title ? h('h2', { text: title }) : null,
      h('button', { class: 'btn', onclick: () => formBox.replaceChildren(entityForm(module, kind, info, null, () => { formBox.replaceChildren(); load(); }, hidden)) }, `+ ${info.label || kind}`),
      h('button', { class: 'btn', title: 'Şablonlar: templates/import/', onclick: () => csvIn.click() }, 'CSV içe aktar'), csvIn),
    formBox, listBox);
    await load();
    return { reload: load };
  }
  // Minimal SVG line chart (no external library; CSP-safe).
  function lineChart(series, { width = 640, height = 220, xLabel = '', yLabel = '', logX = false } = {}) {
    const NS = 'http://www.w3.org/2000/svg';
    const el = (t, a) => { const e = document.createElementNS(NS, t); for (const [k, v] of Object.entries(a || {})) e.setAttribute(k, v); return e; };
    const pts = series.flatMap((s) => s.points).filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]) && (!logX || p[0] > 0));
    const svg = el('svg', { viewBox: `0 0 ${width} ${height}`, class: 'chart', role: 'img' });
    if (!pts.length) return svg;
    const fx = (x) => (logX ? Math.log10(x) : x);
    let [x0, x1] = [Math.min(...pts.map((p) => fx(p[0]))), Math.max(...pts.map((p) => fx(p[0])))];
    let [y0, y1] = [Math.min(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[1]))];
    if (x0 === x1) x1 = x0 + 1; if (y0 === y1) { y0 -= 1; y1 += 1; }
    const m = { l: 52, r: 10, t: 10, b: 30 };
    const sx = (x) => m.l + (fx(x) - x0) / (x1 - x0) * (width - m.l - m.r);
    const sy = (y) => height - m.b - (y - y0) / (y1 - y0) * (height - m.t - m.b);
    svg.append(el('line', { x1: m.l, y1: height - m.b, x2: width - m.r, y2: height - m.b, class: 'axis' }), el('line', { x1: m.l, y1: m.t, x2: m.l, y2: height - m.b, class: 'axis' }));
    const tick = (v) => (Math.abs(v) >= 1000 || (Math.abs(v) < 0.01 && v !== 0) ? v.toExponential(1) : String(Math.round(v * 100) / 100));
    for (let i = 0; i <= 4; i++) {
      const yv = y0 + (y1 - y0) * i / 4, xv = x0 + (x1 - x0) * i / 4;
      const ty = el('text', { x: m.l - 4, y: sy(yv) + 4, class: 'tick', 'text-anchor': 'end' }); ty.textContent = tick(yv); svg.append(ty);
      const tx = el('text', { x: m.l + (xv - x0) / (x1 - x0) * (width - m.l - m.r), y: height - m.b + 14, class: 'tick', 'text-anchor': 'middle' }); tx.textContent = tick(logX ? 10 ** xv : xv); svg.append(tx);
    }
    series.forEach((s, i) => {
      const d = s.points.filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]) && (!logX || p[0] > 0)).map((p, j) => `${j ? 'L' : 'M'}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join('');
      svg.append(el('path', { d, class: `series s${i % 4}`, fill: 'none' }));
    });
    if (xLabel) { const t = el('text', { x: width - m.r, y: height - 2, class: 'tick', 'text-anchor': 'end' }); t.textContent = xLabel; svg.append(t); }
    if (yLabel) { const t = el('text', { x: 4, y: 10, class: 'tick' }); t.textContent = yLabel; svg.append(t); }
    const legend = h('div', { class: 'legend small' }, series.map((s, i) => h('span', { class: `lg s${i % 4}`, text: s.name || '' })));
    return h('div', { class: 'chartbox' }, svg, series.length > 1 ? legend : null);
  }
  function tabsBar(base, items, current) {
    return h('div', { class: 'tabs' }, items.map(([k, label]) => h('a', { href: `#/${base}/${k}`, class: k === current ? 'on' : '', text: label })));
  }
  const num = (x, d = 2) => (x == null || Number.isNaN(Number(x)) ? '—' : Number(x).toLocaleString('tr-TR', { maximumFractionDigits: d }));
  const TITLES_EXTRA = {};
  // replaceChildren/append that skip null/false (conditional parts) and flatten arrays
  const clean = (kids) => kids.flat(Infinity).filter((k) => k != null && k !== false);
  const fill = (el, ...kids) => { el.replaceChildren(...clean(kids)); return el; };
  const add = (el, ...kids) => { el.append(...clean(kids)); return el; };
  window.Studio = Object.freeze({
    fill, add, h, api, table, guard, state, loading, download, fmt, date, pct, badge, provBadge, PROV, view, TZ, num,
    crud, entityForm, schemaOf, lineChart, tabsBar, lessonsSelect, lessonLink, cellText,
    register(name, title, fn) { pages[name] = fn; TITLES_EXTRA[name] = title; },
    onLeave(fn) { leaveHooks.push(fn); },
  });

  // ------------------------------------------------------------- router
  const TITLES = { overview: 'Ana panel', library: 'Kurs kütüphanesi', lesson: 'Ders', ask: 'Soru-cevap', documents: 'Belgeler', review: 'Günlük tekrar',
    cards: 'Kartlar', quiz: 'Quiz merkezi', analytics: 'Öğrenme analizi', glossary: 'Terim sözlüğü', system: 'Kaynak izleme', jobs: 'İşler ve kuyruk',
    settings: 'Ayarlar', security: 'Güvenlik', debug: 'Teşhis' };
  let lastHash = location.hash;
  let ignoreHash = false;
  const dirtyForm = () => document.querySelector('.form[data-dirty="1"]');
  function guardedRoute() {
    if (ignoreHash) { ignoreHash = false; return; }
    if (dirtyForm() && !confirm('Kaydedilmemiş değişiklikleriniz var. Sayfadan çıkılsın mı?')) { ignoreHash = true; location.hash = lastHash; return; }
    lastHash = location.hash;
    route();
  }
  window.addEventListener('beforeunload', (ev) => { if (dirtyForm()) { ev.preventDefault(); ev.returnValue = ''; } });
  function route() {
    navSeq += 1;
    navCtl.abort();
    navCtl = new AbortController();
    clearInterval(sysTimer);
    while (leaveHooks.length) { try { leaveHooks.pop()(); } catch (_) { /* ignore */ } }
    document.body.classList.remove('nav');
    const [name, a, b] = (location.hash.replace(/^#\//, '') || 'today').split('/');
    const page = pages[name] ? name : (pages.today ? 'today' : 'overview');
    document.getElementById('title').textContent = TITLES[page] || TITLES_EXTRA[page] || page;
    document.querySelectorAll('.side a').forEach((x) => { const on = x.dataset.r === (page === 'lesson' ? 'library' : page); x.classList.toggle('on', on); if (on) x.setAttribute('aria-current', 'page'); else x.removeAttribute('aria-current'); });
    window.scrollTo(0, 0);
    pages[page](a, b);
    view.focus();
  }
  function setTheme(t) {
    try { localStorage.setItem('ult-theme', t); } catch (_) { /* private mode */ }
    if (t === 'auto') document.documentElement.removeAttribute('data-theme'); else document.documentElement.dataset.theme = t;
  }
  try { const t = localStorage.getItem('ult-theme'); if (t && t !== 'auto') document.documentElement.dataset.theme = t; } catch (_) { /* ignore */ }
  document.getElementById('theme').addEventListener('click', () => {
    const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    setTheme(dark ? 'light' : 'dark');
  });
  document.getElementById('menu').addEventListener('click', () => document.body.classList.toggle('nav'));
  const gsearch = document.getElementById('gsearch');
  if (gsearch) gsearch.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && gsearch.value.trim()) { location.hash = `#/knowledge/${encodeURIComponent(gsearch.value.trim())}`; gsearch.value = ''; } });
  window.addEventListener('hashchange', guardedRoute);
  fetch('/health').then((r) => r.json()).then((d) => {
    const c = document.getElementById('health');
    c.textContent = d.status === 'ok' ? 'backend çalışıyor' : 'backend sorunlu';
    c.className = 'chip ' + (d.status === 'ok' ? 'ok' : 'bad');
    document.getElementById('ver').textContent = d.version ? `v${d.version}` : '';
  }).catch(() => { const c = document.getElementById('health'); c.textContent = 'backend yok'; c.className = 'chip bad'; });
  // module scripts (loaded after this file) register their pages before the first route
  document.addEventListener('DOMContentLoaded', route);
})();
