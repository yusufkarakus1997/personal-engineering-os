/* Popup control panel. Settings live in chrome.storage.local (never synced
 * to a Google account); content scripts pick changes up via onChanged. */
(function () {
  'use strict';
  const ULT = globalThis.ULT;
  const K = ULT.STORAGE_KEYS;
  const $ = (id) => document.getElementById(id);
  let settings = ULT.sanitizeSettings(null);
  let saveTimer = null;
  let tabId = null; // tab whose diagnostics are shown (active tab; ?tab= for tests)
  let lastDiag = null;

  // ----------------------------------------------------------- settings
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => chrome.storage.local.set({ [K.settings]: settings }), 120);
  }

  function set(key, value) {
    settings = ULT.sanitizeSettings(Object.assign({}, settings, { [key]: value }));
    render();
    save();
  }

  function render() {
    $('enabled').checked = settings.enabled;
    for (const id of ['useGlossary', 'prefetch', 'sentenceMerge', 'hideNative', 'recordLessons', 'autoNotes']) $(id).checked = settings[id];
    for (const id of ['fontSize', 'bgOpacity', 'offsetPct']) $(id).value = settings[id];
    $('fontSize-out').textContent = `${settings.fontSize}px`;
    $('bgOpacity-out').textContent = `${Math.round(settings.bgOpacity * 100)}%`;
    $('offsetPct-out').textContent = `${settings.offsetPct}%`;
    $('trColor').value = settings.trColor;
    $('enColor').value = settings.enColor;
    for (const groupId of ['mode', 'displayMode', 'position']) {
      for (const b of $(groupId).querySelectorAll('button')) {
        const on = b.dataset.value === settings[groupId];
        b.classList.toggle('active', on);
        b.setAttribute('aria-checked', String(on));
      }
    }
  }

  function bind() {
    $('enabled').addEventListener('change', (e) => set('enabled', e.target.checked));
    for (const id of ['useGlossary', 'prefetch', 'sentenceMerge', 'hideNative', 'recordLessons', 'autoNotes']) {
      $(id).addEventListener('change', (e) => set(id, e.target.checked));
    }
    for (const id of ['fontSize', 'bgOpacity', 'offsetPct']) {
      $(id).addEventListener('input', (e) => set(id, Number(e.target.value)));
    }
    for (const id of ['trColor', 'enColor']) $(id).addEventListener('input', (e) => set(id, e.target.value));
    for (const groupId of ['mode', 'displayMode', 'position']) {
      $(groupId).addEventListener('click', (e) => {
        const b = e.target.closest('button[data-value]');
        if (b) set(groupId, b.dataset.value);
      });
    }
    $('btn-clear').addEventListener('click', () => action('clearCache', $('btn-clear'),
      (d) => `Temizlendi (${d.removed})`));
    $('btn-warmup').addEventListener('click', () => action('warmup', $('btn-warmup'),
      (d) => (d.state === 'ready' ? `Hazır (${Math.round(d.wall_ms)} ms)` : 'Hata')));
    $('btn-notes').addEventListener('click', () => chrome.tabs.create({ url: chrome.runtime.getURL('notes.html') }));
    $('btn-player').addEventListener('click', () => chrome.tabs.create({ url: chrome.runtime.getURL('player.html') }));
    // v1.0 dashboard: the worker swaps the token for a one-time login code (the token never reaches the page)
    $('btn-studio').addEventListener('click', async () => {
      const r = await chrome.runtime.sendMessage({ type: 'openStudio' }).catch(() => null);
      if (!r || !r.ok) $('site-status').textContent = `Studio açılamadı: ${errorText(r && r.error)}`;
    });
    $('btn-site').addEventListener('click', toggleSite);
    $('btn-note').addEventListener('click', async () => {
      const text = $('note-text').value.trim();
      if (!text) return;
      let r;
      try { r = await chrome.runtime.sendMessage({ type: 'addUserNote', tabId, text }); } catch (_) { r = null; }
      if (r && r.ok) {
        $('note-text').value = '';
        const m = Math.floor(r.data.t / 60); const sec = Math.floor(r.data.t % 60);
        flash($('btn-note'), `${m}:${String(sec).padStart(2, '0')} ✓`);
      } else {
        flash($('btn-note'), r && r.error === 'no_lesson' ? 'Ders yok' : 'Hata');
      }
    });
    $('note-text').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('btn-note').click(); });
    $('btn-asr').addEventListener('click', toggleAsr);
    $('btn-test').addEventListener('click', testTranslate);
    $('test-text').addEventListener('keydown', (e) => { if (e.key === 'Enter') testTranslate(); });
    $('btn-copy-diag').addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(JSON.stringify(lastDiag || {}, null, 2));
        flash($('btn-copy-diag'), 'Kopyalandı');
      } catch (_) { flash($('btn-copy-diag'), 'Kopyalanamadı'); }
    });
    $('btn-token').addEventListener('click', async () => {
      const v = $('token').value.trim();
      if (!v) return;
      await chrome.storage.local.set({ [K.token]: v });
      $('token').value = '';
      flash($('btn-token'), 'Kaydedildi');
      refresh();
    });
  }

  function flash(btn, text) {
    const orig = btn.dataset.label || btn.textContent;
    btn.dataset.label = orig;
    btn.textContent = text;
    btn.classList.add('done');
    setTimeout(() => { btn.textContent = orig; btn.classList.remove('done'); }, 1800);
  }

  async function action(type, btn, label) {
    btn.disabled = true;
    try {
      let r;
      try { r = await chrome.runtime.sendMessage({ type }); } catch (_) { r = { ok: false, error: 'worker_disconnected' }; }
      if (r && r.ok) flash(btn, label(r.data));
      else flash(btn, `Hata: ${errorText(r && r.error)}`);
    } finally {
      btn.disabled = false;
      refresh();
    }
  }

  // ---------------------------------------------------- other sites (v0.5)
  let tabUrl = null;
  let site = null;
  async function refreshSite() {
    site = await chrome.runtime.sendMessage({ type: 'siteStatus', tabId, url: tabUrl }).then((r) => (r && r.ok ? r.data : null)).catch(() => null);
    const btn = $('btn-site');
    if (!site || !site.platform || site.platform === 'local') {
      $('site-status').textContent = 'Bu sayfada çalışmaz. Kendi video dosyanız için "Yerel video aç".';
      btn.hidden = true;
      return;
    }
    if (site.builtin) {
      $('site-status').textContent = `${site.label}: yerleşik olarak etkin.`;
      btn.hidden = true;
      return;
    }
    btn.hidden = false;
    btn.textContent = site.enabled ? 'Bu sitede kapat' : 'Bu sitede etkinleştir';
    $('site-status').textContent = site.enabled
      ? `${site.label}: etkin (${site.pattern}).${site.active ? '' : ' Sayfayı yenileyin.'}`
      : `${site.label}: kapalı. Etkinleştirirseniz eklenti yalnızca bu sitede, oynatıcının gösterdiği altyazıyı okur (izin: ${site.pattern}).`;
  }

  async function toggleSite() {
    if (!site || !site.pattern) return;
    const btn = $('btn-site');
    btn.disabled = true;
    try {
      if (site.enabled) {
        await chrome.runtime.sendMessage({ type: 'disableSite', tabId, url: tabUrl });
      } else {
        // The permission prompt must come from this click (Chrome rule); nothing is granted at install.
        const granted = await chrome.permissions.request({ origins: [site.pattern] }).catch(() => false);
        if (!granted) { $('site-status').textContent = 'İzin verilmedi: bu sitede çalışmayacak.'; return; }
        const r = await chrome.runtime.sendMessage({ type: 'enableSite', tabId, url: tabUrl });
        if (!r || !r.ok) $('site-status').textContent = `Etkinleştirilemedi: ${errorText(r && r.error)}`;
      }
    } finally {
      btn.disabled = false;
      refreshSite();
    }
  }

  // ------------------------------------------------------- Whisper (v0.3)
  let asrOn = false;
  async function toggleAsr() {
    const btn = $('btn-asr');
    btn.disabled = true;
    try {
      if (asrOn) {
        await chrome.runtime.sendMessage({ type: 'asrStop' });
      } else {
        // Optional permissions are requested here, inside the user's click. If the
        // popup closes while Chrome shows its prompt, the grant still sticks and
        // the next click starts directly (contains() is true then).
        const perms = { permissions: ['tabCapture', 'offscreen'] };
        const granted = (await chrome.permissions.contains(perms).catch(() => false))
          || await chrome.permissions.request(perms).catch(() => false);
        if (!granted) { $('asr-status').textContent = 'İzin verilmedi: ses tanıma başlatılmadı.'; return; }
        $('asr-status').textContent = 'Model yükleniyor…';
        const r = await chrome.runtime.sendMessage({ type: 'asrStart', tabId, model: $('asr-model').value, device: $('asr-device').value,
          latency: $('asr-latency').value });
        if (!r || !r.ok) $('asr-status').textContent = `Başlatılamadı: ${errorText(r && r.error)}`;
      }
    } catch (e) {
      $('asr-status').textContent = `Hata: ${e.message || e}`;
    } finally {
      btn.disabled = false;
      refresh();
    }
  }

  function renderAsr(a) {
    asrOn = !!(a && a.active);
    const btn = $('btn-asr');
    btn.textContent = asrOn ? '■ Ses tanımayı durdur' : 'Ses tanımayı başlat';
    btn.classList.toggle('rec', asrOn);
    if (!asrOn) {
      if ($('asr-status').textContent.startsWith('●')) $('asr-status').textContent = ''; // recording ended
      return;
    }
    const parts = [`● Kayıt: ${a.model} · ${a.device} · ${a.seconds} sn · ${a.cues} altyazı`];
    if (a.lastLatencyMs != null) parts.push(`son işleme ${a.lastLatencyMs} ms`);
    if (a.firstCueMs != null) parts.push(`ilk altyazı ${(a.firstCueMs / 1000).toFixed(1)} sn`);
    const SS = { NATIVE_ACTIVE: 'normal altyazı var, Whisper beklemede', SOURCE_UNCERTAIN: 'konuşma var ama altyazı yok: kontrol ediliyor',
      WHISPER_ACTIVE: 'Whisper altyazı üretiyor', PAUSED: 'video duraklatıldı', SEEKING: 'atlama sonrası bekleniyor',
      SILENCE: 'sessizlik (konuşma yok)', RESOURCE_LIMITED: 'kaynak yetersiz: Whisper bir süre bekliyor', ERROR: 'backend hatası, yeniden deneniyor' };
    if (a.sourceState && SS[a.sourceState]) parts.push(SS[a.sourceState]);
    if (a.silentFor >= 20) parts.push('ses alınamıyor (korumalı içerik olabilir)');
    if (a.lastError) parts.push(`hata: ${errorText(a.lastError)}`);
    $('asr-status').textContent = parts.join(' · ');
  }

  // ----------------------------------------------------------- test & diag
  async function testTranslate() {
    const btn = $('btn-test');
    const out = $('test-out');
    const text = $('test-text').value.trim();
    if (!text) return;
    btn.disabled = true;
    out.hidden = false;
    out.textContent = 'Çevriliyor…';
    try {
      let r;
      try {
        r = await chrome.runtime.sendMessage({ type: 'testTranslate', text });
      } catch (e) {
        // The worker was restarted or the channel closed: say so instead of
        // leaving "Çevriliyor…" on screen forever.
        r = { ok: false, error: 'worker_disconnected' };
      }
      out.replaceChildren();
      if (r && r.ok) {
        const d = r.data;
        out.append(document.createTextNode(d.translation));
        const meta = document.createElement('small');
        meta.textContent = `${d.latencyMs} ms uçtan uca${d.cached ? ' · cache' : d.modelMs ? ` · model ${Math.round(d.modelMs)} ms` : ''}` +
          (d.terms && d.terms.length ? ` · sözlük: ${d.terms.join(', ')}` : '');
        out.append(meta);
      } else {
        out.textContent = `Hata: ${errorText(r && r.error)}`;
      }
    } finally {
      btn.disabled = false;
    }
  }

  const LANG = { en: 'İngilizce', tr: 'Türkçe (çevrilmez)', unknown: 'bilinmiyor' };

  function renderDiag(tab) {
    const dl = $('diag');
    dl.replaceChildren();
    const rows = [];
    const yes = (b) => (b ? 'Evet' : 'Hayır');
    if (!tab) {
      rows.push(['İçerik betiği', 'Bu sekmede aktif değil (Udemy ders sayfası değil ya da sayfa yenilenmeli)', 'warn']);
      lastDiag = null;
    } else {
      const d = tab.diag;
      lastDiag = Object.assign({ ageMs: tab.ageMs }, d);
      const o = d.overlay || {};
      rows.push(['İçerik betiği', d.enabled ? `Aktif (v${d.version})` : 'Aktif, çeviri kapalı', d.enabled ? 'ok' : 'warn']);
      rows.push(['Video algılandı', `${yes(d.videoDetected)} (${d.videoCount} video)`, d.videoDetected ? 'ok' : 'bad']);
      rows.push(['Etkin adapter', d.activeAdapter || '—', d.activeAdapter ? '' : 'warn']);
      rows.push(['Altyazı kaynağı', d.subtitleSource || 'henüz yok', d.subtitleSource ? '' : 'warn']);
      rows.push(['Kaynak dil', LANG[d.sourceLanguage] || d.sourceLanguage, d.sourceLanguage === 'en' ? 'ok' : 'warn']);
      rows.push(['Son altyazı', d.lastSubtitle || '—', '']);
      rows.push(['Son çeviri', d.lastTranslation || '—', '']);
      rows.push(['Çeviri istekleri', `${d.translationRequests} (canlı ${d.liveRequests}, ön çeviri ${d.prefetchBatches} paket)`, '']);
      rows.push(['Çeviri hataları', String(d.translationFailures), d.translationFailures ? 'bad' : 'ok']);
      rows.push(['Overlay', `${o.attached ? 'bağlı' : 'BAĞLI DEĞİL'} · ${o.visible ? 'görünür' : 'boş'} · ${o.state} · ${o.mode}${o.fullscreen ? ' · tam ekran' : ''}`, o.attached ? 'ok' : 'bad']);
      rows.push(['Udemy altyazısı', d.nativeHidden ? 'gizli (bizimki gösteriliyor)' : 'görünür', '']);
      rows.push(['Son hata', d.lastError ? errorText(d.lastError) : 'yok', d.lastError ? 'bad' : 'ok']);
      const MODE_TR = { fast: 'Hızlı', balanced: 'Dengeli', quality: 'Kalite' };
      rows.push(['Çeviri modu', `${MODE_TR[d.mode] || d.mode} · ileri bakış ${d.lookaheadCues} cue` +
        (d.cueIntervalMs ? ` · cue aralığı ${(d.cueIntervalMs / 1000).toFixed(1)} sn` : '') +
        (d.playbackRate && d.playbackRate !== 1 ? ` · ${d.playbackRate}x` : ''), '']);
      rows.push(['Satır listesi', d.cueList || 'yok (canlı mod; transkript paneli açılırsa ön çeviri)', '']);
      const up = d.lastUpload ? ` · son kayıt ${Math.round((Date.now() - d.lastUpload.at) / 1000)} sn önce (${d.lastUpload.segments} satır)` : '';
      rows.push(['Transkript kaydı', `${d.transcriptEntries} satır (${d.transcriptTranslated} çevrili)` +
        (d.recordLessons ? up : ' · ders kaydı kapalı') + (d.lastUploadError ? ` · hata: ${d.lastUploadError}` : ''), d.lastUploadError ? 'bad' : '']);
      rows.push(['Ayrıntı', `cue ${d.cues} · DOM okuma ${d.domReads} · eski yanıt ${d.staleDropped} · seek koruması ${d.seekGuarded} · ${Math.round(tab.ageMs / 1000)} sn önce`, '']);
    }
    for (const [k, v, cls] of rows) {
      const dt = document.createElement('dt');
      dt.textContent = k;
      const dd = document.createElement('dd');
      dd.textContent = v;
      if (cls) dd.className = cls;
      dl.append(dt, dd);
    }
  }

  // ------------------------------------------------------------- status
  const ERRORS = {
    backend_unreachable: 'Backend çalışmıyor — ./start.sh',
    unauthorized: 'Token hatalı veya eksik',
    origin_forbidden: 'Origin reddedildi',
    ollama_unavailable: 'Ollama erişilemiyor',
    model_not_found: 'Model bulunamadı',
    model_timeout: 'Model zaman aşımı',
    client_timeout: 'Backend yanıt vermedi',
    worker_disconnected: 'Eklenti arka plan süreci yeniden başladı, tekrar deneyin',
    asr_unavailable: 'faster-whisper kurulu değil (./install.sh --asr)',
    permission_denied: 'izin verilmedi',
    not_open: 'ders açık değil',
    capture_failed: 'Sekme sesi yakalanamadı',
    no_video: 'Bu sekmede video yok',
  };
  const errorText = (code) => ERRORS[code] || code || 'bilinmeyen hata';

  function stat(id, cls, text, title) {
    const el = $(id);
    el.classList.remove('ok', 'warn', 'bad');
    if (cls) el.classList.add(cls);
    el.querySelector('small').textContent = text;
    el.title = title || text;
  }

  async function refresh() {
    let r;
    try { r = await chrome.runtime.sendMessage({ type: 'getStatus', tabId }); } catch (_) { return; }
    if (!r || !r.ok) return;
    const d = r.data;
    renderDiag(d.tab);
    renderAsr(d.asr);
    const alert = $('alert');
    alert.hidden = true;

    if (!d.backend.ok) {
      stat('st-backend', 'bad', 'bağlantı yok', errorText(d.backend.error));
      stat('st-model', null, '—');
      alert.textContent = errorText(d.backend.error);
      alert.hidden = false;
    } else if (!d.status) {
      stat('st-backend', 'warn', d.backend.error === 'unauthorized' ? 'token hatalı' : 'hata', errorText(d.backend.error));
      stat('st-model', null, '—');
      alert.textContent = errorText(d.backend.error);
      alert.hidden = false;
      if (d.backend.error === 'unauthorized') $('token-box').open = true;
    } else {
      const s = d.status;
      stat('st-backend', 'ok', `bağlı · v${s.backend.version}`);
      if (!s.ollama.reachable) stat('st-model', 'bad', 'Ollama yok', s.ollama.error);
      else if (!s.model.installed) stat('st-model', 'bad', 'model yok', `${s.model.name} kurulu değil`);
      else if (s.model.loaded) stat('st-model', 'ok', `${s.model.name} · GPU`, `VRAM: ${s.model.size_vram_mib} MiB`);
      else if (s.model.warmup && s.model.warmup.state === 'warming') stat('st-model', 'warn', 'yükleniyor…');
      else stat('st-model', 'warn', 'uykuda (ilk istek yavaş)');

      const g = s.gpu;
      if (g) {
        $('vram').style.visibility = 'visible'; // space is reserved: no layout shift
        $('vram-fill').style.width = `${Math.round((g.memory_used_mib / g.memory_total_mib) * 100)}%`;
        const model = s.model.loaded ? ` · model ${s.model.size_vram_mib} MiB` : '';
        $('vram-text').textContent = `GPU VRAM ${g.memory_used_mib}/${g.memory_total_mib} MiB${model} · %${g.utilization_pct} yük`;
      }
      if (!s.ollama.reachable) { alert.textContent = 'Ollama çalışmıyor: systemctl status ollama'; alert.hidden = false; }
    }

    const w = d.worker;
    const be = d.status && d.status.translation;
    const p50 = w.p50 != null ? w.p50 : be && be.uncached_p50_ms != null ? Math.round(be.uncached_p50_ms) : null;
    const last = w.last != null ? w.last : be && be.last_uncached_ms != null ? Math.round(be.last_uncached_ms) : null;
    stat('st-latency', p50 != null ? 'ok' : null, p50 != null ? `${p50} ms · son ${last}` : 'ölçüm yok',
      'Önbellekte olmayan satırların uçtan uca çeviri süresi (medyan · son, ms)');
    const cache = d.status && d.status.cache;
    const backendRate = cache && cache.hit_rate != null ? cache.hit_rate : null;
    const rate = w.hitRate != null ? w.hitRate : backendRate;
    stat('st-cache', rate != null ? 'ok' : null,
      rate != null ? `%${Math.round(rate * 100)} · ${cache ? cache.entries : 0} kayıt` : (cache ? `${cache.entries} kayıt` : '—'),
      'Eklenti + backend önbellek isabet oranı');
    if (!d.token) { $('token-box').open = true; }
    if (d.nonEnglishRecently && alert.hidden) {
      alert.textContent = "Udemy altyazısı Türkçe görünüyor. Oynatıcının CC menüsünden English seçin.";
      alert.hidden = false;
    }
  }

  // --------------------------------------------------------------- boot
  $('backend-url').textContent = ULT.BACKEND_URL;
  $('footer').textContent = `v${chrome.runtime.getManifest().version_name || chrome.runtime.getManifest().version}`;
  bind();
  const qs = new URLSearchParams(location.search);
  const forced = Number(qs.get('tab'));
  const tabReady = Number.isInteger(forced) && forced > 0
    ? chrome.tabs.get(forced).then((t) => ({ id: forced, url: qs.get('url') || t.url || null }), () => ({ id: forced, url: qs.get('url') }))
    // activeTab: opening the popup lets it read the active tab's URL (no "tabs" permission)
    : chrome.tabs.query({ active: true, currentWindow: true }).then((t) => (t[0] ? { id: t[0].id, url: t[0].url || null } : { id: null, url: null })).catch(() => ({ id: null, url: null }));
  tabReady.then((t) => { tabId = t.id; tabUrl = t.url; refresh(); refreshSite(); });
  chrome.storage.local.get([K.settings, K.token]).then((r) => {
    settings = ULT.sanitizeSettings(r[K.settings]);
    render();
    if (!r[K.token]) $('token-box').open = true;
  });
  setInterval(refresh, 2000);
})();
