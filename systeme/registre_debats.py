"""Registre des débats : le seul module qui lit et écrit la table `debats` (rapport d'architecture n°2, 19/12/2026).

Un débat = sa Photo du marché et son dossier (« contexte »), les échanges des avocats, le Verdict, les modèles.
Le Verdict peut être remplacé une fois par un verdict imposé (option B : Type d'achat mesuré, Testnet).
(Exception assumée : coeur.py, le battement lu par le surveillant, garde sa propre lecture légère.)
"""
import json

from . import memoire

LEGER = "id, cree_le, symbole, verdict, modeles, duree_s, mode"   # sans le dossier, lourd


def _json(texte, defaut):
    try:
        return json.loads(texte) if texte else defaut
    except ValueError:
        return defaut


# ---------- écriture ----------

def enregistrer(cree_le, symbole, contexte, echanges, verdict, modeles, duree_s, mode):
    return memoire.executer(
        "insert into debats(cree_le, symbole, contexte, echanges, verdict, modeles, duree_s, mode) values(?,?,?,?,?,?,?,?)",
        (cree_le, symbole, memoire.dump(contexte), memoire.dump(echanges), memoire.dump(verdict), memoire.dump(modeles),
         duree_s, mode)).lastrowid


def remplacer_verdict(debat_id, verdict):
    memoire.executer("update debats set verdict=? where id=?", (memoire.dump(verdict), debat_id))


# ---------- lecture ----------

def complet(debat_id):
    """Un débat complet, champs JSON décodés, ou None."""
    r = memoire.lignes("select * from debats where id=?", (debat_id,))
    if not r:
        return None
    d = dict(r[0])
    for k, defaut in (("contexte", {}), ("echanges", {}), ("verdict", {}), ("modeles", [])):
        d[k] = _json(d.get(k), defaut)
    return d


def verdict(debat_id):
    r = memoire.lignes("select verdict from debats where id=?", (debat_id,)) if debat_id else []
    return _json(r[0]["verdict"], {}) if r else {}


def contexte(debat_id):
    r = memoire.lignes("select contexte from debats where id=?", (debat_id,)) if debat_id else []
    return _json(r[0]["contexte"], {}) if r else {}


def regime(debat_id):
    """État du régime au moment du débat ('' si inconnu)."""
    return (((contexte(debat_id).get("marche") or {}).get("regime") or {}).get("etat")) or ""


def dernier_regime():
    r = memoire.lignes("select contexte from debats order by id desc limit 1")
    return ((_json(r[0]["contexte"], {}).get("marche") or {}).get("regime") or {}) if r else {}


def resume_verdict(texte):
    """19/12/2026 (revue n°4) : le Verdict décodé une seule fois pour tous les lecteurs → {decision, confiance, raisons (liste)}."""
    v = _json(texte, {})
    v = v if isinstance(v, dict) else {}
    r = v.get("raisons")
    raisons = [str(x) for x in r] if isinstance(r, list) else ([str(r)] if r else [])
    return {"decision": v.get("decision"), "confiance": v.get("confiance"), "raisons": raisons}


def recents(limite=8):
    """Les derniers débats, du plus récent au plus ancien, sans le dossier. Chaque ligne a aussi son Verdict décodé
    (decision, confiance, raisons) et « modeles » en liste ; « verdict » reste le texte brut."""
    sortie = []
    for l in memoire.lignes(f"select {LEGER} from debats order by id desc limit ?", (limite,)):
        modeles = _json(l["modeles"], [])
        sortie.append({**dict(l), **resume_verdict(l["verdict"]), "modeles": modeles if isinstance(modeles, list) else []})
    return sortie


def derniers_verdicts(n=50):
    return [_json(l["verdict"], {}) for l in memoire.lignes("select verdict from debats order by id desc limit ?", (n,))]


def tous_les_verdicts():
    """[{id, verdict (texte JSON)}] de tous les débats, pour mesurer la valeur du débat."""
    return [dict(d) for d in memoire.lignes("select id, verdict from debats")]


def dernier_par_crypto():
    """{crypto: date du dernier débat}."""
    return {r["symbole"]: r["d"] for r in memoire.lignes("select symbole, max(cree_le) d from debats group by symbole")}


def premiere_date():
    r = memoire.lignes("select min(cree_le) d from debats")
    return r[0]["d"] if r and r[0]["d"] else None


def age_dernier_s(maintenant_s):
    """Âge en secondes du dernier débat enregistré (None s'il n'y en a pas)."""
    from datetime import datetime
    r = memoire.lignes("select cree_le from debats order by id desc limit 1")
    if not r:
        return None
    quand = datetime.fromisoformat(str(r[0]["cree_le"]).replace("Z", "+00:00"))
    return maintenant_s - quand.timestamp() if quand.tzinfo else None
