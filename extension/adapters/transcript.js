/* Prefetch source: Udemy's transcript side panel.
 *
 * When the user opens the transcript panel (normal player UI), every caption
 * line of the lecture is in the DOM. We read them so upcoming lines can be
 * translated before they are spoken. Only text already displayed to the user
 * is read; nothing is fetched from Udemy's servers.
 *
 *   [data-purpose="transcript-panel"]
 *     p[data-purpose="transcript-cue" | "transcript-cue-active"]
 *       span[data-purpose="cue-text"]
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const PANEL_SELECTORS = ['[data-purpose="transcript-panel"]', '[class*="transcript--transcript-panel"]'];
  const CUE_SELECTOR = '[data-purpose="transcript-cue"], [data-purpose="transcript-cue-active"]';
  const TEXT_SELECTOR = '[data-purpose="cue-text"]';
  const ACTIVE_SELECTOR = '[data-purpose="transcript-cue-active"]';

  class TranscriptAdapter extends ULT.CaptionAdapter {
    get name() { return 'transcript'; }
    get priority() { return 5; }

    constructor(video, emit, opts) {
      super(video, emit, opts);
      this.panel = null;
      this.panelObserver = null;
      this._sig = '';
      this._active = -2;
      this._timer = null;
      this._scheduled = false;
    }

    start() {
      super.start();
      // The panel lives outside the player and can open/close at any time:
      // a cheap periodic check finds it; an observer tracks its changes.
      this._timer = setInterval(() => this._check(), 1500);
      this._check();
    }

    stop() {
      super.stop();
      clearInterval(this._timer);
      this._detachPanel();
    }

    resync() { this._sig = ''; this._active = -2; this._read(); }

    _findPanel() {
      for (const sel of PANEL_SELECTORS) {
        const el = document.querySelector(sel);
        if (el) return el;
      }
      return null;
    }

    _check() {
      const panel = this._findPanel();
      if (panel !== this.panel) {
        this._detachPanel();
        this.panel = panel;
        if (panel) {
          this.panelObserver = new MutationObserver(() => this._schedule());
          this.panelObserver.observe(panel, { childList: true, subtree: true, characterData: true,
            attributes: true, attributeFilter: ['data-purpose', 'class'] });
        } else if (this._sig) {
          this._sig = '';
          this.emit({ type: 'list-cleared', source: this.name });
        }
      }
      this._read();
    }

    _detachPanel() {
      if (this.panelObserver) this.panelObserver.disconnect();
      this.panelObserver = null;
      this.panel = null;
    }

    _schedule() {
      if (this._scheduled) return;
      this._scheduled = true;
      setTimeout(() => { this._scheduled = false; this._read(); }, 50);
    }

    _read() {
      if (!this.active || !this.panel) return;
      const cues = Array.from(this.panel.querySelectorAll(CUE_SELECTOR));
      if (!cues.length) return;
      const texts = cues.map((c) => {
        const span = c.querySelector(TEXT_SELECTOR);
        return ULT.normalizeCueText((span || c).textContent);
      });
      const sig = texts.length + '|' + texts[0] + '|' + texts[texts.length - 1];
      if (sig !== this._sig) {
        this._sig = sig;
        this.emit({ type: 'list', texts, source: this.name });
      }
      const activeEl = this.panel.querySelector(ACTIVE_SELECTOR);
      const idx = activeEl ? cues.indexOf(activeEl) : -1;
      if (idx !== this._active) {
        this._active = idx;
        this.emit({ type: 'active', index: idx, source: this.name });
      }
    }
  }

  ULT.adapters.TranscriptAdapter = TranscriptAdapter;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
