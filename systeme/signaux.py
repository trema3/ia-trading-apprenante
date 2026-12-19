"""Transforme le verdict du juge en signal précis, au format de l'API d'ordres Binance.

Règles de sécurité appliquées par le code (pas par l'IA) : stop entre 0,5 et 3 ATR, gain visé d'au moins
1,5 fois le risque, 1 % du capital fictif risqué au maximum, position limitée à 25 % du capital,
arrondis aux pas imposés par Binance. Dans le doute (valeur illisible, ATR absent...) : PAS de signal.

- calculer() est une fonction PURE (ni disque, ni réseau, ni base) : c'est elle que les tests attaquent.
- construire() appelle calculer(), puis écrit le signal (base, fichiers, événements).

CE MODULE N'ENVOIE JAMAIS RIEN : il n'a ni clé d'API, ni signature, ni connexion de trading.
Il écrit seulement des fichiers JSON dans le dossier « signaux ».
"""
import json
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from . import evenements, memoire, valeurs
from . import registre_signaux as registre
from .config import CONFIG, SIGNAUX, iso, journal, maintenant

AVERTISSEMENT = ("PROPOSITION SEULEMENT — jamais envoyée. Requêtes non signées : pour les exécuter, il faudrait une clé d'API, "
                 "un horodatage et une signature HMAC, ce que ce système ne fait pas. Ce n'est pas un conseil en investissement.")


def _arrondir(valeur, pas, sens=ROUND_DOWN):
    return (Decimal(str(valeur)) / pas).to_integral_value(rounding=sens) * pas


def _txt(d):
    return format(d.normalize(), "f")


def _dec(x):
    """Nombre lu prudemment (« 73 000 », « 73,5 »...) en Decimal, ou None."""
    v = valeurs.nombre(x)
    return None if v is None else Decimal(str(v))


def _ecrire(signal):
    jour = SIGNAUX / signal["cree_le"][:10]
    jour.mkdir(parents=True, exist_ok=True)
    texte = json.dumps(signal, ensure_ascii=False, indent=2)
    (jour / f"{signal['id']}.json").write_text(texte, encoding="utf-8")
    (SIGNAUX / "dernier-signal.json").write_text(texte, encoding="utf-8")
    with open(SIGNAUX / "flux-signaux.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(signal, ensure_ascii=False) + "\n")


def position_ouverte(symbole=None):
    """Revue n°6 : la Position vit dans position.py (gardé pour les appelants existants)."""
    from . import position
    return position.ouverte(symbole)


# Étape 16 (idées de qrak/LLM_trader, MIT) : rapport des achats bloqués, gain/risque selon le régime, espérance.
memoire.creer_tables("create table if not exists blocages (id integer primary key, quand text, symbole text, decision text, "
                     "confiance real, regime text, raison text, debat_id integer)")


def _conditions(marche):
    from .conditions import extraire
    return extraire(marche)


def reussite_historique(avant=None):
    """Signaux d'achat fermés : (gagnants, total). Sert à estimer la chance de gain, tirée vers 50 %."""
    return registre.reussite_achats(avant)


def ratio_min_pour(regime, cfg):
    """Gain/risque minimum : jamais sous le minimum général, plus exigeant quand le marché ne monte pas clairement."""
    base = float(cfg["ratio_gain_risque_min"])
    return max(base, float((cfg.get("ratio_par_regime") or {}).get(regime or "inconnu", base)))


def esperance_r(p, ratio, risque, entree, frais_pct):
    """Gain moyen espéré en R (1 R = ce qu'on perd au stop), frais d'entrée et de sortie compris."""
    frais_r = 2 * frais_pct / 100 * entree / risque if risque > 0 else float("inf")
    return p * ratio - (1 - p) - frais_r


def calculer(verdict, marche, regles, position, cfg=None, historique=None, stop_atr=None, chance_calibree=None):
    """Renvoie (plan, raison). plan = None s'il ne faut rien émettre. Fonction pure.

    plan["decision"] vaut ACHAT (avec entree, stop, stop_limite, objectif, quantite en Decimal, ratio,
    risque_unitaire, corrections, horizon_heures), SORTIE (position EN_COURS à fermer) ou ANNULATION
    (achat encore EN_ATTENTE que le juge ne veut plus).
    """
    cfg = cfg or CONFIG
    if not isinstance(verdict, dict) or not isinstance(marche, dict):
        return None, "verdict ou marché illisible"
    decision = valeurs.decision(verdict.get("decision"))
    confiance = valeurs.confiance(verdict.get("confiance"))

    if decision == "SORTIR":
        from .position import tenue
        if tenue(position):  # revue n°6 (B1) : aussi quand seul un Ordre tient encore la crypto
            return {"decision": "SORTIE", "confiance": confiance or 0.0, "quantite": position["quantite"],
                    "position": position["signal"]}, "sortie de la position ouverte"
        if position and position.get("statut") in ("EN_ATTENTE", "ORDRE_ENVOYE"):
            return ({"decision": "ANNULATION", "confiance": confiance or 0.0, "position": position["signal"]},
                    "achat en attente annulé : le juge ne veut plus acheter")
        return None, "le juge veut sortir, mais aucune position fictive n'est ouverte"
    if decision != "ACHAT":
        return None, "pas d'achat demandé"
    if confiance is None:
        return None, "achat proposé mais confiance illisible"
    if confiance < cfg["confiance_min"]:
        return None, f"achat proposé mais confiance {confiance} < {cfg['confiance_min']}"
    if position:
        return None, f"achat proposé mais une position fictive est déjà ouverte ({position.get('signal')})"

    prix, atr = _dec(marche.get("prix")), _dec(marche.get("atr14_1h"))
    if prix is None or prix <= 0:
        return None, "prix du marché absent"
    if atr is None or atr <= 0:
        return None, "ATR absent ou nul : impossible de placer un stop sûr"
    try:
        pp, pq = Decimal(str(regles["pas_prix"])), Decimal(str(regles["pas_quantite"]))
        q_min, m_min = Decimal(str(regles["quantite_min"])), Decimal(str(regles["montant_min"]))
    except Exception:
        return None, "règles de Binance illisibles"
    if not (pp.is_finite() and pq.is_finite() and pp > 0 and pq > 0):
        return None, "pas de prix ou de quantité invalide"

    regime = (marche.get("regime") or {}).get("etat") or "inconnu"
    rr_min = Decimal(str(ratio_min_pour(regime, cfg)))
    demi, trois = Decimal("0.5") * atr, 3 * atr
    corrections = []

    entree = _dec(verdict.get("entree"))
    if entree is None or not (prix * Decimal("0.994") <= entree <= prix * Decimal("1.002")):
        if entree is not None:
            corrections.append(f"entrée {entree} trop loin du prix : remplacée par le prix actuel")
        entree = prix
    stop = _dec(verdict.get("stop"))
    if stop is None or not (entree - trois <= stop <= entree - demi):
        # Étape 17 : distance de stop apprise sur les trades passés (toujours bornée 0,5–3 ATR), sinon 1,5 ATR.
        k = Decimal(str(min(3.0, max(0.5, stop_atr)))) if stop_atr else Decimal("1.5")
        corrections.append(f"stop {stop} hors de 0,5–3 ATR : remis à {k} ATR sous l'entrée" + (" (distance apprise)" if stop_atr else ""))
        stop = entree - k * atr
    risque = entree - stop
    objectif = _dec(verdict.get("objectif"))
    if objectif is None or objectif < entree + rr_min * risque:
        corrections.append(f"objectif {objectif} sous {rr_min}× le risque : remonté")
        objectif = entree + max(Decimal(2), rr_min) * risque
    if objectif > entree + 8 * atr:
        corrections.append("objectif au-delà de 8 ATR : ramené à 8 ATR")
        objectif = entree + 8 * atr

    # Arrondis aux pas de Binance, puis TOUTES les bornes sont revérifiées.
    entree, objectif = _arrondir(entree, pp), _arrondir(objectif, pp)
    stop = _arrondir(stop, pp)
    if objectif > entree + 8 * atr:  # l'entrée a pu baisser d'un pas en s'arrondissant
        objectif = _arrondir(entree + 8 * atr, pp)
    if stop < entree - trois:
        stop += pp
    if stop > entree - demi:
        stop -= pp
    if entree <= 0 or stop <= 0 or not (entree - trois <= stop <= entree - demi) or stop >= entree:
        return None, "après arrondis, le stop sort de ses bornes (pas de prix trop grand pour cet ATR)"
    if not (prix * Decimal("0.994") - pp <= entree <= prix * Decimal("1.002")):
        return None, "après arrondis, l'entrée sort de sa bande"
    risque = entree - stop
    # L'objectif arrondi vers le bas peut tomber un pas sous rr_min (2.00 affiché mais 1.9999 réel) : on le remonte
    # d'un pas de prix à la fois (la règle gain/risque ≥ rr_min reste entière, l'objectif s'éloigne un peu).
    for _ in range(3):
        if (objectif - entree) / risque >= rr_min or objectif + pp > entree + 8 * atr:
            break
        objectif += pp
    ratio = (objectif - entree) / risque
    if ratio < rr_min:
        return None, f"après arrondis, gain/risque {ratio:.2f} < {rr_min}"
    stop_limite = _arrondir(stop * Decimal("0.998"), pp)
    if stop_limite <= 0:
        return None, "stop limite invalide"

    capital = Decimal(str(cfg["capital_fictif_usdt"]))
    # Étape 18 : taille selon le régime (jamais plus grande que le réglage général).
    facteur = min(1.0, float((cfg.get("taille_par_regime") or {}).get(regime, 1.0)))
    risque_max = capital * Decimal(str(cfg["risque_par_signal_pct"])) / 100 * Decimal(str(facteur))
    if facteur < 1:
        corrections.append(f"taille réduite à {facteur:.0%} (régime {regime})")
    quantite = risque_max / risque
    plafond = capital * Decimal(str(cfg["position_max_pct_capital"])) / 100 / entree * Decimal(str(facteur))
    if quantite > plafond:
        corrections.append(f"taille plafonnée à {cfg['position_max_pct_capital']} % du capital")
        quantite = plafond
    quantite = _arrondir(quantite, pq)
    if quantite <= 0 or quantite < q_min or quantite * entree < m_min:
        return None, "taille sous le minimum Binance"

    # Espérance AVANT de décider : chance de gain = la plus prudente entre la confiance du juge et l'historique
    # réel (lissé vers 50 % : 2 gagnants + 2 perdants fictifs). Une espérance trop faible bloque l'achat.
    g, n = historique if historique else (0, 0)
    p = min(confiance, (g + 2) / (n + 4))
    if chance_calibree is not None:  # recherche du 19/12/2026 : calibration par modèle juge, seulement pour baisser p
        p = min(p, chance_calibree)
    from .config import frais_effectifs_pct
    esp = esperance_r(p, float(ratio), float(risque), float(entree), frais_effectifs_pct(cfg))
    if esp < float(cfg.get("esperance_min_r", 0.1)):
        return None, f"espérance {esp:+.2f} R trop faible (chance estimée {p:.0%}, gain/risque {float(ratio):.2f}, régime {regime})"

    horizon = valeurs.nombre(verdict.get("horizon_heures"))
    return {"decision": "ACHAT", "esperance_r": round(esp, 3), "chance_estimee": round(p, 3), "regime": regime, "confiance": confiance, "entree": entree, "stop": stop, "stop_limite": stop_limite,
            "objectif": objectif, "quantite": quantite, "ratio": ratio, "risque_unitaire": risque,
            "capital": capital, "corrections": corrections,
            "horizon_heures": horizon if horizon and horizon > 0 else None}, "achat"


def construire(verdict, marche, debat_id, analyses_ids, cfg=None):
    """Renvoie le signal (dict) ou None si le verdict ne mène à aucun ordre."""
    from .marche import regles

    s = marche.get("symbole") or CONFIG["symbole"]
    from .conditions import stop_appris
    try:
        from .resultat import chance_calibree
        calibree = chance_calibree((verdict or {}).get("_modele"), valeurs.confiance((verdict or {}).get("confiance")))
    except Exception:
        calibree = None
    plan, raison = calculer(verdict, marche, regles(s), position_ouverte(s), cfg=cfg, historique=reussite_historique(), stop_atr=stop_appris(),
                            chance_calibree=calibree)
    if not plan:
        journal.info(f"   {raison} : pas de signal")
        if valeurs.decision((verdict or {}).get("decision")) in ("ACHAT", "SORTIR"):  # rapport des décisions bloquées
            memoire.executer("insert into blocages (quand, symbole, decision, confiance, regime, raison, debat_id) values (?,?,?,?,?,?,?)",
                             (iso(), s, valeurs.decision(verdict.get("decision")), valeurs.confiance(verdict.get("confiance")),
                              (marche.get("regime") or {}).get("etat"), raison[:300], debat_id))
        return None
    if plan["decision"] == "ACHAT":  # étape 20 : modèle appris, ÉTEINT tant que les conditions ne sont pas réunies
        from .apprentissage import filtre
        ok, pourquoi = filtre(_conditions(marche), p_juge=plan["confiance"])
        if not ok:
            journal.info(f"   achat bloqué par le {pourquoi}")
            memoire.executer("insert into blocages (quand, symbole, decision, confiance, regime, raison) values (?,?,?,?,?,?)",
                             (iso(), s, "ACHAT", plan["confiance"], plan.get("regime"), pourquoi))
            return None
    sid = f"sig-{maintenant().strftime('%Y%m%d-%H%M%S')}-{s}"
    confiance = plan["confiance"]
    base = {
        "id": sid, "cree_le": iso(), "symbole": s, "statut": AVERTISSEMENT, "execute": False,
        "debat_id": debat_id, "analyses_utilisees": analyses_ids, "modele_juge": verdict.get("_modele"),
        **({"sortie": verdict["_sortie"]} if verdict.get("_sortie") else {}),
        "justification": {k: verdict.get(k) for k in ("raisons", "arguments_haussiers_retenus", "arguments_baissiers_retenus",
                                                     "desaccords_non_resolus", "ce_qui_invaliderait")},
    }

    if plan["decision"] == "ANNULATION":
        from . import position
        if not position.renoncer(plan["position"], iso(), "le juge a demandé de sortir"):
            # L'achat a été exécuté entre-temps (plus EN_ATTENTE) : on ne annonce pas une annulation qui n'a pas eu lieu.
            journal.warning(f"⚠ annulation de {plan['position']} ignorée : l'achat n'est plus en attente")
            return None
        evenements.emettre("signal", id=plan["position"], decision="ANNULATION", prix=marche.get("prix"), confiance=confiance)
        journal.info(f"🚫 achat en attente {plan['position']} annulé (le juge ne veut plus acheter)")
        return None

    if plan["decision"] == "SORTIE":
        signal = {**base, "decision": "SORTIE", "confiance": confiance, "prix_reference": marche["prix"],
                  "position_fermee": plan["position"],
                  "api_binance": {"ordre_sortie": {"methode": "POST", "endpoint": "/api/v3/order", "params": {
                      "symbol": s, "side": "SELL", "type": "MARKET", "quantity": plan["quantite"], "newClientOrderId": sid[:36]}},
                      "note": "Annuler d'abord l'OCO de protection : DELETE /api/v3/orderList (symbol, orderListId)."}}
        registre.enregistrer(signal, "SORTIE_DEMANDEE")
        _ecrire(signal)
        evenements.emettre("signal", id=sid, decision="SORTIE", position=plan["position"], prix=marche["prix"], confiance=confiance)
        journal.info(f"🚪 SIGNAL DE SORTIE {sid} (position {plan['position']})")
        return signal

    ratio = plan["ratio"]
    q, e, st, sl, tp = (_txt(plan[k]) for k in ("quantite", "entree", "stop", "stop_limite", "objectif"))
    signal = {
        **base,
        "decision": "ACHAT", "confiance": confiance, "horizon_heures": plan["horizon_heures"],
        "prix_reference": marche["prix"], "atr14_1h": marche["atr14_1h"],
        "conditions": _conditions(marche), "esperance_r": plan.get("esperance_r"), "chance_estimee": plan.get("chance_estimee"),
        "entree": {"type": "LIMIT", "prix": e, "valide_heures": CONFIG["validite_entree_heures"]},
        "horizon_max_heures": CONFIG["horizon_max_heures"],  # 19/12/2026 : figé sur le signal, comme la validité de l'entrée
        "stop_loss": st, "take_profit": tp, "ratio_gain_risque": round(float(ratio), 2),
        "taille": {"quantite": q, "valeur_usdt": _txt(_arrondir(plan["quantite"] * plan["entree"], Decimal("0.01"))),
                   "risque_usdt": _txt(_arrondir(plan["quantite"] * plan["risque_unitaire"], Decimal("0.01"), ROUND_UP)),
                   "capital_fictif_usdt": float(plan["capital"])},
        "corrections_appliquees": plan["corrections"],
        "api_binance": {
            "1_ordre_entree": {"methode": "POST", "endpoint": "/api/v3/order", "params": {
                "symbol": s, "side": "BUY", "type": "LIMIT", "timeInForce": "GTC",
                "quantity": q, "price": e, "newClientOrderId": sid[:36]}},
            "2_protection_oco_apres_execution": {"methode": "POST", "endpoint": "/api/v3/orderList/oco", "params": {
                "symbol": s, "side": "SELL", "quantity": q,
                "aboveType": "LIMIT_MAKER", "abovePrice": tp,
                "belowType": "STOP_LOSS_LIMIT", "belowStopPrice": st, "belowPrice": sl, "belowTimeInForce": "GTC"}},
            "3_annulation_si_non_execute": {"apres_heures": CONFIG["validite_entree_heures"], "methode": "DELETE",
                                            "endpoint": "/api/v3/order", "params": {"symbol": s, "origClientOrderId": sid[:36]}},
        },
    }
    registre.enregistrer(signal, "EN_ATTENTE")
    _ecrire(signal)
    evenements.emettre("signal", id=sid, decision="ACHAT", entree=e, stop=st, objectif=tp, quantite=q,
                       ratio=round(float(ratio), 2), confiance=confiance, risque_usdt=signal["taille"]["risque_usdt"])
    journal.info(f"🎯 SIGNAL D'ACHAT {sid}: entrée {e}, stop {st}, objectif {tp}, quantité {q} "
                 f"(gain/risque {ratio:.2f}, confiance {confiance})")
    return signal


def achat_mesure(marche, debat_id, analyses_ids, verdict_du_debat=None):
    """18/12/2026 (accord de l'utilisateur) : en TESTNET SEULEMENT (faux argent), achat automatique quand un type
    d'achat à avantage MESURÉ est présent (taux_de_base.types_d_achat), même si le juge hésite. Sortie mesurée :
    stop à 3 ATR, objectif lointain (8 ATR), revente après 72 h. Tous les autres garde-fous de calculer() restent
    (position déjà ouverte, minimums Binance, taille, espérance, filtre appris). Jamais en argent réel."""
    reglage = CONFIG.get("achats_mesures_testnet") or {}
    if not reglage.get("actif") or (CONFIG.get("ordres") or {}).get("mode") != "testnet":
        return None
    if valeurs.decision((verdict_du_debat or {}).get("decision")) == "SORTIR":
        return None  # le juge veut sortir : on ne rachète pas dans la foulée
    from . import types_mesures
    s = marche.get("symbole") or CONFIG["symbole"]
    actifs = types_mesures.presents(s)
    if not actifs:
        return None
    a = actifs[0]
    prix, atr = valeurs.nombre(marche.get("prix")), valeurs.nombre(marche.get("atr14_1h"))
    if not prix or not atr:
        return None
    verdict = {
        "decision": "ACHAT", "confiance": a["mesure"]["gagnants_pct"] / 100, "entree": prix,
        **{k: v for k, v in types_mesures.plan_de_sortie(prix, atr).items() if k != "duree_h"},
        "horizon_heures": types_mesures.SORTIE["duree_h"], "_modele": types_mesures.MARQUE,
        "_sortie": types_mesures.sortie_du_signal(),
        "raisons": [f"Achat mesuré automatique (Testnet) : {a['mesure']['quand']} ({a['detail']})",
                    f"Mesuré sur 4 ans et 10 cryptos : {a['mesure']['r_moyen']:+.2f} R en moyenne, "
                    f"{a['mesure']['gagnants_pct']} % de gagnants, {a['mesure']['cryptos_gagnantes_periode_jamais_vue']} cryptos gagnantes hors échantillon"],
        "ce_qui_invaliderait": "stop à 3 ATR touché",
    }
    journal.info(f"🎯 type d'achat mesuré présent sur {s} ({a['type']}) : achat automatique Testnet")
    # Le seuil de confiance du juge ne s'applique pas : la « confiance » est ici la part de gagnants MESURÉE.
    return construire(verdict, marche, debat_id, analyses_ids, cfg=dict(CONFIG, confiance_min=0.0))


def blocages_recents(limite=12):
    """Les derniers achats bloqués par un garde-fou (table « blocages », tenue par ce module)."""
    return memoire.lignes("select quand, symbole, decision, confiance, regime, raison from blocages order by id desc limit ?", (limite,))
