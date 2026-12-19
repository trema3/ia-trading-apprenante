"""Battement de cœur et anti-veille (étape 4, rubrique 2 de la Méthode, 17/12/2026).

- `ecrire` : la boucle de `lancer` écrit donnees/coeur.json (heure, pid, état, prix frais ou non, mémoire, taille du .db-wal).
  « prix_ok » n'est vrai que si le flux Binance a parlé il y a moins de 120 s : vivant ne veut pas dire utile.
- `anti_veille` : empêche Windows de se mettre en veille pendant que le bot tourne (relâché à l'arrêt).
- (19/12/2026 : l'âge du dernier débat est lu par registre_debats.age_dernier_s) au redémarrage, sert à ne pas relancer tout de suite un débat déjà fait.
"""
import ctypes
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from systeme.config import DONNEES

FICHIER = DONNEES / "coeur.json"
PRIX_FRAIS_S = 120

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


def anti_veille(actif):
    """Vrai si Windows a accepté. Sans effet (et sans erreur) hors Windows."""
    if sys.platform != "win32":
        return False
    drapeaux = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED if actif else 0)
    try:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(drapeaux))
    except Exception:
        return False


def _memoire_mo():
    if sys.platform != "win32":
        return None
    try:
        class Compteurs(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        c = Compteurs()
        c.cb = ctypes.sizeof(c)
        processus = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(processus, ctypes.byref(c), c.cb):
            return round(c.WorkingSetSize / 1_048_576)
    except Exception:
        pass
    return None


def _taille_wal_mo():
    tailles = [p.stat().st_size for p in DONNEES.glob("*.db-wal") if p.exists()]
    return round(sum(tailles) / 1_048_576, 1) if tailles else 0.0


def ecrire(etat, dernier_message=0.0, prix=None, fichier=None, bot=None):
    """Écrit le cœur de façon atomique (fichier temporaire puis remplacement)."""
    cible = Path(fichier) if fichier else FICHIER
    cible.parent.mkdir(parents=True, exist_ok=True)
    maintenant = time.time()
    contenu = {
        "heure": maintenant,
        "heure_lisible": datetime.now().isoformat(timespec="seconds"),
        "pid": os.getpid(),
        "etat": etat,
        "prix": prix,
        "prix_ok": bool(dernier_message) and maintenant - dernier_message < PRIX_FRAIS_S,
        "memoire_mo": _memoire_mo(),
        "wal_mo": _taille_wal_mo(),
        "bot": bot or {},  # revue n°7 : état du bot (pause, en cours, dernier tour, rythme) pour le serveur MCP
    }
    tmp = cible.with_suffix(".tmp")
    tmp.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cible)
    return contenu


def lire(fichier=None):
    cible = Path(fichier) if fichier else FICHIER
    try:
        return json.loads(cible.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
