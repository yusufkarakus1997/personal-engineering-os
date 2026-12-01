/* V1.1 University Intelligence + Exam center pages. textContent only (see app.js). */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num, provBadge } = S;
  const M = 'university';
  const SEASON = { fall: 'Güz', spring: 'Bahar', summer: 'Yaz' };
  const TABS = [['overview', 'Genel bakış'], ['catalog', 'Program ve dersler'], ['grades', 'Notlar ve GNO'], ['plan', 'Mezuniyet planı'],
    ['import', 'Transkript içe aktar'], ['rules', 'Yönetmelik ve belgeler']];
  const notice = (t) => h('div', { class: 'notice', text: t });

  async function programs() { return (await api(`/api/os/${M}/e/program`)).items; }

  async function coursePicker(pid, onPick) {
    const qs = pid ? `?program_id=${pid}` : '';
    const { items } = await api(`/api/os/${M}/e/course${qs}`);
    const sel = h('select', { 'aria-label': 'Ders', onchange: () => onPick(Number(sel.value) || null) },
      h('option', { value: '', text: items.length ? 'Ders seçin…' : 'Önce ders ekleyin' }),
      items.map((c) => h('option', { value: c.id, text: `${c.code} — ${c.title}` })));
    return sel;
  }

  S.register('university', 'Üniversite', (pid, tab = 'overview') => guard(async () => {
    const progs = await programs();
    pid = Number(pid) || (progs[0] && progs[0].id);
    const head = h('div', {});
    if (progs.length > 1) {
      head.append(h('div', { class: 'row' }, h('span', { class: 'muted', text: 'Program:' }),
        h('select', { 'aria-label': 'Program', onchange: (e) => { location.hash = `#/university/${e.target.value}/${tab}`; } },
          progs.map((p) => h('option', { value: p.id, text: p.title, selected: p.id === pid ? 'selected' : null })))));
    }
    if (!pid) {
      S.fill(view, notice('Üniversite kuralları sisteme gömülü değildir: not tablosu, geçme koşulları, kredi sınırları ve mezuniyet koşulları sizin girdiğiniz kayıtlardır. Her kurala kaynak belge ve madde ekleyin; kaynağı olmayan kural "kaynağı yok" olarak gösterilir.'),
        h('div', { id: 'progbox' }));
      await S.crud(document.getElementById('progbox'), { module: M, kind: 'program', title: 'Program ekleyin', emptyText: 'Henüz program yok. Bölümünüzü ekleyerek başlayın.' });
      return;
    }
    S.fill(view, head, S.tabsBar(`university/${pid}`, TABS, tab), h('div', { id: 'ubody' }));
    const body = document.getElementById('ubody');
    await (TAB_FN[tab] || TAB_FN.overview)(body, pid);
  }));

  const TAB_FN = {};
  TAB_FN.overview = async (body, pid) => {
    const [g, m, prog] = await Promise.all([api(`/api/os/${M}/programs/${pid}/gpa`), api(`/api/os/${M}/programs/${pid}/missing`), api(`/api/os/${M}/e/program/${pid}`)]);
    const sat = m.items.filter((i) => i.satisfied).length;
    S.add(body, 
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'GNO (hesaplandı)' }), h('div', { class: 'big', text: g.cgpa == null ? '—' : num(g.cgpa) }),
          h('div', { class: 'muted small', text: g.scheme ? `Not sistemi: ${g.scheme.title}${g.scheme.has_source ? '' : ' (kaynağı yok)'}` : 'Not sistemi tanımlı değil' })),
        h('div', { class: 'card' }, h('h3', { text: 'Kazanılan' }), h('div', { class: 'big', text: `${num(g.earned.ects)} AKTS` }),
          h('div', { class: 'muted small', text: `${g.earned.courses} ders · hedef ${prog.total_ects_required ?? '—'} AKTS` })),
        h('div', { class: 'card' }, h('h3', { text: 'Mezuniyet koşulları' }), h('div', { class: 'big', text: `${sat}/${m.items.length}` }),
          h('div', { class: 'muted small', text: m.items.length ? 'karşılanan koşul' : 'koşul girilmemiş' })),
        h('div', { class: 'card' }, h('h3', { text: 'Doğrulanmamış kayıt' }), h('div', { class: 'big', text: String(g.unverified_records || 0) }),
          h('div', { class: 'muted small', text: 'içe aktarılan, onay bekleyen' }))),
      (g.issues || []).length ? notice(g.issues.join(' · ')) : null,
      h('h2', { text: 'Dönemler' }),
      g.terms.length ? h('div', {}, S.lineChart([{ name: 'Dönem ortalaması', points: g.terms.map((t, i) => [i + 1, t.gpa]) }, { name: 'GNO', points: g.terms.map((t, i) => [i + 1, t.cgpa]) }], { xLabel: 'dönem', yLabel: 'puan' }),
        table(['Dönem', 'Dönem ort.', 'Ağırlık', 'GNO'], g.terms.map((t) => [t.term, num(t.gpa), num(t.weight), num(t.cgpa)])))
        : S.state('Notlu ders kaydı yok.'),
      h('h2', { text: 'Koşullar' }), reqTable(m),
      h('p', { class: 'muted small', text: m.label }));
  };

  function reqTable(m) {
    return m.items.length ? table(['Koşul', 'Durum', 'Ayrıntı', 'Kaynak'], m.items.map((i) => [i.title || i.kind,
      h('span', { class: `pill ${i.satisfied ? 'ok' : 'bad'}`, text: i.satisfied ? 'karşılandı' : 'eksik' }),
      i.missing ? `eksik: ${i.missing.join(', ') || '—'}` : i.need != null ? `${num(i.have)} / ${num(i.need)}` : i.need_ects != null ? `${num(i.have_ects)} / ${num(i.need_ects)} AKTS` : '',
      i.has_source ? i.source : h('span', { class: 'warn-text', text: 'kaynağı yok' })])) : S.state('Mezuniyet koşulu girilmemiş (Program ve dersler → Mezuniyet koşulu).');
  }

  TAB_FN.catalog = async (body, pid) => {
    for (const [kind, title] of [['course', 'Dersler'], ['term', 'Dönemler'], ['grading', 'Not sistemi (harf tablosu)'], ['requirement', 'Mezuniyet koşulları']]) {
      const box = h('div', {}); S.add(body, box);
      await S.crud(box, { module: M, kind, title, filters: { program_id: pid }, hidden: { program_id: pid } });
    }
    const pbox = h('div', {}); S.add(body, pbox);
    await S.crud(pbox, { module: M, kind: 'program', title: 'Program kayıtları' });
  };

  TAB_FN.grades = async (body, pid) => {
    const g = await api(`/api/os/${M}/programs/${pid}/gpa`);
    const attBox = h('div', {});
    const pick = await coursePicker(pid, async (cid) => {
      S.fill(attBox, );
      if (cid) await S.crud(attBox, { module: M, kind: 'attempt', title: 'Ders kayıtları ve notlar', filters: { course_id: cid }, hidden: { course_id: cid } });
    });
    // course score + required final calculators (deterministic backend)
    const comp = h('textarea', { rows: '3', 'aria-label': 'Not bileşenleri (JSON)' }); comp.value = '[{"name":"Vize","weight":40,"score":55},{"name":"Final","weight":60,"score":null}]';
    const tgt = h('input', { type: 'text', value: '50' }); const fmin = h('input', { type: 'text', value: '', placeholder: 'ör. 50 (yönetmeliğinize göre)' });
    const out = h('div', {});
    const calc = h('button', { class: 'btn primary', onclick: async () => {
      try {
        const comps = JSON.parse(comp.value);
        const known = comps.filter((c) => c.score != null); const fin = comps.find((c) => c.score == null);
        const parts = [];
        if (!fin) { const r = await api(`/api/os/${M}/grades/course-score`, { method: 'POST', body: { components: comps } }); parts.push(h('p', {}, h('b', { text: `Ders puanı: ${num(r.score)}` }), ` (${r.formula})`)); }
        else {
          const r = await api(`/api/os/${M}/grades/required-final`, { method: 'POST', body: { known, final_weight: fin.weight, target: Number(tgt.value), final_min: fmin.value ? Number(fmin.value) : null } });
          parts.push(h('p', {}, h('b', { text: `Gerekli final: ${num(r.needed_final)}` }), ` — ${r.achievable ? 'ulaşılabilir' : '100 üzeri: ulaşılamaz'} · bağlayıcı: ${r.binding}`),
            h('p', { class: 'muted small', text: r.formula }), table(['Final', 'Ders puanı', 'Hedef'], r.table.map((x) => [String(x.final), num(x.course_score), x.meets_target ? '✓' : '—'])));
        }
        S.fill(out, ...parts);
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Hesapla');
    S.add(body, h('h2', { text: 'Not ve GNO' }),
      g.terms.length ? table(['Dönem', 'Dönem ort.', 'GNO'], g.terms.map((t) => [t.term, num(t.gpa), num(t.cgpa)])) : state('Notlu kayıt yok.'),
      (g.conditional || []).length ? h('div', {}, h('h3', { text: 'Koşullu harf notları' }), table(['Ders', 'Harf', 'Dönem', 'Ölçüt', 'Değer', 'Geçer mi'], g.conditional.map((c) => [c.code, c.letter, c.term, c.basis, num(c.value), c.passes ? 'evet' : 'hayır']))) : null,
      h('h2', { text: 'Gerekli final / ders puanı hesaplayıcı' }),
      h('p', { class: 'muted small', text: 'Bileşenleri JSON olarak girin; puanı bilinmeyen tek bileşen final kabul edilir. Hesap deterministiktir (Decimal, yukarı yuvarlama); LLM kullanılmaz.' }),
      comp, h('div', { class: 'row' }, h('span', { text: 'Hedef ders puanı' }), tgt, h('span', { text: 'Final alt sınırı' }), fmin, calc), out,
      h('h2', { text: 'Ders kayıtları' }), h('div', { class: 'row' }, pick), attBox);
  };

  TAB_FN.plan = async (body, pid) => {
    const [gr, m] = await Promise.all([api(`/api/os/${M}/programs/${pid}/graph`), api(`/api/os/${M}/programs/${pid}/missing`)]);
    const levels = {};
    gr.nodes.forEach((n) => { (levels[n.level] = levels[n.level] || []).push(n); });
    const out = h('div', {});
    const year = h('input', { type: 'text', 'aria-label': 'Başlangıç yılı', inputmode: 'numeric', value: String(new Date().getMonth() >= 7 ? new Date().getFullYear() : new Date().getFullYear() - 1) });
    const season = h('select', { 'aria-label': 'Başlangıç dönemi' }, ['fall', 'spring'].map((s) => h('option', { value: s, text: SEASON[s] })));
    const limit = h('input', { type: 'text', placeholder: 'program varsayılanı' });
    const summer = h('input', { type: 'checkbox' });
    const run = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, S.loading());
      try {
        const res = await api(`/api/os/${M}/plan`, { method: 'POST', body: { program_id: pid, start_year: Number(year.value), start_season: season.value, credit_limit: limit.value ? Number(limit.value) : null, allow_summer: summer.checked } });
        S.fill(out, h('div', { class: 'notice', text: res.label }),
          table(['Senaryo', 'Dönem sayısı', 'Mezuniyet dönemi', 'Planlanamayan', 'En yüksek yük', 'Azami süre'], res.scenarios.map((s) => [s.name, String(s.terms_used), s.graduation_term || '—', String(s.unscheduled), num(s.max_load),
            s.exceeds_max_years == null ? '—' : s.exceeds_max_years ? h('span', { class: 'err-text', text: `aşıyor (${s.years_from_start} yıl)` }) : `${s.years_from_start} yıl`])),
          h('h3', { text: 'Temel plan' }), table(['Dönem', 'Dersler', 'Yük'], res.scenarios[0].plan.terms.map((t) => [t.label, t.courses.map((c) => c.code).join(', ') || '—', `${num(t.load)} / ${num(t.limit)}`])),
          res.scenarios[0].plan.unscheduled.length ? table(['Planlanamayan', 'Neden'], res.scenarios[0].plan.unscheduled.map((u) => [u.code, u.reason])) : null);
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Planla');
    S.add(body, h('h2', { text: 'Eksikler' }), reqTable(m),
      h('h2', { text: 'Ön koşul grafiği' }),
      gr.cycles.length ? h('div', { class: 'notice', text: `Ön koşul döngüsü: ${gr.cycles.map((c) => c.join(' ↔ ')).join('; ')} — katalog verisini düzeltin.` }) : null,
      gr.unknown.length ? h('div', { class: 'notice', text: `Katalogda olmayan ön koşullar: ${gr.unknown.map((u) => `${u.course}→${u.missing}`).join(', ')}` }) : null,
      gr.nodes.length ? h('div', { class: 'cols2' }, Object.keys(levels).sort((a, b) => a - b).map((lv) => h('div', { class: 'card' }, h('h3', { text: `Seviye ${lv}` }),
        levels[lv].map((n) => h('span', { class: `pill ${n.passed ? 'ok' : n.in_cycle ? 'bad' : ''}`, title: n.title || '', text: n.code }))))) : state('Ders yok.'),
      h('p', { class: 'muted small', text: `Bağlar: ${gr.edges.map((e) => `${e.from}→${e.to}${e.kind === 'corequisite' ? ' (eş koşul)' : ''}`).join(', ') || '—'}` }),
      h('h2', { text: 'Dönem planı ve senaryolar' }),
      h('div', { class: 'row' }, h('span', { text: 'Başlangıç yılı' }), year, season, h('span', { text: 'Kredi sınırı' }), limit, h('label', {}, summer, ' yaz okulu'), run), out);
  };

  TAB_FN.import = async (body, pid) => {
    const file = h('input', { type: 'file', accept: 'application/pdf,.pdf,.txt', 'aria-label': 'Transkript dosyası (PDF ya da metin)' });
    const text = h('textarea', { rows: '6', placeholder: 'veya transkript metnini yapıştırın' });
    const out = h('div', {});
    const parse = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, S.loading());
      try {
        let req = { text: text.value };
        const f = file.files[0];
        if (f) {
          const buf = new Uint8Array(await f.arrayBuffer());
          if (f.name.toLowerCase().endsWith('.pdf')) { let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000)); req = { pdf_base64: btoa(bin) }; }
          else req = { text: new TextDecoder().decode(buf) };
        }
        const res = await api(`/api/os/${M}/transcript/parse`, { method: 'POST', body: req });
        const checks = res.rows.map((r) => h('input', { type: 'checkbox', checked: 'checked', 'aria-label': `İçe aktar: ${r.code || r.title || 'satır'}` }));
        const commit = h('button', { class: 'btn primary', onclick: async () => {
          const rows = res.rows.filter((_, i) => checks[i].checked).map((r) => ({ code: r.code, title: r.title, ects: r.ects, credits: r.credits, letter: r.letter, status: r.status,
            term_year: r.term ? r.term.year : null, term_season: r.term ? r.term.season : null }));
          try { const c = await api(`/api/os/${M}/transcript/commit`, { method: 'POST', body: { program_id: pid, rows } }); out.prepend(h('div', { class: 'notice', text: `${c.created.attempts} kayıt, ${c.created.courses} yeni ders, ${c.created.terms} yeni dönem eklendi. ${c.note}` })); }
          catch (e) { alert(e.message); }
        } }, 'Seçilenleri kaydet (doğrulanmadı olarak)');
        S.fill(out, h('div', { class: 'notice', text: res.note }),
          table(['', 'Kod', 'Ders', 'Kredi', 'AKTS', 'Harf', 'Durum', 'Dönem', 'Güven', 'Uyarılar'], res.rows.map((r, i) => [checks[i], r.code, r.title, num(r.credits), num(r.ects), r.letter, r.status,
            r.term ? r.term.title : '—', `%${Math.round(r.confidence * 100)}`, r.issues.join('; ')])),
          res.unparsed_lines.length ? h('details', {}, h('summary', { text: `Ayrıştırılamayan ${res.unparsed_lines.length} satır` }), h('pre', { text: res.unparsed_lines.join('\n') })) : null,
          h('div', { class: 'row' }, commit));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Ayrıştır (taslak)');
    S.add(body, h('p', { class: 'muted', text: 'PDF transkript yerelde pdftotext ile okunur; hiçbir yere gönderilmez. Sonuç bir taslaktır: onayladığınız satırlar "içe aktarıldı / doğrulanmadı" olarak kaydedilir.' }),
      h('div', { class: 'row' }, file), text, h('div', { class: 'row' }, parse), out);
  };

  TAB_FN.rules = async (body, pid) => {
    S.add(body, h('div', { class: 'notice', text: 'Kaynağı (belge adı ve madde) girilmeyen kurallar kesin bilgi olarak gösterilmez. Yönetmelik metinlerini "Belge" olarak ekleyebilirsiniz; içerik yalnızca bu bilgisayarda saklanır.' }));
    for (const [kind, title] of [['rule', 'Yönetmelik kuralları'], ['document', 'Belgeler'], ['scenario', 'Kayıtlı senaryolar']]) {
      const box = h('div', {}); S.add(body, box);
      await S.crud(box, { module: M, kind, title, filters: { program_id: pid }, hidden: { program_id: pid } });
    }
  };

  // ------------------------------------------------------------ Exam center
  S.register('exams', 'Sınav merkezi', () => guard(async () => {
    const plan = await api(`/api/os/${M}/exams/plan?days=14&daily_minutes=120&tz_offset_min=${S.TZ}`);
    const hist = await api(`/api/os/${M}/study/history`);
    const box = h('div', {});
    const pick = await coursePicker(null, async (cid) => {
      S.fill(box, );
      if (!cid) return;
      for (const [kind, title] of [['exam', 'Sınavlar'], ['topic', 'Konular'], ['study', 'Çalışma kayıtları']]) {
        const b = h('div', {}); S.add(box, b);
        await S.crud(b, { module: M, kind, title, filters: { course_id: cid }, hidden: { course_id: cid } });
      }
    });
    S.fill(view, 
      h('h2', { text: 'Yaklaşan sınavlar' }),
      plan.upcoming.length ? table(['Sınav', 'Ders', 'Tarih', 'Kalan gün', 'Hazırlık', 'Zayıf konular', 'Kart / yanlış'], plan.upcoming.map((u) => [u.title, u.course || '—', u.date, String(u.days_left),
        u.readiness == null ? 'konu yok' : `%${Math.round(u.readiness * 100)}`, (u.weak_topics || []).join(', ') || '—', `${u.due_cards ?? '—'} / ${u.wrong_answers ?? '—'}`]))
        : state('Yaklaşan sınav yok. Aşağıdan ders seçip sınav ekleyin.'),
      h('h2', { text: 'Günlük çalışma planı (14 gün)' }),
      h('p', { class: 'muted small', text: plan.method }),
      plan.schedule.some((d) => d.items.length) ? table(['Gün', 'Dakika', 'Öneriler ve gerekçeleri'], plan.schedule.filter((d) => d.items.length).map((d) => [d.date, String(d.minutes),
        h('div', {}, d.items.map((it) => h('div', {}, h('b', { text: `${it.course} · ${it.exam}: ${it.minutes} dk` }), it.topics.length ? ` — ${it.topics.map((t) => `${t.title} (${t.status})`).join(', ')}` : '',
          h('div', { class: 'muted small', text: it.reasons.join(' · ') }))))])) : state('Plan için yaklaşan sınav gerekli.'),
      h('h2', { text: 'Çalışma geçmişi' }),
      hist.by_course.length ? table(['Ders', 'Toplam dk', 'Oturum', 'Kendi', 'AI destekli'], hist.by_course.map((c) => [c.course || '—', String(c.minutes), String(c.sessions), String(c.self), String(c.ai_assisted)])) : state('Çalışma kaydı yok.'),
      h('h2', { text: 'Sınav, konu ve çalışma kayıtları' }), h('div', { class: 'row' }, pick), box);
  }));
})();
