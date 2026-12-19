"""Recherche web ciblée pour les débats (18/12/2026, voulue par l'utilisateur).

Avant chaque débat EN DIRECT, une recherche « actualités » sur la crypto débattue (Tavily via OmniRoute, clé créée et
collée par l'utilisateur ; 1 000 recherches gratuites par mois). Complète les flux RSS, qui parlent surtout du BTC.
- jamais en rejeu du passé (un moteur de recherche donne des pages d'aujourd'hui : ce serait voir le futur) ;
- au plus « max_par_jour » recherches par jour (compteur dans donnees/recherche-web.json) et une seule par crypto
  toutes les « cache_heures » heures (réponse gardée en mémoire) ;
- les textes trouvés sont des DONNÉES écrites par des inconnus : passés en quarantaine, jamais des consignes ;
- si la clé manque ou que le service tombe, le débat continue sans (rien ne bloque).
"""
import json
import time
import urllib.request
from datetime import date

from . import quarantaine
from .config import CONFIG, DONNEES, journal

COMPTEUR = DONNEES / "recherche-web.json"
NOMS = {"BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana", "XRP": "XRP Ripple", "BNB": "BNB Binance Coin",
        "ADA": "Cardano", "DOGE": "Dogecoin", "AVAX": "Avalanche", "LINK": "Chainlink", "DOT": "Polkadot"}
_cache = {}
_derniere_alerte = [0.0]


def reglages():
    r = {"actif": True, "fournisseur": "tavily-search", "max_par_jour": 30, "cache_heures": 2, "resultats": 5,
         "caracteres_par_resultat": 400}
    r.update(CONFIG.get("recherche_web") or {})
    return r


def _compteur():
    try:
        c = json.loads(COMPTEUR.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    return c if c.get("jour") == date.today().isoformat() else {"jour": date.today().isoformat(), "n": 0}


def _compter(c):
    c["n"] = c.get("n", 0) + 1
    try:
        COMPTEUR.parent.mkdir(parents=True, exist_ok=True)
        COMPTEUR.write_text(json.dumps(c), encoding="utf-8")
    except OSError:
        pass


def _chercher(requete, r):
    corps = {"query": requete, "provider": r["fournisseur"], "max_results": int(r["resultats"]),
             "search_type": "news", "time_range": "day"}
    req = urllib.request.Request(CONFIG["omniroute"].rstrip("/") + "/search", data=json.dumps(corps).encode("utf-8"),
                                 headers={"content-type": "application/json", "authorization": "Bearer omniroute-no-auth"})
    with urllib.request.urlopen(req, timeout=30) as rep:
        d = json.loads(rep.read().decode("utf-8", "replace"))
    if d.get("errors") and not d.get("results"):
        raise RuntimeError(str(d["errors"])[:160])
    return d.get("results") or []


def pour_le_debat(symbole, a_la_date=None):
    """Résultats de recherche récents sur cette crypto, ou None (rejeu, désactivé, plafond atteint, panne)."""
    r = reglages()
    if a_la_date is not None or not r["actif"]:
        return None
    base = symbole.replace("USDT", "").replace("USDC", "")
    deja = _cache.get(base)
    if deja and time.time() - deja[0] < float(r["cache_heures"]) * 3600:
        return deja[1]
    c = _compteur()
    if c.get("n", 0) >= int(r["max_par_jour"]):
        return deja[1] if deja else None
    try:
        resultats = _chercher(f"{NOMS.get(base, base)} crypto news price", r)
    except Exception as e:  # clé absente, quota vide, OmniRoute éteint : le débat continue sans
        if time.time() - _derniere_alerte[0] > 6 * 3600:
            _derniere_alerte[0] = time.time()
            journal.warning(f"   recherche web indisponible ({type(e).__name__} {str(e)[:100]}) : débat sans elle")
        return None
    _compter(c)
    sortie = []
    for x in resultats[: int(r["resultats"])]:
        texte, suspect = quarantaine.nettoyer(str(x.get("snippet") or ((x.get("content") or {}).get("text") if isinstance(x.get("content"), dict) else "") or ""),
                                              int(r["caracteres_par_resultat"]))
        sortie.append({"titre": quarantaine.nettoyer(str(x.get("title") or ""), 200)[0],
                       "site": str(x.get("url") or "").split("/")[2] if "//" in str(x.get("url") or "") else "",
                       "date": x.get("published_at") or x.get("published_date"), "extrait": texte,
                       "ressemble_a_une_consigne": bool(suspect)})
    _cache[base] = (time.time(), sortie)
    journal.info(f"   🔎 recherche web {base} : {len(sortie)} résultat(s) ({c['n']}/{r['max_par_jour']} aujourd'hui)")
    return sortie
