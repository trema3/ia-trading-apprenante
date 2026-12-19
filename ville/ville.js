// Ville des agents — visualisation 3D en direct de l'orchestrateur (three.js).
// Bâtiments = OmniRoute, quartier des agents, immeubles des fournisseurs d'IA (un étage par modèle).
// Robots = agents. Rayons = appels de modèles en cours. Tout arrive en direct par /api/direct.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { embellir } from './decor.js';

const JETON = document.body.dataset.jeton;
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const heure = (t) => new Date((t || Date.now() / 1000) * 1000).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const nb = (x, d = 2) => (x == null || isNaN(x)) ? '—' : Number(x).toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });

async function api(chemin, corps) {
  const r = await fetch(chemin, {
    method: corps ? 'POST' : 'GET',
    headers: { 'X-Jeton': JETON, 'Content-Type': 'application/json' },
    body: corps ? JSON.stringify(corps) : undefined,
  });
  if (r.status === 403) {
    // L'orchestrateur a redémarré : son jeton a changé. On recharge la page (une fois toutes les 15 s au plus).
    let dernier = 0;
    try { dernier = +sessionStorage.getItem('rechargement') || 0; } catch (e) { /* stockage indisponible */ }
    if (Date.now() - dernier > 15000) {
      try { sessionStorage.setItem('rechargement', String(Date.now())); } catch (e) { /* idem */ }
      location.reload();
    }
    throw new Error('jeton périmé');
  }
  const d = await r.json().catch(() => null);
  if (d === null || (!r.ok && d.ok === undefined)) throw new Error((d && d.erreur) || `erreur HTTP ${r.status}`);
  return d;
}
const quand = (iso) => iso ? new Date(iso).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '';
const ETROIT = matchMedia('(max-width: 900px)').matches;
const CALME = matchMedia('(prefers-reduced-motion: reduce)').matches;

// ---------------------------------------------------------------- couleurs et rôles
const AGENTS = {
  chef:       { nom: "Chef d'orchestre", couleur: '#e8ecf4', role: "Décide qui travaille et quand : débats, vidéos, évaluations, commandes de la ville." },
  analyste:   { nom: 'Analyste vidéo', couleur: '#4cc3ff', role: "Regarde les vidéos (images, sous-titres ou son) et en tire une fiche structurée." },
  haussier:   { nom: 'Avocat haussier', couleur: '#3ddc84', role: "Défend le meilleur dossier pour ACHETER, puis réplique au baissier." },
  baissier:   { nom: 'Avocat baissier', couleur: '#ff5c6c', role: "Défend le meilleur dossier pour NE PAS acheter, puis réplique au haussier." },
  juge:       { nom: 'Juge', couleur: '#ffc94d', role: "Pèse les preuves, les souvenirs et les statistiques, puis tranche : ACHAT, ATTENDRE ou SORTIR." },
  evaluateur: { nom: 'Évaluateur', couleur: '#b48cff', role: "Compare chaque signal et chaque analyse aux vrais prix, et en tire des leçons." },
  archiviste: { nom: 'Archiviste', couleur: '#5ef0d4', role: "Range chaque souvenir dans la mémoire vectorielle et retrouve les situations ressemblantes." },
  signaux:    { nom: 'Facteur des signaux', couleur: '#ff9f43', role: "Met en forme les signaux au format de l'API Binance (jamais envoyés) avec les garde-fous du code." },
  flux:       { nom: 'Vigie Binance', couleur: '#f0b90b', role: "Écoute le prix en direct (WebSocket public Binance) et donne l'alerte si le marché bouge fort." },
};
const COUL_FOURNISSEUR = { gemini: '#4f8cff', nvidia: '#76b900', mistral: '#ff7000', groq: '#f55036', cerebras: '#e8a33d',
  sambanova: '#ee7624', cohere: '#5fbf9f', openrouter: '#8a8aff', deepseek: '#4d6bfe', ovh: '#00b5e2', zai: '#8b5cf6',
  'cloudflare-ai': '#f38020', local: '#fa520f' };
// Fournisseurs appelés en direct, gratuits et SANS clé (pas de connexion OmniRoute à vérifier).
const SANS_CLE = new Set(['ovh', 'local']);
const NOMS_FOURNISSEUR = { local: 'MISTRAL SUR TON PC', ovh: 'OVHCLOUD' };
const COUL_STATUT = { ok: '#4ade80', cle: '#94a3b8', libre: '#38bdf8', sature: '#f59e0b', cle_refusee: '#ef4444', erreur: '#ef4444',
  modele_inconnu: '#a855f7', reponse_illisible: '#f59e0b', sans_credit: '#d946ef', sans_cle: '#334155' };
const NOM_STATUT = { ok: 'répond', cle: 'clé présente', libre: 'gratuit sans clé', sature: 'saturé / en pause', cle_refusee: 'clé refusée',
  erreur: 'erreur', modele_inconnu: 'modèle inconnu', reponse_illisible: 'réponse illisible', reponse_incomplete: 'réponse incomplète',
  sans_credit: 'sans crédit (payant)', sans_cle: 'pas de clé' };

// ---------------------------------------------------------------- moteur 3D
const conteneur = $('#scene');
const rendu = new THREE.WebGLRenderer({ antialias: true });
rendu.setPixelRatio(Math.min(devicePixelRatio, ETROIT ? 1.5 : 2));
rendu.setSize(innerWidth, innerHeight);
rendu.shadowMap.enabled = !ETROIT; // sur téléphone : pas d'ombres, pour rester fluide
rendu.shadowMap.type = THREE.PCFSoftShadowMap;
rendu.toneMapping = THREE.ACESFilmicToneMapping;
rendu.toneMappingExposure = 1.05;
conteneur.appendChild(rendu.domElement);
const etiquettes = new CSS2DRenderer();
etiquettes.setSize(innerWidth, innerHeight);
Object.assign(etiquettes.domElement.style, { position: 'absolute', top: '0', pointerEvents: 'none' });
conteneur.appendChild(etiquettes.domElement);

// Nuit urbaine : ciel presque noir, brume bleutée qui avale le lointain (le sol mouillé et la lueur sont dans decor.js).
const scene = new THREE.Scene();
scene.background = new THREE.Color('#05070c');
scene.fog = new THREE.FogExp2('#0a0f1a', 0.0042);
const camera = new THREE.PerspectiveCamera(40, innerWidth / innerHeight, 0.5, 1200);
camera.position.set(150, 60, 168); // angle bas, façon plan de cinéma
const controles = new OrbitControls(camera, rendu.domElement);
controles.target.set(0, 12, 0);
controles.enableDamping = true;
controles.dampingFactor = 0.06;
controles.maxPolarAngle = 1.45;
controles.minDistance = 25;
controles.maxDistance = 340;
controles.autoRotateSpeed = 0.35;

scene.add(new THREE.HemisphereLight('#5b6f9c', '#05070c', 0.35));
const lune = new THREE.DirectionalLight('#a9bbff', 0.9);
lune.position.set(-80, 140, 60);
lune.castShadow = true;
lune.shadow.mapSize.set(2048, 2048);
lune.shadow.radius = 6;
lune.shadow.bias = -0.0004;
Object.assign(lune.shadow.camera, { left: -150, right: 150, top: 150, bottom: -150, near: 10, far: 400 });
scene.add(lune);
const contre = new THREE.DirectionalLight('#ff9a5c', 0.35); // contre-jour chaud : détache les silhouettes
contre.position.set(120, 40, -140);
scene.add(contre);

// étoiles discrètes (le sol est créé par decor.js : chaussée mouillée qui reflète les néons)
{
  const g = new THREE.BufferGeometry();
  const p = [];
  for (let i = 0; i < 500; i++) {
    const t = Math.random() * Math.PI * 2, u = Math.random() * 0.45 + 0.12, r = 620;
    p.push(r * Math.cos(t) * Math.cos(u), r * Math.sin(u), r * Math.sin(t) * Math.cos(u));
  }
  g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3));
  scene.add(new THREE.Points(g, new THREE.PointsMaterial({ color: '#8fa3d6', size: 1, sizeAttenuation: false, fog: false, transparent: true, opacity: 0.55 })));
}

const cliquables = [];
// Matériaux « verre et métal sombre » : la couleur d'origine est assombrie, l'identité passe par les néons fins.
const SOMBRE = new THREE.Color('#0a0d14');
function mat(couleur, emissif = '#000000', intensite = 0, extra = {}) {
  const c = new THREE.Color(couleur).lerp(SOMBRE, 0.62);
  return new THREE.MeshPhysicalMaterial({ color: c, emissive: emissif, emissiveIntensity: intensite, roughness: 0.34, metalness: 0.7,
    clearcoat: 0.6, clearcoatRoughness: 0.25, ...extra });
}
function place(o, x, y, z) {
  o.position.set(x, y, z);
  o.castShadow = o.receiveShadow = true;
  return o;
}
function boite(l, h, p, materiau) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(l, h, p), materiau);
  m.castShadow = m.receiveShadow = true;
  return m;
}
function etiquette(html, classe = 'etiquette') {
  const div = document.createElement('div');
  div.className = classe;
  div.innerHTML = html;
  return new CSS2DObject(div);
}
function rendreCliquable(objet, cible) {
  objet.traverse((o) => { if (o.isMesh) { o.userData.cible = cible; cliquables.push(o); } });
}
function route(depuis, vers, largeur = 3) {
  const d = new THREE.Vector3().subVectors(vers, depuis);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(largeur, d.length()), new THREE.MeshStandardMaterial({ color: '#0b0f17', roughness: 0.6, metalness: 0.2, transparent: true, opacity: 0.72 }));
  m.rotation.x = -Math.PI / 2;
  m.rotation.z = -Math.atan2(d.x, d.z);
  m.position.copy(depuis).add(vers).multiplyScalar(0.5);
  m.position.y = 0.04;
  m.receiveShadow = true;
  scene.add(m);
}

// textures dessinées (écrans des bâtiments)
function ecran(largeur, hauteur) {
  const canvas = document.createElement('canvas');
  canvas.width = largeur; canvas.height = hauteur;
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return { canvas, ctx: canvas.getContext('2d'), texture };
}
function texteEnLignes(ctx, texte, x, y, largeurMax, hauteurLigne, maxLignes = 4) {
  const mots = String(texte || '').split(/\s+/);
  let ligne = '', n = 0;
  for (const mot of mots) {
    const essai = ligne ? ligne + ' ' + mot : mot;
    if (ctx.measureText(essai).width > largeurMax && ligne) {
      ctx.fillText(ligne, x, y + n * hauteurLigne);
      ligne = mot;
      if (++n >= maxLignes - 1) { ligne = ligne + ' …'; break; }
    } else ligne = essai;
  }
  ctx.fillText(ligne, x, y + n * hauteurLigne);
}

// ---------------------------------------------------------------- état
const E = {
  snapshot: null, prix: null, bougies: [], connecte: false,
  statutModele: {},        // "fournisseur/modèle" -> {statut, duree, appels, erreur, le}
  cles: {},                // fournisseur -> infos OmniRoute
  appels: new Map(),       // id d'appel -> rayon en cours
  robots: {}, batiments: {}, etages: {},
  verdictEnCours: null, selection: null, derniereAction: Date.now(),
  journalAgents: {},       // agent -> [textes récents]
  sous: {},                // sous-titres des étiquettes de bâtiments
};

// ---------------------------------------------------------------- tokens du mois
const grand = (n) => n >= 1e9 ? `${nb(n / 1e9, 2)} Md` : n >= 1e6 ? `${nb(n / 1e6, 1)} M` : n >= 1e3 ? `${nb(n / 1e3, 0)} k` : `${n || 0}`;
function capaciteAccessible(s) {
  // Capacité gratuite mensuelle connue des fournisseurs dont la clé est active dans OmniRoute.
  let total = 0;
  const detail = [];
  for (const [f, cap] of Object.entries(s.capacite || {})) {
    const c = (s.fournisseurs_cles || {})[f];
    const active = c && c.actif !== false && (!c.test || c.test === 'active');
    if (active) total += cap;
    detail.push({ f, cap, active });
  }
  return { total, detail };
}

// ---------------------------------------------------------------- OmniRoute (centre)
const HUB_HAUT = new THREE.Vector3(0, 34, 0);
const hub = new THREE.Group();
{
  const verre = new THREE.Mesh(new THREE.CylinderGeometry(6.5, 8, 30, 24, 1, true),
    new THREE.MeshStandardMaterial({ color: '#16304f', emissive: '#1b6fb5', emissiveIntensity: 0.35, transparent: true, opacity: 0.85, side: THREE.DoubleSide, metalness: 0.6, roughness: 0.25 }));
  verre.position.y = 15;
  const coeur = new THREE.Mesh(new THREE.CylinderGeometry(3, 3, 30, 16), mat('#0e2440', '#5cc8ff', 0.9));
  coeur.position.y = 15;
  const toit = new THREE.Mesh(new THREE.ConeGeometry(7, 6, 24), mat('#14243f', '#2a8bff', 0.5));
  toit.position.y = 33;
  const anneau = new THREE.Mesh(new THREE.TorusGeometry(10, 0.45, 8, 64), mat('#0b3a66', '#5cc8ff', 1.4));
  anneau.rotation.x = Math.PI / 2;
  anneau.position.y = 26;
  const anneau2 = anneau.clone();
  anneau2.scale.setScalar(1.25);
  anneau2.position.y = 20;
  const socle = new THREE.Mesh(new THREE.CylinderGeometry(14, 15, 1.2, 40), mat('#111a2e'));
  socle.position.y = 0.6;
  socle.receiveShadow = true;
  hub.add(verre, coeur, toit, anneau, anneau2, socle);
  hub.userData.anneaux = [anneau, anneau2];
  hub.userData.coeur = coeur;
  const lumiere = new THREE.PointLight('#4fb3ff', 300, 70);
  lumiere.position.y = 20;
  hub.add(lumiere);
  const et = etiquette('OmniRoute<span class="sous">le routeur des modèles d\'IA</span>');
  et.position.y = 40;
  hub.add(et);
  E.sous.hub = et.element.querySelector('.sous');
  scene.add(hub);
  rendreCliquable(hub, { type: 'hub' });
}

// ---------------------------------------------------------------- quartier des agents
const R_AGENTS = 44;
const QUARTIER = [
  { id: 'studio', nom: 'Studio vidéo', agents: ['analyste'] },
  { id: 'tribunal', nom: 'Tribunal du débat', agents: ['haussier', 'juge', 'baissier'] },
  { id: 'memoire', nom: 'Bibliothèque-mémoire', agents: ['archiviste'] },
  { id: 'signaux', nom: 'Bureau des signaux', agents: ['signaux'] },
  { id: 'observatoire', nom: 'Observatoire', agents: ['evaluateur'] },
  { id: 'binance', nom: 'Tour Binance', agents: ['flux'] },
  { id: 'claude', nom: 'QG Claude', agents: [] },
];
const ecrans = {};

function construireBatiment(def, angle) {
  const g = new THREE.Group();
  const centre = new THREE.Vector3(Math.cos(angle) * R_AGENTS, 0, Math.sin(angle) * R_AGENTS);
  g.position.copy(centre);
  g.lookAt(new THREE.Vector3(centre.x * 2, 0, centre.z * 2)); // façade vers l'extérieur (+z local)
  let hauteur = 12;
  switch (def.id) {
    case 'studio': {
      g.add(place(boite(14, 11, 11, mat('#1a2440')), 0, 5.5, 0));
      const e = ecran(512, 288);
      const ecr = new THREE.Mesh(new THREE.PlaneGeometry(11, 6.2), new THREE.MeshBasicMaterial({ map: e.texture }));
      ecr.position.set(0, 6.5, 5.56);
      g.add(ecr);
      const cam = boite(2.2, 1.4, 1.4, mat('#222', '#4cc3ff', 0.5));
      cam.position.set(5.5, 12, 3);
      g.add(cam);
      ecrans.studio = e;
      hauteur = 13;
      break;
    }
    case 'tribunal': {
      g.add(place(boite(20, 1.6, 14, mat('#2a3350')), 0, 0.8, 0));
      for (let i = 0; i < 6; i++) {
        const c = new THREE.Mesh(new THREE.CylinderGeometry(0.75, 0.85, 9, 12), mat('#c9cfe0', '#ffc94d', 0.04));
        c.castShadow = true;
        c.position.set(-7.5 + i * 3, 6.1, 5);
        g.add(c);
      }
      g.add(place(boite(20, 3.5, 12, mat('#26304d')), 0, 6, -1));
      g.add(place(boite(21, 1.2, 14.5, mat('#d7dcea', '#ffc94d', 0.08)), 0, 11.2, 0));
      const fronton = new THREE.Mesh(new THREE.ConeGeometry(11, 4, 4, 1), mat('#d7dcea', '#ffc94d', 0.1));
      fronton.rotation.y = Math.PI / 4;
      fronton.scale.set(1, 1, 0.66);
      fronton.position.y = 13.8;
      g.add(fronton);
      const halo = new THREE.PointLight('#ffc94d', 0, 40);
      halo.position.set(0, 8, 8);
      g.add(halo);
      g.userData.halo = halo;
      hauteur = 16;
      break;
    }
    case 'memoire': {
      g.add(place(new THREE.Mesh(new THREE.CylinderGeometry(9, 9.5, 5, 32), mat('#1d2a44')), 0, 2.5, 0));
      const dome = new THREE.Mesh(new THREE.SphereGeometry(9, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2),
        new THREE.MeshStandardMaterial({ color: '#0f3a44', emissive: '#5ef0d4', emissiveIntensity: 0.15, transparent: true, opacity: 0.45, side: THREE.DoubleSide }));
      dome.position.y = 5;
      g.add(dome);
      const orbes = new THREE.InstancedMesh(new THREE.SphereGeometry(0.42, 10, 8), mat('#5ef0d4', '#5ef0d4', 1.6), 400);
      orbes.count = 0;
      g.add(orbes);
      g.userData.orbes = orbes;
      g.userData.graines = Array.from({ length: 400 }, () => [Math.random() * Math.PI * 2, Math.random() * 6 + 1, Math.random() * 6.5 + 6, Math.random() * 2 + 0.5]);
      hauteur = 15;
      break;
    }
    case 'signaux': {
      g.add(place(boite(12, 9, 10, mat('#2b2338')), 0, 4.5, 0));
      g.add(place(boite(12.6, 1, 10.6, mat('#3a2c48', '#ff9f43', 0.25)), 0, 9.5, 0));
      const e = ecran(512, 256);
      const p = new THREE.Mesh(new THREE.PlaneGeometry(10, 5), new THREE.MeshBasicMaterial({ map: e.texture }));
      p.position.set(0, 5, 5.06);
      g.add(p);
      ecrans.signaux = e;
      const boiteLettres = boite(1.6, 2.4, 1.2, mat('#c2410c', '#ff9f43', 0.3));
      boiteLettres.position.set(7.5, 1.2, 4);
      g.add(boiteLettres);
      hauteur = 12;
      break;
    }
    case 'observatoire': {
      g.add(place(new THREE.Mesh(new THREE.CylinderGeometry(6.5, 7, 9, 28), mat('#22223d')), 0, 4.5, 0));
      const dome = new THREE.Mesh(new THREE.SphereGeometry(6.6, 28, 14, 0, Math.PI * 2, 0, Math.PI / 2), mat('#9aa3c7', '#b48cff', 0.12, { metalness: 0.7, roughness: 0.3 }));
      dome.position.y = 9;
      g.add(dome);
      const lunette = new THREE.Mesh(new THREE.CylinderGeometry(0.9, 1.2, 9, 16), mat('#d7dcea', '#b48cff', 0.2));
      lunette.position.set(0, 13, 2);
      lunette.rotation.x = -0.9;
      g.add(lunette);
      g.userData.lunette = lunette;
      g.userData.drapeaux = [];
      hauteur = 17;
      break;
    }
    case 'binance': {
      g.add(place(boite(12, 46, 12, mat('#17161f', '#f0b90b', 0.04, { metalness: 0.5 })), 0, 23, 0));
      for (let y = 4; y < 46; y += 6) {
        const b = boite(12.4, 0.3, 12.4, mat('#f0b90b', '#f0b90b', 0.9));
        b.position.y = y;
        g.add(b);
      }
      const e = ecran(512, 380);
      const p = new THREE.Mesh(new THREE.PlaneGeometry(11, 8.2), new THREE.MeshBasicMaterial({ map: e.texture }));
      p.position.set(0, 30, 6.07);
      g.add(p);
      ecrans.binance = e;
      const balise = new THREE.Mesh(new THREE.SphereGeometry(1.2, 16, 12), mat('#f0b90b', '#f0b90b', 2));
      balise.position.y = 48;
      g.add(balise);
      g.userData.balise = balise;
      hauteur = 50;
      break;
    }
    case 'claude': {
      const etages = [[7, 8, 10], [5.5, 7, 9], [3.6, 5.5, 9], [1.2, 3.6, 8]];
      let y = 0;
      for (const [haut, bas, h] of etages) {
        const t = new THREE.Mesh(new THREE.CylinderGeometry(haut, bas, h, 8), mat('#3a2418', '#d97757', 0.18, { metalness: 0.4 }));
        t.castShadow = true;
        t.position.y = y + h / 2;
        g.add(t);
        y += h;
      }
      const orbe = new THREE.Mesh(new THREE.IcosahedronGeometry(2.4, 1), mat('#d97757', '#ff9a6b', 1.8));
      orbe.position.y = y + 4;
      g.add(orbe);
      g.userData.orbe = orbe;
      const l = new THREE.PointLight('#ff9a6b', 160, 45);
      l.position.y = y + 4;
      g.add(l);
      hauteur = y + 8;
      break;
    }
  }
  const et = etiquette(`${esc(def.nom)}<span class="sous" id="sous-${def.id}"></span>`);
  et.position.y = hauteur + 2.5;
  g.add(et);
  g.userData.etiquette = et;
  E.sous[def.id] = et.element.querySelector('.sous');
  scene.add(g);
  rendreCliquable(g, { type: 'batiment', id: def.id });
  route(new THREE.Vector3(0, 0, 0), centre, 3.2);
  E.batiments[def.id] = g;
  return g;
}
QUARTIER.forEach((d, i) => construireBatiment(d, (i / QUARTIER.length) * Math.PI * 2 + 0.2));

// ---------------------------------------------------------------- robots (agents)
function creerRobot(id) {
  // Silhouette d'androïde : coque sombre laquée, accents lumineux fins à la couleur de l'agent.
  const a = AGENTS[id];
  const g = new THREE.Group();
  g.userData.sansNeon = true;
  const coque = new THREE.MeshPhysicalMaterial({ color: '#161b25', metalness: 0.85, roughness: 0.22, clearcoat: 1, clearcoatRoughness: 0.12 });
  const joint = new THREE.MeshStandardMaterial({ color: '#0b0e14', metalness: 0.6, roughness: 0.5 });
  const neon = (i = 2.4) => new THREE.MeshStandardMaterial({ color: '#000000', emissive: a.couleur, emissiveIntensity: i });
  const piece = (geo, m, x, y, z) => { const o = new THREE.Mesh(geo, m); o.position.set(x, y, z); o.castShadow = true; return o; };
  const tronc = piece(new THREE.CapsuleGeometry(0.62, 1.1, 6, 16), coque, 0, 2.35, 0);
  tronc.scale.set(1, 1, 0.72);
  const tete = piece(new THREE.SphereGeometry(0.5, 24, 16), coque, 0, 3.78, 0);
  tete.scale.set(1, 0.92, 0.95);
  const visiere = piece(new THREE.CylinderGeometry(0.505, 0.505, 0.11, 32, 1, true, -1.0, 2.0), neon(2.6), 0, 3.8, 0);
  const jambeG = piece(new THREE.CapsuleGeometry(0.17, 0.85, 4, 10), joint, -0.3, 0.75, 0);
  const jambeD = jambeG.clone(); jambeD.position.x = 0.3;
  const brasG = piece(new THREE.CapsuleGeometry(0.13, 1.0, 4, 10), joint, -0.86, 2.35, 0);
  const brasD = brasG.clone(); brasD.position.x = 0.86;
  const ligne = piece(new THREE.BoxGeometry(0.06, 0.9, 0.04), neon(1.6), 0, 2.4, 0.46);
  const antenne = piece(new THREE.SphereGeometry(0.11, 12, 8), neon(2), 0, 2.95, 0.45); // cœur lumineux (pulse quand l'agent travaille)
  const halo = new THREE.Mesh(new THREE.TorusGeometry(1.5, 0.035, 8, 64), neon(2.2));
  halo.rotation.x = Math.PI / 2; halo.position.y = 0.06; halo.visible = false;
  g.add(tronc, tete, visiere, jambeG, jambeD, brasG, brasD, ligne, antenne, halo);
  g.scale.setScalar(1.35);
  const div = document.createElement('div');
  div.className = 'etiquette robot'; // nom affiché seulement quand l'agent travaille (moins d'étiquettes qui se chevauchent)
  div.innerHTML = `<span style="color:${a.couleur}">${esc(a.nom)}</span><div class="bulle"></div>`;
  const et = new CSS2DObject(div);
  et.position.y = 6.2;
  g.add(et);
  g.userData = { id, antenne, halo, brasG, brasD, bulle: div.querySelector('.bulle'), etat: 'repos', phase: Math.random() * 6, sansNeon: true };
  scene.add(g);
  rendreCliquable(g, { type: 'robot', id });
  E.robots[id] = g;
  return g;
}
function placerRobots() {
  for (const def of QUARTIER) {
    const b = E.batiments[def.id];
    const dehors = new THREE.Vector3(b.position.x, 0, b.position.z).normalize();
    const cote = new THREE.Vector3(-dehors.z, 0, dehors.x);
    def.agents.forEach((id, i) => {
      const r = creerRobot(id);
      const decal = def.agents.length > 1 ? (i - 1) * 6 : 0;
      r.position.copy(b.position).addScaledVector(dehors, def.id === 'tribunal' ? 11 : 10).addScaledVector(cote, decal);
      r.lookAt(r.position.clone().add(dehors));
      r.userData.base = r.position.clone();
    });
  }
  const chef = creerRobot('chef');
  chef.position.set(13, 1.2, 13);
  chef.lookAt(40, 1.2, 40);
  chef.userData.base = chef.position.clone();
}
placerRobots();

function etatRobot(id, etat, texte) {
  const r = E.robots[id];
  if (!r) return;
  r.userData.etat = etat;
  r.userData.halo.visible = etat === 'travaille';
  r.userData.bulle.parentElement?.classList.toggle('actif', etat === 'travaille');
  r.userData.bulle.textContent = texte || '';
  if (texte) (E.journalAgents[id] ||= []).unshift(`${heure()} — ${texte}`), E.journalAgents[id].length = Math.min(E.journalAgents[id].length, 12);
}

// ---------------------------------------------------------------- immeubles des fournisseurs (anneau extérieur)
const R_FOURN = 100;
function construireFournisseurs(niveaux, embeddings) {
  const parFournisseur = {};
  const ajouter = (m) => {
    const [f, ...reste] = m.split('/');
    (parFournisseur[f] ||= new Set()).add(reste.join('/'));
  };
  Object.values(niveaux).flat().forEach(ajouter);
  if (embeddings) ajouter(embeddings);
  const liste = Object.keys(parFournisseur);
  liste.forEach((f, i) => {
    const angle = (i / liste.length) * Math.PI * 2 + Math.PI / liste.length;
    const centre = new THREE.Vector3(Math.cos(angle) * R_FOURN, 0, Math.sin(angle) * R_FOURN);
    const g = new THREE.Group();
    g.position.copy(centre);
    g.lookAt(0, 0, 0); // façade (+z) vers le centre
    const couleur = COUL_FOURNISSEUR[f] || '#7c8db5';
    const modeles = [...parFournisseur[f]];
    const H = 4.2;
    g.add(place(boite(15, 1, 15, mat('#121a2e')), 0, 0.5, 0));
    modeles.forEach((m, k) => {
      const etage = boite(12, H - 0.5, 12, mat(new THREE.Color(couleur).multiplyScalar(0.28), couleur, 0.06));
      etage.position.y = 1 + k * H + (H - 0.5) / 2;
      etage.userData.sansContour = true;
      const bande = boite(12.12, 0.22, 12.12, mat('#0b1020', COUL_STATUT.sans_cle, 1.3)); // filet lumineux fin = état du modèle
      bande.position.y = etage.position.y + (H - 0.5) / 2 - 0.05;
      g.add(etage, bande);
      const cle = `${f}/${m}`;
      E.etages[cle] = { bande, etage, fournisseur: f, modele: m, monde: null, y: bande.position.y };
    });
    const toit = boite(12.4, 0.35, 12.4, mat(couleur, couleur, 0.45));
    toit.position.y = 1 + modeles.length * H + 0.4;
    g.add(toit);
    const voyant = new THREE.Mesh(new THREE.SphereGeometry(0.55, 16, 12), mat('#333', COUL_STATUT.sans_cle, 2.2));
    voyant.position.y = toit.position.y + 2;
    g.add(voyant);
    const et = etiquette(`<span style="color:${couleur}">${esc(NOMS_FOURNISSEUR[f] || f.toUpperCase())}</span><span class="sous" id="sous-f-${esc(f)}">${modeles.length} modèle(s)</span>`);
    et.position.y = toit.position.y + 5;
    g.add(et);
    g.userData = { fournisseur: f, voyant, toit, modeles, sous: et.element.querySelector('.sous') };
    scene.add(g);
    rendreCliquable(g, { type: 'fournisseur', id: f });
    route(new THREE.Vector3(0, 0, 0), centre, 2.2);
    E.batiments['f-' + f] = g;
  });
  scene.updateMatrixWorld(true);
  for (const info of Object.values(E.etages)) {
    const p = new THREE.Vector3(0, info.y, 6.3);
    info.monde = info.bande.parent.localToWorld(p);
  }
}

function statutFournisseur(f) {
  const etages = Object.entries(E.statutModele).filter(([k]) => k.startsWith(f + '/')).map(([, v]) => v);
  const recents = etages.filter((v) => Date.now() - v.le < 20 * 60 * 1000);
  if (recents.some((v) => v.statut === 'ok')) return 'ok';
  if (SANS_CLE.has(f)) return 'libre';
  const cle = E.cles[f];
  if (cle && cle.test === 'credits_exhausted') return 'sans_credit';
  if (recents.some((v) => v.statut === 'sans_credit')) return 'sans_credit';
  // OmniRoute désactive une connexion dont la clé est refusée : elle existe, mais ne sert plus.
  if (cle && (cle.actif === false || (cle.test && cle.test !== 'active'))) return 'cle_refusee';
  if (recents.some((v) => v.statut === 'cle_refusee')) return 'cle_refusee';
  if (recents.some((v) => v.statut === 'sature')) return 'sature';
  if (cle || SANS_CLE.has(f)) return 'cle';
  return 'sans_cle';
}
function rafraichirFournisseurs() {
  for (const [id, g] of Object.entries(E.batiments)) {
    if (!id.startsWith('f-')) continue;
    const f = g.userData.fournisseur;
    const s = statutFournisseur(f);
    g.userData.statut = s;
    g.userData.voyant.material.emissive.set(COUL_STATUT[s]);
    const sous = g.userData.sous;
    if (sous) sous.textContent = `${g.userData.modeles.length} modèle(s) · ${NOM_STATUT[s]}`;
    for (const m of g.userData.modeles) {
      const info = E.etages[`${f}/${m}`];
      const st = E.statutModele[`${f}/${m}`]?.statut || (s === 'ok' ? 'cle' : s);
      info.bande.material.emissive.set(COUL_STATUT[st] || COUL_STATUT.cle);
    }
  }
}

// ---------------------------------------------------------------- rayons d'appels de modèles
const ROLE_ROBOT = { analyste: 'analyste', haussier: 'haussier', baissier: 'baissier', juge: 'juge', archiviste: 'archiviste' };
function debutAppel(e) {
  const robot = E.robots[ROLE_ROBOT[e.role] || 'chef'];
  const depart = robot ? robot.position.clone().add(new THREE.Vector3(0, 6, 0)) : new THREE.Vector3(0, 2, 0);
  const etage = E.etages[e.modele];
  const arrivee = etage?.monde ? etage.monde.clone() : HUB_HAUT.clone();
  const milieu1 = depart.clone().lerp(HUB_HAUT, 0.5).setY(Math.max(depart.y, 24) + 6);
  const milieu2 = arrivee.clone().lerp(HUB_HAUT, 0.5).setY(Math.max(arrivee.y, 24) + 8);
  const courbe = new THREE.CatmullRomCurve3([depart, milieu1, HUB_HAUT.clone(), milieu2, arrivee]);
  const couleur = AGENTS[ROLE_ROBOT[e.role] || 'chef']?.couleur || '#ffffff';
  const tube = new THREE.Mesh(new THREE.TubeGeometry(courbe, 80, 0.16, 6, false),
    new THREE.MeshBasicMaterial({ color: couleur, transparent: true, opacity: 0.55, depthWrite: false }));
  const paquet = new THREE.Mesh(new THREE.SphereGeometry(0.75, 12, 10), new THREE.MeshBasicMaterial({ color: couleur }));
  scene.add(tube, paquet);
  E.appels.set(e.appel, { courbe, tube, paquet, t: 0, sens: 1, fin: null, couleur, debut: performance.now() });
  if (robot) robot.lookAt(HUB_HAUT.x, robot.position.y, HUB_HAUT.z);
}
function finAppel(e) {
  const a = E.appels.get(e.appel);
  (E.statutModele[e.modele] = { statut: e.statut, duree: e.duree, erreur: e.erreur, le: Date.now(),
    appels: (E.statutModele[e.modele]?.appels || 0) + 1, tokens: e.tokens });
  const etage = E.etages[e.modele];
  if (etage) etage.flash = { couleur: COUL_STATUT[e.statut] || '#fff', t: 1 };
  rafraichirFournisseurs();
  if (!a) return;
  a.fin = e.ok ? 'ok' : 'echec';
  const c = e.ok ? '#4ade80' : (COUL_STATUT[e.statut] || '#ef4444');
  a.tube.material.color.set(c);
  a.paquet.material.color.set(c);
  a.sens = -1;
  a.t = Math.min(a.t, 1);
  a.mort = performance.now() + (e.ok ? 1600 : 900);
}
function animerAppels(dt) {
  for (const [id, a] of E.appels) {
    if (!a.fin) {
      a.t += a.sens * dt * 0.45;
      if (a.t >= 1) { a.t = 1; a.sens = -1; } else if (a.t <= 0) { a.t = 0; a.sens = 1; }
    } else {
      a.t = Math.max(0, a.t - dt * 1.2);
      a.tube.material.opacity = Math.max(0, (a.mort - performance.now()) / 1600) * 0.7;
      if (performance.now() > a.mort) {
        scene.remove(a.tube, a.paquet);
        a.tube.geometry.dispose(); a.tube.material.dispose();
        a.paquet.geometry.dispose(); a.paquet.material.dispose();
        E.appels.delete(id);
        continue;
      }
    }
    a.paquet.position.copy(a.courbe.getPointAt(Math.min(1, Math.max(0, a.t))));
  }
}

// ---------------------------------------------------------------- écrans dessinés
function dessinerBinance() {
  const { ctx, canvas, texture } = ecrans.binance;
  const W = canvas.width, H = canvas.height;
  ctx.fillStyle = '#0d0c12'; ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = '#f0b90b'; ctx.font = 'bold 26px system-ui'; ctx.fillText('BINANCE · ' + (E.snapshot?.symbole || ''), 18, 38);
  ctx.fillStyle = '#fff'; ctx.font = 'bold 44px system-ui';
  ctx.fillText(E.prix ? nb(E.prix, 2) + ' $' : '—', 18, 90);
  const v = E.snapshot?.marche?.var15;
  if (v != null) { ctx.fillStyle = v >= 0 ? '#4ade80' : '#f87171'; ctx.font = '22px system-ui'; ctx.fillText(`${v >= 0 ? '+' : ''}${nb(v, 2)} % (15 min)`, 300, 88); }
  ctx.fillStyle = E.connecte ? '#4ade80' : '#94a3b8'; ctx.beginPath(); ctx.arc(W - 26, 30, 9, 0, 7); ctx.fill();
  const b = E.bougies.slice(-60);
  if (b.length > 2) {
    const haut = Math.max(...b.map((x) => x.h)), bas = Math.min(...b.map((x) => x.l));
    const y = (p) => 112 + (H - 130) * (1 - (p - bas) / Math.max(haut - bas, 1e-9));
    const w = (W - 36) / b.length;
    ctx.strokeStyle = 'rgba(255,255,255,.07)';
    for (let i = 0; i < 4; i++) { const yy = 112 + i * (H - 130) / 3; ctx.beginPath(); ctx.moveTo(18, yy); ctx.lineTo(W - 18, yy); ctx.stroke(); }
    b.forEach((k, i) => {
      const x = 18 + i * w + w / 2;
      ctx.strokeStyle = ctx.fillStyle = k.c >= k.o ? '#26a69a' : '#ef5350';
      ctx.beginPath(); ctx.moveTo(x, y(k.h)); ctx.lineTo(x, y(k.l)); ctx.stroke();
      ctx.fillRect(x - w * 0.35, Math.min(y(k.o), y(k.c)), w * 0.7, Math.max(1.5, Math.abs(y(k.o) - y(k.c))));
    });
  }
  texture.needsUpdate = true;
}
function dessinerStudio(a) {
  const { ctx, canvas, texture } = ecrans.studio;
  ctx.fillStyle = '#081322'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#4cc3ff'; ctx.font = 'bold 24px system-ui'; ctx.fillText('🎬 STUDIO VIDÉO', 18, 36);
  if (!a) { ctx.fillStyle = '#93a3c4'; ctx.font = '20px system-ui'; ctx.fillText('Aucune vidéo analysée', 18, 90); texture.needsUpdate = true; return; }
  ctx.fillStyle = '#fff'; ctx.font = 'bold 22px system-ui'; texteEnLignes(ctx, a.titre || a.source, 18, 76, canvas.width - 36, 28, 3);
  ctx.fillStyle = '#93a3c4'; ctx.font = '18px system-ui'; ctx.fillText(a.auteur || '', 18, 176);
  const c = { haussier: '#4ade80', baissier: '#f87171' }[a.biais] || '#cbd5e1';
  ctx.fillStyle = c; ctx.font = 'bold 26px system-ui'; ctx.fillText(`Biais : ${a.biais || '?'}`, 18, 222);
  ctx.fillStyle = '#cbd5e1'; ctx.font = '20px system-ui'; ctx.fillText(`Qualité ${a.qualite ?? '?'}`, 260, 222);
  if (a.promo) { ctx.fillStyle = '#f59e0b'; ctx.font = 'bold 20px system-ui'; ctx.fillText('⚠ contenu promotionnel', 18, 262); }
  texture.needsUpdate = true;
}
function dessinerSignaux(s) {
  const { ctx, canvas, texture } = ecrans.signaux;
  ctx.fillStyle = '#160f1e'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#ff9f43'; ctx.font = 'bold 24px system-ui'; ctx.fillText('✉ DERNIER SIGNAL', 18, 36);
  if (!s) { ctx.fillStyle = '#93a3c4'; ctx.font = '20px system-ui'; ctx.fillText('Aucun signal pour l\'instant', 18, 90); texture.needsUpdate = true; return; }
  ctx.fillStyle = s.decision === 'ACHAT' ? '#4ade80' : '#f87171'; ctx.font = 'bold 34px system-ui'; ctx.fillText(s.decision, 18, 84);
  ctx.fillStyle = '#cbd5e1'; ctx.font = '19px system-ui'; ctx.fillText(s.statut || '', 200, 82);
  ctx.fillStyle = '#fff'; ctx.font = '20px system-ui';
  if (s.entree) { ctx.fillText(`Entrée ${s.entree}`, 18, 126); ctx.fillText(`Stop ${s.stop}`, 18, 156); ctx.fillText(`Objectif ${s.objectif}`, 18, 186); }
  if (s.r != null) { ctx.fillStyle = s.r > 0 ? '#4ade80' : '#f87171'; ctx.font = 'bold 26px system-ui'; ctx.fillText(`${s.r > 0 ? '+' : ''}${s.r} R`, 300, 156); }
  ctx.fillStyle = '#93a3c4'; ctx.font = '15px system-ui'; ctx.fillText('jamais envoyé · argent fictif', 18, 236);
  texture.needsUpdate = true;
}

// ---------------------------------------------------------------- effets
function banniereVerdict(v) {
  const t = E.batiments.tribunal;
  if (E.verdictEnCours) t.remove(E.verdictEnCours);
  const c = { ACHAT: '#4ade80', ATTENDRE: '#cbd5e1', SORTIR: '#f87171' }[v.decision] || '#fff';
  const et = etiquette(`<div class="banniere" style="color:${c}">⚖ ${esc(v.decision)} · confiance ${esc(v.confiance)}</div>`, 'etiquette');
  et.position.y = 24;
  t.add(et);
  E.verdictEnCours = et;
}
function envolerEnveloppe() {
  const b = E.batiments.signaux;
  const env = boite(1.6, 1.1, 0.2, mat('#fff7ed', '#ff9f43', 1));
  env.position.copy(b.position).add(new THREE.Vector3(0, 10, 0));
  env.userData.vie = 0;
  scene.add(env);
  (E.effets ||= []).push(env);
}
function drapeauObservatoire(gagnant) {
  const o = E.batiments.observatoire;
  if (o.userData.drapeaux.length >= 24) { // on garde les 24 derniers résultats
    const vieux = o.userData.drapeaux.shift();
    o.remove(vieux);
    vieux.traverse((x) => { if (x.isMesh) { x.geometry.dispose(); x.material.dispose(); } });
  }
  const i = (o.userData.nbDrapeaux = (o.userData.nbDrapeaux || 0) + 1);
  const angle = i * 0.5;
  const mat_ = mat(gagnant ? '#16a34a' : '#dc2626', gagnant ? '#4ade80' : '#f87171', 0.8);
  const mat2 = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 3, 6), mat('#ddd'));
  const tissu = new THREE.Mesh(new THREE.PlaneGeometry(1.2, 0.8), mat_);
  tissu.material.side = THREE.DoubleSide;
  const d = new THREE.Group();
  mat2.position.y = 1.5; tissu.position.set(0.6, 2.6, 0);
  d.add(mat2, tissu);
  d.position.set(Math.cos(angle) * 9, 0, Math.sin(angle) * 9);
  o.add(d);
  o.userData.drapeaux.push(d);
}
function orbes(total) {
  const m = E.batiments.memoire;
  m.userData.orbes.count = Math.min(400, total || 0);
  const sous = E.sous.memoire;
  if (sous) sous.textContent = `${total || 0} souvenirs`;
}

// ---------------------------------------------------------------- fil en direct
const ICONES = { analyse: '🎬', debat: '⚖', verdict: '🏛', signal: '✉', memoire: '📚', evaluation: '🔭', appel_fin: '🛰', alerte: '⚡',
  mode: '🎛', orchestrateur: '🧭', flux: '📡', log: '·' };
function ajouterFil(texte, couleur = '#475569', icone = '•', liste = '#liste-evenements', t) {
  const li = document.createElement('li');
  li.style.setProperty('--c', couleur);
  li.innerHTML = `<span class="h">${heure(t)}</span>${icone} ${texte}`;
  const ol = $(liste);
  ol.prepend(li);
  while (ol.children.length > 120) ol.lastChild.remove();
}
function toast(texte, couleur = '#5cc8ff') {
  const d = document.createElement('div');
  d.className = 'toast';
  d.style.borderLeftColor = couleur;
  d.textContent = texte;
  $('#toasts').append(d);
  setTimeout(() => d.remove(), 5200);
}

// ---------------------------------------------------------------- historique et statistiques par modèle
const JUGEMENTS = { achat_gagnant: 'achat gagnant', achat_perdant: 'achat perdant', achat_non_execute: 'achat jamais exécuté',
  achat_refuse_par_le_code: 'achat refusé par les garde-fous', attente_justifiee: 'attente justifiée',
  occasion_manquee: 'occasion manquée', indetermine: 'indéterminé', erreur: 'erreur' };
const COUL_TYPE = { debat: '#ffc94d', signal: '#ff9f43', analyse: '#4cc3ff', rejeu: '#b48cff' };
const ICONE_TYPE = { debat: '⚖', signal: '✉', analyse: '🎬', rejeu: '⏪' };
function rendreHistorique(chrono) {
  const boite = $('#liste-historique');
  if (!chrono || !chrono.length) { boite.innerHTML = '<p class="petit">Rien pour l\'instant : l\'historique se remplit avec les débats, les signaux et les vidéos.</p>'; return; }
  let h = '', jour = '';
  for (const c of chrono) {
    const d = new Date(c.le);
    const j = d.toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });
    if (j !== jour) { h += `${jour ? '</div>' : ''}<div class="jour">${esc(j)}</div><div class="frise">`; jour = j; }
    const puce = c.type === 'analyse' ? c.biais : c.type === 'rejeu' ? '' : c.type === 'signal' ? c.statut : c.decision;
    const detail = c.type === 'rejeu' ? (JUGEMENTS[c.detail] || c.detail) : c.detail;
    const plus = [c.confiance != null ? `confiance ${c.confiance}` : '', c.r != null ? `${c.r > 0 ? '+' : ''}${c.r} R` : '',
      c.duree_s ? `${Math.round(c.duree_s)} s` : '', c.mode || ''].filter(Boolean).join(' · ');
    h += `<div class="point ${c.type === 'debat' ? 'cliquable' : ''}" style="--c:${COUL_TYPE[c.type] || '#475569'}" ${c.type === 'debat' ? `data-debat="${esc(c.id)}" tabindex="0" role="button"` : ''}>
      <span class="h">${esc(d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }))}</span>${ICONE_TYPE[c.type] || '•'} ${esc(c.titre)}
      ${puce ? `<span class="puce ${esc(puce)}">${esc(puce)}</span>` : ''}
      <span class="petit">${esc(detail)}${plus ? ` — ${esc(plus)}` : ''}</span></div>`;
  }
  boite.innerHTML = h + '</div>';
  boite.querySelectorAll('[data-debat]').forEach((el) => {
    const voir = () => ouvrir({ type: 'debat', id: +el.dataset.debat });
    el.onclick = voir;
    el.onkeydown = (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); voir(); } };
  });
}
function ligneModele(m, pauses) {
  const p = pauses[m.modele];
  return `<tr><td>${esc(m.modele)}${p ? `<br><span class="puce sature">en pause ${Math.max(1, Math.round(p.reste_s / 60))} min</span>` : ''}</td>
    <td>${m.appels}</td><td><span class="barre-taux"><i style="width:${m.taux_reussite_pct}%"></i></span>${m.taux_reussite_pct} %</td>
    <td>${m.duree_moyenne_s != null ? nb(m.duree_moyenne_s, 0) + ' s' : '—'}</td><td>${grand(m.tokens)}</td>
    <td><span class="puce ${esc(m.dernier_statut)}">${esc(NOM_STATUT[m.dernier_statut] || m.dernier_statut)}</span></td></tr>`;
}
const ENTETE_MODELES = '<tr><th>Modèle</th><th>Appels</th><th>Réussite</th><th>Durée</th><th>Tokens</th><th>Dernier état</th></tr>';
function rendreModeles(stats, pauses) {
  const boite = $('#liste-modeles');
  pauses = pauses || {};
  if (!stats || !stats.length) { boite.innerHTML = '<p class="petit">Aucun appel de modèle enregistré sur 7 jours. Lance un débat pour voir les statistiques.</p>'; return; }
  const total = stats.reduce((a, m) => a + m.appels, 0), ok = stats.reduce((a, m) => a + m.reussis, 0);
  boite.innerHTML = `<p class="petit">7 derniers jours : <b>${total}</b> appels, <b>${Math.round(100 * ok / total)} %</b> réussis, ${Object.keys(pauses).length} modèle(s) en pause.</p>
    <table class="tableau-modeles">${ENTETE_MODELES}${stats.map((m) => ligneModele(m, pauses)).join('')}</table>`;
}

// ---------------------------------------------------------------- événements en direct
function traiter(e, rejeu = false) {
  window.dispatchEvent(new CustomEvent('ville-evt', { detail: { e, rejeu } })); // pour projet.js (schéma, tâches)
  // Débats rejoués sur le passé : une simple ligne dans le fil, sans bannière ni notification de verdict.
  if (e.rejeu && (e.type === 'debat' || e.type === 'verdict')) {
    if (e.type === 'verdict') ajouterFil(`Rejeu du ${esc(quand(e.date_rejouee))} : <b>${esc(e.decision)}</b> (confiance ${esc(e.confiance)})`, '#b48cff', '⏪', undefined, e.t);
    return;
  }
  switch (e.type) {
    case 'rejeu':
      if (e.phase === 'debut') ajouterFil(`Rejeu du passé lancé : ${esc(e.total)} date(s)`, '#b48cff', '⏪', undefined, e.t);
      if (e.phase === 'point') ajouterFil(`Rejeu ${esc(e.i)}/${esc(e.total)} — ${esc(quand(e.date))} : <b>${esc(JUGEMENTS[e.jugement] || e.jugement)}</b>`, '#b48cff', '⏪', undefined, e.t);
      if (e.phase === 'fin') { ajouterFil(`Rejeu terminé — rapport : ${esc(e.rapport)}`, '#b48cff', '⏪', undefined, e.t); if (!rejeu) { toast('Rejeu du passé terminé : résultats à l\'Observatoire', '#b48cff'); charger(); } }
      break;
    case 'prix':
      E.prix = e.prix; majPrix(); break;
    case 'bougie':
      E.bougies.push(e); if (E.bougies.length > 120) E.bougies.shift(); dessinerBinance(); break;
    case 'flux':
      E.connecte = e.connecte; majPrix(); if (!rejeu) ajouterFil(e.connecte ? 'Flux Binance connecté' : 'Flux Binance coupé, reconnexion…', '#f0b90b', ICONES.flux, undefined, e.t); break;
    case 'agent':
      etatRobot(e.agent, e.etat, e.texte); break;
    case 'appel_debut':
      if (!rejeu) debutAppel(e); break;
    case 'appel_fin':
      if (rejeu) { E.statutModele[e.modele] = { statut: e.statut, duree: e.duree, erreur: e.erreur, le: e.t * 1000, appels: (E.statutModele[e.modele]?.appels || 0) + 1 }; }
      else finAppel(e);
      if (e.ok) ajouterFil(`<b style="color:${AGENTS[ROLE_ROBOT[e.role] || 'chef'].couleur}">${esc(AGENTS[ROLE_ROBOT[e.role] || 'chef'].nom)}</b> ← ${esc(e.modele)} <span class="h">${esc(e.duree)} s</span>`, '#4ade80', ICONES.appel_fin, undefined, e.t);
      else if (e.statut !== 'sans_cle') ajouterFil(`${esc(e.modele)} : ${esc(NOM_STATUT[e.statut] || e.statut)}`, COUL_STATUT[e.statut] || '#ef4444', ICONES.appel_fin, undefined, e.t);
      break;
    case 'debat':
      if (e.phase === 'debut') { E.batiments.tribunal.userData.halo.intensity = 60; ajouterFil(`Débat ouvert (mode ${esc(e.mode)}), prix ${nb(e.prix)}`, '#ffc94d', ICONES.debat, undefined, e.t); }
      if (e.phase === 'ouvertures') ajouterFil(`<b style="color:#3ddc84">Haussier</b> : ${esc(e.haussier?.these)}<br><b style="color:#ff5c6c">Baissier</b> : ${esc(e.baissier?.these)}`, '#ffc94d', ICONES.debat, undefined, e.t);
      if (e.phase === 'appel') ajouterFil(`Le juge propose un ACHAT : le juge d'appel réexamine`, '#ffc94d', ICONES.debat, undefined, e.t);
      if (e.phase === 'fin' || e.phase === 'erreur') E.batiments.tribunal.userData.halo.intensity = 0;
      if (e.phase === 'erreur') ajouterFil(`Débat interrompu : ${esc(e.erreur)}`, '#ef4444', ICONES.debat, undefined, e.t);
      break;
    case 'verdict':
      banniereVerdict(e);
      ajouterFil(`<b>Verdict : ${esc(e.decision)}</b> (confiance ${esc(e.confiance)}) — ${esc((e.raisons || [])[0] || '')}`, e.decision === 'ACHAT' ? '#4ade80' : '#ffc94d', ICONES.verdict, undefined, e.t);
      if (!rejeu) toast(`Verdict du juge : ${e.decision} (confiance ${e.confiance})`, '#ffc94d');
      break;
    case 'signal':
      ajouterFil(`<b>SIGNAL ${esc(e.decision)}</b> ${e.entree ? `entrée ${esc(e.entree)}, stop ${esc(e.stop)}, objectif ${esc(e.objectif)}` : ''}`, '#ff9f43', ICONES.signal, undefined, e.t);
      if (!rejeu) { envolerEnveloppe(); toast(`Nouveau signal ${e.decision} (fictif, jamais envoyé)`, '#ff9f43'); dessinerSignaux({ decision: e.decision, statut: 'nouveau', entree: e.entree, stop: e.stop, objectif: e.objectif }); }
      break;
    case 'analyse':
      if (e.phase === 'debut') ajouterFil(`Analyse lancée : ${esc(e.source)}`, '#4cc3ff', ICONES.analyse, undefined, e.t);
      if (e.phase === 'fin') { ajouterFil(`Fiche n°${esc(e.id)} : « ${esc(e.titre)} » → <b>${esc(e.biais)}</b>${e.promo ? ' ⚠ promo' : ''}`, '#4cc3ff', ICONES.analyse, undefined, e.t); dessinerStudio(e); }
      if (e.phase === 'erreur') ajouterFil(`Analyse impossible : ${esc(e.erreur)}`, '#ef4444', ICONES.analyse, undefined, e.t);
      break;
    case 'memoire':
      if (e.action === 'souvenir') { orbes(e.total); ajouterFil(`Souvenir rangé (${esc(e.type)}) — ${esc(e.total)} au total`, '#5ef0d4', ICONES.memoire, undefined, e.t); }
      break;
    case 'evaluation':
      ajouterFil(esc(e.texte), e.resultat === 'gagnant' ? '#4ade80' : e.resultat === 'perdant' ? '#ef4444' : '#b48cff', ICONES.evaluation, undefined, e.t);
      if (e.resultat !== 'info' && !rejeu) drapeauObservatoire(e.resultat === 'gagnant');
      break;
    case 'alerte':
      ajouterFil(`<b>${esc(e.texte)}</b> : débat anticipé`, '#f59e0b', ICONES.alerte, undefined, e.t); if (!rejeu) toast(e.texte, '#f59e0b'); break;
    case 'mode':
      $('#mode').value = e.mode; if (E.snapshot) E.snapshot.mode = e.mode; ajouterFil(`Mode : ${esc(e.mode)}`, '#5cc8ff', ICONES.mode, undefined, e.t); break;
    case 'orchestrateur':
      if (E.snapshot) {
        if ('pause' in e) E.snapshot.orchestrateur.pause = e.pause;
        if ('occupe' in e) E.snapshot.orchestrateur.occupe = e.occupe;
        if ('capture' in e) E.snapshot.orchestrateur.capture = e.capture;
      }
      majEtat(); break;
    case 'log':
      ajouterFil(esc(e.message), e.niveau === 'error' ? '#ef4444' : e.niveau === 'warning' ? '#f59e0b' : '#334155', '', '#liste-journal', e.t);
      if (e.niveau === 'error' && !rejeu) ajouterFil(esc(e.message), '#ef4444', '⚠', undefined, e.t);
      break;
  }
}

// ---------------------------------------------------------------- barre du haut
function majPrix() {
  $('#prix').textContent = E.prix ? nb(E.prix) + ' $' : '—';
  $('#flux-pastille').classList.toggle('ok', !!E.connecte);
  const v = E.snapshot?.marche?.var15;
  const el = $('#var');
  el.textContent = v == null ? '' : `${v >= 0 ? '+' : ''}${nb(v)} % 15 min`;
  el.className = 'var ' + (v >= 0 ? 'haut' : 'bas');
  const sous = E.sous.binance;
  if (sous) sous.textContent = E.prix ? nb(E.prix) + ' $' : '';
}
let compteARebours = 0;
function majEtat() {
  const o = E.snapshot?.orchestrateur;
  if (!o) return;
  $('#btn-pause').textContent = o.pause ? '▶ Reprendre' : '⏸ Pause';
  let t;
  if (o.occupe) t = `<b>${esc(o.occupe)}…</b>`;
  else if (o.pause) t = '<b>Débats automatiques en pause</b> (les commandes marchent)';
  else {
    const m = Math.floor(compteARebours / 60), s = compteARebours % 60;
    t = compteARebours > 0 ? `Prochain débat dans <b>${m} min ${String(s).padStart(2, '0')}</b>` : 'Débat imminent';
  }
  $('#etat-orchestrateur').innerHTML = t;
}
setInterval(() => { if (compteARebours > 0) compteARebours--; majEtat(); }, 1000);

// ---------------------------------------------------------------- panneaux de détails
function fermerDetails() { $('#details').classList.add('cache'); E.selection = null; }
$('#fermer-details').onclick = fermerDetails;
function ouvrir(cible) {
  E.selection = cible;
  const s = E.snapshot || {};
  let h = '';
  if (cible.type === 'debat') {
    h = `<h2 style="color:#ffc94d">⚖ Débat n°${esc(cible.id)}</h2><div id="d-debat"><p class="petit">Chargement…</p></div>`;
    api('/api/debat?id=' + encodeURIComponent(cible.id)).then((d) => {
      const boite = $('#d-debat');
      if (!boite || E.selection !== cible) return;
      const v = d.verdict || {}, liste = (x) => (Array.isArray(x) ? x : x ? [x] : []);
      const arg = (a) => typeof a === 'string' ? esc(a) : `${esc(a.point || a.argument_adverse || '')}${a.preuve || a.reponse ? ` <span class="petit">— ${esc(a.preuve || a.reponse)}</span>` : ''}`;
      const avocat = (nom, couleur, e) => !e ? '' : `<div class="plaidoirie" style="--c:${couleur}"><b style="color:${couleur}">${nom}</b> <span class="petit">${esc(e.modele)} · confiance ${esc(e.ouverture?.confiance ?? '?')} → ${esc(e.replique?.confiance_mise_a_jour ?? '?')}</span>
        <p>${esc(e.ouverture?.these)}</p><ul>${liste(e.ouverture?.arguments).map((a) => `<li>${arg(a)}</li>`).join('')}</ul>
        ${liste(e.replique?.refutations).length ? `<p class="petit">Répliques :</p><ul>${liste(e.replique.refutations).map((a) => `<li>${arg(a)}</li>`).join('')}</ul>` : ''}
        ${liste(e.replique?.concessions).length ? `<p class="petit">Concède : ${liste(e.replique.concessions).map(esc).join(' ; ')}</p>` : ''}</div>`;
      boite.innerHTML = `<p><span class="puce ${esc(v.decision)}">${esc(v.decision)}</span> confiance ${esc(v.confiance)}
        <span class="petit">· ${esc(quand(d.cree_le))}${d.duree_s ? ` · ${Math.round(d.duree_s)} s` : ''}${d.mode ? ` · mode ${esc(d.mode)}` : ''}</span></p>
        <h3>Verdict du juge</h3><ul>${liste(v.raisons).map((r) => `<li>${esc(r)}</li>`).join('')}</ul>
        ${v.entree ? `<p>Entrée ${esc(v.entree)} · stop ${esc(v.stop)} · objectif ${esc(v.objectif)}</p>` : ''}
        ${v.ce_qui_invaliderait ? `<p class="petit">Ce qui invaliderait : ${esc(v.ce_qui_invaliderait)}</p>` : ''}
        ${v.lecon_a_retenir ? `<p class="petit">Leçon : ${esc(v.lecon_a_retenir)}</p>` : ''}
        <h3>Les plaidoiries</h3>${avocat('Haussier', '#3ddc84', d.echanges?.haussier)}${avocat('Baissier', '#ff5c6c', d.echanges?.baissier)}
        <p class="petit">Modèles : ${liste(d.modeles).map(esc).join(' / ')}</p>`;
    }).catch(() => { const b = $('#d-debat'); if (b) b.innerHTML = '<p>Débat introuvable.</p>'; });
  } else if (cible.type === 'robot') {
    const a = AGENTS[cible.id];
    h = `<h2 style="color:${a.couleur}">🤖 ${esc(a.nom)}</h2><div class="role">${esc(a.role)}</div>
      <p>État : <span class="puce ${E.robots[cible.id].userData.etat === 'travaille' ? 'ok' : ''}">${E.robots[cible.id].userData.etat === 'travaille' ? 'au travail' : 'au repos'}</span></p>
      <p>${esc(E.robots[cible.id].userData.bulle.textContent)}</p>`;
    const niv = s.modes?.[s.mode === 'auto' ? 'economie' : s.mode]?.[cible.id];
    if (niv) h += `<h3>Modèles essayés (niveau ${esc(niv)})</h3><p>${(s.niveaux[niv] || []).map((m) => `<span class="puce ${esc(E.statutModele[m]?.statut || '')}">${esc(m)}</span>`).join(' ')}</p>`;
    h += `<h3>Dernières actions</h3>${(E.journalAgents[cible.id] || []).map((x) => `<p>${esc(x)}</p>`).join('') || '<p class="petit">Rien depuis l\'ouverture de la page.</p>'}`;
  } else if (cible.type === 'fournisseur') {
    const f = cible.id, g = E.batiments['f-' + f], st = statutFournisseur(f), cle = E.cles[f];
    h = `<h2 style="color:${COUL_FOURNISSEUR[f] || '#fff'}">🏢 ${esc(NOMS_FOURNISSEUR[f] || f.toUpperCase())}</h2>
      <p>Statut : <span class="puce ${esc(st)}">${esc(NOM_STATUT[st])}</span></p>
      <p>${f === 'local' ? 'Modèle Mistral qui tourne <b>sur ton PC</b> avec Ollama : gratuit, sans quota, sans internet. Il fait travailler ta carte graphique.'
        : SANS_CLE.has(f) ? 'Accès <b>gratuit sans clé</b> (OVHcloud AI Endpoints, appelé en direct) : 2 requêtes par minute et par modèle.'
        : !cle ? 'Aucune clé : ajoute-la avec <b>omniroute\\Ajouter une cle.bat</b> (gratuit).'
        : cle.actif === false ? `Clé « ${esc(cle.nom)} » <b>désactivée par OmniRoute</b> (refusée par le fournisseur) : remplace-la avec <b>omniroute\\Ajouter une cle.bat</b>.`
        : `Clé enregistrée dans OmniRoute (« ${esc(cle.nom)} »).`}</p>
      <h3>Étages = modèles</h3><table><tr><th>Modèle</th><th>État</th><th>Appels</th><th>Durée</th></tr>
      ${g.userData.modeles.map((m) => { const v = E.statutModele[`${f}/${m}`] || {}; return `<tr><td>${esc(m)}</td><td><span class="puce ${esc(v.statut || '')}">${esc(NOM_STATUT[v.statut] || '—')}</span></td><td>${v.appels || 0}</td><td>${v.duree != null ? esc(v.duree) + ' s' : '—'}</td></tr>`; }).join('')}</table>`;
    const sept = (s.stats_modeles || []).filter((m) => m.fournisseur === f);
    if (sept.length) h += `<h3>Sur 7 jours</h3><table class="tableau-modeles">${ENTETE_MODELES}${sept.map((m) => ligneModele(m, s.pauses || {})).join('')}</table>`;
    const err = Object.entries(E.statutModele).filter(([k, v]) => k.startsWith(f + '/') && v.erreur).map(([k, v]) => `${k} : ${v.erreur}`)[0];
    if (err) h += `<h3>Dernière erreur</h3><pre>${esc(err)}</pre>`;
  } else if (cible.id === undefined && cible.type === 'hub') {
    h = `<h2>🛰 OmniRoute</h2><div class="role">Tous les appels de modèles passent par ce routeur local. Il garde tes clés, chiffrées, et bascule d'un modèle à l'autre.</div>
      <h3>Mode actuel : ${esc(s.mode)}</h3><table><tr><th>Mode</th><th>Analyste</th><th>Avocats</th><th>Juge</th></tr>
      ${Object.entries(s.modes || {}).map(([m, r]) => `<tr><td>${esc(m)}</td><td>${esc(r.analyste)}</td><td>${esc(r.haussier)}</td><td>${esc(r.juge)}</td></tr>`).join('')}</table>
      <p class="petit">En « auto » : économie en routine, équilibré quand le marché bouge, juge d'appel « fort » avant tout achat.</p>
      <h3>Clés enregistrées</h3><p>${Object.keys(E.cles).map((f) => `<span class="puce">${esc(f)}</span>`).join(' ') || '—'}</p>`;
    const cap = capaciteAccessible(s), conso = s.consommation || { total: 0, par_fournisseur: [] };
    h += `<h3>Tokens du mois (${esc(conso.mois || '')})</h3>
      <p>Consommés : <b>${grand(conso.total)}</b> · capacité gratuite connue et active : <b>${grand(cap.total)}</b>${cap.total >= 1e9 ? ' ✅' : ''}</p>
      <table><tr><th>Fournisseur</th><th>Ce mois</th><th>Appels</th><th>Gratuit / mois</th></tr>
      ${[...new Set([...conso.par_fournisseur.map((x) => x.fournisseur), ...Object.keys(s.capacite || {})])].map((f) => {
        const c = conso.par_fournisseur.find((x) => x.fournisseur === f) || {}, d = cap.detail.find((x) => x.f === f);
        return `<tr><td>${esc(f)}</td><td>${grand(c.tokens || 0)}</td><td>${c.appels || 0}</td><td>${d ? `${grand(d.cap)} ${d.active ? '' : '<span class="petit">(pas de clé active)</span>'}` : '<span class="petit">limité par minute/jour</span>'}</td></tr>`;
      }).join('')}</table>
      <p class="petit">Plus tu ajoutes de fournisseurs gratuits (Groq, Cerebras, NVIDIA…) avec <b>omniroute\Ajouter une cle.bat</b>, plus la capacité totale monte et moins les saturations bloquent. Mistral n'est plus gratuit pour l'API (plan Pro ou Pay-as-you-go, payants).</p>`;
  } else if (cible.id === 'studio') {
    h = `<h2 style="color:#4cc3ff">🎬 Studio vidéo</h2><div class="role">${esc(AGENTS.analyste.role)}</div>
      <input id="d-lien" type="url" placeholder="Colle un lien de vidéo…" maxlength="500">
      <div class="actions"><button class="principal" id="d-analyser">Analyser le lien</button><button id="d-ecran">🖥 Analyser mon écran</button>
      <button id="d-capture">${s.orchestrateur?.capture ? '⏹ Couper la capture auto' : '⏺ Capture auto de l\'écran'}</button></div>
      <h3>Dernières fiches</h3><table>${(s.analyses || []).map((a) => `<tr><td>${esc(a.le?.slice(5, 16).replace('T', ' '))}</td><td>${esc(a.titre)}<br><span class="petit">${esc(a.auteur)}</span></td><td><span class="puce ${esc(a.biais)}">${esc(a.biais)}</span>${a.promo ? ' ⚠' : ''}</td></tr>`).join('') || '<tr><td>Aucune</td></tr>'}</table>`;
  } else if (cible.id === 'tribunal') {
    h = `<h2 style="color:#ffc94d">⚖ Tribunal du débat</h2><div class="role">Haussier contre baissier (plaidoirie puis réplique), puis le juge tranche.</div>
      <div class="actions"><button class="principal" id="d-debat">Lancer un débat maintenant</button></div>
      <h3>Derniers verdicts</h3>${(s.verdicts || []).map((v) => `<p><span class="puce ${esc(v.decision)}">${esc(v.decision)}</span> <span class="petit">${esc(v.le?.slice(5, 16).replace('T', ' '))} · confiance ${esc(v.confiance)}</span><br>${esc((v.raisons || [])[0] || '')}<br><span class="petit">${esc((v.modeles || []).join(' / '))}</span></p>`).join('') || '<p>Aucun débat.</p>'}`;
  } else if (cible.id === 'memoire') {
    const n = s.memoire || {};
    h = `<h2 style="color:#5ef0d4">📚 Bibliothèque-mémoire</h2><div class="role">${esc(AGENTS.archiviste.role)}</div>
      <p>${n.souvenirs || 0} souvenirs · ${n.analyses || 0} analyses · ${n.debats || 0} débats · ${n.signaux || 0} signaux</p>
      ${(() => { const c = s.memoire_classee || {}; return `<h3>Tiroirs de la mémoire</h3><table>
        <tr><td>Exceptionnel (vidéos, s'efface en ~2 semaines)</td><td>${esc(c.exceptionnel ?? '—')}</td></tr>
        <tr><td>Situationnel (débats, leçons, ~3 mois)</td><td>${esc(c.situationnel ?? '—')}</td></tr>
        <tr><td>Durable (a fait ses preuves, ~1 an)</td><td>${esc(c.durable ?? '—')}</td></tr>
        <tr><td>Archivés (jamais effacés, plus rappelés)</td><td>${esc(c.archives ?? '—')}</td></tr>
        <tr><td>Mis de côté à l'écriture</td><td>${esc(c.mis_de_cote ?? '—')}</td></tr></table>
        <h3>Règles apprises (observations, jamais des ordres)</h3>${(c.regles || []).map((r) => `<p class="petit">• ${esc(r)}</p>`).join('') || '<p class="petit">Aucune pour l\'instant (il faut au moins 3 signaux semblables).</p>'}`; })()}
      <input id="d-question" placeholder="Chercher un souvenir (ex. : support cassé avec fort volume)"><div class="actions"><button id="d-chercher">Chercher</button></div><div id="d-resultats"></div>`;
  } else if (cible.id === 'signaux') {
    h = `<h2 style="color:#ff9f43">✉ Bureau des signaux</h2><div class="role">${esc(AGENTS.signaux.role)}</div>
      <table><tr><th>Signal</th><th>Statut</th><th>R</th></tr>${(s.signaux || []).map((x, i) => `<tr><td><a href="#" data-signal="${i}">${esc(x.decision)} ${esc(x.le?.slice(5, 16).replace('T', ' '))}</a></td><td><span class="puce ${esc(x.statut)}">${esc(x.statut)}</span></td><td>${x.r == null ? '—' : esc(x.r)}</td></tr>`).join('') || '<tr><td colspan="3">Aucun signal pour l\'instant.</td></tr>'}</table><div id="d-json"></div>`;
    const g = s.reglages || {};
    h += `<h3>Garde-fous imposés par le code</h3><table>
      <tr><td>Capital fictif</td><td>${nb(g.capital_fictif_usdt, 0)} USDT</td></tr>
      <tr><td>Risque maximum par signal</td><td>${esc(g.risque_par_signal_pct)} % du capital</td></tr>
      <tr><td>Taille maximum d'une position</td><td>${esc(g.position_max_pct_capital)} % du capital</td></tr>
      <tr><td>Confiance minimum du juge</td><td>${esc(g.confiance_min)}</td></tr>
      <tr><td>Gain visé minimum</td><td>${esc(g.ratio_gain_risque_min)} fois le risque</td></tr>
      <tr><td>Stop</td><td>entre 0,5 et 3 ATR sous l'entrée</td></tr>
      <tr><td>Entrée valable</td><td>${esc(g.validite_entree_heures)} h, puis le signal expire</td></tr>
      <tr><td>Durée maximum</td><td>${esc(g.horizon_max_heures)} h</td></tr></table>
      <p class="petit">Marché au comptant seulement, une position à la fois. Ces règles ne se changent pas depuis la ville. Aucun signal n'est jamais envoyé.</p>
      ${(s.avertissements_config || []).map((a) => `<p class="petit" style="color:#f59e0b">⚠ Réglage corrigé : ${esc(a)}</p>`).join('')}`;
  } else if (cible.id === 'observatoire') {
    const st = s.stats || {};
    h = `<h2 style="color:#b48cff">🔭 Observatoire</h2><div class="role">${esc(AGENTS.evaluateur.role)}</div>
      <div class="actions"><button class="principal" id="d-evaluer">Évaluer maintenant</button></div>
      <h3>Résultats des signaux</h3><p>${st.signaux_termines ? `${st.signaux_termines} terminés · ${st.taux_reussite_pct} % gagnants · moyenne ${st.resultat_moyen_R} R · total ${st.resultat_total_R} R` : 'Aucun signal terminé pour l\'instant.'}</p>
      ${(() => { const r = s.regime || {}; return `<h3>Régime du marché (dernier débat)</h3><p>${r.etat ? `<b>${esc(r.etat)}</b> · volatilité ${esc(r.volatilite)} · ADX ${esc(r.adx14)} · efficacité ${esc(r.efficacite20)}` : 'Pas encore de débat avec régime.'}</p><p class="petit">Une étiquette pour classer les situations, pas une prévision.</p>`; })()}
      ${(() => { const ev = (s.fiabilite || {}).evaluation || {}; const ligne = (nom, x) => x ? `<tr><td>${nom}</td><td>${esc(x.rendement_pct)} %</td><td>${esc(x.sharpe_an ?? '—')}</td><td>${esc(x.perte_max_pct)} %</td></tr>` : '';
        const c = ev.comparaison_acheter_garder;
        return `<h3>Le bot contre les références (même période, mêmes frais)</h3>${ev.bot ? `<table><tr><th></th><th>Rendement</th><th>Sharpe/an</th><th>Perte max</th></tr>
          ${ligne('Bot (fictif)', ev.bot)}${ligne('Acheter et garder BTC', ev.acheter_garder)}${ligne('Règle EMA 20/50', ev.ema_20_50)}</table>
          <p>PSR : ${esc(ev.bot.psr_contre_0 ?? '—')} · dégonflé (${esc(ev.bot.essais)} essais) : ${esc(ev.bot.psr_degonfle ?? '—')} · jours minimum : ${esc(ev.bot.min_trl_jours ?? '—')}</p>
          ${c ? `<p>Contre acheter et garder : <b>${esc(c.verdict)}</b>${c.indicatif ? ` <span class="petit">(${esc(c.explication)})</span>` : ''}</p>` : ''}`
          : `<p class="petit">${esc(ev.note || 'Rien à évaluer encore.')}</p>`}`; })()}
      <h3>Fiabilité des sources vidéo</h3><table>${(s.sources || []).map((x) => `<tr><td>${esc(x.source)}${x.peu_fiable ? ' <span class="petit" style="color:#f59e0b">peu fiable</span>' : ''}</td><td>${esc(x.justes_pct)} % justes</td><td>poids ${esc(x.poids)}</td><td>${esc(x.analyses_evaluees)} jugées</td></tr>`).join('') || '<tr><td>Pas encore assez de recul.</td></tr>'}</table>
      <h3>⏪ Rejouer le passé</h3>
      <p class="petit">Refait le débat à des dates passées, sans rien connaître de la suite, puis compare avec ce que le prix a vraiment fait. Compte quelques minutes par date.</p>
      <div class="ligne-champs"><label>Jours <input id="d-jours" type="number" min="1" max="7" value="3"></label>
        <label>Dates <input id="d-points" type="number" min="1" max="12" value="4"></label>
        <button id="d-rejouer">Lancer le rejeu</button></div>
      ${(s.rejeux || []).map((l) => `<p><a href="#" data-lot="${esc(l.lot)}">${esc(l.lot)}</a> <span class="petit">${esc(l.points)} date(s) · mode ${esc(l.mode)}</span><br>
        ${Object.entries(l.jugements || {}).map(([k, n]) => `<span class="puce">${esc(JUGEMENTS[k] || k)} : ${esc(n)}</span>`).join(' ')}
        <br><span class="petit">achats du système : ${esc(l.resultat_total_r)} R · achat de référence : ${esc(l.reference_total_r)} R</span></p>`).join('') || '<p class="petit">Aucun rejeu pour l\'instant.</p>'}
      <div id="d-lot"></div>`;
  } else if (cible.id === 'binance') {
    const m = s.marche || {};
    h = `<h2 style="color:#f0b90b">📡 Tour Binance</h2><div class="role">${esc(AGENTS.flux.role)}</div>
      <p>Prix : <b>${nb(E.prix)} $</b> · achat ${nb(m.bid)} / vente ${nb(m.ask)}</p><p>Flux : <span class="puce ${E.connecte ? 'ok' : 'erreur'}">${E.connecte ? 'connecté' : 'coupé'}</span></p>
      <p class="petit">Un mouvement de ${esc(s.declencheur?.mouvement_pct)} % en ${esc(s.declencheur?.fenetre_minutes)} min déclenche un débat anticipé.</p>`;
  } else if (cible.id === 'claude') {
    const c = s.claude || {};
    h = `<h2 style="color:#ff9a6b">✳ QG Claude</h2><div class="role">Claude ne tourne pas dans la boucle (quota) : il supervise et améliore.</div>
      ${(c.taches || []).map((t) => `<p><b>${esc(t.nom)}</b><br><span class="petit">${esc(t.quand)}</span></p>`).join('')}
      <h3>À revoir par Opus</h3><p>${esc(c.file_opus_en_attente)} élément(s) en attente dans <b>Projets Claude\\a-revoir-par-opus.md</b></p>
      <h3>Derniers rapports</h3>${(c.rapports || []).map((r) => `<p>${esc(r)}</p>`).join('') || '<p class="petit">Aucun rapport pour l\'instant.</p>'}`;
  }
  $('#contenu-details').innerHTML = h;
  $('#details').classList.remove('cache');
  // boutons des panneaux
  const lier = (sel, fn) => { const el = document.querySelector(sel); if (el) el.onclick = fn; };
  lier('#d-debat', () => commande({ action: 'cycle' }));
  lier('#d-evaluer', () => commande({ action: 'evaluer' }));
  lier('#d-ecran', () => commande({ action: 'analyser', source: 'ecran' }));
  lier('#d-analyser', () => { const v = $('#d-lien').value.trim(); if (v) commande({ action: 'analyser', source: v }); });
  lier('#d-capture', () => commande({ action: 'capture', active: !E.snapshot.orchestrateur.capture }));
  lier('#d-chercher', async () => {
    const q = $('#d-question').value.trim();
    if (!q) return;
    $('#d-resultats').innerHTML = '<p class="petit">Recherche…</p>';
    const r = await api('/api/rechercher?q=' + encodeURIComponent(q));
    $('#d-resultats').innerHTML = r.map((x) => `<p><span class="puce">${esc(x.type)}</span> <span class="petit">${esc(x.le?.slice(0, 16))} · ressemblance ${esc(x.similarite)}</span><br>${esc(x.texte)}</p>`).join('') || '<p>Aucun souvenir.</p>';
  });
  lier('#d-rejouer', () => commande({ action: 'rejouer', jours: +$('#d-jours').value, points: +$('#d-points').value }));
  document.querySelectorAll('[data-lot]').forEach((a) => a.onclick = async (ev) => {
    ev.preventDefault();
    $('#d-lot').innerHTML = '<p class="petit">Chargement…</p>';
    try {
      const points = await api('/api/rejeu?lot=' + encodeURIComponent(a.dataset.lot));
      $('#d-lot').innerHTML = `<table><tr><th>Date</th><th>Verdict</th><th>Résultat</th><th>Référence</th><th>Jugement</th></tr>${points.map((p) =>
        `<tr><td>${esc(quand(p.date_rejouee))}</td><td><span class="puce ${esc(p.verdict?.decision)}">${esc(p.verdict?.decision)}</span></td>
        <td>${p.resultat_r == null ? '—' : esc(p.resultat_r) + ' R'}</td><td>${p.reference_r == null ? '—' : esc(p.reference_r) + ' R'}</td>
        <td>${esc(JUGEMENTS[p.jugement] || p.jugement)}</td></tr>`).join('')}</table>
        <p class="petit">Petit échantillon : ce n'est pas une preuve. Le rapport complet est dans le dossier rapports.</p>`;
    } catch (e) { $('#d-lot').innerHTML = '<p>Lot introuvable.</p>'; }
  });
  document.querySelectorAll('[data-signal]').forEach((a) => a.onclick = (ev) => {
    ev.preventDefault();
    $('#d-json').innerHTML = `<pre>${esc(JSON.stringify(E.snapshot.signaux[+a.dataset.signal].json, null, 2))}</pre>`;
  });
  // la caméra vise la sélection
  const obj = cible.type === 'debat' ? E.batiments.tribunal : cible.type === 'robot' ? E.robots[cible.id] : cible.type === 'fournisseur' ? E.batiments['f-' + cible.id] : cible.type === 'hub' ? hub : E.batiments[cible.id];
  if (obj) E.viseur = obj.position.clone().setY(cible.type === 'robot' ? 3 : 10);
}

async function commande(corps) {
  try {
    const r = await api('/api/action', corps);
    toast(r.message || (r.ok ? 'OK' : 'Refusé'), r.ok ? '#5cc8ff' : '#ef4444');
    if (r.ok) setTimeout(charger, 800);
  } catch (e) { toast('Orchestrateur injoignable : est-il lancé ?', '#ef4444'); }
}

// ---------------------------------------------------------------- clics dans la scène
const rayon = new THREE.Raycaster();
const souris = new THREE.Vector2();
let appui = null;
rendu.domElement.addEventListener('pointerdown', (e) => { appui = [e.clientX, e.clientY]; E.derniereAction = Date.now(); });
rendu.domElement.addEventListener('pointerup', (e) => {
  if (!appui || Math.hypot(e.clientX - appui[0], e.clientY - appui[1]) > 6) return;
  souris.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  rayon.setFromCamera(souris, camera);
  const t = rayon.intersectObjects(cliquables, false)[0];
  if (t) ouvrir(t.object.userData.cible); else fermerDetails();
});
rendu.domElement.addEventListener('pointermove', (e) => {
  souris.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  rayon.setFromCamera(souris, camera);
  const touche = rayon.intersectObjects(cliquables, false)[0];
  rendu.domElement.style.cursor = touche ? 'pointer' : 'grab';
  infobulle(touche && touche.object.userData.cible, e.clientX, e.clientY);
});
rendu.domElement.addEventListener('pointerleave', () => infobulle(null));
// Infobulle au survol : nom, état réel et heure de la dernière donnée connue.
const bulle = document.createElement('div');
bulle.id = 'infobulle'; bulle.className = 'cache'; bulle.setAttribute('role', 'tooltip');
document.body.append(bulle);
function texteInfobulle(c) {
  if (c.type === 'robot') { const a = AGENTS[c.id], r = E.robots[c.id]; return a && `<b style="color:${a.couleur}">${esc(a.nom)}</b><br>${r?.userData.etat === 'travaille' ? '⚙ au travail' : 'au repos'}<br><span class="h">${esc(a.role)}</span>`; }
  if (c.type === 'fournisseur') { const st = statutFournisseur(c.id); return `<b>${esc(NOMS_FOURNISSEUR[c.id] || c.id.toUpperCase())}</b><br><i style="color:${COUL_STATUT[st] || '#94a3b8'}">●</i> ${esc(NOM_STATUT[st] || st)}`; }
  if (c.type === 'hub') return "<b>Chef d'orchestre</b><br>" + esc(E.snapshot?.orchestrateur?.pause ? 'débats automatiques en pause' : E.snapshot?.orchestrateur?.occupe || 'en veille');
  if (c.type === 'debat') return '<b>Tribunal du débat</b><br>Clique pour voir le dernier débat';
  const q = QUARTIER.find((x) => x.id === c.id);
  return q && `<b>${esc(q.nom)}</b>${E.sous[q.id]?.textContent ? '<br>' + esc(E.sous[q.id].textContent) : ''}`;
}
function infobulle(cible, x, y) {
  const h = cible && texteInfobulle(cible);
  if (!h || ETROIT) { bulle.classList.add('cache'); return; }
  bulle.innerHTML = h + `<br><span class="h">mis à jour à ${heure(E.majLe || Date.now() / 1000)}</span>`;
  bulle.classList.remove('cache');
  bulle.style.left = Math.min(x + 16, innerWidth - bulle.offsetWidth - 8) + 'px';
  bulle.style.top = Math.min(y + 16, innerHeight - bulle.offsetHeight - 8) + 'px';
}

// ---------------------------------------------------------------- barre : boutons
$('#mode').onchange = (e) => commande({ action: 'mode', mode: e.target.value });
$('#btn-debat').onclick = () => commande({ action: 'cycle' });
$('#btn-evaluer').onclick = () => commande({ action: 'evaluer' });
$('#btn-pause').onclick = () => commande({ action: E.snapshot?.orchestrateur?.pause ? 'reprendre' : 'pause' });
$('#btn-visite').onclick = () => { controles.autoRotate = !controles.autoRotate; $('#btn-visite').classList.toggle('principal', controles.autoRotate); };
$('#btn-analyser').onclick = () => { $('#dialogue').classList.remove('cache'); $('#lien').focus(); };
$('#dlg-annuler').onclick = () => $('#dialogue').classList.add('cache');
$('#dlg-ok').onclick = () => { const v = $('#lien').value.trim(); if (v) { commande({ action: 'analyser', source: v }); $('#dialogue').classList.add('cache'); $('#lien').value = ''; } };
$('#dlg-ecran').onclick = () => { commande({ action: 'analyser', source: 'ecran' }); $('#dialogue').classList.add('cache'); };
$('#replier').onclick = () => { $('#direct').classList.toggle('replie'); $('#replier').textContent = $('#direct').classList.contains('replie') ? '⟨' : '⟩'; };
function montrerOnglet(nom) {
  document.querySelectorAll('.onglet').forEach((x) => x.classList.toggle('actif', x.dataset.onglet === nom));
  for (const o of ['evenements', 'historique', 'propositions', 'modeles', 'journal', 'projet', 'schema']) $('#liste-' + o).classList.toggle('cache', o !== nom);
  try { localStorage.setItem('onglet', nom); } catch (e) { /* stockage indisponible : sans importance */ }
}
document.querySelectorAll('.onglet').forEach((b) => b.onclick = () => montrerOnglet(b.dataset.onglet));
try { const o = localStorage.getItem('onglet'); if (o && $('#liste-' + o)) montrerOnglet(o); } catch (e) { /* idem */ }
$('#btn-menu').onclick = () => document.querySelector('.commandes').classList.toggle('ouvert');
$('#btn-rejouer').onclick =() => ouvrir({ type: 'batiment', id: 'observatoire' });
addEventListener('keydown', (ev) => {
  if (ev.key !== 'Escape') return;
  if (!$('#dialogue').classList.contains('cache')) $('#dialogue').classList.add('cache'); else fermerDetails();
});
$('#lien').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') $('#dlg-ok').click(); });

// ---------------------------------------------------------------- chargement et direct
let premier = true;
async function charger() {
  try {
    const s = await api('/api/etat');
    E.snapshot = s; E.majLe = Date.now() / 1000;
    E.cles = s.fournisseurs_cles || {};
    if (premier) {
      construireFournisseurs(s.niveaux, s.embeddings);
      E.bougies = (s.marche.bougies || []).slice(-120);
      for (const [id, a] of Object.entries(s.agents || {})) etatRobot(id, a.etat, a.texte);
      for (const e of s.evenements || []) traiter(e, true);
      premier = false;
      $('#chargement').style.opacity = 0;
      setTimeout(() => $('#chargement').remove(), 700);
      brancherDirect();
    }
    E.prix = s.marche.prix ?? E.prix;
    E.connecte = s.marche.connecte;
    $('#mode').value = s.mode;
    compteARebours = s.orchestrateur.prochain_cycle_s;
    orbes(s.memoire.souvenirs);
    dessinerStudio(s.analyses[0]);
    dessinerSignaux(s.signaux[0]);
    dessinerBinance();
    majPrix(); majEtat(); rafraichirFournisseurs();
    const cap = capaciteAccessible(s);
    if (E.sous.hub) E.sous.hub.textContent = `${grand(s.consommation?.total || 0)} tokens ce mois · capacité gratuite ${cap.total ? grand(cap.total) + ' chiffrée' : 'limitée par minute/jour'}`;
    const sous = E.sous.claude;
    if (sous) sous.textContent = `${s.claude.file_opus_en_attente} à revoir par Opus`;
    const st = E.sous.tribunal;
    if (st && s.verdicts[0]) st.textContent = `dernier verdict : ${s.verdicts[0].decision}`;
    const so = E.sous.observatoire;
    if (so) so.textContent = s.stats.signaux_termines ? `${s.stats.taux_reussite_pct} % gagnants` : 'en attente de résultats';
    rendreHistorique(s.chronologie);
    rendreModeles(s.stats_modeles, s.pauses);
    $('#symbole').textContent = s.symbole;
    // Le panneau ouvert n'est redessiné que si l'on n'y perd rien : ni texte tapé, ni résultat affiché.
    const p = $('#contenu-details');
    const occupe = E.selection?.type === 'debat' || p.contains(document.activeElement)
      || [...p.querySelectorAll('input[type=url], input:not([type])')].some((i) => i.value)
      || ['#d-json', '#d-resultats', '#d-lot'].some((sel) => p.querySelector(sel)?.innerHTML);
    if (E.selection && !occupe) ouvrir(E.selection);
  } catch (e) {
    if (String(e.message).includes('jeton')) return;
    $('#etat-orchestrateur').innerHTML = '<b style="color:#f87171">Orchestrateur injoignable</b> — lance « Lancer l\'orchestrateur.bat »';
    if (premier) $('#chargement').textContent = 'Orchestrateur injoignable : lance « Lancer l\'orchestrateur.bat », puis recharge la page.';
  }
}
function brancherDirect() {
  const es = new EventSource('/api/direct?jeton=' + JETON);
  es.onmessage = (m) => { try { traiter(JSON.parse(m.data)); } catch (err) { console.error(err); } };
  es.onerror = () => {
    $('#etat-orchestrateur').innerHTML = '<b style="color:#f59e0b">Connexion perdue, nouvel essai…</b>';
    if (es.readyState === EventSource.CLOSED) { // le navigateur a abandonné : on reprend nous-mêmes
      es.close();
      setTimeout(() => charger().finally(brancherDirect), 5000);
    }
  };
  es.onopen = () => majEtat();
}
charger();
setInterval(charger, 20000);

// ---------------------------------------------------------------- boucle d'animation
const horloge = new THREE.Clock();
function animer() {
  requestAnimationFrame(animer);
  const dt = Math.min(horloge.getDelta(), 0.1), t = horloge.elapsedTime;
  if (document.body.dataset.vue === 'tableau') return; // vue 3D cachée : on ne dessine rien (économise le processeur graphique)
  if (!CALME && !controles.autoRotate && Date.now() - E.derniereAction > 90000 && !E.selection) controles.autoRotate = true;
  hub.userData.anneaux[0].rotation.z += dt * 0.6;
  hub.userData.anneaux[1].rotation.z -= dt * 0.35;
  hub.userData.coeur.material.emissiveIntensity = 0.7 + 0.5 * Math.sin(t * 2) + (E.appels.size ? 0.8 : 0);
  for (const r of Object.values(E.robots)) {
    const u = r.userData, travail = u.etat === 'travaille';
    r.position.y = u.base.y + Math.abs(Math.sin(t * (travail ? 6 : 1.6) + u.phase)) * (travail ? 0.6 : 0.15);
    u.halo.rotation.z += dt * 2;
    u.antenne.material.emissiveIntensity = travail ? 1 + Math.sin(t * 10) * 1 : 1.2;
    u.brasD.rotation.x = travail ? Math.sin(t * 8 + u.phase) * 0.7 : 0;
    u.brasG.rotation.x = travail ? -Math.sin(t * 8 + u.phase) * 0.7 : 0;
  }
  const mem = E.batiments.memoire;
  const o = mem.userData.orbes, tmp = new THREE.Object3D();
  for (let i = 0; i < o.count; i++) {
    const [a, rr, hh, v] = mem.userData.graines[i];
    tmp.position.set(Math.cos(a + t * v * 0.2) * rr, hh + Math.sin(t * v + a) * 0.6, Math.sin(a + t * v * 0.2) * rr);
    tmp.updateMatrix();
    o.setMatrixAt(i, tmp.matrix);
  }
  o.instanceMatrix.needsUpdate = true;
  E.batiments.observatoire.userData.lunette.rotation.z = Math.sin(t * 0.3) * 0.4;
  E.batiments.claude.userData.orbe.rotation.y += dt * 0.8;
  E.batiments.claude.userData.orbe.position.y += Math.sin(t * 1.5) * 0.01;
  E.batiments.binance.userData.balise.material.emissiveIntensity = E.connecte ? 1.5 + Math.sin(t * 4) : 0.2;
  for (const info of Object.values(E.etages)) {
    if (info.flash) {
      info.flash.t -= dt * 0.8;
      info.etage.material.emissive.set(info.flash.couleur);
      info.etage.material.emissiveIntensity = Math.max(0.06, info.flash.t * 1.2);
      if (info.flash.t <= 0) { info.flash = null; info.etage.material.emissive.set(COUL_FOURNISSEUR[info.fournisseur] || '#7c8db5'); info.etage.material.emissiveIntensity = 0.06; }
    }
  }
  for (const env of E.effets || []) {
    env.userData.vie += dt;
    env.position.y += dt * 8;
    env.rotation.y += dt * 3;
    if (env.userData.vie > 4) { scene.remove(env); env.userData.mort = true; }
  }
  if (E.effets) E.effets = E.effets.filter((x) => !x.userData.mort);
  animerAppels(dt);
  if (E.viseur) { controles.target.lerp(E.viseur, 0.06); if (controles.target.distanceTo(E.viseur) < 0.3) E.viseur = null; }
  if (controles.autoRotate && !E.viseur) { // caméra cinéma : survol lent qui monte et descend doucement
    const d = camera.position.distanceTo(controles.target), h = 34 + Math.sin(t * 0.06) * 26;
    camera.position.y += (h - camera.position.y) * 0.004;
    const dv = 185 + Math.sin(t * 0.045) * 45;
    if (Math.abs(d - dv) > 1) camera.position.sub(controles.target).multiplyScalar(1 + (dv - d) / d * 0.003).add(controles.target);
  }
  controles.update();
  conteneur.classList.toggle('loin', camera.position.distanceTo(controles.target) > 150); // de loin : seulement les bâtiments
  decor.rendre(dt, t);
  etiquettes.render(scene, camera);
}
const decor = embellir({ scene, rendu, camera, etroit: ETROIT });
animer();
addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  rendu.setSize(innerWidth, innerHeight);
  etiquettes.setSize(innerWidth, innerHeight);
  decor.taille();
});
