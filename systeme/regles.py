"""Règles apprises — étape 6, rubrique 1 (ajout Q16b, 17/12/2026).

Idée inspirée de qrak/LLM_trader (licence MIT, src/trading/brain_reflection.py), réécrite ici :
- les signaux jugés sont regroupés par clé « sens | régime | tranche d'ADX » ;
- une règle « bonne » naît quand un groupe a au moins 3 réussites ET au moins 60 % de réussite ;
  une règle « à éviter » naît de la même façon avec les échecs ;
- ensuite chaque nouveau résultat du groupe la valide ou la contredit ;
- elle est retirée quand contradictions ≥ max(3, soutiens / 2) ET contradictions > validations.
Les règles actives entrent dans le dossier du juge : de simples observations, JAMAIS un ordre automatique.
Recalcul complet et chronologique à chaque évaluation : même entrée → même résultat (facile à tester).
"""
import json

from . import memoire
from . import registre_signaux as registre
from . import registre_debats
from .config import iso

MIN_CAS, TAUX_MIN, RETRAIT_MIN = 3, 0.6, 3

memoire.executer("""create table if not exists regles (
    cle text, type text, texte text, soutiens integer, validations integer, contradictions integer,
    active integer, cree_le text, retire_le text, raison text, primary key (cle, type))""")


def tranche_adx(adx):
    if adx is None:
        return "adx inconnu"
    return "adx faible" if adx < 18 else ("adx moyen" if adx < 25 else "adx fort")


def cle(sens, regime, adx):
    return f"{sens}|{regime or 'inconnu'}|{tranche_adx(adx)}"


def calculer(resultats):
    """`resultats` : liste chronologique de (clé, juste: bool, date). Renvoie {(clé, type): règle}."""
    regles, groupes = {}, {}
    for k, juste, quand in resultats:
        g = groupes.setdefault(k, {"oui": 0, "non": 0})
        # 1) un résultat valide ou contredit les règles déjà actives de ce groupe
        for type_, attendu in (("bonne", True), ("a_eviter", False)):
            rg = regles.get((k, type_))
            if rg and rg["active"]:
                if juste == attendu:
                    rg["validations"] += 1
                else:
                    rg["contradictions"] += 1
                    if rg["contradictions"] >= max(RETRAIT_MIN, rg["soutiens"] / 2) and rg["contradictions"] > rg["validations"]:
                        rg.update(active=0, retire_le=quand,
                                  raison=f"{rg['contradictions']} contradictions contre {rg['validations']} validations")
        g["oui" if juste else "non"] += 1
        total = g["oui"] + g["non"]
        # 2) naissance d'une règle (une seule fois par groupe et par type)
        for type_, n in (("bonne", g["oui"]), ("a_eviter", g["non"])):
            if (k, type_) not in regles and n >= MIN_CAS and n / total >= TAUX_MIN:
                sens, regime, adx = k.split("|")
                quoi = "ont souvent RÉUSSI" if type_ == "bonne" else "ont souvent ÉCHOUÉ"
                regles[(k, type_)] = {
                    "cle": k, "type": type_, "soutiens": n, "validations": 0, "contradictions": 0, "active": 1,
                    "cree_le": quand, "retire_le": None, "raison": None,
                    "texte": f"Les signaux {sens} en marché {regime} ({adx}) {quoi} : {g['oui']} réussite(s), "
                             f"{g['non']} échec(s) ({100 * n / total:.0f} %). Observation passée, pas une consigne.",
                }
    return regles


def _resultats_des_signaux():
    sortie = []
    for s in sorted((s for s in registre.termines() if s["cloture_le"] is not None), key=lambda s: s["cloture_le"]):
        try:
            sig = json.loads(s["json"] or "{}")
        except ValueError:
            continue
        juste = s["statut"] == "GAGNANT" or (s["statut"] == "CLOTURE" and (s["resultat_r"] or 0) > 0)
        regime, adx = "inconnu", None
        ctx = registre_debats.contexte(sig.get("debat_id"))
        if ctx:
            try:
                r = (ctx.get("marche") or {}).get("regime") or {}
                regime, adx = r.get("etat") or "inconnu", r.get("adx14")
            except ValueError:
                pass
        sortie.append((cle(str(sig.get("decision") or "ACHAT").lower(), regime, adx), juste, s["cloture_le"]))
    return sortie


def _resultats_des_verdicts():
    """Revue n°8 : les ATTENDRE notés à 72 h (module Résultat) nourrissent aussi les règles, sous le sens « attendre » :
    une règle « à éviter » dit alors que s'abstenir dans ce régime a souvent fait rater des hausses."""
    try:
        from . import resultat
        resultat._table()
        lignes = memoire.lignes("select debat_id, juste, connu_le from verdicts_notes where decision='ATTENDRE' and r is not null")
    except Exception:
        return []
    sortie = []
    for v in lignes:
        r = ((registre_debats.contexte(v["debat_id"]) or {}).get("marche") or {}).get("regime") or {}
        sortie.append((cle("attendre", r.get("etat") or "inconnu", r.get("adx14")), bool(v["juste"]), v["connu_le"]))
    return sortie


def _tous_les_resultats():
    return sorted(_resultats_des_signaux() + _resultats_des_verdicts(), key=lambda x: x[2] or "")


def actives_a_la_date(avant):
    """Revue n°8 : pour un Rejeu, les règles telles qu'elles étaient à la date `avant` (seuls les résultats CONNUS
    avant cette date comptent). calculer() est pur et chronologique : on le coupe simplement à la date."""
    avant = avant if isinstance(avant, str) else iso(avant)
    regles = calculer([x for x in _tous_les_resultats() if x[2] and x[2] <= avant])
    actives = sorted((r for r in regles.values() if r["active"]), key=lambda r: -r["soutiens"])
    return [r["texte"] for r in actives[:6]]


def recalculer():
    regles = calculer(_tous_les_resultats())
    for rg in regles.values():
        memoire.executer("insert or replace into regles(cle, type, texte, soutiens, validations, contradictions, active, cree_le, retire_le, raison)"
                         " values(?,?,?,?,?,?,?,?,?,?)", (rg["cle"], rg["type"], rg["texte"], rg["soutiens"], rg["validations"],
                                                          rg["contradictions"], rg["active"], rg["cree_le"] or iso(), rg["retire_le"], rg["raison"]))
    return regles


def actives():
    """Pour le dossier du juge : textes des règles actives (observations, jamais des ordres)."""
    try:
        return [r["texte"] for r in memoire.lignes("select texte from regles where active=1 order by soutiens desc limit 6")]
    except Exception:
        return []
