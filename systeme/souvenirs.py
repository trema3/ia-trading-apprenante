"""Mémoire classée — étape 6, rubrique 1 de la Méthode (Q2, Q9, Q10 ; 17/12/2026).

Trois tiroirs (valeurs de FinMem) :
- exceptionnel = couche « court »  (stabilité 14 j,  α 0,9 par jour)   : analyses vidéo, actualités ;
- situationnel = couche « moyen »  (stabilité 90 j,  α 0,967)          : débats et leçons, étiquetés par régime ;
- durable      = couche « long »   (stabilité 365 j, α 0,988)          : seulement par promotion.

Score de rappel = récence + pertinence + importance (chacune ramenée entre 0 et 1, poids 1/1/1 dans config.json,
réglés seulement après 200 signaux, jamais en direct). Un souvenir situationnel d'un autre régime est pénalisé.
1 souvenir sur 5 est tiré parmi les peu cités (exploration, tirage de Thompson).

Importance (Q9) : jamais notée par une IA. 100 × (justes + 2·m·facteur) / (justes + faux + 2) − malus,
m = justesse moyenne de toute la mémoire. Seuls les VRAIS prix (évaluateur) font bouger justes et faux.
Aucun souvenir n'est jamais effacé : au pire archivé (plus rappelé), avec la raison.
"""
import json
import math
import random
import sqlite3
from datetime import timedelta
from pathlib import Path

import sqlite_vec

from . import evenements, memoire
from .config import CONFIG, DONNEES, depuis_iso, iso, journal, maintenant
from .llm import ErreurLLM, vecteurs  # seam : remplacé par de faux vecteurs dans les tests

ALPHA = {"court": 0.9, "moyen": 0.967, "long": 0.988}
ORDRE = ["court", "moyen", "long"]
TIROIR = {"court": "exceptionnel", "moyen": "situationnel", "long": "durable"}
REGLAGES = {"poids": {"recence": 1.0, "pertinence": 1.0, "importance": 1.0}, "penalite_autre_regime": 0.5,
            "candidats": 50, "exploration_une_sur": 5, "peu_cite_max": 1, "rrf_si_moins_de": 5,
            "promotion_citations": 3, "archive_recence": 0.05, "archive_importance": 5, "oubli_faux_d_avance": 3,
            "ignore_par_malus": 10, "malus": 5, "seuil_doublon": 0.9, "fusion_active": False}
EXPORT = DONNEES / "memoire-du-bot.md"


def _dimension():
    with memoire.transaction() as db:  # connexion partagée entre fils : jamais deux requêtes en même temps
        ligne = db.execute("select valeur from meta where cle='dimension'").fetchone()
    return int(ligne["valeur"]) if ligne else None


def _assurer_index(dim):
    with memoire.transaction() as db:  # deux fils ne créent pas l'index en même temps (le second voyait encore « pas de dimension »)
        if _dimension() is None:
            db.execute(f"create virtual table if not exists vec_souvenirs using vec0(embedding float[{dim}] distance_metric=cosine)")
            db.execute("insert or ignore into meta values('dimension', ?)", (str(dim),))


# ---------- ajout, vectorisation, recherche (venus de memoire.py, refonte 18/12/2026) ----------

def ajouter_souvenir(type_, ref, texte, publie_le=None, source="bot", regime="", couche=None, facteur_depart=1.0, conditions=None):
    """Range un souvenir. Filtre à l'écriture (Q2) : sans texte, sans source ou sans date connue → table
    souvenirs_attente, jamais rappelée. Le texte est figé : aucune IA ne le réécrit, seuls les compteurs bougent."""
    raison = None
    if not str(texte or "").strip():
        raison = "texte vide"
    elif not str(source or "").strip():
        raison = "source inconnue"
    if raison:
        memoire.executer("insert into souvenirs_attente(cree_le, type, ref, texte, raison) values(?,?,?,?,?)",
                 (iso(), type_, str(ref), str(texte or ""), raison))
        journal.warning(f"   mémoire : souvenir {type_} n°{ref} mis de côté ({raison})")
        return None
    cree = iso()
    with memoire.transaction() as db:
        cur = db.execute(
            "insert into souvenirs(cree_le, type, ref, texte, couche, publie_le, source, regime, facteur_depart, conditions)"
            " values(?,?,?,?,?,?,?,?,?,?)",
            (cree, type_, str(ref), texte, couche or memoire.COUCHE_PAR_TYPE.get(type_, "moyen"), publie_le or cree,
             str(source), regime or "", float(facteur_depart), json.dumps(conditions) if conditions else None))
        sid = cur.lastrowid
        total = db.execute("select count(*) from souvenirs").fetchone()[0]
    evenements.emettre("memoire", action="souvenir", type=type_, total=total, texte=texte[:160])
    evenements.agent("archiviste", "travaille", f"Range un souvenir ({type_})")
    try:
        vectoriser_en_attente()
    finally:
        evenements.agent("archiviste", "repos")
    return sid


def reindexer():
    """18/12/2026 : changement de modèle de vecteurs → on efface l'index et on recalcule tous les souvenirs."""
    with memoire.transaction() as db:
        db.execute("drop table if exists vec_souvenirs")
        db.execute("delete from meta where cle='dimension'")
        db.execute("update souvenirs set vectorise=0")
    total = 0
    while True:
        n = vectoriser_en_attente(32)
        if not n:
            break
        total += n
    return total


def vectoriser_en_attente(lot=16):
    """Calcule les vecteurs des souvenirs qui n'en ont pas encore (réessaie plus tard si l'API est saturée)."""
    attente = memoire.lignes("select id, texte from souvenirs where vectorise=0 order by id limit ?", (lot,))
    if not attente:
        return 0
    try:
        vecs = vecteurs([s["texte"][:8000] for s in attente])
    except ErreurLLM as e:
        journal.warning(f"   mémoire : vecteurs remis à plus tard ({str(e)[:120]})")
        return 0
    if len(vecs) != len(attente) or not vecs[0]:
        journal.warning("   mémoire : vecteurs incomplets reçus, remis à plus tard")
        return 0
    try:
        with memoire.transaction() as db:
            _assurer_index(len(vecs[0]))
            if len(vecs[0]) != _dimension():
                journal.warning(f"   mémoire : le modèle de vecteurs a changé de taille ({len(vecs[0])} au lieu de {_dimension()}) : "
                                "souvenirs gardés sans vecteur")
                return 0
            for s, v in zip(attente, vecs):
                db.execute("insert or replace into vec_souvenirs(rowid, embedding) values(?, ?)", (s["id"], sqlite_vec.serialize_float32(v)))
                db.execute("update souvenirs set vectorise=1 where id=?", (s["id"],))
    except sqlite3.Error as e:  # memoire.transaction() a déjà tout annulé
        journal.warning(f"   mémoire : vecteurs non enregistrés ({str(e)[:120]})")
        return 0
    return len(attente)


def connu_le(s):
    """Date à partir de laquelle le bot connaissait ce souvenir : la plus tardive entre création et publication.
    Sert au filtre anti-fuite des rejeux (jamais un souvenir né après la date rejouée)."""
    return max(s["cree_le"] or "", s["publie_le"] or "") if "publie_le" in s.keys() else s["cree_le"]


def rechercher(texte, k=5, types=None, avant=None):
    """Souvenirs les plus proches d'un texte (similarité cosinus). « avant » : seulement ceux créés avant cette date."""
    if _dimension() is None:
        return []
    try:
        v = vecteurs([texte[:8000]])[0]
    except ErreurLLM as e:
        journal.warning(f"   mémoire : recherche impossible pour l'instant ({str(e)[:120]})")
        return []
    if len(v) != _dimension():  # 18/12/2026 : un modèle de vecteurs d'une autre taille ne doit pas casser la recherche
        journal.warning(f"   mémoire : vecteur de taille {len(v)} au lieu de {_dimension()} (autre modèle ?) : recherche sautée")
        return []
    resultats = []
    try:
        with memoire.transaction() as db:
            proches = db.execute(
                "select rowid, distance from vec_souvenirs where embedding match ? and k = ? order by distance",
                (sqlite_vec.serialize_float32(v), k * (12 if avant else 4)),
            ).fetchall()
            for p in proches:
                s = db.execute("select * from souvenirs where id=?", (p["rowid"],)).fetchone()
                if s and (not types or s["type"] in types) and (not avant or connu_le(s) < avant):
                    d = dict(s)
                    d["similarite"] = round(1 - p["distance"], 3)
                    resultats.append(d)
                if len(resultats) >= k:
                    break
    except sqlite3.Error as e:
        journal.warning(f"   mémoire : recherche impossible ({str(e)[:120]})")
        return []
    evenements.emettre("memoire", action="recherche", trouves=len(resultats), question=texte[:120])
    return resultats


def reglages():
    r = dict(REGLAGES)
    r.update((CONFIG.get("memoire_classee") or {}))
    r["poids"] = dict(REGLAGES["poids"], **(r.get("poids") or {}))
    return r


# ---------- importance (Q9) ----------

def justesse_moyenne():
    """m : justesse moyenne lissée de toute la mémoire (0,5 tant que rien n'est jugé)."""
    l = memoire.lignes("select coalesce(sum(nb_juste),0) j, coalesce(sum(nb_faux),0) f from souvenirs")[0]
    return (l["j"] + 1) / (l["j"] + l["f"] + 2)


def importance(s, m=None):
    m = justesse_moyenne() if m is None else m
    j, f = float(s.get("nb_juste") or 0), float(s.get("nb_faux") or 0)
    brute = 100 * (j + 2 * m * float(s.get("facteur_depart") or 1.0)) / (j + f + 2) - float(s.get("malus") or 0)
    return round(min(100.0, max(0.0, brute)), 2)


def recence(s, quand=None):
    """α^(jours depuis la dernière citation, sinon depuis la publication)."""
    quand = quand or maintenant()
    repere = s.get("derniere_utilisation") or s.get("publie_le") or s.get("cree_le")
    try:
        jours = max(0.0, (quand - depuis_iso(repere)).total_seconds() / 86400)
    except (TypeError, ValueError):
        return 0.0  # date illisible : jamais « tout neuf » (cas de test repris de qrak/LLM_trader, MIT)
    # Étape 17 : l'oubli suit l'unité de temps de travail (réglée pour 1 h ; en 4 h on oublie 4 fois moins vite).
    unite = max(0.25, float(CONFIG.get("unite_de_temps_heures", 1) or 1))
    return ALPHA.get(s.get("couche") or "moyen", ALPHA["moyen"]) ** (jours / unite)


def _min_max(valeurs):
    bas, haut = min(valeurs), max(valeurs)
    return [1.0 if haut == bas else (v - bas) / (haut - bas) for v in valeurs]


def classer(candidats, regime_actuel=None, quand=None, r=None, m=None, conditions=None):
    """Ajoute « score » à chaque candidat (liste de dicts avec « similarite ») et les trie. Fonction pure."""
    r = r or reglages()
    if not candidats:
        return []
    m = justesse_moyenne() if m is None else m
    rec = [recence(c, quand) for c in candidats]
    per = [float(c.get("similarite") or 0) for c in candidats]
    if conditions:  # étape 17 (idée de qrak/LLM_trader, MIT) : pertinence = 70 % texte + 30 % conditions de marché identiques
        from .conditions import correspondance
        for i, c in enumerate(candidats):
            try:
                corr = correspondance(conditions, json.loads(c.get("conditions") or "null"))
            except ValueError:
                corr = None
            if corr is not None:
                per[i] = 0.7 * per[i] + 0.3 * corr
    imp = [importance(c, m) / 100 for c in candidats]
    p = r["poids"]
    if len(candidats) < r["rrf_si_moins_de"]:
        # Trop peu de candidats pour un min-max fiable : fusion par rangs (RRF, 1/(60+rang)).
        def rangs(v):  # ex æquo = même rang (sinon l'ordre d'arrivée départagerait au hasard)
            return {i: 1 + sum(1 for x in v if x > v[i]) for i in range(len(v))}
        rr, rp, ri = rangs(rec), rangs(per), rangs(imp)
        scores = [p["recence"] / (60 + rr[i]) + p["pertinence"] / (60 + rp[i]) + p["importance"] / (60 + ri[i])
                  for i in range(len(candidats))]
        penalite = r["penalite_autre_regime"] / 60
    else:
        nr, npe, ni = _min_max(rec), _min_max(per), _min_max(imp)
        scores = [p["recence"] * nr[i] + p["pertinence"] * npe[i] + p["importance"] * ni[i] for i in range(len(candidats))]
        penalite = r["penalite_autre_regime"]
    sortie = []
    for i, c in enumerate(candidats):
        d = dict(c)
        autre = (d.get("couche") == "moyen" and d.get("regime") and regime_actuel
                 and regime_actuel != "inconnu" and d["regime"] != regime_actuel)
        d["score"] = round(scores[i] - (penalite if autre else 0), 4)
        d["recence"], d["importance"] = round(rec[i], 3), round(imp[i] * 100, 1)
        d["autre_regime"] = bool(autre)
        sortie.append(d)
    return sorted(sortie, key=lambda x: -x["score"])


def choisir(classes, k=5, r=None, hasard=None):
    """Les k meilleurs, dont 1 sur 5 tiré parmi les peu cités (Thompson) et marqué « exploration »."""
    r = r or reglages()
    hasard = hasard or random
    if len(classes) <= k:
        return [dict(c, exploration=False) for c in classes]
    n_expl = k // r["exploration_une_sur"]
    gardes = [dict(c, exploration=False) for c in classes[: k - n_expl]]
    reste = [c for c in classes[k - n_expl:] if int(c.get("nb_cite") or 0) <= r["peu_cite_max"]]
    for _ in range(n_expl):
        if not reste:
            break
        tirage = max(reste, key=lambda c: hasard.betavariate(float(c.get("nb_juste") or 0) + 1, float(c.get("nb_faux") or 0) + 1))
        reste.remove(tirage)
        gardes.append(dict(tirage, exploration=True))
    for c in classes[k - n_expl:]:  # plus personne à explorer : on complète avec les suivants
        if len(gardes) >= k:
            break
        if all(g["id"] != c["id"] for g in gardes):
            gardes.append(dict(c, exploration=False))
    return gardes


def rappeler(texte, k=5, types=None, avant=None, regime_actuel=None, conditions=None):
    """Rappel classé pour un débat. Ne modifie rien (les compteurs bougent dans noter_rappels)."""
    r = reglages()
    bruts = rechercher(texte, k=r["candidats"], types=types, avant=avant)
    if avant:
        # Revue n°7 : l'archivage est décidé avec les résultats d'AUJOURD'HUI (un souvenir démenti plus tard perd son
        # importance et part aux archives). En Rejeu, filtrer les archivés cachait donc au juge du passé les souvenirs
        # qui allaient se révéler faux : les scores du Rejeu paraissaient meilleurs qu'en direct. Seuls les doublons
        # (même contenu qu'un souvenir gardé) restent écartés.
        candidats = [b for b in bruts if not b.get("archive") or not str(b.get("archive_raison") or "").startswith("doublon")]
    else:
        candidats = [b for b in bruts if not b.get("archive")]
    quand, m = None, None
    if avant:
        # Rejeu : les compteurs d'aujourd'hui viennent de résultats FUTURS pour la date rejouée → neutralisés.
        quand, m = depuis_iso(avant), 0.5
        candidats = [dict(c, nb_juste=0, nb_faux=0, malus=0, nb_cite=0, derniere_utilisation=None) for c in candidats]
    return choisir(classer(candidats, regime_actuel, quand, r, m, conditions), k, r)


# ---------- vie des souvenirs ----------

def _ids(valeur, permis):
    sortie = set()
    for v in valeur if isinstance(valeur, list) else []:
        try:
            n = int(str(v).strip().lstrip("#"))
        except (TypeError, ValueError):
            continue
        if n in permis:
            sortie.add(n)
    return sortie


def citations(souvenirs, verdict, echanges):
    """Identifiants cités par le juge et par chaque avocat (seulement parmi les souvenirs fournis)."""
    permis = {s["id"] for s in souvenirs}
    h = (echanges or {}).get("haussier", {}).get("ouverture", {})
    b = (echanges or {}).get("baissier", {}).get("ouverture", {})
    return (_ids((verdict or {}).get("souvenirs_utilises"), permis),
            _ids(h.get("souvenirs_cites"), permis), _ids(b.get("souvenirs_cites"), permis))


def noter_rappels(debat_id, souvenirs, cites_juge=(), cites_h=(), cites_b=()):
    """Après un débat ENREGISTRÉ (jamais pendant un rejeu) : rappel, citation, horloge, malus d'oubli."""
    r = reglages()
    for rang, s in enumerate(souvenirs, 1):
        cite = s["id"] in cites_juge or s["id"] in cites_h or s["id"] in cites_b
        memoire.executer("insert or replace into rappels(debat_id, souvenir_id, rang, exploration, cite_juge, cite_haussier, cite_baissier)"
                         " values(?,?,?,?,?,?,?)", (debat_id, s["id"], rang, int(bool(s.get("exploration"))),
                                                    int(s["id"] in cites_juge), int(s["id"] in cites_h), int(s["id"] in cites_b)))
        if cite:
            memoire.executer("update souvenirs set nb_rappele=nb_rappele+1, nb_cite=nb_cite+1, derniere_utilisation=? where id=?",
                             (iso(), s["id"]))
        else:
            memoire.executer("update souvenirs set nb_rappele=nb_rappele+1, nb_ignore=nb_ignore+1 where id=?", (s["id"],))
            l = memoire.lignes("select nb_ignore from souvenirs where id=?", (s["id"],))
            if l and l[0]["nb_ignore"] and l[0]["nb_ignore"] % r["ignore_par_malus"] == 0:
                # Rappelé 10 fois sans jamais servir : importance -5 (les agents ignorent beaucoup de souvenirs).
                memoire.executer("update souvenirs set malus=malus+? where id=?", (r["malus"], s["id"]))
    _mettre_a_jour(ids=[s["id"] for s in souvenirs])


def juger_debat(debat_id, juste, suivi="haussier"):
    """Résultat d'un signal : poids 1 aux souvenirs cités par le juge ou l'avocat suivi, 0,5 à ceux de l'autre avocat."""
    autre = "baissier" if suivi == "haussier" else "haussier"
    touches = []
    for rp in memoire.lignes("select * from rappels where debat_id=? and juge=0", (debat_id,)):
        poids = 1.0 if rp["cite_juge"] or rp[f"cite_{suivi}"] else (0.5 if rp[f"cite_{autre}"] else 0.0)
        if poids:
            colonne = "nb_juste" if juste else "nb_faux"
            memoire.executer(f"update souvenirs set {colonne}={colonne}+? where id=?", (poids, rp["souvenir_id"]))
            touches.append(rp["souvenir_id"])
    memoire.executer("update rappels set juge=1 where debat_id=?", (debat_id,))
    _mettre_a_jour(ids=touches)
    return touches


def juger_souvenir(type_, ref, juste, poids=1.0):
    """Résultat direct d'un souvenir (ex. analyse vidéo vérifiée sur les vrais prix)."""
    colonne = "nb_juste" if juste else "nb_faux"
    ids = [l["id"] for l in memoire.lignes("select id from souvenirs where type=? and ref=?", (type_, str(ref)))]
    for i in ids:
        memoire.executer(f"update souvenirs set {colonne}={colonne}+? where id=?", (poids, i))
    _mettre_a_jour(ids=ids)
    return ids


def _mettre_a_jour(ids=None, quand=None):
    """Recalcule l'importance, promeut et archive. Sans `ids` : toute la mémoire (tri de nuit)."""
    r = reglages()
    m = justesse_moyenne()
    if ids is None:
        lignes = memoire.lignes("select * from souvenirs where archive=0")
    elif ids:
        lignes = memoire.lignes(f"select * from souvenirs where archive=0 and id in ({','.join('?' * len(ids))})", tuple(ids))
    else:
        lignes = []
    promus, archives = [], []
    for s in lignes:
        imp = importance(s, m)
        memoire.executer("update souvenirs set importance=? where id=?", (imp, s["id"]))
        j, f = float(s["nb_juste"] or 0), float(s["nb_faux"] or 0)
        raison = None
        if f >= j + r["oubli_faux_d_avance"]:
            raison = f"faux {f:g} fois contre {j:g} juste(s)"
        elif imp < r["archive_importance"]:
            raison = f"importance {imp:g} < {r['archive_importance']}"
        elif ids is None and recence(s, quand) < r["archive_recence"]:
            raison = "trop ancien et plus jamais cité"
        if raison:
            memoire.executer("update souvenirs set archive=1, archive_raison=? where id=?", (raison, s["id"]))
            archives.append(s["id"])
            continue
        couche = s["couche"] or "moyen"
        if (int(s["nb_cite"] or 0) >= r["promotion_citations"] and j > f and couche != "long"):
            nouvelle = ORDRE[ORDRE.index(couche) + 1]
            memoire.executer("update souvenirs set couche=?, nb_cite=0 where id=?", (nouvelle, s["id"]))
            promus.append((s["id"], nouvelle))
    return promus, archives


# ---------- tri de nuit ----------

def similarites_voisins(limite=400):
    """Similarité de chaque souvenir avec son plus proche voisin : sert à calibrer le seuil des doublons (Q2 f)."""
    if _dimension() is None:
        return []
    sortie = []
    for s in memoire.lignes("select id from souvenirs where archive=0 and vectorise=1 order by id desc limit ?", (limite,)):
        with memoire.transaction() as db:
            v = db.execute("select embedding from vec_souvenirs where rowid=?", (s["id"],)).fetchone()
            if not v:
                continue
            proches = db.execute("select rowid, distance from vec_souvenirs where embedding match ? and k = 2 order by distance",
                                         (v[0],)).fetchall()
        autres = [p for p in proches if p[0] != s["id"]]
        if autres:
            sortie.append((s["id"], autres[0][0], round(1 - autres[0][1], 4)))
    return sortie


def fusionner_doublons(seuil=None):
    """Doublons (même type, similarité > seuil) : on garde le plus ancien, on additionne les compteurs,
    le plus récent est archivé (« doublon de #… ») — rien n'est effacé."""
    seuil = reglages()["seuil_doublon"] if seuil is None else seuil
    fusions = []
    for a, b, sim in similarites_voisins():
        if sim <= seuil:
            continue
        sa = memoire.lignes("select * from souvenirs where id=?", (a,))
        sb = memoire.lignes("select * from souvenirs where id=?", (b,))
        if not sa or not sb or sa[0]["archive"] or sb[0]["archive"] or sa[0]["type"] != sb[0]["type"]:
            continue
        garde, part = (sa[0], sb[0]) if a < b else (sb[0], sa[0])
        memoire.executer("update souvenirs set nb_cite=nb_cite+?, nb_juste=nb_juste+?, nb_faux=nb_faux+?, nb_rappele=nb_rappele+? where id=?",
                         (part["nb_cite"] or 0, part["nb_juste"] or 0, part["nb_faux"] or 0, part["nb_rappele"] or 0, garde["id"]))
        memoire.executer("update souvenirs set archive=1, archive_raison=? where id=?", (f"doublon de #{garde['id']} ({sim})", part["id"]))
        fusions.append((garde["id"], part["id"], sim))
    return fusions


def exporter(chemin=None):
    """Export lisible, rangé par tiroir (donnees/memoire-du-bot.md)."""
    chemin = Path(chemin) if chemin else EXPORT
    m = justesse_moyenne()
    lignes = [f"# Mémoire du bot — {iso()[:16]} (UTC)", "",
              f"Justesse moyenne de la mémoire : {m:.2f}. Importance = jamais notée par une IA, seulement par les vrais prix.", ""]
    for couche in ORDRE:
        ss = memoire.lignes("select * from souvenirs where archive=0 and couche=? order by importance desc, id desc", (couche,))
        lignes += [f"## {TIROIR[couche].capitalize()} (couche {couche}, {len(ss)} souvenirs)", ""]
        for s in ss[:200]:
            lignes.append(f"- #{s['id']} [{s['type']}{', régime ' + s['regime'] if s['regime'] else ''}] importance {s['importance']}, "
                          f"cité {s['nb_cite']}×, juste {s['nb_juste']:g} / faux {s['nb_faux']:g} — {str(s['texte'])[:220]}")
        lignes.append("")
    n_arch = memoire.lignes("select count(*) n from souvenirs where archive=1")[0]["n"]
    n_att = memoire.lignes("select count(*) n from souvenirs_attente")[0]["n"]
    lignes += [f"## Archivés : {n_arch} (jamais effacés, plus rappelés) — mis de côté à l'écriture : {n_att}", ""]
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes), encoding="utf-8")
    return chemin


def tri_de_nuit():
    """Entretien quotidien : importance, promotions, archivage, doublons (si calibré), export lisible."""
    promus, archives = _mettre_a_jour(ids=None)
    fusions = fusionner_doublons() if reglages()["fusion_active"] else []
    sims = [x[2] for x in similarites_voisins()]
    calibrage = None
    if sims:
        sims.sort()
        calibrage = {q: sims[min(len(sims) - 1, int(q / 100 * len(sims)))] for q in (50, 90, 99)}
    exporter()
    journal.info(f"🌙 tri de nuit de la mémoire : {len(promus)} promu(s), {len(archives)} archivé(s), {len(fusions)} doublon(s)"
                 + (f" ; similarité au voisin médiane {calibrage[50]}, 90 % {calibrage[90]}, 99 % {calibrage[99]}" if calibrage else ""))
    return {"promus": promus, "archives": archives, "fusions": fusions, "calibrage": calibrage}


def classee():
    """Étape 10 : souvenirs par tiroir (exceptionnel / situationnel / durable), archivés, mis de côté, règles apprises.
    (19/12/2026, revue n°4 : vient de ville.py, qui lisait les tables de ce module.)"""
    from . import regles
    try:
        par = {l["couche"]: l["n"] for l in memoire.lignes("select couche, count(*) n from souvenirs where archive=0 group by couche")}
        return {"exceptionnel": par.get("court", 0), "situationnel": par.get("moyen", 0), "durable": par.get("long", 0),
                "archives": memoire.lignes("select count(*) n from souvenirs where archive=1")[0]["n"],
                "mis_de_cote": memoire.lignes("select count(*) n from souvenirs_attente")[0]["n"],
                "regles": regles.actives()}
    except Exception:
        return {}


def sans_vecteur():
    return memoire.lignes("select count(*) n from souvenirs where vectorise=0")[0]["n"]
