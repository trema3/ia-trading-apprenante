"""Vue des placements (18/12/2026) : courbe du capital fictif, comparaison « acheter et garder », chaque placement,
et les bougies de chaque crypto avec les débats et les placements posés dessus. Lecture seule."""
import json
import time
from datetime import datetime, timezone

from . import memoire
from . import registre_signaux as registre
from . import registre_debats
from .config import CONFIG

_cache = {}


def _en_cache(cle, duree_s, calcul):
    t, v = _cache.get(cle, (0, None))
    if time.time() - t > duree_s or v is None:
        v = calcul()
        _cache[cle] = (time.time(), v)
    return v


def _ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def symboles():
    return list(CONFIG.get("symboles") or [CONFIG["symbole"]])


def bougies(symbole, intervalle="1h", limite=168):
    if symbole not in symboles() or intervalle not in ("15m", "1h", "4h", "1d"):
        raise ValueError("crypto ou unité refusée")
    from .marche import bougies as b

    def calcul():
        return [{"t": x["t"], "o": x["o"], "h": x["h"], "l": x["l"], "c": x["c"]}
                for x in b(symbole, intervalle, min(int(limite), 500))]
    return _en_cache(("b", symbole, intervalle, limite), 60, calcul)


def _nombre(x):
    try:
        return float(x) if x is not None and x != "" else None
    except (TypeError, ValueError):
        return None


def _placements():
    sortie = []
    for r in registre.achats():
        try:
            s = json.loads(r["json"] or "{}")
        except ValueError:
            s = {}
        # Le signal écrit ses nombres en texte (« 46831.35 », pas de flottant arrondi) : on les relit en nombres.
        entree = _nombre((s.get("entree") or {}).get("prix"))
        stop, objectif = _nombre(s.get("stop_loss")), _nombre(s.get("take_profit"))
        quantite = _nombre((s.get("taille") or {}).get("quantite"))
        risque = quantite * (entree - stop) if all(isinstance(x, (int, float)) for x in (quantite, entree, stop)) else None
        gain = round(r["resultat_r"] * risque, 2) if r["resultat_r"] is not None and risque else None
        sortie.append({"id": r["id"], "symbole": r["symbole"], "cree_le": r["cree_le"], "statut": r["statut"],
                       "entree": entree, "prix_entree_reel": r["prix_entree_reel"], "stop": stop, "objectif": objectif,
                       "quantite": quantite, "montant": round(quantite * entree, 2) if quantite and entree else None,
                       "risque_usdt": round(risque, 2) if risque else None, "rempli_le": r["rempli_le"],
                       "cloture_le": r["cloture_le"], "resultat_r": r["resultat_r"], "gain_usdt": gain, "note": r["note"],
                       "confiance": s.get("confiance"), "esperance_r": s.get("esperance_r")})
    return sortie


def _courbe(placements, capital0, debut):
    points, capital, sommet, creux = [{"t": _ms(debut), "v": capital0}], capital0, capital0, 0.0
    for p in sorted((p for p in placements if p["gain_usdt"] is not None and p["cloture_le"]), key=lambda p: p["cloture_le"]):
        capital += p["gain_usdt"]
        sommet = max(sommet, capital)
        creux = max(creux, (sommet - capital) / sommet * 100)
        points.append({"t": _ms(p["cloture_le"]), "v": round(capital, 2), "id": p["id"]})
    points.append({"t": int(time.time() * 1000), "v": round(capital, 2)})
    return points, round(creux, 2)


def _reference(debut_ms, capital0):
    """Acheter et garder du BTC au même moment, avec le même capital."""
    def calcul():
        from .marche import bougies as b
        jours = max(2, min(500, int((time.time() * 1000 - debut_ms) / 86_400_000) + 2))
        bs = [x for x in b("BTCUSDT", "1d", jours) if x["t"] + 86_400_000 > debut_ms]
        if not bs:
            return []
        p0 = bs[0]["o"]
        return [{"t": max(x["t"], debut_ms), "v": round(capital0 * x["c"] / p0, 2)} for x in bs]
    try:
        return _en_cache(("ref", debut_ms), 600, calcul)
    except Exception:
        return []


def donnees():
    capital0 = float(CONFIG.get("capital_fictif_usdt", 10000))
    pl = _placements()
    debut = (pl[0]["cree_le"] if pl else None) or registre_debats.premiere_date() \
        or datetime.now(timezone.utc).isoformat()
    courbe, creux = _courbe(pl, capital0, debut)
    fermes = [p for p in pl if p["resultat_r"] is not None]
    gagnants = [p for p in fermes if p["resultat_r"] > 0]
    ref = _reference(_ms(debut), capital0)
    final = courbe[-1]["v"]
    debats = [{"id": d["id"], "t": _ms(d["cree_le"]), "symbole": d["symbole"],
               "decision": d["decision"], "confiance": d["confiance"]}
              for d in registre_debats.recents(300)]
    return {
        "capital_depart": capital0, "debut": debut, "symboles": symboles(),
        "stats": {"placements": len(pl), "fermes": len(fermes), "en_cours": sum(p["statut"] in ("EN_ATTENTE", "EN_COURS") for p in pl),
                  "gagnants": len(gagnants), "reussite_pct": round(100 * len(gagnants) / len(fermes), 1) if fermes else None,
                  "total_r": round(sum(p["resultat_r"] for p in fermes), 2),
                  "gain_usdt": round(final - capital0, 2), "gain_pct": round(100 * (final / capital0 - 1), 2),
                  "baisse_max_pct": creux,
                  "meilleur_r": max((p["resultat_r"] for p in fermes), default=None),
                  "pire_r": min((p["resultat_r"] for p in fermes), default=None),
                  "acheter_garder_pct": round(100 * (ref[-1]["v"] / capital0 - 1), 2) if ref else None,
                  "debats": len(debats), "achats_proposes": sum(d["decision"] == "ACHAT" for d in debats)},
        "courbe": courbe, "reference": ref, "placements": list(reversed(pl)), "debats": debats,
    }
