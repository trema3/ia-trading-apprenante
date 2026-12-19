"""Filtre de MÉTA-ÉTIQUETAGE (étape 20 du 18/12/2026, refait le 19/12/2026 après la recherche « bot auto-apprenant »).

Un petit modèle (régression logistique, Python pur) apprend, sur les Verdicts notés à 72 h (module Résultat), QUAND
suivre le juge : conditions du marché au débat + chance de gain annoncée par le juge → un achat aurait-il gagné ?
Il ne sert QUE de filtre supplémentaire (il peut bloquer un achat, jamais en créer un).

Il s'allume seul quand TOUT est vrai :
1. « apprentissage.actif » = true dans config.json ;
2. au moins 300 Verdicts notés ;
3. en test « marche en avant » (entraîné sur le passé, jugé sur la suite, jamais l'inverse), son score de Brier
   bat celui du taux de réussite simple d'au moins 2 %.
Sinon il ne fait rien.
"""
import json
import math

from . import memoire
from .config import CONFIG

TRADES_MIN = 300  # Verdicts notés (avant le 19/12/2026 : achats fermés, des mois d'attente)
GAIN_BRIER_MIN = 0.02
# « p_juge » (méta-étiquetage, López de Prado) : la chance de gain annoncée par le juge. Le modèle n'apprend pas à
# prédire le marché (le modèle appris montre que ça ne marche pas) mais QUAND il faut suivre le juge.
NUMERIQUES = ("adx", "rsi", "choppiness", "atr_pct", "mfi", "cmf", "desequilibre_carnet", "p_juge")
ETIQUETTES = {"accord": ("haussier", "baissier", "mitige"), "regime": ("haussier", "baissier", "plat", "transition")}
ECHELLE = {"adx": 50, "rsi": 100, "choppiness": 100, "atr_pct": 5, "mfi": 100, "cmf": 1, "desequilibre_carnet": 1, "p_juge": 1}
_cache = {"n": None, "test": None, "w": None}


def vecteur(c):
    c = c or {}
    v = [1.0]  # biais
    for k in NUMERIQUES:
        try:
            v.append(float(c[k]) / ECHELLE[k])
        except (KeyError, TypeError, ValueError):
            v.append(0.0)
    for k, valeurs in ETIQUETTES.items():
        v.extend(1.0 if c.get(k) == x else 0.0 for x in valeurs)
    return v


def _sig(z):
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def entrainer(exemples, tours=400, pas=0.3, l2=0.01):
    """exemples : [(conditions, gagne: bool)] → poids. Descente de gradient avec un peu de régularisation."""
    if not exemples:
        return None
    X = [vecteur(c) for c, _ in exemples]
    y = [1.0 if g else 0.0 for _, g in exemples]
    w = [0.0] * len(X[0])
    n = len(X)
    for _ in range(tours):
        grad = [l2 * wi for wi in w]
        for xi, yi in zip(X, y):
            e = _sig(sum(a * b for a, b in zip(w, xi))) - yi
            for j, xj in enumerate(xi):
                grad[j] += e * xj / n
        w = [wi - pas * g for wi, g in zip(w, grad)]
    return w


def predire(w, c):
    return _sig(sum(a * b for a, b in zip(w, vecteur(c))))


def marche_en_avant(exemples, plis=5):
    """Brier du modèle et du taux simple, en n'utilisant JAMAIS le futur pour prédire le passé."""
    n = len(exemples)
    if n < plis * 20:
        return None
    taille = n // (plis + 1)
    bm = bs = 0.0
    compte = 0
    for k in range(1, plis + 1):
        passe, suite = exemples[:k * taille], exemples[k * taille:(k + 1) * taille]
        w = entrainer(passe)
        taux = sum(1 for _, g in passe if g) / len(passe)
        for c, g in suite:
            y = 1.0 if g else 0.0
            bm += (predire(w, c) - y) ** 2
            bs += (taux - y) ** 2
            compte += 1
    return {"brier_modele": round(bm / compte, 4), "brier_simple": round(bs / compte, 4)}


def exemples_fermes():
    """Recherche du 19/12/2026 : les exemples sont les Verdicts notés à 72 h (module Résultat), dans l'ordre où leur
    résultat est devenu connu : conditions du marché au débat + chance annoncée par le juge → un achat aurait-il gagné ?"""
    from . import registre_debats, resultat
    from .conditions import extraire
    sortie = []
    for x in resultat._notes_utiles():
        c = dict(extraire((registre_debats.contexte(x["debat_id"]) or {}).get("marche") or {}))
        c["p_juge"] = resultat.p_gain_implicite(x["decision"], x["confiance"])
        sortie.append((c, x["r"] > 0))
    return sortie


def _modele_et_test(ex):
    """Entraînement et test « marche en avant » refaits seulement quand de nouveaux exemples arrivent (avant :
    6 entraînements à CHAQUE signal construit)."""
    if _cache["n"] != len(ex):
        _cache.update(n=len(ex), test=marche_en_avant(ex), w=entrainer(ex))
    return _cache["w"], _cache["test"]


def etat():
    ex = exemples_fermes()
    actif_demande = bool((CONFIG.get("apprentissage") or {}).get("actif"))
    e = {"demande_par_utilisateur": actif_demande, "trades": len(ex), "trades_requis": TRADES_MIN, "allume": False}
    if len(ex) < TRADES_MIN:
        e["raison"] = f"{len(ex)}/{TRADES_MIN} trades fermés : trop tôt"
        return e
    _, test = _modele_et_test(ex)
    e["test"] = test
    if not test or test["brier_simple"] - test["brier_modele"] < GAIN_BRIER_MIN:
        e["raison"] = "le modèle ne bat pas le taux de réussite simple en marche en avant"
        return e
    if not actif_demande:
        e["raison"] = "prêt, mais l'utilisateur ne l'a pas allumé (apprentissage.actif)"
        return e
    e["allume"] = True
    return e


def filtre(conditions, seuil=0.45, p_juge=None):
    """→ (autorise: bool, explication). Ne bloque que si le modèle est allumé ET prédit une chance trop faible.
    Il ne peut que BLOQUER un achat, jamais en créer un ni assouplir un garde-fou."""
    e = etat()
    if not e["allume"]:
        return True, ""
    c = dict(conditions or {}, p_juge=p_juge)
    p = predire(_modele_et_test(exemples_fermes())[0], c)
    return (p >= seuil), f"filtre de méta-étiquetage : chance {p:.0%} de suivre le juge avec raison"
