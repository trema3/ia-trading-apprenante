"""Registre des analyses vidéo (revue d'architecture n°3, 19/12/2026) : le seul module qui lit et écrit la table
« analyses » (fiche de l'analyste, notation par l'évaluateur, lectures du juge, du tableau et des bilans).
Même motif que registre_signaux et registre_debats."""
from . import memoire
from .config import iso

COURTES = "id, cree_le, source_type, source, auteur, titre, biais, qualite, json"
POUR_LE_JUGE = "id, cree_le, source_type, auteur, titre, actif, biais, horizon_heures, qualite, prix_au_moment, resume, json"


def enregistrer(video, fiche, prix):
    """Fiche d'une vidéo analysée → id. « video » : type, source, auteur, titre."""
    return memoire.executer(
        "insert into analyses(cree_le, source_type, source, auteur, titre, actif, biais, horizon_heures, confiance, qualite, resume, json, prix_au_moment)"
        " values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (iso(), video["type"], video["source"], video["auteur"], video["titre"], fiche.get("actif_principal"),
         fiche.get("biais") or "non_applicable", fiche.get("horizon_heures"), fiche.get("confiance_auteur"),
         fiche.get("qualite_preuves"), fiche.get("resume", ""), memoire.dump(fiche), prix),
    ).lastrowid


def avant(ref, limite=60):
    """Les dernières analyses écrites au plus tard à « ref » (le juge ne voit jamais le futur au rejeu)."""
    return memoire.lignes(f"select {POUR_LE_JUGE} from analyses where cree_le <= ? order by id desc limit ?", (ref, limite))


def dernieres(limite=8, colonnes=COURTES):
    return memoire.lignes(f"select {colonnes} from analyses order by id desc limit ?", (limite,))


def a_evaluer():
    """Analyses avec un avis (haussier, baissier, neutre) et un prix de départ, pas encore notées."""
    return memoire.lignes("select * from analyses where evaluee=0 and prix_au_moment is not null "
                          "and biais in ('haussier','baissier','neutre')")


def noter(id_, correcte=None, variation_pct=None):
    """Note une analyse : juste ou non (None = invérifiable), et le mouvement réel."""
    memoire.executer("update analyses set evaluee=1, correcte=?, variation_pct=? where id=?",
                     (None if correcte is None else int(correcte), variation_pct, id_))


def directions_notees():
    """Avis haussier / baissier notés avec le mouvement réel (test de direction des vidéos)."""
    return memoire.lignes("select biais, variation_pct from analyses where evaluee=1 and variation_pct is not null "
                          "and biais in ('haussier','baissier')")


def notees_par_source():
    return memoire.lignes("select coalesce(nullif(auteur,''), source_type) as source, cree_le, horizon_heures, correcte, biais, "
                          "variation_pct from analyses where evaluee=1 and correcte is not null")
