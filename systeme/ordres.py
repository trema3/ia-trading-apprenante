"""Ordres Binance (étape 19, 18/12/2026 — règles fixées par l'utilisateur le 17/12 puis le 18/12/2026).

ARGENT RÉEL : le bot PRÉPARE l'ordre ; il ne l'envoie qu'après un clic « Valider » de l'humain dans le tableau de
contrôle, ordre par ordre. Ce clic ne peut PAS être remplacé par la config (codé en dur dans valider()).
TESTNET (faux argent) : choix de l'utilisateur du 18/12/2026, l'ordre part tout seul, sans clic, après les mêmes
contrôles (« ordres.validation_auto_testnet », vrai par défaut). Pas de limite par jour tant que
« max_ordres_par_jour » vaut 0. Garde-fous (jamais assouplis par le code) :
- Testnet par défaut. Le compte RÉEL ne s'active que si l'utilisateur met lui-même « ordres.mode » = « reel » dans
  config.json ET crée la variable d'environnement BINANCE_REEL_AUTORISE=OUI-JE-VALIDE. Claude ne le fait jamais.
- Clés lues UNIQUEMENT dans les variables d'environnement (BINANCE_TESTNET_CLE / BINANCE_TESTNET_SECRET, ou
  BINANCE_CLE / BINANCE_SECRET pour le réel). Jamais écrites, jamais affichées, jamais journalisées.
  La clé doit être créée SANS droit de retrait et limitée à l'adresse IP du PC. Aucun appel de retrait n'existe ici.
- Avant l'envoi, tout est revérifié : ordre encore valable (délai), prix du marché proche, montant maximum,
  nombre d'ordres par jour, et le compte concorde avec la comptabilité (sinon : blocage, l'humain regarde).
- Après l'achat, une protection OCO (objectif + stop) est posée tout de suite. On n'apprend que des prix vérifiés.
"""
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from . import comptabilite, evenements, memoire, registre_signaux
from .config import CONFIG, depuis_iso, iso, journal, maintenant

ADRESSES = {"testnet": "https://testnet.binance.vision/api", "reel": "https://api.binance.com/api"}
VARIABLES = {"testnet": ("BINANCE_TESTNET_CLE", "BINANCE_TESTNET_SECRET"), "reel": ("BINANCE_CLE", "BINANCE_SECRET")}
AUTORISATION_REEL = ("BINANCE_REEL_AUTORISE", "OUI-JE-VALIDE")

memoire.creer_tables("create table if not exists ordres (id text primary key, signal_id text, cree_le text, mode text, symbole text, "
                     "sens text, prix text, quantite text, stop text, stop_limite text, objectif text, statut text, "
                     "valide_par text, valide_le text, ref_achat text, ref_oco text, prix_rempli real, prix_verifie integer, "
                     "note text, json text)",
                     {"ordres": {"rempli_le": "text", "sortie_demandee": "text"}})  # 19/12/2026 : revente forcée, sortie du Juge


class ErreurOrdre(Exception):
    pass


class Injoignable(ErreurOrdre):
    """19/12/2026 (revue n°5) : Binance n'a pas répondu (réseau, délai). Ce n'est PAS un refus : l'ordre a peut-être
    été pris. On ne conclut rien, on revérifie au passage suivant."""


# 19/12/2026 (revue n°4) : les seuls passages permis entre statuts d'un Ordre. _passer() est le SEUL endroit qui les écrit
# (sauf l'expiration en bloc A_VALIDER → EXPIRE). A_PROTEGER = acheté, OCO pas encore posé : retenté à chaque passage.
TRANSITIONS = {
    "A_VALIDER": {"REFUSE", "EXPIRE", "BLOQUE", "ENVOYE"},
    "ENVOYE": {"A_PROTEGER", "ANNULE"},
    "A_PROTEGER": {"PROTEGE", "A_REVENDRE", "NON_PROTEGE", "FERME"},  # FERME : la Protection avait déjà vendu (revue n°5)
    "PROTEGE": {"A_REVENDRE", "NON_PROTEGE", "FERME"},
    "A_REVENDRE": {"FERME"},
}
# Groupes de statuts (revue n°5 : un seul endroit, plus de listes recopiées à la main)
JAMAIS_ENVOYES = ("A_VALIDER", "REFUSE", "EXPIRE", "BLOQUE")       # aucun ordre n'est parti chez Binance
SANS_ACHAT = JAMAIS_ENVOYES + ("ANNULE",)                          # parti, mais rien acheté
VIVANTS = ("ENVOYE", "A_PROTEGER", "PROTEGE")                      # achat en cours ou Position tenue
A_SUIVRE = VIVANTS + ("A_REVENDRE",)                               # ce que suivre() regarde à chaque passage
TIENT_LA_CRYPTO = A_SUIVRE + ("NON_PROTEGE",)                      # revue n°6 (B5) : NON_PROTEGE tient aussi la crypto
_TOUS = set(TRANSITIONS) | {s for v in TRANSITIONS.values() for s in v}
assert set(SANS_ACHAT) | set(A_SUIVRE) | {"NON_PROTEGE", "FERME"} == _TOUS, "groupe de statuts incomplet"


def _passer(o, vers, **champs):
    """Fait passer l'Ordre o de son statut lu à « vers », avec ses champs, en une écriture. Refuse un passage non prévu,
    et n'écrit rien si l'Ordre a changé entre-temps. → l'Ordre mis à jour (dict)."""
    de = o["statut"]
    if vers not in TRANSITIONS.get(de, ()):
        raise ErreurOrdre(f"passage interdit {de} → {vers} (ordre {o['id']})")
    cols = "".join(f", {k}=?" for k in champs)  # noms de colonnes écrits dans ce fichier, jamais venus de l'extérieur
    cur = memoire.executer(f"update ordres set statut=?{cols} where id=? and statut=?", (vers, *champs.values(), o["id"], de))
    if cur.rowcount != 1:
        raise ErreurOrdre(f"ordre {o['id']} introuvable ou déjà passé ailleurs (attendu {de})")
    return dict(o, statut=vers, **champs)


def reglages():
    r = {"mode": "testnet", "validite_minutes": 20, "max_ordres_par_jour": 0, "montant_max_usdt": 200,
         "ecart_prix_max_pct": 0.5, "expiration_achat_heures": 24, "validation_auto_testnet": True}
    r.update(CONFIG.get("ordres") or {})
    return r


def mode_actif():
    """« testnet », « reel » ou None (désactivé / réel non autorisé par l'utilisateur lui-même)."""
    m = reglages()["mode"]
    if m == "testnet":
        return "testnet"
    if m == "reel" and os.environ.get(AUTORISATION_REEL[0]) == AUTORISATION_REEL[1]:
        return "reel"
    return None


def cles_presentes(mode):
    return bool(mode) and all(os.environ.get(v) for v in VARIABLES[mode])


# ---------- appels signés (clé jamais exposée) ----------

def _appel(methode, chemin, params, mode, ouvrir=urllib.request.urlopen):
    if mode not in ADRESSES:
        raise ErreurOrdre("mode d'ordres inconnu")
    nom_cle, nom_secret = VARIABLES[mode]
    cle, secret = os.environ.get(nom_cle), os.environ.get(nom_secret)
    if not cle or not secret:
        raise ErreurOrdre(f"clé {mode} absente (variables {nom_cle} / {nom_secret} à créer par l'utilisateur)")
    p = dict(params, timestamp=int(time.time() * 1000), recvWindow=5000)
    requete = urllib.parse.urlencode(p)
    signature = hmac.new(secret.encode(), requete.encode(), hashlib.sha256).hexdigest()
    url = f"{ADRESSES[mode]}{chemin}?{requete}&signature={signature}"
    req = urllib.request.Request(url, method=methode, headers={"X-MBX-APIKEY": cle, "user-agent": "orchestrateur-trading"})
    try:
        with ouvrir(req, timeout=20) as rep:
            return json.loads(rep.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise ErreurOrdre(f"Binance a refusé ({e.code}) : {detail}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Injoignable(f"Binance injoignable : {str(e)[:120]}") from None


def _public(chemin, params, mode, ouvrir=urllib.request.urlopen):
    url = f"{ADRESSES[mode]}{chemin}?{urllib.parse.urlencode(params)}"
    with ouvrir(urllib.request.Request(url, headers={"user-agent": "orchestrateur-trading"}), timeout=20) as rep:
        return json.loads(rep.read())


def soldes(mode, appel=_appel):
    compte = appel("GET", "/v3/account", {}, mode)
    return {b["asset"]: float(b["free"]) + float(b["locked"]) for b in compte.get("balances", [])
            if float(b["free"]) + float(b["locked"]) > 0}


# ---------- préparation et décision humaine ----------

def envoi_auto_permis(mode):
    """Envoi sans clic : TESTNET seulement (faux argent), jamais le réel, jamais pendant les tests automatiques."""
    return (mode == "testnet" and bool(reglages().get("validation_auto_testnet", True)) and cles_presentes(mode)
            and not os.environ.get("ORCHESTRATEUR_BAC_A_SABLE"))


def _quantite_dans_le_maximum(signal):
    """La taille fictive (capital 10 000) dépasse souvent le montant maximum d'un ordre : on RÉDUIT la quantité
    (arrondie vers le bas au pas de Binance) pour rester sous ce maximum. Jamais d'augmentation."""
    from decimal import ROUND_DOWN, Decimal
    q, prix = Decimal(str(signal["taille"]["quantite"])), Decimal(str(signal["entree"]["prix"]))
    maxi = Decimal(str(reglages()["montant_max_usdt"]))
    if q * prix <= maxi:
        return str(signal["taille"]["quantite"])
    try:
        from .marche import regles
        pas = regles(signal["symbole"])["pas_quantite"]
        q2 = ((maxi / prix) / pas).to_integral_value(rounding=ROUND_DOWN) * pas
    except Exception:
        return str(signal["taille"]["quantite"])  # pas lisible : l'ordre sera bloqué par le contrôle du montant
    return str(q2.normalize()) if q2 > 0 else str(signal["taille"]["quantite"])


def preparer(signal, envoi_auto=None, appel=None, prix_actuel=None):
    """Un signal d'ACHAT devient un ordre « À VALIDER ». → id ou None.
    Testnet : il est envoyé tout de suite, sans clic (choix de l'utilisateur), après les mêmes contrôles.
    Réel : rien n'est envoyé, il attend le clic de l'humain."""
    mode = mode_actif()
    if not mode or not isinstance(signal, dict) or signal.get("decision") != "ACHAT":
        return None
    oid = f"o-{signal['id'][4:]}"[:36]
    quantite = _quantite_dans_le_maximum(signal)
    memoire.executer(
        "insert or ignore into ordres (id, signal_id, cree_le, mode, symbole, sens, prix, quantite, stop, stop_limite, objectif, statut, json) "
        "values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (oid, signal["id"], iso(), mode, signal["symbole"], "ACHAT", str(signal["entree"]["prix"]), quantite,
         str(signal["stop_loss"]), str(signal.get("stop_limite") or signal["stop_loss"]), str(signal["take_profit"]), "A_VALIDER",
         json.dumps({**{k: signal.get(k) for k in ("confiance", "ratio_gain_risque", "esperance_r", "chance_estimee",
                                                   "justification", "sortie", "modele_juge", "horizon_heures")},
                     "valide_heures": (signal.get("entree") or {}).get("valide_heures")}, ensure_ascii=False)))
    evenements.emettre("ordre", id=oid, statut="A_VALIDER", symbole=signal["symbole"])
    if envoi_auto if envoi_auto is not None else envoi_auto_permis(mode):
        journal.info(f"🤖 ordre {oid} (testnet) PRÉPARÉ : envoi automatique, sans clic (faux argent)")
        try:
            valider(oid, par="auto-testnet", appel=appel or _appel, prix_actuel=prix_actuel)
        except ErreurOrdre as e:
            journal.warning(f"   ordre {oid} non envoyé : {str(e)[:200]}")
        return oid
    journal.info(f"🖐  ordre {oid} ({mode}) PRÉPARÉ : il attend ton clic « Valider » ou « Refuser » dans le tableau de contrôle"
                 + ("" if cles_presentes(mode) else " (clé absente : il ne pourra pas partir)"))
    return oid


def a_valider():
    expirer()
    return memoire.lignes("select * from ordres where statut='A_VALIDER' order by cree_le")


def expirer():
    limite = iso(maintenant() - timedelta(minutes=reglages()["validite_minutes"]))
    memoire.executer("update ordres set statut='EXPIRE', note='pas validé à temps' where statut='A_VALIDER' and cree_le < ?", (limite,))


def refuser(oid, par="humain"):
    lignes = memoire.lignes("select * from ordres where id=? and statut='A_VALIDER'", (oid,))
    if not lignes:
        raise ErreurOrdre("ordre introuvable ou déjà traité")
    _passer(lignes[0], "REFUSE", valide_par=par, valide_le=iso())
    journal.info(f"🖐  ordre {oid} REFUSÉ par l'humain")
    return "Ordre refusé."


def verifier_avant_envoi(o, prix_marche, cfg=None, envoyes_aujourdhui=0, ecarts=()):
    """Contrôles FINAUX par le code (aucune IA). → liste des problèmes (vide = on peut envoyer). Fonction pure."""
    r = cfg or reglages()
    pb = []
    try:
        prix, q, stop, obj = float(o["prix"]), float(o["quantite"]), float(o["stop"]), float(o["objectif"])
    except (TypeError, ValueError, KeyError):
        return ["ordre illisible"]
    if not (0 < stop < prix < obj):
        pb.append("niveaux incohérents (il faut stop < entrée < objectif)")
    if q <= 0:
        pb.append("quantité nulle")
    if prix * q > float(r["montant_max_usdt"]):
        pb.append(f"montant {prix * q:.2f} USDT au-dessus du maximum ({r['montant_max_usdt']})")
    if int(r.get("max_ordres_par_jour") or 0) > 0 and envoyes_aujourdhui >= int(r["max_ordres_par_jour"]):  # 0 = sans limite
        pb.append(f"déjà {envoyes_aujourdhui} ordre(s) aujourd'hui (maximum {r['max_ordres_par_jour']})")
    if not prix_marche or abs(prix_marche / prix - 1) * 100 > float(r["ecart_prix_max_pct"]):
        pb.append(f"le prix a bougé : marché {prix_marche}, ordre {prix}")
    if ecarts:
        pb.append("le compte ne concorde pas avec la comptabilité : vérifie le compte avant tout nouvel ordre")
    return pb


def valider(oid, par, appel=_appel, prix_actuel=None):  # 19/12/2026 : « par » obligatoire (plus de « humain » par défaut)
    """Appelé par le clic « Valider » de l'humain, ou (TESTNET seulement) par l'envoi automatique.
    Revérifie tout puis envoie l'achat LIMIT."""
    expirer()
    lignes = memoire.lignes("select * from ordres where id=? and statut='A_VALIDER'", (oid,))
    if not lignes:
        raise ErreurOrdre("ordre introuvable, expiré ou déjà traité")
    o = lignes[0]
    mode = mode_actif()
    if mode != o["mode"]:
        raise ErreurOrdre("le mode d'ordres a changé depuis la préparation : ordre bloqué")
    if par != "humain" and (mode != "testnet" or o["mode"] != "testnet"):  # codé en dur : le réel exige TOUJOURS le clic
        raise ErreurOrdre("argent réel : seul le clic « Valider » de l'humain peut envoyer cet ordre")
    jour = iso()[:10]
    q = ",".join("?" * len(JAMAIS_ENVOYES))
    envoyes = memoire.lignes(f"select count(*) n from ordres where valide_le like ? and statut not in ({q})",
                             (jour + "%", *JAMAIS_ENVOYES))[0]["n"]
    try:
        ecarts = comptabilite.rapprocher(soldes(mode, appel), mode)
    except ErreurOrdre as e:
        raise ErreurOrdre(f"compte illisible, ordre non envoyé : {e}") from None
    prix_marche = prix_actuel(o["symbole"]) if prix_actuel else float(_public("/v3/ticker/price", {"symbol": o["symbole"]}, mode)["price"])
    pb = verifier_avant_envoi(o, prix_marche, envoyes_aujourdhui=envoyes, ecarts=ecarts)
    if pb:
        _passer(o, "BLOQUE", note="; ".join(pb)[:300], valide_par=par, valide_le=iso())
        raise ErreurOrdre("ordre bloqué : " + "; ".join(pb))
    try:
        rep = appel("POST", "/v3/order", {"symbol": o["symbole"], "side": "BUY", "type": "LIMIT", "timeInForce": "GTC",
                                          "quantity": o["quantite"], "price": o["prix"], "newClientOrderId": oid}, mode)
    except Injoignable:
        # revue n°5 : réponse perdue. L'achat est peut-être chez Binance : on le suit par son nom (= id de l'Ordre)
        _passer(o, "ENVOYE", valide_par=par, valide_le=iso(), ref_achat=None, note="réponse de Binance perdue : vérifié au suivi")
        journal.warning(f"   ordre {oid} : réponse de Binance perdue, l'achat sera retrouvé (ou annulé) au suivi")
        return "Ordre envoyé, réponse de Binance perdue : il sera vérifié au prochain suivi."
    _passer(o, "ENVOYE", valide_par=par, valide_le=iso(), ref_achat=str(rep.get("orderId")))
    journal.info(f"✅ ordre {oid} {'VALIDÉ par l’humain' if par == 'humain' else 'envoyé automatiquement'} ({mode}) : achat {o['quantite']} {o['symbole']} à {o['prix']}")
    evenements.emettre("ordre", id=oid, statut="ENVOYE", symbole=o["symbole"])
    return f"Ordre envoyé sur {mode} (n° {rep.get('orderId')})."


# ---------- suivi : remplissage vérifié, protection OCO, sortie ----------

def prix_moyen(rep):
    try:
        q = float(rep["executedQty"])
        return float(rep["cummulativeQuoteQty"]) / q if q > 0 else None
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def prix_plausible(prix, bougie):
    """Vérification du prix rempli : il doit être dans le plus bas/plus haut de la minute où l'ordre a été rempli."""
    return bool(prix and bougie and float(bougie[3]) <= prix <= float(bougie[2]))


# 19/12/2026 : ordres encore vivants chez Binance (remplissage, protection OCO, sortie). « A_REVENDRE » = OCO annulé ou
# disparu sans vente : la revente au marché est retentée à chaque passage tant qu'elle n'a pas réussi (Testnet).
# « NON_PROTEGE » (argent réel) n'est pas suivi : aucune vente sans clic, alerte seulement.


def a_suivre(limite=None):
    """Ordres à suivre (seul endroit qui connaît leurs statuts)."""
    sql = f"select * from ordres where statut in ({','.join('?' * len(A_SUIVRE))})"
    return memoire.lignes(sql + (" limit ?" if limite else ""), A_SUIVRE + ((int(limite),) if limite else ()))


def _reparer_protections():
    """Un Ordre noté PROTEGE sans référence de Protection (ancienne version, arrêt entre deux écritures) redevient
    A_PROTEGER : la Protection est retrouvée ou posée au passage. Réparation, pas un passage normal (hors TRANSITIONS)."""
    memoire.executer("update ordres set statut='A_PROTEGER' where statut='PROTEGE' and (ref_oco is null or ref_oco in ('', 'None'))")


def demander_sortie(signal_id, raison):
    """19/12/2026 (revue n°4) : le Juge a décidé de SORTIR de la Position de ce signal. Rien n'est envoyé ici : l'Ordre est
    marqué, et le suivi s'en charge (Testnet : vente au marché ; argent réel : alerte, aucune vente sans clic). → nombre marqué."""
    q = ",".join("?" * len(VIVANTS))
    return memoire.executer(f"update ordres set sortie_demandee=? where signal_id=? and statut in ({q}) and sortie_demandee is null",
                            (raison[:200], signal_id, *VIVANTS)).rowcount


def vivant_sur(symbole=None):
    """Un Ordre qui tient (ou achète) encore cette crypto, ou None (revue n°5 : pas de 2e Ordre sur la même crypto)."""
    q = ",".join("?" * len(TIENT_LA_CRYPTO))
    l = memoire.lignes(f"select * from ordres where statut in ({q})" + (" and symbole=?" if symbole else "") + " order by cree_le limit 1",
                       (*TIENT_LA_CRYPTO, *((symbole,) if symbole else ())))
    return l[0] if l else None


def existe_pour(signal_id):
    """Vrai si un Ordre a été envoyé pour ce signal (le résultat fictif doit alors suivre ce que l'Ordre fait vraiment)."""
    q = ",".join("?" * len(SANS_ACHAT))
    return bool(memoire.lignes(f"select 1 from ordres where signal_id=? and statut not in ({q}) limit 1", (signal_id, *SANS_ACHAT)))


def suivre(appel=_appel, public=_public):
    """À appeler régulièrement : met à jour chaque ordre envoyé. Ne crée jamais d'ordre d'achat."""
    _reparer_protections()
    for o in a_suivre():
        try:
            if o.get("sortie_demandee") and not str(o["sortie_demandee"]).startswith("ALERTE") and o["statut"] in ("A_PROTEGER", "PROTEGE"):
                _sortir(o, appel, f"sortie demandée ({o['sortie_demandee']})")
            elif o["statut"] == "ENVOYE" and o.get("sortie_demandee") and not str(o["sortie_demandee"]).startswith("ALERTE"):
                _renoncer_achat(o, appel, public)
            elif o["statut"] == "ENVOYE":
                _suivre_achat(o, appel, public)
            elif o["statut"] == "A_PROTEGER":
                _proteger(o, appel)
            elif o["statut"] == "A_REVENDRE":
                _vendre_au_marche(o, appel, "revente reprise")
            else:
                _suivre_oco(o, appel)
        except Exception as e:  # 19/12/2026 : une erreur réseau sur un ordre ne bloque plus le suivi des autres
            journal.warning(f"   suivi de l'ordre {o['id']} reporté : {type(e).__name__} {str(e)[:150]}")


def _quantite_vendable(o, quantite, appel):
    """19/12/2026 (revues) : la quantité réellement détenue. Binance peut prendre ses frais dans la crypto achetée : vendre
    ou protéger la quantité commandée serait refusé (solde insuffisant). → texte arrondi vers le bas au pas de l'ordre."""
    from decimal import ROUND_DOWN, Decimal
    q = Decimal(str(quantite))
    base = o["symbole"][:-4] if o["symbole"].endswith("USDT") else None
    try:
        if base:
            libre = next((Decimal(str(b["free"])) for b in appel("GET", "/v3/account", {}, o["mode"]).get("balances", [])
                          if b.get("asset") == base), None)
            if libre is not None:
                q = min(q, max(libre, Decimal(0)))  # revue n°5 : solde nul = rien à vendre (déjà vendu ?)
    except Exception:
        pass  # solde illisible : on garde la quantité demandée (Binance refusera si elle est trop grande, et on réessaiera)
    try:  # le pas de quantité de Binance (LOT_SIZE) ; à défaut, les décimales de la quantité commandée
        from .marche import regles
        pas = Decimal(str(regles(o["symbole"])["pas_quantite"]))
    except Exception:
        pas = Decimal(1).scaleb(min(Decimal(str(o["quantite"])).as_tuple().exponent, 0))
    return format(((q / pas).to_integral_value(rounding=ROUND_DOWN) * pas).quantize(pas), "f")


def _proteger(o, appel):
    """Pose l'OCO (objectif + stop) sur un Ordre A_PROTEGER, puis le note PROTEGE avec sa référence, en une écriture.
    Si l'OCO est refusé (prix déjà sous le stop, quantité…) : Testnet → revente au marché ; argent réel → NON_PROTEGE +
    alerte (jamais de vente sans clic). Une erreur réseau laisse A_PROTEGER : retenté au passage suivant, sans doublon
    (l'OCO porte le nom de l'Ordre et on le cherche d'abord)."""
    nom = f"{o['id']}-oco"[:36]
    deja = _protection_chez_binance(o, appel)
    if deja.get("orderListId") is not None:
        if deja.get("listOrderStatus") != "ALL_DONE":
            return _passer(o, "PROTEGE", ref_oco=str(deja["orderListId"]))
        # revue n°5 : la Protection posée avant un arrêt est déjà terminée : a-t-elle vendu ?
        if _cloturer_si_vendu(dict(o, ref_oco=str(deja["orderListId"])), deja, appel):
            return None
    try:
        oco = appel("POST", "/v3/orderList/oco", {
            "symbol": o["symbole"], "side": "SELL", "quantity": _quantite_vendable(o, o["quantite"], appel),
            "listClientOrderId": nom,
            "aboveType": "LIMIT_MAKER", "abovePrice": o["objectif"],
            "belowType": "STOP_LOSS_LIMIT", "belowStopPrice": o["stop"], "belowPrice": o["stop_limite"], "belowTimeInForce": "GTC"}, o["mode"])
        if oco.get("orderListId") is None:
            raise ErreurOrdre("réponse sans référence d'OCO")
    except Injoignable:
        raise  # revue n°5 : une panne réseau n'est pas un refus → A_PROTEGER, retenté (sans doublon : OCO nommé)
    except ErreurOrdre as e:
        _sans_protection(o, appel, f"protection OCO refusée ({str(e)[:120]})")
        return None
    o = _passer(o, "PROTEGE", ref_oco=str(oco["orderListId"]))
    journal.info(f"📒 ordre {o['id']} : protection OCO posée")
    return o


def _protection_chez_binance(o, appel):
    """Revue n°6 (B3) : la Protection (OCO nommé d'après l'Ordre) telle que Binance la connaît, ou {} s'il n'y en a pas.
    Une panne réseau remonte (Injoignable) : on ne sait rien, on ne fait rien."""
    try:
        return appel("GET", "/v3/orderList", {"origClientOrderId": f"{o['id']}-oco"[:36]}, o["mode"]) or {}
    except Injoignable:
        raise
    except Exception:
        return {}  # pas d'OCO à ce nom (cas normal)


def _renoncer_achat(o, appel, public):
    """Revue n°6 (B2) : le Juge ne veut plus de cet achat encore chez Binance. Testnet : on l'annule ; si une partie a déjà
    été achetée, elle est comptée et protégée, puis vendue au passage suivant (sortie_demandee reste posée).
    Argent réel : alerte une seule fois, rien n'est annulé sans l'humain."""
    if o["mode"] != "testnet":
        memoire.executer("update ordres set sortie_demandee=? where id=?", (f"ALERTE {o['sortie_demandee']}"[:200], o["id"]))
        journal.error(f"   ⚠ ordre RÉEL {o['id']} : {o['sortie_demandee']}. Annule l'achat TOI-MÊME sur Binance si tu es d'accord.")
        evenements.emettre("alerte", texte=f"Ordre réel {o['id']} : {o['sortie_demandee']} (annulation à faire toi-même)")
        return
    try:
        appel("DELETE", "/v3/order", _id_achat(o), o["mode"])
    except Injoignable:
        raise
    except ErreurOrdre:
        pass  # déjà rempli ou déjà annulé : la lecture ci-dessous le dit
    rep = appel("GET", "/v3/order", _id_achat(o), o["mode"])
    if float(rep.get("executedQty") or 0) > 0:
        _rempli(o, rep, appel, public)
    else:
        _passer(o, "ANNULE", note=f"achat annulé : {o['sortie_demandee']}"[:200])
        journal.info(f"🚫 ordre {o['id']} : achat annulé chez Binance ({o['sortie_demandee']})")


def _sans_protection(o, appel, raison):
    if o["mode"] == "testnet":
        o = _passer(o, "A_REVENDRE", note=raison + " : revente au marché")
        journal.warning(f"   ordre {o['id']} : {raison} → revente au marché (Testnet)")
        _vendre_au_marche(o, appel, raison)
    else:
        _passer(o, "NON_PROTEGE", note=raison)
        journal.error(f"   ⚠ ordre RÉEL {o['id']} SANS PROTECTION : {raison}. À vendre ou protéger TOI-MÊME sur Binance.")
        try:
            from . import evenements
            evenements.emettre("alerte", texte=f"Ordre réel {o['id']} sans protection : {raison}")
        except Exception:
            pass


def _rempli(o, rep, appel, public):
    """Achat rempli (en tout ou en partie) : comptabilité, puis protection OCO sur la quantité détenue."""
    p = prix_moyen(rep)
    t = int(rep.get("updateTime") or time.time() * 1000)
    b = public("/v3/klines", {"symbol": o["symbole"], "interval": "1m", "startTime": t - t % 60000, "limit": 1}, o["mode"])
    verifie = prix_plausible(p, b[0] if b else None)
    signal = {"id": o["signal_id"], "symbole": o["symbole"], "execution": {"prix_verifie": verifie}}
    with memoire.transaction():  # 19/12/2026 (revue n°4) : comptabilité et statut ensemble, ou rien
        net = quantite_nette(rep, o["symbole"])  # revue n°6 (B4) : ce qui est vraiment détenu, frais pris dans la crypto déduits
        comptabilite.noter(signal, "ACHAT", p, mode=o["mode"], quantite=float(net), ref=o["ref_achat"], verifie=verifie)
        registre_signaux.noter_execution(o["signal_id"], o["mode"], p, verifie)  # le Signal sait ce que l'Ordre a vraiment fait
        o = _passer(o, "A_PROTEGER", prix_rempli=p, prix_verifie=int(verifie), rempli_le=iso(), quantite=str(net))
    journal.info(f"📒 ordre {o['id']} rempli à {p} (prix {'vérifié' if verifie else 'NON vérifié : aucune leçon ne sera tirée'})")
    _proteger(o, appel)


def quantite_nette(rep, symbole):
    """Quantité achetée moins les frais que Binance a pris dans la crypto achetée (fills[].commission). → Decimal."""
    from decimal import Decimal
    brut = Decimal(str(rep.get("executedQty") or 0))
    base = symbole[:-4] if symbole.endswith(("USDT", "USDC")) else None
    frais = sum((Decimal(str(f.get("commission") or 0)) for f in rep.get("fills") or [] if f.get("commissionAsset") == base), Decimal(0))
    return max(brut - frais, Decimal(0))


def _id_achat(o):
    """Paramètres Binance pour retrouver l'achat : son numéro, ou son nom (= id de l'Ordre) si la réponse a été perdue."""
    if o["ref_achat"] and o["ref_achat"] != "None":
        return {"symbol": o["symbole"], "orderId": o["ref_achat"]}
    return {"symbol": o["symbole"], "origClientOrderId": o["id"]}


def _suivre_achat(o, appel, public):
    try:
        rep = appel("GET", "/v3/order", _id_achat(o), o["mode"])
    except Injoignable:
        raise
    except ErreurOrdre as e:
        if "-2013" in str(e) and not (o["ref_achat"] and o["ref_achat"] != "None"):  # « ordre inconnu » : jamais arrivé
            _passer(o, "ANNULE", note="achat jamais arrivé chez Binance (réponse perdue)")
            return
        raise
    if rep.get("orderId") and not (o["ref_achat"] and o["ref_achat"] != "None"):
        memoire.executer("update ordres set ref_achat=? where id=?", (str(rep["orderId"]), o["id"]))
        o = dict(o, ref_achat=str(rep["orderId"]))
    st = rep.get("status")
    if st == "FILLED":
        _rempli(o, rep, appel, public)
    elif st in ("CANCELED", "REJECTED", "EXPIRED") and float(rep.get("executedQty") or 0) <= 0:
        _passer(o, "ANNULE", note=f"achat {st}")
    elif st in ("CANCELED", "EXPIRED"):
        _rempli(o, rep, appel, public)  # annulé après un remplissage partiel : la partie achetée est protégée
    elif maintenant() - depuis_iso(o["valide_le"]) > timedelta(hours=_validite_entree_h(o)):
        appel("DELETE", "/v3/order", _id_achat(o), o["mode"])
        # 19/12/2026 (revues) : un remplissage PARTIEL n'est plus oublié : la partie achetée est comptée et protégée
        rep = appel("GET", "/v3/order", _id_achat(o), o["mode"])
        if float(rep.get("executedQty") or 0) > 0:
            _rempli(o, rep, appel, public)
        else:
            _passer(o, "ANNULE", note="entrée jamais atteinte")


def _details(o):
    try:
        return json.loads(o["json"] or "{}") or {}
    except ValueError:
        return {}


def _validite_entree_h(o):
    """19/12/2026 : l'entrée vit aussi longtemps que celle du signal (2 h), comme dans le résultat fictif ;
    les ordres d'avant gardent le réglage « expiration_achat_heures »."""
    return float(_details(o).get("valide_heures") or reglages()["expiration_achat_heures"])


def _revente_forcee(o, appel):
    """Sortie mesurée (achat mesuré) : après sa durée, on annule l'OCO et on revend au marché, comme mesuré.
    TESTNET SEULEMENT (19/12/2026, revues) : en argent réel, aucune vente sans clic. → True si revendu."""
    from . import types_mesures
    if o["mode"] != "testnet":
        return False
    duree = types_mesures.duree_de_sortie(_details(o))
    depart = o["rempli_le"] or o["valide_le"]
    if not duree or not depart or maintenant() - depuis_iso(depart) < timedelta(hours=duree):
        return False
    return _sortir(o, appel, f"revendu après {duree:g} h (sortie mesurée)")


def _sortir(o, appel, raison):
    """Ferme la Position d'un Ordre A_PROTEGER ou PROTEGE : on annule l'OCO puis on vend au marché ce qu'on possède (spot,
    jamais à découvert). TESTNET SEULEMENT : en argent réel, une alerte une seule fois, aucune vente sans clic. → True si vendu."""
    if o["mode"] != "testnet":
        memoire.executer("update ordres set sortie_demandee=? where id=?", (f"ALERTE {raison}"[:200], o["id"]))
        journal.error(f"   ⚠ ordre RÉEL {o['id']} : {raison}. À vendre TOI-MÊME sur Binance si tu es d'accord.")
        evenements.emettre("alerte", texte=f"Ordre réel {o['id']} : {raison} (vente à faire toi-même)")
        return False
    ref = o["ref_oco"] if o["statut"] == "PROTEGE" else None
    if o["statut"] == "A_PROTEGER":  # revue n°6 (B3) : l'OCO a pu être posé sans que la réponse arrive
        deja = _protection_chez_binance(o, appel)
        if deja.get("orderListId") is not None:
            if deja.get("listOrderStatus") == "ALL_DONE":
                if _cloturer_si_vendu(dict(o, ref_oco=str(deja["orderListId"])), deja, appel):
                    return False  # la Protection avait déjà vendu
            else:
                ref = str(deja["orderListId"])
    if ref and ref != "None":
        try:
            appel("DELETE", "/v3/orderList", {"symbol": o["symbole"], "orderListId": ref}, o["mode"])
        except ErreurOrdre as e:  # l'OCO s'est peut-être exécuté entre-temps : le suivi normal le verra
            journal.warning(f"   sortie de {o['id']} reportée (OCO non annulé : {e})")
            return False
    # L'OCO est annulé : on le note AVANT de vendre, pour que la vente soit retentée si elle échoue (sinon : sans stop)
    o = _passer(o, "A_REVENDRE", note=raison[:200])
    return _vendre_au_marche(o, appel, raison)


def _vendre_au_marche(o, appel, raison):
    """Vente au marché de ce qui est détenu (Testnet seulement). Si elle échoue, l'ordre reste A_REVENDRE : retentée."""
    if o["mode"] != "testnet":
        return False
    q = _quantite_vendable(o, o["quantite"], appel)
    if float(q) <= 0:  # revue n°5 : rien sur le compte (déjà vendu ?) : on ne retente pas à l'infini, l'humain vérifie
        _passer(o, "FERME", note=f"{raison} : rien à vendre sur le compte, à vérifier (le rapprochement le signalera)")
        journal.warning(f"   ordre {o['id']} : rien à vendre sur le compte ({raison}) ; fermé, à vérifier")
        return False
    rep = appel("POST", "/v3/order", {"symbol": o["symbole"], "side": "SELL", "type": "MARKET", "quantity": q}, o["mode"])
    p = prix_moyen(rep)
    with memoire.transaction():
        comptabilite.noter({"id": o["signal_id"], "symbole": o["symbole"]}, "VENTE", p, mode=o["mode"],
                           quantite=float(rep.get("executedQty") or q), ref=str(rep.get("orderId")))
        _passer(o, "FERME", note=f"{raison} à {p}")
    journal.info(f"📒 ordre {o['id']} : {raison} à {p}")
    return True


def _cloturer_si_vendu(o, liste_oco, appel):
    """Si une jambe de la Protection a été exécutée : vente comptée et Ordre FERME, ensemble. → True si fermé."""
    for x in liste_oco.get("orders", []):
        rep = appel("GET", "/v3/order", {"symbol": o["symbole"], "orderId": x["orderId"]}, o["mode"])
        if rep.get("status") == "FILLED":
            with memoire.transaction():
                comptabilite.noter({"id": o["signal_id"], "symbole": o["symbole"]}, "VENTE", prix_moyen(rep), mode=o["mode"],
                                   quantite=float(rep["executedQty"]), ref=str(x["orderId"]))
                _passer(o, "FERME", note=f"vendu à {prix_moyen(rep)}")
            journal.info(f"📒 ordre {o['id']} fermé : vente à {prix_moyen(rep)}")
            return True
    return False


def _suivre_oco(o, appel):
    lst = appel("GET", "/v3/orderList", {"orderListId": o["ref_oco"]}, o["mode"])
    if lst.get("listOrderStatus") != "ALL_DONE":
        _revente_forcee(o, appel)
        return
    if _cloturer_si_vendu(o, lst, appel):
        return
    # 19/12/2026 (revues) : OCO terminé SANS vente (annulé ou expiré) : la position n'a plus de stop
    _sans_protection(o, appel, "protection OCO terminée sans vente")


def resume():
    return {"mode": mode_actif() or "désactivé", "cle_presente": cles_presentes(mode_actif()),
            "a_valider": memoire.lignes("select * from ordres where statut='A_VALIDER' order by cree_le"),  # lecture seule
            "recents": memoire.lignes("select id, cree_le, symbole, sens, prix, quantite, statut, note "
                                                                "from ordres order by cree_le desc limit 20")}
