"""Données de marché Binance : flux temps réel (WebSocket) + bougies et règles du symbole (REST).

Uniquement les adresses publiques « market data » de Binance : aucune clé, aucun compte, aucun ordre (les ordres validés par l'humain sont dans ordres.py).

instantane(..., a_la_date=...) reconstruit la photo du marché telle qu'elle était à une date passée,
SANS aucune donnée postérieure : c'est ce qui permet de rejouer le passé honnêtement.
"""
import asyncio
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from decimal import Decimal

from . import evenements
from .config import journal

REST = "https://data-api.binance.vision/api/v3"
WS = "wss://data-stream.binance.vision/stream?streams={s}@kline_1m/{s}@bookTicker/{s}@aggTrade"


class ErreurMarche(Exception):
    pass


def _get(chemin, params, timeout=20):
    url = REST + chemin + "?" + urllib.parse.urlencode(params)
    requete = urllib.request.Request(url, headers={"user-agent": "orchestrateur-local"})
    for essai in range(2):
        try:
            with urllib.request.urlopen(requete, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ErreurMarche(f"Binance a refusé la demande (HTTP {e.code}) : {e.read().decode('utf-8', 'replace')[:160]}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
            if essai:
                raise ErreurMarche(f"données de marché Binance injoignables : {e}") from None
            time.sleep(1.5)


def bougies(symbole, intervalle, limite=500, debut_ms=None, fin_ms=None):
    params = {"symbol": symbole, "interval": intervalle, "limit": limite}
    if debut_ms is not None:
        params["startTime"] = int(debut_ms)
    if fin_ms is not None:
        params["endTime"] = int(fin_ms)
    return [
        {"t": k[0], "o": float(k[1]), "h": float(k[2]), "l": float(k[3]), "c": float(k[4]), "v": float(k[5]), "fin": k[6]}
        for k in _get("/klines", params)
    ]


def bougies_depuis(symbole, debut_ms, intervalle="1m", fin_ms=None):
    """Toutes les bougies depuis une date, jusqu'à fin_ms si elle est donnée (plusieurs appels si besoin)."""
    resultat, curseur = [], int(debut_ms)
    while True:
        lot = bougies(symbole, intervalle, 1000, debut_ms=curseur, fin_ms=fin_ms)
        resultat += lot
        if len(lot) < 1000:
            return resultat
        curseur = lot[-1]["t"] + 1
        time.sleep(0.2)


_regles_cache = {}


def regles(symbole):
    """Pas de prix, pas de quantité et montant minimum imposés par Binance pour ce symbole."""
    if symbole not in _regles_cache:
        info = _get("/exchangeInfo", {"symbol": symbole})["symbols"][0]
        f = {x["filterType"]: x for x in info["filters"]}
        notional = f.get("NOTIONAL") or f.get("MIN_NOTIONAL") or {}
        _regles_cache[symbole] = {
            "pas_prix": Decimal(f["PRICE_FILTER"]["tickSize"]).normalize(),
            "pas_quantite": Decimal(f["LOT_SIZE"]["stepSize"]).normalize(),
            "quantite_min": Decimal(f["LOT_SIZE"]["minQty"]),
            "montant_min": Decimal(notional.get("minNotional", "5")),
            "actif_base": info["baseAsset"], "actif_cote": info["quoteAsset"], "statut": info.get("status"),
        }
    return _regles_cache[symbole]


# ---------- indicateurs ----------

def ema(valeurs, n):
    if len(valeurs) < n:
        return None
    k = 2 / (n + 1)
    e = sum(valeurs[:n]) / n
    for v in valeurs[n:]:
        e = v * k + e * (1 - k)
    return e


def rsi(valeurs, n=14):
    if len(valeurs) <= n:
        return None
    gains = [max(valeurs[i] - valeurs[i - 1], 0) for i in range(1, len(valeurs))]
    pertes = [max(valeurs[i - 1] - valeurs[i], 0) for i in range(1, len(valeurs))]
    g, p = sum(gains[:n]) / n, sum(pertes[:n]) / n
    for i in range(n, len(gains)):
        g = (g * (n - 1) + gains[i]) / n
        p = (p * (n - 1) + pertes[i]) / n
    return 100.0 if p == 0 else 100 - 100 / (1 + g / p)


def atr(b, n=14):
    if len(b) <= n:
        return None
    tr = [max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]), abs(b[i]["l"] - b[i - 1]["c"])) for i in range(1, len(b))]
    a = sum(tr[:n]) / n
    for x in tr[n:]:
        a = (a * (n - 1) + x) / n
    return a


def _var(actuel, ancien):
    return round(100 * (actuel / ancien - 1), 2) if ancien else None


def photo(symbole, h1, m15, j1, prix, heure_utc, flux=None):
    """Calcule la photo du marché à partir des bougies (la dernière de chaque liste est la bougie en cours).

    Fonction pure : tous les indicateurs sont calculés ici, pas par l'IA.
    """
    if len(h1) < 30 or len(m15) < 16 or len(j1) < 2 or not prix:
        raise ErreurMarche(f"pas assez d'historique pour {symbole} ({len(h1)} bougies 1 h, {len(m15)} bougies 15 min)")
    c1 = [b["c"] for b in h1]
    c15 = [b["c"] for b in m15]
    cj = [b["c"] for b in j1]
    vol_24h = sum(b["v"] for b in h1[-24:])
    vol_moy_24h = sum(b["v"] for b in h1[-24 * 8 : -24]) / 7 if len(h1) >= 24 * 8 else None
    a = atr(h1)

    def arrondi(x):
        return round(x, 2) if x is not None else None

    def il_y_a(liste, n):
        return liste[-n]["c"] if len(liste) >= n else None

    return {
        "symbole": symbole,
        "heure_utc": heure_utc,
        "prix": prix,
        "achat_vente": {"meilleur_achat": flux.bid, "meilleure_vente": flux.ask} if flux and flux.bid else None,
        "variation_pct": {"15min": _var(prix, il_y_a(m15, 2)), "1h": _var(prix, il_y_a(h1, 2)), "4h": _var(prix, il_y_a(h1, 5)),
                          "24h": _var(prix, il_y_a(h1, 25)), "7j": _var(prix, il_y_a(h1, 169))},
        "plus_haut_bas": {"24h": [max(b["h"] for b in h1[-24:]), min(b["l"] for b in h1[-24:])],
                          "7j": [max(b["h"] for b in h1[-168:]), min(b["l"] for b in h1[-168:])],
                          "30j": [max(b["h"] for b in j1[-30:]), min(b["l"] for b in j1[-30:])]},
        "tendance_1h": {"ema20": arrondi(ema(c1, 20)), "ema50": arrondi(ema(c1, 50)), "ema200": arrondi(ema(c1, 200))},
        "tendance_jour": {"ema20": arrondi(ema(cj, 20)), "ema50": arrondi(ema(cj, 50))},
        "rsi14": {"15min": arrondi(rsi(c15)), "1h": arrondi(rsi(c1)), "jour": arrondi(rsi(cj))},
        "atr14_1h": arrondi(a),
        "atr14_1h_pct": round(100 * a / prix, 2) if a else None,
        "volume_24h_vs_moyenne_7j": round(vol_24h / vol_moy_24h, 2) if vol_moy_24h else None,
        "dernieres_bougies_1h": [{"o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]} for b in h1[-6:]],
        "regime": _regime(h1),
        **_indicateurs(h1, m15, j1, prix),
    }


def regrouper(b, heures=4):
    """Bougies 1 h → bougies de « heures » heures, alignées sur l'heure UTC (00h, 04h, ...). Seulement des groupes complets."""
    pas, groupes = heures * 3_600_000, {}
    for x in b:
        groupes.setdefault(x["t"] // pas, []).append(x)
    return [{"t": k * pas, "o": g[0]["o"], "h": max(y["h"] for y in g), "l": min(y["l"] for y in g), "c": g[-1]["c"],
             "v": sum(y["v"] for y in g)} for k, g in sorted(groupes.items()) if len(g) == heures]


def _indicateurs(h1, m15, j1, prix):
    """Étape 14 : indicateurs sur les bougies FERMÉES seulement (la dernière de chaque liste est en cours)."""
    from . import indicateurs as I
    try:
        h1f, m15f, j1f = h1[:-1], m15[:-1], j1[:-1]
        h4 = regrouper(h1f, 4)
        return {"indicateurs": {"1h": I.resume(h1f, prix), "4h": I.resume(h4, prix), "jour": I.resume(j1f, prix)},
                "accord_unites_de_temps": I.accord_unites({"15min": m15f, "1h": h1f, "4h": h4, "jour": j1f})}
    except Exception as e:  # un indicateur en panne n'empêche jamais la photo du marché
        return {"indicateurs": {"erreur": f"{type(e).__name__} {str(e)[:120]}"}}


def _regime(h1):
    """État du marché (étape 5) ; jamais bloquant : en cas de souci, « inconnu »."""
    from systeme import regime
    try:
        from systeme.config import CONFIG
        reglages = CONFIG.get("regime")
    except Exception:
        reglages = None
    try:
        return regime.calculer(h1, reglages)
    except Exception as e:
        return {"etat": "inconnu", "volatilite": "inconnue", "raison": f"{type(e).__name__}"}


def sans_futur(h1, m15, j1, ts_ms):
    """Ne garde que les bougies CLÔTURÉES avant ts_ms, puis recrée les bougies « en cours » sans futur.

    L'API renvoie la bougie en cours à la date demandée : son plus haut, son plus bas et sa clôture
    contiennent le futur. On la retire, et la bougie du jour est refaite avec les bougies 1 h déjà finies.
    """
    h1 = [b for b in h1 if b["fin"] < ts_ms]
    m15 = [b for b in m15 if b["fin"] < ts_ms]
    j1 = [b for b in j1 if b["fin"] < ts_ms]
    if not h1:
        raise ErreurMarche("aucune bougie avant cette date")
    prix = h1[-1]["c"]
    courante = {"t": ts_ms, "o": prix, "h": prix, "l": prix, "c": prix, "v": 0.0, "fin": ts_ms}
    debut_jour = ts_ms - ts_ms % 86_400_000
    du_jour = [b for b in h1 if b["t"] >= debut_jour]
    if du_jour:
        j1.append({"t": debut_jour, "o": du_jour[0]["o"], "h": max(b["h"] for b in du_jour), "l": min(b["l"] for b in du_jour),
                   "c": prix, "v": sum(b["v"] for b in du_jour), "fin": ts_ms})
    else:
        j1.append(dict(courante))
    return h1 + [dict(courante)], m15 + [dict(courante)], j1, prix


def instantane(symbole, flux=None, a_la_date=None):
    """Photo complète du marché, maintenant ou à une date passée (datetime UTC, heure pleine)."""
    if a_la_date is None:
        h1 = bougies(symbole, "1h", 500)
        m15 = bougies(symbole, "15m", 200)
        j1 = bougies(symbole, "1d", 120)
        if not m15:
            raise ErreurMarche(f"aucune bougie reçue pour {symbole}")
        prix = flux.prix if flux and flux.prix and flux.symbole == symbole else m15[-1]["c"]
        p = photo(symbole, h1, m15, j1, prix, time.strftime("%Y-%m-%d %H:%M", time.gmtime()),
                  flux if flux and flux.symbole == symbole else None)
        # Étape 15 : carnet d'ordres et pression acheteuse — en direct seulement (pas d'historique gratuit fiable)
        try:
            p["carnet_ordres"] = carnet(symbole, prix)
        except Exception as e:
            p["carnet_ordres"] = {"indisponible": type(e).__name__}
        if flux and flux.symbole == symbole:
            p["pression_transactions"] = {"5min": flux.pression(5), "30min": flux.pression(30)}
        return p
    ts = int(a_la_date.timestamp() * 1000)
    h1, m15, j1, prix = sans_futur(bougies(symbole, "1h", 500, fin_ms=ts - 1), bougies(symbole, "15m", 200, fin_ms=ts - 1),
                                   bougies(symbole, "1d", 120, fin_ms=ts - 1), ts)
    return photo(symbole, h1, m15, j1, prix, time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts / 1000)))


def resume_carnet(offres, demandes, prix, bande_pct=1.0):
    """offres = [(prix, quantité)] côté acheteurs (bids), demandes = côté vendeurs (asks). Fonction pure."""
    if not offres or not demandes:
        return None
    meilleur_achat, meilleure_vente = offres[0][0], demandes[0][0]
    bas, haut = prix * (1 - bande_pct / 100), prix * (1 + bande_pct / 100)
    vol_a = sum(p * q for p, q in offres if p >= bas)
    vol_v = sum(p * q for p, q in demandes if p <= haut)
    mur_a = max(offres, key=lambda x: x[0] * x[1])
    mur_v = max(demandes, key=lambda x: x[0] * x[1])
    return {"ecart_pct": round(100 * (meilleure_vente - meilleur_achat) / prix, 4),
            f"desequilibre_{bande_pct:g}pct": round((vol_a - vol_v) / (vol_a + vol_v), 3) if vol_a + vol_v else 0.0,
            "volume_achat_usdt": round(vol_a), "volume_vente_usdt": round(vol_v),
            "plus_gros_mur_achat": {"prix": mur_a[0], "usdt": round(mur_a[0] * mur_a[1])},
            "plus_gros_mur_vente": {"prix": mur_v[0], "usdt": round(mur_v[0] * mur_v[1])}}


def carnet(symbole, prix, profondeur=500):
    d = _get("/depth", {"symbol": symbole, "limit": profondeur})
    return resume_carnet([(float(p), float(q)) for p, q in d.get("bids", [])],
                         [(float(p), float(q)) for p, q in d.get("asks", [])], prix)


def ticker_24h(symbole):
    return _get("/ticker/24hr", {"symbol": symbole})


def paire_vivante(symbole, volume_min_usdt=5_000_000):
    """Étape 15 (« paires mortes », idée de LLM_trader) : la paire s'échange-t-elle encore, avec assez de volume ?
    → (True, '') ou (False, raison)."""
    try:
        r = regles(symbole)
        if r.get("statut") not in (None, "TRADING"):
            return False, f"statut Binance {r.get('statut')}"
        t = ticker_24h(symbole)
        vol = float(t.get("quoteVolume") or 0)
        if vol < volume_min_usdt:
            return False, f"volume 24 h trop faible ({vol:,.0f} USDT)"
        return True, ""
    except ErreurMarche as e:
        return False, str(e)[:120]


# Étape 4 (17/12/2026) : surveillance du flux.
SILENCE_MAX = 90
RECONNEXION_VOLONTAIRE_S = 23 * 3600


class Sentinelle:
    """18/12/2026 : surveille TOUTES les cryptos suivies, pas seulement le BTC du flux en direct, pour ne pas rater
    une occasion ailleurs. Un seul appel gratuit par relevé (prix de toutes les paires d'un coup), une heure gardée."""

    def __init__(self, symboles):
        self.symboles = list(symboles)
        self.prix = {}

    def noter(self, symbole, prix, quand):
        q = self.prix.setdefault(symbole, deque())
        q.append((quand, float(prix)))
        while q and q[0][0] < quand - 3600:
            q.popleft()

    def relever(self, quand=None):
        quand = quand or time.time()
        for d in _get("/ticker/price", {"symbols": json.dumps(self.symboles, separators=(",", ":"))}, timeout=10):
            self.noter(d["symbol"], d["price"], quand)

    def variation_sur(self, symbole, minutes, quand=None):
        q = self.prix.get(symbole)
        if not q or len(q) < 2:
            return None
        limite = (quand or time.time()) - minutes * 60
        anciens = [p for t, p in q if t <= limite]
        reference = anciens[-1] if anciens else q[0][1]
        return 100 * (q[-1][1] / reference - 1) if reference else None

    def plus_fort(self, minutes, sauf=(), quand=None):
        """→ (symbole, variation %) du plus grand mouvement, ou (None, None)."""
        vus = [(s, self.variation_sur(s, minutes, quand)) for s in self.symboles if s not in sauf]
        vus = [(s, v) for s, v in vus if v is not None]
        return max(vus, key=lambda x: abs(x[1])) if vus else (None, None)


class FluxTempsReel:
    """Écoute le WebSocket Binance : prix en direct, bougies 1 min, meilleur achat/vente."""

    def __init__(self, symbole):
        self.symbole = symbole
        self.prix = None
        self.bid = None
        self.ask = None
        self.minutes = deque(maxlen=240)  # bougies 1 min clôturées : (temps_ms, clôture)
        self.bougies_1m = deque(maxlen=120)  # pour le graphique de la ville 3D
        self.dernier_message = 0.0
        self.connecte = False
        self.transactions = deque(maxlen=20000)  # étape 15 : (temps_ms, montant en USDT, achat_agressif)

    def pression(self, minutes=5, maintenant_ms=None):
        """Qui pousse sur les dernières minutes : part des achats « au marché » (acheteur agressif) dans le volume."""
        limite = (maintenant_ms or time.time() * 1000) - minutes * 60_000
        achats = ventes = 0.0
        n = 0
        for t, montant, achat in self.transactions:
            if t >= limite:
                n += 1
                if achat:
                    achats += montant
                else:
                    ventes += montant
        if not n or achats + ventes <= 0:
            return None
        return {"minutes": minutes, "transactions": n, "volume_usdt": round(achats + ventes),
                "part_achats_pct": round(100 * achats / (achats + ventes), 1)}

    def variation_sur(self, minutes):
        if not self.prix or not self.minutes:
            return None
        limite = (time.time() - minutes * 60) * 1000
        # t = ouverture de la bougie 1 min ; sa clôture tombe 60 s plus tard : elle doit être avant la limite
        anciens = [c for t, c in self.minutes if t + 60_000 <= limite]
        reference = anciens[-1] if anciens else self.minutes[0][1]
        return 100 * (self.prix / reference - 1) if reference else None

    def _charger_historique(self):
        passe = bougies(self.symbole, "1m", 240)
        self.minutes.clear()
        self.bougies_1m.clear()
        for b in passe:
            self.minutes.append((b["t"], b["c"]))
            self.bougies_1m.append({"t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
        if passe and not self.prix:
            self.prix = passe[-1]["c"]

    async def tourner(self):
        from websockets.asyncio.client import connect

        url = WS.format(s=self.symbole.lower())
        attente = 2
        while True:
            try:
                # Rechargé à chaque (re)connexion, sans bloquer la boucle : si Binance ne répond pas au
                # démarrage, on réessaie au lieu de perdre le prix en direct pour toujours.
                await asyncio.to_thread(self._charger_historique)
                async with connect(url, ping_interval=20, ping_timeout=20, open_timeout=20) as ws:
                    self.connecte, attente = True, 2
                    journal.info(f"📡 flux temps réel Binance connecté ({self.symbole})")
                    evenements.emettre("flux", connecte=True)
                    evenements.agent("flux", "travaille", f"Écoute Binance en direct ({self.symbole})")
                    debut_connexion = time.time()
                    while True:
                        # Flux muet : plus de SILENCE_MAX s sans message → on ferme et on reconnecte.
                        try:
                            brut = await asyncio.wait_for(ws.recv(), timeout=SILENCE_MAX)
                        except asyncio.TimeoutError:
                            raise ConnectionError(f"flux muet depuis {SILENCE_MAX} s") from None
                        racine = json.loads(brut)
                        d = racine.get("data", racine) if isinstance(racine, dict) else {}
                        self.dernier_message = time.time()
                        if d.get("e") == "serverShutdown":
                            raise ConnectionError("Binance annonce un arrêt de serveur (serverShutdown)")
                        if time.time() - debut_connexion >= RECONNEXION_VOLONTAIRE_S:
                            journal.info("📡 reconnexion volontaire (23 h de connexion, Binance coupe à 24 h)")
                            break
                        if d.get("e") == "kline":
                            k = d["k"]
                            self.prix = float(k["c"])
                            evenements.emettre("prix", prix=self.prix, bid=self.bid, ask=self.ask)
                            if k["x"]:
                                self.minutes.append((k["t"], float(k["c"])))
                                self.bougies_1m.append({"t": k["t"], "o": float(k["o"]), "h": float(k["h"]), "l": float(k["l"]), "c": float(k["c"])})
                                evenements.emettre("bougie", t=k["t"], o=float(k["o"]), h=float(k["h"]), l=float(k["l"]), c=float(k["c"]))
                        elif d.get("e") == "aggTrade":
                            # m = True : l'acheteur était passif → c'est le VENDEUR qui a frappé le carnet
                            self.transactions.append((d["T"], float(d["p"]) * float(d["q"]), not d["m"]))
                        elif "b" in d and "a" in d:
                            self.bid, self.ask = float(d["b"]), float(d["a"])
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.connecte = False
                evenements.emettre("flux", connecte=False)
                evenements.agent("flux", "repos", "Flux coupé, reconnexion...")
                journal.warning(f"📡 flux coupé ({str(e)[:80]}), reconnexion dans {attente}s")
                await asyncio.sleep(attente)
                attente = min(attente * 2, 60)
