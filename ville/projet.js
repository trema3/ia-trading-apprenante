// Onglets « Projet » (lire les fichiers, lancer les tâches sûres) et « Schéma » (architecture cliquable, flux en direct).
// Tout est en lecture seule côté fichiers ; les seules actions possibles sont celles de la liste fermée du serveur.
const JETON = document.body.dataset.jeton;
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const date = (s) => new Date(s * 1000).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const taille = (o) => o < 1024 ? `${o} o` : o < 1048576 ? `${(o / 1024).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} Ko` : `${(o / 1048576).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} Mo`;

async function api(chemin, corps) {
  const r = await fetch(chemin, { method: corps ? 'POST' : 'GET', headers: { 'X-Jeton': JETON, 'Content-Type': 'application/json' },
    body: corps ? JSON.stringify(corps) : undefined });
  const d = await r.json().catch(() => null);
  if (!r.ok || d === null) throw new Error((d && d.erreur) || `erreur HTTP ${r.status}`);
  return d;
}
function toast(texte, couleur = '#5cc8ff') {
  const d = document.createElement('div');
  d.className = 'toast'; d.style.borderLeftColor = couleur; d.textContent = texte;
  $('#toasts').append(d); setTimeout(() => d.remove(), 6000);
}

// ------------------------------------------------------------------ onglet Projet
const P = { donnees: null, ouvertes: new Set(['rapports']), filtreZone: null };

async function chargerProjet() {
  try { P.donnees = await api('/api/projet'); rendreProjet(); }
  catch (e) { $('#liste-projet').innerHTML = `<p class="petit">Projet illisible : ${esc(e.message)}</p>`; }
}
function blocTache() {
  const t = P.donnees?.taches || {};
  if (t.en_cours) return `<p class="tache-etat encours">⏳ ${esc(t.en_cours.nom)} en cours depuis ${Math.round(Date.now() / 1000 - t.en_cours.debut)} s…</p>`;
  if (!t.derniere) return '<p class="petit">Aucune tâche lancée depuis le démarrage.</p>';
  const d = t.derniere;
  return `<details class="tache-etat ${d.ok ? 'ok' : 'echec'}"><summary>${d.ok ? '✔' : '✘'} ${esc(d.nom)} : ${d.ok ? 'réussi' : 'ÉCHEC'}
    (${esc(d.duree)} s, ${esc(date(d.fin))})</summary><pre>${esc(d.sortie)}</pre></details>`;
}
function rendreProjet() {
  const d = P.donnees;
  let h = `<div class="projet-taches"><b>Actions sûres</b>
    <div class="ligne-boutons">
      <button data-tache="tester" title="Lance les tests automatiques (garde-fous, évaluateur, serveur…)">🧪 Lancer les tests</button>
      <button data-tache="sauvegarder" title="Zip de tout le dossier Projets Claude (10 derniers gardés)">💾 Sauvegarder le projet</button>
    </div>${blocTache()}
    <p class="petit">Débat, évaluation, rejeu et analyse : boutons de la barre du haut. Aucune action ne peut envoyer d'ordre ni changer un garde-fou.</p></div>`;
  if (P.filtreZone) h += `<p class="petit">Filtré sur « ${esc(P.filtreZone)} » · <a href="#" id="tout-projet">tout montrer</a></p>`;
  for (const z of d.zones) {
    if (P.filtreZone && z.id !== P.filtreZone) continue;
    const ouverte = P.ouvertes.has(z.id) || P.filtreZone === z.id;
    h += `<details class="zone" data-zone="${esc(z.id)}" ${ouverte ? 'open' : ''}><summary>📁 ${esc(z.titre)} <span class="h">${z.fichiers.length}</span></summary>`;
    h += z.fichiers.length ? '<ul>' + z.fichiers.map((f) => `<li><button class="fichier" data-zone="${esc(z.id)}" data-nom="${esc(f.nom)}">
      <span>${esc(f.nom)}</span><span class="h">${taille(f.taille)} · ${esc(date(f.modifie))}</span></button></li>`).join('') + '</ul>'
      : '<p class="petit">Vide pour l\'instant.</p>';
    h += '</details>';
  }
  $('#liste-projet').innerHTML = h;
}
$('#liste-projet').addEventListener('click', async (ev) => {
  const b = ev.target.closest('button');
  if (ev.target.id === 'tout-projet') { ev.preventDefault(); P.filtreZone = null; rendreProjet(); return; }
  if (!b) return;
  if (b.dataset.tache) {
    try { toast((await api('/api/action', { action: 'tache', tache: b.dataset.tache })).message || 'Tâche lancée'); }
    catch (e) { toast(e.message, '#ef4444'); }
    chargerProjet();
  } else if (b.dataset.nom) ouvrirFichier(b.dataset.zone, b.dataset.nom);
});
$('#liste-projet').addEventListener('toggle', (ev) => {
  const z = ev.target.dataset?.zone; if (!z) return;
  ev.target.open ? P.ouvertes.add(z) : P.ouvertes.delete(z);
}, true);

// Lecteur plein écran
const L = { texte: '', lignes: [] };
async function ouvrirFichier(zone, nom) {
  const boite = $('#lecteur');
  boite.classList.remove('cache');
  boite.innerHTML = '<div class="lecteur-boite"><p>Chargement…</p></div>';
  try {
    const f = await api(`/api/projet/fichier?zone=${encodeURIComponent(zone)}&nom=${encodeURIComponent(nom)}`);
    let texte = f.texte;
    if (nom.endsWith('.json')) { try { texte = JSON.stringify(JSON.parse(texte), null, 2); } catch (e) { /* on montre tel quel */ } }
    L.texte = texte; L.lignes = texte.split('\n');
    boite.innerHTML = `<div class="lecteur-boite">
      <header><b>${esc(nom)}</b><span class="h">${esc(zone)} · ${taille(f.taille)} · modifié le ${esc(date(f.modifie))} · ${L.lignes.length} lignes</span>
      <input id="lecteur-filtre" type="search" placeholder="Filtrer les lignes…" maxlength="80">
      <button id="lecteur-fin" title="Aller à la fin">⤓</button><button id="lecteur-fermer" title="Fermer (Échap)">✕</button></header>
      ${f.coupe ? '<p class="avert">Fichier long : seule la fin est montrée.</p>' : ''}
      ${f.masques ? `<p class="avert">${f.masques} passage(s) ressemblant à une clé ont été masqués.</p>` : ''}
      <pre id="lecteur-texte"></pre></div>`;
    afficherLignes('');
    $('#lecteur-filtre').oninput = (e) => afficherLignes(e.target.value);
    $('#lecteur-fermer').onclick = fermerLecteur;
    $('#lecteur-fin').onclick = () => { const p = $('#lecteur-texte'); p.scrollTop = p.scrollHeight; };
    if (/journal|\.log$|\.jsonl$/.test(nom)) $('#lecteur-fin').click();
  } catch (e) {
    boite.innerHTML = `<div class="lecteur-boite"><p>Impossible de lire ce fichier : ${esc(e.message)}</p><button id="lecteur-fermer">Fermer</button></div>`;
    $('#lecteur-fermer').onclick = fermerLecteur;
  }
}
function afficherLignes(filtre) {
  const pre = $('#lecteur-texte'); if (!pre) return;
  const f = filtre.trim().toLowerCase();
  const garde = f ? L.lignes.map((l, i) => [i + 1, l]).filter(([, l]) => l.toLowerCase().includes(f)) : L.lignes.map((l, i) => [i + 1, l]);
  const texte = garde.slice(0, 5000).map(([n, l]) => `${String(n).padStart(5)}  ${l}`).join('\n');
  pre.textContent = (garde.length > 5000 ? `[${garde.length} lignes : seules les 5000 premières sont montrées ; filtrez pour affiner]\n` : '') + (texte || 'Aucune ligne ne contient ce texte.');
}
function fermerLecteur() { $('#lecteur').classList.add('cache'); $('#lecteur').innerHTML = ''; }
$('#lecteur').addEventListener('click', (e) => { if (e.target.id === 'lecteur') fermerLecteur(); });
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#lecteur').classList.contains('cache')) { e.stopPropagation(); fermerLecteur(); } }, true);

// ------------------------------------------------------------------ onglet Schéma
const NOEUDS = {
  videos:     { x: 75,  y: 34,  t: 'Vidéos et liens', s: 'YouTube, X, Reddit, écran', zone: 'videos', c: '#4cc3ff',
    d: "Les liens de liens.txt et ceux collés dans la ville. L'Analyste les regarde et en tire un biais (haussier, baissier, neutre)." },
  binance:    { x: 265, y: 34,  t: 'Prix Binance', s: 'flux temps réel BTCUSDT', c: '#f0b90b',
    d: "Le prix arrive en direct (WebSocket Binance, lecture seule). Un mouvement fort déclenche un débat anticipé." },
  analyste:   { x: 75,  y: 108, t: 'Analyste', s: 'Gemini (vidéo)', c: '#4cc3ff',
    d: "Résume chaque vidéo : thèse, niveaux de prix, biais. Le résultat va dans la mémoire, et l'évaluateur le comparera aux vrais prix." },
  debat:      { x: 265, y: 108, t: 'Débat', s: 'avocat haussier ↔ baissier', c: '#ffc94d',
    d: "Deux modèles différents plaident l'achat et l'attente avec les prix, les indicateurs et les souvenirs de la mémoire." },
  memoire:    { x: 75,  y: 182, t: 'Mémoire', s: 'souvenirs + leçons', c: '#5ef0d4', zone: 'rapports',
    d: "Base de souvenirs vectorielle : analyses, débats, verdicts, leçons de l'évaluateur. Les débats y cherchent des situations ressemblantes." },
  juge:       { x: 265, y: 182, t: 'Juge', s: 'verdict + confiance', c: '#ffc94d',
    d: "Un troisième modèle tranche : ACHETER, ATTENDRE ou SORTIR, avec une confiance. En mode auto, un juge d'appel plus fort relit tout achat." },
  evaluateur: { x: 75,  y: 256, t: 'Évaluateur', s: 'compare aux vrais prix', c: '#b48cff', zone: 'rapports',
    d: "Toutes les 15 minutes, regarde si chaque signal a touché son objectif ou son stop (48 h au plus, frais compris), puis écrit une leçon." },
  fabrique:   { x: 265, y: 256, t: 'Garde-fous', s: 'risque 1 %, ratio, confiance', c: '#ff9f43', zone: 'documents',
    d: "Du code, pas une IA : il recalcule entrée, stop et objectif, et refuse tout signal qui dépasse une limite. Rien ne peut l'assouplir depuis la ville." },
  signaux:    { x: 170, y: 330, t: 'Signaux', s: 'fichiers, argent fictif', c: '#ff9f43', zone: 'signaux',
    d: "Chaque signal accepté est écrit dans un fichier. Aucun ordre n'est envoyé : ce système n'a aucun accès à un courtier." },
  omniroute:  { x: 60,  y: 418, t: 'OmniRoute', s: 'Gemini, NVIDIA… gratuits', c: '#4f8cff',
    d: "Routeur local (port 20128) vers les offres gratuites de plusieurs fournisseurs. Un modèle en panne est mis de côté quelques minutes." },
  ovh:        { x: 170, y: 418, t: 'OVHcloud', s: 'Qwen 397B, GPT-OSS, sans clé', c: '#7b8cff',
    d: "Grands modèles gratuits sans clé, 2 appels par minute et par modèle : la limite est respectée par le code." },
  mistral:    { x: 280, y: 418, t: 'Mistral local', s: 'sur ce PC (Ollama)', c: '#ff7000',
    d: "Ministral 3B et 8B tournent sur ta carte graphique : gratuits, illimités, rien ne sort du PC. Dernier recours si le reste est saturé." },
  ville:      { x: 105, y: 492, t: 'Ville 3D', s: "ce que tu regardes", c: '#5cc8ff', zone: 'journaux',
    d: "Montre tout en direct (port 8770, ce PC seulement). Elle lit les fichiers en liste blanche et lance les seules actions sûres." },
  poste:      { x: 245, y: 492, t: 'Poste de trading', s: 'page à part', c: '#94a3b8',
    d: "Outil séparé (dossier poste-trading) pour noter tes propres idées de trades, toujours en argent fictif." },
};
const LIENS = [['videos', 'analyste'], ['analyste', 'memoire'], ['binance', 'debat'], ['memoire', 'debat'], ['debat', 'juge'],
  ['juge', 'fabrique'], ['fabrique', 'signaux'], ['signaux', 'evaluateur'], ['evaluateur', 'memoire'],
  ['omniroute', 'debat'], ['ovh', 'debat'], ['mistral', 'debat'], ['omniroute', 'analyste']];
const W = 120, H = 44;
const S = { compte: {}, dernier: {}, choisi: null };

function bord(a, b) { // point de sortie sur le bord du rectangle a, en direction de b
  const dx = b.x - a.x, dy = b.y - a.y;
  const k = Math.min(Math.abs((W / 2) / (dx || 1e-9)), Math.abs((H / 2) / (dy || 1e-9)));
  return [a.x + dx * k, a.y + dy * k];
}
function rendreSchema() {
  let svg = `<svg id="schema" viewBox="0 0 340 520" role="img" aria-label="Schéma du projet">
    <defs><marker id="fleche" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#5b6b8f"/></marker></defs>
    <text x="170" y="384" class="sch-titre">Modèles d'IA (tous gratuits)</text>`;
  for (const [a, b] of LIENS) {
    const [x1, y1] = bord(NOEUDS[a], NOEUDS[b]), [x2, y2] = bord(NOEUDS[b], NOEUDS[a]);
    svg += `<line id="l-${a}-${b}" class="sch-lien ${NOEUDS[a].y > 380 ? 'modele' : ''}" x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" marker-end="url(#fleche)"/>`;
  }
  for (const [id, n] of Object.entries(NOEUDS)) {
    svg += `<g class="sch-noeud ${S.choisi === id ? 'choisi' : ''}" data-id="${id}" tabindex="0" role="button" aria-label="${esc(n.t)}" style="--c:${n.c}">
      <rect x="${n.x - W / 2}" y="${n.y - H / 2}" width="${W}" height="${H}" rx="9"/>
      <text x="${n.x}" y="${n.y - 4}" class="t">${esc(n.t)}</text><text x="${n.x}" y="${n.y + 11}" class="s">${esc(n.s)}</text>
      <circle class="pouls" cx="${n.x + W / 2 - 8}" cy="${n.y - H / 2 + 8}" r="3.2"/></g>`;
  }
  svg += '</svg>';
  $('#liste-schema').innerHTML = `<p class="petit">Clique sur une case. Les points qui circulent sont les vrais événements, en direct.</p>${svg}<div id="schema-info"></div>`;
  majInfo();
}
function majInfo() {
  const boite = $('#schema-info'); if (!boite) return;
  const id = S.choisi;
  if (!id) { boite.innerHTML = '<p class="petit">Le chemin d\'un signal : prix → débat → juge → garde-fous → signal → évaluateur → mémoire, qui nourrit le débat suivant.</p>'; return; }
  const n = NOEUDS[id];
  boite.innerHTML = `<h4 style="color:${n.c}">${esc(n.t)}</h4><p>${esc(n.d)}</p>
    <p class="petit">Activité vue depuis l'ouverture de la page : ${S.compte[id] || 0} événement(s)${S.dernier[id] ? `, le dernier à ${new Date(S.dernier[id]).toLocaleTimeString('fr-FR')}` : ''}.</p>
    ${n.zone ? `<button data-voir="${esc(n.zone)}">📁 Voir les fichiers liés</button>` : ''}`;
}
$('#liste-schema').addEventListener('click', (ev) => {
  const v = ev.target.closest('[data-voir]');
  if (v) { P.filtreZone = v.dataset.voir; document.querySelector('.onglet[data-onglet="projet"]').click(); return; }
  const g = ev.target.closest('.sch-noeud'); if (!g) return;
  S.choisi = g.dataset.id; rendreSchema();
});
$('#liste-schema').addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && ev.target.closest('.sch-noeud')) ev.target.closest('.sch-noeud').dispatchEvent(new Event('click', { bubbles: true })); });

function impulsion(a, b, couleur) {
  const l = document.getElementById(`l-${a}-${b}`);
  if (!l || document.hidden) return;
  l.classList.add('actif'); setTimeout(() => l.classList.remove('actif'), 900);
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const p = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
  p.setAttribute('r', '3.5'); p.setAttribute('fill', couleur || NOEUDS[a].c); p.setAttribute('class', 'sch-point');
  l.parentNode.append(p);
  const [x1, y1, x2, y2] = ['x1', 'y1', 'x2', 'y2'].map((k) => +l.getAttribute(k));
  p.animate([{ transform: `translate(${x1}px,${y1}px)` }, { transform: `translate(${x2}px,${y2}px)` }], { duration: 900, easing: 'ease-in-out' }).onfinish = () => p.remove();
}
function activer(id) {
  S.compte[id] = (S.compte[id] || 0) + 1; S.dernier[id] = Date.now();
  const g = document.querySelector(`.sch-noeud[data-id="${id}"]`);
  if (g) { g.classList.remove('bat'); void g.getBBox(); g.classList.add('bat'); }
  if (S.choisi === id) majInfo();
}
function porte(modele) { const m = String(modele || '').toLowerCase(); return m.includes('ovh') || m.includes('qwen3.5') || m.includes('gpt-oss') ? 'ovh' : m.includes('local') || m.includes('ministral') ? 'mistral' : 'omniroute'; }
const FLUX = {
  analyse: [['videos', 'analyste'], ['analyste', 'memoire']], debat: [['binance', 'debat'], ['memoire', 'debat']],
  verdict: [['debat', 'juge']], signal: [['juge', 'fabrique'], ['fabrique', 'signaux']],
  evaluation: [['signaux', 'evaluateur'], ['evaluateur', 'memoire']], alerte: [['binance', 'debat']],
};
let dernierPrix = 0;
addEventListener('ville-evt', ({ detail: { e, rejeu } }) => {
  if (e.type === 'tache') {
    if (!rejeu && e.etat === 'fin') toast(`${e.ok ? '✔' : '✘'} ${e.nom} : ${e.resume || (e.ok ? 'réussi' : 'échec')}`, e.ok ? '#4ade80' : '#ef4444');
    if (!$('#liste-projet').classList.contains('cache') || e.etat === 'fin') chargerProjet();
    return;
  }
  if (rejeu) return;
  if (e.type === 'prix') { if (Date.now() - dernierPrix > 4000) { dernierPrix = Date.now(); activer('binance'); } return; }
  if (e.type === 'appel_debut') { const p = porte(e.modele); activer(p); impulsion(p, e.role === 'analyste' && p === 'omniroute' ? 'analyste' : 'debat'); return; }
  if (e.type === 'memoire') { activer('memoire'); return; }
  for (const [a, b] of FLUX[e.type] || []) { activer(a); activer(b); impulsion(a, b); }
});

// ------------------------------------------------------------------ ouverture des onglets
document.querySelector('.onglet[data-onglet="projet"]').addEventListener('click', chargerProjet);
document.querySelector('.onglet[data-onglet="schema"]').addEventListener('click', () => { if (!$('#schema')) rendreSchema(); });
rendreSchema();
if (!$('#liste-projet').classList.contains('cache')) chargerProjet();
