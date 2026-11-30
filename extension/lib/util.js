/* Small dependency-free helpers shared by content script, worker and tests. */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const TAG_RE = new RegExp(
    '</?(?:c|i|b|u|v|lang|ruby|rt|br|span|font|div|p|a|em|strong|small|sub|sup|script|style|img|' +
      'iframe|svg|object|embed|link|meta|base|form|input|button|video|audio|source|track|math|' +
      'template|noscript|html|head|body|title|textarea|select|option|details|summary|marquee)' +
      '(?:[\\s.][^<>]{0,300})?/?>|<\\d{2}:\\d{2}(?::\\d{2})?\\.\\d{3}>',
    'gi'
  );
  const CONTROL_RE = /[\u0000-\u0008\u000b-\u001f\u007f\u200b-\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]/g;
  const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', '#39': "'" };

  function decodeEntities(s) {
    return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+\d*);/gi, (m, e) => {
      const k = e.toLowerCase();
      if (k in ENTITIES) return ENTITIES[k];
      if (k[0] === '#') {
        const cp = k[1] === 'x' ? parseInt(k.slice(2), 16) : parseInt(k.slice(1), 10);
        if (Number.isFinite(cp) && cp > 0 && cp <= 0x10ffff) {
          try { return String.fromCodePoint(cp); } catch (_) { return m; }
        }
      }
      return m;
    });
  }

  /** Canonical caption text: no markup/control chars, single spaces. */
  ULT.normalizeCueText = function normalizeCueText(text) {
    if (text == null) return '';
    let t = String(text).normalize('NFC');
    t = t.replace(TAG_RE, ' ');
    t = decodeEntities(t);
    t = t.replace(CONTROL_RE, ' ');
    t = t.replace(/\s+/g, ' ').trim();
    return t;
  };

  ULT.hasLetters = (t) => /\p{L}/u.test(t || '');

  // Udemy may auto-select a Turkish caption track for Turkish UI users. Such
  // lines must not be sent for "translation".
  const TR_CHARS = /[çğışöüÇĞİŞÖÜ]/g;
  const TR_WORDS = /(?:^|\s)(?:ve|bir|bu|için|ile|da|de|çok|şimdi|olarak|gibi|daha|ama|değil|nasıl|burada|şu|yani|kadar|sonra|önce|olan|var|yok)(?=\s|[.,!?]|$)/gi;
  const EN_WORDS = /\b(?:the|and|is|are|we|you|this|that|to|of|in|it|what|with|for|let's|will|can|have)\b/gi;
  /** Rough source-language guess for diagnostics: 'en' | 'tr' | 'unknown'. */
  ULT.guessLanguage = function guessLanguage(text) {
    const t = text || '';
    if (!ULT.hasLetters(t)) return 'unknown';
    if (ULT.looksTurkish(t)) return 'tr';
    const words = t.split(/\s+/).filter((w) => /\p{L}/u.test(w));
    const ascii = words.filter((w) => /^[A-Za-z'’.,!?;:()\-]+$/.test(w)).length;
    const en = (t.match(EN_WORDS) || []).length;
    if (words.length && ascii / words.length >= 0.8 && (en >= 1 || words.length <= 3)) return 'en';
    return 'unknown';
  };

  ULT.looksTurkish = function looksTurkish(text) {
    const t = text || '';
    if (t.length < 8) return false;
    const trChars = (t.match(TR_CHARS) || []).length;
    const trWords = (t.match(TR_WORDS) || []).length;
    const enWords = (t.match(EN_WORDS) || []).length;
    return trWords + Math.min(trChars, 3) >= 3 && trWords + trChars > enWords * 2;
  };

  /** Minimal LRU map. */
  class LRU {
    constructor(max = 1000) { this.max = max; this.map = new Map(); }
    get(k) {
      if (!this.map.has(k)) return undefined;
      const v = this.map.get(k);
      this.map.delete(k); this.map.set(k, v);
      return v;
    }
    has(k) { return this.map.has(k); }
    set(k, v) {
      if (this.map.has(k)) this.map.delete(k);
      this.map.set(k, v);
      while (this.map.size > this.max) this.map.delete(this.map.keys().next().value);
      return this;
    }
    delete(k) { return this.map.delete(k); }
    clear() { this.map.clear(); }
    get size() { return this.map.size; }
  }
  ULT.LRU = LRU;

  ULT.clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  /** Validate & coerce a settings object coming from storage / popup. */
  ULT.sanitizeSettings = function sanitizeSettings(raw) {
    const d = ULT.DEFAULT_SETTINGS;
    const s = Object.assign({}, d);
    if (!raw || typeof raw !== 'object') return s;
    const bool = (k) => { if (typeof raw[k] === 'boolean') s[k] = raw[k]; };
    ['enabled', 'useGlossary', 'prefetch', 'sentenceMerge', 'hideNative', 'recordLessons', 'autoNotes', 'debug'].forEach(bool);
    if (['tr', 'dual', 'en'].includes(raw.displayMode)) s.displayMode = raw.displayMode;
    if (['fast', 'balanced', 'quality'].includes(raw.mode)) s.mode = raw.mode;
    if (['bottom', 'top'].includes(raw.position)) s.position = raw.position;
    const num = (k, lo, hi) => {
      const n = Number(raw[k]);
      if (Number.isFinite(n)) s[k] = ULT.clamp(n, lo, hi);
    };
    num('fontSize', 12, 64);
    num('bgOpacity', 0, 1);
    num('offsetPct', 0, 45);
    const color = (k) => { if (typeof raw[k] === 'string' && /^#[0-9a-f]{6}$/i.test(raw[k])) s[k] = raw[k]; };
    color('trColor'); color('enColor');
    return s;
  };

  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
