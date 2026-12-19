// Tableau de contrôle (étape 20). Aucune donnée n'est écrite en HTML brut : tout passe par textContent.
const JETON = document.body.dataset.jeton;
const $ = (id) => document.getElementById(id);
const el = (tag, txt, cls) => { const e = document.createElement(tag); if (txt != null) e.textContent = txt; if (cls) e.className = cls; return e; };
const nb = (x, d = 2) => (x == null || isNaN(x)) ? '—' : Number(x).toLocaleString('fr-FR', { maximumFractionDigits: d });
const heure = (s) => s ? new Date(s).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—';

function tableau(cible, colonnes, lignes, vide) {
  const c = $(cible); c.replaceChildren();
  if (!lignes || !lignes.length) { c.append(el('div', vide || 'Rien pour l\'instant.', 'vide')); return; }
  const t = el('table'), tr = el('tr');
  colonnes.forEach(([titre]) => tr.append(el('th', titre)));
  t.append(tr);
  lignes.forEach((l) => { const r = el('tr'); colonnes.forEach(([, f]) => r.append(el('td', f(l)))); t.append(r); });
  c.append(t);
}

async function action(corps, bouton) {
  if (bouton) bouton.disabled = true;
  try {
    const r = await fetch('/api/action', { method: 'POST', headers: { 'X-Jeton': JETON, 'Content-Type': 'application/json' }, body: JSON.stringify(corps) });
    const d = await r.json();
    $('message').textContent = d.message || (d.ok ? 'Fait.' : 'Refusé.');
  } catch (e) { $('message').textContent = 'Le bot ne répond pas.'; }
  if (bouton) bouton.disabled = false;
  charger();
}

function ordres(o) {
  const c = $('ordres'); c.replaceChildren();
  if (!o.a_valider.length) { c.append(el('div', 'Aucun ordre en attente. Le bot en préparera un quand un achat passera tous les garde-fous.', 'vide')); return; }
  o.a_valider.forEach((x) => {
    const d = el('div', null, 'ordre'), info = JSON.parse(x.json || '{}');
    d.append(el('b', `${x.sens} ${x.quantite} ${x.symbole}`), el('span', `entrée ${x.prix} · stop ${x.stop} · objectif ${x.objectif}`),
      el('span', `confiance ${nb(info.confiance)} · gain/risque ${nb(info.ratio_gain_risque)} · espérance ${nb(info.esperance_r)} R`, 'doux'),
      el('span', `${x.mode.toUpperCase()} · préparé ${heure(x.cree_le)}`, 'doux'));
    const v = el('button', 'Valider', 'valider'), r = el('button', 'Refuser', 'refuser');
    v.onclick = () => { if (confirm(`Envoyer cet ordre sur ${x.mode.toUpperCase()} : ${x.sens} ${x.quantite} ${x.symbole} à ${x.prix} ?`)) action({ action: 'ordre_valider', id: x.id }, v); };
    r.onclick = () => action({ action: 'ordre_refuser', id: x.id }, r);
    d.append(v, r); c.append(d);
  });
}

async function charger() {
  let d;
  try {
    const r = await fetch('/api/controle', { headers: { 'X-Jeton': JETON } });
    if (r.status === 403) { $('etat-bot').textContent = 'bot relancé : recharge la page (F5)'; $('etat-bot').className = 'pastille moyen'; return; }
    d = await r.json();
  } catch (e) { $('etat-bot').textContent = 'bot injoignable (arrêté ?)'; $('etat-bot').className = 'pastille mauvais'; return; }
  const b = d.bot;
  $('etat-bot').textContent = b.pause ? 'en pause' : (b.occupe ? `travaille : ${b.occupe}` : 'en marche');
  $('etat-bot').className = 'pastille ' + (b.pause ? 'moyen' : 'bon');
  $('etat-ordres').textContent = `ordres : ${d.ordres.mode}` + (d.ordres.cle_presente ? '' : ' (clé absente)');
  $('etat-ordres').className = 'pastille ' + (d.ordres.mode === 'reel' ? 'mauvais' : d.ordres.cle_presente ? 'bon' : 'moyen');
  $('etat-prix').textContent = `${d.cryptos[0]} ${nb(b.prix)} · ${d.cryptos.length} cryptos suivies`;
  $('pause').textContent = b.pause ? 'Reprendre' : 'Pause';
  $('pause').dataset.action = b.pause ? 'reprendre' : 'pause';
  $('mode').value = b.mode;
  ordres(d.ordres);
  tableau('compta', [['Compte', (x) => x.mode], ['Espèces', (x) => nb(x.especes)], ['Frais', (x) => nb(x.frais_payes)],
    ['Positions', (x) => Object.entries(x.positions_ouvertes).map(([s, q]) => `${s} ${nb(q, 6)}`).join(', ') || '—'], ['Mouvements', (x) => x.mouvements]],
    Object.values(d.comptabilite).filter((x) => x.mode === 'fictif' || x.mouvements));
  const res = d.resultats;
  tableau('positions', [['Signal', (x) => x.id], ['Statut', (x) => x.statut], ['Depuis', (x) => heure(x.rempli_le || x.cree_le)]], d.positions,
    `Aucune position ouverte. Bilan : ${res.n || 0} trades, ${res.gagnants || 0} gagnants, ${nb(res.total_r)} R au total.`);
  tableau('debats', [['Quand', (x) => heure(x.le)], ['Crypto', (x) => x.symbole], ['Verdict', (x) => x.decision], ['Confiance', (x) => nb(x.confiance)], ['Durée', (x) => `${nb(x.duree_s, 0)} s`]], d.derniers_debats);
  tableau('blocages', [['Quand', (x) => heure(x.quand)], ['Crypto', (x) => x.symbole], ['Décision', (x) => x.decision], ['Raison', (x) => x.raison]], d.blocages);
  tableau('actus', [['Publié', (x) => heure(x.publie_le)], ['Source', (x) => x.source], ['Titre', (x) => x.titre], ['Lu', (x) => x.biais || '—']], d.actualites,
    'Pas encore d\'actualités.');
  if (d.peur_avidite) $('actus').prepend(el('div', `Peur et avidité : ${d.peur_avidite.valeur} (${d.peur_avidite.classe})`, 'doux'));
  tableau('temps', [['Tâche', (x) => x[0]], ['Nombre', (x) => x[1].n], ['Moyenne', (x) => `${x[1].moyenne_s} s`], ['Max', (x) => `${x[1].max_s} s`]], Object.entries(d.temps));
  tableau('recents', [['Quand', (x) => heure(x.cree_le)], ['Ordre', (x) => `${x.sens} ${x.quantite} ${x.symbole} à ${x.prix}`], ['Statut', (x) => x.statut], ['Note', (x) => x.note || '']], d.ordres.recents);
  const ml = d.apprentissage;
  $('ml').replaceChildren(el('div', ml.allume ? 'ALLUMÉ (filtre les achats)' : 'ÉTEINT'), el('div', `${ml.trades} / ${ml.trades_requis} trades fermés`, 'doux'),
    el('div', ml.raison || '', 'doux'));
}

document.querySelectorAll('button[data-action]').forEach((bt) => bt.onclick = () => action({ action: bt.dataset.action }, bt));
$('mode').onchange = (e) => action({ action: 'mode', mode: e.target.value });
charger();
setInterval(charger, 5000);
