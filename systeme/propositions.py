"""Chaîne d'une proposition d'ordre, en ARGENT FICTIF : signal → proposition → validation → exécuteur.

1. proposer()  : seuls les achats PLUS SÛRS QUE LA MOYENNE deviennent des propositions (confiance et ratio
                 gain/risque au-dessus de la moyenne des signaux passés, et toujours au-dessus des garde-fous).
2. verifier()  : contrôles par le CODE (aucune IA) : champs, cohérence des prix, risque, taille, délai, mode fictif.
3. valider()   : l'IA LOCALE relit la fiche et répond VALIDE ou REFUSE. Elle peut seulement refuser :
                 une réponse illisible vaut REFUSE ; une IA injoignable laisse la proposition en attente.
4. executer()  : programme SANS IA. Il passe chaque proposition validée, exactement comme écrite, dans le
                 carnet d'ordres fictif, une seule fois (identifiant unique), après avoir refait les contrôles.

Aucun ordre réel n'est possible ici : toute proposition dont le mode n'est pas « fictif » est refusée.
Le mode réel (plus tard) demandera un clic de l'utilisateur pour CHAQUE ordre ; il n'est pas écrit ici.
Dossiers (sous le dossier des données) : propositions/a-valider, validees, refusees, executees, carnet-fictif.jsonl.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import CONFIG, SIGNAUX, journal

BASE = SIGNAUX.parent / "propositions"
DOSSIERS = {n: BASE / n for n in ("a-valider", "validees", "refusees", "executees")}
CARNET = BASE / "carnet-fictif.jsonl"
OLLAMA = "http://127.0.0.1:11434"
CHAMPS = ("id", "signal_id", "cree_le", "mode", "marche", "symbole", "sens", "type", "entree", "stop", "objectif",
          "quantite", "valeur", "risque", "ratio", "confiance", "valide_jusqu_a", "seuils")
_VERROU = threading.Lock()


def reglages(cfg=None):
    cfg = cfg or CONFIG
    p = cfg.get("propositions", {}) if isinstance(cfg.get("propositions"), dict) else {}
    return {"historique_min": int(p.get("historique_min", 5)), "marge_confiance": float(p.get("marge_confiance", 0.1)),
            "marge_ratio": float(p.get("marge_ratio", 0.5)), "modele": str(p.get("modele_validation", "eriktonon/qwen3.8-uncensored:9b")),
            "tolerance_risque_pct": 2.0}


def _maintenant():
    return datetime.now(timezone.utc)


def _date(texte):
    d = datetime.fromisoformat(str(texte).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _nombre(x):
    if isinstance(x, bool):
        raise ValueError("booléen")
    v = float(x)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError("nombre invalide")
    return v


def _ecrire(chemin, obj):
    """Écriture atomique : un fichier n'est jamais lu à moitié écrit."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, chemin)


# ---------- 1. proposer : seulement les achats plus sûrs que la moyenne ----------

def seuils(historique, cfg=None):
    """Seuils de proposition. historique = [(confiance, ratio), ...] des achats passés. Fonction pure.

    Toujours au moins les garde-fous + une marge ; au-dessus de la moyenne passée dès qu'il y a assez d'historique.
    """
    cfg = cfg or CONFIG
    r = reglages(cfg)
    conf = cfg["confiance_min"] + r["marge_confiance"]
    ratio = cfg["ratio_gain_risque_min"] + r["marge_ratio"]
    valides = [(float(c), float(q)) for c, q in historique if c is not None and q is not None]
    if len(valides) >= r["historique_min"]:
        conf = max(conf, sum(c for c, _ in valides) / len(valides))
        ratio = max(ratio, sum(q for _, q in valides) / len(valides))
    return {"confiance": round(min(conf, 0.99), 3), "ratio": round(ratio, 2), "historique": len(valides)}


def proposer(signal, historique, cfg=None, maintenant=None):
    """Renvoie (proposition, raison). proposition = None si le signal n'est pas assez sûr. Fonction pure."""
    cfg = cfg or CONFIG
    if not isinstance(signal, dict) or signal.get("decision") != "ACHAT":
        return None, "pas un achat"
    s = seuils(historique, cfg)
    conf, ratio = float(signal.get("confiance") or 0), float(signal.get("ratio_gain_risque") or 0)
    if conf < s["confiance"]:
        return None, f"confiance {conf} sous le seuil « plus sûr que la moyenne » ({s['confiance']})"
    if ratio < s["ratio"]:
        return None, f"ratio gain/risque {ratio} sous le seuil « plus sûr que la moyenne » ({s['ratio']})"
    cree = maintenant or _maintenant()
    try:  # le délai court depuis la création du SIGNAL, pas de la proposition (plus strict)
        depart = min(cree, _date(signal["cree_le"]))
    except (KeyError, TypeError, ValueError):
        depart = cree
    validite = float(signal.get("entree", {}).get("valide_heures") or cfg["validite_entree_heures"])
    if cree > depart + timedelta(hours=validite):
        return None, "signal trop ancien (délai d'entrée déjà dépassé)"
    p = {
        "id": "P-" + str(signal["id"]), "signal_id": signal["id"], "cree_le": cree.isoformat(timespec="seconds"),
        "mode": "fictif", "marche": "crypto", "symbole": signal["symbole"], "sens": "ACHAT", "type": "LIMIT",
        "entree": float(signal["entree"]["prix"]), "stop": float(signal["stop_loss"]), "objectif": float(signal["take_profit"]),
        "quantite": float(signal["taille"]["quantite"]), "valeur": float(signal["taille"]["valeur_usdt"]),
        "risque": float(signal["taille"]["risque_usdt"]), "ratio": ratio, "confiance": conf,
        "valide_jusqu_a": (depart + timedelta(hours=validite)).isoformat(timespec="seconds"), "seuils": s,
        "raisons": (signal.get("justification") or {}).get("raisons"),
        "validation": None,
    }
    return p, "proposition plus sûre que la moyenne"


# ---------- 2. verifier : contrôles par le code ----------

def verifier(p, cfg=None, maintenant=None):
    """Liste des problèmes (vide = conforme). Ne fait confiance à rien : tout est recalculé. Fonction pure."""
    cfg = cfg or CONFIG
    if not isinstance(p, dict):
        return ["proposition illisible"]
    manquants = [c for c in CHAMPS if c not in p]
    if manquants:
        return [f"champs manquants : {', '.join(manquants)}"]
    pb = []
    if p["mode"] != "fictif":
        pb.append("mode non fictif : refusé (aucun ordre réel sans clic de l'utilisateur)")
    if p["sens"] != "ACHAT" or p["type"] != "LIMIT":
        pb.append("seuls les achats à cours limité sont pris en charge")
    if not re.fullmatch(r"P-[A-Za-z0-9\-_.]{1,80}", str(p["id"])):
        pb.append("identifiant invalide")
    try:
        e, st, ob, q, val, risque = (_nombre(p[k]) for k in ("entree", "stop", "objectif", "quantite", "valeur", "risque"))
        conf, ratio = _nombre(p["confiance"]), _nombre(p["ratio"])
        limite = _date(p["valide_jusqu_a"])
    except (TypeError, ValueError):
        return pb + ["nombre ou date illisible"]
    if not (0 < st < e < ob):
        pb.append("prix incohérents (il faut stop < entrée < objectif, tous positifs)")
    if q <= 0:
        pb.append("quantité nulle ou négative")
    if pb:
        return pb
    capital = float(cfg["capital_fictif_usdt"])
    risque_reel = q * (e - st)
    tol = 1 + reglages(cfg)["tolerance_risque_pct"] / 100
    if risque_reel > capital * cfg["risque_par_signal_pct"] / 100 * tol:
        pb.append(f"risque {risque_reel:.2f} au-dessus de {cfg['risque_par_signal_pct']} % du capital")
    if q * e > capital * cfg["position_max_pct_capital"] / 100 * tol:
        pb.append(f"taille {q * e:.2f} au-dessus de {cfg['position_max_pct_capital']} % du capital")
    if abs(q * e - val) > max(1.0, val * 0.01) or abs(risque_reel - risque) > max(1.0, risque * 0.02):
        pb.append("valeur ou risque annoncés ne correspondent pas aux prix et à la quantité")
    ratio_reel = (ob - e) / (e - st)
    if ratio_reel + 1e-9 < cfg["ratio_gain_risque_min"] or abs(ratio_reel - ratio) > 0.05:
        pb.append(f"ratio gain/risque réel {ratio_reel:.2f} insuffisant ou différent de l'annoncé")
    if conf < cfg["confiance_min"] or conf > 1:
        pb.append(f"confiance {conf} hors bornes")
    if (maintenant or _maintenant()) > limite:
        pb.append("proposition périmée (délai d'entrée dépassé)")
    return pb


# ---------- 3. valider : l'IA locale peut seulement refuser ----------

CONSIGNE = """Tu es le contrôleur de risque d'un système de trading en ARGENT FICTIF. Tu reçois une proposition d'achat.
Tu peux seulement la VALIDER ou la REFUSER. Tu ne modifies jamais aucun chiffre et tu n'assouplis aucune règle.
Les limites sont DÉJÀ calculées en USDT dans « limites » : compare directement les nombres, sans recalculer de pourcentage.
Contrôles : stop < entrée < objectif ; ratio >= limites.ratio_min ; confiance >= limites.confiance_min ;
risque <= limites.risque_max_usdt ; valeur <= limites.valeur_max_usdt. Le code a déjà vérifié ces chiffres : ils sont justes.
Ton rôle principal : juger si les RAISONS sont présentes, cohérentes entre elles et justifient vraiment un achat.
Refuse si les raisons sont vides, contradictoires, vagues ou sans rapport. Dans le doute réel : REFUSE.
Réponds UNIQUEMENT par un objet JSON : {{"decision": "VALIDE" ou "REFUSE", "raison": "une phrase"}}"""


def appel_ollama(modele, consigne, texte, delai=600):
    corps = {"model": modele, "stream": False, "format": "json", "options": {"temperature": 0},
             "messages": [{"role": "system", "content": consigne}, {"role": "user", "content": texte}]}
    req = urllib.request.Request(OLLAMA + "/api/chat", data=json.dumps(corps).encode("utf-8"),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.loads(r.read())["message"]["content"]


def lire_avis(texte):
    """Interprète la réponse de l'IA. Tout ce qui n'est pas un VALIDE net vaut REFUSE. Fonction pure."""
    try:
        d = json.loads(re.sub(r"^```(?:json)?|```$", "", str(texte).strip()).strip())
        decision = str(d.get("decision", "")).strip().upper().replace("É", "E")
        raison = str(d.get("raison", ""))[:300]
    except (ValueError, AttributeError):
        return "REFUSE", "réponse de l'IA illisible"
    return ("VALIDE", raison or "validé") if decision == "VALIDE" else ("REFUSE", raison or "refusé")


def fiche_ia(p, cfg=None):
    """Ce que voit l'IA : la proposition et les limites déjà converties en USDT (les petits modèles calculent mal)."""
    cfg = cfg or CONFIG
    capital = float(cfg["capital_fictif_usdt"])
    return {**{k: p[k] for k in CHAMPS if k != "seuils"}, "raisons": p.get("raisons"),
            "limites": {"ratio_min": cfg["ratio_gain_risque_min"], "confiance_min": cfg["confiance_min"],
                        "risque_max_usdt": round(capital * cfg["risque_par_signal_pct"] / 100, 2),
                        "valeur_max_usdt": round(capital * cfg["position_max_pct_capital"] / 100, 2)}}


def valider(p, appeler=None, cfg=None, maintenant=None):
    """Renvoie (decision, raison) ou None si l'IA est injoignable (la proposition reste en attente)."""
    cfg = cfg or CONFIG
    problemes = verifier(p, cfg, maintenant)
    if problemes:
        return "REFUSE", "contrôles du code : " + " ; ".join(problemes)
    r = reglages(cfg)
    fiche = fiche_ia(p, cfg)
    consigne = CONSIGNE
    try:
        texte = (appeler or appel_ollama)(r["modele"], consigne, json.dumps(fiche, ensure_ascii=False))
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
        journal.warning(f"   proposition {p['id']} : IA locale injoignable ({str(e)[:100]}), validation remise à plus tard")
        return None
    return lire_avis(texte)


# ---------- 4. executer : sans IA, une seule fois, exactement comme écrit ----------

def _deja_passes():
    if not CARNET.exists():
        return set()
    ids = set()
    for ligne in CARNET.read_text(encoding="utf-8").splitlines():
        try:
            ids.add(json.loads(ligne)["id"])
        except (ValueError, KeyError, TypeError):
            continue  # ligne abîmée : ignorée, jamais réécrite
    return ids


def executer(cfg=None, maintenant=None):
    """Passe dans le carnet fictif chaque proposition validée. Renvoie la liste des identifiants passés."""
    cfg = cfg or CONFIG
    passes, deja = [], _deja_passes()
    for f in sorted(DOSSIERS["validees"].glob("P-*.json")):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            journal.warning(f"   exécuteur : {f.name} illisible, ignoré")
            continue
        v = p.get("validation") or {}
        probleme = None
        if p.get("id") in deja and v.get("decision") == "VALIDE" and not (DOSSIERS["executees"] / f.name).exists():
            # Coupure entre l'écriture au carnet et le rangement : l'ordre EST passé (une seule fois). On range
            # la fiche avec les exécutées, jamais avec les refusées, et on n'écrit rien de plus au carnet.
            p["execution"] = {"passe": True, "le": (maintenant or _maintenant()).isoformat(timespec="seconds"),
                              "raison": "déjà au carnet (rangement repris après une coupure)"}
            _ecrire(DOSSIERS["executees"] / f.name, p)
            f.unlink()
            journal.info(f"   exécuteur : {p['id']} déjà au carnet, fiche rangée avec les exécutées")
            continue
        if v.get("decision") != "VALIDE":
            probleme = "pas de tampon VALIDE"
        elif p.get("id") in deja:
            probleme = "déjà passé (doublon)"
        else:
            pbs = verifier(p, cfg, maintenant)
            if pbs:
                probleme = " ; ".join(pbs)
        if probleme:
            p["execution"] = {"passe": False, "raison": probleme, "le": (maintenant or _maintenant()).isoformat(timespec="seconds")}
            _ecrire(DOSSIERS["refusees"] / f.name, p)
            f.unlink()
            journal.info(f"   exécuteur : {p.get('id', f.name)} NON passé ({probleme})")
            continue
        ordre = {"id": p["id"], "signal_id": p["signal_id"], "mode": "fictif", "symbole": p["symbole"], "sens": p["sens"],
                 "type": p["type"], "entree": p["entree"], "stop": p["stop"], "objectif": p["objectif"],
                 "quantite": p["quantite"], "passe_le": (maintenant or _maintenant()).isoformat(timespec="seconds"),
                 "validation": v.get("raison")}
        CARNET.parent.mkdir(parents=True, exist_ok=True)
        with CARNET.open("a", encoding="utf-8") as c:
            c.write(json.dumps(ordre, ensure_ascii=False) + "\n")
            c.flush()
            os.fsync(c.fileno())
        deja.add(p["id"])
        p["execution"] = {"passe": True, "le": ordre["passe_le"]}
        _ecrire(DOSSIERS["executees"] / f.name, p)
        f.unlink()
        passes.append(p["id"])
        journal.info(f"🧾 ordre FICTIF passé : {p['id']} ({p['quantite']} {p['symbole']} à {p['entree']})")
    return passes


# ---------- écran « Propositions » de la ville (lecture seule) ----------

ETATS = {"a-valider": "a_valider", "validees": "validee", "refusees": "refusee", "executees": "passee"}


def liste(limite=40, cfg=None):
    """Toutes les propositions avec leur état, les plus récentes d'abord. Ne modifie rien."""
    cfg = cfg or CONFIG
    props = []
    for dossier, etat in ETATS.items():
        for f in DOSSIERS[dossier].glob("P-*.json"):
            try:
                p = json.loads(f.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if isinstance(p, dict):
                props.append({**{k: p.get(k) for k in CHAMPS + ("raisons", "validation", "execution")}, "etat": etat})
    props.sort(key=lambda p: str(p.get("cree_le") or ""), reverse=True)
    compte = {e: sum(p["etat"] == e for p in props) for e in ETATS.values()}
    try:
        s = seuils(historique_achats(), cfg)
    except Exception:  # mémoire indisponible : l'écran s'affiche quand même
        s = seuils([], cfg)
    capital = float(cfg["capital_fictif_usdt"])
    return {"propositions": props[:max(1, int(limite))], "compte": compte, "total": len(props), "carnet": len(_deja_passes()),
            "seuils": s, "modele": reglages(cfg)["modele"], "mode": "fictif", "en_cours": _VERROU.locked(),
            "garde_fous": {"confiance_min": cfg["confiance_min"], "ratio_min": cfg["ratio_gain_risque_min"],
                           "risque_max_usdt": round(capital * cfg["risque_par_signal_pct"] / 100, 2),
                           "valeur_max_usdt": round(capital * cfg["position_max_pct_capital"] / 100, 2)}}


def lancer_passe():
    """Bouton de la ville : une passe de validation + exécution FICTIVE, en arrière-plan (une seule à la fois)."""
    if _VERROU.locked():
        return "Une passe de validation est déjà en cours."
    threading.Thread(target=traiter_en_fond, daemon=True, name="propositions").start()
    return "Validation lancée : l'IA locale relit les propositions en attente (argent fictif)."


# ---------- orchestration ----------

def traiter_en_fond():
    """Pour un fil d'arrière-plan : une erreur est notée au journal, jamais propagée."""
    try:
        traiter()
    except Exception as e:
        journal.warning(f"   propositions : passe interrompue ({type(e).__name__} {str(e)[:150]})")

def historique_achats(limite=200):
    from . import registre_signaux as registre
    res = []
    for ligne in registre.achats(plus_recents_d_abord=True, limite=limite):
        try:
            s = json.loads(ligne["json"])
            res.append((s.get("confiance"), s.get("ratio_gain_risque")))
        except (ValueError, TypeError):
            continue
    return res


def depuis_signal(signal, historique=None):
    """Crée la proposition (fichier dans a-valider) si le signal est plus sûr que la moyenne."""
    # sans le signal lui-même : il est déjà enregistré et c'est le plus récent
    hist = historique_achats()[1:] if historique is None else historique
    p, raison = proposer(signal, hist)
    if not p:
        journal.info(f"   pas de proposition pour {signal.get('id')} : {raison}")
        return None
    _ecrire(DOSSIERS["a-valider"] / f"{p['id']}.json", p)
    journal.info(f"📝 proposition {p['id']} créée (seuils : confiance {p['seuils']['confiance']}, ratio {p['seuils']['ratio']})")
    return p


def traiter(appeler=None, cfg=None, maintenant=None):
    """Valide ce qui attend, puis exécute ce qui est validé. Une seule passe à la fois."""
    if not _VERROU.acquire(blocking=False):
        return {"valide": 0, "refuse": 0, "passe": []}
    try:
        n_ok = n_ko = 0
        for f in sorted(DOSSIERS["a-valider"].glob("P-*.json")):
            try:
                p = json.loads(f.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            avis = valider(p, appeler, cfg, maintenant)
            if avis is None:
                break  # IA injoignable : on réessaiera plus tard, dans l'ordre
            p["validation"] = {"decision": avis[0], "raison": avis[1],
                               "le": (maintenant or _maintenant()).isoformat(timespec="seconds"), "par": reglages(cfg)["modele"]}
            cible = "validees" if avis[0] == "VALIDE" else "refusees"
            _ecrire(DOSSIERS[cible] / f.name, p)
            f.unlink()
            n_ok, n_ko = n_ok + (cible == "validees"), n_ko + (cible == "refusees")
            journal.info(f"   proposition {p['id']} : {avis[0]} par l'IA locale ({avis[1][:120]})")
        return {"valide": n_ok, "refuse": n_ko, "passe": executer(cfg, maintenant)}
    finally:
        _VERROU.release()
