"""Accès aux modèles d'IA gratuits : par OmniRoute (les clés restent dans OmniRoute), ou en direct
pour les rares fournisseurs gratuits SANS clé (voir DIRECTS).

Ce qui rend les débats plus rapides et plus solides :
- un modèle sans clé, refusé, payant ou inconnu est mis de côté quelques minutes (« disjoncteur ») :
  les débats suivants ne perdent plus de temps à le réessayer ;
- les fournisseurs limités par minute (OVHcloud sans clé : 2 appels/min par modèle) ne sont pas
  appelés au-delà de leur limite : on passe tout de suite au modèle suivant ;
- une réponse incomplète (ex. sans « confiance ») est redemandée une fois au même modèle, puis au suivant.
"""
import itertools
import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque

from . import evenements
from . import registre_appels  # 19/12/2026 (revue n°4)
from .config import CONFIG, DONNEES, journal

_appels = itertools.count(1)


class ErreurLLM(Exception):
    pass


class ReponseIncomplete(ValueError):
    """Réponse utilisable mais incomplète (ex. sans « confiance ») : on la redemande une fois au même
    modèle ; si elle revient encore incomplète, on l'accepte telle quelle (.resultat)."""

    def __init__(self, message, resultat):
        super().__init__(message)
        self.resultat = resultat


# Fournisseurs appelés en direct, SANS clé ni secret (accès public gratuit), parce qu'OmniRoute
# refuse d'enregistrer une connexion sans clé pour eux. Modèle écrit « ovh/Qwen3.8-27B ».
# OVHcloud AI Endpoints, accès anonyme : 2 requêtes par minute, par modèle et par adresse IP.
# « local/... » = modèle qui tourne sur CE PC avec Ollama (gratuit, sans quota, sans internet).
DIRECTS = {
    "ovh": "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
    "local": "http://127.0.0.1:11434/v1",
}

# Temps d'attente maximal par fournisseur (secondes). OVHcloud répond en quelques secondes ; s'il traîne,
# c'est qu'il est engorgé : mieux vaut passer au modèle suivant. Les modèles lents de NVIDIA ont droit à 300 s.
# 18/12/2026 : NVIDIA, Gemini et Z.AI plafonnés à 150 s : sous charge, un modèle bloqué faisait durer un débat 20 min
# (5 min par essai) ; mieux vaut passer vite au suivant, la liste est longue.
ATTENTE_MAX = {"ovh": 90, "local": 240, "nvidia": 150, "gemini": 150, "zai": 150}

# Disjoncteur : durée (secondes) pendant laquelle un modèle en échec est sauté sans être appelé.
PAUSE_APRES = {"sans_cle": 60 * 60, "cle_refusee": 15 * 60, "sans_credit": 6 * 3600, "modele_inconnu": 6 * 3600,
               "sature": 90, "erreur": 60}
# 18/12/2026 : un modèle saturé encore et encore est mis au repos de plus en plus longtemps (90 s, 3 min, 6 min…
# jusqu'à 2 h) ; un seul succès remet le compteur à zéro. Les pauses survivent à une relance du bot.
PAUSE_MAX = {"sature": 2 * 3600, "erreur": 30 * 60}
FICHIER_PAUSES = DONNEES / "pauses-ia.json"
_verrou = threading.Lock()
_pauses = {}                       # modèle -> (jusqu'à, statut)
_echecs = defaultdict(int)         # modèle -> échecs passagers d'affilée
_historique = defaultdict(deque)   # modèle -> instants des derniers appels (limite par minute)


def _en_pause(modele, durables_seulement=False):
    with _verrou:
        p = _pauses.get(modele)
        if not p or p[0] < time.time():
            _pauses.pop(modele, None)
            return None
        if durables_seulement and p[1] in ("sature", "erreur"):
            return None
        return p[1]


def _sauver_pauses():
    try:
        tmp = FICHIER_PAUSES.with_suffix(".tmp")
        tmp.write_text(json.dumps({m: list(v) for m, v in _pauses.items()}), encoding="utf-8")
        tmp.replace(FICHIER_PAUSES)
    except OSError:
        pass


def _charger_pauses():
    try:
        for m, (jusqu_a, statut) in json.loads(FICHIER_PAUSES.read_text(encoding="utf-8")).items():
            if jusqu_a > time.time():
                _pauses[m] = (jusqu_a, statut)
    except (OSError, ValueError, TypeError):
        pass


def mettre_en_pause(modele, statut):
    duree = PAUSE_APRES.get(statut)
    if duree:
        with _verrou:
            if statut in PAUSE_MAX:
                _echecs[modele] += 1
                duree = min(PAUSE_MAX[statut], duree * 2 ** (_echecs[modele] - 1))
            _pauses[modele] = (time.time() + duree, statut)
            _sauver_pauses()


def reussite(modele):
    """Un succès efface les échecs passés de ce modèle."""
    with _verrou:
        _echecs.pop(modele, None)


def par_sante(liste, forcer=False, role=None, **_):
    """Les modèles presque toujours en échec ces dernières heures passent au bout (l'ordre des autres est gardé).
    Définition unique : sante_ia.malades."""
    from . import sante_ia
    mal = sante_ia.malades(sante_ia.photo(forcer=forcer), liste, role)
    return [m for m in liste if m not in mal] + [m for m in liste if m in mal]

_charger_pauses()


def lever_pauses(fournisseur=None):
    """Oublie les pauses (ex. quand une nouvelle clé apparaît dans OmniRoute)."""
    with _verrou:
        for m in [m for m in _pauses if not fournisseur or m.startswith(fournisseur + "/")]:
            _pauses.pop(m, None)
            _echecs.pop(m, None)
        _sauver_pauses()


def pauses():
    with _verrou:
        maintenant = time.time()
        return {m: {"statut": s, "reste_s": round(j - maintenant)} for m, (j, s) in _pauses.items() if j > maintenant}


def _reserver(modele):
    """Vrai si on peut appeler ce modèle maintenant sans dépasser la limite par minute de son fournisseur."""
    limite = (CONFIG.get("limites_par_minute") or {}).get(modele.split("/")[0])
    if not limite:
        return True
    # 18/12/2026 : pour les fournisseurs de « limites_par_fournisseur » (ex. OVH sans clé, qui compte par adresse),
    # la limite vaut pour tous leurs modèles ensemble.
    cle = modele.split("/")[0] if modele.split("/")[0] in (CONFIG.get("limites_par_fournisseur") or []) else modele
    with _verrou:
        h = _historique[cle]
        while h and h[0] < time.time() - 60:
            h.popleft()
        if len(h) >= limite:
            return False
        h.append(time.time())
        return True


def _noter(role, modele, ok, statut, duree, tokens):
    """Compte les tokens du mois et garde une trace de chaque appel (statistiques par modèle)."""
    try:
        from . import memoire  # import tardif : memoire importe llm
        if ok:
            registre_appels.compter(modele.split("/")[0], tokens)
        registre_appels.noter_appel(role, modele, ok, statut, duree, tokens)
    except Exception:
        pass


def _post(chemin, corps, timeout=300):
    fournisseur, _, reste = str(corps.get("model", "")).partition("/")
    timeout = min(timeout, ATTENTE_MAX.get(fournisseur, timeout))
    if fournisseur in DIRECTS:
        url = DIRECTS[fournisseur] + chemin
        corps = {**corps, "model": reste}
        entetes = {"content-type": "application/json"}
    else:
        url = CONFIG["omniroute"].rstrip("/") + chemin
        entetes = {"content-type": "application/json", "authorization": "Bearer omniroute-no-auth"}
    requete = urllib.request.Request(url, data=json.dumps(corps).encode("utf-8"), headers=entetes)
    try:
        with urllib.request.urlopen(requete, timeout=timeout) as reponse:
            brut = reponse.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise ErreurLLM(f"HTTP {e.code} : {detail}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        qui = "OmniRoute" if fournisseur not in DIRECTS else ("Ollama (Mistral local)" if fournisseur == "local" else fournisseur)
        raise ErreurLLM(f"{qui} injoignable ou trop lent : {e}") from None
    try:
        return json.loads(brut)
    except ValueError:
        raise ErreurLLM(f"réponse qui n'est pas du JSON : {brut[:160]}") from None


def extraire_json(texte):
    """Trouve le premier objet JSON valide dans une réponse (avec ou sans ```json, avec ou sans <think>)."""
    t = re.sub(r"<think>.*?</think>", "", texte.strip(), flags=re.S)
    t = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", t.strip())
    try:
        d = json.loads(t)
        if isinstance(d, dict):
            return d
    except json.JSONDecodeError:
        pass
    debut = t.find("{")
    while debut != -1:
        profondeur, dans_chaine, echappe = 0, False, False
        for i in range(debut, len(t)):
            c = t[i]
            if dans_chaine:
                if echappe:
                    echappe = False
                elif c == "\\":
                    echappe = True
                elif c == '"':
                    dans_chaine = False
            elif c == '"':
                dans_chaine = True
            elif c == "{":
                profondeur += 1
            elif c == "}":
                profondeur -= 1
                if profondeur == 0:
                    try:
                        return json.loads(t[debut : i + 1])
                    except json.JSONDecodeError:
                        break
        debut = t.find("{", debut + 1)
    raise ValueError("pas de JSON valide dans la réponse")


# Si tout un niveau est indisponible, on monte d'un cran (jamais l'inverse).
ESCALADE = {"local_d_abord": ["standard"], "rapide": ["standard", "fort"], "standard": ["fort"], "fort": [], "vision_eco": ["vision"], "vision": []}


def mode_effectif(mode=None, situation="routine"):
    """Le mode réglé, ou en « auto » : économie en routine, équilibré quand ça bouge ou pour les vidéos."""
    mode = mode or CONFIG.get("mode", "equilibre")
    if mode != "auto":
        return mode
    return "economie" if situation == "routine" else "equilibre"


ROLES_DEBAT = {"haussier", "baissier", "juge"}
FAMILLES = ("gpt-oss", "qwen", "nemotron", "gemini", "glm", "llama", "mistral", "deepseek", "kimi", "command",
            "minimax", "step", "inkling", "gemma", "auto")


def famille(modele):
    """Famille d'un modèle (« ovh/gpt-oss-120b » et « groq/openai/gpt-oss-20b » → « gpt-oss »)."""
    nom = str(modele or "").lower()
    for f in FAMILLES:
        if f in nom or (f == "mistral" and "ministral" in nom):
            return f
    return nom.split("/")[0]


def modeles_pour(role, mode=None, niveau=None):
    """Liste ordonnée des modèles à essayer pour un rôle, selon le mode ou un niveau imposé."""
    niveau = niveau or CONFIG["modes"][mode_effectif(mode)][role]
    liste = list(dict.fromkeys(CONFIG["niveaux"][niveau]))
    liste = roulement(liste)
    # Chaque rôle commence à un endroit différent de la liste : haussier, baissier et juge tombent
    # ainsi chez des fournisseurs différents (débat vraiment contradictoire, quotas répartis).
    # 18/12/2026 : le décalage se fait parmi les modèles principaux seulement (lents et secours restent au bout).
    lents = set(CONFIG.get("modeles_lents", []))
    secours = set(CONFIG.get("modeles_secours", []))
    a_part = [m for m in liste if m in lents or m in secours]
    liste = [m for m in liste if m not in lents and m not in secours]
    decalage = {"baissier": len(liste) // 2, "juge": (2 * len(liste)) // 3}.get(role, 0)
    if decalage and liste:
        # 18/12/2026 : plusieurs modèles chez le même fournisseur (NVIDIA) → on avance jusqu'à un AUTRE fournisseur
        # que celui du haussier, pour que les quotas restent répartis.
        premier = liste[0].split("/")[0]
        for pas in range(len(liste)):
            if liste[(decalage + pas) % len(liste)].split("/")[0] != premier:
                decalage = (decalage + pas) % len(liste)
                break
    liste = liste[decalage:] + liste[:decalage] + a_part
    for superieur in ESCALADE.get(niveau, []):
        liste += [m for m in dict.fromkeys(CONFIG["niveaux"][superieur]) if m not in liste]
    if role in ROLES_DEBAT:
        # Étape 8 : un petit modèle local n'est jamais avocat ni juge (trop faible pour le débat).
        liste = [m for m in liste if not m.startswith("local/")]
    # Les modèles lents (plusieurs minutes par réponse) ne servent qu'en tout dernier recours.
    liste = ([m for m in liste if m not in lents and m not in secours] + [m for m in liste if m in lents and m not in secours]
             + [m for m in liste if m in secours])
    return niveau, liste


def roulement(liste, quand=None, forcer=False):
    """18/12/2026 : toutes les « roulement_minutes », le premier choix tourne d'un cran parmi les modèles principaux
    (hors lents, secours et local) : la charge se répartit et les modèles saturés se rechargent pendant que les
    autres travaillent. Désactivé pendant les tests (l'ordre doit rester celui écrit dans le test)."""
    import os
    minutes = CONFIG.get("roulement_minutes")
    if not minutes or (os.environ.get("ORCHESTRATEUR_BAC_A_SABLE") and not forcer):
        return liste
    a_part = set(CONFIG.get("modeles_lents", [])) | set(CONFIG.get("modeles_secours", []))
    principaux = [m for m in liste if m not in a_part and not m.startswith("local/")]
    if len(principaux) < 2:
        return liste
    k = int((quand or time.time()) // (minutes * 60)) % len(principaux)
    tournes = iter(principaux[k:] + principaux[:k])
    return [next(tournes) if (m not in a_part and not m.startswith("local/")) else m for m in liste]


def _corriger(texte, erreur):
    """Messages ajoutés au 2e essai : la réponse refusée (coupée) et la raison précise du refus."""
    if not texte:
        return []
    return [{"role": "assistant", "content": texte[-3000:]},
            {"role": "user", "content": f"Ta réponse est refusée : {str(erreur)[:300]}. Corrige ce point et renvoie UNIQUEMENT "
                                        "l'objet JSON complet demandé, sans texte autour."}]


def vitesse(cle, defaut=None):
    """Réglages de vitesse (config.json → « vitesse ») : temps maximal par rôle, pause entre deux tours, etc."""
    v = (CONFIG.get("vitesse") or {}).get(cle)
    return defaut if v is None else v


def place_tokens(modele, messages, max_tokens):
    """18/12/2026 : certains fournisseurs gratuits comptent question + réponse demandée dans une limite de tokens par
    minute (Groq : 8 000 ; au-delà, refus 413). Renvoie la taille de réponse à demander (réduite si besoin), ou None
    si la question seule est déjà trop longue pour ce fournisseur (on passe alors au modèle suivant)."""
    limite = (CONFIG.get("tokens_par_minute") or {}).get(str(modele).split("/")[0])
    if not limite:
        return max_tokens
    question = sum(len(str(m.get("content") or "")) for m in messages) // 3 + 200  # ~3 caractères par token, marge
    place = int(limite * 0.95) - question
    minimum = int(CONFIG.get("tokens_reponse_minimum", 1500))
    if place < minimum:
        return None
    return min(max_tokens, place)


def classer(liste, role, photo, eviter=(), preferer=None, par_vitesse=False):
    """LE Choix du modèle (revue n°3, 19/12/2026) : l'ordre final en une seule fois, à partir de l'ordre de base
    (modeles_pour : rotation et décalage par rôle) et d'une photo de la Santé des IA. Ordre des critères :
    1. malades au bout ; 2. modèles à éviter (ceux des avocats pour le juge) après tous les autres sains ;
    3. lents et secours ensuite ; 4. même fournisseur qu'un modèle évité après les autres fournisseurs ;
    5. avec par_vitesse : modèles lents POUR CE RÔLE après les rapides ; 6. sinon l'ordre de base (rotation gardée).
    Avant, un tri strict par rapidité passait après « éviter » et ramenait le plus rapide (Cohere) en tête des
    trois rôles : le juge avait le même modèle qu'un avocat dans 14 débats sur 66.
    « preferer » (modèle qui vient de répondre à l'étape précédente) passe en premier.
    19/12/2026 : pour les rôles de « vitesse.fiables_d_abord » (le juge), les modèles qui n'ont pas fait leurs preuves
    (sante_ia.fiable) passent après les fiables : le juge échouait 45 % du temps en tombant sur des IA lentes ou en panne."""
    from . import sante_ia
    mal = sante_ia.malades(photo, liste, role)
    eviter = set(eviter or ())
    four_evites = {sante_ia.fournisseur(m) for m in eviter}
    a_part = set(CONFIG.get("modeles_lents", [])) | set(CONFIG.get("modeles_secours", []))
    fiables_d_abord = role in (vitesse("fiables_d_abord") or [])
    # Recherche du 19/12/2026 : le juge est aussi choisi selon sa JUSTESSE (Verdicts notés à 72 h), plus seulement sa
    # fiabilité technique. Vide (sans effet) tant qu'aucun modèle n'a assez de Verdicts notés.
    peu_justes = set()
    if role == "juge":
        try:
            from .resultat import juges_peu_justes
            peu_justes = juges_peu_justes()
        except Exception:
            pass

    def cle(im):
        i, m = im
        return (m in mal, m in eviter, fiables_d_abord and not sante_ia.fiable(photo, m), role == "juge" and m in peu_justes,
                m in a_part, sante_ia.fournisseur(m) in four_evites,
                bool(par_vitesse) and sante_ia.lent(photo, m, role), i)
    sortie = [m for _, m in sorted(enumerate(liste), key=cle)]
    if preferer in sortie:
        sortie = [preferer] + [m for m in sortie if m != preferer]
    return sortie


def raccourcir(messages, modele):
    """Copie des messages qui tient dans la limite de tokens par minute du fournisseur, en coupant le MILIEU du plus
    long message (son début et sa fin sont gardés). None si même raccourci ça ne tient pas."""
    limite = (CONFIG.get("tokens_par_minute") or {}).get(str(modele).split("/")[0])
    if not limite:
        return None
    # 19/12/2026 : avec seulement 1 500 tokens de réponse, gpt-oss (Groq) dépensait tout à réfléchir et répondait vide :
    # on garde 3 000 tokens de place pour la réponse.
    minimum = max(int(CONFIG.get("tokens_reponse_minimum", 1500)), int(CONFIG.get("tokens_reponse_raccourci", 3000)))
    budget_car = (int(limite * 0.95) - minimum - 200) * 3  # ~3 caractères par token (même règle que place_tokens)
    total = sum(len(str(m.get("content") or "")) for m in messages)
    if total <= budget_car:
        return None
    i = max(range(len(messages)), key=lambda k: len(str(messages[k].get("content") or "")))
    texte = str(messages[i].get("content") or "")
    garder = len(texte) - (total - budget_car) - 80
    if garder < len(texte) // 4:
        return None  # il faudrait couper plus des trois quarts : le dossier ne voudrait plus rien dire
    coupe = f"\n[… dossier raccourci de {len(texte) - garder} caractères pour ce modèle …]\n"
    nouveau = texte[:garder * 2 // 3] + coupe + texte[-(garder - garder * 2 // 3):]
    return [dict(m, content=nouveau) if k == i else m for k, m in enumerate(messages)]


def discuter(role, messages, attendu_json=True, max_tokens=8000, temperature=0.4, tours=2, mode=None, niveau=None,
             eviter=(), valider=None, preferer=None, delai_max_s=None, etiquette=None):
    """Essaie les modèles prévus pour ce rôle, dans l'ordre. Renvoie (réponse, modèle utilisé).

    Un modèle saturé, refusé ou sans clé est laissé de côté tout de suite (OmniRoute a déjà réessayé
    pour nous) et mis en pause quelques minutes. Une réponse mal formée ou incomplète (voir « valider »)
    est redemandée une fois au même modèle. Si tous échouent, on refait un tour après une pause.
    « eviter » : modèles à n'utiliser qu'en dernier recours (ex. le juge évite ceux des avocats).
    « valider » : fonction (resultat, essai) qui renvoie le JSON nettoyé ; elle lève ValueError s'il est
    inutilisable, ou ReponseIncomplete s'il est utilisable mais incomplet.
    « preferer » : modèle à essayer en premier (ex. celui qui a déjà répondu à l'étape précédente).
    « delai_max_s » : temps maximal pour CE rôle, tous essais compris (un modèle lent ne bloque plus tout le débat).
    « etiquette » (revue n°7) : nom noté dans les statistiques et le journal quand il diffère du rôle qui choisit les
    modèles (avis seul du juge, juge d'appel) : la Santé des IA du rôle « juge » ne mélange plus trois usages.
    """
    nom = etiquette or role
    t0 = time.time()

    def reste():
        return None if not delai_max_s else delai_max_s - (time.time() - t0)

    erreurs, sautes = [], []
    niveau, liste = modeles_pour(role, mode, niveau)
    from . import sante_ia
    photo = sante_ia.photo()
    liste = classer(liste, role, photo, eviter=eviter, preferer=preferer,
                    par_vitesse=role in (vitesse("tri_par_rapidite") or []))
    for tour in range(tours):
        dernier_tour = tour == tours - 1
        echecs_fournisseur = defaultdict(int)  # 19/12/2026 : au plus 2 échecs par fournisseur et par tour
        for modele in liste:
            if reste() is not None and reste() < 15:
                erreurs.append(f"temps maximal du rôle atteint ({delai_max_s} s)")
                break
            pause = _en_pause(modele, durables_seulement=dernier_tour and tour > 0)
            if pause:
                sautes.append(f"{modele} ({pause})")
                continue
            if echecs_fournisseur[sante_ia.fournisseur(modele)] >= 2:
                sautes.append(f"{modele} (fournisseur déjà en échec 2 fois)")
                continue
            envoi = messages
            taille = place_tokens(modele, envoi, max_tokens)
            if taille is None and CONFIG.get("raccourcir_pour_petites_limites", True):
                # 19/12/2026 : Groq gratuit (8 000 tokens/min) était sauté à chaque débat : dossier trop long.
                # On lui envoie le dossier raccourci au milieu (début et fin gardés : consignes et format demandé).
                envoi = raccourcir(messages, modele)
                taille = place_tokens(modele, envoi, max_tokens) if envoi else None
            if taille is None:
                sautes.append(f"{modele} (question trop longue pour sa limite de tokens par minute)")
                continue
            if not _reserver(modele):
                sautes.append(f"{modele} (limite par minute)")
                continue
            correction = []  # étape 16 : au 2e essai, le modèle voit SA réponse refusée et la raison (auto-correction)
            for essai in range(2):
                taille_essai = place_tokens(modele, envoi + correction, max_tokens) if correction else taille
                if taille_essai is None:  # 19/12/2026 : la correction ferait dépasser la limite par minute (Groq)
                    sautes.append(f"{modele} (correction trop longue pour sa limite de tokens par minute)")
                    break
                texte = ""
                aid = next(_appels)
                fournisseur = modele.split("/")[0]
                debut = time.time()
                evenements.emettre("appel_debut", appel=aid, role=role, modele=modele, fournisseur=fournisseur, niveau=niveau)
                # 19/12/2026 : un modèle qui n'a pas fait ses preuves (nouveau, fragile, souvent saturé) n'a droit qu'à
                # un essai court : il peut servir quand il répond, sans bloquer le débat quand il ne répond pas.
                attente = reste()
                court = vitesse("delai_essai_peu_fiable_s")
                # revue n°7 : la règle vaut aussi sans statistiques (démarrage, tests) : rien n'a encore fait ses preuves
                if court and not sante_ia.fiable(photo, modele):
                    attente = court if attente is None else min(attente, court)
                try:
                    d = _post("/chat/completions", {
                        "model": modele, "messages": envoi + correction,
                        "max_tokens": taille_essai, "temperature": temperature,
                    }, **({"timeout": max(15, int(attente))} if attente is not None else {}))
                    texte = (d["choices"][0]["message"].get("content") or "").strip()
                    if not texte:
                        raise ValueError("réponse vide (souvent : plus assez de place après la réflexion du modèle)")
                    resultat = extraire_json(texte) if attendu_json else texte
                    usage = d.get("usage") or {}
                    if valider:
                        try:
                            resultat = valider(resultat, essai) or resultat
                        except ReponseIncomplete as e:
                            if essai == 0 and _reserver(modele):
                                correction = _corriger(texte, e)
                                duree = round(time.time() - debut, 1)
                                erreurs.append(f"{modele} : {str(e)[:120]}")
                                _noter(nom, modele, False, "reponse_incomplete", duree, usage.get("total_tokens"))
                                evenements.emettre("appel_fin", appel=aid, role=role, modele=modele, fournisseur=fournisseur,
                                                   ok=False, statut="reponse_incomplete", duree=duree, erreur=str(e)[:160])
                                continue
                            journal.info(f"   {nom} : réponse de {modele} acceptée bien qu'incomplète ({str(e)[:80]})")
                            resultat = e.resultat
                    duree = round(time.time() - debut, 1)
                    reussite(modele)
                    _noter(nom, modele, True, "ok", duree, usage.get("total_tokens"))
                    evenements.emettre("appel_fin", appel=aid, role=role, modele=modele, fournisseur=fournisseur, ok=True,
                                       statut="ok", duree=duree, tokens=usage.get("total_tokens"))
                    nb = len({e.split(" : ")[0] for e in erreurs} - {modele}) + len(sautes)  # le modèle qui a fini par répondre ne compte pas
                    journal.info(f"   {nom} [{niveau}] → {modele} en {duree:.0f} s"
                                 + (f" ({nb} modèle(s) indisponible(s) sauté(s))" if nb else ""))
                    return resultat, modele
                except ValueError as e:  # réponse reçue mais inutilisable : on redemande une fois
                    duree = round(time.time() - debut, 1)
                    erreurs.append(f"{modele} : {str(e)[:120]}")
                    _noter(nom, modele, False, "reponse_illisible", duree, None)
                    evenements.emettre("appel_fin", appel=aid, role=role, modele=modele, fournisseur=fournisseur, ok=False,
                                       statut="reponse_illisible", duree=duree, erreur=str(e)[:160])
                    # 18/12/2026 : une réponse VIDE (le modèle a tout dépensé à réfléchir) revient vide si on redemande
                    # pareil : on passe tout de suite au modèle suivant au lieu de perdre une 2e fois le même temps.
                    if not texte or essai == 1 or not _reserver(modele):
                        # revue n°7 : un modèle qui finit en réponse illisible compte dans « 2 échecs au plus par
                        # fournisseur » (avant, seules les erreurs HTTP comptaient : on insistait chez le même).
                        echecs_fournisseur[fournisseur] += 1
                        break
                    correction = _corriger(texte, e)
                    continue
                except (ErreurLLM, KeyError, IndexError, TypeError, AttributeError) as e:
                    duree = round(time.time() - debut, 1)
                    statut = evenements.statut_erreur(str(e))
                    erreurs.append(f"{modele} : {str(e)[:180]}")
                    mettre_en_pause(modele, statut)
                    echecs_fournisseur[fournisseur] += 1
                    _noter(nom, modele, False, statut, duree, None)
                    evenements.emettre("appel_fin", appel=aid, role=role, modele=modele, fournisseur=fournisseur, ok=False,
                                       statut=statut, duree=duree, erreur=str(e)[:200])
                    break
        if reste() is not None and reste() < 15:
            break
        if not dernier_tour:
            pause_s = int(vitesse("pause_entre_tours_s", 10))
            journal.info(f"   {nom} : aucun modèle disponible, nouvel essai dans {pause_s} s")
            time.sleep(pause_s)
    raise ErreurLLM(f"aucun modèle n'a répondu pour le rôle « {nom} » : "
                    + " | ".join(erreurs[-4:] or [f"tous en pause ou limités : {', '.join(sautes[:4])}"]))


def vecteurs(textes):
    """Transforme des textes en vecteurs (pour la mémoire)."""
    modele = CONFIG["modeles"]["embeddings"]
    fournisseur = modele.split("/")[0]
    aid, debut = next(_appels), time.time()
    evenements.emettre("appel_debut", appel=aid, role="archiviste", modele=modele, fournisseur=fournisseur, niveau="vecteurs")
    try:
        d = _post("/embeddings", {"model": modele, "input": textes}, timeout=120)
        donnees = sorted(d["data"], key=lambda x: x.get("index", 0))
        sortie = [item["embedding"] for item in donnees]
        if len(sortie) != len(textes):
            raise ErreurLLM(f"{len(sortie)} vecteurs reçus pour {len(textes)} textes")
    except (ErreurLLM, KeyError, TypeError) as e:
        statut = evenements.statut_erreur(str(e))
        _noter("archiviste", modele, False, statut, round(time.time() - debut, 1), None)
        evenements.emettre("appel_fin", appel=aid, role="archiviste", modele=modele, fournisseur=fournisseur, ok=False,
                           statut=statut, duree=round(time.time() - debut, 1), erreur=str(e)[:200])
        raise ErreurLLM(str(e)) from None
    jetons = (d.get("usage") or {}).get("total_tokens") or sum(len(x) for x in textes) // 4
    _noter("archiviste", modele, True, "ok", round(time.time() - debut, 1), jetons)
    evenements.emettre("appel_fin", appel=aid, role="archiviste", modele=modele, fournisseur=fournisseur, ok=True,
                       statut="ok", duree=round(time.time() - debut, 1), tokens=jetons)
    return sortie
