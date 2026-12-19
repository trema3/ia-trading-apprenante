"""Planificateur : quand lancer un Tour de décision (rapport d'architecture n°2, 19/12/2026).

Fonction pure, sans attente ni réseau : la grande boucle d'orchestrateur.py lui donne l'heure, le dernier tour
et les mouvements relevés, et elle dit s'il faut un tour, de routine ou anticipé, et sur quelle crypto.
"""


def decider_tour(maintenant, dernier_cycle, cfg, mouvement, crypto_principale, autre=None, variation_autre=None, en_pause=False,
                 facteur=1):
    """→ None, ou {"situation": "routine" | "mouvement", "symbole": crypto ou None (rotation), "anticipe": bool, "mouvement": %}.

    - routine : « cycle_minutes » écoulées depuis le dernier tour ;
    - anticipé : une crypto a bougé d'au moins « declencheur_mouvement_pct » (la plus forte gagne), mais jamais
      avant « pause_min_entre_cycles_minutes » ;
    - rien pendant une pause demandée depuis la ville.
    « facteur » (19/12/2026, mode économie automatique, sante_ia.facteur_rythme) : l'écart entre deux débats de
    ROUTINE est multiplié quand les IA gratuites saturent ; les débats anticipés ne sont jamais retardés.
    """
    seuil = cfg["declencheur_mouvement_pct"]
    crypto_bouge = crypto_principale
    if variation_autre is not None and abs(variation_autre) >= seuil and (mouvement is None or abs(variation_autre) > abs(mouvement)):
        mouvement, crypto_bouge = variation_autre, autre
    pause_ok = maintenant - dernier_cycle >= cfg["pause_min_entre_cycles_minutes"] * 60
    prevu = maintenant - dernier_cycle >= cfg["cycle_minutes"] * 60 * max(1, facteur)
    brusque = mouvement is not None and abs(mouvement) >= seuil and pause_ok
    if en_pause or not (prevu or brusque):
        return None
    anticipe = brusque and not prevu
    return {"situation": "mouvement" if anticipe else "routine", "symbole": crypto_bouge if anticipe else None,
            "anticipe": anticipe, "mouvement": mouvement}


def prochain_debat_s(maintenant, dernier_cycle, cfg, facteur=1):
    """19/12/2026 (revue n°4) : secondes avant le prochain débat de routine (None si aucun débat encore). Seul calcul,
    partagé par le tableau et /api/controle."""
    if not dernier_cycle:
        return None
    return round(dernier_cycle + cfg["cycle_minutes"] * 60 * max(1, facteur) - maintenant)


def choisir_crypto(situation, liste, principale, dates, limite_priorite, type_present=None, vivante=None):
    """19/12/2026 (revue n°4, vient d'orchestrateur.py) : quelle crypto débattre. Fonction pure : les faits sont passés.

    - mouvement brusque, ou une seule crypto → la crypto principale (celle du flux en direct) ;
    - sinon, une crypto où un Type d'achat mesuré est présent passe avant la rotation, si elle n'a pas été débattue
      depuis « limite_priorite » (texte ISO) ; type_present(s) → liste des types présents (None = règle coupée) ;
    - sinon, la crypto débattue il y a le plus longtemps (la rotation survit aux relances), en sautant les paires
      mortes (vivante(s) → (bool, raison)).
    → {"symbole", "pourquoi", "sautees": [(crypto, raison)]}"""
    if situation == "mouvement" or len(liste) <= 1:
        return {"symbole": principale, "pourquoi": "principale", "sautees": []}
    if type_present:
        for s in liste:
            if (dates.get(s) or "") > limite_priorite:
                continue
            actifs = type_present(s)
            if actifs:
                return {"symbole": s, "pourquoi": f"type d'achat mesuré présent ({actifs[0]['type']}, {actifs[0]['detail']})",
                        "sautees": []}
    sautees = []
    for s in sorted(liste, key=lambda x: dates.get(x) or ""):
        ok, raison = vivante(s) if vivante else (True, "")
        if ok:
            return {"symbole": s, "pourquoi": "rotation", "sautees": sautees}
        sautees.append((s, raison))
    return {"symbole": principale, "pourquoi": "toutes les autres paires sont mortes", "sautees": sautees}
