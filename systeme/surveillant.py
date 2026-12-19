"""Surveillant (étape 4, rubrique 2, 17/12/2026) : relance l'orchestrateur s'il a planté.

Lancé toutes les 5 min (et à l'ouverture de session) par une tâche planifiée Windows que l'utilisateur installe
lui-même avec « Installer le surveillant du bot.bat » (sans droits administrateur, aucun .exe fait maison).

Règles :
- jamais de relance si le dernier état est « arrete » (arrêt voulu) ou si donnees/ARRET_BOT existe ;
- relance si le cœur a plus de 10 min, si son processus n'existe plus, ou s'il dit « plante » ;
- au plus 5 relances par heure ; au-delà, plus rien et une alerte dans messages-pour-claude.md.
Argent fictif seulement : relancer l'orchestrateur ne change aucun réglage et n'envoie aucun ordre.
"""
import ctypes
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from systeme import coeur  # noqa: E402
from systeme.config import DONNEES  # noqa: E402

VIEUX_S = 10 * 60
MAX_PAR_HEURE = 5
JOURNAL = DONNEES / "surveillant.json"
ARRET = DONNEES / "ARRET_BOT"
MESSAGES = RACINE / "messages-pour-claude.md"


def processus_existe(pid):
    if not pid:
        return False
    if sys.platform != "win32":
        try:
            import os
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def decider(c, maintenant, relances, arret_demande, existe=processus_existe):
    """Renvoie (action, raison) ; action = "rien", "relancer" ou "bloque". Pur : facile à tester."""
    if arret_demande:
        return "rien", "arrêt demandé (donnees/ARRET_BOT)"
    if c and c.get("etat") == "arrete":
        return "rien", "arrêté volontairement"
    if c and c.get("etat") != "plante" and maintenant - c.get("heure", 0) < VIEUX_S and existe(c.get("pid")):
        return "rien", "vivant"
    recentes = [t for t in relances if maintenant - t < 3600]
    if len(recentes) >= MAX_PAR_HEURE:
        return "bloque", f"{len(recentes)} relances dans l'heure : je m'arrête"
    if not c:
        return "relancer", "aucun battement de cœur"
    if c.get("etat") == "plante":
        return "relancer", "plantage signalé"
    if not existe(c.get("pid")):
        return "relancer", "processus disparu"
    return "relancer", f"cœur vieux de {int((maintenant - c.get('heure', 0)) // 60)} min"


def _lire_journal():
    try:
        return json.loads(JOURNAL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"relances": [], "bloque_le": None}


def _alerter(texte):
    ligne = f"\n- {datetime.now().isoformat(timespec='minutes')} — SURVEILLANT : {texte}\n"
    try:
        with open(MESSAGES, "a", encoding="utf-8") as f:
            f.write(ligne)
    except OSError:
        pass


def relancer():
    """18/12/2026 : démarre tout ce qui est éteint (IA locale, OmniRoute, bot), pas seulement le bot : après une coupure
    de courant ou une fermeture de session, OmniRoute est éteint aussi et le bot relancé seul ne pourrait pas débattre.
    Les programmes sont lancés hors du groupe du surveillant (ils survivent à sa fin)."""
    from systeme import tout_relancer
    tout_relancer.demarrer_manquants()


def services_eteints():
    """Vrai si OmniRoute ou l'IA locale ne répondent plus (le bot, lui, est jugé par son battement de cœur)."""
    from systeme import tout_relancer
    return not tout_relancer.port_ouvert(tout_relancer.PORTS["omniroute"])


def main():
    maintenant = time.time()
    j = _lire_journal()
    action, raison = decider(coeur.lire(), maintenant, j.get("relances", []), ARRET.exists())
    if action == "rien" and raison == "vivant" and services_eteints() and not ARRET.exists():
        action, raison = "relancer", "OmniRoute éteint"
    if action == "relancer":
        relancer()
        j["relances"] = [t for t in j.get("relances", []) if maintenant - t < 3600] + [maintenant]
        j["derniere"] = {"le": datetime.now().isoformat(timespec="seconds"), "raison": raison}
        _alerter(f"orchestrateur relancé ({raison}) — redémarrage après coupure")
    elif action == "bloque" and not j.get("bloque_le"):
        j["bloque_le"] = datetime.now().isoformat(timespec="seconds")
        _alerter(f"{raison}. Plus aucune relance automatique : regarde le journal du bot.")
    if action == "rien" and raison == "vivant":
        j["bloque_le"] = None
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    JOURNAL.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
    print(f"surveillant : {action} ({raison})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
