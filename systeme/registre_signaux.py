"""Registre des signaux : le seul module qui lit et écrit la table `signaux`.

Cycle de vie d'un signal :
  ACHAT  : EN_ATTENTE → EN_COURS (entrée exécutée) → GAGNANT / PERDANT / CLOTURE
           EN_ATTENTE → EXPIRE (entrée jamais atteinte) ou ANNULE (le juge renonce)
  SORTIE : SORTIE_DEMANDEE → TRAITE (la position visée passe en CLOTURE)

Les autres modules demandent ici « les signaux terminés », « la position ouverte »…
au lieu d'écrire leur propre SQL (refonte du 18/12/2026, rapport d'architecture n°1).
"""
import json

from . import memoire

OUVERTS = ("EN_ATTENTE", "EN_COURS")            # achat en attente ou position tenue
A_SUIVRE = OUVERTS + ("SORTIE_DEMANDEE",)        # ce que l'évaluateur doit encore regarder
TERMINES = ("GAGNANT", "PERDANT", "CLOTURE")     # comptent dans la réussite (pas EXPIRE ni ANNULE)


def _dans(statuts):
    return ",".join("?" for _ in statuts)


# ---------- écriture (cycle de vie) ----------

def enregistrer(signal, statut):
    """Nouveau signal (ACHAT → EN_ATTENTE, SORTIE → SORTIE_DEMANDEE)."""
    memoire.executer("insert into signaux(id, cree_le, symbole, decision, json, statut) values(?,?,?,?,?,?)",
                     (signal["id"], signal["cree_le"], signal["symbole"], signal["decision"], memoire.dump(signal), statut))


def annuler_en_attente(sid, quand, note):
    """Annule un achat encore EN_ATTENTE. Renvoie False s'il n'était plus en attente (exécuté entre-temps)."""
    cur = memoire.executer("update signaux set statut='ANNULE', cloture_le=?, note=? where id=? and statut='EN_ATTENTE'",
                           (quand, note, sid))
    return cur.rowcount > 0


# Revue n°7 : passages permis (comme ordres.TRANSITIONS). Chaque écriture n'agit que si le signal est dans un statut de
# départ permis (« where statut in … ») et dit si elle a agi : une Position déjà fermée par une sortie demandée ne peut
# plus être re-clôturée par l'évaluation du même passage (avant, seul l'ordre de lecture de la table l'empêchait).
TRANSITIONS = {"EN_COURS": ("EN_ATTENTE",), "EXPIRE": ("EN_ATTENTE",), "ANNULE": ("EN_ATTENTE",),
               "GAGNANT": ("EN_COURS",), "PERDANT": ("EN_COURS",), "CLOTURE": ("EN_COURS", "EN_ATTENTE"),
               "TRAITE": ("SORTIE_DEMANDEE",)}


def _passer(sid, statut, colonnes="", valeurs=()):
    depart = TRANSITIONS[statut]
    cur = memoire.executer(f"update signaux set statut=?{colonnes} where id=? and statut in ({_dans(depart)})",
                           (statut, *valeurs, sid, *depart))
    return cur.rowcount > 0


def marquer_rempli(sid, prix, quand):
    return _passer(sid, "EN_COURS", ", prix_entree_reel=?, rempli_le=?", (prix, quand))


def expirer(sid, quand):
    return _passer(sid, "EXPIRE", ", cloture_le=?", (quand,))


def clore(sid, statut, r, quand, note=None):
    """Position terminée : GAGNANT, PERDANT ou CLOTURE, avec son résultat en R. → False si déjà terminée."""
    if statut not in TERMINES:
        raise ValueError(f"statut de clôture inconnu : {statut}")
    if note is None:
        return _passer(sid, statut, ", resultat_r=?, cloture_le=?", (r, quand))
    return _passer(sid, statut, ", resultat_r=?, cloture_le=?, note=?", (r, quand, note))


def noter_execution(sid, mode, prix, verifie):
    """19/12/2026 (revue n°4) : un Ordre a vraiment acheté pour ce signal → son prix et s'il a été vérifié sont notés sur le
    signal (conditions.apprenable s'en sert : un prix non vérifié n'enseigne rien)."""
    lignes = memoire.lignes("select json from signaux where id=?", (sid,))
    if not lignes:
        return
    s = json.loads(lignes[0]["json"])
    s["execution"] = {"mode": mode, "prix": prix, "prix_verifie": bool(verifie)}
    memoire.executer("update signaux set json=? where id=?", (memoire.dump(s), sid))


def marquer_traite(sid):
    """Signal de sortie pris en compte."""
    return _passer(sid, "TRAITE")


# ---------- lecture ----------

def lire(sid):
    r = memoire.lignes("select * from signaux where id=?", (sid,))
    return r[0] if r else None


def a_suivre():
    """Signaux que l'évaluateur doit encore suivre (achats ouverts et sorties demandées)."""
    return memoire.lignes(f"select * from signaux where statut in ({_dans(A_SUIVRE)})", A_SUIVRE)


def quelque_chose_a_suivre():
    return bool(memoire.lignes(f"select 1 from signaux where statut in ({_dans(A_SUIVRE)}) limit 1", A_SUIVRE))


def achats_ouverts(symbole=None):
    """Achats en attente ou en cours, du plus récent au plus ancien (sur une crypto, ou toutes)."""
    sql = f"select * from signaux where statut in ({_dans(OUVERTS)}) and decision='ACHAT'"
    params = OUVERTS
    if symbole:
        sql += " and symbole=?"
        params = OUVERTS + (symbole,)
    return memoire.lignes(sql + " order by cree_le desc", params)


def termines(avant_creation=None):
    """Signaux terminés (GAGNANT / PERDANT / CLOTURE), dans l'ordre d'enregistrement."""
    sql = f"select * from signaux where statut in ({_dans(TERMINES)})"
    params = TERMINES
    if avant_creation:
        sql += " and cree_le <= ?"
        params = TERMINES + (avant_creation,)
    return memoire.lignes(sql, params)


def expires():
    return memoire.lignes("select * from signaux where statut='EXPIRE'")


def achats_avec_resultat(avant=None):
    """Achats dont le résultat en R est connu À la date `avant` si donnée. Revue n°8 : filtré sur la CLÔTURE (avant,
    sur la création : un trade ouvert avant la date rejouée mais clos après donnait son résultat futur au Rejeu)."""
    return memoire.lignes("select * from signaux where decision='ACHAT' and resultat_r is not null"
                          + (" and cloture_le <= ?" if avant else ""), (avant,) if avant else ())


def reussite_achats(avant=None):
    """(gagnants, total) parmi les achats au résultat connu."""
    r = achats_avec_resultat(avant)
    return sum(1 for s in r if (s["resultat_r"] or 0) > 0), len(r)


def achats(plus_recents_d_abord=False, limite=None):
    sql = "select * from signaux where decision='ACHAT' order by cree_le" + (" desc" if plus_recents_d_abord else "")
    if limite:
        return memoire.lignes(sql + " limit ?", (limite,))
    return memoire.lignes(sql)


def recents(limite=8):
    return memoire.lignes("select * from signaux order by cree_le desc limit ?", (limite,))


def resultats():
    """Bilan global des signaux au résultat connu : n, gagnants, total_r, moyenne_r."""
    return memoire.lignes("select count(*) n, sum(resultat_r > 0) gagnants, round(sum(resultat_r), 2) total_r, "
                          "round(avg(resultat_r), 3) moyenne_r from signaux where resultat_r is not null")[0]


def bilan(avant=None):
    """Résultats des signaux terminés (les signaux annulés ou expirés ne comptent pas dans la réussite)."""
    fini = termines()
    if avant:
        fini = [s for s in fini if s["cloture_le"] and s["cloture_le"] < avant]  # sans date de clôture : pas « avant »
    n = len(fini)
    if not n:
        return {"signaux_termines": 0}
    gains = [s["resultat_r"] or 0 for s in fini]
    expires_ = expires()
    return {
        "signaux_termines": n,
        "taux_reussite_pct": round(100 * sum(1 for g in gains if g > 0) / n, 1),
        "resultat_moyen_R": round(sum(gains) / n, 2),
        "resultat_total_R": round(sum(gains), 2),
        "expires": sum(1 for e in expires_ if not avant or (e["cloture_le"] or "") < avant),
    }
