/* Shared constants. Loaded by the content script, the service worker
 * (importScripts) and the popup. */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  // Backend address. Must match host_permissions in manifest.json.
  ULT.BACKEND_URL = 'http://127.0.0.1:17841';

  ULT.DEFAULT_SETTINGS = Object.freeze({
    enabled: true,
    mode: 'balanced', // 'fast' | 'balanced' | 'quality' (translation profile)
    displayMode: 'dual', // 'tr' | 'dual' | 'en'
    fontSize: 26, // px at a 1000px wide video, scaled with the player
    trColor: '#ffe45c',
    enColor: '#ffffff',
    bgOpacity: 0.55,
    position: 'bottom', // 'bottom' | 'top'
    offsetPct: 12, // distance from the chosen edge, % of video height
    useGlossary: true,
    prefetch: true,
    sentenceMerge: true,
    hideNative: true,
    recordLessons: true, // store the timestamped transcript locally (for lecture notes)
    autoNotes: true, // v0.4.1: when a lesson ends / is left, queue its notes (run only while the GPU is free)
    debug: false,
  });

  // Test builds (tests/e2e) set this to true to replace tab capture with an
  // <audio> element. Always false in the shipped extension.
  ULT.TEST_AUDIO = false;

  ULT.LIMITS = Object.freeze({
    maxTextChars: 1000,
    maxBatchItems: 48,
    maxContextItems: 6,
    maxContextChars: 400,
  });

  ULT.STORAGE_KEYS = Object.freeze({ settings: 'settings', token: 'apiToken' });

  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
