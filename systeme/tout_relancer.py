"""Tout arrêter / tout relancer (18/12/2026, voulu par l'utilisateur) : le bot, OmniRoute et l'IA locale (Ollama).

Usage : python -I systeme\\tout_relancer.py arreter | relancer
- arreter  : coupe le bot (et ses programmes enfants : ffmpeg, yt-dlp…), OmniRoute et Ollama, puis VÉRIFIE que plus rien
             ne tourne et que les ports 8770, 20128 et 11434 sont fermés. Crée donnees/ARRET_BOT : aucun surveillant ne
             relance le bot tant qu'on n'a pas appuyé sur « relancer ».
- relancer : arrête tout comme ci-dessus, puis relance Ollama → OmniRoute → le bot, dans cet ordre, et VÉRIFIE que chacun
             répond. Les clés Testnet sont reprises des variables de l'utilisateur Windows (jamais affichées).
Rien n'est téléchargé, rien de payant. Bibliothèque standard seulement. Journal : journaux/tout-relancer.log.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
JOURNAL = RACINE / "journaux" / "tout-relancer.log"
ARRET = RACINE / "donnees" / "ARRET_BOT"
PORTS = {"bot": 8770, "omniroute": 20128, "ollama": 11434}
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOCAL = os.environ.get("LOCALAPPDATA", "")
OLLAMA_APPLI = Path(LOCAL) / "Programs" / "Ollama" / "ollama app.exe"
OLLAMA_SERVEUR = Path(LOCAL) / "Programs" / "Ollama" / "ollama.exe"  # 19/12/2026 : serveur seul, sans fenêtre
NPM = Path(os.environ.get("USERPROFILE", "")) / ".outils-npm"
CLES = ("BINANCE_TESTNET_CLE", "BINANCE_TESTNET_SECRET")


def dire(texte):
    ligne = f"{datetime.now():%d/%m %H:%M:%S}  {texte}"
    try:
        print(ligne, flush=True)
    except (UnicodeEncodeError, OSError):  # console sans UTF-8 (cp1252) ou absente : on n'arrête pas tout pour un symbole
        try:
            print(ligne.encode("ascii", "replace").decode(), flush=True)
        except OSError:
            pass
    try:
        JOURNAL.parent.mkdir(exist_ok=True)
        with JOURNAL.open("a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    except OSError:
        pass


def port_ouvert(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def processus():
    """Liste (pid, parent, nom, ligne de commande) de tous les processus de l'utilisateur."""
    cmd = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine | "
           "ConvertTo-Json -Compress")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=60,
                       creationflags=SANS_FENETRE)
    try:
        d = json.loads(r.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        return []
    return [(p["ProcessId"], p["ParentProcessId"], (p["Name"] or "").lower(), p["CommandLine"] or "") for p in d]


def _moi_et_mes_parents(liste):
    """Ce script et ses parents qui sont AUSSI ce script (le lanceur du .venv). Jamais le bot qui l'a démarré depuis
    le bouton du tableau : lui doit être coupé (le script tourne détaché et survit)."""
    infos, pid = {p[0]: p for p in liste}, os.getpid()
    a_garder = {pid}
    pid = infos.get(pid, (0, 0))[1]
    while pid in infos and "tout_relancer.py" in infos[pid][3] and pid not in a_garder:
        a_garder.add(pid)
        pid = infos[pid][1]
    return a_garder


def cibles(liste):
    """→ {programme: [pid…]} : le bot et TOUS ses descendants, OmniRoute, Ollama. Jamais ce script ni ses parents."""
    proteges = _moi_et_mes_parents(liste)
    enfants = {}
    for pid, parent, _, _ in liste:
        enfants.setdefault(parent, []).append(pid)

    def descendants(racines):
        vus, pile = set(), list(racines)
        while pile:
            p = pile.pop()
            if p not in vus:
                vus.add(p)
                pile += enfants.get(p, [])
        return vus
    bot = [p for p, _, n, c in liste if (n.startswith("python") and "orchestrateur.py" in c and " lancer" in c)
           or (n == "cmd.exe" and "Lancer l'orchestrateur.bat" in c)]  # la fenêtre du lanceur part aussi
    omni = [p for p, _, n, c in liste if n in ("node.exe", "omniroute.exe") and "omniroute" in c.lower()
            and "claude" not in c.lower()]  # jamais Claude Code lui-même
    olla = [p for p, _, n, _ in liste if n in ("ollama.exe", "ollama app.exe")]
    return {nom: sorted(descendants(r) - proteges) for nom, r in (("bot", bot), ("omniroute", omni), ("ollama", olla))}


def tuer(pids):
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=SANS_FENETRE)


def arreter():
    dire("■ ARRÊT de tout : bot, OmniRoute, IA locale")
    ARRET.parent.mkdir(exist_ok=True)
    ARRET.write_text("arrêt demandé par le bouton « Tout arrêter »\n", encoding="utf-8")
    try:  # arrêt propre d'OmniRoute d'abord (il range ses fichiers)
        env = dict(os.environ, PATH=f"{NPM};{os.environ.get('ProgramFiles', '')}\\nodejs;{os.environ.get('PATH', '')}")
        subprocess.run(["cmd", "/c", "omniroute.cmd", "stop"], capture_output=True, timeout=30, env=env, creationflags=SANS_FENETRE)
    except (OSError, subprocess.TimeoutExpired):
        pass
    for essai in range(3):
        restes = {k: v for k, v in cibles(processus()).items() if v}
        if not restes:
            break
        for nom, pids in restes.items():
            dire(f"   coupe {nom} ({len(pids)} programme(s))")
            tuer(pids)
        time.sleep(2)
    for _ in range(15):
        if not any(port_ouvert(p) for p in PORTS.values()):
            break
        time.sleep(1)
    restes = {k: v for k, v in cibles(processus()).items() if v}
    ports = [f"{n} ({p})" for n, p in PORTS.items() if port_ouvert(p)]
    if restes or ports:
        dire(f"✘ il reste : {restes or ''} {('ports ouverts : ' + ', '.join(ports)) if ports else ''}")
        return False
    dire("✔ tout est coupé : aucun programme restant, ports 8770, 20128 et 11434 fermés")
    return True


def _attendre(test, secondes):
    fin = time.time() + secondes
    while time.time() < fin:
        if test():
            return True
        time.sleep(1)
    return False


def _http(url):
    try:
        urllib.request.urlopen(url, timeout=3).read(100)
        return True
    except OSError as e:
        return getattr(e, "code", None) is not None  # une réponse HTTP (même 401/404) = le serveur répond


def _cles_utilisateur(env):
    """Reprend les clés Testnet des variables de l'utilisateur Windows (sans jamais les afficher)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            for nom in CLES:
                try:
                    env[nom] = winreg.QueryValueEx(k, nom)[0]
                except OSError:
                    pass
    except ImportError:
        pass
    return env


HORS_DU_JOB = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB


def _lancer(args, **options):
    """18/12/2026 : lance un programme qui survit à la fermeture de celui qui l'a lancé (session Claude, fenêtre…).
    Si Windows refuse de le sortir du groupe de programmes du parent, on le lance quand même normalement."""
    drapeaux = options.pop("creationflags", SANS_FENETRE)
    try:
        return subprocess.Popen(args, creationflags=drapeaux | HORS_DU_JOB, **options)
    except OSError:
        return subprocess.Popen(args, creationflags=drapeaux, **options)


def ollama_repond():
    return _http("http://127.0.0.1:11434/api/version")


def demarrer_ollama(dire_=None):
    """LE démarreur de l'IA locale (un seul, aussi appelé par orchestrateur.py). 19/12/2026 : on lance le serveur
    « ollama serve » sans fenêtre (l'application de bureau ouvrait sa fenêtre), hors du groupe du programme
    qui le lance (il survit au bot). → True si Ollama répond."""
    dire_ = dire_ or dire
    if ollama_repond():
        return True
    serveur = OLLAMA_SERVEUR if OLLAMA_SERVEUR.is_file() else OLLAMA_APPLI if OLLAMA_APPLI.is_file() else None
    if serveur is None:
        dire_("   Ollama introuvable : le bot passera par les IA gratuites")
        return False
    _lancer([str(serveur), "serve"] if serveur == OLLAMA_SERVEUR else [str(serveur)], close_fds=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _attendre(ollama_repond, 45)




def _demarrer_omniroute():
    env = dict(os.environ, PATH=f"{NPM};{os.environ.get('ProgramFiles', '')}\\nodejs;{os.environ.get('PATH', '')}")
    _lancer(["cmd", "/c", "omniroute.cmd", "serve", "--daemon", "--no-open", "--no-tray"], env=env,
            close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _attendre(lambda: _http("http://127.0.0.1:20128/api/health"), 60)


def _demarrer_bot():
    env_bot = _cles_utilisateur(dict(os.environ, PYTHONUTF8="1"))
    lanceur = RACINE / "Lancer l'orchestrateur.bat"
    _lancer(["cmd", "/c", "start", "Orchestrateur (bot de trading)", "/min", str(lanceur), "--sans-navigateur"],
            cwd=str(RACINE), env=env_bot, close_fds=True)
    return _attendre(lambda: _http("http://127.0.0.1:8770/api/ping"), 120)


def demarrer_manquants():
    """18/12/2026 (surveillant) : démarre seulement ce qui est éteint (IA locale, OmniRoute, bot), sans rien couper.
    Jamais si donnees/ARRET_BOT existe (arrêt voulu par l'utilisateur)."""
    if ARRET.exists():
        dire("   arrêt demandé (donnees/ARRET_BOT) : rien n'est démarré")
        return False
    ok = {}
    if not port_ouvert(PORTS["ollama"]):
        dire("   IA locale éteinte : je la démarre")
        ok["ollama"] = demarrer_ollama()
    if not port_ouvert(PORTS["omniroute"]):
        dire("   OmniRoute éteint : je le démarre")
        ok["omniroute"] = _demarrer_omniroute()
    if not port_ouvert(PORTS["bot"]):
        dire("   bot éteint : je le démarre")
        ok["bot"] = _demarrer_bot()
    if ok:
        dire("   surveillant : " + "   ".join(f"{n} {'✔' if v else '✘'}" for n, v in ok.items()))
    return all(ok.values()) if ok else True


def relancer():
    if not arreter():
        dire("   un programme résiste : nouvel essai d'arrêt")
        if not arreter():
            dire("✘ relance annulée : tout n'a pas pu être coupé (voir ci-dessus)")
            return False
    dire("▶ RELANCE : IA locale → OmniRoute → bot")
    ok = {"ollama": demarrer_ollama()}
    ok["omniroute"] = _demarrer_omniroute()
    dire(f"   IA locale : {'✔' if ok['ollama'] else '✘'}   OmniRoute : {'✔' if ok['omniroute'] else '✘'}")
    try:
        ARRET.unlink()
    except FileNotFoundError:
        pass
    ok["bot"] = _demarrer_bot()
    resume = "   ".join(f"{n} {'✔' if v else '✘'}" for n, v in ok.items())
    if all(ok.values()):
        dire(f"✔ tout est relancé et répond : {resume}  →  tableau : http://127.0.0.1:8770/")
    else:
        dire(f"⚠ relance incomplète : {resume}")
    return ok["bot"]


if __name__ == "__main__":
    action = (sys.argv[1:] or ["relancer"])[0]
    if action not in ("arreter", "relancer"):
        sys.exit("usage : tout_relancer.py arreter | relancer")
    sys.exit(0 if (arreter() if action == "arreter" else relancer()) else 1)
