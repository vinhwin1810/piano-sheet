// The piano. On the front page it plays the background music, and scrolling moves the music along. Below a sheet it plays that piece.
// It is one piano, only the camera moves. Touching a key makes it sound. Unit of length: 1 = the width of a white key.
import * as THREE from "./vendor/three/three.module.min.js";

const WHITE = 6.3, BLACK = 4.05, SPEED = 2.5, FELT = 0.86; // FELT: top of the felt strip, where a falling note meets its key
const LOOKS = {
  dark: { page: 0x0b0d10, white: 0xdfe4ea, black: 0x0a0b0d, body: 0x0c0e11, shine: 0.84, env: 0.42, sun: 2.0, fill: 0.08, right: 0xff6b45, left: 0x78a6ff, exposure: 1.0 },
  light: { page: 0xe8ebee, white: 0xfbfbf9, black: 0x15171b, body: 0xf3f5f7, shine: 0.76, env: 0.8, sun: 1.5, fill: 0.55, right: 0xe04a22, left: 0x2f66d8, exposure: 1.02 },
};
// Below the sheet it is always a black piano. Light or dark only changes the lamps in the room.
const UNDER = {
  dark: { white: 0xf1eee8, black: 0x070708, body: 0x060607, shine: 0.84, env: 0.4, sun: 2.5, fill: 0, exposure: 1.0 },
  light: { white: 0xf8f6f1, black: 0x09090b, body: 0x090a0c, shine: 0.84, env: 0.56, sun: 2.6, fill: 0.1, exposure: 1.0 },
};
const isBlack = (p) => [1, 3, 6, 8, 10].includes(p % 12);

const spot = {}, own = {}; // where each key sits, and a slightly different shade for each, as on a real piano
{
  let white = 0;
  const lean = { 1: -0.09, 3: 0.09, 6: -0.12, 8: 0, 10: 0.12 };
  for (let p = 21; p <= 108; p++) {
    own[p] = 1 - 0.045 * ((p * 0.618034 * p) % 1);
    spot[p] = isBlack(p) ? white - 26 + lean[p % 12] : white++ - 25.5;
  }
}

function box(width, height, length, round, top = width, steps = 1) {
  const w = width / 2 - round, t = top / 2 - round, shape = new THREE.Shape();
  shape.moveTo(-w, 0);
  shape.lineTo(w, 0);
  shape.lineTo(t, height - round * 2);
  shape.quadraticCurveTo(t, height - round, t - round, height - round);
  shape.lineTo(-t + round, height - round);
  shape.quadraticCurveTo(-t, height - round, -t, height - round * 2);
  shape.closePath();
  const g = new THREE.ExtrudeGeometry(shape, {
    depth: length - round * 2, steps, bevelEnabled: true, bevelSize: round, bevelThickness: round, bevelSegments: 3, curveSegments: 3,
  });
  g.translate(0, 0, round);
  return g;
}

// Hidden corners are dark: painted into the shape of the key. The top is slightly curved, as on a real key, so that light runs along
// the key instead of filling its whole face.
function weather(g, shade, crown) {
  const at = g.attributes.position, up = g.attributes.normal, tone = new Float32Array(at.count * 3), n = new THREE.Vector3();
  for (let k = 0; k < at.count; k++) {
    const x = at.getX(k), y = at.getY(k), z = at.getZ(k);
    tone.fill(shade(x, y, z), k * 3, k * 3 + 3);
    if (up.getY(k) > 0.95) { n.set(...crown(x, z)).normalize(); up.setXYZ(k, n.x, n.y, n.z); }
  }
  g.setAttribute("color", new THREE.BufferAttribute(tone, 3));
}
const ramp = (a, b, v) => { const t = Math.max(0, Math.min(1, (v - a) / (b - a))); return t * t * (3 - 2 * t); };

function studio(renderer, under) { // a few soft lamps, so that the lacquer has something to reflect
  const room = new THREE.Scene();
  const lamp = (w, h, x, y, z, power) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color().setScalar(power), side: THREE.DoubleSide }));
    m.position.set(x, y, z);
    m.lookAt(0, 0, 0);
    room.add(m);
  };
  room.background = new THREE.Color(0x24272c);
  lamp(16, 5, -5, 11, 3, 7);
  lamp(3, 12, 13, 4, 5, 3.4);
  lamp(3, 12, -14, 3, -3, 2);
  lamp(20, 1.2, 0, 5, 14, 2.4);
  if (under) { // close up: a tall, narrow window ahead, reflected as a long streak on every black key
    room.background.set(0x15161a);
    lamp(2.4, 17, -1.5, 10, -9, 9);
    lamp(30, 9, 0, 15, 2, 3.2);
  } else { // the gleam on the black keys, seen from the player's seat
    lamp(22, 2.6, 3, 9, -10, 3);
    lamp(2.4, 17, -1.5, 10, -9, 7);
  }
  const maker = new THREE.PMREMGenerator(renderer);
  const map = maker.fromScene(room, 0.03).texture;
  maker.dispose();
  return map;
}

export function openStage(canvas, { strike, ended, calm }) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(30, 1, 1, 200);
  const rooms = [studio(renderer), null]; // the room of the front page, the room below the sheet
  scene.environment = rooms[0];

  const sun = new THREE.DirectionalLight(0xffffff, 2);
  sun.castShadow = true;
  sun.shadow.mapSize.set(innerWidth < 700 ? 1024 : 2048, 512);
  sun.shadow.bias = -0.0006;
  sun.shadow.normalBias = 0.02;
  const fill = new THREE.AmbientLight(0xffffff, 0.2);
  scene.add(sun, sun.target, fill);

  /* Keys */
  const ivory = new THREE.MeshPhysicalMaterial({ roughness: 0.34, clearcoat: 0.55, clearcoatRoughness: 0.18, vertexColors: true });
  const ebony = new THREE.MeshPhysicalMaterial({ roughness: 0.38, clearcoat: 1, clearcoatRoughness: 0.14, vertexColors: true });
  const whiteShape = box(0.965, 1.0, WHITE, 0.05, 0.965, 12);
  whiteShape.translate(0, -1.0, 0);
  weather(whiteShape, (x, y, z) => (0.3 + 0.58 * ramp(0, 1.9, z) + 0.12 * ramp(1.9, WHITE, z)) * (1 - 0.62 * ramp(-0.06, -0.75, y)),
    (x, z) => [x * 0.05, 1, (z / WHITE - 0.45) * 0.07]);
  const blackShape = box(0.6, 0.72, BLACK, 0.055, 0.46, 6);
  { // the front of a black key slopes down
    const at = blackShape.attributes.position;
    for (let k = 0; k < at.count; k++) if (at.getZ(k) > BLACK / 2) at.setZ(k, at.getZ(k) - Math.max(0, at.getY(k)) * 0.5);
    blackShape.translate(0, -0.12, 0);
    blackShape.computeVertexNormals();
    weather(blackShape, (x, y) => 0.45 + 0.55 * ramp(0, 0.5, y), (x, z) => [x * 1.5, 1, (z / BLACK - 0.5) * 0.16]);
  }
  const whites = [], blacks = [], place = {};
  for (let p = 21; p <= 108; p++) { const list = isBlack(p) ? blacks : whites; place[p] = list.length; list.push(p); }
  const makeKeys = (shape, material, list) => {
    const m = new THREE.InstancedMesh(shape, material, list.length);
    m.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    m.castShadow = m.receiveShadow = true;
    m.frustumCulled = false;
    return m;
  };
  const real = [makeKeys(whiteShape, ivory, whites), makeKeys(blackShape, ebony, blacks)];
  const ghost = [makeKeys(whiteShape, ivory, whites), makeKeys(blackShape, ebony, blacks)]; // the reflection in the lacquer
  const mirror = new THREE.Group();
  mirror.scale.z = -1;
  for (const m of ghost) { m.castShadow = m.receiveShadow = false; mirror.add(m); }
  scene.add(...real, mirror);

  /* Body */
  const lacquer = new THREE.MeshPhysicalMaterial({ roughness: 0.16, clearcoat: 1, clearcoatRoughness: 0.05, transparent: true, vertexColors: true });
  const board = new THREE.Mesh(new THREE.PlaneGeometry(120, 40, 1, 80), lacquer), veil = new Float32Array(board.geometry.attributes.position.count * 4).fill(1);
  board.geometry.setAttribute("color", new THREE.BufferAttribute(veil, 4)); // the fourth number: how solid the board is, the more solid the less it reflects
  board.position.set(0, 20 - 1.2, 0);
  const behind = new THREE.Mesh(new THREE.PlaneGeometry(140, 60), new THREE.MeshBasicMaterial({ toneMapped: false })); // the same colour as the page
  behind.position.set(0, 10, -7.5);
  const wood = new THREE.MeshPhysicalMaterial({ clearcoat: 0.12, clearcoatRoughness: 0.08 });
  const rail = new THREE.Mesh(box(120, 9, 1.5, 0.16), wood);
  rail.position.set(0, -9.35, WHITE + 0.14);
  const ends = [-1, 1].map((side) => {
    const m = new THREE.Mesh(box(6, 2.1, WHITE + 1.5, 0.2), wood);
    m.position.set(side * 29.15, -1.7, 0);
    return m;
  });
  const felt = new THREE.Mesh(box(52.2, 0.24, 0.26, 0.07), new THREE.MeshStandardMaterial({ roughness: 1 })); // one long strip that the black keys go under
  felt.position.set(0, FELT - 0.24, 0);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(52, WHITE), new THREE.MeshBasicMaterial({ color: 0x050506 }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, -0.96, WHITE / 2);
  for (const m of [rail, felt, ...ends]) m.castShadow = m.receiveShadow = true;
  scene.add(behind, board, rail, ...ends, felt, floor);

  /* Falling notes */
  const MANY = 320, strip = new THREE.InstancedBufferGeometry();
  strip.setAttribute("position", new THREE.BufferAttribute(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]), 3));
  strip.setIndex([0, 1, 2, 0, 2, 3]);
  const shape = new THREE.InstancedBufferAttribute(new Float32Array(MANY * 4), 4).setUsage(THREE.DynamicDrawUsage);
  const look = new THREE.InstancedBufferAttribute(new Float32Array(MANY * 2), 2).setUsage(THREE.DynamicDrawUsage);
  strip.setAttribute("shape", shape); // x, bottom, width, height
  strip.setAttribute("look", look);   // hand, sounding now
  const paint = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false,
    uniforms: { right: { value: new THREE.Color() }, left: { value: new THREE.Color() }, base: { value: FELT }, top: { value: 12 } },
    vertexShader: `attribute vec4 shape; attribute vec2 look; varying vec2 at; varying vec2 size; varying vec2 mood; varying float up;
      void main() { size = shape.zw; at = (position.xy - 0.5) * size; mood = look; up = shape.y + position.y * shape.w;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(shape.x + at.x, up, 0.06, 1.0); }`,
    fragmentShader: `uniform vec3 right, left; uniform float base, top; varying vec2 at; varying vec2 size; varying vec2 mood; varying float up;
      void main() { if (up < base) discard;
        vec2 q = abs(at) - size * 0.5 + 0.16; float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - 0.16;
        float soft = fwidth(d); float a = 1.0 - smoothstep(-soft, soft, d);
        vec3 c = mix(right, left, mood.x); float rim = smoothstep(-0.1, -0.02, d);
        c = mix(c, vec3(1.0), 0.16 * rim + 0.22 * mood.y);
        a *= 1.0 - smoothstep(top * 0.35, top, up); gl_FragColor = vec4(c, a * (0.86 + 0.14 * mood.y));
        #include <colorspace_fragment>
      }`,
  });
  const ribbons = new THREE.Mesh(strip, paint);
  ribbons.frustumCulled = false;
  ribbons.renderOrder = 3;
  scene.add(ribbons);

  /* State */
  const down = new Float32Array(128), hand = new Uint8Array(128), touched = new Map();
  let notes = [], longest = 1, length = 1, time = 0, sound = false, theme = LOOKS.dark, mood = "dark";
  let running = false, wanted = false, shown = true, turnId = 0, last = 0, centre = 0, scroll = 0, push = 0, wide = 14, tint = {};
  let dock = false, awake = false, goal = 0, zoom = 14, reach = [-6, 6]; // when it sits below the sheet
  const matrix = new THREE.Matrix4(), turn = new THREE.Matrix4(), colour = new THREE.Color();

  function firstAfter(t) {
    let a = 0, b = notes.length;
    while (a < b) { const m = (a + b) >> 1; if (notes[m][0] < t) a = m + 1; else b = m; }
    return a;
  }

  function setKeys(step) {
    const goal = new Float32Array(128);
    for (let k = firstAfter(time - longest); k < notes.length && notes[k][0] <= time; k++) {
      const [start, len, pitch, , side] = notes[k];
      // The key comes up shortly before the same note is played again.
      if (time < start + Math.max(0.09, len - 0.05)) { goal[pitch] = 1; hand[pitch] = side; }
    }
    for (const [pitch, until] of touched) { if (last < until) { goal[pitch] = 1; hand[pitch] = 0; } else touched.delete(pitch); }
    let moving = touched.size > 0;
    for (let p = 21; p <= 108; p++) {
      if (Math.abs(goal[p] - down[p]) > 0.002) moving = true; else down[p] = goal[p];
      const now = down[p] += (goal[p] - down[p]) * (step >= 1 ? 1 : Math.min(1, step * (goal[p] ? 34 : 15)));
      const dark = isBlack(p), k = place[p], list = dark ? 1 : 0;
      const pivot = -2.2, angle = now * (dark ? 0.052 : 0.046);
      matrix.makeTranslation(spot[p], 0, pivot).multiply(turn.makeRotationX(angle)).multiply(turn.makeTranslation(0, dark ? 0.02 : 0, -pivot + 0.03));
      colour.copy(dark ? tint.black : tint.white).multiplyScalar(own[p]).lerp(hand[p] ? tint.left : tint.right, now * (dark ? 0.92 : 0.8));
      for (const m of [real[list], ghost[list]]) { m.setMatrixAt(k, matrix); m.setColorAt(k, colour); }
    }
    for (const m of [...real, ...ghost]) { m.instanceMatrix.needsUpdate = true; m.instanceColor.needsUpdate = true; }
    return moving;
  }

  function setRibbons() {
    let k = 0;
    const s = shape.array, l = look.array, view = paint.uniforms.top.value / SPEED;
    for (let n = firstAfter(time - longest); n < notes.length && notes[n][0] < time + view && k < MANY; n++) {
      const [start, len, pitch, , side] = notes[n];
      if (start + len < time) continue;
      const tall = Math.max(len - 0.05, 0.14) * SPEED;
      s.set([spot[pitch], FELT + (start - time) * SPEED, isBlack(pitch) ? 0.56 : 0.84, tall], k * 4);
      l.set([side, start <= time ? 1 : 0], k * 2);
      k++;
    }
    strip.instanceCount = k;
    shape.needsUpdate = look.needsUpdate = true;
  }

  function aim(step) {
    let sum = 0, weight = 0;
    for (let n = firstAfter(time - 0.6); n < notes.length && notes[n][0] < time + 2.6; n++) {
      const w = notes[n][3] * (notes[n][4] ? 0.55 : 1);
      sum += spot[notes[n][2]] * w;
      weight += w;
    }
    const edge = Math.max(0, 27 - wide / 2);
    const goal = weight ? Math.max(-edge, Math.min(edge, sum / weight)) : centre;
    centre += (goal - centre) * Math.min(1, step * 0.7);
    const p = Math.max(0, Math.min(1, scroll));
    const lift = THREE.MathUtils.degToRad(47 - 25 * p), far = wide / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.aspect) * (1 - 0.16 * p);
    const high = camera.userData.high;
    camera.position.set(centre, high + Math.sin(lift) * far, 2.6 + Math.cos(lift) * far);
    camera.lookAt(centre, high, 2.6);
    light();
  }
  function light() {
    if (dock) sun.position.set(centre - 11, 12.5, 0.5); else sun.position.set(centre - 9, 17, 7); // a lower lamp below the sheet, so that the black keys throw a clear shadow
    sun.target.position.set(centre, 0, 2.5);
  }

  // Below the sheet the camera keeps still. It moves only when a hand leaves the picture, and steps back only when the hands are far apart.
  function follow(step) {
    let low = Infinity, high = -Infinity;
    for (let n = firstAfter(time - longest); n < notes.length && notes[n][0] < time + 1; n++) {
      if (notes[n][0] + notes[n][1] < time) continue;
      low = Math.min(low, spot[notes[n][2]]);
      high = Math.max(high, spot[notes[n][2]]);
    }
    const need = Math.max(wide, high - low + 2.4), ease = calm() ? 1 : Math.min(1, step * 3);
    const zoomed = need > zoom || need < zoom - 4 ? need : zoom; // slow to come closer again, so that it does not go back and forth
    if (high >= low) goal = Math.max(high + 1.2 - zoomed / 2, Math.min(low - 1.2 + zoomed / 2, goal));
    const edge = Math.max(0, 26.7 - zoomed / 2);
    goal = Math.max(-edge, Math.min(edge, goal));
    const moving = Math.abs(goal - centre) > 0.01 || Math.abs(zoomed - zoom) > 0.01;
    centre = moving ? centre + (goal - centre) * ease : goal;
    zoom = moving ? zoom + (zoomed - zoom) * ease : zoomed;

    // Tilted just enough to show the whole key, from the red felt to the front edge.
    const tall = zoom / camera.aspect, rad = THREE.MathUtils.degToRad;
    const lift = Math.max(rad(30), Math.min(rad(63), Math.asin(Math.min(1, tall / 7.45)) - 0.225));
    const far = tall / (2 * Math.tan(rad(camera.fov / 2))), low0 = -0.45 * Math.cos(lift) - (WHITE + 0.75) * Math.sin(lift); // the lower edge of the picture
    const aim = (low0 + tall / 2) / -Math.sin(lift); // the point on the keys that is in the middle of the picture
    camera.position.set(centre, Math.sin(lift) * far, aim + Math.cos(lift) * far);
    camera.near = far - 30;
    camera.far = far + 40;
    camera.updateProjectionMatrix();
    camera.lookAt(centre, 0, aim);
    light();
    return moving;
  }

  function wake() {
    if (awake || !dock) return;
    awake = true;
    last = performance.now();
    requestAnimationFrame(rest);
  }
  function rest(now) { // draws only while something moves, so that a phone does not get hot
    pace((now - last) / 1000);
    const gone = Math.max(0.001, Math.min(0.06, (now - last) / 1000));
    last = now;
    awake = dock && draw(calm() ? 1 : gone, false);
    if (awake) requestAnimationFrame(rest);
  }

  function shade(across) { // the shadow camera lies along the keyboard and fits what can be seen
    light();
    const c = sun.shadow.camera, d = sun.position.clone().sub(sun.target.position), seen = new THREE.Box3(), v = new THREE.Vector3();
    c.up.set(0, d.z, -d.y);
    c.position.copy(sun.position);
    c.lookAt(sun.target.position);
    c.updateMatrixWorld();
    for (const x of [-0.6, 0.6]) for (const y of [-1, 1]) for (const z of [-0.5, WHITE + 1.5])
      seen.expandByPoint(v.set(centre + x * across, y, z).applyMatrix4(c.matrixWorldInverse));
    Object.assign(c, { left: seen.min.x, right: seen.max.x, bottom: seen.min.y, top: seen.max.y, near: 0.5, far: 2 - seen.min.z });
    c.updateProjectionMatrix();
    sun.shadow.radius = Math.min(3.5, 0.12 * sun.shadow.mapSize.x / (seen.max.x - seen.min.x));
  }

  // A slow device gets fewer pixels, then no shadows, as long as the movement stays smooth.
  const LEVELS = [2, 1.5, 1.15, 1];
  let level = 0, frames = 0, spent = 0;
  const grain = () => dock && !level ? Math.max(2, Math.min(devicePixelRatio || 1, 3)) : Math.min(devicePixelRatio || 1, LEVELS[level]); // the picture below the sheet is small, so it can be finer
  function pace(gap) {
    if (gap > 0.25) return; // just back from another tab
    spent += gap;
    if (++frames < 50) return;
    const slow = spent / frames > 1 / 43;
    frames = spent = 0;
    if (!slow || level === LEVELS.length - 1) return;
    level++;
    if (level > 1) sun.castShadow = false;
    renderer.setPixelRatio(grain());
  }

  const still = () => calm() && !sound; // for people who asked for less motion the piano stands still, and with music on only the keys move
  function step(now) {
    if (!running) return;
    if (still()) { running = false; draw(1); return; }
    pace((now - last) / 1000);
    const gone = Math.min(sound ? 0.25 : 0.06, (now - last) / 1000); // with music on, time has to be right even when drawing is slow
    last = now;
    const before = time;
    time += gone + (sound ? 0 : push);
    push *= 0.82;
    if (Math.abs(push) < 0.0005) push = 0;
    if (sound) for (let n = firstAfter(before); n < notes.length && notes[n][0] < time; n++) strike(notes[n][2], notes[n][3], notes[n][1]);
    if (time > length + 1) { time = -1; ended(); }
    if (time < -1.5) time = -1.5;
    if (shown) draw(gone);
    turnId = requestAnimationFrame(step);
  }

  function draw(gone, always = true) {
    const panned = dock ? follow(gone) : aim(gone), pressed = setKeys(gone);
    if (!dock) setRibbons();
    ribbons.visible = !dock && !(calm() && sound);
    if (always || panned || pressed) renderer.render(scene, camera);
    return panned || pressed;
  }

  const ray = new THREE.Raycaster();
  function keyAt(x, y) {
    const r = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((x - r.left) / r.width * 2 - 1, 1 - (y - r.top) / r.height * 2), camera);
    for (const m of real) m.computeBoundingSphere();
    const hit = ray.intersectObjects(real, false)[0];
    return hit && (hit.object === real[0] ? whites : blacks)[hit.instanceId];
  }

  return {
    keyAt,
    touch(pitch) {
      touched.set(pitch, performance.now() + 260);
      hand[pitch] = 0;
      if (dock) wake(); else if (calm()) { last = performance.now(); down[pitch] = 1; draw(1); }
    },
    play(list, from = 0) {
      notes = list;
      longest = Math.max(1, ...list.map((n) => n[1]));
      length = list.length ? list.at(-1)[0] + list.at(-1)[1] : 1;
      time = from;
      if (dock) {
        const used = list.map((n) => spot[n[2]]);
        reach = list.length ? [Math.min(...used), Math.max(...used)] : [-6, 6];
        this.resize();
      } else if (calm()) draw(1);
    },
    at(second) { if (second !== time) { time = second; wake(); } }, // below the sheet the player decides what time it is
    place(under) { // on the front page, or below the sheet
      dock = under;
      notes = [];
      touched.clear();
      scene.environment = rooms[+dock] ??= studio(renderer, true);
      this.theme(mood);
    },
    sound(on) {
      sound = on;
      if (on) { time = Math.max(-0.6, (notes[0]?.[0] ?? 0) - 1.2); if (wanted) this.run(true, shown); }
    },
    scroll(part, moved) { scroll = part; push = Math.max(-0.09, Math.min(0.12, push + moved * 0.00055)); if (still()) draw(1); },
    theme(name) {
      mood = name;
      theme = dock ? { ...LOOKS[name], ...UNDER[name] } : LOOKS[name];
      tint = Object.fromEntries(["white", "black", "right", "left"].map((k) => [k, new THREE.Color(theme[k])]));
      paint.uniforms.right.value.copy(tint.right);
      paint.uniforms.left.value.copy(tint.left);
      lacquer.color.set(theme.body);
      for (let k = 3; k < veil.length; k += 4) { // the reflection fades upwards, or it would look like a second row of keys
        const high = board.geometry.attributes.position.getY((k - 3) / 4) + board.position.y;
        veil[k] = high < 0.5 ? 1 : theme.shine + (0.98 - theme.shine) * ramp(0.8, dock ? 3.4 : 5.6, high);
      }
      board.geometry.attributes.color.needsUpdate = true;
      wood.color.set(theme.body);
      if (dock) felt.material.color.set(0x74101c); else felt.material.color.set(theme.right).multiplyScalar(0.62);
      behind.material.color.set(dock ? theme.body : theme.page);
      scene.environmentIntensity = theme.env;
      sun.intensity = theme.sun;
      sun.color.set(dock ? 0xfff4e6 : 0xffffff);
      wood.roughness = dock ? 0.62 : 0.4;
      fill.intensity = theme.fill;
      renderer.toneMappingExposure = theme.exposure;
      draw(1);
    },
    resize() {
      const w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      renderer.setPixelRatio(grain());
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      if (dock) { // a computer shows all 88 keys or as many as the piece needs; a phone keeps the keys large and follows the hands
        const used = reach[1] - reach[0] + 3;
        wide = w / 53.4 > 21 ? 53.4 : Math.max(w / 34, Math.min(used, w / 15));
        zoom = wide;
        goal = centre = (reach[0] + reach[1]) / 2;
        camera.fov = 2 * THREE.MathUtils.radToDeg(Math.atan(0.3 / camera.aspect)); // always the same angle across, so that a wide picture has as much depth as a narrow one
        shade(wide);
        draw(1);
        return;
      }
      wide = Math.max(12.5, Math.min(38, w / 31));
      camera.fov = w < 700 ? 34 : 24;
      const tall = wide / camera.aspect; // room above for the falling notes
      camera.userData.high = Math.max(0, tall * 0.5 - (w < 700 ? 4.5 : 3.4)) * (w < 700 ? 0.92 : 1.02);
      paint.uniforms.top.value = tall * 1.15;
      camera.near = 1;
      camera.far = 200;
      camera.updateProjectionMatrix();
      shade(wide);
      draw(1);
    },
    run(on, seen = true) { // for the front page only; below the sheet it draws when something changes
      shown = seen;
      wanted = on;
      if (on === running) return;
      running = on && !still();
      cancelAnimationFrame(turnId);
      last = performance.now();
      if (running) turnId = requestAnimationFrame(step); else if (on) draw(1);
    },
  };
}
