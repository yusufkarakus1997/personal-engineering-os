/* Sentence grouping for Turkish (SOV): when the full caption list is known,
 * consecutive fragments of one English sentence are translated together and
 * the Turkish sentence is shown for all of its cues. */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});

  const END_RE = /[.!?…:;♪]["'”’)\]]*$/;

  ULT.isSentenceEnd = (text) => END_RE.test((text || '').trim());

  /**
   * @param {string[]} texts normalised cue texts in playback order
   * @returns {{groups: {text:string, from:number, to:number}[], cueToGroup: number[]}}
   */
  ULT.groupCues = function groupCues(texts, opts = {}) {
    const maxCues = opts.maxCues || 3;
    const maxChars = opts.maxChars || 220;
    const groups = [];
    const cueToGroup = new Array(texts.length).fill(-1);
    let cur = null;
    for (let i = 0; i < texts.length; i++) {
      const t = texts[i] || '';
      if (!t) continue;
      const fits = cur && cur.count < maxCues && cur.text.length + 1 + t.length <= maxChars;
      if (cur && fits && !cur.closed) {
        cur.text += ' ' + t;
        cur.to = i;
        cur.count++;
      } else {
        cur = { text: t, from: i, to: i, count: 1, closed: false };
        groups.push(cur);
      }
      cueToGroup[i] = groups.length - 1;
      if (ULT.isSentenceEnd(t)) cur.closed = true;
    }
    return {
      groups: groups.map((g) => ({ text: g.text, from: g.from, to: g.to })),
      cueToGroup,
    };
  };

  if (typeof module === 'object' && module.exports) module.exports = ULT;
})(typeof globalThis !== 'undefined' ? globalThis : this);
