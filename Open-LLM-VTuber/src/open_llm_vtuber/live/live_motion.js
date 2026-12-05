// Injected into the /live avatar page (same movement as the Khin Android app).
// - Idle sway and head movement, stronger while the voice plays; nodding while talking.
// - When the server sets an expression (from the AI's [emotion] tag), play a matching
//   motion; happy / laughing expressions also start a short dance.
// - Random gestures now and then so the avatar never stands still.
(function () {
  'use strict';
  var speaking = false, energy = 0.15, danceUntil = 0, lastExpr = -1, patched = null;
  // Expression names that also start a short dance.
  // Mao: exp_04 sparkly happy, exp_02 smiling eyes. BatGirl: Smile / Hearteyes / Heartbox.
  var HAPPY = { exp_04: true, exp_02: true, Smile: true, Hearteyes: true, Heartbox: true };

  // Voice playback = speaking. The frontend plays each sentence with new Audio().
  var origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    var el = this;
    if (!el.__khinHooked) {
      el.__khinHooked = true;
      ['ended', 'pause', 'error'].forEach(function (ev) {
        el.addEventListener(ev, function () { speaking = false; });
      });
    }
    speaking = true;
    return origPlay.apply(this, arguments);
  };

  function adapter() { try { return window.getLAppAdapter && window.getLAppAdapter(); } catch (e) { return null; } }

  function gestureGroup(model) {
    var setting = model._modelSetting, best = null;
    for (var i = 0; i < setting.getMotionGroupCount(); i++) {
      var name = setting.getMotionGroupName(i);
      if (name.toLowerCase() !== 'idle' && setting.getMotionCount(name) > 0) { best = name; break; }
    }
    return best;
  }

  function playGesture(model, priority, big) {
    var group = gestureGroup(model);
    if (group === null) return;
    var n = model._modelSetting.getMotionCount(group);
    // Mao: the last 3 motions of the "" group are the big "special" ones.
    var idx = big && n > 3 ? n - 3 + Math.floor(Math.random() * 3) : Math.floor(Math.random() * Math.min(n, 3));
    try { model.startMotion(group, idx, priority); } catch (e) {}
  }

  function patch(model) {
    var a = adapter(), ids = a.getIdManager(), core = model._model;
    var cache = {};
    function id(name) { return cache[name] || (cache[name] = ids.getId(name)); }
    function add(name, v) { try { core.addParameterValueById(id(name), v); } catch (e) {} }

    function procedural() {
      var t = performance.now() / 1000, now = performance.now();
      var dancing = now < danceUntil;
      var target = speaking ? (dancing ? 1 : 0.65) : 0.15;
      energy += (target - energy) * 0.05;
      var e = energy;
      // Organic sway: several slow waves with unrelated periods (never repeats exactly,
      // unlike one clean sine). With the code rig the body's big moves come from the rig.
      function wave(a, b, c, ph) { return (Math.sin(t * a + ph) + 0.6 * Math.sin(t * b + ph * 2.1) + 0.35 * Math.sin(t * c + ph * 0.7)) / 1.95; }
      var big = rig ? 0.6 : 1;
      add('ParamBodyAngleX', wave(1.1, 0.53, 2.3, 0) * (3 + 6 * e) * big + (dancing && !rig ? Math.sin(t * 7) * 6 : 0));
      add('ParamBodyAngleZ', wave(0.8, 0.37, 1.9, 1) * (2 + 5 * e) * big + (dancing && !rig ? Math.sin(t * 3.5) * 8 : 0));
      add('ParamBodyAngleY', dancing && !rig ? Math.abs(Math.sin(t * 7)) * 6 : 0);
      add('ParamAngleX', wave(0.6, 0.29, 1.4, 2) * (4 + 9 * e));
      add('ParamAngleY', speaking ? Math.sin(t * 5.5) * (3 + 3 * Math.abs(wave(0.9, 0.4, 2.0, 3))) : wave(0.5, 0.23, 1.1, 4) * 2);
      add('ParamAngleZ', wave(0.9, 0.41, 2.1, 5) * (2 + 5 * e) * big);
      if (rig && rig.params) for (var pk in rig.params) add(pk, rig.params[pk]);
      if (dancing) {
        add('ParamLeftShoulderUp', Math.max(0, Math.sin(t * 7)) * 0.8);
        add('ParamRightShoulderUp', Math.max(0, -Math.sin(t * 7)) * 0.8);
      }
    }

    // Arms / legs for rigs without arm parameters (see khin_rig.js).
    var rig = window.KhinRig && window.KhinRig.create(core.getModel ? core.getModel() : null);
    if (rig) {
      window.__khinRig = rig;
      var origDraw = model.draw.bind(model);
      model.draw = function (matrix) { rig.speaking = speaking; rig.apply(); return origDraw(matrix); };
      var origStart = model.startMotion.bind(model);
      model.startMotion = function (group) { try { rig.trigger(group); } catch (e) {} return origStart.apply(null, arguments); };
      console.log('[khin-motion] code rig enabled (arms/legs)');
    }

    // Run before physics when possible, so hair and clothes swing with the body.
    if (model._breath && model._breath.updateParameters) {
      var origBreath = model._breath.updateParameters.bind(model._breath);
      model._breath.updateParameters = function (m, dt) { origBreath(m, dt); procedural(); };
    } else {
      var origUpdate = core.update.bind(core);
      core.update = function () { procedural(); origUpdate(); };
    }

    // Expression set by the server -> matching gesture (+ dance when happy).
    var origSetExpression = model.setExpression.bind(model);
    model.setExpression = function (expr) {
      origSetExpression(expr);
      var key = String(expr);
      var idx = /^\d+$/.test(key) ? Number(key) : -1;
      if (idx === -1) {
        for (var i = 0; i < model._modelSetting.getExpressionCount(); i++) {
          if (model._modelSetting.getExpressionName(i) === key) idx = i;
        }
      }
      if (idx !== lastExpr || speaking) {
        lastExpr = idx;
        var name = idx >= 0 ? model._modelSetting.getExpressionName(idx) : key;
        var happy = !!HAPPY[name];
        // Model has a motion made for this emotion ("Exp_<name>")? Play it so the
        // body matches what is being said; otherwise fall back to a gesture.
        var emoGroup = 'Exp_' + name, n = 0;
        try { n = model._modelSetting.getMotionCount(emoGroup); } catch (e) {}
        if (n > 0) {
          try { model.startMotion(emoGroup, Math.floor(Math.random() * n), 3); } catch (e) {}
        } else {
          playGesture(model, 3, happy);
        }
        if (happy) danceUntil = performance.now() + 4000;
      }
    };
    console.log('[khin-motion] movement enabled for model');
  }

  setInterval(function () {
    var a = adapter(), model = a && a.getModel && a.getModel();
    if (model && model._model && model._modelSetting && model !== patched) {
      try { patch(model); patched = model; } catch (e) { console.warn('[khin-motion] patch failed', e); }
    }
    // Random gestures: often while talking, now and then when idle.
    if (patched && Math.random() < (speaking ? 0.3 : 0.1)) playGesture(patched, 2, false);
  }, 1500);
})();
