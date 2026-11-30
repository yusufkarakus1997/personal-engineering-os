/* Background service worker: the only component that talks to the backend
 * and the only one that knows the API token.
 *
 * Content scripts connect with a Port and send
 *   {id, type:'translate', text, context, priority}
 *   {id, type:'batch', items, context, priority}
 *   {id, type:'cancel'}            -> aborts the fetch for request id
 *   {id, type:'warmup'}
 * Port disconnect (tab closed / navigated) aborts all of that tab's requests,
 * which the backend turns into a cancelled Ollama generation.
 */
importScripts('lib/defaults.js', 'lib/util.js', 'lib/source-state.js', 'lib/platforms.js');

const ULT = globalThis.ULT;
const K = ULT.STORAGE_KEYS;
const LIVE_TIMEOUT_MS = 45000;
const BATCH_TIMEOUT_MS = 180000;
const RECENT = 50;

const state = {
  token: null,
  settings: ULT.sanitizeSettings(null),
  ready: null,
  cache: new ULT.LRU(3000), // worker-level memory cache (lost when the worker sleeps)
  tabDiag: new Map(), // tabId -> {diag, at}: what the popup's debug panel shows
  ports: new Map(), // tabId -> {port, pending: Map(cid -> resolver)} for worker -> content commands
  cmdSeq: 0,
  lastWarmup: 0,
  stats: {
    requests: 0, workerCacheHits: 0, backendCacheHits: 0, modelTranslations: 0,
    errors: 0, cancelled: 0, lastError: null, lastErrorAt: null,
    latencies: [], // uncached end-to-end (content→worker→backend→worker) ms
    batches: 0, batchItems: 0,
  },
};

state.ready = chrome.storage.local.get([K.settings, K.token]).then((r) => {
  state.settings = ULT.sanitizeSettings(r[K.settings]);
  state.token = typeof r[K.token] === 'string' ? r[K.token].trim() : null;
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local') return;
  if (changes[K.token]) state.token = (changes[K.token].newValue || '').trim() || null;
  if (changes[K.settings]) {
    const prev = state.settings;
    state.settings = ULT.sanitizeSettings(changes[K.settings].newValue);
    if (prev.useGlossary !== state.settings.useGlossary || prev.mode !== state.settings.mode) state.cache.clear();
  }
});

// ------------------------------------------------------------- backend I/O
class BackendError extends Error {
  constructor(code, message, status) { super(message || code); this.code = code; this.status = status; }
}

async function api(path, { method = 'GET', body, signal, timeoutMs = 10000, as = 'json' } = {}) {
  await state.ready;
  const signals = [AbortSignal.timeout(timeoutMs)];
  if (signal) signals.push(signal);
  const headers = { Accept: 'application/json' };
  if (state.token) headers['X-ULT-Token'] = state.token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let res;
  try {
    res = await fetch(ULT.BACKEND_URL + path, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.any(signals), cache: 'no-store', credentials: 'omit',
    });
  } catch (e) {
    if (signal && signal.aborted) throw new BackendError('aborted');
    if (e && e.name === 'TimeoutError') throw new BackendError('client_timeout', 'backend did not answer in time');
    throw new BackendError('backend_unreachable', 'cannot reach the local backend');
  }
  if (res.ok && as !== 'json') {
    if (as === 'text') return res.text();
    const buf = new Uint8Array(await res.arrayBuffer());
    let bin = '';
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    return btoa(bin); // base64 for the notes page download
  }
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) {
    const code = (data && data.error && data.error.code) || `http_${res.status}`;
    throw new BackendError(code, data && data.error && data.error.message, res.status);
  }
  return data;
}

function cacheKey(text) {
  return (state.settings.useGlossary ? 'g1' : 'g0') + '\u0001' + state.settings.mode + '\u0001' + text;
}

function recordError(code) {
  state.stats.errors++;
  state.stats.lastError = code;
  state.stats.lastErrorAt = Date.now();
  setBadge(code);
}

function recordLatency(ms) {
  const l = state.stats.latencies;
  l.push(ms);
  if (l.length > RECENT) l.shift();
}

function setBadge(code) {
  const problem = ['backend_unreachable', 'unauthorized', 'ollama_unavailable', 'model_not_found'].includes(code);
  chrome.action.setBadgeText({ text: problem ? '!' : '' }).catch(() => {});
  if (problem) chrome.action.setBadgeBackgroundColor({ color: '#d93025' }).catch(() => {});
}

function clip(text) {
  return typeof text === 'string' ? text.slice(0, ULT.LIMITS.maxTextChars) : '';
}

function clipContext(ctx) {
  if (!Array.isArray(ctx)) return [];
  return ctx.filter((c) => typeof c === 'string').slice(-ULT.LIMITS.maxContextItems)
    .map((c) => c.slice(0, ULT.LIMITS.maxContextChars));
}

async function translateOne(msg, signal) {
  const text = ULT.normalizeCueText(clip(msg.text));
  state.stats.requests++;
  const key = cacheKey(text);
  const hit = state.cache.get(key);
  if (hit !== undefined) {
    state.stats.workerCacheHits++;
    return { translation: hit, cached: true, layer: 'worker', latency_ms: 0 };
  }
  const t0 = performance.now();
  const body = { text, context: clipContext(msg.context), use_glossary: state.settings.useGlossary,
    priority: msg.priority === 'prefetch' ? 'prefetch' : 'live', profile: state.settings.mode,
    following: clipContext(msg.following).slice(0, 3) };
  let data;
  try {
    data = await api('/api/translate', { method: 'POST', body, signal, timeoutMs: LIVE_TIMEOUT_MS });
  } catch (e) {
    // One quick retry for a transient network blip (e.g. backend restarting).
    if (e.code !== 'backend_unreachable' || signal.aborted) throw e;
    await new Promise((r) => setTimeout(r, 300));
    data = await api('/api/translate', { method: 'POST', body, signal, timeoutMs: LIVE_TIMEOUT_MS });
  }
  if (data.cached) state.stats.backendCacheHits++;
  else if (!data.skipped) { state.stats.modelTranslations++; recordLatency(performance.now() - t0); }
  if (!data.warnings || !data.warnings.length) state.cache.set(key, data.translation);
  setBadge(null);
  return { translation: data.translation, cached: data.cached, layer: data.cache_layer || 'model',
    latency_ms: Math.round(performance.now() - t0) };
}

async function translateBatch(msg, signal) {
  const items = Array.isArray(msg.items) ? msg.items.slice(0, ULT.LIMITS.maxBatchItems) : [];
  const results = [];
  const missing = [];
  for (const it of items) {
    if (!it || typeof it.id !== 'string') continue;
    const text = ULT.normalizeCueText(clip(it.text));
    const hit = state.cache.get(cacheKey(text));
    if (hit !== undefined) { state.stats.workerCacheHits++; results.push({ id: it.id, translation: hit, cached: true }); }
    else missing.push({ id: it.id, text });
  }
  state.stats.batches++;
  state.stats.batchItems += items.length;
  if (missing.length) {
    const data = await api('/api/translate/batch', {
      method: 'POST', signal, timeoutMs: BATCH_TIMEOUT_MS,
      body: { items: missing, context: clipContext(msg.context), use_glossary: state.settings.useGlossary,
        priority: msg.priority === 'live' ? 'live' : 'prefetch', profile: state.settings.mode },
    });
    const textById = new Map(missing.map((m) => [m.id, m.text]));
    for (const r of data.results) {
      if (r.translation != null && !r.error && textById.has(r.id)) state.cache.set(cacheKey(textById.get(r.id)), r.translation);
      if (r.cached) state.stats.backendCacheHits++;
      results.push({ id: r.id, translation: r.translation, cached: r.cached, error: r.error });
    }
    setBadge(null);
  }
  return { results };
}

function warmup() {
  const now = Date.now();
  if (now - state.lastWarmup < 5 * 60 * 1000) return;
  state.lastWarmup = now;
  api('/api/warmup', { method: 'POST', body: {}, timeoutMs: 120000 }).catch((e) => recordError(e.code));
}

// -------------------------------------------------------- content ports
chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== 'ult-content' || !port.sender || port.sender.id !== chrome.runtime.id) {
    port.disconnect();
    return;
  }
  const inflight = new Map(); // request id -> AbortController
  const tabId = port.sender.tab ? port.sender.tab.id : null;
  const entry = { port, pending: new Map() };
  if (tabId != null) state.ports.set(tabId, entry);

  port.onMessage.addListener(async (msg) => {
    if (msg && Number.isInteger(msg.cid)) { // reply to a worker -> content command
      const r = entry.pending.get(msg.cid);
      if (r) { entry.pending.delete(msg.cid); r(msg.data); }
      return;
    }
    if (!msg || typeof msg !== 'object' || !Number.isInteger(msg.id)) return;
    if (msg.type === 'cancel') {
      const ac = inflight.get(msg.id);
      if (ac) { ac.abort(); inflight.delete(msg.id); state.stats.cancelled++; }
      return;
    }
    const ac = new AbortController();
    // Translations die with the tab (stale work). Lesson data must survive it: the last
    // upload is sent on pagehide, i.e. while the port is closing (v0.5 fix).
    const durable = msg.type === 'session' || msg.type === 'activity' || msg.type === 'autoNotes';
    if (!durable) inflight.set(msg.id, ac);
    const reply = (payload) => { try { port.postMessage(Object.assign({ id: msg.id }, payload)); } catch (_) { /* tab gone */ } };
    try {
      let data;
      if (msg.type === 'translate') data = await translateOne(msg, ac.signal);
      else if (msg.type === 'batch') data = await translateBatch(msg, ac.signal);
      else if (msg.type === 'warmup') { warmup(); data = { ok: true }; }
      else if (msg.type === 'session') {
        data = await api('/api/library/session', { method: 'POST', body: msg.session, timeoutMs: 15000 });
      }
      else if (msg.type === 'activity' && ['playing', 'paused', 'ended'].includes(msg.state)) {
        data = await api('/api/activity', { method: 'POST', body: { state: msg.state }, timeoutMs: 5000 });
      }
      else if (msg.type === 'autoNotes' && msg.lesson && typeof msg.lesson === 'object') {
        if (!state.settings.autoNotes) data = { started: false, reason: 'disabled' };
        else data = await api('/api/library/notes/auto', { method: 'POST', timeoutMs: 15000, body: {
          platform: String(msg.lesson.platform || '').slice(0, 40), course_slug: String(msg.lesson.course_slug || '').slice(0, 200),
          lesson_id: String(msg.lesson.lesson_id || '').slice(0, 64) } });
      }
      else if (msg.type === 'diag') {
        if (msg.nonEnglish === true) state.nonEnglishAt = Date.now();
        if (msg.diag && typeof msg.diag === 'object' && tabId != null && JSON.stringify(msg.diag).length < 16000) {
          state.tabDiag.set(tabId, { diag: msg.diag, at: Date.now() });
        }
        data = { ok: true };
      }
      else throw new BackendError('bad_request');
      if (!ac.signal.aborted) reply({ ok: true, data });
    } catch (e) {
      const code = (e && e.code) || 'error';
      if (code !== 'aborted') recordError(code);
      if (!ac.signal.aborted) reply({ ok: false, error: code });
    } finally {
      inflight.delete(msg.id);
    }
  });

  port.onDisconnect.addListener(() => {
    for (const ac of inflight.values()) ac.abort();
    inflight.clear();
    if (tabId != null) state.tabDiag.delete(tabId);
    if (tabId != null && state.ports.get(tabId) === entry) state.ports.delete(tabId);
    if (state.asr && state.asr.tabId === tabId) asrStop();
    for (const r of entry.pending.values()) r(null);
  });
});

/** Ask the content script of a tab something (null if no answer in 3 s). */
function tabCommand(tabId, cmd, args = {}) {
  const entry = state.ports.get(tabId);
  if (!entry) return Promise.resolve(null);
  const cid = ++state.cmdSeq;
  return new Promise((resolve) => {
    const timer = setTimeout(() => { entry.pending.delete(cid); resolve(null); }, 3000);
    entry.pending.set(cid, (data) => { clearTimeout(timer); resolve(data); });
    try { entry.port.postMessage(Object.assign({ cmd, cid }, args)); } catch (_) { clearTimeout(timer); resolve(null); }
  });
}

async function addUserNote(tabId, text) {
  const t = typeof text === 'string' ? text.trim().slice(0, 2000) : '';
  if (!t) throw new BackendError('bad_request');
  const ctx = await tabCommand(tabId, 'noteContext');
  if (!ctx || !ctx.session) throw new BackendError('no_lesson');
  const { lesson } = await api('/api/library/session', { method: 'POST', body: ctx.session, timeoutMs: 15000 });
  const r = await api(`/api/library/lessons/${lesson}/user-notes`, { method: 'POST', body: { t: ctx.t, text: t } });
  return { id: r.id, lesson, t: ctx.t };
}

/** Notes page "jump to time": seek the open tab of that lesson, else open it (v0.5: any platform). */
async function seekLesson(m) {
  const t = Math.max(0, Number(m.t) || 0);
  const key = m.lessonKey ? String(m.lessonKey) : null;
  const target = String(m.urlPath || '');
  for (const [tabId, td] of state.tabDiag) {
    const d = td.diag || {};
    if ((key && d.lessonKey === key) || (target && d.urlPath === target)) {
      const ok = await tabCommand(tabId, 'seek', { t });
      if (ok) { chrome.tabs.update(tabId, { active: true }).catch(() => {}); return { tab: tabId, opened: false }; }
    }
  }
  const lesson = { platform: String(m.platform || 'udemy'), url_path: target || null, course_slug: String(m.courseSlug || '') };
  if (lesson.platform === 'udemy' && !/^\/course\/[A-Za-z0-9_.-]+\/learn\/lecture\/\d+$/.test(target)) throw new BackendError('bad_request');
  const url = ULT.Platforms.lessonUrl(lesson, t);
  if (!url || !/^https?:\/\//.test(url)) throw new BackendError('not_open'); // e.g. a local file: open it in the player again
  const tab = await chrome.tabs.create({ url });
  return { tab: tab.id, opened: true };
}

// --------------------------------------------------- v0.5 other sites
// Udemy is declared in the manifest. Other sites get the same content scripts only
// after the user grants that origin in the popup (optional host permission); the
// registration below follows the granted permissions.
const SITE_SCRIPT_ID = 'ult-sites';

function fixedOrigins() {
  const m = chrome.runtime.getManifest();
  return new Set([...(m.host_permissions || []), ...m.content_scripts.flatMap((c) => c.matches || [])]);
}

async function grantedSiteOrigins() {
  const all = await chrome.permissions.getAll();
  const fixed = fixedOrigins();
  return (all.origins || []).filter((o) => !fixed.has(o) && /^https?:\/\//.test(o));
}

async function syncSiteScripts() {
  const origins = await grantedSiteOrigins();
  const had = await chrome.scripting.getRegisteredContentScripts({ ids: [SITE_SCRIPT_ID] }).catch(() => []);
  if (had.length) await chrome.scripting.unregisterContentScripts({ ids: [SITE_SCRIPT_ID] }).catch(() => {});
  if (origins.length) {
    const cs = chrome.runtime.getManifest().content_scripts[0];
    await chrome.scripting.registerContentScripts([{ id: SITE_SCRIPT_ID, matches: origins, js: cs.js, css: cs.css,
      runAt: 'document_idle', allFrames: false, persistAcrossSessions: true }]);
  }
  return origins;
}

async function siteStatus(tabId, url) {
  const p = ULT.Platforms.detect(url || '');
  const pattern = ULT.Platforms.originPattern(url || '');
  const enabled = p && p.builtin ? true : pattern ? await chrome.permissions.contains({ origins: [pattern] }) : false;
  return { platform: p ? p.id : null, label: p ? p.label : null, builtin: !!(p && p.builtin), pattern, enabled,
    active: Number.isInteger(tabId) && state.tabDiag.has(tabId) };
}

/** Called by the popup right after the user granted the origin (inside the click). */
async function enableSite(tabId, url) {
  const st = await siteStatus(tabId, url);
  if (!st.pattern || !st.enabled) throw new BackendError('permission_denied');
  await syncSiteScripts();
  if (Number.isInteger(tabId)) { // run in the open tab right away (content.js ignores a second injection)
    const cs = chrome.runtime.getManifest().content_scripts[0];
    await chrome.scripting.insertCSS({ target: { tabId }, files: cs.css }).catch(() => {});
    await chrome.scripting.executeScript({ target: { tabId }, files: cs.js });
  }
  return siteStatus(tabId, url);
}

async function disableSite(tabId, url) {
  const pattern = ULT.Platforms.originPattern(url || '');
  if (!pattern) throw new BackendError('bad_request');
  await chrome.permissions.remove({ origins: [pattern] }).catch(() => false);
  await syncSiteScripts();
  return siteStatus(tabId, url);
}

chrome.permissions.onAdded.addListener(() => { syncSiteScripts().catch(() => {}); });
chrome.permissions.onRemoved.addListener(() => { syncSiteScripts().catch(() => {}); });
chrome.runtime.onInstalled.addListener(() => { syncSiteScripts().catch(() => {}); });

// ------------------------------------------------------------ v0.3 Whisper
// Never starts by itself: only from the popup (user gesture), for one tab.
state.asr = null; // {tabId, sessionId, model, device, startedAt, chunks, cues, lastError, silentFor, paused, waitingForCaptions}

function setRecBadge(on) {
  chrome.action.setBadgeText({ text: on ? 'REC' : '' }).catch(() => {});
  if (on) chrome.action.setBadgeBackgroundColor({ color: '#d93025' }).catch(() => {});
}

async function ensureOffscreen() {
  if (await chrome.offscreen.hasDocument()) return;
  await chrome.offscreen.createDocument({
    url: 'offscreen.html', reasons: ['USER_MEDIA'],
    justification: 'Kullanıcının seçtiği sekmenin sesini yerel Whisper ile yazıya dökmek (mikrofon kullanılmaz).',
  });
}

const SPEECH_RATIO = 0.2; // share of 30 ms frames above the noise floor (offscreen.js)
const HELD_CUE_MS = 8000; // SOURCE_UNCERTAIN: transcribed cues kept this long in case Whisper takes over

/** Real (non-Whisper) caption status of a tab, from the content script's diagnostics. */
function nativeCaptionStatus(tabId) {
  const td = state.tabDiag.get(tabId);
  const d = td && td.diag;
  if (!d) return { shown: false, ageMs: Infinity };
  const fresh = Date.now() - td.at < 10000;
  return { shown: fresh && !!d.realCaptionShown,
    ageMs: d.realCaptionAgeMs == null ? Infinity : d.realCaptionAgeMs + (Date.now() - td.at) };
}

async function asrStart(tabId, opts = {}) {
  if (!Number.isInteger(tabId)) throw new BackendError('bad_request');
  if (state.asr) await asrStop();
  const session = await api('/api/asr/sessions', { method: 'POST', timeoutMs: 120000,
    body: { model: opts.model === 'small.en' ? 'small.en' : 'base.en', device: ['cpu', 'cuda', 'auto'].includes(opts.device) ? opts.device : 'auto',
      latency: opts.latency === 'low' ? 'low' : 'balanced' } });
  await ensureOffscreen();
  const msg = { target: 'offscreen', type: 'asr-start', chunkMs: 2000 };
  if (ULT.TEST_AUDIO && opts.testUrl) msg.testUrl = opts.testUrl; // test builds only
  else msg.streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
  state.asr = { tabId, sessionId: session.session_id, model: session.model, device: session.device,
    admission: session.admission, startedAt: Date.now(), chunks: 0, cues: 0, lastError: null, silentFor: 0,
    waitingForCaptions: false, lastLatencyMs: null, firstCueMs: null,
    sm: new ULT.SourceStateMachine(), sourceState: null, held: [], sent: 0, processingMs: null };
  const r = await chrome.runtime.sendMessage(msg);
  if (!r || !r.ok) { const err = (r && r.error) || 'capture_failed'; await asrStop(); throw new BackendError('capture_failed', err); }
  setRecBadge(true);
  tabCommand(tabId, 'asrState', { active: true, model: session.model, device: session.device });
  return asrStatus();
}

async function asrStop() {
  const a = state.asr;
  state.asr = null;
  setRecBadge(false);
  try { await chrome.runtime.sendMessage({ target: 'offscreen', type: 'asr-stop' }); } catch (_) { /* no document */ }
  try { if (await chrome.offscreen.hasDocument()) await chrome.offscreen.closeDocument(); } catch (_) { /* gone */ }
  if (a) {
    api(`/api/asr/sessions/${a.sessionId}`, { method: 'DELETE' }).catch(() => {});
    tabCommand(a.tabId, 'asrState', { active: false });
  }
  return { stopped: !!a };
}

function asrStatus() {
  const a = state.asr;
  if (!a) return { active: false };
  return { active: true, tabId: a.tabId, model: a.model, device: a.device, admission: a.admission,
    seconds: Math.round((Date.now() - a.startedAt) / 1000), chunks: a.chunks, cues: a.cues,
    lastLatencyMs: a.lastLatencyMs, firstCueMs: a.firstCueMs, lastError: a.lastError,
    silentFor: a.silentFor, waitingForCaptions: a.waitingForCaptions, sourceState: a.sourceState,
    owner: a.sm.owner, sentChunks: a.sent, ownerSwitches: a.sm.ownerSwitches, recentCues: a.recent || [],
    transitions: a.sm.transitions.slice(-8).map((x) => [x.from, x.to]) };
}

async function asrChunk(msg) {
  const a = state.asr;
  if (!a) return;
  a.chunks++;
  a.silentFor = msg.rms < 0.0005 ? a.silentFor + 2 : 0; // ~2 s per chunk
  const clock = await tabCommand(a.tabId, 'mediaClock');
  if (!clock) { a.lastError = 'no_video'; return; }
  const native = nativeCaptionStatus(a.tabId);
  const now = Date.now();
  const speech = typeof msg.speechRatio === 'number' ? msg.speechRatio >= SPEECH_RATIO : msg.rms >= 0.01;
  // Adaptive source state machine (lib/source-state.js): real captions win, a normal
  // pause in speaking is not a caption loss, hysteresis prevents flapping.
  const dec = a.sm.update({ now, consent: true, chunkMs: msg.ms || 2000, speech, paused: !!clock.paused,
    seeking: !!clock.seeking, mediaT: clock.t, rate: clock.rate, nativeShown: native.shown, nativeAgeMs: native.ageMs });
  if (dec.state !== a.sourceState) scheduleAsrState(a, dec.state);
  a.sourceState = dec.state;
  a.waitingForCaptions = dec.state === 'NATIVE_ACTIVE';
  if (dec.dropHeld) a.held = [];
  if (dec.flushHeld && a.held.length) {
    const keep = a.held.filter((c) => c.end >= clock.t - 6); // only what is still relevant
    a.held = [];
    if (keep.length) forwardCues(a, keep);
  }
  if (!dec.processAudio) return;
  const lag = Math.max(0, (msg.captureEnd - clock.at) / 1000);
  const mediaEnd = clock.paused ? clock.t : clock.t + lag * clock.rate;
  const t0 = Date.now();
  try {
    a.sent++;
    const r = await api(`/api/asr/sessions/${a.sessionId}/chunk`, { method: 'POST', timeoutMs: 120000,
      body: { seq: msg.seq, pcm16_b64: msg.pcm16_b64, media_time_end: Math.max(0, mediaEnd),
        playback_rate: clock.rate, paused: !!clock.paused } });
    a.lastError = null;
    a.processingMs = r.processing_ms;
    a.sm.report({ ok: true, lagMs: Date.now() - msg.captureEnd, chunkMs: msg.ms || 2000, now: Date.now() });
    if (r.cues && r.cues.length) {
      a.lastLatencyMs = Date.now() - t0;
      if (dec.emitWhisper && a.sm.owner === 'whisper') forwardCues(a, r.cues);
      else a.held = a.held.concat(r.cues).filter((c) => c.end >= clock.t - HELD_CUE_MS / 1000);
    }
  } catch (e) {
    a.lastError = e.code || 'error';
    a.sm.report({ ok: false, now: Date.now() });
  }
}

function forwardCues(a, cues) {
  a.cues += cues.length;
  a.recent = (a.recent || []).concat(cues.map((c) => ({ start: c.start, end: c.end, text: String(c.text).slice(0, 200) }))).slice(-30);
  if (a.firstCueMs == null) a.firstCueMs = Date.now() - a.startedAt;
  tabCommand(a.tabId, 'asrCues', { cues });
}

function scheduleAsrState(a, sourceState) {
  tabCommand(a.tabId, 'asrState', { active: true, model: a.model, device: a.device, sourceState });
}

// Library calls for the notes page (extension page only, see onMessage guard).
const LIBRARY = {
  lessons: () => api('/api/library/lessons'),
  lesson: (m) => api(`/api/library/lessons/${Number(m.lessonId)}`),
  deleteLesson: (m) => api(`/api/library/lessons/${Number(m.lessonId)}`, { method: 'DELETE' }),
  generate: (m) => api(`/api/library/lessons/${Number(m.lessonId)}/notes`, { method: 'POST', body: { regenerate: !!m.regenerate } }),
  cancelNotes: (m) => api(`/api/library/notes/${Number(m.notesId)}`, { method: 'DELETE' }),
  // v0.6 knowledge base
  search: (m) => api(`/api/knowledge/search?q=${encodeURIComponent(String(m.q || '').slice(0, 300))}&limit=10`),
  ask: (m) => api('/api/knowledge/ask', { method: 'POST', timeoutMs: 180000,
    body: { question: String(m.question || '').slice(0, 500), include_general: !!m.includeGeneral } }),
  documents: () => api('/api/knowledge/documents'),
  addDocument: (m) => api('/api/knowledge/documents', { method: 'POST', timeoutMs: 120000, body: {
    title: String(m.title || 'belge').slice(0, 200), kind: ['markdown', 'text', 'code', 'pdf'].includes(m.kind) ? m.kind : 'text',
    text: m.kind === 'pdf' ? null : String(m.text || ''), pdf_b64: m.kind === 'pdf' ? String(m.pdfB64 || '') : null } }),
  deleteDocument: (m) => api(`/api/knowledge/documents/${Number(m.docId)}`, { method: 'DELETE' }),
  // v0.7 study
  makeCards: (m) => api(`/api/study/lessons/${Number(m.lessonId)}/cards`, { method: 'POST', body: {} }),
  dueCards: (m) => api(`/api/study/due?limit=20${m.lessonId ? `&lesson_id=${Number(m.lessonId)}` : ''}`),
  review: (m) => api(`/api/study/cards/${Number(m.cardId)}/review`, { method: 'POST', body: { rating: Number(m.rating) } }),
  makeQuiz: (m) => api(`/api/study/lessons/${Number(m.lessonId)}/quiz`, { method: 'POST', body: {}, timeoutMs: 200000 }),
  answer: (m) => api(`/api/study/quizzes/${Number(m.quizId)}/answers`, { method: 'POST', body: Object.assign({ item: Number(m.item) },
    m.choice != null ? { choice: Number(m.choice) } : {}, m.selfCorrect != null ? { self_correct: !!m.selfCorrect } : {}) }),
  selfAssess: (m) => api(`/api/study/lessons/${Number(m.lessonId)}/self`, { method: 'POST', body: { rating: Number(m.rating) } }),
  studyStatus: (m) => api(`/api/study/lessons/${Number(m.lessonId)}/status`),
  notesStatus: (m) => api(`/api/library/notes/${Number(m.notesId)}`),
  exportMd: (m) => api(`/api/library/lessons/${Number(m.lessonId)}/export.md`, { as: 'text' }),
  exportPdf: (m) => api(`/api/library/lessons/${Number(m.lessonId)}/export.pdf`, { as: 'base64', timeoutMs: 90000 }),
  addNote: (m) => api(`/api/library/lessons/${Number(m.lessonId)}/user-notes`, { method: 'POST', body: { t: Number(m.t), text: String(m.text || '').slice(0, 2000) } }),
  deleteNote: (m) => api(`/api/library/user-notes/${Number(m.noteId)}`, { method: 'DELETE' }),
};

// --------------------------------------------------------------- popup
function pct(values, q) {
  if (!values.length) return null;
  const s = [...values].sort((a, b) => a - b);
  return Math.round(s[Math.min(s.length - 1, Math.round(q * (s.length - 1)))]);
}

async function testTranslate(text) {
  const t = ULT.normalizeCueText(typeof text === 'string' ? text : '').slice(0, 300);
  if (!t) throw new BackendError('bad_request');
  const t0 = performance.now();
  const data = await api('/api/translate', { method: 'POST', timeoutMs: LIVE_TIMEOUT_MS,
    body: { text: t, priority: 'live', use_glossary: state.settings.useGlossary, profile: state.settings.mode } });
  return { source: data.source, translation: data.translation, cached: data.cached, modelMs: data.model_ms,
    latencyMs: Math.round(performance.now() - t0), terms: data.glossary_terms, warnings: data.warnings };
}

async function getStatus(tabId) {
  const td = Number.isInteger(tabId) ? state.tabDiag.get(tabId) : null;
  const out = { backend: { ok: false }, token: !!state.token, worker: null, status: null,
    tab: td ? { diag: td.diag, ageMs: Date.now() - td.at } : null,
    asr: asrStatus(),
    nonEnglishRecently: !!state.nonEnglishAt && Date.now() - state.nonEnglishAt < 120000 };
  const s = state.stats;
  out.worker = {
    requests: s.requests, workerCacheHits: s.workerCacheHits, backendCacheHits: s.backendCacheHits,
    modelTranslations: s.modelTranslations, errors: s.errors, cancelled: s.cancelled,
    lastError: s.lastError, lastErrorAt: s.lastErrorAt,
    p50: pct(s.latencies, 0.5), p95: pct(s.latencies, 0.95),
    last: s.latencies.length ? Math.round(s.latencies[s.latencies.length - 1]) : null,
    hitRate: s.requests ? (s.workerCacheHits + s.backendCacheHits) / s.requests : null,
  };
  try {
    await api('/health', { timeoutMs: 3000 });
    out.backend.ok = true;
  } catch (e) {
    out.backend.error = e.code;
    setBadge(e.code);
    return out;
  }
  try {
    out.status = await api('/api/status', { timeoutMs: 8000 });
    setBadge(out.status.ollama && out.status.ollama.reachable ? null : 'ollama_unavailable');
  } catch (e) {
    out.backend.error = e.code;
    setBadge(e.code);
  }
  return out;
}

// Offscreen audio chunks (our own offscreen document only).
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || msg.type !== 'asr-chunk' || sender.id !== chrome.runtime.id) return false;
  if (!sender.url || !sender.url.startsWith(chrome.runtime.getURL('offscreen.html'))) return false;
  asrChunk(msg);
  return false;
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && (msg.type === 'asr-chunk' || msg.target === 'offscreen')) return false;
  // Only our own extension pages (popup) may use this channel. Content
  // scripts share our extension id but run on https://*.udemy.com origins.
  const ownOrigin = `chrome-extension://${chrome.runtime.id}`;
  if (!sender || sender.id !== chrome.runtime.id || sender.origin !== ownOrigin) return false;
  (async () => {
    switch (msg && msg.type) {
      case 'getStatus': return getStatus(msg.tabId);
      case 'testTranslate': return testTranslate(msg.text);
      case 'asrStart': return asrStart(msg.tabId, { model: msg.model, device: msg.device, latency: msg.latency, testUrl: msg.testUrl });
      case 'asrStop': return asrStop();
      case 'asrStatus': return asrStatus();
      case 'addUserNote': return addUserNote(msg.tabId, msg.text);
      case 'seekLesson': return seekLesson(msg);
      case 'siteStatus': return siteStatus(msg.tabId, msg.url);
      case 'openStudio': {
        const r = await api('/api/studio/code', { method: 'POST', body: {} });
        const url = `${ULT.BACKEND_URL}${r.path}?code=${encodeURIComponent(r.code)}`;
        const tab = await chrome.tabs.create({ url });
        return { opened: true, tab: tab.id };
      }
      case 'enableSite': return enableSite(msg.tabId, msg.url);
      case 'disableSite': return disableSite(msg.tabId, msg.url);
      case 'library': {
        const fn = LIBRARY[msg.op];
        if (!fn) throw new BackendError('bad_request');
        return fn(msg);
      }
      case 'clearCache': {
        state.cache.clear();
        const r = await api('/api/cache', { method: 'DELETE' });
        return { ok: true, removed: r.removed_entries };
      }
      case 'warmup': {
        state.lastWarmup = Date.now();
        return api('/api/warmup', { method: 'POST', body: {}, timeoutMs: 120000 });
      }
      default: throw new BackendError('bad_request');
    }
  })().then(
    (data) => sendResponse({ ok: true, data }),
    (e) => sendResponse({ ok: false, error: (e && e.code) || 'error' })
  );
  return true; // async response
});
