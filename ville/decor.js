// Décor de la ville, rendu « nuit urbaine » moderne : chaussée mouillée qui reflète les néons, brume basse, pluie fine,
// contours néon fins sur les bâtiments, fenêtres sobres, lampadaires avec halo, lueur (bloom), vignettage et grain léger.
// Tout ce qui se répète est dessiné par instances (une seule commande au processeur graphique par type d'objet).
import * as THREE from 'three';
import { Reflector } from 'three/addons/objects/Reflector.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const AVENUES = [{ r: 30, largeur: 3.4, lampes: 20 }, { r: 72, largeur: 4, lampes: 36 }];
function hasard(graine) { const x = Math.sin(graine * 12.9898) * 43758.5453; return x - Math.floor(x); }
function toileCanvas(taille, dessin) {
  const c = document.createElement('canvas');
  c.width = c.height = taille;
  dessin(c.getContext('2d'), taille);
  return new THREE.CanvasTexture(c);
}

// ---------------------------------------------------------------- ciel : noir en haut, lueur de ville à l'horizon
function ciel(scene) {
  const mat = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: { haut: { value: new THREE.Color('#020308') }, horizon: { value: new THREE.Color('#0b1120') }, lueur: { value: new THREE.Color('#3a2a4a') } },
    vertexShader: 'varying vec3 vP; void main(){ vP = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
    fragmentShader: `uniform vec3 haut; uniform vec3 horizon; uniform vec3 lueur; varying vec3 vP;
      void main(){ float h = max(vP.y, 0.0); vec3 c = mix(horizon, haut, pow(h, 0.45));
        c += lueur * pow(1.0 - h, 14.0) * 0.55; gl_FragColor = vec4(c, 1.0); }`,
  });
  const dome = new THREE.Mesh(new THREE.SphereGeometry(900, 32, 16), mat);
  dome.renderOrder = -1;
  dome.userData.decor = true;
  scene.add(dome);
}

// ---------------------------------------------------------------- chaussée mouillée : miroir + voile sombre troué de flaques
function solMouille(scene, rendu, etroit) {
  const voileAlpha = toileCanvas(1024, (x, n) => {
    x.fillStyle = '#fff'; x.fillRect(0, 0, n, n);
    const g = x.createRadialGradient(n / 2, n / 2, n * 0.05, n / 2, n / 2, n * 0.42);
    g.addColorStop(0, 'rgb(150,150,150)'); g.addColorStop(0.55, 'rgb(175,175,175)'); g.addColorStop(1, 'rgb(255,255,255)');
    x.fillStyle = g; x.fillRect(0, 0, n, n);
    x.globalCompositeOperation = 'darken';
    for (let i = 0; i < 260; i++) { // flaques : là où le voile s'ouvre, le reflet est plus net
      const a = hasard(i + 1) * Math.PI * 2, r = Math.sqrt(hasard(i + 7)) * n * 0.33;
      const px = n / 2 + Math.cos(a) * r, py = n / 2 + Math.sin(a) * r, t = 6 + hasard(i + 3) * 26;
      const f = x.createRadialGradient(px, py, 0, px, py, t * 1.6);
      f.addColorStop(0, 'rgb(70,70,70)'); f.addColorStop(1, 'rgba(255,255,255,0)');
      x.fillStyle = f; x.beginPath(); x.ellipse(px, py, t * 1.6, t, a, 0, Math.PI * 2); x.fill();
    }
  });
  if (!etroit) {
    const ratio = Math.min(devicePixelRatio, 1.5) * 0.5;
    const miroir = new Reflector(new THREE.PlaneGeometry(1400, 1400), {
      clipBias: 0.003, textureWidth: innerWidth * ratio, textureHeight: innerHeight * ratio, color: new THREE.Color('#8a93a6'),
    });
    miroir.rotation.x = -Math.PI / 2;
    miroir.userData.decor = true;
    scene.add(miroir);
  }
  const voile = new THREE.Mesh(new THREE.PlaneGeometry(1400, 1400), new THREE.MeshStandardMaterial({
    color: '#05070b', roughness: 0.55, metalness: 0.3, alphaMap: voileAlpha, transparent: !etroit, depthWrite: false,
  }));
  voile.rotation.x = -Math.PI / 2; voile.position.y = 0.03; voile.receiveShadow = true; voile.renderOrder = 1;
  voile.userData.decor = true;
  scene.add(voile);
}

// ---------------------------------------------------------------- avenues circulaires (asphalte mouillé, marquage discret)
function avenues(scene) {
  const bitume = new THREE.MeshStandardMaterial({ color: '#07090e', roughness: 0.45, metalness: 0.4, transparent: true, opacity: 0.6, depthWrite: false });
  const bord = new THREE.MeshStandardMaterial({ color: '#1a2130', roughness: 0.5, metalness: 0.5 });
  const peinture = new THREE.MeshBasicMaterial({ color: new THREE.Color('#9fb0cc').multiplyScalar(0.55) });
  for (const a of AVENUES) {
    const route = new THREE.Mesh(new THREE.RingGeometry(a.r - a.largeur / 2, a.r + a.largeur / 2, 160), bitume);
    route.rotation.x = -Math.PI / 2; route.position.y = 0.05; route.receiveShadow = true; route.renderOrder = 2; route.userData.decor = true; scene.add(route);
    for (const s of [-1, 1]) { // bordures fines
      const t = new THREE.Mesh(new THREE.RingGeometry(a.r + s * a.largeur / 2, a.r + s * (a.largeur / 2 + 0.25), 160), bord);
      t.rotation.x = -Math.PI / 2; t.position.y = 0.09; t.userData.decor = true; scene.add(t);
    }
    const n = Math.round((2 * Math.PI * a.r) / 3);
    const tirets = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.12, 1.3), peinture, n);
    const o = new THREE.Object3D();
    for (let i = 0; i < n; i++) {
      const ang = (i / n) * Math.PI * 2;
      o.position.set(Math.cos(ang) * a.r, 0.07, Math.sin(ang) * a.r);
      o.rotation.set(-Math.PI / 2, 0, -ang); o.updateMatrix(); tirets.setMatrixAt(i, o.matrix);
    }
    scene.add(tirets);
  }
}

// ---------------------------------------------------------------- lampadaires fins, tête lumineuse, cône de lumière dans la brume
function lampadaires(scene) {
  const total = AVENUES.reduce((s, a) => s + a.lampes, 0);
  const metal = new THREE.MeshStandardMaterial({ color: '#202634', metalness: 0.8, roughness: 0.35 });
  const mats = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.06, 0.1, 5.4, 8), metal, total);
  const tetes = new THREE.InstancedMesh(new THREE.BoxGeometry(0.9, 0.12, 0.28), new THREE.MeshBasicMaterial({ color: new THREE.Color('#ffd2a1').multiplyScalar(3) }), total);
  const degrade = toileCanvas(64, (x, n) => { const g = x.createLinearGradient(0, 0, 0, n); g.addColorStop(0, '#fff'); g.addColorStop(1, '#000'); x.fillStyle = g; x.fillRect(0, 0, n, n); });
  const cones = new THREE.InstancedMesh(new THREE.ConeGeometry(2.4, 5.2, 24, 1, true),
    new THREE.MeshBasicMaterial({ color: '#ffc58a', alphaMap: degrade, transparent: true, opacity: 0.075, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide }), total);
  const flaques = new THREE.InstancedMesh(new THREE.CircleGeometry(3, 24),
    new THREE.MeshBasicMaterial({ color: '#ffb877', transparent: true, opacity: 0.07, depthWrite: false, blending: THREE.AdditiveBlending }), total);
  const o = new THREE.Object3D();
  let i = 0;
  for (const a of AVENUES) {
    for (let k = 0; k < a.lampes; k++, i++) {
      const ang = (k / a.lampes) * Math.PI * 2 + 0.07, r = a.r + a.largeur / 2 + 0.8;
      const x = Math.cos(ang) * r, z = Math.sin(ang) * r;
      o.rotation.set(0, -ang, 0); o.position.set(x, 2.7, z); o.updateMatrix(); mats.setMatrixAt(i, o.matrix);
      o.position.set(x, 5.4, z); o.updateMatrix(); tetes.setMatrixAt(i, o.matrix);
      o.rotation.set(0, 0, 0); o.position.set(x, 2.75, z); o.updateMatrix(); cones.setMatrixAt(i, o.matrix);
      o.position.set(x, 0.1, z); o.rotation.set(-Math.PI / 2, 0, 0); o.updateMatrix(); flaques.setMatrixAt(i, o.matrix);
    }
  }
  cones.renderOrder = 5;
  scene.add(mats, tetes, cones, flaques);
}

// ---------------------------------------------------------------- fenêtres sobres (verre sombre, quelques bureaux allumés)
const GEO_FENETRE = new THREE.PlaneGeometry(0.42, 1.25);
const MAT_FENETRE = new THREE.MeshBasicMaterial({ color: '#ffffff' });
const TEINTES = [new THREE.Color('#ffd7a8').multiplyScalar(0.95), new THREE.Color('#bcd6ff').multiplyScalar(0.8),
  new THREE.Color('#5d6b86').multiplyScalar(0.4), new THREE.Color('#151b27'), new THREE.Color('#0c1018')];
const MAT_REBORD = new THREE.MeshStandardMaterial({ color: '#141924', roughness: 0.4, metalness: 0.7 });
const GEO_ANTENNE = new THREE.CylinderGeometry(0.04, 0.07, 3.2, 6);
const GEO_FEU = new THREE.SphereGeometry(0.14, 8, 6);
const MAT_FEU = new THREE.MeshBasicMaterial({ color: new THREE.Color('#ff3b3b').multiplyScalar(2.5) });

function fenetresSur(mesh) {
  const { width: l, height: h, depth: p } = mesh.geometry.parameters;
  if (h < 3.5 || Math.min(l, p) < 2.5 || mesh.material?.transparent) return;
  const places = [];
  const faces = [[l, p / 2, 0], [l, -p / 2, Math.PI], [p, l / 2, Math.PI / 2], [p, -l / 2, -Math.PI / 2]];
  for (const [larg, decal, rot] of faces) {
    const cols = Math.floor((larg - 0.8) / 0.95), rangs = Math.floor((h - 1.2) / 1.85);
    for (let c = 0; c < cols; c++) for (let r = 0; r < rangs; r++) {
      const u = -((cols - 1) * 0.95) / 2 + c * 0.95, v = -h / 2 + 1.25 + r * 1.85;
      places.push([u, v, decal, rot]);
    }
  }
  if (!places.length) return;
  const inst = new THREE.InstancedMesh(GEO_FENETRE, MAT_FENETRE, Math.min(places.length, 700));
  const o = new THREE.Object3D(), graine = mesh.id * 7.31;
  for (let i = 0; i < inst.count; i++) {
    const [u, v, d, rot] = places[i];
    o.rotation.set(0, rot, 0);
    const n = new THREE.Vector3(0, 0, 1).applyEuler(o.rotation);
    o.position.set(0, v, 0).addScaledVector(n, Math.abs(d) + 0.03).add(new THREE.Vector3(u, 0, 0).applyEuler(o.rotation));
    o.updateMatrix(); inst.setMatrixAt(i, o.matrix);
    // allumage par « bureaux » (groupes de 3 fenêtres voisines) pour un aspect plus réaliste
    const x = hasard(graine + Math.floor(i / 3) * 1.7);
    inst.setColorAt(i, TEINTES[x < 0.1 ? 0 : x < 0.17 ? 1 : x < 0.35 ? 2 : x < 0.7 ? 3 : 4]);
  }
  inst.userData.decor = true;
  mesh.add(inst);
  const toit = new THREE.Mesh(new THREE.BoxGeometry(l + 0.2, 0.25, p + 0.2), MAT_REBORD);
  toit.position.y = h / 2 + 0.12; toit.userData.aFenetres = toit.userData.decor = true; mesh.add(toit);
  if (h >= 7 && hasard(graine) > 0.35) {
    const bloc = new THREE.Mesh(new THREE.BoxGeometry(l * 0.35, 1.1, p * 0.35), MAT_REBORD);
    bloc.position.set(l * 0.18, h / 2 + 0.8, -p * 0.15); bloc.userData.aFenetres = bloc.userData.decor = true; mesh.add(bloc);
    const mat = new THREE.Mesh(GEO_ANTENNE, MAT_REBORD); mat.position.set(-l * 0.25, h / 2 + 1.8, p * 0.2); mat.userData.decor = true; mesh.add(mat);
    const feu = new THREE.Mesh(GEO_FEU, MAT_FEU); feu.position.set(-l * 0.25, h / 2 + 3.4, p * 0.2); feu.userData.decor = true; mesh.add(feu);
  }
}

// ---------------------------------------------------------------- contours néon fins (lignes d'architecture)
const NEON_NEUTRE = new THREE.Color('#4a6694');
const matsNeon = new Map();
function matNeon(couleur, fort) {
  const cle = couleur.getHexString() + fort;
  if (!matsNeon.has(cle)) matsNeon.set(cle, new THREE.LineBasicMaterial({ color: couleur.clone().multiplyScalar(fort ? 1.9 : 0.75), transparent: true, opacity: fort ? 0.9 : 0.55 }));
  return matsNeon.get(cle);
}
function dansRobot(o) { for (let p = o; p; p = p.parent) if (p.userData?.sansNeon) return true; return false; }
function neonSur(m) {
  const type = m.geometry?.type, par = m.geometry?.parameters || {};
  if (!['BoxGeometry', 'CylinderGeometry'].includes(type) || m.userData.decor || m.userData.sansContour || dansRobot(m)) return;
  if (type === 'BoxGeometry' && par.height < 1.4) return; // bandes et petits éléments : déjà lumineux
  if (type === 'CylinderGeometry' && par.radiusTop < 1 && par.radiusBottom < 1.3) return;
  const e = m.material?.emissive, fort = e && m.material.emissiveIntensity > 0.3 && (e.r + e.g + e.b) > 0.05;
  const lignes = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 32), matNeon(fort ? e : NEON_NEUTRE, !!fort));
  lignes.userData.decor = true;
  lignes.raycast = () => {};
  m.add(lignes);
}

function habiller(scene) {
  const a = [];
  scene.traverse((m) => { if (m.isMesh && !m.isInstancedMesh && !m.userData.habille && !m.userData.decor) a.push(m); });
  for (const m of a) {
    m.userData.habille = true;
    if (m.geometry?.type === 'BoxGeometry' && !m.userData.aFenetres && !dansRobot(m)) { m.userData.aFenetres = true; fenetresSur(m); }
    neonSur(m);
  }
}

// ---------------------------------------------------------------- pluie fine et brume basse
function pluie(scene) {
  const N = 1600, R = 190, HAUT = 130;
  const pos = new Float32Array(N * 6), vit = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    const a = Math.random() * Math.PI * 2, r = Math.sqrt(Math.random()) * R, y = Math.random() * HAUT, l = 1.6 + Math.random() * 1.6;
    const x = Math.cos(a) * r, z = Math.sin(a) * r;
    pos.set([x, y, z, x + 0.25, y + l, z + 0.1], i * 6);
    vit[i] = 55 + Math.random() * 25;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const lignes = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: '#8ea3c4', transparent: true, opacity: 0.28, depthWrite: false }));
  lignes.frustumCulled = false;
  lignes.userData.decor = true;
  lignes.raycast = () => {};
  scene.add(lignes);
  return (dt) => {
    for (let i = 0; i < N; i++) {
      const k = i * 6, d = vit[i] * dt;
      pos[k + 1] -= d; pos[k + 4] -= d; pos[k] -= d * 0.15; pos[k + 3] -= d * 0.15;
      if (pos[k + 1] < 0) { pos[k + 1] += HAUT; pos[k + 4] += HAUT; pos[k] += HAUT * 0.15; pos[k + 3] += HAUT * 0.15; }
    }
    g.attributes.position.needsUpdate = true;
  };
}
function brume(scene) {
  const dessin = (x, n) => {
    x.clearRect(0, 0, n, n);
    for (let i = 0; i < 90; i++) {
      const px = hasard(i + 11) * n, py = hasard(i + 29) * n, r = 30 + hasard(i + 5) * 90;
      for (const [dx, dy] of [[0, 0], [n, 0], [-n, 0], [0, n], [0, -n]]) { // raccord sans couture quand la texture se répète
        const g = x.createRadialGradient(px + dx, py + dy, 0, px + dx, py + dy, r);
        g.addColorStop(0, 'rgba(255,255,255,0.16)'); g.addColorStop(1, 'rgba(255,255,255,0)');
        x.fillStyle = g; x.fillRect(px + dx - r, py + dy - r, r * 2, r * 2);
      }
    }
  };
  const couches = [];
  for (const [y, op, c] of [[2.2, 0.28, '#4d5f86'], [7.5, 0.14, '#5a4f80']]) {
    const tex = toileCanvas(512, dessin);
    tex.wrapS = tex.wrapT = THREE.RepeatWrapping; tex.repeat.set(3, 3);
    const m = new THREE.Mesh(new THREE.PlaneGeometry(700, 700), new THREE.MeshBasicMaterial({ color: c, map: tex, transparent: true, opacity: op, depthWrite: false }));
    m.rotation.x = -Math.PI / 2; m.position.y = y; m.renderOrder = 6; m.userData.decor = true; m.raycast = () => {};
    scene.add(m); couches.push(m);
  }
  return (dt) => { couches.forEach((m, i) => { m.material.map.offset.x += dt * (0.004 + i * 0.003); m.material.map.offset.y += dt * 0.002; }); };
}

// ---------------------------------------------------------------- finition « cinéma » : vignettage + grain très léger
const Finition = {
  uniforms: { tDiffuse: { value: null }, temps: { value: 0 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
  fragmentShader: `uniform sampler2D tDiffuse; uniform float temps; varying vec2 vUv;
    float bruit(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)) + temps) * 43758.5453); }
    void main(){ vec4 c = texture2D(tDiffuse, vUv);
      float v = smoothstep(0.95, 0.35, distance(vUv, vec2(0.5)));
      c.rgb *= mix(0.55, 1.0, v);
      c.rgb += (bruit(vUv * 1000.0) - 0.5) * 0.012;
      gl_FragColor = c; }`,
};

export function embellir({ scene, rendu, camera, etroit }) {
  ciel(scene);
  solMouille(scene, rendu, etroit);
  avenues(scene);
  lampadaires(scene);
  habiller(scene);
  setInterval(() => habiller(scene), 3000); // les immeubles d'IA arrivent après le premier chargement (et grandissent)
  const animPluie = etroit ? null : pluie(scene);
  const animBrume = brume(scene);

  let composeur = null, finition = null;
  if (!etroit) { // lueur et finition seulement sur ordinateur : sur téléphone, rendu simple
    const cible = new THREE.WebGLRenderTarget(innerWidth, innerHeight, { type: THREE.HalfFloatType, samples: 4 }); // anticrénelage conservé
    composeur = new EffectComposer(rendu, cible);
    composeur.setPixelRatio(Math.min(devicePixelRatio, 1.5));
    composeur.addPass(new RenderPass(scene, camera));
    composeur.addPass(new UnrealBloomPass(new THREE.Vector2(innerWidth, innerHeight), 0.8, 0.55, 0.82));
    finition = new ShaderPass(Finition);
    composeur.addPass(finition);
    composeur.addPass(new OutputPass());
  }
  return {
    rendre(dt = 0.016, t = 0) {
      if (animPluie) animPluie(dt);
      animBrume(dt);
      if (finition) finition.uniforms.temps.value = t % 100;
      composeur ? composeur.render() : rendu.render(scene, camera);
    },
    taille() { if (composeur) composeur.setSize(innerWidth, innerHeight); },
  };
}
