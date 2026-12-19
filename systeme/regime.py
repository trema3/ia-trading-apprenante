"""État du marché (« régime ») — étape 5, rubrique 1 de la Méthode (Q10, 17/12/2026).

Règles simples, sans IA ni modèle caché (HMM) :
- tendance  = ADX(14) ≥ adx_tendance ET (ADX en hausse sur 3 bougies OU ADX ≥ adx_fort) ET efficacité de Kaufman(20) ≥ ker_tendance ;
  le sens vient de EMA20/EMA50 et de la pente de l'EMA20 (sinon « transition ») ;
- plat      = ADX ≤ adx_plat OU efficacité < ker_plat ; sinon « transition » ;
- volatilité = rang (percentile) de l'ATR% parmi les bougies PASSÉES (500 max) : « haute » au-dessus de vol_haute,
  retour à « normale » seulement sous vol_retour (bande tampon).
- Zone tampon : l'état ne change qu'après `confirmation` bougies d'accord.
Seulement des bougies clôturées : la bougie en cours n'est jamais utilisée (pas de regard vers le futur).
Le régime ÉTIQUETTE les souvenirs et les débats ; il ne décide jamais seul d'un trade.
"""

REGLAGES = {"adx_tendance": 22, "adx_plat": 18, "adx_hausse_bougies": 3, "adx_fort": 40, "ker_tendance": 0.30, "ker_plat": 0.20,
            "vol_haute": 85, "vol_retour": 80, "confirmation": 2, "fenetre_volatilite": 500, "historique_etats": 48}


def _wilder(valeurs, n):
    """Moyenne lissée de Wilder ; None tant qu'il n'y a pas n valeurs."""
    sortie, m = [], None
    for i, v in enumerate(valeurs):
        if i + 1 < n:
            sortie.append(None)
        elif i + 1 == n:
            m = sum(valeurs[:n]) / n
            sortie.append(m)
        else:
            m = (m * (n - 1) + v) / n
            sortie.append(m)
    return sortie


def serie_adx(b, n=14):
    """ADX de Wilder pour chaque bougie (None au début)."""
    if len(b) < 2:
        return [None] * len(b)
    tr, plus, moins = [0.0], [0.0], [0.0]
    for i in range(1, len(b)):
        h, l, pc = b[i]["h"], b[i]["l"], b[i - 1]["c"]
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
        haut, bas = h - b[i - 1]["h"], b[i - 1]["l"] - l
        plus.append(haut if haut > bas and haut > 0 else 0.0)
        moins.append(bas if bas > haut and bas > 0 else 0.0)
    atr_, p_, m_ = _wilder(tr[1:], n), _wilder(plus[1:], n), _wilder(moins[1:], n)
    dx = []
    for a, p, m in zip(atr_, p_, m_):
        if a is None or a == 0:
            dx.append(None)
            continue
        dip, dim = 100 * p / a, 100 * m / a
        dx.append(0.0 if dip + dim == 0 else 100 * abs(dip - dim) / (dip + dim))
    valides = [x for x in dx if x is not None]
    lisse = _wilder(valides, n)
    sortie = [None] * (len(dx) - len(valides)) + lisse
    return [None] + sortie


def efficacite(closes, n=20):
    """Indice d'efficacité de Kaufman : déplacement net / chemin parcouru, entre 0 et 1."""
    if len(closes) <= n:
        return None
    chemin = sum(abs(closes[i] - closes[i - 1]) for i in range(len(closes) - n, len(closes)))
    return abs(closes[-1] - closes[-1 - n]) / chemin if chemin else 0.0


def _ema_serie(valeurs, n):
    k, sortie, e = 2 / (n + 1), [], None
    for i, v in enumerate(valeurs):
        if i + 1 < n:
            sortie.append(None)
        elif i + 1 == n:
            e = sum(valeurs[:n]) / n
            sortie.append(e)
        else:
            e = v * k + e * (1 - k)
            sortie.append(e)
    return sortie


def _atr_pct_serie(b, n=14):
    tr = [b[0]["h"] - b[0]["l"]] + [max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]), abs(b[i]["l"] - b[i - 1]["c"]))
                                    for i in range(1, len(b))]
    a = _wilder(tr, n)
    return [None if x is None or not b[i]["c"] else 100 * x / b[i]["c"] for i, x in enumerate(a)]


def _brut(i, adx, ema20, ema50, closes, r):
    """État brut à la bougie i (seulement les données jusqu'à i)."""
    a = adx[i]
    if a is None or ema50[i] is None or i < 20:
        return "inconnu"
    ker = efficacite(closes[: i + 1])
    j = i - r["adx_hausse_bougies"]
    # ADX en hausse, OU déjà très fort (une tendance mûre et régulière fait plafonner l'ADX : elle reste une tendance).
    monte = a >= r["adx_fort"] or (j >= 0 and adx[j] is not None and a > adx[j])
    if a >= r["adx_tendance"] and monte and ker is not None and ker >= r["ker_tendance"]:
        pente = ema20[i] - ema20[i - 1] if ema20[i - 1] is not None else 0
        if ema20[i] > ema50[i] and pente > 0:
            return "haussier"
        if ema20[i] < ema50[i] and pente < 0:
            return "baissier"
        return "transition"
    if a <= r["adx_plat"] or (ker is not None and ker < r["ker_plat"]):
        return "plat"
    return "transition"


def calculer(h1, reglages=None, bougie_en_cours=True):
    """Régime à partir des bougies 1 h. Si `bougie_en_cours`, la dernière (pas finie) est ignorée."""
    r = dict(REGLAGES, **(reglages or {}))
    b = h1[:-1] if bougie_en_cours else list(h1)
    if len(b) < 60:
        return {"etat": "inconnu", "volatilite": "inconnue", "raison": f"pas assez de bougies ({len(b)})"}
    closes = [x["c"] for x in b]
    adx, ema20, ema50, atrp = serie_adx(b), _ema_serie(closes, 20), _ema_serie(closes, 50), _atr_pct_serie(b)
    debut = max(1, len(b) - r["historique_etats"])
    etat, candidat, compte = None, None, 0
    vol, fenetre = "normale", r["fenetre_volatilite"]
    rang = None
    for i in range(debut, len(b)):
        brut = _brut(i, adx, ema20, ema50, closes, r)
        if etat is None:
            etat = brut
        elif brut != etat:
            compte = compte + 1 if brut == candidat else 1
            candidat = brut
            if compte >= r["confirmation"]:
                etat, candidat, compte = brut, None, 0
        else:
            candidat, compte = None, 0
        passes = [x for x in atrp[max(0, i - fenetre): i] if x is not None]
        if atrp[i] is not None and len(passes) >= 50:
            rang = 100 * sum(1 for x in passes if x < atrp[i]) / len(passes)
            if vol == "haute" and rang < r["vol_retour"]:
                vol = "normale"
            elif vol != "haute" and rang > r["vol_haute"]:
                vol = "haute"
    dernier = len(b) - 1
    return {
        "etat": etat,
        "volatilite": vol,
        "adx14": round(adx[dernier], 1) if adx[dernier] is not None else None,
        "efficacite20": round(efficacite(closes), 3) if efficacite(closes) is not None else None,
        "rang_volatilite": round(rang) if rang is not None else None,
        "note": "étiquette seulement : ne décide jamais seule d'un trade",
    }
