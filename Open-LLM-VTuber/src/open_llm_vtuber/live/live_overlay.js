// Injected into the /live avatar page (OBS browser source and the Khin Studio preview).
// - Only the avatar is drawn (bundle patch: window.__khinOverlay), on a transparent,
//   green or dark background.
// - Zoom and position of the avatar come from the studio settings, so whatever is set in
//   the studio shows up in OBS too. Zoom/position are applied in screen space, so the
//   framing is the same at any size with the same aspect ratio (preview == OBS).
// - Caption (subtitle) on/off live.
// - Preview mode (?preview=1): the studio pushes settings directly (no polling) and can
//   mute the preview so it does not double the OBS audio.
(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  var PREVIEW = params.get('preview') === '1';
  var view = window.__khinViewInit || { zoom: 1, x: 0, y: 0, caption: false, background: 'transparent' };
  var muted = PREVIEW && localStorage.getItem('khinPreviewMuted') === '1';
  var patched = null;

  window.__khinOverlay = true;
  window.__khinCaption = !!view.caption;

  // ---------------------------------------------------------------- page style
  var style = document.createElement('style');
  style.textContent =
    'html,body,#root{background:transparent!important}' +
    '#canvas{pointer-events:none!important}' +
    // Music plays, but its player is never shown on stream (controls are in the studio panel).
    '#khin-yt-box{opacity:0!important;pointer-events:none!important}#khin-yt-hint{display:none!important}' +
    '[data-scope="toast"],[data-part="group"][data-scope="toast"]{display:none!important}' +
    '#khin-caption{bottom:16%!important;z-index:10001!important}' +
    '#khin-caption p{font-size:clamp(14px,3.2vmin,40px)!important}';
  document.head.appendChild(style);

  function applyBackground() {
    var c = view.background_css || 'transparent';
    document.documentElement.style.setProperty('background', c, 'important');
    if (document.body) document.body.style.setProperty('background', 'transparent', 'important');
  }

  // ------------------------------------------------------------- zoom & position
  // Scale and move the final projection (clip space: -1..1), applied every frame.
  function patchModel(model) {
    var origDraw = model.draw.bind(model);
    model.draw = function (matrix) {
      try {
        var z = Number(view.zoom) || 1, tx = Number(view.x) || 0, ty = Number(view.y) || 0;
        if (z !== 1 || tx !== 0 || ty !== 0) {
          var a = matrix.getArray().slice();
          // new = T(tx,ty) * S(z) * matrix   (column-major: rows 0 and 1 scale, then translate)
          for (var c = 0; c < 4; c++) { a[c * 4] *= z; a[c * 4 + 1] *= z; }
          a[12] += tx * a[15]; a[13] += ty * a[15];
          matrix.setMatrix(a);
        }
      } catch (e) {}
      return origDraw(matrix);
    };
  }

  setInterval(function () {
    try {
      var ad = window.getLAppAdapter && window.getLAppAdapter();
      var model = ad && ad.getModel && ad.getModel();
      if (model && model.draw && model !== patched) { patchModel(model); patched = model; }
    } catch (e) {}
  }, 500);

  // ------------------------------------------------------------------- caption
  function applyCaption() {
    window.__khinCaption = !!view.caption;
    if (window.__khinSetCaption) window.__khinSetCaption(!!view.caption);
  }

  // --------------------------------------------------------------- preview mute
  var origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    this.muted = muted;
    return origPlay.apply(this, arguments);
  };
  function applyMute() {
    document.querySelectorAll('audio,video').forEach(function (el) { el.muted = muted; });
    if (window.__khinMusic && window.__khinMusic.setMuted) window.__khinMusic.setMuted(muted);
  }

  function apply(next) {
    var reload = !PREVIEW && next.reload_key && view.reload_key && next.reload_key !== view.reload_key;
    view = Object.assign({}, view, next);
    applyBackground(); applyCaption();
    // Proactive talk / mic are read once at page start: reload the OBS page for them.
    if (reload) location.reload();
  }

  window.__khinView = {
    apply: apply,
    get: function () { return view; },
    setMuted: function (m) { muted = !!m; applyMute(); },
    isMuted: function () { return muted; },
    // A click in the studio counts as a user gesture: start blocked audio / music.
    unlock: function () {
      document.querySelectorAll('audio,video').forEach(function (el) { if (el.paused && el.src) el.play().catch(function () {}); });
      if (window.__khinMusic && window.__khinMusic.unlock) window.__khinMusic.unlock();
    },
  };

  // OBS page: if the server was restarted, reload once it is back, so the avatar
  // reconnects and keeps playing Khin's voice.
  var serverDown = false;
  function poll() {
    fetch('/studio/api/view').then(function (r) { return r.json(); }).then(function (v) {
      if (serverDown) { location.reload(); return; }
      apply(v);
    }).catch(function () { serverDown = true; }).then(function () { setTimeout(poll, 1000); });
  }

  function start() {
    applyBackground(); applyCaption();
    if (!PREVIEW) poll();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
