"""Évaluation honnête — étape 9, rubrique 6 de la Méthode (Q4, Q6, Q9, Q11 ; 17/12/2026).

Lit et calcule seulement : rien n'est activé, aucun réglage n'est changé, aucun seuil n'est assoupli.
- Série journalière du bot (argent fictif) : gains des signaux le jour de leur clôture, jours sans position = 0 %.
- Références sur la même période : « acheter et garder » BTC et croisement EMA 20/50 en 1 h, mêmes frais.
- Sharpe, Sortino, perte max, PSR (contre 0 et contre acheter-et-garder), MinTRL, PSR dégonflé par le compteur d'essais.
- Comparaison à acheter-et-garder : Ledoit-Wolf studentisé + Newey-West, « mieux » seulement si les deux sont d'accord.
- Seuls les signaux créés après `date_limite_modeles` comptent (l'IA ne peut pas avoir mémorisé la suite).
  Les rejeux du passé ne comptent JAMAIS (contrôle du code seulement).
- Valeur du débat : avis seul du juge contre avis final, effet de l'ordre de présentation, score de Brier.
"""
import hashlib
import json
import time
from datetime import timedelta

from . import memoire, statistiques as S
from . import registre_signaux as registre
from . import registre_debats
from .config import CONFIG, depuis_iso, frais_effectifs_pct, iso, journal, maintenant

memoire.executer("create table if not exists essais (id integer primary key, le text, empreinte text, quoi text)")

CLES_DECISION = ("modes", "niveaux", "juges_exclus", "ratio_gain_risque_min", "risque_par_signal_pct",
                 "position_max_pct_capital", "confiance_min", "validite_entree_heures", "horizon_max_heures",
                 "regime", "memoire_classee")
_CACHE = {"le": 0.0, "valeur": None}
CACHE_S = 3600


# ---------- compteur d'essais ----------

def empreinte_decision():
    """Empreinte de tout ce qui touche la décision : réglages ET consignes du débat."""
    from . import debat
    contenu = {k: CONFIG.get(k) for k in CLES_DECISION}
    contenu["consignes"] = [debat.REGLES, debat.ROLE_HAUSSIER, debat.ROLE_BAISSIER, debat.ROLE_JUGE, debat.ROLE_APPEL,
                            debat.FORMAT_OUVERTURE, debat.FORMAT_REPLIQUE]
    return hashlib.sha256(json.dumps(contenu, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def noter_essai_si_change(quoi="réglages ou consignes du débat modifiés"):
    """Un nouvel « essai » chaque fois que l'empreinte change (sert au Sharpe dégonflé). Renvoie le nombre d'essais."""
    e = empreinte_decision()
    dernier = memoire.lignes("select empreinte from essais order by id desc limit 1")
    if not dernier or dernier[0]["empreinte"] != e:
        memoire.executer("insert into essais(le, empreinte, quoi) values(?,?,?)", (iso(), e, quoi))
    return nombre_essais()


def noter_essai(quoi):
    """Essai explicite (ex. vérification unique des seuils du régime sur 6 mois)."""
    memoire.executer("insert into essais(le, empreinte, quoi) values(?,?,?)", (iso(), "manuel", quoi))
    return nombre_essais()


def nombre_essais():
    return max(1, memoire.lignes("select count(*) n from essais")[0]["n"])


# ---------- séries journalières ----------

def _jour(texte):
    return depuis_iso(texte).date()


def serie_bot(signaux, capital, debut, fin):
    """{jour: rendement} du bot entre debut et fin (dates), 0 les jours sans clôture."""
    jours = {}
    d = debut
    while d <= fin:
        jours[d] = 0.0
        d += timedelta(days=1)
    for s in signaux:
        try:
            j = _jour(s["cloture_le"])
            risque = float((json.loads(s["json"] or "{}").get("taille") or {}).get("risque_usdt"))
            r = float(s["resultat_r"])
        except (TypeError, ValueError, KeyError):
            continue
        if j in jours and capital:
            jours[j] += r * risque / capital
    return jours


def serie_acheter_garder(bougies_1j, jours):
    """Rendement quotidien du BTC (clôture à clôture) ; frais d'un aller-retour retirés le premier jour."""
    cl = {time.strftime("%Y-%m-%d", time.gmtime(b["t"] / 1000)): b["c"] for b in bougies_1j}
    sortie, prec = {}, None
    f = frais_effectifs_pct() / 100
    for k, j in enumerate(sorted(jours)):
        c = cl.get(j.isoformat())
        sortie[j] = (c / prec - 1) if (c and prec) else 0.0
        if k == 0:
            sortie[j] -= 2 * f
        prec = c or prec
    return sortie


def serie_ema(bougies_1h, jours, court=20, long=50):
    """Règle simple de référence : acheté quand EMA20 > EMA50 (1 h), sinon dehors ; frais à chaque changement."""
    f = frais_effectifs_pct() / 100
    ec = el = None
    ac, al = 2 / (court + 1), 2 / (long + 1)
    dedans, prec = False, None
    sortie = {j: 0.0 for j in jours}
    for k, b in enumerate(sorted(bougies_1h, key=lambda x: x["t"])):
        c = b["c"]
        j = depuis_iso(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(b["t"] / 1000))).date()
        if dedans and prec and j in sortie:
            sortie[j] += c / prec - 1
        ec = c if ec is None else ac * c + (1 - ac) * ec
        el = c if el is None else al * c + (1 - al) * el
        voulu = k >= long and ec > el
        if voulu != dedans and j in sortie:
            sortie[j] -= f
        dedans, prec = voulu, c
    return sortie


def _mesures(x, essais, ref=None):
    sr = S.sharpe(x)
    m = {"sharpe_jour": None if sr is None else round(sr, 4),
         "sharpe_an": None if sr is None else round(sr * 365 ** 0.5, 2),
         "sortino_jour": None if S.sortino(x) is None else round(S.sortino(x), 4),
         "perte_max_pct": round(100 * S.perte_max(x), 2),
         "psr_contre_0": _arrondi(S.psr(x, 0.0)), "min_trl_jours": S.min_trl(x, 0.0),
         "psr_degonfle": _arrondi(S.psr_degonfle(x, essais)), "essais": essais}
    if ref is not None and S.sharpe(ref) is not None:
        m["psr_contre_acheter_garder"] = _arrondi(S.psr(x, S.sharpe(ref)))
    return m


def _arrondi(v):
    return None if v is None else round(v, 4)


# ---------- valeur du débat (Q6) ----------

def valeur_du_debat(signaux, debats):
    """Avis seul contre avis final, effet de l'ordre, Brier de la confiance. Ne sert JAMAIS de seuil (Q6 d)."""
    par_debat = {d["id"]: d for d in debats}
    accord = desaccord = 0
    gagnants_avis_seul_achat, gagnants_autres = [], []
    par_ordre = {"haussier": [], "baissier": []}
    conf, res = [], []
    for s in signaux:
        try:
            sj = json.loads(s["json"] or "{}")
            v = json.loads(par_debat[sj.get("debat_id")]["verdict"] or "{}")
        except (KeyError, TypeError, ValueError):
            continue
        gagne = (s["resultat_r"] or 0) > 0
        seul = (v.get("_avis_seul") or {}).get("decision")
        if seul:
            accord += seul == v.get("decision")
            desaccord += seul != v.get("decision")
            (gagnants_avis_seul_achat if seul == "ACHAT" else gagnants_autres).append(gagne)
        ordre = v.get("_ordre_presente") or []
        if ordre:
            par_ordre[ordre[0]].append(gagne)
        conf.append(v.get("confiance"))
        res.append(gagne)

    def taux(l):
        return {"n": len(l), "gagnants_pct": round(100 * sum(l) / len(l), 1) if l else None}

    n = len(res)
    return {"signaux": n, "avis_seul_identique": accord, "avis_seul_different": desaccord,
            "si_avis_seul_achat": taux(gagnants_avis_seul_achat), "si_avis_seul_autre": taux(gagnants_autres),
            "presente_en_premier": {k: taux(l) for k, l in par_ordre.items()},
            "brier_confiance": S.brier(conf, res),
            "confiance_utilisable": bool(n >= 100 and (S.brier(conf, res) or 1) < 0.25),
            "a_retenir": ("Si le débat n'apporte rien sur 50 signaux (même réussite que l'avis seul), "
                          "le mode économie (avis seul) suffira." if n >= 50 else "Pas assez de signaux pour juger le débat.")}


def direction_des_videos():
    """Pesaran-Timmermann sur les analyses vidéo notées (haussier/baissier contre le vrai mouvement)."""
    from . import registre_analyses
    rangs = registre_analyses.directions_notees()
    return S.pesaran_timmermann([r["biais"] == "haussier" for r in rangs], [r["variation_pct"] > 0 for r in rangs])


# ---------- tout ensemble ----------

def evaluer(signaux, capital, bougies_1j=None, bougies_1h=None, essais=None, quand=None):
    """Fonction pure (les bougies sont fournies). `signaux` : lignes terminées (cree_le, cloture_le, resultat_r, json)."""
    limite = CONFIG.get("date_limite_modeles") or "2000-01-01T00:00:00Z"
    gardes = [s for s in signaux if s.get("cree_le") and s["cree_le"] >= limite]
    essais = essais or 1
    fin = (quand or maintenant()).date()
    if not gardes:
        return {"signaux_comptes": 0, "ecartes_avant_date_limite": len(signaux) - len(gardes), "date_limite": limite,
                "note": "Aucun signal terminé après la date limite des modèles : rien à évaluer encore."}
    debut = min(_jour(s["cree_le"]) for s in gardes)
    bot = serie_bot(gardes, capital, debut, fin)
    jours = sorted(bot)
    x = [bot[j] for j in jours]
    sortie = {"signaux_comptes": len(gardes), "ecartes_avant_date_limite": len(signaux) - len(gardes),
              "date_limite": limite, "jours": len(jours), "frais_par_cote_pct": frais_effectifs_pct()}
    ref = None
    if bougies_1j:
        g = serie_acheter_garder(bougies_1j, jours)
        ref = [g[j] for j in jours]
        sortie["acheter_garder"] = {"rendement_pct": round(100 * (_compose(ref)), 2), **_mesures(ref, 1)}
        sortie["comparaison_acheter_garder"] = S.comparer_a_reference(x, ref)
    if bougies_1h:
        e = serie_ema(bougies_1h, jours)
        ye = [e[j] for j in jours]
        sortie["ema_20_50"] = {"rendement_pct": round(100 * _compose(ye), 2), **_mesures(ye, 1)}
    sortie["bot"] = {"rendement_pct": round(100 * _compose(x), 2), **_mesures(x, essais, ref)}
    return sortie


def _compose(x):
    v = 1.0
    for r in x:
        v *= 1 + r
    return v - 1


def evaluation_complete(force=False):
    """Pour l'affichage (état, ville) : mise en cache 1 h ; bougies lues sur Binance (public, gratuit)."""
    if not force and _CACHE["valeur"] is not None and time.time() - _CACHE["le"] < CACHE_S:
        return _CACHE["valeur"]
    signaux = [dict(s) for s in registre.termines()]
    capital = float(CONFIG.get("capital_fictif_usdt") or 0)
    b1j = b1h = None
    limite = CONFIG.get("date_limite_modeles") or ""
    if signaux and any((s["cree_le"] or "") >= limite for s in signaux):
        try:
            from .marche import bougies_depuis
            debut = min(s["cree_le"] for s in signaux if (s["cree_le"] or "") >= limite)
            ms = depuis_iso(debut).timestamp() * 1000 - 86400_000
            b1j = bougies_depuis(CONFIG["symbole"], ms, "1d")
            b1h = bougies_depuis(CONFIG["symbole"], ms - 60 * 3600_000, "1h")
        except Exception as e:  # sans réseau : on évalue sans les références, et on le dit
            journal.warning(f"   évaluation : bougies de référence indisponibles ({type(e).__name__})")
    v = evaluer(signaux, capital, b1j, b1h, essais=noter_essai_si_change())
    v["valeur_du_debat"] = valeur_du_debat(signaux, registre_debats.tous_les_verdicts())
    v["direction_des_videos"] = direction_des_videos()
    _CACHE.update(le=time.time(), valeur=v)
    return v


# ---------- vérification UNIQUE des seuils du régime (Q10) ----------

def verifier_regime(h1, pas=6, horizon=24, reglages=None):
    """Fonction pure : répartition des états, nombre de changements, rendement moyen des 24 h suivantes par état.
    Sert UNE fois à voir si les seuils sont sensés ; ensuite ils sont figés (chaque nouvelle vérification = un essai)."""
    from . import regime
    reglages = reglages or CONFIG.get("regime")
    debut = int((reglages or {}).get("fenetre_volatilite", 500)) + 60
    etats, suite, changements, avant = {}, {}, 0, None
    for i in range(debut, len(h1) - horizon, pas):
        e = regime.calculer(h1[:i], reglages, bougie_en_cours=False)["etat"]
        etats[e] = etats.get(e, 0) + 1
        suite.setdefault(e, []).append(h1[i - 1 + horizon]["c"] / h1[i - 1]["c"] - 1)
        changements += avant is not None and e != avant
        avant = e
    total = sum(etats.values()) or 1
    return {"points": total, "pas_heures": pas, "changements": changements,
            "part_pct": {e: round(100 * n / total, 1) for e, n in sorted(etats.items())},
            "rendement_24h_moyen_pct": {e: round(100 * S.moyenne(v), 3) for e, v in sorted(suite.items())},
            "hausse_24h_pct": {e: round(100 * sum(x > 0 for x in v) / len(v), 1) for e, v in sorted(suite.items())}}
