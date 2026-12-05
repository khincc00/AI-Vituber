// Khin "code rig": arms and legs for Live2D models whose rig has no arm/leg parameters
// (BatGirl: single art meshes armright / armleft / legright / legleft).
//
// Each frame, after the Cubism core has computed the meshes and right before drawing,
// the arm vertices are bent around a shoulder and an elbow joint (soft skin weights, so the
// shoulder stays attached and nothing tears) and the legs around the hip. Arms and legs are
// drawn behind the torso, so the joints are hidden.
//
// Physics (so it moves like a real body, not like a puppet):
// - Every joint is a damped spring (mass + muscle + damping): it accelerates toward the
//   pose, overshoots a little and settles, instead of snapping.
// - Arms are pendulums hanging from the shoulder: when the body sways, tilts or bounces,
//   the shoulder's acceleration and gravity swing the arm (inertia, lag, hang to vertical).
// - The forearm lags behind the upper arm (follow-through).
// - Legs stay vertical under the hips (feet stay down) whatever the upper body does.
// - Jumps follow a ballistic parabola (constant gravity), with squash on landing and
//   stretch on take-off; the landing impact also nods the head (drives hair physics).
//
// Shared by the desktop /live page (Cubism framework) and the Android app (pixi-live2d):
//   var rig = KhinRig.create(csmModel)      // Live2DCubismCore.Model (has .drawables)
//   rig.apply()                             // right before the model is drawn
//   rig.trigger('Exp_Mad' | 'Dance' | ...)  // a motion group just started
//   rig.speaking = true / false
//   rig.params                              // {ParamAngleY: v, ...} add these before physics
(function () {
  'use strict';

  var ARMS = { armright: 1, armleft: -1 };   // +1: "outward" is counter-clockwise (screen right)
  var LEGS = { legright: 1, legleft: -1 };
  var DEG = 180 / Math.PI;

  // Joint dynamics: natural frequency (rad/s) and damping ratio (<1 = a little overshoot).
  var SHOULDER = { w: 9, z: 0.55 };
  var ELBOW = { w: 11, z: 0.5 };
  var LEG = { w: 12, z: 0.8 };
  var KNEE = { w: 13, z: 0.65 };     // knee lift (foot rises), a little springy
  var CROUCH = { w: 10, z: 0.45 };   // both knees, feet planted: bounces back after a landing
  var DROP = 0.14;                   // how far the hips go down at full crouch (model units)
  // Real gravity. BatGirl is ~2.8 model units tall; taking her as ~1.6 m, 1 unit = 0.57 m,
  // so g = 9.8 m/s^2 = 17 units/s^2. A 17 cm hop (0.3 units) then lasts 0.37 s in the air,
  // like a real person.
  var GRAVITY = 17;
  var PREP = 0.16;                   // crouch before take-off (anticipation), seconds
  // Standing body = inverted pendulum on the ankles: when the upper body sways, the whole
  // body (hips too) leans from the feet, it is not pinned at the waist.
  var LEAN = { w: 6, z: 0.6 };
  var LEAN_PER_BODY_DEG = 0.25;      // ankle lean (deg) per degree of Live2D ParamBodyAngleZ
  var HIP_PER_SWAY_DEG = 0.007;      // hips slide (units) with the sway, so it is not one stiff sheet
  // Overlapping action: hips lead, the chest follows (Live2D body params), the head comes last
  // and keeps itself level (balance reflex) -> no "paper puppet" tilting as one piece.
  var HEAD = { w: 5, z: 0.75 };
  var TWIST = { w: 7, z: 0.6 };
  var HEAD_LEVEL = 0.65;             // 1 = head stays perfectly upright when the body leans
  // Measured on BatGirl: +1 ParamAngleZ turns the head 0.68 deg clockwise, +1 ParamBodyAngleZ
  // tilts the head 0.7 deg counter-clockwise.
  var HEAD_DEG_PER_ANGLEZ = 0.68, HEAD_DEG_PER_BODYZ = 0.7;
  var HIP_PER_TURN_DEG = 0.004;      // hips slide (units) per degree of ParamBodyAngleX
  var ARM_LEN = 0.8;          // model units, shoulder to hand
  var HANG = 0.55;            // how much a relaxed arm hangs back to vertical when the body tilts

  function smooth(a, b, x) {
    var t = Math.max(0, Math.min(1, (x - a) / (b - a)));
    return t * t * (3 - 2 * t);
  }
  function ease(t, len, fin, fout) {
    if (t < 0 || t > len) return 0;
    return Math.min(1, t / fin, (len - t) / fout);
  }
  var S = Math.sin, abs = Math.abs;

  // Poses: f(t) -> target angles in degrees.
  //   rs/ls shoulder (outward +), re/le elbow (outward/up +, inward -), leg: hip sway.
  //   kr/kl: knee lift 0..1 (that foot leaves the ground), crouch: 0..1 both knees bent.
  //   shift: hips sideways (model units, feet stay planted). lean: whole body from the ankles (deg).
  //   hop: jump height in model units (ballistic, real gravity), rest: time on the ground.
  var POSES = {
    // steps: one foot lifts while the other knee bounces, in time with the arm swing
    // Dance: the hips drive it (side step + twist), elbows stay bent and swing mostly from the
    // body's motion (inertia), the head keeps looking at the viewer.
    Dance:  { len: 4.0, f: function (t) { var s = S(t * 7), h = S(t * 3.5), c = S(t * 3.5 + 1.2); return { rs: 11 + 7 * s, ls: 11 - 7 * s, re: 24 + 12 * c, le: 24 - 12 * c, leg: 1.5 * s, kr: 0.45 * Math.max(0, s), kl: 0.45 * Math.max(0, -s), crouch: 0.15 + 0.35 * abs(s), shift: 0.08 * h, lean: -1.5 * h, twist: 8 * c }; } },
    Jump:   { len: 2.2, hop: 0.3, rest: 0.12, f: function () { return { rs: 30, ls: 30, re: 110, le: 110, leg: 0 }; } },   // cheering, fists up
    Sing:   { len: 5.0, f: function (t) { return { rs: 18 + 4 * S(t * 2), re: 95 + 10 * S(t * 2), ls: 10 + 6 * S(t * 2 + 1), le: 20 + 10 * S(t * 2 + 1), leg: 1.5 * S(t * 2), kr: 0.15 * Math.max(0, S(t * 2)), kl: 0.15 * Math.max(0, -S(t * 2)), crouch: 0.08 + 0.06 * abs(S(t * 4)) }; } },
    Wave:   { len: 3.0, f: function (t) { return { rs: 38, re: 115 + 22 * S(t * 11), ls: 5, le: 6, leg: 0 }; } },
    Magic:  { len: 2.5, f: function (t) { var w = S(t * 14) * 4; return { rs: 42 + w, ls: 42 - w, re: 60, le: 60, leg: 0 }; } },
    Exp_Smile:     { len: 2.5, hop: 0.06, rest: 0.1, f: function () { return { rs: 18, ls: 18, re: 35, le: 35, leg: 0 }; } },
    Exp_Smirk:     { len: 3.0, f: function () { return { rs: 26, re: -50, ls: 26, le: -50, leg: 2, kl: 0.25 }; } },   // hands on hips, weight on one leg
    Exp_Question:  { len: 3.0, f: function (t) { return { rs: 10, re: 35 + 5 * S(t * 3), ls: 4, le: 8, leg: 0 }; } },
    Exp_Confused:  { len: 2.5, f: function () { return { rs: 22, re: 55, ls: 22, le: 55, leg: 0 }; } },         // shrug
    Exp_Depressed: { len: 3.5, f: function () { return { rs: -2, re: -4, ls: -2, le: -4, leg: 0, crouch: 0.12 }; } },  // slump
    Exp_Pout:      { len: 2.5, f: function () { return { rs: 0, re: -12, ls: 0, le: -12, leg: -1.5 }; } },
    Exp_Shy:       { len: 2.5, f: function (t) { return { rs: -1, re: -10, ls: -1, le: -10, leg: -1.5, kr: 0.3 + 0.08 * S(t * 4), crouch: 0.05 }; } },  // knee turned in, fidgeting
    Exp_Shocked:   { len: 2.0, f: function (t) { return { rs: t < 0.5 ? 34 : 18, ls: t < 0.5 ? 34 : 18, re: t < 0.5 ? 55 : 30, le: t < 0.5 ? 55 : 30, leg: 0, crouch: t < 0.5 ? 0.3 : 0.1 }; } },  // flinch
    Exp_Mad:       { len: 2.5, f: function (t) { return { rs: 26, re: -50, ls: 26, le: -50, leg: 0, kr: t > 0.6 && t < 1.6 ? 0.35 * abs(S(t * 9)) : 0 }; } },  // foot stomping
    Exp_Hearteyes: { len: 2.5, f: function (t) { return { rs: 20, re: 70 + 8 * S(t * 5), ls: 20, le: 70 - 8 * S(t * 5), leg: 0 }; } },
    Exp_Heartbox:  { len: 2.5, f: function () { return { rs: 30, re: 75, ls: 30, le: 75, leg: 0 }; } },
  };
  // Talking gestures (random while speaking): one or both hands lift a little.
  var GESTURES = [
    function () { return { rs: 14, re: 42, ls: 4, le: 6 }; },
    function () { return { rs: 4, re: 6, ls: 14, le: 42 }; },
    function () { return { rs: 16, re: 35, ls: 16, le: 35 }; },
    function () { return { rs: 10, re: 60, ls: 6, le: 12 }; },
  ];

  // Standing: weight slowly shifts from one leg to the other (the free knee relaxes).
  function relaxed(t) {
    var w = S(t * 0.75);
    return { rs: 3, ls: 3, re: 6, le: 6, leg: 1.2 * w, kr: 0.12 * Math.max(0, w), kl: 0.12 * Math.max(0, -w), crouch: 0, shift: 0.015 * w };
  }

  function prepare(d, i) {
    var v = d.vertexPositions[i], n = v.length / 2, top = -1e9, bot = 1e9, k;
    for (k = 0; k < n; k++) { top = Math.max(top, v[2 * k + 1]); bot = Math.min(bot, v[2 * k + 1]); }
    var s = new Float32Array(n), upper = [], elbow = [], lower = [];
    for (k = 0; k < n; k++) {
      s[k] = (top - v[2 * k + 1]) / (top - bot);
      if (s[k] < 0.1) upper.push(k);
      if (s[k] > 0.44 && s[k] < 0.56) elbow.push(k);
      if (s[k] > 0.9) lower.push(k);
    }
    var info = { s: s, upper: upper, elbow: elbow, lower: lower, len: top - bot };
    info.rest = axisAngle(v, info);
    return info;
  }
  function mean(v, list) {
    var x = 0, y = 0;
    for (var j = 0; j < list.length; j++) { x += v[2 * list[j]]; y += v[2 * list[j] + 1]; }
    return [x / list.length, y / list.length];
  }
  function axisAngle(v, info) {   // CCW angle of the top->bottom axis, 0 = hanging straight down
    var a = mean(v, info.upper), b = mean(v, info.lower);
    return Math.atan2(b[0] - a[0], -(b[1] - a[1]));
  }

  function spring(j, target, cfg, extra, dt) {
    var acc = cfg.w * cfg.w * (target - j.a) - 2 * cfg.z * cfg.w * j.v + (extra || 0);
    j.v += acc * dt;
    j.a += j.v * dt;
    return acc;
  }

  function create(csm) {
    var d = csm && csm.drawables;
    if (!d) return null;
    var ids = Array.prototype.slice.call(d.ids), arms = {}, legs = {}, found = 0, name;
    for (name in ARMS) if (ids.indexOf(name) >= 0) { arms[name] = { idx: ids.indexOf(name), sh: { a: 3, v: 0 }, el: { a: 6, v: 0 }, px: null, vx: 0, vy: 0, tilt: 0, tiltV: 0 }; found++; }
    for (name in LEGS) if (ids.indexOf(name) >= 0) { legs[name] = { idx: ids.indexOf(name), j: { a: 0, v: 0 }, kn: { a: 0, v: 0 } }; }
    var crouch = { a: 0, v: 0 };
    if (!found) return null;

    var rig = { speaking: false, params: {} };
    var ready = false, last = 0, active = null, activeAt = 0, gesture = null, gestureAt = 0, nextGesture = 0;
    var hopY = 0, hopV = 0, impact = 0, feetY = null, feetX = 0, ground = 0, shift = { a: 0, v: 0 }, lean = { a: 0, v: 0 };
    var head = { a: 0, v: 0 }, twist = { a: 0, v: 0 };
    var pids = csm.parameters ? Array.prototype.slice.call(csm.parameters.ids) : [];
    var pBodyZ = pids.indexOf('ParamBodyAngleZ'), pBodyX = pids.indexOf('ParamBodyAngleX');
    function param(i) { return i >= 0 ? csm.parameters.values[i] : 0; }

    // The core only rewrites a mesh when its parameters changed. Keep the core's own
    // output (base) and what we wrote; if the array still holds what we wrote, the core
    // skipped it this frame, so start again from the base instead of bending twice.
    var base = {}, wrote = {}, touched = {}, frame = 0;
    function fresh(i) {
      touched[i] = frame;
      var v = d.vertexPositions[i], b = base[i], o = wrote[i];
      if (!b || !same(v, o)) { base[i] = b = new Float32Array(v); }
      else v.set(b);
      return v;
    }
    function done(i) {
      if (touched[i] !== frame) { delete wrote[i]; delete base[i]; return; }  // not ours any more
      var v = d.vertexPositions[i];
      if (!wrote[i]) wrote[i] = new Float32Array(v.length);
      wrote[i].set(v);
    }
    function same(v, o) {
      if (!o || o.length !== v.length) return false;
      for (var k = 0; k < v.length; k++) if (v[k] !== o[k]) return false;
      return true;
    }
    var touchedAll = false;

    function rotate(x, y, c, s, px, py) {
      var dx = x - px, dy = y - py;
      return [px + dx * c - dy * s, py + dx * s + dy * c];
    }

    function bendArm(v, info, dir, sh, el) {
      var n = info.s.length, sp = mean(v, info.upper), ep = info.elbow.length ? mean(v, info.elbow) : sp;
      var a1 = dir * sh / DEG, a2 = dir * el / DEG;
      for (var k = 0; k < n; k++) {
        var x = v[2 * k], y = v[2 * k + 1], s = info.s[k], w, r;
        w = smooth(0.4, 0.62, s);                         // elbow (child) first
        if (w > 0 && a2) { r = rotate(x, y, Math.cos(a2 * w), Math.sin(a2 * w), ep[0], ep[1]); x = r[0]; y = r[1]; }
        w = smooth(0, 0.22, s);                           // then shoulder
        if (w > 0 && a1) { r = rotate(x, y, Math.cos(a1 * w), Math.sin(a1 * w), sp[0], sp[1]); x = r[0]; y = r[1]; }
        v[2 * k] = x; v[2 * k + 1] = y;
      }
    }
    // Leg seen from the front: a bent knee shows as a shorter leg with the knee pushed out.
    // lift: hip fixed, the foot comes up.  cr: foot fixed, the hip goes down.
    function bendLeg(v, info, dir, ang, lift, cr) {
      var n = info.s.length, hp = mean(v, info.upper), a = ang / DEG, L = info.len;
      for (var k = 0; k < n; k++) {
        var s = info.s[k], x = v[2 * k], y = v[2 * k + 1];
        var knee = Math.exp(-Math.pow((s - 0.5) / 0.18, 2));
        if (lift) { y += lift * 0.2 * L * smooth(0.3, 0.95, s); x += dir * lift * 0.035 * L * knee; }
        if (cr) { y -= cr * DROP * (1 - smooth(0.05, 0.95, s)); x += dir * cr * 0.03 * L * knee; }
        var w = smooth(0, 0.35, s);
        if (w > 0 && a) { var r = rotate(x, y, Math.cos(a * w), Math.sin(a * w), hp[0], hp[1] - (cr || 0) * DROP); x = r[0]; y = r[1]; }
        v[2 * k] = x; v[2 * k + 1] = y;
      }
    }

    rig.trigger = function (group) {
      if (POSES[group]) { active = POSES[group]; activeAt = performance.now() / 1000; }
    };

    rig.apply = function () {
      try {
        frame++;
        var now = performance.now() / 1000;
        var dt = last ? Math.min(0.05, Math.max(0.001, now - last)) : 1 / 60;
        last = now;
        if (!ready) {   // skin weights and rest angles from the first frame
          for (name in arms) arms[name].info = prepare(d, arms[name].idx);
          for (name in legs) legs[name].info = prepare(d, legs[name].idx);
          // feet = lowest points of the legs (pivot for leaning / squash)
          var fy = 1e9, fx = 0, fn = 0, lv, k2;
          for (name in legs) { lv = d.vertexPositions[legs[name].idx]; for (k2 = 1; k2 < lv.length; k2 += 2) fy = Math.min(fy, lv[k2]); }
          for (name in legs) { lv = d.vertexPositions[legs[name].idx]; for (k2 = 1; k2 < lv.length; k2 += 2) if (lv[k2] < fy + 0.08) { fx += lv[k2 - 1]; fn++; } }
          feetY = fy < 1e9 ? fy : -1; feetX = fn ? fx / fn : 0;
          ready = true;
        }

        // ---- target pose: relaxed < talking gesture < emotion / action
        var p = relaxed(now), q, w, hop = 0, rest = 0.15;
        if (rig.speaking && !gesture && now > nextGesture) {
          gesture = GESTURES[Math.floor(Math.random() * GESTURES.length)]; gestureAt = now;
        }
        if (gesture) {
          if (now - gestureAt > 1.8) { gesture = null; nextGesture = now + 0.6 + Math.random() * 2; }
          else mix(p, gesture(), ease(now - gestureAt, 1.8, 0.25, 0.4));
        }
        if (active) {
          var age = now - activeAt;
          if (age > active.len) active = null;
          else {
            w = ease(age, active.len, 0.25, 0.4);
            mix(p, active.f(age), w);
            if (active.hop && age < active.len - 0.5) { hop = active.hop; rest = active.rest; }
          }
        }

        // ---- jumps: on the ground crouch (anticipation), push off with v0 = sqrt(2 g h),
        // fly a parabola under real gravity, land: knees absorb the impact and spring back.
        var airborne = hopY > 0 || hopV > 0;
        if (airborne) {
          hopV -= GRAVITY * dt;
          hopY += hopV * dt;
          if (hopY <= 0) {
            impact = Math.min(1, abs(hopV) / Math.sqrt(2 * GRAVITY * 0.3));
            hopY = 0; hopV = 0; ground = 0; airborne = false;
            crouch.v += 4 * impact;
          }
        } else {
          ground += dt;
          if (hop > 0) {
            if (ground > rest) p.crouch = Math.max(p.crouch || 0, 0.45 * Math.min(1, (ground - rest) / PREP));
            if (ground > rest + PREP) { hopV = Math.sqrt(2 * GRAVITY * hop); hopY = 1e-4; airborne = true; }
          }
        }
        impact *= Math.exp(-dt * 7);
        // landing impact nods the head and dips the body (before physics -> hair reacts too)
        // (head / twist values are filled in below, after the lean is known)

        // ---- arms: damped springs driven by pose + inertia + gravity
        var v, a;
        for (name in arms) {
          a = arms[name];
          var dir = ARMS[name], right = dir > 0;
          v = fresh(a.idx);
          var sp = mean(v, a.info.upper);
          // body tilt seen by this arm (CCW, radians) and its angular velocity
          var tilt = axisAngle(v, a.info) - a.info.rest;
          var tiltV = (tilt - a.tilt) / dt; a.tilt = tilt;
          var tiltAcc = (tiltV - a.tiltV) / dt; a.tiltV += (tiltV - a.tiltV) * 0.5;
          // shoulder linear acceleration (model units / s^2), low-passed
          if (a.px) {
            var vx = (sp[0] - a.px[0]) / dt, vy = (sp[1] - a.px[1]) / dt + hopV;
            a.ax = ((vx - a.vx) / dt) * 0.3 + (a.ax || 0) * 0.7;
            a.ay = ((vy - a.vy) / dt) * 0.3 + (a.ay || 0) * 0.7;
            a.vx = vx; a.vy = vy;
          }
          a.px = sp;
          var worldDeg = tilt * DEG + dir * a.sh.a;               // arm angle from vertical
          var worldRad = worldDeg / DEG;
          // pendulum forcing (deg/s^2): shoulder sideways accel, vertical accel (jumps),
          // body angular accel; relaxed arms hang back toward vertical.
          var inert = -dir * ((a.ax || 0) * Math.cos(worldRad) + (a.ay || 0) * Math.sin(worldRad)) / ARM_LEN * DEG * 0.6
                      - dir * tiltAcc * DEG * 0.35;
          var target = (right ? p.rs : p.ls) - dir * tilt * DEG * HANG;
          var shAcc = spring(a.sh, target, SHOULDER, inert, dt);
          // forearm: follow-through (lags the upper arm), plus the same inertia, a bit stronger
          spring(a.el, right ? p.re : p.le, ELBOW, -shAcc * 0.35 + inert * 0.5, dt);
          a.sh.a = Math.max(-25, Math.min(80, a.sh.a));
          a.el.a = Math.max(-80, Math.min(150, a.el.a));
          bendArm(v, a.info, dir, a.sh.a, a.el.a);
          if (rig.debug) rig.debug.push([name, +a.sh.a.toFixed(1), +a.el.a.toFixed(1), +(tilt * DEG).toFixed(1), +(a.ax || 0).toFixed(2), +(a.ay || 0).toFixed(2), +hopY.toFixed(3), +inert.toFixed(0)]);
        }

        // ---- legs: stand straight under the hips (feet stay down), hip sway, knees
        var air = airborne ? 0.3 : 0;                             // tuck the feet a little in the air
        spring(crouch, airborne ? 0 : (p.crouch || 0), CROUCH, 0, dt);
        // hips follow the upper body's turn; the whole body leans from the ankles with it
        var bodyZ = param(pBodyZ), bodyX = param(pBodyX) - twist.a;   // without our own twist
        spring(shift, (p.shift || 0) + HIP_PER_TURN_DEG * bodyX + HIP_PER_SWAY_DEG * bodyZ, LEG, 0, dt);
        spring(lean, (p.lean || 0) - LEAN_PER_BODY_DEG * bodyZ, LEAN, 0, dt);
        spring(twist, p.twist || 0, TWIST, 0, dt);
        // head comes last and levels itself against the lean (ParamAngleZ ~ degrees)
        spring(head, HEAD_LEVEL * (lean.a + HEAD_DEG_PER_BODYZ * bodyZ) / HEAD_DEG_PER_ANGLEZ, HEAD, 0, dt);
        rig.params = {
          ParamAngleY: -9 * impact,
          ParamBodyAngleY: -5 * impact,
          ParamAngleZ: head.a,
          ParamBodyAngleX: twist.a,
          ParamAngleX: -0.5 * twist.a,          // keeps looking at the viewer while the body turns
        };
        rig.state = { lean: lean.a, head: head.a, shift: shift.a, twist: twist.a };
        crouch.a = Math.max(-0.1, Math.min(1, crouch.a));
        for (name in legs) {
          a = legs[name];
          v = fresh(a.idx);
          var legTilt = (axisAngle(v, a.info) - a.info.rest) * DEG;
          spring(a.j, (p.leg || 0) - legTilt, LEG, 0, dt);
          spring(a.kn, Math.max(air, LEGS[name] > 0 ? (p.kr || 0) : (p.kl || 0)), KNEE, 0, dt);
          a.kn.a = Math.max(0, Math.min(1, a.kn.a));
          bendLeg(v, a.info, LEGS[name], a.j.a, a.kn.a, Math.max(0, crouch.a));
          if (shift.a) for (var sk = 0; sk < a.info.s.length; sk++) v[2 * sk] += shift.a * (1 - smooth(0.05, 1, a.info.s[sk]));  // hips move, feet stay
        }
        // the whole upper body follows the hips down
        var drop = Math.max(0, crouch.a) * DROP;

        // ---- whole body: hop height + squash on landing / stretch while rising
        var body = hopY > 0 || impact > 0.01 || drop > 0.0005 || abs(shift.a) > 0.0005 || abs(lean.a) > 0.02;
        if (body || touchedAll) {
          for (var fi = 0; fi < d.count; fi++) if (!isLimb(fi)) fresh(fi);
          touchedAll = body;
        }
        if (body) {
          // slight stretch while moving fast in the air, slight squash on impact (volume kept)
          var stretch = hopY > 0 ? Math.min(0.012, abs(hopV) * 0.004) : 0;
          var sy = 1 + stretch - 0.015 * impact, sx = 1 / Math.sqrt(sy);
          var la = lean.a / DEG, lc = Math.cos(la), ls = Math.sin(la);
          for (var i = 0; i < d.count; i++) {
            var vp = d.vertexPositions[i], dd = isLeg(i) ? 0 : drop, dx = isLeg(i) ? 0 : shift.a;
            for (var m = 0; m < vp.length; m += 2) {
              var X = feetX + (vp[m] + dx - feetX) * sx, Y = feetY + (vp[m + 1] - dd - feetY) * sy;
              // lean around the feet, then lift off for a jump
              var rx = X - feetX, ry = Y - feetY;
              vp[m] = feetX + rx * lc - ry * ls;
              vp[m + 1] = feetY + rx * ls + ry * lc + hopY;
            }
          }
        }
        for (var di = 0; di < d.count; di++) if (wrote[di] || base[di]) done(di);
      } catch (e) { /* never break drawing */ }
    };

    var limb = {};
    for (name in arms) limb[arms[name].idx] = true;
    for (name in legs) limb[legs[name].idx] = true;
    function isLimb(i) { return !!limb[i]; }
    var legIdx = {};
    for (name in legs) legIdx[legs[name].idx] = true;
    function isLeg(i) { return !!legIdx[i]; }

    function mix(p, q, w) {
      for (var k in q) p[k] = (p[k] || 0) * (1 - w) + q[k] * w;
    }
    return rig;
  }

  window.KhinRig = { create: create };
})();
