'use strict';
// v0.1.1: caption source selection (over-video / under-video / unknown).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const EXT = path.resolve(__dirname, '../../extension');
for (const f of ['lib/defaults.js', 'lib/util.js', 'lib/caption-select.js']) require(path.join(EXT, f));
const ULT = globalThis.ULT;

function harness() {
  let t = 1000;
  const sel = new ULT.CaptionSelector({ now: () => t });
  return { sel, tick: (ms = 1000) => { t += ms; }, run: (obs, playing = true) => sel.update(obs, { playing }) };
}

const over = (text, extra = {}) => Object.assign({ id: 'cue-text', conf: 3, text, placement: 'over', visible: true }, extra);
const overBox = (text) => ({ id: 'display-container', conf: 2, text, placement: 'over', visible: true });
const under = (text, extra = {}) => Object.assign({ id: 'well-text', conf: 2, text, placement: 'under', visible: true }, extra);

test('over-video caption is read', () => {
  const h = harness();
  assert.equal(h.run([overBox('Hello there.'), over('Hello there.')]).text, 'Hello there.');
});

test('empty over-video container does not end the search: under-video text is used (v0.1 bug)', () => {
  const h = harness();
  // first caption: the class-based source still has to prove it is live
  assert.equal(h.run([overBox(''), under('First caption below.')]).text, '');
  h.tick();
  const r = h.run([overBox(''), under('Caption below the video.')]);
  assert.equal(r.text, 'Caption below the video.');
  assert.equal(r.source.id, 'well-text');
});

test('data-purpose cue text below the video is used immediately', () => {
  const h = harness();
  const r = h.run([overBox(''), over('Below via data-purpose.', { placement: 'under' })]);
  assert.equal(r.text, 'Below via data-purpose.');
});

test('static box near the video sharing a class never qualifies', () => {
  const h = harness();
  const box = under('Static notice right under the player.');
  for (let i = 0; i < 6; i++) {
    assert.equal(h.run([overBox(''), over(i % 2 ? '' : `Cue ${'abcdef'[i]}.`), box]).text.startsWith('Static'), false);
    h.tick();
  }
});

test('lesson change keeps the active source kind (first caption not lost)', () => {
  const h = harness();
  h.run([under('Lecture one A.')]); h.tick();
  h.run([under('Lecture one B.')]);
  assert.equal(h.sel.current, 'well-text');
  h.sel.reset();
  h.tick();
  assert.equal(h.run([overBox(''), under('Lecture two first caption.')]).text, 'Lecture two first caption.');
});

test('no source with text -> empty caption', () => {
  const h = harness();
  assert.equal(h.run([overBox(''), under('')]).text, '');
});

test('placement switched during playback: over -> under -> over', () => {
  const h = harness();
  assert.equal(h.run([overBox('One.'), over('One.')]).source.id, 'cue-text');
  h.tick();
  // user enables "display under video": over container empties, under appears;
  // the class-based under source qualifies from its second caption on
  let r = h.run([overBox(''), under('Two.')]);
  assert.equal(r.text, '');
  h.tick();
  r = h.run([overBox(''), under('Three.')]);
  assert.equal(r.text, 'Three.');
  assert.ok(r.switched);
  h.tick();
  r = h.run([overBox(''), under('Three and a half.')]);
  assert.ok(!r.switched);
  h.tick();
  // back to over-video: under container unmounted
  r = h.run([overBox('Four.'), over('Four.')]);
  assert.equal(r.text, 'Four.');
});

test('two containers showing the same caption: sticky, one emission source', () => {
  const h = harness();
  const ids = new Set();
  for (const t of ['A line.', 'B line.', 'C line.']) {
    const r = h.run([over(t), under(t)]);
    assert.equal(r.text, t);
    ids.add(r.source.id);
    h.tick();
  }
  assert.equal(ids.size, 1, 'never alternates between containers');
});

test('both containers with different text: the active one wins until it goes stale', () => {
  const h = harness();
  h.run([over('Live one.'), under('')]);
  h.tick();
  // Another container shows something else once: keep the active source.
  assert.equal(h.run([over('Live two.'), under('Old static text.')]).text, 'Live two.');
});

test('stale container stuck on old text while another keeps changing -> switch', () => {
  const h = harness();
  h.run([over('Stuck text.'), under('')]);
  // (texts differ in words, not only digits: digit-only changes are ignored)
  for (const t of ['Under alpha.', 'Under beta.', 'Under gamma.']) { h.tick(); h.run([over('Stuck text.'), under(t)]); }
  h.tick();
  const r = h.run([over('Stuck text.'), under('Under delta.')]);
  assert.equal(r.text, 'Under delta.');
  assert.equal(r.source.id, 'well-text');
});

test('stale switch does not happen while paused', () => {
  const h = harness();
  h.run([over('Stuck.'), under('')], false);
  for (const t of ['Under alpha.', 'Under beta.', 'Under gamma.']) { h.tick(); h.run([over('Stuck.'), under(t)], false); }
  assert.equal(h.run([over('Stuck.'), under('Under delta.')], false).text, 'Stuck.');
});

test('invisible active source loses to a visible one with text', () => {
  const h = harness();
  h.run([under('Under zero.')]);
  h.tick();
  h.run([under('Under one.')]);
  assert.equal(h.sel.current, 'well-text');
  h.tick();
  const r = h.run([under('Under one.', { visible: false, placement: 'hidden' }), over('Over two.')]);
  assert.equal(r.text, 'Over two.');
});

test('static page text far from the video never qualifies (conf 2, far, unchanged)', () => {
  const h = harness();
  const info = { id: 'well-text', conf: 2, text: 'Course announcement box.', placement: 'far', visible: true };
  for (let i = 0; i < 5; i++) { assert.equal(h.run([overBox(''), info]).text, ''); h.tick(); }
});

test('generic (conf 1) source must be near and change at least twice', () => {
  const h = harness();
  const g = (text, placement = 'under') => ({ id: 'caption-class', conf: 1, text, placement, visible: true });
  // appearing with text = change #1; a static element never gets a 2nd change
  assert.equal(h.run([g('First.')]).text, '');
  h.tick();
  assert.equal(h.run([g('Second.')]).text, 'Second.');
  const far = harness();
  far.run([g('One.', 'far')]); far.tick(); far.run([g('Two.', 'far')]); far.tick();
  assert.equal(far.run([g('Three.', 'far')]).text, '', 'far from the video: never');
});

test('heuristic source needs its own change count >= 3 and to be near the video', () => {
  const h = harness();
  const heur = (text, changes, placement = 'under') => ({ id: 'heuristic', conf: 0, text, placement, visible: true, changes });
  assert.equal(h.run([heur('Some text.', 2)]).text, '');
  assert.equal(h.run([heur('Some text.', 5, 'far')]).text, '');
  assert.equal(h.run([heur('Some text.', 3)]).text, 'Some text.');
});

test('Udemy-specific source beats the heuristic when both have text', () => {
  const h = harness();
  h.run([under('Earlier caption.')]);
  h.tick();
  const r = h.run([under('Real caption.'), { id: 'heuristic', conf: 0, text: 'Real caption.', placement: 'under', visible: true, changes: 9 }]);
  assert.equal(r.source.id, 'well-text');
});

test('countdown-like digit changes are not counted as caption changes', () => {
  assert.equal(ULT.digitOnlyChange('Up next in 5', 'Up next in 4'), true);
  assert.equal(ULT.digitOnlyChange('Line one.', 'Line two.'), false);
  const h = harness();
  const g = (text) => ({ id: 'caption-class', conf: 1, text, placement: 'under', visible: true });
  for (const t of ['Up next in 5', 'Up next in 4', 'Up next in 3', 'Up next in 2']) { assert.equal(h.run([g(t)]).text, ''); h.tick(); }
});

test('clear forgets everything; data-purpose source still wins at once', () => {
  const h = harness();
  h.run([under('Lecture one.')]);
  h.sel.clear();
  assert.equal(h.sel.current, null);
  assert.equal(h.run([overBox(''), over('Lecture two.')]).source.id, 'cue-text');
});
