/* Offscreen document: captures the audio of ONE tab the user chose (never the
 * microphone), keeps it audible, resamples to 16 kHz mono PCM16 and hands
 * 2 s chunks to the service worker, which sends them to the local backend. */
(function () {
  'use strict';
  const TARGET_SR = 16000;
  let ctx = null;
  let stream = null;
  let media = null;
  let node = null;
  let buf = [];
  let bufLen = 0;
  let timer = null;
  let seq = 0;
  let noiseFloor = 0.002; // adaptive (slowly follows the quietest frames)

  /** Share of 30 ms frames that are clearly above the noise floor: a cheap
   * "is someone speaking" signal for the source state machine (the backend's
   * VAD decides what is actually transcribed). */
  function speechRatio(pcm) {
    const F = 480; // 30 ms at 16 kHz
    const frames = Math.floor(pcm.length / F);
    if (!frames) return 0;
    const rms = new Float32Array(frames);
    for (let f = 0; f < frames; f++) {
      let s = 0;
      for (let i = f * F; i < (f + 1) * F; i++) s += pcm[i] * pcm[i];
      rms[f] = Math.sqrt(s / F);
    }
    const sorted = Array.from(rms).sort((a, b) => a - b);
    const low = sorted[Math.floor(frames * 0.1)];
    noiseFloor = Math.max(0.0005, 0.9 * noiseFloor + 0.1 * low);
    const thr = Math.max(0.004, 3 * noiseFloor);
    let n = 0;
    for (let f = 0; f < frames; f++) if (rms[f] > thr) n++;
    return n / frames;
  }

  function downsample(f32, from) {
    if (from === TARGET_SR) return f32;
    const ratio = from / TARGET_SR;
    const out = new Float32Array(Math.floor(f32.length / ratio));
    for (let i = 0; i < out.length; i++) {
      const s = Math.floor(i * ratio);
      const e = Math.min(f32.length, Math.floor((i + 1) * ratio));
      let acc = 0;
      for (let j = s; j < e; j++) acc += f32[j];
      out[i] = acc / Math.max(1, e - s);
    }
    return out;
  }

  function flush() {
    if (!bufLen || !ctx) return;
    const all = new Float32Array(bufLen);
    let o = 0;
    for (const b of buf) { all.set(b, o); o += b.length; }
    buf = []; bufLen = 0;
    const pcm = downsample(all, ctx.sampleRate);
    let sum = 0;
    const i16 = new Int16Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) {
      const v = Math.max(-1, Math.min(1, pcm[i]));
      sum += v * v;
      i16[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
    }
    const bytes = new Uint8Array(i16.buffer);
    let bin = '';
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    chrome.runtime.sendMessage({ type: 'asr-chunk', seq: seq++, pcm16_b64: btoa(bin), captureEnd: Date.now(),
      rms: Math.sqrt(sum / Math.max(1, pcm.length)), speechRatio: speechRatio(pcm),
      ms: Math.round(pcm.length / TARGET_SR * 1000) }).catch(() => {});
  }

  async function start(msg) {
    await stop();
    if (msg.testUrl && globalThis.ULT && globalThis.ULT.TEST_AUDIO) {
      // Test builds only: an <audio> element stands in for chrome.tabCapture.
      media = new Audio(msg.testUrl);
      media.crossOrigin = 'anonymous';
      ctx = new AudioContext();
      const src = ctx.createMediaElementSource(media);
      await setupGraph(src);
      await media.play();
    } else {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { mandatory: { chromeMediaSource: 'tab', chromeMediaSourceId: msg.streamId } }, video: false });
      ctx = new AudioContext();
      const src = ctx.createMediaStreamSource(stream);
      await setupGraph(src);
    }
    timer = setInterval(flush, msg.chunkMs || 2000);
    return { sampleRate: ctx.sampleRate };
  }

  async function setupGraph(src) {
    src.connect(ctx.destination); // keep the tab audible while capturing
    await ctx.audioWorklet.addModule(chrome.runtime.getURL('pcm-worklet.js'));
    node = new AudioWorkletNode(ctx, 'pcm-tap');
    node.port.onmessage = (e) => { buf.push(e.data); bufLen += e.data.length; };
    src.connect(node);
  }

  async function stop() {
    clearInterval(timer);
    timer = null;
    flush();
    if (stream) stream.getTracks().forEach((t) => t.stop());
    if (media) { media.pause(); media.src = ''; }
    if (ctx) await ctx.close().catch(() => {});
    stream = media = ctx = node = null;
    buf = []; bufLen = 0;
  }

  chrome.runtime.onMessage.addListener((msg, sender, reply) => {
    if (!msg || msg.target !== 'offscreen' || sender.id !== chrome.runtime.id) return false;
    (msg.type === 'asr-start' ? start(msg) : msg.type === 'asr-stop' ? stop() : Promise.resolve(null))
      .then((d) => reply({ ok: true, data: d }), (e) => reply({ ok: false, error: String(e && e.message || e) }));
    return true;
  });
})();
