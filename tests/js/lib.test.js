'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const EXT = path.resolve(__dirname, '../../extension');
for (const f of ['lib/defaults.js', 'lib/util.js', 'lib/sentence.js', 'adapters/base.js']) require(path.join(EXT, f));
const ULT = globalThis.ULT;

test('normalizeCueText strips tags, entities, controls and bidi overrides', () => {
  assert.equal(ULT.normalizeCueText('<c.yellow>Hi</c>  <v Bob>there</v>'), 'Hi there');
  assert.equal(ULT.normalizeCueText('a &amp; b &lt;c&gt; &#39;d&#39; &#x41;'), "a & b <c> 'd' A");
  assert.equal(ULT.normalizeCueText('x\u202e y\u0007z\n\tw'), 'x y z w');
  assert.equal(ULT.normalizeCueText('std::vector<int> v'), 'std::vector<int> v');
  assert.equal(ULT.normalizeCueText(null), '');
  assert.equal(ULT.normalizeCueText('<img src=x onerror=alert(1)>Hello'), 'Hello');
});

test('LRU evicts least recently used', () => {
  const l = new ULT.LRU(2);
  l.set('a', 1); l.set('b', 2); l.get('a'); l.set('c', 3);
  assert.equal(l.has('b'), false);
  assert.equal(l.get('a'), 1);
  assert.equal(l.size, 2);
});

test('sanitizeSettings rejects bad values', () => {
  const s = ULT.sanitizeSettings({ displayMode: 'evil', fontSize: 9999, trColor: 'red;}', bgOpacity: -1, enabled: 'yes' });
  assert.equal(s.displayMode, 'dual');
  assert.equal(s.fontSize, 64);
  assert.equal(s.trColor, ULT.DEFAULT_SETTINGS.trColor);
  assert.equal(s.bgOpacity, 0);
  assert.equal(s.enabled, true);
  assert.equal(ULT.sanitizeSettings({ displayMode: 'tr', position: 'top' }).displayMode, 'tr');
});

test('groupCues merges fragments up to sentence end and limits', () => {
  const texts = ['So what we want', 'to do here is', 'create a node.', 'Okay.', 'a', 'b', 'c', 'd'];
  const { groups, cueToGroup } = ULT.groupCues(texts);
  assert.equal(groups[0].text, 'So what we want to do here is create a node.');
  assert.equal(groups[1].text, 'Okay.');
  assert.equal(groups[2].text, 'a b c'); // maxCues = 3
  assert.equal(groups[3].text, 'd');
  assert.deepEqual(cueToGroup, [0, 0, 0, 1, 2, 2, 2, 3]);
  const long = ULT.groupCues(['x'.repeat(150), 'y'.repeat(100)]);
  assert.equal(long.groups.length, 2, 'maxChars respected');
});

test('AdapterHub: higher-priority source outranks lower one while alive', () => {
  let now = 0;
  const events = [];
  const hub = new ULT.AdapterHub((ev, a) => events.push([a.name, ev.text]), { holdMs: 1000, now: () => now });
  class TT extends ULT.CaptionAdapter { get name() { return 'tt'; } get priority() { return 30; } }
  class Dom extends ULT.CaptionAdapter { get name() { return 'dom'; } get priority() { return 20; } }
  const tt = hub.emitterFor((emit) => new TT(null, emit));
  const dom = hub.emitterFor((emit) => new Dom(null, emit));
  dom.emitCue('from dom');
  tt.emitCue('from tt');
  dom.emitCue('dom again'); // outranked: tt produced a cue < holdMs ago
  now = 5000;
  dom.emitCue('dom after tt went quiet');
  assert.deepEqual(events, [['dom', 'from dom'], ['tt', 'from tt'], ['dom', 'dom after tt went quiet']]);
});

test('looksTurkish distinguishes Turkish from English captions', () => {
  for (const t of ['Şimdi bu dersimizde ilk node oluşturacağız.', 'Bu bölüm için bu kadar, görüşmek üzere.',
    'Tamam, şimdi devam edip dosyayı açalım.', 'Yani burada yapmak istediğimiz şey bir publisher oluşturmak.']) {
    assert.equal(ULT.looksTurkish(t), true, t);
  }
  for (const t of ['In this lecture we create the node.', 'Okay.', 'cd ~/ros2_ws/src', 'Run colcon build and source it.',
    'The forward kinematics maps the joint angles.', 'Gazebo and RViz are tools.', 'Müller and Gödel wrote this in the paper.']) {
    assert.equal(ULT.looksTurkish(t), false, t);
  }
});

test('guessLanguage for diagnostics', () => {
  assert.equal(ULT.guessLanguage('In this lecture we create the node.'), 'en');
  assert.equal(ULT.guessLanguage('Okay.'), 'en');
  assert.equal(ULT.guessLanguage('Şimdi bu dersimizde ilk node oluşturacağız.'), 'tr');
  assert.equal(ULT.guessLanguage('♪ ♪'), 'unknown');
  assert.equal(ULT.guessLanguage('Dies ist ein deutscher Untertitel für den Kurs.'), 'unknown');
});

test('WhisperAdapter: cues shown on arrival, cleared later; real captions outrank it', async () => {
  require(path.join(EXT, 'adapters/whisper.js'));
  const events = [];
  let now = 0;
  const hub = new ULT.AdapterHub((ev, a) => events.push([a.name, ev.text]), { holdMs: 8000, now: () => now });
  const video = { playbackRate: 1 };
  class Dom extends ULT.CaptionAdapter { get name() { return 'dom'; } get priority() { return 20; } }
  const dom = hub.emitterFor((emit) => new Dom(video, emit));
  const whisper = hub.emitterFor((emit) => new ULT.adapters.WhisperAdapter(video, emit));
  hub.start();
  whisper.push([{ start: 10, end: 10.1, text: 'Whisper says hello.' }]);
  assert.deepEqual(events.pop(), ['whisper', 'Whisper says hello.']);
  dom.emitCue('Real caption.');
  whisper.push([{ start: 12, end: 13, text: 'Ignored while captions exist.' }]);
  assert.deepEqual(events.map((e) => e[1]).filter((t) => t), ['Real caption.']);
  now = 20000; // captions stopped long ago: Whisper is used again
  whisper.push([{ start: 30, end: 31, text: 'Whisper again.' }]);
  assert.deepEqual(events.pop(), ['whisper', 'Whisper again.']);
  hub.stop();
});
