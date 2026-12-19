"""Rythme des débats (revue d'architecture n°7, 19/12/2026) : UN module possède l'état du bot qui décide QUAND un
Tour de décision a lieu (pause, dernier tour, facteur du mode économie) et le seul calcul du compte à rebours.

Avant, le mode économie traversait 5 modules (sante_ia, orchestrateur, planificateur, ville, controle) et l'état
vivait dans le dictionnaire global de ville.py, écrit par l'orchestrateur et par les fils HTTP. Le planificateur reste
la règle pure à l'intérieur ; ce module lui donne les faits et garde l'état.

L'état du bot (ETAT) est aussi exporté dans le battement de cœur (coeur.json) : un autre programme (le serveur MCP)
le lit de là au lieu de croire que le bot n'est jamais en pause.
"""
import time

from . import planificateur
from .config import CONFIG, journal

ETAT = {"pause": False, "occupe": None, "dernier_cycle": 0.0, "facteur_rythme": 1, "flux": None,
        "fournisseurs_cles": {}, "cles_lues": 0.0}
_cache = {"t": 0.0, "facteur": 1, "taux": None}


def taux_echec(p, pauses_en_cours, listes):
    """Part d'échec des IA du débat sur la fenêtre : la plus forte de (appels ratés / appels) et (modèles du débat
    en pause / modèles du débat). Avant, seuls les appels comptaient : quand presque tous les modèles étaient en
    pause, très peu d'appels partaient, et le mode économie se coupait au pire moment.
    → (taux, nb_appels, part_en_pause)"""
    from .sante_ia import ROLES_DEBAT
    n = sum(v[0] for (m, r), v in p["roles"].items() if r in ROLES_DEBAT)
    ok = sum(v[1] for (m, r), v in p["roles"].items() if r in ROLES_DEBAT)
    modeles = [m for m in dict.fromkeys(listes) if not str(m).startswith("local/")]
    en_pause = sum(1 for m in modeles if m in pauses_en_cours)
    taux_pause = en_pause / len(modeles) if modeles else 0.0
    taux_appels = 1 - ok / n if n else 0.0
    return max(taux_appels, taux_pause), n, taux_pause


def facteur(maintenant=None, p=None, pauses_en_cours=None, listes=None, cfg=None):
    """Mode économie automatique (config « economie_auto ») : au-dessus d'un palier d'échec, l'écart entre deux
    débats de ROUTINE est multiplié (×2, ×3…). Retour à 1 dès que les IA répondent. Calcul gardé 5 min en cache."""
    cfg = cfg if cfg is not None else (CONFIG.get("economie_auto") or {})
    if not cfg.get("actif"):
        return 1
    maintenant = maintenant or time.time()
    reel = p is None
    if reel and maintenant - _cache["t"] < 300:
        return _cache["facteur"]
    if reel:
        from . import llm, sante_ia
        p = sante_ia.photo(heures=cfg.get("heures", 1))
        pauses_en_cours = llm.pauses()
        listes = [m for role in ("haussier", "baissier", "juge") for m in llm.modeles_pour(role)[1]]
    taux, n, en_pause = taux_echec(p, pauses_en_cours or {}, listes or [])
    f = 1
    # assez d'appels pour juger, OU la moitié des modèles du débat en pause (peu d'appels partent alors)
    if n >= cfg.get("minimum_appels", 10) or en_pause >= 0.5:
        for seuil, valeur in sorted(cfg.get("paliers", [[0.3, 2], [0.5, 3]])):
            if taux >= seuil:
                f = valeur
    if reel:
        _cache.update(t=maintenant, facteur=f, taux=taux)
    return f


# ---------- verbes (revue n°8) : plus personne n'écrit ETAT directement ----------

def mettre_en_pause(oui=True):
    ETAT["pause"] = bool(oui)


def en_pause():
    return bool(ETAT["pause"])


def occuper(texte=None):
    """Tâche en cours (None = libre)."""
    ETAT["occupe"] = texte


def marquer_tour(quand=None):
    """Un Tour de décision vient d'avoir lieu (automatique, au démarrage, ou demandé depuis la ville)."""
    ETAT["dernier_cycle"] = float(quand if quand is not None else time.time())


def decider(maintenant, mouvement, autre=None, variation_autre=None):
    """Faut-il un Tour de décision maintenant ? → None ou le tour du planificateur. Note le facteur économie (et le
    dit dans le journal quand il change) ; marque le dernier tour quand un tour est décidé."""
    f = facteur(maintenant)
    if f != ETAT.get("facteur_rythme", 1):
        taux = _cache["taux"] or 0
        journal.info(f"🐢 mode économie : débats de routine toutes les {CONFIG['cycle_minutes'] * f} min "
                     f"({taux:.0%} d'échecs ou de pauses des IA)" if f > 1 else
                     f"🐇 IA de nouveau disponibles : débats toutes les {CONFIG['cycle_minutes']} min")
        ETAT["facteur_rythme"] = f
    tour = planificateur.decider_tour(maintenant, ETAT["dernier_cycle"], CONFIG, mouvement, CONFIG["symbole"],
                                      autre, variation_autre, en_pause=ETAT["pause"], facteur=f)
    if tour:
        marquer_tour(maintenant)
    return tour


def prochain_debat_s(etat=None, maintenant=None):
    """Secondes avant le prochain débat de routine (None si aucun débat encore), facteur économie compris."""
    etat = ETAT if etat is None else etat
    return planificateur.prochain_debat_s(maintenant or time.time(), etat.get("dernier_cycle"), CONFIG,
                                          etat.get("facteur_rythme", 1))


def exporter():
    """L'état du bot lisible par un autre programme (écrit dans le battement de cœur)."""
    return {"pause": bool(ETAT["pause"]), "occupe": ETAT["occupe"], "dernier_cycle": ETAT["dernier_cycle"],
            "facteur_rythme": ETAT.get("facteur_rythme", 1)}
