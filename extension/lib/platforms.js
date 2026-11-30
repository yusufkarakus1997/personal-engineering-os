/* Platform descriptors (v0.5.0). Pure logic, Node-testable.
 *
 * A platform answers three questions for the content script and the worker:
 *   match(url)            is this page that platform?
 *   meta(url, doc)        which course / lesson is playing (for the local library)
 *   lessonUrl(lesson, t)  how to reopen that lesson at second t (notes "jump to time")
 *
 * Udemy is built in (content script declared in the manifest). YouTube, Coursera
 * and any other site with an HTML5 <video> work only after the user enables the
 * site in the popup (optional host permission, requested inside the click; the
 * extension never asks for <all_urls> at install). Local files play in the
 * extension's own player page and never leave the computer.
 *
 * Caption reading is platform-independent: text tracks, then DOM caption
 * strategies (adapters/dom-captions.js, incl. YouTube's .ytp-caption-segment and
 * video.js), then the heuristic tracker. Only the Udemy DOM is described from
 * real observations; the other platforms' DOM is NOT verified (MANUAL_REQUIRED).
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const hostIs = (host, base) => host === base || host.endsWith('.' + base);
  const clean = (s, n = 200) => String(s || '').replace(/[^A-Za-z0-9_.:@-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, n);

  /** Short, stable id for pages that have no lesson id of their own (FNV-1a). */
  function hashId(s) {
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(16).padStart(8, '0');
  }

  function titleOf(doc, strip) {
    const t = ((doc && doc.title) || '').replace(strip || /$^/, '').trim();
    return t ? t.slice(0, 300) : null;
  }

  const PLATFORMS = [
    {
      id: 'udemy', label: 'Udemy', builtin: true, origins: ['https://*.udemy.com/*'],
      match: (u) => hostIs(u.hostname, 'udemy.com'),
      meta(u, doc) {
        const m = u.pathname.match(/\/course\/([^/]+)\/learn\/lecture\/(\d+)/);
        if (!m) return null;
        // Titles are best effort (Udemy markup not verified): curriculum item, else page title.
        const item = doc && doc.querySelector && doc.querySelector('[aria-current="true"] [data-purpose="item-title"], [data-purpose="curriculum-item-viewer-content"] h1');
        return { platform: 'udemy', course_slug: clean(m[1]), lesson_id: m[2], url_path: `/course/${m[1]}/learn/lecture/${m[2]}`,
          lesson_title: ((item && item.textContent.trim()) || titleOf(doc, /\s*[|·-]\s*Udemy\s*$/i) || '').slice(0, 300) || null };
      },
      lessonUrl: (l, t) => (l.url_path ? `https://www.udemy.com${l.url_path}${t != null ? `?start=${Math.floor(t)}` : ''}` : null),
    },
    {
      id: 'youtube', label: 'YouTube', origins: ['https://www.youtube.com/*'],
      match: (u) => hostIs(u.hostname, 'youtube.com'),
      meta(u, doc) {
        const v = u.searchParams.get('v');
        if (u.pathname !== '/watch' || !v || !/^[A-Za-z0-9_-]{6,20}$/.test(v)) return null;
        const list = u.searchParams.get('list');
        return { platform: 'youtube', course_slug: list && /^[A-Za-z0-9_-]{6,64}$/.test(list) ? list : 'youtube', lesson_id: v,
          url_path: `/watch?v=${v}`, lesson_title: titleOf(doc, /\s*-\s*YouTube\s*$/i) };
      },
      lessonUrl: (l, t) => (l.url_path ? `https://www.youtube.com${l.url_path}${t != null ? `&t=${Math.floor(t)}s` : ''}` : null),
    },
    {
      id: 'coursera', label: 'Coursera', origins: ['https://www.coursera.org/*'],
      match: (u) => hostIs(u.hostname, 'coursera.org'),
      meta(u, doc) {
        const m = u.pathname.match(/^\/learn\/([^/]+)\/lecture\/([A-Za-z0-9]+)/);
        if (!m) return null;
        return { platform: 'coursera', course_slug: clean(m[1]), lesson_id: m[2], url_path: `/learn/${m[1]}/lecture/${m[2]}`,
          lesson_title: titleOf(doc, /\s*\|\s*Coursera\s*$/i) };
      },
      lessonUrl: (l) => (l.url_path ? `https://www.coursera.org${l.url_path}` : null),
    },
    {
      id: 'local', label: 'Yerel dosya', local: true, origins: [],
      match: (u) => u.protocol === 'chrome-extension:' && /\/player\.html$/.test(u.pathname),
      // The player page publishes the file's identity (name + size hash); nothing leaves the computer.
      meta: (u, doc, extra) => (extra && extra.localFile ? { platform: 'local', course_slug: 'local-files',
        lesson_id: extra.localFile.id, url_path: null, lesson_title: String(extra.localFile.name || '').slice(0, 300) || null } : null),
      lessonUrl: () => null,
    },
    {
      id: 'web', label: 'HTML5 video', generic: true, origins: [],
      match: (u) => u.protocol === 'https:' || u.protocol === 'http:',
      meta(u, doc) {
        // LMS pages with a Udemy-style lecture path keep their own ids (also the local mock player)
        const m = u.pathname.match(/^\/course\/([^/]+)\/learn\/lecture\/(\d+)/);
        if (m) {
          return { platform: 'web', course_slug: clean(m[1]), lesson_id: m[2], url_path: `/course/${m[1]}/learn/lecture/${m[2]}`,
            lesson_title: titleOf(doc) };
        }
        const path = (u.pathname + u.search).slice(0, 400) || '/';
        return { platform: 'web', course_slug: clean(u.host), lesson_id: hashId(u.host + path), url_path: path,
          lesson_title: titleOf(doc) };
      },
      lessonUrl: (l) => {
        if (!l.url_path || !l.course_slug || !/[.:]/.test(l.course_slug)) return null; // course_slug is the host
        const local = /^(127\.0\.0\.1|localhost)(:\d+)?$/.test(l.course_slug);
        return `${local ? 'http' : 'https'}://${l.course_slug}${l.url_path}`;
      },
    },
  ];

  const toUrl = (href) => { try { return new URL(href); } catch (_) { return null; } };

  const Platforms = {
    list: PLATFORMS,
    byId: (id) => PLATFORMS.find((p) => p.id === id) || null,
    /** The platform of a page (generic 'web' for any other http(s) page). */
    detect(href) {
      const u = toUrl(href);
      return u ? PLATFORMS.find((p) => p.match(u)) || null : null;
    },
    meta(href, doc, extra) {
      const u = toUrl(href);
      const p = u && PLATFORMS.find((x) => x.match(u));
      return p ? p.meta(u, doc, extra) : null;
    },
    lessonUrl(lesson, t) {
      const p = Platforms.byId(lesson && lesson.platform);
      return p ? p.lessonUrl(lesson, t) : null;
    },
    /** Origin pattern the user can grant for this page (null: built in or not a website). */
    originPattern(href) {
      const u = toUrl(href);
      if (!u || !/^https?:$/.test(u.protocol)) return null;
      const p = PLATFORMS.find((x) => x.match(u));
      if (p && p.builtin) return null;
      return `${u.protocol}//${u.hostname}/*`;
    },
    hashId,
  };

  ULT.Platforms = Platforms;
  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
