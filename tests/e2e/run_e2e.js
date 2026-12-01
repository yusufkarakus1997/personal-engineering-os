#!/usr/bin/env node
/* Browser end-to-end tests.
 *
 *   real Google Chrome (headless) + the unpacked extension
 *   + real FastAPI backend (separate port, temp DB/token)
 *   + fake Ollama (deterministic "[TR] <text>", adjustable delay)   [default]
 *     or the real local Ollama/qwen3:8b                               [--real-model]
 *   + a LOCAL MOCK lecture page imitating Udemy's player DOM.
 *
 * This is NOT a test against udemy.com. Results are written to
 * tests/e2e/results/e2e_<timestamp>.json.
 *
 * Usage: node tests/e2e/run_e2e.js [--real-model] [--headful] [--only=name,name]
 */
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const { spawn } = require('child_process');
const puppeteer = require('puppeteer-core');

const ROOT = path.resolve(__dirname, '../..');
const SITE = path.join(__dirname, 'mock_site');
const PORTS = { site: 17842, backend: 17843, ollama: 17844 };
const REAL = process.argv.includes('--real-model');
const HEADFUL = process.argv.includes('--headful');
const ONLY = (process.argv.find((a) => a.startsWith('--only=')) || '').slice(7).split(',').filter(Boolean);
const CHROME = process.env.ULT_CHROME || '/usr/bin/google-chrome';
const EXT_ID = 'ihpcmmiloihbbhbkokieeilgidibnmfh';

require(path.join(ROOT, 'extension/lib/defaults.js'));
require(path.join(ROOT, 'extension/lib/util.js'));
require(path.join(ROOT, 'extension/lib/sentence.js'));
const norm = globalThis.ULT.normalizeCueText;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log('[e2e]', ...a);

// ------------------------------------------------------------ processes
const children = [];
function startProcess(cmd, args, env, name) {
  const p = spawn(cmd, args, { env: Object.assign({}, process.env, env), stdio: ['ignore', 'pipe', 'pipe'] });
  p.stdout.on('data', (d) => process.env.E2E_VERBOSE && process.stdout.write(`[${name}] ${d}`));
  p.stderr.on('data', (d) => process.env.E2E_VERBOSE && process.stderr.write(`[${name}] ${d}`));
  children.push(p);
  return p;
}

async function waitHttp(url, timeoutMs = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try { const r = await fetch(url); if (r.ok) return; } catch (_) { /* not up yet */ }
    await sleep(150);
  }
  throw new Error(`timeout waiting for ${url}`);
}

function staticServer() {
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.webm': 'video/webm', '.vtt': 'text/vtt', '.wav': 'audio/wav' };
  const srv = http.createServer((req, res) => {
    let p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    if (p.startsWith('/course/') || p === '/') p = '/lecture.html';
    // v0.3: speech excerpts cut from tests/audio/fixtures at run time (temp dir,
    // CORS so the offscreen <audio> test stand-in can be analysed).
    const base = p.startsWith('/fixture-audio/') && ctx.audioDir ? ctx.audioDir : SITE;
    if (base !== SITE) p = p.slice('/fixture-audio'.length);
    const file = path.join(base, path.normalize(p));
    if (!file.startsWith(base) || !fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
    if (base !== SITE) res.setHeader('Access-Control-Allow-Origin', '*');
    const size = fs.statSync(file).size;
    const type = types[path.extname(file)] || 'application/octet-stream';
    const range = req.headers.range && /bytes=(\d*)-(\d*)/.exec(req.headers.range);
    if (range) {
      const start = range[1] ? Number(range[1]) : 0;
      const end = range[2] ? Number(range[2]) : size - 1;
      res.writeHead(206, { 'Content-Type': type, 'Content-Range': `bytes ${start}-${end}/${size}`,
        'Accept-Ranges': 'bytes', 'Content-Length': end - start + 1 });
      fs.createReadStream(file, { start, end }).pipe(res);
    } else {
      res.writeHead(200, { 'Content-Type': type, 'Content-Length': size, 'Accept-Ranges': 'bytes' });
      fs.createReadStream(file).pipe(res);
    }
  });
  return new Promise((r) => srv.listen(PORTS.site, '127.0.0.1', () => r(srv)));
}

async function fakeControl(body) {
  if (REAL) return;
  await fetch(`http://127.0.0.1:${PORTS.ollama}/__control`, { method: 'POST', body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json' } });
}

// ------------------------------------------------------------- harness
const ctx = { tmp: null, token: null, backend: null, browser: null, worker: null, page: null, audioDir: null };

function startBackend() {
  ctx.backend = startProcess(path.join(ROOT, '.venv/bin/python'), ['-m', 'backend.main'], {
    PYTHONPATH: '', ULT_PORT: String(PORTS.backend),
    ULT_OLLAMA_URL: REAL ? 'http://127.0.0.1:11434' : `http://127.0.0.1:${PORTS.ollama}`,
    ULT_DB_PATH: path.join(ctx.tmp, 'cache.sqlite3'), ULT_TOKEN_PATH: path.join(ctx.tmp, 'api_token'),
    ULT_LIBRARY_PATH: path.join(ctx.tmp, 'library.sqlite3'),
    ULT_NOTES_IDLE_S: '2', // tests do not wait 20 s for "live idle"
    ULT_LOG_LEVEL: 'WARNING',
  }, 'backend');
  ctx.backend.cwdNote = ROOT;
  return waitHttp(`http://127.0.0.1:${PORTS.backend}/health`);
}

async function stopBackend() {
  if (!ctx.backend) return;
  const p = ctx.backend;
  ctx.backend = null;
  p.kill('SIGTERM');
  await new Promise((r) => p.once('exit', r));
}

async function backendApi(p) {
  const r = await fetch(`http://127.0.0.1:${PORTS.backend}${p}`, { headers: { 'X-ULT-Token': ctx.token } });
  return r.json();
}

async function backendPost(p, body, method = 'POST') {
  const r = await fetch(`http://127.0.0.1:${PORTS.backend}${p}`, { method, headers: { 'X-ULT-Token': ctx.token, 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await r.json();
  if (!r.ok) throw new Error(`${p} -> HTTP ${r.status}: ${JSON.stringify(data).slice(0, 200)}`);
  return data;
}

function prepareExtension() {
  const dst = path.join(ctx.tmp, 'extension');
  fs.cpSync(path.join(ROOT, 'extension'), dst, { recursive: true });
  const mf = JSON.parse(fs.readFileSync(path.join(dst, 'manifest.json'), 'utf8'));
  mf.host_permissions = [`http://127.0.0.1:${PORTS.backend}/*`];
  mf.content_scripts[0].matches.push(`http://127.0.0.1:${PORTS.site}/*`);
  fs.writeFileSync(path.join(dst, 'manifest.json'), JSON.stringify(mf, null, 2));
  // v0.3 (TEST COPY ONLY): an <audio> element stands in for chrome.tabCapture,
  // and 'offscreen' is granted at install because headless tests cannot click
  // Chrome's permission prompt. The shipped manifest keeps both optional
  // (checked by whisper_consent_and_optional_permissions).
  mf.permissions = [...new Set([...(mf.permissions || []), 'offscreen'])];
  fs.writeFileSync(path.join(dst, 'manifest.json'), JSON.stringify(mf, null, 2));
  const d = path.join(dst, 'lib/defaults.js');
  fs.writeFileSync(d, fs.readFileSync(d, 'utf8').replace('http://127.0.0.1:17841', `http://127.0.0.1:${PORTS.backend}`)
    .replace('ULT.TEST_AUDIO = false;', 'ULT.TEST_AUDIO = true;'));
  return dst;
}

async function setSettings(patch) {
  await ctx.worker.evaluate(async (p) => {
    const cur = (await chrome.storage.local.get('settings')).settings || {};
    await chrome.storage.local.set({ settings: Object.assign({}, cur, p) });
  }, patch);
  await sleep(150);
}

async function resetSettings(extra = {}) {
  expectedProfile = extra.mode || 'balanced';
  // v2.0.1: autoNotes OFF unless a scenario turns it on. With it on, every scenario that leaves lecture 1001
  // queued a background notes job that later scenarios preempted for minutes; notes_generation_and_jump_to_time
  // then joined that leftover job and its run time depended on the suite's history (21-61 s measured).
  await ctx.worker.evaluate(async (p) => chrome.storage.local.set({ settings: p }),
    Object.assign({}, globalThis.ULT.DEFAULT_SETTINGS, { autoNotes: false }, extra));
  await sleep(150);
}

async function fakeState() {
  if (REAL) return null;
  return (await fetch(`http://127.0.0.1:${PORTS.ollama}/__state`)).json();
}

/** Texts the (fake) model translated more than once, and anything that looks
 * like our own Turkish output being fed back as a source (feedback loop). */
async function duplicateAndFeedbackCheck() {
  const st = await fakeState();
  if (!st) return { skipped: true };
  const dup = Object.entries(st.texts).filter(([, n]) => n > 1);
  const feedback = Object.keys(st.texts).filter((t) => t.includes('[TR]'));
  return { modelCalls: Object.values(st.texts).reduce((a, b) => a + b, 0), distinct: Object.keys(st.texts).length,
    duplicates: dup, feedback };
}

async function overlayAlignment() {
  return ctx.page.evaluate(() => {
    const root = document.getElementById('ult-overlay-root');
    const v = window.__mockPlayer.video.getBoundingClientRect();
    const r = root.getBoundingClientRect();
    return Math.round(Math.abs(v.left - r.left) + Math.abs(v.top - r.top) + Math.abs(v.width - r.width) + Math.abs(v.height - r.height));
  });
}

async function clearAllCaches() {
  await fetch(`http://127.0.0.1:${PORTS.backend}/api/cache`, { method: 'DELETE', headers: { 'X-ULT-Token': ctx.token } });
  await ctx.worker.evaluate(() => state.cache.clear()); // worker-level LRU in background.js
  expectedCache.clear();
  await fakeControl({ reset_counts: true });
}

async function openLecture(id = 1001, query = '') {
  const page = ctx.page;
  // Unload the previous lecture first and let its in-flight requests be
  // cancelled, so they cannot leak into this scenario's counters.
  await page.goto('about:blank');
  await sleep(300);
  await page.goto(`http://127.0.0.1:${PORTS.site}/course/mock-course/learn/lecture/${id}${query}`, { waitUntil: 'load' });
  await page.waitForFunction(() => window.__mockPlayer && window.__mockPlayer.video.readyState >= 2, { timeout: 15000 });
  await page.waitForSelector('#ult-overlay-root', { timeout: 10000 });
}

async function seek(t) {
  await ctx.page.evaluate((x) => { window.__mockPlayer.video.currentTime = x; }, t);
}

async function play() { await ctx.page.evaluate(() => window.__mockPlayer.video.play()); }
async function pause() { await ctx.page.evaluate(() => window.__mockPlayer.video.pause()); }

/** Record native caption + overlay state on every animation frame. */
async function sample(ms) {
  return ctx.page.evaluate((duration) => new Promise((resolve) => {
    const out = [];
    const t0 = performance.now();
    const read = () => {
      const mp = window.__mockPlayer;
      const v = mp.video;
      let native = '';
      if (mp.mode === 'dom') native = mp.shownText || '';
      else if (v.textTracks.length && v.textTracks[0].activeCues) {
        native = Array.from(v.textTracks[0].activeCues, (c) => c.text).join(' ');
      }
      const root = document.getElementById('ult-overlay-root');
      const en = root && root.querySelector('.ult-en');
      const tr = root && root.querySelector('.ult-tr');
      out.push({
        strategy: root ? root.dataset.strategy || '' : '',
        t: performance.now() - t0, ct: v.currentTime, native,
        en: en && !en.hidden ? en.textContent : '', tr: tr && !tr.hidden ? tr.textContent : '',
        state: root ? root.dataset.state : null, seeking: v.seeking,
      });
      if (performance.now() - t0 < duration) requestAnimationFrame(read);
      else resolve(out);
    };
    requestAnimationFrame(read);
  }), ms);
}

/** Expected translation for a text = what the backend returns for it (a cache
 * hit for everything the extension already displayed). Works for both the
 * fake and the real model. */
const expectedCache = new Map();
let expectedProfile = 'balanced'; // must match the extension's mode for real-model runs
async function expectedFor(text) {
  if (!text || !globalThis.ULT.hasLetters(text)) return text;
  const k = expectedProfile + '\u0001' + text;
  if (expectedCache.has(k)) return expectedCache.get(k);
  const r = await fetch(`http://127.0.0.1:${PORTS.backend}/api/translate`, {
    method: 'POST', headers: { 'X-ULT-Token': ctx.token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, priority: 'live', profile: expectedProfile }) });
  const d = await r.json();
  if (!r.ok) throw new Error(`expectedFor failed: ${JSON.stringify(d)}`);
  expectedCache.set(k, d.translation);
  return d.translation;
}

/** Wrong = a translation is shown that does not belong to the caption on screen. */
async function analyse(samples, { mode = 'dual', unitOf = null } = {}) {
  const texts = new Set();
  for (const s of samples) {
    const n = norm(s.native);
    if (n) { texts.add(n); if (unitOf) texts.add(unitOf(n)); }
  }
  const exp = new Map();
  for (const t of texts) exp.set(t, await expectedFor(t));
  const okFor = (n) => {
    const set = new Set([exp.get(n)]);
    if (unitOf) set.add(exp.get(unitOf(n))); // merged sentence or the cue's own translation
    return set;
  };
  let wrongTr = 0;
  let wrongEn = 0;
  const wrongExamples = [];
  const changes = [];
  let prev = null;
  for (const s of samples) {
    const n = norm(s.native);
    if (n !== prev) { changes.push({ t: s.t, text: n }); prev = n; }
    if (s.tr && s.tr !== '…') {
      if (!n || !okFor(n).has(s.tr)) {
        wrongTr++;
        if (wrongExamples.length < 5) wrongExamples.push({ ct: s.ct, native: n, tr: s.tr });
      }
    }
    if (mode !== 'tr' && s.en && s.en !== n) wrongEn++;
  }
  const lat = [];
  let missed = 0;
  for (let i = 0; i < changes.length; i++) {
    const c = changes[i];
    if (!c.text || !globalThis.ULT.hasLetters(c.text)) continue;
    const end = i + 1 < changes.length ? changes[i + 1].t : Infinity;
    const ok = okFor(c.text);
    const hit = samples.find((s) => s.t >= c.t && s.t < end && ok.has(s.tr));
    if (hit) lat.push(hit.t - c.t);
    else if (end !== Infinity) missed++;
  }
  lat.sort((a, b) => a - b);
  const q = (p) => (lat.length ? Math.round(lat[Math.min(lat.length - 1, Math.floor(p * lat.length))]) : null);
  return { frames: samples.length, cues: changes.filter((c) => c.text).length, wrongTr, wrongEn, wrongExamples,
    translatedCues: lat.length, missedCues: missed, latencyP50: q(0.5), latencyP95: q(0.95),
    latencyMax: lat.length ? Math.round(lat[lat.length - 1]) : null };
}

// ------------------------------------------------------------- scenarios
const results = [];
async function scenario(name, fn) {
  if (ONLY.length && !ONLY.includes(name)) return;
  const t0 = Date.now();
  const rec = { name, ok: false };
  try {
    const details = await fn();
    rec.ok = true;
    rec.details = details;
    if (details && details.skipped) rec.skipped = details.skipped;
  } catch (e) {
    rec.error = e.message;
    rec.details = e.details;
  } finally {
    // Isolation: close stray tabs (e.g. a popup left by a failed step) and
    // bring the lecture tab to the front so later scenarios are unaffected.
    for (const pg of await ctx.browser.pages()) if (pg !== ctx.page) await pg.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
  rec.ms = Date.now() - t0;
  results.push(rec);
  const tag = rec.skipped ? 'SKIP' : rec.ok ? 'PASS' : 'FAIL';
  log(`${tag} ${name} (${rec.ms} ms)${rec.error ? ' — ' + rec.error : ''}${rec.skipped ? ' — ' + rec.skipped : ''}`);
}

function expect(cond, msg, details) {
  if (!cond) { const e = new Error(msg); e.details = details; throw e; }
}

const S = {};

S.dual_mode_sync = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 150, mode: 'ok' });
  await openLecture(1001);
  await play();
  const a = await analyse(await sample(REAL ? 16000 : 12000));
  expect(a.wrongTr === 0, 'wrong/stale translation shown', a);
  expect(a.wrongEn === 0, 'English line out of sync', a);
  expect(a.translatedCues >= 3, 'too few cues translated', a);
  const source = await ctx.page.$eval('#ult-overlay-root', (r) => [r.dataset.source, r.dataset.selector]);
  const hidden = await ctx.page.evaluate(() => document.documentElement.classList.contains('ult-hide-native'));
  expect(source[0] === 'dom', 'DOM adapter should be active', { source });
  expect(hidden, 'native captions should be hidden once ours work');
  return Object.assign(a, { adapter: source[0], selector: source[1], nativeHidden: hidden });
};

S.display_modes = async () => {
  await openLecture(1001);
  await seek(0.6);
  await play();
  await sleep(1500);
  const out = {};
  for (const mode of ['tr', 'en', 'dual']) {
    await setSettings({ displayMode: mode });
    await sleep(600);
    const s = (await sample(800)).filter((x) => x.native);
    const last = s[s.length - 1];
    out[mode] = { en: last.en, tr: last.tr };
    const want = await expectedFor(norm(last.native));
    if (mode === 'tr') expect(!last.en && last.tr === want, 'TR-only shows only Turkish', out);
    if (mode === 'en') expect(last.en && !last.tr, 'EN-only shows only English', out);
    if (mode === 'dual') expect(last.en && last.tr === want, 'dual shows both', out);
  }
  return out;
};

S.seek_stress_no_stale = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 900, mode: 'ok' });
  await openLecture(1001);
  await clearAllCaches(); // every caption must go through the (slow) model
  await play();
  const all = [];
  const targets = [20, 3, 40, 12, 33, 6, 26, 15, 1, 45];
  const recorder = sample(targets.length * 700 + 2500);
  for (const t of targets) { await sleep(700); await seek(t); }
  all.push(...(await recorder));
  await fakeControl({ delay_ms: 150 });
  const a = await analyse(all);
  expect(a.wrongTr === 0, 'stale translation shown during seeks', a);
  return Object.assign(a, { seeks: targets.length, modelDelayMs: 900 });
};

S.slow_model_no_stale = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 3500, mode: 'ok' }); // slower than a caption lasts
  await openLecture(1001);
  await clearAllCaches();
  await seek(0.4);
  await play();
  const samples = await sample(12000);
  await fakeControl({ delay_ms: 150 }); // analyse() looks up expected translations
  const a = await analyse(samples);
  expect(a.wrongTr === 0, 'late translation shown under the wrong caption', a);
  return Object.assign(a, { modelDelayMs: 3500 });
};

S.playback_rate_2x = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 150 });
  await openLecture(1001);
  await ctx.page.evaluate(() => { window.__mockPlayer.video.playbackRate = 2; });
  await play();
  const a = await analyse(await sample(9000));
  expect(a.wrongTr === 0 && a.wrongEn === 0, 'out of sync at 2x', a);
  return a;
};

S.pause_play = async () => {
  await openLecture(1001);
  await seek(5.5);
  await play();
  await sleep(1200);
  await pause();
  const a = await analyse(await sample(1500));
  const last = (await sample(100)).pop();
  expect(a.wrongTr === 0, 'wrong translation while paused', a);
  expect(last.tr && last.tr === (await expectedFor(norm(last.native))), 'translation stays while paused', last);
  await play();
  const b = await analyse(await sample(3000));
  expect(b.wrongTr === 0, 'wrong translation after resume', b);
  return { paused: a, resumed: b };
};

S.lesson_change_spa = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 1200 }); // responses for lecture 1 still in flight when we switch
  await openLecture(1001);
  await play();
  await sleep(2600);
  const lecture1 = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.map((c) => c[2]));
  await ctx.page.click('#nav-2002');
  await ctx.page.waitForFunction(() => window.__mockPlayer.id === '2002' && window.__mockPlayer.video.readyState >= 2);
  await play();
  const s = await sample(7000);
  await fakeControl({ delay_ms: 150 });
  const l1 = new Set();
  for (const t of lecture1) l1.add(await expectedFor(norm(t)));
  const leaked = s.filter((x) => (x.tr && l1.has(x.tr)) || lecture1.map(norm).includes(x.en));
  const a = await analyse(s);
  expect(!leaked.length, 'lecture 1 subtitles shown after switching to lecture 2', leaked.slice(0, 3));
  expect(a.wrongTr === 0, 'wrong translation after lesson change', a);
  expect(a.translatedCues >= 1, 'lecture 2 not translated', a);
  const url = await ctx.page.url();
  return Object.assign(a, { url });
};

S.fullscreen = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await seek(0.6);
  await play();
  await sleep(1000);
  await ctx.page.click('[data-purpose="fullscreen-button"]');
  await ctx.page.waitForFunction(() => !!document.fullscreenElement, { timeout: 5000 });
  await sleep(1300);
  const info = await ctx.page.evaluate(() => {
    const fs = document.fullscreenElement;
    const root = document.getElementById('ult-overlay-root');
    const v = window.__mockPlayer.video.getBoundingClientRect();
    const r = root.getBoundingClientRect();
    const box = root.querySelector('.ult-box').getBoundingClientRect();
    return { fsTag: fs.getAttribute('data-purpose'), inside: fs.contains(root),
      video: [v.left, v.top, v.width, v.height].map(Math.round), overlay: [r.left, r.top, r.width, r.height].map(Math.round),
      boxVisible: box.width > 0 && box.height > 0, viewport: [innerWidth, innerHeight] };
  });
  const a = await analyse(await sample(2500));
  await ctx.page.evaluate(() => document.exitFullscreen());
  await sleep(500);
  const after = await ctx.page.evaluate(() => {
    const root = document.getElementById('ult-overlay-root');
    const v = window.__mockPlayer.video.getBoundingClientRect();
    const r = root.getBoundingClientRect();
    return { connected: root.isConnected, dx: Math.abs(v.left - r.left) + Math.abs(v.width - r.width) };
  });
  expect(info.inside, 'overlay not inside fullscreen element', info);
  expect(info.boxVisible, 'caption box not visible in fullscreen', info);
  const off = info.video.map((x, i) => Math.abs(x - info.overlay[i])).reduce((p, c) => p + c, 0);
  expect(off <= 4, 'overlay not aligned with video in fullscreen', info);
  expect(a.wrongTr === 0, 'wrong translation in fullscreen', a);
  expect(after.connected && after.dx <= 4, 'overlay misplaced after leaving fullscreen', after);
  return { fullscreen: info, sync: a, afterExit: after };
};

S.controls_not_blocked = async () => {
  await resetSettings({ displayMode: 'dual', offsetPct: 0, fontSize: 40 }); // caption box over the control bar
  await openLecture(1001);
  await seek(0.6);
  await play();
  await sleep(1200);
  const res = await ctx.page.evaluate(() => {
    const btn = document.querySelector('[data-purpose="play-button"]');
    const b = btn.getBoundingClientRect();
    const box = document.querySelector('#ult-overlay-root .ult-box').getBoundingClientRect();
    const cx = b.left + b.width / 2;
    const cy = b.top + b.height / 2;
    const hit = document.elementFromPoint(cx, cy);
    const boxHit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    return { buttonHit: hit === btn, boxCenterHitIsOverlay: !!(boxHit && boxHit.closest('#ult-overlay-root')),
      overlap: !(box.bottom < b.top || box.top > b.bottom), center: [cx, cy] };
  });
  const before = await ctx.page.evaluate(() => window.__playClicks || 0);
  await ctx.page.mouse.click(res.center[0], res.center[1]);
  await sleep(200);
  const after = await ctx.page.evaluate(() => ({ clicks: window.__playClicks || 0, paused: window.__mockPlayer.video.paused }));
  await resetSettings({ displayMode: 'dual' });
  expect(res.buttonHit, 'play button covered by overlay', res);
  expect(!res.boxCenterHitIsOverlay, 'overlay intercepts pointer events', res);
  expect(after.clicks === before + 1 && after.paused, 'click did not reach the player control', { res, after });
  return Object.assign(res, after);
};

S.malicious_caption_html = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await seek(17.2);
  await play();
  await sleep(1800);
  await seek(29.2);
  await sleep(1800);
  const r = await ctx.page.evaluate(() => ({
    pwned: window.__pwned === undefined && window.__pwned2 === undefined ? 'no' : 'YES',
    elems: document.querySelectorAll('#ult-overlay-root img, #ult-overlay-root script, #ult-overlay-root iframe').length,
    children: Array.from(document.querySelectorAll('#ult-overlay-root .ult-line')).map((l) => l.childElementCount),
  }));
  const a = await analyse(await sample(800));
  expect(r.pwned === 'no' && r.elems === 0 && r.children.every((c) => c === 0), 'HTML in captions was interpreted', r);
  return Object.assign(r, { sync: a });
};

S.transcript_prefetch = async () => {
  await resetSettings({ displayMode: 'dual', prefetch: true, sentenceMerge: false });
  await fakeControl({ delay_ms: 400 });
  await openLecture(1001);
  await ctx.page.click('#transcript-toggle');
  await ctx.page.waitForSelector('[data-purpose="transcript-panel"]');
  await sleep(300);
  await seek(0.3);
  await play();
  await sleep(4000); // first cues live; prefetch fills the rest
  const a = await analyse(await sample(9000));
  await ctx.page.click('#transcript-toggle');
  await fakeControl({ delay_ms: 150 });
  expect(a.wrongTr === 0, 'wrong translation with prefetch', a);
  expect(a.latencyP50 !== null && a.latencyP50 < 120, 'prefetched cues should appear instantly', a);
  return a;
};

S.transcript_sentence_merge = async () => {
  await resetSettings({ displayMode: 'dual', prefetch: true, sentenceMerge: true });
  await fakeControl({ delay_ms: 200 });
  await openLecture(1001);
  await clearAllCaches();
  await ctx.page.click('#transcript-toggle');
  await ctx.page.waitForSelector('[data-purpose="transcript-panel"]');
  await sleep(2000); // transcript adapter polls the panel every 1.5 s
  const texts = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.map((c) => c[2]));
  const { groups, cueToGroup } = globalThis.ULT.groupCues(texts.map(norm));
  const unitOf = (n) => { const i = texts.map(norm).indexOf(n); return i < 0 ? n : groups[cueToGroup[i]].text; };
  await seek(2.9);
  await play();
  const samples = await sample(8000);
  const a = await analyse(samples, { unitOf });
  let merged = 0;
  for (const x of samples) {
    const n = norm(x.native);
    if (x.tr && unitOf(n) !== n && x.tr === (await expectedFor(unitOf(n)))) merged++;
  }
  a.mergedFrames = merged;
  await ctx.page.click('#transcript-toggle');
  await resetSettings({ displayMode: 'dual' });
  expect(a.wrongTr === 0, 'merged sentence translation mismatched', a);
  expect(a.translatedCues >= 2 && a.mergedFrames > 0, 'no merged translations seen', a);
  return Object.assign(a, { example: groups[1] && groups[1].text });
};

S.texttrack_adapter = async () => {
  // Text tracks expose the full cue list; disable merging so each cue maps 1:1.
  await resetSettings({ displayMode: 'dual', sentenceMerge: false });
  await openLecture(1001, '?mode=track');
  await play();
  const a = await analyse(await sample(7000));
  const src = await ctx.page.$eval('#ult-overlay-root', (r) => r.dataset.source);
  const hidden = await ctx.page.evaluate(() => document.documentElement.classList.contains('ult-hide-native'));
  expect(src === 'texttrack', 'texttrack adapter not used', { src });
  expect(a.wrongTr === 0 && a.translatedCues >= 2, 'texttrack sync failed', a);
  return Object.assign(a, { adapter: src, nativeHidden: hidden });
};

S.non_english_caption = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(2002);
  const before = (await backendApi('/api/status')).translation.requests;
  await seek(28.2);
  await sleep(1200);
  const s = (await sample(500)).pop();
  const after = (await backendApi('/api/status')).translation.requests;
  expect(s.native && s.en === norm(s.native) && !s.tr, 'Turkish caption should be shown once, untranslated', s);
  expect(after === before, 'Turkish caption was sent to the backend', { before, after });
  return { shown: s.en, backendRequestsDelta: after - before };
};

// ------------------------------------------------- v0.1.1: caption placement
// NOTE: the under-video markup in the mock is an assumption (see player.js).
async function underVideoRun(placement, { from = 9.5, ms = 12000, expectStrategy, expectHidden }) {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 150, mode: 'ok' });
  await openLecture(1001, `?captions=${placement}`);
  await clearAllCaches();
  await seek(from);
  await play();
  const samples = await sample(ms);
  const checks = await duplicateAndFeedbackCheck(); // extension traffic only, before analyse() lookups
  checks.log = ((await fakeState()) || {}).log;
  const a = await analyse(samples);
  const dom = await ctx.page.evaluate(() => {
    const disp = document.querySelector('[id$="-captions-display-container"]');
    const box = document.querySelector('#under-video-slot > div');
    const textEl = box && box.firstElementChild;
    const ann = document.querySelector('.announcement .well--text--Kp3Qz');
    const root = document.getElementById('ult-overlay-root');
    return {
      overContainerExists: !!disp, overContainerText: disp ? disp.textContent : null,
      underOpacity: textEl ? getComputedStyle(textEl).opacity : null,
      announcementOpacity: getComputedStyle(ann).opacity,
      strategy: root.dataset.strategy, placement: root.dataset.placement, selector: root.dataset.selector,
      candidates: root.dataset.candidates,
    };
  });
  const align = await overlayAlignment();
  Object.assign(a, { dom, checks, align });
  expect(a.wrongTr === 0 && a.wrongEn === 0, 'wrong/stale caption shown', a);
  expect(dom.overContainerExists && dom.overContainerText === '', 'mock must keep the over-video container present but empty', dom);
  expect(a.translatedCues >= (expectStrategy === 'heuristic' ? 2 : 4), 'under-video captions not translated', a);
  if (expectStrategy) expect(dom.strategy === expectStrategy, `expected strategy ${expectStrategy}`, dom);
  expect(dom.placement === 'under', 'source placement should be under the video', dom);
  if (expectHidden !== undefined) expect((dom.underOpacity === '0') === expectHidden, 'native under-video caption hide state', dom);
  expect(dom.announcementOpacity === '1', 'unrelated static "well" text must never be hidden', dom);
  expect(!checks.duplicates || !checks.duplicates.length, 'a caption was translated twice', checks);
  expect(!checks.feedback || !checks.feedback.length, 'our overlay text was read back as a source', checks);
  expect(align <= 4, 'overlay not aligned with the (shifted) video', { align });
  return a;
}

S.under_video_well = () => underVideoRun('under-well', { expectStrategy: 'well-text', expectHidden: true });
S.under_video_purpose = () => underVideoRun('under-purpose', { expectStrategy: 'cue-text', expectHidden: true });
S.under_video_unknown_markup = () => underVideoRun('under-unknown', { from: 0.3, ms: 16000, expectStrategy: 'heuristic', expectHidden: false });

S.both_containers_same_text = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=both');
  await clearAllCaches();
  await seek(9.5);
  await play();
  const samples = await sample(10000);
  const checks = await duplicateAndFeedbackCheck(); // extension traffic only (before analyse lookups)
  checks.log = (await fakeState() || {}).log;
  checks.sw = await ctx.worker.evaluate(() => ({ cancelled: state.stats.cancelled, requests: state.stats.requests }));
  const a = await analyse(samples);
  const strategies = [...new Set(samples.map((x) => x.strategy).filter(Boolean))];
  expect(a.wrongTr === 0 && a.translatedCues >= 3, 'sync failed with two containers', a);
  expect(strategies.length === 1, 'source flapped between containers', { strategies });
  expect(!(checks.duplicates || []).length, 'same caption translated twice', checks);
  return Object.assign(a, { strategies, checks });
};

S.placement_switch_during_playback = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=over');
  await clearAllCaches();
  await seek(0.3);
  await play();
  const rec = sample(15500);
  const phases = [];
  await sleep(4500);
  await ctx.page.click('#placement-toggle'); // over -> under-well (user changes Udemy setting)
  phases.push({ at: 4500, to: 'under-well' });
  await sleep(5500);
  const alignUnder = await overlayAlignment();
  await ctx.page.click('#placement-toggle'); // under-well -> over
  phases.push({ at: 10000, to: 'over' });
  const samples = await rec;
  const alignOver = await overlayAlignment();
  const part = (lo, hi) => samples.filter((x) => x.t >= lo && x.t < hi);
  const a = await analyse(samples);
  const pOver1 = await analyse(part(0, 4500));
  const pUnder = await analyse(part(4700, 10000));
  const pOver2 = await analyse(part(10200, 15500));
  const strategies = [...new Set(samples.map((x) => x.strategy).filter(Boolean))];
  const checks = await duplicateAndFeedbackCheck();
  const out = { all: a, overBefore: pOver1.translatedCues, under: pUnder.translatedCues, overAfter: pOver2.translatedCues,
    strategies, alignUnder, alignOver, checks, phases };
  expect(a.wrongTr === 0 && a.wrongEn === 0, 'wrong caption around a placement switch', out);
  expect(pOver1.translatedCues >= 1 && pUnder.translatedCues >= 1 && pOver2.translatedCues >= 1,
    'translation stopped after a placement switch', out);
  expect(strategies.includes('well-text') && strategies.some((x) => x !== 'well-text'), 'adapter did not switch source', out);
  expect(alignUnder <= 4 && alignOver <= 4, 'overlay misaligned after layout shift', out);
  expect(!(checks.duplicates || []).length, 'a caption was translated twice across the switch', checks);
  return out;
};

S.fullscreen_under_video = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=under-well');
  await seek(0.6);
  await play();
  await sleep(1200);
  await ctx.page.click('[data-purpose="fullscreen-button"]');
  await ctx.page.waitForFunction(() => !!document.fullscreenElement, { timeout: 5000 });
  await sleep(800);
  const info = await ctx.page.evaluate(() => {
    const fs = document.fullscreenElement;
    const root = document.getElementById('ult-overlay-root');
    const under = document.getElementById('under-video-slot');
    return { inside: fs.contains(root), underOutsideFullscreen: !fs.contains(under) };
  });
  const a = await analyse(await sample(5000));
  const align = await overlayAlignment();
  await ctx.page.evaluate(() => document.exitFullscreen());
  await sleep(600);
  const alignAfter = await overlayAlignment();
  const out = Object.assign(a, { info, align, alignAfter });
  expect(info.inside, 'overlay not inside the fullscreen element', out);
  expect(a.wrongTr === 0 && a.translatedCues >= 1, 'captions lost in fullscreen (under-video mode)', out);
  expect(align <= 4 && alignAfter <= 4, 'overlay misaligned in/after fullscreen', out);
  return out;
};

S.lesson_change_under_video = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 1200 });
  await openLecture(1001, '?captions=under-well');
  await play();
  await sleep(2600);
  const lecture1 = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.map((c) => c[2]));
  await ctx.page.click('#nav-2002');
  await ctx.page.waitForFunction(() => window.__mockPlayer.id === '2002' && window.__mockPlayer.video.readyState >= 2);
  await play();
  const s = await sample(7000);
  await fakeControl({ delay_ms: 150 });
  const l1 = new Set();
  for (const t of lecture1) l1.add(await expectedFor(norm(t)));
  const leaked = s.filter((x) => (x.tr && l1.has(x.tr)) || lecture1.map(norm).includes(x.en));
  const a = await analyse(s);
  const placement = await ctx.page.$eval('#ult-overlay-root', (r) => r.dataset.placement);
  expect(!leaked.length, 'lecture 1 subtitles shown after SPA navigation', leaked.slice(0, 3));
  expect(a.wrongTr === 0 && a.translatedCues >= 1, 'lecture 2 (under-video) not translated', a);
  return Object.assign(a, { url: ctx.page.url(), placement });
};

S.seek_stress_under_video = async () => {
  await resetSettings({ displayMode: 'dual' });
  await fakeControl({ delay_ms: 900, mode: 'ok' });
  await openLecture(1001, '?captions=under-well');
  await clearAllCaches();
  await play();
  const targets = [20, 3, 40, 12, 33, 6, 26, 15, 1, 45];
  const recorder = sample(targets.length * 700 + 2500);
  for (const t of targets) { await sleep(700); await seek(t); }
  const samples = await recorder;
  await fakeControl({ delay_ms: 150 });
  const a = await analyse(samples);
  expect(a.wrongTr === 0, 'stale translation shown during seeks (under-video)', a);
  return Object.assign(a, { seeks: targets.length, modelDelayMs: 900 });
};

S.repeated_caption_under_video = async () => {
  // "Okay." appears three times in lecture 1; it must reach the model once.
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=under-well');
  await clearAllCaches();
  await seek(9.6);
  await play();
  await sleep(2600);
  await seek(21.6);
  await sleep(2600);
  await seek(44.9);
  await sleep(2700);
  const st = await fakeState();
  const okay = st ? st.texts['Okay.'] || 0 : null;
  const last = (await sample(200)).pop();
  expect(st === null || okay === 1, '"Okay." should be translated exactly once', { okay, texts: st && st.texts });
  return { okayModelCalls: okay, lastShown: last };
};

S.hide_toggle_and_disable_cleanup = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=under-well');
  await seek(2.0);
  await play();
  await sleep(2000); // cue change at 2.8 s: the under-video source has proven live
  const read = () => ctx.page.evaluate(() => {
    const el = document.querySelector('#under-video-slot .well--text--Kp3Qz');
    return { opacity: el ? getComputedStyle(el).opacity : null, marked: document.querySelectorAll('[data-ult-hidden]').length,
      overlay: !!document.getElementById('ult-overlay-root') };
  });
  const hidden = await read();
  await setSettings({ hideNative: false });
  await sleep(600);
  const shown = await read();
  await setSettings({ hideNative: true, enabled: false });
  await sleep(800);
  const disabled = await read();
  await resetSettings({ displayMode: 'dual' });
  const out = { hidden, shown, disabled };
  expect(hidden.opacity === '0', 'native under-video caption should be hidden while ours shows it', out);
  expect(shown.opacity === '1', 'hide toggle off must show Udemy caption again', out);
  expect(disabled.opacity === '1' && disabled.marked === 0 && !disabled.overlay, 'disabling must remove all marks/overlay', out);
  return out;
};

S.probe_tool_reports_under_video = async () => {
  // The DevTools probe given to the user must find a changing element under
  // the video and must not print caption text by default.
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=under-unknown');
  await seek(0.3);
  await play();
  const src = fs.readFileSync(path.join(ROOT, 'tools/udemy_caption_probe.js'), 'utf8').replace('const SECONDS = 20;', 'const SECONDS = 8;');
  const report = await ctx.page.evaluate(src);
  const under = report.dynamicTextNearPlayer.filter((d) => d.placement.startsWith('under'));
  const leaked = JSON.stringify(report).includes('welcome back');
  expect(under.length >= 1 && under[0].path.includes('css-9fj2k1'), 'probe did not find the under-video caption element', report);
  expect(!leaked, 'probe printed caption text although SHOW_TEXT=false', report);
  expect(typeof report.extension === 'object' && report.extension.placement === 'under', 'probe should show extension diagnostics', report.extension);
  return { found: under[0], extension: report.extension, textTracks: report.video.textTracks };
};

// ------------------------------------------------ v0.1.1 completion: popup
async function lectureTabId() {
  const ids = await ctx.worker.evaluate(() => [...state.tabDiag.entries()].sort((a, b) => b[1].at - a[1].at).map((e) => e[0]));
  return ids[0];
}

async function openPopup(query) {
  const popup = await ctx.browser.newPage();
  await popup.setViewport({ width: 360, height: 1100 });
  await popup.goto(`chrome-extension://${EXT_ID}/popup.html${query}`);
  return popup;
}

/** Run fn(popup) and ALWAYS close the popup and bring the lecture tab back to
 * the front (a background tab pauses video and stops requestAnimationFrame,
 * which would break every following scenario). */
async function withPopup(query, fn) {
  const popup = await openPopup(query);
  try {
    return await fn(popup);
  } finally {
    await popup.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
}

S.popup_debug_panel = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await seek(0.4);
  await play();
  await sleep(4000);
  const tab = await lectureTabId();
  expect(Number.isInteger(tab), 'worker has no diagnostics for the lecture tab', { tab });
  const rows = await withPopup(`?tab=${tab}`, async (popup) => {
    await popup.$eval('#debug-box', (d) => { d.open = true; });
    await sleep(2600);
    const r = await popup.$$eval('#diag dt', (dts) => Object.fromEntries(dts.map((dt) => [dt.textContent, { v: dt.nextElementSibling.textContent, cls: dt.nextElementSibling.className }])));
    await popup.screenshot({ path: path.join(ROOT, 'docs/screenshots/popup_debug.png'), fullPage: true });
    return r;
  });
  const v = (k) => (rows[k] || {}).v || '';
  expect(v('İçerik betiği').startsWith('Aktif'), 'content script not reported active', rows);
  expect(v('Video algılandı').startsWith('Evet'), 'video not detected', rows);
  expect(v('Etkin adapter') === 'dom', 'adapter should be dom', rows);
  expect(v('Altyazı kaynağı') === 'cue-text · over', 'subtitle source', rows);
  expect(v('Kaynak dil') === 'İngilizce', 'source language', rows);
  expect(v('Son altyazı').length > 3 && v('Son çeviri').length > 3, 'last subtitle/translation missing', rows);
  expect(/^\d+ \(canlı [1-9]/.test(v('Çeviri istekleri')), 'request counter', rows);
  expect(v('Çeviri hataları') === '0' && v('Son hata') === 'yok', 'unexpected failures', rows);
  expect(v('Overlay').startsWith('bağlı · görünür'), 'overlay status', rows);
  return rows;
};

S.popup_debug_without_content_script = async () => {
  const text = await withPopup('?tab=987654321', async (popup) => {
    await popup.$eval('#debug-box', (d) => { d.open = true; });
    await sleep(2400);
    return popup.$eval('#diag', (d) => d.textContent);
  });
  expect(text.includes('aktif değil'), 'should say the content script is not active in that tab', { text });
  return { text };
};

S.popup_test_translation = async () => {
  const out = await withPopup('', async (popup) => {
    // Wait for the first status refresh (it inserts the VRAM bar / alerts and
    // shifts the layout), then click through the DOM, not by coordinates.
    await popup.waitForFunction(() => document.querySelector('#st-backend small').textContent !== '—', { timeout: 15000 });
    await popup.$eval('#test-box', (d) => { d.open = true; });
    const t0 = Date.now();
    await popup.$eval('#btn-test', (b) => b.click());
    try {
      await popup.waitForFunction(() => {
        const o = document.getElementById('test-out');
        return o && !o.hidden && o.textContent !== 'Çevriliyor…';
      }, { timeout: 60000 });
    } catch (e) {
      const st = await backendApi('/api/status').catch((x) => ({ error: String(x) }));
      const sw = await ctx.worker.evaluate(() => ({ stats: state.stats, settings: state.settings, ready: !!state.token })).catch((x) => ({ error: String(x) }));
      const fk = await fakeState();
      const err = new Error('test translation did not finish: ' + e.message);
      err.details = { queue: st.queue, translation: st.translation, sw, fakeLogTail: fk && fk.log.slice(-5), fakeMode: fk && fk.mode, fakeDelay: fk && fk.delay_ms };
      throw err;
    }
    const r = await popup.$eval('#test-out', (o) => ({ text: o.childNodes[0] ? o.childNodes[0].textContent : '', meta: (o.querySelector('small') || {}).textContent || o.textContent }));
    r.waitedMs = Date.now() - t0;
    return r;
  });
  expect(out.text && !out.text.startsWith('Hata') && /\d+ ms uçtan uca/.test(out.meta), 'test translation failed', out);
  return out;
};

S.native_caption_safety = async () => {
  // Udemy's caption is hidden only while our overlay is really on the page.
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=under-well');
  await seek(2.0);
  await play();
  await sleep(2000);
  const before = await ctx.page.evaluate(() => document.documentElement.classList.contains('ult-hide-native'));
  const trace = await ctx.page.evaluate(() => new Promise((resolve) => {
    document.getElementById('ult-overlay-root').remove(); // simulate the player wiping our node
    const out = [];
    const t0 = performance.now();
    const iv = setInterval(() => {
      out.push({ t: Math.round(performance.now() - t0), overlay: !!document.getElementById('ult-overlay-root'),
        hidden: document.documentElement.classList.contains('ult-hide-native') });
      if (performance.now() - t0 > 2500) { clearInterval(iv); resolve(out); }
    }, 100);
  }));
  const unsafe = trace.filter((x) => x.t > 1200 && !x.overlay && x.hidden);
  const recovered = trace.some((x) => x.overlay);
  expect(before, 'native captions should be hidden before the test', { before });
  expect(!unsafe.length, 'Udemy captions stayed hidden while our overlay was gone', { unsafe: unsafe.slice(0, 3) });
  expect(recovered, 'overlay should re-attach after being removed', { trace: trace.slice(-3) });
  return { recoveredAtMs: (trace.find((x) => x.overlay) || {}).t, unsafeFrames: unsafe.length };
};

// ------------------------------------------------------ v0.2.0: modes
async function tabDiag() {
  return ctx.worker.evaluate(() => {
    const e = [...state.tabDiag.values()].sort((a, b) => b.at - a.at)[0];
    return e ? e.diag : null;
  });
}

S.mode_quality_uses_following_context = async () => {
  await resetSettings({ displayMode: 'dual', mode: 'quality', prefetch: true, sentenceMerge: true });
  await openLecture(1001);
  await clearAllCaches();
  await ctx.page.click('#transcript-toggle');
  await ctx.page.waitForSelector('[data-purpose="transcript-panel"]');
  await sleep(2000);
  const texts = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.map((c) => c[2]));
  const { groups, cueToGroup } = globalThis.ULT.groupCues(texts.map(norm), { maxCues: 4, maxChars: 300 });
  const unitOf = (n) => { const i = texts.map(norm).indexOf(n); return i < 0 ? n : groups[cueToGroup[i]].text; };
  await seek(2.9);
  await play();
  const samples = await sample(8000);
  const st = await fakeState();
  const a = await analyse(samples, { unitOf });
  await ctx.page.click('#transcript-toggle');
  const d = await tabDiag();
  await resetSettings({ displayMode: 'dual' });
  expect(a.wrongTr === 0 && a.translatedCues >= 2, 'quality mode sync failed', a);
  expect(st === null || st.following_calls > 0, 'quality mode did not send following context', st && { following_calls: st.following_calls });
  expect(d && d.mode === 'quality', 'diag should report quality mode', d);
  return Object.assign(a, { followingCalls: st && st.following_calls, lookahead: d.lookaheadCues });
};

S.mode_fast_no_merge = async () => {
  await resetSettings({ displayMode: 'dual', mode: 'fast', prefetch: true, sentenceMerge: true });
  await openLecture(1001);
  await clearAllCaches();
  await ctx.page.click('#transcript-toggle');
  await ctx.page.waitForSelector('[data-purpose="transcript-panel"]');
  await sleep(2000);
  await seek(2.9);
  await play();
  const samples = await sample(6000);
  const a = await analyse(samples); // per-cue units only (no unitOf)
  const st = await fakeState();
  await ctx.page.click('#transcript-toggle');
  const d = await tabDiag();
  await resetSettings({ displayMode: 'dual' });
  expect(a.wrongTr === 0 && a.translatedCues >= 2, 'fast mode: merged or wrong translations shown', a);
  expect(st === null || st.following_calls === 0, 'fast mode must not send following context', st && st.following_calls);
  expect(d.mode === 'fast' && d.lookaheadCues <= 8, 'fast mode lookahead should be small', d);
  return Object.assign(a, { lookahead: d.lookaheadCues });
};

S.playback_rate_scales_lookahead = async () => {
  await resetSettings({ displayMode: 'dual', mode: 'balanced' });
  await openLecture(1001);
  await seek(0.3);
  await play();
  await sleep(9000);
  const d1 = await tabDiag();
  await ctx.page.evaluate(() => { window.__mockPlayer.video.playbackRate = 2; });
  await sleep(1500);
  const d2 = await tabDiag();
  await ctx.page.evaluate(() => { window.__mockPlayer.video.playbackRate = 1; });
  const out = { at1x: { lookahead: d1.lookaheadCues, interval: d1.cueIntervalMs }, at2x: { lookahead: d2.lookaheadCues, interval: d2.cueIntervalMs, rate: d2.playbackRate } };
  expect(d1.cueIntervalMs && d1.cueIntervalMs > 1500 && d1.cueIntervalMs < 3200, 'cue interval EMA not measured', out);
  expect(d2.playbackRate === 2 && d2.lookaheadCues >= 1.7 * d1.lookaheadCues, 'lookahead should roughly double at 2x', out);
  return out;
};

S.transcript_log_binds_source_times = async () => {
  await resetSettings({ displayMode: 'dual', sentenceMerge: false });
  await openLecture(1001, '?mode=track');
  await play();
  await sleep(6500);
  const d = await tabDiag();
  const vtt = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.slice(0, 3).map((c) => [c[0], c[1]]));
  await resetSettings({ displayMode: 'dual' });
  const starts = (d.transcriptSample || []).map((x) => x[0]);
  expect(d.transcriptEntries >= 2 && d.transcriptTranslated >= 1, 'transcript log not recorded', d);
  expect(starts.length >= 2 && starts.every((st, i) => Math.abs(st - vtt[i][0]) < 0.01), 'entries must use the track cue times', { starts, vtt });
  return { entries: d.transcriptEntries, translated: d.transcriptTranslated, sample: d.transcriptSample, vtt };
};

S.transcript_log_dom_media_time = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await seek(0.3);
  await play();
  await sleep(6500);
  const d = await tabDiag();
  const vtt = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.slice(0, 3).map((c) => c[0]));
  const starts = (d.transcriptSample || []).map((x) => x[0]);
  // DOM captions carry no timing: the entry time is the media time at appearance (within ~0.3 s)
  expect(starts.length >= 2 && starts.every((st, i) => Math.abs(st - vtt[i]) < 0.35), 'DOM entries should be near cue times', { starts, vtt });
  return { sample: d.transcriptSample, vtt };
};

// --------------------------------------------- v0.4.0: lecture library
async function libraryLessons() { return (await backendApi('/api/library/lessons')).lessons; }

S.lesson_recording_to_library = async () => {
  await resetSettings({ displayMode: 'dual', recordLessons: true });
  await openLecture(1001);
  await seek(0.3);
  await play();
  await sleep(10500);
  const l1 = await ctx.page.evaluate(() => window.MOCK_LECTURES[1001].cues.map((c) => [c[0], c[2]]));
  const l2 = await ctx.page.evaluate(() => window.MOCK_LECTURES[2002].cues.map((c) => c[2]));
  await ctx.page.click('#nav-2002'); // SPA: lecture 1 must be uploaded under lecture 1's id
  await ctx.page.waitForFunction(() => window.__mockPlayer.id === '2002' && window.__mockPlayer.video.readyState >= 2);
  await play();
  await sleep(4000);
  await ctx.page.goBack(); // SPA lesson change again: lecture 2 is uploaded under its own id
  await ctx.page.waitForFunction(() => window.__mockPlayer.id === '1001');
  await sleep(1500);
  const lessons = await libraryLessons();
  const one = lessons.find((x) => x.external_id === '1001');
  const two = lessons.find((x) => x.external_id === '2002');
  const d1 = one && (await backendApi(`/api/library/lessons/${one.id}`));
  const d2 = two && (await backendApi(`/api/library/lessons/${two.id}`));
  const only2 = l2.map(norm).filter((t) => !l1.map((c) => norm(c[1])).includes(t)); // "Okay." is in both
  const leak = d1 ? d1.segments.filter((x) => only2.includes(x.en)) : [];
  const out = { lessons: lessons.map((x) => [x.external_id, x.segments, Math.round(x.watch_seconds)]),
    sample: d1 && d1.segments.slice(0, 3).map((x) => [x.start, x.en.slice(0, 30), !!x.tr]) };
  expect(one && one.segments >= 4, 'lecture 1 transcript not recorded', out);
  expect(!leak.length, 'lecture 2 lines were stored under lecture 1 (attribution bug)', { leak });
  expect(d1.segments.filter((x) => x.tr).length >= 3, 'translations not stored with the transcript', out);
  expect(Math.abs(d1.segments[0].start - l1[0][0]) < 0.4, 'first segment time does not match the cue time', out);
  expect(one.watch_seconds >= 6 && one.course_slug === 'mock-course', 'watch time / course not recorded', out);
  out.lecture2 = d2 && d2.segments.map((x) => [x.start, x.end, x.en.slice(0, 40)]);
  out.lecture1 = d1 && d1.segments.map((x) => [x.start, x.end, x.en.slice(0, 40)]);
  expect(two && two.segments >= 1 && d2.segments.every((x) => l2.map(norm).includes(x.en)), 'lecture 2 not recorded on its own', out);
  // lecture 1's LAST caption ("Okay." here, which also exists in lecture 2) must not open lecture 2's transcript
  const last1 = norm(l1.filter((c) => c[0] < 10.5).pop()[1]);
  expect(!d2.segments.some((x) => x.start < 1.0 && x.en === last1), 'previous lecture\'s last caption recorded into the new lecture', out);
  const dups = d1.segments.filter((x, i, a) => a.some((y, j) => j < i && y.en === x.en && Math.abs(y.start - x.start) < 1));
  expect(!dups.length, 'duplicate segments stored', { dups });
  return out;
};

S.record_lessons_off = async () => {
  await resetSettings({ displayMode: 'dual', recordLessons: false });
  const before = (await libraryLessons()).map((x) => [x.id, x.segments]);
  await openLecture(1001);
  await seek(20);
  await play();
  await sleep(4000);
  await ctx.page.goto('about:blank');
  await sleep(1200);
  const after = (await libraryLessons()).map((x) => [x.id, x.segments]);
  await resetSettings({ displayMode: 'dual' });
  expect(JSON.stringify(before) === JSON.stringify(after), 'something was recorded with "Ders kaydı" off', { before, after });
  return { unchanged: true };
};

S.user_note_at_current_time = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await seek(14.0);
  await sleep(800);
  const tab = await lectureTabId();
  const res = await withPopup(`?tab=${tab}`, async (popup) => {
    await popup.waitForFunction(() => document.querySelector('#st-backend small').textContent !== '—', { timeout: 15000 });
    await popup.$eval('#note-text', (i) => { i.value = 'Bu formülü tekrar et <b>önemli</b>'; });
    await popup.$eval('#btn-note', (b) => b.click());
    await popup.waitForFunction(() => /✓|Hata|Ders yok/.test(document.getElementById('btn-note').textContent), { timeout: 10000 });
    return popup.$eval('#btn-note', (b) => b.textContent);
  });
  const lesson = (await libraryLessons()).find((x) => x.external_id === '1001');
  const d = await backendApi(`/api/library/lessons/${lesson.id}`);
  const note = d.user_notes.find((n) => n.text.startsWith('Bu formülü'));
  expect(res.includes('✓') && note && Math.abs(note.t - 14.0) < 0.3, 'note not stored at the current video time', { res, notes: d.user_notes });
  return { button: res, note };
};

S.notes_generation_and_jump_to_time = async () => {
  await resetSettings({ displayMode: 'dual' });
  const lesson = (await libraryLessons()).find((x) => x.external_id === '1001');
  expect(lesson, 'lecture 1 must exist (run lesson_recording_to_library first)');
  await openLecture(1001);
  await seek(0.5);
  await sleep(500);
  const notesPage = await ctx.browser.newPage();
  try {
    await notesPage.goto(`chrome-extension://${EXT_ID}/notes.html?lesson=${lesson.id}`);
    await notesPage.waitForSelector('#detail:not([hidden])', { timeout: 10000 });
    // v2.0.1: measure THIS scenario's job only: no other notes job may hold or wait for the GPU
    const ACTIVE = ['queued', 'running', 'paused'];
    const before = (await backendApi('/api/library/notes-jobs?limit=50')).jobs;
    const leftovers = before.filter((j) => ACTIVE.includes(j.status));
    expect(!leftovers.length, 'another notes job is active before generating (test isolation)', leftovers);
    const known = new Set(before.map((j) => j.id));
    await notesPage.$eval('#btn-generate', (b) => b.click());
    const tGen = Date.now();
    const trace = [];
    const tracer = setInterval(async () => {
      const l = await backendApi(`/api/library/lessons/${lesson.id}`).catch(() => null);
      const st = await backendApi('/api/status').catch(() => null);
      // v2.0.1 diagnostics: [ms, status, live idle s, gate busy/waiting live/waiting prefetch, translation model calls, notes phase:calls]
      if (l && l.notes) trace.push([Date.now() - tGen, l.notes.status, st && st.background && st.background.live_idle_s,
        st && st.queue && `${st.queue.busy_slots}/${st.queue.waiting_live}/${st.queue.waiting_prefetch}`,
        st && st.translation && st.translation.model_calls, l.notes.progress && `${l.notes.progress.phase}:${l.notes.progress.calls || 0}`]);
    }, 1000);
    try {
      await notesPage.waitForFunction(() => /^Üretildi/.test(document.getElementById('status').textContent), { timeout: 60000 });
    } finally { clearInterval(tracer); }
    const genMs = Date.now() - tGen;
    const view = await notesPage.evaluate(() => ({
      sections: [...document.querySelectorAll('#notes h3')].map((h) => h.textContent),
      verify: (document.querySelector('.verify') || {}).textContent,
      ts: [...document.querySelectorAll('#notes .ts')].map((b) => b.textContent),
      userNote: (document.querySelector('#user-notes li') || {}).textContent,
      scripts: document.querySelectorAll('#notes script, #notes img, #user-notes b').length,
      badges: [...document.querySelectorAll('#notes .badge')].reduce((m, b) => { m[b.textContent] = (m[b.textContent] || 0) + 1; return m; }, {}),
      evidence: document.querySelectorAll('#notes .evidence').length,
      keyPointsHaveUnverified: [...document.querySelectorAll('#notes .section')].filter((x) => /Önemli noktalar/.test(x.querySelector('h3').textContent))
        .some((x) => x.querySelector('.badge.unverified, .badge.ai_explanation')),
    }));
    // Screenshot first: the timestamp click activates the lecture tab (by design),
    // and a background tab is not rendered, so a later screenshot would hang.
    await notesPage.screenshot({ path: path.join(ROOT, 'docs/screenshots/notes_page.png'), fullPage: false });
    // click a key-point timestamp: the lecture tab must jump there
    const target = await notesPage.evaluate(() => { const b = [...document.querySelectorAll('#notes .ts')].pop(); b.click(); return b.textContent; });
    await sleep(1200);
    const t = await ctx.page.evaluate(() => window.__mockPlayer.video.currentTime);
    const want = target.replace(/[[\]]/g, '').split(':').reduce((a, x) => a * 60 + Number(x), 0);
    expect(view.sections.includes('Özet') && view.sections.includes('Önemli noktalar'), 'notes sections missing', view);
    expect(view.scripts === 0, 'HTML from notes/user notes was rendered as markup', view);
    // v0.4.1 accuracy labels: every key point carries a label and its source line;
    // AI explanations are a separate section, never mixed into the key points.
    expect((view.badges.SOURCE_PARAPHRASED || 0) >= 1 && view.evidence >= 1, 'accuracy labels / source lines missing', view);
    expect(!view.keyPointsHaveUnverified, 'unverified or AI items shown among the key points', view);
    if (!REAL) expect(view.sections.some((x) => x.startsWith('Yapay zekâ açıklamaları')) && view.badges.AI_EXPLANATION >= 1, 'AI explanation section missing', view);
    expect(Math.abs(t - want) < 1.0, 'timestamp click did not seek the lecture video', { target, t });
    const done = await backendApi(`/api/library/lessons/${lesson.id}`).catch(() => null);
    const ns = (done && done.notes && done.notes.stats) || {};
    const mine = (await backendApi('/api/library/notes-jobs?limit=50')).jobs.filter((j) => !known.has(j.id));
    expect(mine.length === 1 && mine[0].origin === 'user' && mine[0].lesson_id === lesson.id && done.notes.id === mine[0].id,
      'the measured notes job is not a fresh job started by the button', mine);
    const notesStats = { seconds: ns.seconds, model_calls: ns.model_calls, preempted: ns.preempted, truncated: ns.truncated_calls,
      segments: done && done.segments && done.segments.length };
    return Object.assign(view, { jumpedTo: t, genMs, notesStats, trace });
  } finally {
    await notesPage.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
};

S.knowledge_search_and_ask = async () => {
  // v0.6.0: search + cited answer over the recorded lesson (needs lesson_recording_to_library first)
  const lesson = (await libraryLessons()).find((x) => x.external_id === '1001');
  expect(lesson, 'lecture 1 must exist (run lesson_recording_to_library first)');
  await openLecture(1001);
  await seek(0.5);
  const page = await ctx.browser.newPage();
  try {
    await page.goto(`chrome-extension://${EXT_ID}/notes.html`);
    await page.waitForSelector('#kq');
    await page.type('#kq', 'publisher node');
    await page.$eval('#btn-search', (b) => b.click());
    await page.waitForFunction(() => /Arama:/.test(document.getElementById('kres').textContent), { timeout: 10000 });
    const search = await page.$$eval('#kres li', (lis) => lis.map((li) => li.textContent.slice(0, 80)));
    await page.$eval('#btn-ask', (b) => b.click());
    await page.waitForFunction(() => /Soru:/.test(document.getElementById('kres').textContent), { timeout: 60000 });
    const ask = await page.evaluate(() => ({ text: document.getElementById('kres').textContent,
      sections: [...document.querySelectorAll('#kres h3')].map((h) => h.textContent), ts: document.querySelectorAll('#kres .ts').length,
      scripts: document.querySelectorAll('#kres script, #kres img').length }));
    const target = await page.evaluate(() => { const b = document.querySelector('#kres .ts'); b.click(); return b.textContent; });
    await sleep(1200);
    const t = await ctx.page.evaluate(() => window.__mockPlayer.video.currentTime);
    const want = target.replace(/[[\]]/g, '').split(':').reduce((a, x) => a * 60 + Number(x), 0);
    const details = { search: search.slice(0, 3), sections: ask.sections, ts: ask.ts, target, jumpedTo: t };
    expect(search.length >= 1, 'search found nothing in the recorded lesson', details);
    expect(ask.sections.includes('Derslerinizden') && ask.sections.includes('Bulunan kaynaklar') && /Kaynak: \[1\]/.test(ask.text), 'cited answer missing', details);
    expect(ask.scripts === 0, 'answer rendered as HTML', details);
    expect(Math.abs(t - want) < 1.0, 'source timestamp did not seek the lecture', details);
    return details;
  } finally {
    await page.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
};

S.study_cards_review_and_quiz = async () => {
  // v0.7.0: needs the notes of lecture 1 (notes_generation_and_jump_to_time)
  const lesson = (await libraryLessons()).find((x) => x.external_id === '1001');
  expect(lesson && lesson.notes_status === 'done', 'lecture 1 notes must be done first', lesson);
  const page = await ctx.browser.newPage();
  try {
    await page.goto(`chrome-extension://${EXT_ID}/notes.html?lesson=${lesson.id}`);
    await page.waitForSelector('#detail:not([hidden])');
    await page.$eval('#btn-cards', (b) => b.click());
    await page.waitForFunction(() => /yeni kart/.test(document.getElementById('study-area').textContent), { timeout: 10000 });
    const made = await page.$eval('#study-area', (e) => e.textContent);
    await page.$eval('#btn-review', (b) => b.click());
    await page.waitForSelector('#study-area .card-front', { timeout: 10000 });
    const front = await page.$eval('#study-area .card-front', (e) => e.textContent);
    await page.$$eval('#study-area .card button', (bs) => bs.find((b) => /Cevabı göster/.test(b.textContent)).click());
    await page.$$eval('#study-area .card button', (bs) => bs.find((b) => b.textContent === 'İyi').click());
    await sleep(800);
    await page.$eval('#btn-quiz', (b) => b.click());
    await page.waitForFunction(() => document.querySelectorAll('#study-area .card').length >= 1, { timeout: 60000 });
    const quiz = await page.$eval('#study-area', (e) => e.textContent.slice(0, 200));
    const hasMcq = await page.$('#study-area .btn.opt');
    if (hasMcq) {
      await page.$eval('#study-area .btn.opt', (b) => b.click());
      await page.waitForFunction(() => /Doğru|Yanlış/.test(document.getElementById('study-area').textContent), { timeout: 10000 });
    }
    await page.select('#self-rate', '4');
    await page.waitForFunction(() => /öğrenme durumu %/.test(document.getElementById('study-status').textContent), { timeout: 10000 });
    const status = await page.$eval('#study-status', (e) => e.textContent);
    const html = await page.$$eval('#study-area script, #study-area img', (x) => x.length);
    const details = { made, front, quiz, status, answeredMcq: !!hasMcq };
    expect(/\d+ yeni kart/.test(made) && front.length > 0, 'cards not created / shown', details);
    expect(!!hasMcq && /öğrenme durumu %\d+/.test(status) && /quiz %/.test(status), 'quiz answer or learning status missing', details);
    expect(html === 0, 'study content rendered as HTML', details);
    return details;
  } finally {
    await page.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
};

S.studio_dashboard_pages = async () => {
  // v1.0: open the Studio through the extension (one-time code), then visit every page
  const lesson = (await libraryLessons()).find((x) => x.external_id === '1001');
  expect(lesson, 'lecture 1 must exist');
  await openLecture(1001);
  const tab = await lectureTabId();
  const r = await withPopup(`?tab=${tab}`, (popup) => popup.evaluate(() => chrome.runtime.sendMessage({ type: 'openStudio' })));
  expect(r && r.ok, 'openStudio failed', r);
  const target = await ctx.browser.waitForTarget((t) => t.url().includes(`127.0.0.1:${PORTS.backend}/studio`), { timeout: 10000 });
  const page = await target.page();
  await page.bringToFront(); // background tabs do not run requestAnimationFrame (waitForFunction polling)
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || /Refused to/.test(m.text())) problems.push(m.text().slice(0, 200)); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (res) => { if (res.status() >= 400) problems.push(`HTTP ${res.status()} ${res.url().replace(/\?.*/, '')}`); });
  try {
    await page.waitForFunction(() => location.pathname === '/studio' && document.querySelector('#view .card, #view table, #view .state'), { timeout: 10000 })
      .catch(async () => { throw new Error(`studio did not load: ${page.url()} ${(await page.content()).slice(0, 300)}`); });
    const cookieVisible = await page.evaluate(() => document.cookie.includes('ult_studio'));
    const routes = ['overview', 'library', `lesson/${lesson.id}/detail`, `lesson/${lesson.id}/transcript`, `lesson/${lesson.id}/notes`, `lesson/${lesson.id}/mine`,
      'ask', 'documents', 'quiz', `cards/${lesson.id}`, 'review', 'analytics', 'glossary', 'system', 'jobs', 'settings', 'security', 'debug'];
    const seen = {};
    for (const rt of routes) {
      await page.evaluate((x) => { location.hash = `#/${x}`; }, rt);
      let timeout = false;
      await page.waitForFunction(() => !/Yükleniyor…/.test(document.getElementById('view').textContent) && document.getElementById('view').children.length, { timeout: 15000, polling: 200 })
        .catch(() => { timeout = true; });
      seen[rt] = await page.evaluate(() => ({ err: !!document.querySelector('#view .state.err'), text: document.getElementById('view').textContent.slice(0, 120) }));
      if (timeout) seen[rt].err = `timeout: ${seen[rt].text}`;
    }
    // ask flow
    await page.evaluate(() => { location.hash = '#/ask'; });
    await page.waitForSelector('#view input[type=search]');
    await page.type('#view input[type=search]', 'publisher node');
    await page.evaluate(() => [...document.querySelectorAll('#view button')].find((b) => b.textContent === 'Sor').click());
    await page.waitForFunction(() => /Derslerinizden/.test(document.getElementById('view').textContent) && !/cevaplıyor/.test(document.getElementById('view').textContent), { timeout: 60000, polling: 250 });
    const ask = await page.$eval('#view', (e) => e.textContent.slice(0, 160));
    const cited = await page.evaluate(() => { const b = document.querySelector('#view .badge.b-src_pa'); return b ? b.textContent : null; });
    const nSources = await page.evaluate(() => document.querySelectorAll('#view table tbody tr').length);
    // theme + mobile layout
    const before = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await page.click('#theme');
    const after = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await page.setViewport({ width: 390, height: 800 });
    const mobile = await page.evaluate(() => ({ menu: getComputedStyle(document.getElementById('menu')).display, overflow: document.documentElement.scrollWidth <= 392 }));
    await page.setViewport({ width: 1280, height: 860 });
    await page.screenshot({ path: path.join(ROOT, 'docs/screenshots/studio_overview.png') });
    const errs = Object.entries(seen).filter(([, v]) => v.err).map(([k, v]) => `${k}: ${v.err === true ? v.text : v.err}`);
    const details = { pages: Object.keys(seen).length, errorPages: errs, problems: problems.slice(0, 5), cookieVisible, ask, cited, nSources, themeChanged: before !== after, mobile };
    expect(!cookieVisible, 'session cookie must be HttpOnly', details);
    expect(errs.length === 0 && problems.length === 0, 'Studio page error / CSP violation', details);
    // a cited answer: the citation badge exists and every cited number is one of the listed sources
    const nums = ((cited || '').match(/\[(\d+)\]/g) || []).map((x) => Number(x.slice(1, -1)));
    expect(nums.length >= 1 && nums.every((k) => k >= 1 && k <= nSources), 'Studio ask did not show a cited answer', details);
    expect(details.themeChanged && mobile.menu !== 'none' && mobile.overflow, 'theme or mobile layout broken', details);
    return details;
  } finally {
    await page.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
};

// v1.1+: open the Studio through the extension and visit Engineering OS pages.
// Fails on any console error, CSP violation, HTTP >= 400 response or error state on a page.
async function studioVisit(routes, actions, { allow = [] } = {}) {
  await openLecture(1001);
  const tab = await lectureTabId();
  const r = await withPopup(`?tab=${tab}`, (popup) => popup.evaluate(() => chrome.runtime.sendMessage({ type: 'openStudio' })));
  expect(r && r.ok, 'openStudio failed', r);
  const target = await ctx.browser.waitForTarget((t) => t.url().includes(`127.0.0.1:${PORTS.backend}/studio`), { timeout: 10000 });
  const page = await target.page();
  await page.bringToFront();
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || /Refused to/.test(m.text())) problems.push(m.text().slice(0, 200)); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (res) => { if (res.status() >= 400) problems.push(`HTTP ${res.status()} ${res.url().replace(/\?.*/, '')}`); });
  try {
    await page.waitForFunction(() => location.pathname === '/studio' && document.querySelector('#view .card, #view table, #view .state'), { timeout: 10000 });
    const seen = {};
    for (const rt of routes) {
      await page.evaluate((x) => { location.hash = `#/${x}`; }, rt);
      let timeout = false;
      await page.waitForFunction(() => !/Yükleniyor…/.test(document.getElementById('view').textContent) && document.getElementById('view').children.length, { timeout: 20000, polling: 200 })
        .catch(() => { timeout = true; });
      seen[rt] = await page.evaluate(() => ({ err: !!document.querySelector('#view .state.err'), text: document.getElementById('view').textContent.slice(0, 160),
        title: document.getElementById('title').textContent }));
      if (timeout) seen[rt].err = `timeout: ${seen[rt].text}`;
    }
    const extra = actions ? await actions(page) : {};
    const errs = Object.entries(seen).filter(([, v]) => v.err).map(([k, v]) => `${k}: ${v.err === true ? v.text : v.err}`);
    const allowed = problems.filter((p) => allow.some((re) => re.test(p))); // expected by the scenario (e.g. a validation 422)
    problems.splice(0, problems.length, ...problems.filter((p) => !allowed.includes(p)));
    const details = { pages: Object.keys(seen).length, errorPages: errs, problems: problems.slice(0, 6), allowedProblems: allowed.length, ...extra };
    expect(errs.length === 0 && problems.length === 0, 'Studio module page error / CSP violation', details);
    return details;
  } finally {
    await page.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
}

async function clickButton(page, text) {
  await page.evaluate((t) => { const b = [...document.querySelectorAll('#view button')].find((x) => x.textContent.trim() === t); if (!b) throw new Error(`no button ${t}`); b.click(); }, text);
}

S.studio_os_university = async () => {
  const u = '/api/os/university/e';
  const prog = await backendPost(`${u}/program`, { title: 'E2E Mekatronik (sentetik)', start_year: 2024, total_ects_required: 18 });
  await backendPost(`${u}/grading`, { title: 'Sentetik tablo', program_id: prog.id, source: 'sentetik', letters: [
    { letter: 'AA', min_score: 90, points: 4 }, { letter: 'BB', min_score: 80, points: 3 }, { letter: 'CC', min_score: 65, points: 2 }, { letter: 'FF', min_score: 0, points: 0, passing: false }] });
  const term = await backendPost(`${u}/term`, { title: '2024-2025 Güz', program_id: prog.id, year: 2024, season: 'fall', status: 'completed' });
  const c1 = await backendPost(`${u}/course`, { title: 'Matematik I', program_id: prog.id, code: 'MAT101', ects: 6 });
  await backendPost(`${u}/course`, { title: 'Matematik II', program_id: prog.id, code: 'MAT102', ects: 6, prerequisites: ['MAT101'] });
  await backendPost(`${u}/attempt`, { title: 'MAT101', course_id: c1.id, term_id: term.id, status: 'passed', letter: 'BB', verified: true });
  const soon = new Date(Date.now() + 3 * 864e5).toISOString().slice(0, 10);
  await backendPost(`${u}/exam`, { title: 'MAT101 Final', course_id: c1.id, kind: 'final', date: soon, weight: 60 });
  await backendPost(`${u}/topic`, { title: 'İntegral', course_id: c1.id, status: 'learning' });
  const p = prog.id;
  return studioVisit(['university', `university/${p}/overview`, `university/${p}/catalog`, `university/${p}/grades`, `university/${p}/plan`,
    `university/${p}/import`, `university/${p}/rules`, 'exams'], async (page) => {
    await page.evaluate((x) => { location.hash = `#/university/${x}/plan`; }, p);
    await page.waitForFunction(() => [...document.querySelectorAll('#view button')].some((b) => b.textContent === 'Planla'), { timeout: 10000, polling: 200 });
    await clickButton(page, 'Planla');
    await page.waitForFunction(() => /Temel plan/.test(document.getElementById('view').textContent), { timeout: 15000, polling: 200 });
    const planText = await page.$eval('#view', (e) => e.textContent);
    expect(/MAT102/.test(planText) && /SENARYO/.test(planText), 'plan output missing', planText.slice(0, 300));
    await page.evaluate((x) => { location.hash = `#/university/${x}/overview`; }, p);
    await page.waitForFunction(() => document.querySelector('#view .big') && /GNO \(hesaplandı\)/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    const gpa = await page.$eval('#view .big', (e) => e.textContent);
    expect(gpa === '3', 'GPA card shows the computed CGPA', gpa);
    await page.evaluate(() => { location.hash = '#/exams'; });
    await page.waitForFunction(() => /Yaklaşan sınavlar/.test(document.getElementById('view').textContent) && /MAT101 Final/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    return { gpa, planned: true };
  });
};

S.studio_os_labs = async () => {
  // V1.2–V1.5 pages: math (MathML + verification), robotics, knowledge graph (SVG), research
  const routes = ['math/calc', 'math/ode', 'math/linalg', 'math/stats', 'math/control', 'math/eng', 'math/practice', 'math/saved',
    'robotics/overview', 'robotics/kinematics', 'robotics/planning', 'robotics/estimation', 'robotics/control', 'robotics/scenarios',
    'robotics/exercises', 'robotics/ros', 'graph', 'research/papers', 'research/ask', 'research/projects', 'research/net', 'research/export'];
  await backendPost('/api/os/graph/seed', {});
  return studioVisit(routes, async (page) => {
    await page.evaluate(() => { location.hash = '#/math/calc'; });
    await page.waitForFunction(() => [...document.querySelectorAll('#view button')].some((b) => b.textContent === 'Hesapla'), { timeout: 10000, polling: 200 });
    await page.evaluate(() => {
      const sel = document.querySelector('#view select'); sel.value = 'diff';
      document.querySelector('#view input.wide').value = 'x^3*sin(x)';
    });
    await clickButton(page, 'Hesapla');
    await page.waitForFunction(() => /Doğrulandı/.test(document.getElementById('view').textContent), { timeout: 30000, polling: 250 });
    const mathml = await page.evaluate(() => document.querySelectorAll('#view math').length);
    expect(mathml >= 1, 'MathML result not rendered', { mathml });
    await page.evaluate(() => { location.hash = '#/math/control'; });
    await page.waitForFunction(() => [...document.querySelectorAll('#view button')].some((b) => /^Analiz/.test(b.textContent)), { timeout: 10000, polling: 200 });
    await page.evaluate(() => [...document.querySelectorAll('#view button')].find((b) => /^Analiz/.test(b.textContent)).click());
    await page.waitForFunction(() => document.querySelectorAll('#view svg.chart path.series').length >= 3, { timeout: 30000, polling: 250 });
    await page.evaluate(() => { location.hash = '#/graph'; });
    await page.waitForFunction(() => document.querySelectorAll('#view svg.kg g.kg-node').length >= 6, { timeout: 10000, polling: 200 });
    const nodes = await page.evaluate(() => document.querySelectorAll('#view svg.kg g.kg-node').length);
    await page.evaluate(() => document.querySelector('#view svg.kg g.kg-node').dispatchEvent(new MouseEvent('click', { bubbles: true })));
    await page.waitForFunction(() => /Kaynak kanıtları/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    await page.setViewport({ width: 390, height: 800 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth <= 392);
    await page.setViewport({ width: 1280, height: 860 });
    expect(overflow, 'mobile horizontal overflow on graph page');
    return { mathml, nodes, mobile_ok: overflow };
  });
};

S.studio_os_work = async () => {
  // V1.6–V1.9 pages: mentor, hardware, projects, venture, career, portfolio
  const p = await backendPost('/api/os/projects/e/project', { title: 'E2E sentetik robot', tags: ['ros2'] });
  await backendPost('/api/os/projects/e/risk', { title: 'Batarya ısınması', project_id: p.id, likelihood: 4, impact: 5 });
  await backendPost('/api/os/hardware/e/item', { title: 'Sentetik LiDAR', category: 'lidar', quantity: 1 });
  const routes = ['mentor/session', 'mentor/challenge', 'mentor/exam', 'mentor/interview', 'mentor/code', 'mentor/stats',
    'hardware/inventory', 'hardware/calc', 'projects', `projects/${p.id}/dashboard`, `projects/${p.id}/risk`, `projects/${p.id}/fmea`,
    'venture', 'career/competencies', 'career/posting', 'career/self', 'portfolio'];
  return studioVisit(routes, async (page) => {
    await page.evaluate(() => { location.hash = '#/mentor/challenge'; });
    await page.waitForFunction(() => [...document.querySelectorAll('#view button')].some((b) => b.textContent === 'Yeni görev'), { timeout: 10000, polling: 200 });
    await clickButton(page, 'Yeni görev');
    await page.waitForFunction(() => /İstenen:/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    await page.evaluate(() => { location.hash = '#/hardware/calc'; });
    await page.waitForFunction(() => [...document.querySelectorAll('#view button')].some((b) => b.textContent === 'Hesapla'), { timeout: 10000, polling: 200 });
    await clickButton(page, 'Hesapla');
    await page.waitForFunction(() => /Tasarım riski kontrolleri|Formüller/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    // fast navigation must not let a slow page draw over the next one
    await page.evaluate(() => { location.hash = '#/career/competencies'; location.hash = '#/projects'; });
    await page.waitForFunction(() => document.getElementById('title').textContent === 'Proje merkezi' && /E2E sentetik robot/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    await new Promise((r) => setTimeout(r, 800));
    const still = await page.evaluate(() => /E2E sentetik robot/.test(document.getElementById('view').textContent) && !/Kanıt puanı/.test(document.getElementById('view').textContent));
    expect(still, 'a previous page rendered over the current one');
    return { fast_nav_ok: still };
  });
};

S.studio_os_v2 = async () => {
  // V2.0: the 22-section navigation, Today, tasks, assistant, knowledge hub, system pages, XSS safety
  const prog = await backendPost('/api/os/university/e/program', { title: 'E2E program' });
  const c = await backendPost('/api/os/university/e/course', { title: '<img src=x onerror="window.__xss=1">', program_id: prog.id, code: 'XSS101' });
  const soon = new Date(Date.now() + 2 * 864e5).toISOString().slice(0, 10);
  await backendPost('/api/os/university/e/exam', { title: '<script>window.__xss=2</script>Vize', course_id: c.id, kind: 'midterm', date: soon, weight: 40 });
  const routes = ['today', 'tasks/day', 'tasks/week', 'tasks/month', 'assistant', 'knowledge', 'resources', 'queue', 'audit', 'notifications', 'backup', 'exams', 'university'];
  return studioVisit(routes, async (page) => {
    const nav = await page.evaluate(() => ({ main: document.querySelectorAll('.side a:not(.sub)').length, sub: document.querySelectorAll('.side a.sub').length }));
    expect(nav.main === 22, 'navigation must have 22 main sections', nav);
    await page.evaluate(() => { location.hash = '#/today'; });
    await page.waitForFunction(() => /Günün önerileri/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    await page.evaluate(() => [...document.querySelectorAll('#view button')].find((b) => b.textContent === 'Göreve ekle').click());
    await page.waitForFunction(() => /görevde/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    await page.evaluate(() => { location.hash = '#/knowledge'; });
    await page.waitForSelector('#view input[type=search]');
    await page.type('#view input[type=search]', 'Vize');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => /Engineering OS kayıtları \(\d+\)/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    await page.evaluate(() => { location.hash = '#/university'; });
    await page.waitForFunction(() => /GNO/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    const xss = await page.evaluate(() => ({ flag: window.__xss || 0, imgs: document.querySelectorAll('#view img').length, scripts: document.querySelectorAll('#view script').length }));
    expect(xss.flag === 0 && xss.imgs === 0 && xss.scripts === 0, 'stored XSS payload executed or rendered as HTML', xss);
    const bell = await page.$eval('#bell', (e) => e.textContent);
    return { nav, xss, bell };
  });
};

S.studio_usability = async () => {
  // v2.0.1: all 22 sections — accessible names, no horizontal overflow on a phone, unsaved-form guard,
  // field-level validation messages, global search
  return studioVisit(['today'], async (page) => {
    const sections = await page.evaluate(() => [...document.querySelectorAll('.side a:not(.sub)')].map((a) => a.getAttribute('href').slice(2)));
    expect(sections.length === 22, 'expected 22 sections', sections);
    const issues = [];
    await page.setViewport({ width: 390, height: 800 });
    for (const sec of sections) {
      await page.evaluate((x) => { location.hash = `#/${x}`; }, sec);
      await page.waitForFunction(() => !/Yükleniyor…/.test(document.getElementById('view').textContent) && document.getElementById('view').children.length, { timeout: 20000, polling: 200 }).catch(() => issues.push(`${sec}: timeout`));
      const r = await page.evaluate(() => {
        const named = (el) => el.getAttribute('aria-label') || el.getAttribute('title') || (el.id && document.querySelector(`label[for="${el.id}"]`)) || el.closest('label');
        const ctrls = [...document.querySelectorAll('#view input:not([type=hidden]), #view select, #view textarea, header input')].filter((el) => !named(el));
        const btns = [...document.querySelectorAll('#view button, header button')].filter((b) => !(b.textContent.trim() || b.getAttribute('aria-label')));
        const wide = document.documentElement.scrollWidth > 392
          ? [...document.querySelectorAll('#view *')].filter((e) => e.getBoundingClientRect().right > 392 && !e.closest('.tablewrap, pre'))
            .slice(-1).map((e) => `${e.tagName.toLowerCase()}.${e.className} ${Math.round(e.getBoundingClientRect().right)}px "${(e.textContent || '').slice(0, 40)}"`)[0] : null;
        return { unnamed: ctrls.map((c) => c.outerHTML.slice(0, 80)), emptyButtons: btns.length, overflow: wide,
          err: !!document.querySelector('#view .state.err') };
      });
      if (r.unnamed.length) issues.push(`${sec}: unnamed controls ${r.unnamed.slice(0, 2).join(' | ')}`);
      if (r.emptyButtons) issues.push(`${sec}: ${r.emptyButtons} buttons without a name`);
      if (r.overflow) issues.push(`${sec}: horizontal overflow at 390px (${r.overflow})`);
      if (r.err) issues.push(`${sec}: error state`);
    }
    await page.setViewport({ width: 1280, height: 860 });
    // field-level validation + unsaved-form guard on the university program form
    // empty university -> "+ Program"; with a program (earlier scenarios) -> its catalog tab ("+ Ders")
    const addBtn = () => [...document.querySelectorAll('#view button')].some((b) => /^\+ /.test(b.textContent));
    await page.evaluate(() => { location.hash = '#/university'; });
    await page.waitForFunction(() => [...document.querySelectorAll('#view button')].some((b) => /^\+ /.test(b.textContent))
      || document.querySelector('#view .tabs a[href$="/catalog"]'), { timeout: 10000, polling: 200 }); // no eval: Studio CSP
    if (!(await page.evaluate(addBtn))) {
      await page.evaluate(() => { location.hash = document.querySelector('#view .tabs a[href$="/catalog"]').getAttribute('href'); });
      await page.waitForFunction(addBtn, { timeout: 10000, polling: 200 });
    }
    const formHash = await page.evaluate(() => location.hash);
    await page.evaluate(() => [...document.querySelectorAll('#view button')].find((b) => /^\+ /.test(b.textContent)).click());
    await page.waitForSelector('#view .form');
    await page.evaluate(() => [...document.querySelectorAll('#view .form button')].find((b) => b.textContent === 'Ekle').click());
    await page.waitForFunction(() => [...document.querySelectorAll('#view .field-err')].some((e) => e.textContent.trim()), { timeout: 10000, polling: 200 });
    const fieldErr = await page.evaluate(() => { const e = [...document.querySelectorAll('#view .field-err')].find((x) => x.textContent.trim()); return { text: e.textContent, invalid: !!document.querySelector('#view [aria-invalid="true"]') }; });
    await page.type('#view .form input[type=text]', 'Yarım kalan program');
    let dialog = null;
    page.once('dialog', async (d) => { dialog = d.message(); await d.dismiss(); });
    await page.evaluate(() => { location.hash = '#/today'; });
    await new Promise((r) => setTimeout(r, 500));
    const stayed = await page.evaluate((hash) => location.hash === hash && !!document.querySelector('#view .form[data-dirty="1"]'), formHash);
    // global search from the header
    page.once('dialog', async (d) => { await d.accept(); });
    await page.evaluate(() => { document.querySelector('#view .form').dataset.dirty = '0'; });
    await page.type('#gsearch', 'program');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => /Engineering OS kayıtları \(\d+\)/.test(document.getElementById('view').textContent), { timeout: 10000, polling: 200 });
    const details = { sections: sections.length, issues, fieldErr, dialog, stayed, formHash };
    expect(issues.length === 0, 'usability issues', details);
    expect(fieldErr.text && fieldErr.invalid, 'no field-level validation message', details);
    expect(dialog && stayed, 'unsaved form guard did not stop navigation', details);
    return details;
  }, { allow: [/^HTTP 422 http:\/\/127\.0\.0\.1:\d+\/api\/os\/university\/e\/(program|course)$/, /status of 422 \(Unprocessable/] }); // the empty-form submit is deliberate
};

S.ollama_down_and_recovery = async () => {
  if (REAL) return { skipped: 'real model mode' };
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await clearAllCaches();
  await fakeControl({ mode: 'refuse' });
  await seek(36.3);
  await play();
  const downSamples = await sample(4000);
  const st = await backendApi('/api/status');
  const errors = downSamples.filter((x) => x.state === 'error' && x.en && !x.tr);
  const shownTr = downSamples.filter((x) => x.tr && x.tr !== '…');
  await fakeControl({ mode: 'ok', delay_ms: 150 });
  await sleep(6500); // error cooldown (5 s) then retry on next caption
  const a = await analyse(await sample(3000));
  const down = { errorFrames: errors.length, translatedFrames: shownTr.length, example: errors[0] };
  expect(errors.length > 0 && shownTr.length === 0, 'expected English-only fallback while Ollama is down', down);
  expect(st.ollama && typeof st.ollama.reachable === 'boolean', 'status endpoint broken', st);
  expect(a.translatedCues >= 1 && a.wrongTr === 0, 'did not recover after Ollama came back', a);
  return { whileDown: down, recovered: a };
};

S.backend_down_and_recovery = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(2002);
  await clearAllCaches();
  await stopBackend();
  await seek(30.1);
  await play();
  const downSamples = await sample(4000);
  const pageOk = await ctx.page.evaluate(() => !!document.getElementById('ult-overlay-root'));
  const errors = downSamples.filter((x) => x.state === 'error' && x.en && !x.tr);
  const shownTr = downSamples.filter((x) => x.tr && x.tr !== '…');
  await startBackend();
  await seek(36.1);
  await sleep(6500);
  const a = await analyse(await sample(3000));
  const down = { errorFrames: errors.length, translatedFrames: shownTr.length, example: errors[0] };
  expect(pageOk && errors.length > 0 && shownTr.length === 0, 'expected English-only fallback while backend is down', down);
  expect(a.translatedCues >= 1 && a.wrongTr === 0, 'did not recover after backend restart', a);
  return { whileDown: down, recovered: a };
};

S.cache_effect = async () => {
  await resetSettings({ displayMode: 'dual', prefetch: false });
  await fakeControl({ delay_ms: 600 });
  await openLecture(1001);
  await clearAllCaches();
  await seek(0.3);
  await play();
  const cold = await analyse(await sample(7000));
  const before = await backendApi('/api/cache/stats'); // after analyse(): its lookups are excluded
  await openLecture(1001); // reload: page-level store is gone, worker + backend caches remain
  await ctx.worker.evaluate(() => state.cache.clear()); // force the backend cache path
  await seek(0.3);
  await play();
  const warmSamples = await sample(7000);
  const after = await backendApi('/api/cache/stats'); // before analyse() adds its own lookups
  const warm = await analyse(warmSamples);
  await fakeControl({ delay_ms: 150 });
  await resetSettings({ displayMode: 'dual' });
  const out = { coldP50: cold.latencyP50, coldP95: cold.latencyP95, warmP50: warm.latencyP50, warmP95: warm.latencyP95,
    backendHitsDelta: (after.hits_memory + after.hits_sqlite) - (before.hits_memory + before.hits_sqlite),
    entries: after.entries, modelDelayMs: 600 };
  expect(cold.wrongTr === 0 && warm.wrongTr === 0, 'wrong translation', { cold, warm });
  expect(out.coldP50 >= (REAL ? 250 : 600) && out.coldP50 > 5 * out.warmP50, 'first pass should pay the model latency', out);
  expect(out.warmP50 !== null && out.warmP50 < 150 && out.backendHitsDelta >= 2, 'second pass should come from cache', out);
  return out;
};

S.popup_ui = async () => {
  const popup = await ctx.browser.newPage();
  try {
  await popup.setViewport({ width: 360, height: 760 });
  await popup.goto(`chrome-extension://${EXT_ID}/popup.html`);
  await sleep(2500);
  const state = await popup.evaluate(() => ({
    backend: document.querySelector('#st-backend small').textContent,
    model: document.querySelector('#st-model small').textContent,
    latency: document.querySelector('#st-latency small').textContent,
    cache: document.querySelector('#st-cache small').textContent,
    alertHidden: document.getElementById('alert').hidden,
  }));
  fs.mkdirSync(path.join(ROOT, 'docs/screenshots'), { recursive: true });
  await popup.screenshot({ path: path.join(ROOT, 'docs/screenshots/popup.png'), fullPage: true });
  await popup.click('#displayMode button[data-value="tr"]');
  await sleep(400);
  const stored = await ctx.worker.evaluate(async () => (await chrome.storage.local.get('settings')).settings.displayMode);
  await ctx.page.bringToFront();
  const overlayMode = await ctx.page.$eval('#ult-overlay-root', (r) => r.dataset.mode);
  await resetSettings({ displayMode: 'dual' });
  expect(state.backend.startsWith('bağlı'), 'popup does not show backend connected', state);
  expect(/qwen3:8b/.test(state.model), 'popup does not show the model', state);
  expect(stored === 'tr' && overlayMode === 'tr', 'popup setting not applied live', { stored, overlayMode });
  return Object.assign(state, { stored, overlayMode });
  } finally {
    await popup.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
};

S.screenshot_overlay = async () => {
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001);
  await seek(12.2);
  await play();
  await sleep(2000);
  await pause();
  await ctx.page.screenshot({ path: path.join(ROOT, 'docs/screenshots/overlay_mock_player.png') });
  return { saved: 'docs/screenshots/overlay_mock_player.png' };
};

// ------------------------------------------------------------------ main
// ------------------------------------------------- v0.3.0: Whisper (ASR)
// Real faster-whisper on CPU (base.en) runs in the E2E backend; the audio is an
// open-licensed lecture excerpt (tests/audio, gitignored). The tab-capture API
// itself is replaced by an <audio> element in the TEST COPY of the extension:
// real chrome.tabCapture on udemy.com stays MANUAL_REQUIRED.
function e2eSpeechFixture() {
  const mf = path.join(ROOT, 'tests/audio/manifest.json');
  if (!fs.existsSync(mf)) return null;
  const items = JSON.parse(fs.readFileSync(mf, 'utf8')).items || [];
  const fix = (id, ext) => path.join(ROOT, 'tests/audio/fixtures', `${id}.${ext}`);
  const it = items.find((x) => x.e2e && fs.existsSync(fix(x.id, 'wav')) && fs.existsSync(fix(x.id, 'json')));
  if (!it) return null;
  const meta = JSON.parse(fs.readFileSync(fix(it.id, 'json'), 'utf8'));
  const SECONDS = 40; // the mock video is 60 s long
  if (!ctx.audioDir) ctx.audioDir = fs.mkdtempSync(path.join(ctx.tmp, 'audio-'));
  const out = path.join(ctx.audioDir, `${it.id}.wav`);
  if (!fs.existsSync(out)) {
    const r = require('child_process').spawnSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-t', String(SECONDS),
      '-i', fix(it.id, 'wav'), '-c:a', 'pcm_s16le', out]);
    if (r.status !== 0) return null;
  }
  const reference = meta.cues.filter((c) => c.start < SECONDS).map((c) => c.text).join(' ');
  return { id: it.id, reference, cues: meta.cues.filter((c) => c.start < SECONDS),
    url: `http://127.0.0.1:${PORTS.site}/fixture-audio/${it.id}.wav` };
}

/** Offset between a Whisper cue's video time and the reference time of its first words
 * (linear position inside the reference caption). v0 = video time when the audio started. */
function syncOffsets(cues, refCues, v0) {
  const words = (t) => String(t).toLowerCase().replace(/[^a-z0-9' ]+/g, ' ').split(/\s+/).filter(Boolean);
  const ref = refCues.map((c) => ({ ...c, w: words(c.text) }));
  const offs = [];
  for (const c of cues) {
    const head = words(c.text).slice(0, 3);
    if (head.length < 3) continue;
    for (const r of ref) {
      const i = r.w.findIndex((_, k) => head.every((h, j) => r.w[k + j] === h));
      if (i < 0) continue;
      const expected = v0 + r.start + (i / Math.max(1, r.w.length)) * (r.end - r.start);
      offs.push(Math.round((c.start - expected) * 100) / 100);
      break;
    }
  }
  const abs = offs.map(Math.abs).sort((a, b) => a - b);
  return { matched: offs.length, of: cues.length, offsets: offs, medianAbsS: abs.length ? abs[Math.floor(abs.length / 2)] : null,
    maxAbsS: abs.length ? abs[abs.length - 1] : null };
}

async function asrBackendReady() {
  const st = await backendApi('/api/asr/status');
  if (!st.available) return 'faster-whisper not installed (./install.sh --asr)';
  if (!(st.installed_models || []).includes('base.en')) return 'Whisper base.en not downloaded';
  return null;
}

async function asrFromPopup(tab, body) {
  return withPopup(`?tab=${tab}`, (popup) => popup.evaluate((b) => chrome.runtime.sendMessage(b), body));
}

async function asrSnapshot() {
  return {
    worker: await ctx.worker.evaluate(async () => ({ status: asrStatus(), badge: await chrome.action.getBadgeText({}),
      offscreen: await chrome.offscreen.hasDocument() })),
    backend: await backendApi('/api/asr/status'),
    indicator: await ctx.page.$eval('#ult-overlay-root', (r) => ({ asr: r.dataset.asr || '',
      badge: getComputedStyle(r, '::before').content })),
  };
}

S.whisper_consent_and_optional_permissions = async () => {
  const shipped = JSON.parse(fs.readFileSync(path.join(ROOT, 'extension/manifest.json'), 'utf8'));
  expect(!shipped.permissions.includes('tabCapture') && !shipped.permissions.includes('offscreen'),
    'shipped manifest must not request tab capture up front', shipped.permissions);
  expect(['tabCapture', 'offscreen'].every((x) => shipped.optional_permissions.includes(x)),
    'tabCapture/offscreen must be optional permissions', shipped.optional_permissions);
  const defaults = fs.readFileSync(path.join(ROOT, 'extension/lib/defaults.js'), 'utf8');
  expect(defaults.includes('ULT.TEST_AUDIO = false;'), 'shipped build must keep the test audio hook off');
  // A lecture WITHOUT captions: nothing may start capturing by itself.
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=none');
  await seek(0.4);
  await play();
  await sleep(6000);
  const snap = await asrSnapshot();
  const tabCap = await ctx.worker.evaluate(() => chrome.permissions.contains({ permissions: ['tabCapture'] }));
  expect(!snap.worker.status.active && !snap.worker.offscreen && snap.worker.badge === '', 'Whisper started without the user', snap.worker);
  expect(Object.keys(snap.backend.sessions || {}).length === 0, 'backend has an ASR session nobody started', snap.backend.sessions);
  expect(snap.indicator.asr === '' && snap.indicator.badge === 'none', 'recording indicator visible while idle', snap.indicator);
  expect(tabCap === false, 'tabCapture must not be granted until the user allows it');
  await pause();
  return { idle: true, tabCaptureGranted: tabCap };
};

S.whisper_transcribes_captionless_lecture = async () => {
  const why = await asrBackendReady();
  if (why) return { skipped: why };
  const fx = e2eSpeechFixture();
  if (!fx) return { skipped: 'no speech fixture (python tools/fetch_test_audio.py)' };
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001, '?captions=none');
  await seek(0);
  await play();
  const tab = await lectureTabId();
  const t0 = Date.now();
  const r = await asrFromPopup(tab, { type: 'asrStart', tabId: tab, model: 'base.en', device: 'cpu', testUrl: fx.url });
  expect(r && r.ok, 'asrStart failed', r);
  const v0 = await ctx.page.evaluate(() => window.__mockPlayer.video.currentTime); // test audio starts ≈ now
  const started = await asrSnapshot();
  expect(started.worker.status.active && started.worker.badge === 'REC' && started.worker.offscreen, 'REC state missing', started.worker);
  expect(/Whisper base\.en/.test(started.indicator.asr) && /Whisper/.test(started.indicator.badge),
    'visible recording indicator missing on the video', started.indicator);
  // Wait for translated Whisper captions in the overlay.
  const seen = [];
  let firstOverlayMs = null;
  while (Date.now() - t0 < 38000) {
    const o = await ctx.page.evaluate(() => ({ en: (document.querySelector('#ult-overlay-root .ult-en') || {}).textContent || '',
      tr: (document.querySelector('#ult-overlay-root .ult-tr') || {}).textContent || '', source: document.querySelector('#ult-overlay-root').dataset.source }));
    const last = seen[seen.length - 1];
    if (o.source === 'whisper' && o.en && (!last || last.en !== o.en)) {
      if (firstOverlayMs == null) firstOverlayMs = Date.now() - t0;
      seen.push(o);
    } else if (last && o.en === last.en && o.tr) last.tr = o.tr; // translation arrives after the English line
    await sleep(250);
  }
  const popupText = await withPopup(`?tab=${tab}`, async (popup) => { await sleep(1500); return popup.$eval('#asr-status', (e) => e.textContent); });
  const during = await asrSnapshot();
  const sync = syncOffsets(during.worker.status.recentCues || [], fx.cues, v0);
  const stop = await asrFromPopup(tab, { type: 'asrStop' });
  await sleep(800);
  const after = await asrSnapshot();
  await pause();
  const heard = seen.map((x) => x.en).join(' ').toLowerCase();
  const refWords = new Set(fx.reference.toLowerCase().replace(/[^a-z0-9' ]+/g, ' ').split(/\s+/).filter((w) => w.length > 3));
  const hits = [...new Set(heard.replace(/[^a-z0-9' ]+/g, ' ').split(/\s+/))].filter((w) => refWords.has(w)).length;
  const details = { fixture: fx.id, overlayCues: seen.length, firstOverlayMs, firstCueMs: during.worker.status.firstCueMs,
    chunks: during.worker.status.chunks, asrCues: during.worker.status.cues, lastLatencyMs: during.worker.status.lastLatencyMs,
    backend: { device: during.backend.device, rtf: during.backend.counters && during.backend.counters.rtf },
    refWordHits: hits, popup: popupText, sample: seen.slice(0, 2), sync };
  expect(seen.length >= 3, 'too few Whisper captions in the overlay', details);
  expect(seen.every((x) => x.tr && x.tr.startsWith(REAL ? '' : '[TR]')), 'Whisper captions must be translated', details);
  expect(hits >= 8, 'recognised text does not match the reference transcript', details);
  expect(/base\.en/.test(popupText), 'popup does not show Whisper status', details);
  // audio/video sync: cue time (video clock) vs. where its first words are in the reference
  expect(sync.matched >= 3 && sync.medianAbsS <= 1.5 && sync.maxAbsS <= 3.5, 'Whisper cues are not in sync with the video', details);
  expect(stop && stop.ok && !after.worker.status.active && after.worker.badge === '' && !after.worker.offscreen,
    'stop did not end capture', after.worker);
  expect(after.indicator.asr === '' && Object.keys(after.backend.sessions || {}).length === 0, 'indicator/session left after stop', after);
  return details;
};

S.whisper_idle_while_real_captions_exist = async () => {
  const why = await asrBackendReady();
  if (why) return { skipped: why };
  const fx = e2eSpeechFixture();
  if (!fx) return { skipped: 'no speech fixture' };
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001); // normal DOM captions
  await seek(0.4);
  await play();
  await sleep(3500);
  const tab = await lectureTabId();
  const r = await asrFromPopup(tab, { type: 'asrStart', tabId: tab, model: 'base.en', device: 'cpu', testUrl: fx.url });
  expect(r && r.ok, 'asrStart failed', r);
  await sleep(9000);
  const snap = await asrSnapshot();
  const src = await ctx.page.$eval('#ult-overlay-root', (e) => e.dataset.source);
  await asrFromPopup(tab, { type: 'asrStop' });
  await pause();
  const sess = Object.values(snap.backend.sessions || {})[0] || {};
  const details = { chunks: snap.worker.status.chunks, waiting: snap.worker.status.waitingForCaptions,
    backendChunks: sess.chunks, overlaySource: src };
  expect(snap.worker.status.chunks >= 3, 'audio chunks did not arrive', details);
  details.sourceState = snap.worker.status.sourceState;
  details.sent = snap.worker.status.sentChunks;
  expect(snap.worker.status.sourceState === 'NATIVE_ACTIVE' && !sess.chunks && !snap.worker.status.sentChunks,
    'Whisper worked although real captions were available', details);
  expect(src === 'dom', 'overlay should keep using the real captions', details);
  return details;
};

S.whisper_takes_over_when_captions_vanish_and_hands_back = async () => {
  // Native captions → captions switched off mid-lesson (speech continues) → Whisper
  // after the hysteresis → captions back → native again. Few owner switches.
  const why = await asrBackendReady();
  if (why) return { skipped: why };
  const fx = e2eSpeechFixture();
  if (!fx) return { skipped: 'no speech fixture' };
  await resetSettings({ displayMode: 'dual' });
  await openLecture(1001); // DOM captions over the video
  await seek(0.4);
  await play();
  await sleep(3000);
  const tab = await lectureTabId();
  const r = await asrFromPopup(tab, { type: 'asrStart', tabId: tab, model: 'base.en', device: 'cpu', testUrl: fx.url });
  expect(r && r.ok, 'asrStart failed', r);
  const timeline = [];
  const t0 = Date.now();
  const probe = async (phase) => {
    const st = await ctx.worker.evaluate(() => asrStatus());
    const src = await ctx.page.$eval('#ult-overlay-root', (e) => e.dataset.source || '');
    timeline.push({ ms: Date.now() - t0, phase, state: st.sourceState, owner: st.owner, src });
  };
  const until = async (ms, phase) => { const end = Date.now() + ms; while (Date.now() < end) { await probe(phase); await sleep(1000); } };
  await until(6000, 'native');
  await ctx.page.evaluate(() => window.__mockSetPlacement('none')); // the user turns captions off
  await until(16000, 'off');
  await ctx.page.evaluate(() => window.__mockSetPlacement('over'));
  await until(12000, 'back');
  const st = await ctx.worker.evaluate(() => asrStatus());
  await asrFromPopup(tab, { type: 'asrStop' });
  await pause();
  const phase = (p) => timeline.filter((x) => x.phase === p);
  const firstWhisper = phase('off').find((x) => x.state === 'WHISPER_ACTIVE');
  const tookOverMs = firstWhisper ? firstWhisper.ms - phase('off')[0].ms : null;
  const backNative = phase('back').find((x) => x.state === 'NATIVE_ACTIVE');
  const details = { tookOverMs, handedBackMs: backNative ? backNative.ms - phase('back')[0].ms : null,
    ownerSwitches: st.ownerSwitches, cues: st.cues, transitions: st.transitions, timeline };
  expect(phase('native').every((x) => x.state !== 'WHISPER_ACTIVE'), 'Whisper active while captions were shown', details);
  expect(firstWhisper && tookOverMs <= 14000, 'Whisper did not take over after the captions disappeared', details);
  expect(phase('off').some((x) => x.src === 'whisper'), 'overlay never showed Whisper captions', details);
  expect(backNative, 'source not handed back to native captions', details);
  expect(phase('back').slice(-3).every((x) => x.state === 'NATIVE_ACTIVE' && x.src !== 'whisper'), 'source flapped after captions returned', details);
  expect(st.ownerSwitches <= 2, 'too many source switches', details);
  return details;
};

// --------------------------------------------- v0.5.0: other platforms
// Pages below are LOCAL MOCKS. The YouTube markup is an assumption (not verified
// on youtube.com); real platforms are MANUAL_REQUIRED.

/** Sample overlay vs. the caption the page itself shows (nativeFn runs in the page). */
async function sampleGeneric(page, ms, nativeFn) {
  return page.evaluate((duration, fnSrc) => new Promise((resolve) => {
    const native = new Function(`return (${fnSrc})();`); // eslint-disable-line no-new-func
    const out = [];
    const t0 = performance.now();
    const read = () => {
      const root = document.getElementById('ult-overlay-root');
      const en = root && root.querySelector('.ult-en');
      const tr = root && root.querySelector('.ult-tr');
      out.push({ t: performance.now() - t0, native: native() || '', en: en && !en.hidden ? en.textContent : '',
        tr: tr && !tr.hidden ? tr.textContent : '', strategy: root ? root.dataset.strategy || '' : '', source: root ? root.dataset.source || '' : '' });
      if (performance.now() - t0 < duration) requestAnimationFrame(read); else resolve(out);
    };
    requestAnimationFrame(read);
  }), ms, nativeFn.toString());
}

async function judge(samples) {
  const shown = new Map(); // caption → translation seen for it
  let wrong = 0;
  for (const s of samples) {
    const n = norm(s.native);
    if (!s.tr || s.tr === '…') continue;
    const exp = n ? await expectedFor(n) : null;
    if (s.tr !== exp) wrong++; else shown.set(n, s.tr);
  }
  return { frames: samples.length, translatedCaptions: shown.size, wrongFrames: wrong,
    sources: [...new Set(samples.map((s) => s.source).filter(Boolean))], strategies: [...new Set(samples.map((s) => s.strategy).filter(Boolean))] };
}

async function lessonByCourse(slug) {
  const lessons = await libraryLessons();
  return lessons.find((l) => l.course_slug === slug) || null;
}

S.platform_manifest_permissions = async () => {
  const mf = JSON.parse(fs.readFileSync(path.join(ROOT, 'extension/manifest.json'), 'utf8'));
  const details = { permissions: mf.permissions, host: mf.host_permissions, optional: mf.optional_host_permissions,
    matches: mf.content_scripts.flatMap((c) => c.matches) };
  expect(JSON.stringify(mf.host_permissions) === JSON.stringify(['http://127.0.0.1:17841/*']), 'only the local backend may be a granted host', details);
  expect(JSON.stringify(details.matches) === JSON.stringify(['https://*.udemy.com/*']), 'content scripts are declared for Udemy only', details);
  expect(!mf.permissions.includes('tabs') && !mf.permissions.includes('<all_urls>') && !details.host.includes('<all_urls>'), 'no broad permission at install', details);
  expect(['https://www.youtube.com/*', 'https://www.coursera.org/*'].every((x) => mf.optional_host_permissions.includes(x)), 'YouTube/Coursera must be optional', details);
  const granted = await ctx.worker.evaluate(() => chrome.permissions.getAll());
  expect(!(granted.origins || []).some((o) => /youtube|coursera|\*:\/\/\*|https:\/\/\*\//.test(o)), 'optional sites granted without the user', granted);
  const registered = await ctx.worker.evaluate(() => chrome.scripting.getRegisteredContentScripts());
  expect(registered.length === 0, 'site scripts registered without a granted site', registered);
  return Object.assign(details, { registered: registered.length });
};

S.platform_popup_site_section = async () => {
  await openLecture(1001);
  const tab = await lectureTabId();
  const read = (url) => withPopup(`?tab=${tab}&url=${encodeURIComponent(url)}`, async (popup) => {
    await popup.waitForFunction(() => document.getElementById('site-status').textContent !== '…', { timeout: 5000 });
    return popup.evaluate(() => ({ status: document.getElementById('site-status').textContent,
      button: document.getElementById('btn-site').hidden ? null : document.getElementById('btn-site').textContent }));
  });
  const yt = await read('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
  const udemy = await read('https://www.udemy.com/course/x/learn/lecture/1');
  const other = await read('https://lms.example.edu/video/42');
  const local = await read(`chrome-extension://${EXT_ID}/player.html`);
  const details = { yt, udemy, other, local };
  expect(/^YouTube: kapalı/.test(yt.status) && yt.button === 'Bu sitede etkinleştir' && yt.status.includes('https://www.youtube.com/*'), 'YouTube must be off until the user enables it', details);
  expect(/yerleşik/.test(udemy.status) && udemy.button === null, 'Udemy is built in', details);
  expect(/^HTML5 video: kapalı/.test(other.status) && other.status.includes('https://lms.example.edu/*'), 'generic site asks for that one origin only', details);
  expect(/çalışmaz/.test(local.status) && local.button === null, 'extension pages are not "sites"', details);
  return details;
};

S.platform_generic_html5_texttrack = async () => {
  await resetSettings({ displayMode: 'dual', recordLessons: true });
  const page = ctx.page;
  await page.goto('about:blank');
  await page.goto(`http://127.0.0.1:${PORTS.site}/html5/index.html`, { waitUntil: 'load' });
  await page.waitForSelector('#ult-overlay-root', { timeout: 10000 });
  await page.evaluate(() => { const v = document.getElementById('v'); v.currentTime = 0.2; return v.play(); });
  await sleep(1500);
  const samples = await sampleGeneric(page, 9000, () => {
    const v = document.getElementById('v');
    const c = v.textTracks[0].activeCues;
    return c && c.length ? Array.from(c, (x) => x.text).join(' ') : '';
  });
  // seek + playback rate on a generic page (no SPA, plain <video>)
  await page.evaluate(() => { const v = document.getElementById('v'); v.currentTime = 9.8; v.playbackRate = 1.5; });
  await sleep(500);
  const after = await sampleGeneric(page, 4000, () => {
    const v = document.getElementById('v');
    const c = v.textTracks[0].activeCues;
    return c && c.length ? Array.from(c, (x) => x.text).join(' ') : '';
  });
  const j2 = await judge(after);
  const j = await judge(samples);
  j.afterSeekRate = j2;
  const d = await tabDiag();
  await page.evaluate(() => document.getElementById('v').pause());
  await page.goto('about:blank'); // pagehide: the lesson is uploaded
  await sleep(1500);
  const lesson = await lessonByCourse(`127.0.0.1:${PORTS.site}`);
  const details = Object.assign(j, { platform: d && d.platform, adapter: d && d.activeAdapter, lesson,
    lastUpload: d && d.lastUpload, lessonKey: d && d.lessonKey,
    allLessons: lesson ? undefined : (await libraryLessons()).map((l) => [l.platform, l.course_slug, l.external_id, l.segments]) });
  expect(j.translatedCaptions >= 3 && j.wrongFrames === 0, 'generic page captions not translated correctly', details);
  expect(j2.wrongFrames === 0 && j2.translatedCaptions >= 1, 'stale/wrong captions after seek + 1.5x rate', details);
  expect(d && d.platform === 'web' && d.activeAdapter === 'texttrack', 'generic page must use the text track', details);
  expect(lesson && lesson.platform === 'web' && lesson.segments >= 3 && /^[0-9a-f]{8}$/.test(lesson.external_id), 'generic lesson not recorded', details);
  return details;
};

S.platform_youtube_like_dom_mock = async () => {
  await resetSettings({ displayMode: 'dual', recordLessons: false });
  const page = ctx.page;
  await page.goto('about:blank');
  await page.goto(`http://127.0.0.1:${PORTS.site}/yt/watch.html?v=mockvideo1`, { waitUntil: 'load' });
  await page.waitForSelector('#ult-overlay-root', { timeout: 10000 });
  await page.evaluate(() => { const v = document.querySelector('video'); v.currentTime = 0.3; return v.play(); });
  await sleep(6000); // a DOM source needs a few changes before it is trusted
  const samples = await sampleGeneric(page, 9000, () => window.__ytShown);
  const j = await judge(samples);
  await page.evaluate(() => document.querySelector('video').pause());
  const details = Object.assign(j, { note: 'ASSUMED YouTube markup on a local page' });
  expect(j.strategies.includes('ytp') && j.translatedCaptions >= 2 && j.wrongFrames === 0, 'YouTube-style caption DOM not read', details);
  return details;
};

S.platform_local_file_player = async () => {
  await resetSettings({ displayMode: 'dual', recordLessons: true });
  const srt = path.join(ctx.tmp, 'ders_1.srt');
  const cues = [[0.5, 3.0, 'Hi everyone, and welcome back to the course.'], [3.0, 5.5, 'In this lecture we build a PID controller.'],
    [5.5, 8.0, 'The proportional term reacts to the current error.'], [8.0, 10.5, 'The integral term removes the steady-state error.'],
    [10.5, 13.0, 'The derivative term damps the oscillation.']];
  const ts = (x) => { const ms = Math.round(x * 1000); return `00:00:${String(Math.floor(ms / 1000)).padStart(2, '0')},${String(ms % 1000).padStart(3, '0')}`; };
  fs.writeFileSync(srt, cues.map(([a, b, t], i) => `${i + 1}\n${ts(a)} --> ${ts(b)}\n${t}\n`).join('\n'));
  const player = await ctx.browser.newPage();
  try {
    await player.goto(`chrome-extension://${EXT_ID}/player.html`);
    const [v] = await Promise.all([player.$('#video-file'), player.waitForSelector('#ult-overlay-root', { timeout: 10000 })]);
    await v.uploadFile(path.join(SITE, 'media/lecture1.webm'));
    await (await player.$('#sub-file')).uploadFile(srt);
    await player.waitForFunction(() => document.getElementById('video').readyState >= 2 && document.querySelector('track'), { timeout: 10000 });
    await player.evaluate(() => { const v = document.getElementById('video'); v.muted = true; v.currentTime = 0.2; return v.play(); });
    await sleep(1200);
    const samples = await sampleGeneric(player, 9000, () => {
      const t = document.getElementById('video').textTracks[0];
      const c = t && t.activeCues;
      return c && c.length ? Array.from(c, (x) => x.text).join(' ') : '';
    });
    const j = await judge(samples);
    const nativeShown = await player.evaluate(() => document.getElementById('video').textTracks[0].mode);
    await player.evaluate(() => document.getElementById('video').pause());
    await player.goto('about:blank'); // pagehide: upload
    await sleep(1500);
    const lesson = await lessonByCourse('local-files');
    const details = Object.assign(j, { trackMode: nativeShown, lesson });
    expect(j.translatedCaptions >= 3 && j.wrongFrames === 0, 'local file captions not translated', details);
    expect(nativeShown === 'hidden', 'the browser must not draw the track under our overlay', details);
    expect(lesson && lesson.platform === 'local' && lesson.title === 'lecture1.webm' && lesson.segments >= 3, 'local lesson not recorded', details);
    return details;
  } finally {
    await player.close().catch(() => {});
    await ctx.page.bringToFront().catch(() => {});
  }
};

S.auto_notes_on_lesson_leave = async () => {
  // v2.0.1: autoNotes is off in the other scenarios (test isolation); this one keeps the extension's
  // trigger covered: leaving a recorded lecture queues its notes with origin "auto". Last scenario on
  // purpose; its job is cancelled so it cannot load the GPU afterwards.
  await resetSettings({ displayMode: 'dual', autoNotes: true, recordLessons: true });
  await openLecture(2002);
  await seek(0.3);
  await ctx.page.evaluate(() => { window.__mockPlayer.video.playbackRate = 2; });
  await play();
  await sleep(14000); // 2x: about 28 s of lecture, > 8 segments (backend auto_notes_min_segments)
  await pause();
  const lesson2 = (await libraryLessons()).find((x) => x.external_id === '2002' && x.course_slug === 'mock-course');
  await ctx.page.click('#nav-1001'); // SPA lesson change: lecture 2002 is finished -> upload + autoNotes
  let job = null;
  for (let i = 0; i < 40 && !job; i++) {
    await sleep(250);
    job = (await backendApi('/api/library/notes-jobs?limit=50')).jobs.find((j) => j.lesson_id === lesson2.id && j.origin === 'auto') || null;
  }
  if (job && ['queued', 'running', 'paused'].includes(job.status)) await backendPost(`/api/library/notes/${job.id}`, {}, 'DELETE').catch(() => {});
  await resetSettings({ displayMode: 'dual' });
  const details = { segments: lesson2 && lesson2.segments, job: job && { status: job.status, origin: job.origin } };
  expect(lesson2 && lesson2.segments >= 8, 'lecture 2002 not recorded long enough for auto notes', details);
  expect(job, 'leaving the lecture did not queue its notes (origin "auto")', details);
  return details;
};

/** Start everything (static mock site, fake/real Ollama, backend, Chrome + extension).
 * Shared with tests/e2e/stability.js. */
async function setup() {
  ctx.tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ult-e2e-'));
  log('temp dir', ctx.tmp, REAL ? '(REAL qwen3:8b)' : '(fake Ollama)');
  const site = await staticServer();
  if (!REAL) {
    startProcess(path.join(ROOT, '.venv/bin/python'), [path.join(__dirname, 'fake_ollama.py'), String(PORTS.ollama)], {}, 'fake-ollama');
    await waitHttp(`http://127.0.0.1:${PORTS.ollama}/api/version`);
  }
  process.chdir(ROOT);
  await startBackend();
  ctx.token = fs.readFileSync(path.join(ctx.tmp, 'api_token'), 'utf8').trim();
  const extDir = prepareExtension();

  ctx.browser = await puppeteer.launch({
    executablePath: CHROME, headless: !HEADFUL, pipe: true, enableExtensions: true,
    userDataDir: path.join(ctx.tmp, 'profile'),
    args: ['--no-first-run', '--no-default-browser-check', '--autoplay-policy=no-user-gesture-required',
      '--window-size=1280,860', '--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
    defaultViewport: { width: 1280, height: 860 },
  });
  const id = await ctx.browser.installExtension(extDir);
  if (id !== EXT_ID) throw new Error(`unexpected extension id ${id}`);
  const swTarget = await ctx.browser.waitForTarget((t) => t.type() === 'service_worker' && t.url().includes(id));
  ctx.worker = await swTarget.worker();
  await ctx.worker.evaluate((t) => chrome.storage.local.set({ apiToken: t }), ctx.token);
  ctx.page = await ctx.browser.newPage();
  ctx.page.on('pageerror', (e) => log('pageerror', e.message));

  const meta = { chrome: await ctx.browser.version(), model: REAL ? 'qwen3:8b (real, local Ollama)' : 'fake Ollama ([TR] echo)',
    started: new Date().toISOString(), target: 'LOCAL MOCK PLAYER (not udemy.com)' };
  return { site, meta };
}

async function main() {
  const { site, meta } = await setup();
  for (const [name, fn] of Object.entries(S)) await scenario(name, fn);

  const outDir = path.join(__dirname, 'results');
  fs.mkdirSync(outDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  const file = path.join(outDir, `e2e_${REAL ? 'real_' : ''}${stamp}.json`);
  const passed = results.filter((r) => r.ok && !r.skipped).length;
  const skipped = results.filter((r) => r.skipped).length;
  fs.writeFileSync(file, JSON.stringify({ meta, passed, skipped, total: results.length, results }, null, 2));
  log(`${passed}/${results.length - skipped} scenarios passed, ${skipped} skipped -> ${path.relative(ROOT, file)}`);
  await ctx.browser.close();
  site.close();
  return results.every((r) => r.ok) ? 0 : 1;
}

function cleanup() {
  for (const c of children) { try { c.kill('SIGTERM'); } catch (_) { /* gone */ } }
  if (ctx.tmp && !process.env.E2E_KEEP_TMP) fs.rmSync(ctx.tmp, { recursive: true, force: true });
}

module.exports = { ctx, PORTS, REAL, EXT_ID, ROOT, sleep, log, setup, cleanup, openLecture, seek, play, pause, sample,
  analyse, resetSettings, setSettings, backendApi, tabDiag, lectureTabId, withPopup, asrFromPopup, asrSnapshot,
  e2eSpeechFixture, asrBackendReady, expectedFor, clearAllCaches };

if (require.main === module) {
  main().then((code) => { cleanup(); process.exit(code); }, (e) => { console.error(e); cleanup(); process.exit(2); });
}
