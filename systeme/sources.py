"""Sources vidéo — étape 7, rubrique 5 de la Méthode (Q7, 17/12/2026).

- Poids d'une source = (justes + 5 × m) / (analyses + 5), m = justesse moyenne réelle de TOUTES les sources
  (les youtubeurs crypto font souvent moins bien que le hasard : on ne suppose pas 50 %).
- Promotion repérée par des motifs en Python, en plus de l'avis de l'analyste :
  promo déclarée → facteur 0,5 ; promo SANS mention légale (loi française du 9/06/2023) → « promo cachée », facteur 0,25.
- Glossaire : corrige le jargon mal transcrit par les sous-titres automatiques avant l'analyse.
"""
import re
from datetime import timedelta

from .config import depuis_iso, iso

LISSAGE = 5
POIDS_PEU_FIABLE = 0.35
INVERSE_MIN = 30  # justesse inverse affichée seulement après 30 prédictions notées

MOTIFS_PROMO = [
    r"[?&](utm_[a-z]+|ref|via|referral|invite|aff(iliate)?)=", r"code promo",
    r"sponsoris", r"lien en (description|bio)", r"lien dans la (description|bio)", r"inscris[- ]toi", r"\bVIP\b",
    r"bonus de (bienvenue|\d+)", r"parrainage", r"(binance|bybit|okx|bitget|mexc|kucoin|toobit|bingx)\.[a-z]+/[^\s]*(ref|invite|register|join)",
    r"\bpatreon\b", r"\baffili", r"partenariat", r"collaboration commerciale", r"publicit", r"#(ad|pub|sponsor)\b",
]
MENTIONS_LEGALES = [r"publicit", r"collaboration commerciale", r"partenariat", r"sponsoris", r"#(ad|pub|sponsor)\b",
                    r"contenu (sponsoris|promotionnel)", r"lien[s]? affili"]

GLOSSAIRE = {
    r"\bair ?ess ?i\b|\bR S I\b|\bhéresse i\b": "RSI", r"\bE M A\b": "EMA", r"\bM A C D\b|\bmac d\b": "MACD",
    r"\bbit ?coin\b|\bbitcoins\b": "Bitcoin", r"\beth[eé]r[ie]?um\b|\bethereum\b": "Ethereum", r"\bsolana\b|\bso lana\b": "Solana",
    r"\bA T H\b": "ATH", r"\bbull ?run\b": "bull run", r"\bhalving\b|\bhal ving\b": "halving",
}


def detecter_promo(*textes):
    """→ (motifs trouvés, promo cachée ?). Cachée = promo sans aucune mention légale de publicité."""
    t = " ".join(str(x or "") for x in textes)
    trouves = sorted({m for m in MOTIFS_PROMO if re.search(m, t, re.I)})
    declaree = any(re.search(m, t, re.I) for m in MENTIONS_LEGALES)
    return trouves, bool(trouves) and not declaree


def facteur_promo(promo_analyste, motifs, cachee):
    if cachee:
        return 0.25
    return 0.5 if (promo_analyste or motifs) else 1.0


def corriger_jargon(texte):
    for motif, bon in GLOSSAIRE.items():
        texte = re.sub(motif, bon, texte or "", flags=re.I)
    return texte


def poids(justes, n, m):
    return round((justes + LISSAGE * m) / (n + LISSAGE), 3)


# ---------- fiabilité des sources (19/12/2026, revue n°4 : vient de memoire.py) ----------

def fiabilite_sources(min_analyses=1, avant=None):
    """Étape 7 : justesse brute, poids lissé vers la moyenne réelle, écart à « acheter et garder », justesse inverse."""
    from . import registre_analyses
    rangs = registre_analyses.notees_par_source()
    par_source, ecarts = {}, {}
    for r in rangs:
        if avant:
            try:
                echeance = depuis_iso(r["cree_le"]) + timedelta(hours=float(r["horizon_heures"] or 24))
            except (TypeError, ValueError):
                continue
            if iso(echeance) >= avant:
                continue
        n, bonnes = par_source.get(r["source"], (0, 0))
        par_source[r["source"]] = (n + 1, bonnes + (r["correcte"] or 0))
        if r["variation_pct"] is not None:
            # suivre la vidéo (haussier = acheter, baissier = rester dehors) contre acheter et garder
            suivre = r["variation_pct"] if r["biais"] == "haussier" else 0.0
            ecarts.setdefault(r["source"], []).append(suivre - r["variation_pct"])
    total_n = sum(n for n, _ in par_source.values())
    m = sum(b for _, b in par_source.values()) / total_n if total_n else 0.5
    sortie = []
    for s, (n, b) in sorted(par_source.items(), key=lambda x: -x[1][0]):
        if n < min_analyses:
            continue
        e = ecarts.get(s)
        sortie.append({"source": s, "analyses_evaluees": n, "justes_pct": round(100 * b / n),
                       "poids": poids(b, n, m), "moyenne_toutes_sources_pct": round(100 * m), "moyenne": round(m, 3),
                       "peu_fiable": poids(b, n, m) < POIDS_PEU_FIABLE,
                       "ecart_vs_acheter_garder_pct": round(sum(e) / len(e), 2) if e else None,
                       "justesse_inverse_pct": round(100 * (n - b) / n) if n >= INVERSE_MIN else None})
    return sortie


def poids_source(source, avant=None):
    """Poids lissé d'une source (la moyenne m si elle n'a encore rien de noté)."""
    tout = fiabilite_sources(min_analyses=1, avant=avant)
    for f in tout:
        if f["source"] == source:
            return f["poids"]
    return tout[0]["moyenne"] if tout else 0.5
