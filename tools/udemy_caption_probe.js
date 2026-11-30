/* Udemy caption DOM probe (v0.1.1) — read-only diagnostics.
 *
 * Use: open a lecture, turn English CC on, choose the caption placement you
 * want to test (e.g. "display under video"), START PLAYBACK, then paste this
 * whole file into DevTools → Console (context "top") and press Enter.
 * It observes the page for 20 seconds and prints a JSON report (also copied
 * to the clipboard). It changes nothing on the page.
 *
 * Privacy: caption TEXT is NOT included (only lengths) unless you set
 * SHOW_TEXT = true below. Class names / data-purpose values are included —
 * they identify Udemy's markup, not you.
 */
(async () => {
  const SHOW_TEXT = false;
  const SECONDS = 20;

  const area = (v) => { const r = v.getBoundingClientRect(); return r.width * r.height; };
  const video = [...document.querySelectorAll('video')].sort((a, b) => area(b) - area(a))[0];
  if (!video) { console.warn('[probe] no <video> found'); return; }
  const vr = () => video.getBoundingClientRect();

  const norm = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const textOf = (el) => norm(el.innerText || el.textContent);
  const show = (t) => (SHOW_TEXT ? t.slice(0, 80) : undefined);
  const isOurs = (el) => !!(el.closest && el.closest('[data-ult]'));

  function placement(el) {
    const fs = document.fullscreenElement;
    if (fs && !fs.contains(el)) return 'outside-fullscreen';
    const r = el.getBoundingClientRect();
    const v = vr();
    if (!r.width && !r.height) return 'hidden';
    const cx = r.left + r.width / 2;
    if (cx < v.left - 20 || cx > v.right + 20) return 'far';
    const cy = r.top + r.height / 2;
    if (cy >= v.top && cy <= v.bottom) return 'over';
    if (r.top >= v.bottom - 12 && r.top <= v.bottom + 160) return `under(+${Math.round(r.top - v.bottom)}px)`;
    return `far(dy=${Math.round(r.top - v.bottom)}px)`;
  }

  function describe(el, depth = 6) {
    const parts = [];
    for (let e = el, i = 0; e && e.nodeType === 1 && i < depth; i++, e = e.parentElement) {
      let s = e.tagName.toLowerCase();
      if (e.id) s += `#${e.id}`;
      for (const a of ['data-purpose', 'role', 'aria-live']) if (e.getAttribute(a)) s += `[${a}="${e.getAttribute(a)}"]`;
      const cls = typeof e.className === 'string' ? e.className.trim().split(/\s+/).filter(Boolean) : [];
      if (cls.length) s += '.' + cls.slice(0, 3).join('.');
      parts.unshift(s);
    }
    return parts.join(' > ');
  }

  // 1) Snapshot of known / plausible caption selectors
  const SELECTORS = [
    '[data-purpose="captions-cue-text"]', '[id$="-captions-display-container"]',
    '[class*="captions-display"]', '[class*="well--text"]', '[class*="well--container"]',
    '[data-purpose*="caption" i]', '[class*="caption" i]', '[class*="subtitle" i]', '[aria-live]',
  ];
  const snapshot = SELECTORS.map((sel) => {
    const els = [...document.querySelectorAll(sel)].filter((e) => !isOurs(e));
    return { selector: sel, count: els.length, items: els.slice(0, 8).map((e) => {
      const t = textOf(e);
      return { path: describe(e), placement: placement(e), textLength: t.length, text: show(t) };
    }) };
  });

  // 2) Watch which elements near the video change their text while playing
  const stats = new Map();
  const strip = (t) => t.replace(/\d+/g, '#');
  const obs = new MutationObserver((records) => {
    for (const r of records) {
      const el = r.type === 'characterData' ? r.target.parentElement : r.target;
      if (!el || el.nodeType !== 1 || isOurs(el)) continue;
      const raw = el.textContent || '';
      if (raw.length > 600) continue;
      const t = norm(raw);
      let st = stats.get(el);
      if (!st) { st = { last: t, changes: 0, maxLen: t.length, withLetters: /\p{L}/u.test(t) }; stats.set(el, st); continue; }
      if (t !== st.last && strip(t) !== strip(st.last)) st.changes++;
      st.last = t;
      st.maxLen = Math.max(st.maxLen, t.length);
      st.withLetters = st.withLetters || /\p{L}/u.test(t);
    }
  });
  obs.observe(document.body, { childList: true, subtree: true, characterData: true });
  console.log(`[probe] observing for ${SECONDS} s — keep the video playing…`);
  const wasPaused = video.paused;
  await new Promise((r) => setTimeout(r, SECONDS * 1000));
  obs.disconnect();

  const dynamic = [...stats.entries()]
    .filter(([el, st]) => st.changes >= 2 && st.withLetters && el.isConnected)
    .sort((a, b) => b[1].changes - a[1].changes)
    .slice(0, 12)
    .map(([el, st]) => ({ path: describe(el), placement: placement(el), changes: st.changes,
      maxTextLength: st.maxLen, text: show(st.last) }));

  const ult = document.getElementById('ult-overlay-root');
  const report = {
    probe: 'udemy-caption-probe v0.1.1',
    url: location.pathname.replace(/\d{4,}/g, '<id>'),
    video: { path: describe(video, 4), rect: (({ x, y, width, height }) => ({ x, y, width, height }))(vr()),
      textTracks: video.textTracks.length, pausedAtStart: wasPaused, pausedAtEnd: video.paused },
    fullscreen: !!document.fullscreenElement,
    extension: ult ? { ...ult.dataset } : 'overlay not present',
    hiddenByExtension: [...document.querySelectorAll('[data-ult-hidden]')].map((e) => describe(e, 2)),
    dynamicTextNearPlayer: dynamic,
    selectorSnapshot: snapshot.filter((s) => s.count),
  };
  console.log(JSON.stringify(report, null, 2));
  try { copy(report); console.log('[probe] report copied to clipboard'); } catch (_) { /* copy() only exists in DevTools */ }
  return report;
})();
