/* Caption adapter infrastructure.
 *
 * A caption adapter watches one source of captions for a given <video> and
 * reports changes through ``emit``:
 *   emit({type: 'cue',  text, index?, source})   – caption on screen changed
 *   emit({type: 'list', texts: [...], source})   – full ordered cue list known
 *   emit({type: 'active', index, source})        – player highlights cue #index
 *
 * Several adapters run at the same time. AdapterHub arbitrates: the
 * highest-priority source that has recently produced cues wins, so the
 * extension never depends on one CSS selector.
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});
  ULT.adapters = ULT.adapters || {};

  /** Abstract base. Subclasses implement start()/stop(), optionally resync(). */
  class CaptionAdapter {
    constructor(video, emit, opts = {}) {
      this.video = video;
      this.emit = emit;
      this.opts = opts;
      this.active = false;
      this.lastText = null;
    }
    get name() { return 'base'; }
    get priority() { return 0; } // higher wins
    start() { this.active = true; }
    stop() { this.active = false; }
    /** Forget the last reported cue and report the current one again. */
    resync() { this.lastText = null; }
    /** New lecture: drop any per-lecture state, then resync. */
    reset() { this.resync(); }
    emitCue(text, extra = {}) {
      const t = ULT.normalizeCueText(text);
      if (t === this.lastText) return;
      this.lastText = t;
      this.emit(Object.assign({ type: 'cue', text: t, source: this.name }, extra));
    }
  }
  ULT.CaptionAdapter = CaptionAdapter;

  /** Runs several adapters and forwards only the winning source's cues. */
  class AdapterHub {
    constructor(onEvent, { holdMs = 8000, now } = {}) {
      this.onEvent = onEvent;
      this.adapters = [];
      this.holdMs = holdMs;
      this.now = now || (() => Date.now());
      this.lastSeen = new Map(); // adapter name -> timestamp of last non-empty cue
      this.winner = null;
    }

    add(adapter) { this.adapters.push(adapter); return adapter; }

    start() { for (const a of this.adapters) { try { a.start(); } catch (e) { console.warn('[ULT] adapter', a.name, e); } } }

    stop() {
      for (const a of this.adapters) { try { a.stop(); } catch (_) { /* ignore */ } }
      this.adapters = [];
      this.winner = null;
      this.lastSeen.clear();
    }

    resync() { for (const a of this.adapters) a.resync(); }

    reset() {
      this.lastSeen.clear();
      this.winner = null;
      for (const a of this.adapters) a.reset();
    }

    /** Bound to each adapter as its emit function. */
    handle(adapter, ev) {
      if (ev.type !== 'cue') { this.onEvent(ev, adapter); return; }
      const t = this.now();
      if (ev.text) this.lastSeen.set(adapter.name, t);
      // Is a higher-priority adapter alive (produced cues recently)?
      for (const other of this.adapters) {
        if (other === adapter || other.priority <= adapter.priority) continue;
        const seen = this.lastSeen.get(other.name);
        if (seen !== undefined && t - seen < this.holdMs) return; // outranked
      }
      if (ev.text) this.winner = adapter.name;
      this.onEvent(ev, adapter);
    }

    emitterFor(adapterFactory) {
      let adapter = null;
      const emit = (ev) => this.handle(adapter, ev);
      adapter = adapterFactory(emit);
      return this.add(adapter);
    }
  }
  ULT.AdapterHub = AdapterHub;

  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
