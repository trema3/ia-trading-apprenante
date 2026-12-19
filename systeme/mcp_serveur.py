"""Serveur MCP du bot, en LECTURE SEULE (étape 20, 18/12/2026 ; idée de qrak/LLM_trader, MIT : mcp_tools).

Permet à une IA (Claude, etc.) de questionner le bot : état, comptabilité, ordres en attente, débats, blocages.
AUCUN outil ne peut valider, envoyer ou annuler un ordre, ni changer un réglage : ça reste le clic de l'humain.
Lancement : python orchestrateur.py mcp  (protocole MCP sur l'entrée/sortie standard, JSON-RPC 2.0).
"""
import json
import sys

from . import controle

OUTILS = {
    "etat_du_bot": ("État du bot : pause, prix, cryptos suivies, temps des tâches, apprentissage.",
                    lambda t: {k: t[k] for k in ("heure", "bot", "cryptos", "temps", "apprentissage")}),
    "comptabilite": ("Bilan de chaque compte (fictif, testnet, réel), positions ouvertes et résultats.",
                     lambda t: {"comptes": t["comptabilite"], "positions": t["positions"], "resultats": t["resultats"]}),
    "ordres": ("Ordres préparés qui attendent la validation de l'humain, et ordres récents (lecture seule).",
               lambda t: t["ordres"]),
    "debats_et_blocages": ("Derniers débats (verdicts) et décisions bloquées avec leur raison.",
                           lambda t: {"debats": t["derniers_debats"], "blocages": t["blocages"]}),
    "actualites": ("Dernières actualités lues et indice Peur et avidité.",
                   lambda t: {"actualites": t["actualites"], "peur_avidite": t["peur_avidite"]}),
}


def repondre(message, tableau=controle.tableau):
    """Traite un message JSON-RPC. → réponse (dict) ou None pour une notification."""
    mid, methode = message.get("id"), message.get("method")
    if mid is None:
        return None
    if methode == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
               "serverInfo": {"name": "bot-trading-lecture-seule", "version": "1.0"}}
    elif methode == "tools/list":
        res = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": {}}} for n, (d, _) in OUTILS.items()]}
    elif methode == "tools/call":
        nom = (message.get("params") or {}).get("name")
        if nom not in OUTILS:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "outil inconnu"}}
        donnees = OUTILS[nom][1](tableau())
        res = {"content": [{"type": "text", "text": json.dumps(donnees, ensure_ascii=False, default=str)[:50000]}]}
    elif methode == "ping":
        res = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "méthode inconnue"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def tourner(entree=sys.stdin, sortie=sys.stdout):
    for ligne in entree:
        try:
            r = repondre(json.loads(ligne))
        except (ValueError, AttributeError):
            r = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "message illisible"}}
        if r is not None:
            sortie.write(json.dumps(r, ensure_ascii=False) + "\n")
            sortie.flush()
