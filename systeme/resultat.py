"""Résultat d'un Verdict (revue d'architecture n°8 et recherche « bot plus auto-apprenant », 19/12/2026).

Avant, le bot n'apprenait que des achats réellement fermés : quelques-uns par mois, alors que le juge rend une
centaine de Verdicts, presque tous ATTENDRE, qui n'étaient jamais jugés. Ici, CHAQUE Verdict est noté une fois sa
durée passée, par la méthode des trois barrières (López de Prado) : un achat fait au prix du débat, avec la Sortie
mesurée (stop 3 ATR, objectif 8 ATR, revente à 72 h, frais compris), touche-t-il d'abord l'objectif, le stop ou la
durée ? Le calcul est celui des signaux (evaluateur.simuler), sur les vraies bougies 1 min.

- ACHAT juste si ce R est positif ; ATTENDRE / SORTIR justes s'il ne l'est pas (perte évitée), sinon c'est une
  « occasion manquée ».
- Un résultat n'est connu qu'à `connu_le` (fin de la durée) : jamais utilisé pour une décision antérieure.
- Les Souvenirs rappelés par un débat ATTENDRE sont enfin jugés (avant, ils restaient « non jugés » pour toujours).
- calibration() : justesse et score de Brier par modèle juge et par tranche de confiance (mesure seulement :
  rien n'est décidé ici, aucun garde-fou n'est touché).
"""
import json
import time

from . import memoire
from .config import depuis_iso, iso_depuis_s, journal

SCHEMA = """
create table if not exists verdicts_notes (
    debat_id integer primary key, symbole text, cree_le text, decision text, confiance real, modele_juge text,
    prix real, r real, barriere text, juste integer, connu_le text
);
"""
_pret = False


def _table():
    global _pret
    if not _pret:
        memoire.executer(SCHEMA.strip().rstrip(";"))
        _pret = True


def r_net(sortie, entree, risque, frais_pct):
    """LA règle de frais (revue n°8) : R d'un achat à `entree` revendu à `sortie`, frais et glissement payés à
    l'achat et à la vente. Marche aussi sur des tableaux numpy."""
    f = frais_pct / 100
    return (sortie * (1 - f) - entree * (1 + f)) / risque


def r_sur_bougies_1h(hauts, bas, clotures, i, atr, frais_pct):
    """Sortie mesurée sur bougies 1 h (études sur 4 ans : modèle appris, taux de base) : achat à la clôture de la
    bougie i, stop / objectif / revente à la durée, le stop compté d'abord si les deux sont dans la même bougie.
    → R net, ou None si la durée dépasse les données."""
    from .types_mesures import SORTIE
    duree = int(SORTIE["duree_h"])
    if i + duree >= len(clotures) or not atr:
        return None
    e = clotures[i]
    risque = SORTIE["stop_atr"] * atr
    stop, obj, sortie = e - risque, e + SORTIE["objectif_atr"] * atr, clotures[i + duree]
    for k in range(i + 1, i + duree + 1):
        if bas[k] <= stop:
            sortie = stop
            break
        if hauts[k] >= obj:
            sortie = obj
            break
    return r_net(sortie, e, risque, frais_pct)


def est_juste(decision, r):
    """ACHAT juste si l'achat de référence gagne ; ATTENDRE et SORTIR justes s'il ne gagne pas."""
    return (r > 0) if decision == "ACHAT" else (r <= 0)


def resultat_reference(prix, atr, debut_s, bougies_1m, maintenant_s):
    """Achat immédiat au prix du débat, Sortie mesurée. → {r, barriere, connu_s} ou None (bougies incomplètes)."""
    from . import evaluateur, types_mesures
    from .config import frais_effectifs_pct
    s = types_mesures.SORTIE
    res = evaluateur.simuler(prix, prix - s["stop_atr"] * atr, prix + s["objectif_atr"] * atr, debut_s, bougies_1m,
                             1, s["duree_h"], frais_effectifs_pct(), rempli_ts=debut_s, fin_ts=maintenant_s,
                             horizon_depuis_remplissage=True)
    if res["statut"] not in ("GAGNANT", "PERDANT", "CLOTURE") or res.get("r") is None:
        return None
    barriere = {"GAGNANT": "objectif", "PERDANT": "stop"}.get(res["statut"], "duree")
    return {"r": res["r"], "barriere": barriere, "connu_s": res["cloture_ts"]}


def _a_noter(maintenant_s, limite):
    _table()
    from .types_mesures import SORTIE
    seuil = iso_depuis_s(maintenant_s - (SORTIE["duree_h"] + 1) * 3600)
    return memoire.lignes("select id, cree_le, symbole, contexte, verdict, modeles from debats where cree_le <= ? "
                          "and id not in (select debat_id from verdicts_notes) order by id limit ?", (seuil, limite))


def noter_en_attente(maintenant_s=None, limite=15, bougies_fn=None):
    """Tâche périodique : note les Verdicts dont la durée est passée. → nombre de Verdicts notés."""
    maintenant_s = maintenant_s or time.time()
    if bougies_fn is None:
        from .marche import bougies_depuis as bougies_fn
    from .types_mesures import SORTIE
    notes = 0
    for d in _a_noter(maintenant_s, limite):
        try:
            contexte, verdict = json.loads(d["contexte"] or "{}"), json.loads(d["verdict"] or "{}")
            marche = contexte.get("marche") or {}
            prix, atr = float(marche.get("prix") or 0), float(marche.get("atr14_1h") or 0)
            symbole = d["symbole"] or marche.get("symbole")
            decision = str(verdict.get("decision") or "").upper()
            debut = depuis_iso(d["cree_le"]).timestamp()
            res = None
            if prix > 0 and atr > 0 and symbole and decision:
                bougies = bougies_fn(symbole, debut * 1000, "1m", fin_ms=(debut + (SORTIE["duree_h"] + 1) * 3600) * 1000)
                res = resultat_reference(prix, atr, debut, bougies, maintenant_s)
            if res is None:  # données inutilisables : noté « sans résultat » pour ne pas le refaire sans fin
                memoire.executer("insert into verdicts_notes(debat_id, symbole, cree_le, decision, barriere) values(?,?,?,?,?)",
                                 (d["id"], symbole, d["cree_le"], decision, "illisible"))
                continue
            modeles = json.loads(d["modeles"] or "[]")
            juste = est_juste(decision, res["r"])
            memoire.executer("insert into verdicts_notes values(?,?,?,?,?,?,?,?,?,?,?)",
                             (d["id"], symbole, d["cree_le"], decision, _nombre(verdict.get("confiance")),
                              modeles[-1] if modeles else None, prix, res["r"], res["barriere"], int(juste),
                              iso_depuis_s(res["connu_s"])))
            if decision != "ACHAT":  # les ACHAT sont jugés par leur vrai signal (evaluateur)
                from . import souvenirs
                souvenirs.juger_debat(d["id"], juste, suivi="baissier")
                if res["barriere"] == "objectif":
                    _lecon_occasion_manquee(d, symbole, verdict, marche, res)
            notes += 1
        except Exception as e:  # un débat illisible ne bloque jamais les autres
            journal.warning(f"   résultat du débat {d['id']} non noté : {type(e).__name__} {str(e)[:120]}")
    if notes:
        journal.info(f"🎯 {notes} Verdict(s) noté(s) par leur résultat réel (trois barrières, 72 h)")
        verifier_jalons()
    return notes


# ---------- rappels « important » : quand un outil prêt peut enfin servir ----------

def _fichier_jalons():
    from .config import DONNEES
    return DONNEES / "jalons-apprentissage.json"


def verifier_jalons(fichier=None):
    """Recherche du 19/12/2026 : prévient UNE fois (journal en avertissement, alerte de la ville, fichier
    « A FAIRE - IMPORTANT.md » à la racine du bot) quand assez de Verdicts sont notés pour qu'un outil s'allume.
    → liste des jalons atteints cette fois-ci."""
    from . import evenements
    fichier = fichier or _fichier_jalons()
    try:
        deja = set(json.loads(fichier.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        deja = set()
    r, lignes, nouveaux = _reglage(), _notes_utiles(), []
    par = {}
    for x in lignes:
        par[_modele_court(x["modele_juge"])] = par.get(_modele_court(x["modele_juge"]), 0) + 1
    for m, n in par.items():
        if n >= r["minimum_par_modele"] and f"calibration:{m}" not in deja:
            nouveaux.append((f"calibration:{m}", f"{n} Verdicts notés pour le juge {m} : sa chance calibrée et sa justesse "
                             "comptent désormais (signaux.calculer, Choix du modèle). À regarder au tableau : verdicts_notes."))
    if len(lignes) >= 300 and "meta_etiquetage" not in deja:
        from . import apprentissage
        e = apprentissage.etat()
        nouveaux.append(("meta_etiquetage", f"{len(lignes)} Verdicts notés : le filtre de méta-étiquetage a fait son test « marche en "
                         f"avant » → {'ALLUMÉ' if e.get('allume') else 'reste éteint : ' + str(e.get('raison'))}. À vérifier."))
    for cle, texte in nouveaux:
        journal.warning(f"🔔 IMPORTANT : {texte}")
        evenements.emettre("alerte", texte=f"IMPORTANT : {texte}")
        try:
            from .config import _BASE_DONNEES  # racine du bot (dossier à part pendant les tests)
            with open(_BASE_DONNEES / "A FAIRE - IMPORTANT.md", "a", encoding="utf-8") as f:
                f.write(f"- [ ] {time.strftime('%d/%m/%Y %H:%M')} : {texte}\n")
        except Exception:
            pass
        deja.add(cle)
    if nouveaux:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text(json.dumps(sorted(deja), ensure_ascii=False), encoding="utf-8")
    return [c for c, _ in nouveaux]


def _lecon_occasion_manquee(d, symbole, verdict, marche, res):
    """Recherche du 19/12/2026 (réflexion contrefactuelle, MOIRA / Reflexion) : un ATTENDRE suivi d'un achat qui
    aurait touché l'objectif devient une leçon. Texte fait par le code (aucune IA, aucun quota), figé ensuite ;
    son importance viendra des résultats, comme tout souvenir."""
    from . import souvenirs
    raisons = verdict.get("raisons") or []
    raisons = " ; ".join(str(x) for x in raisons[:3]) if isinstance(raisons, list) else str(raisons)
    texte = (f"Occasion manquée sur {symbole} le {d['cree_le'][:16]} : le juge a dit {verdict.get('decision')} "
             f"(confiance {verdict.get('confiance')}) pour ces raisons : {raisons[:400]}. Pourtant un achat au prix du débat "
             f"({marche.get('prix')}) aurait touché l'objectif à 8 ATR en moins de 72 h ({res['r']:+.2f} R net). "
             "Leçon : ces raisons seules ne suffisaient pas à s'abstenir dans cette situation.")
    regime = ((marche.get("regime") or {}).get("etat")) or ""
    try:
        souvenirs.ajouter_souvenir("lecon", f"occasion-manquee-{d['id']}", texte, publie_le=iso_depuis_s(res["connu_s"]),
                                   source="resultat des verdicts", regime=regime)
    except Exception as e:
        journal.warning(f"   leçon d'occasion manquée non rangée : {type(e).__name__} {str(e)[:100]}")


def _nombre(x):
    from . import valeurs
    try:
        return float(valeurs.confiance(x))
    except Exception:
        return None


# ---------- outils qui s'allument seuls quand il y a assez de Verdicts notés (recherche du 19/12/2026) ----------

def p_gain_implicite(decision, confiance):
    """Chance de gain qu'annonce un Verdict : la confiance pour un ACHAT, son complément pour ATTENDRE / SORTIR
    (« sûr à 80 % qu'il faut attendre » = 20 % de chance qu'un achat gagne). Tous les Verdicts servent ainsi à
    calibrer, pas seulement les rares ACHAT."""
    if confiance is None:
        return None
    return confiance if decision == "ACHAT" else 1 - confiance


def _modele_court(m):
    return str(m or "?").split(" → ")[0]


def _notes_utiles(avant=None):
    _table()
    sql = "select * from verdicts_notes where r is not null and confiance is not null" + (" and connu_le <= ?" if avant else "")
    return memoire.lignes(sql + " order by connu_le", (avant,) if avant else ())


def _reglage():
    from .config import CONFIG
    return {"actif": True, "minimum_par_modele": 30, "lissage": 10, "ecart_brier": 0.03, **(CONFIG.get("calibration") or {})}


def chance_calibree(modele, confiance, avant=None):
    """Chance de gain OBSERVÉE pour un ACHAT de ce modèle juge à cette confiance : part des Verdicts notés de ce modèle,
    à ±0,1 de chance annoncée, où un achat aurait gagné, tirée vers la moyenne générale (lissage). None tant que ce
    modèle a moins de « calibration.minimum_par_modele » Verdicts notés : l'outil est prêt et s'allume seul.
    Sert seulement à BAISSER la chance utilisée (min avec la confiance) : jamais à assouplir un garde-fou."""
    r = _reglage()
    if not r["actif"] or confiance is None:
        return None
    lignes = _notes_utiles(avant)
    siens = [x for x in lignes if _modele_court(x["modele_juge"]) == _modele_court(modele)]
    if len(siens) < r["minimum_par_modele"]:
        return None
    base = sum(x["r"] > 0 for x in lignes) / len(lignes)
    proches = [x for x in siens if abs(p_gain_implicite(x["decision"], x["confiance"]) - confiance) <= 0.1]
    return round((sum(x["r"] > 0 for x in proches) + r["lissage"] * base) / (len(proches) + r["lissage"]), 3)


_juges = {"t": 0.0, "mauvais": set()}


def juges_peu_justes(maintenant_s=None):
    """Modèles juges dont le score de Brier (chance annoncée contre gain réel) est nettement pire que celui de
    l'ensemble, sur au moins « minimum_par_modele » Verdicts notés. Le Choix du modèle les met après les autres juges
    fiables. Vide tant qu'aucun modèle n'a assez de Verdicts notés. Gardé 10 min."""
    maintenant_s = maintenant_s or time.time()
    if maintenant_s - _juges["t"] < 600:
        return _juges["mauvais"]
    r, mauvais = _reglage(), set()
    try:
        lignes = _notes_utiles() if r["actif"] else []
        def brier(ls):
            return sum((p_gain_implicite(x["decision"], x["confiance"]) - (x["r"] > 0)) ** 2 for x in ls) / len(ls)
        if lignes:
            general, par = brier(lignes), {}
            for x in lignes:
                par.setdefault(_modele_court(x["modele_juge"]), []).append(x)
            mauvais = {m for m, ls in par.items() if len(ls) >= r["minimum_par_modele"] and brier(ls) > general + r["ecart_brier"]}
    except Exception as e:
        journal.warning(f"   justesse des juges illisible : {type(e).__name__} {str(e)[:100]}")
    _juges.update(t=maintenant_s, mauvais=mauvais)
    return mauvais


def calibration(avant=None):
    """Justesse des Verdicts notés, par modèle juge et par tranche de confiance, avec le score de Brier
    (confiance annoncée contre juste / faux ; 0 = parfait, 0,25 = pile ou face). Seuls les résultats connus avant
    `avant` comptent."""
    _table()
    sql = "select * from verdicts_notes where r is not null" + (" and connu_le <= ?" if avant else "")
    lignes = memoire.lignes(sql, (avant,) if avant else ())
    def bloc(ls):
        n = len(ls)
        if not n:
            return {"n": 0}
        avec_conf = [x for x in ls if x["confiance"] is not None]
        manquees = [x for x in ls if x["decision"] != "ACHAT" and x["r"] > 0]
        return {"n": n, "justes_pct": round(100 * sum(x["juste"] for x in ls) / n, 1),
                "brier": round(sum((x["confiance"] - x["juste"]) ** 2 for x in avec_conf) / len(avec_conf), 3) if avec_conf else None,
                "confiance_moyenne": round(sum(x["confiance"] for x in avec_conf) / len(avec_conf), 2) if avec_conf else None,
                "occasions_manquees": len(manquees),
                "r_moyen_manque": round(sum(x["r"] for x in manquees) / len(manquees), 2) if manquees else None}
    par_modele = {}
    for x in lignes:
        par_modele.setdefault(x["modele_juge"] or "?", []).append(x)
    tranches = {}
    for x in lignes:
        if x["confiance"] is not None:
            t = f"{min(int(x['confiance'] * 10), 9) * 10}-{min(int(x['confiance'] * 10), 9) * 10 + 10} %"
            tranches.setdefault(t, []).append(x)
    return {"tous": bloc(lignes), "par_decision": {k: bloc([x for x in lignes if x["decision"] == k]) for k in ("ACHAT", "ATTENDRE")},
            "par_modele_juge": {m: bloc(ls) for m, ls in sorted(par_modele.items(), key=lambda kv: -len(kv[1]))[:12]},
            "par_tranche_de_confiance": {t: bloc(ls) for t, ls in sorted(tranches.items())}}
