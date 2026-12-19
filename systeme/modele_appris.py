"""Modèle appris (18/12/2026, accord de l'utilisateur) : un AVIS CHIFFRÉ de plus pour le juge, qui ne bloque jamais rien.

Ce qu'il apprend : sur 4 ans de bougies 1 h de 10 cryptos, si un achat fait maintenant (stop 3 ATR, objectif 8 ATR,
revente après 72 h, frais compris) finissait gagnant, selon 8 mesures exactes (RSI, variations 24 h et 7 j, écart à la
moyenne 200 jours, volatilité, volume, tendance et variation du BTC). Méthode : régression logistique en numpy (rien à
installer), un point toutes les 6 h (les heures voisines se ressemblent trop).

Honnêteté : à l'entraînement, il est aussi testé sur les 12 derniers mois QU'IL N'A PAS VUS (avec 96 h d'écart pour ne
pas tricher). Le résultat de ce test est donné au juge avec la probabilité : si le modèle ne fait pas mieux que le hasard,
le juge le sait. Réentraînement automatique tous les 30 jours, en arrière-plan. Jamais utilisé dans un rejeu du passé
antérieur à sa date d'entraînement (ce serait voir le futur).
"""
import json
import math
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np

from .config import DONNEES, frais_effectifs_pct, journal

FICHIER = DONNEES / "modele-appris.json"
SYMBOLES = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT")
NOMS = ("rsi", "var24", "var7j", "ecart_moy200j", "volatilite", "volume", "btc_tendance", "btc_var24")
from .types_mesures import SORTIE  # noqa: E402 (sortie des achats mesurés : un seul endroit)
STOP_ATR, OBJ_ATR, HORIZON, PAS, ANS = SORTIE["stop_atr"], SORTIE["objectif_atr"], int(SORTIE["duree_h"]), 6, 4
REENTRAINER_JOURS = 30
_verrou = threading.Lock()
_en_cours = {"actif": False}


def _rsi(c, n=14):
    c = np.asarray(c, float)
    d = np.diff(c, prepend=c[0])
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    au, ad, out = 0.0, 0.0, np.full(len(c), np.nan)
    for i in range(1, len(c)):
        au, ad = (au * (n - 1) + up[i]) / n, (ad * (n - 1) + dn[i]) / n
        if i >= n:
            out[i] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
    return out


def _ema(x, n):
    k, e, out = 2 / (n + 1), None, np.full(len(x), np.nan)
    for i, v in enumerate(x):
        e = v if e is None else v * k + e * (1 - k)
        if i >= n - 1:
            out[i] = e
    return out


def _atr(h, l, c, n=14):
    tr = np.maximum(h - l, np.maximum(abs(h - np.roll(c, 1)), abs(l - np.roll(c, 1))))
    tr[0] = h[0] - l[0]
    out, a = np.full(len(c), np.nan), None
    for i in range(len(c)):
        a = tr[i] if a is None else (a * (n - 1) + tr[i]) / n
        if i >= n:
            out[i] = a
    return out


def _tableau(bougies):
    return {k: np.array([float(x[k]) for x in bougies]) for k in ("o", "h", "l", "c", "v")} | \
        {"fin": np.array([int(x["fin"]) for x in bougies])}


def mesures(b, btc):
    """→ matrice (une ligne par bougie) des 8 mesures, alignées sur le BTC par l'heure de clôture. NaN si incomplet."""
    c, v = b["c"], b["v"]
    ema200j, atr, rsi = _ema(c, 200 * 24), _atr(b["h"], b["l"], c), _rsi(c)
    vmoy = np.convolve(v, np.ones(48) / 48, mode="full")[:len(v)]
    def var(n):
        out = np.full(len(c), np.nan)
        out[n:] = c[n:] / c[:-n] - 1
        return out
    pos = {t: i for i, t in enumerate(btc["fin"])}
    j = np.array([pos.get(t, -1) for t in b["fin"]])
    bc, be = btc["c"], _ema(btc["c"], 200 * 24)
    bv = np.full(len(bc), np.nan)
    bv[24:] = bc[24:] / bc[:-24] - 1
    ok = j >= 0
    jj = np.maximum(j, 0)
    X = np.column_stack([rsi / 100, var(24), var(168), c / ema200j - 1, atr / c,
                         np.log(np.maximum(v, 1e-9) / np.maximum(vmoy, 1e-9)),
                         np.where(ok, bc[jj] / be[jj] - 1, np.nan), np.where(ok, bv[jj], np.nan)])
    return X, atr


def _resultats(b, atr, frais_cote):
    """R de l'achat de référence lancé à chaque bougie (NaN si l'avenir n'est pas encore connu). Prudence : si stop et
    objectif tombent dans la même bougie, on compte le stop."""
    from .resultat import r_sur_bougies_1h
    c, h, l = b["c"], b["h"], b["l"]
    r = np.full(len(c), np.nan)
    for i in range(0, len(c) - HORIZON, PAS):
        if not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        # revue n°8 : le même calcul (Sortie mesurée, règle de frais unique) que le module Résultat
        v = r_sur_bougies_1h(h, l, c, i, atr[i], frais_cote)
        if v is not None:
            r[i] = v
    return r


class _Logistique:
    def __init__(self, d=None):
        self.d = d

    def entrainer(self, X, y, l2=1.0, iterations=3000, pas=0.1):
        m, sd = X.mean(0), X.std(0) + 1e-9
        Z, w, b0 = (X - m) / sd, np.zeros(X.shape[1]), 0.0
        for _ in range(iterations):
            p = 1 / (1 + np.exp(-(Z @ w + b0)))
            g = p - y
            w -= pas * (Z.T @ g / len(y) + l2 * w / len(y))
            b0 -= pas * g.mean()
        self.d = {"moyenne": m.tolist(), "ecart": sd.tolist(), "poids": w.tolist(), "biais": b0}
        return self

    def proba(self, X):
        d = self.d
        z = ((np.atleast_2d(X) - np.array(d["moyenne"])) / np.array(d["ecart"])) @ np.array(d["poids"]) + d["biais"]
        return 1 / (1 + np.exp(-z))


def entrainer(donnees=None, maintenant_ms=None):
    """Entraîne et enregistre le modèle. « donnees » : {symbole: liste de bougies 1 h} (sinon téléchargées : ~4 ans)."""
    from . import marche
    fin = maintenant_ms or int(time.time() * 1000)
    if donnees is None:
        debut = fin - ANS * 365 * 24 * 3600 * 1000
        donnees = {}
        for s in SYMBOLES:
            try:
                donnees[s] = [x for x in marche.bougies_depuis(s, debut, "1h", fin_ms=fin - 1) if x["fin"] < fin]
            except Exception as e:
                journal.warning(f"   modèle appris : {s} indisponible ({str(e)[:80]})")
    btc = _tableau(donnees["BTCUSDT"])
    frais = frais_effectifs_pct()
    Xs, Rs, Ts = [], [], []
    for s, bg in donnees.items():
        if len(bg) < 200 * 24 + 200:
            continue
        b = _tableau(bg)
        X, atr = mesures(b, btc)
        r = _resultats(b, atr, frais)
        ok = np.isfinite(r) & np.all(np.isfinite(X), axis=1)
        Xs.append(X[ok]); Rs.append(r[ok]); Ts.append(b["fin"][ok])
    X, R, T = np.vstack(Xs), np.concatenate(Rs), np.concatenate(Ts)
    # Test honnête : 12 derniers mois jamais vus, 96 h d'écart.
    coupure = fin - 365 * 24 * 3600 * 1000
    app, test = T < coupure - 96 * 3600 * 1000, T >= coupure
    verif = {"cas_appris": int(app.sum()), "cas_testes": int(test.sum())}
    if app.sum() > 500 and test.sum() > 200:
        m = _Logistique().entrainer(X[app], (R[app] > 0).astype(float))
        p = m.proba(X[test])
        haut = p >= np.quantile(p, 0.8)
        verif |= {"r_moyen_tous": round(float(R[test].mean()), 3),
                  "r_moyen_20pct_meilleurs": round(float(R[test][haut].mean()), 3),
                  "r_moyen_20pct_pires": round(float(R[test][p <= np.quantile(p, 0.2)].mean()), 3),
                  "gagnants_pct_reels": round(100 * float((R[test] > 0).mean()), 1),
                  "proba_moyenne_predite": round(100 * float(p.mean()), 1)}
        verif["utile"] = bool(verif["r_moyen_20pct_meilleurs"] > verif["r_moyen_tous"] + 0.05
                              and verif["r_moyen_20pct_meilleurs"] > verif["r_moyen_20pct_pires"])
    final = _Logistique().entrainer(X, (R > 0).astype(float))
    contenu = {"entraine_le": datetime.fromtimestamp(fin / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "donnees_jusqu_a_ms": int(fin), "cas": int(len(R)), "gagnants_pct": round(100 * float((R > 0).mean()), 1),
               "r_moyen": round(float(R.mean()), 3), "mesures": list(NOMS), "verification_12_mois": verif,
               "achat_de_reference": f"stop {STOP_ATR} ATR, objectif {OBJ_ATR} ATR, revente après {HORIZON} h, frais compris",
               "modele": final.d}
    FICHIER.write_text(json.dumps(contenu, ensure_ascii=False, indent=1), encoding="utf-8")
    journal.info(f"🧠 modèle appris entraîné : {len(R)} cas, test 12 mois {verif}")
    return contenu


def _charger():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _entrainer_en_fond():
    with _verrou:
        if _en_cours["actif"]:
            return
        _en_cours["actif"] = True

    def tache():
        try:
            entrainer()
        except Exception as e:
            journal.warning(f"   modèle appris : entraînement impossible ({type(e).__name__} {str(e)[:120]})")
        finally:
            _en_cours["actif"] = False
    threading.Thread(target=tache, daemon=True, name="modele-appris").start()


def avis(bougies, bougies_btc, a_la_date=None, auto=True):
    """Avis pour le débat : probabilité de gain de l'achat de référence MAINTENANT, comparée à la moyenne."""
    m = _charger()
    vieux = not m or datetime.now(timezone.utc) - datetime.fromisoformat(m["entraine_le"].replace("Z", "+00:00")) \
        > timedelta(days=REENTRAINER_JOURS)
    if vieux and auto:
        _entrainer_en_fond()
    if not m:
        return {"indisponible": "premier entraînement en cours (quelques minutes)"}
    if a_la_date is not None and a_la_date.timestamp() * 1000 < m["donnees_jusqu_a_ms"]:
        return {"indisponible": "rejeu antérieur à l'entraînement du modèle (il connaîtrait la suite)"}
    b, btc = _tableau(bougies), _tableau(bougies_btc)
    X, _ = mesures(b, btc)
    x = X[-1]
    if not np.all(np.isfinite(x)):
        return {"indisponible": "pas assez d'historique pour les 8 mesures"}
    p = float(_Logistique(m["modele"]).proba(x)[0])
    v = m.get("verification_12_mois") or {}
    utile = v.get("utile")
    return {
        "probabilite_gain_pct": round(100 * p, 1),
        "moyenne_historique_pct": m["gagnants_pct"],
        "achat_de_reference": m["achat_de_reference"],
        "verification_12_mois_jamais_vus": v,
        "lecture": (f"Le modèle appris estime {100 * p:.0f} % de chances de gain pour un achat maintenant "
                    f"(moyenne historique {m['gagnants_pct']:.0f} %). "
                    + ("Sur 12 mois jamais vus, ses 20 % de meilleurs choix ont fait mieux que la moyenne : avis utile, "
                       "mais seulement un indice parmi d'autres." if utile else
                       "ATTENTION : sur 12 mois jamais vus, il n'a PAS fait nettement mieux que la moyenne : avis faible, "
                       "à ne pas suivre seul.")),
        "entraine_le": m["entraine_le"],
    }
