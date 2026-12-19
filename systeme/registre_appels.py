"""Appels aux modèles d'IA et tokens consommés (tables « appels » et « consommation »), seul module qui les écrit.
19/12/2026 (revue n°4) : sorti de memoire.py, qui ne garde que le stockage."""
from datetime import timedelta

from . import memoire
from .config import iso, maintenant


# ---------- consommation de tokens (par mois et par fournisseur) ----------

def compter(fournisseur, tokens):
    mois = iso()[:7]
    memoire.executer(
        "insert into consommation(mois, fournisseur, tokens, appels) values(?,?,?,1) "
        "on conflict(mois, fournisseur) do update set tokens = tokens + excluded.tokens, appels = appels + 1",
        (mois, fournisseur, int(tokens or 0)),
    )


def consommation_du_mois():
    mois = iso()[:7]
    rangs = memoire.lignes("select fournisseur, tokens, appels from consommation where mois=? order by tokens desc", (mois,))
    return {"mois": mois, "total": sum(r["tokens"] for r in rangs), "par_fournisseur": rangs}


# ---------- appels de modèles (statistiques par modèle) ----------

def noter_appel(role, modele, ok, statut, duree, tokens):
    """Garde une trace de chaque appel de modèle. Ne lève jamais d'exception."""
    try:
        memoire.executer("insert into appels(le, role, modele, ok, statut, duree, tokens) values(?,?,?,?,?,?,?)",
                 (iso(), str(role), str(modele), int(bool(ok)), str(statut), float(duree or 0), int(tokens or 0)))
    except Exception:
        pass


def stats_modeles(jours=7):
    """Par modèle, sur les derniers jours : appels, réussites, durée moyenne, tokens, dernier état."""
    depuis = iso(maintenant() - timedelta(days=jours))
    par = {}
    for a in memoire.lignes("select * from appels where le >= ? order by id", (depuis,)):
        m = par.setdefault(a["modele"], {"modele": a["modele"], "fournisseur": a["modele"].split("/")[0], "appels": 0,
                                         "reussis": 0, "tokens": 0, "_duree": 0.0, "roles": []})
        m["appels"] += 1
        if a["ok"]:
            m["reussis"] += 1
            m["_duree"] += a["duree"] or 0
            m["tokens"] += a["tokens"] or 0
        if a["role"] not in m["roles"]:
            m["roles"].append(a["role"])
        m["dernier_statut"], m["dernier_le"] = a["statut"], a["le"]
    for m in par.values():
        duree = m.pop("_duree")
        m["taux_reussite_pct"] = round(100 * m["reussis"] / m["appels"])
        m["duree_moyenne_s"] = round(duree / m["reussis"], 1) if m["reussis"] else None
    return sorted(par.values(), key=lambda m: -m["appels"])


def par_modele_et_role(heures):
    """Appels des dernières heures, groupés par (modèle, rôle) : n, réussis. Pour la Santé des IA."""
    fmt = "%Y-%m-%dT%H:%M:%SZ"  # « le » est écrit 2026-12-18T06:56:57Z
    return memoire.lignes("select modele, role, count(*) n, sum(ok) ok from appels where le >= strftime(?, 'now', ?) "
                          "group by modele, role", (fmt, f"-{heures} hours"))


def durees_reussies(heures):
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return memoire.lignes("select modele, role, duree from appels where ok = 1 and le >= strftime(?, 'now', ?)", (fmt, f"-{heures} hours"))
