'use strict';
// v0.4.1: adaptive subtitle source state machine (extension/lib/source-state.js).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const EXT = path.resolve(__dirname, '../../extension');
for (const f of ['lib/defaults.js', 'lib/source-state.js']) require(path.join(EXT, f));
const ULT = globalThis.ULT;
const S = ULT.SOURCE_STATES;

/** Simulated tab: 2 s audio chunks, a media clock and a caption source. */
function sim(opts = {}) {
  const sm = new ULT.SourceStateMachine(opts);
  let now = 100000;
  let mediaT = 0;
  let lastChange = -Infinity;
  let shown = false;
  const log = [];
  return {
    sm, log,
    /** caption: 'new' (a new caption appears), 'keep' (same caption still shown), 'none' */
    step({ speech = true, caption = 'none', paused = false, seekTo = null, consent = true } = {}) {
      now += 2000;
      if (seekTo != null) mediaT = seekTo; else if (!paused) mediaT += 2;
      if (caption === 'new') { lastChange = now; shown = true; } else if (caption === 'none') shown = false;
      const d = sm.update({ now, consent, chunkMs: 2000, speech, paused, mediaT, rate: 1,
        nativeShown: shown, nativeAgeMs: now - lastChange });
      log.push(d);
      return d;
    },
    run(n, inp) { let d; for (let i = 0; i < n; i++) d = this.step(typeof inp === 'function' ? inp(i) : inp); return d; },
    get now() { return now; },
    advance(ms) { now += ms; },
  };
}

test('without the user\'s consent audio is never processed', () => {
  const h = sim();
  for (let i = 0; i < 30; i++) {
    const d = h.step({ consent: false, speech: true, caption: 'none' });
    assert.equal(d.processAudio, false);
    assert.notEqual(d.state, S.WHISPER_ACTIVE);
  }
});

test('captions present while speaking: NATIVE_ACTIVE, Whisper does no work', () => {
  const h = sim();
  h.run(30, (i) => ({ speech: true, caption: i % 2 ? 'keep' : 'new' }));
  assert.ok(h.log.every((d) => d.state === S.NATIVE_ACTIVE && !d.processAudio));
  assert.equal(h.sm.owner, 'native');
});

test('a normal pause in speaking is SILENCE, not a caption loss', () => {
  const h = sim();
  h.run(5, (i) => ({ speech: true, caption: i % 2 ? 'keep' : 'new' }));
  const gap = h.run(8, { speech: false, caption: 'none' }); // 16 s nobody speaks, no caption
  assert.equal(gap.state, S.SILENCE);
  assert.ok(h.log.slice(5).every((d) => !d.processAudio));
  const back = h.step({ speech: true, caption: 'new' });
  assert.equal(back.state, S.NATIVE_ACTIVE);
  assert.equal(h.sm.ownerSwitches, 0);
  assert.ok(!h.log.some((d) => d.state === S.WHISPER_ACTIVE));
});

test('captions vanish while speech continues: SOURCE_UNCERTAIN (held), then WHISPER_ACTIVE', () => {
  const h = sim();
  h.run(4, (i) => ({ speech: true, caption: i % 2 ? 'keep' : 'new' }));
  const states = h.run(5, { speech: true, caption: 'none' }) && h.log.slice(4).map((d) => d.state);
  // after the 3.5 s caption hold: 2 s of uncaptioned speech = short gap, 4 s = uncertain, 6 s = Whisper
  assert.deepEqual(states, [S.NATIVE_ACTIVE, S.SOURCE_UNCERTAIN, S.WHISPER_ACTIVE, S.WHISPER_ACTIVE, S.WHISPER_ACTIVE]);
  const unc = h.log.slice(4).filter((d) => d.state === S.SOURCE_UNCERTAIN);
  assert.ok(unc.every((d) => d.processAudio && !d.emitWhisper)); // transcribed, not shown
  const first = h.log.find((d) => d.state === S.WHISPER_ACTIVE);
  assert.ok(first.emitWhisper && first.flushHeld);
});

test('hysteresis: a stray caption does not hand the source back, a lasting return does', () => {
  const h = sim();
  h.run(8, { speech: true, caption: 'none' }); // Whisper takes over
  assert.equal(h.sm.owner, 'whisper');
  h.step({ speech: true, caption: 'new' }); // one stray caption
  h.run(3, { speech: true, caption: 'none' });
  assert.equal(h.sm.owner, 'whisper');
  h.run(4, (i) => ({ speech: true, caption: i % 2 ? 'keep' : 'new' })); // captions really back
  assert.equal(h.sm.owner, 'native');
  assert.equal(h.log[h.log.length - 1].state, S.NATIVE_ACTIVE);
});

test('flapping captions do not make the source flap', () => {
  const h = sim();
  // 4 min of: caption for 4 s, gone for 8 s (speech throughout)
  h.run(120, (i) => ({ speech: true, caption: i % 6 === 0 ? 'new' : i % 6 === 1 ? 'keep' : 'none' }));
  const naive = 120 / 6 * 2; // a "switch whenever it changes" rule would switch ~40 times
  assert.ok(h.sm.ownerSwitches <= 4, `owner switched ${h.sm.ownerSwitches} times (naive ${naive})`);
});

test('pause stops all work and keeps the owner; resume continues without a new hysteresis delay', () => {
  const h = sim();
  h.run(8, { speech: true, caption: 'none' });
  assert.equal(h.sm.owner, 'whisper');
  const p = h.run(5, { speech: false, paused: true });
  assert.equal(p.state, S.PAUSED);
  assert.ok(h.log.slice(-5).every((d) => !d.processAudio));
  const r = h.step({ speech: true, caption: 'none' });
  assert.equal(r.state, S.WHISPER_ACTIVE);
  assert.ok(r.emitWhisper);
});

test('seek: SEEKING (held cues dropped), then the owner continues', () => {
  const h = sim();
  h.run(8, { speech: true, caption: 'none' });
  const s1 = h.step({ speech: true, caption: 'none', seekTo: 300 });
  assert.equal(s1.state, S.SEEKING);
  assert.ok(s1.dropHeld && !s1.processAudio);
  const s2 = h.step({ speech: true, caption: 'none' });
  assert.equal(s2.state, S.WHISPER_ACTIVE);
  // a natively captioned lesson stays native after a seek
  const n = sim();
  n.run(4, (i) => ({ speech: true, caption: i % 2 ? 'keep' : 'new' }));
  assert.equal(n.step({ speech: true, caption: 'none', seekTo: 120 }).state, S.SEEKING);
  assert.equal(n.step({ speech: true, caption: 'new' }).state, S.NATIVE_ACTIVE);
});

test('Whisper owns the source during silence: the VAD still gets audio, nothing is transcribed by the state', () => {
  const h = sim();
  h.run(8, { speech: true, caption: 'none' });
  const d = h.run(3, { speech: false, caption: 'none' });
  assert.equal(d.state, S.SILENCE);
  assert.ok(d.processAudio); // continuity for the backend timeline (trailing silence ends the sentence)
});

test('RESOURCE_LIMITED after a sustained backend lag, with a cooldown', () => {
  const h = sim({ resourceCooldownMs: 10000 });
  h.run(8, { speech: true, caption: 'none' });
  for (let i = 0; i < 3; i++) h.sm.report({ ok: true, lagMs: 6000, chunkMs: 2000, now: h.now });
  const d = h.step({ speech: true, caption: 'none' });
  assert.equal(d.state, S.RESOURCE_LIMITED);
  assert.equal(d.processAudio, false);
  h.run(5, { speech: true, caption: 'none' });
  assert.equal(h.log[h.log.length - 1].state, S.WHISPER_ACTIVE);
});

test('ERROR after repeated failures: only periodic probes; recovers on success', () => {
  const h = sim({ errorProbeMs: 6000 });
  h.run(8, { speech: true, caption: 'none' });
  for (let i = 0; i < 3; i++) h.sm.report({ ok: false, now: h.now });
  const probes = h.run(6, { speech: true, caption: 'none' }) && h.log.slice(-6);
  assert.ok(probes.every((d) => d.state === S.ERROR));
  assert.equal(probes.filter((d) => d.processAudio).length, 2); // 12 s, one probe per 6 s
  h.sm.report({ ok: true, lagMs: 500, now: h.now });
  assert.equal(h.step({ speech: true, caption: 'none' }).state, S.WHISPER_ACTIVE);
});
