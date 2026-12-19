"""Santé des IA (revue d'architecture n°3, 19/12/2026) : UNE définition de « ce modèle / ce fournisseur va bien »,
lue par le Choix du modèle (llm.classer), le tableau de la ville et l'état du bot.

Photo = les appels des dernières heures (table « appels »). Pendant les tests, la photo est vide (l'ordre écrit dans le
test est gardé), sauf avec forcer=True.
"""
import os

SEUILS = {"heures": 3, "minimum": 4, "seuil": 0.3, "minimum_role": 3, "seuil_role": 0.5,
          # 19/12/2026 : un fournisseur à 0 réussite sur 3 appels est en panne (avant : il fallait 8 appels, NVIDIA
          # à 0/6 et Z.ai à 0/3 restaient en tête et coûtaient jusqu'à 150 s par essai).
          "minimum_fournisseur": 3, "seuil_fournisseur": 0.1,
          "rapide_s": 30, "heures_vitesse": 24, "mesures_vitesse": 3, "fiable": 0.5,
          "fiable_modele": 0.6}


def fournisseur(modele):
    return str(modele).split("/")[0]


def photo(heures=None, forcer=False):
    """→ {"modeles": {m: (n, ok)}, "roles": {(m, rôle): (n, ok)}, "durees": {(m, rôle): durée médiane s}}."""
    vide = {"modeles": {}, "roles": {}, "durees": {}}
    if os.environ.get("ORCHESTRATEUR_BAC_A_SABLE") and not forcer:
        return vide
    try:
        from . import registre_appels  # revue n°5 : la table « appels » est lue par son registre
        modeles, roles, d = {}, {}, {}
        for r in registre_appels.par_modele_et_role(heures or SEUILS["heures"]):
            n, ok = r["n"], r["ok"] or 0
            roles[(r["modele"], r["role"])] = (n, ok)
            a, b = modeles.get(r["modele"], (0, 0))
            modeles[r["modele"]] = (a + n, b + ok)
        for r in registre_appels.durees_reussies(SEUILS["heures_vitesse"]):
            d.setdefault((r["modele"], r["role"]), []).append(float(r["duree"] or 0))
        durees = {k: sorted(v)[len(v) // 2] for k, v in d.items() if len(v) >= SEUILS["mesures_vitesse"]}
        return {"modeles": modeles, "roles": roles, "durees": durees}
    except Exception:
        return vide


def par_fournisseur(p):
    f = {}
    for m, (n, ok) in p["modeles"].items():
        a, b = f.get(fournisseur(m), (0, 0))
        f[fournisseur(m)] = (a + n, b + ok)
    return f


def fournisseurs_en_panne(p):
    s = SEUILS
    return {f for f, (n, ok) in par_fournisseur(p).items()
            if (n >= s["minimum_fournisseur"] and ok == 0) or (n >= 2 * s["minimum"] and ok / n < s["seuil_fournisseur"])}


def malades(p, liste, role=None):
    """Modèles à n'essayer qu'en dernier : presque toujours en échec (seul, pour ce rôle, ou tout son fournisseur)."""
    s = SEUILS
    m = {x for x, (n, ok) in p["modeles"].items() if n >= s["minimum"] and ok / n < s["seuil"]}
    if role:
        m |= {x for (x, r), (n, ok) in p["roles"].items() if r == str(role) and n >= s["minimum_role"] and ok / n < s["seuil_role"]}
    panne = fournisseurs_en_panne(p)
    return m | {x for x in liste if fournisseur(x) in panne}


def fiable(p, modele):
    """19/12/2026 : vrai si ce modèle a fait ses preuves ces dernières heures (au moins « minimum » appels, au moins
    « fiable_modele » de réussite). Un modèle jamais essayé, en panne ou trop souvent en échec n'est pas fiable :
    le juge passe d'abord par les fiables, et les autres n'ont droit qu'à un essai court (llm.discuter)."""
    n, ok = p["modeles"].get(modele, (0, 0))
    return n >= SEUILS["minimum"] and ok / n >= SEUILS["fiable_modele"]


ROLES_DEBAT = ("haussier", "baissier", "juge")
def lent(p, modele, role):
    """Vrai si ce modèle répond lentement POUR CE RÔLE (médiane mesurée au-dessus de « rapide_s »)."""
    d = p["durees"].get((modele, str(role)))
    return d is not None and d > SEUILS["rapide_s"]


def bilan(listes=(), pauses=None, p=None):
    """Pour le tableau et l'état du bot : chaque fournisseur des listes, son état, et l'alerte « un seul fournisseur fiable »."""
    p = p if p is not None else photo()
    pauses = pauses or {}
    dans = list(dict.fromkeys(listes))
    stats, panne = par_fournisseur(p), fournisseurs_en_panne(p)
    noms = list(dict.fromkeys([fournisseur(m) for m in dans] + list(stats)))
    four = []
    for f in noms:
        n, ok = stats.get(f, (0, 0))
        mods = [m for m in dans if fournisseur(m) == f]
        etat = ("en panne" if f in panne else "pas essayé" if n == 0 else
                "fiable" if n >= SEUILS["minimum_fournisseur"] and ok / n >= SEUILS["fiable"] else "fragile")
        four.append({"fournisseur": f, "appels": n, "reussis": ok, "etat": etat, "modeles": len(mods),
                     "en_pause": sum(1 for m in mods if m in pauses), "dans_les_listes": bool(mods)})
    four.sort(key=lambda x: (not x["dans_les_listes"], -x["reussis"]))
    fiables = [x["fournisseur"] for x in four if x["etat"] == "fiable" and x["fournisseur"] != "local" and x["dans_les_listes"]]
    alerte = None
    if len(fiables) == 0 and any(x["appels"] for x in four):
        alerte = "aucun fournisseur d'IA fiable pour les débats ces dernières heures"
    elif len(fiables) == 1:
        alerte = f"un seul fournisseur d'IA fiable pour les débats ({fiables[0]}) : si son quota tombe, les débats s'arrêtent"
    actifs = sum(1 for m in dans if p["modeles"].get(m, (0, 0))[1] > 0)
    return {"heures": SEUILS["heures"], "fournisseurs": four, "fiables": fiables, "alerte": alerte,
            "modeles_qui_repondent": actifs, "modeles_dans_les_listes": len(dans)}


_signalee = {"texte": None, "t": 0.0}


def a_signaler(alerte, maintenant, rappel_s=3600):
    """Vrai quand l'alerte est nouvelle ou n'a pas été répétée depuis une heure (pas un message à chaque évaluation)."""
    if not alerte:
        _signalee["texte"] = None
        return False
    if alerte != _signalee["texte"] or maintenant - _signalee["t"] >= rappel_s:
        _signalee.update(texte=alerte, t=maintenant)
        return True
    return False


def alerte_du_moment():
    """L'alerte de la Santé des IA, calculée EXACTEMENT comme sur le tableau (listes de la config + pauses en cours)."""
    from . import llm
    from .config import CONFIG
    return bilan([m for n in CONFIG["niveaux"].values() for m in n], llm.pauses())["alerte"]
