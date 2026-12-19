"""Réglages, dossiers et journal du système.

- config.json est lu une fois au démarrage, complété par les valeurs par défaut et VÉRIFIÉ :
  une valeur de risque hors bornes est ramenée du côté PRUDENT (jamais l'inverse).
- S'il est abîmé (virgule oubliée...), on repart de la dernière version valide (config.json.bak).
- ecrire_config() modifie config.json sans risque de le corrompre (fichier temporaire + copie .bak).
- Le journal tourne : 5 fichiers de 2 Mo au plus (orchestrateur.log, .log.1, ...).
"""
import copy
import json
import logging
import os
import re
import sys
import threading
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
# Bac à sable (tests automatiques) : données, signaux et journaux vont dans un dossier à part.
_BAC = os.environ.get("ORCHESTRATEUR_BAC_A_SABLE")
_BASE_DONNEES = Path(_BAC) if _BAC else RACINE
DONNEES = _BASE_DONNEES / "donnees"
SIGNAUX = _BASE_DONNEES / "signaux"
JOURNAUX = _BASE_DONNEES / "journaux"
RAPPORTS = RACINE / "rapports"
VIDEOS_A_ANALYSER = RACINE / "videos" / "a-analyser"
VIDEOS_ANALYSEES = RACINE / "videos" / "analysees"
LIENS = RACINE / "liens.txt"
FICHIER_CONFIG = RACINE / "config.json"

for dossier in (DONNEES, SIGNAUX, JOURNAUX, RAPPORTS, VIDEOS_A_ANALYSER, VIDEOS_ANALYSEES):
    dossier.mkdir(parents=True, exist_ok=True)
if not LIENS.exists():
    LIENS.write_text(
        "# Colle ici un lien de vidéo par ligne (YouTube, X, Reddit, forum...).\n"
        "# L'orchestrateur les analyse une seule fois. Les lignes qui commencent par # sont ignorées.\n",
        encoding="utf-8",
    )

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ---------- journal (avec rotation) ----------
journal = logging.getLogger("orchestrateur")
if not journal.handlers:
    journal.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%d/%m %H:%M:%S")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    journal.addHandler(console)
    try:
        fichier = RotatingFileHandler(JOURNAUX / "orchestrateur.log", maxBytes=2_000_000, backupCount=4,
                                      encoding="utf-8", delay=True)
        fichier.setFormatter(fmt)
        journal.addHandler(fichier)
    except OSError:
        pass


# ---------- valeurs par défaut et bornes de sécurité ----------
DEFAUTS = {
    "omniroute": "http://127.0.0.1:20128/v1",
    "symbole": "BTCUSDT",
    "mode": "auto",
    "cycle_minutes": 60,
    "declencheur_mouvement_pct": 1.5,
    "declencheur_fenetre_minutes": 15,
    "pause_min_entre_cycles_minutes": 20,
    "evaluation_minutes": 15,
    "capital_fictif_usdt": 10000,
    "risque_par_signal_pct": 1.0,
    "position_max_pct_capital": 25,
    "confiance_min": 0.6,
    "ratio_gain_risque_min": 1.5,
    "validite_entree_heures": 2,
    "horizon_max_heures": 72,
    "frais_pct": 0.1,
    "glissement_pct": 0.05,
    "taux_sans_risque_pct_an": 0.0,
    "date_limite_modeles": "2026-12-17T00:00:00Z",
    "evaluation_analyses_heures_par_defaut": 24,
    "limites_par_minute": {"ovh": 2},
    "modeles_lents": [],
    "juges_exclus": [],
    "capacite_gratuite_tokens_mois": {},
    "modeles": {"embeddings": "gemini/gemini-embedding-001"},
    "video": {"images_par_video": 8, "largeur_images": 768, "transcription_max_caracteres": 40000,
              "audio_max_minutes": 10, "duree_max_minutes": 120},
    "capture_ecran": {"active": False, "minutes": 15, "zone": None},
    "rejeu": {"jours": 3, "points": 6, "mode": "economie"},
    # Trader Skills (lecture seule) : actualités et cours ajoutés au débat ; trader-broker interdit (systeme/skills.py)
    "skills": {"actif": True, "ttl_minutes": 60, "sec_user_agent": ""},
    # Veille vidéo (systeme/veille.py) : chaînes de chaines-video.json, flux RSS lus toutes les `minutes`
    "veille_video": {"actif": True, "minutes": 30, "age_max_heures": 48, "max_par_tour": 2},
}

# (minimum, maximum, côté prudent) : une valeur hors bornes est ramenée DANS les bornes.
# Les bornes sont plus larges que les réglages actuels : elles ne bloquent qu'une erreur de frappe
# (ex. 10 % de risque au lieu de 1 %). Elles ne rendent jamais le système plus risqué.
BORNES = {
    "risque_par_signal_pct": (0.05, 2.0),
    "position_max_pct_capital": (1, 50),
    "confiance_min": (0.5, 1.0),
    "ratio_gain_risque_min": (1.0, 10.0),
    "frais_pct": (0.0, 2.0),
    "validite_entree_heures": (0.25, 24),
    "horizon_max_heures": (1, 240),
    "capital_fictif_usdt": (100, 100_000_000),
    "cycle_minutes": (5, 24 * 60),
    "declencheur_mouvement_pct": (0.3, 20),
    "declencheur_fenetre_minutes": (1, 240),
    "pause_min_entre_cycles_minutes": (1, 24 * 60),
    "evaluation_minutes": (1, 24 * 60),
    "evaluation_analyses_heures_par_defaut": (1, 24 * 30),
}
MODES = ("economie", "equilibre", "qualite", "auto")
AVERTISSEMENTS_CONFIG = []
_verrou_config = threading.Lock()


def _fusion(defaut, valeur):
    """Complète un dict avec les valeurs par défaut manquantes (récursif, sans écraser)."""
    if isinstance(defaut, dict) and isinstance(valeur, dict):
        sortie = dict(valeur)
        for k, v in defaut.items():
            sortie[k] = _fusion(v, valeur[k]) if k in valeur else copy.deepcopy(v)
        return sortie
    return valeur


def verifier(cfg):
    """Corrige une configuration (types, bornes de sécurité) et renvoie (cfg, avertissements)."""
    alertes = []
    cfg = _fusion(DEFAUTS, cfg)
    for cle, (bas, haut) in BORNES.items():
        v = cfg.get(cle)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            alertes.append(f"« {cle} » n'est pas un nombre ({v!r}) : valeur par défaut {DEFAUTS[cle]}")
            cfg[cle] = DEFAUTS[cle]
            continue
        if v < bas or v > haut:
            nouvelle = min(max(v, bas), haut)
            alertes.append(f"« {cle} » = {v} hors des bornes [{bas} ; {haut}] : ramené à {nouvelle}")
            cfg[cle] = nouvelle
    if cfg.get("mode") not in MODES:
        alertes.append(f"mode « {cfg.get('mode')} » inconnu : auto")
        cfg["mode"] = "auto"
    if not re.fullmatch(r"[A-Z0-9]{5,20}", str(cfg.get("symbole", ""))):
        alertes.append(f"symbole « {cfg.get('symbole')} » invalide : BTCUSDT")
        cfg["symbole"] = "BTCUSDT"
    if not str(cfg.get("omniroute", "")).startswith("http://127.0.0.1"):
        alertes.append("OmniRoute doit rester sur ce PC (http://127.0.0.1...) : adresse par défaut remise")
        cfg["omniroute"] = DEFAUTS["omniroute"]
    niveaux = cfg.get("niveaux") or {}
    for mode, roles in (cfg.get("modes") or {}).items():
        for role, niveau in roles.items():
            if niveau not in niveaux:
                alertes.append(f"mode {mode} : le niveau « {niveau} » du rôle {role} n'existe pas dans « niveaux »")
    if not isinstance(cfg.get("niveaux"), dict) or not cfg["niveaux"]:
        raise ValueError("config.json : la rubrique « niveaux » (listes de modèles) est absente")
    if not isinstance(cfg.get("modes"), dict) or not all(m in cfg["modes"] for m in ("economie", "equilibre", "qualite")):
        raise ValueError("config.json : la rubrique « modes » doit contenir economie, equilibre et qualite")
    return cfg, alertes


def _lire(chemin):
    return json.loads(chemin.read_text(encoding="utf-8-sig"))


def charger_config():
    """Lit config.json ; s'il est abîmé, reprend la dernière version valide (config.json.bak)."""
    secours = FICHIER_CONFIG.with_suffix(".json.bak")
    try:
        brut = _lire(FICHIER_CONFIG)
    except (OSError, ValueError) as e:
        if not secours.exists():
            raise SystemExit(f"config.json est illisible ({e}) et il n'y a pas de copie de secours. "
                             "Corrige le fichier (souvent une virgule ou un guillemet) puis relance.")
        journal.error(f"config.json est illisible ({e}) : je reprends la dernière version valide (config.json.bak)")
        brut = _lire(secours)
    cfg, alertes = verifier(brut)
    if not secours.exists() and not _BAC:
        secours.write_text(json.dumps(brut, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for a in alertes:
        journal.warning(f"   réglage corrigé : {a}")
    AVERTISSEMENTS_CONFIG[:] = alertes
    return cfg


def ecrire_config(**modifs):
    """Change quelques réglages dans config.json sans risque de le corrompre, et dans CONFIG."""
    with _verrou_config:
        try:
            brut, ancien_valide = _lire(FICHIER_CONFIG), True
        except (OSError, ValueError):
            brut, ancien_valide = copy.deepcopy(CONFIG), False
        ancien_texte = json.dumps(brut, ensure_ascii=False, indent=2) + "\n"
        for cle, valeur in modifs.items():
            if isinstance(valeur, dict) and isinstance(brut.get(cle), dict):
                brut[cle].update(valeur)
            else:
                brut[cle] = valeur
        verifie, _ = verifier(brut)  # refuse d'écrire une config qui ne se relirait pas
        temporaire = FICHIER_CONFIG.with_suffix(".json.tmp")
        temporaire.write_text(json.dumps(brut, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if ancien_valide:  # la copie de secours garde toujours une version VALIDE
            FICHIER_CONFIG.with_suffix(".json.bak").write_text(ancien_texte, encoding="utf-8")
        os.replace(temporaire, FICHIER_CONFIG)
        globals()["_date_config"] = _date_fichier()  # ce changement vient de nous : inutile de recharger
        for cle in modifs:
            CONFIG[cle] = verifie[cle]
    return CONFIG


CONFIG = charger_config()


def _date_fichier():
    try:
        return FICHIER_CONFIG.stat().st_mtime
    except OSError:
        return None


_date_config = _date_fichier()


def recharger_si_modifie():
    """Relit config.json s'il a changé sur le disque (ex. « Changer de mode.bat » pendant que ça tourne).

    Renvoie True si les réglages ont été rechargés. Un fichier abîmé est ignoré : on garde les réglages en cours.
    """
    global _date_config
    date = _date_fichier()
    if date is None or date == _date_config:
        return False
    _date_config = date
    try:
        cfg, alertes = verifier(_lire(FICHIER_CONFIG))
    except (OSError, ValueError) as e:
        journal.warning(f"   config.json a changé mais il est illisible ({str(e)[:100]}) : je garde les réglages en cours")
        return False
    with _verrou_config:
        for cle in [c for c in CONFIG if c not in cfg]:
            del CONFIG[cle]
        CONFIG.update(cfg)
    AVERTISSEMENTS_CONFIG[:] = alertes
    for a in alertes:
        journal.warning(f"   réglage corrigé : {a}")
    return True


GLISSEMENT_MIN_PCT = 0.05  # Q4 : jamais baissé


def symboles():
    """Étape 15 : cryptos suivies (la première du flux en direct = « symbole »). Toujours au moins le symbole principal."""
    liste = [s.upper() for s in (CONFIG.get("symboles") or []) if isinstance(s, str) and s.strip()]
    return [CONFIG["symbole"]] + [s for s in liste if s != CONFIG["symbole"]]


def frais_effectifs_pct(cfg=None):
    """Frais + glissement par côté (0,1 % + 0,05 % au minimum). Sert à tous les résultats (R, références).
    « cfg » (revue n°7) : la config donnée par l'appelant (signaux.calculer reste pur), sinon la config globale."""
    cfg = CONFIG if cfg is None or "frais_pct" not in cfg else cfg
    try:
        g = max(float(cfg.get("glissement_pct", GLISSEMENT_MIN_PCT)), GLISSEMENT_MIN_PCT)
    except (TypeError, ValueError):
        g = GLISSEMENT_MIN_PCT
    return float(cfg["frais_pct"]) + g


def maintenant():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or maintenant()).strftime("%Y-%m-%dT%H:%M:%SZ")


def depuis_iso(texte):
    return datetime.strptime(texte, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def iso_depuis_s(secondes):
    return datetime.fromtimestamp(secondes, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
