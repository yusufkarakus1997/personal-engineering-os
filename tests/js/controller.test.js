'use strict';
// Run with: node --test tests/js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const EXT = path.resolve(__dirname, '../../extension');
for (const f of ['lib/defaults.js', 'lib/util.js', 'lib/sentence.js', 'lib/controller.js', 'adapters/base.js']) {
  require(path.join(EXT, f));
}
const ULT = globalThis.ULT;

const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));

/** Fake backend whose responses we resolve manually, in any order. */
function makeHarness(opts = {}) {
  const calls = [];
  const batchCalls = [];
  const renders = [];
  const translate = (text, { context, priority, signal }) =>
    new Promise((resolve, reject) => {
      const call = { text, context, priority, signal, resolve: () => resolve({ translation: `TR(${text})` }),
        reject: (code) => reject(Object.assign(new Error(code), { code })) };
      signal.addEventListener('abort', () => { call.aborted = true; reject(new DOMException('aborted', 'AbortError')); });
      calls.push(call);
      if (opts.autoResolve) setTimeout(call.resolve, 0);
    });
  const translateBatch = (items, { context, priority, signal }) =>
    new Promise((resolve, reject) => {
      const call = { items, context, priority, signal,
        resolve: () => resolve({ results: items.map((i) => ({ id: i.id, translation: `TR(${i.text})` })) }) };
      signal.addEventListener('abort', () => { call.aborted = true; reject(new DOMException('aborted', 'AbortError')); });
      batchCalls.push(call);
      if (opts.autoResolveBatch) setTimeout(call.resolve, 0);
    });
  let clock = 1000;
  const timers = [];
  const c = new ULT.SubtitleController({
    translate, translateBatch: opts.noBatch ? null : translateBatch,
    render: (s) => renders.push(s), now: () => clock,
    setTimer: (fn, ms) => timers.push({ fn, at: clock + ms }),
  });
  c.setSettings(Object.assign({}, ULT.DEFAULT_SETTINGS, opts.settings || {}));
  const advance = (ms) => {
    clock += ms;
    for (const t of timers.splice(0)) { if (t.at <= clock) t.fn(); else timers.push(t); }
  };
  return { c, calls, batchCalls, renders, last: () => renders[renders.length - 1], advance };
}

test('shows pending then translation for the current cue', async () => {
  const h = makeHarness();
  h.c.onCue('Hello there.');
  assert.deepEqual(h.last(), { en: 'Hello there.', tr: '', state: 'pending' });
  assert.equal(h.calls.length, 1);
  assert.equal(h.calls[0].priority, 'live');
  h.calls[0].resolve();
  await tick();
  assert.deepEqual(h.last(), { en: 'Hello there.', tr: 'TR(Hello there.)', state: 'done' });
});

test('a late response for an old cue is never rendered over a newer cue', async () => {
  const h = makeHarness();
  h.c.onCue('First line.');
  h.c.onCue('Second line.');
  h.calls[0].resolve(); // response for "First line." arrives while "Second line." is on screen
  await tick();
  assert.equal(h.last().en, 'Second line.');
  assert.equal(h.last().state, 'pending');
  assert.ok(!h.renders.some((r) => r.en === 'Second line.' && r.tr === 'TR(First line.)'));
  h.calls[1].resolve();
  await tick();
  assert.deepEqual(h.last(), { en: 'Second line.', tr: 'TR(Second line.)', state: 'done' });
});

test('seek clears the screen; responses from before the seek do not show', async () => {
  const h = makeHarness();
  h.c.onCue('Before seek.');
  h.c.onSeek();
  assert.deepEqual(h.last(), { en: '', tr: '', state: 'empty' });
  assert.ok(h.calls[0].aborted, 'in-flight request aborted on seek');
  h.c.onCue('After seek.');
  await tick();
  assert.equal(h.last().en, 'After seek.');
  assert.notEqual(h.last().tr, 'TR(Before seek.)');
});

test('same text after a seek is shown again after the seek guard', async () => {
  const h = makeHarness({ autoResolve: true });
  h.c.onCue('Repeat me.');
  await tick(5);
  h.c.onSeek();
  h.c.onCue('Repeat me.'); // could be the stale pre-seek DOM: held back
  assert.equal(h.last().state, 'empty');
  h.advance(300); // guard expired and the caption is still there -> real
  assert.equal(h.last().en, 'Repeat me.');
  await tick(5);
  assert.equal(h.last().tr, 'TR(Repeat me.)');
});

test('stale pre-seek caption re-read right after a seek is never shown', async () => {
  const h = makeHarness({ autoResolve: true });
  h.c.onCue('Before the seek.');
  await tick(5);
  h.c.onSeek();
  const fromSeek = h.renders.length;
  h.c.onCue('Before the seek.'); // resync read the not-yet-updated DOM
  h.advance(20);
  h.c.onCue('After the seek.'); // the player re-rendered: shown at once
  assert.equal(h.last().en, 'After the seek.');
  h.advance(400); // guard timer fires: must not bring the old caption back
  assert.ok(!h.renders.slice(fromSeek).some((r) => r.en === 'Before the seek.'));
  assert.equal(h.last().en, 'After the seek.');
});

test('lesson change: the previous lecture\'s caption re-read from the DOM is not shown or logged', () => {
  const h = makeHarness();
  h.c.onCue('Last line of lecture one.');
  h.c.onLessonChange();
  const from = h.renders.length;
  h.c.onCue('Last line of lecture one.'); // stale DOM right after the change
  assert.ok(!h.renders.slice(from).some((r) => r.en === 'Last line of lecture one.'));
  h.c.onCue('First line of lecture two.');
  assert.equal(h.last().en, 'First line of lecture two.');
});

test('lesson change: a genuinely identical first caption is shown after the guard', () => {
  const h = makeHarness();
  h.c.onCue('Okay.');
  h.c.onLessonChange();
  h.c.onCue('Okay.');
  assert.equal(h.last().state, 'empty');
  h.advance(300);
  assert.equal(h.last().en, 'Okay.');
});

test('lesson change invalidates translations and drops in-flight results', async () => {
  const h = makeHarness();
  h.c.onCue('Lesson one line.');
  const old = h.calls[0];
  h.c.onLessonChange();
  assert.ok(old.aborted);
  h.c.onCue('Lesson two line.');
  old.resolve(); // even if the old promise resolves late, it must be ignored
  await tick();
  assert.equal(h.last().en, 'Lesson two line.');
  assert.equal(h.last().state, 'pending');
  assert.equal(h.c.store.get('Lesson one line.'), undefined);
});

test('duplicate consecutive cues do not trigger new requests or renders', () => {
  const h = makeHarness();
  h.c.onCue('Same.');
  const n = h.renders.length;
  h.c.onCue('  Same. ');
  h.c.onCue('Same.');
  assert.equal(h.calls.length, 1);
  assert.equal(h.renders.length, n);
});

test('repeated line later is served from the local store without a request', async () => {
  const h = makeHarness({ autoResolve: true });
  h.c.onCue('Okay.');
  await tick(5);
  h.c.onCue('Something else.');
  await tick(5);
  h.c.onCue('Okay.');
  assert.equal(h.calls.length, 2);
  assert.deepEqual(h.last(), { en: 'Okay.', tr: 'TR(Okay.)', state: 'done' });
});

test('empty cue clears the overlay; letterless cue is shown as-is', () => {
  const h = makeHarness();
  h.c.onCue('');
  assert.equal(h.last().state, 'empty');
  h.c.onCue('♪ ♪');
  assert.deepEqual(h.last(), { en: '♪ ♪', tr: '♪ ♪', state: 'done' });
  assert.equal(h.calls.length, 0);
});

test('outdated live requests are aborted when the model falls behind', () => {
  const h = makeHarness();
  h.c.onCue('One.');
  h.c.onCue('Two.');
  h.c.onCue('Three.');
  assert.ok(h.calls[0].aborted, 'two cues behind -> aborted');
  assert.ok(!h.calls[1].aborted, 'previous cue kept');
  assert.ok(!h.calls[2].aborted);
});

test('errors render as error state and are retried after a cooldown', async () => {
  const h = makeHarness();
  h.c.onCue('Fails.');
  h.calls[0].reject('backend_unreachable');
  await tick();
  assert.equal(h.last().state, 'error');
  h.c.onCue('Other.');
  h.c.onCue('Fails.');
  assert.equal(h.calls.filter((c) => c.text === 'Fails.').length, 1, 'no immediate retry');
  h.advance(6000);
  h.c.onCue('Other 2.');
  h.c.onCue('Fails.');
  assert.equal(h.calls.filter((c) => c.text === 'Fails.').length, 2, 'retried after cooldown');
});

test('context contains previous cues', () => {
  const h = makeHarness();
  h.c.onCue('A one.');
  h.c.onCue('B two.');
  h.c.onCue('C three.');
  assert.deepEqual(h.calls[2].context, ['A one.', 'B two.']);
});

test('HTML in cues is stripped before display and translation', () => {
  const h = makeHarness();
  h.c.onCue('<i>Hello</i> <script>alert(1)</script>world &amp; more');
  assert.equal(h.last().en, 'Hello alert(1) world & more');
  assert.equal(h.calls[0].text, 'Hello alert(1) world & more');
});

test('glossary toggle invalidates cached translations', async () => {
  const h = makeHarness({ autoResolve: true });
  h.c.onCue('Joint angle.');
  await tick(5);
  h.c.setSettings(Object.assign({}, ULT.DEFAULT_SETTINGS, { useGlossary: false }));
  assert.equal(h.c.store.size, 0);
});

// ------------------------------------------------------ cue list + prefetch
const LIST = ['So what we want', 'to do here is', 'create a node.', 'Then we run it.', 'Okay.', 'Next we add a timer', 'that fires every second.'];

test('sentence merge: fragments share one translation unit', async () => {
  const h = makeHarness({ noBatch: true, autoResolve: true });
  h.c.setCueList(LIST, { source: 'transcript' });
  h.c.onCue('So what we want');
  assert.equal(h.calls[0].text, 'So what we want to do here is create a node.');
  await tick(5);
  h.c.onCue('to do here is');
  assert.equal(h.calls.length, 1, 'second fragment reuses the group translation');
  assert.deepEqual(h.last(), { en: 'to do here is', tr: 'TR(So what we want to do here is create a node.)', state: 'done' });
});

test('sentence merge off: each cue is its own unit', () => {
  const h = makeHarness({ noBatch: true, settings: { sentenceMerge: false } });
  h.c.setCueList(LIST, { source: 'transcript' });
  h.c.onCue('So what we want');
  assert.equal(h.calls[0].text, 'So what we want');
});

test('prefetch translates upcoming units in batches with prefetch priority', async () => {
  const h = makeHarness({ autoResolve: true, autoResolveBatch: true });
  h.c.setCueList(LIST, { source: 'transcript' });
  h.c.onCue('So what we want');
  await tick(20);
  assert.ok(h.batchCalls.length >= 1);
  assert.equal(h.batchCalls[0].priority, 'prefetch');
  const prefetched = h.batchCalls.flatMap((b) => b.items.map((i) => i.text));
  assert.ok(prefetched.includes('Then we run it.'));
  assert.ok(prefetched.includes('Next we add a timer that fires every second.'));
  const liveBefore = h.calls.length;
  h.c.onCue('Next we add a timer');
  assert.equal(h.calls.length, liveBefore, 'no live request needed: prefetched');
  assert.equal(h.last().state, 'done');
});

test('cue on screen while its prefetch is still queued gets a live request', async () => {
  const h = makeHarness(); // nothing auto-resolves
  h.c.setCueList(LIST, { source: 'transcript' });
  h.c.onCue('So what we want');
  await tick();
  assert.equal(h.batchCalls.length, 1);
  h.c.onCue('Then we run it.'); // in the pending prefetch batch
  assert.ok(h.calls.some((c) => c.text === 'Then we run it.' && c.priority === 'live'));
});

test('seek aborts prefetch; repeated lines resolve to the nearest occurrence', async () => {
  const h = makeHarness();
  const list = ['Okay.', 'First part.', 'Okay.', 'Second part.'];
  h.c.setSettings(Object.assign({}, ULT.DEFAULT_SETTINGS, { sentenceMerge: false }));
  h.c.setCueList(list, { source: 'transcript' });
  h.c.onCue('First part.');
  await tick();
  const batch = h.batchCalls[0];
  h.c.onCue('Okay.');
  assert.equal(h.c.current.idx, 2, 'picks the occurrence after the last position');
  h.c.onSeek();
  assert.ok(batch.aborted);
  h.c.onCue('Okay.'); // same text as before the seek: held by the seek guard
  h.advance(300);
  assert.equal(h.c.current.idx, 0, 'after seek, search restarts');
});

test('active transcript highlight disambiguates the position', () => {
  const h = makeHarness({ noBatch: true, settings: { sentenceMerge: false } });
  h.c.setCueList(['Okay.', 'A.', 'Okay.', 'B.'], { source: 'transcript' });
  h.c.setActiveHint(2);
  h.c.onCue('Okay.');
  assert.equal(h.c.current.idx, 2);
});

test('text-track index is used directly', () => {
  const h = makeHarness({ noBatch: true, settings: { sentenceMerge: false } });
  h.c.setCueList(['Okay.', 'A.', 'Okay.', 'B.'], { source: 'texttrack' });
  h.c.onCue('Okay.', { index: 2 });
  assert.equal(h.c.current.idx, 2);
});

test('Turkish caption track is shown as-is without a model call', () => {
  const h = makeHarness();
  let flagged = 0;
  h.c.onNonEnglish = () => flagged++;
  h.c.onCue('Şimdi bu dersimizde ilk node\'umuzu oluşturacağız ve çalıştıracağız.');
  assert.equal(h.calls.length, 0);
  assert.equal(h.last().state, 'done');
  assert.equal(flagged, 1);
  h.c.onCue('Now we create the node and run it.');
  assert.equal(h.calls.length, 1, 'English lines are still translated');
});
