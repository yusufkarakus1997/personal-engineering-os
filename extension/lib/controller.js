/* SubtitleController — decides what the overlay shows. Pure logic, no DOM.
 *
 * Correctness rule that prevents stale subtitles: a translation is only ever
 * rendered for the cue that is on screen *right now*. Results are keyed by
 * the translated text (the "unit"), every response is checked against the
 * current cue + epoch before rendering, and seek / lesson change bump the
 * epoch, clear the screen and abort everything in flight.
 *
 * Dependencies are injected so the class runs unchanged in Node tests:
 *   translate(text, {context, priority, signal}) -> Promise<{translation}>
 *   translateBatch(items[{id,text}], {context, priority, signal})
 *        -> Promise<{results:[{id, translation, error}]}>
 *   render({en, tr, state})   state: 'empty'|'pending'|'done'|'error'
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const ERROR_RETRY_MS = 5000;
  // After a seek the player may still show (or a resync may re-read) the
  // caption from *before* the seek for a moment. Such a re-emission is held
  // back this long; a different caption is shown at once.
  const SEEK_GUARD_MS = 250;
  // v0.2.0 translation modes (popup: Hızlı / Dengeli / Kalite).
  //   context      preceding lines sent with a live request
  //   following    upcoming units sent as reference (needs a cue list)
  //   merge        sentence merging allowed (also needs the user setting)
  //   lookaheadSec prefetch horizon in *playback* seconds (adapts to cue rate)
  //   chunk        prefetch batch size
  const MODES = Object.freeze({
    fast: { context: 1, following: 0, merge: false, lookaheadSec: 15, chunk: 4, maxCues: 3, maxChars: 220 },
    balanced: { context: 3, following: 0, merge: true, lookaheadSec: 45, chunk: 6, maxCues: 3, maxChars: 220 },
    quality: { context: 6, following: 2, merge: true, lookaheadSec: 90, chunk: 6, maxCues: 4, maxChars: 300 },
  });
  const DEFAULT_CUE_INTERVAL_MS = 3000;
  const MIN_AHEAD = 4;
  const MAX_AHEAD = 48;
  const TRANSCRIPT_MAX = 5000;

  function isAbort(err) {
    return err && (err.name === 'AbortError' || err.code === 'aborted');
  }

  class SubtitleController {
    constructor({ translate, translateBatch, render, now, log, seekGuardMs, setTimer, getTime } = {}) {
      this._translate = translate;
      this._translateBatch = translateBatch || null;
      this._render = render || (() => {});
      this._now = now || (() => Date.now());
      this._log = log || (() => {});
      this._seekGuardMs = seekGuardMs != null ? seekGuardMs : SEEK_GUARD_MS;
      this._setTimer = setTimer || ((fn, ms) => setTimeout(fn, ms));
      this.seekGuard = null; // {text, until}
      this._getTime = getTime || null; // media time source (video.currentTime) for the transcript log
      this.cueIntervalMs = null; // EMA of the time between captions (wall clock: includes playback rate)
      this._lastCueAt = null;
      this.playbackRate = 1;
      this.transcriptLog = []; // [{start, end, en, unit}] for the current lesson
      this._openEntry = null;
      this._lastTime = null;
      this.lastRaw = null; // last text reported by the adapters (even if held back)
      this.settings = Object.assign({}, ULT.DEFAULT_SETTINGS);
      this.epoch = 0; // bumped by seek / lesson change
      this.gen = 0; // bumped when translations become invalid (glossary toggle, lesson change)
      this.seq = 0;
      this.current = null; // {text, unit, idx, epoch, seq}
      this.store = new Map(); // unit -> {state:'done'|'pending'|'error', tr, at}
      this.live = new Map(); // unit -> {ac, seq}
      this.history = [];
      this.cueList = null; // {texts, groups, cueToGroup, source}
      this.lastIndex = -1;
      this.activeHint = -1;
      this.prefetchAc = null;
      this.prefetchRunning = false;
      this.stats = { cues: 0, rendersDone: 0, staleDropped: 0, liveRequests: 0, prefetched: 0, errors: 0 };
    }

    // ------------------------------------------------------------ settings
    setSettings(s) {
      const prev = this.settings;
      this.settings = Object.assign({}, ULT.DEFAULT_SETTINGS, s);
      if (prev.useGlossary !== this.settings.useGlossary) {
        // Translations depend on the glossary flag: forget them all.
        this._invalidateTranslations();
      }
      if (prev.mode !== this.settings.mode && this.cueList) {
        this.setCueList(this.cueList.texts, { source: this.cueList.source, times: this.cueList.times });
      } else if (prev.sentenceMerge !== this.settings.sentenceMerge && this.cueList) {
        this.setCueList(this.cueList.texts, { source: this.cueList.source, times: this.cueList.times });
      }
      if (this.current) this._show();
    }

    get mode() { return MODES[this.settings.mode] || MODES.balanced; }

    _mergeEnabled() { return !!this.settings.sentenceMerge && this.mode.merge; }

    /** Prefetch horizon in cues: playback seconds / observed caption interval. */
    lookaheadCues() {
      const interval = this.cueIntervalMs || DEFAULT_CUE_INTERVAL_MS;
      return Math.max(MIN_AHEAD, Math.min(MAX_AHEAD, Math.round((this.mode.lookaheadSec * 1000) / interval)));
    }

    /** Playback speed changed: captions arrive proportionally faster/slower. */
    setPlaybackRate(rate) {
      const r = Number(rate);
      if (!Number.isFinite(r) || r <= 0 || r === this.playbackRate) return;
      if (this.cueIntervalMs) this.cueIntervalMs *= this.playbackRate / r;
      this.playbackRate = r;
      this._lastCueAt = null; // the gap spanning the change mixes both speeds: skip it
      this._maybePrefetch();
    }

    /** Media time tick (timeupdate). */
    onTime(t) { if (Number.isFinite(t)) this._lastTime = t; }

    _trackCueInterval(text) {
      if (!text) return;
      const now = this._now();
      if (this._lastCueAt != null) {
        const gap = now - this._lastCueAt;
        if (gap > 200 && gap < 15000) { // ignore pauses / bursts
          this.cueIntervalMs = this.cueIntervalMs == null ? gap : 0.7 * this.cueIntervalMs + 0.3 * gap;
        }
      }
      this._lastCueAt = now;
    }

    // ----------------------------------------------------- transcript log
    _mediaTime() {
      if (!this._getTime) return null;
      const t = this._getTime();
      return Number.isFinite(t) ? t : null;
    }

    _closeEntry(end) {
      const e = this._openEntry;
      if (!e) return;
      if (e.end == null) e.end = Number.isFinite(end) && end >= e.start ? end : e.start;
      this._openEntry = null;
    }

    _logCue(text, unit, idx) {
      const t = this._mediaTime();
      let start = t;
      let end = null;
      const times = this.cueList && this.cueList.times;
      if (times && idx >= 0 && times[idx]) { start = times[idx][0]; end = times[idx][1]; } // source timestamps
      if (!text) { this._closeEntry(t); return; }
      if (start == null) return; // no time source: nothing to log
      const lg = this.logGuard;
      if (lg && text === lg.text && this._now() < lg.until) return;
      this._closeEntry(start);
      const last = this.transcriptLog[this.transcriptLog.length - 1];
      if (last && last.en === text && Math.abs(last.start - start) < 1.5) { this._openEntry = end == null ? last : null; return; }
      const entry = { start: Math.round(start * 1000) / 1000, end, en: text, unit };
      this.transcriptLog.push(entry);
      if (this.transcriptLog.length > TRANSCRIPT_MAX) this.transcriptLog.shift();
      this._openEntry = end == null ? entry : null;
    }

    /** Timestamped EN/TR transcript of the current lesson (sorted by time). */
    transcript() {
      return this.transcriptLog
        .map((e) => {
          const s = this.store.get(e.unit) || this.store.get(e.en);
          return { start: e.start, end: e.end, en: e.en, tr: s && s.state === 'done' ? s.tr : null };
        })
        .sort((a, b) => a.start - b.start);
    }

    // ---------------------------------------------------------------- cues
    /** The caption on screen changed. ``text`` may be '' (no caption). */
    onCue(rawText, meta = {}) {
      const text = ULT.normalizeCueText(rawText);
      this.lastRaw = text;
      const g = this.seekGuard;
      if (g) {
        if (text && text === g.text && this._now() < g.until) {
          // Possibly the pre-seek caption still in the DOM: hold it back.
          this.stats.seekGuarded = (this.stats.seekGuarded || 0) + 1;
          if (!g.timer) {
            g.timer = true;
            this._setTimer(() => {
              if (this.seekGuard !== g) return;
              this.seekGuard = null;
              // Still the same caption after the guard: it is genuinely current.
              if (this.lastRaw === g.text) this.onCue(g.text, meta);
            }, Math.max(0, g.until - this._now()));
          }
          return;
        }
        if (text) this.seekGuard = null;
      }
      if (this.current && this.current.text === text && this.current.epoch === this.epoch) return;
      this.stats.cues++;
      const idx = this._resolveIndex(text, meta);
      const unit = this._unitFor(text, idx);
      this.current = { text, unit, idx, epoch: this.epoch, seq: ++this.seq };
      if (!text) {
        this._logCue('', unit, idx);
        this._render({ en: '', tr: '', state: 'empty' });
        return;
      }
      this._trackCueInterval(text);
      this._logCue(text, unit, idx);
      const ctx = this.history.slice(-this.mode.context);
      if (this.history[this.history.length - 1] !== text) {
        this.history.push(text);
        if (this.history.length > 8) this.history.shift();
      }
      if (!ULT.hasLetters(unit)) {
        this.store.set(unit, { state: 'done', tr: unit, at: this._now() });
      } else if (!this.store.has(unit) && ULT.looksTurkish(unit)) {
        // Caption track is already Turkish: show it as-is, never call the model.
        this.store.set(unit, { state: 'done', tr: unit, at: this._now(), nonEnglish: true });
        this.stats.nonEnglish = (this.stats.nonEnglish || 0) + 1;
        if (this.onNonEnglish) this.onNonEnglish(unit);
      }
      const entry = this.store.get(unit);
      if (
        !entry ||
        // Queued for prefetch but on screen now: ask with live priority. The
        // backend joins the identical in-flight job and raises its priority.
        (entry.state === 'pending' && entry.prefetch) ||
        (entry.state === 'error' && this._now() - entry.at > ERROR_RETRY_MS)
      ) {
        this._requestLive(unit, ctx, this._followingFor(idx));
      }
      this._show();
      this._abortOutdatedLive();
      this._maybePrefetch();
    }

    /** User seeked: nothing currently known about the screen is valid. */
    onSeek() {
      const before = (this.current && this.current.text) || (this.seekGuard && this.seekGuard.text) || '';
      this.seekGuard = before ? { text: before, until: this._now() + this._seekGuardMs, timer: false } : null;
      this._closeEntry(this._lastTime);
      this._lastCueAt = null; // the next gap is not a caption interval
      this.epoch++;
      this._abortAll();
      this.current = null;
      this.history = [];
      this.lastIndex = -1;
      this._render({ en: '', tr: '', state: 'empty' });
    }

    /** New lecture (SPA navigation or new video source). */
    onLessonChange() {
      // The seek guard set by onSeek() stays on: right after a lesson change the
      // DOM can still hold the previous lecture's caption (the player has not
      // re-rendered yet). It must neither be shown nor logged into the new
      // lesson's transcript. A genuinely identical first caption appears after 250 ms.
      const lastText = (this.current && this.current.text) || (this.seekGuard && this.seekGuard.text) || '';
      this.onSeek();
      this.transcriptLog = [];
      this._openEntry = null;
      // Recording guard (longer than the display guard): the previous lecture's
      // last caption must never be stored as the new lecture's first line.
      if (lastText) this.logGuard = { text: lastText, until: this._now() + 2000 };
      this.cueList = null;
      this.activeHint = -1;
      this._invalidateTranslations();
    }

    /** Full ordered caption list (transcript panel / text track). */
    setCueList(texts, { source = 'unknown', times = null } = {}) {
      const norm = (texts || []).map((t) => ULT.normalizeCueText(t));
      const mergeSig = `${this._mergeEnabled()}:${this.settings.mode}`;
      if (this.cueList && this.cueList.source === source && this.cueList.mergeSig === mergeSig &&
          sameList(this.cueList.texts, norm)) return;
      const grouped = this._mergeEnabled()
        ? ULT.groupCues(norm, { maxCues: this.mode.maxCues, maxChars: this.mode.maxChars })
        : { groups: norm.map((t, i) => ({ text: t, from: i, to: i })), cueToGroup: norm.map((_, i) => i) };
      const t = Array.isArray(times) && times.length === norm.length ? times : null;
      this.cueList = { texts: norm, groups: grouped.groups, cueToGroup: grouped.cueToGroup, source, times: t, mergeSig };
      this.lastIndex = -1;
      if (this.prefetchAc) this.prefetchAc.abort();
      this._log('cue list', source, norm.length, 'cues', grouped.groups.length, 'units');
      if (this.current) {
        // Re-resolve the visible cue against the new list.
        const cur = this.current;
        this.current = null;
        this.onCue(cur.text);
      }
    }

    clearCueList() {
      this.cueList = null;
      this.lastIndex = -1;
      if (this.prefetchAc) this.prefetchAc.abort();
    }

    /** Index of the cue the player itself highlights (transcript panel). */
    setActiveHint(i) { this.activeHint = Number.isInteger(i) ? i : -1; }

    // ------------------------------------------------------------- display
    _show() {
      const cur = this.current;
      if (!cur || !cur.text) return;
      let entry = this.store.get(cur.unit);
      if ((!entry || entry.state !== 'done') && cur.unit !== cur.text) {
        // Merged-sentence translation not ready yet: a translation of exactly
        // the visible cue (if we have one) is still correct for this screen.
        const own = this.store.get(cur.text);
        if (own && own.state === 'done') entry = own;
      }
      let state = 'pending';
      let tr = '';
      if (entry && entry.state === 'done') { state = 'done'; tr = entry.tr; }
      else if (entry && entry.state === 'error') { state = 'error'; }
      if (state === 'done') this.stats.rendersDone++;
      this._render({ en: cur.text, tr, state });
    }

    // ---------------------------------------------------------- live path
    /** Upcoming units after cue ``idx`` (quality mode), for an unfinished sentence. */
    _followingFor(idx) {
      const n = this.mode.following;
      const list = this.cueList;
      if (!n || !list || idx < 0) return [];
      const out = [];
      for (let g = list.cueToGroup[idx] + 1; g < list.groups.length && out.length < n; g++) {
        if (list.groups[g].text) out.push(list.groups[g].text);
      }
      return out;
    }

    _requestLive(unit, context, following = []) {
      if (this.live.has(unit)) return;
      const ac = new AbortController();
      const gen = this.gen;
      const seq = this.seq;
      this.live.set(unit, { ac, seq });
      this.store.set(unit, { state: 'pending', at: this._now() });
      this.stats.liveRequests++;
      let p;
      try {
        p = Promise.resolve(this._translate(unit, { context, following, priority: 'live', signal: ac.signal }));
      } catch (err) {
        p = Promise.reject(err);
      }
      p
        .then((res) => {
          if (gen !== this.gen) { this.stats.staleDropped++; return; }
          this.store.set(unit, { state: 'done', tr: res.translation, at: this._now() });
          this._renderIfCurrent(unit);
        })
        .catch((err) => {
          if (gen !== this.gen) return;
          if (isAbort(err)) {
            const e = this.store.get(unit);
            if (e && e.state === 'pending') this.store.delete(unit);
            return;
          }
          this.stats.errors++;
          this.stats.lastError = (err && err.code) || String(err);
          this.stats.lastErrorAt = this._now();
          this.store.set(unit, { state: 'error', error: this.stats.lastError, at: this._now() });
          this._renderIfCurrent(unit);
        })
        .finally(() => {
          const l = this.live.get(unit);
          if (l && l.ac === ac) this.live.delete(unit);
        });
    }

    _renderIfCurrent(unit) {
      const cur = this.current;
      if (cur && cur.unit === unit && cur.epoch === this.epoch) this._show();
      else this.stats.staleDropped++;
    }

    /** Keep the current and the previous cue's requests; abort older ones.
     * When the model is slower than speech this turns the queue into
     * "newest first" instead of drifting further and further behind. */
    _abortOutdatedLive() {
      for (const [unit, l] of this.live) {
        if (l.seq < this.seq - 1 && (!this.current || unit !== this.current.unit)) l.ac.abort();
      }
    }

    _abortAll() {
      for (const l of this.live.values()) l.ac.abort();
      this.live.clear();
      for (const [k, v] of this.store) if (v.state === 'pending') this.store.delete(k);
      if (this.prefetchAc) this.prefetchAc.abort();
    }

    _invalidateTranslations() {
      this.gen++;
      this._abortAll();
      this.store.clear();
    }

    // --------------------------------------------------- index resolution
    _resolveIndex(text, meta) {
      const list = this.cueList;
      if (!list || !text) return -1;
      let idx = -1;
      if (Number.isInteger(meta.index) && list.texts[meta.index] === text) idx = meta.index;
      else if (this.activeHint >= 0 && list.texts[this.activeHint] === text) idx = this.activeHint;
      else {
        let first = -1;
        for (let i = 0; i < list.texts.length; i++) {
          if (list.texts[i] !== text) continue;
          if (first < 0) first = i;
          if (i > this.lastIndex && i <= this.lastIndex + 30) { idx = i; break; }
        }
        if (idx < 0) idx = first;
      }
      if (idx >= 0) this.lastIndex = idx;
      return idx;
    }

    _unitFor(text, idx) {
      const list = this.cueList;
      if (!list || idx < 0) return text;
      const g = list.groups[list.cueToGroup[idx]];
      return g ? g.text : text;
    }

    // ------------------------------------------------------------ prefetch
    _maybePrefetch() {
      if (!this.settings.prefetch || !this._translateBatch || !this.cueList || this.prefetchRunning) return;
      const cur = this.current;
      if (!cur || cur.idx < 0) return;
      const list = this.cueList;
      const startGroup = list.cueToGroup[cur.idx];
      const units = [];
      const seen = new Set();
      const aheadCues = this.lookaheadCues();
      let cues = 0;
      for (let g = startGroup; g < list.groups.length && cues < aheadCues; g++) {
        cues += list.groups[g].to - list.groups[g].from + 1;
        const t = list.groups[g].text;
        if (!t || seen.has(t) || this.store.has(t) || !ULT.hasLetters(t) || ULT.looksTurkish(t)) continue;
        seen.add(t);
        units.push(t);
      }
      if (!units.length) return;
      this._runPrefetch(units, startGroup);
    }

    async _runPrefetch(units, startGroup) {
      this.prefetchRunning = true;
      const ac = new AbortController();
      this.prefetchAc = ac;
      const gen = this.gen;
      const epoch = this.epoch;
      try {
        const size = this.mode.chunk;
        for (let i = 0; i < units.length && !ac.signal.aborted; i += size) {
          const chunk = units.slice(i, i + size).filter((u) => !this.store.has(u));
          if (!chunk.length) continue;
          for (const u of chunk) this.store.set(u, { state: 'pending', at: this._now(), prefetch: true });
          const before = this.cueList && this.cueList.groups[startGroup - 1];
          this.stats.prefetchBatches = (this.stats.prefetchBatches || 0) + 1;
          let res;
          try {
            res = await this._translateBatch(
              chunk.map((text, n) => ({ id: String(n), text })),
              { context: before ? [before.text] : [], priority: 'prefetch', signal: ac.signal }
            );
          } catch (err) {
            for (const u of chunk) {
              const e = this.store.get(u);
              if (e && e.prefetch && e.state === 'pending') this.store.delete(u);
            }
            if (!isAbort(err)) {
              this.stats.errors++;
              this.stats.lastError = (err && err.code) || String(err);
              this.stats.lastErrorAt = this._now();
              this._log('prefetch failed', err);
            }
            return;
          }
          if (gen !== this.gen) return;
          for (const r of res.results || []) {
            const u = chunk[Number(r.id)];
            if (u === undefined) continue;
            if (r.translation != null && !r.error) {
              this.store.set(u, { state: 'done', tr: r.translation, at: this._now() });
              this.stats.prefetched++;
              this._renderIfCurrentQuiet(u);
            } else {
              this.store.delete(u);
            }
          }
          if (epoch !== this.epoch) return; // seek happened: re-plan from new position
        }
      } finally {
        if (this.prefetchAc === ac) this.prefetchAc = null;
        this.prefetchRunning = false;
      }
      // Continue planning ahead from wherever playback is now.
      if (gen === this.gen && !ac.signal.aborted) setTimeout(() => this._maybePrefetch(), 0);
    }

    _renderIfCurrentQuiet(unit) {
      const cur = this.current;
      if (cur && cur.unit === unit && cur.epoch === this.epoch) {
        // A live request for the same unit is now redundant.
        const l = this.live.get(unit);
        if (l) { l.ac.abort(); this.live.delete(unit); }
        this._show();
      }
    }
  }

  function sameList(a, b) {
    if (a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  ULT.SubtitleController = SubtitleController;
  ULT.TRANSLATION_MODES = MODES;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
