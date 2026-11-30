/* Lecture notes page (extension page). Every string coming from the backend
 * (transcript, model output, notes) is rendered with textContent only. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  let current = null;
  let poll = null;

  const lib = async (op, args = {}) => {
    const r = await chrome.runtime.sendMessage(Object.assign({ type: 'library', op }, args)).catch(() => null);
    if (!r || !r.ok) throw new Error((r && r.error) || 'worker_disconnected');
    return r.data;
  };
  const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
  const fmt = (t) => {
    if (t == null) return '--:--';
    t = Math.max(0, Math.floor(t));
    const h = Math.floor(t / 3600); const m = Math.floor((t % 3600) / 60); const s = t % 60;
    return (h ? `${h}:${String(m).padStart(2, '0')}` : String(m).padStart(2, '0')) + ':' + String(s).padStart(2, '0');
  };
  const tsButton = (t) => {
    const b = el('button', `[${fmt(t)}]`, 'ts');
    b.title = 'Videoda bu ana git';
    b.addEventListener('click', () => chrome.runtime.sendMessage({ type: 'seekLesson', urlPath: current && current.url_path, t }));
    return b;
  };

  async function loadList(selectId) {
    const data = await lib('lessons');
    const ul = $('lessons');
    ul.replaceChildren();
    $('list-empty').hidden = data.lessons.length > 0;
    for (const l of data.lessons) {
      const li = el('li');
      li.dataset.id = l.id;
      li.append(el('span', l.title || `Ders ${l.external_id}`));
      li.append(el('small', `${l.course_title || l.course_slug} · ${l.segments} satır · ${Math.round(l.watch_seconds / 60)} dk` +
        (l.notes_status ? ` · not: ${l.notes_status}` : '')));
      li.addEventListener('click', () => open(l.id));
      ul.append(li);
    }
    const id = selectId || (current && current.id) || (data.lessons[0] && data.lessons[0].id);
    if (id) open(id);
  }

  async function open(id) {
    clearInterval(poll);
    current = await lib('lesson', { lessonId: id });
    for (const li of $('lessons').children) li.classList.toggle('active', Number(li.dataset.id) === id);
    $('detail').hidden = false;
    $('title').textContent = current.title || `Ders ${current.external_id}`;
    $('meta').textContent = `${current.platform} · ${current.course_title || current.course_slug} · süre ${fmt(current.duration_s)} · izleme ${Math.round(current.watch_seconds / 60)} dk · ${current.segments.length} transkript satırı`;
    renderNotes(current.notes);
    renderUserNotes();
    renderTranscript();
    if (current.notes && ['queued', 'running', 'paused'].includes(current.notes.status)) watch(current.notes.id);
  }

  function status(text) { $('status').textContent = text || ''; }

  function renderNotes(n) {
    const box = $('notes');
    box.replaceChildren();
    if (!n) { status('Bu ders için henüz not üretilmedi.'); return; }
    if (n.status !== 'done') {
      const msg = { queued: 'Sırada…', running: 'Üretiliyor…', paused: 'Bekliyor: canlı çeviri/izleme sürüyor ya da GPU sıcak. Video duraklatılınca devam eder.', failed: `Başarısız: ${n.error || ''}` };
      status(msg[n.status] || n.status);
      return;
    }
    const c = n.content || {};
    const st = n.stats || {};
    const dropped = Object.values(st.dropped_unsupported || {}).reduce((a, b) => a + b, 0);
    status(`Üretildi · ${st.chunks} parça, ${st.model_calls} model çağrısı, ${st.seconds} sn`);
    const sec = (title) => { const s = el('div', null, 'section'); s.append(el('h3', title)); box.append(s); return s; };
    if (c.summary) sec('Özet').append(el('p', c.summary));
    const list = (title, items, render) => {
      if (!items || !items.length) return;
      const ul = el('ul');
      for (const it of items) { const li = el('li'); render(li, it); ul.append(li); }
      sec(title).append(ul);
    };
    list('Öğrenme hedefleri', c.objectives, (li, x) => li.append(document.createTextNode(x)));
    list('Önemli noktalar', c.key_points, (li, x) => li.append(tsButton(x.t), document.createTextNode(' ' + x.text)));
    list('Ana kavramlar', c.concepts, (li, x) => li.append(el('strong', x.name), document.createTextNode(' '), tsButton(x.t), document.createTextNode(': ' + x.explanation)));
    if (c.terms && c.terms.length) {
      const t = el('table');
      const h = el('tr'); ['İngilizce', 'Türkçe', 'Zaman'].forEach((x) => h.append(el('th', x))); t.append(h);
      for (const x of c.terms) { const r = el('tr'); r.append(el('td', x.en), el('td', x.tr)); const td = el('td'); td.append(tsButton(x.t)); r.append(td); t.append(r); }
      sec('Teknik terimler').append(t);
    }
    if (c.formulas && c.formulas.length) {
      const s = sec('Formüller (LaTeX)');
      for (const x of c.formulas) { const p = el('p'); p.append(tsButton(x.t), document.createTextNode(' ' + x.meaning)); s.append(p, el('pre', x.latex, 'latex')); }
    }
    if (c.algorithms && c.algorithms.length) {
      const s = sec('Algoritmalar');
      for (const x of c.algorithms) { const p = el('p'); p.append(el('strong', x.name), document.createTextNode(' '), tsButton(x.t)); const ol = el('ol'); x.steps.forEach((st2) => ol.append(el('li', st2))); s.append(p, ol); }
    }
    if (c.code && c.code.length) {
      const s = sec('Kod örnekleri');
      for (const x of c.code) { const p = el('p'); p.append(tsButton(x.t), document.createTextNode(' ' + (x.language || ''))); s.append(p, el('pre', x.code)); }
    }
    list('Ön koşullar', c.prerequisites, (li, x) => li.append(document.createTextNode(x)));
    box.append(el('p', `Doğrulama: transkriptte dayanağı bulunamayan ${dropped} öğe notlardan çıkarıldı. Notlar yalnızca bu dersin transkriptinden üretilir.`, 'verify'));
  }

  function renderUserNotes() {
    const ul = $('user-notes');
    ul.replaceChildren();
    for (const n of current.user_notes) {
      const li = el('li');
      const del = el('button', '×', 'ts');
      del.title = 'Sil';
      del.addEventListener('click', async () => { await lib('deleteNote', { noteId: n.id }); open(current.id); });
      li.append(tsButton(n.t), document.createTextNode(' ' + n.text + ' '), del);
      ul.append(li);
    }
    const li = el('li', null, 'note-form');
    const input = el('input'); input.placeholder = 'Not ekle (saniye: 0, ya da videodaki konum için popup kullanın)'; input.maxLength = 2000;
    const b = el('button', 'Ekle', 'btn');
    b.addEventListener('click', async () => { if (!input.value.trim()) return; await lib('addNote', { lessonId: current.id, t: 0, text: input.value }); open(current.id); });
    li.append(input, b);
    ul.append(li);
  }

  function renderTranscript() {
    const ul = $('transcript');
    ul.replaceChildren();
    for (const s of current.segments) {
      const li = el('li');
      li.append(tsButton(s.start), document.createTextNode(' ' + s.en));
      if (s.tr) li.append(el('span', s.tr, 'tr'));
      ul.append(li);
    }
  }

  function watch(notesId) {
    clearInterval(poll);
    poll = setInterval(async () => {
      const n = await lib('notesStatus', { notesId }).catch(() => null);
      if (!n) return;
      if (n.status === 'done' || n.status === 'failed') { clearInterval(poll); open(current.id); loadList(current.id); }
      else renderNotes(n);
    }, 1500);
  }

  function download(name, blob) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }
  const fileBase = () => `${(current.course_slug || 'ders')}-${current.external_id}`.replace(/[^A-Za-z0-9_.-]/g, '_');

  $('btn-generate').addEventListener('click', async () => {
    try { const r = await lib('generate', { lessonId: current.id }); status('Sıraya alındı…'); watch(r.notes_id); }
    catch (e) { status(`Hata: ${e.message}`); }
  });
  $('btn-md').addEventListener('click', async () => {
    const md = await lib('exportMd', { lessonId: current.id });
    download(`${fileBase()}.md`, new Blob([md], { type: 'text/markdown' }));
  });
  $('btn-pdf').addEventListener('click', async () => {
    status('PDF hazırlanıyor…');
    try {
      const b64 = await lib('exportPdf', { lessonId: current.id });
      const bin = atob(b64); const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      download(`${fileBase()}.pdf`, new Blob([bytes], { type: 'application/pdf' }));
      status('PDF indirildi.');
    } catch (e) { status(`PDF hatası: ${e.message}`); }
  });
  $('btn-delete').addEventListener('click', async () => {
    if (!confirm('Bu dersin transkripti, notları ve kişisel notları kalıcı olarak silinsin mi?')) return;
    await lib('deleteLesson', { lessonId: current.id });
    current = null; $('detail').hidden = true; loadList();
  });

  loadList(Number(new URLSearchParams(location.search).get('lesson')) || null).catch((e) => {
    $('list-empty').hidden = false;
    $('list-empty').textContent = `Backend'e ulaşılamadı: ${e.message}. ./start.sh ve token'ı kontrol edin.`;
  });
})();
