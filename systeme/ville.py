"""Serveur local de la VILLE 3D : montre tout en direct et reçoit les commandes de l'utilisateur.

- Adresse : http://127.0.0.1:8770 (seulement ce PC). Ce port sert aussi de « verrou » : une seule
  instance de l'orchestrateur peut l'ouvrir (voir Serveur.server_bind).
- Direct : flux d'événements (Server-Sent Events) envoyé à la page.
- Commandes : débat maintenant, analyser une vidéo, mode, pause, capture d'écran, évaluation, rejeu, tests, sauvegarde.
- Projet : lecture seule de dossiers en liste blanche (rapports, signaux, journaux...), secrets masqués.
Sécurité : jeton secret injecté dans la page, vérification de l'hôte, actions en liste fermée.
Aucune commande ne peut envoyer d'ordre de trading ni changer un garde-fou : ce système n'en a pas les moyens.
"""
import json
import os
import queue
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import evenements, fiabilite, llm, memoire, souvenirs
from . import sources, registre_appels, registre_rejeux  # 19/12/2026 (revue n°4)
from . import registre_signaux as registre
from . import registre_debats
from . import regles as _regles  # noqa: F401 (crée la table des règles apprises)
from .config import AVERTISSEMENTS_CONFIG, CONFIG, MODES, RACINE, RAPPORTS, ecrire_config, journal

PORT = int(os.environ.get("VILLE_PORT", "8770"))
JETON = secrets.token_hex(16)
DOSSIER = RACINE / "ville"
COMMANDES = queue.Queue()
from .rythme import ETAT  # revue n°7 : l'état du bot appartient au module Rythme (même objet, lu ici)
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
GARDE_FOUS = ("capital_fictif_usdt", "risque_par_signal_pct", "position_max_pct_capital", "confiance_min",
              "ratio_gain_risque_min", "validite_entree_heures", "horizon_max_heures", "frais_pct")



def _dernier_regime():
    """Régime du marché vu au dernier débat (étiquette, jamais une décision)."""
    try:
        return registre_debats.dernier_regime()
    except Exception:
        return {}


def hotes(port=None):
    port = PORT if port is None else port
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


def repond(port=None):
    """Vrai si une ville (donc un orchestrateur) tourne déjà sur ce port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT if port is None else port}/api/ping", timeout=3) as r:
            return bool(json.loads(r.read()).get("ville"))
    except Exception:
        return False


# ---------- informations ----------

def _rafraichir_cles():
    """Quels fournisseurs ont une clé dans OmniRoute (seuls les noms et l'état sont lus, jamais les clés)."""
    omni = Path.home() / ".outils-npm" / "omniroute.cmd"
    try:
        r = subprocess.run([str(omni), "providers", "list", "--json"], capture_output=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        texte = r.stdout.decode("utf-8", "replace")
        d = json.loads(texte[texte.index("{"):])
        avant = ETAT["fournisseurs_cles"]
        apres = {
            p["provider"]: {"nom": p.get("name"), "actif": p.get("isActive"), "test": p.get("testStatus"),
                            "erreur": p.get("lastError"), "teste_le": p.get("lastTested")}
            for p in d.get("providers", [])
        }
        for f, info in apres.items():  # une clé vient d'arriver ou de revenir : on réessaie ses modèles tout de suite
            if info["actif"] is not False and (f not in avant or avant[f].get("actif") is False):
                llm.lever_pauses(f)
        ETAT["fournisseurs_cles"] = apres
    except Exception as e:
        journal.warning(f"   ville : liste des clés OmniRoute illisible ({str(e)[:80]})")
    ETAT["cles_lues"] = time.time()


def _boucle_cles():
    while True:
        _rafraichir_cles()
        time.sleep(300)


def lire_cles():
    """Dernière liste connue (rafraîchie toutes les 5 minutes par un fil de fond : ne bloque jamais la page)."""
    return ETAT["fournisseurs_cles"]


def _claude():
    file_opus = RACINE.parent / "a-revoir-par-opus.md"
    en_attente = 0
    if file_opus.exists():
        en_attente = sum(1 for l in file_opus.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip().startswith("- [ ]"))
    rapports = sorted(RAPPORTS.glob("*.md"), key=lambda p: p.stat().st_mtime)[-6:] if RAPPORTS.exists() else []
    return {
        "file_opus_en_attente": en_attente,
        "rapports": [r.name for r in reversed(rapports)],
        "taches": [{"nom": "Résoudre les erreurs du bot (Claude)", "quand": "toutes les heures, seulement si le bot a signalé une erreur"}],
    }


def _json(texte, defaut):
    try:
        d = json.loads(texte or "null")
        return d if isinstance(d, type(defaut)) else defaut
    except ValueError:
        return defaut




def _sante_ia():
    """Santé des IA (définition unique, sante_ia.py) sur les modèles réellement dans les listes du bot."""
    from . import sante_ia
    listes = [m for niveau in CONFIG.get("niveaux", {}).values() for m in niveau]
    return sante_ia.bilan(listes, llm.pauses())


def instantane():
    flux = ETAT["flux"]
    from . import planificateur
    from . import rythme
    prochain = rythme.prochain_debat_s() or 0
    n = memoire.tailles()
    verdicts = []
    for d in registre_debats.recents(6):
        verdicts.append({"id": d["id"], "le": d["cree_le"], "decision": d["decision"], "confiance": d["confiance"],
                         "raisons": d["raisons"][:3], "modeles": d["modeles"], "duree_s": d["duree_s"], "mode": d["mode"]})
    signaux = []
    for s in registre.recents(8):
        j = _json(s["json"], {})
        signaux.append({"id": s["id"], "le": s["cree_le"], "decision": s["decision"], "statut": s["statut"], "r": s["resultat_r"],
                        "entree": (j.get("entree") or {}).get("prix"), "stop": j.get("stop_loss"), "objectif": j.get("take_profit"),
                        "quantite": (j.get("taille") or {}).get("quantite"), "json": j})
    analyses = []
    from . import registre_analyses
    for a in registre_analyses.dernieres(8):
        j = _json(a["json"], {})
        analyses.append({"id": a["id"], "le": a["cree_le"], "type": a["source_type"], "source": a["source"], "auteur": a["auteur"],
                         "titre": a["titre"], "biais": a["biais"], "qualite": a["qualite"], "promo": bool(j.get("signaux_promotionnels")),
                         "resume": j.get("resume")})
    return {
        "symbole": CONFIG["symbole"], "mode": CONFIG["mode"], "modes": CONFIG["modes"], "niveaux": CONFIG["niveaux"],
        "embeddings": CONFIG["modeles"]["embeddings"],
        "orchestrateur": {"pause": ETAT["pause"], "occupe": ETAT["occupe"], "prochain_cycle_s": max(0, round(prochain)),
                          "cycle_minutes": CONFIG["cycle_minutes"], "capture": CONFIG["capture_ecran"]["active"]},
        "declencheur": {"mouvement_pct": CONFIG["declencheur_mouvement_pct"], "fenetre_minutes": CONFIG["declencheur_fenetre_minutes"]},
        "reglages": {k: CONFIG[k] for k in GARDE_FOUS},
        "avertissements_config": list(AVERTISSEMENTS_CONFIG),
        "fournisseurs_cles": lire_cles(),
        "agents": evenements.AGENTS,
        "marche": {"prix": flux.prix if flux else None, "bid": flux.bid if flux else None, "ask": flux.ask if flux else None,
                   "connecte": flux.connecte if flux else False, "bougies": list(flux.bougies_1m) if flux else [],
                   "var15": flux.variation_sur(15) if flux else None},
        "memoire": n, "stats": registre.bilan(), "sources": sources.fiabilite_sources(),
        "memoire_classee": souvenirs.classee(), "regime": _dernier_regime(),
        "fiabilite": fiabilite.bilan(points_max=300),  # lecture seule : seuil choisi par l'utilisateur, argent fictif
        "consommation": registre_appels.consommation_du_mois(), "capacite": CONFIG.get("capacite_gratuite_tokens_mois", {}),
        "stats_modeles": registre_appels.stats_modeles(7), "pauses": llm.pauses(),
        "sante_ia": _sante_ia(),
        "chronologie": memoire.chronologie(80), "rejeux": registre_rejeux.lots(6),
        "verdicts": verdicts, "signaux": signaux, "analyses": analyses, "claude": _claude(),
        "evenements": evenements.derniers(150),
    }


# ---------- commandes ----------

LIEN = re.compile(r"^https?://[^\s<>\"']{4,500}$", re.I)


def _entier(valeur, mini, maxi, nom):
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or valeur != int(valeur) or not mini <= valeur <= maxi:
        raise ValueError(f"{nom} : un nombre entier entre {mini} et {maxi}")
    return int(valeur)


def action(d):
    """Exécute une commande venue de la page. Liste fermée : aucune ne touche aux garde-fous. Seuls « ordre_valider » /
    « ordre_refuser » (clic humain sur un ordre préparé) concernent un ordre."""
    if not isinstance(d, dict):
        raise ValueError("commande invalide")
    a = d.get("action")
    if a == "cycle":
        COMMANDES.put(("cycle", None))
        return "Débat demandé : il démarre dès que l'orchestrateur est libre."
    if a == "evaluer":
        COMMANDES.put(("evaluer", None))
        return "Évaluation demandée."
    if a == "analyser":
        source = str(d.get("source", "")).strip()
        if source.lower() != "ecran" and not LIEN.match(source):
            raise ValueError("donne un lien http(s) complet, ou « ecran »")
        COMMANDES.put(("analyser", source))
        return f"Analyse demandée : {source[:80]}"
    if a == "rejouer":
        jours = _entier(d.get("jours", 3), 1, 7, "jours")
        points = _entier(d.get("points", 4), 1, 12, "points")
        COMMANDES.put(("rejouer", (jours, points)))
        return f"Rejeu demandé : {points} date(s) sur {jours} jour(s). Compte quelques minutes par date."
    if a == "mode":
        if d.get("mode") not in MODES:
            raise ValueError("mode inconnu")
        ecrire_config(mode=d["mode"])
        evenements.emettre("mode", mode=d["mode"])
        journal.info(f"🎛  mode changé depuis la ville : {d['mode']}")
        return f"Mode : {d['mode']}"
    if a in ("ordre_valider", "ordre_refuser"):
        # Étape 19 : SEUL chemin qui envoie un ordre, et seulement depuis ce clic humain (jeton + hôte vérifiés).
        from . import ordres
        oid = str(d.get("id", ""))[:40]
        try:
            return ordres.valider(oid, par="humain") if a == "ordre_valider" else ordres.refuser(oid)
        except ordres.ErreurOrdre as e:
            raise ValueError(str(e)) from None
    if a in ("pause", "reprendre"):
        from . import rythme
        rythme.mettre_en_pause(a == "pause")
        evenements.emettre("orchestrateur", pause=ETAT["pause"])
        journal.info("⏸  débats automatiques en pause" if ETAT["pause"] else "▶  débats automatiques repris")
        return "Débats automatiques en pause" if ETAT["pause"] else "Débats automatiques repris"
    if a == "capture":
        active = bool(d.get("active"))
        ecrire_config(capture_ecran={"active": active})
        evenements.emettre("orchestrateur", capture=active)
        return "Capture d'écran " + ("activée" if active else "désactivée")
    if a == "tache":
        return tache(d.get("tache"))
    if a in ("tout_relancer", "tout_arreter"):
        # 18/12/2026 : bouton du tableau. Le script tourne DÉTACHÉ (il survit à l'arrêt du bot qui l'a lancé).
        import subprocess
        import sys
        script = Path(__file__).resolve().parent / "tout_relancer.py"
        drapeaux = 0
        for nom in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_BREAKAWAY_FROM_JOB", "CREATE_NO_WINDOW"):
            drapeaux |= getattr(subprocess, nom, 0)
        subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(script), "relancer" if a == "tout_relancer" else "arreter"],
                         cwd=str(script.parent.parent), close_fds=True, creationflags=drapeaux,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        journal.info("⟳  tout relancer demandé depuis le tableau" if a == "tout_relancer" else "■  tout arrêter demandé depuis le tableau")
        return ("Tout se relance : bot, OmniRoute, IA locale (environ 1 à 2 min ; la page reviendra seule)"
                if a == "tout_relancer" else "Tout s'arrête : bot, OmniRoute, IA locale. Pour relancer : « Tout relancer.bat » sur le bureau")
    if a == "valider_propositions":  # argent fictif seulement : l'exécuteur refuse tout mode non fictif
        from . import propositions
        return propositions.lancer_passe()
    raise ValueError("action inconnue")


# ---------- accès au projet (lecture seule) et tâches sûres ----------

PROJET = RACINE.parent
# Liste blanche : seuls ces dossiers sont lisibles depuis la ville, sans sous-dossier, et seulement ces extensions.
ZONES = {
    "rapports": (RACINE / "rapports", "Rapports (rejeux, bilans, occasions)"),
    "signaux": (RACINE / "signaux", "Signaux écrits par l'orchestrateur"),
    "journaux": (RACINE / "journaux", "Journaux de l'orchestrateur"),
    "videos": (RACINE / "videos", "Analyses de vidéos"),
    "documents": (RACINE, "Réglages et mode d'emploi"),
}
DOCUMENTS = {"config.json", "LISEZ-MOI.md", "liens.txt"}  # dans la zone « documents », seulement ceux-là
EXTENSIONS = {".md", ".txt", ".json", ".jsonl", ".log", ".csv"}
NOM_SUR = re.compile(r"[\w\-. ()']{1,120}")
NOM_SECRET = re.compile(r"(\.env|secret|password|mot.?de.?passe|credential|token|jeton|cookie|\.key$|\.pem$)", re.I)
MOTIF_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{30,}|nvapi-[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}|"
                          r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?i:(?:api[_-]?key|secret|password|token)\"?\s*[:=]\s*\"?)[A-Za-z0-9_\-/+.]{6,})")
TAILLE_MAX = 300_000  # au-delà, on montre la fin du fichier (les journaux grossissent par la fin)
TACHES = {"en_cours": None, "derniere": None}
_VERROU_TACHE = threading.Lock()


def _fichiers_zone(zone):
    dossier = ZONES[zone][0]
    if not dossier.is_dir():
        return []
    res = []
    for f in dossier.iterdir():
        if (f.is_file() and f.suffix.lower() in EXTENSIONS and not NOM_SECRET.search(f.name)
                and (zone != "documents" or f.name in DOCUMENTS)):
            s = f.stat()
            res.append({"nom": f.name, "taille": s.st_size, "modifie": s.st_mtime})
    return sorted(res, key=lambda x: -x["modifie"])[:200]


def projet():
    return {"zones": [{"id": z, "titre": ZONES[z][1], "fichiers": _fichiers_zone(z)} for z in ZONES],
            "taches": TACHES, "racine": PROJET.name}


def lire_fichier(zone, nom):
    """Lit un fichier de la liste blanche. Les secrets éventuels sont masqués. Lève ValueError si refusé."""
    if zone not in ZONES or not isinstance(nom, str) or not NOM_SUR.fullmatch(nom) or nom.startswith("."):
        raise ValueError("fichier refusé")
    if NOM_SECRET.search(nom) or Path(nom).suffix.lower() not in EXTENSIONS or (zone == "documents" and nom not in DOCUMENTS):
        raise ValueError("fichier refusé")
    dossier = ZONES[zone][0].resolve()
    chemin = (dossier / nom).resolve()
    if chemin.parent != dossier or not chemin.is_file():
        raise FileNotFoundError(nom)
    taille = chemin.stat().st_size
    with chemin.open("rb") as f:
        if taille > TAILLE_MAX:
            f.seek(taille - TAILLE_MAX)
        brut = f.read()
    texte = brut.decode("utf-8", errors="replace").lstrip("﻿")
    texte, masques = MOTIF_SECRET.subn("[masqué]", texte)
    return {"zone": zone, "nom": nom, "taille": taille, "modifie": chemin.stat().st_mtime,
            "coupe": taille > TAILLE_MAX, "masques": masques, "texte": texte}


def _tache(nom, commande, cwd, delai):
    """Lance une tâche sûre en arrière-plan (une seule à la fois) et annonce le résultat dans le direct."""
    with _VERROU_TACHE:  # deux clics simultanés ne lancent pas deux tâches
        if TACHES["en_cours"]:
            raise ValueError(f"une tâche tourne déjà : {TACHES['en_cours']['nom']}")
        TACHES["en_cours"] = {"nom": nom, "debut": time.time()}
    evenements.emettre("tache", nom=nom, etat="debut")

    def travail():
        debut = time.time()
        try:
            r = subprocess.run(commande, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=delai, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            sortie = ((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()
            ok = r.returncode == 0
        except Exception as e:  # délai dépassé, programme absent...
            sortie, ok = [f"{type(e).__name__} : {str(e)[:200]}"], False
        resume = next((l for l in reversed(sortie) if l.strip()), "")[:300]
        TACHES["derniere"] = {"nom": nom, "ok": ok, "fin": time.time(), "duree": round(time.time() - debut, 1),
                              "resume": resume, "sortie": "\n".join(sortie[-60:])[-6000:]}
        TACHES["en_cours"] = None
        evenements.emettre("tache", nom=nom, etat="fin", ok=ok, resume=resume, duree=TACHES["derniere"]["duree"])
        journal.info(f"🧰 tâche « {nom} » : {'réussie' if ok else 'ÉCHEC'} ({resume[:120]})")

    threading.Thread(target=travail, daemon=True, name=f"tache-{nom}").start()
    return f"« {nom} » lancé : le résultat s'affichera dans le direct."


def tache(nom):
    import sys
    if nom == "tester":
        return _tache("tests automatiques", [sys.executable, "orchestrateur.py", "tester"], RACINE, 900)
    if nom == "sauvegarder":
        script = PROJET / "outils" / "sauvegarder-projet.ps1"
        if not script.is_file():
            raise ValueError("outils\\sauvegarder-projet.ps1 introuvable")
        return _tache("sauvegarde du projet", ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                      PROJET, 900)
    raise ValueError("tâche inconnue")


# ---------- serveur HTTP ----------

class Gestion(BaseHTTPRequestHandler):
    server_version = "VilleAgents/2.0"
    timeout = 30  # une requête qui n'envoie jamais son corps ne bloque pas un fil indéfiniment

    def log_message(self, *args):
        pass

    def _entetes_secu(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")

    def _envoyer(self, code, corps, type_, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self._entetes_secu()
        for nom, valeur in extra:
            self.send_header(nom, valeur)
        self.end_headers()
        self.wfile.write(corps)

    def _json(self, code, obj):
        self._envoyer(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _hote_ok(self):
        return self.headers.get("Host", "") in hotes(self.server.server_address[1])

    def _jeton_ok(self, params=None):
        j = self.headers.get("X-Jeton") or ((params or {}).get("jeton") or [""])[0]
        return secrets.compare_digest(j.encode("utf-8", "replace"), JETON.encode())

    def do_GET(self):
        try:
            self._get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:  # une erreur dans une page ne doit jamais faire tomber le serveur
            journal.warning(f"   ville : erreur sur {self.path[:60]} ({type(e).__name__} {str(e)[:120]})")
            try:
                self._json(500, {"erreur": "erreur interne"})
            except OSError:
                pass

    def _get(self):
        if not self._hote_ok():
            return self._json(403, {"erreur": "hôte refusé"})
        url = urlparse(self.path)
        params = parse_qs(url.query)
        if url.path == "/api/ping":
            return self._json(200, {"ville": True, "version": 2, "symbole": CONFIG["symbole"]})
        if url.path in ("/", "/index.html"):
            nonce = secrets.token_urlsafe(16)
            page = (DOSSIER / "index.html").read_text(encoding="utf-8").replace("__JETON__", JETON).replace("__NONCE__", nonce)
            csp = ("default-src 'self'; "
                   f"script-src 'self' https://cdn.jsdelivr.net 'nonce-{nonce}'; "
                   "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; "
                   "worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            return self._envoyer(200, page.encode("utf-8"), TYPES[".html"], [("Content-Security-Policy", csp)])
        if url.path == "/controle":  # étape 20 : tableau de contrôle (2D, sans bibliothèque externe)
            nonce = secrets.token_urlsafe(16)
            page = (DOSSIER / "controle.html").read_text(encoding="utf-8").replace("__JETON__", JETON).replace("__NONCE__", nonce)
            csp = (f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                   "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            return self._envoyer(200, page.encode("utf-8"), TYPES[".html"], [("Content-Security-Policy", csp)])
        if url.path == "/placements":  # vue des placements avec courbes (18/12/2026, 2D, sans bibliothèque externe)
            nonce = secrets.token_urlsafe(16)
            page = (DOSSIER / "placements.html").read_text(encoding="utf-8").replace("__JETON__", JETON).replace("__NONCE__", nonce)
            csp = (f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                   "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            return self._envoyer(200, page.encode("utf-8"), TYPES[".html"], [("Content-Security-Policy", csp)])
        if url.path.startswith("/fichiers/"):
            nom = url.path[len("/fichiers/"):]
            chemin = (DOSSIER / nom).resolve()
            if not re.fullmatch(r"[a-z0-9\-]+\.(js|css)", nom) or chemin.parent != DOSSIER.resolve() or not chemin.exists():
                return self._json(404, {"erreur": "introuvable"})
            return self._envoyer(200, chemin.read_bytes(), TYPES[chemin.suffix])
        # Jeton dans l'en-tête X-Jeton ; dans l'adresse SEULEMENT pour /api/direct (EventSource ne sait pas
        # envoyer d'en-tête) : ailleurs, un jeton dans l'URL finirait dans l'historique du navigateur.
        if not self._jeton_ok(params if url.path == "/api/direct" else None):
            return self._json(403, {"erreur": "jeton manquant"})
        if url.path == "/api/etat":
            return self._json(200, instantane())
        if url.path == "/api/rechercher":
            q = (params.get("q") or [""])[0][:300]
            res = souvenirs.rechercher(q, 6) if q.strip() else []
            return self._json(200, [{"type": r["type"], "le": r["cree_le"], "similarite": r["similarite"], "texte": r["texte"][:500]} for r in res])
        if url.path == "/api/debat":
            ident = (params.get("id") or [""])[0]
            d = registre_debats.complet(int(ident)) if ident.isdigit() else None
            if not d:
                return self._json(404, {"erreur": "débat introuvable"})
            d.pop("contexte", None)  # volumineux et déjà visible ailleurs
            return self._json(200, d)
        if url.path == "/api/rejeu":
            lot = (params.get("lot") or [""])[0]
            if not re.fullmatch(r"[A-Za-z0-9\-]{1,60}", lot):
                return self._json(400, {"erreur": "lot invalide"})
            return self._json(200, list(reversed(registre_rejeux.liste(lot, 30))))
        if url.path == "/api/projet":
            return self._json(200, projet())
        if url.path == "/api/controle":
            from . import controle
            return self._json(200, controle.tableau(ETAT))
        if url.path == "/api/placements":
            from . import placements
            return self._json(200, placements.donnees())
        if url.path == "/api/bougies":
            from . import placements
            try:
                return self._json(200, placements.bougies((params.get("symbole") or [""])[0], (params.get("unite") or ["1h"])[0],
                                                          int((params.get("nombre") or ["168"])[0])))
            except ValueError as e:
                return self._json(400, {"erreur": str(e)})
            except Exception:
                return self._json(502, {"erreur": "Binance ne répond pas"})
        if url.path == "/api/propositions":
            from . import propositions
            return self._json(200, propositions.liste())
        if url.path == "/api/projet/fichier":
            try:
                return self._json(200, lire_fichier((params.get("zone") or [""])[0], (params.get("nom") or [""])[0]))
            except ValueError:
                return self._json(403, {"erreur": "fichier refusé (hors liste blanche)"})
            except FileNotFoundError:
                return self._json(404, {"erreur": "fichier introuvable"})
        if url.path == "/api/direct":
            return self._direct()
        return self._json(404, {"erreur": "introuvable"})

    def _direct(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self._entetes_secu()
        self.end_headers()
        q = evenements.abonner()
        try:
            self.wfile.write(b"retry: 3000\n\n")
            while True:
                try:
                    evt = q.get(timeout=15)
                    self.wfile.write(f"data: {json.dumps(evt, ensure_ascii=False, default=str)}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": battement\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            evenements.desabonner(q)

    def _vider_corps(self):
        """Lit (au plus 20 000 octets) le corps d'une requête refusée : sous Windows, répondre sans l'avoir lu fait
        parfois couper la connexion (WinError 10053) et le client ne reçoit jamais le refus. Le refus reste identique."""
        try:
            taille = int(self.headers.get("Content-Length", "0"))
            if 0 < taille <= 20000:
                self.rfile.read(taille)
        except (ValueError, OSError):
            pass

    def _jeter_corps(self, taille, plafond=1_000_000, delai=2.0):
        """Après un refus 413 DÉJÀ envoyé : lit puis jette le corps trop gros, par petits morceaux, sans jamais
        le garder ni l'analyser. Sous Windows, fermer la connexion avec des octets non lus la coupe net
        (WinError 10053) et le client ne voit pas le refus. Bornes : 1 Mo et 2 secondes AU TOTAL, puis fermeture.
        L'échéance est globale : chaque lecture fait une seule réception (`read1`) et n'attend que le temps
        restant, donc un envoi au compte-gouttes ne retient pas le serveur (revue de Codex, 13/11/2026).
        La limite acceptée reste 20 000 octets : rien de ce qui est lu ici n'est utilisé."""
        self.close_connection = True
        try:
            fin = time.monotonic() + delai
            reste = min(max(taille, 0), plafond)
            while reste > 0:
                attente = fin - time.monotonic()
                if attente <= 0:
                    break
                self.connection.settimeout(attente)
                morceau = self.rfile.read1(min(reste, 8192))
                if not morceau:
                    break
                reste -= len(morceau)
        except (OSError, ValueError):
            pass

    def do_POST(self):
        try:
            if not self._hote_ok() or not self._jeton_ok():
                self._vider_corps()
                return self._json(403, {"erreur": "refusé"})
            if urlparse(self.path).path != "/api/action" or "application/json" not in self.headers.get("Content-Type", ""):
                self._vider_corps()
                return self._json(400, {"erreur": "requête invalide"})
            try:
                taille = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._json(400, {"erreur": "requête invalide"})
            if taille < 0 or taille > 20000:
                self._json(413, {"erreur": "trop gros"})
                return self._jeter_corps(taille)
            try:
                message = action(json.loads(self.rfile.read(taille) or b"{}"))
                return self._json(200, {"ok": True, "message": message})
            except (ValueError, UnicodeDecodeError) as e:  # JSONDecodeError est un ValueError
                return self._json(400, {"ok": False, "message": str(e)[:200]})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            journal.warning(f"   ville : commande en erreur ({type(e).__name__} {str(e)[:120]})")
            try:
                self._json(500, {"ok": False, "message": "erreur interne"})
            except OSError:
                pass


class Serveur(ThreadingHTTPServer):
    """Écoute sur 127.0.0.1 seulement, et de façon EXCLUSIVE.

    Sous Windows, le réglage par défaut (SO_REUSEADDR) laisse deux programmes écouter le même port : deux
    orchestrateurs pouvaient donc tourner en même temps. SO_EXCLUSIVEADDRUSE l'interdit.
    """
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def ouvrir(port=None):
    """Réserve le port (lève OSError s'il est déjà pris) et renvoie le serveur, pas encore démarré."""
    return Serveur(("127.0.0.1", PORT if port is None else port), Gestion)  # port 0 = port libre (tests)


def demarrer(flux, serveur=None):
    ETAT["flux"] = flux
    serveur = serveur or ouvrir()
    threading.Thread(target=serveur.serve_forever, daemon=True, name="ville").start()
    threading.Thread(target=_boucle_cles, daemon=True, name="cles").start()
    adresse = f"http://127.0.0.1:{serveur.server_address[1]}"
    journal.info(f"🏙  ville 3D en direct : {adresse}")
    return adresse
