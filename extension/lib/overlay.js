/* Overlay: renders EN/TR lines on top of the video.
 *
 * - Mounted next to the <video> (or inside document.fullscreenElement) so it
 *   stays visible in fullscreen.
 * - pointer-events: none everywhere, so Udemy's controls stay clickable.
 * - Text is only ever assigned via textContent (never innerHTML): caption
 *   text containing HTML cannot inject markup or scripts.
 */
(function (root) {
  'use strict';
  const ULT = (root.ULT = root.ULT || {});
  const ROOT_ID = 'ult-overlay-root';

  class Overlay {
    constructor() {
      this.video = null;
      this.settings = Object.assign({}, ULT.DEFAULT_SETTINGS);
      this.state = { en: '', tr: '', state: 'empty' };
      this.root = document.createElement('div');
      this.root.id = ROOT_ID;
      this.root.setAttribute('data-ult', 'overlay');
      this.root.setAttribute('aria-hidden', 'true');
      this.box = document.createElement('div');
      this.box.className = 'ult-box';
      this.enLine = document.createElement('div');
      this.enLine.className = 'ult-line ult-en';
      this.trLine = document.createElement('div');
      this.trLine.className = 'ult-line ult-tr';
      this.box.append(this.enLine, this.trLine);
      this.root.append(this.box);
      this._onLayout = () => this.reposition();
      this._ro = typeof ResizeObserver === 'function' ? new ResizeObserver(this._onLayout) : null;
      this._timer = null;
    }

    attach(video) {
      if (this.video === video && this.root.isConnected) return;
      this.detach();
      this.video = video;
      this.mount();
      if (this._ro) {
        // Video size, its container and the page layout (a caption band under
        // the video appearing/disappearing shifts the player).
        this._ro.observe(video);
        if (video.parentElement) this._ro.observe(video.parentElement);
        if (document.body) this._ro.observe(document.body);
      }
      window.addEventListener('resize', this._onLayout, { passive: true });
      document.addEventListener('fullscreenchange', this._onLayout);
      // Watchdog: the player may re-render and drop our node.
      this._timer = setInterval(() => {
        if (!this.root.isConnected || this.root.parentElement !== this._mountParent()) this.mount();
        this.reposition();
      }, 1000);
      this.applySettings(this.settings);
      this.update(this.state);
    }

    detach() {
      if (this._ro) this._ro.disconnect();
      window.removeEventListener('resize', this._onLayout);
      document.removeEventListener('fullscreenchange', this._onLayout);
      clearInterval(this._timer);
      this._timer = null;
      this.root.remove();
      this.video = null;
    }

    _mountParent() {
      const v = this.video;
      if (!v) return null;
      const fs = document.fullscreenElement;
      if (fs && fs !== v && fs.contains(v)) return fs;
      return v.parentElement || document.body;
    }

    mount() {
      const parent = this._mountParent();
      if (!parent) return;
      if (this.root.parentElement !== parent) parent.appendChild(this.root);
      this.reposition();
    }

    /** Align the overlay box with the video's rendered rectangle. */
    reposition() {
      const v = this.video;
      if (!v || !this.root.isConnected) return;
      if (this._mountParent() !== this.root.parentElement) { this.mount(); return; }
      const host = this.root.offsetParent || document.documentElement;
      const vr = v.getBoundingClientRect();
      const hr = host.getBoundingClientRect();
      const left = vr.left - hr.left - (host.clientLeft || 0) + (host.scrollLeft || 0);
      const top = vr.top - hr.top - (host.clientTop || 0) + (host.scrollTop || 0);
      const st = this.root.style;
      st.left = `${Math.round(left)}px`;
      st.top = `${Math.round(top)}px`;
      st.width = `${Math.round(vr.width)}px`;
      st.height = `${Math.round(vr.height)}px`;
      const scale = ULT.clamp(vr.width / 1000, 0.55, 2.2);
      st.setProperty('--ult-font-size', `${(this.settings.fontSize * scale).toFixed(1)}px`);
    }

    applySettings(s) {
      this.settings = Object.assign({}, ULT.DEFAULT_SETTINGS, s);
      const st = this.root.style;
      st.setProperty('--ult-tr-color', this.settings.trColor);
      st.setProperty('--ult-en-color', this.settings.enColor);
      st.setProperty('--ult-bg', `rgba(0,0,0,${this.settings.bgOpacity})`);
      st.setProperty('--ult-offset', `${this.settings.offsetPct}%`);
      this.root.dataset.position = this.settings.position;
      this.root.dataset.mode = this.settings.displayMode;
      this.reposition();
      this.update(this.state);
    }

    /** @param {{en:string, tr:string, state:string}} s */
    update(s) {
      this.state = s;
      const mode = this.settings.displayMode;
      let en = '';
      let tr = '';
      if (s.state !== 'empty' && s.en) {
        if (mode === 'en') {
          en = s.en;
        } else if (mode === 'dual') {
          en = s.en;
          tr = s.state === 'done' ? s.tr : s.state === 'pending' ? '…' : '';
        } else {
          // Turkish only: fall back to English while waiting / on error so the
          // viewer is never left without subtitles.
          if (s.state === 'done') tr = s.tr;
          else en = s.en;
        }
      }
      // Code-only lines, symbols (♪) and already-Turkish captions translate to
      // themselves: show them once instead of twice.
      if (en && tr && en === tr) { if (mode === 'dual') tr = ''; else en = ''; }
      this.enLine.textContent = en;
      this.trLine.textContent = tr;
      this.enLine.hidden = !en;
      this.trLine.hidden = !tr;
      this.root.dataset.state = s.state;
      this.box.hidden = !en && !tr;
    }
  }

  ULT.Overlay = Overlay;
  ULT.OVERLAY_ROOT_ID = ROOT_ID;
})(typeof globalThis !== 'undefined' ? globalThis : this);
