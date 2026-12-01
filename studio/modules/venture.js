/* V1.8 Engineering Entrepreneurship Lab: problems with evidence labels, product development (BOM, risks),
 * deterministic financial model (Decimal engine on the server), scenarios, sensitivity (tornado) and TCO.
 * Assumptions are never presented as facts: every input carries a verified / assumption / model label. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const M = 'venture';
  const TABS = [['problems', 'Problemler'], ['product', 'Ürün geliştirme'], ['finance', 'Finansal model'], ['scenarios', 'Senaryolar'], ['records', 'Kayıtlar']];
  const ST = { verified: ['Doğrulanmış', 'ok'], assumption: ['Varsayım', 'warn'], model: ['Model önerisi', 'bad'] };
  const pill = (s) => h('span', { class: `pill ${(ST[s] || ['', ''])[1]}`, text: (ST[s] || [s])[0] });
  const FIELDS = [['price', 'Satış fiyatı (birim)', 1000], ['cogs', 'Birim üretim maliyeti', 400], ['other_variable', 'Diğer değişken maliyet (birim)', 100],
    ['fixed_monthly', 'Aylık sabit gider', 20000], ['upfront', 'İlk yatırım', 300000], ['units_per_month', 'Aylık satış adedi (olgun)', 100],
    ['ramp_months', 'Büyüme süresi (ay)', 6], ['ramp_start', 'Başlangıç satış oranı (0–1)', 0.3], ['months', 'Ufuk (ay)', 36],
    ['discount_rate_annual', 'Yıllık iskonto oranı (0,30 = %30)', 0.3]];
  const KEY = 'ult-venture-inputs';
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (_) { saved = null; }
  const model = saved || { currency: 'TRY', labels: {}, fx: null, ...Object.fromEntries(FIELDS.map(([k, , d]) => [k, d])) };
  const persist = () => { try { localStorage.setItem(KEY, JSON.stringify(model)); } catch (_) { /* private mode */ } };
  const money = (x, cur) => (x == null ? '—' : `${num(x, 2)} ${cur || model.currency}`);

  S.register('venture', 'Girişimcilik', (tab = 'problems', id) => guard(async () => {
    S.fill(view, S.tabsBar('venture', TABS, tab),
      h('div', { class: 'notice', text: 'Pazar ve fiyat verileri kaynağı eklenip "doğrulanmış" işaretlenmedikçe varsayımdır. Hesaplar deterministiktir (Decimal); sonuçlar senaryodur, yatırım tavsiyesi değildir. Satış ya da müşteri iletişimi otomatik yapılmaz.' }),
      h('div', { id: 'vbody' }));
    await (T[tab] || T.problems)(document.getElementById('vbody'), Number(id) || null);
  }));
  const T = {};

  // ------------------------------------------------------------ problems
  T.problems = async (body, pid) => {
    const det = h('div', {});
    S.add(body, det, h('div', { id: 'vprob' }));
    await S.crud(document.getElementById('vprob'), { module: M, kind: 'problem', title: 'Problemler', onOpen: (it) => { location.hash = `#/venture/problems/${it.id}`; } });
    if (!pid) return;
    const ov = await api(`/api/os/${M}/problems/${pid}/overview`);
    const p = ov.problem;
    const qOut = h('div', {});
    const ask = h('button', { class: 'btn', onclick: async () => {
      S.fill(qOut, S.loading());
      try {
        const r = await api(`/api/os/${M}/questions`, { method: 'POST', body: { problem_id: pid } });
        S.fill(qOut, h('div', { class: 'card' }, h('h3', {}, 'Sorulacak sorular ve doğrulanacak varsayımlar ', S.provBadge('model')),
          r.empty ? state('Model öneri üretmedi.') : null,
          r.questions.length ? h('ol', {}, r.questions.map((q) => h('li', { text: q }))) : null,
          r.assumptions_to_check.length ? table(['Varsayım', 'Neden önemli', 'Nasıl doğrulanır', 'Durum'], r.assumptions_to_check.map((a) => [a.assumption, a.why, a.how_to_verify, pill('model')])) : null,
          h('p', { class: 'muted small', text: r.disclaimer })));
      } catch (e) { S.fill(qOut, state(`Hata: ${e.message}`, true)); }
    } }, 'Soru ve varsayım listesi öner (model)');
    S.fill(det, h('div', { class: 'card' },
      h('h3', {}, p.title, ' ', S.provBadge(p.provenance)),
      h('dl', { class: 'kv' }, h('dt', { text: 'Sektör' }), h('dd', { text: p.sector || '—' }), h('dt', { text: 'Müşteri' }), h('dd', { text: p.customer || '—' }),
        h('dt', { text: 'Problem' }), h('dd', { text: p.statement || '—' }), h('dt', { text: 'Mevcut çözüm' }), h('dd', { text: p.current_solution || '—' }),
        h('dt', { text: 'Problemin maliyeti' }), h('dd', {}, p.cost_of_problem && p.cost_of_problem.amount != null ? [money(p.cost_of_problem.amount, p.cost_of_problem.currency), ` / ${p.cost_of_problem.period} `, pill(p.cost_of_problem.status)] : '—'),
        h('dt', { text: 'Sıklık' }), h('dd', { text: p.frequency || '—' }),
        h('dt', { text: 'Başarı ölçütleri' }), h('dd', { text: (p.success_criteria || []).map((c) => `${c.metric}: ${c.target} ${c.unit}`).join(' · ') || '—' }),
        h('dt', { text: 'Güvenlik gereksinimleri' }), h('dd', { text: (p.safety_requirements || []).join(' · ') || '—' })),
      h('h3', { text: 'Pazar ve araştırma verileri' }),
      ov.warning ? h('p', { class: 'warn-text small', text: ov.warning }) : null,
      ov.datapoints.length ? table(['Veri', 'Değer', 'Birim', 'Tarih', 'Durum', 'Kaynak'], ov.datapoints.map((d) => [d.title, d.value == null ? '—' : num(d.value, 4), d.unit || '', d.as_of || '—', pill(d.status),
        d.source_ref || (ov.sources.find((s) => s.id === d.source_id) || {}).title || '—'])) : state('Veri noktası yok.'),
      h('div', { class: 'row' }, ask), qOut),
    h('div', { id: 'vdp' }), h('div', { id: 'vsrc' }));
    await S.crud(document.getElementById('vdp'), { module: M, kind: 'datapoint', title: 'Veri noktaları (doğrulanmış için kaynak zorunlu)', filters: { problem_id: pid }, hidden: { problem_id: pid } });
    await S.crud(document.getElementById('vsrc'), { module: M, kind: 'source', title: 'Kaynaklar ve kanıtlar', filters: { problem_id: pid }, hidden: { problem_id: pid } });
  };

  // ------------------------------------------------------------- product
  T.product = async (body, pid) => {
    const det = h('div', {});
    S.add(body, det, h('div', { id: 'vprod' }));
    await S.crud(document.getElementById('vprod'), { module: M, kind: 'product', title: 'Ürünler', onOpen: (it) => { location.hash = `#/venture/product/${it.id}`; } });
    if (!pid) return;
    const p = await api(`/api/os/${M}/e/product/${pid}`);
    const cur = h('select', { 'aria-label': 'Para birimi' }, ['TRY', 'USD', 'EUR', 'GBP'].map((c) => h('option', { value: c, text: c })));
    const rate = h('input', { type: 'text', placeholder: 'kur (isteğe bağlı), ör. 40' });
    const from = h('select', { 'aria-label': 'Çevrilecek para birimi' }, ['USD', 'EUR', 'GBP', 'TRY'].map((c) => h('option', { value: c, text: c })));
    const fxDate = h('input', { type: 'text', placeholder: 'kur tarihi YYYY-AA-GG' });
    const fxSrc = h('input', { type: 'text', placeholder: 'kur kaynağı (ör. TCMB)' });
    const bomOut = h('div', {});
    const calc = h('button', { class: 'btn primary', onclick: async () => {
      const body2 = { currency: cur.value, product_id: pid };
      if (rate.value.trim()) body2.fx = { from: from.value, to: cur.value, rate: Number(rate.value.replace(',', '.')), date: fxDate.value.trim(), source: fxSrc.value.trim() };
      try {
        const r = await api(`/api/os/${M}/calc/bom`, { method: 'POST', body: body2 });
        S.fill(bomOut, table(['Parça', 'Adet', 'Birim', 'Satır', 'Durum', 'Fiyat'], r.lines.map((l) => [l.title, num(l.qty), money(l.unit_cost, r.currency), money(l.line_total, r.currency), l.status, pill(l.price_status)])),
          h('p', {}, h('b', { text: `Toplam ${money(r.total, r.currency)}` }), ` · alınacaklar ${money(r.to_buy_total, r.currency)} · doğrulanmamış fiyatlı satır ${r.unverified_price_lines}`),
          h('p', { class: 'muted small', text: r.note }));
      } catch (e) { S.fill(bomOut, state(`Hata: ${e.message}`, true)); }
    } }, 'BOM toplamı');
    const risks = await api(`/api/os/${M}/products/${pid}/risks`);
    S.fill(det, h('div', { class: 'card' }, h('h3', {}, p.title, ' ', S.provBadge(p.provenance)),
      h('dl', { class: 'kv' }, h('dt', { text: 'Problem-çözüm uyumu' }), h('dd', { text: p.fit_notes || '—' }),
        h('dt', { text: 'Teknik fizibilite' }), h('dd', { text: `${p.feasibility} — ${p.feasibility_notes || ''}` }),
        h('dt', { text: 'Mevcut donanımla prototip' }), h('dd', { text: (p.prototype_hardware || []).join(', ') || '—' }),
        h('dt', { text: 'Eksik donanım' }), h('dd', { text: (p.missing_hardware || []).join(', ') || '—' }),
        h('dt', { text: 'MVP gereksinimleri' }), h('dd', { text: (p.mvp_requirements || []).join(' · ') || '—' }),
        h('dt', { text: 'Simülasyon planı' }), h('dd', { text: p.simulation_plan || '—' }), h('dt', { text: 'Saha doğrulama planı' }), h('dd', { text: p.field_validation_plan || '—' }),
        h('dt', { text: 'Geliştirme / yıllık bakım maliyeti' }), h('dd', {}, p.development_cost && p.development_cost.amount != null ? [money(p.development_cost.amount, p.development_cost.currency), ' ', pill(p.development_cost.status)] : '—', ' / ',
          p.maintenance_cost_year && p.maintenance_cost_year.amount != null ? [money(p.maintenance_cost_year.amount, p.maintenance_cost_year.currency), ' ', pill(p.maintenance_cost_year.status)] : '—')),
      (p.alternatives || []).length ? h('div', {}, h('h3', { text: 'Alternatif çözümler' }), table(['Seçenek', 'Artı', 'Eksi', 'Maliyet notu'], p.alternatives.map((a) => [a.name, a.pros, a.cons, a.cost_note]))) : null,
      h('h3', { text: 'BOM' }), h('div', { class: 'row' }, h('span', { text: 'Para birimi' }), cur, from, rate, fxDate, fxSrc, calc), bomOut,
      h('h3', { text: 'Risk matrisi' }), risks.rows.length ? table(['Risk', 'Kategori', 'Olasılık', 'Etki', 'Skor', 'Düzey', 'Durum'], risks.rows.map((r) => [r.title, r.category, String(r.likelihood), String(r.impact), String(r.score),
        h('span', { class: `pill ${r.level === 'yüksek' ? 'bad' : r.level === 'orta' ? 'warn' : 'ok'}`, text: r.level }), r.status])) : state('Risk girilmemiş.'),
      h('p', { class: 'muted small', text: risks.rule })),
    h('div', { id: 'vbom' }), h('div', { id: 'vrisk' }));
    await S.crud(document.getElementById('vbom'), { module: M, kind: 'bom', title: 'BOM satırları', filters: { product_id: pid }, hidden: { product_id: pid } });
    await S.crud(document.getElementById('vrisk'), { module: M, kind: 'risk', title: 'Riskler', filters: { product_id: pid }, hidden: { product_id: pid } });
  };

  // ------------------------------------------------------------- finance
  function inputForm() {
    const cur = h('select', { 'aria-label': 'Para birimi', onchange: () => { model.currency = cur.value; persist(); } }, ['TRY', 'USD', 'EUR', 'GBP'].map((c) => h('option', { value: c, text: c, selected: model.currency === c ? 'selected' : null })));
    const rows = FIELDS.map(([k, label]) => {
      const inp = h('input', { type: 'text', 'aria-label': k, value: String(model[k] ?? ''), style: 'flex:1 1 auto;min-width:90px;width:auto' });
      inp.addEventListener('change', () => { model[k] = inp.value.trim().replace(',', '.'); persist(); });
      const lab = h('select', { style: 'flex:0 0 auto;width:auto', 'aria-label': `${label} durumu` }, Object.entries(ST).map(([v, [t]]) => h('option', { value: v, text: t, selected: (model.labels[k] || 'assumption') === v ? 'selected' : null })));
      lab.addEventListener('change', () => { model.labels[k] = lab.value; persist(); });
      return h('div', { class: 'field' }, h('label', { class: 'small muted', text: label }), h('div', { class: 'row nowrap' }, inp, lab));
    });
    const fx = model.fx || {};
    const fxFrom = h('select', { 'aria-label': 'Kur: kaynak para birimi' }, ['', 'USD', 'EUR', 'GBP', 'TRY'].map((c) => h('option', { value: c, text: c || 'kur yok', selected: fx.from === c ? 'selected' : null })));
    const fxRate = h('input', { type: 'text', value: fx.rate ?? '', placeholder: 'kur' });
    const fxDate = h('input', { type: 'text', value: fx.date ?? '', placeholder: 'YYYY-AA-GG' });
    const fxSrc = h('input', { type: 'text', value: fx.source ?? '', placeholder: 'kaynak' });
    const syncFx = () => { model.fx = fxFrom.value ? { from: fxFrom.value, to: model.currency, rate: Number(String(fxRate.value).replace(',', '.')), date: fxDate.value.trim(), source: fxSrc.value.trim() } : null; persist(); };
    [fxFrom, fxRate, fxDate, fxSrc].forEach((x) => x.addEventListener('change', syncFx));
    return h('div', { class: 'card' }, h('div', { class: 'row' }, h('span', { text: 'Model para birimi' }), cur),
      h('div', { class: 'fgrid' }, rows),
      h('div', { class: 'row small' }, h('span', { class: 'muted', text: 'Başka para birimindeki girdi için kur (tarih + kaynak zorunlu):' }), fxFrom, fxRate, fxDate, fxSrc),
      h('p', { class: 'muted small', text: 'Değerler model para birimindedir. Her girdinin yanında durumunu seçin: doğrulanmış (kaynaklı) / varsayım / model önerisi.' }));
  }
  const payload = () => {
    const out = { currency: model.currency, labels: model.labels };
    for (const [k] of FIELDS) out[k] = model[k];
    if (model.fx) out.fx = { ...model.fx, to: model.currency };
    return out;
  };
  function renderModel(r) {
    const cfChart = S.lineChart([{ name: 'Aylık net nakit', points: r.cash_flow.map((c) => [c.month, c.net]) },
      { name: 'Kümülatif nakit', points: r.cash_flow.map((c) => [c.month, c.cumulative]) }], { xLabel: 'ay', yLabel: r.currency });
    const ue = r.unit_economics;
    return [h('div', { class: 'grid' },
      h('div', { class: 'card' }, h('h3', { text: 'NPV' }), h('div', { class: 'big', text: money(r.npv, r.currency) }), h('div', { class: 'muted small', text: `aylık iskonto ${num(r.monthly_discount_rate * 100, 4)}%` })),
      h('div', { class: 'card' }, h('h3', { text: 'IRR (yıllık)' }), h('div', { class: 'big', text: r.irr_annual == null ? '—' : `%${num(r.irr_annual * 100, 2)}` })),
      h('div', { class: 'card' }, h('h3', { text: 'ROI (ufuk)' }), h('div', { class: 'big', text: r.roi == null ? '—' : `%${num(r.roi * 100, 1)}` })),
      h('div', { class: 'card' }, h('h3', { text: 'Geri ödeme' }), h('div', { class: 'big', text: r.payback_month == null ? 'ufukta yok' : `${num(r.payback_month, 1)} ay` }))),
    r.warnings.length ? h('div', { class: 'notice', text: r.warnings.join(' · ') }) : null,
    h('h3', { text: 'Birim ekonomisi ve başabaş' }),
    table(['Ölçüt', 'Değer'], [['Brüt kâr (birim)', money(ue.gross_profit_unit, r.currency)], ['Brüt marj', `%${num(ue.gross_margin * 100, 2)}`],
      ['Birim katkı', money(ue.contribution_unit, r.currency)], ['Katkı payı oranı', `%${num(ue.contribution_margin * 100, 2)}`],
      ['Başabaş (aylık adet)', r.break_even.never ? r.break_even.reason : `${num(r.break_even.units_per_month, 2)} (≈ ${num(r.break_even.units_ceil, 0)})`],
      ['Başabaş cirosu (aylık)', r.break_even.never ? '—' : money(r.break_even.revenue_per_month, r.currency)],
      ['Toplam gelir / değişken / sabit', `${money(r.totals.revenue, r.currency)} / ${money(r.totals.variable, r.currency)} / ${money(r.totals.fixed, r.currency)}`]]),
    h('h3', { text: 'Nakit akışı' }), cfChart,
    h('details', {}, h('summary', { text: 'Aylık tablo' }), table(['Ay', 'Adet', 'Gelir', 'Değişken', 'Sabit', 'Net', 'Kümülatif'], r.cash_flow.map((c) => [String(c.month), num(c.units, 1), num(c.revenue), num(c.variable), num(c.fixed), num(c.net), num(c.cumulative)]))),
    h('h3', { text: 'Varsayımlar ve durumları' }), table(['Girdi', 'Değer', 'Durum'], r.assumptions.map((a) => [a.label, String(a.value), h('span', {}, pill(a.status), a.field === 'fx' ? ` ${a.status_tr}` : '')])),
    h('h3', { text: 'Formüller' }), h('ul', { class: 'small' }, r.formulas.map((f) => h('li', { text: f }))),
    h('p', { class: 'warn-text small', text: r.disclaimer })];
  }
  T.finance = async (body) => {
    const out = h('div', {});
    const go = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, S.loading());
      try { S.fill(out, renderModel(await api(`/api/os/${M}/calc/model`, { method: 'POST', body: { inputs: payload() } }))); }
      catch (e) { S.fill(out, state(`Hata: ${e.message}${e.details ? ' — ' + e.details.map((d) => d.msg).join('; ') : ''}`, true)); }
    } }, 'Hesapla');
    const save = h('button', { class: 'btn', onclick: async () => {
      const title = prompt('Model adı', 'Finansal model'); if (!title) return;
      try { await api(`/api/os/${M}/e/model`, { method: 'POST', body: { title, inputs: payload() } }); alert('Kaydedildi (Kayıtlar sekmesi).'); } catch (e) { alert(e.message); }
    } }, 'Modeli kaydet');
    S.add(body, inputForm(), h('div', { class: 'row' }, go, save), out);
  };

  // ----------------------------------------------------------- scenarios
  T.scenarios = async (body) => {
    const out = h('div', {});
    const pct = h('input', { type: 'text', value: '0.2', 'aria-label': 'Değişim oranı', inputmode: 'decimal' });
    const metric = h('select', { 'aria-label': 'Ölçüt' }, [['npv', 'NPV'], ['profit', 'Ufuk sonu kümülatif nakit'], ['break_even_units', 'Başabaş adedi']].map(([v, t]) => h('option', { value: v, text: t })));
    const runSc = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/calc/scenarios`, { method: 'POST', body: { inputs: payload() } });
        const names = { worst: 'Kötü', base: 'Temel', best: 'İyi' };
        S.fill(out, h('h3', { text: 'Kötü / temel / iyi senaryo' }),
          table(['Senaryo', 'Çarpanlar', 'NPV', 'Kümülatif nakit', 'IRR (yıllık)', 'Geri ödeme', 'Başabaş adedi'], Object.entries(r.scenarios).map(([k, v]) => [names[k] || k,
            Object.entries(v.factors).map(([f, x]) => `${f}×${num(x, 2)}`).join(', ') || '—', money(v.npv, r.currency), money(v.profit, r.currency),
            v.irr_annual == null ? '—' : `%${num(v.irr_annual * 100, 1)}`, v.payback_month == null ? 'yok' : `${num(v.payback_month, 1)} ay`,
            v.never_breaks_even ? 'yok' : num(v.break_even_units, 1)])),
          h('p', { class: 'muted small', text: `${r.note} ${r.disclaimer}` }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Senaryoları hesapla');
    const runSens = h('button', { class: 'btn', onclick: async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/calc/sensitivity`, { method: 'POST', body: { inputs: payload(), pct: Number(pct.value.replace(',', '.')), metric: metric.value } });
        const max = Math.max(...r.rows.map((x) => x.swing || 0), 1e-9);
        S.fill(out, h('h3', { text: `Duyarlılık (tornado) — ±%${num(r.pct * 100, 0)}` }),
          table(['Girdi', 'Düşük değer → ölçüt', 'Yüksek değer → ölçüt', 'Salınım', ''], r.rows.map((x) => [x.label, `${num(x.low_value, 2)} → ${num(x.metric_low, 2)}`,
            `${num(x.high_value, 2)} → ${num(x.metric_high, 2)}`, num(x.swing, 2),
            h('div', { class: 'bar', style: 'width:160px' }, h('i', { style: `width:${Math.round(100 * (x.swing || 0) / max)}%` }))])),
          h('p', { class: 'muted small', text: `${r.note} Temel değer: ${num(r.rows[0] ? r.rows[0].base_metric : null, 2)}. ${r.disclaimer}` }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Duyarlılık analizi');
    // TCO
    const tco = { purchase: h('input', { type: 'text', value: '150000', 'aria-label': 'Satın alma maliyeti' }), operation_year: h('input', { type: 'text', value: '12000', 'aria-label': 'Yıllık işletme maliyeti' }),
      maintenance_year: h('input', { type: 'text', value: '8000', 'aria-label': 'Yıllık bakım maliyeti' }), years: h('input', { type: 'text', value: '5', 'aria-label': 'Yıl sayısı' }),
      discount_rate: h('input', { type: 'text', value: '0', 'aria-label': 'İskonto oranı' }), escalation: h('input', { type: 'text', value: '0', 'aria-label': 'Yıllık artış oranı' }) };
    const tcoOut = h('div', {});
    const runTco = h('button', { class: 'btn', onclick: async () => {
      try {
        const b = { currency: model.currency };
        for (const [k, el] of Object.entries(tco)) b[k] = Number(el.value.replace(',', '.'));
        const r = await api(`/api/os/${M}/calc/tco`, { method: 'POST', body: b });
        S.fill(tcoOut, table(['Yıl', 'İşletme', 'Bakım', 'Toplam', 'İndirgenmiş'], r.rows.map((x) => [String(x.year), num(x.operation), num(x.maintenance), num(x.cost), num(x.discounted)])),
          h('p', {}, h('b', { text: `TCO ${money(r.nominal_total, r.currency)}` }), ` · indirgenmiş ${money(r.discounted_total, r.currency)} · yıllık ortalama ${money(r.per_year, r.currency)}`),
          h('ul', { class: 'small muted' }, r.formulas.map((f) => h('li', { text: f }))));
      } catch (e) { S.fill(tcoOut, state(`Hata: ${e.message}`, true)); }
    } }, 'TCO hesapla');
    S.add(body, h('p', { class: 'muted small', text: 'Senaryolar ve duyarlılık, Finansal model sekmesindeki girdileri kullanır.' }),
      h('div', { class: 'row' }, runSc, h('span', { text: '±' }), pct, metric, runSens), out,
      h('h2', { text: 'Toplam sahip olma maliyeti (TCO)' }),
      h('div', { class: 'fgrid' }, Object.entries({ purchase: 'Satın alma', operation_year: 'Yıllık işletme', maintenance_year: 'Yıllık bakım', years: 'Yıl', discount_rate: 'İskonto (0,1 = %10)', escalation: 'Yıllık artış (0,05 = %5)' })
        .map(([k, t]) => h('div', { class: 'field' }, h('label', { class: 'small muted', text: t }), tco[k]))), h('div', { class: 'row' }, runTco), tcoOut);
  };

  // -------------------------------------------------------------- records
  T.records = async (body, mid) => {
    const out = h('div', {});
    S.add(body, out, h('div', { id: 'vmod' }), h('div', { id: 'vdp2' }), h('div', { id: 'vsrc2' }));
    await S.crud(document.getElementById('vmod'), { module: M, kind: 'model', title: 'Kayıtlı finansal modeller', onOpen: (it) => { location.hash = `#/venture/records/${it.id}`; } });
    await S.crud(document.getElementById('vdp2'), { module: M, kind: 'datapoint', title: 'Tüm veri noktaları' });
    await S.crud(document.getElementById('vsrc2'), { module: M, kind: 'source', title: 'Tüm kaynaklar' });
    if (mid) {
      try {
        const r = await api(`/api/os/${M}/models/${mid}/run`, { method: 'POST', body: {} });
        S.fill(out, h('h2', { text: 'Kayıtlı modelin sonucu' }), renderModel(r));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    }
  };
})();
