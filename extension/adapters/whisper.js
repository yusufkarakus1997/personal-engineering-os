/* Source 5 (lowest priority): local Whisper transcription of the tab audio.
 * Only active after the user started it from the popup. Cues arrive late by
 * nature (speech must end before it can be transcribed), so each cue is shown
 * as soon as it arrives for its spoken duration (min 2.5 s), and replaced by
 * the next one. Higher-priority caption sources outrank it in AdapterHub. */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  class WhisperAdapter extends ULT.CaptionAdapter {
    get name() { return 'whisper'; }
    get priority() { return 1; }

    constructor(video, emit, opts) {
      super(video, emit, opts);
      this.clearTimer = null;
    }

    start() { super.start(); }

    stop() {
      super.stop();
      clearTimeout(this.clearTimer);
    }

    /** cues: [{start, end, text}] in video time. */
    push(cues) {
      if (!this.active || !cues || !cues.length) return;
      for (const c of cues) {
        this.emitCue(c.text, { start: c.start, end: c.end });
        clearTimeout(this.clearTimer);
        const ms = Math.max(2500, (c.end - c.start) * 1000 / Math.max(0.25, this.video.playbackRate || 1));
        this.clearTimer = setTimeout(() => this.emitCue(''), ms);
      }
    }
  }

  ULT.adapters.WhisperAdapter = WhisperAdapter;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
