"""Veille vidéo : le système reste à jour des dernières vidéos des chaînes validées par l'utilisateur.

Liste : chaines-video.json (13 chaînes validées le 12/11/2026). Flux RSS gratuits de YouTube, sans clé ni compte :
https://www.youtube.com/feeds/videos.xml?channel_id=UC...  — lu toutes les `veille_video.minutes` minutes par l'orchestrateur.
Chaque nouvelle vidéo (moins de `age_max_heures`, jamais vue) part dans l'analyse habituelle (systeme/analyste), qui la
marque « vue » : rien n'est analysé deux fois. Au plus `max_par_tour` vidéos par tour, pour respecter les IA gratuites.

Identification d'une chaîne par son nom : page de recherche de YouTube (filtre « chaînes »), premier identifiant trouvé,
puis vérification par le titre du flux. Si le titre ne ressemble pas au nom donné, la chaîne est marquée « douteuse » et
N'EST PAS suivie : jamais une autre chaîne à la place de celle que l'utilisateur a choisie.
"""
import json
import re
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .config import CONFIG, RACINE, journal

FICHIER = RACINE / "chaines-video.json"
FLUX = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
RECHERCHE = "https://www.youtube.com/results?search_query={}&sp=EgIQAg%253D%253D"  # filtre : chaînes seulement
ID_CHAINE = re.compile(r'"(?:channelId|browseId)":"(UC[\w-]{22})"')  # seulement les vrais champs, pas n'importe quel code « UC… »
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) orchestrateur-trading-veille"


def reglages():
    v = CONFIG.get("veille_video") if isinstance(CONFIG.get("veille_video"), dict) else {}
    return {"actif": bool(v.get("actif", True)), "minutes": max(10, int(v.get("minutes", 30))),
            "age_max_heures": float(v.get("age_max_heures", 48)), "max_par_tour": max(1, int(v.get("max_par_tour", 2)))}


def telecharger(url, delai=20):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


def _norme(texte):
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).split()


def ressemble(nom_donne, titre_trouve):
    """Vrai si les mots importants du nom donné se retrouvent dans le titre réel de la chaîne (fautes de frappe tolérées)."""
    mots = [m for m in _norme(re.sub(r"\(.*?\)", "", nom_donne)) if len(m) >= 3 and m not in {"pour", "les", "the", "and", "tous"}]
    titre = " ".join(_norme(titre_trouve))
    if not mots:
        return False
    proches = sum(1 for m in mots if m in titre or (len(m) >= 5 and m[:5] in titre))
    return proches >= (len(mots) if len(mots) <= 2 else (len(mots) + 1) // 2)  # 1 ou 2 mots : tous exigés


def lire_flux(channel_id, charger=telecharger):
    """Vidéos du flux RSS d'une chaîne : [{id, titre, lien, publie, chaine}], les plus récentes d'abord."""
    racine = ET.fromstring(charger(FLUX.format(channel_id)))
    chaine = (racine.findtext("{*}title", default="") or "").strip()
    videos = []
    for e in racine.findall("{*}entry"):
        vid = e.findtext("{*}videoId", default="")
        if not re.fullmatch(r"[\w-]{11}", vid or ""):
            continue
        videos.append({"id": vid, "titre": (e.findtext("{*}title", default="") or "").strip()[:200],
                       "lien": f"https://www.youtube.com/watch?v={vid}", "publie": e.findtext("{*}published", default=""),
                       "chaine": chaine})
    return chaine, sorted(videos, key=lambda v: v["publie"], reverse=True)


def identifier(nom, charger=telecharger):
    """(channel_id, titre réel, statut) pour un nom de chaîne. statut : identifiee | douteuse | introuvable."""
    page = charger(RECHERCHE.format(urllib.parse.quote(nom)))
    vus = []
    for cid in ID_CHAINE.findall(page):
        if cid not in vus:
            vus.append(cid)
        if len(vus) >= 3:
            break
    for cid in vus:  # on teste les 3 premières chaînes de la recherche, dans l'ordre
        try:
            titre, _ = lire_flux(cid, charger)
        except Exception:
            continue
        if ressemble(nom, titre):
            return cid, titre, "identifiee"
    if vus:
        try:
            titre, _ = lire_flux(vus[0], charger)
        except Exception:
            titre = None
        return vus[0], titre, "douteuse"
    return None, None, "introuvable"


def charger_liste():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"chaines": []}


def identifier_toutes(charger=telecharger):
    """Complète channel_id pour les chaînes « a_identifier » ; écrit le fichier ; renvoie le bilan."""
    doc = charger_liste()
    for c in doc.get("chaines", []):
        if c.get("statut") not in ("a_identifier", "introuvable") and c.get("channel_id"):
            continue
        try:
            cid, titre, statut = identifier(c["nom"], charger)
        except Exception as e:
            cid, titre, statut = None, None, "introuvable"
            journal.warning(f"   veille : {c['nom']} non identifiée ({str(e)[:80]})")
        c.update(channel_id=cid if statut == "identifiee" else None, candidat=cid if statut == "douteuse" else None,
                 titre_trouve=titre, statut=statut, verifie_le=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    tmp = FICHIER.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FICHIER)
    return {s: [c["nom"] for c in doc["chaines"] if c.get("statut") == s] for s in ("identifiee", "douteuse", "introuvable", "a_identifier")}


def nouvelles_videos(deja_vue, charger=telecharger, maintenant=None):
    """Vidéos récentes jamais vues des chaînes identifiées, les plus récentes d'abord. Une chaîne en panne n'arrête rien."""
    r = reglages()
    limite = (maintenant or datetime.now(timezone.utc)) - timedelta(hours=r["age_max_heures"])
    nouvelles, pannes, chaines = [], [], 0
    for c in charger_liste().get("chaines", []):
        if c.get("statut") != "identifiee" or not c.get("channel_id"):
            continue
        chaines += 1
        try:
            _, videos = lire_flux(c["channel_id"], charger)
        except Exception as e:
            pannes.append((c["nom"], str(e)[:80]))
            continue
        for v in videos:
            try:
                publie = datetime.fromisoformat(v["publie"].replace("Z", "+00:00"))
                if publie.tzinfo is None:
                    raise ValueError("date sans fuseau")
            except (ValueError, TypeError, KeyError, AttributeError):
                journal.warning(f"   veille : date de publication invalide ({c['nom']})")
                continue
            if publie >= limite and not deja_vue(v["lien"]):
                nouvelles.append({**v, "nom": c["nom"]})
    if pannes and len(pannes) == chaines:  # 18/12/2026 : YouTube en panne pour tout le monde : une seule ligne
        journal.warning(f"   veille : les {chaines} flux YouTube sont illisibles ({pannes[0][1]}) : panne de YouTube, nouvel essai au prochain tour")
    else:
        for nom, err in pannes:
            journal.warning(f"   veille : flux de {nom} illisible ({err})")
    return sorted(nouvelles, key=lambda v: v["publie"], reverse=True)


# ---------- nouvel essai des vidéos dont l'analyse a échoué (rien n'est perdu sur une panne passagère) ----------

ESSAIS = RACINE / "veille-essais.json"
ESSAIS_MAX = 3


def _essais():
    try:
        d = json.loads(ESSAIS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def noter_essai(lien):
    d = _essais()
    d[lien] = int(d.get(lien, 0)) + 1
    tmp = ESSAIS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ESSAIS)
    return d[lien]


def deja_traitee(lien, statut_de):
    """Vraie si la vidéo n'est plus à analyser : réussie, ou en échec après ESSAIS_MAX essais (pas de boucle sans fin)."""
    statut = statut_de(lien)
    if statut is None:
        return False
    if str(statut).startswith("échec"):
        return int(_essais().get(lien, 0)) >= ESSAIS_MAX
    return True


def statut_memoire(lien):
    from . import memoire
    return memoire.statut_vue(lien)


# ---------- 18/12/2026 : filtre des vidéos hors sujet AVANT l'analyse (IA locale, sur le titre seul) ----------
# Environ un tiers des vidéos des chaînes suivies ne parlent pas de crypto : les analyser usait les IA gratuites
# que les débats utilisent. En cas de doute ou si l'IA locale ne répond pas, la vidéo est analysée (rien n'est perdu).
FILTRE = ("Tu tries des vidéos YouTube pour un bot de trading de cryptomonnaies. Réponds UNIQUEMENT par un objet JSON "
          '{"pertinente": true ou false, "raison": "quelques mots"}. pertinente = la vidéo parle probablement des '
          "cryptomonnaies, du Bitcoin, de leur marché ou de ce qui les fait bouger (taux, dollar, régulation). "
          "Dans le doute, réponds true.")


def pertinente(video, discuter=None):
    """→ (vrai/faux, raison). Faux seulement si l'IA est sûre que la vidéo est hors sujet."""
    from .llm import discuter as d
    try:
        rep, _ = (discuter or d)("filtre_video", [{"role": "system", "content": FILTRE},
                                                 {"role": "user", "content": f"Chaîne : {video.get('nom', '')}\nTitre : {video.get('titre', '')}"}],
                                 max_tokens=200, temperature=0, tours=1)
        if isinstance(rep, dict) and rep.get("pertinente") is False:
            return False, str(rep.get("raison") or "hors sujet")[:120]
    except Exception:
        pass
    return True, ""


def a_analyser(discuter=None, rv=None):
    """19/12/2026 (revue n°4, sorti de la boucle) : les nouvelles vidéos à analyser ce tour-ci. Les hors-sujet sont
    écartées (et notées vues) ; au plus « max_par_tour » sont gardées, chacune comptée comme un essai (3 au plus)."""
    from . import memoire
    rv = rv or reglages()
    nouvelles = nouvelles_videos(lambda l: deja_traitee(l, statut_memoire))
    if nouvelles:
        journal.info(f"📺 veille : {len(nouvelles)} nouvelle(s) vidéo(s) ; {min(len(nouvelles), rv['max_par_tour'])} analysée(s) ce tour")
    gardees = []
    for v in nouvelles:  # le reste attend le tour suivant (limites des IA gratuites)
        if len(gardees) >= rv["max_par_tour"]:
            break
        ok, raison = pertinente(v) if discuter is None else pertinente(v, discuter)
        if not ok:
            memoire.marquer_vue(v["lien"], f"filtrée : {raison}")
            journal.info(f"   🚫 vidéo écartée sans analyse ({raison}) : {v['titre'][:60]}")
            continue
        noter_essai(v["lien"])  # une analyse en échec sera retentée, 3 fois au plus
        gardees.append(v)
    return gardees
