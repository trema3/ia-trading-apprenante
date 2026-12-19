"""Actualités et contexte global du marché (étape 13, 17/12/2026).

Idées reprises de qrak/LLM_trader (licence MIT, src/rag/*, src/platforms/coingecko.py, defillama.py,
alternative_me.py) ; code réécrit ici. Tout est GRATUIT et sans clé.

- news RSS (CoinDesk, Cointelegraph, Decrypt, CryptoSlate) + réseaux sociaux (flux RSS publics de Reddit) ;
- chaque article : texte nettoyé + mis en quarantaine, catégorie, cryptos citées, « histoire » (pour fusionner
  une même nouvelle reprise par plusieurs sites à moins de 2 h d'écart) ; tout est archivé (table actualites) ;
- retour sur les news : 24 h après, on mesure si le prix de la crypto citée a bougé → effet moyen par catégorie ;
- CoinGecko (capitalisation, part du BTC, DeFi), DeFiLlama (argent bloqué), indice Peur et avidité (archivé chaque jour).
Anti-fuite : un article n'est visible à une date que si on l'avait DÉJÀ reçu à cette date (max(publié, reçu)).
"""
import email.utils
import html
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from . import memoire, quarantaine
from .config import CONFIG, journal

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
FLUX_DEFAUT = {
    # 18/12/2026 : CoinDesk (toujours 429) et Reddit (404) restaient muets → remplacés par 5 flux qui répondent.
    "bitcoin-com": "https://news.bitcoin.com/feed/",
    "newsbtc": "https://www.newsbtc.com/feed/",
    "beincrypto": "https://beincrypto.com/feed/",
    "cryptonews": "https://cryptonews.com/news/feed/",
    "journalducoin": "https://journalducoin.com/feed/",
    "cointelegraph": "https://cointelegraph.com/rss",
    "decrypt": "https://decrypt.co/feed",
    "theblock": "https://www.theblock.co/rss.xml",
    "bitcoinmagazine": "https://bitcoinmagazine.com/feed",
    "cryptopotato": "https://cryptopotato.com/feed/",
}
SOCIAL_DEFAUT = {}  # Reddit ne répond plus aux flux RSS sans compte (18/12/2026)
# Catégories (mots-clés anglais/français) : la première qui correspond gagne → ordre = priorité.
CATEGORIES = [
    ("regulation", r"\b(sec|cftc|regulat\w*|lawsuit|court|ban|law|loi|régul\w*|mica|etf approval|senate|congress)\b"),
    ("macro", r"\b(fed|fomc|inflation|cpi|interest rate|taux|recession|dollar|treasury|jobs report|powell)\b"),
    ("etf_institutionnel", r"\b(etf|blackrock|fidelity|grayscale|institution\w*|microstrategy|strategy inc|treasury company)\b"),
    ("piratage", r"\b(hack\w*|exploit\w*|stolen|drain\w*|piratage|vol de|breach|rug ?pull)\b"),
    ("bourse_echange", r"\b(binance|coinbase|kraken|okx|bybit|exchange|listing|delist\w*)\b"),
    ("defi", r"\b(defi|tvl|staking|lending|dex|uniswap|aave|liquidity pool|yield)\b"),
    ("technique", r"\b(upgrade|fork|mainnet|testnet|layer.?2|rollup|halving|protocol)\b"),
    ("adoption", r"\b(adoption|payment\w*|partnership|partenariat|merchant|reserve|réserve)\b"),
    ("marche", r"\b(price|prix|rally|crash|surge|plunge|bull\w*|bear\w*|liquidat\w*|record|ath|support|resistance)\b"),
]
CRYPTOS = {
    "BTC": r"\b(bitcoin|btc)\b", "ETH": r"\b(ethereum|ether|eth)\b", "SOL": r"\b(solana|sol)\b",
    "XRP": r"\b(xrp|ripple)\b", "BNB": r"\b(bnb)\b", "DOGE": r"\b(dogecoin|doge)\b", "ADA": r"\b(cardano|ada)\b",
    "AVAX": r"\b(avalanche|avax)\b", "LINK": r"\b(chainlink)\b", "DOT": r"\b(polkadot)\b", "LTC": r"\b(litecoin|ltc)\b",
    "TRX": r"\b(tron|trx)\b", "SUI": r"\b(sui)\b", "TON": r"\b(toncoin)\b",
}
_MOTS_VIDES = set("the a an of to in on for and or with as is are be by at from its it this that will has have after over new".split())

SCHEMA = """
create table if not exists actualites (
  id integer primary key, url text unique, titre text, resume text, source text, social integer default 0,
  publie_le text, recu_le text, categorie text, cryptos text, histoire text, nb_sources integer default 1,
  quarantaine integer default 0, prix_t0 text, effet_24h text, biais text, analyse text);
create index if not exists actualites_histoire on actualites(histoire);
create table if not exists peur_avidite (jour text primary key, valeur integer, classe text);
"""
memoire.creer_tables(SCHEMA)


def reglages():
    r = {"actif": True, "minutes": 30, "max_age_heures": 48, "par_debat": 8, "caracteres": 6000,
         "flux": FLUX_DEFAUT, "social": SOCIAL_DEFAUT, "social_actif": True, "analyse_ia_par_tour": 4}
    r.update(CONFIG.get("actualites") or {})
    return r


def telecharger(url, delai=20):
    req = urllib.request.Request(url, headers={"user-agent": AGENT, "accept": "*/*"})
    with urllib.request.urlopen(req, timeout=delai) as rep:
        return rep.read(3_000_000)


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _date(texte):
    if not texte:
        return None
    try:
        return _iso(email.utils.parsedate_to_datetime(texte))
    except (TypeError, ValueError):
        pass
    try:
        return _iso(datetime.fromisoformat(texte.strip().replace("Z", "+00:00")))
    except ValueError:
        return None


def _texte(x):
    x = re.sub(r"<[^>]+>", " ", html.unescape(x or ""))
    return re.sub(r"\s+", " ", x).strip()


def lire_flux(contenu):
    """RSS 2.0 ou Atom → liste de {titre, url, resume, publie_le}."""
    racine = ET.fromstring(contenu)
    sortie = []
    for item in racine.iter():
        tag = item.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        champs = {}
        for e in item:
            nom = e.tag.rsplit("}", 1)[-1]
            if nom == "link" and e.get("href"):
                champs.setdefault("link", e.get("href"))
            elif e.text:
                champs.setdefault(nom, e.text)
        titre, url = _texte(champs.get("title")), (champs.get("link") or "").strip()
        if titre and url.startswith("http"):
            sortie.append({"titre": titre, "url": url.split("?utm")[0],
                           "resume": _texte(champs.get("encoded") or champs.get("description") or champs.get("summary") or champs.get("content"))[:4000],
                           "publie_le": _date(champs.get("pubDate") or champs.get("published") or champs.get("updated") or champs.get("date"))})
    return sortie


def categorie(texte):
    t = texte.lower()
    for nom, motif in CATEGORIES:
        if re.search(motif, t):
            return nom
    return "autre"


def cryptos_citees(texte):
    t = texte.lower()
    return [c for c, motif in CRYPTOS.items() if re.search(motif, t)]


def mots_titre(titre):
    return {m for m in re.findall(r"[a-z0-9]+", titre.lower()) if len(m) > 2 and m not in _MOTS_VIDES}


def meme_histoire(a, b, fenetre_h=2, mots_communs=4):
    """Même nouvelle racontée par deux sites : publiées à moins de 2 h d'écart et ≥ 4 mots du titre en commun."""
    try:
        ecart = abs((datetime.fromisoformat(a["publie_le"].replace("Z", "+00:00")) -
                     datetime.fromisoformat(b["publie_le"].replace("Z", "+00:00"))).total_seconds())
    except (AttributeError, KeyError, ValueError):
        return False
    return ecart <= fenetre_h * 3600 and len(mots_titre(a["titre"]) & mots_titre(b["titre"])) >= mots_communs


def ranger(articles, source, social=False, maintenant=None):
    """Range des articles lus : nettoyage, quarantaine, catégorie, cryptos, fusion des doublons. → nb de nouveaux."""
    maintenant = maintenant or _iso(datetime.now(timezone.utc))
    limite = _iso(datetime.now(timezone.utc) - timedelta(hours=reglages()["max_age_heures"]))
    nouveaux = 0
    for a in articles:
        publie = a.get("publie_le") or maintenant
        if publie < limite or memoire.lignes("select 1 from actualites where url=?", (a["url"],)):
            continue
        titre, n1 = quarantaine.nettoyer(a["titre"], 300)
        resume, n2 = quarantaine.nettoyer(a.get("resume") or "", 1500)
        texte = f"{titre} {resume}"
        proches = memoire.lignes("select id, titre, publie_le, histoire from actualites where publie_le between ? and ?",
                                 (_iso(datetime.fromisoformat(publie.replace("Z", "+00:00")) - timedelta(hours=2)),
                                  _iso(datetime.fromisoformat(publie.replace("Z", "+00:00")) + timedelta(hours=2))))
        histoire = next((p["histoire"] for p in proches if meme_histoire(p, {"titre": titre, "publie_le": publie})), None)
        if histoire:
            memoire.executer("update actualites set nb_sources = nb_sources + 1 where histoire=? and id=(select min(id) from actualites where histoire=?)",
                             (histoire, histoire))
        memoire.executer(
            "insert or ignore into actualites (url, titre, resume, source, social, publie_le, recu_le, categorie, cryptos, histoire, quarantaine) "
            "values (?,?,?,?,?,?,?,?,?,?,?)",
            (a["url"], titre, resume, source, int(social), publie, maintenant, "social" if social else categorie(texte),
             json.dumps(cryptos_citees(texte)), histoire or a["url"], n1 + n2))
        nouveaux += 1
    return nouveaux


def relever(charger=telecharger):
    """Lit tous les flux (une panne d'un flux n'arrête pas les autres). → {source: nb nouveaux | erreur}."""
    r, bilan = reglages(), {}
    flux = list(r["flux"].items()) + (list(r["social"].items()) if r["social_actif"] else [])
    for nom, url in flux:
        try:
            bilan[nom] = ranger(lire_flux(charger(url)), nom, social=nom in r["social"])
        except Exception as e:
            bilan[nom] = f"erreur {type(e).__name__}"
    return bilan


# ---------- contexte global du marché ----------

_CACHE = {}


def _json_url(url, cle, duree=3600, charger=telecharger):
    if cle in _CACHE and time.time() - _CACHE[cle][0] < duree:
        return _CACHE[cle][1]
    d = json.loads(charger(url))
    _CACHE[cle] = (time.time(), d)
    return d


def peur_avidite(charger=telecharger):
    """Indice Peur et avidité (0 = peur extrême, 100 = avidité extrême). Archivé chaque jour → utilisable en rejeu."""
    d = _json_url("https://api.alternative.me/fng/?limit=30", "fng", charger=charger)
    for x in d.get("data", []):
        jour = datetime.fromtimestamp(int(x["timestamp"]), timezone.utc).strftime("%Y-%m-%d")
        memoire.executer("insert or replace into peur_avidite values (?,?,?)", (jour, int(x["value"]), x.get("value_classification")))
    return {"valeur": int(d["data"][0]["value"]), "classe": d["data"][0].get("value_classification")} if d.get("data") else None


def peur_avidite_le(jour):
    r = memoire.lignes("select valeur, classe from peur_avidite where jour <= ? order by jour desc limit 1", (jour,))
    return r[0] if r else None


def marche_global(charger=telecharger):
    """CoinGecko + DeFiLlama, en direct seulement (cache 1 h). Chaque source en panne est simplement absente."""
    sortie = {}
    try:
        g = _json_url("https://api.coingecko.com/api/v3/global", "cg", charger=charger)["data"]
        sortie["capitalisation_totale_usd_mds"] = round(g["total_market_cap"]["usd"] / 1e9, 1)
        sortie["variation_capitalisation_24h_pct"] = round(g.get("market_cap_change_percentage_24h_usd") or 0, 2)
        sortie["part_btc_pct"] = round(g["market_cap_percentage"].get("btc", 0), 2)
        sortie["part_eth_pct"] = round(g["market_cap_percentage"].get("eth", 0), 2)
    except Exception as e:
        sortie["coingecko"] = f"indisponible ({type(e).__name__})"
    try:
        tvl = _json_url("https://api.llama.fi/v2/historicalChainTvl", "llama", charger=charger)
        if len(tvl) >= 8:
            sortie["defi_tvl_usd_mds"] = round(tvl[-1]["tvl"] / 1e9, 1)
            sortie["defi_tvl_7j_pct"] = round((tvl[-1]["tvl"] / tvl[-8]["tvl"] - 1) * 100, 2)
    except Exception as e:
        sortie["defillama"] = f"indisponible ({type(e).__name__})"
    try:
        sortie["peur_avidite"] = peur_avidite(charger)
    except Exception as e:
        sortie["peur_avidite"] = f"indisponible ({type(e).__name__})"
    return sortie


# ---------- retour sur les news : effet réel sur le prix ----------

def noter_effets(prix_a, maintenant=None):
    """Pour chaque article de plus de 24 h pas encore noté : variation du prix de la crypto citée sur 24 h.
    prix_a(symbole, iso) → prix ou None. Sans crypto citée → BTC (le marché)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    limite = _iso(maintenant - timedelta(hours=24))
    n = 0
    for a in memoire.lignes("select id, publie_le, cryptos from actualites where effet_24h is null and publie_le <= ? limit 200", (limite,)):
        effets = {}
        for c in (json.loads(a["cryptos"] or "[]") or ["BTC"])[:3]:
            p0 = prix_a(c + "USDT", a["publie_le"])
            p1 = prix_a(c + "USDT", _iso(datetime.fromisoformat(a["publie_le"].replace("Z", "+00:00")) + timedelta(hours=24)))
            if p0 and p1:
                effets[c] = round((p1 / p0 - 1) * 100, 3)
        memoire.executer("update actualites set effet_24h=? where id=?", (json.dumps(effets), a["id"]))
        n += 1
    return n


def effet_par_categorie(avant=None, minimum=5):
    """Mouvement moyen (en valeur absolue) 24 h après les news de chaque catégorie, et sens moyen selon le biais lu."""
    avant = avant or "9999"
    stats = {}
    for a in memoire.lignes("select categorie, effet_24h, biais from actualites where effet_24h is not null and publie_le <= ?", (avant,)):
        for v in (json.loads(a["effet_24h"] or "{}") or {}).values():
            s = stats.setdefault(a["categorie"], {"n": 0, "abs": 0.0, "justes": 0, "avec_biais": 0})
            s["n"] += 1
            s["abs"] += abs(v)
            if a["biais"] in ("haussier", "baissier"):
                s["avec_biais"] += 1
                s["justes"] += (v > 0) == (a["biais"] == "haussier")
    return {c: {"n": s["n"], "mouvement_moyen_pct": round(s["abs"] / s["n"], 2),
                "biais_juste_pct": round(100 * s["justes"] / s["avec_biais"]) if s["avec_biais"] >= minimum else None}
            for c, s in stats.items() if s["n"] >= minimum}


# ---------- analyste des news (IA gratuite, rôle « analyste_news ») ----------

def a_analyser(limite=4):
    return memoire.lignes("select id, titre, resume, categorie, cryptos, source, social from actualites "
                          "where biais is null order by nb_sources desc, publie_le desc limit ?", (limite,))


def analyser(discuter, limite=None):
    """Demande à une IA gratuite le biais de quelques articles (les plus repris d'abord). → nb analysés."""
    lot = a_analyser(limite or reglages()["analyse_ia_par_tour"])
    if not lot:
        return 0
    blocs = "\n".join(f"[{a['id']}] ({a['categorie']}, {a['source']}) {a['titre']} — {a['resume'][:500]}" for a in lot)
    bloc, _ = quarantaine.emballer(blocs, "Articles", 6000)
    demande = ("Pour chaque article, dis s'il est plutôt haussier, baissier ou neutre pour les cryptos citées (ou le marché), "
               "et pourquoi en une phrase. Réponds en JSON : {\"articles\": [{\"id\": 1, \"biais\": \"haussier|baissier|neutre\", "
               "\"importance\": 1-5, \"pourquoi\": \"...\"}]}\n" + bloc)
    rep, modele = discuter("analyste_news", [{"role": "user", "content": demande}])
    vus = 0
    for x in (rep or {}).get("articles", []) if isinstance(rep, dict) else []:
        if isinstance(x, dict) and x.get("biais") in ("haussier", "baissier", "neutre") and any(a["id"] == x.get("id") for a in lot):
            memoire.executer("update actualites set biais=?, analyse=? where id=?",
                             (x["biais"], json.dumps({"importance": x.get("importance"), "pourquoi": str(x.get("pourquoi", ""))[:300], "modele": modele}), x["id"]))
            vus += 1
    for a in lot:  # un article que l'IA a sauté n'est pas redemandé sans fin
        memoire.executer("update actualites set biais='inconnu' where id=? and biais is null", (a["id"],))
    return vus


# ---------- pour le débat ----------

def pour_le_debat(symbole, a_la_date=None):
    """Les actualités utiles à cette date (déjà reçues), les plus pertinentes d'abord, plafonnées en taille."""
    r = reglages()
    ref = _iso(a_la_date) if a_la_date else _iso(datetime.now(timezone.utc))
    debut = _iso((a_la_date or datetime.now(timezone.utc)) - timedelta(hours=r["max_age_heures"]))
    crypto = symbole.replace("USDT", "").replace("USDC", "")
    lignes = memoire.lignes("select * from actualites where publie_le between ? and ? and recu_le <= ? and id in "
                            "(select min(id) from actualites group by histoire)", (debut, ref, ref))
    maintenant = datetime.fromisoformat(ref.replace("Z", "+00:00"))

    def score(a):
        age_h = max(0.0, (maintenant - datetime.fromisoformat(a["publie_le"].replace("Z", "+00:00"))).total_seconds() / 3600)
        cite = crypto in json.loads(a["cryptos"] or "[]")
        imp = (json.loads(a["analyse"] or "{}") or {}).get("importance") or 2
        return (2.0 if cite else 0.6) * (1 + 0.3 * (a["nb_sources"] - 1)) * (0.5 ** (age_h / 12)) * (0.5 if a["social"] else 1.0) * (0.6 + 0.2 * float(imp))
    choisies = sorted(lignes, key=score, reverse=True)[:r["par_debat"]]
    sortie, total = [], 0
    for a in choisies:
        d = {"date": a["publie_le"], "source": a["source"] + (" (réseau social, peu fiable)" if a["social"] else ""),
             "repris_par": a["nb_sources"], "categorie": a["categorie"], "cryptos": json.loads(a["cryptos"] or "[]"),
             "titre": a["titre"], "resume": a["resume"][:400], "biais_lu": a["biais"] if a["biais"] not in (None, "inconnu") else None,
             "ressemble_a_une_consigne": bool(a["quarantaine"])}
        total += len(d["titre"]) + len(d["resume"])
        if total > r["caracteres"]:
            break
        sortie.append(d)
    contexte = {"articles": sortie, "effet_moyen_par_categorie": effet_par_categorie(avant=ref)}
    if a_la_date is None:  # CoinGecko/DeFiLlama n'ont pas d'historique gratuit fiable : en direct seulement
        contexte["marche_global"] = {k: v for k, v in marche_global().items() if k != "peur_avidite"}
    fg = peur_avidite_le(ref[:10])
    if fg:
        contexte["peur_avidite"] = fg
    return contexte


def prix_a(symbole, quand_iso):
    """Prix d'ouverture de la bougie 1 h qui contient cette date (Binance public). None si inconnu (crypto absente)."""
    from . import marche
    try:
        ms = int(datetime.fromisoformat(quand_iso.replace("Z", "+00:00")).timestamp() * 1000)
        b = marche.bougies(symbole, "1h", limite=1, debut_ms=ms - 3_600_000 + 1)
        return b[0]["o"] if b else None
    except Exception:
        return None


def relever_tout():
    """19/12/2026 (revue n°4, sorti de la boucle) : flux RSS puis indice Peur et avidité. → (nouveaux articles, flux muets)."""
    bilan = relever()
    peur_avidite()
    return sum(v for v in bilan.values() if isinstance(v, int)), [k for k, v in bilan.items() if not isinstance(v, int)]


def recentes(limite=10):
    return memoire.lignes("select publie_le, source, categorie, titre, biais, nb_sources from actualites order by publie_le desc limit ?",
                          (limite,))


def dernier_indice():
    """Dernière valeur de l'indice Peur et avidité (ou None)."""
    return (memoire.lignes("select jour, valeur, classe from peur_avidite order by jour desc limit 1") or [None])[0]
