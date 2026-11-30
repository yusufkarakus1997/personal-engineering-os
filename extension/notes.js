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
    b.addEventListener('click', () => chrome.runtime.sendMessage({ type: 'seekLesson', t, urlPath: current && current.url_path,
      platform: current && current.platform, courseSlug: current && current.course_slug,
      lessonKey: current && `${current.platform}:${current.course_slug}:${current.external_id}` }).then((r) => {
      if (r && !r.ok && r.error === 'not_open') status('Bu ders açık değil: yerel dosyayı oynatıcıda yeniden açın.');
    }).catch(() => {}));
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
    $('study-area').replaceChildren();
    studyStatus();
    if (current.notes && ['queued', 'running', 'paused'].includes(current.notes.status)) watch(current.notes.id);
    else setButtons(current.notes);
  }

  function status(text) { $('status').textContent = text || ''; }

  // v0.4.1 accuracy labels (see backend/notes.py).
  const LABELS = {
    SOURCE_EXTRACTED: 'Transkriptte birebir geçiyor (terim/kod).',
    SOURCE_PARAPHRASED: 'Transkripte dayanıyor; model kendi sözleriyle yazdı. Kaynak satırı bulundu ve anlam kontrolünden geçti.',
    AI_EXPLANATION: 'Transkriptte yok: modelin genel bilgisi. Ders içeriği olarak kabul etmeyin.',
    UNVERIFIED: 'Doğrulanamadı: transkriptte yeterli dayanak yok.',
  };
  const REASONS = {
    no_evidence: 'dayanak yok', term_not_spoken: 'terim transkriptte geçmiyor', code_not_spoken: 'kod transkriptte geçmiyor',
    partially_supported: 'kaynak yalnızca kısmen destekliyor', not_supported: 'kaynak desteklemiyor', check_failed: 'anlam kontrolü yapılamadı',
  };
  const CATS = { objectives: 'Öğrenme hedefi', key_points: 'Önemli nokta', concepts: 'Kavram', formulas: 'Formül',
    algorithms: 'Algoritma', prerequisites: 'Ön koşul', terms: 'Terim', code: 'Kod', explanations: 'Açıklama' };
  const badge = (label) => {
    if (!label || !LABELS[label]) return document.createTextNode('');
    const b = el('span', label, `badge ${label.toLowerCase()}`);
    b.title = LABELS[label];
    return b;
  };
  const evidence = (x) => {
    const ev = x && x.evidence;
    if (!ev || !ev.text) return document.createTextNode('');
    const d = el('div', null, 'evidence');
    d.append(document.createTextNode('↳ Kaynak '), tsButton(ev.t), document.createTextNode(` “${ev.text}”`));
    return d;
  };
  const textOf = (x) => (typeof x === 'string' ? x : (x && x.text) || '');

  // v0.4.1 job progress (checkpointed: a cancelled/failed job resumes where it stopped)
  function progressText(n) {
    const p = n && n.progress;
    if (!p) return '';
    const WAIT = { live: 'canlı çeviri sürüyor; video duraklatılınca ya da ders bitince devam eder', gpu_hot: 'GPU sıcak, soğuması bekleniyor',
      retry: 'model hatası, yeniden denenecek' };
    const PH = { extract: 'çıkarım', verify: 'doğrulama', summary: 'özet', done: 'bitti' };
    const parts = [];
    if (p.phase) parts.push(PH[p.phase] || p.phase);
    if (p.chunks_total) parts.push(`parça ${p.chunks_done || 0}/${p.chunks_total}`);
    if (p.checks_total) parts.push(`kontrol ${p.checks_done || 0}/${p.checks_total}`);
    if (p.calls) parts.push(`${p.calls} model çağrısı`);
    if (p.preempted) parts.push(`${p.preempted} kez canlı altyazıya yol verdi`);
    if (p.resumed) parts.push(`${p.resumed} kez kaldığı yerden devam etti`);
    if (p.waiting) parts.push(`bekliyor: ${WAIT[p.waiting] || p.waiting}`);
    return parts.join(' · ');
  }

  function setButtons(n) {
    const active = !!n && ['queued', 'running', 'paused'].includes(n.status);
    $('btn-cancel').hidden = !active;
    $('btn-cancel').dataset.id = active ? n.id : '';
    $('btn-generate').disabled = active;
    $('btn-generate').textContent = n && n.status === 'done' ? 'Yeniden üret' : 'Notları üret';
  }

  function renderNotes(n) {
    const box = $('notes');
    box.replaceChildren();
    if (!n) { status('Bu ders için henüz not üretilmedi.'); return; }
    if (n.status !== 'done') {
      const msg = { queued: 'Sırada…', running: 'Üretiliyor…', paused: 'Bekliyor', failed: `Başarısız: ${n.error || ''}`,
        cancelled: 'İptal edildi. "Notları üret" kaldığı yerden devam eder.' };
      status([msg[n.status] || n.status, progressText(n)].filter(Boolean).join(' · '));
      setButtons(n);
      return;
    }
    const c = n.content || {};
    const st = n.stats || {};
    const labelled = !!c.labels_version;
    status(`Üretildi · ${st.chunks} parça, ${st.model_calls} model çağrısı, ${st.seconds} sn`);
    const sec = (title, cls) => { const s = el('div', null, 'section' + (cls ? ' ' + cls : '')); s.append(el('h3', title)); box.append(s); return s; };
    if (labelled) {
      const lg = el('div', null, 'legend');
      for (const k of Object.keys(LABELS)) { const row = el('span'); row.append(badge(k), document.createTextNode(' ' + LABELS[k])); lg.append(row); }
      lg.append(el('span', 'Zaman damgası tek başına doğrulama sayılmaz.'));
      box.append(lg);
    }
    if (c.summary) { const p = el('p', c.summary + ' '); p.append(badge(c.summary_label)); sec('Özet').append(p); }
    const list = (title, items, render, cls) => {
      if (!items || !items.length) return;
      const ul = el('ul');
      for (const it of items) { const li = el('li'); render(li, it); li.append(document.createTextNode(' '), badge(it.label), evidence(it)); ul.append(li); }
      sec(title, cls).append(ul);
    };
    const maybeTs = (x) => (x && typeof x === 'object' && x.t != null ? [tsButton(x.t), document.createTextNode(' ')] : []);
    list('Öğrenme hedefleri', c.objectives, (li, x) => li.append(...maybeTs(x), document.createTextNode(textOf(x))));
    list('Önemli noktalar', c.key_points, (li, x) => li.append(tsButton(x.t), document.createTextNode(' ' + x.text)));
    list('Ana kavramlar', c.concepts, (li, x) => li.append(el('strong', x.name), document.createTextNode(' '), tsButton(x.t), document.createTextNode(': ' + x.explanation)));
    if (c.terms && c.terms.length) {
      const t = el('table');
      const h = el('tr'); ['İngilizce', 'Türkçe', 'Zaman', ...(labelled ? ['Etiket'] : [])].forEach((x) => h.append(el('th', x))); t.append(h);
      for (const x of c.terms) {
        const r = el('tr'); r.append(el('td', x.en), el('td', x.tr)); const td = el('td'); td.append(tsButton(x.t)); r.append(td);
        if (labelled) { const tl = el('td'); tl.append(badge(x.label)); r.append(tl); }
        t.append(r);
      }
      sec('Teknik terimler').append(t);
    }
    if (c.formulas && c.formulas.length) {
      const s = sec('Formüller (LaTeX)');
      for (const x of c.formulas) { const p = el('p'); p.append(tsButton(x.t), document.createTextNode(' ' + x.meaning + ' '), badge(x.label)); s.append(p, el('pre', x.latex, 'latex'), evidence(x)); }
    }
    if (c.algorithms && c.algorithms.length) {
      const s = sec('Algoritmalar');
      for (const x of c.algorithms) { const p = el('p'); p.append(el('strong', x.name), document.createTextNode(' '), tsButton(x.t), document.createTextNode(' '), badge(x.label)); const ol = el('ol'); x.steps.forEach((st2) => ol.append(el('li', st2))); s.append(p, ol, evidence(x)); }
    }
    if (c.code && c.code.length) {
      const s = sec('Kod örnekleri');
      for (const x of c.code) { const p = el('p'); p.append(tsButton(x.t), document.createTextNode(' ' + (x.language || '') + ' '), badge(x.label)); s.append(p, el('pre', x.code)); }
    }
    list('Ön koşullar', c.prerequisites, (li, x) => li.append(...maybeTs(x), document.createTextNode(textOf(x))));
    if (c.ai_explanations && c.ai_explanations.length) {
      list('Yapay zekâ açıklamaları (transkriptte yok, doğrulanmadı)', c.ai_explanations,
        (li, x) => li.append(el('strong', CATS[x.topic] || x.topic || ''), document.createTextNode(': ' + x.text)), 'ai');
    }
    if (c.unverified && c.unverified.length) {
      list('Doğrulanamayan öğeler', c.unverified, (li, x) => li.append(...maybeTs(x), el('em', CATS[x.category] || x.category),
        document.createTextNode(': ' + x.text + ` — ${REASONS[x.reason] || x.reason || ''}`)), 'unverified');
    }
    if (labelled && st.labels) {
      const L = st.labels; const e = st.entailment || {};
      box.append(el('p', `Doğrulama: ${L.SOURCE_EXTRACTED || 0} SOURCE_EXTRACTED, ${L.SOURCE_PARAPHRASED || 0} SOURCE_PARAPHRASED, `
        + `${L.AI_EXPLANATION || 0} AI_EXPLANATION, ${L.UNVERIFIED || 0} UNVERIFIED. Anlam kontrolü: ${e.supported || 0} destekleniyor, `
        + `${e.partial || 0} kısmen, ${e.unsupported || 0} desteklenmiyor. Notlar yalnızca bu dersin transkriptinden üretilir.`, 'verify'));
    } else {
      const dropped = Object.values(st.dropped_unsupported || {}).reduce((a2, b2) => a2 + b2, 0);
      box.append(el('p', `Doğrulama: transkriptte dayanağı bulunamayan ${dropped} öğe notlardan çıkarıldı. Notlar yalnızca bu dersin transkriptinden üretilir.`, 'verify'));
    }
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
      if (['done', 'failed', 'cancelled'].includes(n.status)) { clearInterval(poll); open(current.id); loadList(current.id); }
      else renderNotes(n);
    }, 1500);
  }

  // ---------------------------------------------- v0.6 knowledge base (search / ask)
  function sourceRow(s) {
    const li = el('li');
    if (s.kind === 'lesson') {
      const b = el('button', `[${s.t_label}]`, 'ts');
      b.title = 'Videoda bu ana git';
      b.addEventListener('click', () => chrome.runtime.sendMessage({ type: 'seekLesson', t: s.t, urlPath: s.url_path,
        platform: s.platform, courseSlug: s.course_slug, lessonKey: `${s.platform}:${s.course_slug}:${s.external_id}` }));
      li.append(s.n ? el('b', `[${s.n}] `) : document.createTextNode(''), b, document.createTextNode(' '), el('strong', s.source_title),
        el('div', s.text, 'evidence'));
      if (s.tr) li.append(el('div', s.tr, 'evidence tr'));
    } else {
      li.append(s.n ? el('b', `[${s.n}] `) : document.createTextNode(''), el('strong', `📄 ${s.source_title}`), el('div', s.text.slice(0, 400), 'evidence'));
    }
    return li;
  }

  async function kSearch() {
    const q = $('kq').value.trim();
    const box = $('kres');
    if (!q) return;
    box.hidden = false;
    box.replaceChildren(el('p', 'Aranıyor…', 'hint'));
    const r = await lib('search', { q }).catch((e) => ({ error: e.message }));
    box.replaceChildren(el('h3', `Arama: ${q}`));
    if (r.error) { box.append(el('p', `Hata: ${r.error}`, 'hint')); return; }
    if (!r.hits.length) { box.append(el('p', 'Kütüphanenizde eşleşme yok.', 'hint')); return; }
    const ul = el('ul', null, 'plain');
    r.hits.forEach((h) => ul.append(sourceRow(h)));
    box.append(ul);
  }

  async function kAsk() {
    const q = $('kq').value.trim();
    const box = $('kres');
    if (q.length < 2) return;
    box.hidden = false;
    box.replaceChildren(el('p', 'Yerel model cevaplıyor… (yalnızca derslerinizden ve belgelerinizden)', 'hint'));
    const r = await lib('ask', { question: q, includeGeneral: $('kgen').checked }).catch((e) => ({ error: e.message }));
    box.replaceChildren(el('h3', `Soru: ${q}`));
    if (r.error) { box.append(el('p', `Hata: ${r.error}`, 'hint')); return; }
    const course = el('div', null, 'section');
    course.append(el('h3', 'Derslerinizden'));
    if (!r.found) course.append(el('p', 'Kütüphanenizde bu konuda kayıt bulunamadı. Kaynak uydurulmadı.', 'hint'));
    else if (r.insufficient) course.append(el('p', 'Bulunan kayıtlar bu soruyu cevaplamaya yetmiyor (model kaynak gösteremedi).', 'hint'));
    else { const p = el('p', r.course_answer + ' '); p.append(el('span', `Kaynak: ${r.citations.map((c) => `[${c}]`).join(' ')}`, 'badge source_paraphrased')); course.append(p); }
    box.append(course);
    if (r.general_knowledge) {
      const g = el('div', null, 'section ai');
      g.append(el('h3', 'Modelin genel bilgisi (derslerde yok, doğrulanmadı)'), el('p', r.general_knowledge));
      box.append(g);
    }
    if (r.sources.length) {
      box.append(el('h3', 'Bulunan kaynaklar'));
      const ul = el('ul', null, 'plain');
      r.sources.forEach((s) => ul.append(sourceRow(s)));
      box.append(ul);
    }
    box.append(el('p', `${r.ms} ms`, 'hint'));
  }

  async function kAddDocument(file) {
    if (!file) return;
    const isPdf = /\.pdf$/i.test(file.name);
    const kind = isPdf ? 'pdf' : /\.(md|markdown)$/i.test(file.name) ? 'markdown' : /\.(txt)$/i.test(file.name) ? 'text' : 'code';
    const args = { title: file.name, kind };
    if (isPdf) {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let bin = '';
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      args.pdfB64 = btoa(bin);
    } else args.text = await file.text();
    const box = $('kres');
    box.hidden = false;
    const r = await lib('addDocument', args).catch((e) => ({ error: e.message }));
    const why = { duplicate_document: 'aynı içerik zaten ekli', invalid_pdf: 'PDF okunamadı', empty_document: 'belge boş', payload_too_large: 'dosya çok büyük' };
    box.replaceChildren(el('p', r.error ? `Belge eklenemedi: ${why[r.error] || r.error}` : `Eklendi: ${file.name} (${r.chunks} parça). Artık aramada ve sorularda kullanılır; içeriği talimat olarak değil veri olarak işlenir.`, 'hint'));
  }

  $('btn-search').addEventListener('click', kSearch);
  $('btn-ask').addEventListener('click', kAsk);
  $('kq').addEventListener('keydown', (e) => { if (e.key === 'Enter') kSearch(); });
  $('kdoc').addEventListener('change', (e) => kAddDocument(e.target.files[0]));

  // ------------------------------------------------------- v0.7 study
  async function studyStatus() {
    if (!current) return;
    const st = await lib('studyStatus', { lessonId: current.id }).catch(() => null);
    if (!st) return;
    const parts = [`${st.cards} kart, ${st.due} tekrar bekliyor`];
    if (st.quiz_accuracy != null) parts.push(`quiz %${Math.round(st.quiz_accuracy * 100)} (${st.quiz_answers} cevap)`);
    if (st.retention_now != null) parts.push(`hatırlama ~%${Math.round(st.retention_now * 100)}`);
    if (st.mastery != null) parts.push(`öğrenme durumu %${Math.round(st.mastery * 100)} (${st.mastery_inputs.join(' + ')})`);
    else parts.push('öğrenme durumu: henüz ölçüm yok (izleme süresi tek başına sayılmaz)');
    $('study-status').textContent = parts.join(' · ');
    $('self-rate').value = st.self_assessment || '';
  }

  async function reviewNext() {
    const area = $('study-area');
    const r = await lib('dueCards', { lessonId: current.id }).catch((e) => ({ error: e.message }));
    area.replaceChildren();
    if (r.error) { area.append(el('p', `Hata: ${r.error}`, 'hint')); return; }
    if (!r.cards.length) { area.append(el('p', 'Şu an tekrar edilecek kart yok.', 'hint')); studyStatus(); return; }
    const c = r.cards[0];
    const box = el('div', null, 'card');
    const back = el('div', c.back, 'card-back');
    back.hidden = true;
    const show = el('button', 'Cevabı göster', 'btn');
    const rates = el('div', null, 'actions');
    rates.hidden = true;
    [['Tekrar', 1], ['Zor', 2], ['İyi', 3], ['Kolay', 4]].forEach(([label, rating]) => {
      const b = el('button', label, 'btn');
      b.addEventListener('click', async () => { await lib('review', { cardId: c.id, rating }).catch(() => null); reviewNext(); });
      rates.append(b);
    });
    show.addEventListener('click', () => { back.hidden = false; rates.hidden = false; show.hidden = true; });
    box.append(el('div', c.front, 'card-front'), back, show, rates);
    if (c.t != null) box.append(tsButton(c.t));
    area.append(box, el('p', `${r.cards.length} kart bekliyor · FSRS`, 'hint'));
  }

  async function makeQuiz() {
    const area = $('study-area');
    area.replaceChildren(el('p', 'Quiz hazırlanıyor (yerel model)…', 'hint'));
    const q = await lib('makeQuiz', { lessonId: current.id }).catch((e) => ({ error: e.message }));
    area.replaceChildren();
    if (q.error) { area.append(el('p', `Quiz üretilemedi: ${q.error}`, 'hint')); return; }
    area.append(el('p', `${q.items.length} soru (transkriptte dayanağı olmayan ${q.dropped} soru atıldı).`, 'hint'));
    q.items.forEach((it, i) => {
      const box = el('div', null, 'card');
      box.append(el('div', `${i + 1}. ${it.question}`, 'card-front'));
      const fb = el('div', null, 'hint');
      const reveal = (r) => {
        fb.replaceChildren(el('strong', r.correct ? '✓ Doğru' : '✗ Yanlış'), document.createTextNode(' '),
          document.createTextNode(r.model_answer ? `Örnek cevap: ${r.model_answer} ` : r.explanation ? `${r.explanation} ` : ''), tsButton(r.t),
          el('div', `Kaynak: “${r.source}”`, 'evidence'));
      };
      if (it.type === 'mcq') {
        it.options.forEach((o, j) => {
          const b = el('button', o, 'btn opt');
          b.addEventListener('click', async () => {
            const r = await lib('answer', { quizId: q.quiz_id, item: i, choice: j }).catch(() => null);
            if (!r) return;
            box.querySelectorAll('.opt').forEach((x, k) => { x.disabled = true; if (k === r.answer_index) x.classList.add('right'); });
            if (!r.correct) b.classList.add('wrong');
            reveal(r);
          });
          box.append(b);
        });
      } else {
        const show = el('button', 'Cevabımı düşündüm, örnek cevabı göster', 'btn');
        show.addEventListener('click', () => {
          show.hidden = true;
          box.append(el('div', `Örnek cevap: ${it.model_answer}`, 'card-back'));
          [['Doğru bildim', true], ['Bilemedim', false]].forEach(([label, ok]) => {
            const b = el('button', label, 'btn');
            b.addEventListener('click', async () => { const r = await lib('answer', { quizId: q.quiz_id, item: i, selfCorrect: ok }).catch(() => null); if (r) { reveal(r); studyStatus(); } });
            box.append(b);
          });
        });
        box.append(show);
      }
      box.append(fb);
      area.append(box);
    });
  }

  $('btn-cards').addEventListener('click', async () => {
    const r = await lib('makeCards', { lessonId: current.id }).catch((e) => ({ error: e.message }));
    $('study-area').replaceChildren(el('p', r.error ? `Kart oluşturulamadı: ${r.error === 'no_notes' ? 'önce notları üretin' : r.error}`
      : `${r.added} yeni kart (yalnızca doğrulanmış not maddelerinden).`, 'hint'));
    studyStatus();
  });
  $('btn-review').addEventListener('click', reviewNext);
  $('btn-quiz').addEventListener('click', makeQuiz);
  $('self-rate').addEventListener('change', async (e) => {
    if (e.target.value) { await lib('selfAssess', { lessonId: current.id, rating: Number(e.target.value) }).catch(() => null); studyStatus(); }
  });

  function download(name, blob) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }
  const fileBase = () => `${(current.course_slug || 'ders')}-${current.external_id}`.replace(/[^A-Za-z0-9_.-]/g, '_');

  $('btn-generate').addEventListener('click', async () => {
    const regenerate = !!(current.notes && current.notes.status === 'done');
    try { const r = await lib('generate', { lessonId: current.id, regenerate }); status(r.resumed ? 'Kaldığı yerden devam ediyor…' : 'Sıraya alındı…'); watch(r.notes_id); }
    catch (e) { status(`Hata: ${e.message}`); }
  });
  $('btn-cancel').addEventListener('click', async () => {
    const id = Number($('btn-cancel').dataset.id);
    if (id) { await lib('cancelNotes', { notesId: id }).catch(() => null); setTimeout(() => open(current.id), 500); }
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
