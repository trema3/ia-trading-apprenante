"""Tour de décision : photo du marché → débat → verdict → signal → proposition et ordre.

Un tour renvoie un résultat explicite (refonte du 18/12/2026, rapport d'architecture n°2).
Le marché, le débat et les suites d'un achat passent par des seams (`Branchements`) :
en vrai ils pointent vers marche / debat / signaux / propositions / ordres ; en test, vers des faux.

Garde-fous inchangés : c'est `ordres.preparer` qui décide (Testnet = envoi auto ; réel = clic humain « Valider »).
"""
from dataclasses import dataclass, field
from typing import Callable

from . import valeurs
from .config import journal
from .llm import ErreurLLM


@dataclass
class Branchements:
    photo: Callable          # (symbole, flux) -> photo du marché
    position: Callable       # (symbole) -> position ouverte ou None
    debattre: Callable       # (photo, position, mode) -> (debat_id, verdict, contexte)
    construire: Callable     # (verdict, photo, debat_id, ids_analyses) -> signal ou None
    achat_mesure: Callable   # (photo, debat_id, ids_analyses, verdict) -> signal ou None
    proposer: Callable       # (signal) -> None  (argent fictif, validée ensuite par l'IA locale)
    preparer_ordre: Callable # (signal) -> None  (Binance ; réel = attend le clic humain)
    imposer_achat: Callable = None  # (debat_id, verdict, signal) -> verdict final (option B, Testnet)


def branchements_reels():
    from . import debat, marche, ordres, position, propositions, signaux
    return Branchements(photo=marche.instantane, position=position.ouverte, debattre=debat.debattre,
                        construire=signaux.construire, achat_mesure=signaux.achat_mesure,
                        proposer=propositions.depuis_signal, preparer_ordre=ordres.preparer,
                        imposer_achat=debat.imposer_achat_mesure)


@dataclass
class Resultat:
    verdict: dict = None
    signal: dict = None
    incidents: list = field(default_factory=list)   # étapes secondaires qui ont échoué (le tour continue)
    erreur: str = None                              # le tour s'est arrêté avant la fin


def _essayer(res, etape, fonction, *args):
    try:
        return fonction(*args)
    except Exception as e:
        texte = f"{etape} : {type(e).__name__} {str(e)[:150]}"
        res.incidents.append(texte)
        journal.warning(f"   {texte}")
        return None


def jouer(symbole, mode, flux=None, b=None):
    """Joue un tour complet sur `symbole`. Ne lève pas d'exception : tout est dans le Resultat."""
    b = b or branchements_reels()
    res = Resultat()
    try:
        photo = b.photo(symbole, flux)
        did, res.verdict, contexte = b.debattre(photo, b.position(symbole), mode)
        ids = [a["n"] for a in contexte["analyses_video_recentes"]]
        res.signal = b.construire(res.verdict, photo, did, ids)
        if not res.signal:  # 18/12/2026 : en Testnet seulement, achat automatique sur un type d'achat mesuré
            res.signal = _essayer(res, "achat mesuré impossible", b.achat_mesure, photo, did, ids, res.verdict)
            if res.signal and b.imposer_achat and valeurs.decision((res.verdict or {}).get("decision")) != "ACHAT":
                res.verdict = _essayer(res, "verdict final non noté", b.imposer_achat, did, res.verdict, res.signal) or res.verdict
        if res.signal and res.signal.get("decision") == "ACHAT":
            _essayer(res, "proposition non créée", b.proposer, res.signal)
            _essayer(res, "ordre non préparé", b.preparer_ordre, res.signal)
        if not res.signal:
            journal.info(f"   → pas de signal ce tour-ci ({(res.verdict or {}).get('decision')})")
    except ErreurLLM as e:
        res.erreur = f"débat impossible pour l'instant : {str(e)[:250]}"
        journal.error(f"   ✘ {res.erreur}")
    except Exception as e:  # le réseau ou Binance peuvent faillir : on réessaiera au prochain tour
        res.erreur = f"cycle interrompu : {type(e).__name__} {str(e)[:200]}"
        journal.error(f"   ✘ {res.erreur}", exc_info=True)
    return res
