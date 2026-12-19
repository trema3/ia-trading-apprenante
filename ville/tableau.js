// Tableau de bord (vue principale) + bascule vers la ville 3D (chargée seulement quand on l'ouvre).
// Lecture seule : utilise les routes existantes (/api/etat, /api/controle, /api/placements, /api/debat, /api/bougies, /api/direct).
// Seules commandes envoyées : « cycle » et « pause / reprendre » (déjà dans la liste fermée du serveur).
// Tout texte venu du bot passe par esc() avant d'être affiché.
const JETON = document.body.dataset.jeton;
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nb = (x, d = 2) => (x == null || isNaN(x)) ? '—' : Number(x).toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x, d = 0) => (x == null || isNaN(x)) ? '—' : `${nb(x * 100, d)} %`;
const signe = (x, d = 2, u = ' %') => (x == null || isNaN(x)) ? '—' : `${x > 0 ? '+' : x < 0 ? '−' : ''}${nb(Math.abs(x), d)}${u}`;
const classeSens = (x) => x > 0 ? 'haut-txt' : x < 0 ? 'bas-txt' : 'neutre-txt';
const hm = (ms) => new Date(ms).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
const hms = (ms) => new Date(ms).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const jourHeure = (ms) => new Date(ms).toLocaleString('fr-FR', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
const jour = (ms) => new Date(ms).toLocaleDateString('fr-FR', { day: '2-digit', month: 'short' });
const iso = (s) => s ? Date.parse(s) : null;
function duree(s) {
  if (s == null || isNaN(s)) return '—';
  s = Math.max(0, Math.round(s));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60), r = s % 60;
  if (m < 60) return r ? `${m} min ${String(r).padStart(2, '0')} s` : `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`;
}
function ilya(ms) {
  const s = (Date.now() - ms) / 1000;
  if (s < 60) return 'à l\'instant';
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`;
  if (s < 86400) return `il y a ${Math.floor(s / 3600)} h ${String(Math.floor(s % 3600 / 60)).padStart(2, '0')}`;
  return `il y a ${Math.floor(s / 86400)} j`;
}
const CALME = matchMedia('(prefers-reduced-motion: reduce)').matches;

async function api(chemin, corps) {
  const r = await fetch(chemin, {
    method: corps ? 'POST' : 'GET',
    headers: { 'X-Jeton': JETON, 'Content-Type': 'application/json' },
    body: corps ? JSON.stringify(corps) : undefined,
  });
  if (r.status === 403) { // le bot a redémarré : nouveau jeton, on recharge (au plus une fois toutes les 15 s)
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
function toast(texte) {
  const d = document.createElement('div');
  d.textContent = texte;
  $('#tb-toasts').append(d);
  setTimeout(() => d.remove(), 5000);
}

// =============================================================== bascule des vues
let villeChargee = false;
function appliquerVue() {
  const v = location.hash === '#ville' ? 'ville' : 'tableau';
  document.body.dataset.vue = v;
  document.title = v === 'ville' ? 'Orchestrateur · Ville 3D' : 'Orchestrateur · Tableau de bord';
  if (v === 'ville' && !villeChargee) {
    villeChargee = true;
    import('/fichiers/ville.js')
      .then(() => Promise.all([import('/fichiers/projet.js'), import('/fichiers/propositions.js')]))
      .catch((e) => { console.error(e); const c = $('#chargement'); if (c) c.textContent = 'La ville 3D n\'a pas pu se charger (connexion à cdn.jsdelivr.net ?).'; });
  }
  if (v === 'ville') dispatchEvent(new Event('resize'));
  else redessiner();
}
addEventListener('hashchange', appliquerVue);

// =============================================================== état local
const S = { etat: null, ctrl: null, plac: null, debat: null, debatId: null, bougies: {}, prix: {}, compte: null, compteLe: 0, fil: [], erreurs: [] };
const AGENTS = {
  chef: "Chef d'orchestre", flux: 'Vigie Binance', analyste: 'Analyste vidéo', haussier: 'Avocat haussier', baissier: 'Avocat baissier',
  juge: 'Juge', archiviste: 'Archiviste', evaluateur: 'Évaluateur', signaux: 'Facteur des signaux',
};
const ROLES = { filtre_video: 'Filtre vidéo', analyste_news: 'Analyste actus', haussier: 'Avocat haussier', baissier: 'Avocat baissier', juge: 'Juge', analyste: 'Analyste', archiviste: 'Archiviste', appel: "Juge d'appel", autopsie: 'Autopsie' };
const STATUTS = { ok: 'répond', sature: 'saturé', cle_refusee: 'clé refusée', erreur: 'erreur', modele_inconnu: 'modèle inconnu',
  reponse_illisible: 'réponse illisible', reponse_incomplete: 'réponse incomplète', sans_credit: 'sans crédit', sans_cle: 'pas de clé' };
const PEUR = { 'Extreme Fear': 'Peur extrême', Fear: 'Peur', Neutral: 'Neutre', Greed: 'Avidité', 'Extreme Greed': 'Avidité extrême' };
const MODES = { equilibre: 'équilibré', economie: 'économie', qualite: 'qualité', auto: 'auto' };
const clsDecision = (d) => ({ ACHAT: 'achat', SORTIR: 'sortir', VENTE: 'sortir' }[d] || 'attendre');
const court = (sym) => String(sym || '').replace(/USDT$/, '');

// =============================================================== graphiques SVG (sans bibliothèque)
function pasPropre(etendue, n) {
  const brut = etendue / Math.max(1, n), p = 10 ** Math.floor(Math.log10(brut)), f = brut / p;
  return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p;
}
function graduations(min, max, n = 4) {
  const pas = pasPropre(max - min || Math.abs(max) || 1, n), res = [];
  for (let v = Math.ceil(min / pas) * pas; v <= max + pas * 1e-9; v += pas) res.push(+v.toFixed(10));
  return res;
}
const fmtAxe = (v) => nb(v, Math.abs(v) < 10 ? 2 : 0); // un seul style par axe : en entier sous le million

// Courbe(s) sur un seul axe, viseur + bulle au survol, étiquettes au bout des lignes.
function courbes(boite, series, { format = (v) => nb(v), hauteur, unite = '' } = {}) {
  boite.innerHTML = '';
  const L = boite.clientWidth, H = hauteur || boite.clientHeight;
  if (!L || !H) return;
  const pts = series.flatMap((s) => s.points);
  if (!pts.length) { boite.innerHTML = '<div class="vide"><b>Pas encore de données</b>La courbe apparaîtra après les premiers placements.</div>'; return; }
  const g = { g: 56, d: 112, h: 12, b: 26 };
  let tmin = Math.min(...pts.map((p) => p.t)), tmax = Math.max(...pts.map((p) => p.t));
  let vmin = Math.min(...pts.map((p) => p.v)), vmax = Math.max(...pts.map((p) => p.v));
  const marge = (vmax - vmin) * 0.08 || Math.abs(vmax) * 0.02 || 1;
  vmin -= marge; vmax += marge;
  const X = (t) => g.g + (t - tmin) / ((tmax - tmin) || 1) * (L - g.g - g.d);
  const Y = (v) => g.h + (1 - (v - vmin) / (vmax - vmin)) * (H - g.h - g.b);
  const ns = 'http://www.w3.org/2000/svg';
  let svg = `<svg xmlns="${ns}" viewBox="0 0 ${L} ${H}" role="img" aria-label="${esc(series.map((s) => s.nom).join(' et '))}">`;
  svg += '<defs>' + series.map((s, i) => `<linearGradient id="lav${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${s.couleur}" stop-opacity=".10"/><stop offset=".7" stop-color="${s.couleur}" stop-opacity="0"/></linearGradient>`).join('') + '</defs>';
  svg += '<g class="grille">';
  const ticks = graduations(vmin, vmax, 4);
  for (const v of ticks) svg += `<line x1="${g.g}" x2="${L - g.d + 8}" y1="${Y(v)}" y2="${Y(v)}"/>`;
  svg += '</g><g class="axe">';
  for (const v of ticks) svg += `<text x="${g.g - 10}" y="${Y(v) + 4}" text-anchor="end">${esc(fmtAxe(v))}</text>`;
  const nT = Math.max(2, Math.min(7, Math.floor((L - g.g - g.d) / 110)));
  for (let i = 0; i <= nT; i++) {
    const t = tmin + (tmax - tmin) * i / nT;
    svg += `<text x="${X(t)}" y="${H - 6}" text-anchor="${i === 0 ? 'start' : i === nT ? 'end' : 'middle'}">${esc((tmax - tmin) > 2 * 86400e3 ? jour(t) : hm(t))}</text>`;
  }
  svg += '</g>';
  const fins = [];
  series.forEach((s, i) => {
    if (!s.points.length) return;
    const d = s.points.map((p, k) => `${k ? 'L' : 'M'}${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join('');
    if (s.aire) svg += `<path d="${d}L${X(s.points.at(-1).t)},${H - g.b}L${X(s.points[0].t)},${H - g.b}Z" fill="url(#lav${i})"/>`;
    svg += `<path class="serie" d="${d}" stroke="${s.couleur}"${s.tirets ? ' stroke-dasharray="1 0"' : ''}/>`;
    const fin = s.points.at(-1);
    fins.push({ y: Y(fin.v), x: X(fin.t), s, fin });
  });
  // étiquettes de fin, écartées si elles se chevauchent
  fins.sort((a, b) => a.y - b.y);
  for (let i = 1; i < fins.length; i++) if (fins[i].y - fins[i - 1].y < 30) fins[i].ly = fins[i - 1].ly + 30;
  for (const f of fins) {
    const ly = f.ly ?? f.y;
    if (f.ly == null) f.ly = f.y;
    svg += `<circle cx="${f.x}" cy="${f.y}" r="4.5" fill="${f.s.couleur}" stroke="var(--surface)" stroke-width="2"/>`;
    svg += `<text class="etiq-fin" x="${f.x + 12}" y="${ly - 2}">${esc(format(f.fin.v))}${esc(unite)}</text>`;
    svg += `<text class="etiq-fin doux" x="${f.x + 12}" y="${ly + 12}">${esc(f.s.court || f.s.nom)}</text>`;
  }
  svg += `<g class="viseur" style="display:none"><line y1="${g.h}" y2="${H - g.b}"/>${series.map((s) => `<circle r="4.5" fill="${s.couleur}" stroke="var(--surface)" stroke-width="2"/>`).join('')}</g>`;
  svg += `<rect x="${g.g}" y="0" width="${Math.max(0, L - g.g - g.d)}" height="${H}" fill="transparent" class="zone"/></svg>`;
  boite.insertAdjacentHTML('beforeend', svg + '<div class="bulle-g"></div>');
  const visu = boite.querySelector('.viseur'), bulle = boite.querySelector('.bulle-g'), zone = boite.querySelector('.zone');
  const proche = (pts, t) => pts.reduce((a, b) => Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a, pts[0]);
  zone.addEventListener('pointermove', (ev) => {
    const r = boite.getBoundingClientRect(), x = ev.clientX - r.left;
    const t = tmin + (x - g.g) / ((L - g.g - g.d) || 1) * (tmax - tmin);
    visu.style.display = '';
    const ligne = visu.querySelector('line');
    let lignes = '', tt = null;
    series.forEach((s, i) => {
      const c = visu.querySelectorAll('circle')[i];
      if (!s.points.length) { c.style.display = 'none'; return; }
      const p = proche(s.points, t);
      tt = tt ?? p.t;
      c.setAttribute('cx', X(p.t)); c.setAttribute('cy', Y(p.v));
      lignes += `<div class="l"><i style="background:${s.couleur}"></i>${esc(s.nom)}<b>${esc(format(p.v))}${esc(unite)}</b></div>`;
    });
    ligne.setAttribute('x1', X(tt)); ligne.setAttribute('x2', X(tt));
    bulle.innerHTML = `<div class="t">${esc(jourHeure(tt))}</div>${lignes}`;
    bulle.style.left = `${Math.min(Math.max(X(tt), 90), L - 90)}px`;
    bulle.style.top = `${g.h + 8}px`;
    bulle.style.transform = 'translate(-50%, 0)';
    bulle.classList.add('vue');
  });
  zone.addEventListener('pointerleave', () => { visu.style.display = 'none'; bulle.classList.remove('vue'); });
}

// Petite courbe (une seule série) pour une crypto, avec survol.
function spark(boite, points, couleur = 'var(--s1)') {
  boite.innerHTML = '';
  const L = boite.clientWidth, H = boite.clientHeight;
  if (!L || !H || points.length < 2) return;
  const vs = points.map((p) => p.v), mn = Math.min(...vs), mx = Math.max(...vs);
  const X = (i) => 1 + i / (points.length - 1) * (L - 8);
  const Y = (v) => 4 + (1 - (v - mn) / ((mx - mn) || 1)) * (H - 8);
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(p.v).toFixed(1)}`).join('');
  const id = 'sp' + Math.random().toString(36).slice(2, 8);
  boite.innerHTML = `<svg viewBox="0 0 ${L} ${H}" aria-hidden="true"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#338ced" stop-opacity=".18"/><stop offset="1" stop-color="#338ced" stop-opacity="0"/></linearGradient></defs>
    <path d="${d}L${X(points.length - 1)},${H}L${X(0)},${H}Z" fill="url(#${id})"/>
    <path class="serie" d="${d}" stroke="${couleur}" stroke-width="1.6"/>
    <circle cx="${X(points.length - 1)}" cy="${Y(points.at(-1).v)}" r="4" fill="#338ced" stroke="var(--surface-2)" stroke-width="2"/>
    <g class="viseur" style="display:none"><line y1="0" y2="${H}"/><circle r="4" fill="#338ced" stroke="var(--surface-2)" stroke-width="2"/></g>
    <rect width="${L}" height="${H}" fill="transparent" class="zone"/></svg><div class="bulle-g"></div>`;
  boite.style.position = 'relative';
  const visu = boite.querySelector('.viseur'), bulle = boite.querySelector('.bulle-g');
  boite.querySelector('.zone').addEventListener('pointermove', (ev) => {
    const r = boite.getBoundingClientRect(), i = Math.max(0, Math.min(points.length - 1, Math.round((ev.clientX - r.left - 1) / (L - 8) * (points.length - 1))));
    const p = points[i];
    visu.style.display = '';
    visu.querySelector('line').setAttribute('x1', X(i)); visu.querySelector('line').setAttribute('x2', X(i));
    visu.querySelector('circle').setAttribute('cx', X(i)); visu.querySelector('circle').setAttribute('cy', Y(p.v));
    bulle.innerHTML = `<div class="t">${esc(jourHeure(p.t))}</div><div class="l">Clôture<b>${esc(nb(p.v, p.v < 10 ? 4 : 2))} $</b></div>`;
    bulle.style.left = `${Math.min(Math.max(X(i), 80), L - 80)}px`;
    bulle.style.top = '0px';
    bulle.classList.add('vue');
  });
  boite.querySelector('.zone').addEventListener('pointerleave', () => { visu.style.display = 'none'; bulle.classList.remove('vue'); });
}

// =============================================================== rendu des blocs
function rendreEntete() {
  const c = S.ctrl, e = S.etat;
  const bot = c?.bot || {};
  const pb = $('#pill-bot');
  pb.className = 'pill ' + (bot.pause ? 'att' : 'ok');
  pb.querySelector('span').textContent = bot.pause ? 'En pause' : 'En marche';
  const mo = c?.ordres?.mode || '—';
  $('#pill-mode').textContent = mo === 'testnet' ? 'Testnet' : mo === 'reel' ? 'Réel' : mo;
  $('#pill-mode').title = `Ordres : ${mo}${c?.ordres?.cle_presente ? ' · clé Testnet présente' : ''} · réglage des IA : ${MODES[bot.mode] || bot.mode || '—'}`;
  const pf = $('#pill-flux');
  const conn = bot.flux_connecte ?? e?.marche?.connecte;
  pf.className = 'pill ' + (conn ? 'ok' : 'ko');
  pf.querySelector('span').textContent = conn ? 'Prix en direct' : 'Prix coupé';
  $('#b-pause').textContent = bot.pause ? 'Reprendre' : 'Pause';
  const av = c?.ordres?.a_valider || [];
  const b = $('#alerte-ordres');
  b.classList.toggle('cache', !av.length);
  if (av.length) b.innerHTML = `<span><b>${av.length} ordre${av.length > 1 ? 's' : ''} Testnet à valider</b> — rien ne part sans ton clic.</span><a href="/controle">Ouvrir le contrôle →</a>`;
}

function rendreTuiles() {
  const c = S.ctrl, e = S.etat, bot = c?.bot || {};
  // état
  const occupe = bot.occupe;
  $('#k-etat').textContent = bot.pause ? 'En pause' : occupe ? 'Au travail' : 'En veille';
  const chef = e?.agents?.chef;
  $('#k-etat-sous').textContent = bot.pause ? 'Débats automatiques suspendus' : occupe
    ? `${occupe}${chef?.depuis ? ' · depuis ' + duree(Date.now() / 1000 - chef.depuis) : ''}` : `Réglage des IA : ${MODES[bot.mode] || bot.mode || '—'}`;
  // prochain débat
  const cyc = (e?.orchestrateur?.cycle_minutes || 15) * 60;
  if (S.compte != null) {
    const reste = Math.max(0, S.compte - (Date.now() - S.compteLe) / 1000);
    const enDebat = /débat/i.test(occupe || '');
    $('#k-prochain').textContent = bot.pause ? 'Suspendu' : enDebat ? 'En cours' : reste > 0 ? `${Math.floor(reste / 60)}:${String(Math.floor(reste % 60)).padStart(2, '0')}` : occupe ? 'Dès que libre' : 'Imminent';
    $('#k-prochain-barre').style.width = `${bot.pause ? 0 : enDebat || reste <= 0 ? 100 : Math.min(100, (1 - reste / cyc) * 100)}%`;
    $('#k-prochain-sous').textContent = enDebat ? 'Un débat est en cours en ce moment' : occupe && reste <= 0 ? `Après la tâche en cours · un débat / ${cyc / 60} min`
      : `Un débat toutes les ${cyc / 60} min${reste > 0 ? ' · vers ' + hm(Date.now() + reste * 1000) : ''}`;
  } else { $('#k-prochain').textContent = '—'; }
  // dernier débat
  const d = c?.derniers_debats?.[0];
  if (d) {
    $('#k-dernier').innerHTML = `${esc(court(d.symbole))} <small class="chip ${clsDecision(d.decision)}">${esc(d.decision || '—')}</small> <small class="num">${esc(pct(d.confiance))}</small>`;
    $('#k-dernier-sous').textContent = `${hm(iso(d.le))} · ${ilya(iso(d.le))} · ${duree(d.duree_s)}`;
  }
  // capital
  const p = S.plac;
  if (p) {
    const cap = p.courbe?.at(-1)?.v ?? p.capital_depart;
    $('#k-capital').innerHTML = `${esc(nb(cap))}<small>USDT</small>`;
    const st = p.stats || {};
    $('#k-capital-sous').innerHTML = `<span class="${classeSens(st.gain_pct)}">${esc(signe(st.gain_pct))}</span> depuis le ${esc(jour(iso(p.debut)))} · acheter et garder <span class="${classeSens(st.acheter_garder_pct)}">${esc(signe(st.acheter_garder_pct))}</span>`;
  }
  // peur
  const pa = c?.peur_avidite;
  if (pa) {
    $('#k-peur').innerHTML = `${esc(pa.valeur)}<small>/ 100</small>`;
    $('#k-peur-curseur').style.left = `calc(${Math.max(0, Math.min(100, pa.valeur))}% - 1.5px)`;
    $('#k-peur-sous').textContent = `${PEUR[pa.classe] || pa.classe} · ${pa.jour ? new Date(pa.jour).toLocaleDateString('fr-FR', { day: '2-digit', month: 'short' }) : ''}`;
  }
}

function rendreMarches() {
  const syms = S.ctrl?.cryptos || S.plac?.symboles || [];
  const box = $('#marches');
  const dernier = S.ctrl?.derniers_debats?.[0]?.symbole;
  if (!box.children.length || box.dataset.syms !== syms.join()) {
    box.dataset.syms = syms.join();
    box.innerHTML = syms.map((s) => `<div class="marche-c" data-s="${esc(s)}"><div class="haut"><span class="sym">${esc(court(s))}</span><span class="paire">/ USDT</span><span class="tag"></span></div>
      <div class="prix num">—</div><div class="var">&nbsp;</div><div class="spark"></div></div>`).join('');
  }
  for (const el of box.children) {
    const s = el.dataset.s, b = S.bougies[s] || [];
    el.classList.toggle('actif', s === dernier);
    el.querySelector('.tag').textContent = s === dernier ? 'dernier débat' : '';
    const prix = S.prix[s] ?? b.at(-1)?.c;
    const elp = el.querySelector('.prix');
    const avant = +elp.dataset.v || null;
    elp.textContent = prix == null ? '—' : `${nb(prix, prix < 10 ? 4 : 2)} $`;
    if (avant && prix && prix !== avant && !CALME) {
      elp.classList.remove('monte', 'baisse'); void elp.offsetWidth;
      elp.classList.add(prix > avant ? 'monte' : 'baisse');
      clearTimeout(elp._t); elp._t = setTimeout(() => elp.classList.remove('monte', 'baisse'), 900);
    }
    elp.dataset.v = prix ?? '';
    if (b.length) {
      const v = (prix ?? b.at(-1).c) / b[0].o - 1;
      el.querySelector('.var').innerHTML = `<span class="${classeSens(v)}">${v >= 0 ? '▲' : '▼'} ${esc(signe(v * 100))}</span> <span class="neutre-txt">sur 24 h</span>`;
      const pts = b.map((x) => ({ t: x.t, v: x.c }));
      if (S.prix[s]) pts[pts.length - 1] = { t: Date.now(), v: S.prix[s] };
      spark(el.querySelector('.spark'), pts);
    }
  }
}

function rendreCapital() {
  const p = S.plac;
  if (!p) return;
  const bot = (p.courbe || []).map((x) => ({ t: x.t, v: x.v }));
  const ref = (p.reference || []).map((x) => ({ t: x.t, v: x.v }));
  courbes($('#g-capital'), [
    { nom: 'Bot (argent fictif)', court: 'Bot', couleur: '#338ced', points: bot, aire: true },
    { nom: 'Acheter et garder', court: 'Acheter et garder', couleur: '#e76624', points: ref },
  ], { format: (v) => nb(v, 0), unite: ' $' });
  const st = p.stats || {};
  const cell = (l, v, cls = '') => `<div><span>${esc(l)}</span><b class="${cls}">${v}</b></div>`;
  $('#capital-stats').innerHTML = [
    cell('Placements', `${esc(st.placements ?? 0)} <small class="neutre-txt">dont ${esc(st.en_cours ?? 0)} en cours</small>`),
    cell('Réussite', st.reussite_pct == null ? '—' : esc(`${nb(st.reussite_pct, 0)} %`)),
    cell('Gain', esc(`${signe(st.gain_usdt, 2, ' $')}`), classeSens(st.gain_usdt)),
    cell('Baisse max', esc(`${nb(st.baisse_max_pct, 2)} %`)),
    cell('Débats', `${esc(st.debats ?? '—')} <small class="neutre-txt">· ${esc(st.achats_proposes ?? 0)} achat(s)</small>`),
    cell('Acheter et garder', esc(signe(st.acheter_garder_pct)), classeSens(st.acheter_garder_pct)),
  ].join('');
  const lignes = ref.map((r) => { const b = bot.reduce((a, x) => x.t <= r.t ? x : a, bot[0]); return `<tr><td>${esc(jour(r.t))}</td><td class="d">${esc(nb(b?.v))}</td><td class="d">${esc(nb(r.v))}</td></tr>`; });
  $('#capital-table').innerHTML = `<table><thead><tr><th>Jour</th><th class="d">Bot ($)</th><th class="d">Acheter et garder ($)</th></tr></thead><tbody>${lignes.join('')}</tbody></table>`;
}

// Taux de base : lu dans le texte du débat (les avocats et le juge le citent), jamais inventé.
function tauxDeBase(debat) {
  const textes = [];
  const v = debat?.verdict || {};
  (v.raisons || []).forEach((r) => textes.push(String(r)));
  for (const cote of ['baissier', 'haussier']) {
    const o = debat?.echanges?.[cote]?.ouverture || {};
    (o.arguments || []).forEach((a) => textes.push(`${a.point || ''} ${a.preuve || ''}`));
    (o.points_faibles || []).forEach((t) => textes.push(String(t)));
  }
  for (const t of textes) {
    if (!/taux de base|cas identiques|cas similaires/i.test(t)) continue;
    const cas = t.match(/(\d[\d\s ]*)\s*cas/i);
    const g = t.match(/(\d+(?:[.,]\d+)?)\s*%\s*(?:de\s+)?(?:gagnants|réussite|succès)/i);
    const r = t.match(/R\s*moyen\s*(?:de\s*|=\s*|:\s*)?([-−+]?\s?\d+(?:[.,]\d+)?)/i);
    if (g || r) return { cas: cas ? cas[1].replace(/\s/g, '') : null, gagnants: g ? g[1].replace(',', '.') : null, r: r ? r[1].replace(/\s|−/g, (c) => c === '−' ? '-' : '').replace(',', '.') : null };
  }
  return null;
}

function rendreVerdict() {
  const v0 = S.etat?.verdicts?.[0];
  if (!v0) return;
  const d = S.debat && S.debat.id === v0.id ? S.debat : null;
  const v = d?.verdict || {};
  const sym = d?.symbole || S.ctrl?.derniers_debats?.find((x) => x.id === v0.id)?.symbole;
  $('#verdict-meta').textContent = `n° ${v0.id} · ${hm(iso(v0.le))} · ${ilya(iso(v0.le))}`;
  const seuil = S.etat?.reglages?.confiance_min ?? 0.6;
  const ligne = (nom, fin, debut, aide) => {
    if (fin == null) return `<div class="l"><span>${esc(nom)}</span><div class="barre"></div><b class="neutre-txt">—</b></div>`;
    return `<div class="l" title="${esc(aide || '')}"><span>${esc(nom)}</span><div class="barre"><i style="width:${Math.round(fin * 100)}%"></i>${debut != null && Math.abs(debut - fin) > 0.005 ? `<span class="avant" style="left:calc(${Math.round(debut * 100)}% - 1px)" title="avant la réplique : ${pct(debut)}"></span>` : ''}<span class="seuil" style="left:${seuil * 100}%"></span></div><b>${esc(pct(fin))}</b></div>`;
  };
  const h = d?.echanges?.haussier, b = d?.echanges?.baissier;
  const tb = d ? tauxDeBase(d) : null;
  const juge = (v._modele || '').split('/').slice(1).join('/') || '';
  $('#verdict').innerHTML = `
    <div class="verdict-haut">
      <div class="decision ${clsDecision(v0.decision)}">${esc(v0.decision || '—')}</div>
      <div class="qui"><b>${esc(court(sym) || '—')} / USDT</b><br>confiance du juge ${esc(pct(v0.confiance))}${v.horizon_heures ? ` · horizon ${esc(nb(v.horizon_heures, 0))} h` : ''}<br><span class="neutre-txt">${esc(juge ? 'juge : ' + juge : '')}</span></div>
    </div>
    <div class="conf">
      ${ligne('Avocat haussier', h?.replique?.confiance_mise_a_jour ?? h?.ouverture?.confiance, h?.ouverture?.confiance, 'confiance dans l\'achat, après sa réplique (trait = avant)')}
      ${ligne('Avocat baissier', b?.replique?.confiance_mise_a_jour ?? b?.ouverture?.confiance, b?.ouverture?.confiance, 'confiance dans son refus, après sa réplique (trait = avant)')}
      ${ligne('Juge seul', v._avis_seul?.confiance, null, `avis du juge AVANT d'écouter le débat : ${v._avis_seul?.decision || '—'}`)}
      ${ligne('Juge (verdict)', v0.confiance, null, 'confiance du verdict final')}
    </div>
    <div class="note-conf">Trait pointillé : seuil d'achat ${esc(pct(seuil))} · petit trait : avant la réplique${v._avis_seul ? ` · juge seul : ${esc(v._avis_seul.decision)}` : ''}</div>
    <div class="base">
      <div class="titre-base">Taux de base · situations passées pareilles</div>
      <div><span>Cas</span><b>${esc(tb?.cas ?? '—')}</b></div>
      <div><span>Gagnants</span><b>${tb?.gagnants != null ? esc(nb(+tb.gagnants, 0) + ' %') : '—'}</b></div>
      <div><span>R moyen</span><b class="${tb?.r != null ? classeSens(+tb.r) : ''}">${tb?.r != null ? esc(signe(+tb.r, 2, '')) : '—'}</b></div>
    </div>
    <ul class="raisons">${(v0.raisons || []).slice(0, 3).map((r) => `<li>${esc(r)}</li>`).join('')}</ul>`;
}

function rendreOrdres() {
  const o = S.ctrl?.ordres;
  if (!o) return;
  $('#ordres-meta').textContent = `${o.mode}${o.cle_presente ? ' · clé présente' : ' · pas de clé'}`;
  const r = o.recents || [];
  if (!r.length) { $('#ordres').innerHTML = '<div class="vide"><b>Aucun ordre Testnet pour l\'instant</b>Le juge n\'a pas encore validé d\'achat au-dessus du seuil.</div>'; return; }
  $('#ordres').innerHTML = `<table><thead><tr><th>Heure</th><th>Crypto</th><th>Sens</th><th class="d">Prix</th><th class="d">Quantité</th><th>Statut</th></tr></thead><tbody>${
    r.slice(0, 7).map((x) => `<tr title="${esc(x.note || '')}"><td>${esc(jourHeure(iso(x.cree_le)))}</td><td>${esc(court(x.symbole))}</td><td><span class="chip ${/BUY|ACHAT/i.test(x.sens) ? 'achat' : 'sortir'}">${esc(x.sens)}</span></td><td class="d">${esc(nb(x.prix))}</td><td class="d">${esc(nb(x.quantite, 5))}</td><td>${esc(x.statut)}</td></tr>`).join('')}</tbody></table>`;
}

function rendreIA() {
  const e = S.etat;
  if (!e) return;
  const stats = e.stats_modeles || [], pauses = e.pauses || {};
  const appels = stats.reduce((s, m) => s + (m.appels || 0), 0), ok = stats.reduce((s, m) => s + (m.reussis || 0), 0);
  // 19/12/2026 : compteur honnête (sante_ia.py) : modèles DES LISTES qui ont répondu ces 3 dernières heures
  const sante = e.sante_ia || {};
  const actifs = sante.modeles_qui_repondent ?? stats.filter((m) => m.dernier_statut === 'ok').length;
  const totalModeles = sante.modeles_dans_les_listes ?? stats.length;
  $('#ia-meta').textContent = '7 derniers jours';
  const enPause = Object.entries(pauses);
  const lignesPause = enPause.sort((a, b) => a[1].reste_s - b[1].reste_s).slice(0, 4).map(([m, p]) => {
    const fin = (S.etatLe || Date.now()) + p.reste_s * 1000;
    return `<div class="ia-l"><span class="nom">${esc(m)}<small>${esc(STATUTS[p.statut] || p.statut)}</small></span><span class="chip pause" data-fin="${fin}">reprend dans ${esc(duree(p.reste_s))}</span></div>`;
  });
  const top = [...stats].sort((a, b) => b.appels - a.appels).filter((m) => !pauses[m.modele]).slice(0, Math.max(2, 6 - lignesPause.length)).map((m) =>
    `<div class="ia-l"><span class="nom">${esc(m.modele.split('/').slice(1).join('/') || m.modele)}<small>${esc(m.fournisseur)} · ${esc(m.appels)} appels · ${esc(nb(m.duree_moyenne_s, 1))} s</small></span><span><span class="mini-barre"><i style="width:${m.taux_reussite_pct ?? 0}%"></i></span><b class="num">${esc(m.taux_reussite_pct ?? '—')} %</b></span></div>`);
  const four = Object.entries(e.fournisseurs_cles || {}).map(([f, c]) => {
    const bon = c.actif !== false && (!c.test || c.test === 'active');
    return `<span class="chip ${bon ? 'ok' : 'ko'}" title="${esc(c.erreur || '')}">${esc(c.nom || f)}</span>`;
  });
  $('#ia').innerHTML = `
    <div class="ia-resume">
      <div><span>Réussite des appels</span><b>${appels ? esc(nb(100 * ok / appels, 0)) + ' %' : '—'}</b></div>
      <div><span>Modèles qui répondent (3 h)</span><b>${esc(actifs)} <small class="neutre-txt">/ ${esc(totalModeles)}</small></b></div>
      <div><span>Fournisseurs fiables (3 h)</span><b>${esc((sante.fiables || []).length)} <small class="neutre-txt">/ ${esc((sante.fournisseurs || []).filter((f) => f.dans_les_listes && f.fournisseur !== 'local').length)}</small></b></div>
      <div><span>En pause</span><b class="${enPause.length ? '' : 'neutre-txt'}">${esc(enPause.length)}</b></div>
    </div>
    ${sante.alerte ? `<div style="margin:6px 0;padding:6px 10px;border-left:3px solid #e5484d;background:rgba(229,72,77,.08);font-size:12px">⚠ ${esc(sante.alerte)}</div>` : ''}
    <div class="ia-liste">${lignesPause.join('')}${top.join('')}</div>
    <div class="fournisseurs">${four.join('')}</div>`;
}

const SEV = { cle_refusee: 'critique', erreur: 'critique', sans_credit: 'critique', modele_inconnu: 'serieux', sature: 'serieux', reponse_illisible: 'attention', reponse_incomplete: 'attention' };
function versErreur(e) {
  // 18/12/2026 : une IA gratuite saturée, lente ou illisible n'est PAS une erreur du bot (il passe à la suivante :
  // c'est visible dans « Santé des IA »). Seule une clé refusée demande une action.
  if (e.type === 'appel_fin' && !e.ok && e.statut === 'cle_refusee')
    return { t: e.t, sev: SEV[e.statut] || 'attention', html: `<b>${esc(e.modele)}</b> · ${esc(STATUTS[e.statut] || e.statut)}${e.erreur ? ' — ' + esc(e.erreur) : ''}` };
  if (e.type === 'log' && (e.niveau === 'error' || e.niveau === 'warning'))
    return { t: e.t, sev: e.niveau === 'error' ? 'critique' : 'attention', html: esc(e.message) };
  if ((e.type === 'debat' || e.type === 'analyse') && e.phase === 'erreur')
    return { t: e.t, sev: 'critique', html: `<b>${e.type === 'debat' ? 'Débat interrompu' : 'Analyse impossible'}</b> — ${esc(e.erreur)}` };
  return null;
}
function rendreErreurs() {
  const l = S.erreurs.slice(-7).reverse();
  const heure = S.erreurs.filter((x) => Date.now() / 1000 - x.t < 3600).length;
  $('#erreurs-meta').textContent = `${heure} sur la dernière heure`;
  $('#erreurs').innerHTML = l.length ? l.map((x) => `<li><time>${esc(hm(x.t * 1000))}</time><span class="txt"><i class="sev ${x.sev}"></i>${x.html}</span></li>`).join('')
    : '<li class="vide" style="display:block"><b>Aucune erreur récente</b>Tout fonctionne normalement.</li>';
}

function rendreDebats() {
  const l = S.ctrl?.derniers_debats || [];
  const moy = S.ctrl?.temps?.['débat']?.moyenne_s;
  $('#debats-meta').textContent = moy ? `durée moyenne ${duree(moy)}` : '';
  if (!l.length) { $('#debats').innerHTML = '<div class="vide"><b>Pas encore de débat</b></div>'; return; }
  $('#debats').innerHTML = `<table><thead><tr><th>Heure</th><th>Crypto</th><th>Décision</th><th>Confiance du juge</th><th class="d">Durée</th></tr></thead><tbody>${
    l.map((d) => `<tr><td>${esc(jourHeure(iso(d.le)))}</td><td><b>${esc(court(d.symbole))}</b></td><td><span class="chip ${clsDecision(d.decision)}">${esc(d.decision || '—')}</span></td>
      <td><span class="mini-barre"><i style="width:${Math.round((d.confiance || 0) * 100)}%"></i></span><span class="num">${esc(pct(d.confiance))}</span></td><td class="d">${esc(duree(d.duree_s))}</td></tr>`).join('')}</tbody></table>`;
}

function rendreAgents() {
  const a = S.etat?.agents || {};
  $('#agents').innerHTML = Object.entries(AGENTS).map(([id, nom]) => {
    const x = a[id] || {};
    const travail = x.etat === 'travaille';
    return `<div class="agent ${travail ? 'travaille' : ''}"><div class="n"><i></i>${esc(nom)}</div><div class="e">${esc(travail ? (x.texte || 'travaille') : 'au repos')}</div></div>`;
  }).join('');
}

function versFil(e) {
  const r = ROLES[e.role] || e.role;
  switch (e.type) {
    case 'debat':
      if (e.phase === 'debut') return { sev: 'info', html: `<b>Débat ouvert</b> · mode ${esc(MODES[e.mode] || e.mode)} · prix ${esc(nb(e.prix))} $` };
      if (e.phase === 'ouvertures') return { sev: 'info', html: '<b>Plaidoiries</b> des deux avocats reçues' };
      if (e.phase === 'repliques') return { sev: 'info', html: '<b>Répliques</b> échangées, le juge délibère' };
      if (e.phase === 'appel') return { sev: 'attention', html: '<b>Achat proposé</b> : le juge d\'appel réexamine' };
      if (e.phase === 'fin') return { sev: 'bon', html: `<b>Débat terminé</b> · ${esc(e.decision)} · ${esc(duree(e.duree))}` };
      return null;
    case 'verdict': return { sev: e.decision === 'ACHAT' ? 'bon' : 'info', html: `<b>Verdict : ${esc(e.decision)}</b> · confiance ${esc(pct(e.confiance))}` };
    case 'appel_fin': return e.ok ? { sev: 'bon', html: `<b>${esc(r)}</b> ← ${esc(String(e.modele).split('/').slice(1).join('/'))} · ${esc(nb(e.duree, 1))} s` } : null;
    case 'analyse': return e.phase === 'fin' ? { sev: 'info', html: `<b>Vidéo analysée</b> · ${esc(e.titre)} → ${esc(e.biais)}` } : null;
    case 'signal': return { sev: 'bon', html: `<b>Signal ${esc(e.decision)}</b>${e.entree ? ` · entrée ${esc(nb(e.entree))}` : ''}` };
    case 'alerte': return { sev: 'attention', html: `<b>${esc(e.texte)}</b> · débat anticipé` };
    case 'memoire': return e.action === 'souvenir' ? { sev: 'info', html: `Souvenir rangé · ${esc(e.total)} au total` } : null;
    default: return null;
  }
}
function rendreFil() {
  $('#fil').innerHTML = S.fil.slice(-9).reverse().map((x) => `<li><time>${esc(hm(x.t * 1000))}</time><span class="txt"><i class="sev ${x.sev}"></i>${x.html}</span></li>`).join('')
    || '<li class="vide" style="display:block">En attente d\'activité…</li>';
}

function redessiner() {
  if (document.body.dataset.vue !== 'tableau') return;
  rendreEntete(); rendreTuiles(); rendreMarches(); rendreCapital(); rendreVerdict();
  rendreOrdres(); rendreIA(); rendreErreurs(); rendreDebats(); rendreAgents(); rendreFil();
  $('#maj').textContent = `mis à jour à ${hms(Date.now())}`;
}

// =============================================================== chargement
async function chargerCtrl() {
  try {
    S.ctrl = await api('/api/controle');
    if (S.ctrl.bot?.prochain_debat_s != null) { S.compte = S.ctrl.bot.prochain_debat_s; S.compteLe = Date.now(); }
    if (S.ctrl.bot?.prix && S.etat?.symbole) S.prix[S.etat.symbole] = S.ctrl.bot.prix;
    rendreEntete(); rendreTuiles(); rendreOrdres(); rendreDebats(); rendreMarches();
  } catch (e) { horsLigne(e); }
}
async function chargerEtat() {
  try {
    S.etat = await api('/api/etat'); S.etatLe = Date.now();
    if (!S.filPret) {
      S.filPret = true;
      for (const ev of S.etat.evenements || []) { const f = versFil(ev); if (f) S.fil.push({ t: ev.t, ...f }); const x = versErreur(ev); if (x) S.erreurs.push(x); }
    }
    const v0 = S.etat.verdicts?.[0];
    if (v0 && v0.id !== S.debatId) {
      S.debatId = v0.id;
      try { S.debat = await api(`/api/debat?id=${encodeURIComponent(v0.id)}`); } catch (e) { S.debat = null; }
    }
    redessiner();
  } catch (e) { horsLigne(e); }
}
async function chargerPlacements() {
  try { S.plac = await api('/api/placements'); rendreTuiles(); rendreCapital(); } catch (e) { horsLigne(e); }
}
async function chargerMarches() {
  const syms = S.ctrl?.cryptos || S.plac?.symboles || [];
  await Promise.all(syms.map(async (s) => {
    try { S.bougies[s] = await api(`/api/bougies?symbole=${encodeURIComponent(s)}&unite=15m&nombre=96`); if (s !== S.etat?.symbole) delete S.prix[s]; } catch (e) { /* Binance indisponible : on garde l'ancien */ }
  }));
  rendreMarches();
}
function horsLigne(e) {
  if (String(e.message).includes('jeton')) return;
  const pb = $('#pill-bot');
  pb.className = 'pill ko';
  pb.querySelector('span').textContent = 'Bot injoignable';
}

function brancherDirect() {
  const es = new EventSource('/api/direct?jeton=' + JETON);
  es.onmessage = (m) => {
    let e;
    try { e = JSON.parse(m.data); } catch (err) { return; }
    if (e.type === 'prix' && S.etat?.symbole) { S.prix[S.etat.symbole] = e.prix; if (document.body.dataset.vue === 'tableau') rendreMarches(); return; }
    if (e.type === 'agent' && S.etat?.agents) { S.etat.agents[e.agent] = { etat: e.etat, texte: e.texte, depuis: e.t }; if (document.body.dataset.vue === 'tableau') { rendreAgents(); rendreTuiles(); } }
    if (e.type === 'orchestrateur' && S.ctrl?.bot) { if ('pause' in e) S.ctrl.bot.pause = e.pause; if ('occupe' in e) S.ctrl.bot.occupe = e.occupe; rendreEntete(); rendreTuiles(); }
    const f = versFil(e);
    if (f) { S.fil.push({ t: e.t, ...f }); S.fil = S.fil.slice(-40); if (document.body.dataset.vue === 'tableau') rendreFil(); }
    const x = versErreur(e);
    if (x) { S.erreurs.push(x); S.erreurs = S.erreurs.slice(-60); if (document.body.dataset.vue === 'tableau') rendreErreurs(); }
    if ((e.type === 'debat' && (e.phase === 'fin' || e.phase === 'debut')) || e.type === 'verdict' || e.type === 'signal') { chargerCtrl(); chargerEtat(); chargerPlacements(); }
  };
  es.onerror = () => { if (es.readyState === EventSource.CLOSED) { es.close(); setTimeout(brancherDirect, 5000); } };
}

// =============================================================== commandes (liste fermée du serveur)
async function commande(corps, bouton) {
  bouton.disabled = true;
  try { const r = await api('/api/action', corps); toast(r.message || 'Fait'); await chargerCtrl(); } catch (e) { toast('Refusé : ' + e.message); } finally { bouton.disabled = false; }
}
$('#b-debat').onclick = (ev) => commande({ action: 'cycle' }, ev.currentTarget);
$('#b-pause').onclick = (ev) => commande({ action: S.ctrl?.bot?.pause ? 'reprendre' : 'pause' }, ev.currentTarget);
$('#b-relancer').onclick = (ev) => { if (confirm('Tout relancer ? Le bot, OmniRoute et l\u2019IA locale vont être coupés puis relancés (1 à 2 min).')) commande({ action: 'tout_relancer' }, ev.currentTarget); };
$('#b-arreter').onclick = (ev) => { if (confirm('Tout arrêter ? Le bot, OmniRoute et l\u2019IA locale seront coupés. Pour relancer : « Tout relancer » sur le bureau.')) commande({ action: 'tout_arreter' }, ev.currentTarget); };

// =============================================================== horloges
setInterval(() => {
  $('#horloge').textContent = hms(Date.now());
  if (document.body.dataset.vue !== 'tableau') return;
  rendreTuiles();
  for (const c of document.querySelectorAll('[data-fin]')) {
    const r = (+c.dataset.fin - Date.now()) / 1000;
    c.textContent = r > 0 ? `reprend dans ${duree(r)}` : 'reprise imminente';
  }
}, 1000);
let attente;
addEventListener('resize', () => { clearTimeout(attente); attente = setTimeout(() => { if (document.body.dataset.vue === 'tableau') { rendreCapital(); rendreMarches(); } }, 150); });

appliquerVue();
(async () => {
  await Promise.all([chargerCtrl(), chargerEtat(), chargerPlacements()]);
  chargerMarches();
  brancherDirect();
})();
setInterval(chargerCtrl, 10000);
setInterval(chargerEtat, 20000);
setInterval(chargerPlacements, 60000);
setInterval(chargerMarches, 60000);
