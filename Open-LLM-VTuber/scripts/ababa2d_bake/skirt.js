// A two-layer skirt for ababa in the style of her cape ("tail dress"): crimson outer layer,
// black inner layer peeking out below, both textured with the cape's own fabric texture.
// The cape texture is a circle-skirt layout: two fan-shaped islands (crimson outside, black
// inside) with radial folds, so the skirt maps straight onto them (angle -> fan angle,
// height -> radius).
// Model units = cm, the model faces +Z, the floor is y = 0.
// Used by the 2D bake (_bake.html) and the 3D renderer (live_3d.js).
//   makeSkirt(THREE, { tex })   tex = THREE.Texture of "tail dress_BaseColor.png" (sRGB)

// fan islands in the 512x512 preview of the texture: centre, angle range (deg, image y down), radius range
const OUTER = { cx: 300, cy: 232, a0: -102, a1: -6, r0: 46, r1: 192 };   // crimson (measured: fabric between -104..0 deg, r 45..200)
const INNER = { cx: 236, cy: 452, a0: -122, a1: -90, r0: 30, r1: 228 };  // black (measured: -124..-88 deg, r 25..235)

function uvOf(f, th, t) {
  // ping-pong the angle around the skirt over the fan (no seam), radius grows to the hem
  const k = (th / (Math.PI * 2)) * 2, pp = k <= 1 ? k : 2 - k;
  const a = (f.a0 + (f.a1 - f.a0) * pp) * Math.PI / 180, r = f.r0 + (f.r1 - f.r0) * t;
  const px = f.cx + Math.cos(a) * r, py = f.cy + Math.sin(a) * r;
  return [px / 512, 1 - py / 512];
}

function layer(THREE, o) {
  const { yTop, yBot, rTop, rBot, zc, squash, folds, waves, fan, tex, ruffle, side, darken } = o;
  const ns = 192, nh = 18;
  const pos = [], uv = [], col = [], idx = [];
  for (let i = 0; i <= nh; i++) {
    const t = i / nh;
    for (let j = 0; j <= ns; j++) {
      const th = (j / ns) * Math.PI * 2;
      // small pleats + big soft waves toward the hem, like the cape
      const pleat = Math.sin(folds * th) * (0.3 + 1.2 * t);
      const wave = Math.sin(waves * th + 0.7) * ruffle * t * t;
      const r = rTop + (rBot - rTop) * Math.pow(t, 0.8) + pleat + wave;
      let y = yTop + (yBot - yTop) * t;
      if (i === nh) y += 1.6 * Math.sin(waves * th + 0.7) - 0.8 * Math.abs(Math.sin(folds * th));   // wavy hem
      pos.push(Math.sin(th) * r, y, zc + Math.cos(th) * r * squash);
      const u = uvOf(fan, th, t);
      uv.push(u[0], u[1]);
      // keep the fold shading of the fabric, a little darker in the creases
      const sh = (0.86 + 0.14 * Math.sin(folds * th)) * (darken || 1);
      col.push(sh, sh, sh);
    }
  }
  for (let i = 0; i < nh; i++) for (let j = 0; j < ns; j++) {
    const a = i * (ns + 1) + j, b = a + 1, c = a + ns + 1, d = c + 1;
    idx.push(a, c, b, b, c, d);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  g.setIndex(idx);
  const mat = new THREE.MeshBasicMaterial({ map: tex || null, color: tex ? 0xffffff : 0x9b1238, vertexColors: true, side: side || THREE.FrontSide });
  const mesh = new THREE.Mesh(g, mat);
  // inside of the layer: the black fabric
  const inside = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: tex || null, color: tex ? 0x8a8090 : 0x1a0f18, vertexColors: true, side: THREE.BackSide }));
  if (tex) {
    const g2 = g.clone(), u2 = g2.attributes.uv;
    for (let i = 0; i <= nh; i++) for (let j = 0; j <= ns; j++) {
      const k = i * (ns + 1) + j, q = uvOf(INNER, (j / ns) * Math.PI * 2, i / nh);
      u2.setXY(k, q[0], q[1]);
    }
    inside.geometry = g2;
  }
  // outline shell
  const og = g.clone(), p = og.attributes.position;
  for (let k = 0; k < p.count; k++) {
    const x = p.getX(k), z = p.getZ(k) - zc, l = Math.hypot(x, z) || 1;
    p.setXYZ(k, x + (x / l) * 0.35, p.getY(k) - (Math.floor(k / (ns + 1)) === nh ? 0.25 : 0), zc + z + (z / l) * 0.35);
  }
  const outline = new THREE.Mesh(og, new THREE.MeshBasicMaterial({ color: 0x14080f, side: THREE.BackSide }));
  outline.renderOrder = -1;
  return [outline, inside, mesh];
}

export function makeSkirt(THREE, opts = {}) {
  const tex = opts.tex || null;
  const yTop = opts.yTop ?? 114, rTop = opts.rTop ?? 12.5, zc = opts.z ?? -2.5, squash = opts.squash ?? 0.8;
  const group = new THREE.Group();
  group.name = 'skirt';
  // black under-layer: longer, ruffled hem peeking out
  // (smaller radius than the crimson layer so it only shows below its hem)
  group.add(...layer(THREE, { yTop: yTop - 1.5, yBot: (opts.yBot ?? 84) - 4.5, rTop: rTop - 1.2, rBot: (opts.rBot ?? 25) - 3.2,
    zc, squash, folds: 22, waves: 7, ruffle: 1.4, fan: INNER, tex, darken: 0.95 }));
  // crimson over-layer, like the cape
  group.add(...layer(THREE, { yTop, yBot: opts.yBot ?? 84, rTop, rBot: opts.rBot ?? 25,
    zc: zc + 0.3, squash, folds: 16, waves: 5, ruffle: 2.2, fan: OUTER, tex }));
  // waistband (dark, like the corset trim)
  const band = new THREE.Mesh(new THREE.CylinderGeometry(rTop + 0.5, rTop + 0.7, 2.4, 64, 1, true),
    new THREE.MeshBasicMaterial({ color: 0x120a10, side: THREE.DoubleSide }));
  band.scale.set(1, 1, squash); band.position.set(0, yTop - 0.7, zc + 0.3);
  group.add(band);
  group.traverse((o) => { o.frustumCulled = false; });
  return group;
}
if (typeof window !== 'undefined') window.__makeSkirt = makeSkirt;
