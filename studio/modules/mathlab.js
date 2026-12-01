/* V1.2 Mathematics & Engineering Lab. Results come from the deterministic engine (SymPy/SciPy in a sandbox);
 * model explanations are optional and labelled. MathML from the server is rebuilt through an allow-list. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const M = 'mathlab';
  const NS = 'http://www.w3.org/1998/Math/MathML';
  const TAGS = new Set(['math', 'mrow', 'mi', 'mn', 'mo', 'msup', 'msub', 'msubsup', 'mfrac', 'msqrt', 'mroot', 'mtable', 'mtr', 'mtd',
    'mtext', 'mspace', 'mover', 'munder', 'munderover', 'mstyle', 'mpadded', 'mphantom', 'menclose', 'mfenced']);
  const ATTRS = new Set(['mathvariant', 'stretchy', 'fence', 'separator', 'open', 'close', 'separators', 'columnalign', 'linethickness',
    'accent', 'accentunder', 'notation', 'lspace', 'rspace', 'form', 'largeop', 'movablelimits', 'symmetric', 'displaystyle']);

  // Rebuild server MathML into DOM nodes (allow-listed tags/attributes, text via textContent). mfenced → mrow + mo.
  // SymPy emits MathML named entities that plain XML does not define; map the known ones, drop the rest.
  const ENT = { InvisibleTimes: '\u2062', ApplyFunction: '\u2061', InvisibleComma: '\u2063', ExponentialE: 'e', ImaginaryI: 'i', dd: 'd',
    pi: '\u03c0', infin: '\u221e', PlusMinus: '\u00b1', int: '\u222b', sum: '\u2211', prod: '\u220f', partial: '\u2202',
    ne: '\u2260', le: '\u2264', ge: '\u2265', lt: '&lt;', gt: '&gt;', amp: '&amp;', middot: '\u00b7', times: '\u00d7', minus: '\u2212' };
  function mathNode(ml) {
    try {
      ml = String(ml).replace(/&([A-Za-z]+);/g, (m, n) => (n in ENT ? ENT[n] : ''));
      const doc = new DOMParser().parseFromString(`<math xmlns="${NS}" display="block">${ml}</math>`, 'application/xml');
      if (doc.getElementsByTagName('parsererror').length) return null;
      const copy = (src) => {
        if (src.nodeType === 3) return document.createTextNode(src.nodeValue);
        if (src.nodeType !== 1 || !TAGS.has(src.localName)) return null;
        if (src.localName === 'mfenced') {
          const row = document.createElementNS(NS, 'mrow');
          const open = document.createElementNS(NS, 'mo'); open.textContent = src.getAttribute('open') ?? '(';
          const close = document.createElementNS(NS, 'mo'); close.textContent = src.getAttribute('close') ?? ')';
          row.append(open);
          const kids = [...src.childNodes].map(copy).filter(Boolean);
          kids.forEach((k, i) => { if (i) { const sep = document.createElementNS(NS, 'mo'); sep.textContent = ','; row.append(sep); } row.append(k); });
          row.append(close);
          return row;
        }
        const el = document.createElementNS(NS, src.localName);
        for (const a of src.attributes) if (ATTRS.has(a.name)) el.setAttribute(a.name, a.value);
        for (const c of src.childNodes) { const k = copy(c); if (k) el.append(k); }
        return el;
      };
      return copy(doc.documentElement);
    } catch (_) { return null; }
  }
  window.StudioMath = Object.freeze({ mathNode });

  function show(o) {
    if (!o) return h('span', { class: 'muted', text: '—' });
    const node = o.mathml ? mathNode(o.mathml) : null;
    const latex = h('button', { class: 'btn small', title: 'LaTeX kopyala', onclick: () => navigator.clipboard && navigator.clipboard.writeText(o.latex || o.text) }, 'LaTeX');
    return h('div', { class: 'mathbox' }, node || h('code', { text: o.text }), h('div', { class: 'row small muted' }, h('code', { text: o.text.length > 160 ? o.text.slice(0, 160) + '…' : o.text }), latex));
  }
  const VERIF_TR = { verified: 'Doğrulandı', partially_verified: 'Kısmen doğrulandı', unverified: 'Doğrulanamadı', failed: 'Doğrulama BAŞARISIZ' };
  function verification(v) {
    if (!v) return null;
    const cls = v.overall === 'verified' ? 'ok' : v.overall === 'failed' ? 'bad' : 'warn';
    return h('div', { class: 'card' }, h('h3', {}, 'Doğrulama ', h('span', { class: `pill ${cls}`, text: VERIF_TR[v.overall] || v.overall })),
      table(['Aşama', 'Durum', 'Ayrıntı'], v.steps.filter((s) => s.status !== 'n/a').map((s) => [s.name, h('span', { class: `pill ${s.status === 'ok' ? 'ok' : s.status === 'fail' ? 'bad' : 'warn'}`, text: s.status }), s.detail])),
      h('p', { class: 'muted small', text: 'Sayısal doğruluğun tek otoritesi deterministik hesaptır (SymPy/SciPy). Uygulanamayan aşamalar listelenmez.' }));
  }
  function explainBox(op, problem, resultText, ver) {
    const out = h('div', {});
    const ask = (mode) => async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/explain`, { method: 'POST', body: { op, problem, result: resultText, verification: ver || '', mode } });
        S.fill(out, h('div', { class: 'card' }, h('h3', {}, mode === 'hint' ? 'İpucu' : 'Açıklama', ' ', S.provBadge('model')),
          r.empty ? state('Model açıklama üretmedi.') : h('ol', {}, r.steps.map((s) => h('li', { text: s }))),
          r.concerns.length ? h('p', { class: 'warn-text small', text: `Model notu: ${r.concerns.join(' · ')}` }) : null,
          h('p', { class: 'muted small', text: r.disclaimer })));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    };
    return h('div', {}, h('div', { class: 'row' }, h('button', { class: 'btn', onclick: ask('explain') }, 'Adım adım açıkla (model)'),
      h('button', { class: 'btn', onclick: ask('hint') }, 'Yalnızca ipucu (model)')), out);
  }
  function saveBtn(req, res, statement) {
    return h('button', { class: 'btn', onclick: async () => {
      const title = prompt('Problem adı', statement.slice(0, 60)); if (!title) return;
      const ans = res.result ? res.result.text : res.solutions ? JSON.stringify(res.solutions.map((x) => x.text || x)).slice(0, 190) : '';
      try { await api(`/api/os/${M}/e/problem`, { method: 'POST', body: { title, op: req.op, statement, request: req, answer_text: ans.slice(0, 190), verification: (res.verification || {}).overall || '' } }); alert('Kaydedildi'); }
      catch (e) { alert(e.message); }
    } }, 'Problemi kaydet');
  }
  const inp = (ph, v = '', wide) => h('input', { type: 'text', placeholder: ph, value: v, class: wide ? 'wide' : null });

  const TABS = [['calc', 'Hesap'], ['ode', 'Diferansiyel denklem'], ['linalg', 'Lineer cebir'], ['stats', 'İstatistik ve sayısal'],
    ['control', 'Kontrol sistemleri'], ['eng', 'Mühendislik hesapları'], ['practice', 'Çözümümü kontrol et'], ['saved', 'Kayıtlı problemler']];

  S.register('math', 'Matematik laboratuvarı', (tab = 'calc') => guard(async () => {
    S.fill(view, S.tabsBar('math', TABS, tab), h('div', { id: 'mbody' }));
    const body = document.getElementById('mbody');
    S.add(body, h('p', { class: 'muted small', text: 'İfade yazımı: 2x, x^2, sin(x), exp(x), ln(x), sqrt(x), pi, e, oo (sonsuz). Ondalık için nokta ya da virgül. Kod çalıştırılmaz: girdi güvenli bir ayrıştırıcıyla işlenir.' }));
    await (T[tab] || T.calc)(body);
  }));

  const T = {};
  T.calc = async (body) => {
    const op = h('select', { 'aria-label': 'İşlem' }, [['simplify', 'Sadeleştir'], ['diff', 'Türev'], ['integrate', 'İntegral'], ['limit', 'Limit'], ['series', 'Taylor serisi'],
      ['solve', 'Denklem çöz'], ['multivar', 'Çok değişkenli (gradyan, Hessian, kritik nokta)'], ['laplace', 'Laplace'], ['ilaplace', 'Ters Laplace'], ['fourier', 'Fourier']]
      .map(([v, t]) => h('option', { value: v, text: t })));
    const expr = inp('ifade, ör. x^2*sin(x)  (denklem çözmek için: x^2-5x+6=0; birden çok denklem için ; ile ayırın)', '', true);
    const v = inp('değişken (x)'); const extra1 = inp('alt sınır / nokta / mertebe'); const extra2 = inp('üst sınır');
    const out = h('div', {});
    const go = h('button', { class: 'btn primary', onclick: async () => {
      const req = { op: op.value };
      if (op.value === 'solve') req.equations = expr.value.split(';').map((x) => x.trim()).filter(Boolean); else req.expr = expr.value;
      if (v.value) req.var = v.value.trim();
      if (op.value === 'diff' && extra1.value) req.order = Number(extra1.value);
      if (op.value === 'integrate' && extra1.value) { req.lower = extra1.value; req.upper = extra2.value; }
      if (['limit', 'series'].includes(op.value) && extra1.value) req.at = extra1.value;
      if (op.value === 'series' && extra2.value) req.n = Number(extra2.value);
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/compute`, { method: 'POST', body: req });
        const parts = [];
        if (r.result) parts.push(h('h3', { text: 'Sonuç' }), show(r.result));
        if (r.note) parts.push(h('p', { class: 'muted small', text: r.note }));
        if (r.solutions) parts.push(h('h3', { text: r.no_real_solution ? 'Gerçek çözüm yok' : 'Çözümler' }),
          r.solutions.length ? table(Object.keys(r.solutions[0]), r.solutions.map((s) => Object.values(s).map(show))) : null,
          (r.complex_solutions || []).length ? h('div', {}, h('p', { class: 'muted', text: 'Karmaşık çözümler:' }), r.complex_solutions.map(show)) : null);
        if (r.gradient) parts.push(h('h3', { text: 'Gradyan' }), ...r.gradient.map(show), h('h3', { text: 'Hessian' }), show(r.hessian),
          h('h3', { text: 'Kritik noktalar' }), (r.critical_points || []).length ? table(['Nokta', 'Tür', 'Hessian özdeğerleri'], r.critical_points.map((c) => [Object.entries(c.point).map(([k, x]) => `${k}=${x.text}`).join(', '), c.kind, c.hessian_eigs.join(', ')])) : state('Kritik nokta bulunamadı.'));
        if (r.convention) parts.push(h('p', { class: 'muted small', text: `Kural: ${r.convention}` }));
        parts.push(verification(r.verification), saveBtn(req, r, expr.value),
          explainBox(req.op, expr.value, r.result ? r.result.text : JSON.stringify(r.solutions || r.critical_points || '').slice(0, 2000), r.verification && r.verification.overall));
        S.fill(out, ...parts);
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Hesapla');
    S.add(body, h('div', { class: 'row' }, op, v), expr, h('div', { class: 'row' }, extra1, extra2, go),
      h('p', { class: 'muted small', text: 'Türev: ek alan = mertebe. İntegral: alt/üst sınır (boşsa belirsiz integral). Limit: nokta (oo = sonsuz). Seri: nokta ve terim sayısı.' }), out);
  };

  T.ode = async (body) => {
    const eq = inp("ör. y'' + 3y' + 2y = 0   ya da   y' = x*y", '', true);
    const fn = inp('fonksiyon (y)', 'y'); const vv = inp('değişken (x)', 'x');
    const ics = h('div', {});
    const addIc = () => { const k = h('select', { 'aria-label': 'Başlangıç koşulu türevi' }, [0, 1, 2, 3].map((i) => h('option', { value: i, text: i ? `${"y" + "'".repeat(i)}` : 'y' }))); const at = inp('nokta', '0'); const val = inp('değer');
      ics.append(h('div', { class: 'row ic' }, k, h('span', { text: '(' }), at, h('span', { text: ') =' }), val)); };
    const out = h('div', {});
    const collect = () => [...ics.querySelectorAll('.ic')].map((r) => { const [k, at, val] = r.querySelectorAll('select, input'); return { k: Number(k.value), at: at.value || '0', value: val.value }; }).filter((x) => x.value !== '');
    const solve = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, S.loading());
      const req = { op: 'ode', equation: eq.value, func: fn.value || 'y', var: vv.value || 'x', ics: collect() };
      try {
        const r = await api(`/api/os/${M}/compute`, { method: 'POST', body: req });
        S.fill(out, h('h3', { text: `Mertebe ${r.order} · Tür: ${r.types.join(', ') || 'sınıflandırılamadı'}` }),
          r.solutions.length ? r.solutions.map(show) : state('Kapalı biçimli çözüm bulunamadı.'), verification(r.verification), saveBtn(req, r, eq.value),
          explainBox('ode', `${eq.value} ; koşullar ${JSON.stringify(req.ics)}`, r.solutions.map((s) => s.text).join(' ; '), r.verification.overall));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Çöz');
    const prop = inp('kendi çözümünüz, ör. exp(-x)*(2 - exp(-x))', '', true);
    const check = h('button', { class: 'btn', onclick: async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/practice/check`, { method: 'POST', body: { op: 'ode_check', equation: eq.value, func: fn.value || 'y', var: vv.value || 'x', ics: collect(), proposal: prop.value } });
        S.fill(out, h('h3', { class: r.correct ? 'ok-text' : 'err-text', text: r.correct ? 'Çözümünüz doğru ✓' : 'Çözümünüz denklemi/koşulları sağlamıyor' }), verification(r.verification));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Çözümümü kontrol et');
    addIc();
    S.add(body, eq, h('div', { class: 'row' }, h('span', { text: 'Fonksiyon' }), fn, h('span', { text: 'Değişken' }), vv),
      h('h3', { text: 'Başlangıç koşulları (isteğe bağlı)' }), ics, h('div', { class: 'row' }, h('button', { class: 'btn small', onclick: addIc }, '+ koşul'), solve),
      h('div', { class: 'row' }, prop, check),
      h('p', { class: 'muted small', text: 'Desteklenen türler: ayrılabilir, homojen, Bernoulli, tam (exact), birinci mertebe lineer, sabit katsayılı ikinci/yüksek mertebe, Euler–Cauchy; başlangıç değer problemleri. Doğrulama: yerine koyma (checkodesol), başlangıç koşulu, bağımsız sayısal çözüm (solve_ivp).' }), out);
  };

  T.linalg = async (body) => {
    const mat = h('textarea', { rows: '4', 'aria-label': 'Matris (her satır bir satır, boşlukla ayrılmış)' }); mat.value = '2 1\n1 2';
    const bvec = inp('b vektörü (isteğe bağlı), ör. 3 5');
    const opsBox = h('div', { class: 'row' }, ['det', 'rank', 'inv', 'eigen', 'rref', 'nullspace', 'trace', 'svd'].map((o) => h('label', {}, h('input', { type: 'checkbox', value: o, checked: ['det', 'rank', 'inv', 'eigen'].includes(o) ? 'checked' : null }), ` ${o}`)));
    const out = h('div', {});
    const go = h('button', { class: 'btn primary', onclick: async () => {
      const matrix = mat.value.trim().split('\n').map((r) => r.trim().split(/[\s;]+/).filter(Boolean));
      const ops = [...opsBox.querySelectorAll('input:checked')].map((x) => x.value);
      const req = { op: 'linalg', matrix, ops, b: bvec.value.trim() ? bvec.value.trim().split(/[\s,;]+/) : [] };
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/compute`, { method: 'POST', body: req });
        const rows = [];
        for (const k of ['det', 'trace', 'inv', 'rref', 'transpose']) if (r[k]) rows.push([k, show(r[k])]);
        if (r.inv_note) rows.push(['inv', r.inv_note]);
        if (r.rank != null) rows.push(['rank', String(r.rank)]);
        if (r.eigen) rows.push(['özdeğer / özvektör', h('div', {}, r.eigen.map((e) => h('div', {}, show(e.value), h('span', { class: 'muted small', text: `katlılık ${e.multiplicity}` }), e.vectors.map(show))))]);
        if (r.nullspace) rows.push(['sıfır uzayı', r.nullspace.length ? h('div', {}, r.nullspace.map(show)) : '{0}']);
        if (r.solve) rows.push(['A·x = b', h('div', {}, r.solve.map(show), r.solve_note ? h('span', { class: 'muted', text: r.solve_note }) : null)]);
        if (r.singular_values) rows.push(['tekil değerler', r.singular_values.map((x) => num(x, 6)).join(', ') + (r.condition_number ? ` · koşul sayısı ${num(r.condition_number, 4)}` : '')]);
        S.fill(out, table(['', 'Sonuç'], rows), verification(r.verification));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Hesapla');
    S.add(body, h('p', { class: 'muted small', text: 'Her satır bir matris satırı; öğeler boşlukla ayrılır. Sembolik öğe olabilir (ör. a, 2*k). En fazla 8×8.' }), mat, opsBox, h('div', { class: 'row' }, bvec, go), out);
  };

  T.stats = async (body) => {
    const data = h('textarea', { rows: '3', placeholder: 'veri: 2 4 4 4 5 5 7 9' });
    const data2 = h('textarea', { rows: '2', placeholder: 'ikinci örneklem (t testi için, isteğe bağlı)' });
    const out = h('div', {});
    const nums = (t) => t.split(/[\s,;]+/).map((x) => x.replace(',', '.')).filter(Boolean).map(Number);
    const run = (req) => async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/compute`, { method: 'POST', body: req() });
        const v = r.verification; delete r.verification; delete r.op; delete r.provenance;
        S.fill(out, table(['Değer', 'Sonuç'], Object.entries(r).map(([k, x]) => [k, Array.isArray(x) ? x.map((y) => num(y, 6)).join(' … ') : typeof x === 'number' ? num(x, 8) : String(x)])), verification(v));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    };
    const mu = inp('μ0 / μ', '0'), sigma = inp('σ', '1'), a = inp('a', '-1'), b = inp('b', '1');
    const n = inp('n', '10'), p = inp('p', '0.3'), k = inp('k', '3'), lam = inp('λ', '2');
    const fexpr = inp('f(x), ör. cos(x) - x'), fa = inp('a', '0'), fb = inp('b', '1');
    S.add(body, h('h3', { text: 'Tanımlayıcı istatistik ve t testi' }), data, data2,
      h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: run(() => ({ op: 'stats', stats: { kind: 'describe', data: nums(data.value) } })) }, 'Tanımla'),
        h('button', { class: 'btn', onclick: run(() => ({ op: 'stats', stats: { kind: 'ttest', data: nums(data.value), data2: data2.value.trim() ? nums(data2.value) : null, mu0: Number(mu.value) } })) }, 't testi')),
      h('h3', { text: 'Dağılımlar' }),
      h('div', { class: 'row' }, h('span', { text: 'Normal' }), mu, sigma, a, b, h('button', { class: 'btn', onclick: run(() => ({ op: 'stats', stats: { kind: 'normal', mu: Number(mu.value), sigma: Number(sigma.value), a: Number(a.value), b: Number(b.value) } })) }, 'P(a<X<b)')),
      h('div', { class: 'row' }, h('span', { text: 'Binom' }), n, p, k, h('button', { class: 'btn', onclick: run(() => ({ op: 'stats', stats: { kind: 'binomial', n: Number(n.value), p: Number(p.value), k: Number(k.value) } })) }, 'P(X=k)'),
        h('span', { text: 'Poisson' }), lam, h('button', { class: 'btn', onclick: run(() => ({ op: 'stats', stats: { kind: 'poisson', lam: Number(lam.value), k: Number(k.value) } })) }, 'P(X=k)')),
      h('h3', { text: 'Sayısal yöntemler ve optimizasyon' }),
      h('div', { class: 'row' }, fexpr, fa, fb,
        h('button', { class: 'btn', onclick: run(() => ({ op: 'numeric', numeric: { kind: 'root', expr: fexpr.value, a: Number(fa.value), b: Number(fb.value) } })) }, 'Kök (brentq)'),
        h('button', { class: 'btn', onclick: run(() => ({ op: 'numeric', numeric: { kind: 'quad', expr: fexpr.value, a: Number(fa.value), b: Number(fb.value) } })) }, 'Sayısal integral'),
        h('button', { class: 'btn', onclick: run(() => ({ op: 'numeric', numeric: { kind: 'minimize', expr: fexpr.value, x0: [Number(fa.value)] } })) }, 'Minimize')), out);
  };

  T.control = async (body) => {
    const numIn = inp('pay katsayıları, ör. 4', '4'), denIn = inp('payda, ör. 1 1.2 4', '1 1.2 4');
    const kp = inp('Kp', '10'), ki = inp('Ki', '5'), kd = inp('Kd', '1');
    const out = h('div', {});
    const vec = (t) => t.trim().split(/[\s,;]+/).map(Number);
    const plots = (r) => [
      r.step ? h('div', {}, h('h3', { text: 'Basamak yanıtı' }), S.lineChart([{ name: 'y(t)', points: r.step.t.map((t, i) => [t, r.step.y[i]]) }], { xLabel: 't [s]' })) : null,
      r.bode ? h('div', {}, h('h3', { text: 'Bode' }), S.lineChart([{ name: '|G| dB', points: r.bode.w.map((w, i) => [w, r.bode.mag_db[i]]) }], { logX: true, xLabel: 'ω [rad/s]', yLabel: 'dB' }),
        S.lineChart([{ name: 'faz', points: r.bode.w.map((w, i) => [w, r.bode.phase_deg[i]]) }], { logX: true, xLabel: 'ω [rad/s]', yLabel: '°' })) : null,
      r.nyquist ? h('div', {}, h('h3', { text: 'Nyquist' }), S.lineChart([{ name: 'G(jω)', points: r.nyquist.re.map((x, i) => [x, r.nyquist.im[i]]) }, { name: 'ayna', points: r.nyquist.re.map((x, i) => [x, -r.nyquist.im[i]]) }], { xLabel: 'Re', yLabel: 'Im' })) : null];
    const summary = (r) => h('dl', { class: 'kv' },
      h('dt', { text: 'TF' }), h('dd', { text: r.tf ? `(${r.tf.num}) / (${r.tf.den})` : '—' }),
      h('dt', { text: 'Kutuplar' }), h('dd', { text: (r.poles || []).map((p) => `${num(p[0], 4)}${p[1] ? (p[1] > 0 ? '+' : '−') + num(Math.abs(p[1]), 4) + 'j' : ''}`).join(', ') }),
      h('dt', { text: 'Kararlı' }), h('dd', { text: r.stable ? 'evet' : 'hayır' }),
      r.step_info ? [h('dt', { text: 'Yükselme / yerleşme' }), h('dd', { text: `${num(r.step_info.rise_time, 3)} s / ${num(r.step_info.settling_time, 3)} s (%2)` }),
        h('dt', { text: 'Aşım' }), h('dd', { text: `%${num(r.step_info.overshoot_pct, 2)}` })] : null,
      r.margins ? [h('dt', { text: 'Kazanç / faz payı' }), h('dd', { text: `${r.margins.gain_margin_db == null ? '∞' : num(r.margins.gain_margin_db, 2) + ' dB'} / ${r.margins.phase_margin_deg == null ? '—' : num(r.margins.phase_margin_deg, 2) + '°'}` })] : null,
      r.steady_state_error != null ? [h('dt', { text: 'Kalıcı hata' }), h('dd', { text: num(r.steady_state_error, 6) })] : null);
    const run = (kind, req) => async () => {
      S.fill(out, S.loading());
      try { const r = await api(`/api/os/${M}/control/${kind}`, { method: 'POST', body: req() }); S.fill(out, summary(r), ...plots(r), verification(r.verification)); }
      catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    };
    const kf = async (kind) => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/control/${kind}`, { method: 'POST', body: {} });
        const chart = kind === 'kalman'
          ? S.lineChart([{ name: 'gerçek', points: r.t.map((t, i) => [t, r.truth[i]]) }, { name: 'ölçüm', points: r.t.map((t, i) => [t, r.measured[i]]) }, { name: 'Kalman', points: r.t.map((t, i) => [t, r.estimate[i]]) }], { xLabel: 't [s]', yLabel: 'konum' })
          : S.lineChart([{ name: 'gerçek', points: r.track.map((p) => [p[0], p[1]]) }, { name: 'EKF', points: r.track.map((p) => [p[2], p[3]]) }], { xLabel: 'x [m]', yLabel: 'y [m]' });
        S.fill(out, table(['Metrik', 'Değer'], Object.entries(r).filter(([k, x]) => typeof x === 'number').map(([k, x]) => [k, num(x, 5)])), chart, verification(r.verification),
          h('p', { class: 'muted small', text: 'Sentetik, tohumlu (seed) simülasyon verisi; gerçek sensör verisi değildir.' }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    };
    S.add(body, h('h3', { text: 'Transfer fonksiyonu G(s)' }), h('div', { class: 'row' }, numIn, denIn,
      h('button', { class: 'btn primary', onclick: run('tf', () => ({ num: vec(numIn.value), den: vec(denIn.value) })) }, 'Analiz (step, Bode, Nyquist)')),
    h('h3', { text: 'PID (birim geri beslemeli kapalı çevrim)' }), h('div', { class: 'row' }, kp, ki, kd,
      h('button', { class: 'btn', onclick: run('pid', () => ({ num: vec(numIn.value), den: vec(denIn.value), kp: Number(kp.value), ki: Number(ki.value), kd: Number(kd.value) })) }, 'PID kapalı çevrim')),
    h('h3', { text: 'Durum uzayı, Kalman ve EKF' }), h('div', { class: 'row' },
      h('button', { class: 'btn', onclick: run('ss', () => ({ A: [[0, 1], [-2, -3]], B: [[0], [1]], C: [[1, 0]] })) }, 'Örnek durum uzayı (A=[[0,1],[-2,-3]])'),
      h('button', { class: 'btn', onclick: () => kf('kalman') }, 'Kalman filtresi (1B)'), h('button', { class: 'btn', onclick: () => kf('ekf') }, 'EKF (mesafe-açı)')), out);
  };

  const ENG_FIELDS = {
    battery: [['voltage', 'V', '24'], ['capacity', 'Ah', '20'], ['load', 'W', '120'], ['dod', '1', '0.8'], ['efficiency', '1', '0.9']],
    motor: [['speed', 'rpm', '3000'], ['power', 'W', '400'], ['efficiency', '1', '0.85']],
    gear: [['speed_in', 'rpm', '3000'], ['torque_in', 'N*m', '1.2'], ['ratio', '1', '20'], ['efficiency', '1', '0.9']],
    projectile: [['v0', 'm/s', '20'], ['angle', 'deg', '45'], ['h0', 'm', '0']],
    kinematics: [['v0', 'm/s', '0'], ['a', 'm/s^2', '2'], ['t', 's', '5']],
    energy: [['mass', 'kg', '10'], ['v', 'm/s', '3'], ['h', 'm', '2']],
    torque_from_force: [['force', 'N', '50'], ['arm', 'm', '0.3'], ['angle', 'deg', '90']],
    circuit: [['kind', '', 'ohm'], ['voltage', 'V', '12'], ['current', 'A', ''], ['resistance', 'Ohm', '4']],
    power_budget: [['bus_voltage', 'V', '24'], ['margin', '1', '0.2'], ['loads', 'json', '[{"name":"Jetson","power":25},{"name":"LiDAR","voltage":12,"current":0.7},{"name":"Motorlar","power":200,"duty":0.4}]']],
    statics_2d: [['forces', 'json', '[{"fx":10,"fy":0,"x":0,"y":1},{"fx":-10,"fy":0,"x":0,"y":-1}]']],
  };
  T.eng = async (body) => {
    const { calculators, note } = await api(`/api/os/${M}/eng`);
    const sel = h('select', { 'aria-label': 'Hesaplayıcı' }, Object.entries(calculators).map(([k, t]) => h('option', { value: k, text: t })));
    const form = h('div', { class: 'fgrid' });
    const out = h('div', {});
    const build = () => form.replaceChildren(...(ENG_FIELDS[sel.value] || []).map(([name, unit, def]) => h('div', { class: 'field' },
      h('label', { class: 'small muted', text: `${name}${unit && unit !== 'json' && unit !== '1' ? ` (varsayılan birim ${unit})` : ''}` }),
      unit === 'json' ? Object.assign(h('textarea', { rows: '3', 'data-k': name, 'data-u': unit }), { value: def }) : h('input', { type: 'text', value: def, 'data-k': name, 'data-u': unit, placeholder: unit === '1' ? 'oran' : `ör. ${def || '1'} ${unit}` }))));
    sel.addEventListener('change', build); build();
    const go = h('button', { class: 'btn primary', onclick: async () => {
      const inputs = {};
      for (const el of form.querySelectorAll('[data-k]')) {
        const k = el.dataset.k, u = el.dataset.u, raw = el.value.trim();
        if (!raw) continue;
        if (u === 'json') { try { inputs[k] = JSON.parse(raw); } catch (_) { S.fill(out, state(`${k}: geçersiz JSON`, true)); return; } }
        else if (u === '') inputs[k] = raw;
        else { const m = raw.match(/^(-?[\d.,]+(?:e-?\d+)?)\s*(.*)$/i); if (!m) { S.fill(out, state(`${k}: sayı bekleniyor`, true)); return; } inputs[k] = { value: Number(m[1].replace(',', '.')), unit: m[2] || u }; }
      }
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/eng/${sel.value}`, { method: 'POST', body: { inputs } });
        S.fill(out, table(['Sonuç', 'Değer', 'Birim', 'Boyut'], Object.values(r.results).map((x) => [x.label, typeof x.value === 'number' ? num(x.value, 6) : String(x.value), x.unit, x.dimension])),
          r.rows ? table(['Yük', 'Tepe W', 'Görev oranı', 'Ortalama W'], r.rows.map((x) => [x.name, num(x.peak_w), num(x.duty), num(x.avg_w)])) : null,
          h('h3', { text: 'Formüller' }), h('ul', {}, r.formulas.map((f) => h('li', {}, h('code', { text: f })))),
          r.assumptions.length ? [h('h3', { text: 'Varsayımlar' }), h('ul', {}, r.assumptions.map((f) => h('li', { text: f })))] : null,
          r.warnings.length ? h('div', { class: 'notice', text: r.warnings.join(' · ') }) : null,
          verification(r.verification), h('p', { class: 'warn-text small', text: r.note }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Hesapla');
    S.add(body, h('div', { class: 'row' }, sel, go), h('p', { class: 'muted small', text: 'Değeri birimiyle yazabilirsiniz (ör. "480 Wh", "2,5 Ah", "36 km/h"). Yanlış boyuttaki birim hata verir.' }), form, out,
      h('p', { class: 'muted small', text: note }));
  };

  T.practice = async (body) => {
    const steps = h('textarea', { rows: '6', placeholder: 'Her satıra bir adım:\n(x+1)^2\nx^2+2x+1' });
    const expected = inp('beklenen sonuç (isteğe bağlı)');
    const mode = h('select', { 'aria-label': 'Çözüm şekli' }, [['independent', 'Kendi başıma çözdüm'], ['hints', 'İpucu aldım'], ['after_solution', 'Çözümü gördükten sonra']].map(([v, t]) => h('option', { value: v, text: t })));
    const out = h('div', {});
    const go = h('button', { class: 'btn primary', onclick: async () => {
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/${M}/practice/check?mode=${mode.value}`, { method: 'POST', body: { op: 'steps', steps: steps.value.split('\n').map((x) => x.trim()).filter(Boolean), expected: expected.value || null } });
        S.fill(out, h('h3', { class: r.correct ? 'ok-text' : 'err-text', text: r.correct ? 'Tüm adımlar geçerli ✓' : r.first_wrong_step ? `${r.first_wrong_step}. adımda hata var` : 'Son adım beklenen sonuçla eşleşmiyor' }),
          table(['Adım', 'Önceki', 'Bu adım', 'Geçerli'], r.steps.map((s) => [String(s.step), show(s.from), show(s.to), s.ok ? '✓' : '✗'])),
          r.final_matches_expected != null ? h('p', { text: `Beklenen sonuçla eşleşme: ${r.final_matches_expected ? 'evet' : 'hayır'}` }) : null,
          h('p', { class: 'muted small', text: 'Her adım bir öncekine sembolik ve sayısal olarak eşdeğer mi diye kontrol edildi; deneme kaydedildi (Mentor ve Kariyer modüllerinde bağımsız çözüm kanıtı olarak kullanılır).' }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    } }, 'Adımları kontrol et');
    const st = await api(`/api/os/${M}/stats`);
    S.add(body, steps, h('div', { class: 'row' }, expected, mode, go), out,
      h('h3', { text: 'Deneme istatistikleri' }), table(['Mod', 'Deneme', 'Doğru'], Object.entries(st.attempts).map(([k, v]) => [{ independent: 'Bağımsız', hints: 'İpuçlu', after_solution: 'Çözüm sonrası' }[k] || k, String(v.total), String(v.correct)])));
  };

  T.saved = async (body) => {
    const a = h('div', {}), b = h('div', {}); S.add(body, a, b);
    await S.crud(a, { module: M, kind: 'problem', title: 'Kayıtlı problemler' });
    await S.crud(b, { module: M, kind: 'attempt', title: 'Çözüm denemeleri' });
  };
})();
