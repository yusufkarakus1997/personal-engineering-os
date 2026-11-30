/* Mock lecture player imitating the DOM structure of Udemy's 2026 player:
 *   [data-purpose="shaka-video-player"]
 *     #shaka-video-container-<N>
 *       video#lecture-<N>
 *       #lecture-<N>-captions-display-container
 *         div[data-purpose="captions-cue-text"]   (created per cue, textContent only)
 *     [data-purpose="video-control-bar"]
 * The whole player node is re-created on SPA lecture navigation, like Udemy.
 * ?mode=track uses a native <track> instead of DOM captions.
 *
 * v0.1.1 — caption placement (Udemy's own "display under video" setting).
 * ?captions=<placement> or window.__mockSetPlacement(p) at runtime:
 *   over           captions inside #lecture-<N>-captions-display-container (verified layout)
 *   under-well     ASSUMED layout from Udemy's 2023 source: .well--container > .well--text
 *   under-purpose  ASSUMED: [data-purpose="captions-cue-text"] in a box below the video
 *   under-unknown  ASSUMED worst case: hashed classes without any caption hint
 *   both           same cue in the over-video container AND under-video (well)
 *   none           v0.3: captions switched off and no transcript panel (a lecture
 *                  without captions; only the user-started Whisper can help)
 * In every under-* mode the over-video display container stays in the DOM but
 * EMPTY, as observed by the user on real Udemy. The under-video markup itself
 * is a guess and is NOT a verified copy of Udemy.
 */
(function () {
  'use strict';
  const params = new URLSearchParams(location.search);
  const MODE = params.get('mode') === 'track' ? 'track' : 'dom';
  const PLACEMENTS = ['over', 'under-well', 'under-purpose', 'under-unknown', 'both', 'none'];
  let placement = PLACEMENTS.includes(params.get('captions')) ? params.get('captions') : 'over';
  let player = null;

  function lectureIdFromUrl() {
    const m = location.pathname.match(/\/learn\/lecture\/(\d+)/);
    return m && window.MOCK_LECTURES[m[1]] ? m[1] : '1001';
  }

  function vttFor(cues) {
    const ts = (s) => {
      const ms = Math.round(s * 1000);
      const h = String(Math.floor(ms / 3600000)).padStart(2, '0');
      const m = String(Math.floor(ms / 60000) % 60).padStart(2, '0');
      const sec = String(Math.floor(ms / 1000) % 60).padStart(2, '0');
      return `${h}:${m}:${sec}.${String(ms % 1000).padStart(3, '0')}`;
    };
    const esc = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    return 'WEBVTT\n\n' + cues.map(([a, b, t], i) => `${i + 1}\n${ts(a)} --> ${ts(b)}\n${esc(t)}\n`).join('\n');
  }

  function build(id) {
    if (player) player.destroy();
    const lec = window.MOCK_LECTURES[id];
    const n = Number(id) * 7; // container number differs from lecture id (as on Udemy)
    const root = document.createElement('div');
    root.setAttribute('data-purpose', 'shaka-video-player');
    root.className = 'shaka-video-player-module--player--Q8xYz';
    const container = document.createElement('div');
    container.id = `shaka-video-container-${n}`;
    const video = document.createElement('video');
    video.id = `lecture-${n}`;
    video.muted = true;
    video.playsInline = true;
    video.preload = 'auto';
    video.src = lec.src;
    const caps = document.createElement('div');
    caps.id = `lecture-${n}-captions-display-container`;
    caps.className = 'captions-display-module--captions-container--AezHx';
    container.append(video, caps);
    if (MODE === 'track') {
      const track = document.createElement('track');
      track.kind = 'captions';
      track.srclang = 'en';
      track.label = 'English';
      track.default = true;
      track.src = URL.createObjectURL(new Blob([vttFor(lec.cues)], { type: 'text/vtt' }));
      video.appendChild(track);
    }
    const bar = document.createElement('div');
    bar.setAttribute('data-purpose', 'video-control-bar');
    bar.innerHTML = '<button data-purpose="play-button" type="button">Play</button>' +
      '<button data-purpose="captions-dropdown-button" type="button">CC</button>' +
      '<button data-purpose="fullscreen-button" type="button">Full</button>' +
      '<span data-purpose="time"></span>';
    root.append(container, bar);
    document.getElementById('player-slot').replaceChildren(root);

    bar.querySelector('[data-purpose="play-button"]').addEventListener('click', () => {
      window.__playClicks = (window.__playClicks || 0) + 1;
      if (video.paused) video.play(); else video.pause();
    });
    bar.querySelector('[data-purpose="fullscreen-button"]').addEventListener('click', () => {
      if (document.fullscreenElement) document.exitFullscreen();
      else root.requestFullscreen();
    });

    let current = -1;
    let raf = 0;
    let renderedPlacement = null;
    const under = document.getElementById('under-video-slot');

    function underBox(kind) {
      const box = document.createElement('div');
      if (kind === 'under-well' || kind === 'both') box.className = 'well--container--Xa12b';
      else if (kind === 'under-purpose') box.className = 'captions-under--wrap--Zz9Qe';
      else box.className = 'css-9fj2k1';
      return box;
    }

    function underText(kind, text) {
      const el = document.createElement(kind === 'under-unknown' ? 'span' : 'div');
      if (kind === 'under-well' || kind === 'both') el.className = 'well--text--Kp3Qz';
      else if (kind === 'under-purpose') {
        el.setAttribute('data-purpose', 'captions-cue-text');
        el.className = 'captions-display-module--captions-cue-text--KMBV6';
      } else el.className = 'css-1y0kq7';
      el.textContent = text; // React-like: text, never HTML
      return el;
    }

    function renderCaption() {
      raf = requestAnimationFrame(renderCaption);
      if (MODE !== 'dom') return;
      const t = video.currentTime;
      const idx = lec.cues.findIndex(([a, b]) => t >= a && t < b);
      if (idx === current && placement === renderedPlacement) return;
      if (placement !== renderedPlacement) {
        // Settings change: unmount the under-video box, re-layout the player.
        under.replaceChildren();
        if (placement !== 'over' && placement !== 'none') under.appendChild(underBox(placement));
        root.dataset.mockPlacement = placement;
        renderedPlacement = placement;
      }
      current = idx;
      const text = idx >= 0 && placement !== 'none' ? lec.cues[idx][2] : '';
      player.shownText = text;
      caps.replaceChildren();
      const box = under.firstElementChild;
      if (box) box.replaceChildren();
      if (idx >= 0 && placement !== 'none') {
        if (placement === 'over' || placement === 'both') {
          const el = document.createElement('div');
          el.setAttribute('data-purpose', 'captions-cue-text');
          el.className = 'captions-display-module--captions-cue-text--KMBV6';
          el.textContent = text;
          caps.appendChild(el);
        }
        if (box) box.appendChild(underText(placement, text));
      }
      highlightTranscript(idx);
    }
    raf = requestAnimationFrame(renderCaption);

    buildTranscript(lec);
    player = { id, video, root, mode: MODE, shownText: '',
      destroy() { cancelAnimationFrame(raf); video.pause(); video.removeAttribute('src'); video.load(); } };
    window.__mockPlayer = player;
    document.title = `${lec.title} — MOCK`;
  }

  // --------------------------------------------------------- transcript
  let transcriptOpen = false;
  function buildTranscript(lec) {
    const slot = document.getElementById('transcript-slot');
    slot.replaceChildren();
    if (!transcriptOpen) return;
    const panel = document.createElement('aside');
    panel.setAttribute('data-purpose', 'transcript-panel');
    panel.className = 'transcript--transcript-panel--JLceZ';
    const wrap = document.createElement('div');
    wrap.className = 'transcript--cue-container--Vuwj6';
    for (const [, , text] of lec.cues) {
      const p = document.createElement('p');
      p.setAttribute('data-purpose', 'transcript-cue');
      p.setAttribute('role', 'button');
      const span = document.createElement('span');
      span.setAttribute('data-purpose', 'cue-text');
      span.textContent = text;
      p.appendChild(span);
      wrap.appendChild(p);
    }
    panel.appendChild(wrap);
    slot.appendChild(panel);
  }

  function highlightTranscript(idx) {
    const cues = document.querySelectorAll('[data-purpose="transcript-cue"], [data-purpose="transcript-cue-active"]');
    cues.forEach((p, i) => p.setAttribute('data-purpose', i === idx ? 'transcript-cue-active' : 'transcript-cue'));
  }

  window.__mockSetPlacement = (p) => {
    if (!PLACEMENTS.includes(p)) throw new Error('unknown placement ' + p);
    placement = p;
    document.body.dataset.placement = p;
  };
  document.body.dataset.placement = placement;
  document.getElementById('placement-toggle').addEventListener('click', () => {
    window.__mockSetPlacement(placement === 'over' ? 'under-well' : 'over');
  });

  document.getElementById('transcript-toggle').addEventListener('click', () => {
    transcriptOpen = !transcriptOpen;
    buildTranscript(window.MOCK_LECTURES[player.id]);
  });

  // ---------------------------------------------------- SPA navigation
  document.querySelectorAll('nav a[data-lecture]').forEach((a) => {
    a.addEventListener('click', (e) => {
      e.preventDefault();
      const id = a.dataset.lecture;
      history.pushState({}, '', `/course/mock-course/learn/lecture/${id}${location.search}`);
      // Udemy changes the URL roughly when the new video loads.
      setTimeout(() => build(id), 50);
    });
  });
  window.addEventListener('popstate', () => build(lectureIdFromUrl()));

  build(lectureIdFromUrl());
})();
