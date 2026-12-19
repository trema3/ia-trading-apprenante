"""Données du tableau de contrôle et du dashboard (étape 20, 18/12/2026). Lecture seule, sauf mesurer()."""
import json
import time
from datetime import timedelta

from . import memoire
from . import registre_signaux as registre
from . import registre_debats
from .config import CONFIG, iso, maintenant, symboles

memoire.creer_tables("create table if not exists mesures (id integer primary key, quand text, tache text, duree_s real)")


def mesurer(tache, duree_s):
    memoire.executer("insert into mesures (quand, tache, duree_s) values (?,?,?)", (iso(), str(tache)[:80], round(float(duree_s), 2)))
    memoire.executer("delete from mesures where quand < ?", (iso(maintenant() - timedelta(days=7)),))


def _type_tache(t):
    for mot, nom in (("Débat", "débat"), ("Analyse", "analyse vidéo"), ("vidéo", "analyse vidéo"), ("actualités", "actualités"),
                     ("Évaluation", "évaluation"), ("Rejeu", "rejeu"), ("Capture", "capture")):
        if mot.lower() in t.lower():
            return nom
    return "autre"


def temps_par_tache(jours=1):
    par = {}
    for m in memoire.lignes("select tache, duree_s from mesures where quand >= ?", (iso(maintenant() - timedelta(days=jours)),)):
        d = par.setdefault(_type_tache(m["tache"]), [])
        d.append(m["duree_s"])
    return {k: {"n": len(v), "moyenne_s": round(sum(v) / len(v), 1), "max_s": round(max(v), 1)} for k, v in sorted(par.items())}


def _calibration():
    """Recherche du 19/12/2026 : justesse des Verdicts et calibration de la confiance du juge (mesure seulement)."""
    try:
        from . import resultat
        return resultat.calibration()
    except Exception as e:
        return {"indisponible": f"{type(e).__name__} {str(e)[:100]}"}


def tableau(etat=None):
    from . import actualites, apprentissage, comptabilite, ordres, planificateur, signaux
    from . import coeur, rythme
    if etat is None:
        # revue n°7 : appelé depuis un autre programme (serveur MCP) : l'état du bot vient du battement de cœur
        etat = dict((coeur.lire() or {}).get("bot") or {})
    flux = etat.get("flux")
    sortie = {
        "heure": iso(),
        "bot": {"pause": bool(etat.get("pause")), "occupe": etat.get("occupe"), "mode": CONFIG.get("mode"),
                "prix": getattr(flux, "prix", None), "flux_connecte": getattr(flux, "connecte", None),
                "prochain_debat_s": rythme.prochain_debat_s(etat),
                "rythme_economie": etat.get("facteur_rythme", 1)},
        "cryptos": symboles(),
        "ordres": ordres.resume(),
        "verdicts_notes": _calibration(),
        "comptabilite": {m: comptabilite.bilan(m) for m in ("fictif", "testnet", "reel")},
        "positions": [{k: s[k] for k in ("id", "symbole", "statut", "cree_le", "rempli_le")} for s in registre.achats_ouverts()],
        "resultats": registre.resultats(),
        "blocages": signaux.blocages_recents(12),
        "derniers_debats": [],
        "temps": temps_par_tache(),
        "apprentissage": apprentissage.etat(),
    }
    for d in registre_debats.recents(8):
        sortie["derniers_debats"].append({"id": d["id"], "le": d["cree_le"], "symbole": d["symbole"], "decision": d["decision"],
                                          "confiance": d["confiance"], "duree_s": d["duree_s"]})
    try:
        sortie["actualites"] = actualites.recentes(10)
        sortie["peur_avidite"] = actualites.dernier_indice()
    except Exception:
        sortie["actualites"], sortie["peur_avidite"] = [], None
    return sortie
