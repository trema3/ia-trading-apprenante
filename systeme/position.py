"""Position (revue n°6, 19/12/2026) : le seul module qui sait ce qu'on TIENT sur une crypto.

Une Position, c'est la Position fictive (le Signal d'achat suivi par l'évaluateur) ET l'Ordre lié chez Binance (Testnet ou
argent réel), qui peuvent avoir des états différents (le fictif lit le vrai Binance, l'Ordre vit sur Testnet). Les appelants
ne recomposent plus la Position eux-mêmes : ils demandent `ouverte`, `sortir` ou `renoncer`.

Garde-fous inchangés : rien n'est vendu ni annulé ici ; l'Ordre est seulement MARQUÉ, et ordres.suivre agit
(Testnet : annulation / vente au marché ; argent réel : alerte, aucune vente sans clic).
"""
import json

from . import registre_signaux as registre
from .config import journal


def ouverte(symbole=None):
    """La Position (ou l'achat en attente) sur cette crypto, ou None. Sans symbole : n'importe laquelle.
    statut : EN_ATTENTE / EN_COURS (fictif) ou ORDRE_<statut> quand seul un Ordre tient encore la crypto."""
    p = registre.achats_ouverts(symbole)
    if p:
        s = json.loads(p[0]["json"])
        return {"signal": p[0]["id"], "statut": p[0]["statut"], "entree": s["entree"]["prix"], "stop": s["stop_loss"],
                "objectif": s["take_profit"], "quantite": s["taille"]["quantite"], "depuis": p[0]["cree_le"]}
    try:
        from . import ordres
        o = ordres.vivant_sur(symbole)
    except Exception:
        o = None
    if not o:
        return None
    return {"signal": o["signal_id"], "statut": f"ORDRE_{o['statut']}", "entree": o["prix"], "stop": o["stop"],
            "objectif": o["objectif"], "quantite": o["quantite"], "depuis": o["cree_le"]}


def tenue(position):
    """Vrai si la crypto est achetée (fictif EN_COURS ou Ordre rempli), faux pour un achat encore en attente."""
    st = (position or {}).get("statut")
    return st == "EN_COURS" or (bool(st) and st.startswith("ORDRE_") and st != "ORDRE_ENVOYE")


def sortir(signal_id, raison="sortie décidée par le Juge"):
    """Le Juge veut sortir : l'Ordre lié est marqué (le suivi vend sur Testnet, alerte en argent réel). → nombre d'Ordres marqués."""
    try:
        from . import ordres
        return ordres.demander_sortie(signal_id, raison)
    except Exception as e:
        journal.warning(f"   sortie de l'ordre de {signal_id} non demandée : {e}")
        return 0


def renoncer(signal_id, quand, raison="le juge ne veut plus acheter"):
    """Le Juge ne veut plus de cet achat encore en attente : le fictif EN_ATTENTE est annulé ET l'achat chez Binance est
    marqué pour annulation (revue n°6, B2 : avant, l'achat limite restait en place et pouvait se remplir). → True si fait."""
    fictif = registre.annuler_en_attente(signal_id, quand, f"annulé avant exécution : {raison}")
    return bool(fictif) | bool(sortir(signal_id, f"renoncement : {raison}"))
