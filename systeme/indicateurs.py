"""Indicateurs techniques, niveaux, divergences, figures et accord des unités de temps (étape 14, 17/12/2026).

Liste et définitions reprises de qrak/LLM_trader (licence MIT, src/indicators/*, src/analyzer/pattern_engine) ;
code réécrit ici en Python pur (aucune dépendance). Fonctions PURES : mêmes bougies → mêmes valeurs, et
uniquement les bougies passées (aucune fuite du futur). Une série renvoie None tant qu'elle n'a pas assez d'historique.
Bougies : dicts {t, o, h, l, c, v}.
"""
import math


# ---------- outils de base ----------

def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(x, n):
    out = [None] * len(x)
    if len(x) < n:
        return out
    k, e = 2 / (n + 1), sum(x[:n]) / n
    out[n - 1] = e
    for i in range(n, len(x)):
        e = x[i] * k + e * (1 - k)
        out[i] = e
    return out


def _ema_trous(x, n):
    """EMA d'une série qui commence par des None."""
    debut = next((i for i, v in enumerate(x) if v is not None), len(x))
    return [None] * debut + ema(x[debut:], n)


def wilder(x, n):
    out = [None] * len(x)
    if len(x) < n:
        return out
    m = sum(x[:n]) / n
    out[n - 1] = m
    for i in range(n, len(x)):
        m = (m * (n - 1) + x[i]) / n
        out[i] = m
    return out


def ecart_type(x, n):
    out = [None] * len(x)
    for i in range(n - 1, len(x)):
        f = x[i - n + 1:i + 1]
        m = sum(f) / n
        out[i] = math.sqrt(sum((v - m) ** 2 for v in f) / n)
    return out


def vrai_range(b):
    return [b[0]["h"] - b[0]["l"]] + [max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]), abs(b[i]["l"] - b[i - 1]["c"]))
                                      for i in range(1, len(b))]


def atr(b, n=14):
    tr = vrai_range(b)
    return [None] + wilder(tr[1:], n) if len(b) > 1 else [None] * len(b)


# ---------- momentum ----------

def rsi(c, n=14):
    if len(c) <= n:
        return [None] * len(c)
    g = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    p = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    mg, mp = wilder(g, n), wilder(p, n)
    return [None] + [None if a is None else (50.0 if a == 0 and b == 0 else 100.0 if b == 0 else 100 - 100 / (1 + a / b))
                     for a, b in zip(mg, mp)]


def rmi(c, n=14, elan=5):
    """RSI calculé sur la variation à « elan » bougies (elan=1 → RSI)."""
    if len(c) <= n + elan:
        return [None] * len(c)
    g = [max(c[i] - c[i - elan], 0) for i in range(elan, len(c))]
    p = [max(c[i - elan] - c[i], 0) for i in range(elan, len(c))]
    mg, mp = wilder(g, n), wilder(p, n)
    return [None] * elan + [None if a is None else (50.0 if a == 0 and b == 0 else 100.0 if b == 0 else 100 - 100 / (1 + a / b))
                            for a, b in zip(mg, mp)]


def macd(c, rapide=12, lente=26, signal=9):
    er, el = ema(c, rapide), ema(c, lente)
    ligne = [None if a is None or b is None else a - b for a, b in zip(er, el)]
    sig = _ema_trous(ligne, signal)
    return ligne, sig, [None if a is None or b is None else a - b for a, b in zip(ligne, sig)]


def ppo(c, rapide=12, lente=26):
    er, el = ema(c, rapide), ema(c, lente)
    return [None if a is None or not b else 100 * (a - b) / b for a, b in zip(er, el)]


# ---------- volatilité / canaux ----------

def bollinger(c, n=20, k=2.0):
    m, sd = sma(c, n), ecart_type(c, n)
    haut = [None if a is None else a + k * s for a, s in zip(m, sd)]
    bas = [None if a is None else a - k * s for a, s in zip(m, sd)]
    return haut, m, bas


def keltner(b, n=20, k=2.0, n_atr=None):
    c = [x["c"] for x in b]
    m, a = ema(c, n), atr(b, n_atr or n)
    return ([None if x is None or y is None else x + k * y for x, y in zip(m, a)], m,
            [None if x is None or y is None else x - k * y for x, y in zip(m, a)])


def donchian(b, n=20):
    haut, bas = [None] * len(b), [None] * len(b)
    for i in range(n - 1, len(b)):
        f = b[i - n + 1:i + 1]
        haut[i], bas[i] = max(x["h"] for x in f), min(x["l"] for x in f)
    return haut, bas


def chandelier(b, n=22, k=3.0):
    """Sortie Chandelier : plus haut de n bougies − k ATR (stop d'un achat) et plus bas + k ATR (stop d'une vente)."""
    haut, bas = donchian(b, n)
    a = atr(b, n)
    return ([None if h is None or x is None else h - k * x for h, x in zip(haut, a)],
            [None if l is None or x is None else l + k * x for l, x in zip(bas, a)])


def squeeze_ttm(b, n=20):
    """Squeeze TTM : Bollinger (2 écarts-types) entièrement DANS Keltner (1,5 ATR de Wilder) → marché comprimé."""
    c = [x["c"] for x in b]
    bh, _, bb = bollinger(c, n, 2.0)
    kh, _, kb = keltner(b, n, 1.5)
    return [None if None in (w, x, y, z) else (w < y and x > z) for w, x, y, z in zip(bh, bb, kh, kb)]


def choppiness(b, n=14):
    """Indice de « marché qui tourne en rond » : > 61,8 = sans direction, < 38,2 = tendance."""
    tr = vrai_range(b)
    out = [None] * len(b)
    for i in range(n, len(b)):
        haut = max(x["h"] for x in b[i - n + 1:i + 1])
        bas = min(x["l"] for x in b[i - n + 1:i + 1])
        if haut > bas:
            out[i] = 100 * math.log10(sum(tr[i - n + 1:i + 1]) / (haut - bas)) / math.log10(n)
    return out


def ichimoku(b, t=9, k=26, s=52):
    def milieu(n, i):
        f = b[i - n + 1:i + 1]
        return (max(x["h"] for x in f) + min(x["l"] for x in f)) / 2
    i = len(b) - 1
    if len(b) < k:
        return None
    tenkan, kijun = milieu(t, i), milieu(k, i)
    # Le nuage affiché AUJOURD'HUI a été calculé il y a k bougies (pas de futur).
    j = i - k
    a = (milieu(t, j) + milieu(k, j)) / 2 if j >= k - 1 else None
    sb = milieu(s, j) if j >= s - 1 else None
    return {"tenkan": tenkan, "kijun": kijun, "nuage_a": a, "nuage_b": sb}


# ---------- volume ----------

def obv(b):
    out, v = [0.0], 0.0
    for i in range(1, len(b)):
        v += b[i]["v"] if b[i]["c"] > b[i - 1]["c"] else -b[i]["v"] if b[i]["c"] < b[i - 1]["c"] else 0
        out.append(v)
    return out


def mfi(b, n=14):
    tp = [(x["h"] + x["l"] + x["c"]) / 3 for x in b]
    out = [None] * len(b)
    for i in range(n, len(b)):
        pos = sum(tp[j] * b[j]["v"] for j in range(i - n + 1, i + 1) if tp[j] > tp[j - 1])
        neg = sum(tp[j] * b[j]["v"] for j in range(i - n + 1, i + 1) if tp[j] < tp[j - 1])
        out[i] = 50.0 if pos == neg == 0 else 100.0 if neg == 0 else 100 - 100 / (1 + pos / neg)
    return out


def cmf(b, n=20):
    mfv = [((x["c"] - x["l"]) - (x["h"] - x["c"])) / (x["h"] - x["l"]) * x["v"] if x["h"] > x["l"] else 0.0 for x in b]
    out = [None] * len(b)
    for i in range(n - 1, len(b)):
        vol = sum(x["v"] for x in b[i - n + 1:i + 1])
        out[i] = sum(mfv[i - n + 1:i + 1]) / vol if vol else None  # fenêtre sans volume : pas de valeur
    return out


# ---------- tendance (ADX) ----------

def adx(b, n=14):
    """→ (+DI, −DI, ADX) au lissage de Wilder."""
    pdm, mdm = [0.0], [0.0]
    for i in range(1, len(b)):
        up, down = b[i]["h"] - b[i - 1]["h"], b[i - 1]["l"] - b[i]["l"]
        pdm.append(up if up > down and up > 0 else 0.0)
        mdm.append(down if down > up and down > 0 else 0.0)
    tr = vrai_range(b)
    a, p, m = wilder(tr[1:], n), wilder(pdm[1:], n), wilder(mdm[1:], n)
    pdi = [None] + [None if x is None or not y else 100 * x / y for x, y in zip(p, a)]
    mdi = [None] + [None if x is None or not y else 100 * x / y for x, y in zip(m, a)]
    dx = [None if x is None or y is None else (100 * abs(x - y) / (x + y) if x + y else 0.0) for x, y in zip(pdi, mdi)]
    return pdi, mdi, _wilder_trous(dx, n)


def _wilder_trous(x, n):
    debut = next((i for i, v in enumerate(x) if v is not None), len(x))
    return [None] * debut + wilder(x[debut:], n)


# ---------- niveaux, divergences, figures ----------

def pivots(b, fenetre=5):
    """Sommets et creux confirmés (fenetre bougies de chaque côté) : (indice, prix, 'haut'|'bas')."""
    out = []
    for i in range(fenetre, len(b) - fenetre):
        f = b[i - fenetre:i + fenetre + 1]
        if b[i]["h"] == max(x["h"] for x in f):
            out.append((i, b[i]["h"], "haut"))
        if b[i]["l"] == min(x["l"] for x in f):
            out.append((i, b[i]["l"], "bas"))
    return out


def niveaux(b, fenetre=5, max_niveaux=4):
    """Supports et résistances : pivots regroupés à moins de 0,5 ATR ; « touches » = nombre de pivots du groupe,
    « reteste » = le niveau a changé de rôle (résistance devenue support ou l'inverse)."""
    if len(b) < 2 * fenetre + 15:
        return {"supports": [], "resistances": []}
    a = next((x for x in reversed(atr(b)) if x), None) or (b[-1]["c"] * 0.01)
    groupes = []
    for i, prix, sorte in pivots(b, fenetre):
        g = next((g for g in groupes if abs(g["prix"] - prix) <= 0.5 * a), None)
        if g:
            g["prix"] = (g["prix"] * g["touches"] + prix) / (g["touches"] + 1)
            g["touches"] += 1
            g["sortes"].add(sorte)
            g["dernier"] = max(g["dernier"], i)
        else:
            groupes.append({"prix": prix, "touches": 1, "sortes": {sorte}, "dernier": i})
    prix = b[-1]["c"]

    def fiche(g):
        return {"prix": round(g["prix"], 6), "touches": g["touches"], "reteste": len(g["sortes"]) == 2,
                "distance_pct": round(100 * (g["prix"] / prix - 1), 2), "age_bougies": len(b) - 1 - g["dernier"]}
    force = lambda g: g["touches"] + (1 if len(g["sortes"]) == 2 else 0)
    sup = sorted([g for g in groupes if g["prix"] < prix], key=lambda g: (-force(g), prix - g["prix"]))[:max_niveaux]
    res = sorted([g for g in groupes if g["prix"] > prix], key=lambda g: (-force(g), g["prix"] - prix))[:max_niveaux]
    return {"supports": sorted(map(fiche, sup), key=lambda x: -x["prix"]), "resistances": sorted(map(fiche, res), key=lambda x: x["prix"])}


def divergences(b, serie, fenetre=5, nom="rsi"):
    """Divergence classique entre les 2 derniers pivots : prix plus haut + indicateur plus bas (baissière) ou
    prix plus bas + indicateur plus haut (haussière). Jamais sur une valeur d'indicateur absente."""
    out = []
    pv = pivots(b, fenetre)
    for sorte, sens in (("haut", "baissiere"), ("bas", "haussiere")):
        p = [x for x in pv if x[2] == sorte and serie[x[0]] is not None][-2:]
        if len(p) == 2:
            (i1, p1, _), (i2, p2, _) = p
            if (sorte == "haut" and p2 > p1 and serie[i2] < serie[i1]) or (sorte == "bas" and p2 < p1 and serie[i2] > serie[i1]):
                out.append({"type": sens, "indicateur": nom, "age_bougies": len(b) - 1 - i2})
    return out


def figures(b, fenetre=5):
    """Quelques figures simples et vérifiables, avec une note de qualité (0-1) et leur âge.
    Note : les figures sont peu fiables seules ; le débat les reçoit comme indice, pas comme ordre."""
    out = []
    if len(b) < 30:
        return out
    a = next((x for x in reversed(atr(b)) if x), None) or b[-1]["c"] * 0.01
    pv = pivots(b, fenetre)
    hauts = [x for x in pv if x[2] == "haut"][-3:]
    bas = [x for x in pv if x[2] == "bas"][-3:]
    if len(hauts) >= 2 and abs(hauts[-1][1] - hauts[-2][1]) <= 0.3 * a and hauts[-1][0] - hauts[-2][0] >= 2 * fenetre:
        out.append({"figure": "double_sommet", "sens": "baissier", "qualite": round(1 - abs(hauts[-1][1] - hauts[-2][1]) / (0.3 * a), 2) * 0.6 + 0.2,
                    "age_bougies": len(b) - 1 - hauts[-1][0]})
    if len(bas) >= 2 and abs(bas[-1][1] - bas[-2][1]) <= 0.3 * a and bas[-1][0] - bas[-2][0] >= 2 * fenetre:
        out.append({"figure": "double_creux", "sens": "haussier", "qualite": round(1 - abs(bas[-1][1] - bas[-2][1]) / (0.3 * a), 2) * 0.6 + 0.2,
                    "age_bougies": len(b) - 1 - bas[-1][0]})
    if len(hauts) >= 3 and len(bas) >= 3:
        if hauts[-1][1] > hauts[-2][1] > hauts[-3][1] and bas[-1][1] > bas[-2][1] > bas[-3][1]:
            out.append({"figure": "sommets_et_creux_montants", "sens": "haussier", "qualite": 0.7, "age_bougies": len(b) - 1 - max(hauts[-1][0], bas[-1][0])})
        if hauts[-1][1] < hauts[-2][1] < hauts[-3][1] and bas[-1][1] < bas[-2][1] < bas[-3][1]:
            out.append({"figure": "sommets_et_creux_descendants", "sens": "baissier", "qualite": 0.7, "age_bougies": len(b) - 1 - max(hauts[-1][0], bas[-1][0])})
    x, y = b[-2], b[-1]  # avalement sur les 2 dernières bougies FERMÉES (l'appelant retire la bougie en cours)
    corps_x, corps_y = abs(x["c"] - x["o"]), abs(y["c"] - y["o"])
    if corps_y > corps_x > 0 and corps_y > 0.5 * a:
        if x["c"] < x["o"] and y["c"] > y["o"] and y["c"] >= x["o"] and y["o"] <= x["c"]:
            out.append({"figure": "avalement_haussier", "sens": "haussier", "qualite": round(min(1.0, corps_y / a) * 0.6, 2), "age_bougies": 0})
        if x["c"] > x["o"] and y["c"] < y["o"] and y["c"] <= x["o"] and y["o"] >= x["c"]:
            out.append({"figure": "avalement_baissier", "sens": "baissier", "qualite": round(min(1.0, corps_y / a) * 0.6, 2), "age_bougies": 0})
    return out


# ---------- résumé pour le débat ----------

def _d(x, n=2):
    return None if x is None else round(x, n)


def _dernier(s):
    return s[-1] if s else None


def direction(b):
    """+1 haussier, −1 baissier, 0 sans avis : EMA20 vs EMA50 ET +DI vs −DI doivent être d'accord."""
    if len(b) < 60:
        return 0
    c = [x["c"] for x in b]
    e20, e50 = _dernier(ema(c, 20)), _dernier(ema(c, 50))
    pdi, mdi, _ = adx(b)
    if None in (e20, e50, pdi[-1], mdi[-1]):
        return 0
    if e20 > e50 and pdi[-1] > mdi[-1]:
        return 1
    if e20 < e50 and pdi[-1] < mdi[-1]:
        return -1
    return 0


def accord_unites(par_unite):
    """par_unite : {"15min": bougies, "1h": ..., "1j": ...} → directions et accord global."""
    d = {u: direction(b) for u, b in par_unite.items()}
    v = [x for x in d.values() if x]
    accord = "haussier" if v and all(x == 1 for x in v) and len(v) == len(d) else \
             "baissier" if v and all(x == -1 for x in v) and len(v) == len(d) else "mitige"
    return {"directions": {u: {1: "haussier", -1: "baissier", 0: "neutre"}[x] for u, x in d.items()}, "accord": accord}


def resume(b, prix=None):
    """Toutes les valeurs utiles à la DERNIÈRE bougie (fermée) d'une unité de temps, compactes."""
    if len(b) < 60:
        return {"insuffisant": f"{len(b)} bougies"}
    c = [x["c"] for x in b]
    prix = prix or c[-1]
    ml, ms, mh = macd(c)
    bh, bm, bb = bollinger(c)
    kh, _, kb = keltner(b)
    dh, db = donchian(b)
    ch_long, ch_court = chandelier(b)
    pdi, mdi, ax = adx(b)
    o = obv(b)
    ich = ichimoku(b)
    r = rsi(c)
    out = {
        "rsi14": _d(r[-1]), "rmi14": _d(_dernier(rmi(c))),
        "macd": {"ligne": _d(ml[-1], 4), "signal": _d(ms[-1], 4), "histogramme": _d(mh[-1], 4),
                 "croisement": None if None in (mh[-1], mh[-2]) else ("haussier" if mh[-2] <= 0 < mh[-1] else "baissier" if mh[-2] >= 0 > mh[-1] else None)},
        "ppo_pct": _d(_dernier(ppo(c))),
        "bollinger": None if bh[-1] is None else {"pct_b": _d((prix - bb[-1]) / (bh[-1] - bb[-1]) if bh[-1] > bb[-1] else 0.5),
                                                  "largeur_pct": _d(100 * (bh[-1] - bb[-1]) / bm[-1])},
        "keltner": None if kh[-1] is None else {"position": "au-dessus" if prix > kh[-1] else "en-dessous" if prix < kb[-1] else "dedans"},
        "squeeze_ttm": _dernier(squeeze_ttm(b)),
        "donchian_20": None if dh[-1] is None else {"haut": dh[-1], "bas": db[-1]},
        "chandelier": {"stop_achat": _d(ch_long[-1], 6), "stop_vente": _d(ch_court[-1], 6)},
        "adx": {"adx": _d(ax[-1]), "plus_di": _d(pdi[-1]), "moins_di": _d(mdi[-1])},
        "choppiness": _d(_dernier(choppiness(b))),
        "mfi14": _d(_dernier(mfi(b))), "cmf20": _d(_dernier(cmf(b)), 3),
        "obv_pente_20": None if len(o) < 21 else ("monte" if o[-1] > o[-21] else "baisse" if o[-1] < o[-21] else "plat"),
        "ichimoku": None if not ich or ich["nuage_a"] is None or ich["nuage_b"] is None else {
            "prix_vs_nuage": "au-dessus" if prix > max(ich["nuage_a"], ich["nuage_b"]) else "en-dessous" if prix < min(ich["nuage_a"], ich["nuage_b"]) else "dedans",
            "tenkan_vs_kijun": "haussier" if ich["tenkan"] > ich["kijun"] else "baissier"},
        "divergences": divergences(b, r, nom="rsi") + divergences(b, ml, nom="macd"),
        "figures": figures(b),
        "niveaux": niveaux(b),
    }
    return out
