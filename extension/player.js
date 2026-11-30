/* Local video player (v0.5.0). The chosen files stay in the browser (object URLs);
 * the same content scripts as on Udemy run on this page (loaded after this file),
 * read the subtitle text track and send only caption text to the local backend.
 * Lesson identity for the library: platform "local", id = hash(name, size, mtime). */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const video = $('video');
  let videoUrl = null;
  let subUrl = null;

  function fnv(s) {
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(16).padStart(8, '0');
  }

  /** SRT → WebVTT (timestamps use '.', header added). Text is only ever used as a track. */
  function srtToVtt(text) {
    const body = text.replace(/\r\n?/g, '\n').replace(/^﻿/, '')
      .replace(/(\d{1,2}:\d{2}:\d{2}),(\d{3})/g, '$1.$2');
    return body.startsWith('WEBVTT') ? body : 'WEBVTT\n\n' + body;
  }

  function setVideo(file) {
    if (!file) return;
    if (videoUrl) URL.revokeObjectURL(videoUrl);
    videoUrl = URL.createObjectURL(file);
    // published before the content script reads the lesson identity
    globalThis.__ULT_LOCAL_FILE__ = { id: fnv(`${file.name}|${file.size}|${file.lastModified}`), name: file.name };
    video.src = videoUrl;
    document.title = `${file.name} — yerel video`;
    status();
  }

  async function setSubtitles(file) {
    if (!file) return;
    const raw = await file.text();
    const vtt = /\.srt$/i.test(file.name) ? srtToVtt(raw) : raw;
    if (subUrl) URL.revokeObjectURL(subUrl);
    subUrl = URL.createObjectURL(new Blob([vtt], { type: 'text/vtt' }));
    for (const t of video.querySelectorAll('track')) t.remove();
    const track = document.createElement('track');
    track.kind = 'subtitles';
    track.srclang = 'en';
    track.label = file.name;
    track.src = subUrl;
    track.default = true;
    video.append(track);
    // "hidden": cues are available to the extension, the browser does not draw them (our overlay does)
    track.addEventListener('load', () => { if (track.track) track.track.mode = 'hidden'; });
    if (track.track) track.track.mode = 'hidden';
    status(file.name);
  }

  function status(sub) {
    const f = globalThis.__ULT_LOCAL_FILE__;
    $('picked').textContent = [f ? `Video: ${f.name}` : 'Video seçilmedi', sub ? `Altyazı: ${sub}` : null].filter(Boolean).join(' · ');
  }

  $('video-file').addEventListener('change', (e) => setVideo(e.target.files[0]));
  $('sub-file').addEventListener('change', (e) => setSubtitles(e.target.files[0]));
  document.addEventListener('dragover', (e) => { e.preventDefault(); document.body.classList.add('drag'); });
  document.addEventListener('dragleave', () => document.body.classList.remove('drag'));
  document.addEventListener('drop', (e) => {
    e.preventDefault();
    document.body.classList.remove('drag');
    for (const f of e.dataTransfer.files) {
      if (/\.(vtt|srt)$/i.test(f.name)) setSubtitles(f);
      else if (f.type.startsWith('video/') || /\.(mp4|webm|mkv|mov|m4v|ogv)$/i.test(f.name)) setVideo(f);
    }
  });
  window.__ULT_PLAYER__ = { srtToVtt, setVideo, setSubtitles };
})();
