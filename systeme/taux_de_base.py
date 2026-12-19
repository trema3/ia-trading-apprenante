"""Taux de base (18/12/2026) : dans les situations PASSÉES qui ressemblent à celle d'aujourd'hui, qu'aurait donné un achat ?

Pourquoi : rejoué sur 9 vraies hausses, le débat a dit ATTENDRE 9 fois. Les IA voient des indicateurs, mais aucun chiffre
qui dise si acheter dans ce genre de situation rapportait. Ce module le mesure sur environ un an de bougies 1 h gratuites.

Situation = RSI 14 en 1 h (5 tranches) × prix au-dessus / en dessous de l'EMA 200 en 1 h × variation sur 24 h (5 tranches).
Achat de référence (changé le 18/12/2026 soir) : entrée à la clôture, stop à 3 ATR, pas d'objectif fixe, revente après
72 h, frais compris. C'est la sortie qui a un avantage mesuré (recherche du 18/12) et celle des achats Testnet. Avant :
stop 1,5 ATR / objectif 3 ATR / 48 h → le stop si serré que les frais coûtaient ~0,4 R par achat : TOUTES les situations
sortaient perdantes et le juge disait ATTENDRE à chaque débat (analyse du 18/12 : biais de mesure, pas de vraie info). Une heure sur trois est gardée (les
heures voisines se ressemblent trop). Sans futur : seules les bougies CLÔTURÉES avant la date sont lues.
"""
import time
from datetime import timedelta

from . import marche
from .config import frais_effectifs_pct, maintenant

from .types_mesures import SORTIE  # sortie des achats mesurés : un seul endroit
JOURS = 400
HORIZON = int(SORTIE["duree_h"])
STOP_ATR = SORTIE["stop_atr"]
PAS = 3
_cache = {}


def _rsi(c, n=14):
    out, gain, perte = [None] * len(c), 0.0, 0.0
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]
        g, p = max(d, 0), max(-d, 0)
        if i <= n:
            gain, perte = gain + g / n, perte + p / n
            if i == n:
                out[i] = 100 - 100 / (1 + gain / perte) if perte else 100.0
        else:
            gain, perte = (gain * (n - 1) + g) / n, (perte * (n - 1) + p) / n
            out[i] = 100 - 100 / (1 + gain / perte) if perte else 100.0
    return out


def _ema(c, n):
    out, k, e = [None] * len(c), 2 / (n + 1), None
    for i, x in enumerate(c):
        e = x if e is None else x * k + e * (1 - k)
        out[i] = e if i >= n - 1 else None
    return out


def _atr(b, n=14):
    out, a = [None] * len(b), None
    for i in range(1, len(b)):
        tr = max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]), abs(b[i]["l"] - b[i - 1]["c"]))
        a = tr if a is None else (a * (n - 1) + tr) / n
        out[i] = a if i >= n else None
    return out


def _tranche(x, bornes):
    return sum(x >= b for b in bornes)


def situations(b):
    """→ liste (par bougie) de (tranche RSI, au-dessus EMA200, tranche variation 24 h) ou None."""
    c = [x["c"] for x in b]
    rsi, ema, out = _rsi(c), _ema(c, 200), []
    for i in range(len(b)):
        if rsi[i] is None or ema[i] is None or i < 24:
            out.append(None)
            continue
        var24 = 100 * (c[i] / c[i - 24] - 1)
        out.append((_tranche(rsi[i], (30, 45, 55, 70)), c[i] > ema[i], _tranche(var24, (-5, -2, 2, 5))))
    return out


def mesurer(b, frais_pct=None):
    """Statistiques de l'achat de référence pour la situation de la DERNIÈRE bougie de b (toutes clôturées)."""
    frais_pct = frais_effectifs_pct() if frais_pct is None else frais_pct
    if len(b) < 300:
        return {"indisponible": "pas assez d'historique"}
    sit, atr = situations(b), _atr(b)
    actuelle = sit[-1]
    if actuelle is None:
        return {"indisponible": "situation actuelle incalculable"}
    tous, pareils, proches = [], [], []
    # revue n°8 : même calcul que le module Résultat (Sortie mesurée complète : stop, OBJECTIF et durée ; règle de
    # frais unique). Avant : stop seul, sans objectif, et frais approchés.
    from .resultat import r_sur_bougies_1h
    hauts, bas, clos = [x["h"] for x in b], [x["l"] for x in b], [x["c"] for x in b]
    for i in range(250, len(b) - HORIZON - 1, PAS):
        if sit[i] is None or not atr[i]:
            continue
        r = r_sur_bougies_1h(hauts, bas, clos, i, atr[i], frais_pct)
        if r is None:
            continue
        tous.append(r)
        if sit[i] == actuelle:
            pareils.append(r)
        if sit[i][:2] == actuelle[:2]:
            proches.append(r)

    def stats(liste):
        if not liste:
            return {"cas": 0}
        return {"cas": len(liste), "gagnants_pct": round(100 * sum(r > 0 for r in liste) / len(liste)),
                "r_moyen": round(sum(liste) / len(liste), 3)}

    rsi_txt = ["< 30", "30-45", "45-55", "55-70", "> 70"][actuelle[0]]
    var_txt = ["< -5 %", "-5 à -2 %", "-2 à +2 %", "+2 à +5 %", "> +5 %"][actuelle[2]]
    base = stats(pareils) if len(pareils) >= 30 else stats(proches)
    # 19/12/2026 : -0,02 R sur 180 cas était lu « DÉFAVORABLE » ; c'est zéro aux erreurs de mesure près → NEUTRE
    # entre -0,05 et +0,15 R.
    avantage = None if base["cas"] < 30 else ("oui" if base["r_moyen"] >= 0.15 else "non" if base["r_moyen"] <= -0.05 else "faible")
    return {
        "situation": f"RSI 1h {rsi_txt}, prix {'au-dessus' if actuelle[1] else 'en dessous'} de l'EMA 200 1h, variation 24h {var_txt}",
        "achat_de_reference": "stop 3 ATR, pas d'objectif fixe, revente après 72 h, frais compris (sortie des achats mesurés)",
        "situations_pareilles": stats(pareils), "situations_proches_sans_variation_24h": stats(proches),
        "toutes_les_heures": stats(tous),
        "base_retenue": "situations_pareilles" if len(pareils) >= 30 else "situations_proches_sans_variation_24h",
        "avantage": avantage,
        "lecture": lecture(avantage, base),
    }


def lecture(avantage, base):
    """19/12/2026 (bilan) : la conclusion est écrite par le code, pas laissée au juge. Le juge lisait
    « 27 % de gagnants, +0,41 R » comme défavorable : avec un stop à 3 ATR sans objectif fixe, peu de
    gagnants est normal ; seul le R moyen (frais compris) dit si acheter a rapporté."""
    if avantage is None:
        return f"PAS DE CONCLUSION : trop peu de situations pareilles ({base.get('cas', 0)} cas, il en faut 30)."
    chiffres = (f"dans {base['cas']} situations pareilles, acheter a rapporté {base['r_moyen']:+.2f} R en moyenne, frais compris "
                f"({base['gagnants_pct']} % de gagnants)")
    if avantage == "oui":
        return (f"FAVORABLE : {chiffres}. Le faible pourcentage de gagnants est NORMAL avec cette sortie (on perd souvent un peu, "
                "on gagne rarement mais beaucoup) : ce n'est PAS un argument contre l'achat. Attendre demande un fait baissier précis et nouveau.")
    if avantage == "faible":
        return f"NEUTRE : {chiffres}. Avantage trop petit pour peser dans un sens ou dans l'autre."
    return f"DÉFAVORABLE : {chiffres}. Un achat demande une raison précise qui rend aujourd'hui meilleur que ces cas passés."


# Types d'achat MESURÉS le 18/12/2026 : 15 entrées × 4 sorties testées sur 10 cryptos, 4 ans de bougies 1 h
# (12/2022 → 12/2026), frais compris, appris avant le 01/08/2025 puis vérifiés APRÈS (période jamais vue).
# Seuls ces deux-là restent gagnants hors échantillon sur plusieurs cryptos ; les 13 autres (RSI bas, Bollinger,
# croisements de moyennes, cassure 48 h, momentum…) perdent une fois les frais comptés.
TYPES_MESURES = {
    "rebond_capitulation": {
        "quand": "la crypto a chuté d'au moins 10 % en 24 h",
        "sortie_mesuree": "stop à 3 ATR, pas d'objectif fixe, revente après 72 h",
        "r_moyen": 0.15, "r_moyen_periode_jamais_vue": 0.22, "gagnants_pct": 53, "cas": 490,
        "cryptos_gagnantes_periode_jamais_vue": "9 sur 10",
        "frais_max_par_cote_pct": 0.5, "remarque": "reste gagnant même avec des frais de 0,5 % par côté ; plus la chute est forte (≥ 12-15 %), meilleur c'est",
    },
    "cassure_7j_btc_haussier": {
        "quand": "BTC au-dessus de sa moyenne 200 jours ET la crypto casse son plus haut des 7 derniers jours",
        "sortie_mesuree": "stop à 3 ATR, pas d'objectif fixe, revente après 72 à 96 h",
        "r_moyen": 0.13, "r_moyen_periode_jamais_vue": 0.21, "gagnants_pct": 40, "cas": 960,
        "cryptos_gagnantes_periode_jamais_vue": "7 sur 10",
        "frais_max_par_cote_pct": 0.25, "remarque": "gagnant chaque année 2023-2026, mais PERDANT si les frais dépassent 0,25 % par côté",
    },
}


def types_d_achat(b, b_btc=None, frais_pct=None):
    """Lesquels des types d'achat mesurés sont présents sur la DERNIÈRE bougie clôturée ? (calcul exact, sans IA)"""
    frais_cote = frais_effectifs_pct() if frais_pct is None else frais_pct  # par côté
    actifs = []
    if len(b) >= 170:
        c, h = [x["c"] for x in b], [x["h"] for x in b]
        var24 = 100 * (c[-1] / c[-25] - 1)
        if var24 <= -10:
            actifs.append({"type": "rebond_capitulation", "detail": f"chute de {var24:.1f} % en 24 h"})
        btc = b_btc if b_btc is not None else b
        ema_btc = _ema([x["c"] for x in btc], 200 * 24)[-1] if len(btc) >= 200 * 24 else None
        haut7 = max(h[-169:-1])
        if ema_btc and btc[-1]["c"] > ema_btc and c[-1] > haut7:
            actifs.append({"type": "cassure_7j_btc_haussier", "detail": f"clôture {c[-1]} > plus haut 7 j {haut7}"})
    for a in actifs:
        m = TYPES_MESURES[a["type"]]
        a["mesure"] = m
        a["valable_avec_tes_frais"] = frais_cote <= m["frais_max_par_cote_pct"]
    return {
        "actifs": actifs,
        "lecture": ("AUCUN type d'achat à avantage mesuré n'est présent maintenant : un achat serait un pari sans avantage prouvé."
                    if not actifs else "Type d'achat à avantage MESURÉ présent : c'est le genre de moment où acheter a rapporté "
                    "en moyenne (frais compris), y compris sur une période jamais vue. Utilise la sortie mesurée."),
    }


def _bougies(symbole, fin):
    fin_ms = int(fin.timestamp() * 1000)
    b = marche.bougies_depuis(symbole, (fin - timedelta(days=JOURS)).timestamp() * 1000, "1h", fin_ms=fin_ms - 1)
    return [x for x in b if x["fin"] < fin_ms]  # sans futur : seulement les bougies clôturées


def pour_le_debat(symbole, a_la_date=None):
    fin = a_la_date or maintenant()
    cle = (symbole, fin.strftime("%Y-%m-%d %H") if a_la_date else int(time.time() // 3600))
    if cle not in _cache:
        b = _bougies(symbole, fin)
        if len(_cache) > 50:
            _cache.clear()
        r = mesurer(b)
        b_btc = b
        try:
            b_btc = b if symbole == "BTCUSDT" else _bougies("BTCUSDT", fin)
            r["types_d_achat"] = types_d_achat(b, b_btc)
        except Exception as e:  # une panne ici ne bloque jamais le débat
            r["types_d_achat"] = {"indisponible": f"{type(e).__name__} {str(e)[:100]}"}
        try:  # 18/12/2026 : avis chiffré du modèle appris (n'est jamais un blocage)
            from . import modele_appris
            avis = modele_appris.avis(b, b_btc, a_la_date)
            # revue n°8 : un modèle qui ne bat pas le hasard en test n'occupe plus de place dans le dossier du juge
            if (avis.get("verification_12_mois_jamais_vus") or {}).get("utile") is not False:
                r["modele_appris"] = avis
        except Exception as e:
            r["modele_appris"] = {"indisponible": f"{type(e).__name__} {str(e)[:100]}"}
        _cache[cle] = r
    return _cache[cle]
