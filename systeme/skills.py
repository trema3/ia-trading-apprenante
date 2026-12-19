"""Trader Skills dans l'orchestrateur (ARGENT FICTIF) : choisir les skills utiles, les lancer à l'écart, garder un résultat structuré.

Les 11 skills (dépôt « trader-skill » de Jakeschincariol sur GitHub) sont installés dans ~/.claude/skills (vérifié le 12/11/2026).
Ici, l'orchestrateur ne lance que des commandes en LECTURE (prix, actualités, comptes publics, filtre, contrôle de risque),
avec des options qui n'écrivent rien chez le Poste de trading : dossier de travail à part (`skills/`, à côté de `signaux/`), `--dry-run`,
`--no-write`. trader-broker est INTERDIT ici (aucune fiche d'ordre, aucun courtier) ; budget, rebalance, tax, copycat
et pelosi restent manuels (Poste de trading).

Chaque résultat : skill, version (empreinte du script), consulte_le, source, fraicheur (date de la donnée la plus récente),
donnees, erreurs, tache, et « nature » = observe (donnée lue à la source), jamais une estimation présentée comme un fait.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import CONFIG, SIGNAUX, journal

DOSSIER_SKILLS = Path(os.environ.get("TRADER_SKILLS", str(Path.home() / ".claude" / "skills")))
TRAVAIL = SIGNAUX.parent / "skills"           # dossier de travail à part : jamais celui du Poste de trading
JOURNAL_SKILLS = TRAVAIL / "consultations.jsonl"
INTERDITS = {"trader-broker"}                  # jamais depuis l'orchestrateur
MANUELS = {"trader-budget", "trader-rebalance", "trader-tax", "trader-copycat", "trader-pelosi"}

# commande(symbole) → arguments ; besoin = ce à quoi sert le skill ; marches = où il a un sens
SKILLS = {
    "trader-alerts": {"script": "alerts.py", "besoins": {"prix"}, "marches": {"crypto", "actions"},
                      "args": lambda s: ["quote", s, "--json"], "source": "Yahoo Finance (cours différé)"},
    "trader-news": {"script": "news.py", "besoins": {"actualites"}, "marches": {"crypto", "actions"},
                    "args": lambda s: ["--tickers", s, "--no-sec", "--dry-run", "--json", "--hours", "48"],
                    "source": "Yahoo Finance (titres d'actualité)"},
    "trader-analyst": {"script": "facts.py", "besoins": {"entreprise"}, "marches": {"actions"},
                       "args": lambda s: [s, "--no-filings", "--json"], "source": "SEC EDGAR (comptes publiés)",
                       "agent_sec": True},
}


def symbole_skill(symbole):
    """BTCUSDT → BTC-USD (format Yahoo) ; une action reste telle quelle (AAPL, 0700.HK, 600519.SS)."""
    m = re.fullmatch(r"([A-Z0-9]{2,10})(USDT|USDC|BUSD|USD)", str(symbole).upper())
    return f"{m.group(1)}-USD" if m else str(symbole).upper()


def marche_de(symbole):
    return "crypto" if re.fullmatch(r"[A-Z0-9]{2,10}(USDT|USDC|BUSD|USD)|[A-Z0-9]{2,10}-USD", str(symbole).upper()) else "actions"


def choisir(besoins, marche):
    """Seulement les skills utiles pour ces besoins et ce marché (jamais les 11 à chaque cycle, jamais un interdit)."""
    return [nom for nom, s in SKILLS.items() if nom not in INTERDITS and s["besoins"] & set(besoins) and marche in s["marches"]]


def installes():
    """État des 11 skills : présent, script exécutable, rôle dans l'orchestrateur."""
    noms = ["trader-copycat", "trader-news", "trader-budget", "trader-pelosi", "trader-analyst", "trader-screener",
            "trader-risk", "trader-broker", "trader-tax", "trader-alerts", "trader-rebalance"]
    res = {}
    for n in noms:
        d = DOSSIER_SKILLS / n
        res[n] = {"present": (d / "SKILL.md").exists(), "scripts": sorted(p.name for p in d.glob("*.py")) if d.exists() else [],
                  "role": "interdit" if n in INTERDITS else "automatique" if n in SKILLS else "manuel (Poste de trading)"}
    return res


def _version(script):
    try:
        return hashlib.sha256(script.read_bytes()).hexdigest()[:12]
    except OSError:
        return None


def _fraicheur(nom, donnees):
    """Date de la donnée la plus récente (pas celle de la consultation)."""
    dates = []
    if nom == "trader-alerts":
        dates = [q.get("time") for q in (donnees.get("quotes") or {}).values() if isinstance(q, dict)]
    elif nom == "trader-news":
        dates = [i.get("time") for i in donnees.get("items", []) if isinstance(i, dict)]
    dates = [d for d in dates if isinstance(d, str)]
    return max(dates) if dates else None


def lancer(nom, symbole, tache=None, executer=None, delai=90):
    """Lance UN skill en lecture et renvoie le résultat structuré. Ne lève jamais : les erreurs vont dans « erreurs »."""
    base = {"skill": nom, "symbole": symbole, "tache": tache, "consulte_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "nature": "observe", "donnees": None, "erreurs": [], "version": None, "source": None, "fraicheur": None}
    if nom in INTERDITS:
        return {**base, "erreurs": ["skill interdit dans l'orchestrateur (aucun ordre, aucun courtier)"]}
    s = SKILLS.get(nom)
    if not s:
        return {**base, "erreurs": [f"{nom} n'est pas utilisé automatiquement (manuel ou inconnu)"]}
    script = DOSSIER_SKILLS / nom / s["script"]
    base.update(version=_version(script), source=s["source"])
    if not script.exists():
        return {**base, "erreurs": [f"script absent : {script}"]}
    args = s["args"](symbole)
    if s.get("agent_sec"):
        agent = str((CONFIG.get("skills") or {}).get("sec_user_agent") or "").strip()
        if not agent:  # la SEC exige un nom et une adresse de contact : à donner par l'utilisateur, jamais inventés
            return {**base, "erreurs": ["SEC : nom et e-mail de contact non configurés (réglage skills.sec_user_agent)"]}
        args += ["--user-agent", agent]
    TRAVAIL.mkdir(parents=True, exist_ok=True)
    try:
        if executer:
            code, sortie, err = executer([str(script), *args])
        else:
            cp = subprocess.run([sys.executable, "-I", "-X", "utf8", str(script), *args], cwd=str(TRAVAIL),
                                capture_output=True, timeout=delai, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            code, sortie, err = cp.returncode, cp.stdout.decode("utf-8", "replace"), cp.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return {**base, "erreurs": [f"trop long (plus de {delai} s)"]}
    except OSError as e:
        return {**base, "erreurs": [f"lancement impossible : {str(e)[:120]}"]}
    try:
        donnees = json.loads(sortie)
        if not isinstance(donnees, dict):
            raise ValueError("pas un objet")
    except ValueError:
        return {**base, "erreurs": [f"sortie illisible (code {code}) : {(err or sortie).strip()[:200]}"]}
    for champ, attendu in (("quotes", dict), ("items", list), ("errors", list)):
        if champ in donnees and not isinstance(donnees[champ], attendu):
            return {**base, "erreurs": [f"format inattendu : {champ}"]}
    erreurs = [str(e)[:200] for e in donnees.get("errors", [])][:5]
    if code != 0:
        erreurs.append(f"code de sortie {code}")
    return {**base, "donnees": donnees, "erreurs": erreurs, "fraicheur": _fraicheur(nom, donnees)}


_CACHE = {}
TTL_ERREUR_MINUTES = 15


def _exploitable(nom, donnees):
    """Présence de données dans le schéma connu, sans modifier l'enveloppe reçue."""
    if not isinstance(donnees, dict):
        return False
    if nom == "trader-alerts":
        quotes = donnees.get("quotes")
        return isinstance(quotes, dict) and any(isinstance(q, dict) for q in quotes.values())
    if nom == "trader-news":
        items = donnees.get("items")
        return isinstance(items, list) and any(isinstance(i, dict) for i in items)
    return False


_ABSENTS = set()


def consulter(symbole, besoins, tache=None, executer=None, ttl_minutes=None):
    """Lance les skills choisis (gardés en cache ttl_minutes : pas d'appel inutile) et note chaque consultation."""
    if executer is None and os.environ.get("ORCHESTRATEUR_BAC_A_SABLE"):
        return []  # bac à sable (tests) : aucun appel réseau vers l'extérieur
    ttl = 60 * float(ttl_minutes if ttl_minutes is not None else (CONFIG.get("skills") or {}).get("ttl_minutes", 60))
    sym, marche = symbole_skill(symbole), marche_de(symbole)
    resultats = []
    for nom in choisir(besoins, marche):
        if nom in _ABSENTS:
            continue  # étape 8 : skill désinstallé → plus consulté (ni avertissement) jusqu'au redémarrage
        cle = (nom, sym)
        cache = _CACHE.get(cle)
        ttl_cache = ttl
        if cache and cache[1]["erreurs"] and not _exploitable(nom, cache[1].get("donnees")):
            # Au plus quatre essais par heure, par processus et clé (skill, symbole),
            # tant que ce cache est conservé ; aucune limite globale du service.
            ttl_cache = TTL_ERREUR_MINUTES * 60
        if cache and time.time() - cache[0] < ttl_cache:
            r = {**cache[1], "tache": tache, "depuis_cache": True,
                 "reutilise_le": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        else:
            try:
                r = lancer(nom, sym, tache, executer)
            except Exception as e:
                r = {"skill": nom, "symbole": sym, "tache": tache, "nature": "observe",
                     "consulte_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "source": SKILLS[nom]["source"], "version": None, "fraicheur": None,
                     "donnees": None, "erreurs": [f"skill en échec : {type(e).__name__}"]}
            _CACHE[cle] = (time.time(), r)
        resultats.append(r)
        try:
            TRAVAIL.mkdir(parents=True, exist_ok=True)
            with JOURNAL_SKILLS.open("a", encoding="utf-8") as f:
                f.write(json.dumps({k: r[k] for k in ("skill", "symbole", "tache", "consulte_le", "version", "fraicheur", "erreurs",
                                                     "depuis_cache", "reutilise_le") if k in r},
                                   ensure_ascii=False) + "\n")
        except OSError:
            pass
        if any(str(e).startswith("script absent") for e in r["erreurs"]):
            _ABSENTS.add(nom)
            journal.info(f"   skill {nom} non installé : ignoré jusqu'au prochain démarrage du bot")
        elif r["erreurs"]:
            journal.warning(f"   skill {nom} ({sym}) : {'; '.join(r['erreurs'])[:150]}")
    return resultats


def pour_le_debat(resultats, max_titres=6):
    """Résumé compact pour les agents : données OBSERVÉES avec source et fraîcheur ; un skill en panne est dit en panne."""
    bloc = {"note": "données observées par les Trader Skills (sources externes, cours différé) : à vérifier, pas des prévisions",
            "consultations": []}
    for r in resultats:
        entree = {"skill": r["skill"], "source": r["source"], "consulte_le": r["consulte_le"], "fraicheur": r["fraicheur"]}
        d = r.get("donnees") or {}
        if r["skill"] == "trader-alerts":
            q = next(iter((d.get("quotes") or {}).values()), None)
            if isinstance(q, dict):
                entree["cours"] = {k: q.get(k) for k in ("price", "prev_close", "high", "low", "currency", "time")}
        elif r["skill"] == "trader-news":
            items = sorted((i for i in d.get("items", []) if isinstance(i, dict)), key=lambda i: str(i.get("time")), reverse=True)
            entree["titres"] = [{"date": i.get("time"), "titre": str(i.get("title", ""))[:160]} for i in items[:max_titres]]
        if r["erreurs"]:
            entree["indisponible"] = "; ".join(r["erreurs"])[:200]
        bloc["consultations"].append(entree)
    return bloc
