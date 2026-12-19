"""Mémoire du système : base SQLite + index vectoriel sqlite-vec.

Tout ce que les agents produisent y est archivé : analyses vidéo, débats, signaux, puis leurs
résultats réels. Les « leçons » (situation + ce qui s'est vraiment passé) sont retrouvées par
ressemblance avant chaque nouveau débat : c'est l'apprentissage continu.

On y trouve aussi : chaque appel de modèle (statistiques par modèle), les rejeux du passé, et la
consommation de tokens du mois. Le paramètre « avant » de plusieurs fonctions ne garde que ce qui
était connu à une date donnée : il sert à rejouer le passé sans connaître le futur.
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import timedelta

import sqlite_vec

from . import evenements
from .config import DONNEES, depuis_iso, iso, journal, maintenant

CHEMIN = DONNEES / "memoire.sqlite"
_verrou = threading.RLock()

SCHEMA = """
create table if not exists analyses (
    id integer primary key, cree_le text, source_type text, source text, auteur text, titre text,
    actif text, biais text, horizon_heures real, confiance real, qualite real, resume text, json text,
    prix_au_moment real, evaluee integer default 0, correcte integer, variation_pct real
);
create table if not exists debats (
    id integer primary key, cree_le text, symbole text, contexte text, echanges text, verdict text, modeles text
);
create table if not exists signaux (
    id text primary key, cree_le text, symbole text, decision text, json text,
    statut text, prix_entree_reel real, rempli_le text, resultat_r real, cloture_le text, note text
);
create table if not exists souvenirs (
    id integer primary key, cree_le text, type text, ref text, texte text, vectorise integer default 0
);
create table if not exists sources_vues (source text primary key, vu_le text, statut text);
create table if not exists souvenirs_attente (
    id integer primary key, cree_le text, type text, ref text, texte text, raison text
);
create table if not exists rappels (
    debat_id integer, souvenir_id integer, rang integer, exploration integer default 0,
    cite_juge integer default 0, cite_haussier integer default 0, cite_baissier integer default 0, juge integer default 0,
    primary key (debat_id, souvenir_id)
);
create table if not exists meta (cle text primary key, valeur text);
create table if not exists consommation (
    mois text, fournisseur text, tokens integer default 0, appels integer default 0, primary key (mois, fournisseur)
);
create table if not exists appels (
    id integer primary key, le text, role text, modele text, ok integer, statut text, duree real, tokens integer
);
create index if not exists appels_le on appels(le);
create table if not exists rejeux (
    id integer primary key, cree_le text, lot text, date_rejouee text, prix real, mode text, verdict text,
    modeles text, duree_s real, signal text, resultat text, resultat_r real, reference_r real,
    variation_24h_pct real, jugement text
);
"""


def _migrer(db):
    """Mises à niveau rejouables : ajoute ce qui manque, ne supprime jamais rien d'utile."""
    colonnes = {r[1] for r in db.execute("pragma table_info(debats)")}
    if "duree_s" not in colonnes:
        db.execute("alter table debats add column duree_s real")
    if "mode" not in colonnes:
        db.execute("alter table debats add column mode text")
    _migrer_souvenirs(db)
    db.execute("delete from appels where le < ?", (iso(maintenant() - timedelta(days=30)),))
    db.commit()


# Étape 6 (17/12/2026) : mémoire classée. Colonnes ajoutées sans rien supprimer ; les anciennes lignes sont complétées.
COLONNES_SOUVENIRS = {
    "couche": "text", "publie_le": "text", "source": "text", "regime": "text default ''",
    "derniere_utilisation": "text", "nb_rappele": "integer default 0", "nb_cite": "integer default 0",
    "nb_ignore": "integer default 0", "nb_juste": "real default 0", "nb_faux": "real default 0",
    "facteur_depart": "real default 1.0", "malus": "real default 0", "importance": "real",
    "archive": "integer default 0", "archive_raison": "text",
    "conditions": "text",  # étape 17 : conditions de marché du moment (JSON), pour le rappel par conditions
}
COUCHE_PAR_TYPE = {"analyse": "court", "debat": "moyen", "lecon": "moyen"}


def _date_video(texte, repli):
    """« 20261110 » (yt-dlp) → « 2026-11-10T00:00:00Z » ; sinon la date de repli."""
    t = str(texte or "").strip()
    if len(t) == 8 and t.isdigit():
        return f"{t[:4]}-{t[4:6]}-{t[6:]}T00:00:00Z"
    return repli


def _migrer_souvenirs(db):
    colonnes = {r[1] for r in db.execute("pragma table_info(souvenirs)")}
    for nom, genre in COLONNES_SOUVENIRS.items():
        if nom not in colonnes:
            db.execute(f"alter table souvenirs add column {nom} {genre}")
    for type_, couche in COUCHE_PAR_TYPE.items():
        db.execute("update souvenirs set couche=? where couche is null and type=?", (couche, type_))
    db.execute("update souvenirs set couche='moyen' where couche is null")
    # Souvenirs d'analyses vidéo : date et source de la vidéo ; contenu promotionnel → importance de départ réduite.
    for s in db.execute("select s.id, s.cree_le, a.source, a.json from souvenirs s join analyses a "
                        "on s.type='analyse' and s.ref = cast(a.id as text) where s.publie_le is null").fetchall():
        try:
            fiche = json.loads(s[3] or "{}")
        except ValueError:
            fiche = {}
        date = _date_video((fiche.get("_source") or {}).get("date"), s[1])
        facteur = FACTEUR_PROMO if fiche.get("signaux_promotionnels") else 1.0
        db.execute("update souvenirs set publie_le=?, source=?, facteur_depart=? where id=?", (date, s[2], facteur, s[0]))
    db.execute("update souvenirs set publie_le=cree_le where publie_le is null")
    db.execute("update souvenirs set source='bot' where source is null")
    db.execute("update souvenirs set regime='' where regime is null")


FACTEUR_PROMO = 0.8


def connexion(chemin=None):
    db = sqlite3.connect(chemin or CHEMIN, timeout=30, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    db.executescript(SCHEMA)
    _migrer(db)
    return db


DB = connexion()


def executer(sql, params=()):
    with _verrou:
        cur = DB.execute(sql, params)
        if not getattr(_profondeur, "n", 0):  # 19/12/2026 : dans une transaction, c'est elle qui valide à la fin
            DB.commit()
        return cur


_profondeur = threading.local()


@contextmanager
def transaction():
    """Accès direct à la connexion, verrou tenu (plusieurs requêtes d'un seul tenant : vecteurs, index) : validé à la
    fin, annulé en cas d'erreur (rien d'écrit à moitié qu'un autre commit validerait). Imbriquée, seule la transaction
    la plus extérieure valide ou annule (19/12/2026, revue)."""
    with _verrou:
        n = getattr(_profondeur, "n", 0)
        _profondeur.n = n + 1
        try:
            yield DB
        except BaseException:
            if n == 0:
                try:
                    DB.rollback()
                except sqlite3.Error:
                    pass
            raise
        else:
            if n == 0:
                DB.commit()
        finally:
            _profondeur.n = n


def creer_tables(script, colonnes=None):
    """Seule porte pour qu'un module crée ses propres tables (revue n°3, 19/12/2026) : script SQL « create table if not
    exists ... », plus des colonnes ajoutées après coup {table: {colonne: type}} si elles manquent encore."""
    with _verrou:
        DB.executescript(script)
        for table, cols in (colonnes or {}).items():
            presentes = {c[1] for c in DB.execute(f"pragma table_info({table})").fetchall()}
            for nom, type_ in cols.items():
                if nom not in presentes:
                    DB.execute(f"alter table {table} add column {nom} {type_}")
        DB.commit()


def tailles(tables=("analyses", "debats", "signaux", "souvenirs")):
    """Nombre de lignes des grandes tables (tableau de la ville et « orchestrateur etat » lisent le même compte)."""
    return {t: lignes(f"select count(*) n from {t}")[0]["n"] for t in tables}


def lignes(sql, params=()):
    with _verrou:
        return [dict(r) for r in DB.execute(sql, params).fetchall()]


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)


def _json(texte, defaut=None):
    try:
        return json.loads(texte) if texte else defaut
    except (TypeError, ValueError):
        return defaut


# ---------- sources déjà vues ----------

def deja_vue(source):
    return bool(lignes("select 1 from sources_vues where source=?", (source,)))


def statut_vue(source):
    l = lignes("select statut from sources_vues where source=?", (source,))
    return l[0]["statut"] if l else None


def marquer_vue(source, statut):
    executer("insert or replace into sources_vues values(?,?,?)", (source, iso(), statut))


def sauvegarder(garder=7):
    """Copie cohérente et VÉRIFIÉE de la mémoire dans donnees/sauvegardes, 7 derniers jours."""
    dossier = DONNEES / "sauvegardes"
    dossier.mkdir(exist_ok=True)
    cible = dossier / f"memoire-{iso()[:10]}.sqlite"
    with _verrou:
        copie = sqlite3.connect(cible)
        try:
            DB.backup(copie)
            etat = copie.execute("pragma quick_check").fetchone()[0]
        finally:
            copie.close()
    if etat != "ok":
        cible.unlink(missing_ok=True)
        raise sqlite3.DatabaseError(f"copie de la mémoire abîmée ({etat}) : anciennes sauvegardes gardées")
    for vieux in sorted(dossier.glob("memoire-*.sqlite"))[:-garder]:
        vieux.unlink()
    return cible


# ---------- débats, rejeux, chronologie ----------

def chronologie(limite=80):
    """Débats, signaux, analyses vidéo et rejeux, du plus récent au plus ancien."""
    lignes_ = []
    from . import registre_debats
    for d in registre_debats.recents(limite):
        lignes_.append({"type": "debat", "id": d["id"], "le": d["cree_le"], "titre": f"Débat : {d['decision']}",
                        "detail": (d["raisons"][:1] or [""])[0][:200], "decision": d["decision"], "confiance": d["confiance"],
                        "modeles": d["modeles"], "duree_s": d["duree_s"], "mode": d["mode"]})
    from . import registre_signaux as registre
    for s in registre.recents(limite):
        lignes_.append({"type": "signal", "id": s["id"], "le": s["cree_le"], "titre": f"Signal {s['decision']}",
                        "detail": s["statut"], "decision": s["decision"], "statut": s["statut"], "r": s["resultat_r"]})
    from . import registre_analyses
    for a in registre_analyses.dernieres(limite, "id, cree_le, titre, auteur, biais"):
        lignes_.append({"type": "analyse", "id": a["id"], "le": a["cree_le"], "titre": a["titre"] or "Analyse vidéo",
                        "detail": a["auteur"] or "", "biais": a["biais"]})
    from . import registre_rejeux
    for r in registre_rejeux.recents(limite):
        lignes_.append({"type": "rejeu", "id": r["id"], "le": r["cree_le"], "titre": f"Rejeu du {(r['date_rejouee'] or '')[:16]}",
                        "detail": r["jugement"] or "", "decision": (_json(r["verdict"], {}) or {}).get("decision"),
                        "r": r["resultat_r"], "mode": r["mode"], "lot": r["lot"]})
    return sorted(lignes_, key=lambda x: x["le"] or "", reverse=True)[:limite]
