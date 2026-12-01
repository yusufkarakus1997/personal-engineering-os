/* V1.9 Career & portfolio: evidence-based competency estimates, portfolio, ATS-friendly CV, job posting comparison. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const M = 'career';
  const PART_TR = { learning: 'Öğrenme', quiz: 'Quiz', independent: 'Bağımsız çözüm', applied: 'Uygulamalı görev', simulation: 'Simülasyon', projects: 'Proje' };

  S.register('career', 'Kariyer', (tab = 'competencies') => guard(async () => {
    const TABS = [['competencies', 'Yetkinlikler'], ['posting', 'İş ilanı karşılaştırma'], ['self', 'Öz değerlendirme']];
    S.fill(view, S.tabsBar('career', TABS, tab), h('div', { id: 'cbody' }));
    const body = document.getElementById('cbody');
    if (tab === 'self') { await S.crud(body, { module: M, kind: 'selfassessment', title: 'Öz değerlendirmeler (puana katılmaz, ayrı gösterilir)' }); return; }
    if (tab === 'posting') {
      const txt = h('textarea', { rows: '8', placeholder: 'İlan metnini yapıştırın (yalnızca bu bilgisayarda işlenir).' });
      const title = h('input', { type: 'text', placeholder: 'ilan başlığı' }), comp = h('input', { type: 'text', placeholder: 'şirket' });
      const useModel = h('input', { type: 'checkbox' });
      const out = h('div', {});
      S.add(body, h('div', { class: 'row' }, title, comp), txt, h('div', { class: 'row' }, h('label', {}, useModel, ' Gereksinimleri model ile de çıkar (yalnızca ilanda harfiyen geçenler alınır)'),
        h('button', { class: 'btn primary', onclick: async () => {
          S.fill(out, S.loading());
          try {
            const r = await api(`/api/os/${M}/postings/compare`, { method: 'POST', body: { text: txt.value, title: title.value || 'İş ilanı', company: comp.value, use_model: useModel.checked } });
            S.fill(out, table(['Yetkinlik', 'Kanıt puanı', 'Durum', 'AI destekli çalışma', 'Öz değerlendirme'], r.rows.map((x) => [x.label, num(x.evidence_score, 1),
              h('span', { class: `pill ${x.status === 'güçlü' ? 'ok' : x.status === 'kısmen' ? 'warn' : 'bad'}`, text: x.status }), String(x.assisted), x.self_level == null ? '—' : `${x.self_level}/5`])),
              r.unmatched_skills.length ? h('p', {}, h('b', { text: 'Kanıt kaydı olmayan araç/beceriler: ' }), r.unmatched_skills.join(', ')) : null,
              r.model_requirements.length ? h('p', { class: 'small' }, S.provBadge('model'), ` Modelin ilandan aldığı gereksinimler: ${r.model_requirements.join(' · ')} (${r.model_dropped_not_in_posting} uydurma öğe atıldı)`) : null,
              h('h3', { text: 'Kişisel öğrenme planı' }), r.plan.length ? h('ol', {}, r.plan.map((p) => h('li', {}, h('b', { text: `${p.competency}: ` }), p.why, h('ul', {}, p.steps.map((s) => h('li', { text: s })))))) : state('Eksik yetkinlik bulunmadı.'),
              h('p', { class: 'muted small', text: r.note }));
          } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
        } }, 'Karşılaştır')), out, h('div', { id: 'plist' }));
      await S.crud(document.getElementById('plist'), { module: M, kind: 'posting', title: 'Kayıtlı ilanlar', columns: ['company', 'date'] });
      return;
    }
    const d = await api(`/api/os/${M}/competencies`);
    const rows = Object.entries(d.competencies).sort((a, b) => b[1].evidence_score - a[1].evidence_score);
    S.add(body, h('div', { class: 'notice', text: d.note }),
      table(['Yetkinlik', 'Kanıt puanı', 'Bant', ...Object.values(PART_TR), 'AI destekli', 'Öz değ.'], rows.map(([k, v]) => [v.label,
        h('div', {}, h('div', { class: 'bar' }, h('i', { style: `width:${v.evidence_score}%` })), h('span', { class: 'small', text: num(v.evidence_score, 1) })), v.band,
        ...Object.keys(PART_TR).map((p) => `${v.parts[p].count} → ${num(v.parts[p].points, 1)}`), String(v.assisted_count), v.self_level == null ? '—' : `${v.self_level}/5`])),
      h('p', { class: 'muted small', text: `Formül: ${d.formula.rule}. Ağırlıklar ${JSON.stringify(d.formula.weights)}, üst sınırlar ${JSON.stringify(d.formula.caps)}.` }),
      h('details', {}, h('summary', { text: 'Kanıt kayıtları' }), rows.filter(([, v]) => v.evidence_score > 0).map(([k]) => h('div', {}, h('h3', { text: d.competencies[k].label }),
        h('ul', {}, Object.entries(d.evidence[k]).flatMap(([part, items]) => items.slice(0, 8).map((it) => h('li', { text: `${PART_TR[part] || part}: ${it.title || it.kind} (${it.kind} #${it.id})` }))))))));
  }));

  S.register('portfolio', 'Portföy', () => guard(async () => {
    const projects = ('projects' in (await api('/api/os/modules')).modules.reduce((a, m) => ({ ...a, [m.name]: 1 }), {}))
      ? (await api('/api/os/projects/e/project')).items : [];
    const psel = h('select', { 'aria-label': 'Proje' }, projects.map((p) => h('option', { value: p.id, text: p.title })));
    const msg = h('div', {});
    const dl = async (path, name, type) => { const r = await fetch(path, { credentials: 'same-origin', headers: { 'X-ULT-Studio': '1' } });
      if (!r.ok) { const j = await r.json().catch(() => ({})); S.fill(msg, state(`Hata: ${(j.error && j.error.message) || r.status}`, true)); return; }
      if (type === 'application/pdf') { const b = await r.blob(); const a = h('a', { download: name }); a.href = URL.createObjectURL(b); document.body.append(a); a.click(); a.remove(); }
      else S.download(name, await r.text(), type); };
    S.fill(view, h('div', { class: 'notice', text: 'CV ve portföy yalnızca sizin girdiğiniz bilgilerden ve kayıtlı kanıtlardan üretilir; olmayan deneyim veya başarı eklenmez. Her portföy öğesinde sizin katkınız ve yapay zekâ katkısı ayrı yazılır. Otomatik başvuru veya paylaşım yapılmaz.' }),
      h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => dl(`/api/os/${M}/cv.md`, 'cv.md', 'text/markdown') }, 'CV (Markdown, ATS uyumlu)'),
        h('button', { class: 'btn', onclick: () => dl(`/api/os/${M}/cv.pdf`, 'cv.pdf', 'application/pdf') }, 'CV (PDF)'),
        h('button', { class: 'btn', onclick: () => dl(`/api/os/${M}/portfolio.md`, 'portfolio.md', 'text/markdown') }, 'Portföy (Markdown)')),
      projects.length ? h('div', { class: 'row' }, h('span', { text: 'Projeden taslak oluştur:' }), psel, h('button', { class: 'btn', onclick: async () => {
        try { await api(`/api/os/${M}/portfolio/from-project/${psel.value}`, { method: 'POST', body: {} }); location.reload(); } catch (e) { S.fill(msg, state(`Hata: ${e.message}`, true)); }
      } }, 'Oluştur')) : null, msg,
      h('div', { id: 'pf' }), h('div', { id: 'pr' }), h('div', { id: 'ex' }), h('div', { id: 'ed' }));
    await S.crud(document.getElementById('pf'), { module: M, kind: 'portfolio', title: 'Portföy öğeleri' });
    await S.crud(document.getElementById('pr'), { module: M, kind: 'profile', title: 'Profil (yalnızca yerel)' });
    await S.crud(document.getElementById('ex'), { module: M, kind: 'experience', title: 'Deneyim (yalnızca sizin girdikleriniz)' });
    await S.crud(document.getElementById('ed'), { module: M, kind: 'education', title: 'Eğitim' });
  }));
})();
