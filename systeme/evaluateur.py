"""Juge les signaux et les analyses vidéo avec ce qui s'est VRAIMENT passé ensuite.

C'est la boucle d'apprentissage : chaque résultat devient une « leçon » archivée en mémoire, que le
débat retrouve par ressemblance la fois suivante. Les sources vidéo reçoivent une note de fiabilité.

Calcul prudent (fonction pure simuler(), attaquée par les tests) :
- stop et objectif touchés dans la même minute : on compte le stop ;
- dans la minute de l'entrée, l'objectif n'est pas compté (on ne sait pas s'il est venu avant) ;
- si la bougie ouvre SOUS le stop (trou de cotation), la sortie se fait au prix d'ouverture ;
- rien n'est compté après l'horizon : la position est clôturée au prix de ce moment-là.
"""
import json
from datetime import timedelta

from . import evenements, memoire, valeurs
from . import registre_signaux as registre
from . import comptabilite, registre_debats, souvenirs, types_mesures
from .config import CONFIG, depuis_iso, frais_effectifs_pct, iso, iso_depuis_s, journal, maintenant
from .marche import bougies, bougies_depuis


def _annonce(texte, resultat="info"):
    journal.info(texte)
    evenements.emettre("evaluation", texte=texte.replace("📒 ", ""), resultat=resultat)


def _r(sortie, entree, stop, frais_pct=None):
    from .resultat import r_net  # revue n°8 : une seule règle de frais pour tout le bot
    return round(r_net(sortie, entree, entree - stop, frais_effectifs_pct() if frais_pct is None else frais_pct), 2)


def simuler(entree, stop, objectif, debut_ts, bougies_1m, validite_h, horizon_h, frais_pct, rempli_ts=None, fin_ts=None,
            resserrer=None, atr=None, horizon_depuis_remplissage=False):
    """Rejoue un achat LIMIT sur des bougies 1 min (t en millisecondes, o, h, l, c). Fonction pure.

    debut_ts : création du signal (secondes). rempli_ts : entrée déjà exécutée à cet instant (reprise d'un
    signal EN_COURS, ou achat immédiat). fin_ts : « maintenant », pour savoir si un délai est dépassé.
    Renvoie {statut, rempli_ts, cloture_ts, prix_sortie, r, detail} ; statut parmi EN_ATTENTE, EN_COURS,
    EXPIRE, GAGNANT, PERDANT, CLOTURE.
    """
    limite, horizon = debut_ts + validite_h * 3600, debut_ts + horizon_h * 3600
    # 19/12/2026 (revue) : la sortie mesurée compte ses 72 h depuis le REMPLISSAGE, comme l'Ordre Testnet
    if horizon_depuis_remplissage and rempli_ts is not None:
        horizon = rempli_ts + horizon_h * 3600
    statut = "EN_ATTENTE" if rempli_ts is None else "EN_COURS"
    dernier = None
    stop0, plus_haut = stop, None  # étape 18 : le R se compte toujours sur le stop d'origine

    def fin(statut, cloture, prix=None, detail=""):
        return {"statut": statut, "rempli_ts": rempli_ts, "cloture_ts": cloture, "prix_sortie": prix,
                "r": None if prix is None else _r(prix, entree, stop0, frais_pct), "detail": detail, "stop_final": stop}

    if not entree > stop:
        # Jamais en attente pour toujours : un achat EN_ATTENTE bloquerait tout nouvel achat (position_ouverte).
        if rempli_ts is None:
            return fin("EXPIRE", debut_ts, detail="signal incohérent (stop >= entrée) : écarté")
        # Déjà rempli : on ne peut pas le laisser EN_COURS pour toujours non plus (même blocage). Fermé au prix
        # d'entrée, compté 0 R (le R n'a pas de sens quand le risque est nul ou négatif).
        return {**fin("CLOTURE", rempli_ts, None, "signal incohérent (stop >= entrée) : fermé au prix d'entrée, compté 0 R"),
                "prix_sortie": entree, "r": 0.0}
    for b in sorted(bougies_1m, key=lambda x: x["t"]):
        t = b["t"] / 1000
        if t < debut_ts:
            continue
        if statut == "EN_ATTENTE":
            if t > limite:
                return fin("EXPIRE", limite, detail="entrée jamais atteinte")
            if b["l"] <= entree:
                statut, rempli_ts = "EN_COURS", t
                if horizon_depuis_remplissage:
                    horizon = rempli_ts + horizon_h * 3600
        if statut == "EN_COURS" and t >= rempli_ts:
            if t >= horizon:
                return fin("CLOTURE", horizon, b["o"], "ni stop ni objectif avant l'horizon")
            if b["l"] <= stop:
                prix = min(stop, b["o"]) if t > rempli_ts else stop
                bouge = stop > stop0
                return fin("GAGNANT" if bouge and _r(prix, entree, stop0, frais_pct) > 0 else "PERDANT" if not bouge else "CLOTURE", t, prix,
                           ("stop resserré touché" if bouge else "stop touché") + (" (ouverture sous le stop)" if prix < stop else ""))
            if b["h"] >= objectif and t > rempli_ts:
                return fin("GAGNANT", t, objectif, "objectif atteint")
            dernier = b
            # Étape 18 (idée de qrak/LLM_trader, MIT : stop_loss_tightening) : le stop ne fait que MONTER, et seulement
            # pour les bougies suivantes (aucune triche dans la bougie en cours). À +a_r R : stop au prix d'entrée frais
            # compris ; à +2 R : stop suiveur à « suivi_atr » ATR sous le plus haut atteint.
            if resserrer and t > rempli_ts:
                plus_haut = b["h"] if plus_haut is None else max(plus_haut, b["h"])
                risque0 = entree - stop0
                if plus_haut >= entree + float(resserrer.get("a_r", 1.0)) * risque0:
                    stop = max(stop, entree * (1 + 2 * frais_pct / 100))
                if atr and plus_haut >= entree + 2 * risque0:
                    stop = max(stop, plus_haut - float(resserrer.get("suivi_atr", 2.5)) * atr)
    if statut == "EN_ATTENTE" and fin_ts is not None and fin_ts > limite:
        return fin("EXPIRE", limite, detail="entrée jamais atteinte")
    if statut == "EN_COURS" and fin_ts is not None and fin_ts >= horizon and dernier is not None:
        return fin("CLOTURE", horizon, dernier["c"], "ni stop ni objectif avant l'horizon")
    return fin(statut, None)


def bat_acheter_garder(signal, resultat_r, prix_sortie):
    """Étape 9 (Q9) : « juste » = le signal a fait mieux qu'acheter et garder sur la même période, frais compris.
    Rendement du signal = R × (entrée − stop) / entrée (le R contient déjà frais et glissement) ;
    acheter et garder = du prix au moment du signal jusqu'au prix de sortie, mêmes frais. Sans prix lisible : R > 0."""
    try:
        entree = float((signal.get("entree") or {}).get("prix"))
        stop = float(signal.get("stop_loss"))
        ref = float(signal.get("prix_reference"))
        sortie = float(prix_sortie)
        f = frais_effectifs_pct() / 100
        if not (entree > stop > 0 and ref > 0 and sortie > 0):
            raise ValueError
    except (TypeError, ValueError):
        return (resultat_r or 0) > 0
    rendement = (resultat_r or 0) * (entree - stop) / entree
    garder = sortie * (1 - f) / (ref * (1 + f)) - 1
    return rendement > garder


def _juger_memoire(signal, resultat_r, prix_sortie=None):
    """Étape 6 : le résultat réel juge les souvenirs cités dans le débat du signal, puis les règles sont recalculées.
    Appelé seulement par _lecon, qui a déjà vérifié que le trade est apprenable."""
    try:
        from . import regles, souvenirs
        if signal.get("debat_id"):
            souvenirs.juger_debat(signal["debat_id"], bat_acheter_garder(signal, resultat_r, prix_sortie), suivi="haussier")
        regles.recalculer()
    except Exception as e:  # la mémoire ne doit jamais bloquer l'évaluation
        journal.warning(f"   mémoire : jugement des souvenirs reporté ({type(e).__name__} {str(e)[:120]})")


def _regime_du_debat(debat_id):
    if not debat_id:
        return ""
    try:
        return registre_debats.regime(debat_id)
    except ValueError:
        return ""


def _regime(signal):
    """Revue n°8 : UN seul régime pour tout ce qu'on apprend d'un trade, celui figé dans les conditions du Signal au
    moment de la décision (à défaut, celui du débat). Avant, il était lu de trois façons."""
    return ((signal.get("conditions") or {}).get("regime")) or _regime_du_debat(signal.get("debat_id"))


def _lecon(signal, statut, resultat_r, detail, prix_sortie=None):
    """Revue n°8 : LE point d'entrée « apprendre d'un résultat » (souvenirs jugés, règles recalculées, leçon, autopsie),
    avec une seule vérification « apprenable » (avant : deux)."""
    from .conditions import apprenable
    if not apprenable(signal):  # étape 17 : prix d'exécution non vérifié → compté, mais n'enseigne rien
        journal.info(f"   {signal.get('id')} : prix d'exécution non vérifié, aucune leçon tirée")
        return
    _juger_memoire(signal, resultat_r, prix_sortie)
    j = signal.get("justification") or {}
    souvenirs.ajouter_souvenir("lecon", signal["id"], (
        f"Signal d'achat du {signal['cree_le'][:16]} sur {signal['symbole']} à {signal['entree']['prix']} "
        f"(stop {signal['stop_loss']}, objectif {signal['take_profit']}, ATR {signal.get('atr14_1h')}, confiance {signal['confiance']}). "
        f"Raisons du juge : {'; '.join(valeurs.liste_de_textes(j.get('raisons'))[:4])}. "
        f"RÉSULTAT : {statut} ({resultat_r:+.2f} R). {detail}"
    ), regime=_regime(signal), conditions=signal.get("conditions"))
    autopsie(signal, statut, resultat_r, detail)


def autopsie(signal, statut, resultat_r, detail, discuter=None):
    """Étape 17 (idée de qrak/LLM_trader, MIT : post_mortem) : une IA gratuite (rôle « autopsie ») explique pourquoi le
    trade a gagné ou perdu, à partir du débat d'origine et du résultat réel. La leçon devient un souvenir durable à tester.
    Ne bloque jamais l'évaluation."""
    if not (CONFIG.get("autopsie") or {}).get("actif", True):
        return None
    try:
        if discuter is None:
            import os
            if os.environ.get("ORCHESTRATEUR_BAC_A_SABLE"):  # tests : jamais d'appel réel aux IA
                return None
            from .llm import discuter
        verdict = registre_debats.verdict(signal.get("debat_id"))
        demande = ("AUTOPSIE d'un trade fermé (argent fictif). Explique la cause principale du résultat, sans excuse ni hasard "
                   "invoqué à la légère. Réponds en JSON : {\"cause_principale\": \"...\", \"signaux_ignores\": [\"...\"], "
                   "\"lecon\": \"une ou deux phrases réutilisables\", \"a_refaire\": true|false}\n"
                   + json.dumps({"trade": {k: signal.get(k) for k in ("symbole", "cree_le", "entree", "stop_loss", "take_profit",
                                                                       "confiance", "conditions", "justification", "esperance_r")},
                                 "resultat": {"statut": statut, "r": round(resultat_r, 3), "detail": detail},
                                 "verdict_du_juge": {k: verdict.get(k) for k in ("raisons", "ce_qui_invaliderait", "desaccords_non_resolus")}},
                                ensure_ascii=False)[:8000])
        rep, modele = discuter("autopsie", [{"role": "user", "content": demande}])
        if not isinstance(rep, dict) or not str(rep.get("lecon") or "").strip():
            return None
        texte = (f"AUTOPSIE de {signal['id']} ({statut}, {resultat_r:+.2f} R) : cause = {str(rep.get('cause_principale'))[:300]}. "
                 f"Leçon : {str(rep['lecon'])[:400]}")
        souvenirs.ajouter_souvenir("lecon", f"{signal['id']}-autopsie", texte, regime=_regime(signal),
                                 conditions=signal.get("conditions"), source=f"autopsie/{modele}")
        return rep
    except Exception as e:
        journal.warning(f"   autopsie de {signal.get('id')} reportée : {type(e).__name__} {str(e)[:120]}")
        return None


def _sortie_demandee(s):
    ferme = s.get("position_fermee")
    from . import position  # revue n°6 : la sortie passe par la Position (fictif + Ordre lié)
    position.sortir(ferme, "sortie décidée par le Juge")
    pos = registre.lire(ferme)
    if pos and pos["statut"] == "EN_COURS" and pos["prix_entree_reel"]:
        ps = json.loads(pos["json"])
        r = _r(float(s["prix_reference"]), pos["prix_entree_reel"], float(ps["stop_loss"]))
        with memoire.transaction():  # 19/12/2026 (revue n°4) : statut et comptabilité ensemble, ou rien
            ferme_ici = registre.clore(ferme, "CLOTURE", r, s["cree_le"], note="fermée par un signal de sortie")
            if ferme_ici:
                comptabilite.noter(ps, "VENTE", float(s["prix_reference"]), s["cree_le"])
            registre.marquer_traite(s["id"])
        if not ferme_ici:
            return
        _lecon(ps, "CLOTURE (sortie décidée par le juge)", r, f"Sortie à {s['prix_reference']}.", s["prix_reference"])
        _annonce(f"📒 {ferme} clôturé par signal de sortie : {r:+.2f} R", "gagnant" if r > 0 else "perdant")
        return
    registre.marquer_traite(s["id"])


def _a_un_ordre(sid):
    """19/12/2026 (revue n°4) : un signal suivi par un vrai Ordre (stop fixe dans l'OCO) n'a pas de stop resserré en fictif."""
    try:
        from . import ordres
        return ordres.existe_pour(sid)
    except Exception:
        return False


def _evaluer_un(ligne):
    s = json.loads(ligne["json"])
    if ligne["statut"] == "SORTIE_DEMANDEE":
        return _sortie_demandee(s)
    entree, stop, objectif = float(s["entree"]["prix"]), float(s["stop_loss"]), float(s["take_profit"])
    debut = depuis_iso(s["cree_le"]).timestamp()
    rempli = depuis_iso(ligne["rempli_le"]).timestamp() if ligne["statut"] == "EN_COURS" and ligne["rempli_le"] else None
    minutes = bougies_depuis(s["symbole"], debut * 1000)
    # 18/12/2026 : un achat mesuré suit EXACTEMENT la sortie mesurée (72 h, stop fixe), sans resserrement du stop.
    duree = types_mesures.duree_de_sortie(s)  # sortie mesurée : revente forcée, sans resserrement du stop
    mesure = duree is not None
    # 19/12/2026 (revue n°4) : les réglages FIGÉS sur le signal (comme l'Ordre), pas la config du moment ; à défaut (anciens
    # signaux) la config.
    validite = float((s.get("entree") or {}).get("valide_heures") or CONFIG["validite_entree_heures"])
    horizon = duree if mesure else float(s.get("horizon_max_heures") or CONFIG["horizon_max_heures"])
    res = simuler(entree, stop, objectif, debut, minutes, validite, horizon,
                  frais_effectifs_pct(), rempli_ts=rempli, fin_ts=maintenant().timestamp(),
                  resserrer=None if mesure or _a_un_ordre(s["id"]) else CONFIG.get("resserrer_stop") if (CONFIG.get("resserrer_stop") or {}).get("actif", True) else None,
                  atr=float(s.get("atr14_1h") or 0) or None, horizon_depuis_remplissage=mesure)
    if res["rempli_ts"] is not None and rempli is None:
        with memoire.transaction():
            registre.marquer_rempli(s["id"], entree, iso_depuis_s(res["rempli_ts"]))
            comptabilite.noter(s, "ACHAT", entree, iso_depuis_s(res["rempli_ts"]))
        _annonce(f"📒 {s['id']} : entrée fictive exécutée à {entree}")
    if res.get("stop_final") and res["stop_final"] > stop and res["statut"] == "EN_COURS":
        _annonce(f"📒 {s['id']} : stop resserré à {res['stop_final']:.6g}")
    st = res["statut"]
    if st == "EXPIRE":
        registre.expirer(s["id"], iso_depuis_s(res["cloture_ts"]))
        _annonce(f"📒 {s['id']} : entrée jamais atteinte, signal expiré")
    elif st in ("GAGNANT", "PERDANT", "CLOTURE"):
        r, quand = res["r"], iso_depuis_s(res["cloture_ts"])
        with memoire.transaction():
            if not registre.clore(s["id"], st, r, quand):
                return  # revue n°7 : déjà terminée (ex. sortie demandée dans le même passage) : rien à compter deux fois
            comptabilite.noter(s, "VENTE", res["prix_sortie"], quand)
        _lecon(s, f"{st} ({res['detail']})", r, f"Sortie à {res['prix_sortie']} le {quand[:16]}.", res["prix_sortie"])
        _annonce(f"📒 {s['id']} : {res['detail']}, {r:+.2f} R", "gagnant" if r > 0 else "perdant")


def evaluer_signaux():
    for ligne in registre.a_suivre():
        try:  # un signal illisible ou une panne réseau ne bloque pas les autres
            _evaluer_un(ligne)
        except Exception as e:
            journal.warning(f"   évaluation de {ligne['id']} reportée : {type(e).__name__} {str(e)[:150]}")


def tolerance_neutre_pct(horizon_h):
    """Écart maximal (en %) pour qu'une analyse « neutre » soit jugée juste.

    Règle : max(2 %, 0,5 % × racine(horizon en heures)), plafonnée à 8 %.
    Pourquoi : le bitcoin bouge en moyenne d'environ 2 à 3 % par jour, et l'amplitude « normale » grandit
    comme la racine du temps. Un seuil fixe serait trop sévère sur plusieurs jours et trop large sur
    quelques heures. Exemples : 4 h → 2 % ; 24 h → 2,45 % ; 48 h → 3,46 % ; 7 jours → 6,48 % ; 30 jours → 8 %.
    Réglable dans config.json : « neutre_tolerance_min_pct », « neutre_tolerance_par_racine_h », « neutre_tolerance_max_pct ».
    """
    mini = float(CONFIG.get("neutre_tolerance_min_pct", 2.0))
    pente = float(CONFIG.get("neutre_tolerance_par_racine_h", 0.5))
    maxi = float(CONFIG.get("neutre_tolerance_max_pct", 8.0))
    return min(max(mini, pente * max(float(horizon_h), 0) ** 0.5), maxi)


def analyse_juste(biais, variation, horizon_h):
    """Haussier : +0,5 % ou plus ; baissier : -0,5 % ou moins ; neutre : |variation| <= tolérance (voir plus haut)."""
    if biais == "haussier":
        return variation >= 0.5
    if biais == "baissier":
        return variation <= -0.5
    if biais == "neutre":
        return abs(variation) <= tolerance_neutre_pct(horizon_h)
    raise ValueError(f"biais non évaluable : {biais}")


def _fiche_recente(a):
    """Fiches créées après l'étape 7 (elles ont « predictions ») : la règle « sans échéance = opinion » s'applique.
    Les anciennes gardent l'échéance par défaut, pour ne pas jeter l'historique."""
    try:
        return "predictions" in json.loads(a["json"] or "{}")
    except (ValueError, TypeError):
        return False


def _meme_actif(actif):
    """Vrai si l'analyse porte sur l'actif suivi (CONFIG["symbole"]) ou ne dit pas son actif (cas d'avant)."""
    if not actif:
        return True
    a = str(actif).upper().replace("/", "").replace("-", "").replace(" ", "")
    s = str(CONFIG["symbole"]).upper()
    return a == s or a + "USDT" == s


def evaluer_analyses():
    """Une analyse est « juste » si le prix est allé dans son sens à la fin de son horizon."""
    defaut = CONFIG["evaluation_analyses_heures_par_defaut"]
    from . import registre_analyses
    for a in registre_analyses.a_evaluer():
        if a["horizon_heures"] is None and _fiche_recente(a):
            continue  # étape 7 : sans échéance dite = opinion, jamais notée
        try:
            depart = valeurs.nombre(a["prix_au_moment"])
            if not depart or depart <= 0:
                continue
            if not _meme_actif(a["actif"]):
                # 18/12 (relecture Q05) : le prix suivi est celui de CONFIG["symbole"] ; une analyse sur un autre actif
                # (ETH, une action...) ne peut pas être jugée avec lui. Écartée (correcte NULL = hors crédibilité).
                registre_analyses.noter(a["id"])
                continue
            horizon = min(max(valeurs.nombre(a["horizon_heures"]) or defaut, 1), 24 * 30)
            echeance = depuis_iso(a["cree_le"]) + timedelta(hours=horizon)
            if maintenant() < echeance:
                continue
            b = bougies(CONFIG["symbole"], "1m", 1, debut_ms=echeance.timestamp() * 1000)
            if not b:
                continue
            variation = 100 * (b[0]["c"] / depart - 1)
            juste = analyse_juste(a["biais"], variation, horizon)
            registre_analyses.noter(a["id"], juste, round(variation, 2))
            try:  # étape 6 : le souvenir de cette analyse est jugé par le vrai prix
                from . import souvenirs
                souvenirs.juger_souvenir("analyse", a["id"], juste)
            except Exception as e:
                journal.warning(f"   mémoire : analyse n°{a['id']} non jugée ({type(e).__name__})")
            souvenirs.ajouter_souvenir("lecon", f"analyse-{a['id']}", (
                f"Analyse vidéo de {a['auteur'] or a['source_type']} (« {(a['titre'] or '')[:80]} ») : biais {a['biais']} sur {horizon:.0f} h "
                f"à partir de {depart}. Le prix a fait {variation:+.2f} % : analyse {'JUSTE' if juste else 'FAUSSE'}."
            ))
            _annonce(f"📒 analyse n°{a['id']} ({a['biais']}) : {variation:+.2f} % → {'juste' if juste else 'fausse'}",
                     "gagnant" if juste else "perdant")
        except Exception as e:
            journal.warning(f"   évaluation de l'analyse n°{a['id']} reportée : {type(e).__name__} {str(e)[:150]}")


def evaluer():
    evenements.agent("evaluateur", "travaille", "Compare les signaux et analyses passés aux vrais prix")
    try:
        evaluer_signaux()
        evaluer_analyses()
        souvenirs.vectoriser_en_attente()
    finally:
        evenements.agent("evaluateur", "repos")
