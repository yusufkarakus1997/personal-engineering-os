/* V1.3 Robotics and Simulation Lab. textContent only; SVG built with createElementNS (CSP-safe). */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const R = '/api/os/robotics';
  const TABS = [['overview', 'Genel bakış'], ['kinematics', 'Kinematik'], ['planning', 'Planlama'], ['estimation', 'Kestirim'],
    ['control', 'Kontrol ve takip'], ['scenarios', 'Senaryolar'], ['exercises', 'Alıştırmalar'], ['rl', 'RL temelleri'], ['ros', 'ROS 2']];
  const NS = 'http://www.w3.org/2000/svg';
  const sv = (t, a) => { const e = document.createElementNS(NS, t); for (const [k, v] of Object.entries(a || {})) e.setAttribute(k, String(v)); return e; };
  const notice = (t) => h('div', { class: 'notice', text: t });

  // equal-aspect x/y plot; series: [{name, points:[[x,y]], cls}]
  function xyPlot(series, { marks = [], circles = [], width = 640, height = 360 } = {}) {
    const all = series.flatMap((s) => s.points).concat(marks.map((m) => [m[0], m[1]])).concat(circles.map((c) => [c[0], c[1]]))
      .filter((p) => p && Number.isFinite(p[0]) && Number.isFinite(p[1]));
    const svg = sv('svg', { viewBox: `0 0 ${width} ${height}`, class: 'chart' });
    if (!all.length) return svg;
    let x0 = Math.min(...all.map((p) => p[0])), x1 = Math.max(...all.map((p) => p[0]));
    let y0 = Math.min(...all.map((p) => p[1])), y1 = Math.max(...all.map((p) => p[1]));
    const pad = 0.05 * Math.max(x1 - x0, y1 - y0, 1); x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
    const k = Math.min((width - 20) / (x1 - x0), (height - 20) / (y1 - y0));
    const X = (x) => 10 + (x - x0) * k, Y = (y) => height - 10 - (y - y0) * k;
    series.forEach((s, i) => {
      const d = s.points.filter((p) => p && Number.isFinite(p[0])).map((p, j) => `${j ? 'L' : 'M'}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join('');
      svg.append(sv('path', { d, class: `series ${s.cls || 's' + (i % 4)}`, fill: 'none' }));
    });
    for (const m of marks) svg.append(sv('rect', { x: X(m[0]) - 4, y: Y(m[1]) - 4, width: 8, height: 8, class: 's3', fill: 'currentColor' }));
    for (const c of circles) svg.append(sv('circle', { cx: X(c[0]), cy: Y(c[1]), r: Math.max(2, c[2] * k), class: 's3', fill: 'currentColor', 'fill-opacity': 0.5 }));
    const legend = h('div', { class: 'legend small' }, series.map((s, i) => h('span', { class: `lg ${s.cls || 's' + (i % 4)}`, text: s.name || '' })));
    return h('div', { class: 'chartbox' }, svg, legend);
  }
  // occupancy grid ('#' rows) with paths in cell coordinates [[x(col), y(row)]]
  function gridPlot(rows, { paths = [], marks = [], known = null } = {}) {
    const H = rows.length, W = rows[0].length, c = Math.max(6, Math.min(16, Math.floor(640 / W)));
    const svg = sv('svg', { viewBox: `0 0 ${W * c} ${H * c}`, class: 'chart' });
    for (let r = 0; r < H; r++) for (let q = 0; q < W; q++) {
      if (rows[r][q] === '#') svg.append(sv('rect', { x: q * c, y: r * c, width: c, height: c, class: 's3', fill: 'currentColor', 'fill-opacity': known && known[r][q] === -1 ? 0.25 : 0.85 }));
      else if (known && known[r][q] === -1) svg.append(sv('rect', { x: q * c, y: r * c, width: c, height: c, class: 's1', fill: 'currentColor', 'fill-opacity': 0.12 }));
    }
    paths.forEach((p, i) => {
      if (!p.points || !p.points.length) return;
      const d = p.points.map((pt, j) => `${j ? 'L' : 'M'}${(pt[0] * c).toFixed(1)},${(pt[1] * c).toFixed(1)}`).join('');
      svg.append(sv('path', { d, class: `series ${p.cls || 's' + i}`, fill: 'none' }));
    });
    for (const m of marks) svg.append(sv('circle', { cx: (m[1] + 0.5) * c, cy: (m[0] + 0.5) * c, r: c * 0.45, class: m[2] || 's2', fill: 'currentColor' }));
    return h('div', { class: 'chartbox' }, svg, h('div', { class: 'legend small' }, paths.map((p, i) => h('span', { class: `lg ${p.cls || 's' + i}`, text: p.name || '' }))));
  }
  const cellPath = (path) => (path || []).map((p) => [p[1] + 0.5, p[0] + 0.5]);
  function field(label, value, width) { const i = h('input', { type: 'text', value: String(value), 'aria-label': label }); if (width) i.style.setProperty('max-width', width); return [h('span', { class: 'small muted', text: label }), i]; }
  const val = (inp) => { const n = Number(String(inp.value).replace(',', '.')); return Number.isFinite(n) ? n : inp.value; };
  function select(options, cur, label) { return h('select', { 'aria-label': label || 'Seçenek' }, options.map(([v, t]) => h('option', { value: v, text: t, selected: v === cur ? 'selected' : null }))); }
  async function run(task, body, out, render, save) {
    S.fill(out, S.loading());
    try { const res = await api(`${R}/sim/${task}${save ? '?save=true' : ''}`, { method: 'POST', body }); S.fill(out, [].concat(render(res)), computeLine(res)); }
    catch (e) { S.fill(out, state(`Hata: ${e.message}${e.details ? ' — ' + e.details.map((d) => `${d.loc.join('.')}: ${d.msg}`).join('; ') : ''}`, true)); }
  }
  const computeLine = (res) => h('p', { class: 'muted small', text: res.compute ? `Hesap: ${num(res.compute.wall_ms, 1)} ms duvar saati, ${num(res.compute.cpu_ms, 1)} ms CPU (yalıtılmış işçi) · deterministik, tohumlu${res.run_id ? ` · kayıt #${res.run_id}` : ''}` : '' });

  S.register('robotics', 'Robotik laboratuvarı', (tab = 'overview', sub) => guard(async () => {
    S.fill(view, S.tabsBar('robotics', TABS, tab), h('div', { id: 'rbody' }));
    await (TAB[tab] || TAB.overview)(document.getElementById('rbody'), sub);
  }));
  const TAB = {};

  TAB.overview = async (body) => {
    const ov = await api(`${R}/overview`);
    body.append(notice(ov.disclaimer),
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Alıştırmalar' }), h('div', { class: 'big', text: `${ov.progress.solved_independently.length}/${ov.progress.exercises}` }),
          h('div', { class: 'muted small', text: `bağımsız çözülen · AI destekli: ${ov.progress.solved_with_ai.length} · deneme: ${ov.progress.attempts}` })),
        h('div', { class: 'card' }, h('h3', { text: 'ROS 2' }), h('div', { class: 'big', text: ov.ros.available ? (ov.ros.built ? 'Derlendi' : 'Derlenmedi') : 'Yok' }),
          h('div', { class: 'muted small', text: `ROS_DOMAIN_ID ${ov.ros.domain_id ?? '—'} · keşif yalnızca localhost` }))),
      h('h2', { text: 'Konu laboratuvarları' }),
      table(['Laboratuvar', 'Sekme'], Object.entries(ov.tasks).map(([k, t]) => [t, k])),
      h('h2', { text: 'Senaryolar' }), table(['Senaryo', 'Açıklama'], Object.entries(ov.scenarios).map(([k, t]) => [k, t])),
      h('h2', { text: 'Son çalıştırmalar' }),
      ov.recent_runs.length ? table(['#', 'Başlık', 'Tür', 'Sonuç', 'AI destekli'], ov.recent_runs.map((r) => [String(r.id), r.title, r.kind,
        r.passed == null ? '—' : h('span', { class: `pill ${r.passed ? 'ok' : 'bad'}`, text: r.passed ? `geçti${r.score != null ? ' ' + r.score : ''}` : 'geçmedi' }), r.ai_assisted ? 'evet' : 'hayır']))
        : state('Henüz kayıtlı çalıştırma yok.'));
  };

  TAB.kinematics = async (body) => {
    const model = select([['diff', 'Diferansiyel sürüş'], ['ackermann', 'Ackermann (bisiklet modeli)']], 'diff', 'Araç modeli');
    const cmds = h('textarea', { rows: '4', 'aria-label': 'Hız komutları (JSON)' }); cmds.value = '[{"duration":3,"v_left":0.4,"v_right":0.6},{"duration":2,"v_left":0.5,"v_right":0.5},{"duration":3,"v_left":0.6,"v_right":0.3}]';
    model.addEventListener('change', () => { cmds.value = model.value === 'diff' ? '[{"duration":3,"v_left":0.4,"v_right":0.6}]' : '[{"duration":6,"v":1.0,"steer":0.3},{"duration":4,"v":1.0,"steer":-0.2}]'; });
    const out = h('div', {});
    const [lq1, q1] = field('q1', 0.6, '80px'), [lq2, q2] = field('q2', 0.9, '80px'), [lx, x] = field('x', 1.2, '80px'), [ly, y] = field('y', 0.6, '80px');
    const arm = h('div', {});
    body.append(h('h2', { text: 'Mobil robot kinematiği' }), h('div', { class: 'row' }, model), cmds,
      h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: () => {
        let commands; try { commands = JSON.parse(cmds.value); } catch (_) { S.fill(out, state('Komutlar geçerli JSON değil', true)); return; }
        run('kinematics', { model: model.value, commands }, out, (r) => [xyPlot([{ name: 'yörünge', points: r.trajectory }]),
          h('p', { text: `Son poz: x=${num(r.final_pose[0], 3)} m, y=${num(r.final_pose[1], 3)} m, θ=${num(r.final_pose[2], 3)} rad · dönüş yarıçapları: ${r.turning_radii.map((v) => (v == null ? '∞' : num(v, 3))).join(', ')} m` }),
          h('p', { class: 'muted small', text: r.formula })]);
      } }, 'Simüle et')), out,
      h('h2', { text: '2 eklemli kol: ileri / ters kinematik (l1 = 1,0, l2 = 0,7)' }),
      h('div', { class: 'row' }, lq1, q1, lq2, q2, h('button', { class: 'btn', onclick: () => run('arm', { mode: 'fk', q1: val(q1), q2: val(q2) }, arm, (r) => [
        xyPlot([{ name: 'kol', points: [[0, 0], r.elbow, [r.x, r.y]] }], { marks: [[r.x, r.y]] }), h('p', { text: `Uç nokta: (${num(r.x, 4)}, ${num(r.y, 4)})` })]) }, 'İleri kinematik'),
      lx, x, ly, y, h('button', { class: 'btn', onclick: () => run('arm', { mode: 'ik', x: val(x), y: val(y) }, arm, (r) => r.reachable ? [
        xyPlot(r.solutions.map((s, i) => ({ name: `dirsek ${s.elbow}`, points: [[0, 0], s.elbow_xy, r.target], cls: `s${i}` })), { marks: [r.target] }),
        table(['Çözüm', 'q1 (rad)', 'q2 (rad)', 'FK doğrulama hatası (m)'], r.solutions.map((s) => [s.elbow, num(s.q1, 5), num(s.q2, 5), s.fk_check_error.toExponential(1)]))]
        : state(`Hedef erişim dışında (erişim halkası ${num(r.workspace.r_min, 2)}–${num(r.workspace.r_max, 2)} m)`)) }, 'Ters kinematik')), arm);
  };

  function gridForm(defaults) {
    const map = select([['rooms', 'Odalar'], ['random', 'Rastgele engel'], ['maze', 'Labirent'], ['corridor', 'Koridor'], ['open', 'Açık']], defaults.map || 'rooms', 'Harita');
    const [ls, seed] = field('tohum', defaults.seed || 0, '80px');
    return { row: [map, ls, seed], get: () => ({ map: map.value, seed: val(seed) }) };
  }

  TAB.planning = async (body) => {
    const g = gridForm({});
    const out = h('div', {});
    const ex = h('div', {});
    const ge = gridForm({ map: 'rooms', seed: 1 });
    body.append(h('h2', { text: 'A*, Dijkstra ve RRT' }), h('div', { class: 'row' }, ...g.row, h('button', { class: 'btn primary', onclick: () => run('plan', g.get(), out, (r) => [
      gridPlot(r.grid, { paths: [{ name: 'A*', points: cellPath(r.astar.path) }, { name: 'Dijkstra', points: cellPath(r.dijkstra.path) }, { name: 'RRT', points: r.rrt.path || [] }],
        marks: [[r.start[0], r.start[1], 's2'], [r.goal[0], r.goal[1], 's0']] }),
      table(['Algoritma', 'Yol uzunluğu (hücre)', 'Genişletilen düğüm', 'Süre (ms)', 'Not'], ['astar', 'dijkstra', 'rrt'].map((k) => [k, r[k].length == null ? 'yol yok' : num(r[k].length, 3),
        r[k].expanded != null ? String(r[k].expanded) : `${r[k].nodes} ağaç düğümü`, num(r[k].ms, 1), k === 'rrt' ? 'en kısa yolu garanti etmez' : 'oktil sezgisel, köşe kesme yok'])),
    ], true) }, 'Planla (kaydet)')), out,
    h('h2', { text: 'Sınır (frontier) keşfi' }), h('div', { class: 'row' }, ...ge.row, h('button', { class: 'btn', onclick: () => run('explore', ge.get(), ex, (r) => [
      gridPlot(r.grid, { known: r.known, paths: [{ name: 'robot yolu', points: r.trajectory.map((p) => [p[1] + 0.5, p[0] + 0.5]) }] }),
      S.lineChart([{ name: 'kapsama', points: r.coverage.map((c, i) => [i, c * 100]) }], { xLabel: 'adım', yLabel: '%' }),
      h('p', { text: `Son kapsama %${num(r.final_coverage * 100, 1)} · yol ${num(r.path_length, 1)} hücre · ${r.steps} algılama adımı` })]) }, 'Keşfet')), ex);
  };

  TAB.estimation = async (body) => {
    const kf = h('div', {}), ekf = h('div', {}), fu = h('div', {}), mp = h('div', {});
    const [ld, d0] = field('ölçüm kaybı başlangıç adımı', 0, '80px'), [le, d1] = field('bitiş', 0, '80px');
    body.append(
      h('h2', { text: 'Kalman filtresi (sabit hız, 1-B)' }), h('button', { class: 'btn', onclick: () => run('kf', {}, kf, (r) => [
        S.lineChart([{ name: 'gerçek', points: r.t.map((t, i) => [t, r.truth[i]]) }, { name: 'ölçüm', points: r.t.map((t, i) => [t, r.measured[i]]) }, { name: 'KF', points: r.t.map((t, i) => [t, r.estimate[i]]) }], { xLabel: 's', yLabel: 'm' }),
        h('p', { text: `RMSE: ölçüm ${num(r.rmse_measured, 3)} m → KF ${num(r.rmse_kf, 3)} m` })]) }, 'Çalıştır'), kf,
      h('h2', { text: 'EKF lokalizasyon (yer işaretleri) vs ölü hesap' }), h('div', { class: 'row' }, ld, d0, le, d1, h('button', { class: 'btn', onclick: () => run('ekf', { dropout_start: val(d0), dropout_end: val(d1) }, ekf, (r) => [
        xyPlot([{ name: 'gerçek', points: r.truth }, { name: 'EKF', points: r.ekf }, { name: 'ölü hesap', points: r.dead_reckoning }], { marks: r.landmarks }),
        table(['Kestirici', 'Konum RMSE (m)', 'Ortalama yön hatası (rad)'], [['EKF', num(r.rmse_ekf, 3), num(r.heading_err_ekf, 4)], ['Ölü hesap', num(r.rmse_dead_reckoning, 3), num(r.heading_err_dead_reckoning, 4)]]),
        S.lineChart([{ name: 'iz(Σxy)', points: r.cov_trace.map((v, i) => [i, v]) }], { xLabel: 'örnek', yLabel: 'm²' })]) }, 'Çalıştır')), ekf,
      h('h2', { text: 'Sensör füzyonu: jiroskop + pusula (yön)' }), h('button', { class: 'btn', onclick: () => run('fusion', {}, fu, (r) => [
        S.lineChart([{ name: 'gerçek', points: r.truth.map((v, i) => [i * r.dt, v]) }, { name: 'yalnız jiroskop', points: r.gyro_only.map((v, i) => [i * r.dt, v]) },
          { name: 'tamamlayıcı', points: r.complementary.map((v, i) => [i * r.dt, v]) }, { name: 'Kalman', points: r.kalman.map((v, i) => [i * r.dt, v]) }], { xLabel: 's', yLabel: 'rad' }),
        table(['Yöntem', 'RMSE (rad)'], Object.entries(r.rmse).map(([k, v]) => [k, num(v, 4)])),
        h('p', { class: 'muted small', text: `Kestirilen jiroskop sapması ${num(r.estimated_bias, 4)} (gerçek ${r.true_bias}) rad/s` })]) }, 'Çalıştır'), fu,
      h('h2', { text: 'Doluluk ızgarası haritalama (bilinen konumlar; SLAM değildir)' }), h('button', { class: 'btn', onclick: () => run('mapping', {}, mp, (r) => [
        gridPlot(r.logodds.map((row) => row.map((v) => (v > 0 ? '#' : '.')).join('')), { known: r.logodds.map((row) => row.map((v) => (v === 0 ? -1 : 0))), paths: [{ name: 'konumlar', points: r.poses }] }),
        h('p', { text: `Gözlenen hücre oranı %${num(r.observed_ratio * 100, 1)} · gözlenenlerde doğruluk %${num(r.accuracy_observed * 100, 1)} · bulunan engel hücresi ${r.occupied_found}/${r.occupied_total}` }),
        h('p', { class: 'muted small', text: r.note })]) }, 'Haritala'), mp);
  };

  TAB.control = async (body) => {
    const pidOut = h('div', {}), trOut = h('div', {});
    const [lkp, kp] = field('Kp', 3, '70px'), [lki, ki] = field('Ki', 4, '70px'), [lkd, kd] = field('Kd', 0.8, '70px');
    const plant = select([['second_order', '2. derece (ωn=4, ζ=0,3)'], ['first_order', '1. derece (τ=0,5)'], ['integrator', 'İntegratör']], 'second_order', 'Sistem modeli');
    const path = select([['s_curve', 'S eğrisi'], ['line', 'Doğru'], ['circle', 'Daire'], ['figure8', 'Sekiz'], ['lane_change', 'Şerit değiştirme']], 's_curve', 'Yol');
    const [lv, v] = field('hız (m/s)', 0.8, '70px'), [lla, la] = field('önden bakış (m)', 1.0, '70px');
    const sc = select(['flat', 'rough', 'slope', 'sensor_noise', 'wheel_slip', 'moving_obstacles', 'sensor_dropout', 'comm_delay', 'odom_error'].map((x) => [x, x]), 'flat', 'Senaryo');
    body.append(h('h2', { text: 'PID basamak cevabı' }), h('div', { class: 'row' }, plant, lkp, kp, lki, ki, lkd, kd, h('button', { class: 'btn primary', onclick: () => run('pid',
      { plant: plant.value, kp: val(kp), ki: val(ki), kd: val(kd) }, pidOut, (r) => [S.lineChart([{ name: 'çıkış y', points: r.t.map((t, i) => [t, r.y[i]]) }, { name: 'u', points: r.t.map((t, i) => [t, r.u[i]]) }], { xLabel: 's' }),
        table(['Ölçüt', 'Değer'], [['kararlı', r.metrics.stable ? 'evet' : 'hayır'], ['aşma (%)', num(r.metrics.overshoot_pct)], ['yükselme süresi (s)', num(r.metrics.rise_time_s)],
          ['yerleşme süresi %2 (s)', r.metrics.settling_time_s == null ? 'yerleşmedi' : num(r.metrics.settling_time_s)], ['kalıcı hata', num(r.metrics.steady_state_error, 4)], ['IAE', num(r.metrics.iae, 3)]])], true) }, 'Simüle et')), pidOut,
    h('h2', { text: 'Pure Pursuit yörünge takibi' }), h('div', { class: 'row' }, path, sc, lv, v, lla, la, h('button', { class: 'btn primary', onclick: () => run('track',
      { path: path.value, scenario: sc.value, v: val(v), lookahead: val(la) }, trOut, (r) => [xyPlot([{ name: 'referans', points: r.first.reference }, { name: 'gerçek yörünge', points: r.first.trajectory }, { name: 'kestirim', points: r.first.estimate }], { circles: r.first.obstacles }),
        metricsTable(r.summary), h('p', { class: 'muted small', text: r.description })], true) }, 'Simüle et (kaydet)')), trOut);
  };

  function metricsTable(m) {
    const rows = [['Konum RMSE (kestirim vs gerçek)', num(m.position_rmse_m, 3), 'm'], ['Ortalama yön hatası', num(m.heading_err_rad, 4), 'rad'], ['Ortalama / en büyük yanal hata', `${num(m.cte_mean_m, 3)} / ${num(m.cte_max_m, 3)}`, 'm'],
      ['Takip hatası (zamana göre referans)', num(m.tracking_err_mean_m, 3), 'm'], ['Yol uzunluğu (referans)', `${num(m.path_length_m, 2)} (${num(m.reference_length_m, 2)})`, 'm'], ['Çarpışma', num(m.collisions, 2), 'adet (ortalama)'],
      ['Hedef başarısı (çarpışmasız)', `%${num(m.goal_success_rate * 100, 0)}`, `${m.trials} deneme`], ['Hedefe süre', num(m.time_to_goal_s, 1), 's'], ['Kontrol hesap gecikmesi ort. / p95', `${num(m.latency_mean_us, 0)} / ${num(m.latency_p95_us, 0)}`, 'µs (ölçüldü)'],
      ['CPU süresi', num(m.cpu_time_s, 3), 's'], ['Tahmini enerji', num(m.energy_wh, 3), 'Wh (kaba model)']];
    return table(['Metrik', 'Değer', 'Birim'], rows);
  }

  TAB.scenarios = async (body) => {
    const out = h('div', {});
    const path = select([['s_curve', 'S eğrisi'], ['lane_change', 'Şerit değiştirme'], ['circle', 'Daire'], ['figure8', 'Sekiz'], ['line', 'Doğru']], 's_curve', 'Yol');
    body.append(notice('Her senaryo aynı yol ve denetleyiciyle, tohumlu gürültüyle çalıştırılır. Enerji kaba bir modeldir (kütle 20 kg, yuvarlanma 0,03, verim 0,7, boşta 15 W). Basitleştirilmiş kinematik simülasyondur; fiziksel doğrulama değildir.'),
      h('div', { class: 'row' }, path, h('button', { class: 'btn primary', onclick: () => run('suite', { path: path.value, trials: 2 }, out, (r) => [
        table(['Senaryo', 'Başarı', 'Yanal hata ort.', 'Konum RMSE', 'Çarpışma', 'Hedefe s', 'Enerji Wh', 'Gecikme µs'], r.rows.map((x) => [h('span', { title: x.description, text: x.scenario }),
          `%${num(x.goal_success_rate * 100, 0)}`, num(x.cte_mean_m, 3), num(x.position_rmse_m, 3), num(x.collisions, 1), num(x.time_to_goal_s, 1), num(x.energy_wh, 3), num(x.latency_mean_us, 0)])),
        S.lineChart([{ name: 'yanal hata (m)', points: r.rows.map((x, i) => [i, x.cte_mean_m]) }], { xLabel: 'senaryo #', yLabel: 'm' })], true) }, 'Tüm senaryoları çalıştır (kaydet)')), out);
  };

  TAB.exercises = async (body, key) => {
    const data = await api(`${R}/exercises`);
    if (!key) {
      const lessonBox = h('div', { class: 'row' });
      const sel = await S.lessonsSelect(() => {});
      const draftOut = h('div', {});
      lessonBox.append(sel, h('button', { class: 'btn', onclick: async () => {
        if (!sel.value) return;
        S.fill(draftOut, S.loading());
        try { const d = await api(`${R}/exercises/draft`, { method: 'POST', body: { lesson_id: Number(sel.value) } }); location.hash = `#/robotics/exercises/${d.key}`; }
        catch (e) { S.fill(draftOut, state(`Hata: ${e.message}`, true)); }
      } }, 'Dersten alıştırma taslağı üret (model)'));
      const box = h('div', {});
      body.append(h('div', { class: 'grid' }, data.builtin.map((e) => h('div', { class: 'card' }, h('h3', { text: `${e.topic} · ${e.level}` }),
        h('a', { href: `#/robotics/exercises/${e.key}`, text: e.title }), h('p', { class: 'small muted', text: e.learning_goal })))),
      h('h2', { text: 'Derslerden alıştırma taslağı' }), notice('Taslağı yerel model (qwen3) ders notlarınızdan üretir ve "Model (doğrulanmadı)" olarak etiketlenir. Önerdiği kod hiçbir zaman otomatik çalıştırılmaz.'),
      lessonBox, draftOut, box);
      await S.crud(box, { module: 'robotics', kind: 'exercise', title: 'Kendi alıştırmalarım', onOpen: (it) => { location.hash = `#/robotics/exercises/custom-${it.id}`; } });
      return;
    }
    const e = await api(`${R}/exercises/${encodeURIComponent(key)}`);
    const code = h('textarea', { rows: '16', spellcheck: 'false', 'aria-label': 'Kodunuz' }); code.value = e.starter_code || '';
    const ai = h('input', { type: 'checkbox' });
    const out = h('div', {});
    const submit = h('button', { class: 'btn primary', onclick: async () => {
      submit.disabled = true; S.fill(out, S.loading());
      try {
        let confirmUntrusted = false;
        if (ai.checked) {
          confirmUntrusted = confirm('Bu kod yapay zekâ tarafından üretildi ya da değiştirildi. Kod; ağsız, dosya sistemi kısıtlı (seccomp + Landlock), süre ve bellek sınırlı ayrı bir süreçte çalıştırılacak. Devam edilsin mi?');
          if (!confirmUntrusted) { S.fill(out, S.state('Çalıştırma iptal edildi.')); submit.disabled = false; return; }
        }
        const r = await api(`${R}/exercises/${encodeURIComponent(key)}/submit`, { method: 'POST', body: { code: code.value, ai_assisted: ai.checked, confirm_untrusted: confirmUntrusted } });
        const plots = [];
        if (r.plot && r.plot.reference) plots.push(xyPlot([{ name: 'referans', points: r.plot.reference }, { name: 'sizin', points: r.plot.yours }]));
        if (r.plot && r.plot.t) plots.push(S.lineChart([{ name: 'y', points: r.plot.t.map((t, i) => [t, r.plot.y[i]]) }], { xLabel: 's' }));
        if (r.plot && r.plot.truth) plots.push(xyPlot([{ name: 'gerçek', points: r.plot.truth }, { name: 'EKF (sizin)', points: r.plot.ekf }, { name: 'ölü hesap', points: r.plot.dead_reckoning }]));
        if (r.plot && r.plot.s_curve) for (const [k, p] of Object.entries(r.plot)) plots.push(h('h3', { text: k }), xyPlot([{ name: 'referans', points: p.reference }, { name: 'sizin', points: p.yours }]));
        S.fill(out, h('div', { class: `notice` }, h('b', { text: r.passed ? `GEÇTİ (puan ${r.score})` : `GEÇMEDİ (puan ${r.score})` }), r.error ? ` — ${r.error}` : ''),
          r.criteria.length ? table(['Kabul ölçütü', 'Değer', 'Eşik', 'Sonuç'], r.criteria.map((c) => [c.name, c.value == null ? '—' : `${c.value} ${c.unit || ''}`, c.threshold, c.passed ? '✓' : '✗'])) : null,
          ...plots, h('p', { class: 'muted small', text: `${r.note} Süre: ${num(r.wall_ms, 0)} ms.` }));
      } catch (er) { S.fill(out, state(`Hata (${er.code || ''}): ${er.message}`, true)); }
      submit.disabled = false;
    } }, 'Çalıştır ve değerlendir');
    body.append(h('p', {}, h('a', { href: '#/robotics/exercises', text: '← Alıştırmalar' })), h('h2', { text: e.title }),
      e.builtin ? null : h('p', {}, S.provBadge(e.provenance), ' ', h('span', { class: 'small muted', text: e.notes || '' })),
      h('dl', { class: 'kv' }, [['Öğrenme amacı', e.learning_goal], ['Ön koşullar', (e.prerequisites || []).join(', ')], ['Matematiksel temel', e.math_basis], ['Gereksinimler', e.requirements],
        ['Test senaryosu', e.test_scenario], ['Kabul kriterleri', (e.acceptance || []).join(' · ')], ['Otomatik değerlendirme', e.harness || 'yok']].flatMap(([k, v]) => [h('dt', { text: k }), h('dd', { text: v || '—' })])),
      h('h3', { text: 'Kodunuz (Python; math ve numpy kullanılabilir)' }), code,
      h('div', { class: 'row' }, h('label', {}, ai, ' Bu kodda AI yardımı aldım (bağımsız çözümden ayrı sayılır)'), submit), out,
      e.runs && e.runs.length ? h('div', {}, h('h3', { text: 'Önceki denemeler' }), table(['#', 'Sonuç', 'Puan', 'AI', 'Zaman'], e.runs.map((r) => [String(r.id), r.passed ? 'geçti' : 'geçmedi', String(r.score ?? '—'), r.ai_assisted ? 'evet' : 'hayır', S.date(r.created_at)]))) : null);
  };

  TAB.rl = async (body) => {
    const out = h('div', {});
    const [le, ep] = field('bölüm', 400, '80px'), [ls, slip] = field('kayma olasılığı', 0, '80px');
    body.append(notice('Tablo tabanlı Q-öğrenme: küçük bir ızgara dünyasında ödülle öğrenme temeli. Gerçek robot kontrolcüsü değildir.'),
      h('div', { class: 'row' }, le, ep, ls, slip, h('button', { class: 'btn primary', onclick: () => run('rl', { episodes: val(ep), slip: val(slip) }, out, (r) => [
        S.lineChart([{ name: 'bölüm getirisi', points: r.returns.map((v, i) => [i * r.stride, v]) }], { xLabel: 'bölüm', yLabel: 'getiri' }),
        h('pre', { text: r.policy.join('\n') }),
        h('p', { text: `Açgözlü politika hedefe ${r.greedy_reaches_goal ? 'ulaşıyor' : 'ulaşmıyor'} · ${r.greedy_steps} adım (en kısa ${r.shortest_steps ?? '—'}) · son %10 bölüm başarısı %${num(r.success_rate_last * 100, 0)}` })]) }, 'Eğit')), out);
  };

  TAB.ros = async (body) => {
    const st = await api(`${R}/ros/status`);
    const out = h('div', {});
    const path = select([['s_curve', 'S eğrisi'], ['line', 'Doğru'], ['lane_change', 'Şerit değiştirme'], ['circle', 'Daire']], 's_curve', 'Yol');
    const [ld, dur] = field('süre (s, ≤60)', 30, '70px');
    const world = select([['flat', 'Düz'], ['slope', 'Eğim'], ['rough', 'Engebeli']], 'flat', 'Dünya');
    const call = async (p, b, btn) => {
      btn.disabled = true; S.fill(out, S.loading());
      try {
        const r = await api(`${R}/ros/${p}`, { method: 'POST', body: b });
        const m = r.metrics;
        S.fill(out, h('div', { class: 'notice' }, h('b', { text: r.ok ? 'Tamamlandı' : 'Başarısız' }), ` · ${r.seconds} s · ROS_DOMAIN_ID ${r.domain_id}${r.timed_out ? ' · süre sınırı aşıldı, süreç grubu durduruldu' : ''}`),
          m ? h('div', {}, xyPlot([{ name: 'gerçek yörünge (ROS)', points: m.trajectory || [] }]), table(['Metrik', 'Değer'], [['örnek', String(m.samples)], ['yanal hata ort./en büyük (m)', `${num(m.cte_mean_m, 3)} / ${num(m.cte_max_m, 3)}`],
            ['yol (m)', num(m.path_length_m, 2)], ['odometri RMSE (m)', num(m.odom_rmse_m, 3)], ['hedefe ulaştı', m.reached_goal ? 'evet' : 'hayır']])) : null,
          h('pre', { text: (r.log_tail || []).join('\n') }));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
      btn.disabled = false;
    };
    const bBuild = h('button', { class: 'btn', onclick: () => call('build', {}, bBuild) }, 'Derle (colcon build)');
    const bRun = h('button', { class: 'btn primary', onclick: () => call('run', { duration_s: val(dur), path: path.value }, bRun) }, 'Simülasyonu çalıştır');
    const bGz = h('button', { class: 'btn', onclick: () => call('gazebo', { world: world.value, iterations: 2000 }, bGz) }, 'Gazebo başsız deneme');
    body.append(notice(st.note),
      h('dl', { class: 'kv' }, [['ROS 2', st.available ? st.ros_setup : 'bulunamadı'], ['Çalışma alanı', st.workspace], ['Derlendi', st.built ? 'evet' : 'hayır'],
        ['ROS_DOMAIN_ID (boş olan)', String(st.domain_id ?? '—')], ['Kullanımdaki domainler', st.domains_in_use.join(', ') || 'yok'],
        ['Yalıtım', Object.entries(st.isolation).map(([k, v]) => `${k}=${v}`).join(' · ')], ['Çalışan iş', st.running ? `${st.running.kind} (pid ${st.running.pid})` : 'yok']]
        .flatMap(([k, v]) => [h('dt', { text: k }), h('dd', { text: v })])),
      h('div', { class: 'row' }, bBuild), h('div', { class: 'row' }, path, ld, dur, bRun, h('button', { class: 'btn danger', onclick: () => api(`${R}/ros/stop`, { method: 'POST', body: {} }) }, 'Durdur')),
      h('div', { class: 'row' }, world, bGz), out);
  };
})();
