"""Conditions de marché d'une décision, et ce qu'on en apprend (étape 17, 17/12/2026).

Idées reprises de qrak/LLM_trader (licence MIT, src/trading/vector_memory*.py, brain_condition_stats, brain_exit_profiles,
learning_evidence_guard) ; code réécrit ici.
- extraire() : la « photo » des conditions (ADX, RSI, choppiness, ATR %, MFI, CMF, accord des unités, régime, carnet) ;
- correspondance() : part des conditions identiques entre deux moments (None si moins de 4 sont comparables) ;
- stats_par_condition() : réussite et R moyen des achats fermés, par tranche d'indicateur ;
- stop_appris() : distance de stop (en ATR) qui a le mieux marché, pondérée par l'âge (demi-vie 30 j) ;
- apprenable() : on n'apprend JAMAIS d'un trade dont le prix d'exécution n'a pas été vérifié (argent réel).
"""
import json
from datetime import timedelta

from . import memoire
from . import registre_signaux as registre
from .config import depuis_iso, iso, maintenant

# (clé, tolérance) : deux valeurs « correspondent » si leur écart est sous la tolérance.
TOLERANCES = {"adx": 5, "rsi": 10, "choppiness": 10, "mfi": 10, "cmf": 0.1, "desequilibre_carnet": 0.2}


def extraire(marche):
    """Conditions à partir de la photo du marché (étapes 5, 14, 15). Les absentes sont simplement omises."""
    m = marche or {}
    i1 = ((m.get("indicateurs") or {}).get("1h") or {})
    c = {
        "adx": (i1.get("adx") or {}).get("adx"),
        "rsi": i1.get("rsi14"),
        "choppiness": i1.get("choppiness"),
        "atr_pct": m.get("atr14_1h_pct"),
        "mfi": i1.get("mfi14"),
        "cmf": i1.get("cmf20"),
        "accord": (m.get("accord_unites_de_temps") or {}).get("accord"),
        "regime": (m.get("regime") or {}).get("etat"),
        "desequilibre_carnet": (m.get("carnet_ordres") or {}).get("desequilibre_1pct"),
    }
    return {k: v for k, v in c.items() if v is not None}


def correspondance(a, b, minimum=4):
    """Part (0-1) des conditions comparables qui correspondent. None si moins de « minimum » comparables."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return None
    vus = ok = 0
    for k in set(a) & set(b):
        x, y = a[k], b[k]
        if k in TOLERANCES:
            try:
                ok += abs(float(x) - float(y)) <= TOLERANCES[k]
            except (TypeError, ValueError):
                continue
        elif k == "atr_pct":  # même « échelle » de volatilité : rapport sous 1,5
            try:
                x, y = float(x), float(y)
                ok += x > 0 and y > 0 and max(x, y) / min(x, y) <= 1.5
            except (TypeError, ValueError):
                continue
        else:  # étiquettes (accord, régime)
            ok += x == y
        vus += 1
    return round(ok / vus, 3) if vus >= minimum else None


def tranches(c):
    """Étiquettes lisibles pour les statistiques."""
    t = {}
    if "adx" in c:
        t["adx"] = "<20" if c["adx"] < 20 else "20-30" if c["adx"] < 30 else ">30"
    if "rsi" in c:
        t["rsi"] = "<30" if c["rsi"] < 30 else ">70" if c["rsi"] > 70 else "30-70"
    if "choppiness" in c:
        t["choppiness"] = "tendance(<38)" if c["choppiness"] < 38.2 else "sans_direction(>62)" if c["choppiness"] > 61.8 else "entre"
    for k in ("accord", "regime"):
        if k in c:
            t[k] = c[k]
    return t


def _fermes(avant=None):
    sortie = []
    for s in registre.achats_avec_resultat(avant):
        try:
            j = json.loads(s["json"] or "{}")
        except ValueError:
            continue
        if apprenable(j):
            sortie.append((s["cree_le"], j, float(s["resultat_r"])))
    return sortie


def stats_par_condition(avant=None, minimum=5):
    """{condition: {tranche: {n, gagnants_pct, r_moyen}}} — seulement les tranches avec au moins « minimum » trades."""
    stats = {}
    for _, j, r in _fermes(avant):
        for k, v in tranches(j.get("conditions") or {}).items():
            s = stats.setdefault(k, {}).setdefault(v, {"n": 0, "g": 0, "r": 0.0})
            s["n"] += 1
            s["g"] += r > 0
            s["r"] += r
    return {k: {v: {"n": s["n"], "gagnants_pct": round(100 * s["g"] / s["n"]), "r_moyen": round(s["r"] / s["n"], 2)}
                for v, s in d.items() if s["n"] >= minimum} for k, d in stats.items() if any(s["n"] >= minimum for s in d.values())}


SEAUX_STOP = [(0.5, 1.0), (1.0, 1.5), (1.5, 2.0), (2.0, 3.01)]


def stop_appris(avant=None, demi_vie_j=30, n_effectif_min=8):
    """Distance de stop (en ATR, entre 0,5 et 3) dont le R moyen pondéré par l'âge est le meilleur, si l'échantillon
    effectif (Kish : (Σw)²/Σw²) est assez grand. Les trades futurs (après « avant ») ne comptent jamais. → float ou None."""
    quand = depuis_iso(avant) if avant else maintenant()
    seaux = {s: [] for s in SEAUX_STOP}
    for cree, j, r in _fermes(avant):
        try:
            entree, stop, atr = float(j["entree"]["prix"]), float(j["stop_loss"]), float(j.get("atr14_1h") or 0)
            age = (quand - depuis_iso(cree)).total_seconds() / 86400
        except (KeyError, TypeError, ValueError):
            continue
        if atr <= 0 or age < 0:
            continue
        d = (entree - stop) / atr
        for s in SEAUX_STOP:
            if s[0] <= d < s[1]:
                seaux[s].append((0.5 ** (age / demi_vie_j), r))
    meilleurs = []
    for s, obs in seaux.items():
        sw, sw2 = sum(w for w, _ in obs), sum(w * w for w, _ in obs)
        if sw2 and sw * sw / sw2 >= n_effectif_min:
            meilleurs.append((sum(w * r for w, r in obs) / sw, s))
    if not meilleurs:
        return None
    r_moy, (bas, haut) = max(meilleurs)
    return round((bas + min(haut, 3.0)) / 2, 2) if r_moy > 0 else None


def apprenable(signal):
    """Argent fictif : prix simulés sur les vraies bougies → apprenable. Ordre réel : seulement si le prix rempli a été
    vérifié (étape 19). Un trade marqué « non vérifié » est compté en comptabilité mais n'enseigne rien."""
    ex = (signal or {}).get("execution")
    return not isinstance(ex, dict) or bool(ex.get("prix_verifie"))


def pour_le_debat(avant=None):
    sortie = {}
    s = stats_par_condition(avant)
    if s:
        sortie["statistiques_par_condition"] = s
    st = stop_appris(avant)
    if st:
        sortie["stop_appris_atr"] = st
    return sortie
