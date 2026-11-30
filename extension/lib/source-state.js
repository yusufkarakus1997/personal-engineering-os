/* Adaptive subtitle source state machine (v0.4.1). Pure logic, Node-testable.
 *
 * Runs in the service worker while the USER-STARTED audio capture is active
 * and decides, every audio chunk (~2 s), whether Whisper may work:
 *
 *   NATIVE_ACTIVE     a real caption source (text track / DOM / transcript) is
 *                     showing text or changed recently → Whisper does nothing
 *   SOURCE_UNCERTAIN  speech is heard but no real caption for a while → audio is
 *                     transcribed (so nothing is lost) but cues are HELD, not shown
 *   WHISPER_ACTIVE    speech without real captions long enough → Whisper cues shown
 *   PAUSED            video paused/ended → no work
 *   SEEKING           position jumped → no work for a short hold, then re-evaluate
 *   SILENCE           no speech in the audio (and no caption): a normal pause in
 *                     speaking, NOT a caption loss. No transcription (while Whisper
 *                     owns the source the silent audio still goes to the VAD)
 *   RESOURCE_LIMITED  backend cannot keep up (lag) → no work for a cooldown
 *   ERROR             repeated backend errors → only occasional retry probes
 *
 * Native caption LOSS vs a normal SPEECH GAP: a loss needs *speech* in the
 * audio while no real caption is shown; silence never counts towards it.
 *
 * Hysteresis (no flapping):
 *  - native → Whisper only after `switchMs` of speech without captions
 *    (SOURCE_UNCERTAIN after `lossMs`);
 *  - Whisper → native only after `returnChanges` distinct caption changes within
 *    `returnWindowMs`, or a caption shown continuously for `returnShownMs`;
 *  - and never before `minDwellMs` in the current owner unless the return is strong
 *    (`strongReturnChanges`).
 *
 * Without consent (the user did not start capture) processAudio is ALWAYS false.
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const S = Object.freeze({
    NATIVE_ACTIVE: 'NATIVE_ACTIVE', SOURCE_UNCERTAIN: 'SOURCE_UNCERTAIN', WHISPER_ACTIVE: 'WHISPER_ACTIVE',
    PAUSED: 'PAUSED', SEEKING: 'SEEKING', SILENCE: 'SILENCE', RESOURCE_LIMITED: 'RESOURCE_LIMITED', ERROR: 'ERROR',
  });

  const DEFAULTS = {
    nativeHoldMs: 3500,      // a caption that changed this recently still counts as present
    lossMs: 3000,            // speech without caption → SOURCE_UNCERTAIN
    switchMs: 6000,          // speech without caption → WHISPER_ACTIVE
    silenceMs: 3000,         // no speech this long → SILENCE
    returnChanges: 2,        // caption changes needed to hand back to native…
    returnWindowMs: 8000,    // …within this window
    returnShownMs: 2500,     // or one caption shown continuously this long
    strongReturnChanges: 3,  // overrides the dwell time
    minDwellMs: 8000,        // minimum time an owner keeps the source
    seekHoldMs: 1500,
    seekJumpS: 1.5,          // media time off by more than this = seek
    resourceCooldownMs: 20000,
    errorThreshold: 3,
    errorProbeMs: 10000,
  };

  class SourceStateMachine {
    constructor(opts = {}) {
      this.o = Object.assign({}, DEFAULTS, opts);
      this.state = S.SILENCE;
      this.owner = null; // 'native' | 'whisper' | null: survives PAUSED / SILENCE / SEEKING
      this.ownerSince = 0;
      this.speechNoNativeMs = 0;
      this.silentMs = 0;
      this.nativeChanges = []; // times of caption changes seen while Whisper owns the source
      this.lastNativeAge = null;
      this.shownSince = null;
      this.lastMediaT = null;
      this.lastNow = null;
      this.seekUntil = 0;
      this.limitedUntil = 0;
      this.errors = 0;
      this.lastProbe = 0;
      this.transitions = [];
      this.ownerSwitches = 0;
    }

    _setOwner(o, now) {
      if (o === this.owner) return;
      if (this.owner !== null && o !== null) this.ownerSwitches++;
      this.owner = o;
      this.ownerSince = now;
      this.nativeChanges = [];
    }

    _go(state, now, reason) {
      if (state !== this.state) this.transitions.push({ at: now, from: this.state, to: state, reason });
      this.state = state;
      return state;
    }

    /** Record a backend call result (for ERROR / RESOURCE_LIMITED). lagMs = capture end → response. */
    report({ ok, lagMs, chunkMs = 2000, now }) {
      if (!ok) { this.errors++; return; }
      this.errors = 0;
      if (lagMs != null && lagMs > 2 * chunkMs) this._slow = (this._slow || 0) + 1;
      else this._slow = 0;
      if (this._slow >= 3) { this.limitedUntil = now + this.o.resourceCooldownMs; this._slow = 0; }
    }

    /**
     * One step per audio chunk.
     * input: { now, consent, chunkMs, speech, paused, seeking, mediaT, rate,
     *          nativeShown, nativeAgeMs, resourceLimited }
     * returns { state, owner, processAudio, emitWhisper, flushHeld, reason }
     */
    update(inp) {
      const o = this.o;
      const now = inp.now;
      const dt = Math.max(0, Math.min(10000, this.lastNow == null ? (inp.chunkMs || 2000) : now - this.lastNow));
      this.lastNow = now;
      const out = (state, extra = {}) => Object.assign({ state, owner: this.owner, processAudio: false,
        emitWhisper: false, flushHeld: false, dropHeld: false, reason: '' }, extra);

      // --- native caption presence (+ change detection: age went down = new caption)
      const age = Number.isFinite(inp.nativeAgeMs) ? inp.nativeAgeMs : Infinity;
      const changed = this.lastNativeAge != null && age + 50 < this.lastNativeAge;
      this.lastNativeAge = age;
      if (changed) this.nativeChanges.push(now);
      this.nativeChanges = this.nativeChanges.filter((t) => now - t <= o.returnWindowMs);
      if (inp.nativeShown) { if (this.shownSince == null) this.shownSince = now; } else this.shownSince = null;
      const nativePresent = !!inp.nativeShown || age <= o.nativeHoldMs;

      // --- seek detection (media clock jump) or explicit seeking flag
      let seek = !!inp.seeking;
      if (Number.isFinite(inp.mediaT) && this.lastMediaT != null && !inp.paused) {
        const expected = this.lastMediaT + (dt / 1000) * (inp.rate || 1);
        if (Math.abs(inp.mediaT - expected) > o.seekJumpS) seek = true;
      }
      if (Number.isFinite(inp.mediaT)) this.lastMediaT = inp.mediaT;
      if (seek) { this.seekUntil = now + o.seekHoldMs; this.speechNoNativeMs = 0; }

      if (!inp.consent) {
        // No consent: never process audio. Still report a state for the UI.
        return out(this._go(nativePresent ? S.NATIVE_ACTIVE : S.SOURCE_UNCERTAIN, now, 'no consent'), { reason: 'no_consent' });
      }
      if (this.errors >= o.errorThreshold) {
        const probe = now - this.lastProbe >= o.errorProbeMs;
        if (probe) this.lastProbe = now;
        return out(this._go(S.ERROR, now, 'backend errors'), { processAudio: probe, emitWhisper: probe && this.owner === 'whisper', reason: 'errors' });
      }
      if (inp.paused) return out(this._go(S.PAUSED, now, 'paused'));
      if (now < this.seekUntil) return out(this._go(S.SEEKING, now, 'seek'), { dropHeld: true });
      if (inp.resourceLimited || now < this.limitedUntil) return out(this._go(S.RESOURCE_LIMITED, now, 'resources'), { dropHeld: true });

      // --- speech / silence bookkeeping
      if (inp.speech) this.silentMs = 0; else this.silentMs += dt;
      if (nativePresent) this.speechNoNativeMs = 0;
      else if (inp.speech) this.speechNoNativeMs += dt; // silence neither adds nor resets

      // --- owner decisions with hysteresis
      if (this.owner !== 'whisper') {
        if (nativePresent) {
          this._setOwner('native', now);
          return out(this._go(S.NATIVE_ACTIVE, now, 'caption present'), { dropHeld: true });
        }
        if (this.speechNoNativeMs >= o.switchMs) {
          this._setOwner('whisper', now);
          return out(this._go(S.WHISPER_ACTIVE, now, 'speech without captions'), { processAudio: true, emitWhisper: true, flushHeld: true });
        }
        if (this.speechNoNativeMs >= o.lossMs || (this.owner === null && inp.speech)) {
          return out(this._go(S.SOURCE_UNCERTAIN, now, 'speech, no caption'), { processAudio: true });
        }
        if (this.silentMs >= o.silenceMs || !inp.speech) {
          return out(this._go(S.SILENCE, now, 'no speech')); // a normal pause, not a caption loss
        }
        return out(this._go(this.owner === 'native' ? S.NATIVE_ACTIVE : S.SOURCE_UNCERTAIN, now, 'short gap'),
          { processAudio: this.owner !== 'native' });
      }
      // Whisper owns the source: hand back only on a clear, lasting return of captions.
      const changes = this.nativeChanges.length;
      const shownLong = this.shownSince != null && now - this.shownSince >= o.returnShownMs;
      const dwellOk = now - this.ownerSince >= o.minDwellMs;
      if ((changes >= o.returnChanges || shownLong) && (dwellOk || changes >= o.strongReturnChanges)) {
        this._setOwner('native', now);
        this.speechNoNativeMs = 0;
        return out(this._go(S.NATIVE_ACTIVE, now, 'captions returned'), { dropHeld: true });
      }
      // Silence while Whisper owns the source: audio keeps flowing (VAD only, a few ms)
      // so the backend sees the pause that ends the last sentence and its timeline stays continuous.
      if (!inp.speech && this.silentMs >= o.silenceMs) return out(this._go(S.SILENCE, now, 'no speech'), { processAudio: true, emitWhisper: true });
      return out(this._go(S.WHISPER_ACTIVE, now, 'whisper'), { processAudio: true, emitWhisper: true });
    }
  }

  ULT.SourceStateMachine = SourceStateMachine;
  ULT.SOURCE_STATES = S;
  ULT.SOURCE_STATE_DEFAULTS = DEFAULTS;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
