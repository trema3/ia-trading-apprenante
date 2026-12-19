"""Journal d'événements en direct : tout ce que font les agents, diffusé à la ville 3D.

Chaque agent appelle emettre(type, ...). Les événements sont gardés en mémoire (les 400 derniers) et
envoyés à chaque navigateur connecté. Rien ici ne bloque les agents : si personne n'écoute, ça ne coûte rien.
"""
import itertools
import logging
import queue
import threading
import time
from collections import deque

_verrou = threading.Lock()
_derniers = deque(maxlen=400)
_abonnes = []
_compteur = itertools.count(1)
_dernier_prix = 0.0

# État courant de chaque agent, pour qu'une page qui s'ouvre voie tout de suite qui travaille.
AGENTS = {
    nom: {"etat": "repos", "texte": "", "depuis": time.time()}
    for nom in ("chef", "analyste", "haussier", "baissier", "juge", "evaluateur", "archiviste", "signaux", "flux")
}


def emettre(type_, **donnees):
    global _dernier_prix
    if type_ == "prix":  # le prix arrive plusieurs fois par seconde : une fois par seconde suffit
        if time.time() - _dernier_prix < 1:
            return
        _dernier_prix = time.time()
    evt = {"id": next(_compteur), "t": time.time(), "type": type_, **donnees}
    with _verrou:
        if type_ not in ("prix",):
            _derniers.append(evt)
        for q in list(_abonnes):
            try:
                q.put_nowait(evt)
            except queue.Full:
                pass


def agent(nom, etat, texte=""):
    AGENTS[nom] = {"etat": etat, "texte": texte, "depuis": time.time()}
    emettre("agent", agent=nom, etat=etat, texte=texte)


def abonner():
    q = queue.Queue(maxsize=2000)
    with _verrou:
        _abonnes.append(q)
    return q


def desabonner(q):
    with _verrou:
        if q in _abonnes:
            _abonnes.remove(q)


def derniers(n=150):
    with _verrou:
        return list(_derniers)[-n:]


def statut_erreur(message):
    """Traduit une erreur d'appel en état lisible pour le bâtiment du fournisseur."""
    m = message or ""
    if "No active credentials" in m or "No credentials" in m or "provider_not_configured" in m:
        return "sans_cle"
    if ("Insufficient balance" in m or "payment" in m.lower() or "HTTP 402" in m or "credits exhausted" in m
            or "recharge" in m.lower()):
        return "sans_credit"
    if "Invalid API key" in m or "HTTP 401" in m or "HTTP 403" in m:
        return "cle_refusee"
    if "HTTP 429" in m or "cooling down" in m or "HTTP 503" in m or "high demand" in m or "rate limit" in m.lower():
        return "sature"
    if ("HTTP 404" in m or "not found" in m or "HTTP 410" in m or "model_shutdown" in m
            or "no longer available" in m or "not available" in m):
        return "modele_inconnu"
    return "erreur"


class RelaisJournal(logging.Handler):
    """Envoie chaque ligne du journal de l'orchestrateur dans le flux d'événements."""

    def emit(self, record):
        try:
            emettre("log", niveau=record.levelname.lower(), message=record.getMessage())
        except Exception:
            pass
