"""Comptabilité et rapprochement (étape 18, 18/12/2026). Idées de qrak/LLM_trader (MIT : bookkeeping_authority,
position_reconciliation) ; code réécrit ici.

Chaque achat et vente est écrit UNE fois par mode (signal + sens + mode uniques : le même Signal a son écriture
fictive ET son écriture Testnet, 19/12/2026, revue n°5). Le solde se recalcule
toujours depuis ces lignes. rapprocher() compare ce que le bot croit détenir avec ce que le compte dit vraiment.
"""
import json

from . import memoire
from .config import CONFIG, frais_effectifs_pct, iso

memoire.creer_tables("create table if not exists comptabilite (id integer primary key, quand text, signal_id text, symbole text, "
                     "sens text, quantite real, prix real, frais_usdt real, mode text, ref_echange text, verifie integer default 1, "
                     "unique(signal_id, sens, mode))")


def _migrer_cle_unique():
    """19/12/2026 (revue n°5) : l'ancienne clé unique (signal, sens) sans le mode faisait ignorer la 2e écriture
    (fictive ou Testnet) d'un même Signal. SQLite ne change pas une contrainte : la table est recopiée une fois."""
    sql = (memoire.lignes("select sql from sqlite_master where type='table' and name='comptabilite'") or [{"sql": ""}])[0]["sql"] or ""
    if "unique(signal_id, sens)" not in sql.replace("  ", " "):
        return False
    with memoire.transaction() as db:
        db.execute("alter table comptabilite rename to comptabilite_ancienne")
        db.execute("create table comptabilite (id integer primary key, quand text, signal_id text, symbole text, sens text, "
                   "quantite real, prix real, frais_usdt real, mode text, ref_echange text, verifie integer default 1, "
                   "unique(signal_id, sens, mode))")
        db.execute("insert into comptabilite select id, quand, signal_id, symbole, sens, quantite, prix, frais_usdt, mode, "
                   "ref_echange, verifie from comptabilite_ancienne")
        db.execute("drop table comptabilite_ancienne")
    return True


_migrer_cle_unique()


def noter(signal, sens, prix, quand=None, mode="fictif", quantite=None, frais_usdt=None, ref=None, verifie=True):
    """→ True si la ligne est nouvelle (une 2e écriture du même mouvement est ignorée)."""
    try:
        q = float(quantite if quantite is not None else (signal.get("taille") or {}).get("quantite"))
        p = float(prix)
    except (TypeError, ValueError):
        return False
    f = frais_usdt if frais_usdt is not None else q * p * frais_effectifs_pct() / 100
    cur = memoire.executer("insert or ignore into comptabilite (quand, signal_id, symbole, sens, quantite, prix, frais_usdt, mode, "
                           "ref_echange, verifie) values (?,?,?,?,?,?,?,?,?,?)",
                           (quand or iso(), signal.get("id"), signal.get("symbole"), sens, q, p, round(f, 6), mode, ref, int(verifie)))
    return cur.rowcount == 1


def bilan(mode="fictif"):
    """Capital de départ + gains − pertes − frais, positions encore ouvertes (quantité par crypto)."""
    lignes = memoire.lignes("select * from comptabilite where mode=? order by quand, id", (mode,))
    capital = float(CONFIG.get("capital_fictif_usdt", 10000)) if mode == "fictif" else 0.0
    especes, ouvert, frais = capital, {}, 0.0
    for x in lignes:
        valeur = x["quantite"] * x["prix"]
        frais += x["frais_usdt"] or 0
        if x["sens"] == "ACHAT":
            especes -= valeur + (x["frais_usdt"] or 0)
            ouvert[x["symbole"]] = ouvert.get(x["symbole"], 0) + x["quantite"]
        else:
            especes += valeur - (x["frais_usdt"] or 0)
            ouvert[x["symbole"]] = ouvert.get(x["symbole"], 0) - x["quantite"]
    ouvert = {s: round(q, 10) for s, q in ouvert.items() if abs(q) > 1e-12}
    return {"mode": mode, "capital_depart": capital, "especes": round(especes, 2), "frais_payes": round(frais, 2),
            "positions_ouvertes": ouvert, "mouvements": len(lignes), "non_verifies": sum(1 for x in lignes if not x["verifie"])}


def rapprocher(soldes_compte, mode, actif_de=lambda s: s.replace("USDT", "").replace("USDC", ""), tolerance=1e-8):
    """soldes_compte : {actif: quantité} lus sur le compte (Testnet ou réel). → liste des écarts (vide = tout concorde).
    Un écart bloque les nouveaux ordres jusqu'à ce que l'humain regarde (le bot ne corrige jamais seul un compte)."""
    attendu = {}
    for s, q in bilan(mode)["positions_ouvertes"].items():
        attendu[actif_de(s)] = attendu.get(actif_de(s), 0) + q
    ecarts = []
    for actif, q in attendu.items():
        reel = float(soldes_compte.get(actif, 0))
        if reel + tolerance < q:  # le compte en a MOINS que prévu : vente ou retrait inconnu
            ecarts.append({"actif": actif, "attendu": q, "compte": reel, "probleme": "le compte détient moins que prévu"})
    return ecarts
