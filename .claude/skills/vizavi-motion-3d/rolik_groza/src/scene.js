import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

// ---------- базовые параметры ----------
export const FPS = 30, FRAMES = 300, W = 1080, H = 1920;
const settings = {
  exposure: 1, dof: 1, flash: 1, vignette: 1, grain: 1, outline: 1,
  sun: 1, rain: 1, wind: 1, fire: 1, fog: 1,
};
let quality = 4;

// ---------- детерминированный шум ----------
function mulberry(a) { return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const rnd = mulberry(1234567);
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const sstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
const lerp = (a, b, t) => a + (b - a) * t;
function hash1(n) { const s = Math.sin(n * 127.1) * 43758.5453; return s - Math.floor(s); }
function vnoise(x) { const i = Math.floor(x), f = x - i; const u = f * f * (3 - 2 * f); return lerp(hash1(i), hash1(i + 1), u) * 2 - 1; }

// ---------- время мира: замедление на ударе ----------
export const STRIKE = 6.30, SLOW_A = 6.40, SLOW_B = 7.00, SLOW_K = 20;
export function worldT(t) {
  if (t < SLOW_A) return t;
  if (t < SLOW_B) return SLOW_A + (t - SLOW_A) / SLOW_K;
  return SLOW_A + (SLOW_B - SLOW_A) / SLOW_K + (t - SLOW_B);
}

// ---------- рельеф ----------
export const TREE = new THREE.Vector3(1.6, 0, -28);
export function groundH(x, z) {
  const hill = 4.6 * Math.exp(-((x - 2) ** 2 + (z + 30) ** 2) / (2 * 11 ** 2));
  const und = 0.22 * Math.sin(x * 0.17 + 1.3) * Math.cos(z * 0.13) + 0.12 * Math.sin(x * 0.05 - z * 0.07);
  const far = 6 * sstep(-45, -90, z) * (0.6 + 0.4 * Math.sin(x * 0.04));
  return hill + und + far;
}
TREE.y = groundH(TREE.x, TREE.z) - 0.1;

// ---------- герой: путь ----------
const SPEED = 1.15, STOP_A = 5.0, STOP_D = 0.6, HERO_Z0 = 8.0, STRIDE = 0.45;
function heroDist(w) {
  if (w < STOP_A) return SPEED * Math.max(0, w);
  const dt = Math.min(w - STOP_A, STOP_D);
  return SPEED * STOP_A + SPEED * (dt - dt * dt / (2 * STOP_D));
}
export function heroPos(w) {
  const d = heroDist(w);
  const z = HERO_Z0 - d;
  const x = 0.12 * Math.sin(d * 0.6);
  return new THREE.Vector3(x, groundH(x, z), z);
}
// журнал событий для звука (время ролика, секунды)
export function eventLog() {
  const ev = [];
  // шаги: d = STRIDE*k
  const total = heroDist(99);
  for (let k = 1; k * STRIDE < total - 0.05; k++) {
    // найти w, где heroDist(w) = k*STRIDE
    let lo = 0, hi = 6; for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2; if (heroDist(m) < k * STRIDE) lo = m; else hi = m; }
    ev.push({ t: lo, type: 'step', side: k % 2 ? 'L' : 'R', power: 0.5 });
  }
  ev.push({ t: 2.5, type: 'gust', power: 0.7 });
  ev.push({ t: 4.2, type: 'thunder_far', power: 0.4 });
  ev.push({ t: 5.4, type: 'thunder_mid', power: 0.55 });
  ev.push({ t: STRIKE, type: 'strike', power: 1.0 });
  ev.push({ t: 8.05, type: 'branch_fall', power: 0.6 });
  ev.push({ t: 8.6, type: 'thunder_roll', power: 0.8 });
  return ev;
}

// ---------- рендерер ----------
export const canvas = document.createElement('canvas');
canvas.width = W; canvas.height = H;
export const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1);
renderer.setSize(W, H, false);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.outputColorSpace = THREE.LinearSRGBColorSpace;

export const scene = new THREE.Scene();
export const camera = new THREE.PerspectiveCamera(40, W / H, 0.05, 900);
scene.fog = new THREE.FogExp2(0xd9a66a, 0.012);

// ---------- тон-шейдинг ----------
const gradTex = (() => {
  const d = new Uint8Array([70, 120, 175, 215, 245, 255]);
  const t = new THREE.DataTexture(d, d.length, 1, THREE.RedFormat);
  t.minFilter = t.magFilter = THREE.LinearFilter; t.needsUpdate = true; return t;
})();
const rimUniforms = { uRim: { value: new THREE.Color(1, 0.75, 0.45) }, uRimK: { value: 0.6 } };
function toon(color, opts = {}) {
  const m = new THREE.MeshToonMaterial({ color, gradientMap: gradTex, ...opts });
  m.onBeforeCompile = (s) => {
    s.uniforms.uRim = rimUniforms.uRim; s.uniforms.uRimK = rimUniforms.uRimK;
    s.fragmentShader = 'uniform vec3 uRim; uniform float uRimK;\n' + s.fragmentShader.replace(
      '#include <opaque_fragment>',
      `{ float rim = pow(1.0 - clamp(dot(normalize(normal), normalize(vViewPosition)), 0.0, 1.0), 3.0);
         outgoingLight += uRim * smoothstep(0.35, 0.55, rim) * uRimK * diffuseColor.rgb; }
       #include <opaque_fragment>`);
  };
  return m;
}

// контур: обратная оболочка постоянной толщины в пикселях
const outlineUniforms = { uRes: { value: new THREE.Vector2(W, H) }, uK: { value: 1 }, uCol: { value: new THREE.Color(0.02, 0.015, 0.03) } };
function outlineMat(px) {
  return new THREE.ShaderMaterial({
    uniforms: { ...outlineUniforms, uPx: { value: px }, fogColor: { value: new THREE.Color() }, fogDensity: { value: 0 } },
    side: THREE.BackSide, fog: true,
    vertexShader: `uniform vec2 uRes; uniform float uPx, uK; varying float vFogDepth;
      void main(){ vec4 mv = modelViewMatrix*vec4(position,1.0); vec4 c = projectionMatrix*mv;
        vec3 nv = normalize(normalMatrix*normal); vec2 nc = (projectionMatrix*vec4(nv,0.0)).xy;
        float l = length(nc); if (l > 1e-5) nc /= l;
        c.xy += nc * uPx * uK * 2.0 / uRes * c.w; vFogDepth = -mv.z; gl_Position = c; }`,
    fragmentShader: `uniform vec3 uCol; uniform vec3 fogColor; uniform float fogDensity; varying float vFogDepth;
      void main(){ float f = 1.0 - exp(-fogDensity*fogDensity*vFogDepth*vFogDepth); gl_FragColor = vec4(mix(uCol, fogColor, f), 1.0); }`,
  });
}
const OUT = { hero: outlineMat(4.5), tree: outlineMat(3.2), hill: outlineMat(2.5), fx: outlineMat(2.5) };
function withOutline(mesh, mat = OUT.hero) {
  const o = new THREE.Mesh(mesh.geometry, mat); o.userData.isOutline = true; o.castShadow = false; mesh.add(o); return mesh;
}
function part(geo, mat, name, out = OUT.hero) {
  const m = new THREE.Mesh(geo, mat); m.castShadow = true; m.receiveShadow = true;
  if (name) m.userData.vzPart = name;
  if (out) withOutline(m, out);
  return m;
}

// ---------- небо ----------
const skyU = {
  uStorm: { value: 0 }, uFlash: { value: 0 }, uTime: { value: 0 }, uSunDir: { value: new THREE.Vector3() },
  uBolt: { value: new THREE.Vector3(TREE.x, 40, TREE.z) },
};
const sky = new THREE.Mesh(new THREE.SphereGeometry(600, 48, 24), new THREE.ShaderMaterial({
  uniforms: skyU, side: THREE.BackSide, depthWrite: false, fog: false,
  vertexShader: `varying vec3 vDir; void main(){ vDir = normalize(position); vec4 p = projectionMatrix*modelViewMatrix*vec4(position,1.0); gl_Position = p.xyww; }`,
  fragmentShader: `varying vec3 vDir; uniform float uStorm, uFlash, uTime; uniform vec3 uSunDir;
    float h(vec2 p){ return fract(sin(dot(p, vec2(127.1,311.7)))*43758.5453); }
    float n2(vec2 p){ vec2 i=floor(p), f=fract(p); vec2 u=f*f*(3.0-2.0*f);
      return mix(mix(h(i),h(i+vec2(1,0)),u.x), mix(h(i+vec2(0,1)),h(i+vec2(1,1)),u.x), u.y); }
    float fbm(vec2 p){ float s=0.0, a=0.5; for(int i=0;i<5;i++){ s+=a*n2(p); p*=2.03; a*=0.5; } return s; }
    void main(){
      vec3 d = normalize(vDir); float y = d.y;
      // закат
      vec3 warmTop = vec3(0.32,0.42,0.75), warmHor = vec3(1.25,0.62,0.30);
      vec3 stormTop = vec3(0.05,0.06,0.12), stormHor = vec3(0.16,0.17,0.26);
      vec3 top = mix(warmTop, stormTop, uStorm), hor = mix(warmHor, stormHor, uStorm);
      vec3 col = mix(hor, top, pow(clamp(y,0.0,1.0), 0.55));
      float sd = max(dot(d, normalize(uSunDir)), 0.0);
      col += vec3(1.6,0.9,0.45) * (smoothstep(0.9993, 0.9996, sd)*5.0 + pow(sd, 16.0)*0.35) * (1.0 - uStorm);
      // облака: плоскость
      vec2 uv = d.xz / max(y + 0.08, 0.05) * 0.9;
      uv += vec2(0.0, uTime*0.18);
      float n = fbm(uv*0.9 + vec2(3.0, 1.0));
      // покрытие растёт от дерева (впереди, -z) к камере
      float front = smoothstep(0.6, -0.9, d.z);
      float cover = mix(0.78, 0.28, clamp(uStorm*1.25 - (1.0-front)*0.4*(1.0-uStorm), 0.0, 1.0));
      float c = smoothstep(cover-0.02, cover+0.02, n);
      float c2 = smoothstep(cover+0.10, cover+0.14, n);
      float edge = smoothstep(0.035, 0.0, abs(n - cover)) * 0.8;
      vec3 cloudLit = mix(vec3(1.25,0.78,0.55), vec3(0.20,0.22,0.33), uStorm);
      vec3 cloudDark = mix(vec3(0.75,0.42,0.38), vec3(0.07,0.075,0.12), uStorm);
      vec3 cc = mix(cloudLit, cloudDark, c2);
      float cmask = c * smoothstep(-0.02, 0.06, y);
      col = mix(col, cc, cmask);
      col = mix(col, vec3(0.03,0.02,0.04), edge * smoothstep(-0.02, 0.06, y) * 0.85);
      // вспышка подсвечивает тучи изнутри
      col += uFlash * vec3(0.8,0.85,1.2) * (0.35 + 0.9*cmask*n) * smoothstep(-0.1, 0.3, y + 0.2);
      gl_FragColor = vec4(col, 1.0);
    }`,
}));
sky.userData.vz = 'Небо'; sky.frustumCulled = false; sky.renderOrder = -10;
scene.add(sky);

// ---------- земля ----------
const ground = (() => {
  const g = new THREE.PlaneGeometry(500, 500, 260, 260); g.rotateX(-Math.PI / 2);
  const p = g.attributes.position; const col = new Float32Array(p.count * 3);
  const cA = new THREE.Color(0.62, 0.40, 0.13), cB = new THREE.Color(0.80, 0.56, 0.20), cHill = new THREE.Color(0.38, 0.42, 0.16);
  const tmp = new THREE.Color();
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i); const y = groundH(x, z); p.setY(i, y);
    const stripe = 0.5 + 0.5 * Math.sin(x * 0.9 + Math.sin(z * 0.3) * 2.0);
    tmp.copy(cA).lerp(cB, stripe * 0.6 + hash1(i) * 0.25);
    const hillK = sstep(1.5, 3.5, Math.exp(-((x - 2) ** 2 + (z + 30) ** 2) / (2 * 11 ** 2)) * 4.6);
    tmp.lerp(cHill, hillK * 0.8);
    col.set([tmp.r, tmp.g, tmp.b], i * 3);
  }
  g.setAttribute('color', new THREE.BufferAttribute(col, 3)); g.computeVertexNormals();
  const m = new THREE.Mesh(g, toon(0xffffff, { vertexColors: true }));
  m.receiveShadow = true; m.userData.vz = 'Земля'; return m;
})();
scene.add(ground);

// дальние холмы-кулисы с контуром
const ridges = new THREE.Group(); ridges.userData.vz = 'Дальние холмы';
[[-60, -150, 70, 22, 0x6b5a4a], [70, -170, 90, 30, 0x5d5560], [-150, -120, 80, 26, 0x6a5f55], [10, -230, 140, 45, 0x4e4c5e], [160, -110, 70, 20, 0x6e5e4c]].forEach(([x, z, r, h, c]) => {
  const m = part(new THREE.SphereGeometry(1, 48, 24, 0, Math.PI * 2, 0, Math.PI / 2), toon(c), null, OUT.hill);
  m.scale.set(r, h, r * 0.6); m.position.set(x, -2, z); m.castShadow = false; ridges.add(m);
});
scene.add(ridges);

// ---------- пшеница ----------
const wheatU = { uTime: { value: 0 }, uWind: { value: 0.3 }, uHero: { value: new THREE.Vector3() }, uGust: { value: 0 } };
const wheat = (() => {
  const stalk = new THREE.CylinderGeometry(0.006, 0.011, 0.92, 3, 3); stalk.translate(0, 0.46, 0);
  const head = new THREE.SphereGeometry(1, 6, 5); head.scale(0.026, 0.085, 0.026); head.translate(0, 0.99, 0);
  const awn = new THREE.ConeGeometry(0.014, 0.09, 3, 1, true); awn.translate(0, 1.12, 0);
  const leaf = new THREE.PlaneGeometry(0.03, 0.32, 1, 3); leaf.translate(0.0, 0.16, 0); leaf.rotateZ(-0.35); leaf.translate(0.01, 0.3, 0);
  const colOf = (g, c) => { const n = g.attributes.position.count; const a = new Float32Array(n * 3); for (let i = 0; i < n; i++) a.set(c, i * 3); g.setAttribute('color', new THREE.BufferAttribute(a, 3)); return g; };
  const geo = mergeGeometries([
    colOf(stalk.toNonIndexed(), [0.78, 0.60, 0.28]), colOf(head.toNonIndexed(), [1.0, 0.80, 0.38]),
    colOf(awn.toNonIndexed(), [1.0, 0.86, 0.5]), colOf(leaf.toNonIndexed(), [0.70, 0.55, 0.22]),
  ]);
  const mat = toon(0xffffff, { vertexColors: true, side: THREE.DoubleSide });
  const prev = mat.onBeforeCompile;
  mat.onBeforeCompile = (s) => {
    prev(s);
    // чёрный контур по краю силуэта колоса (рисованная линия)
    s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>', `
      { float ndv = abs(dot(normalize(normal), normalize(vViewPosition)));
        float ink = 1.0 - smoothstep(0.12, 0.32, ndv) * 0.92;
        outgoingLight = mix(outgoingLight, vec3(0.03, 0.02, 0.02), ink * smoothstep(0.0, 1.0, length(vViewPosition) * 0.0 + 1.0) * 0.85); }
      #include <opaque_fragment>`);
    Object.assign(s.uniforms, wheatU);
    s.vertexShader = 'uniform float uTime, uWind, uGust; uniform vec3 uHero;\n' + s.vertexShader.replace('#include <begin_vertex>', `
      vec3 transformed = vec3(position);
      vec3 ip = vec3(instanceMatrix[3].xyz);
      float k = position.y * position.y;
      float ph = dot(ip.xz, vec2(0.18, 0.42)) + uTime * 3.1;
      float wave = 0.5 + 0.5 * sin(ph) * 0.6 + 0.4 * sin(ph * 0.47 + 1.7);
      float gust = uGust * smoothstep(0.0, 1.0, 1.0 - abs(fract((ip.z + uTime * 9.0) * 0.04) - 0.5) * 2.0);
      float sway = uWind * (0.25 + 0.75 * wave) + gust;
      float fl = (fract(sin(dot(ip.xz, vec2(12.9, 78.2))) * 43758.5) - 0.5);
      float flutter = sin(uTime * (7.0 + fl * 3.0) + fl * 6.28) * 0.05 * uWind;
      vec2 dir = normalize(vec2(0.35, 1.0));
      transformed.xz += (dir * sway * 0.42 + vec2(flutter, flutter * 0.5)) * k;
      transformed.y -= sway * sway * 0.14 * k;
      vec2 dh = ip.xz - uHero.xz; float dist = length(dh);
      float push = smoothstep(0.6, 0.12, dist);
      transformed.xz += (dh / max(dist, 1e-3)) * push * 0.45 * k;
      transformed.y -= push * 0.2 * k;
    `);
  };
  const pts = [];
  const sp = 0.155;
  for (let z = -21; z < 13; z += sp) for (let x = -11; x < 13; x += sp) {
    const px = x + (rnd() - 0.5) * sp * 0.9, pz = z + (rnd() - 0.5) * sp * 0.9;
    if (groundH(px, pz) > 1.7) continue;
    // тропинка героя: реже
    if (Math.abs(px - 0.12 * Math.sin((HERO_Z0 - pz) * 0.6)) < 0.22 && pz < HERO_Z0 + 0.4 && pz > 1.5 && rnd() < 0.6) continue;
    // проход камеры на старте: реже
    { const ax = 0.42, az = 10.35, bx = 0.85, bz = 9.4; const t = clamp(((px - ax) * (bx - ax) + (pz - az) * (bz - az)) / ((bx - ax) ** 2 + (bz - az) ** 2), 0, 1); const dd = Math.hypot(px - (ax + (bx - ax) * t), pz - (az + (bz - az) * t)); if (dd < 0.28 && rnd() < 0.85) continue; }
    pts.push([px, pz]);
  }
  const im = new THREE.InstancedMesh(geo, mat, pts.length);
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), s = new THREE.Vector3(), c = new THREE.Color();
  pts.forEach(([x, z], i) => {
    const h = 0.55 + rnd() * 0.2;
    e.set((rnd() - 0.5) * 0.12, rnd() * Math.PI * 2, (rnd() - 0.5) * 0.12); q.setFromEuler(e);
    s.set(1, h, 1);
    m4.compose(new THREE.Vector3(x, groundH(x, z) - 0.02, z), q, s); im.setMatrixAt(i, m4);
    c.setHSL(0.10 + rnd() * 0.025, 0.65 + rnd() * 0.2, 0.42 + rnd() * 0.12); im.setColorAt(i, c);
  });
  im.receiveShadow = true; im.castShadow = false; im.frustumCulled = false;
  im.userData.vz = 'Пшеница';
  return im;
})();
scene.add(wheat);

// ---------- герой: ребёнок в жёлтом дождевике ----------
const hero = new THREE.Group(); hero.userData.vz = 'Ребёнок в дождевике';
const M = {
  coat: toon(0xf3c21a), boots: toon(0xc8262a), pants: toon(0x2b3a66), skin: toon(0xf0b490),
  dark: toon(0x231a22), pack: toon(0x2f6e6a), stripe: toon(0xd9dde3), strap: toon(0x1f4f4c), buckle: toon(0xe0b040),
  cheek: toon(0xe77f7a),
};
// ноги
function makeLeg(side) {
  const g = new THREE.Group(); g.position.set(side * 0.075, 0.36, 0);
  const pant = part(new THREE.CapsuleGeometry(0.048, 0.12, 6, 20), M.pants, 'штаны'); pant.position.y = -0.1; g.add(pant);
  const knee = new THREE.Group(); knee.position.y = -0.17; g.add(knee);
  const shaft = part(new THREE.CapsuleGeometry(0.058, 0.07, 6, 24), M.boots, 'сапоги'); shaft.position.y = -0.06; knee.add(shaft);
  const rim = part(new THREE.TorusGeometry(0.058, 0.012, 8, 28), M.boots, 'сапоги'); rim.rotation.x = Math.PI / 2; rim.position.y = 0.0; knee.add(rim);
  const toe = part(new THREE.SphereGeometry(1, 24, 14), M.boots, 'сапоги'); toe.scale.set(0.058, 0.045, 0.095); toe.position.set(0, -0.135, -0.04); knee.add(toe);
  const sole = part(new RoundedBoxGeometry(0.12, 0.022, 0.2, 2, 0.008), M.dark, 'подошва'); sole.position.set(0, -0.172, -0.035); knee.add(sole);
  hero.add(g); return { g, knee };
}
const legL = makeLeg(-1), legR = makeLeg(1);
// дождевик
const coatPivot = new THREE.Group(); coatPivot.position.y = 0.3; hero.add(coatPivot);
const coatProfile = [[0.0, 0.05], [0.25, 0.0], [0.275, 0.02], [0.255, 0.07], [0.22, 0.24], [0.185, 0.40], [0.16, 0.48], [0.11, 0.55], [0.0, 0.565]].map(([r, y]) => new THREE.Vector2(r, y));
const coat = part(new THREE.LatheGeometry(coatProfile, 64), M.coat, 'дождевик'); coatPivot.add(coat);
const stripe = part(new THREE.TorusGeometry(0.248, 0.012, 8, 64), M.stripe, 'светоотражающая полоса', null); stripe.rotation.x = Math.PI / 2; stripe.position.y = 0.09; stripe.scale.set(1, 1, 1.0); coatPivot.add(stripe);
for (let i = 0; i < 3; i++) { const b = part(new THREE.SphereGeometry(0.016, 12, 8), M.dark, 'пуговицы', null); const y = 0.16 + i * 0.12; const r = lerp(0.235, 0.17, i / 2); b.position.set(0, y, -r + 0.005); coatPivot.add(b); }
const pocketL = part(new RoundedBoxGeometry(0.09, 0.07, 0.02, 2, 0.008), M.coat, 'дождевик'); pocketL.position.set(-0.13, 0.12, -0.19); pocketL.rotation.y = 0.55; coatPivot.add(pocketL);
// рюкзак
const pack = part(new RoundedBoxGeometry(0.22, 0.24, 0.1, 3, 0.03), M.pack, 'рюкзак'); pack.position.set(0, 0.36, 0.2); pack.rotation.x = -0.12; coatPivot.add(pack);
const flap = part(new RoundedBoxGeometry(0.2, 0.1, 0.03, 2, 0.012), M.strap, 'рюкзак'); flap.position.set(0, 0.44, 0.255); flap.rotation.x = -0.12; coatPivot.add(flap);
const buckle = part(new RoundedBoxGeometry(0.04, 0.03, 0.012, 1, 0.004), M.buckle, 'пряжка', null); buckle.position.set(0, 0.405, 0.272); buckle.rotation.x = -0.12; coatPivot.add(buckle);
const packPocket = part(new RoundedBoxGeometry(0.15, 0.08, 0.03, 2, 0.012), M.strap, 'рюкзак'); packPocket.position.set(0, 0.29, 0.258); packPocket.rotation.x = -0.12; coatPivot.add(packPocket);
// голова и капюшон
const headG = new THREE.Group(); headG.position.y = 0.86; hero.add(headG);
const head = part(new THREE.SphereGeometry(0.12, 40, 28), M.skin, 'лицо'); head.position.y = 0.12; headG.add(head);
const eyeL = part(new THREE.SphereGeometry(1, 12, 8), M.dark, 'глаза', null); eyeL.scale.set(0.014, 0.022, 0.01); eyeL.position.set(-0.042, 0.13, -0.112); headG.add(eyeL);
const eyeR = eyeL.clone(); eyeR.position.x = 0.042; headG.add(eyeR);
const chL = part(new THREE.SphereGeometry(1, 12, 8), M.cheek, 'щёки', null); chL.scale.set(0.022, 0.014, 0.008); chL.position.set(-0.07, 0.095, -0.098); headG.add(chL);
const chR = chL.clone(); chR.position.x = 0.07; headG.add(chR);
const hood = part(new THREE.SphereGeometry(0.152, 48, 32, Math.PI * 1.5 + 0.9, Math.PI * 2 - 1.8, 0, Math.PI * 0.78), M.coat, 'капюшон');
hood.material = M.coat.clone(); hood.material.side = THREE.DoubleSide; hood.position.y = 0.13; hood.rotation.x = -0.15; headG.add(hood);
const hoodRim = part(new THREE.TorusGeometry(0.128, 0.022, 10, 40, Math.PI * 1.55), M.coat, 'капюшон'); hoodRim.position.set(0, 0.125, -0.085); hoodRim.rotation.set(0.0, 0, -Math.PI * 0.275 + Math.PI); headG.add(hoodRim);
const hoodTip = part(new THREE.ConeGeometry(0.05, 0.1, 20), M.coat, 'капюшон'); hoodTip.position.set(0, 0.27, 0.05); hoodTip.rotation.x = 0.7; headG.add(hoodTip);
// руки
function makeArm(side) {
  const g = new THREE.Group(); g.position.set(side * 0.13, 0.79, 0); hero.add(g);
  const sleeve = part(new THREE.CapsuleGeometry(0.05, 0.16, 6, 20), M.coat, 'рукава'); sleeve.position.y = -0.11; sleeve.rotation.z = side * 0.18; sleeve.position.x = side * 0.02; g.add(sleeve);
  const cuff = part(new THREE.TorusGeometry(0.047, 0.013, 8, 24), M.coat, 'рукава'); cuff.rotation.x = Math.PI / 2; cuff.position.set(side * 0.045, -0.215, 0); g.add(cuff);
  const hand = part(new THREE.SphereGeometry(0.042, 24, 16), M.skin, 'ладони'); hand.position.set(side * 0.05, -0.255, 0); g.add(hand);
  return g;
}
const armL = makeArm(-1), armR = makeArm(1);
hero.traverse((o) => { if (o.isMesh && !o.userData.isOutline) o.castShadow = true; });
scene.add(hero);

// ---------- дерево ----------
const tree = new THREE.Group(); tree.position.copy(TREE); tree.userData.vz = 'Одинокий дуб';
const bark = toon(0x4a3326), leaves = toon(0x3f5a26), leaves2 = toon(0x557432);
const trunkGeo = new THREE.LatheGeometry([[0, 0], [0.75, 0], [0.55, 0.4], [0.42, 1.5], [0.38, 3.2], [0.3, 4.4], [0.0, 4.6]].map(([r, y]) => new THREE.Vector2(r, y)), 32);
const trunk = part(trunkGeo, bark, 'ствол', OUT.tree); tree.add(trunk);
function branch(len, r0, pos, rotZ, rotY) {
  const g = new THREE.Group(); g.position.copy(pos); g.rotation.set(0, rotY, rotZ);
  const b = part(new THREE.CylinderGeometry(r0 * 0.5, r0, len, 12), bark, 'ветви', OUT.tree); b.position.y = len / 2; g.add(b);
  return g;
}
const crown = new THREE.Group(); tree.add(crown);
crown.add(branch(2.6, 0.22, new THREE.Vector3(0, 3.0, 0), 0.75, 0.3));
crown.add(branch(2.4, 0.2, new THREE.Vector3(0, 3.4, 0), -0.7, -0.5));
crown.add(branch(2.0, 0.18, new THREE.Vector3(0, 3.8, 0), 0.4, 2.2));
const blobs = [[0, 6.0, 0, 2.3], [-1.8, 5.2, 0.3, 1.7], [1.7, 5.5, -0.4, 1.8], [0.4, 5.0, 1.4, 1.6], [-0.6, 5.3, -1.4, 1.6], [1.0, 6.8, 0.3, 1.4], [-1.0, 6.6, -0.2, 1.3]];
blobs.forEach(([x, y, z, r], i) => {
  const g = new THREE.IcosahedronGeometry(1, 3);
  const p = g.attributes.position; for (let k = 0; k < p.count; k++) { const v = new THREE.Vector3().fromBufferAttribute(p, k); const n = 1 + 0.08 * Math.sin(v.x * 5 + i) * Math.cos(v.y * 4 + v.z * 3); p.setXYZ(k, v.x * n, v.y * n * 0.85, v.z * n); }
  g.computeVertexNormals();
  const m = part(g, i % 2 ? leaves : leaves2, 'крона', OUT.tree); m.scale.setScalar(r); m.position.set(x, y, z); crown.add(m);
});
// ветка, которую отломит молния
const brokenBranch = new THREE.Group(); brokenBranch.position.set(0.3, 4.1, 0); brokenBranch.userData.vz = 'Отломанная ветка';
{ const b = branch(2.6, 0.2, new THREE.Vector3(0, 0, 0), -1.0, -0.9); brokenBranch.add(b);
  const g = new THREE.IcosahedronGeometry(1, 2); const m = part(g, leaves2, 'листва', OUT.tree); m.scale.set(1.3, 1.0, 1.2); m.position.set(1.5, 2.2, -1.4); brokenBranch.add(m); }
tree.add(brokenBranch);
tree.traverse((o) => { if (o.isMesh && !o.userData.isOutline) o.castShadow = true; });
scene.add(tree);
const branchRest = { p: brokenBranch.position.clone(), r: brokenBranch.rotation.clone() };

// огонь
const fireG = new THREE.Group(); fireG.position.set(0.5, 8.1, 0.6); tree.add(fireG); fireG.userData.vz = 'Огонь';
const flameMats = [new THREE.MeshBasicMaterial({ color: new THREE.Color(4.0, 1.3, 0.25) }), new THREE.MeshBasicMaterial({ color: new THREE.Color(5.0, 3.2, 0.8) })];
const flames = [];
const flameGeo = new THREE.LatheGeometry([[0, 0], [0.25, 0.08], [0.32, 0.25], [0.22, 0.55], [0.08, 0.85], [0, 1.0]].map(([r, y]) => new THREE.Vector2(r, y)), 24);
for (let i = 0; i < 9; i++) {
  const f = new THREE.Mesh(flameGeo, flameMats[i % 2]); withOutline(f, OUT.fx);
  const a = i * 2.1; f.position.set(Math.cos(a) * (0.4 + 0.35 * (i % 3)), -0.7 - 0.25 * (i % 2), Math.sin(a) * (0.4 + 0.35 * (i % 3)));
  f.userData.seed = i * 1.37; fireG.add(f); flames.push(f);
}
const fireLight = new THREE.PointLight(0xff7a2a, 0, 0, 2); fireLight.position.set(0.5, 8.0, 2.5); tree.add(fireLight);
// дым
const smokeMat = toon(0x6b6876); const smokes = [];
for (let i = 0; i < 14; i++) { const s = part(new THREE.IcosahedronGeometry(1, 2), smokeMat, 'дым', OUT.fx); s.castShadow = false; s.userData.seed = i; fireG.add(s); smokes.push(s); }
// искры
const sparkMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(6, 4.5, 2.0) });
const sparks = []; const sparkGeo = new THREE.OctahedronGeometry(0.09, 0);
for (let i = 0; i < 46; i++) {
  const s = new THREE.Mesh(sparkGeo, sparkMat); const th = rnd() * Math.PI * 2, ph = rnd() * 1.2 + 0.2, v = 8 + rnd() * 18;
  s.userData.v = new THREE.Vector3(Math.cos(th) * Math.sin(ph) * v, Math.cos(ph) * v * 0.8 + 3, Math.sin(th) * Math.sin(ph) * v);
  s.userData.life = 0.6 + rnd() * 0.9; s.userData.spin = rnd() * 10;
  tree.add(s); sparks.push(s);
}
// щепки
const chipMat = toon(0x6b4a33); const chips = [];
for (let i = 0; i < 18; i++) {
  const c = part(new RoundedBoxGeometry(0.05, 0.3 + rnd() * 0.3, 0.06, 1, 0.01), chipMat, 'щепки', OUT.fx);
  const th = rnd() * Math.PI * 2, v = 5 + rnd() * 9; c.userData.v = new THREE.Vector3(Math.cos(th) * v, 4 + rnd() * 8, Math.sin(th) * v); c.userData.spin = new THREE.Vector3(rnd() * 12, rnd() * 12, rnd() * 12);
  tree.add(c); chips.push(c);
}

// ---------- молния ----------
const bolt = new THREE.Group(); bolt.userData.vz = 'Молния'; scene.add(bolt);
{
  const r = mulberry(99);
  const top = new THREE.Vector3(TREE.x - 5, 34, TREE.z - 6), end = new THREE.Vector3(TREE.x + 0.3, TREE.y + 4.6, TREE.z);
  function jag(a, b, n, amp) { const pts = [a.clone()]; for (let i = 1; i < n; i++) { const p = a.clone().lerp(b, i / n); p.x += (r() - 0.5) * amp; p.z += (r() - 0.5) * amp * 0.6; pts.push(p); } pts.push(b.clone()); return pts; }
  const coreMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(9, 9, 12) });
  const glowMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(0.5, 0.6, 1.6), transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false });
  function add(pts, rad) {
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1]; const len = a.distanceTo(b);
      const c = new THREE.Mesh(new THREE.CylinderGeometry(rad, rad, len, 6), coreMat); c.position.copy(a).lerp(b, 0.5); c.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize()); bolt.add(c);
      const g = new THREE.Mesh(new THREE.CylinderGeometry(rad * 5, rad * 5, len, 8), glowMat); g.position.copy(c.position); g.quaternion.copy(c.quaternion); bolt.add(g);
      const o = new THREE.Mesh(c.geometry, OUT.fx); c.add(o);
    }
  }
  const main = jag(top, end, 14, 4.5); add(main, 0.2);
  for (let k = 0; k < 4; k++) { const i = 3 + Math.floor(r() * 9); const a = main[i]; const b = a.clone().add(new THREE.Vector3((r() - 0.5) * 18, -6 - r() * 10, (r() - 0.5) * 8)); add(jag(a, b, 6, 3), 0.08); }
}
bolt.visible = false;

// ---------- дождь ----------
const RAIN_N = 9000;
const rainU = { uTime: { value: 0 }, uCam: { value: new THREE.Vector3() }, uDensity: { value: 0 }, uFlash: { value: 0 }, uStorm: { value: 0 } };
const rain = (() => {
  const g = new THREE.BufferGeometry(); const pos = new Float32Array(RAIN_N * 2 * 3); const seed = new Float32Array(RAIN_N * 2 * 4);
  const r = mulberry(7);
  for (let i = 0; i < RAIN_N; i++) { const s = [r(), r(), r(), r()]; for (let e = 0; e < 2; e++) { seed.set(s, (i * 2 + e) * 4); pos.set([0, e, 0], (i * 2 + e) * 3); } }
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('seed', new THREE.BufferAttribute(seed, 4));
  const m = new THREE.ShaderMaterial({
    uniforms: rainU, transparent: true, depthWrite: false,
    vertexShader: `attribute vec4 seed; uniform float uTime, uDensity; uniform vec3 uCam; varying float vA; varying float vE;
      void main(){
        vec3 box = vec3(16.0, 14.0, 22.0);
        float sp = 11.0 + seed.w * 4.0;
        vec3 p = vec3(seed.x * box.x, seed.y * box.y - uTime * sp, seed.z * box.z);
        p.xz += vec2(0.25, 0.7) * uTime * sp * 0.35;
        vec3 base = uCam - vec3(box.x * 0.5, box.y * 0.45, box.z * 0.7);
        p = base + mod(p - base, box);
        vec3 dir = normalize(vec3(0.09, -1.0, 0.25));
        p += dir * position.y * (0.32 + seed.w * 0.2);
        vA = step(seed.x * 0.999 + seed.z * 0.001, uDensity) * (1.0 - position.y * 0.6);
        vE = position.y;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        vA *= smoothstep(0.25, 1.2, -mv.z) * (1.0 - smoothstep(10.0, 18.0, -mv.z));
        gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `varying float vA; varying float vE; uniform float uFlash, uStorm;
      void main(){ if (vA < 0.01) discard; vec3 c = mix(vec3(0.55,0.62,0.78), vec3(0.35,0.42,0.6), uStorm) + uFlash * vec3(1.5,1.6,2.0); gl_FragColor = vec4(c * 1.25, vA * 0.75); }`,
  });
  const l = new THREE.LineSegments(g, m); l.frustumCulled = false; l.userData.vz = 'Дождь'; return l;
})();
scene.add(rain);

// ---------- свет ----------
const sunDir = new THREE.Vector3(-0.42, 0.30, -1).normalize();
const sun = new THREE.DirectionalLight(0xffb070, 3); sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048); sun.shadow.camera.left = -4; sun.shadow.camera.right = 4; sun.shadow.camera.top = 4; sun.shadow.camera.bottom = -4; sun.shadow.camera.near = 1; sun.shadow.camera.far = 60; sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.02; sun.shadow.radius = 4;
scene.add(sun, sun.target);
const hemi = new THREE.HemisphereLight(0x8ea0d8, 0x6a4520, 0.9); scene.add(hemi);
const stormKey = new THREE.DirectionalLight(0x8090c0, 0); stormKey.position.set(6, 12, 4); scene.add(stormKey, stormKey.target);
const flashLight = new THREE.DirectionalLight(0xdde6ff, 0); scene.add(flashLight, flashLight.target);

// ---------- камера: путь ----------
const keys = [
  { t: 0.0, p: [0.42, 0.30, 10.35], l: [0.04, 0.22, 7.7], fl: 40, roll: 0.035, f: 2.6, h: 0 },
  { t: 1.3, p: [0.78, 0.52, 9.75], l: [0.05, 0.55, 6.6], fl: 37, roll: 0.02, f: 3.0, h: 0.85 },
  { t: 2.6, p: [1.95, 0.98, 8.35], l: [0.1, 0.78, 5.2], fl: 32, roll: -0.045, f: 3.4, h: 1.0 },
  { t: 4.0, p: [1.7, 1.45, 6.0], l: [1.6, 5, -28], fl: 30, roll: -0.03, f: 3.4, h: 0.6 },
  { t: 5.4, p: [0.75, 1.32, 4.6], l: [1.6, 5, -28], fl: 38, roll: -0.01, f: 2.8, h: 0.5 },
  { t: 6.3, p: [0.85, 1.25, 4.6], l: [1.6, 13, -28], fl: 34, roll: 0.0, f: 30, h: 0.47 },
  { t: 7.0, p: [0.8, 1.3, 4.4], l: [1.6, 12, -28], fl: 36, roll: 0.012, f: 30, h: 0.47 },
  { t: 8.2, p: [-0.2, 1.6, 4.4], l: [1.6, 5, -28], fl: 34, roll: -0.02, f: 2.6, h: 0.3 },
  { t: 10.0, p: [-0.75, 2.0, 5.0], l: [1.6, 4.5, -28], fl: 27, roll: 0.0, f: 3.3, h: 0.22 },
];
function cr(p0, p1, p2, p3, u) { const u2 = u * u, u3 = u2 * u; return 0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u2 + (-p0 + 3 * p1 - 3 * p2 + p3) * u3); }
function camAt(t) {
  t = clamp(t, 0, 10);
  let i = 0; while (i < keys.length - 2 && t > keys[i + 1].t) i++;
  const k0 = keys[Math.max(0, i - 1)], k1 = keys[i], k2 = keys[i + 1], k3 = keys[Math.min(keys.length - 1, i + 2)];
  const u = (t - k1.t) / (k2.t - k1.t);
  const v = (a) => [0, 1, 2].map((j) => cr(k0[a][j], k1[a][j], k2[a][j], k3[a][j], u));
  const s = (a) => cr(k0[a], k1[a], k2[a], k3[a], u);
  const p = new THREE.Vector3(...v('p')); let l = new THREE.Vector3(...v('l'));
  const hw = clamp(s('h'), 0, 1);
  if (hw > 0.001) { const hp = heroPos(worldT(t)); hp.y += 0.75; const dH = hp.sub(p).normalize(); const dL = l.clone().sub(p).normalize(); l = p.clone().add(dL.lerp(dH, hw).normalize().multiplyScalar(20)); }
  return { p, l, fl: s('fl'), roll: s('roll'), f: Math.max(0.5, s('f')) };
}

// ---------- состояние мира ----------
let flashNow = 0;
function flashAt(t) {
  const w = worldT(t);
  let f = 0;
  f = Math.max(f, 0.35 * Math.exp(-Math.max(0, w - 4.2) * 9) * (w > 4.2 ? 1 : 0) * (0.7 + 0.3 * Math.sin(w * 90)));
  f = Math.max(f, 0.45 * Math.exp(-Math.max(0, w - 5.4) * 7) * (w > 5.4 ? 1 : 0));
  if (t >= STRIKE) {
    if (t < STRIKE + 0.07) f = 1.6;
    else if (t < SLOW_B) f = Math.max(f, 0.22 + 0.12 * vnoise(t * 40));
    else { const d = t - SLOW_B; f = Math.max(f, 0.22 * Math.exp(-d * 6) + 0.6 * Math.exp(-Math.abs(d - 0.12) * 40) + 0.4 * Math.exp(-Math.abs(d - 0.3) * 40)); }
  }
  return f * settings.flash;
}
function stormAt(w) { return sstep(1.8, 5.2, w); }
function windAt(w) { let v = lerp(0.35, 0.85, sstep(1.5, 5.0, w)); v *= 1 - 0.55 * sstep(5.7, 6.1, w) * (1 - sstep(6.4, 6.6, w)); v = lerp(v, 1.05, sstep(6.6, 8.0, w)); return v * settings.wind; }

function update(t) {
  const w = worldT(t);
  const storm = stormAt(w);
  flashNow = flashAt(t);
  // ветер / пшеница
  wheatU.uTime.value = w; wheatU.uWind.value = windAt(w);
  wheatU.uGust.value = 0.6 * Math.exp(-((w - 2.9) ** 2) / 0.5) * settings.wind;
  // герой
  const hp = heroPos(w); hero.position.copy(hp); wheatU.uHero.value.copy(hp);
  const d = heroDist(w); const walkK = 1 - sstep(5.0, 5.6, w);
  const ph = d / (2 * STRIDE) * Math.PI * 2;
  const swing = Math.sin(ph) * 0.55 * walkK;
  legL.g.rotation.x = swing; legR.g.rotation.x = -swing;
  legL.knee.rotation.x = Math.max(0, -Math.sin(ph - 0.6)) * 0.7 * walkK; legR.knee.rotation.x = Math.max(0, Math.sin(ph - 0.6)) * 0.7 * walkK;
  const bob = Math.abs(Math.cos(ph)) * 0.03 * walkK;
  hero.position.y += bob - 0.015 * walkK;
  hero.rotation.y = 0.05 * Math.sin(ph) * walkK - 0.25 * sstep(5.3, 6.0, w) * (1 - sstep(8.5, 9.5, w) * 0.6);
  hero.rotation.z = 0.03 * Math.sin(ph) * walkK;
  coatPivot.rotation.x = 0.05 * walkK + 0.04 * windAt(w) * (0.6 + 0.4 * vnoise(w * 3.0));
  coatPivot.rotation.z = 0.025 * Math.sin(ph + 0.4) * walkK;
  // испуг: после удара
  const flinch = sstep(SLOW_A + 0.03, SLOW_A + 0.03 + 0.18, w) * (1 - 0.6 * sstep(8.6, 9.6, w));
  const look = sstep(5.3, 6.1, w) * (1 - flinch);
  headG.rotation.x = -0.28 * look + 0.18 * flinch + 0.04 * Math.sin(ph * 2) * walkK;
  headG.rotation.y = 0.08 * look;
  armL.rotation.x = -swing * 0.9 - 1.7 * flinch; armL.rotation.z = -0.08 + 0.35 * flinch;
  armR.rotation.x = swing * 0.9 - 2.0 * flinch; armR.rotation.z = 0.1 - 0.3 * flinch;
  armR.rotation.y = 0.0;
  hero.position.z += 0.18 * sstep(SLOW_A + 0.03, SLOW_A + 0.35, w);
  hero.position.y -= 0.03 * flinch;
  // свет
  const sunK = (1 - sstep(3.0, 4.2, w)) * settings.sun;
  sun.intensity = lerp(0.12, 3.2, sunK);
  sun.color.setRGB(lerp(0.55, 1.0, sunK), lerp(0.6, 0.66, sunK), lerp(0.85, 0.42, sunK));
  sun.position.copy(hp).addScaledVector(sunDir, 30); sun.target.position.copy(hp);
  hemi.color.setRGB(lerp(0.55, 0.20, storm), lerp(0.55, 0.24, storm), lerp(0.75, 0.42, storm));
  hemi.groundColor.setRGB(lerp(0.45, 0.10, storm), lerp(0.28, 0.08, storm), lerp(0.12, 0.08, storm));
  hemi.intensity = lerp(1.3, 1.6, storm);
  stormKey.intensity = 0.9 * storm; stormKey.position.copy(hp).add(new THREE.Vector3(5, 10, 3)); stormKey.target.position.copy(hp);
  flashLight.intensity = flashNow * 6; flashLight.position.set(TREE.x - 4, 40, TREE.z - 8); flashLight.target.position.copy(hp);
  rimUniforms.uRim.value.setRGB(lerp(1.0, 0.55, storm) + flashNow, lerp(0.7, 0.62, storm) + flashNow, lerp(0.4, 0.95, storm) + flashNow);
  rimUniforms.uRimK.value = lerp(0.75, 0.35, storm) + flashNow * 0.6;
  // туман
  const fc = new THREE.Color().setRGB(lerp(0.85, 0.10, storm) + flashNow * 0.12, lerp(0.55, 0.11, storm) + flashNow * 0.13, lerp(0.32, 0.17, storm) + flashNow * 0.18);
  scene.fog.color.copy(fc); scene.fog.density = lerp(0.010, 0.020, storm) * settings.fog;
  for (const k in OUT) { OUT[k].uniforms.fogColor.value.copy(fc); OUT[k].uniforms.fogDensity.value = scene.fog.density; }
  outlineUniforms.uK.value = settings.outline;
  // небо
  skyU.uStorm.value = storm; skyU.uFlash.value = flashNow; skyU.uTime.value = w; skyU.uSunDir.value.copy(sunDir);
  // молния
  bolt.visible = t >= STRIKE && t < SLOW_B + 0.38 && (t < SLOW_B || Math.sin((t - SLOW_B) * 60) > -0.2);
  // ветка и обломки
  const ws = w - STRIKE; // секунд мира после удара
  if (ws > 0) {
    const fall = Math.max(0, ws - 0.15);
    const y = -0.5 * 9.8 * fall * fall; brokenBranch.position.set(branchRest.p.x + fall * 0.9, Math.max(branchRest.p.y + y, -0.2 + 0.0), branchRest.p.z + fall * 0.6);
    const landed = branchRest.p.y + y < -0.2;
    brokenBranch.rotation.set(branchRest.r.x + (landed ? 0.9 : fall * 0.9), branchRest.r.y, branchRest.r.z - (landed ? 1.3 : fall * 1.3));
  } else { brokenBranch.position.copy(branchRest.p); brokenBranch.rotation.copy(branchRest.r); }
  brokenBranch.rotation.z += -0.06 * windAt(w) * Math.sin(w * 2.1) * (ws > 0 ? 0 : 1);
  crown.rotation.z = 0.03 * windAt(w) * (0.6 + 0.4 * vnoise(w * 1.3));
  crown.rotation.x = 0.02 * windAt(w) * vnoise(w * 1.1 + 5);
  sparks.forEach((s) => { const a = ws; s.visible = a > 0 && a < s.userData.life; if (s.visible) { s.position.set(0.5, 7.4, 0.6).addScaledVector(s.userData.v, a); s.position.y -= 4.9 * a * a; s.rotation.set(a * s.userData.spin, a * 3, 0); s.scale.setScalar(1 - a / s.userData.life * 0.7); } });
  chips.forEach((c) => { const a = ws; c.visible = a > 0 && a < 2.2; if (c.visible) { c.position.set(0.5, 7.4, 0.6).addScaledVector(c.userData.v, a); c.position.y = Math.max(c.position.y - 4.9 * a * a, -0.6); c.rotation.set(a * c.userData.spin.x, a * c.userData.spin.y, a * c.userData.spin.z); } });
  { const ch = sstep(STRIKE, STRIKE + 0.05, w) * 0.55 + sstep(STRIKE + 0.2, STRIKE + 3, w) * 0.25; leaves.color.setRGB(lerp(0.247, 0.09, ch), lerp(0.353, 0.08, ch), lerp(0.149, 0.06, ch)); leaves2.color.setRGB(lerp(0.333, 0.13, ch), lerp(0.455, 0.10, ch), lerp(0.196, 0.07, ch)); }
  // огонь
  const fireK = sstep(STRIKE + 0.04, STRIKE + 0.9, w) * settings.fire;
  fireG.visible = fireK > 0.001;
  flames.forEach((f, i) => { const s = f.userData.seed; const fl = 0.75 + 0.25 * vnoise(w * 7 + s * 10) + 0.15 * vnoise(w * 15 + s); f.scale.set(fireK * (1.4 + (i % 3) * 0.5) * fl, fireK * (2.0 + (i % 4) * 0.7) * fl * (1 + 0.15 * vnoise(w * 11 + s)), fireK * 2.2 * fl); f.rotation.z = 0.25 * vnoise(w * 4 + s) + 0.15; f.rotation.x = 0.2 * vnoise(w * 3.3 + s); });
  smokes.forEach((s) => { const k = s.userData.seed; const life = 2.2; const a = ((w - STRIKE - 0.4 + k * life / smokes.length) % life + life) % life; const on = w > STRIKE + 0.4 + k * 0.1; s.visible = on && fireK > 0.1; const sc = (0.5 + a * 1.0 + 0.3 * Math.sin(k * 3.1)) * fireK; s.scale.set(sc, sc * 0.8, sc); s.position.set(a * 3.2 + 0.5 * Math.sin(k * 2.3), 2.2 + a * 2.8 + 0.3 * Math.cos(k * 4.1), a * 1.2 + 0.5 * Math.cos(k * 1.7)); });
  fireLight.intensity = 28 * fireK * (0.8 + 0.2 * vnoise(w * 13));
  // дождь
  rainU.uTime.value = w; rainU.uDensity.value = sstep(3.3, 6.0, w) * settings.rain * (0.6 + 0.4 * sstep(6.5, 8.5, w)); rainU.uFlash.value = flashNow; rainU.uStorm.value = storm;
}

// ---------- камера в момент t ----------
function placeCamera(t, k = -1, N = 1) {
  const c = camAt(t);
  // дыхание/тряска камеры
  const sh = Math.exp(-Math.max(0, t - STRIKE) * 3.5) * (t > STRIKE ? 1 : 0);
  const shake = new THREE.Vector3(vnoise(t * 31) * 0.025 * sh + vnoise(t * 0.7 + 3) * 0.012, vnoise(t * 29 + 7) * 0.02 * sh + vnoise(t * 0.8 + 9) * 0.01, 0);
  camera.position.copy(c.p).add(shake);
  camera.setFocalLength(c.fl);
  camera.up.set(Math.sin(c.roll), Math.cos(c.roll), 0);
  camera.lookAt(c.l);
  // глубина резкости: смещение по диафрагме, взгляд в точку фокуса
  if (k >= 0 && N > 1) {
    const fwd = new THREE.Vector3(); camera.getWorldDirection(fwd);
    const focus = camera.position.clone().addScaledVector(fwd, c.f);
    const ap = 0.018 * settings.dof * Math.min(1, N / 24) * (c.fl / 40);
    const a = k * 2.39996, r = Math.sqrt((k + 0.5) / N) * ap;
    const right = new THREE.Vector3().crossVectors(fwd, camera.up).normalize(), up = new THREE.Vector3().crossVectors(right, fwd);
    camera.position.addScaledVector(right, Math.cos(a) * r).addScaledVector(up, Math.sin(a) * r);
    camera.lookAt(focus);
    camera.rotateZ(0); // крен уже учтён через up
  }
  camera.updateMatrixWorld();
  sky.position.copy(camera.position);
  rainU.uCam.value.copy(camera.position);
  return c;
}

// ---------- накопление подкадров и финальный проход ----------
const rtOpts = { type: THREE.HalfFloatType, depthBuffer: true, colorSpace: THREE.NoColorSpace };
const rtScene = new THREE.WebGLRenderTarget(W, H, rtOpts);
const rtAcc = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, depthBuffer: false });
const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const accMat = new THREE.ShaderMaterial({
  uniforms: { tSrc: { value: rtScene.texture }, uW: { value: 1 } }, transparent: true, blending: THREE.CustomBlending,
  blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, depthTest: false, depthWrite: false,
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: 'uniform sampler2D tSrc; uniform float uW; varying vec2 vUv; void main(){ gl_FragColor = vec4(texture2D(tSrc, vUv).rgb * uW, 1.0); }',
});
const finU = { tAcc: { value: rtAcc.texture }, uExp: { value: 1 }, uFlash: { value: 0 }, uVig: { value: 1 }, uGrain: { value: 1 }, uFrame: { value: 0 }, uStorm: { value: 0 }, uRes: { value: new THREE.Vector2(W, H) } };
const finMat = new THREE.ShaderMaterial({
  uniforms: finU, depthTest: false, depthWrite: false,
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: `uniform sampler2D tAcc; uniform float uExp, uFlash, uVig, uGrain, uFrame, uStorm; uniform vec2 uRes; varying vec2 vUv;
    vec3 aces(vec3 x){ return clamp((x*(2.51*x+0.03))/(x*(2.43*x+0.59)+0.14), 0.0, 1.0); }
    float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)))*43758.5453); }
    void main(){
      vec3 c = texture2D(tAcc, vUv).rgb * uExp;
      // мягкое свечение ярких мест (дешёвый bloom)
      vec3 b = vec3(0.0); vec2 px = 1.0 / uRes;
      for (int i = 0; i < 12; i++) { float a = float(i) * 0.5236; for (int j = 1; j <= 3; j++) { vec2 o = vec2(cos(a), sin(a)) * px * float(j) * 9.0; vec3 s = texture2D(tAcc, vUv + o).rgb * uExp; b += max(s - 1.6, 0.0); } }
      c += b / 36.0 * 0.55;
      c += uFlash * vec3(0.55, 0.6, 0.8) * (c * 0.8 + 0.06);
      // цвет: тени холоднее, света теплее
      float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
      c = mix(c * vec3(0.92, 0.97, 1.08), c * vec3(1.04, 1.0, 0.95), smoothstep(0.05, 0.6, l));
      c = aces(c * 0.9);
      vec2 q = vUv - 0.5; q.x *= uRes.x / uRes.y;
      c *= 1.0 - uVig * 0.32 * smoothstep(0.25, 0.85, length(q) * 1.15);
      c = pow(c, vec3(1.0 / 2.2));
      c += (h(vUv * uRes + uFrame * 17.31) - 0.5) * 0.035 * uGrain;
      gl_FragColor = vec4(c, 1.0);
    }`,
});
const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), accMat); quad.frustumCulled = false;
const quadScene = new THREE.Scene(); quadScene.add(quad);

const halton = (i, b) => { let f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i = Math.floor(i / b); } return r; };

export function renderFrame(n) {
  const N = Math.max(1, Math.round(quality));
  renderer.setRenderTarget(rtAcc); renderer.setClearColor(0x000000, 1); renderer.clear();
  renderer.autoClear = true;
  for (let k = 0; k < N; k++) {
    const tt = (n + (N > 1 ? ((k + 0.5) / N) * 0.5 : 0)) / FPS;
    update(tt);
    placeCamera(tt, k, N);
    if (N > 1) camera.setViewOffset(W, H, (halton(k + 1, 2) - 0.5), (halton(k + 1, 3) - 0.5), W, H); else camera.clearViewOffset();
    camera.updateProjectionMatrix();
    renderer.setRenderTarget(rtScene); renderer.clear(); renderer.render(scene, camera);
    renderer.setRenderTarget(rtAcc); renderer.autoClear = false; quad.material = accMat; accMat.uniforms.uW.value = 1 / N; renderer.render(quadScene, quadCam); renderer.autoClear = true;
  }
  camera.clearViewOffset();
  const t = n / FPS;
  finU.uExp.value = 1.05 * settings.exposure; finU.uFlash.value = flashAt(t); finU.uVig.value = settings.vignette; finU.uGrain.value = settings.grain; finU.uFrame.value = n; finU.uStorm.value = stormAt(worldT(t));
  quad.material = finMat; renderer.setRenderTarget(null); renderer.render(quadScene, quadCam);
}
export function aimCamera(n) { const t = n / FPS; update(t); placeCamera(t); camera.updateProjectionMatrix(); }
export function setQuality(q) { quality = q; }
export { settings, THREE };
export const heroObj = hero, treeObj = tree;
