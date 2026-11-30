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
importScripts('lib/defaults.js', 'lib/util.js');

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
    inflight.set(msg.id, ac);
    const reply = (payload) => { try { port.postMessage(Object.assign({ id: msg.id }, payload)); } catch (_) { /* tab gone */ } };
    try {
      let data;
      if (msg.type === 'translate') data = await translateOne(msg, ac.signal);
      else if (msg.type === 'batch') data = await translateBatch(msg, ac.signal);
      else if (msg.type === 'warmup') { warmup(); data = { ok: true }; }
      else if (msg.type === 'session') {
        data = await api('/api/library/session', { method: 'POST', body: msg.session, timeoutMs: 15000 });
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

async function seekLesson(urlPath, t) {
  const target = String(urlPath || '');
  for (const [tabId, td] of state.tabDiag) {
    if (td.diag && td.diag.urlPath === target) {
      const ok = await tabCommand(tabId, 'seek', { t });
      if (ok) { chrome.tabs.update(tabId, { active: true }).catch(() => {}); return { tab: tabId, opened: false }; }
    }
  }
  if (!/^\/course\/[A-Za-z0-9_.-]+\/learn\/lecture\/\d+$/.test(target)) throw new BackendError('bad_request');
  const tab = await chrome.tabs.create({ url: `https://www.udemy.com${target}?start=${Math.floor(Number(t) || 0)}` });
  return { tab: tab.id, opened: true };
}

// Library calls for the notes page (extension page only, see onMessage guard).
const LIBRARY = {
  lessons: () => api('/api/library/lessons'),
  lesson: (m) => api(`/api/library/lessons/${Number(m.lessonId)}`),
  deleteLesson: (m) => api(`/api/library/lessons/${Number(m.lessonId)}`, { method: 'DELETE' }),
  generate: (m) => api(`/api/library/lessons/${Number(m.lessonId)}/notes`, { method: 'POST', body: {} }),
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

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  // Only our own extension pages (popup) may use this channel. Content
  // scripts share our extension id but run on https://*.udemy.com origins.
  const ownOrigin = `chrome-extension://${chrome.runtime.id}`;
  if (!sender || sender.id !== chrome.runtime.id || sender.origin !== ownOrigin) return false;
  (async () => {
    switch (msg && msg.type) {
      case 'getStatus': return getStatus(msg.tabId);
      case 'testTranslate': return testTranslate(msg.text);
      case 'addUserNote': return addUserNote(msg.tabId, msg.text);
      case 'seekLesson': return seekLesson(msg.urlPath, msg.t);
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
