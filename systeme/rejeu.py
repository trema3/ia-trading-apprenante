"""Rejouer le passé : refaire le débat à des dates passées, puis regarder ce que le prix a VRAIMENT fait.

Pour chaque date (une heure pleine, assez ancienne pour connaître la suite) :
1. la photo du marché est reconstruite sans aucune donnée postérieure, et le débat ne voit que ce qui
   était connu à cette date ;
2. si le juge dit ACHAT, le signal est calculé (jamais écrit ni envoyé) puis rejoué sur les vrais prix ;
3. dans tous les cas, un « achat de référence » (achat immédiat, stop à 1,5 ATR, objectif à 2 fois le
   risque) dit si attendre était justifié.
Résultats : table « rejeux » de la mémoire et un rapport dans le dossier rapports.

    python -m systeme.rejeu --jours 3 --points 6 --mode economie
"""
import argparse
import time
from datetime import datetime, timedelta, timezone

from . import debat, evaluateur, evenements, marche, memoire, signaux
from . import registre_rejeux  # 19/12/2026 (revue n°4)
from .config import CONFIG, RAPPORTS, frais_effectifs_pct, iso, journal, maintenant

FINIS = ("GAGNANT", "PERDANT", "CLOTURE")
TEXTES = {
    "achat_gagnant": "achat gagnant", "achat_perdant": "achat perdant", "achat_non_execute": "achat jamais exécuté",
    "achat_refuse_par_le_code": "achat refusé par les garde-fous", "attente_justifiee": "attente justifiée",
    "occasion_manquee": "occasion manquée", "indetermine": "indéterminé", "erreur": "erreur",
}


def dates_a_rejouer(jours, points, maintenant_dt=None, horizon_h=None):
    """Heures pleines (UTC) réparties sur « jours » jours, la dernière étant assez ancienne pour connaître la suite."""
    jours, points = min(max(int(jours), 1), 14), min(max(int(points), 1), 24)
    horizon_h = CONFIG["horizon_max_heures"] if horizon_h is None else horizon_h
    fin = (maintenant_dt or maintenant()) - timedelta(hours=horizon_h)
    fin = fin.replace(minute=0, second=0, microsecond=0)
    if points == 1:
        return [fin]
    pas = timedelta(days=jours) / (points - 1)
    dates = {(fin - pas * i).replace(minute=0, second=0, microsecond=0) for i in range(points)}
    return sorted(dates)


def juger(decision, plan, resultat, reference_r):
    """Un mot simple sur le verdict, au vu de la suite."""
    if decision == "ACHAT":
        if plan is None:
            return "achat_refuse_par_le_code"
        if resultat["statut"] == "EXPIRE":
            return "achat_non_execute"
        if resultat["statut"] in FINIS:
            return "achat_gagnant" if (resultat["r"] or 0) > 0 else "achat_perdant"
        return "indetermine"
    if reference_r is None:
        return "indetermine"
    return "occasion_manquee" if reference_r > 0 else "attente_justifiee"


def dates_occasions(symbole, jours=240, hausses=4, baisses=2, seuil_pct=6.0, horizon_h=48, maintenant_dt=None, h1=None):
    """18/12/2026 : choisit dans le passé de VRAIES occasions (le prix a monté d'au moins « seuil_pct » % dans les
    « horizon_h » heures suivantes) et de vrais pièges (il a baissé d'autant), espacés d'au moins 5 jours.
    But : vérifier que le bot sait acheter quand il le faut, et qu'il s'abstient quand il faut.
    → [(date UTC, "hausse" | "baisse", variation %)]"""
    fin = (maintenant_dt or maintenant()) - timedelta(hours=horizon_h + 1)
    debut = fin - timedelta(days=min(max(int(jours), 7), 1000))
    if h1 is None:
        h1 = marche.bougies_depuis(symbole, debut.timestamp() * 1000, "1h", fin_ms=(fin + timedelta(hours=horizon_h)).timestamp() * 1000)
    candidats = []
    for i, b in enumerate(h1):
        suite = h1[i + 1:i + 1 + horizon_h]
        if len(suite) < horizon_h or b["t"] / 1000 > fin.timestamp():
            continue
        hausse = 100 * (max(x["h"] for x in suite) / b["c"] - 1)
        baisse = 100 * (min(x["l"] for x in suite) / b["c"] - 1)
        final = 100 * (suite[-1]["c"] / b["c"] - 1)
        if hausse >= seuil_pct and final > seuil_pct / 2 and baisse > -seuil_pct / 3:
            candidats.append((hausse, b["fin"] + 1, "hausse"))
        elif baisse <= -seuil_pct and final < -seuil_pct / 2:
            candidats.append((-baisse, b["fin"] + 1, "baisse"))
    choisis, garde = [], {"hausse": hausses, "baisse": baisses}
    for force, t, genre in sorted(candidats, reverse=True):  # les plus nettes d'abord, au moins 5 jours d'écart
        if garde[genre] > 0 and all(abs(t - c[1]) > 5 * 86_400_000 for c in choisis):
            choisis.append((genre, t, round(force if genre == "hausse" else -force, 1)))
            garde[genre] -= 1
    return sorted((datetime.fromtimestamp(t / 1000, timezone.utc), g, v) for g, t, v in choisis)


def rejouer_occasions(symboles=None, jours=240, hausses=4, baisses=2, mode=None):
    """Rejoue le débat sur de vraies hausses et de vrais pièges du passé. Argent fictif, rien n'est envoyé."""
    mode = mode if mode in CONFIG["modes"] else CONFIG["rejeu"]["mode"]
    symboles = symboles or CONFIG.get("symboles") or [CONFIG["symbole"]]
    lot = "occasions-" + datetime.now().strftime("%Y-%m-%d-%H%M")
    debut, resultats = time.time(), []
    for s in symboles:
        dates = dates_occasions(s, jours, hausses, baisses)
        journal.info(f"⏪ occasions {s} : {len(dates)} date(s) ({sum(g == 'hausse' for _, g, _ in dates)} hausses)")
        for date, genre, variation in dates:
            try:
                p = _rejouer_un(date, mode, lot, s)
            except Exception as e:
                p = {"date_rejouee": iso(date), "erreur": f"{type(e).__name__} : {str(e)[:160]}", "jugement": "erreur"}
            p.update(symbole=s, genre=genre, mouvement_pct=variation)
            resultats.append(p)
            journal.info(f"   ⏪ {s} {iso(date)[:16]} ({genre} {variation:+} %) : "
                         f"{(p.get('verdict') or {}).get('decision', 'erreur')} → {TEXTES.get(p['jugement'], p['jugement'])}")
    bons = [p for p in resultats if "erreur" not in p]
    vus = lambda g, d: sum(1 for p in bons if p["genre"] == g and p["verdict"]["decision"] == d)
    resume = {"hausses": sum(p["genre"] == "hausse" for p in bons), "achats_sur_hausse": vus("hausse", "ACHAT"),
              "baisses": sum(p["genre"] == "baisse" for p in bons), "achats_sur_baisse": vus("baisse", "ACHAT"),
              "erreurs": len(resultats) - len(bons), "resultat_total_r": round(sum(p["resultat_r"] or 0 for p in bons), 2)}
    lignes = [f"# Occasions du passé — {lot}", "", f"Mode {mode}, {len(resultats)} dates, {(time.time() - debut) / 60:.0f} min. "
              "Argent fictif, aucun ordre envoyé.", "",
              f"- Vraies hausses : {resume['hausses']}, achetées : **{resume['achats_sur_hausse']}**",
              f"- Vraies baisses (pièges) : {resume['baisses']}, achetées par erreur : **{resume['achats_sur_baisse']}**",
              f"- Résultat des achats : {resume['resultat_total_r']:+} R", "",
              "| Crypto | Date (UTC) | Ce qui a suivi | Verdict | Confiance | Résultat | Jugement |", "|---|---|---|---|---|---|---|"]
    for p in resultats:
        v = p.get("verdict") or {}
        lignes.append(f"| {p['symbole']} | {p['date_rejouee'][:16].replace('T', ' ')} | {p['genre']} {p['mouvement_pct']:+} % | "
                      f"{v.get('decision', 'erreur')} | {v.get('confiance', '—')} | {p.get('resultat') or '—'} "
                      f"{'' if p.get('resultat_r') is None else f'{p.get("resultat_r") or 0:+.2f} R'} | "
                      f"{TEXTES.get(p['jugement'], p['jugement'])} |")
    lignes += ["", "## Raisons du juge", ""]
    for p in bons:
        lignes.append(f"- **{p['symbole']} {p['date_rejouee'][:10]} ({p['genre']})** : " + " ; ".join(p["verdict"].get("raisons") or [])[:400])
    chemin = RAPPORTS / f"{lot}.md"
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    journal.info(f"⏪ occasions terminées : {resume} — rapport : rapports\\{chemin.name}")
    return {"lot": lot, "points": resultats, "resume": resume, "rapport": str(chemin)}


def _rejouer_un(date, mode, lot, symbole=None):
    s = symbole or CONFIG["symbole"]
    photo = marche.instantane(s, a_la_date=date)
    debut = time.time()
    _, verdict, _ = debat.debattre(photo, None, mode, a_la_date=date, enregistrer=False)
    duree = round(time.time() - debut, 1)

    ts, horizon, validite, frais = date.timestamp(), CONFIG["horizon_max_heures"], CONFIG["validite_entree_heures"], frais_effectifs_pct()
    from .types_mesures import SORTIE
    minutes = marche.bougies_depuis(s, ts * 1000, fin_ms=(ts + max(horizon, 24, SORTIE["duree_h"] + 1) * 3600 + 120) * 1000)
    maintenant_ts = maintenant().timestamp()
    prix, atr = float(photo["prix"]), float(photo["atr14_1h"] or 0)

    reference_r = None
    if atr > 0:  # revue n°8 : la MÊME référence que le module Résultat (Sortie mesurée), plus 1,5 / 3 ATR que les frais
        from . import resultat as module_resultat  # condamnaient : « attente justifiée » était biaisé en faveur d'ATTENDRE
        ref = module_resultat.resultat_reference(prix, atr, ts, minutes, maintenant_ts)
        reference_r = ref["r"] if ref else None
    apres_24h = next((b["c"] for b in minutes if b["t"] / 1000 >= ts + 86400), None)
    variation = round(100 * (apres_24h / prix - 1), 2) if apres_24h else None

    plan, resultat, signal = None, {"statut": None, "r": None}, None
    if verdict["decision"] == "ACHAT":
        plan, raison = signaux.calculer(verdict, photo, marche.regles(s), None)
        if plan:  # calculé seulement : rien n'est écrit dans le dossier signaux ni dans la table signaux
            signal = {k: str(plan[k]) for k in ("entree", "stop", "objectif", "quantite")}
            signal.update(ratio=round(float(plan["ratio"]), 2), corrections=plan["corrections"])
            resultat = evaluateur.simuler(float(plan["entree"]), float(plan["stop"]), float(plan["objectif"]), ts, minutes,
                                          validite, horizon, frais, fin_ts=maintenant_ts)
        else:
            signal = {"refuse": raison}
    jugement = juger(verdict["decision"], plan, resultat, reference_r)
    point = {"lot": lot, "date_rejouee": iso(date), "prix": prix, "mode": mode, "verdict": verdict,
             "modeles": verdict.get("_modeles"), "duree_s": duree, "signal": signal, "resultat": resultat["statut"],
             "resultat_r": resultat["r"], "reference_r": reference_r, "variation_24h_pct": variation, "jugement": jugement}
    registre_rejeux.ajouter(**point)
    return point


def _resume(points):
    bons = [p for p in points if "erreur" not in p]
    compte = {}
    for p in points:
        compte[p["jugement"]] = compte.get(p["jugement"], 0) + 1
    return {"points": len(points), "reussis": len(bons), "achats": sum(1 for p in bons if p["verdict"]["decision"] == "ACHAT"),
            "resultat_total_r": round(sum(p["resultat_r"] or 0 for p in bons), 2),
            "reference_total_r": round(sum(p["reference_r"] or 0 for p in bons), 2), "jugements": compte}


def _rapport(lot, points, resume, jours, mode, duree):
    def n(x, suffixe=""):
        return "—" if x is None else f"{x:+.2f}{suffixe}"

    lignes = [f"# Rejeu du passé — {lot}", "",
              f"{resume['points']} dates rejouées sur {jours} jour(s), en mode {mode}, en {duree / 60:.0f} min. Argent fictif, aucun ordre envoyé.", "",
              "> **À lire avec prudence :** c'est un petit échantillon, pas une preuve. Un bon résultat ici ne garantit rien pour la suite.", "",
              "## En bref", ""]
    for cle, nb in sorted(resume["jugements"].items(), key=lambda x: -x[1]):
        lignes.append(f"- {TEXTES.get(cle, cle)} : {nb}")
    lignes += [f"- Résultat des achats du système : {n(resume['resultat_total_r'], ' R')}",
               f"- Résultat de l'achat de référence (acheter à chaque fois) : {n(resume['reference_total_r'], ' R')}", "",
               "## Détail", "", "| Date (UTC) | Prix | Verdict | Confiance | Résultat | Achat de référence | Prix 24 h après | Jugement |",
               "|---|---|---|---|---|---|---|---|"]
    for p in points:
        if "erreur" in p:
            lignes.append(f"| {p['date_rejouee'][:16].replace('T', ' ')} | — | erreur | — | — | — | — | {p['erreur'][:80]} |")
            continue
        v = p["verdict"]
        resultat = f"{p['resultat'] or '—'} {n(p['resultat_r'], ' R') if p['resultat_r'] is not None else ''}".strip()
        lignes.append(f"| {p['date_rejouee'][:16].replace('T', ' ')} | {p['prix']:.0f} | {v['decision']} | {v['confiance']} | {resultat} | "
                      f"{n(p['reference_r'], ' R')} | {n(p['variation_24h_pct'], ' %')} | {TEXTES.get(p['jugement'], p['jugement'])} |")
    lignes += ["", "## Comment lire ce tableau", "",
               "- **Achat de référence :** ce qu'aurait donné un achat immédiat à cette date (stop à 1,5 ATR, objectif à 2 fois le risque). "
               "S'il perd, attendre était justifié ; s'il gagne, c'était une occasion manquée.",
               "- **R :** une unité de risque. +1,9 R = le gain vaut 1,9 fois ce qui était risqué ; -1 R = le stop a été touché.", "",
               "## Modèles utilisés", ""]
    for p in points:
        if "erreur" not in p:
            lignes.append(f"- {p['date_rejouee'][:16].replace('T', ' ')} : {' / '.join(str(m) for m in p['modeles'] or [])} ({p['duree_s']:.0f} s)")
    chemin = RAPPORTS / f"{lot}.md"
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def rejouer(jours=3, points=6, mode="economie"):
    """Rejoue des débats passés. Renvoie {lot, points, resume, rapport}."""
    mode = mode if mode in CONFIG["modes"] else "economie"
    dates = dates_a_rejouer(jours, points)
    lot = "rejeu-" + datetime.now().strftime("%Y-%m-%d-%H%M")
    debut = time.time()
    journal.info(f"⏪ rejeu du passé : {len(dates)} date(s) sur {jours} jour(s), mode {mode}")
    evenements.emettre("rejeu", phase="debut", lot=lot, total=len(dates))
    resultats = []
    for i, date in enumerate(dates, 1):
        try:
            p = _rejouer_un(date, mode, lot)
            journal.info(f"   ⏪ {i}/{len(dates)} {iso(date)[:16]} : {p['verdict']['decision']} → {TEXTES.get(p['jugement'], p['jugement'])}")
        except Exception as e:  # une date qui échoue (modèles indisponibles, réseau) n'arrête pas les autres
            p = {"date_rejouee": iso(date), "erreur": f"{type(e).__name__} : {str(e)[:160]}", "jugement": "erreur"}
            journal.warning(f"   ⏪ {i}/{len(dates)} {iso(date)[:16]} : impossible ({p['erreur']})")
        resultats.append(p)
        evenements.emettre("rejeu", phase="point", lot=lot, i=i, total=len(dates), date=p["date_rejouee"],
                           decision=(p.get("verdict") or {}).get("decision"), jugement=p["jugement"])
    resume = _resume(resultats)
    rapport = _rapport(lot, resultats, resume, jours, mode, time.time() - debut)
    evenements.emettre("rejeu", phase="fin", lot=lot, resume=resume, rapport=rapport.name)
    journal.info(f"⏪ rejeu terminé : {resume['jugements']} — rapport : rapports\\{rapport.name}")
    return {"lot": lot, "points": resultats, "resume": resume, "rapport": str(rapport)}


def main():
    p = argparse.ArgumentParser(description="Rejoue des débats à des dates passées (argent fictif, aucun ordre)")
    p.add_argument("--jours", type=int, default=CONFIG["rejeu"]["jours"])
    p.add_argument("--points", type=int, default=CONFIG["rejeu"]["points"])
    p.add_argument("--mode", default=CONFIG["rejeu"]["mode"], choices=["economie", "equilibre", "qualite"])
    a = p.parse_args()
    r = rejouer(a.jours, a.points, a.mode)
    print(f"\nRésumé : {r['resume']}\nRapport : {r['rapport']}")


if __name__ == "__main__":
    main()
