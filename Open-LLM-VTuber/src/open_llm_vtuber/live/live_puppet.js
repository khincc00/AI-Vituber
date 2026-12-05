// 2D puppet avatar for /live: layers baked from a 3D model (live2d-models/<name>/puppet.json),
// drawn with a tiny WebGL mesh renderer. Much lighter than the 3D model.
//
// Like the 3D renderer, a hidden Live2D "proxy" keeps running the normal pipeline
// (expressions, voice, mouth opening, actions); this script follows it.
//
// Each layer is a grid mesh bent every frame:
//   arms: shoulder + elbow (soft skin weights), legs: hip sway, knee bend (crouch keeps the
//   feet planted, a lifted knee raises the foot), head group: roll around the neck, nod,
//   turn with parallax (front hair moves more than the face), hair / tail / skirt: rope-like
//   swing with inertia, wings: flapping (rotate + fold), face: baked expressions, blinks,
//   eye darts, and mouth shapes a / i / u / e / o from the voice.
// Physics as in khin_rig.js: damped springs per joint, inverted-pendulum lean on the ankles,
// ballistic jumps under real gravity with crouch anticipation and knee absorption.
(function () {
  'use strict';
  var CH = window.__khinCharacter || {};
  // Android app: no Live2D proxy; the page drives the puppet itself
  // (window.__khinPuppetExternal = {manifest, mouth(), speaking()}; it sets __khin2d.expr /
  // calls __khin2d.trigger(group)).
  var EXT = window.__khinPuppetExternal || null;
  var CFG = EXT ? { manifest: EXT.manifest } : CH.render2d;
  if (!CFG) return;

  var DEG = Math.PI / 180, S = Math.sin, abs = Math.abs;
  function smooth(a, b, x) { var t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); }
  function ease(t, len, fin, fout) { return t < 0 || t > len ? 0 : Math.min(1, t / fin, (len - t) / fout); }
  function mix(p, q, w) { for (var k in q) p[k] = (p[k] || 0) * (1 - w) + q[k] * w; }
  function spring(j, target, c, dt, extra) {
    var acc = c.w * c.w * (target - j.a) - 2 * c.z * c.w * j.v + (extra || 0);
    j.v += acc * dt; j.a += j.v * dt; return acc;
  }
  // A hanging chain (hair, skirt, tail): segments are damped pendulums. Each is pushed by the
  // anchor's sideways acceleration (inertia), by the segment above it (follow-through) and
  // by a little wind; 'lift' is the vertical float of the tips: free fall (in a jump) lets
  // them rise, the landing throws them down and they bounce.
  function Chain(ws, z, gains, limit) {
    this.seg = ws.map(function (w) { return { a: 0, v: 0, w: w, z: z }; });
    this.gains = gains; this.limit = limit || 25; this.lift = { a: 0, v: 0 };
  }
  Chain.prototype.step = function (dt, ax, ay, wind) {
    var up = 0;
    for (var i = 0; i < this.seg.length; i++) {
      var g = this.seg[i];
      var f = -ax * this.gains[i] + (wind || 0) * (1 + i) - up * 0.45;
      up = spring(g, 0, g, dt, f);
      var lim = this.limit * (1 + 0.5 * i);
      if (g.a > lim) { g.a = lim; g.v *= -0.3; } else if (g.a < -lim) { g.a = -lim; g.v *= -0.3; }
    }
    spring(this.lift, 0, { w: 7, z: 0.3 }, dt, -ay * 0.0019);
    this.lift.a = Math.max(-0.6, Math.min(1, this.lift.a));
  };
  // bend a mesh with a chain hanging from root (y down); len = chain length in px
  function bendChain(m, ch, root, len, xform, opts) {
    opts = opts || {};
    var A = ch.seg.map(function (g) { return g.a * DEG; }), n = A.length, lift = ch.lift.a;
    var cuts = n === 3 ? [0, 0.33, 0.66] : n === 2 ? [0, 0.5] : [0];
    m.reset();
    m.map(function (x, y) {
      var s = Math.max(0, (opts.along ? opts.along(x, y) : y - root[1])) / len, r = [x, y], px = root[0], py = root[1], acc = 0;
      for (var i = 0; i < n; i++) {
        var w = smooth(cuts[i], cuts[i] + (i ? 0.34 : 0.4), s);
        if (w > 0) r = rot(r[0], r[1], px, py, A[i] * w);
        // next pivot: down the chain, carried by the rotations so far
        acc += A[i];
        var seg = (i + 1 < n ? cuts[i + 1] - cuts[i] : 0) * len;
        px += Math.sin(-acc) * seg; py += Math.cos(acc) * seg;
      }
      // tips float up in free fall, drop + bounce on landing; skirts flare when floating
      r[1] -= lift * (opts.liftAmt || 0.1) * len * s * s;
      if (opts.flare) r[0] += (r[0] - root[0]) * opts.flare * Math.max(0, lift) * s;
      return xform(r[0], r[1]);
    });
  }

  var SP = {
    shoulder: { w: 9, z: 0.55 }, elbow: { w: 11, z: 0.5 }, body: { w: 6, z: 0.6 }, hips: { w: 12, z: 0.8 },
    knee: { w: 13, z: 0.65 }, crouch: { w: 10, z: 0.45 }, head: { w: 7, z: 0.7 },
    hair: { w: 4.5, z: 0.35 }, hair2: { w: 3.2, z: 0.3 }, tail: { w: 3.5, z: 0.35 }, wing: { w: 8, z: 0.4 },
  };

  // Poses: rs/ls shoulder (+ out), re/le elbow (+ out/up, - in), crouch 0..1, kr/kl knee lift
  // 0..1, shift (cm), lean / roll / nod / turn (deg), flap: wing beat strength, spread (deg).
  var POSES = {
    Dance:  { len: 4.0, f: function (t) { var s = S(t * 7), h = S(t * 3.5); return { rs: 12 + 8 * s, ls: 12 - 8 * s, re: 28 + 14 * s, le: 28 - 14 * s, crouch: 0.15 + 0.35 * abs(s), kr: 0.45 * Math.max(0, s), kl: 0.45 * Math.max(0, -s), shift: 6 * h, lean: -1.5 * h, roll: -3 * h, flap: 0.6 }; } },
    Jump:   { len: 2.2, hop: 16, rest: 0.12, f: function () { return { rs: 95, ls: 95, re: 40, le: 40, flap: 1, nod: -5 }; } },
    Sing:   { len: 5.0, f: function (t) { return { rs: 18 + 4 * S(t * 2), re: 95 + 10 * S(t * 2), ls: 10 + 6 * S(t * 2 + 1), le: 20, roll: 6 * S(t * 2), crouch: 0.06 + 0.05 * abs(S(t * 4)), flap: 0.2 }; } },
    Wave:   { len: 3.0, f: function (t) { return { rs: 60, re: 100 + 22 * S(t * 11), ls: -2, le: 4, roll: -5 }; } },
    Magic:  { len: 2.5, f: function (t) { return { rs: 55 + 4 * S(t * 14), ls: 55 - 4 * S(t * 14), re: 40, le: 40, spread: 12, flap: 0.8 }; } },
    Exp_Smile:     { len: 2.5, hop: 4, rest: 0.1, f: function () { return { rs: 14, ls: 14, re: 30, le: 30, roll: 4, flap: 0.5 }; } },
    Exp_Smirk:     { len: 3.0, f: function () { return { rs: 30, re: -55, ls: 30, le: -55, kl: 0.25, shift: 2, roll: 6 }; } },
    Exp_Question:  { len: 3.0, f: function (t) { return { rs: 12, re: -70 + 4 * S(t * 3), ls: 4, le: 6, roll: 9, nod: 3 }; } },
    Exp_Confused:  { len: 2.5, f: function () { return { rs: 20, re: 50, ls: 20, le: 50, roll: -10 }; } },
    Exp_Depressed: { len: 3.5, f: function () { return { rs: -4, ls: -4, re: -4, le: -4, crouch: 0.12, nod: 12, spread: -14 }; } },
    Exp_Pout:      { len: 2.5, f: function () { return { rs: 4, re: -60, ls: 4, le: -60, roll: 5, nod: 4, turn: -10 }; } },
    Exp_Shy:       { len: 2.5, f: function (t) { return { rs: -3, re: -30, ls: -3, le: -30, kr: 0.3 + 0.08 * S(t * 4), roll: 10, nod: 8, spread: -8 }; } },
    Exp_Shocked:   { len: 2.0, f: function (t) { return { rs: t < 0.5 ? 34 : 18, ls: t < 0.5 ? 34 : 18, re: 55, le: 55, crouch: t < 0.5 ? 0.3 : 0.1, nod: -8, spread: 18, flap: t < 0.4 ? 1 : 0 }; } },
    Exp_Mad:       { len: 2.5, f: function (t) { return { rs: 30, re: -55, ls: 30, le: -55, kr: t > 0.6 && t < 1.6 ? 0.35 * abs(S(t * 9)) : 0, nod: 5, spread: 15 }; } },
    Exp_Hearteyes: { len: 2.5, f: function (t) { return { rs: 14, re: -95, ls: 14, le: -95, roll: 8 * S(t * 3), flap: 0.5 }; } },
    Exp_Heartbox:  { len: 2.5, f: function () { return { rs: 8, re: -75, ls: 8, le: -75, roll: 6, flap: 0.4 }; } },
  };
  var GESTURES = [
    function () { return { rs: 12, re: 40, ls: 4, le: 6 }; },
    function () { return { rs: 4, re: 6, ls: 12, le: 40 }; },
    function () { return { rs: 14, re: 32, ls: 14, le: 32 }; },
    function () { return { rs: 8, re: 60, ls: 6, le: 10 }; },
  ];
  // expression (Live2D proxy name) -> baked face + mouth when silent
  var FACE = {
    Neutral: ['neutral', null], Smile: ['smile', 'smile'], Smirk: ['smirk', 'smile'], Question: ['think', 'pout'],
    Confused: ['confused', null], Depressed: ['sad', null], Pout: ['pout', 'pout'], Shy: ['shy', 'smile'],
    Shocked: ['shocked', 'o'], Mad: ['mad', null], Hearteyes: ['wink', 'tongue'], Heartbox: ['happy', 'tongue'],
  };
  var VOWELS = [['a', 0.4], ['o', 0.2], ['e', 0.15], ['i', 0.15], ['u', 0.1]];

  // ------------------------------------------------------------------ page + GL
  var css = document.createElement('style');
  // (inset 0 instead of 100vw/100vh: Android WebView can report 100vh as 0, which squashed the canvas to nothing)
  css.textContent = '#canvas{opacity:0!important}#khin2d{position:fixed;left:0;top:0;right:0;bottom:0;width:100%!important;height:100%!important;pointer-events:none;z-index:5}';
  document.head.appendChild(css);
  var canvas = document.createElement('canvas');
  canvas.id = 'khin2d';
  (function attach() { if (document.body) document.body.appendChild(canvas); else setTimeout(attach, 50); })();
  var gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: true }) ||
           canvas.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: true });
  if (!gl) { console.error('[khin-2d] no WebGL'); return; }
  var GL2 = typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext;
  var PREVIEW = new URLSearchParams(location.search).get('preview') === '1';
  var DPR = PREVIEW ? 1 : Math.min(1.5, window.devicePixelRatio || 1);

  function shader(type, src) { var s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; }
  var prog = gl.createProgram();
  gl.attachShader(prog, shader(gl.VERTEX_SHADER,
    'attribute vec2 p;attribute vec2 t;uniform vec4 m;varying vec2 v;void main(){v=t;gl_Position=vec4(p.x*m.x+m.z,-(p.y*m.y)+m.w,0.,1.);}'));
  gl.attachShader(prog, shader(gl.FRAGMENT_SHADER,
    'precision mediump float;varying vec2 v;uniform sampler2D s;uniform float a;void main(){vec4 c=texture2D(s,v);gl_FragColor=c*a;}'));
  gl.linkProgram(prog);
  gl.useProgram(prog);
  var aP = gl.getAttribLocation(prog, 'p'), aT = gl.getAttribLocation(prog, 't');
  var uM = gl.getUniformLocation(prog, 'm'), uA = gl.getUniformLocation(prog, 'a');
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);   // premultiplied
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);

  function texture(img) {
    var t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    if (GL2) { gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); }
    else gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    return t;
  }

  // A layer: rect (x, y, w, h in bake px) cut into a cols x rows grid.
  function Mesh(rect, tex, cols, rows) {
    this.rect = rect; this.tex = tex; this.cols = cols; this.rows = rows;
    var n = (cols + 1) * (rows + 1);
    this.rest = new Float32Array(n * 2); this.pos = new Float32Array(n * 2);
    var uv = new Float32Array(n * 2), k = 0;
    for (var r = 0; r <= rows; r++) for (var c = 0; c <= cols; c++) {
      this.rest[k] = rect.x + rect.w * c / cols; this.rest[k + 1] = rect.y + rect.h * r / rows;
      uv[k] = c / cols; uv[k + 1] = r / rows; k += 2;
    }
    var idx = [];
    for (r = 0; r < rows; r++) for (c = 0; c < cols; c++) {
      var a = r * (cols + 1) + c, b = a + 1, d = a + cols + 1, e = d + 1;
      idx.push(a, b, d, b, e, d);
    }
    this.count = idx.length;
    this.ib = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.ib); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);
    this.tb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.tb); gl.bufferData(gl.ARRAY_BUFFER, uv, gl.STATIC_DRAW);
    this.vb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.vb); gl.bufferData(gl.ARRAY_BUFFER, this.pos.byteLength, gl.DYNAMIC_DRAW);
  }
  Mesh.prototype.reset = function () { this.pos.set(this.rest); };
  Mesh.prototype.draw = function (alpha) {
    if (!this.tex) return;
    gl.bindBuffer(gl.ARRAY_BUFFER, this.vb); gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.pos);
    gl.enableVertexAttribArray(aP); gl.vertexAttribPointer(aP, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.tb);
    gl.enableVertexAttribArray(aT); gl.vertexAttribPointer(aT, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.ib);
    gl.bindTexture(gl.TEXTURE_2D, this.tex);
    gl.uniform1f(uA, alpha == null ? 1 : alpha);
    gl.drawElements(gl.TRIANGLES, this.count, gl.UNSIGNED_SHORT, 0);
  };
  // apply f(x, y, i) -> [x, y] to every vertex
  Mesh.prototype.map = function (f) {
    var p = this.pos, r;
    for (var i = 0; i < p.length; i += 2) { r = f(p[i], p[i + 1], i >> 1); p[i] = r[0]; p[i + 1] = r[1]; }
  };
  function rot(x, y, px, py, a) { var c = Math.cos(a), s = Math.sin(a), dx = x - px, dy = y - py; return [px + dx * c - dy * s, py + dx * s + dy * c]; }

  // ------------------------------------------------------------------ load
  var base = CFG.manifest.replace(/[^/]+$/, '');
  var M = null, L = {}, FACES = {}, MOUTHS = {};
  fetch(CFG.manifest).then(function (r) { return r.json(); }).then(function (man) {
    M = man;
    var jobs = [];
    function load(info, cb) {
      jobs.push(new Promise(function (res) {
        var img = new Image();
        img.onload = function () { cb(texture(img)); res(); };
        img.onerror = function () { console.error('[khin-2d] missing', info.file); res(); };
        img.src = base + info.file;
      }));
    }
    var GRID = { armL: [6, 26], armR: [6, 26], legL: [4, 30], legR: [4, 30], hairBack: [14, 30], dressBack: [16, 20],
      tail: [10, 10], skirtFront: [16, 8], wingL: [14, 8], wingR: [14, 8], hairSide: [8, 6], hairFront: [8, 14], headFront: [10, 8], head: [4, 4], torso: [8, 12] };
    Object.keys(man.layers).forEach(function (k) {
      var g = GRID[k] || [6, 6], info = man.layers[k];
      L[k] = new Mesh(info, null, g[0], g[1]);
      load(info, function (t) { L[k].tex = t; });
    });
    Object.keys(man.faces).forEach(function (k) {
      FACES[k] = new Mesh(man.faces[k], null, 4, 4);
      load(man.faces[k], function (t) { FACES[k].tex = t; });
    });
    Object.keys(man.mouths).forEach(function (k) {
      MOUTHS[k] = new Mesh(man.mouths[k], null, 2, 2);
      load(man.mouths[k], function (t) { MOUTHS[k].tex = t; });
    });
    return Promise.all(jobs);
  }).then(function () {
    window.__khin2d = new Puppet();
    console.log('[khin-2d] puppet ready');
  }).catch(function (e) { console.error('[khin-2d] load failed', e); });

  // ------------------------------------------------------------------ puppet
  function J() { return { a: 0, v: 0 }; }
  function Puppet() {
    var j = M.joints, self = this;
    this.j = {};
    ['rs', 'ls', 're', 'le', 'kr', 'kl', 'shift', 'lean', 'roll', 'nod', 'turn', 'spread', 'flap'].forEach(function (k) { self.j[k] = J(); });
    // chains: natural freq per segment (rad/s), damping, push per px/s^2 of anchor accel
    this.hairL = new Chain([5.6, 4.6, 3.8], 0.28, [0.05, 0.035, 0.03], 18);
    this.hairR = new Chain([6.1, 5.0, 4.1], 0.3, [0.05, 0.035, 0.03], 18);
    this.side = new Chain([7.5, 6], 0.3, [0.06, 0.04], 16);
    this.skirt = new Chain([9, 7.5], 0.35, [0.03, 0.025], 10);
    this.dressC = new Chain([5.5, 4.4, 3.6], 0.3, [0.03, 0.025, 0.02], 12);
    this.tailC = new Chain([4.5, 3.8, 3.2], 0.32, [0.04, 0.03, 0.03], 22);
    this.bangs = { a: 0, v: 0 };
    this.wingL = J(); this.wingR = J(); this.burst = 0; this.burstAt = 3;
    this.crouch = J();
    this.hopY = 0; this.hopV = 0; this.ground = 0; this.impact = 0;
    this.active = null; this.activeAt = 0; this.gesture = null; this.gestureAt = 0; this.nextGesture = 0;
    this.expr = 'Neutral'; this.vowel = 'a'; this.mouthWas = 0; this.blinkAt = 2; this.blinkUntil = 0; this.lookAt = 0; this.look = null;
    this.flapPhase = 0; this.prevHead = null;
    this.feetY = (j.toeL[1] + j.toeR[1]) / 2 + 20;
    this.feetX = (j.ankleL[0] + j.ankleR[0]) / 2;
    this.legLen = j.ankleL[1] - j.hipL[1];
    this.PPU = M.PPU;
    if (EXT) {
      this.mouth = function () { return EXT.mouth ? EXT.mouth() : 0; };
      this.isSpeaking = function () { return EXT.speaking ? !!EXT.speaking() : false; };
    } else this.hookProxy();
  }

  Puppet.prototype.hookProxy = function () {
    var self = this;
    var iv = setInterval(function () {
      var rig = window.__khinRig;
      var ad = window.getLAppAdapter && window.getLAppAdapter();
      var model = ad && ad.getModel && ad.getModel();
      if (!rig || !model || !model._model) return;
      clearInterval(iv);
      var origTrigger = rig.trigger.bind(rig);
      rig.trigger = function (g) { self.trigger(g); return origTrigger(g); };
      var origSet = model.setExpression.bind(model);
      model.setExpression = function (e) {
        var name = String(e);
        if (/^\d+$/.test(name)) { try { name = model._modelSetting.getExpressionName(Number(name)); } catch (x) {} }
        self.expr = name;
        return origSet(e);
      };
      model.draw = function () {};          // proxy stays invisible: update only
      var csm = model._model.getModel();
      var ids = Array.prototype.slice.call(csm.parameters.ids), im = ids.indexOf('ParamMouthOpenY');
      self.mouth = function () { return im >= 0 ? csm.parameters.values[im] : 0; };
      var lastTalk = -1e9;
      self.isSpeaking = function () { if (self.mouth() > 0.05) lastTalk = performance.now(); return performance.now() - lastTalk < 600; };
      console.log('[khin-2d] following the Live2D proxy');
    }, 300);
  };
  Puppet.prototype.trigger = function (g) { if (POSES[g]) { this.active = POSES[g]; this.activeAt = performance.now() / 1000; } };

  Puppet.prototype.target = function (now) {
    var w = S(now * 0.75), speaking = this.isSpeaking ? this.isSpeaking() : false, e = speaking ? 1 : 0.35;
    function wave(a, b, c, ph) { return (S(now * a + ph) + 0.6 * S(now * b + ph * 2.1) + 0.35 * S(now * c + ph * 0.7)) / 1.95; }
    var p = {
      rs: 3, ls: 3, re: 5, le: 5, shift: 1.2 * w, kr: 0.1 * Math.max(0, w), kl: 0.1 * Math.max(0, -w),
      lean: 1.2 * wave(0.8, 0.37, 1.9, 1) * (0.6 + e), roll: 3 * wave(0.9, 0.41, 2.1, 5) * (0.5 + e),
      nod: speaking ? S(now * 5.5) * (2 + 2 * abs(wave(0.9, 0.4, 2, 3))) : 1.5 * wave(0.5, 0.23, 1.1, 4),
      turn: 5 * wave(0.6, 0.29, 1.4, 2) * e, spread: 0, flap: 0.12,
    };
    this.speaking = speaking;
    if (speaking && !this.gesture && now > this.nextGesture) { this.gesture = GESTURES[Math.floor(Math.random() * GESTURES.length)]; this.gestureAt = now; }
    if (this.gesture) {
      if (now - this.gestureAt > 1.8) { this.gesture = null; this.nextGesture = now + 0.6 + Math.random() * 2; }
      else mix(p, this.gesture(), ease(now - this.gestureAt, 1.8, 0.25, 0.4));
    }
    p.hop = 0; p.rest = 0.15;
    if (this.active) {
      var age = now - this.activeAt;
      if (age > this.active.len) this.active = null;
      else {
        mix(p, this.active.f(age), ease(age, this.active.len, 0.25, 0.4));
        if (this.active.hop && age < this.active.len - 0.5) { p.hop = this.active.hop; p.rest = this.active.rest; }
      }
    }
    return p;
  };

  Puppet.prototype.update = function (dt, now) {
    var p = this.target(now), self = this, G = 980 * this.PPU;
    // jumps (px): crouch, v0 = sqrt(2 g h), parabola, knees absorb the landing
    if (this.hopY > 0 || this.hopV > 0) {
      this.hopV -= G * dt; this.hopY += this.hopV * dt;
      if (this.hopY <= 0) { this.impact = Math.min(1, abs(this.hopV) / Math.sqrt(2 * G * 16 * this.PPU)); this.hopY = 0; this.hopV = 0; this.ground = 0; this.crouch.v += 4 * this.impact; }
    } else {
      this.ground += dt;
      if (p.hop > 0) {
        if (this.ground > p.rest) p.crouch = Math.max(p.crouch || 0, 0.45 * Math.min(1, (this.ground - p.rest) / 0.16));
        if (this.ground > p.rest + 0.16) { this.hopV = Math.sqrt(2 * G * p.hop * this.PPU); this.hopY = 0.01; }
      }
    }
    this.impact *= Math.exp(-dt * 7);
    var air = this.hopY > 0 || this.hopV > 0;
    Object.keys(this.j).forEach(function (k) {
      var c = (k === 'rs' || k === 'ls') ? SP.shoulder : (k === 're' || k === 'le') ? SP.elbow
        : (k === 'kr' || k === 'kl') ? SP.knee : (k === 'roll' || k === 'nod' || k === 'turn') ? SP.head : SP.body;
      var t = p[k] || 0;
      if ((k === 'kr' || k === 'kl') && air) t = Math.max(t, 0.3);
      spring(self.j[k], t, c, dt);
    });
    spring(this.crouch, air ? 0 : (p.crouch || 0), SP.crouch, dt);
    this.crouch.a = Math.max(-0.1, Math.min(1, this.crouch.a));

    // secondary motion, driven by where the head and hips really are this frame
    var J = this.j, a = function (k) { return J[k].a; };
    var X = this.xf(now), jn = M.joints;
    var hp = X.head(jn.head[0], jn.head[1] - 60, 0), pp = X.body(jn.pelvis[0], jn.pelvis[1], false);
    if (!this.prevA) this.prevA = { h: hp, hv: [0, 0], p: pp, pv: [0, 0], roll: a('roll') };
    var P0 = this.prevA;
    var hv = [(hp[0] - P0.h[0]) / dt, (hp[1] - P0.h[1]) / dt], pv = [(pp[0] - P0.p[0]) / dt, (pp[1] - P0.p[1]) / dt];
    var ha = [(hv[0] - P0.hv[0]) / dt, (hv[1] - P0.hv[1]) / dt], pa = [(pv[0] - P0.pv[0]) / dt, (pv[1] - P0.pv[1]) / dt];
    // y is down in bake px: "up" acceleration = -ay
    var clampA = function (v) { return Math.max(-30000, Math.min(30000, v)); };
    ha = ha.map(clampA); pa = pa.map(clampA);
    var rollV = (a('roll') - P0.roll) / dt;
    this.prevA = { h: hp, hv: hv, p: pp, pv: pv, roll: a('roll') };
    var wind = function (ph) { return 6 * (S(now * 0.9 + ph) + 0.6 * S(now * 2.3 + ph * 1.7) + 0.3 * S(now * 4.1 + ph * 0.5)); };
    this.hairL.step(dt, ha[0], -ha[1], wind(0));
    this.hairR.step(dt, ha[0], -ha[1], wind(1.3));
    this.side.step(dt, ha[0], -ha[1], wind(2.1) * 0.7);
    this.skirt.step(dt, pa[0], -pa[1], wind(0.4) * 0.3);
    this.dressC.step(dt, pa[0], -pa[1], wind(3.3) * 0.6);
    this.tailC.step(dt, pa[0], -pa[1], 10 * S(now * 1.1) + 6 * S(now * 2.9));   // tails swish on their own
    // bangs lag a moment behind the head's roll
    spring(this.bangs, -rollV * 0.06, { w: 10, z: 0.4 }, dt);
    this.bangs.a = Math.max(-6, Math.min(6, this.bangs.a));
    // wings: irregular beats, a stretch-flap every few seconds, strong beats when excited
    if (now > this.burstAt) { this.burst = 1; this.burstAt = now + 4 + Math.random() * 5; }
    this.burst = Math.max(0, this.burst - dt * 0.9);
    var energy = a('flap') + 0.5 * this.burst;
    this.flapPhase += dt * (2.0 + 9 * energy) * (0.85 + 0.15 * S(now * 0.7));
    var beat = S(this.flapPhase) * (3 + 22 * energy) + 3 * S(now * 0.31);
    spring(this.wingL, beat + a('spread'), SP.wing, dt);
    spring(this.wingR, beat * 0.94 + a('spread'), SP.wing, dt);
    this.p = p;
  };

  // Body / head transforms for the current joint values (shared by physics and drawing).
  Puppet.prototype.xf = function (now) {
    var jn = M.joints, J = this.j, a = function (k) { return J[k].a; }, self = this, PPU = this.PPU;
    var X = {};
    X.drop = Math.max(0, this.crouch.a) * 0.16 * this.legLen;
    X.shift = a('shift') * PPU;
    X.leanA = a('lean') * DEG;
    var fx = this.feetX, fy = this.feetY;
    // whole body: shift + crouch drop (not legs), then lean around the feet, then hop
    X.body = function (x, y, isLeg) {
      if (!isLeg) { x += X.shift; y += X.drop; }
      var r = rot(x, y, fx, fy, X.leanA);
      return [r[0], r[1] - self.hopY];
    };
    X.breath = 1 + 0.006 * S(now * 1.6);
    // head group: roll around the neck (levels itself against the lean), nod (down = +), turn parallax
    var neck = jn.neck, headRoll = a('roll') * DEG - 0.7 * X.leanA, nod = a('nod') + 9 * this.impact;
    X.head = function (x, y, par, extraRoll) {
      var r = rot(x, y, neck[0], neck[1], headRoll + (extraRoll || 0));
      r[0] += a('turn') * par;
      r[1] += nod * 0.9 * (neck[1] - y) / 150;          // nodding squashes the head a little
      return X.body(r[0], r[1] + (y - neck[1]) * (X.breath - 1), false);
    };
    return X;
  };

  // ------------------------------------------------------------------ deform + draw
  Puppet.prototype.draw = function (now) {
    var jn = M.joints, J = this.j, a = function (k) { return J[k].a; }, self = this, PPU = this.PPU;
    var X = this.xf(now), drop = X.drop, shift = X.shift, leanA = X.leanA, body = X.body, head = X.head, breath = X.breath;
    var fx = this.feetX, fy = this.feetY;
    var visible = function (k) { return L[k] && L[k].tex; };

    // ---- arms (dir: screen-right arm "out" = counter-clockwise in y-down coords)
    function arm(k, sh, el, wr, dir, s, e) {
      var m = L[k]; if (!m) return; m.reset();
      var ax = wr[0] - sh[0], ay = wr[1] - sh[1], len = Math.sqrt(ax * ax + ay * ay), ux = ax / len, uy = ay / len;
      var elbowAt = ((el[0] - sh[0]) * ux + (el[1] - sh[1]) * uy) / len;
      var a1 = -dir * s * DEG, a2 = -dir * e * DEG;
      var ep = rot(el[0], el[1], sh[0], sh[1], a1);
      m.map(function (x, y) {
        var t = ((x - sh[0]) * ux + (y - sh[1]) * uy) / len, r = [x, y];
        var w2 = smooth(elbowAt - 0.1, elbowAt + 0.1, t);
        var w1 = smooth(-0.06, 0.16, t);
        r = rot(r[0], r[1], sh[0], sh[1], a1 * w1);
        if (w2 > 0) r = rot(r[0], r[1], ep[0], ep[1], a2 * w2);
        return body(r[0], r[1] + (sh[1] - r[1]) * 0, false);
      });
    }
    // ---- legs: hip sway + knee (lift raises the foot, crouch keeps it down)
    function leg(k, hip, knee, ankle, dir, lift) {
      var m = L[k]; if (!m) return; m.reset();
      var top = hip[1], L0 = ankle[1] - hip[1], kneeAt = (knee[1] - hip[1]) / L0;
      var side = Math.atan2(shift, L0);
      m.map(function (x, y) {
        var s = (y - top) / L0, kb = Math.exp(-Math.pow((s - kneeAt) / 0.15, 2));
        if (lift) { y -= lift * 0.22 * L0 * smooth(kneeAt - 0.15, 1.0, s); x += dir * lift * 0.04 * L0 * kb; }
        if (drop) { y += drop * (1 - smooth(0.05, 0.95, s)); x += dir * (drop / (0.16 * L0)) * 0.03 * L0 * kb; }
        var w = smooth(0, 0.3, s);
        var r = rot(x, y, hip[0], hip[1] + drop, -side * w);
        r[0] += shift * (1 - smooth(0.05, 1, s));       // hips moved, feet stay
        return body(r[0], r[1], true);
      });
    }
    // ---- rope: rotate around a root with weight growing along the length (hair, tail, dress)
    function rope(m, root, ang1, ang2, along, len, xform) {
      m.reset();
      var a1 = ang1 * DEG, a2 = ang2 * DEG;
      m.map(function (x, y) {
        var s = Math.max(0, along(x, y)) / len, r = [x, y];
        r = rot(r[0], r[1], root[0], root[1], a1 * smooth(0, 0.6, s));
        r = rot(r[0], r[1], root[0], root[1], a2 * smooth(0.4, 1, s) * s);
        return xform(r[0], r[1]);
      });
    }

    // ---------- order: back to front
    var out = [];
    // wings: root near the shoulder blades, beat = rotate + fold (scale toward the root)
    var chest = jn.chest;
    function wing(k, dir, ang) {
      var m = L[k]; if (!m) return; m.reset();
      var root = [chest[0] + dir * 40, chest[1] - 30], fold = 1 - 0.18 * Math.max(0, -ang / 30) - 0.1 * Math.max(0, ang / 30);
      m.map(function (x, y) {
        var dx = x - root[0], dy = y - root[1], d = Math.sqrt(dx * dx + dy * dy), w = smooth(0, 300, d);
        var r = rot(root[0] + dx * (1 - (1 - fold) * w), y, root[0], root[1], -dir * ang * DEG * w);
        return body(r[0], r[1], false);
      });
      out.push(m);
    }
    wing('wingR', -1, this.wingR.a);
    wing('wingL', 1, this.wingL.a);
    if (visible('tail')) {
      var tr = jn.tail;
      bendChain(L.tail, this.tailC, tr, 380, function (x, y) { return body(x, y, false); },
        { along: function (x, y) { return Math.hypot(x - tr[0], y - tr[1]); }, liftAmt: 0.05 });
      out.push(L.tail);
    }
    var hairRoot = [jn.head[0], jn.head[1] - 60];
    if (visible('hairBack')) {
      // left and right strands swing separately (different stiffness), blended across the middle
      var hb = L.hairBack, tmpL = this._tmpL || (this._tmpL = new Float32Array(hb.pos.length));
      bendChain(hb, this.hairL, hairRoot, 1700, function (x, y) { return head(x, y, -2); }, { liftAmt: 0.08 });
      tmpL.set(hb.pos);
      bendChain(hb, this.hairR, hairRoot, 1700, function (x, y) { return head(x, y, -2); }, { liftAmt: 0.08 });
      for (var hi = 0; hi < hb.pos.length; hi += 2) {
        var wR = smooth(hairRoot[0] - 120, hairRoot[0] + 120, hb.rest[hi]);   // screen-left = character's right
        hb.pos[hi] = hb.pos[hi] * (1 - wR) + tmpL[hi] * wR;
        hb.pos[hi + 1] = hb.pos[hi + 1] * (1 - wR) + tmpL[hi + 1] * wR;
      }
      out.push(hb);
    }
    if (visible('dressBack')) {
      var pel = jn.pelvis;
      bendChain(L.dressBack, this.dressC, [pel[0], pel[1] - 100], 1400,
        function (x, y) { var r = [x + shift * 0.6, y + drop * 0.5]; var q = rot(r[0], r[1], fx, fy, leanA); return [q[0], q[1] - self.hopY]; },
        { liftAmt: 0.06, flare: 0.08 });
      out.push(L.dressBack);
    }
    leg('legR', jn.hipR, jn.kneeR, jn.ankleR, -1, a('kr'));
    leg('legL', jn.hipL, jn.kneeL, jn.ankleL, 1, a('kl'));
    out.push(L.legR, L.legL);
    if (L.torso) {
      L.torso.reset();
      var pel2 = jn.pelvis;
      L.torso.map(function (x, y) { return body(x, pel2[1] + (y - pel2[1]) * breath, false); });
      out.push(L.torso);
    }
    // skirt (over the hips): follows the body, the hem swings with the hips like the dress
    if (visible('skirtFront')) {
      var sr = L.skirtFront.rect, wy = sr.y;
      bendChain(L.skirtFront, this.skirt, [jn.pelvis[0], wy], sr.h,
        function (x, y) {
          // hem flares a bit when a knee comes up
          var s = (y - wy) / sr.h, lift = Math.max(a('kl'), a('kr'));
          return body(x + (x - jn.pelvis[0]) * 0.08 * lift * s, y - lift * 18 * s * s, false);
        }, { liftAmt: 0.25, flare: 0.12 });
      out.push(L.skirtFront);
    }
    arm('armR', jn.shoulderR, jn.elbowR, jn.wristR, -1, a('rs'), a('re'));
    arm('armL', jn.shoulderL, jn.elbowL, jn.wristL, 1, a('ls'), a('le'));
    // head layers
    var heads = [['head', 0], ['hairSide', 0.8], ['face', 1.0], ['hairFront', 1.6], ['headFront', 1.2]];
    var faceKey = this.faceKey(now), mouthKey = this.mouthKey();
    var drawHead = [];
    heads.forEach(function (h) {
      var m = h[0] === 'face' ? FACES[faceKey] || FACES.neutral : L[h[0]];
      if (!m) return;
      m.reset();
      if (h[0] === 'hairSide') {
        var r0 = [jn.head[0], jn.head[1]];
        bendChain(m, self.side, r0, 300, function (x, y) { return head(x, y, h[1]); }, { liftAmt: 0.1 });
      } else if (h[0] === 'hairFront' || h[0] === 'headFront') {
        // bangs / horns trail the head a moment, bangs swing more at their tips
        var bl = self.bangs.a * DEG * (h[0] === 'hairFront' ? 1 : 0.3), top = jn.head[1] - 200;
        m.map(function (x, y) { return head(x, y, h[1], bl * smooth(top, top + 500, y)); });
      } else m.map(function (x, y) { return head(x, y, h[1]); });
      drawHead.push(m);
      if (h[0] === 'face' && mouthKey && MOUTHS[mouthKey]) {
        var mm = MOUTHS[mouthKey]; mm.reset(); mm.map(function (x, y) { return head(x, y, 1.0); }); drawHead.push(mm);
      }
    });
    // arms go in front of the torso and behind the hair that hangs over the shoulders
    out.push(L.armR, L.armL);
    out = out.concat(drawHead);
    out.forEach(function (m) { if (m) m.draw(1); });
  };

  Puppet.prototype.faceKey = function (now) {
    var f = FACE[this.expr] || FACE.Neutral, key = f[0];
    if (now > this.blinkAt) { this.blinkUntil = now + 0.12; this.blinkAt = now + 2 + Math.random() * 3; }
    if (now < this.blinkUntil && key !== 'happy' && key !== 'wink') return 'blink';
    if (key === 'neutral') {
      if (now > this.lookAt) { this.look = Math.random() < 0.35 ? (Math.random() < 0.5 ? 'lookL' : 'lookR') : null; this.lookAt = now + 0.8 + Math.random() * 2.5; }
      if (this.look) return this.look;
    }
    return key;
  };
  Puppet.prototype.mouthKey = function () {
    var m = Math.max(0, Math.min(1, this.mouth ? this.mouth() : 0));
    if (m > 0.3 && this.mouthWas <= 0.15) {
      var r = Math.random(), v = 'a';
      for (var i = 0; i < VOWELS.length; i++) { if ((r -= VOWELS[i][1]) <= 0) { v = VOWELS[i][0]; break; } }
      this.vowel = v;
    }
    if (m > 0.3 || m < 0.15) this.mouthWas = m;
    if (m > 0.45) return this.vowel;
    if (m > 0.12) return this.vowel === 'a' ? 'a2' : this.vowel;
    var f = FACE[this.expr] || FACE.Neutral;
    return f[1];
  };

  // ------------------------------------------------------------------ frame
  var last = performance.now(), minFrame = PREVIEW ? 1000 / 31 : 0;
  function frame() {
    requestAnimationFrame(frame);
    var now = performance.now();
    if (now - last < minFrame) return;
    var dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000)); last = now;
    var w = Math.round(window.innerWidth * DPR), h = Math.round(window.innerHeight * DPR);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    var P = window.__khin2d;
    if (!P || !M) return;
    P.update(dt, now / 1000);
    // framing: zoom 1 = whole body fits the height; studio zoom / x / y in clip space
    var v = (window.__khinView && window.__khinView.get()) || {};
    var z = Number(v.zoom) || 1, tx = Number(v.x) || 0, ty = Number(v.y) || 0;
    var fitH = 2 / (M.H * 1.04), sy = fitH * z, sx = sy * (h / w);
    var cx = M.W / 2, cy = M.H / 2;
    gl.uniform4f(uM, sx, sy, -cx * sx + tx, cy * sy + ty);
    P.draw(now / 1000);
    // one-time diagnostics (shows up in the Android log as KhinAvatar)
    if (!frame.diag && now > 4000) {
      frame.diag = true;
      var withTex = Object.keys(L).filter(function (k) { return L[k].tex; }).length;
      console.log('[khin-2d] diag ' + JSON.stringify({ css: [window.innerWidth, window.innerHeight], canvas: [w, h], dpr: DPR,
        webgl2: GL2, layers: Object.keys(L).length, withTex: withTex, faces: Object.keys(FACES).length,
        zoom: z, x: tx, y: ty, glError: gl.getError(), lost: gl.isContextLost() }));
      // how much of the canvas actually got painted
      var px = new Uint8Array(4 * 16 * 16), painted = 0;
      for (var gy = 0; gy < 16; gy++) for (var gx = 0; gx < 16; gx++) {
        gl.readPixels(Math.floor((gx + 0.5) * w / 16), Math.floor((gy + 0.5) * h / 16), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
        if (px[3] > 10) painted++;
      }
      var cs = getComputedStyle(canvas), r = canvas.getBoundingClientRect();
      console.log('[khin-2d] diag2 ' + JSON.stringify({ painted: painted + '/256', canvasCss: [cs.display, cs.visibility, cs.opacity, cs.zIndex],
        rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
        bodyBg: getComputedStyle(document.body).backgroundColor, inBody: canvas.parentNode === document.body }));
    }
  }
  requestAnimationFrame(frame);
})();
