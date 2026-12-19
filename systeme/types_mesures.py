"""Types d'achat mesurés : la règle à UN seul endroit (rapport d'architecture n°2, 19/12/2026).

Un type d'achat mesuré = un déclencheur (dans taux_de_base.types_d_achat), une sortie et une éligibilité.
Avant, la sortie (stop 3 ATR, objectif 8 ATR, revente après 72 h) était recopiée dans 5 modules et
l'ordre Testnet ne revendait pas à 72 h. Tout le monde lit maintenant SORTIE et `duree_de_sortie`.
"""
from .config import CONFIG, journal

SORTIE = {"stop_atr": 3.0, "objectif_atr": 8.0, "duree_h": 72}
MARQUE = "achat-mesure"   # ancien repère des signaux créés avant le 19/12 (champ modele_juge)


def plan_de_sortie(prix, atr):
    """Niveaux de la sortie mesurée pour une entrée à `prix`."""
    return {"stop": prix - SORTIE["stop_atr"] * atr, "objectif": prix + SORTIE["objectif_atr"] * atr,
            "duree_h": SORTIE["duree_h"]}


def sortie_du_signal():
    """Champ « sortie » posé sur un signal d'achat mesuré : lu par l'évaluateur et par les ordres."""
    return {"type": "mesuree", **SORTIE}


def duree_de_sortie(signal):
    """Heures avant revente forcée, ou None si le signal n'a pas de sortie mesurée."""
    sortie = (signal or {}).get("sortie") or {}
    if sortie.get("duree_h"):
        return float(sortie["duree_h"])
    if (signal or {}).get("modele_juge") == MARQUE:  # signaux d'avant le 19/12
        return float((signal or {}).get("horizon_heures") or SORTIE["duree_h"])
    return None


def eligible(type_actif):
    """Un type présent ne compte que s'il reste gagnant avec tes frais ET au-dessus de l'espérance minimale."""
    return bool(type_actif.get("valable_avec_tes_frais")) and \
        float(type_actif["mesure"]["r_moyen"]) >= float(CONFIG.get("esperance_min_r", 0.1))


def presents(symbole, a_la_date=None):
    """Types d'achat mesurés présents ET éligibles sur cette crypto maintenant (liste vide si illisible)."""
    from . import taux_de_base
    try:
        actifs = (taux_de_base.pour_le_debat(symbole, a_la_date).get("types_d_achat") or {}).get("actifs", [])
    except Exception as e:  # une panne ici ne bloque jamais le bot
        journal.debug(f"   types d'achat de {symbole} illisibles : {str(e)[:100]}")
        return []
    return [a for a in actifs if eligible(a)]
