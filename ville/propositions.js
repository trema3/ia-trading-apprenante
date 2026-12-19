// Onglet « Propositions » : la chaîne signal → proposition → validation par l'IA locale → exécuteur, en ARGENT FICTIF.
// Lecture seule (/api/propositions). Seule action : relancer une passe de validation fictive (liste fermée du serveur).
// Aucun ordre réel n'est possible : le mode réel (plus tard) demandera un clic de l'utilisateur pour chaque ordre.
const JETON = document.body.dataset.jeton;
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nb = (x, d = 2) => (x == null || x === '' || isNaN(x)) ? '—' : Number(x).toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });
const usdt = (x, d = 2) => `${nb(x, d)} USDT`;
function quand(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return isNaN(d) ? esc(iso) : `<span title="${esc(iso)} (UTC)">${esc(d.toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }))}</span>`;
}
const actif = (sym) => String(sym || '').replace(/(USDT|USDC|BUSD|EUR|USD)$/, '') || '';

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

const ETAT = {
  a_valider: { nom: 'À valider', classe: 'EN_ATTENTE', aide: 'en attente de l\'IA locale' },
  validee: { nom: 'Validée', classe: 'ok', aide: 'tampon VALIDÉ, l\'exécuteur va la passer' },
  refusee: { nom: 'Refusée', classe: 'erreur', aide: 'refusée par le code ou par l\'IA locale : aucun ordre' },
  passee: { nom: 'Passée', classe: 'GAGNANT', aide: 'ordre fictif écrit dans le carnet' },
};
const ouvertes = new Set(); // fiches dépliées, gardées d'un rafraîchissement à l'autre
let derniere = null;

function fiche(p) {
  const v = p.validation, x = p.execution, a = actif(p.symbole);
  const raisons = Array.isArray(p.raisons) && p.raisons.length
    ? `<ul>${p.raisons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>` : '<p class="petit">Aucune raison écrite.</p>';
  const ligne = (n, val) => `<tr><th>${n}</th><td>${val}</td></tr>`;
  return `<table class="fiche-prop">
    ${ligne('Identifiant', `<code>${esc(p.id)}</code>`)}
    ${ligne('Signal d\'origine', `<code>${esc(p.signal_id)}</code>`)}
    ${ligne('Créée le', quand(p.cree_le))}
    ${ligne('Valable jusqu\'à', quand(p.valide_jusqu_a))}
    ${ligne('Mode / marché', `${esc(p.mode)} · ${esc(p.marche)}`)}
    ${ligne('Ordre', `${esc(p.sens)} à cours limité (${esc(p.type)})`)}
    ${ligne('Entrée', usdt(p.entree))}
    ${ligne('Stop (perte max.)', usdt(p.stop))}
    ${ligne('Objectif', usdt(p.objectif))}
    ${ligne('Quantité', `${nb(p.quantite, 6)} ${esc(a)}`)}
    ${ligne('Valeur', usdt(p.valeur))}
    ${ligne('Risque', usdt(p.risque))}
    ${ligne('Gain / risque', `${nb(p.ratio)} (sans unité)`)}
    ${ligne('Confiance', `${nb(p.confiance, 3)} sur 1`)}
    ${p.seuils ? ligne('Seuils au moment de la proposition', `confiance ≥ ${nb(p.seuils.confiance, 3)}, gain/risque ≥ ${nb(p.seuils.ratio)} (moyenne de ${esc(p.seuils.historique)} achats)`) : ''}
  </table>
  <h4>Raisons du système</h4>${raisons}
  <h4>Validation par l'IA locale</h4>
  ${v ? `<p><span class="puce ${v.decision === 'VALIDE' ? 'ok' : 'erreur'}">${esc(v.decision)}</span> ${esc(v.raison)}</p>
        <p class="petit">par ${esc(v.par || '—')} — ${quand(v.le)}</p>` : '<p class="petit">Pas encore relue.</p>'}
  <h4>Exécuteur (sans IA)</h4>
  ${x ? `<p>${x.passe ? 'Ordre fictif passé dans le carnet' : `Non passé : ${esc(x.raison)}`} — ${quand(x.le)}</p>`
    : `<p class="petit">${p.etat === 'refusee' ? 'Aucun ordre : la proposition a été refusée.' : 'Pas encore passé.'}</p>`}`;
}

function carte(p) {
  const e = ETAT[p.etat] || { nom: p.etat, classe: '', aide: '' };
  return `<details class="carte-prop" data-id="${esc(p.id)}" ${ouvertes.has(p.id) ? 'open' : ''}>
    <summary>
      <span class="puce ${e.classe}" title="${esc(e.aide)}">${esc(e.nom)}</span>
      <b>${esc(p.sens)} ${esc(p.symbole)}</b> <span class="petit">${quand(p.cree_le)}</span>
      <span class="chiffres">entrée ${nb(p.entree)} · stop ${nb(p.stop)} · objectif ${nb(p.objectif)} USDT<br>
      risque ${usdt(p.risque)} · gain/risque ${nb(p.ratio)} · confiance ${nb(p.confiance, 3)}</span>
    </summary>
    <div class="corps-prop">${fiche(p)}</div>
  </details>`;
}

function rendre(d) {
  const boite = $('#liste-propositions');
  const c = d.compte || {}, s = d.seuils || {}, g = d.garde_fous || {};
  const tete = `<div class="tete-prop">
    <p><span class="puce sature">ARGENT FICTIF</span> Chaîne : signal → proposition (seulement les achats plus sûrs que la moyenne)
      → contrôles du code → IA locale (elle peut seulement refuser) → exécuteur sans IA.</p>
    <div class="compteurs">
      ${Object.entries(ETAT).map(([k, e]) => `<span><b>${esc(c[k] ?? 0)}</b> ${esc(e.nom.toLowerCase())}</span>`).join('')}
      <span><b>${esc(d.carnet ?? 0)}</b> ordre(s) au carnet fictif</span>
    </div>
    <p class="petit">Seuils actuels « plus sûr que la moyenne » : confiance ≥ <b>${nb(s.confiance, 3)}</b>, gain/risque ≥ <b>${nb(s.ratio)}</b>
      (sur ${esc(s.historique ?? 0)} achat(s) passé(s)). Garde-fous : confiance ≥ ${nb(g.confiance_min)}, gain/risque ≥ ${nb(g.ratio_min)},
      risque ≤ ${usdt(g.risque_max_usdt)}, valeur ≤ ${usdt(g.valeur_max_usdt)}. Validateur : ${esc(d.modele)}.</p>
    <button id="btn-valider-prop" ${d.en_cours ? 'disabled' : ''}>${d.en_cours ? '⏳ Validation en cours…' : '▶ Valider maintenant'}</button>
    <span class="petit">Mis à jour à ${esc(new Date().toLocaleTimeString('fr-FR'))}</span>
  </div>`;
  const corps = (d.propositions || []).length
    ? d.propositions.map(carte).join('') + (d.total > d.propositions.length ? `<p class="petit">${d.propositions.length} plus récentes sur ${d.total}.</p>` : '')
    : '<p class="petit">Aucune proposition pour l\'instant. Une proposition naît quand un débat donne un ACHAT plus sûr que la moyenne des achats passés : c\'est rare, et c\'est voulu.</p>';
  boite.innerHTML = tete + corps;
  boite.querySelectorAll('details.carte-prop').forEach((el) => {
    el.addEventListener('toggle', () => { if (el.open) ouvertes.add(el.dataset.id); else ouvertes.delete(el.dataset.id); });
  });
  $('#btn-valider-prop').onclick = valider;
}

async function charger() {
  try { derniere = await api('/api/propositions'); rendre(derniere); }
  catch (e) { $('#liste-propositions').innerHTML = `<p class="petit">Propositions illisibles : ${esc(e.message)}</p>`; }
}
async function valider() {
  const b = $('#btn-valider-prop'); b.disabled = true;
  try { const r = await api('/api/action', { action: 'valider_propositions' }); toast(r.message || r.resultat || 'Validation lancée', '#4ade80'); }
  catch (e) { toast(`Impossible : ${e.message}`, '#f87171'); }
  setTimeout(charger, 1500);
}

const visible = () => !$('#liste-propositions').classList.contains('cache');
document.querySelector('.onglet[data-onglet="propositions"]').addEventListener('click', charger);
setInterval(() => { if (visible() && !document.hidden) charger(); }, 15000);
if (visible()) charger();
