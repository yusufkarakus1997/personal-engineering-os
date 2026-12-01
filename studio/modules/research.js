/* V1.5 Academic Research Studio: papers with page references, cited Q&A, projects, gap evidence rules,
 * optional metadata adapters (off by default), BibTeX/Markdown export and report templates. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view } = S;
  const M = 'research';
  const TABS = [['papers', 'Makaleler'], ['ask', 'Soru-cevap'], ['projects', 'Araştırma projeleri'], ['net', 'Dış metadata (isteğe bağlı)'], ['export', 'Kaynakça ve şablonlar']];
  const KIND_TR = { abstract: 'Özet', introduction: 'Giriş', related: 'İlgili çalışmalar', method: 'Yöntem', experiments: 'Deneyler', results: 'Sonuçlar',
    discussion: 'Tartışma', limitations: 'Sınırlılıklar', conclusion: 'Sonuç', references: 'Kaynakça', acknowledgements: 'Teşekkür', other: 'Diğer' };

  S.register('research', 'Akademik araştırma', (tab = 'papers', id) => guard(async () => {
    S.fill(view, S.tabsBar('research', TABS, tab), h('div', { id: 'rbody' }));
    await (T[tab] || T.papers)(document.getElementById('rbody'), Number(id) || null);
  }));
  const T = {};

  T.papers = async (body, pid) => {
    const file = h('input', { type: 'file', accept: 'application/pdf,.pdf', 'aria-label': 'Makale PDF dosyası' });
    const msg = h('div', {});
    const up = h('button', { class: 'btn primary', onclick: async () => {
      const f = file.files[0]; if (!f) return;
      S.fill(msg, S.loading());
      try {
        const buf = new Uint8Array(await f.arrayBuffer()); let bin = '';
        for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
        const r = await api(`/api/os/${M}/papers`, { method: 'POST', body: { file_name: f.name, pdf_base64: btoa(bin) } });
        S.fill(msg, h('div', { class: 'notice', text: `"${r.paper.title}": ${r.pages} sayfa, ${r.sections} bölüm, ${r.references} kaynak, ${r.extracts} formül/tablo/şekil. ${r.note}` }));
        location.hash = `#/research/papers/${r.paper.id}`;
      } catch (e) { S.fill(msg, state(`Hata: ${e.message}`, true)); }
    } }, 'PDF ekle');
    S.add(body, h('p', { class: 'muted', text: 'PDF yerelde okunur (pdftotext); sayfa numaraları korunur. Taranmış (görüntü) PDF için OCR bu sürümde yok. Ücretli yayınların erişim korumaları aşılmaz: yalnızca elinizdeki PDF eklenir.' }),
      h('div', { class: 'row' }, file, up), msg, h('div', { id: 'pdet' }), h('div', { id: 'plist' }));
    if (pid) await paperDetail(document.getElementById('pdet'), pid);
    await S.crud(document.getElementById('plist'), { module: M, kind: 'paper', title: 'Makaleler', onOpen: (it) => { location.hash = `#/research/papers/${it.id}`; } });
  };

  async function paperDetail(box, pid) {
    const p = await api(`/api/os/${M}/e/paper/${pid}`);
    const [refs, ex] = await Promise.all([api(`/api/os/${M}/e/reference?paper_id=${pid}`), api(`/api/os/${M}/e/extract?paper_id=${pid}`)]);
    const out = h('div', {});
    const pageBox = h('div', {});
    const showPage = async (n) => { const r = await api(`/api/os/${M}/papers/${pid}/pages?page=${n}`); S.fill(pageBox, r.pages.length ? h('div', { class: 'card' }, h('h3', { text: `Sayfa ${n}` }), h('pre', { text: r.pages[0].text })) : state('Sayfa boş.')); };
    const summarize = (kind) => async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/papers/${pid}/summarize`, { method: 'POST', body: { section: kind } });
        S.fill(out, h('div', { class: 'card' }, h('h3', {}, `${r.section} özeti `, S.provBadge('model')),
          r.bullets.length ? h('ul', {}, r.bullets.map((b) => h('li', {}, b.text, h('span', { class: 'muted small', text: ` (s. ${b.pages.join(', ')})` })))) : state('Sayfa referanslı özet üretilmedi.'),
          r.dropped_without_page ? h('p', { class: 'warn-text small', text: `${r.dropped_without_page} madde sayfa referansı olmadığı için atıldı.` }) : null,
          h('p', { class: 'muted small', text: r.disclaimer })));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    };
    S.fill(box, h('div', { class: 'card' },
      h('h3', {}, p.title, ' ', S.provBadge(p.provenance)),
      h('dl', { class: 'kv' }, h('dt', { text: 'Yazarlar' }), h('dd', { text: (p.authors || []).join(', ') || '—' }), h('dt', { text: 'Yıl / yayın' }), h('dd', { text: `${p.year || '—'} · ${p.venue || '—'}` }),
        h('dt', { text: 'DOI / arXiv' }), h('dd', { text: `${p.doi || '—'} · ${p.arxiv_id || '—'}` }), h('dt', { text: 'Anahtar kelimeler' }), h('dd', { text: (p.keywords || []).join(', ') || '—' }),
        h('dt', { text: 'Özet' }), h('dd', { text: p.abstract || '—' })),
      h('p', { class: 'muted small', text: 'Metadata PDF metninden sezgisel çıkarıldıysa kontrol edip "Düzenle" ile düzeltin.' }),
      h('h3', { text: 'Bölümler' }),
      (p.sections || []).length ? table(['Bölüm', 'Tür', 'Sayfa', ''], p.sections.map((s) => [s.name, KIND_TR[s.kind] || s.kind, h('button', { class: 'linkbtn', onclick: () => showPage(s.page), text: `s. ${s.page}` }),
        ['references', 'acknowledgements'].includes(s.kind) ? '' : h('button', { class: 'btn small', onclick: summarize(s.kind) }, 'Özetle (model)')])) : state('Bölüm başlığı bulunamadı.'),
      out, pageBox,
      h('details', {}, h('summary', { text: `Formül, tablo ve şekil (${ex.items.length})` }), table(['Tür', 'Sayfa', 'Metin'], ex.items.map((x) => [x.kind, String(x.page), x.title + (x.text ? ': ' + x.text : '')]))),
      h('details', {}, h('summary', { text: `Kaynakça (${refs.items.length})` }), table(['#', 'Kaynak', 'Yıl', 'DOI'], refs.items.map((x) => [String(x.number || ''), x.raw, String(x.year || ''), x.doi || ''])))));
  }

  T.ask = async (body) => {
    const q = h('input', { type: 'search', placeholder: 'ör. engebeli zeminde konum hatası ne kadar azaldı?' });
    const out = h('div', {});
    const go = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, h('div', { class: 'state', text: 'Makale sayfalarında aranıyor ve cevaplanıyor…' }));
      try {
        const r = await api(`/api/os/${M}/ask`, { method: 'POST', body: { question: q.value } });
        S.fill(out,
          r.insufficient ? h('div', { class: 'notice', text: r.note || 'Bulunan sayfalar soruyu cevaplamıyor; cevap üretilmedi.' })
            : h('div', { class: 'card' }, h('h3', {}, 'Cevap ', S.provBadge('model')), h('p', { text: r.answer }), h('p', { class: 'small' }, 'Dayanak: ', r.citations.map((c) => h('span', { class: 'badge b-src_pa', text: `[${c}]` }))),
              h('p', { class: 'muted small', text: r.disclaimer })),
          r.sources.length ? table(['#', 'Makale', 'Sayfa', 'Pasaj'], r.sources.map((s) => [`[${s.n}]`, h('a', { href: `#/research/papers/${s.paper_id}`, text: s.paper }), `s. ${s.page}`, s.text.slice(0, 300) + '…'])) : null);
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Sor');
    S.add(body, h('div', { class: 'row' }, q, go), h('p', { class: 'muted small', text: 'Cevap yalnızca kütüphanenizdeki makale sayfalarından üretilir; listede olmayan kaynak numaraları atılır. Sayfa bulunamazsa model hiç çağrılmaz.' }), out);
  };

  T.projects = async (body, id) => {
    const det = h('div', {});
    S.add(body, det, h('div', { id: 'prj' }));
    await S.crud(document.getElementById('prj'), { module: M, kind: 'project', title: 'Araştırma projeleri', onOpen: (it) => { location.hash = `#/research/projects/${it.id}`; } });
    if (!id) return;
    const g = await api(`/api/os/${M}/projects/${id}/gap`);
    S.fill(det, h('div', { class: 'card' }, h('h3', { text: `${g.project} — boşluk değerlendirmesi` }),
      h('div', { class: `notice`, text: g.label }),
      table(['Kural', 'Değer', 'Durum'], g.checks.map((c) => [c.rule, String(c.value), h('span', { class: `pill ${c.ok ? 'ok' : 'bad'}`, text: c.ok ? 'tamam' : 'eksik' })])),
      h('p', { class: 'muted small', text: 'Kurallar: okunan makale sayısı, kayıtlı literatür aramaları ve farklı veri tabanları (projenin search_log alanı). Kurallar karşılansa bile "kesin boşluk" denmez.' })),
    h('div', { id: 'pnotes' }), h('div', { id: 'pcomp' }));
    await S.crud(document.getElementById('pnotes'), { module: M, kind: 'note', title: 'Notlar, kanıtlar, açık problemler, deney planı', filters: { project_id: id }, hidden: { project_id: id } });
    await S.crud(document.getElementById('pcomp'), { module: M, kind: 'comparison', title: 'Makale karşılaştırması', filters: { project_id: id }, hidden: { project_id: id } });
  };

  T.net = async (body) => {
    const cfg = await api(`/api/os/${M}/net/config`);
    const ck = (k) => h('input', { type: 'checkbox', checked: cfg[k] ? 'checked' : null, 'data-k': k });
    const boxes = { enabled: ck('enabled'), crossref: ck('crossref'), arxiv: ck('arxiv'), openalex: ck('openalex') };
    const key = h('input', { type: 'text', placeholder: cfg.openalex_key_set ? 'OpenAlex anahtarı kayıtlı (değiştirmek için yazın)' : 'OpenAlex API anahtarı (isteğe bağlı)' });
    const out = h('div', {});
    const save = h('button', { class: 'btn', onclick: async () => {
      const b = Object.fromEntries(Object.entries(boxes).map(([k, el]) => [k, el.checked]));
      if (key.value.trim()) b.openalex_api_key = key.value.trim();
      try { await api(`/api/os/${M}/net/config`, { method: 'POST', body: b }); location.reload(); } catch (e) { alert(e.message); }
    } }, 'Kaydet');
    const ad = h('select', { 'aria-label': 'Kaynak' }, ['crossref', 'arxiv', 'openalex'].map((x) => h('option', { value: x, text: x })));
    const kind = h('select', { 'aria-label': 'Arama türü' }, h('option', { value: 'doi', text: 'DOI / arXiv kimliği' }), h('option', { value: 'query', text: 'Başlık araması' }));
    const val = h('input', { type: 'text', placeholder: 'ör. 10.1115/1.3662552 veya 1706.03762' });
    const prev = h('button', { class: 'btn primary', onclick: async () => {
      try {
        const p = await api(`/api/os/${M}/net/preview`, { method: 'POST', body: { adapter: ad.value, kind: kind.value, value: val.value } });
        const go = h('button', { class: 'btn primary', disabled: p.allowed ? null : 'disabled', onclick: async () => {
          S.fill(out, S.loading());
          try {
            const r = await api(`/api/os/${M}/net/fetch`, { method: 'POST', body: { adapter: ad.value, kind: kind.value, value: val.value, confirm: true } });
            S.fill(out, h('p', { class: 'muted small', text: `${r.adapter} · ${r.url} · ${r.retrieved_at}` }),
              r.items.length ? table(['Başlık', 'Yazarlar', 'Yıl', 'Yayın', 'DOI', ''], r.items.map((it) => [it.title, (it.authors || []).slice(0, 4).join(', '), String(it.year || ''), it.venue || '', it.doi || it.arxiv_id || '',
                h('button', { class: 'btn small', onclick: async () => { try { await api(`/api/os/${M}/net/import`, { method: 'POST', body: { item: { ...it, retrieved_at: r.retrieved_at } } }); alert('Makale kaydı eklendi (yalnızca metadata).'); } catch (e) { alert(e.message); } } }, 'Ekle')]))
                : state('Sonuç yok.'));
          } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
        } }, 'Onayla ve gönder');
        S.fill(out, h('div', { class: 'notice' }, 'Gönderilecek istek: ', h('code', { text: p.url }), p.allowed ? '' : ' — adaptör kapalı (önce yukarıdan açın).'), go);
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Önizle');
    S.add(body, h('div', { class: 'card' }, h('h3', { text: 'Ağ ayarları (varsayılan: kapalı)' }), h('ul', { class: 'small' }, cfg.rules.map((r) => h('li', { text: r }))),
      h('div', { class: 'row' }, h('label', {}, boxes.enabled, ' Ağ adaptörlerini etkinleştir'), h('label', {}, boxes.crossref, ' Crossref'), h('label', {}, boxes.arxiv, ' arXiv'), h('label', {}, boxes.openalex, ' OpenAlex')),
      h('div', { class: 'row' }, key, save), h('p', { class: 'muted small', text: `Bugünkü kullanım: ${Object.entries(cfg.usage_today).map(([k, v]) => `${k} ${v}`).join(', ')} · User-Agent: ${cfg.user_agent}` })),
    h('div', { class: 'row' }, ad, kind, val, prev), out);
  };

  T.export = async (body) => {
    const projects = (await api(`/api/os/${M}/e/project`)).items;
    const sel = h('select', { 'aria-label': 'Projeye göre süz' }, h('option', { value: '', text: 'Tüm makaleler' }), projects.map((p) => h('option', { value: p.id, text: p.title })));
    const out = h('pre', {});
    const get = async (path, name, type) => {
      const r = await fetch(path, { credentials: 'same-origin', headers: { 'X-ULT-Studio': '1' } });
      const t = await r.text(); out.textContent = t; if (r.ok && name) S.download(name, t, type);
    };
    const q = () => (sel.value ? `?project_id=${sel.value}` : '');
    S.add(body, h('div', { class: 'row' }, sel,
      h('button', { class: 'btn', onclick: () => get(`/api/os/${M}/export/bibtex${q()}`, 'kaynakca.bib', 'application/x-bibtex') }, 'BibTeX indir'),
      h('button', { class: 'btn', onclick: () => get(`/api/os/${M}/export/markdown${q()}`, 'kaynakca.md', 'text/markdown') }, 'Markdown indir'),
      h('button', { class: 'btn', onclick: () => { if (!sel.value) return alert('Önce bir proje seçin'); get(`/api/os/${M}/projects/${sel.value}/template/tubitak`, 'tubitak_taslak.md', 'text/markdown'); } }, 'TÜBİTAK tarzı başvuru taslağı'),
      h('button', { class: 'btn', onclick: () => { if (!sel.value) return alert('Önce bir proje seçin'); get(`/api/os/${M}/projects/${sel.value}/template/technical`, 'teknik_rapor.md', 'text/markdown'); } }, 'Teknik rapor taslağı')),
    h('p', { class: 'muted small', text: 'Şablonlar resmî form değildir; TÜBİTAK çağrı belgesinin güncel sürümünü kontrol edin. Kaynakça yalnızca kütüphanenizdeki kayıtlardan üretilir (kaynak uydurulmaz).' }), out);
  };
})();
