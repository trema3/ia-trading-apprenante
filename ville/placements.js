// Vue des placements (18/12/2026). Dessin à la main sur canvas, aucune bibliothèque externe ; textes via textContent.
const JETON = document.body.dataset.jeton;
const $ = (id) => document.getElementById(id);
const el = (tag, txt, cls) => { const e = document.createElement(tag); if (txt != null) e.textContent = txt; if (cls) e.className = cls; return e; };
const nb = (x, d = 2) => (x == null || isNaN(x)) ? '—' : Number(x).toLocaleString('fr-FR', { maximumFractionDigits: d });
const signe = (x, d = 2, u = '') => x == null ? '—' : (x > 0 ? '+' : '') + nb(x, d) + u;
const date = (t) => new Date(t).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const COUL = { bon: '#4ade9b', mauvais: '#ff5a6e', or: '#f5c542', doux: '#8f9aad', trait: '#243045', accent: '#62d6f2', orange: '#ff9f43' };
const PERIODES = { '1 jour': ['15m', 96], '7 jours': ['1h', 168], '30 jours': ['4h', 180], '1 an': ['1d', 365] };
let D = null, crypto = null, periode = '7 jours', zones = {};

async function api(chemin) {
  const r = await fetch(chemin, { headers: { 'X-Jeton': JETON } });
  if (r.status === 403) throw new Error('bot relancé : recharge la page (F5)');
  if (!r.ok) throw new Error((await r.json()).erreur || 'erreur');
  return r.json();
}

// ---------- outil de dessin commun ----------
function toile(id) {
  const c = $(id), r = window.devicePixelRatio || 1, l = c.clientWidth, h = +c.getAttribute('height');
  c.width = l * r; c.height = h * r; c.style.height = h + 'px';
  const x = c.getContext('2d'); x.scale(r, r); x.clearRect(0, 0, l, h);
  return { c, x, l, h, g: 64, d: 14, haut: 12, bas: 26 };
}
function echelles(t, tmin, tmax, vmin, vmax) {
  const marge = (vmax - vmin) * 0.06 || Math.abs(vmax) * 0.01 || 1;
  vmin -= marge; vmax += marge;
  return { X: (v) => t.g + (v - tmin) / ((tmax - tmin) || 1) * (t.l - t.g - t.d),
           Y: (v) => t.haut + (1 - (v - vmin) / (vmax - vmin)) * (t.h - t.haut - t.bas),
           tmin, tmax, vmin, vmax };
}
function axes(t, e, format) {
  const x = t.x; x.font = '11px Segoe UI'; x.fillStyle = COUL.doux; x.strokeStyle = COUL.trait; x.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const v = e.vmin + (e.vmax - e.vmin) * i / 4, y = e.Y(v);
    x.beginPath(); x.moveTo(t.g, y); x.lineTo(t.l - t.d, y); x.stroke();
    x.fillText(format(v), 4, y + 4);
  }
  for (let i = 0; i <= 4; i++) {
    const v = e.tmin + (e.tmax - e.tmin) * i / 4;
    const s = new Date(v).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' }) +
      ((e.tmax - e.tmin) < 3 * 864e5 ? ' ' + new Date(v).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' }) : '');
    x.fillText(s, Math.min(e.X(v) - 14, t.l - 70), t.h - 8);
  }
}
function ligne(t, pts, e, couleur, largeur = 2, pointille = null) {
  const x = t.x; x.strokeStyle = couleur; x.lineWidth = largeur; x.setLineDash(pointille || []);
  x.beginPath(); pts.forEach((p, i) => i ? x.lineTo(e.X(p.t), e.Y(p.v)) : x.moveTo(e.X(p.t), e.Y(p.v))); x.stroke(); x.setLineDash([]);
}

// ---------- 1. courbe du capital ----------
function dessinerCapital() {
  const t = toile('capital'), c = D.courbe, r = D.reference, tous = c.concat(r);
  const e = echelles(t, Math.min(...tous.map((p) => p.t)), Math.max(...tous.map((p) => p.t)),
    Math.min(...tous.map((p) => p.v)), Math.max(...tous.map((p) => p.v)));
  axes(t, e, (v) => nb(v, 0) + ' $');
  ligne(t, [{ t: e.tmin, v: D.capital_depart }, { t: e.tmax, v: D.capital_depart }], e, COUL.doux, 1, [4, 4]);
  if (r.length) ligne(t, r, e, COUL.or, 2);
  // le capital du bot : en escalier (il ne change qu'à la fermeture d'un placement)
  const marches = []; c.forEach((p, i) => { if (i) marches.push({ t: p.t, v: c[i - 1].v }); marches.push(p); });
  ligne(t, marches, e, c[c.length - 1].v >= D.capital_depart ? COUL.bon : COUL.mauvais, 2.5);
  c.filter((p) => p.id).forEach((p) => { t.x.fillStyle = COUL.accent; t.x.beginPath(); t.x.arc(e.X(p.t), e.Y(p.v), 3, 0, 7); t.x.fill(); });
  zones.capital = { e, points: [...c.map((p) => ({ ...p, quoi: 'Bot' })), ...r.map((p) => ({ ...p, quoi: 'Acheter et garder BTC' }))] };
  const s = D.stats;
  $('capital-info').textContent = s.fermes ? '' :
    `Aucun placement fermé pour l'instant : le bot a fait ${s.debats} débats et n'a proposé aucun achat (il a jugé le marché trop risqué). ` +
    (s.acheter_garder_pct != null ? `Pendant ce temps, acheter du BTC et le garder aurait fait ${signe(s.acheter_garder_pct, 1, ' %')}.` : '');
}

// ---------- 2. prix et décisions ----------
async function dessinerPrix() {
  const [unite, nombre] = PERIODES[periode];
  let b;
  try { b = await api(`/api/bougies?symbole=${crypto}&unite=${unite}&nombre=${nombre}`); }
  catch (err) { const t = toile('prix'); t.x.fillStyle = COUL.doux; t.x.fillText(err.message, 20, 40); return; }
  const t = toile('prix'), x = t.x, pas = b.length > 1 ? b[1].t - b[0].t : 36e5;
  const pl = D.placements.filter((p) => p.symbole === crypto);
  const niveaux = pl.filter((p) => p.statut === 'EN_COURS' || p.statut === 'EN_ATTENTE').flatMap((p) => [p.entree, p.stop, p.objectif]).filter(Boolean);
  const e = echelles(t, b[0].t, b[b.length - 1].t + pas, Math.min(...b.map((k) => k.l), ...niveaux), Math.max(...b.map((k) => k.h), ...niveaux));
  axes(t, e, (v) => nb(v, v < 10 ? 4 : 0));
  const large = Math.max(1, (e.X(b[0].t + pas) - e.X(b[0].t)) * 0.7);
  b.forEach((k) => {
    const haut = k.c >= k.o; x.strokeStyle = x.fillStyle = haut ? COUL.bon : COUL.mauvais; x.lineWidth = 1;
    const cx = e.X(k.t + pas / 2);
    x.beginPath(); x.moveTo(cx, e.Y(k.h)); x.lineTo(cx, e.Y(k.l)); x.stroke();
    x.fillRect(cx - large / 2, e.Y(Math.max(k.o, k.c)), large, Math.max(1, Math.abs(e.Y(k.o) - e.Y(k.c))));
  });
  const prixA = (ms) => { const k = b.find((k) => ms >= k.t && ms < k.t + pas) || (ms >= b[b.length - 1].t ? b[b.length - 1] : null); return k && k.c; };
  const points = b.map((k) => ({ t: k.t + pas / 2, v: k.c, texte: `${date(k.t)}\nouverture ${nb(k.o, 4)}\nhaut ${nb(k.h, 4)}  bas ${nb(k.l, 4)}\nclôture ${nb(k.c, 4)}` }));
  D.debats.filter((d) => d.symbole === crypto && d.t >= e.tmin && d.t <= e.tmax).forEach((d) => {
    const v = prixA(d.t); if (v == null) return;
    x.fillStyle = d.decision === 'ACHAT' ? COUL.bon : d.decision === 'SORTIR' ? COUL.orange : '#c7cedb';
    x.strokeStyle = '#0b0f17'; x.lineWidth = 1.5; x.beginPath(); x.arc(e.X(d.t), e.Y(v), 5, 0, 7); x.fill(); x.stroke();
    points.push({ t: d.t, v, texte: `Débat n°${d.id} — ${date(d.t)}\nverdict : ${d.decision || '?'}  confiance ${nb(d.confiance)}` });
  });
  const fleche = (ms, v, haut, couleur) => {
    const px = e.X(ms), py = e.Y(v), s = haut ? 1 : -1; x.fillStyle = couleur;
    x.beginPath(); x.moveTo(px, py + 4 * s); x.lineTo(px - 7, py + 15 * s); x.lineTo(px + 7, py + 15 * s); x.fill();
  };
  pl.forEach((p) => {
    const ent = Date.parse(p.rempli_le || p.cree_le);
    if (ent >= e.tmin && ent <= e.tmax) { fleche(ent, p.prix_entree_reel || p.entree, true, COUL.accent); points.push({ t: ent, v: p.entree, texte: `Entrée ${p.id}\n${nb(p.quantite, 6)} à ${nb(p.entree, 4)}` }); }
    if (p.cloture_le) {
      const s = Date.parse(p.cloture_le), v = prixA(s);
      if (v != null && s >= e.tmin) { fleche(s, v, false, p.resultat_r > 0 ? COUL.bon : COUL.mauvais); points.push({ t: s, v, texte: `Sortie ${p.id}\n${signe(p.resultat_r)} R  (${signe(p.gain_usdt)} $)` }); }
    }
    if (p.statut === 'EN_COURS' || p.statut === 'EN_ATTENTE') {
      [[p.entree, COUL.accent, 'entrée'], [p.stop, COUL.mauvais, 'stop'], [p.objectif, COUL.bon, 'objectif']].forEach(([v, coul, nom]) => {
        if (v == null) return; x.strokeStyle = x.fillStyle = coul; x.setLineDash([6, 4]); x.lineWidth = 1.2;
        x.beginPath(); x.moveTo(t.g, e.Y(v)); x.lineTo(t.l - t.d, e.Y(v)); x.stroke(); x.setLineDash([]);
        x.fillText(`${nom} ${nb(v, 4)}`, t.l - t.d - 110, e.Y(v) - 4);
      });
    }
  });
  zones.prix = { e, points };
}

// ---------- 3. cartes et liste ----------
function cartes() {
  const s = D.stats, c = $('cartes'); c.replaceChildren();
  const carte = (n, v, cls) => { const d = el('div', null, 'carte'); d.append(el('div', v, 'v ' + (cls || '')), el('div', n, 'n')); c.append(d); };
  const cl = (v) => v > 0 ? 'bon' : v < 0 ? 'mauvais' : '';
  carte('Capital fictif', nb(D.capital_depart + s.gain_usdt, 0) + ' $');
  carte('Gain du bot', signe(s.gain_pct, 2, ' %'), cl(s.gain_pct));
  carte('Acheter et garder BTC', signe(s.acheter_garder_pct, 1, ' %'), cl(s.acheter_garder_pct));
  carte('Placements (en cours)', `${s.placements} (${s.en_cours})`);
  carte('Réussite', s.reussite_pct == null ? '—' : s.reussite_pct + ' %');
  carte('Total en R', signe(s.total_r), cl(s.total_r));
  carte('Pire baisse du capital', s.baisse_max_pct ? '-' + nb(s.baisse_max_pct) + ' %' : '0 %');
  carte('Débats / achats proposés', `${s.debats} / ${s.achats_proposes}`);
}
function liste() {
  const c = $('liste'); c.replaceChildren();
  if (!D.placements.length) { c.append(el('div', 'Aucun placement pour l\'instant. Chaque achat validé apparaîtra ici avec son résultat.', 'info')); return; }
  const t = el('table'), th = el('tr');
  ['Date', 'Crypto', 'Montant', 'Entrée', 'Stop', 'Objectif', 'Statut', 'Résultat', 'Gain'].forEach((n) => th.append(el('th', n)));
  const tb = el('tbody');
  D.placements.forEach((p) => {
    const r = el('tr'), cls = p.resultat_r > 0 ? 'bon' : p.resultat_r < 0 ? 'mauvais' : '';
    [date(Date.parse(p.cree_le)), p.symbole, nb(p.montant, 0) + ' $', nb(p.prix_entree_reel || p.entree, 4), nb(p.stop, 4), nb(p.objectif, 4), p.statut]
      .forEach((v) => r.append(el('td', v)));
    r.append(el('td', signe(p.resultat_r, 2, ' R'), cls), el('td', signe(p.gain_usdt, 2, ' $'), cls));
    r.onclick = () => { crypto = p.symbole; $('crypto').value = crypto; periode = '7 jours'; boutons(); dessinerPrix(); $('prix').scrollIntoView({ behavior: 'smooth' }); };
    tb.append(r);
  });
  t.append(th, tb); c.append(t);
}
function boutons() {
  const c = $('periodes'); c.replaceChildren();
  Object.keys(PERIODES).forEach((n) => { const b = el('button', n, n === periode ? 'choisi' : ''); b.onclick = () => { periode = n; boutons(); dessinerPrix(); }; c.append(b); });
}

// ---------- bulle d'info au survol ----------
function survol(id) {
  $(id).addEventListener('mousemove', (ev) => {
    const z = zones[id], b = $('bulle'); if (!z) return;
    const r = ev.target.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    let mieux = null, dmin = 1e9;
    z.points.forEach((p) => { const d = Math.hypot(z.e.X(p.t) - mx, (z.e.Y(p.v) - my) * 0.5); if (d < dmin) { dmin = d; mieux = p; } });
    if (!mieux || dmin > 40) { b.style.display = 'none'; return; }
    b.textContent = mieux.texte || `${mieux.quoi} — ${date(mieux.t)}\n${nb(mieux.v, 0)} $`;
    b.style.display = 'block'; b.style.left = (ev.clientX + 14) + 'px'; b.style.top = (ev.clientY + 10) + 'px';
  });
  $(id).addEventListener('mouseleave', () => { $('bulle').style.display = 'none'; });
}

async function charger() {
  try { D = await api('/api/placements'); }
  catch (err) { $('maj').textContent = err.message; return; }
  if (!crypto) {
    crypto = D.symboles[0];
    D.symboles.forEach((s) => $('crypto').append(el('option', s.replace('USDT', ''), null)));
    [...$('crypto').options].forEach((o, i) => { o.value = D.symboles[i]; });
  }
  $('maj').textContent = 'mis à jour ' + new Date().toLocaleTimeString('fr-FR');
  cartes(); dessinerCapital(); liste(); dessinerPrix();
}
$('crypto').onchange = (ev) => { crypto = ev.target.value; dessinerPrix(); };
survol('capital'); survol('prix'); boutons();
window.addEventListener('resize', () => { if (D) { dessinerCapital(); dessinerPrix(); } });
charger(); setInterval(charger, 60000);
