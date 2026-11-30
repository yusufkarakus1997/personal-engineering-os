/* Adapter 1 (preferred when available): HTML5 video.textTracks + cuechange.
 *
 * Gives exact timing and the complete cue list (enables prefetch). Udemy's
 * desktop player currently renders captions itself (no text tracks), so on
 * Udemy this adapter usually stays idle and the DOM adapter takes over; it is
 * kept first in line because it is the most robust source whenever a track
 * exists (other players, future Udemy versions, mobile mode).
 *
 * We never change a track's mode: we only read tracks that the player (i.e.
 * the user) already enabled ("showing" or "hidden").
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const isCaptionKind = (t) => t.kind === 'subtitles' || t.kind === 'captions';
  const isEnglish = (t) => /^en\b/i.test(t.language || '') || /english/i.test(t.label || '');

  class TextTrackAdapter extends ULT.CaptionAdapter {
    get name() { return 'texttrack'; }
    get priority() { return 30; }

    constructor(video, emit, opts) {
      super(video, emit, opts);
      this.track = null;
      this._onCueChange = () => this._readActive();
      this._onTracks = () => this._pickTrack();
      this._poll = null;
      this._listSig = '';
    }

    start() {
      super.start();
      const tl = this.video.textTracks;
      if (!tl) return;
      tl.addEventListener('addtrack', this._onTracks);
      tl.addEventListener('change', this._onTracks);
      tl.addEventListener('removetrack', this._onTracks);
      this._pickTrack();
      // Cue lists of streamed tracks grow over time; refresh periodically.
      this._poll = setInterval(() => { this._pickTrack(); this._publishList(); }, 3000);
    }

    stop() {
      super.stop();
      const tl = this.video.textTracks;
      if (tl) {
        tl.removeEventListener('addtrack', this._onTracks);
        tl.removeEventListener('change', this._onTracks);
        tl.removeEventListener('removetrack', this._onTracks);
      }
      this._setTrack(null);
      clearInterval(this._poll);
    }

    resync() { super.resync(); this._readActive(); }

    _pickTrack() {
      const tl = this.video.textTracks;
      if (!tl) return;
      const usable = Array.from(tl).filter((t) => isCaptionKind(t) && t.mode !== 'disabled');
      const best = usable.find(isEnglish) || usable[0] || null;
      if (best !== this.track) this._setTrack(best);
    }

    _setTrack(track) {
      if (this.track) this.track.removeEventListener('cuechange', this._onCueChange);
      this.track = track;
      this._listSig = '';
      if (track) {
        track.addEventListener('cuechange', this._onCueChange);
        this._publishList();
        this._readActive();
      }
    }

    _publishList() {
      const cues = this.track && this.track.cues;
      if (!cues || !cues.length) return;
      const sig = `${cues.length}:${cues[0].startTime}:${cues[cues.length - 1].endTime}`;
      if (sig === this._listSig) return;
      this._listSig = sig;
      const texts = Array.from(cues, (c) => ULT.normalizeCueText(c.text));
      const times = Array.from(cues, (c) => [c.startTime, c.endTime]); // translations bind to these
      this.emit({ type: 'list', texts, times, source: this.name });
    }

    _readActive() {
      if (!this.active || !this.track) return;
      const active = this.track.activeCues;
      if (!active || !active.length) { this.emitCue(''); return; }
      const text = Array.from(active, (c) => c.text).join(' ');
      let index;
      const cues = this.track.cues;
      if (cues && active.length === 1) {
        for (let i = 0; i < cues.length; i++) if (cues[i] === active[0]) { index = i; break; }
      }
      this.emitCue(text, { index });
    }
  }

  ULT.adapters.TextTrackAdapter = TextTrackAdapter;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
