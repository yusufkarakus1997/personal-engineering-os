/* Adapter 2/3: captions the player renders into the DOM.
 *
 * Udemy renders the current cue in different places depending on the user's
 * own caption settings:
 *   - over the video:   [id$="-captions-display-container"] > [data-purpose="captions-cue-text"]
 *                        (verified on the user's machine with "display under video" OFF)
 *   - under the video:  a different container; the over-video container stays
 *                        in the DOM but EMPTY (observed by the user). Its exact
 *                        markup is NOT verified — candidates below come from
 *                        Udemy's 2023 source ("well--container/--text") plus
 *                        generic patterns, backed by a heuristic tracker.
 *
 * v0.1 stopped at the first selector that matched anything, so the empty
 * over-video container hid the under-video caption, and it only observed the
 * player subtree. v0.1.1 evaluates every strategy, reads the source that
 * actually has text (lib/caption-select.js decides), observes the whole
 * document (filtered + throttled) so newly created containers are seen, and
 * never changes Udemy's own caption settings.
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  // conf: see lib/caption-select.js. hide: may be made invisible when the
  // user enables "hide Udemy's own captions" (only Udemy-specific names).
  // strict: candidate must not sit inside page chrome (buttons, menus, nav...).
  const STRATEGIES = [
    { id: 'cue-text', sel: '[data-purpose="captions-cue-text"]', conf: 3, hide: true },
    { id: 'display-container-cue', sel: '[id$="-captions-display-container"] [class*="cue-text"]', conf: 3, hide: true },
    { id: 'display-container', sel: '[id$="-captions-display-container"]', conf: 2, hide: true },
    { id: 'captions-display-class', sel: '[class*="captions-display"][class*="cue-text"], [class*="captions-display"][class*="captions-container"]', conf: 2, hide: true },
    { id: 'well-text', sel: '[class*="well--text"]', conf: 2, hide: true },
    { id: 'well-container', sel: '[class*="well--container"]', conf: 2, hide: true },
    { id: 'vjs', sel: '.vjs-text-track-display .vjs-text-track-cue', conf: 2, hide: true },
    // v0.5.0 YouTube (public player markup; NOT verified on youtube.com here → MANUAL_REQUIRED)
    { id: 'ytp', sel: '.ytp-caption-window-container .ytp-caption-segment', conf: 2, hide: true },
    { id: 'shaka', sel: '.shaka-text-container', conf: 2, hide: true },
    { id: 'caption-purpose', sel: '[data-purpose*="caption" i]', conf: 1, hide: false, strict: true },
    { id: 'caption-class', sel: '[class*="caption" i][class*="cue" i], [class*="caption" i][class*="text" i], [class*="subtitle" i]', conf: 1, hide: false, strict: true },
  ];

  // Page chrome that can never be the caption.
  const EXCLUDE_ALWAYS = [
    '[data-ult]', '[data-purpose="transcript-panel"]', '[class*="transcript--"]',
    '[data-purpose="video-control-bar"]', '[data-purpose="video-controls"]',
    '[role="menu"]', '[role="menuitem"]', '[role="menuitemradio"]', '[role="listbox"]',
    '[role="dialog"]', '[role="tooltip"]', 'button', 'select', 'input', 'textarea',
  ].join(',');
  const EXCLUDE_STRICT = EXCLUDE_ALWAYS + ',label,nav,header,footer,aside,a,[role="button"],[aria-haspopup]';

  const MIN_READ_INTERVAL_MS = 40;
  const HEUR_WINDOW_MS = 30000;
  const HIDDEN_ATTR = 'data-ult-hidden';

  function textOf(el) {
    // innerText respects <br>/blocks and works with opacity:0 (our hiding).
    // For display:none ancestors it is '' -> fall back to textContent.
    const t = typeof el.innerText === 'string' && el.innerText ? el.innerText : el.textContent;
    return t || '';
  }

  function excluded(el, strict) {
    try { return !!el.closest(strict ? EXCLUDE_STRICT : EXCLUDE_ALWAYS); } catch (_) { return true; }
  }

  function placementOf(el, vr) {
    // In fullscreen the video covers the whole viewport, so geometry says
    // nothing about elements outside the fullscreen element (they are laid
    // out behind it). They are only readable through a known container.
    const fs = document.fullscreenElement;
    if (fs && !fs.contains(el)) return 'outside-fullscreen';
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) return 'hidden';
    const cx = r.left + r.width / 2;
    if (cx < vr.left - 20 || cx > vr.right + 20) return 'far';
    const cy = r.top + r.height / 2;
    if (cy >= vr.top && cy <= vr.bottom) return 'over';
    if (r.top >= vr.bottom - 12 && r.top <= vr.bottom + 160) return 'under';
    return 'far';
  }

  function describe(el) {
    const parts = [];
    let e = el;
    for (let i = 0; e && e.nodeType === 1 && i < 4; i++, e = e.parentElement) {
      let s = e.tagName.toLowerCase();
      if (e.id) s += `#${e.id}`;
      const dp = e.getAttribute('data-purpose');
      if (dp) s += `[data-purpose="${dp}"]`;
      const cls = (typeof e.className === 'string' ? e.className : '').trim().split(/\s+/).filter(Boolean)[0];
      if (cls) s += `.${cls}`;
      parts.unshift(s);
    }
    return parts.join(' > ');
  }

  class DomCaptionAdapter extends ULT.CaptionAdapter {
    get name() { return 'dom'; }
    get priority() { return 20; }

    constructor(video, emit, opts) {
      super(video, emit, opts);
      this.observer = null;
      this.selector = new ULT.CaptionSelector();
      this.heur = new Map(); // element -> {text, times[]}
      this.hidden = new Set();
      this.containers = new Map(); // strategy id -> Set(parent elements seen near the video)
      this.activeId = null;
      this.activePlacement = null;
      this._timer = null;
      this._poll = null;
      this._lastRead = 0;
      this._micro = false;
    }

    start() {
      super.start();
      this.observer = new MutationObserver((records) => this._onMutations(records));
      this.observer.observe(document.body || document.documentElement,
        { childList: true, subtree: true, characterData: true });
      // Safety net; does not count for the mutation throttle, so a caption
      // change right after a poll is still read in the same frame.
      this._poll = setInterval(() => this.read({ poll: true }), 1000);
      this.read();
    }

    stop() {
      super.stop();
      if (this.observer) this.observer.disconnect();
      this.observer = null;
      clearInterval(this._poll);
      clearTimeout(this._timer);
      this._timer = null;
      this._unhideAll();
      this.heur.clear();
    }

    resync() {
      super.resync();
      // Like the poll, a resync read must not delay the next mutation read:
      // after a seek the player usually re-renders the caption right after.
      this.read({ poll: true });
    }

    /** Lesson changed: forget which container was active. */
    reset() {
      this.selector.reset();
      this.heur.clear();
      this.containers.clear();
      this._unhideAll();
      this.activeId = null;
      this.resync();
    }

    // ------------------------------------------------------------ observing
    _onMutations(records) {
      let relevant = false;
      const playing = !this.video.paused && !this.video.ended;
      const seen = new Set();
      for (const r of records) {
        const el = r.type === 'characterData' ? r.target.parentElement : r.target;
        if (!el || el.nodeType !== 1 || seen.has(el)) continue;
        seen.add(el);
        if (el.closest && el.closest('[data-ult]')) continue; // our overlay
        // Only mutations that can change caption text trigger a read: a
        // caption appearing/disappearing (nodes added/removed) or text with
        // letters. Timers like "0:42" are ignored.
        if (r.type === 'childList' ? r.addedNodes.length + r.removedNodes.length > 0 : ULT.hasLetters(r.target.data)) {
          relevant = true;
        }
        if (playing) this._trackHeuristic(el);
      }
      if (relevant) this._schedule();
    }

    _trackHeuristic(el) {
      // textContent: cheap, no forced layout. Large subtrees (lists, panels)
      // are rejected before any normalisation work.
      const raw = el.textContent || '';
      if (raw.length > 600 || el.childElementCount > 12) return;
      if (excluded(el, true)) return;
      const text = ULT.normalizeCueText(raw);
      if (!text || text.length > 300 || !ULT.hasLetters(text)) return;
      let st = this.heur.get(el);
      if (!st) {
        if (this.heur.size > 300) this._pruneHeuristic();
        st = { text, times: [] };
        this.heur.set(el, st);
        return;
      }
      if (st.text !== text) {
        if (!ULT.digitOnlyChange(st.text, text)) st.times.push(Date.now());
        if (st.times.length > 8) st.times.shift();
        st.text = text;
      }
    }

    _pruneHeuristic() {
      const cutoff = Date.now() - HEUR_WINDOW_MS;
      for (const [el, st] of this.heur) {
        if (!el.isConnected || !st.times.length || st.times[st.times.length - 1] < cutoff) this.heur.delete(el);
      }
    }

    _schedule() {
      if (this._timer || this._micro) return;
      const since = performance.now() - this._lastRead;
      if (since >= MIN_READ_INTERVAL_MS) {
        // Same task as the mutation: the overlay changes in the very frame
        // the player changes its caption (no 1-frame lag).
        this._micro = true;
        queueMicrotask(() => { this._micro = false; this.read(); });
      } else {
        this._timer = setTimeout(() => { this._timer = null; this.read(); }, MIN_READ_INTERVAL_MS - since);
      }
    }

    // -------------------------------------------------------------- reading
    _observations(vr) {
      const obs = [];
      for (const s of STRATEGIES) {
        let els;
        try { els = Array.from(document.querySelectorAll(s.sel)); } catch (_) { continue; }
        els = els.filter((el) => !excluded(el, !!s.strict));
        if (!els.length) continue;
        // innermost matches only (container + child would duplicate text)
        els = els.filter((el) => !els.some((o) => o !== el && el.contains(o)));
        const placed = els.map((el) => ({ el, placement: placementOf(el, vr) }));
        // Only elements that belong to this video: over / directly under it,
        // or inside a container that was seen there before (keeps working in
        // fullscreen, where an under-video box is laid out elsewhere). Text
        // far from the video (e.g. a static notice using the same "well"
        // component) is never read.
        const near = placed.filter((p) => p.placement === 'over' || p.placement === 'under');
        let known = this.containers.get(s.id);
        if (near.length && !(known && known.size)) {
          known = new Set();
          this.containers.set(s.id, known);
          for (const p of near) if (p.el.parentElement) known.add(p.el.parentElement);
        }
        if (known) for (const c of known) if (!c.isConnected) known.delete(c);
        const inKnown = (p) => known && [...known].some((c) => c === p.el || c.contains(p.el));
        // Prefer the container this strategy was already reading (so another
        // near element with the same class is not merged into the caption).
        const nearKnown = near.filter(inKnown);
        const use = nearKnown.length ? nearKnown : near.length ? near : placed.filter(inKnown);
        if (!use.length) continue;
        const texts = use.map((p) => ULT.normalizeCueText(textOf(p.el))).filter(Boolean);
        const text = Array.from(new Set(texts)).join(' ');
        const placement = (use.find((p) => ULT.normalizeCueText(textOf(p.el))) || use[0]).placement;
        obs.push({ id: s.id, conf: s.conf, sel: s.sel, hide: s.hide, text, placement,
          visible: placement !== 'hidden', els: use.map((p) => p.el) });
      }
      const h = this._bestHeuristic(vr);
      if (h) obs.push(h);
      return obs;
    }

    _bestHeuristic(vr) {
      const now = Date.now();
      let best = null;
      for (const [el, st] of this.heur) {
        if (!el.isConnected) { this.heur.delete(el); continue; }
        const recent = st.times.filter((x) => now - x < HEUR_WINDOW_MS).length;
        if (recent < 3) continue;
        const placement = placementOf(el, vr);
        if (placement !== 'over' && placement !== 'under') continue;
        const text = ULT.normalizeCueText(textOf(el));
        if (text.length > 300) continue;
        if (!best || recent > best.changes) {
          best = { id: 'heuristic', conf: 0, sel: describe(el), hide: false, text, placement,
            visible: true, changes: recent, els: [el] };
        }
      }
      return best;
    }

    read({ poll = false } = {}) {
      if (!this.active || !this.video.isConnected) return;
      if (!poll) this._lastRead = performance.now();
      this.readCount = (this.readCount || 0) + 1; // diagnostics: observer cost on real pages
      const vr = this.video.getBoundingClientRect();
      const observations = this._observations(vr);
      const playing = !this.video.paused && !this.video.ended;
      const res = this.selector.update(observations, { playing });
      const src = res.source;
      if (src && (src.id !== this.activeId || src.placement !== this.activePlacement)) {
        this.activeId = src.id;
        this.activePlacement = src.placement;
        this.emit({ type: 'diag', source: this.name, strategy: src.id, selector: src.sel, placement: src.placement,
          candidates: observations.map((o) => `${o.id}:${o.placement}:${o.text ? 'text' : 'empty'}`).join(' ') });
      }
      if (src) this._hide(src);
      this.emitCue(res.text);
    }

    // --------------------------------------------------------------- hiding
    /** Mark the active Udemy-specific source so overlay.css can make it
     * invisible (only while html.ult-hide-native is set). opacity:0 keeps the
     * text readable for us; nothing else about Udemy's DOM or settings changes. */
    _hide(src) {
      const want = new Set();
      if (src.hide && src.text) {
        for (const el of src.els) {
          want.add(el);
          const p = el.parentElement;
          // Parent too (avoids a flash when the text node is recreated), but
          // only if it is a small caption-only box, never a layout container.
          if (p && !p.contains(this.video) && ULT.normalizeCueText(textOf(p)) === ULT.normalizeCueText(textOf(el))) {
            const r = p.getBoundingClientRect();
            if (r.height < window.innerHeight * 0.3) want.add(p);
          }
        }
      }
      for (const el of this.hidden) {
        if (!want.has(el) && !(src.hide && !src.text && el.isConnected)) { el.removeAttribute(HIDDEN_ATTR); this.hidden.delete(el); }
      }
      for (const el of want) {
        if (!this.hidden.has(el)) { el.setAttribute(HIDDEN_ATTR, ''); this.hidden.add(el); }
      }
    }

    _unhideAll() {
      for (const el of this.hidden) el.removeAttribute(HIDDEN_ATTR);
      this.hidden.clear();
      document.querySelectorAll(`[${HIDDEN_ATTR}]`).forEach((el) => el.removeAttribute(HIDDEN_ATTR));
    }
  }

  ULT.adapters.DomCaptionAdapter = DomCaptionAdapter;
  ULT.adapters.DOM_STRATEGIES = STRATEGIES;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
