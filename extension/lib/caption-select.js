/* CaptionSelector — decides which on-page caption source to read. Pure logic
 * (no DOM), unit-tested in Node.
 *
 * Udemy can render the current caption in different places depending on the
 * user's own "display under video" setting (and possibly other layouts we
 * have not seen). The DOM adapter therefore observes several *sources* at
 * once and hands one observation per source to update() on every read:
 *
 *   { id, conf, text, placement, visible, changes? }
 *     conf      3 = Udemy-specific stable attribute (data-purpose)
 *               2 = Udemy-specific id/class pattern
 *               1 = generic player/caption naming
 *               0 = heuristic (element near the video whose text keeps changing)
 *     placement 'over' | 'under' | 'far' | 'hidden' | 'outside-fullscreen'
 *               (relative to the <video>)
 *     changes   only for conf 0: change count measured by the tracker
 *
 * Rules
 *  - Only sources that currently have text compete (an empty container never
 *    ends the search — v0.1 bug).
 *  - The active source is sticky while it has text, so two containers showing
 *    the same caption never cause a double emission / double translation.
 *  - It switches when the active source is empty and another one has text
 *    (placement switched), when it became invisible while a visible one has
 *    text, or when it is stuck on old text while another source keeps
 *    changing (stale container).
 *  - Weaker sources must prove they are live captions: conf 2 must have
 *    changed >= 2 times (appearing counts as one) and not be far from the
 *    video, conf 1 must additionally sit over/under the video, heuristics need
 *    >= 3 changes. Static page text never qualifies. Cost: in a placement
 *    whose only source is conf 2, the first caption after page load is not
 *    translated (Udemy's own caption stays visible for it).
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const NEAR = new Set(['over', 'under']);
  const KEEP_CHANGES = 6;

  /** True when two texts differ only in digits (countdowns, timers). */
  function digitOnlyChange(a, b) {
    const strip = (s) => (s || '').replace(/\d+/g, '#');
    return a !== b && strip(a) === strip(b);
  }

  class CaptionSelector {
    constructor({ now } = {}) {
      this.now = now || (() => Date.now());
      this.state = new Map(); // id -> {text, changeTimes[]}
      this.current = null; // id of the active source
    }

    /** New lecture: forget history, but keep which *kind* of source was
     * active so the first caption of the next lecture is not lost. */
    reset() {
      this.state.clear();
    }

    /** Full reset (extension restarted / disabled). */
    clear() {
      this.state.clear();
      this.current = null;
    }

    _track(observations) {
      const t = this.now();
      const seen = new Set();
      for (const o of observations) {
        seen.add(o.id);
        let st = this.state.get(o.id);
        if (!st) { st = { text: '', changeTimes: [] }; this.state.set(o.id, st); }
        const text = o.text || '';
        if (text !== st.text) {
          if (!digitOnlyChange(st.text, text)) {
            st.changeTimes.push(t);
            if (st.changeTimes.length > KEEP_CHANGES) st.changeTimes.shift();
          }
          st.text = text;
        }
      }
      // A source that disappeared from the DOM is "empty" now (element
      // recreated per cue, or container unmounted after a placement switch).
      for (const [id, st] of this.state) {
        if (!seen.has(id) && st.text) {
          st.text = '';
          st.changeTimes.push(t);
          if (st.changeTimes.length > KEEP_CHANGES) st.changeTimes.shift();
        }
      }
    }

    _qualified(o) {
      if (!o.text) return false;
      if (o.id === this.current) return true;
      const st = this.state.get(o.id);
      const changes = o.conf === 0 ? o.changes || 0 : st ? st.changeTimes.length : 0;
      if (o.conf >= 3) return true;
      // Class/id-pattern sources must prove they are live (appeared + changed
      // at least once more): a static box that merely shares a class name
      // (e.g. Udemy's generic "well" component) never qualifies.
      if (o.conf === 2) return changes >= 2 && o.placement !== 'far';
      if (o.conf === 1) return NEAR.has(o.placement) && changes >= 2;
      return NEAR.has(o.placement) && changes >= 3;
    }

    _rank(a, b) {
      // visible first, higher confidence, near the video, most recent change
      if (!!b.visible !== !!a.visible) return b.visible ? 1 : -1;
      if (b.conf !== a.conf) return b.conf - a.conf;
      const an = NEAR.has(a.placement) ? 1 : 0;
      const bn = NEAR.has(b.placement) ? 1 : 0;
      if (bn !== an) return bn - an;
      return this._lastChange(b.id) - this._lastChange(a.id);
    }

    _lastChange(id) {
      const st = this.state.get(id);
      return st && st.changeTimes.length ? st.changeTimes[st.changeTimes.length - 1] : 0;
    }

    /**
     * @param {object[]} observations one per source (see header)
     * @returns {{text: string, source: object|null, switched: boolean}}
     */
    update(observations, { playing = true } = {}) {
      this._track(observations);
      const cands = observations.filter((o) => this._qualified(o));
      const prev = this.current;
      let chosen = cands.find((o) => o.id === this.current) || null;

      if (chosen) {
        const others = cands.filter((o) => o !== chosen);
        if (!chosen.visible && others.some((o) => o.visible)) {
          chosen = others.filter((o) => o.visible).sort((a, b) => this._rank(a, b))[0];
        } else if (playing && others.length) {
          // Stale container: our text has not changed while another source
          // changed at least twice since.
          const since = this._lastChange(chosen.id);
          const livelier = others.filter((o) => {
            const st = this.state.get(o.id);
            return st && st.changeTimes.filter((x) => x > since).length >= 2 && o.text !== chosen.text;
          });
          if (livelier.length) chosen = livelier.sort((a, b) => this._rank(a, b))[0];
        }
      } else if (cands.length) {
        chosen = cands.slice().sort((a, b) => this._rank(a, b))[0];
      }

      if (chosen) this.current = chosen.id;
      return { text: chosen ? chosen.text : '', source: chosen, switched: !!chosen && chosen.id !== prev };
    }
  }

  ULT.CaptionSelector = CaptionSelector;
  ULT.digitOnlyChange = digitOnlyChange;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
