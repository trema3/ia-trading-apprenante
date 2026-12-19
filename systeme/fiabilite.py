"""Fiabilité du système en ARGENT FICTIF : courbe des gains et seuil choisi par l'utilisateur.

Ce module ne fait que LIRE et CALCULER. Il n'active rien, n'envoie aucun ordre et ne modifie aucun réglage.
Le seuil (`config.json` → `seuil_fiabilite_reel`, niveau « Prudent » décidé par l'utilisateur le 12/11/2026)
est une condition NÉCESSAIRE : même atteint, seul l'utilisateur peut activer le mode réel, et chaque ordre
réel garde son clic.

Tout doute est compté du côté PRUDENT :
- un résultat illisible compte comme une perte complète (-1 R) ;
- une taille de position illisible compte la perte au risque maximal permis, et ne compte aucun gain ;
- une date illisible donne une durée de 0 jour, et une date de clôture illisible rend la perte maximale non garantie ;
- les signaux sont rangés d'après l'instant lu (pas d'après le texte) ; à instant égal, les pertes d'abord ;
- un nombre démesuré (montant au-delà de `MONTANT_MAX_USDT`) bloque les conditions de gain et de perte ;
- les calculs et les comparaisons au seuil sont EXACTS (fractions) ; l'arrondi ne sert qu'à l'affichage ;
- un seuil absent ou invalide dans les réglages est remplacé par le niveau « Prudent ».
"""
import json
import math
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction

from . import memoire
from . import registre_signaux as registre
from .config import CONFIG, depuis_iso

# Niveau « Prudent » (décision de l'utilisateur du 12/11/2026, relevé le 17/12/2026 à 100 signaux et 6 mois).
# Sert quand un réglage est absent ou invalide.
PRUDENT = {
    "signaux_termines_min": 100,
    "jours_min": 180,
    "gain_net_apres_frais_min_usdt": 0.0,
    "perte_max_pct_capital": 10.0,
    "taux_reussite_min_pct": 45.0,
}
# Au-delà de ce montant (mille milliards d'USDT), un gain ou un cumul est une donnée abîmée : il est refusé.
# La justesse des additions ne dépend pas de cette borne (calcul exact) ; c'est une garde de bon sens en plus.
MONTANT_MAX_USDT = 1e12
TERMINES = registre.TERMINES
RAPPEL = ("Condition nécessaire seulement : le mode réel ne peut être activé que par l'utilisateur, "
          "et chaque ordre réel exige son clic.")


def _nombre(valeur):
    """Un nombre fini, sinon None (True et False ne sont pas des nombres)."""
    if isinstance(valeur, bool):
        return None
    if isinstance(valeur, str):
        try:
            valeur = float(valeur.strip().replace(",", "."))
        except ValueError:
            return None
    if not isinstance(valeur, (int, float, Decimal)):
        return None
    try:
        # Un entier JSON plus grand que la plage des nombres à virgule (10**400) lève OverflowError.
        valeur = float(valeur)
    except (OverflowError, ValueError, ArithmeticError):
        return None
    return valeur if math.isfinite(valeur) else None


def _exact(nombre):
    """La valeur EXACTE d'un nombre déjà validé par `_nombre`, telle qu'elle s'écrit en décimal.

    333.33334 devient exactement 33333334/100000 : les additions et les comparaisons au seuil n'ont alors
    plus aucune erreur d'arrondi (revue de Codex du 13/11 : trois pertes de 333,33334 font 1 000,00002).
    """
    if isinstance(nombre, (int, Decimal, Fraction)):
        return Fraction(nombre)
    return Fraction(repr(float(nombre)))


def seuil_applique(reglage=None):
    """Le seuil utilisé : chaque valeur du réglage si elle est un nombre positif ou nul, sinon celle de « Prudent »."""
    reglage = reglage if isinstance(reglage, dict) else {}
    seuil, remplaces = {}, []
    for cle, defaut in PRUDENT.items():
        v = _nombre(reglage.get(cle))
        if v is None or v < 0:
            remplaces.append(cle)
            v = float(defaut)
        seuil[cle] = v
    return seuil, remplaces


def _risque_usdt(ligne):
    """Le risque du signal en USDT fictifs, EXACT (tel qu'il est écrit dans le JSON), sinon None."""
    try:
        # parse_float=Decimal : le nombre est lu tel qu'il est écrit, sans passer par un nombre à virgule.
        taille = (json.loads(ligne.get("json") or "{}", parse_float=Decimal) or {}).get("taille") or {}
        brut = taille.get("risque_usdt")
        if isinstance(brut, str):
            texte = brut.strip().replace(",", ".")
            float(texte)  # même règle de lecture qu'avant : un texte refusé ici (« 1__0 ») reste illisible
            brut = Decimal(texte)
        v = _nombre(brut)
    except (TypeError, ValueError, AttributeError, ArithmeticError):
        return None
    # v fini et > 0 : l'exposant est borné (entre 1e-324 et 1e308), la fraction exacte reste petite.
    return _exact(brut) if v is not None and v > 0 else None


def _date(texte):
    try:
        return depuis_iso(texte)
    except (TypeError, ValueError, OverflowError):
        return None


def calculer(signaux, reglage=None, capital=None, risque_max_usdt=None):
    """Fonction pure. `signaux` : lignes terminées (cree_le, cloture_le, resultat_r, json).

    Renvoie le bilan : mesures, courbe (un point par signal terminé), conditions une par une et `atteint`.
    """
    seuil, remplaces = seuil_applique(reglage)
    capital = _nombre(capital)
    risque_max = _nombre(risque_max_usdt)
    # Tous les calculs et toutes les comparaisons au seuil se font en nombres EXACTS (fractions) : aucune perte
    # ne peut « disparaître » dans un arrondi. Les arrondis ne servent qu'à l'affichage (mesures, courbe).
    seuil_x = {cle: _exact(v) for cle, v in seuil.items()}
    capital_x = _exact(capital) if capital and capital > 0 else None
    risque_max_x = _exact(risque_max) if risque_max and risque_max > 0 else None
    borne = _exact(MONTANT_MAX_USDT)
    gagnants = resultats_illisibles = tailles_illisibles = calculs_impossibles = dates_illisibles = 0
    lus = []
    for s in signaux:
        r = _nombre(s.get("resultat_r"))
        if r is None:
            resultats_illisibles += 1
            r = -1.0
        r_x = _exact(r)
        risque = _risque_usdt(s)
        if risque is None:
            tailles_illisibles += 1
            gain = r_x * (risque_max_x or 0) if r < 0 else Fraction(0)
        else:
            gain = r_x * risque
        if r > 0:
            gagnants += 1
        fin = _date(s.get("cloture_le"))
        if fin is None:
            # Sans date de clôture lisible, l'ordre des signaux est inconnu : la perte maximale n'est pas garantie.
            dates_illisibles += 1
        lus.append((s, r, gain, fin))
    # Ordre chronologique d'après l'INSTANT lu, jamais d'après le texte : « T2:00:00Z » et « T02:00:00Z » sont la
    # même heure (revue de Codex du 13/11 : le tri du texte déplaçait une perte et cachait 6 % de perte maximale).
    # À instant égal, les pertes passent avant les gains : c'est l'ordre qui donne la plus grande perte maximale.
    # Les dates illisibles vont à la fin (la condition de perte est alors refusée de toute façon).
    lus.sort(key=lambda e: (e[3] is None, e[3].timestamp() if e[3] else 0, e[2]))
    tries = [e[0] for e in lus]
    cumul = sommet = creux = Fraction(0)
    courbe = []
    for s, r, gain, _fin in lus:
        if abs(gain) > borne or abs(cumul + gain) > borne:
            # Nombre démesuré (donnée abîmée) : ni gain ni perte ne sont garantis.
            calculs_impossibles += 1
            gain = Fraction(0)
        cumul += gain
        sommet = max(sommet, cumul)
        creux = max(creux, sommet - cumul)
        courbe.append({"le": s.get("cloture_le"), "r": round(r, 2), "gain_usdt": round(float(gain), 2),
                       "cumul_usdt": round(float(cumul), 2), "creux_usdt": round(float(sommet - cumul), 2)})
    n = len(tries)
    debuts = [_date(s.get("cree_le")) for s in tries]
    fins = [e[3] for e in lus]
    jours_x = Fraction(0)
    if n and all(debuts) and all(fins):
        try:
            # Durée exacte, comptée en microsecondes entières.
            jours_x = max(Fraction(0), Fraction((max(fins) - min(debuts)) // timedelta(microseconds=1),
                                                86400 * 10 ** 6))
        except (TypeError, OverflowError):  # dates avec et sans fuseau mélangées : durée inconnue = 0 jour
            jours_x = Fraction(0)
    taux_x = Fraction(100 * gagnants, n) if n else Fraction(0)
    # Sans capital connu, ou avec une perte au risque maximal inconnu, la perte en % ne peut pas être garantie.
    perte_connue = (capital_x is not None and not (tailles_illisibles and risque_max_x is None)
                    and not calculs_impossibles and not dates_illisibles)
    perte_pct = None
    if capital_x is not None:
        try:
            perte_pct = float(100 * creux / capital_x)
        except OverflowError:
            # Capital minuscule (donnée abîmée) : le pourcentage n'est plus affichable, il est inconnu et refusé.
            perte_connue = False
    mesures = {
        "signaux_termines": n,
        "jours": round(float(jours_x), 1),
        "gain_net_usdt": round(float(cumul), 2),
        "perte_max_usdt": round(float(creux), 2),
        "perte_max_pct_capital": None if perte_pct is None else round(perte_pct, 2),
        "taux_reussite_pct": round(float(taux_x), 1),
        "resultats_illisibles": resultats_illisibles,
        "tailles_illisibles": tailles_illisibles,
        "calculs_impossibles": calculs_impossibles,
        "dates_illisibles": dates_illisibles,
    }
    conditions = [
        {"nom": "signaux terminés", "valeur": n, "requis": f"au moins {seuil['signaux_termines_min']:g}",
         "atteint": n >= seuil_x["signaux_termines_min"]},
        {"nom": "jours d'entraînement", "valeur": mesures["jours"], "requis": f"au moins {seuil['jours_min']:g}",
         "atteint": jours_x >= seuil_x["jours_min"]},
        {"nom": "gain net après frais (USDT fictifs)", "valeur": mesures["gain_net_usdt"],
         "requis": f"plus de {seuil['gain_net_apres_frais_min_usdt']:g}",
         "atteint": n > 0 and not calculs_impossibles and cumul > seuil_x["gain_net_apres_frais_min_usdt"]},
        # Comparaison sans division : 100 x creux <= seuil (%) x capital, en nombres exacts.
        {"nom": "perte maximale (% du capital fictif)", "valeur": mesures["perte_max_pct_capital"],
         "requis": f"au plus {seuil['perte_max_pct_capital']:g}",
         "atteint": bool(perte_connue and 100 * creux <= seuil_x["perte_max_pct_capital"] * capital_x)},
        {"nom": "signaux gagnants (%)", "valeur": mesures["taux_reussite_pct"],
         "requis": f"au moins {seuil['taux_reussite_min_pct']:g}",
         "atteint": n > 0 and taux_x >= seuil_x["taux_reussite_min_pct"]},
    ]
    return {
        "argent": "fictif",
        "atteint": all(c["atteint"] for c in conditions),
        "conditions": conditions,
        "mesures": mesures,
        "seuil": seuil,
        "seuil_remplace_par_prudent": remplaces,
        "courbe": courbe,
        "rappel": RAPPEL,
    }


def bilan(points_max=None):
    """Le bilan de fiabilité d'après la mémoire (signaux fictifs terminés) et les réglages.

    points_max : ne garde que les derniers points de la courbe (pour l'affichage) ; les mesures portent sur tout.
    """
    signaux = registre.termines()
    capital = _nombre(CONFIG.get("capital_fictif_usdt"))
    risque_pct = _nombre(CONFIG.get("risque_par_signal_pct"))
    risque_max = capital * risque_pct / 100 if capital and risque_pct else None
    b = calculer([dict(s) for s in signaux], CONFIG.get("seuil_fiabilite_reel"), capital, risque_max)
    # Étape 9 : conditions EN PLUS (jamais à la place) : Sharpe probabiliste, et le même dégonflé par le nombre d'essais.
    try:
        from . import evaluation
        ev = evaluation.evaluation_complete()
    except Exception as e:
        ev = {"erreur": f"{type(e).__name__} {str(e)[:120]}"}
    b["evaluation"] = ev
    m = (ev or {}).get("bot") or {}
    for nom, cle in (("Sharpe probabiliste (PSR contre 0)", "psr_contre_0"),
                     ("PSR dégonflé par le nombre d'essais", "psr_degonfle")):
        v = m.get(cle)
        b["conditions"].append({"nom": nom, "valeur": None if v is None else round(100 * v, 1), "requis": "au moins 95 %",
                                "atteint": v is not None and v >= 0.95})
    b["atteint"] = all(c["atteint"] for c in b["conditions"])
    if points_max:
        b["courbe"] = b["courbe"][-int(points_max):]
    return b


def resume(b=None):
    """Quelques lignes en français simple pour la commande `etat`."""
    b = b or bilan()
    lignes = ["Fiabilité en argent fictif (seuil choisi par l'utilisateur) : "
              + ("TOUTES les conditions sont remplies." if b["atteint"] else "seuil PAS encore atteint.")]
    for c in b["conditions"]:
        valeur = "inconnue" if c["valeur"] is None else f"{c['valeur']:g}"
        lignes.append(f"  [{'x' if c['atteint'] else ' '}] {c['nom']} : {valeur} ({c['requis']})")
    if b["seuil_remplace_par_prudent"]:
        lignes.append("  ⚠ Réglage du seuil absent ou invalide, niveau « Prudent » appliqué pour : "
                      + ", ".join(b["seuil_remplace_par_prudent"]))
    ev = b.get("evaluation") or {}
    if ev.get("bot"):
        m = ev["bot"]
        lignes.append(f"  Bot : {ev['bot']['rendement_pct']:+g} % sur {ev['jours']} jours, Sharpe annuel {m['sharpe_an']}, "
                      f"perte max {m['perte_max_pct']} %, PSR {m['psr_contre_0']}, jours minimum (MinTRL) {m['min_trl_jours']}, "
                      f"essais {m['essais']}.")
        for nom, cle in (("Acheter et garder", "acheter_garder"), ("Règle EMA 20/50", "ema_20_50")):
            if ev.get(cle):
                lignes.append(f"  {nom} (même période, mêmes frais) : {ev[cle]['rendement_pct']:+g} %, Sharpe annuel {ev[cle]['sharpe_an']}.")
        comp = ev.get("comparaison_acheter_garder")
        if comp:
            lignes.append(f"  Contre acheter et garder : {comp['verdict'].upper()}" + (f" — {comp['explication']}" if comp["indicatif"] else ""))
    elif ev.get("note"):
        lignes.append("  " + ev["note"])
    lignes.append("  " + b["rappel"])
    return "\n".join(lignes)
