"""Rapport d'erreurs automatique (18/12/2026, voulu par l'utilisateur).

Chaque erreur du journal (niveau ERROR) est rangée par « signature » (même erreur = même signature, chiffres retirés)
dans donnees/erreurs.json, avec la trace Python complète. Quand une erreur est NOUVELLE, ou REVIENT après avoir été
marquée résolue, une ligne est ajoutée à donnees/erreurs-a-traiter.log : c'est ce fichier qui réveille Claude
(surveillance dans la session ouverte, tâche planifiée sinon). Claude marque ensuite l'erreur EN_COURS, RESOLUE ou
ECHEC avec sa tentative ; chaque retour d'une erreur résolue augmente son niveau d'effort (1 → 5).
Les pannes passagères (réseau, IA gratuite indisponible, site muet) ne réveillent Claude que si elles se répètent.
Aucune donnée secrète n'est écrite : les clés et jetons sont masqués.
"""
import hashlib
import json
import logging
import re
import sys
import threading
import traceback
from datetime import datetime, timedelta

from .config import DONNEES

FICHIER = DONNEES / "erreurs.json"
A_TRAITER = DONNEES / "erreurs-a-traiter.log"
PASSAGERES = re.compile(r"timeout|timed out|429|50[0-4]|URLError|Connection|connexion|réseau|indisponible|"
                        r"débat impossible pour l'instant|flux temps réel|Temporary|getaddrinfo|SSL|RemoteDisconnected|rien d'exploitable", re.I)
SEUIL_PASSAGERE = 5          # une panne passagère réveille Claude si elle revient 5 fois en 1 h
SECRET = re.compile(r"(?i)(cl[eé]|key|secret|token|jeton|signature|password|mot de passe)\s*[=:]\s*\S+")
_verrou = threading.Lock()


def maintenant():
    return datetime.now().astimezone()


def _iso(d):
    return d.isoformat(timespec="seconds")


def signature(message, trace=""):
    """Même erreur → même signature : on retire nombres, adresses, guillemets variables."""
    lieu = ""
    if trace:
        cadres = re.findall(r'File "[^"]*[\\/](\w+\.py)", line \d+, in (\w+)', trace)
        lieu = "|".join(f"{f}:{fn}" for f, fn in cadres[-3:])
        derniere = trace.strip().splitlines()[-1] if trace.strip() else ""
        message = f"{message} {derniere}"
    neutre = re.sub(r"0x[0-9a-f]+|\d+([.,]\d+)?", "#", message.lower())
    neutre = re.sub(r"https?://\S+", "URL", neutre)
    return hashlib.sha1(f"{neutre}|{lieu}".encode("utf-8")).hexdigest()[:10]


def _lire():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ecrire(d):
    tmp = FICHIER.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FICHIER)


def _signaler(e, raison):
    with open(A_TRAITER, "a", encoding="utf-8") as f:
        f.write(f"{e['dernier']}  {raison}  {e['signature']}  niveau {e['niveau']}  {e['message'][:200]}\n")


def noter(message, trace="", quand=None):
    """Range une erreur. → l'entrée (dict). Réveille Claude si elle est nouvelle ou revenue."""
    message = SECRET.sub(r"\1=[masqué]", str(message).strip())
    trace = SECRET.sub(r"\1=[masqué]", trace or "")[-6000:]
    q = quand or maintenant()
    sig = signature(message, trace)
    with _verrou:
        d = _lire()
        e = d.get(sig)
        passagere = bool(PASSAGERES.search(message + trace[-300:]))
        if e is None:
            e = d[sig] = {"signature": sig, "message": message[:500], "trace": trace, "premier": _iso(q), "dernier": _iso(q),
                          "nombre": 0, "recents": [], "statut": "NOUVELLE", "niveau": 1, "passagere": passagere,
                          "tentatives": []}
        e["nombre"] += 1
        e["dernier"], e["message"] = _iso(q), message[:500]
        if trace:
            e["trace"] = trace
        il_y_a_1h = _iso(q - timedelta(hours=1))
        e["recents"] = [r for r in e["recents"] if r >= il_y_a_1h][-20:] + [_iso(q)]
        raison = None
        if e["statut"] == "RESOLUE":
            e["statut"], e["niveau"] = "REVENUE", min(5, e["niveau"] + 1)
            raison = "REVENUE"
        elif e["statut"] == "NOUVELLE" and not e.get("signalee"):
            if not passagere or len(e["recents"]) >= SEUIL_PASSAGERE:
                raison = "NOUVELLE"
        if raison:
            e["signalee"] = _iso(q)
            _signaler(e, raison)
        _ecrire(d)
        return e


def marquer(sig, statut, tentative):
    """Claude note sa tentative : statut EN_COURS, RESOLUE (correction faite, tests OK) ou ECHEC (niveau + 1)."""
    if statut not in ("EN_COURS", "RESOLUE", "ECHEC"):
        raise ValueError("statut : EN_COURS, RESOLUE ou ECHEC")
    with _verrou:
        d = _lire()
        e = d[sig]
        e["tentatives"].append({"le": _iso(maintenant()), "statut": statut, "niveau": e["niveau"], "texte": tentative[:1500]})
        e["statut"] = statut
        if statut == "ECHEC":
            e["niveau"] = min(5, e["niveau"] + 1)
            e["statut"], e["signalee"] = "NOUVELLE", None   # sera re-signalée au prochain retour, plus fort
        _ecrire(d)
        return e


def a_traiter():
    """Erreurs qui attendent Claude (NOUVELLE signalée, REVENUE, ECHEC repris), la plus grave d'abord."""
    d = _lire()
    l = [e for e in d.values() if e["statut"] in ("REVENUE", "EN_COURS") or (e["statut"] == "NOUVELLE" and e.get("signalee"))]
    return sorted(l, key=lambda e: (-e["niveau"], e["premier"]))


def resume():
    d = _lire()
    return {"total": len(d), "a_traiter": len(a_traiter()),
            "dernieres": sorted(({k: e[k] for k in ("signature", "message", "statut", "niveau", "nombre", "dernier")}
                                 for e in d.values()), key=lambda e: e["dernier"], reverse=True)[:10]}


class Capteur(logging.Handler):
    """Branché sur le journal : chaque ERROR est rangée, avec la trace de l'exception en cours s'il y en a une."""
    def __init__(self):
        super().__init__(level=logging.ERROR)

    def emit(self, record):
        try:
            info = record.exc_info or sys.exc_info()
            trace = "".join(traceback.format_exception(*info)) if info and info[0] else ""
            noter(record.getMessage(), trace)
        except Exception:
            pass  # le rapport d'erreurs ne doit jamais faire planter le bot


def brancher(journal):
    if not any(isinstance(h, Capteur) for h in journal.handlers):
        journal.addHandler(Capteur())
