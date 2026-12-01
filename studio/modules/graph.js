/* V1.4 Personal Knowledge Graph: local SVG drawing (no external libraries), provenance styling,
 * confirm/reject proposed relations, learning paths. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const M = 'graph';
  const SVGNS = 'http://www.w3.org/2000/svg';
  const REL_TR = { prerequisite_of: 'ön koşuludur', related_to: 'ilişkili', derived_from: 'türetilir', implements: 'uygular', used_in: 'kullanılır',
    alternative_to: 'alternatifi', depends_on: 'bağımlı', contradicts: 'çelişir', example_of: 'örneği' };
  const STATUS_TR = { proposed: 'önerildi (onaysız)', confirmed: 'onaylandı', rejected: 'reddedildi' };
  const svgEl = (t, a) => { const e = document.createElementNS(SVGNS, t); for (const [k, v] of Object.entries(a || {})) e.setAttribute(k, v); return e; };

  function draw(g, onPick, selected) {
    if (!g.nodes.length) return state('Grafik boş.');
    const levels = {};
    g.nodes.forEach((n) => { (levels[n.level] = levels[n.level] || []).push(n); });
    const keys = Object.keys(levels).map(Number).sort((a, b) => a - b);
    const colW = 190, rowH = 64, padX = 20, padY = 24;
    const maxRows = Math.max(...keys.map((k) => levels[k].length));
    const W = padX * 2 + keys.length * colW, H = padY * 2 + maxRows * rowH;
    const pos = {};
    keys.forEach((k, ci) => levels[k].sort((a, b) => a.title.localeCompare(b.title, 'tr')).forEach((n, ri) => { pos[n.id] = [padX + ci * colW + 70, padY + ri * rowH + 20]; }));
    const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, class: 'kg', role: 'img' });
    const defs = svgEl('defs');
    const marker = svgEl('marker', { id: 'kgarrow', viewBox: '0 0 10 10', refX: '10', refY: '5', markerWidth: '7', markerHeight: '7', orient: 'auto-start-reverse' });
    marker.append(svgEl('path', { d: 'M 0 0 L 10 5 L 0 10 z', class: 'kg-arrow' }));
    defs.append(marker); svg.append(defs);
    for (const e of g.edges) {
      const a = pos[e.source], b = pos[e.target];
      if (!a || !b) continue;
      const line = svgEl('line', { x1: a[0] + 62, y1: a[1], x2: b[0] - 62, y2: b[1], class: `kg-edge kg-${e.status} kg-p-${e.provenance}`, 'marker-end': 'url(#kgarrow)' });
      const t = svgEl('title'); t.textContent = `${REL_TR[e.type] || e.type} · ${STATUS_TR[e.status]} · ${S.PROV[e.provenance] || e.provenance}`; line.append(t);
      svg.append(line);
    }
    for (const n of g.nodes) {
      const [x, y] = pos[n.id];
      const grp = svgEl('g', { class: `kg-node kg-m-${n.mastery}${n.in_cycle ? ' kg-cycle' : ''}${selected === n.id ? ' kg-sel' : ''}`, tabindex: '0' });
      grp.append(svgEl('rect', { x: x - 62, y: y - 16, width: '124', height: '32', rx: '8' }));
      const tx = svgEl('text', { x, y: y + 4, 'text-anchor': 'middle' }); tx.textContent = n.title.length > 18 ? n.title.slice(0, 17) + '…' : n.title;
      const tt = svgEl('title'); tt.textContent = `${n.title}${n.name_en ? ` (${n.name_en})` : ''} · kanıt ${n.evidence} · ${S.PROV[n.provenance] || n.provenance}`;
      grp.append(tx, tt);
      grp.addEventListener('click', () => onPick(n.id));
      grp.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') onPick(n.id); });
      svg.append(grp);
    }
    return h('div', { class: 'kgwrap' }, svg,
      h('div', { class: 'legend small muted' }, h('span', { text: 'Düz çizgi: onaylandı' }), h('span', { text: 'Kesikli: önerildi (onaysız)' }),
        h('span', { text: 'Kırmızı çerçeve: ön koşul döngüsü' }), h('span', { text: 'Yeşil düğüm: biliyorum · sarı: öğreniyorum' })));
  }

  async function conceptPanel(box, cid, reload) {
    const d = await api(`/api/os/${M}/concepts/${cid}/evidence`);
    const c = d.concept;
    const names = {};
    (await api(`/api/os/${M}/graph`)).nodes.forEach((n) => { names[n.id] = n.title; });
    const decide = (rid, what) => async () => { try { const r = await api(`/api/os/${M}/relations/${rid}/${what}`, { method: 'POST', body: {} }); if (r.cycles && r.cycles.length) alert(`Uyarı: ön koşul döngüsü oluştu: ${r.cycles.map((cy) => cy.map((x) => x.title).join(' → ')).join('; ')}`); reload(cid); } catch (e) { alert(e.message); } };
    const evRow = (e) => [e.kind, e.ref_id && e.kind === 'lesson' ? h('a', { href: `#/lesson/${e.ref_id}/transcript`, text: e.title || `ders ${e.ref_id}` }) : (e.title || '—'),
      e.t != null ? S.fmt(e.t) : e.page ? `s. ${e.page}` : '—', e.quote ? `“${e.quote.slice(0, 200)}”` : '—', e.label || ''];
    const pathOut = h('div', {});
    S.fill(box, h('div', { class: 'card' },
      h('h3', {}, c.title, ' ', S.provBadge(c.provenance)),
      h('dl', { class: 'kv' }, h('dt', { text: 'İngilizce' }), h('dd', { text: c.name_en || '—' }), h('dt', { text: 'Alan' }), h('dd', { text: c.domain || '—' }),
        h('dt', { text: 'Açıklama' }), h('dd', { text: c.description_tr || '—' }), h('dt', { text: 'Durum' }),
        h('dd', {}, h('select', { 'aria-label': 'Hakimiyet düzeyi', onchange: async (ev) => { await api(`/api/os/${M}/e/concept/${cid}`, { method: 'PUT', body: { mastery: ev.target.value } }); reload(cid); } },
          [['unknown', 'bilmiyorum'], ['learning', 'öğreniyorum'], ['known', 'biliyorum']].map(([v, t]) => h('option', { value: v, text: t, selected: c.mastery === v ? 'selected' : null })))),
        h('dt', { text: 'Formüller' }), h('dd', {}, (c.formulas || []).length ? c.formulas.map((f) => h('div', {}, h('code', { text: f }))) : '—'),
        h('dt', { text: 'Öğrenme kanıtı' }), h('dd', { text: `${d.learning.cards} kart, ${d.learning.reviews} tekrar${d.learning.last_review_iso ? ` (son ${d.learning.last_review_iso})` : ''}, ${d.learning.math_problems} matematik problemi, ${d.learning.exam_topics} sınav konusu` })),
      h('h3', { text: 'Kaynak kanıtları' }),
      (c.evidence || []).length ? table(['Tür', 'Kaynak', 'Zaman', 'Alıntı', 'Etiket'], c.evidence.map(evRow)) : state('Kaynak kanıtı yok (kullanıcı ya da model girişi).'),
      h('h3', { text: 'İlişkiler' }),
      d.relations.length ? table(['İlişki', 'Tür', 'Durum', 'Köken', 'Kanıt', ''], d.relations.map((r) => [`${names[r.source_id] || r.source_id} → ${names[r.target_id] || r.target_id}`,
        REL_TR[r.type] || r.type, STATUS_TR[r.status], S.provBadge(r.provenance), String((r.evidence || []).length),
        h('span', { class: 'row nowrap' }, r.status !== 'confirmed' ? h('button', { class: 'btn small', onclick: decide(r.id, 'confirm') }, 'Onayla') : null,
          r.status !== 'rejected' ? h('button', { class: 'btn small danger', onclick: decide(r.id, 'reject') }, 'Reddet') : null)])) : state('İlişki yok.'),
      h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: async () => {
        try {
          const p = await api(`/api/os/${M}/path/${cid}`);
          S.fill(pathOut, h('h3', { text: `Öğrenme yolu → ${p.target}` }),
            h('ol', {}, p.steps.map((s) => h('li', {}, h('b', { text: s.title }), s.is_target ? ' (hedef)' : ` — gerekli: ${s.needed_for.join(', ')}`, ` · ${s.mastery}`))),
            p.skipped_known ? h('p', { class: 'muted small', text: `${p.skipped_known} bilinen kavram atlandı.` }) : null,
            p.warnings.length ? h('div', { class: 'notice', text: `Onaylanmamış ilişkiler: ${p.warnings.join(' · ')}` }) : null, h('p', { class: 'muted small', text: p.note }));
        } catch (e) { S.fill(pathOut, state(`Hata: ${e.message}`, true)); }
      } }, 'Öğrenme yolu çıkar')), pathOut));
  }

  S.register('graph', 'Bilgi grafiği', (sel) => guard(async () => {
    const [ov, g] = await Promise.all([api(`/api/os/${M}/overview`), api(`/api/os/${M}/graph`)]);
    const panel = h('div', {});
    const canvas = h('div', {});
    const msg = h('div', {});
    const reload = async (cid) => {
      const gg = await api(`/api/os/${M}/graph`);
      S.fill(canvas, draw(gg, pick, cid));
      if (cid) await conceptPanel(panel, cid, reload);
    };
    const pick = (cid) => { location.hash = `#/graph/${cid}`; };
    const action = (label, fn, cls = 'btn') => h('button', { class: cls, onclick: async () => {
      S.fill(msg, S.loading());
      try { const r = await fn(); S.fill(msg, h('div', { class: 'notice', text: r })); await reload(Number(sel) || null); } catch (e) { S.fill(msg, state(`Hata: ${e.message}`, true)); }
    } }, label);
    const src = h('input', { type: 'text', placeholder: 'kaynak kavram' }), dst = h('input', { type: 'text', placeholder: 'hedef kavram' });
    const typ = h('select', { 'aria-label': 'İlişki türü' }, Object.entries(REL_TR).map(([k, t]) => h('option', { value: k, text: t })));
    S.fill(view,
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Kavram' }), h('div', { class: 'big', text: String(ov.concepts) })),
        h('div', { class: 'card' }, h('h3', { text: 'İlişki' }), h('div', { class: 'big', text: String(ov.relations) }),
          h('div', { class: 'muted small', text: Object.entries(ov.by_status).map(([k, v]) => `${STATUS_TR[k] || k}: ${v}`).join(' · ') || '—' })),
        h('div', { class: 'card' }, h('h3', { text: 'Köken' }), h('div', { class: 'small', text: Object.entries(ov.by_provenance).map(([k, v]) => `${S.PROV[k] || k}: ${v}`).join(' · ') || '—' })),
        h('div', { class: 'card' }, h('h3', { text: 'Ön koşul döngüsü' }), h('div', { class: `big ${ov.cycles.length ? 'err-text' : ''}`, text: String(ov.cycles.length) }))),
      ov.cycles.length ? h('div', { class: 'notice', text: `Döngüler: ${ov.cycles.map((cy) => cy.map((x) => x.title).join(' ↔ ')).join('; ')}. Öğrenme yolu için bir ilişkiyi reddedin.` }) : null,
      h('div', { class: 'row' },
        action('Ders notlarından kavram çıkar', async () => { const r = await api(`/api/os/${M}/import/notes`, { method: 'POST', body: {} }); return `${r.lessons} ders: ${r.concepts_created} yeni kavram, ${r.concepts_updated} güncellenen, ${r.relations_proposed} önerilen ilişki. ${r.note}`; }, 'btn primary'),
        action('Model ile ilişki öner', async () => { const r = await api(`/api/os/${M}/propose`, { method: 'POST', body: {} }); return `${r.added.length} öneri eklendi (onayınızı bekliyor), ${r.rejected.length} reddedildi. ${r.provenance_rule}`; }),
        action('Başlangıç paketi (robotik zinciri)', async () => { const r = await api(`/api/os/${M}/seed`, { method: 'POST', body: {} }); return `${r.concepts} kavram, ${r.relations} ilişki. ${r.note}`; })),
      h('div', { class: 'row' }, src, typ, dst, action('Bağla (onaylı)', async () => {
        const r = await api(`/api/os/${M}/link`, { method: 'POST', body: { source: src.value, target: dst.value, type: typ.value, create_missing: true } });
        return `${r.relation.title} (${REL_TR[r.relation.type]})${r.cycles.length ? ' — UYARI: döngü oluştu' : ''}`;
      })), msg, canvas, panel,
      h('details', {}, h('summary', { text: 'Kavram ve ilişki kayıtları (tablo)' }), h('div', { id: 'kgcrud' })));
    S.fill(canvas, draw(g, pick, Number(sel) || null));
    if (Number(sel)) await conceptPanel(panel, Number(sel), reload);
    const crudBox = document.getElementById('kgcrud');
    await S.crud(crudBox, { module: M, kind: 'concept', title: 'Kavramlar', onOpen: (it) => pick(it.id) });
  }));
})();
