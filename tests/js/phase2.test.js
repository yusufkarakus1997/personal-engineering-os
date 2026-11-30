'use strict';
// v0.2.0: translation modes, adaptive lookahead, timestamped transcript log.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const EXT = path.resolve(__dirname, '../../extension');
for (const f of ['lib/defaults.js', 'lib/util.js', 'lib/sentence.js', 'lib/controller.js']) require(path.join(EXT, f));
const ULT = globalThis.ULT;

function harness(settings = {}, opts = {}) {
  const calls = [];
  const batches = [];
  let clock = 0;
  let media = 0;
  const c = new ULT.SubtitleController({
    translate: (text, o) => { calls.push({ text, ...o }); return new Promise(() => {}); },
    translateBatch: opts.batch ? (items, o) => { batches.push({ items, ...o }); return new Promise(() => {}); } : null,
    render: () => {}, now: () => clock, getTime: () => media, setTimer: () => {},
  });
  c.setSettings(Object.assign({}, ULT.DEFAULT_SETTINGS, settings));
  return {
    c, calls, batches,
    at: (wallMs, mediaS) => { clock = wallMs; media = mediaS; },
  };
}

const LIST = ['So what we want', 'to do here is', 'create a node.', 'Then we run it.', 'Okay.', 'Next we add a timer', 'that fires every second.'];

test('sanitizeSettings accepts the three modes and defaults to balanced', () => {
  assert.equal(ULT.sanitizeSettings({}).mode, 'balanced');
  assert.equal(ULT.sanitizeSettings({ mode: 'quality' }).mode, 'quality');
  assert.equal(ULT.sanitizeSettings({ mode: 'turbo' }).mode, 'balanced');
});

test('context size follows the mode (fast 1, balanced 3, quality 6)', () => {
  for (const [mode, n] of [['fast', 1], ['balanced', 3], ['quality', 6]]) {
    const h = harness({ mode });
    for (let i = 0; i < 8; i++) h.c.onCue(`Line number ${'abcdefgh'[i]}.`);
    assert.equal(h.calls[h.calls.length - 1].context.length, n, mode);
  }
});

test('fast mode never merges sentences even if the setting is on', () => {
  const h = harness({ mode: 'fast', sentenceMerge: true });
  h.c.setCueList(LIST, { source: 'transcript' });
  h.c.onCue('So what we want');
  assert.equal(h.calls[0].text, 'So what we want');
  const b = harness({ mode: 'balanced', sentenceMerge: true });
  b.c.setCueList(LIST, { source: 'transcript' });
  b.c.onCue('So what we want');
  assert.equal(b.calls[0].text, 'So what we want to do here is create a node.');
});

test('quality mode sends upcoming units as following context; others do not', () => {
  const q = harness({ mode: 'quality', sentenceMerge: false });
  q.c.setCueList(LIST, { source: 'transcript' });
  q.c.onCue('to do here is');
  assert.deepEqual(q.calls[0].following, ['create a node.', 'Then we run it.']);
  const b = harness({ mode: 'balanced', sentenceMerge: false });
  b.c.setCueList(LIST, { source: 'transcript' });
  b.c.onCue('to do here is');
  assert.deepEqual(b.calls[0].following, []);
});

test('quality groups longer sentences than balanced', () => {
  const long = ['a1', 'a2', 'a3', 'a4 end.'];
  const q = harness({ mode: 'quality' });
  q.c.setCueList(long, { source: 'transcript' });
  const b = harness({ mode: 'balanced' });
  b.c.setCueList(long, { source: 'transcript' });
  assert.equal(q.c.cueList.groups.length, 1);
  assert.equal(b.c.cueList.groups.length, 2);
});

test('switching mode regroups the cue list', () => {
  const h = harness({ mode: 'balanced' });
  h.c.setCueList(LIST, { source: 'transcript' });
  const merged = h.c.cueList.groups.length;
  h.c.setSettings(Object.assign({}, ULT.DEFAULT_SETTINGS, { mode: 'fast' }));
  assert.ok(h.c.cueList.groups.length > merged);
});

test('adaptive lookahead: horizon in playback seconds / observed caption interval', () => {
  const h = harness({ mode: 'balanced' });
  assert.equal(h.c.lookaheadCues(), 15); // default 3 s interval -> 45 s / 3 s
  for (let i = 0; i < 12; i++) { h.at(i * 2000, i * 2); h.c.onCue(`Cue ${'abcdefghijkl'[i]}.`); }
  assert.ok(Math.abs(h.c.cueIntervalMs - 2000) < 1);
  assert.equal(h.c.lookaheadCues(), 23); // 45 s / 2 s
  h.c.setPlaybackRate(2); // captions now come twice as fast
  assert.ok(Math.abs(h.c.cueIntervalMs - 1000) < 1);
  assert.equal(h.c.lookaheadCues(), 45);
  h.at(24500, 24.5); h.c.onCue('First cue after the change.'); // mixed-speed gap: ignored
  assert.ok(Math.abs(h.c.cueIntervalMs - 1000) < 1);
  h.at(25500, 26.5); h.c.onCue('Second cue at 2x.');
  assert.ok(Math.abs(h.c.cueIntervalMs - 1000) < 1);
  const fast = harness({ mode: 'fast' });
  assert.equal(fast.c.lookaheadCues(), 5);
  const quality = harness({ mode: 'quality' });
  assert.equal(quality.c.lookaheadCues(), 30);
});

test('lookahead is clamped and ignores pauses', () => {
  const h = harness({ mode: 'quality' });
  for (let i = 0; i < 10; i++) { h.at(i * 300, i * 0.3); h.c.onCue(`Quick ${'abcdefghij'[i]}.`); }
  assert.equal(h.c.lookaheadCues(), 48); // clamped
  const p = harness({ mode: 'balanced' });
  p.at(0, 0); p.c.onCue('One.');
  p.at(60000, 1); p.c.onCue('Two after a long pause.'); // 60 s gap = pause, ignored
  assert.equal(p.c.cueIntervalMs, null);
});

test('prefetch requests as many cues as the adaptive horizon', () => {
  const many = Array.from({ length: 60 }, (_, i) => `Sentence number ${i}.`);
  const h = harness({ mode: 'fast', sentenceMerge: false }, { batch: true });
  h.c.setCueList(many, { source: 'transcript' });
  h.c.onCue('Sentence number 0.');
  const requested = h.batches.flatMap((b) => b.items).length;
  assert.equal(h.batches[0].items.length, 4); // fast chunk size
  assert.ok(requested <= 5, `fast horizon ~5 cues, got ${requested}`);
});

test('transcript log with media times (DOM source): start, end, seek, dedupe', () => {
  const h = harness({});
  h.at(0, 10.0); h.c.onCue('First line.');
  h.at(2000, 12.5); h.c.onCue('Second line.');
  h.at(4000, 15.0); h.c.onCue('');
  h.c.onTime(16.0);
  h.at(5000, 16.0); h.c.onCue('Third line.');
  h.c.onTime(17.2);
  h.c.onSeek(); // closes "Third line." at the last known time
  h.at(5300, 40.0); h.c.onCue('Far later line.');
  h.at(5400, 40.2); h.c.onCue('Far later line.'); // duplicate -> no new entry
  const t = h.c.transcript();
  assert.deepEqual(t.map((e) => [e.start, e.end, e.en]), [
    [10, 12.5, 'First line.'], [12.5, 15, 'Second line.'], [16, 17.2, 'Third line.'], [40, null, 'Far later line.'],
  ]);
});

test('transcript log binds to source timestamps when the source has them', () => {
  const h = harness({ sentenceMerge: false });
  h.c.setCueList(['Alpha.', 'Beta.', 'Gamma.'], { source: 'texttrack', times: [[1, 2.5], [2.5, 4], [4, 6.25]] });
  h.at(0, 3.1); h.c.onCue('Beta.', { index: 1 }); // media time differs; source time wins
  const t = h.c.transcript();
  assert.deepEqual(t[0], { start: 2.5, end: 4, en: 'Beta.', tr: null });
});

test('transcript entries pick up translations and reset on lesson change', () => {
  const h = harness({});
  h.at(0, 1); h.c.onCue('Hello there.');
  h.c.store.set('Hello there.', { state: 'done', tr: 'Merhaba.', at: 0 });
  assert.equal(h.c.transcript()[0].tr, 'Merhaba.');
  h.c.onLessonChange();
  assert.equal(h.c.transcript().length, 0);
});

test('without a time source nothing is logged', () => {
  const c = new ULT.SubtitleController({ translate: () => new Promise(() => {}), render: () => {} });
  c.onCue('No clock here.');
  assert.equal(c.transcript().length, 0);
});

test('lesson change: the previous lecture\'s last caption is never logged into the new lecture', () => {
  const h = harness({});
  h.at(0, 9.8); h.c.onCue('Okay.');
  h.c.onLessonChange();
  h.at(100, 0); h.c.onCue('Okay.'); // stale DOM (held by the display guard)
  h.at(400, 0.1); h.c.onCue('Okay.'); // even if re-emitted after the display guard
  h.at(900, 0.5); h.c.onCue('Welcome to lecture two.');
  assert.deepEqual(h.c.transcript().map((e) => e.en), ['Welcome to lecture two.']);
  h.at(5000, 4.5); h.c.onCue('Okay.'); // a real "Okay." later in lecture two is kept
  assert.deepEqual(h.c.transcript().map((e) => e.en), ['Welcome to lecture two.', 'Okay.']);
});
