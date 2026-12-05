// Injected into the /live avatar page: plays song requests with the YouTube player
// (same as the Khin Android app). The server keeps the queue; this page polls
// /tiktok/api/music, starts a song when its token changes, turns the music down
// while Khin talks, and reports when a song ends or cannot be played.
(function () {
  'use strict';
  var yt = null, ytReady = false, ytLoading = false, cur = { token: -1 }, want = null;
  var speaking = false, box = null, hint = null, blockedSince = 0;

  // Khin's voice plays through new Audio(); treat any playing audio as "talking".
  var origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    var el = this;
    if (!el.__khinMusicHooked) {
      el.__khinMusicHooked = true;
      ['ended', 'pause', 'error'].forEach(function (ev) {
        el.addEventListener(ev, function () { speaking = false; applyVolume(); });
      });
    }
    speaking = true; applyVolume();
    return origPlay.apply(this, arguments);
  };

  function post(path, body) {
    return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}) }).catch(function () {});
  }

  function ui() {
    if (box) return;
    box = document.createElement('div'); box.id = 'khin-yt-box';
    box.style.cssText = 'position:fixed;z-index:9999;left:8px;bottom:8px;width:192px;height:108px;' +
      'border-radius:10px;overflow:hidden;display:none;box-shadow:0 2px 10px rgba(0,0,0,.4)';
    var inner = document.createElement('div'); inner.id = 'khin-yt'; box.appendChild(inner);
    hint = document.createElement('button'); hint.id = 'khin-yt-hint';
    hint.textContent = '▶ Klik buat nyalain musik';
    hint.style.cssText = 'position:fixed;z-index:10000;left:8px;bottom:124px;display:none;padding:6px 12px;' +
      'border:0;border-radius:8px;background:#fe2c55;color:#fff;font:600 13px system-ui;cursor:pointer';
    hint.onclick = function () { if (ytReady) { yt.playVideo(); } hint.style.display = 'none'; };
    document.body.appendChild(box); document.body.appendChild(hint);
  }

  function loadYT() {
    if (ytLoading) return;
    ytLoading = true; ui();
    window.onYouTubeIframeAPIReady = function () {
      yt = new YT.Player('khin-yt', {
        width: '100%', height: '100%',
        playerVars: { playsinline: 1, autoplay: 1, controls: 0, rel: 0, cc_load_policy: 0,
                      iv_load_policy: 3, origin: location.origin },
        events: {
          onReady: function () { ytReady = true; if (window.__khinView) muted = !!(window.__khinView.isMuted && window.__khinView.isMuted()); if (want) apply(want); },
          onStateChange: function (e) {
            if (e.data === YT.PlayerState.PLAYING) {
              blockedSince = 0; hint.style.display = 'none';
              try { yt.unloadModule('captions'); } catch (_) {}
            }
            if (e.data === YT.PlayerState.ENDED) post('/tiktok/api/music/ended', { token: cur.token });
          },
          onError: function (e) { post('/tiktok/api/music/failed', { token: cur.token, code: e.data | 0 }); },
        },
      });
    };
    var s = document.createElement('script');
    s.src = 'https://www.youtube.com/iframe_api';
    s.onerror = function () { ytLoading = false; console.error('YouTube player gagal dimuat'); };
    document.head.appendChild(s);
  }

  var muted = false;
  function applyVolume() {
    if (!ytReady || !cur.id) return;
    if (muted) { yt.mute(); return; }
    yt.unMute();
    yt.setVolume(Math.round(speaking ? cur.volume * 0.3 : cur.volume));
  }

  // Used by the studio preview (live_overlay.js): mute, and start music after a click.
  window.__khinMusic = {
    setMuted: function (m) { muted = !!m; applyVolume(); },
    unlock: function () { if (ytReady && cur.id && !cur.paused) yt.playVideo(); if (hint) hint.style.display = 'none'; },
  };

  function apply(c) {
    want = c;
    if (!c.id) {
      if (box) box.style.display = 'none';
      if (hint) hint.style.display = 'none';
      if (ytReady && cur.id) yt.stopVideo();
      cur = c; return;
    }
    if (!ytReady) { loadYT(); return; }
    box.style.display = 'block';
    if (c.token !== cur.token) {
      if (c.paused) yt.cueVideoById(c.id); else yt.loadVideoById(c.id);
      blockedSince = Date.now();
    } else if (c.paused !== cur.paused) {
      if (c.paused) yt.pauseVideo(); else yt.playVideo();
    }
    cur = c; applyVolume();
  }

  // The browser may block sound until the page is clicked (OBS does not); offer a button.
  function checkBlocked() {
    if (!ytReady || !cur.id || cur.paused || !blockedSince) return;
    var st = yt.getPlayerState();
    if (st !== YT.PlayerState.PLAYING && st !== YT.PlayerState.BUFFERING && Date.now() - blockedSince > 4000) {
      hint.style.display = 'block';
    }
  }

  // The server owns the queue. If it stops (closed / restarted), stop the music too,
  // instead of the YouTube player playing on by itself in OBS.
  var failures = 0;
  function stopBecauseServerGone() {
    if (ytReady && cur.id) { try { yt.stopVideo(); } catch (_) {} }
    if (box) box.style.display = 'none';
    if (hint) hint.style.display = 'none';
    cur = { token: -1 }; want = null;
  }

  function poll() {
    fetch('/tiktok/api/music?player=1').then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (c) {
      failures = 0;
      if (want && c.token === want.token && c.paused === want.paused && c.volume === want.volume && c.id === want.id) return;
      apply(c);
    }).catch(function () {
      failures++;
      if (failures === 3) stopBecauseServerGone();
    }).then(function () { checkBlocked(); setTimeout(poll, 1000); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', poll);
  else poll();
})();
