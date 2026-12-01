/* V1.7 Hardware inventory + robot engineering calculators, and the Project center. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;

  // ------------------------------------------------------------ hardware
  const HW = 'hardware';
  const CALC_FIELDS = {
    drive_torque: [['mass', 'kg', '40'], ['wheel_radius', 'm', '0.1'], ['slope', 'deg', '15'], ['rolling_resistance', '1', '0.03'], ['acceleration', 'm/s^2', '0.2'],
      ['speed', 'm/s', '1'], ['driven_wheels', '1', '2'], ['efficiency', '1', '0.85'], ['safety_factor', '1', '1.5'], ['motor_rated_torque', 'N*m', '']],
    slip_risk: [['mass', 'kg', '40'], ['slope', 'deg', '15'], ['friction', '1', '0.6'], ['driven_load_share', '1', '1'], ['acceleration', 'm/s^2', '0.2']],
    tipping: [['cg_height', 'm', '0.4'], ['track_width', 'm', '0.5'], ['wheelbase', 'm', '0.6'], ['cg_from_rear', 'm', ''], ['slope', 'deg', '20']],
    bandwidth: [['link_capacity', 'Mbit/s', '40'], ['streams', 'json', '[{"name":"Kamera","rate_hz":30,"size_bytes":921600,"compression":0.1},{"name":"LiDAR","rate_hz":10,"size_bytes":14400}]']],
    storage: [['data_rate', 'MB/s', '3'], ['duration', 'h', '4'], ['disk', 'GB', '256']],
    cpu_load: [['available_cores', '1', '6'], ['processes', 'json', '[{"name":"nav2","cores":0.8},{"name":"slam_toolbox","cores":1.2}]']],
    compatibility: [['host', 'json', '{"logic_v":3.3,"interfaces":["I2C","UART","USB"],"rail_current":2}'], ['devices', 'json', '[{"name":"IMU","logic_v":3.3,"interfaces":["I2C"],"current_a":0.01}]']],
    battery: [['voltage', 'V', '24'], ['capacity', 'Ah', '20'], ['load', 'W', '120'], ['dod', '1', '0.8'], ['efficiency', '1', '0.9']],
    power_budget: [['bus_voltage', 'V', '24'], ['margin', '1', '0.2'], ['loads', 'json', '[{"name":"Jetson","power":25},{"name":"Motorlar","power":200,"duty":0.4}]']],
  };
  function verifBox(r) {
    const v = r.verification;
    return h('div', {},
      v ? table(['Kontrol', 'Durum', 'Ayrıntı'], v.steps.filter((s) => s.status !== 'n/a').map((s) => [s.name, h('span', { class: `pill ${s.status === 'ok' ? 'ok' : 'bad'}`, text: s.status }), s.detail])) : null,
      (r.risk_checks || []).length ? h('div', {}, h('h3', { text: 'Tasarım riski kontrolleri' }),
        table(['Kontrol', 'Sonuç', 'Ayrıntı'], r.risk_checks.map((c) => [c.name, h('span', { class: `pill ${c.ok ? 'ok' : 'bad'}`, text: c.ok ? 'uygun' : 'RİSK' }), c.detail]))) : null);
  }
  async function calcForm(base, fields, defaults) {
    const { calculators, note } = await api(`${base}`);
    const sel = h('select', { 'aria-label': 'Hesaplayıcı' }, Object.entries(calculators).map(([k, t]) => h('option', { value: k, text: t })));
    const form = h('div', { class: 'fgrid' });
    const out = h('div', {});
    const build = () => S.fill(form, (fields[sel.value] || []).map(([name, unit, def]) => h('div', { class: 'field' },
      h('label', { class: 'small muted', text: `${name}${unit && !['json', '1'].includes(unit) ? ` (${unit})` : ''}` }),
      unit === 'json' ? Object.assign(h('textarea', { rows: '3', 'data-k': name, 'data-u': unit, 'aria-label': name }), { value: def })
        : h('input', { type: 'text', value: def, 'data-k': name, 'data-u': unit, 'aria-label': `${name}${unit && unit !== '1' ? ` (${unit})` : ''}` }))));
    sel.addEventListener('change', build); build();
    const go = h('button', { class: 'btn primary', onclick: async () => {
      const inputs = {};
      for (const el of form.querySelectorAll('[data-k]')) {
        const k = el.dataset.k, u = el.dataset.u, raw = el.value.trim(); if (!raw) continue;
        if (u === 'json') { try { inputs[k] = JSON.parse(raw); } catch (_) { S.fill(out, state(`${k}: geçersiz JSON`, true)); return; } }
        else { const m = raw.match(/^(-?[\d.,]+(?:e-?\d+)?)\s*(.*)$/i); if (!m) { S.fill(out, state(`${k}: sayı bekleniyor`, true)); return; } inputs[k] = { value: Number(m[1].replace(',', '.')), unit: m[2] || u }; }
      }
      S.fill(out, S.loading());
      try {
        const r = await api(`${base}/${sel.value}`, { method: 'POST', body: { inputs } });
        S.fill(out, table(['Sonuç', 'Değer', 'Birim'], Object.values(r.results).map((x) => [x.label, typeof x.value === 'number' ? num(x.value, 6) : String(x.value), x.unit])),
          r.rows ? table(Object.keys(r.rows[0] || {}), r.rows.map((x) => Object.values(x).map((v) => (typeof v === 'number' ? num(v, 4) : String(v))))) : null,
          r.issues && r.issues.length ? table(['Cihaz', 'Sorun'], r.issues.map((x) => [x.device, x.issue])) : null,
          h('h3', { text: 'Formüller' }), h('ul', {}, r.formulas.map((f) => h('li', {}, h('code', { text: f })))),
          r.assumptions.length ? [h('h3', { text: 'Varsayımlar ve sınırlamalar' }), h('ul', {}, r.assumptions.map((f) => h('li', { text: f })))] : null,
          r.warnings.length ? h('div', { class: 'notice', text: r.warnings.join(' · ') }) : null, verifBox(r), h('p', { class: 'warn-text small', text: r.note }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Hesapla');
    return h('div', {}, h('div', { class: 'row' }, sel, go), h('p', { class: 'muted small', text: 'Değeri birimiyle yazabilirsiniz (ör. "12 in", "36 km/h"). Yanlış boyut hata verir.' }), form, out, h('p', { class: 'muted small', text: note }));
  }

  S.register('hardware', 'Donanım envanteri', (tab = 'inventory') => guard(async () => {
    const TABS = [['inventory', 'Envanter'], ['calc', 'Mühendislik hesapları']];
    S.fill(view, S.tabsBar('hardware', TABS, tab), h('div', { id: 'hwbody' }));
    const body = document.getElementById('hwbody');
    if (tab === 'calc') { S.add(body, await calcForm(`/api/os/${HW}/calc`, CALC_FIELDS)); return; }
    const ov = await api(`/api/os/${HW}/overview`);
    const msg = h('div', {});
    const csvIn = h('input', { type: 'file', accept: '.csv,text/csv', 'aria-label': 'Envanter CSV dosyası' });
    const dsItem = h('select', { 'aria-label': 'Veri sayfasının bileşeni' }, (await api(`/api/os/${HW}/e/item`)).items.map((i) => h('option', { value: i.id, text: i.title })));
    const dsFile = h('input', { type: 'file', accept: 'application/pdf,.pdf', 'aria-label': 'Veri sayfası PDF dosyası' });
    S.add(body,
      h('div', { class: 'grid' }, h('div', { class: 'card' }, h('h3', { text: 'Malzeme' }), h('div', { class: 'big', text: String(ov.items) })),
        h('div', { class: 'card' }, h('h3', { text: 'Envanter değeri' }), h('div', { text: Object.entries(ov.inventory_value).map(([k, v]) => `${num(v)} ${k}`).join(' · ') || '—' }), h('div', { class: 'muted small', text: ov.note })),
        h('div', { class: 'card' }, h('h3', { text: 'Arızalı' }), h('div', { class: 'big', text: String(ov.broken.length) }), h('div', { class: 'muted small', text: ov.broken.join(', ') }))),
      h('p', { class: 'muted small', text: 'Bu modül yalnızca envanterdir: donanıma ya da robotlara hiçbir komut göndermez.' }),
      h('div', { class: 'row' }, h('button', { class: 'btn', onclick: async () => { const r = await fetch(`/api/os/${HW}/export.csv`, { credentials: 'same-origin', headers: { 'X-ULT-Studio': '1' } }); S.download('envanter.csv', await r.text(), 'text/csv'); } }, 'CSV dışa aktar'),
        csvIn, h('button', { class: 'btn', onclick: async () => {
          const f = csvIn.files[0]; if (!f) return;
          try { const r = await api(`/api/os/${HW}/import.csv`, { method: 'POST', body: { csv: await f.text() } }); S.fill(msg, h('div', { class: 'notice', text: `${r.imported} satır eklendi (içe aktarıldı etiketiyle).` })); }
          catch (e) { S.fill(msg, state(`Hata: ${e.message}${e.details ? ' — ' + e.details.join(' · ') : ''}`, true)); }
        } }, 'CSV içe aktar')),
      h('div', { class: 'row' }, h('span', { text: 'Veri sayfası (PDF):' }), dsItem, dsFile, h('button', { class: 'btn', onclick: async () => {
        const f = dsFile.files[0]; if (!f) return;
        const buf = new Uint8Array(await f.arrayBuffer()); let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
        try { const r = await api(`/api/os/${HW}/datasheets`, { method: 'POST', body: { item_id: Number(dsItem.value), file_name: f.name, pdf_base64: btoa(bin) } }); S.fill(msg, h('div', { class: 'notice', text: r.note })); }
        catch (e) { S.fill(msg, state(`Hata: ${e.message}`, true)); }
      } }, 'Yükle')), msg, h('div', { id: 'hwlist' }));
    await S.crud(document.getElementById('hwlist'), { module: HW, kind: 'item', title: 'Malzemeler' });
  }));

  // ------------------------------------------------------------ projects
  const PM = 'projects';
  const PTABS = [['dashboard', 'Genel bakış'], ['requirement', 'Gereksinimler'], ['architecture', 'Mimari'], ['bom', 'BOM'], ['milestone', 'Kilometre taşları'],
    ['test', 'Test planı'], ['result', 'Test sonuçları'], ['risk', 'Riskler'], ['fmea', 'FMEA'], ['decision', 'Kararlar'], ['debt', 'Teknik borç'], ['progress', 'Haftalık ilerleme'], ['release', 'Sürümler']];
  S.register('projects', 'Proje merkezi', (pid, tab = 'dashboard') => guard(async () => {
    pid = Number(pid) || null;
    if (!pid) {
      const sum = await api(`/api/os/${PM}/summary`);
      S.fill(view, sum.projects.length ? table(['Proje', 'Tür', 'Durum', 'Sonraki kilometre taşı', 'Açık risk', 'Açık teknik borç'], sum.projects.map((p) => [
        h('a', { href: `#/projects/${p.id}/dashboard`, text: p.title }), p.kind, p.status, p.next_milestone ? `${p.next_milestone.title} (${p.next_milestone.due})` : '—', String(p.open_risks), String(p.open_debt)]))
        : state('Henüz proje yok. Farmerbot, EnergyGuard gibi projelerinizi ekleyin.'), h('div', { id: 'pmlist' }),
      h('p', { class: 'muted small', text: 'Proje klasörü (repo_path) yalnızca metin olarak saklanır; dosyalarınız taranmaz ve değiştirilmez.' }));
      await S.crud(document.getElementById('pmlist'), { module: PM, kind: 'project', title: 'Projeler', onOpen: (it) => { location.hash = `#/projects/${it.id}/dashboard`; } });
      return;
    }
    S.fill(view, S.tabsBar(`projects/${pid}`, PTABS, tab), h('div', { id: 'pmbody' }));
    const body = document.getElementById('pmbody');
    if (tab !== 'dashboard') { await S.crud(body, { module: PM, kind: tab, filters: { project_id: pid }, hidden: { project_id: pid } }); return; }
    const d = await api(`/api/os/${PM}/${pid}/dashboard`);
    const heat = h('table', { class: 'heat' }, h('tbody', {}, [4, 3, 2, 1, 0].map((li) => h('tr', {}, h('th', { text: `O${li + 1}` }),
      [0, 1, 2, 3, 4].map((im) => { const n = d.risks.heatmap[li][im]; const sc = (li + 1) * (im + 1); return h('td', { class: `hm ${sc >= 15 ? 'hm-h' : sc >= 8 ? 'hm-m' : 'hm-l'}`, text: n ? String(n) : '' }); })))),
    h('tfoot', {}, h('tr', {}, h('th', { text: '' }), [1, 2, 3, 4, 5].map((i) => h('th', { text: `E${i}` })))));
    S.add(body, h('h2', { text: d.project.title }),
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Gereksinim izlenebilirliği' }), h('div', { class: 'big', text: `${d.requirements.verified_by_test}/${d.requirements.total}` }), h('div', { class: 'muted small', text: `testle doğrulanan · ${d.requirements.with_test} gereksinimin testi var` })),
        h('div', { class: 'card' }, h('h3', { text: 'Açık yüksek risk' }), h('div', { class: `big ${d.risks.open_high ? 'err-text' : ''}`, text: String(d.risks.open_high) })),
        h('div', { class: 'card' }, h('h3', { text: 'Kilometre taşı' }), h('div', { class: 'big', text: `${d.milestones.done}/${d.milestones.total}` }), h('div', { class: 'muted small', text: d.milestones.overdue.length ? `gecikmiş: ${d.milestones.overdue.join(', ')}` : 'gecikme yok' })),
        h('div', { class: 'card' }, h('h3', { text: 'Çalışma saati' }), h('div', { class: 'big', text: `${num(d.progress.hours_self)} sa` }), h('div', { class: 'muted small', text: `kendi · ${num(d.progress.hours_ai_assisted)} sa AI destekli (ayrı tutulur)` }))),
      h('h3', { text: 'Gereksinimler' }), d.requirements.rows.length ? table(['Kod', 'Gereksinim', 'Öncelik', 'Test', 'Doğrulama'], d.requirements.rows.map((q) => [q.code, q.title, q.priority, q.has_test ? '✓' : '—',
        q.verified_by_test ? (q.sim_only ? 'yalnızca simülasyon' : 'test geçti') : '—'])) : state('Gereksinim yok.'),
      h('p', { class: 'muted small', text: d.requirements.note }),
      h('div', { class: 'cols2' }, h('div', {}, h('h3', { text: 'Risk ısı haritası (olasılık × etki, açık riskler)' }), heat),
        h('div', {}, h('h3', { text: 'FMEA — en yüksek RPN' }), d.fmea.top.length ? table(['Öğe', 'Hata türü', 'RPN', 'Şiddet'], d.fmea.top.map((f) => [f.title, f.failure_mode, String(f.rpn), String(f.severity)])) : state('FMEA kaydı yok.'),
          h('p', { class: 'muted small', text: d.fmea.note }))),
      h('h3', { text: 'BOM' }), h('p', { text: `Toplam: ${Object.entries(d.bom.totals).map(([k, v]) => `${num(v)} ${k}`).join(' · ') || '—'} · alınacak: ${Object.entries(d.bom.to_buy).map(([k, v]) => `${num(v)} ${k}`).join(' · ') || '—'}${d.bom.missing_cost ? ` · ${d.bom.missing_cost} satırın fiyatı yok` : ''}` }),
      d.bom.stock_issues.length ? h('div', { class: 'notice', text: `Envanter uyumsuzlukları: ${d.bom.stock_issues.join(' · ')}` }) : null,
      h('p', { class: 'warn-text small', text: d.safety_note }));
  }));
})();
