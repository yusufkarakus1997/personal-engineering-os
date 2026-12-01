/* V2.0 Unified Personal Engineering OS: Today, daily tasks + reports, AI assistant, knowledge hub,
 * resources, job queue, security & audit, notifications, backups. */
(function () {
  'use strict';
  const S = window.Studio;
  const { h, api, table, guard, state, view, num } = S;
  const STATUS_TR = { planned: 'planlandı', started: 'başladı', done: 'tamamlandı', postponed: 'ertelendi', blocked: 'engellendi' };

  // ------------------------------------------------------------ notification bell
  async function bell() {
    const el = document.getElementById('bell');
    if (!el) return;
    try { const n = await api('/api/os/notifications?unread_only=true'); el.textContent = n.unread ? `Bildirim ${n.unread}` : 'Bildirim'; el.className = `chip ${n.unread ? 'warn' : ''}`; }
    catch (_) { /* not logged in yet */ }
  }
  window.addEventListener('hashchange', () => setTimeout(bell, 300));
  setInterval(bell, 60000);
  document.addEventListener('DOMContentLoaded', () => setTimeout(bell, 500));
  // v2.0.1: never confuse demo data with real data
  document.addEventListener('DOMContentLoaded', () => setTimeout(async () => {
    try { const db = await api('/api/os/db'); if (/demo/i.test(db.path)) { const el = document.getElementById('bell'); if (el) el.before(h('span', { class: 'chip demo', text: 'DEMO VERİTABANI' })); } } catch (_) { /* not logged in */ }
  }, 600));

  // ------------------------------------------------------------ Today
  S.register('today', 'Bugün', () => guard(async () => {
    const s = await api(`/api/os/today/suggestions?tz_offset_min=${S.TZ}`);
    const tasks = (await api('/api/os/today/e/task')).items.filter((t) => t.date === s.date);
    const msg = h('div', {});
    S.fill(view,
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: 'Tarih' }), h('div', { class: 'big', text: s.date })),
        h('div', { class: 'card' }, h('h3', { text: 'Ayrılabilen süre' }), h('div', { class: 'big', text: `${s.available_minutes} dk` }), h('div', { class: 'muted small', text: `${s.planned_minutes} dk öneri sığdı` })),
        h('div', { class: 'card' }, h('h3', { text: 'Bugünkü görevler' }), h('div', { class: 'big', text: `${tasks.filter((t) => t.status === 'done').length}/${tasks.length}` }), h('div', { class: 'muted small' }, h('a', { href: '#/tasks', text: 'Günlük görevler →' })))),
      s.notifications_sent ? h('div', { class: 'notice', text: `${s.notifications_sent} yeni bildirim oluşturuldu.` }) : null,
      h('h2', { text: 'Günün önerileri' }), h('p', { class: 'muted small', text: s.method }),
      s.suggestions.length ? table(['Öneri', 'Kategori', 'Süre', 'Öncelik', 'Neden', ''], s.suggestions.map((x) => [
        x.link ? h('a', { href: x.link, text: x.title }) : x.title, x.category_tr, `${x.minutes} dk${x.fits_today ? '' : ' (sığmadı)'}`, num(x.priority, 3),
        h('ul', { class: 'small' }, x.reasons.map((r) => h('li', { text: r }))),
        x.accepted ? h('span', { class: 'pill ok', text: 'görevde' }) : h('button', { class: 'btn small', onclick: async () => {
          try { await api('/api/os/today/accept', { method: 'POST', body: { key: x.key, tz_offset_min: S.TZ } }); location.reload(); } catch (e) { S.fill(msg, state(`Hata: ${e.message}`, true)); }
        } }, 'Göreve ekle')])) : state('Bugün için öneri yok: sınav, kart tekrarı, proje kilometre taşı veya risk kaydı yok.'),
      msg, h('details', {}, h('summary', { text: 'Önceliklendirme ayarları' }), weightsForm(s)));
  }));

  function weightsForm(s) {
    const inputs = Object.entries(s.weights).map(([k, v]) => [k, h('input', { type: 'text', value: String(v), size: '4', 'aria-label': `Öncelik ağırlığı: ${k}`, inputmode: 'decimal' })]);
    const mins = h('input', { type: 'text', value: String(s.available_minutes), size: '5', 'aria-label': 'Bugün ayrılabilecek dakika', inputmode: 'numeric' });
    return h('div', {}, h('div', { class: 'fgrid' }, inputs.map(([k, el]) => h('div', { class: 'field' }, h('label', { class: 'small muted', text: k }), el)),
      h('div', { class: 'field' }, h('label', { class: 'small muted', text: 'günlük dakika' }), mins)),
    h('button', { class: 'btn', onclick: async () => {
      try { await api('/api/os/today/settings', { method: 'POST', body: { weights: Object.fromEntries(inputs.map(([k, el]) => [k, Number(el.value.replace(',', '.'))])), available_minutes: Number(mins.value) } }); location.reload(); }
      catch (e) { alert(e.message); }
    } }, 'Kaydet'));
  }

  // ------------------------------------------------------------ Tasks + reports
  S.register('tasks', 'Günlük görevler', (period = 'day') => guard(async () => {
    const rep = await api(`/api/os/today/report/${['day', 'week', 'month'].includes(period) ? period : 'day'}?tz_offset_min=${S.TZ}`);
    S.fill(view, S.tabsBar('tasks', [['day', 'Günlük rapor'], ['week', 'Haftalık rapor'], ['month', 'Aylık rapor']], period),
      h('div', { class: 'grid' },
        h('div', { class: 'card' }, h('h3', { text: `Görev (${rep.from} → ${rep.to})` }), h('div', { class: 'big', text: String(rep.tasks) }),
          h('div', { class: 'muted small', text: Object.entries(rep.by_status).map(([k, v]) => `${STATUS_TR[k] || k}: ${v}`).join(' · ') || '—' })),
        h('div', { class: 'card' }, h('h3', { text: 'Sizin çalışmanız' }), h('div', { class: 'big', text: `${rep.minutes.actual_user} dk` }),
          h('div', { class: 'muted small', text: Object.entries(rep.user_work).map(([k, v]) => `${k}: ${v}`).join(' · ') || '—' })),
        h('div', { class: 'card' }, h('h3', { text: 'Yapay zekâ işi' }), h('div', { class: 'big', text: `${rep.minutes.actual_ai} dk` }),
          h('div', { class: 'muted small', text: `model kaydı: ${Object.values(rep.ai_work.model_generated_records).reduce((a, b) => a + b, 0)} · model çağrısı (oturum): ${rep.ai_work.llm_calls_since_backend_start}` }))),
      h('p', { class: 'muted small', text: rep.note }), h('div', { id: 'tlist' }));
    await S.crud(document.getElementById('tlist'), { module: 'today', kind: 'task', title: 'Görevler (durum: planlandı / başladı / tamamlandı / ertelendi / engellendi)' });
  }));

  // ------------------------------------------------------------ Assistant
  S.register('assistant', 'AI asistan', (sid) => guard(async () => {
    const ctxs = await api('/api/os/assistant/contexts');
    const sel = h('select', { 'aria-label': 'Asistan bağlamı' }, Object.entries(ctxs.contexts).map(([k, v]) => h('option', { value: k, text: v.title })));
    const box = h('div', {});
    S.fill(view, h('ul', { class: 'small muted' }, ctxs.rules.map((r) => h('li', { text: r }))),
      h('div', { class: 'row' }, sel, h('button', { class: 'btn primary', onclick: async () => {
        const s = await api('/api/os/assistant/sessions', { method: 'POST', body: { context: sel.value } }); location.hash = `#/assistant/${s.id}`;
      } }, 'Yeni oturum')), box, h('div', { id: 'alist' }));
    if (Number(sid)) {
      const s = await api(`/api/os/assistant/e/session/${sid}`);
      const info = ctxs.contexts[s.context];
      const log = h('div', { class: 'chat' }, (s.messages || []).map((m) => h('div', { class: `msg ${m.role}` }, h('b', { text: m.role === 'user' ? 'Siz' : 'Asistan' }), h('div', { class: 'pre', text: m.text }))));
      const q = h('textarea', { rows: '3', placeholder: 'Sorunuz' });
      const out = h('div', {});
      S.fill(box, h('div', { class: 'card' }, h('h3', { text: `${info.title} · erişilen modüller: ${info.modules.join(', ')} · araçlar: ${info.tools.join(', ') || '—'}` }), log,
        h('div', { class: 'row' }, q, h('button', { class: 'btn primary', onclick: async () => {
          S.fill(out, h('div', { class: 'state', text: 'Yanıtlanıyor (yerel model)…' }));
          try {
            const r = await api(`/api/os/assistant/sessions/${sid}/ask`, { method: 'POST', body: { question: q.value } });
            log.append(h('div', { class: 'msg user' }, h('b', { text: 'Siz' }), h('div', { class: 'pre', text: q.value })),
              h('div', { class: 'msg assistant' }, h('b', { text: 'Asistan ' }), S.provBadge('model'), h('div', { class: 'pre', text: r.answer })));
            q.value = '';
            S.fill(out, r.tool_calls.length ? h('div', {}, h('h3', { text: 'Çalıştırılan araçlar' }), table(['Araç', 'Durum', 'Girdi', 'Sonuç'], r.tool_calls.map((c) => [c.tool,
              h('span', { class: `pill ${c.ok ? 'ok' : 'bad'}`, text: c.ok ? 'hesaplandı' : 'reddedildi' }), c.args ? JSON.stringify(c.args) : '—', c.ok ? JSON.stringify(c.result) : c.error]))) : null,
            h('h3', { text: 'Modelin gördüğü veriler' }), r.accessed.length ? table(['#', 'Modül', 'Tür', 'Başlık', 'Atıf'], r.accessed.map((a) => [String(a.n), a.module, a.kind || '', a.title || '', r.citations.includes(a.n) ? '✓' : ''])) : state('Kayıt bulunamadı (yalnızca bu bağlam arandı).'),
            h('p', { class: 'muted small', text: `${r.disclaimer} (${r.ms} ms)` }));
          } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
        } }, 'Sor')), out));
    }
    await S.crud(document.getElementById('alist'), { module: 'assistant', kind: 'session', title: 'Oturumlar', onOpen: (it) => { location.hash = `#/assistant/${it.id}`; } });
  }));

  // ------------------------------------------------------------ Knowledge hub (unified search)
  const LINKS = { university: '#/university', mathlab: '#/math/saved', robotics: '#/robotics', graph: '#/graph', research: '#/research', hardware: '#/hardware',
    projects: '#/projects', mentor: '#/mentor', venture: '#/venture', career: '#/career', today: '#/tasks', assistant: '#/assistant' };
  S.register('knowledge', 'Bilgi kütüphanesi', (initial) => guard(async () => {
    const q = h('input', { type: 'search', placeholder: 'tüm modüllerde ve ders transkriptlerinde ara', value: initial ? decodeURIComponent(initial) : '' });
    const out = h('div', {});
    const go = async () => {
      if (!q.value.trim()) return;
      S.fill(out, S.loading());
      try {
        const r = await api(`/api/os/search?q=${encodeURIComponent(q.value)}`);
        S.fill(out, h('h3', { text: `Engineering OS kayıtları (${r.items.length})` }),
          r.items.length ? table(['Modül', 'Tür', 'Başlık', 'Eşleşme'], r.items.map((x) => [x.module, x.kind, h('a', { href: x.module === 'graph' && x.kind === 'concept' ? `#/graph/${x.entity_id}` : (LINKS[x.module] || '#/'), text: x.title }), x.snippet || ''])) : state('Kayıt yok.'),
          h('h3', { text: `Ders transkriptleri ve belgeler (${r.library.length})` }),
          r.library.length ? table(['Kaynak', 'Zaman', 'Pasaj'], r.library.map((x) => [x.lesson_id ? h('a', { href: `#/lesson/${x.lesson_id}/transcript`, text: x.title || 'ders' }) : (x.title || 'belge'), x.t_label || '', (x.snippet || '').slice(0, 200)])) : state('Eşleşme yok.'));
      } catch (e) { S.fill(out, state(`Hata: ${e.message}`, true)); }
    };
    q.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
    S.fill(view, h('div', { class: 'row' }, q, h('button', { class: 'btn primary', onclick: go }, 'Ara')),
      h('p', { class: 'muted small' }, 'Kaynaklı soru-cevap için: ', h('a', { href: '#/ask', text: 'derslerde soru-cevap' }), ' · ', h('a', { href: '#/research/ask', text: 'makalelerde soru-cevap' }),
        ' · ', h('a', { href: '#/documents', text: 'belgeler' }), ' · ', h('a', { href: '#/library', text: 'kurs kütüphanesi' })), out);
    if (initial) await go();
  }));

  // ------------------------------------------------------------ Resources + queue
  S.register('resources', 'Sistem kaynakları', () => guard(async () => {
    const [r, sys] = await Promise.all([api('/api/os/resources'), api('/api/system')]);
    const g = sys.gpu || {};
    S.fill(view, h('div', { class: 'grid' },
      h('div', { class: 'card' }, h('h3', { text: 'CPU' }), h('div', { class: 'big', text: r.cpu.loadavg.map((x) => num(x, 2)).join(' / ') }), h('div', { class: 'muted small', text: `${r.cpu.count} çekirdek · yük ortalaması (1/5/15 dk)` })),
      h('div', { class: 'card' }, h('h3', { text: 'Bellek' }), h('div', { class: 'big', text: `${r.memory_mib.MemAvailable} MiB boş` }), h('div', { class: 'muted small', text: `toplam ${r.memory_mib.MemTotal} MiB · backend ${r.backend_rss_mib} MiB` })),
      h('div', { class: 'card' }, h('h3', { text: 'GPU' }), h('div', { class: 'big', text: g.memory_used_mib != null ? `${g.memory_used_mib}/${g.memory_total_mib} MiB` : '—' }), h('div', { class: 'muted small', text: g.temperature_c != null ? `${g.temperature_c} °C · %${g.utilization_pct}` : 'nvidia-smi yok' })),
      h('div', { class: 'card' }, h('h3', { text: 'Hesap işçileri' }), h('div', { class: 'big', text: `${r.compute.workers_alive}/${r.compute.slots}` }),
        h('div', { class: 'muted small', text: `${r.compute.runs} hesap · ${r.compute.timeouts} zaman aşımı · ${r.compute.mem_limit_mib} MiB sınır · RSS ${(r.compute.worker_rss_mib || []).join(', ') || '—'} MiB` }))),
    h('h2', { text: 'Kaynak politikası' }), h('ul', {}, r.policy.map((p) => h('li', { text: p }))),
    h('p', { class: 'muted small' }, 'Model ve GPU ayrıntısı: ', h('a', { href: '#/system', text: 'V1 sistem sayfası' })));
  }));

  S.register('queue', 'İş kuyruğu', () => guard(async () => {
    const [r, jobs, ev] = await Promise.all([api('/api/os/resources'), api('/api/library/notes-jobs?limit=20'), api('/api/os/events?limit=40')]);
    const gate = r.model_gate;
    S.fill(view, h('div', { class: 'grid' },
      h('div', { class: 'card' }, h('h3', { text: 'Model kapısı' }), h('div', { class: 'big', text: `${gate.busy}/${gate.slots}` }), h('div', { class: 'muted small', text: `bekleyen: ${JSON.stringify(gate.waiting)} · önalım ${gate.preemptions}` })),
      h('div', { class: 'card' }, h('h3', { text: 'Model çağrıları (OS)' }), h('div', { class: 'big', text: String(r.llm.calls || 0) }), h('div', { class: 'muted small', text: `hata ${r.llm.failures || 0} · toplam ${Math.round((r.llm.total_ms || 0) / 1000)} sn` })),
      h('div', { class: 'card' }, h('h3', { text: 'Hesap kuyruğu' }), h('div', { class: 'big', text: String(r.compute.busy) }), h('div', { class: 'muted small', text: 'meşgul işçi' }))),
    h('p', { class: 'muted small', text: 'Öncelik: canlı altyazı > etkileşimli model çağrıları (asistan, mentor, araştırma) > arka plan işleri (ders notları; önalımlı).' }),
    h('h2', { text: 'Ders notu işleri' }), jobs.jobs.length ? table(['İş', 'Ders', 'Durum'], jobs.jobs.map((j) => [String(j.id), j.title || j.external_id, j.status])) : state('İş yok.'),
    h('h2', { text: 'Son olaylar' }), ev.items.length ? table(['Zaman', 'Olay', 'Ayrıntı'], ev.items.map((e) => [S.date(e.ts), e.topic, JSON.stringify(e.payload).slice(0, 120)])) : state('Olay yok.'));
  }));

  // ------------------------------------------------------------ Security & audit
  S.register('audit', 'Güvenlik ve denetim', () => guard(async () => {
    const [db, au, er, net] = await Promise.all([api('/api/os/db'), api('/api/os/audit?limit=80'), api('/api/os/errors'), api('/api/os/research/net/config').catch(() => null)]);
    S.fill(view, h('div', { class: 'grid' },
      h('div', { class: 'card' }, h('h3', { text: 'OS veritabanı bütünlüğü' }), h('div', { class: `big ${db.integrity.ok ? 'ok-text' : 'err-text'}`, text: db.integrity.ok ? 'sağlam' : 'SORUN' }),
        h('div', { class: 'muted small', text: `quick_check ${db.integrity.quick_check} · FK ihlali ${db.integrity.foreign_key_violations}` })),
      h('div', { class: 'card' }, h('h3', { text: 'Ağ adaptörleri' }), h('div', { class: 'big', text: net && net.enabled ? 'AÇIK' : 'kapalı' }), h('div', { class: 'muted small', text: net ? `crossref ${net.crossref ? 'açık' : 'kapalı'} · arxiv ${net.arxiv ? 'açık' : 'kapalı'} · openalex ${net.openalex ? 'açık' : 'kapalı'}` : '—' })),
      h('div', { class: 'card' }, h('h3', { text: 'Açık hata raporu' }), h('div', { class: 'big', text: String(er.items.length) }))),
    h('p', { class: 'muted small' }, 'Erişim anahtarı, CSP, hız sınırları ve Studio oturumları: ', h('a', { href: '#/security', text: 'güvenlik ayrıntıları' })),
    h('h2', { text: 'Şema sürümleri' }), table(['Modül', 'Sürüm'], Object.entries(db.versions).map(([k, v]) => [k, String(v)])),
    er.items.length ? [h('h2', { text: 'Hata raporları' }), table(['Yol', 'Tür', 'Mesaj', 'Sayı', 'Son'], er.items.map((x) => [x.path, x.exc_type, x.message, String(x.count), S.date(x.last_ts)]))] : null,
    h('h2', { text: 'Audit log (son 80)' }), table(['Zaman', 'Aktör', 'Modül', 'İşlem', 'Tür', 'Kayıt', 'Özet'], au.items.map((a) => [S.date(a.ts), a.actor, a.module, a.action, a.kind || '', a.entity_id == null ? '' : String(a.entity_id), a.summary])));
  }));

  S.register('notifications', 'Bildirimler', () => guard(async () => {
    const n = await api('/api/os/notifications');
    S.fill(view, h('div', { class: 'row' }, h('button', { class: 'btn', onclick: async () => { await api('/api/os/notifications/read', { method: 'POST', body: {} }); location.reload(); } }, 'Tümünü okundu say')),
      n.items.length ? table(['Zaman', 'Seviye', 'Modül', 'Başlık', 'Ayrıntı'], n.items.map((x) => [S.date(x.ts), x.level, x.module, x.link ? h('a', { href: x.link, text: x.title }) : x.title, x.body])) : state('Bildirim yok.'));
  }));

  // ------------------------------------------------------------ Backups
  S.register('backup', 'Yedekleme', () => guard(async () => {
    const [b, db] = await Promise.all([api('/api/os/backups'), api('/api/os/db')]);
    const msg = h('div', {});
    const act = (label, path) => h('button', { class: 'btn', onclick: async (ev) => {
      ev.target.disabled = true; S.fill(msg, h('div', { class: 'state', text: 'Yedek alınıyor…' }));
      try { const r = await api(path, { method: 'POST', body: {} }); S.fill(msg, h('div', { class: 'notice', text: `Tamam: ${r.backup || (r.output || []).join(' · ')}` })); }
      catch (e) { S.fill(msg, state(`Hata: ${e.message}`, true)); }
      ev.target.disabled = false;
    } }, label);
    S.fill(view, h('div', { class: 'row' }, act('Engineering OS veritabanı yedeği', '/api/os/db/backup'), act('Tam proje yedeği (backup.sh)', '/api/os/backup/full')), msg,
      h('div', { class: 'notice', text: 'Geri yükleme veriyi değiştirdiği için yalnızca komut satırından yapılır: önce kuru çalıştırma, sonra --yes. Modül tabloları ./os_db.sh rollback ile geri alınır (önce otomatik yedek alınır).' }),
      h('h2', { text: 'Komutlar' }), table(['İşlem', 'Komut'], Object.entries(b.commands).map(([k, v]) => [k, h('code', { text: v })])),
      h('h2', { text: 'Proje yedekleri (backups/)' }), b.project.length ? table(['Dosya', 'Boyut', 'Tarih'], b.project.map((x) => [x.name, `${num(x.bytes / 1048576, 1)} MiB`, S.date(x.mtime)])) : state('Yedek yok.'),
      h('h2', { text: 'OS veritabanı yedekleri (data/os_backups/)' }), b.os_db.length ? table(['Dosya', 'Boyut', 'Tarih'], b.os_db.map((x) => [x.name, `${num(x.bytes / 1024, 0)} KiB`, S.date(x.mtime)])) : state('Yedek yok.'),
      h('p', { class: 'muted small', text: `OS veritabanı: ${db.path}, ${num(db.bytes / 1024, 0)} KiB, bütünlük ${db.integrity.ok ? 'sağlam' : 'SORUN'}` }));
  }));
})();
