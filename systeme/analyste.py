"""Agent 1 — l'analyste vidéo : regarde, écoute, puis range ce que dit la vidéo dans une fiche structurée."""
import base64

from . import evenements, memoire, quarantaine, sources, souvenirs, video
from .config import CONFIG, iso, journal
from .llm import discuter, mode_effectif

CONSIGNE = """Tu es l'agent ANALYSTE VIDÉO d'un système d'analyse de marché crypto.
On te donne une vidéo (images clés, et sous-titres ou son) venant de YouTube, X, Reddit, d'un forum,
d'un fichier, ou une capture du graphique de l'utilisateur.
Ton travail : EXTRAIRE fidèlement ce que la vidéo affirme et montre, puis juger la qualité des preuves.
Tu ne donnes PAS ton propre avis de trading. Tu n'inventes aucun chiffre : si un niveau n'est pas dit ou
visible, mets null. Méfie-toi du contenu promotionnel (liens de parrainage, « groupe VIP », gains garantis,
urgence artificielle) et signale-le.

Réponds UNIQUEMENT avec ce JSON (en français) :
{
  "concerne_crypto": true/false,
  "actifs": ["BTC", ...],
  "actif_principal": "BTCUSDT" ou null,
  "biais": "haussier" | "baissier" | "neutre" | "non_applicable",
  "horizon": "intraday" | "jours" | "semaines" | "mois" | "inconnu",
  "horizon_heures": nombre ou null,
  "niveaux": {"supports": [nombres], "resistances": [nombres], "objectifs": [nombres], "invalidation": nombre ou null},
  "figures_et_indicateurs": ["..."],
  "arguments": ["argument 1 tel que présenté", "..."],
  "catalyseurs": ["événement ou actu citée", "..."],
  "elements_visuels": "ce que montrent les graphiques à l'écran",
  "confiance_auteur": 0.0 à 1.0,
  "qualite_preuves": 0.0 à 1.0,
  "signaux_promotionnels": ["..."],
  "predictions": [{"actif": "BTCUSDT", "sens": "hausse" | "baisse", "cible": nombre ou null, "echeance_heures": nombre ou null,
                   "minute_dans_la_video": "mm:ss" ou null, "condition": "si ... (ou null)"}],
  "date_estimee_du_contenu": "AAAA-MM-JJ" ou null,
  "resume": "3 à 5 phrases claires"
}
« predictions » : seulement les prédictions VÉRIFIABLES dites dans la vidéo. Sans échéance dite ou montrée, mets
echeance_heures à null : ce sera une opinion, jamais notée. N'invente jamais une échéance."""


def analyser(source, prix_actuel=None, mode=None):
    """Analyse une source (lien, fichier ou « ecran »), l'archive en mémoire, renvoie la fiche."""
    evenements.agent("analyste", "travaille", f"Prépare la vidéo : {str(source)[:80]}")
    evenements.emettre("analyse", phase="debut", source=str(source)[:300])
    try:
        aid, fiche = _analyser(source, prix_actuel, mode)
    except Exception as e:
        evenements.emettre("analyse", phase="erreur", source=str(source)[:300], erreur=str(e)[:200])
        raise
    finally:
        evenements.agent("analyste", "repos")
    evenements.emettre("analyse", phase="fin", id=aid, source=str(source)[:300], titre=fiche["_source"]["titre"][:120],
                       auteur=fiche["_source"]["auteur"], biais=fiche.get("biais"), qualite=fiche.get("qualite_preuves"),
                       promo=bool(fiche.get("signaux_promotionnels")), resume=(fiche.get("resume") or "")[:400])
    return aid, fiche


def _analyser(source, prix_actuel=None, mode=None):
    journal.info(f"🎬 analyse de : {source}")
    v = video.preparer(source)
    if v["audio_mp3"] and not v["transcription"]:  # 18/12/2026 : le son devient du texte lisible par TOUTES les IA
        v["transcription"] = video.transcrire_son(v["audio_mp3"])
        if v["transcription"]:
            journal.info(f"   son transcrit en texte ({len(v['transcription'])} caractères)")
    evenements.agent("analyste", "travaille", f"Regarde « {v['titre'][:60]} » ({len(v['images'])} images"
                     + (", sous-titres" if v["transcription"] else ", son" if v["audio_mp3"] else "") + ")")
    if not v["images"] and not v["transcription"] and not v["audio_mp3"]:
        raise video.ErreurVideo("rien d'exploitable (ni image, ni texte, ni son)")

    entete = (
        f"Type : {v['type']} | Plateforme : {v['plateforme']} | Auteur : {v['auteur'] or 'inconnu'}\n"
        f"Titre : {quarantaine.nettoyer(v['titre'], 300)[0]}\nDate de publication : {v['date'] or 'inconnue'} | Durée : {v['duree_s'] / 60:.0f} min\n"
        f"Prix actuel de {CONFIG['symbole']} au moment de l'analyse : {prix_actuel or 'inconnu'} "
        "(compare avec les niveaux cités pour savoir si la vidéo est déjà dépassée).\n"
    )
    # Étape 12 : textes écrits par des inconnus → quarantaine (idée de qrak/LLM_trader, MIT)
    suspects = 0
    if v["description"]:
        bloc, n = quarantaine.emballer(v["description"], "\nDescription / texte du post", 6000)
        entete += bloc
        suspects += n
    if v["transcription"]:
        bloc, n = quarantaine.emballer(sources.corriger_jargon(v["transcription"]), "\nSous-titres")
        entete += bloc
        suspects += n
    if suspects:
        journal.warning(f"   ⚠ {suspects} ligne(s) de la vidéo ressemblaient à des ordres donnés à l'IA : mises en quarantaine")
    elif v["audio_mp3"]:
        entete += "\nPas de sous-titres : écoute le son joint (début de la vidéo).\n"

    contenu = [{"type": "text", "text": entete}]
    for t, img in v["images"]:
        contenu.append({"type": "text", "text": f"Image à {t // 60}:{t % 60:02d}"})
        contenu.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(img).decode()}})
    if v["audio_mp3"] and not v["transcription"]:
        contenu.append({"type": "input_audio", "input_audio": {"data": base64.b64encode(v["audio_mp3"]).decode(), "format": "mp3"}})

    fiche, modele = discuter("analyste", [{"role": "system", "content": CONSIGNE}, {"role": "user", "content": contenu}],
                             mode=mode_effectif(mode, "video"))
    fiche["_modele"] = modele
    fiche["_source"] = {k: v[k] for k in ("type", "source", "titre", "auteur", "plateforme", "date", "duree_s")}
    motifs, cachee = sources.detecter_promo(v["titre"], v["description"], v["transcription"])
    fiche["_promo"] = {"motifs": motifs, "cachee": cachee,
                       "facteur": sources.facteur_promo(bool(fiche.get("signaux_promotionnels")), motifs, cachee)}

    biais = fiche.get("biais") or "non_applicable"
    from . import registre_analyses
    aid = registre_analyses.enregistrer(v, fiche, prix_actuel)
    niveaux = fiche.get("niveaux") or {}
    if biais == "non_applicable":
        # Étape 11 : vidéo hors sujet ou vide → fiche gardée, mais AUCUN souvenir (ils étaient tous identiques).
        journal.info(f"   ✔ fiche n°{aid} ({modele}) : hors sujet, pas de souvenir")
        return aid, fiche
    # Étape 7 : importance de départ = poids de la source (relatif à la moyenne) × facteur de promotion.
    poids = sources.poids_source(v["auteur"] or v["type"])
    toutes = sources.fiabilite_sources()
    m = toutes[0]["moyenne"] if toutes else 0.5
    facteur = round(min(1.5, max(0.25, poids / max(m, 0.05))) * fiche["_promo"]["facteur"], 3)
    souvenirs.ajouter_souvenir("analyse", aid, (
        f"Analyse vidéo ({v['type']}, {v['auteur'] or v['plateforme']}) : biais {biais}, horizon {fiche.get('horizon')}. "
        f"Supports {niveaux.get('supports')}, résistances {niveaux.get('resistances')}, objectifs {niveaux.get('objectifs')}. "
        f"Arguments : {'; '.join(fiche.get('arguments', [])[:6])}. Résumé : {fiche.get('resume', '')}"
    ), publie_le=memoire._date_video(v.get("date"), None), source=v["source"], facteur_depart=facteur)
    promo = " ⚠ contenu promotionnel" if fiche.get("signaux_promotionnels") else ""
    journal.info(f"   ✔ fiche n°{aid} ({modele}) : biais {biais}, qualité {fiche.get('qualite_preuves')}{promo}")
    return aid, fiche
