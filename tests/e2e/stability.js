#!/usr/bin/env node
/* Long-running local stability test (v0.4.1). LOCAL MOCK PLAYER, not udemy.com.
 *
 *   node tests/e2e/stability.js [--minutes=60] [--real-model]
 *
 * Repeats realistic viewing cycles for the given time in ONE browser session:
 * SPA lesson changes (1001 ⇄ 2002), playback-rate changes, random seeks,
 * caption placement changes, pauses (auto notes may run), and every few cycles a
 * captionless lesson with user-started Whisper (test audio stand-in).
 *
 * Checked continuously:
 *  - stale / foreign captions: every animation frame, the Turkish line must be the
 *    translation of the caption currently on screen (analyse() from run_e2e.js)
 *  - lesson data mixing: no lesson's stored transcript contains another lesson's lines
 *  - memory: backend RSS, Chrome (all processes of the test profile), page JS heap,
 *    service-worker state sizes, Ollama runner RSS, GPU VRAM → growth rate (least squares
 *    after a warm-up)
 *  - queues: backend gate busy/waiting/inflight, ASR sessions, notes tasks at idle points
 * Output: tests/e2e/results/stability_<ts>.{json,md}
 */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { execFileSync } = require('child_process');
const E = require('./run_e2e.js');

const MINUTES = Number((process.argv.find((a) => a.startsWith('--minutes=')) || '--minutes=60').slice(10));
const { ctx, sleep, log } = E;
const norm = (t) => globalThis.ULT.normalizeCueText(t);

// ------------------------------------------------------------- probes
function rssMiB(pid) {
  try {
    const m = /VmRSS:\s+(\d+)/.exec(fs.readFileSync(`/proc/${pid}/status`, 'utf8'));
    return m ? Number(m[1]) / 1024 : null;
  } catch (_) { return null; }
}
function pidsMatching(sub) {
  const out = [];
  for (const d of fs.readdirSync('/proc')) {
    if (!/^\d+$/.test(d)) continue;
    try { if (fs.readFileSync(`/proc/${d}/cmdline`, 'utf8').includes(sub)) out.push(Number(d)); } catch (_) { /* gone */ }
  }
  return out;
}
function vramUsed() {
  try {
    return Number(execFileSync('nvidia-smi', ['--query-gpu=memory.used,temperature.gpu', '--format=csv,noheader,nounits'],
      { encoding: 'utf8' }).split(',')[0]);
  } catch (_) { return null; }
}
function gpuTemp() {
  try {
    return Number(execFileSync('nvidia-smi', ['--query-gpu=temperature.gpu', '--format=csv,noheader,nounits'], { encoding: 'utf8' }));
  } catch (_) { return null; }
}

const samples = [];
let backendPid = null;
async function probe(label) {
  const st = await E.backendApi('/api/status').catch(() => null);
  if (st && st.backend) backendPid = st.backend.pid;
  const chrome = pidsMatching(path.join(ctx.tmp, 'profile')).map(rssMiB).filter(Boolean);
  const heap = await ctx.page.metrics().catch(() => ({}));
  const sw = await ctx.worker.evaluate(() => ({ cache: state.cache.size, tabDiag: state.tabDiag.size, ports: state.ports.size,
    pending: [...state.ports.values()].reduce((a, p) => a + p.pending.size, 0), asr: !!state.asr })).catch(() => null);
  const s = {
    t: Date.now(), label,
    backendRss: backendPid ? rssMiB(backendPid) : null,
    chromeRss: chrome.reduce((a, b) => a + b, 0), chromeProcs: chrome.length,
    pageHeap: heap.JSHeapUsedSize ? heap.JSHeapUsedSize / 2 ** 20 : null,
    ollamaRss: pidsMatching('llama-server').map(rssMiB).filter(Boolean).reduce((a, b) => a + b, 0) || null,
    vram: vramUsed(), gpuTemp: gpuTemp(), sw,
    queue: st && st.queue, asrSessions: st && st.asr ? st.asr.sessions : null,
    notesJobs: st && st.background ? st.background.notes_jobs : null,
  };
  samples.push(s);
  return s;
}

/** Least-squares slope in MiB per hour over samples after warm-up. */
function slope(key, fromT) {
  const pts = samples.filter((s) => s.t >= fromT && typeof s[key] === 'number').map((s) => [(s.t - fromT) / 3.6e6, s[key]]);
  if (pts.length < 5) return null;
  const n = pts.length;
  const mx = pts.reduce((a, p) => a + p[0], 0) / n;
  const my = pts.reduce((a, p) => a + p[1], 0) / n;
  const num = pts.reduce((a, p) => a + (p[0] - mx) * (p[1] - my), 0);
  const den = pts.reduce((a, p) => a + (p[0] - mx) ** 2, 0);
  return den ? Math.round((num / den) * 10) / 10 : null;
}

// ------------------------------------------------------------ actions
const quality = { frames: 0, wrongTr: 0, wrongEn: 0, cues: 0, translated: 0, missed: 0, lat: [], examples: [] };
async function watch(ms) {
  const s = await E.sample(ms);
  const a = await E.analyse(s, { mode: 'dual' });
  quality.frames += a.frames;
  quality.wrongTr += a.wrongTr;
  quality.wrongEn += a.wrongEn;
  quality.cues += a.cues;
  quality.translated += a.translatedCues;
  quality.missed += a.missedCues;
  if (a.latencyP50 != null) quality.lat.push(a.latencyP50);
  for (const x of a.wrongExamples) if (quality.examples.length < 10) quality.examples.push(x);
  return a;
}

async function goLesson(id) {
  const cur = await ctx.page.evaluate(() => window.__mockPlayer && window.__mockPlayer.id);
  if (String(cur) === String(id)) return;
  await ctx.page.click(`#nav-${id}`);
  await ctx.page.waitForFunction((x) => window.__mockPlayer.id === String(x) && window.__mockPlayer.video.readyState >= 2, {}, id);
}

async function playFrom(t, rate) {
  await ctx.page.evaluate((x, r) => { const v = window.__mockPlayer.video; v.playbackRate = r; v.currentTime = x; v.play(); }, t, rate);
}

function lectureTexts() {
  const sandbox = { window: {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'mock_site/cues.js'), 'utf8'), sandbox);
  const L = sandbox.window.MOCK_LECTURES;
  return Object.fromEntries(Object.entries(L).map(([id, l]) => [id, l.cues.map((c) => norm(c[2]))]));
}

async function contamination() {
  const texts = lectureTexts();
  const lessons = (await E.backendApi('/api/library/lessons')).lessons;
  const out = [];
  for (const l of lessons) {
    const own = (texts[l.external_id] || []).join(' ');
    const others = Object.entries(texts).filter(([id]) => id !== l.external_id).map(([, t]) => t.join(' ')).join(' ');
    const d = await E.backendApi(`/api/library/lessons/${l.id}`);
    for (const seg of d.segments) {
      if (seg.en && !own.includes(seg.en) && others.includes(seg.en)) out.push({ lesson: l.external_id, en: seg.en.slice(0, 60) });
    }
  }
  return { lessons: lessons.map((l) => [l.external_id, l.segments]), foreign: out };
}

async function whisperCycle() {
  const why = await E.asrBackendReady();
  const fx = why ? null : E.e2eSpeechFixture();
  if (!fx) return { skipped: why || 'no fixture' };
  await E.openLecture(1001, '?captions=none');
  await playFrom(0, 1);
  const tab = await E.lectureTabId();
  const r = await E.asrFromPopup(tab, { type: 'asrStart', tabId: tab, model: 'base.en', device: 'cpu', testUrl: fx.url });
  await sleep(30000);
  const st = await ctx.worker.evaluate(() => asrStatus());
  await E.asrFromPopup(tab, { type: 'asrStop' });
  await sleep(1000);
  const after = await E.asrSnapshot();
  await E.pause();
  await E.openLecture(1001); // back to the captioned lesson for the next cycles
  return { ok: !!(r && r.ok), cues: st.cues, state: st.sourceState, leftSessions: Object.keys(after.backend.sessions || {}).length,
    offscreen: after.worker.offscreen };
}

// --------------------------------------------------------------- main
async function main() {
  const { site } = await E.setup();
  const started = Date.now();
  const end = started + MINUTES * 60000;
  const warmupEnd = started + Math.min(10, MINUTES / 5) * 60000;
  await E.resetSettings({ displayMode: 'dual', recordLessons: true, autoNotes: true });
  await E.openLecture(1001);
  await probe('start');
  const timer = setInterval(() => { probe('tick').catch(() => {}); }, 30000);
  const whisper = [];
  const idle = [];
  let cycle = 0;
  const rates = [1, 1.25, 1.5, 1, 2, 0.75];
  try {
    while (Date.now() < end) {
      cycle++;
      const id = cycle % 2 ? 1001 : 2002;
      await goLesson(id);
      await playFrom(0.3, rates[cycle % rates.length]);
      await watch(15000);
      for (let k = 0; k < 2; k++) { // random seeks
        await playFrom(2 + Math.random() * 35, 1);
        await watch(4000);
      }
      if (cycle % 2 === 0) { // caption placement changes (Udemy's own setting)
        await ctx.page.evaluate(() => window.__mockSetPlacement('under-well'));
        await watch(8000);
        await ctx.page.evaluate(() => window.__mockSetPlacement('over'));
      }
      if (cycle % 4 === 0) { // a pause: live idle, auto notes may use the GPU
        await E.pause();
        await sleep(25000);
        const s = await probe('paused');
        idle.push({ cycle, queue: s.queue, notesJobs: s.notesJobs, asrSessions: s.asrSessions });
        await E.play();
        await watch(6000); // live captions right after the pause (notes must yield)
      }
      if (cycle % 6 === 3) whisper.push(Object.assign({ cycle }, await whisperCycle()));
      await probe(`cycle ${cycle}`);
      log(`stability cycle ${cycle} · ${Math.round((Date.now() - started) / 60000)} min · wrongTr ${quality.wrongTr}/${quality.frames} · backend ${Math.round(samples[samples.length - 1].backendRss)} MiB`);
    }
  } finally {
    clearInterval(timer);
  }
  await E.pause();
  await sleep(3000);
  const last = await probe('end');
  const mix = await contamination();
  const growth = {
    backendRss_MiB_per_h: slope('backendRss', warmupEnd), chromeRss_MiB_per_h: slope('chromeRss', warmupEnd),
    pageHeap_MiB_per_h: slope('pageHeap', warmupEnd), ollamaRss_MiB_per_h: slope('ollamaRss', warmupEnd),
    vram_MiB_per_h: slope('vram', warmupEnd),
  };
  const first = samples.find((s) => s.t >= warmupEnd) || samples[0];
  const limits = { backendRss_MiB_per_h: 30, chromeRss_MiB_per_h: 150, pageHeap_MiB_per_h: 20, vram_MiB_per_h: 50 };
  const checks = {
    stale_or_foreign_translation_frames: quality.wrongTr === 0,
    lesson_data_mixing: mix.foreign.length === 0,
    queue_idle_at_end: !!last.queue && last.queue.busy_slots === 0 && (last.queue.waiting_live || 0) === 0
      && (last.queue.waiting_prefetch || 0) === 0 && last.queue.inflight === 0,
    no_asr_session_left: last.asrSessions === 0,
    whisper_cycles_clean: whisper.every((w) => w.skipped || (w.ok && w.leftSessions === 0 && !w.offscreen)),
  };
  for (const [k, lim] of Object.entries(limits)) checks[`${k}<${lim}`] = growth[k] == null ? null : growth[k] < lim;
  const passed = Object.values(checks).every((v) => v !== false);
  const report = {
    meta: { target: 'LOCAL MOCK PLAYER (not udemy.com)', model: E.REAL ? 'qwen3:8b (real)' : 'fake Ollama',
      minutes: Math.round((Date.now() - started) / 60000 * 10) / 10, cycles: cycle, started: new Date(started).toISOString(),
      load_avg_end: fs.readFileSync('/proc/loadavg', 'utf8').split(' ')[0] },
    passed, checks, growth, limits,
    memory: { afterWarmup: pick(first), end: pick(last) },
    quality: Object.assign({}, quality, { lat: undefined, latencyP50_median: median(quality.lat) }),
    contamination: mix, whisper, idle, samples,
  };
  const outDir = path.join(__dirname, 'results');
  fs.mkdirSync(outDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  fs.writeFileSync(path.join(outDir, `stability_${stamp}.json`), JSON.stringify(report, null, 2));
  fs.writeFileSync(path.join(outDir, `stability_${stamp}.md`), toMd(report));
  log(toMd(report));
  await ctx.browser.close();
  site.close();
  return passed ? 0 : 1;
}

function pick(s) {
  return { backendRss: r1(s.backendRss), chromeRss: r1(s.chromeRss), chromeProcs: s.chromeProcs, pageHeap: r1(s.pageHeap),
    ollamaRss: r1(s.ollamaRss), vram: s.vram, gpuTemp: s.gpuTemp, sw: s.sw };
}
function r1(x) { return typeof x === 'number' ? Math.round(x * 10) / 10 : x; }
function median(a) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length / 2)]; }

function toMd(r) {
  const L = [`# Kararlılık testi (${r.meta.target}) — ${r.meta.started}`, '',
    `- süre: **${r.meta.minutes} dk**, ${r.meta.cycles} döngü, model: ${r.meta.model}, bitişte load avg ${r.meta.load_avg_end}`,
    `- sonuç: **${r.passed ? 'PASS' : 'FAIL'}**`, '', '| kontrol | sonuç |', '|---|---|'];
  for (const [k, v] of Object.entries(r.checks)) L.push(`| ${k} | ${v === null ? 'ölçülemedi' : v ? 'OK' : 'HATA'} |`);
  L.push('', '| büyüme (ısınma sonrası, MiB/saat) | değer |', '|---|---|');
  for (const [k, v] of Object.entries(r.growth)) L.push(`| ${k} | ${v} |`);
  L.push('', `- bellek ısınma sonrası → son: ${JSON.stringify(r.memory.afterWarmup)} → ${JSON.stringify(r.memory.end)}`,
    `- altyazı: ${r.quality.frames} kare, ${r.quality.cues} cue, yanlış/eski TR karesi ${r.quality.wrongTr}, EN uyuşmazlığı ${r.quality.wrongEn}, kaçan ${r.quality.missed}, gecikme p50 medyanı ${r.quality.latencyP50_median} ms`,
    `- dersler: ${JSON.stringify(r.contamination.lessons)}, yabancı satır ${r.contamination.foreign.length}`,
    `- Whisper döngüleri: ${JSON.stringify(r.whisper.map((w) => w.skipped ? 'atlandı' : `${w.cues} cue, kalan oturum ${w.leftSessions}`))}`);
  return L.join('\n') + '\n';
}

main().then((code) => { E.cleanup(); process.exit(code); }, (e) => { console.error(e); E.cleanup(); process.exit(2); });
