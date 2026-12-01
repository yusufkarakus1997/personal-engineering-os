/* V1.6 Engineering Mentor: 4 modes, deterministic answer checks, rubric evaluations (labelled), interviews, code analysis. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const M = 'mentor';
  const TABS = [['session', 'Çalışma oturumu'], ['challenge', 'Mühendislik görevi'], ['exam', 'Sınav'], ['interview', 'Mülakat'], ['code', 'Kod analizi'], ['stats', 'İstatistik']];
  const MODE_TR = { assistant: 'Asistan', mentor: 'Mentor', exam: 'Sınav', challenge: 'Görev' };

  S.register('mentor', 'Mühendislik mentoru', (tab = 'session', sid) => guard(async () => {
    S.fill(view, S.tabsBar('mentor', TABS, tab), h('div', { id: 'mbody' }));
    const body = document.getElementById('mbody');
    const cat = await api(`/api/os/${M}/catalog`);
    await (T[tab] || T.session)(body, cat, Number(sid) || null);
  }));
  const T = {};

  async function sessionView(box, sid, cat) {
    const s = await api(`/api/os/${M}/e/session/${sid}`);
    const log = h('div', { class: 'chat' });
    const renderLog = (msgs) => S.fill(log, (msgs || []).map((m) => h('div', { class: `msg ${m.role}` }, h('b', { text: m.role === 'user' ? 'Siz' : MODE_TR[s.mode] }), ' ',
      m.provenance === 'model' ? S.provBadge('model') : null, h('div', { class: 'pre', text: m.text }))));
    renderLog(s.messages);
    const input = h('textarea', { rows: '3', placeholder: s.mode === 'exam' ? 'Sınav modunda yardım alınamaz' : 'Sorunuzu ya da düşüncenizi yazın' });
    const out = h('div', {});
    const send = h('button', { class: 'btn primary', onclick: async () => {
      if (!input.value.trim()) return; send.disabled = true;
      try { const r = await api(`/api/os/${M}/sessions/${sid}/message`, { method: 'POST', body: { text: input.value } }); input.value = ''; renderLog(r.session.messages); }
      catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
      send.disabled = false;
    } }, 'Gönder');
    const ans = h('input', { type: 'text', placeholder: s.task && s.task.unit ? `cevap (${s.task.unit})` : 'cevabınız' });
    const hasKey = s.mode === 'challenge' || (s.mode === 'exam' && s.task && s.task.kind === 'math');
    const rubric = h('select', { 'aria-label': 'Değerlendirme ölçütü' }, Object.entries(cat.rubrics).map(([k, v]) => h('option', { value: k, text: v.title, selected: k === s.rubric ? 'selected' : null })));
    const freeAns = h('textarea', { rows: '5', placeholder: 'Açık uçlu cevabınız / tasarımınız (rubrikle değerlendirilir)' });
    S.fill(box, h('div', { class: 'card' },
      h('h3', {}, `${MODE_TR[s.mode]} · ${s.title}`, ' ', h('span', { class: 'pill', text: s.status })),
      s.task && s.task.text ? h('div', { class: 'notice' }, h('b', { text: s.task.title || s.task.topic || 'Görev' }), h('div', { text: s.task.text }), s.task.ask ? h('div', { class: 'small', text: `İstenen: ${s.task.ask}` }) : null) : null,
      h('p', { class: 'muted small', text: `İpucu: ${s.hints_used} · asistan mesajı: ${s.assistant_messages} · çözüm gösterildi: ${s.solution_shown ? 'evet' : 'hayır'} — bunlar bağımsız başarıdan ayrı kaydedilir.` }),
      log, s.mode !== 'exam' ? h('div', { class: 'row' }, input, send) : null,
      hasKey ? h('div', { class: 'row' }, ans, h('button', { class: 'btn primary', onclick: async () => {
        try { const r = await api(`/api/os/${M}/sessions/${sid}/submit`, { method: 'POST', body: { answer: ans.value } });
          S.fill(out, h('div', { class: 'notice' }, h('b', { class: r.correct ? 'ok-text' : 'err-text', text: r.correct ? 'Doğru ✓' : 'Yanlış' }), ` — ${r.independent ? 'bağımsız çözüm' : 'AI/çözüm desteğiyle ya da yanlış'} · ${r.detail}`)); }
        catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
      } }, 'Cevabı gönder'), h('button', { class: 'btn', onclick: async () => {
        if (!confirm('Çözüm gösterilsin mi? Bu oturum bağımsız başarı sayılmaz.')) return;
        const r = await api(`/api/os/${M}/sessions/${sid}/reveal`, { method: 'POST', body: {} }); S.fill(out, h('div', { class: 'notice', text: `Cevap: ${JSON.stringify(r.answer)} ${r.unit || ''} — ${r.note}` }));
      } }, 'Çözümü göster')) : null,
      h('details', {}, h('summary', { text: 'Açık uçlu cevabı rubrikle değerlendir (model)' }), rubric, freeAns,
        h('button', { class: 'btn', onclick: async () => {
          S.fill(out, S.loading());
          try {
            const r = await api(`/api/os/${M}/evaluate`, { method: 'POST', body: { rubric: rubric.value, question: (s.task && s.task.text) || s.topic || s.title, answer: freeAns.value, session_id: sid } });
            const ev = r.evaluation;
            S.fill(out, h('div', { class: 'card' }, h('h3', {}, `Toplam ${num(ev.total, 1)} / 100 `, S.provBadge('model')),
              table(['Ölçüt', 'Puan (0–4)', 'Gerekçe'], ev.scores.map((x) => [x.criterion, String(x.score), x.justification])),
              r.missing_criteria.length ? h('p', { class: 'warn-text small', text: `Model puanlamadı: ${r.missing_criteria.join(', ')} (0 sayıldı)` }) : null,
              h('p', { text: ev.feedback }), h('p', { class: 'muted small', text: `${r.formula}. ${r.disclaimer}` })));
          } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
        } }, 'Değerlendir')), out));
  }

  T.session = async (body, cat, sid) => {
    const mode = h('select', { 'aria-label': 'Mentor modu' }, Object.entries(cat.modes).filter(([k]) => k !== 'challenge').map(([k, t]) => h('option', { value: k, text: t })));
    const topic = h('input', { type: 'text', placeholder: 'konu, ör. EKF ile tekerlek kayması' });
    const ctxSel = h('select', { 'aria-label': 'Bağlam' }, ['general', 'university', 'math', 'robotics', 'research', 'project', 'hardware', 'career'].map((c) => h('option', { value: c, text: c })));
    const box = h('div', {});
    S.add(body, h('div', { class: 'row' }, mode, ctxSel, topic, h('button', { class: 'btn primary', onclick: async () => {
      const s = await api(`/api/os/${M}/sessions`, { method: 'POST', body: { mode: mode.value, topic: topic.value, context: ctxSel.value } });
      location.hash = `#/mentor/session/${s.id}`;
    } }, 'Başlat')), h('p', { class: 'muted small', text: 'Asistan çözüm verir; Mentor yalnızca ipucu verir; Sınav modunda yardım yoktur. Model cevapları etiketlidir ve hatalı olabilir.' }), box, h('div', { id: 'slist' }));
    if (sid) await sessionView(box, sid, cat);
    await S.crud(document.getElementById('slist'), { module: M, kind: 'session', title: 'Oturumlar', onOpen: (it) => { location.hash = `#/mentor/session/${it.id}`; } });
  };

  T.challenge = async (body, cat) => {
    const kind = h('select', { 'aria-label': 'Alıştırma türü' }, Object.entries(cat.challenges).map(([k, t]) => h('option', { value: k, text: t })));
    S.add(body, h('p', { class: 'muted', text: 'Görevler gerçekçi parametrelerle üretilir; cevap anahtarı deterministik hesaplayıcılardan gelir (model değil) ve siz cevaplayana kadar gösterilmez.' }),
      h('div', { class: 'row' }, kind, h('button', { class: 'btn primary', onclick: async () => {
        const s = await api(`/api/os/${M}/sessions`, { method: 'POST', body: { mode: 'challenge', task_kind: kind.value } });
        location.hash = `#/mentor/session/${s.id}`;
      } }, 'Yeni görev')));
  };

  T.exam = async (body) => {
    S.add(body, h('p', { class: 'muted', text: 'Matematik sınavı: problem bankasından rastgele bir soru; cevabınız SymPy ile eşdeğerlik kontrolünden geçer. Sınavda ipucu ve sohbet yoktur.' }),
      h('button', { class: 'btn primary', onclick: async () => {
        const s = await api(`/api/os/${M}/sessions`, { method: 'POST', body: { mode: 'exam', task_kind: 'math' } });
        location.hash = `#/mentor/session/${s.id}`;
      } }, 'Yeni sınav sorusu'));
  };

  T.interview = async (body, cat) => {
    const role = h('select', { 'aria-label': 'Mülakat rolü' }, Object.entries(cat.roles).map(([k, t]) => h('option', { value: k, text: t })));
    const box = h('div', {});
    S.add(body, h('div', { class: 'row' }, role, h('button', { class: 'btn primary', onclick: async () => {
      const iv = await api(`/api/os/${M}/interviews`, { method: 'POST', body: { role: role.value } });
      const answers = iv.items.map((_, i) => h('textarea', { rows: '4', 'aria-label': `Cevap ${i + 1}` }));
      const out = h('div', {});
      S.fill(box, h('div', { class: 'card' }, h('h3', { text: iv.title }), iv.items.map((it, i) => h('div', {}, h('p', {}, h('b', { text: `${i + 1}. ` }), it.q), answers[i])),
        h('button', { class: 'btn primary', onclick: async () => {
          S.fill(out, h('div', { class: 'state', text: 'Değerlendiriliyor (her cevap için yerel model çağrısı)…' }));
          try {
            const r = await api(`/api/os/${M}/interviews/${iv.id}/evaluate`, { method: 'POST', body: { answers: answers.map((a) => a.value) } });
            S.fill(out, h('h3', {}, `Genel ${num(r.interview.total, 1)} / 100 `, S.provBadge('model')),
              table(['Soru', 'Puan', 'Geri bildirim'], r.interview.items.map((it) => [it.q, num(it.total, 1), it.feedback || ''])), h('p', { class: 'muted small', text: r.disclaimer }));
          } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
        } }, 'Değerlendir'), out));
    } }, 'Mülakatı başlat')), box);
  };

  T.code = async (body) => {
    const path = h('input', { type: 'text', placeholder: 'ör. ~/ros2_ws/src/benim_paketim (yalnızca bu yol okunur)' });
    const sum = h('input', { type: 'checkbox' });
    const out = h('div', {});
    S.add(body, h('div', { class: 'notice', text: 'Yalnızca açıkça yazdığınız yol salt okunur analiz edilir; diğer projeleriniz taranmaz, hiçbir dosya değiştirilmez, kod çalıştırılmaz. .env, anahtar ve token dosyaları açılmaz; gizli değerler raporda gösterilmez.' }),
      h('div', { class: 'row' }, path, h('label', {}, sum, ' model özeti ekle'), h('button', { class: 'btn primary', onclick: async () => {
        S.fill(out, S.loading());
        try {
          const r = await api(`/api/os/${M}/code/analyze`, { method: 'POST', body: { path: path.value, summarize: sum.checked } });
          const mt = r.metrics;
          S.fill(out, h('div', { class: 'grid' }, ['files', 'loc', 'functions', 'classes', 'test_files'].map((k) => h('div', { class: 'card' }, h('h3', { text: k }), h('div', { class: 'big', text: String(mt[k]) })))),
            h('p', { text: `Karmaşıklık ort./maks.: ${mt.complexity_avg ?? '—'} / ${mt.complexity_max ?? '—'} · belgeli fonksiyon: ${mt.doc_ratio == null ? '—' : '%' + Math.round(mt.doc_ratio * 100)} · test oranı %${Math.round(mt.test_ratio * 100)} · ROS: ${Object.entries(mt.ros).map(([k, v]) => `${k} ${v}`).join(', ')}` }),
            r.architecture_notes.length ? h('div', { class: 'notice', text: r.architecture_notes.join(' · ') }) : null,
            r.summary ? h('div', { class: 'card' }, h('h3', {}, 'Özet ', S.provBadge('model')), h('div', { class: 'pre', text: r.summary })) : null,
            table(['Dosya', 'Satır', 'Tür', 'Önem', 'Bulgu'], r.findings.slice(0, 200).map((f) => [f.file, String(f.line), f.kind, f.severity, f.message])),
            h('p', { class: 'muted small', text: `${r.method} Atlananlar: ${JSON.stringify(r.skipped)}` }));
        } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
      } }, 'Analiz et')), out);
  };

  T.stats = async (body) => {
    const st = await api(`/api/os/${M}/stats`);
    S.add(body, table(['Mod', 'Değerlendirme', 'Doğru', 'Bağımsız doğru', 'Destekli', 'Ort. puan'], Object.entries(st.by_mode).map(([k, b]) => [MODE_TR[k] || k, String(b.evaluations), String(b.correct), String(b.independent_correct), String(b.assisted), b.avg_total == null ? '—' : num(b.avg_total, 1)])),
      h('p', { text: `Toplam ipucu ${st.help.hints} · asistan mesajı ${st.help.assistant_messages} · gösterilen çözüm ${st.help.solutions_shown}` }), h('p', { class: 'muted small', text: st.note }), h('div', { id: 'evlist' }));
    await S.crud(document.getElementById('evlist'), { module: M, kind: 'evaluation', title: 'Değerlendirmeler' });
  };
})();
