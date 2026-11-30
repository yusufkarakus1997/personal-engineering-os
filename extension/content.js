/* Content script entry point (top frame only): *.udemy.com (manifest), sites the user
 * enabled (v0.5.0, registered at run time) and the local player page.
 *
 * Responsibilities:
 *  - find the lecture <video> (and notice when Udemy replaces it),
 *  - run caption adapters and feed their events to the SubtitleController,
 *  - react to seek / play / rate / fullscreen / SPA lesson changes,
 *  - talk to the backend only through the background service worker.
 */
(function () {
  'use strict';
  if (window.top !== window) return;
  if (globalThis.__ULT_CONTENT__) return;
  globalThis.__ULT_CONTENT__ = true;

  const ULT = globalThis.ULT;
  let settings = ULT.sanitizeSettings(null);
  const log = (...a) => { if (settings.debug) console.debug('[ULT]', ...a); };

  // ------------------------------------------------------------------ bridge
  class Bridge {
    constructor() { this.port = null; this.seq = 0; this.pending = new Map(); this.dead = false; }

    _connect() {
      if (this.port) return this.port;
      if (this.dead) throw Object.assign(new Error('extension reloaded'), { code: 'extension_reloaded' });
      try {
        this.port = chrome.runtime.connect({ name: 'ult-content' });
      } catch (e) {
        this.dead = true; // "Extension context invalidated" after an update
        throw Object.assign(new Error('extension reloaded'), { code: 'extension_reloaded' });
      }
      this.port.onMessage.addListener((msg) => {
        if (msg && msg.cmd && Number.isInteger(msg.cid)) {
          let data = null;
          try { data = this.onCommand ? this.onCommand(msg) : null; } catch (_) { data = null; }
          try { this.port.postMessage({ cid: msg.cid, data }); } catch (_) { /* port gone */ }
          return;
        }
        const p = this.pending.get(msg && msg.id);
        if (!p) return;
        this.pending.delete(msg.id);
        if (msg.ok) p.resolve(msg.data);
        else p.reject(Object.assign(new Error(msg.error || 'error'), { code: msg.error }));
      });
      this.port.onDisconnect.addListener(() => {
        this.port = null;
        for (const p of this.pending.values()) p.reject(Object.assign(new Error('worker disconnected'), { code: 'worker_disconnected' }));
        this.pending.clear();
      });
      return this.port;
    }

    request(payload, signal) {
      return new Promise((resolve, reject) => {
        if (signal && signal.aborted) { reject(new DOMException('aborted', 'AbortError')); return; }
        let port;
        try { port = this._connect(); } catch (e) { reject(e); return; }
        const id = ++this.seq;
        this.pending.set(id, { resolve, reject });
        if (signal) {
          signal.addEventListener('abort', () => {
            if (!this.pending.has(id)) return;
            this.pending.delete(id);
            try { port.postMessage({ type: 'cancel', id }); } catch (_) { /* port gone */ }
            reject(new DOMException('aborted', 'AbortError'));
          }, { once: true });
        }
        try { port.postMessage(Object.assign({ id }, payload)); } catch (e) {
          this.pending.delete(id);
          reject(Object.assign(new Error('worker unavailable'), { code: 'worker_disconnected' }));
        }
      });
    }

    translate(text, { context, following, priority, signal } = {}) {
      return this.request({ type: 'translate', text, context: context || [], following: following || [],
        priority: priority || 'live' }, signal);
    }

    translateBatch(items, { context, priority, signal } = {}) {
      return this.request({ type: 'batch', items, context: context || [], priority: priority || 'prefetch' }, signal);
    }

    notify(payload) { this.request(payload).catch(() => {}); }
  }

  // ------------------------------------------------------------ components
  const bridge = new Bridge();
  const overlay = new ULT.Overlay();
  // Diagnostics shown in the popup's debug panel (this tab only, local only).
  const diagState = { lastSubtitle: '', lastTranslation: '', strategy: null, placement: null, selector: null,
    lastError: null, lastErrorAt: null, lastRealCueAt: 0, realCaptionShown: false };

  const controller = new ULT.SubtitleController({
    translate: (t, o) => bridge.translate(t, o),
    translateBatch: (i, o) => bridge.translateBatch(i, o),
    render: (s) => {
      overlay.update(s);
      if (s.en) diagState.lastSubtitle = s.en;
      if (s.state === 'done' && s.tr) diagState.lastTranslation = s.tr;
      scheduleDiag();
    },
    log,
    getTime: () => (video ? video.currentTime : null),
  });

  controller.onNonEnglish = (text) => {
    log('caption looks Turkish, not translating:', text);
    bridge.notify({ type: 'diag', nonEnglish: true });
  };

  let video = null;
  let hub = null;
  let whisper = null; // WhisperAdapter of the current video (fed by the worker)
  let asrActive = false;
  let lastLectureKey = null;
  let lastSrc = null;
  let nativeHidden = false;
  let started = false;

  // Diagnostics: in DevTools pick this extension's content-script context in
  // the console's context selector, then inspect `ULT.diag`.
  ULT.diag = { adapter: null, selector: null, controller, overlay };

  function lectureKey() {
    const m = location.pathname.match(/\/course\/([^/]+)\/learn\/(lecture|quiz|practice)\/(\d+)/);
    return m ? `${m[1]}/${m[2]}/${m[3]}` : location.pathname;
  }

  function findVideo() {
    const vids = Array.from(document.querySelectorAll('video'));
    let best = null;
    let bestArea = 0;
    for (const v of vids) {
      const r = v.getBoundingClientRect();
      const area = r.width * r.height;
      if (area > bestArea && r.width >= 200 && r.height >= 100) { best = v; bestArea = area; }
    }
    return best;
  }

  function setNativeHidden(on) {
    // Never hide Udemy's own captions unless our overlay is really on the page.
    on = !!on && settings.enabled && settings.hideNative && !!video && overlay.root.isConnected;
    if (on === nativeHidden) return;
    nativeHidden = on;
    document.documentElement.classList.toggle('ult-hide-native', on);
  }

  // --------------------------------------------------------- video events
  const onSeeking = () => { log('seeking'); controller.onSeek(); };
  const onSeeked = () => { if (hub) hub.resync(); };
  const onSourceChange = () => {
    const src = video && (video.currentSrc || video.src);
    if (src && lastSrc && src !== lastSrc) { log('video source changed'); lessonChanged(); }
    if (src) lastSrc = src;
  };
  const onRate = () => {
    log('playbackRate', video && video.playbackRate);
    if (video) controller.setPlaybackRate(video.playbackRate);
  };
  const onTime = () => { if (video) { controller.onTime(video.currentTime); trackWatch(); } };
  // v0.4.1: playback state → backend (notes may use the GPU while the video is paused)
  const activity = (state) => { if (settings.enabled) bridge.request({ type: 'activity', state }).catch(() => {}); };
  const onPlay = () => activity('playing');
  const onPause = () => { if (video && !video.ended) activity('paused'); };
  const onEnded = () => {
    activity('ended');
    finishLesson('ended', recorder.meta || lessonMeta());
  };
  const VIDEO_EVENTS = { seeking: onSeeking, seeked: onSeeked, loadstart: onSourceChange,
    loadedmetadata: onSourceChange, ratechange: onRate, timeupdate: onTime, play: onPlay, pause: onPause, ended: onEnded };

  function handleAdapterEvent(ev, adapter) {
    switch (ev.type) {
      case 'cue':
        if (ev.text) setNativeHidden(true);
        if (adapter.name !== 'whisper') { // real captions: input of the worker's source state machine
          if (ev.text) diagState.lastRealCueAt = Date.now();
          diagState.realCaptionShown = !!ev.text;
        }
        ULT.diag.adapter = adapter.name;
        overlay.root.dataset.source = adapter.name; // visible in DevTools for diagnostics
        controller.onCue(ev.text, { index: ev.index });
        break;
      case 'list':
        controller.setCueList(ev.texts, { source: ev.source, times: ev.times || null });
        break;
      case 'list-cleared':
        controller.clearCueList();
        break;
      case 'active':
        controller.setActiveHint(ev.index);
        break;
      case 'diag':
        // Visible in DevTools on #ult-overlay-root (no caption text included).
        ULT.diag.selector = ev.selector;
        diagState.strategy = ev.strategy || null;
        diagState.placement = ev.placement || null;
        diagState.selector = ev.selector || null;
        scheduleDiag();
        overlay.root.dataset.selector = ev.selector || '';
        if (ev.strategy) overlay.root.dataset.strategy = ev.strategy;
        if (ev.placement) overlay.root.dataset.placement = ev.placement;
        if (ev.candidates) overlay.root.dataset.candidates = ev.candidates;
        overlay.reposition(); // caption placement switches can move the video
        log('caption source', ev.strategy, ev.placement, ev.selector);
        break;
      default:
        break;
    }
  }

  function attach(v) {
    const replaced = video !== null; // the player swapped its <video> element
    if (replaced) lessonChanged(); // recording boundary: upload under the previous lesson, then reset
    detach();
    video = v;
    lastSrc = v.currentSrc || v.src || null;
    overlay.applySettings(settings);
    overlay.attach(v);
    for (const [ev, fn] of Object.entries(VIDEO_EVENTS)) v.addEventListener(ev, fn);
    controller.setPlaybackRate(v.playbackRate || 1);
    hub = new ULT.AdapterHub(handleAdapterEvent);
    const A = ULT.adapters;
    hub.emitterFor((emit) => new A.TextTrackAdapter(v, emit));
    hub.emitterFor((emit) => new A.DomCaptionAdapter(v, emit));
    hub.emitterFor((emit) => new A.TranscriptAdapter(v, emit));
    whisper = hub.emitterFor((emit) => new A.WhisperAdapter(v, emit));
    hub.start();
    bridge.notify({ type: 'warmup' });
    log('attached to video', v);
  }

  function detach() {
    if (hub) hub.stop();
    hub = null;
    if (video) for (const [ev, fn] of Object.entries(VIDEO_EVENTS)) video.removeEventListener(ev, fn);
    video = null;
    overlay.detach();
    setNativeHidden(false);
  }

  /** Lesson over (video ended or the user moved on): upload, then ask for its notes
   * (the backend queues them for a free GPU, never twice for the same transcript). */
  function finishLesson(reason, meta) {
    const up = uploadSession(reason, meta);
    if (!settings.autoNotes || !settings.recordLessons || !meta) return;
    Promise.resolve(up).then(() => bridge.request({ type: 'autoNotes',
      lesson: { platform: meta.platform, course_slug: meta.course_slug, lesson_id: meta.lesson_id } }))
      .catch(() => {});
  }

  function lessonChanged() {
    finishLesson('lesson-change', recorder.meta); // old lesson's transcript, old lesson's meta
    recorder.sent.clear();
    recorder.watch = 0;
    recorder.meta = null;
    controller.onLessonChange();
    if (hub) hub.reset();
    diagState.lastRealCueAt = 0; // the new lesson's caption status starts from scratch
    diagState.realCaptionShown = false;
  }

  // ------------------------------------------------ lesson recording (v0.4)
  function lessonMeta() {
    // v0.5.0: platform descriptors (lib/platforms.js): Udemy, YouTube, Coursera, local player, any HTML5 page.
    const m = ULT.Platforms.meta(location.href, document, { localFile: globalThis.__ULT_LOCAL_FILE__ || null });
    if (!m) return null;
    return Object.assign({ course_title: null,
      duration_s: video && Number.isFinite(video.duration) ? Math.round(video.duration) : null }, m);
  }


  // meta: the lesson the recorded transcript belongs to. Captured while the
  // lesson is current, because on a lesson change the URL already shows the
  // NEXT lesson and its transcript must not be attributed to it.
  const recorder = { sent: new Map(), watch: 0, lastTick: null, timer: null, meta: null };

  function collectSession(meta) {
    const segments = [];
    for (const e of controller.transcript()) {
      const key = `${e.start}|${e.en}`;
      const prev = recorder.sent.get(key);
      const tr = e.tr || null;
      if (prev === undefined || (tr && prev !== tr) || (e.end != null && !recorder.sent.has(key + '|end'))) {
        segments.push({ start: e.start, end: e.end, en: e.en.slice(0, 1000), tr: tr ? tr.slice(0, 2000) : null });
      }
      if (segments.length >= 400) break;
    }
    const watch = Math.min(3600, recorder.watch);
    return { session: Object.assign({}, meta, { watch_seconds: Math.round(watch * 10) / 10,
      playing: !!(video && !video.paused && !video.ended), segments }), watch };
  }

  function uploadSession(reason, metaOverride) {
    if (!settings.enabled || !settings.recordLessons) return;
    const meta = metaOverride || recorder.meta || lessonMeta();
    if (!meta) return;
    const { session, watch } = collectSession(meta);
    if (!session.segments.length && !session.playing && watch < 1) return;
    recorder.lastUploadAt = Date.now();
    return bridge.request({ type: 'session', session }).then(() => {
      for (const seg of session.segments) {
        recorder.sent.set(`${seg.start}|${seg.en}`, seg.tr);
        if (seg.end != null) recorder.sent.set(`${seg.start}|${seg.en}|end`, true);
      }
      recorder.watch = Math.max(0, recorder.watch - watch);
      diagState.lastUpload = { at: Date.now(), segments: session.segments.length, reason };
    }).catch((e) => { diagState.lastUploadError = (e && e.code) || 'error'; });
  }

  function trackWatch() {
    const now = Date.now();
    if (video && !video.paused && !video.ended && recorder.lastTick != null) {
      recorder.watch += Math.min(1.5, (now - recorder.lastTick) / 1000);
    }
    recorder.lastTick = now;
  }

  // Worker -> content commands (popup "add note at current time", notes page "jump to time").
  bridge.onCommand = (msg) => {
    if (msg.cmd === 'noteContext') {
      const meta = lessonMeta();
      if (!meta || !video) return null;
      return { t: Math.round(video.currentTime * 100) / 100, session: Object.assign({}, meta, { segments: [] }) };
    }
    if (msg.cmd === 'mediaClock') {
      if (!video) return null;
      return { t: video.currentTime, rate: video.playbackRate || 1, paused: video.paused || video.ended,
        seeking: !!video.seeking, at: Date.now() };
    }
    if (msg.cmd === 'asrCues' && Array.isArray(msg.cues)) {
      if (whisper) whisper.push(msg.cues.filter((c) => c && typeof c.text === 'string').map((c) =>
        ({ start: Number(c.start) || 0, end: Number(c.end) || 0, text: c.text.slice(0, 1000) })));
      return true;
    }
    if (msg.cmd === 'asrState') {
      asrActive = !!msg.active;
      const SS = { NATIVE_ACTIVE: 'beklemede (normal altyazı var)', SOURCE_UNCERTAIN: 'altyazı kontrol ediliyor',
        WHISPER_ACTIVE: 'altyazı üretiyor', PAUSED: 'duraklatıldı', SEEKING: 'atlama', SILENCE: 'sessizlik',
        RESOURCE_LIMITED: 'kaynak yetersiz, bekliyor', ERROR: 'hata' };
      const st = SS[msg.sourceState] ? ` · ${SS[msg.sourceState]}` : '';
      // Visible recording indicator for the whole capture, whatever the source state.
      overlay.root.dataset.asr = asrActive ? `Whisper ${msg.model || ''} · ${msg.device || ''}${st}` : '';
      overlay.root.dataset.asrState = asrActive ? msg.sourceState || '' : '';
      scheduleDiag();
      return true;
    }
    if (msg.cmd === 'seek' && video && Number.isFinite(msg.t)) {
      video.currentTime = Math.max(0, msg.t);
      return true;
    }
    return null;
  };

  // ----------------------------------------------------------- diagnostics
  function buildDiag() {
    const st = controller.stats;
    const dom = hub && hub.adapters.find((a) => a.name === 'dom');
    if (st.lastError && st.lastErrorAt !== diagState.lastErrorAt) {
      diagState.lastError = st.lastError;
      diagState.lastErrorAt = st.lastErrorAt;
    }
    const source = diagState.strategy ? `${diagState.strategy} · ${diagState.placement || '?'}`
      : ULT.diag.adapter === 'texttrack' ? 'video.textTracks' : null;
    return {
      version: chrome.runtime.getManifest().version_name || chrome.runtime.getManifest().version,
      contentActive: true,
      enabled: settings.enabled,
      page: lectureKey().slice(0, 160),
      videoDetected: !!video,
      videoCount: document.querySelectorAll('video').length,
      activeAdapter: ULT.diag.adapter || null,
      subtitleSource: source,
      selector: diagState.selector ? diagState.selector.slice(0, 160) : null,
      sourceLanguage: ULT.guessLanguage(diagState.lastSubtitle),
      lastSubtitle: diagState.lastSubtitle.slice(0, 240),
      lastTranslation: diagState.lastTranslation.slice(0, 240),
      translationRequests: st.liveRequests + (st.prefetchBatches || 0),
      liveRequests: st.liveRequests,
      prefetchBatches: st.prefetchBatches || 0,
      translationFailures: st.errors,
      staleDropped: st.staleDropped,
      seekGuarded: st.seekGuarded || 0,
      cues: st.cues,
      domReads: dom ? dom.readCount || 0 : 0,
      mode: settings.mode,
      lookaheadCues: controller.lookaheadCues(),
      cueIntervalMs: controller.cueIntervalMs ? Math.round(controller.cueIntervalMs) : null,
      playbackRate: controller.playbackRate,
      cueList: controller.cueList ? `${controller.cueList.source}: ${controller.cueList.texts.length} cue / ${controller.cueList.groups.length} birim` : null,
      transcriptEntries: controller.transcriptLog.length,
      transcriptTranslated: controller.transcript().filter((e) => e.tr).length,
      transcriptSample: controller.transcript().slice(0, 4).map((e) => [e.start, e.end]), // times only
      urlPath: (lessonMeta() || {}).url_path || null,
      lessonKey: (() => { const m = lessonMeta(); return m ? `${m.platform}:${m.course_slug}:${m.lesson_id}` : null; })(),
      platform: (ULT.Platforms.detect(location.href) || {}).id || null,
      recordLessons: settings.recordLessons,
      asrActive,
      realCaptionAgeMs: diagState.lastRealCueAt ? Date.now() - diagState.lastRealCueAt : null,
      realCaptionShown: diagState.realCaptionShown,
      lastUpload: diagState.lastUpload || null,
      lastUploadError: diagState.lastUploadError || null,
      overlay: {
        attached: overlay.root.isConnected,
        visible: overlay.root.isConnected && !overlay.box.hidden,
        state: overlay.state.state,
        mode: settings.displayMode,
        fullscreen: !!document.fullscreenElement,
      },
      nativeHidden,
      lastError: diagState.lastError,
      lastErrorAt: diagState.lastErrorAt,
    };
  }

  let diagTimer = null;
  let diagSentAt = 0;
  let diagLast = '';
  function scheduleDiag() {
    if (diagTimer) return;
    const wait = Math.max(0, 700 - (Date.now() - diagSentAt));
    diagTimer = setTimeout(sendDiag, wait);
  }
  function sendDiag(force) {
    diagTimer = null;
    const d = buildDiag();
    const json = JSON.stringify(d);
    if (!force && json === diagLast && Date.now() - diagSentAt < 5000) return;
    diagLast = json;
    diagSentAt = Date.now();
    bridge.notify({ type: 'diag', diag: d });
  }

  // ------------------------------------------------------- page watching
  function tick() {
    // Safety: if the overlay vanished or there is no video, show Udemy's own
    // captions again (never leave the user without subtitles).
    if (nativeHidden && (!video || !overlay.root.isConnected || !settings.enabled)) setNativeHidden(false);
    scheduleDiag();
    if (!settings.enabled) return;
    const key = lectureKey();
    if (key !== lastLectureKey) {
      if (lastLectureKey !== null) { log('lesson changed', lastLectureKey, '->', key); lessonChanged(); }
      lastLectureKey = key;
    } else if (video && video.readyState >= 1) {
      const m = lessonMeta(); // stable lesson: remember who the transcript belongs to
      if (m) recorder.meta = m;
    }
    const v = findVideo();
    if (v !== video) {
      if (v) attach(v);
      else detach();
    }
  }

  let scheduled = false;
  const pageObserver = new MutationObserver(() => {
    if (scheduled) return;
    scheduled = true;
    setTimeout(() => { scheduled = false; tick(); }, 250);
  });

  function start() {
    if (started) return;
    started = true;
    pageObserver.observe(document.documentElement, { childList: true, subtree: true });
    window.addEventListener('popstate', tick);
    if (window.navigation && typeof window.navigation.addEventListener === 'function') {
      window.navigation.addEventListener('navigatesuccess', tick);
    }
    document.addEventListener('fullscreenchange', () => overlay.reposition());
    start.interval = setInterval(tick, 1000); // URL polling fallback for SPA routing
    recorder.timer = setInterval(() => uploadSession('periodic'), 15000);
    // v0.5: messages posted while the page unloads (pagehide) do not reach the worker
    // (measured in E2E), so new transcript lines are uploaded within ~3 s instead.
    recorder.deltaTimer = setInterval(() => {
      const n = controller.transcriptLog.length;
      if (n !== recorder.loggedAt && Date.now() - (recorder.lastUploadAt || 0) >= 3000) {
        recorder.loggedAt = n;
        uploadSession('new-lines');
      }
    }, 1000);
    // Best effort on leave: 'hidden' fires while the page (and its port) is still alive;
    // 'pagehide' is too late in practice; data loss is bounded by the ~3 s line upload above.
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') uploadSession('hidden'); });
    window.addEventListener('pagehide', () => uploadSession('pagehide'));
    tick();
  }

  function stop() {
    if (!started) return;
    started = false;
    pageObserver.disconnect();
    clearInterval(start.interval);
    clearInterval(recorder.timer);
    clearInterval(recorder.deltaTimer);
    uploadSession('stop');
    detach();
    controller.onLessonChange();
  }

  function applySettings(s) {
    const prevEnabled = settings.enabled;
    settings = ULT.sanitizeSettings(s);
    controller.setSettings(settings);
    overlay.applySettings(settings);
    if (!settings.hideNative) setNativeHidden(false);
    if (settings.enabled && !prevEnabled) start();
    if (!settings.enabled && prevEnabled) stop();
    scheduleDiag();
  }

  // ------------------------------------------------------------ boot
  chrome.storage.local.get(ULT.STORAGE_KEYS.settings).then((r) => {
    settings = ULT.sanitizeSettings(r[ULT.STORAGE_KEYS.settings]);
    controller.setSettings(settings);
    overlay.applySettings(settings);
    if (settings.enabled) start();
    sendDiag(true); // popup can tell "content script active" even when disabled
  }).catch(() => start());

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'local' && changes[ULT.STORAGE_KEYS.settings]) {
      applySettings(changes[ULT.STORAGE_KEYS.settings].newValue);
    }
  });
})();
