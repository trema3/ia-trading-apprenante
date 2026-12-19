"""ORCHESTRATEUR — pilote le système multi-agents (argent fictif, aucun ordre n'est jamais envoyé).

  python orchestrateur.py lancer               boucle continue : flux temps réel, vidéos, débats, signaux, évaluation
  python orchestrateur.py analyser <source>... analyse des vidéos (liens, fichiers, ou « ecran »)
  python orchestrateur.py cycle                un débat + signal tout de suite
  python orchestrateur.py evaluer              juge les signaux et analyses passés
  python orchestrateur.py rejouer              refait le débat à des dates passées et compare avec la suite
  python orchestrateur.py tester               lance les tests automatiques (garde-fous, évaluateur, modèles...)
  python orchestrateur.py rechercher "texte"   cherche dans la mémoire
  python orchestrateur.py etat                 résumé : mémoire, signaux, statistiques, modèles
  python orchestrateur.py mode [nom]           affiche ou change le mode

Une seule instance de « lancer » peut tourner à la fois : le port de la ville 3D (8770) sert de verrou.
"""
import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import time

from systeme import memoire, planificateur, registre_debats, registre_signaux, rythme, souvenirs
from systeme import sources, registre_appels, registre_rejeux  # 19/12/2026 (revue n°4)
from systeme.config import AVERTISSEMENTS_CONFIG, CONFIG, LIENS, RACINE, VIDEOS_A_ANALYSER, VIDEOS_ANALYSEES, journal
from systeme.llm import ErreurLLM
from systeme.video import EXTENSIONS_VIDEO, ErreurVideo, VideoPasPrete


def prix_actuel(flux=None):
    if flux and flux.prix:
        return flux.prix
    from systeme.marche import bougies
    return bougies(CONFIG["symbole"], "1m", 1)[-1]["c"]


def analyser_sources(sources, flux=None):
    from systeme import analyste
    resultats = []
    for src in sources:
        try:
            resultats.append(analyste.analyser(src, prix_actuel(flux)))
            if src != "ecran":
                memoire.marquer_vue(str(src), "ok")
        except VideoPasPrete as e:  # direct pas encore lisible : pas une erreur, et elle n'est pas marquée « vue »
            journal.info(f"   ⏳ {src} : {e} ; réessayée à la prochaine veille")
        except Exception as e:  # une vidéo illisible ou une panne ne doit jamais arrêter le reste
            connue = isinstance(e, (ErreurVideo, ErreurLLM))
            journal.error(f"   ✘ {src} : {'' if connue else type(e).__name__ + ' '}{str(e)[:250]}")
            if src != "ecran":
                memoire.marquer_vue(str(src), f"échec : {str(e)[:120]}")
    return resultats


def demarrer_ollama():
    """L'IA locale (Ollama) sert à la mémoire, aux actualités et au tri des vidéos. Un seul démarreur :
    celui de tout_relancer (serveur sans fenêtre, qui survit au bot)."""
    from systeme import tout_relancer
    ok = tout_relancer.demarrer_ollama(dire_=lambda texte: journal.warning(texte))
    if not ok:
        journal.warning("   IA locale (Ollama) ne démarre pas : mémoire en attente, actualités sur les IA gratuites")
    return ok


def prochaine_crypto(situation="routine"):
    """Étape 15 : plusieurs cryptos, débattues à tour de rôle (une par débat, pour ménager les quotas gratuits).
    La règle est dans planificateur.choisir_crypto ; ici, seulement les faits réels qu'elle demande."""
    import os
    from datetime import datetime, timedelta, timezone
    from systeme import marche, types_mesures
    from systeme.config import symboles
    regle_active = not os.environ.get("ORCHESTRATEUR_BAC_A_SABLE") and (CONFIG.get("taux_de_base") or {}).get("actif", True)
    choix = planificateur.choisir_crypto(
        situation, symboles(), CONFIG["symbole"], registre_debats.dernier_par_crypto(),
        (datetime.now(timezone.utc) - timedelta(minutes=60)).strftime("%Y-%m-%dT%H:%M"),
        type_present=types_mesures.presents if regle_active else None,
        vivante=lambda s: marche.paire_vivante(s, float(CONFIG.get("volume_min_24h_usdt", 5_000_000))))
    for s, raison in choix["sautees"]:
        journal.warning(f"   {s} sautée : {raison}")
    if choix["pourquoi"].startswith("type d'achat"):
        journal.info(f"🎯 {choix['symbole']} : {choix['pourquoi']} : débattue en priorité")
    return choix["symbole"]


def cycle(flux=None, situation="routine", symbole=None):
    """Un tour complet : photo du marché → débat → verdict → signal éventuel (voir systeme/tour_decision.py)."""
    from systeme import tour_decision
    from systeme.llm import mode_effectif
    try:
        symbole = symbole or prochaine_crypto(situation)
        mode = mode_effectif(None, situation)
    except Exception as e:
        journal.error(f"   ✘ cycle interrompu : {type(e).__name__} {str(e)[:200]}", exc_info=True)
        return None, None
    res = tour_decision.jouer(symbole, mode, flux)
    if res.erreur:
        return None, None
    return res.verdict, res.signal


def nouveaux_liens():
    """Liens de liens.txt pas encore vus. Le Bloc-notes peut ajouter un BOM ou écrire en ANSI : on lit quand même."""
    try:
        texte = LIENS.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    liens = []
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if ligne and not ligne.startswith("#") and ligne.lower().startswith("http") and ligne not in liens and not memoire.deja_vue(ligne):
            liens.append(ligne)
    return liens


def nouveaux_fichiers():
    """Vidéos déposées, sauf celles qui sont encore en cours de copie (modifiées il y a moins de 10 s)."""
    prets = []
    for f in sorted(VIDEOS_A_ANALYSER.iterdir()):
        try:
            if f.is_file() and f.suffix.lower() in EXTENSIONS_VIDEO and time.time() - f.stat().st_mtime > 10:
                prets.append(f)
        except OSError:
            pass
    return prets


def ranger_fichier(f):
    """Déplace une vidéo traitée dans videos/analysees, sans jamais écraser un fichier du même nom."""
    cible = VIDEOS_ANALYSEES / f.name
    n = 1
    while cible.exists():
        cible = VIDEOS_ANALYSEES / f"{f.stem} ({n}){f.suffix}"
        n += 1
    shutil.move(str(f), cible)
    return cible


async def boucle(pause=False, navigateur=True):
    import webbrowser

    from systeme import config, evaluateur, evenements, rejeu, ville
    from systeme.marche import FluxTempsReel

    # 0. Une seule instance : le port de la ville sert de verrou.
    try:
        serveur = ville.ouvrir()
    except OSError:
        adresse = f"http://127.0.0.1:{ville.PORT}"
        if ville.repond():
            print(f"\nL'orchestrateur tourne déjà (une seule instance à la fois). J'ouvre la ville : {adresse}")
            if navigateur:
                webbrowser.open(adresse)
            return 0
        print(f"\nLe port {ville.PORT} est pris par un autre programme : l'orchestrateur ne peut pas démarrer.\n"
              "Ferme ce programme (ou redémarre le PC), puis relance.")
        return 1

    journal.addHandler(evenements.RelaisJournal())
    flux = FluxTempsReel(CONFIG["symbole"])
    from systeme.config import symboles as liste_symboles
    from systeme.marche import Sentinelle
    sentinelle = Sentinelle(liste_symboles())
    tache_flux = asyncio.create_task(flux.tourner())
    tache_flux.add_done_callback(lambda t: None if t.cancelled() or not t.exception() else
                                 journal.error(f"   le flux temps réel s'est arrêté : {t.exception()}"))
    dernier_cycle = 0.0
    # Étape 4 (17/12/2026) : redémarrage sans doublon, anti-veille, battement de cœur.
    from systeme import coeur
    try:  # revue n°5 : la table des débats est lue par son registre
        age = registre_debats.age_dernier_s(time.time())
    except Exception:
        age = None
    if age is not None and age < 3600:
        # Dernier débat il y a moins d'une heure : on attend la suite normale au lieu d'en relancer un tout de suite.
        dernier_cycle = time.time() - age
        journal.info(f"   redémarrage : dernier débat il y a {int(age // 60)} min, pas de nouveau débat immédiat")
    try:  # étape 9 : tout changement de réglage ou de consigne qui touche la décision compte comme un essai
        from systeme import evaluation
        journal.info(f"   essais comptés (Sharpe dégonflé) : {evaluation.noter_essai_si_change()}")
    except Exception as e:
        journal.warning(f"   compteur d'essais indisponible : {type(e).__name__}")
    demarrer_ollama()
    if coeur.anti_veille(True):
        journal.info("   veille automatique de Windows bloquée tant que l'orchestrateur tourne")

    async def battement():
        """Étape 11 : le cœur bat dans sa propre tâche, toutes les 30 s, même pendant un débat de plusieurs minutes
        (avant, il n'était écrit qu'entre deux tâches : le surveillant aurait cru le bot planté). S'il se tait,
        c'est que tout le processus est bloqué : c'est exactement ce que le surveillant doit voir."""
        alerte_wal = False
        while True:
            try:
                c = await asyncio.to_thread(coeur.ecrire, "pause" if rythme.en_pause() else "marche", flux.dernier_message, flux.prix,
                                            bot=rythme.exporter())
                if c["wal_mo"] > CONFIG.get("alerte_wal_mo", 200) and not alerte_wal:
                    alerte_wal = True
                    journal.warning(f"   le journal de la base (.db-wal) pèse {c['wal_mo']} Mo : à surveiller")
                    evenements.emettre("alerte", texte=f"Base de données : .db-wal à {c['wal_mo']} Mo")
            except OSError as e:
                journal.warning(f"   cœur non écrit : {e}")
            await asyncio.sleep(30)

    tache_coeur = asyncio.create_task(battement())
    rythme.mettre_en_pause(pause)
    adresse = ville.demarrer(flux, serveur)
    if navigateur:
        webbrowser.open(adresse)
    journal.info("🚀 orchestrateur lancé — Testnet : ordres envoyés seuls (faux argent) ; argent réel : chaque ordre attend ton clic. Ctrl+C pour arrêter.")
    journal.info(f"   débat toutes les {CONFIG['cycle_minutes']} min, ou plus tôt si {CONFIG['symbole']} bouge de "
                 f"{CONFIG['declencheur_mouvement_pct']} % en {CONFIG['declencheur_fenetre_minutes']} min"
                 + (" — débats automatiques EN PAUSE" if pause else ""))
    for a in AVERTISSEMENTS_CONFIG:
        evenements.emettre("alerte", texte=f"Réglage corrigé : {a}")
    if CONFIG["capture_ecran"]["active"]:
        journal.info(f"   capture de l'écran toutes les {CONFIG['capture_ecran']['minutes']} min "
                     f"(zone : {CONFIG['capture_ecran']['zone'] or 'écran entier'})")

    async def occupe(texte, fonction, *args):
        """Fait une tâche à la fois. Quoi qu'il arrive dans la tâche, la boucle continue."""
        rythme.occuper(texte)
        evenements.agent("chef", "travaille", texte)
        evenements.emettre("orchestrateur", occupe=texte)
        debut_tache = time.time()
        try:
            return await asyncio.to_thread(fonction, *args)
        except Exception as e:
            journal.error(f"   ✘ « {texte} » a échoué : {type(e).__name__} {str(e)[:200]}")
            evenements.emettre("alerte", texte=f"{texte} : échec ({type(e).__name__})")
            return None
        finally:
            try:  # étape 20 : mesure du temps de chaque tâche (tableau de contrôle)
                from systeme import controle
                controle.mesurer(texte, time.time() - debut_tache)
            except Exception:
                pass
            rythme.occuper(None)
            evenements.agent("chef", "repos", "Attend la prochaine tâche")
            evenements.emettre("orchestrateur", occupe=None)

    # 19/12/2026 (revue n°4) : chaque tâche périodique est une ligne du Calendrier (systeme/taches.py), qui décide qui
    # tourne et applique la même règle d'échec à toutes. Ici ne reste que CE QUE fait chaque tâche.
    from systeme import actualites, llm, ordres, propositions, sante_ia, souvenirs, taches, veille
    etat = {"jour": ""}
    rythme.marquer_tour(dernier_cycle)  # revue n°8 : l'état du rythme ne s'écrit que par les verbes de rythme

    async def commandes(_):
        """0. Commandes envoyées depuis la ville 3D (prioritaires)."""
        while not ville.COMMANDES.empty():
            commande, arg = ville.COMMANDES.get_nowait()
            if commande == "cycle":
                rythme.marquer_tour()
                await occupe("Débat demandé depuis la ville", cycle, flux, "mouvement")
            elif commande == "analyser":
                await occupe(f"Analyse demandée : {arg[:60]}", analyser_sources, [arg], flux)
            elif commande == "evaluer":
                await occupe("Évaluation demandée", evaluateur.evaluer)
            elif commande == "rejouer":
                await occupe(f"Rejeu du passé ({arg[1]} date(s) sur {arg[0]} jour(s))", rejeu.rejouer, arg[0], arg[1], CONFIG["rejeu"]["mode"])

    async def reglages_disque(_):
        """1. Réglages changés sur le disque (ex. « Changer de mode.bat ») : pris en compte sans redémarrer."""
        if config.recharger_si_modifie():
            journal.info(f"🎛  config.json a changé : réglages rechargés (mode {CONFIG['mode']})")
            evenements.emettre("mode", mode=CONFIG["mode"])

    async def videos_deposees(_):
        """2. Vidéos : liens.txt puis dossier videos/a-analyser."""
        for lien in nouveaux_liens():
            await occupe(f"Analyse du lien : {lien[:60]}", analyser_sources, [lien], flux)
        for f in nouveaux_fichiers():
            await occupe(f"Analyse du fichier : {f.name[:60]}", analyser_sources, [str(f)], flux)
            try:
                ranger_fichier(f)
            except OSError as e:
                journal.warning(f"   {f.name} n'a pas pu être rangé ({e}) : il sera ignoré")
                memoire.marquer_vue(str(f), "non rangé")

    async def veille_video(_):
        """2 bis. Dernières vidéos des chaînes validées par l'utilisateur (flux RSS gratuits de YouTube)."""
        for v in await asyncio.to_thread(veille.a_analyser):
            await occupe(f"Nouvelle vidéo de {v['nom']} : {v['titre'][:50]}", analyser_sources, [v["lien"]], flux)

    async def lire_actualites(_):
        """2 ter. Actualités RSS + Peur et avidité, puis une IA gratuite juge quelques articles."""
        nouveaux, pannes = await asyncio.to_thread(actualites.relever_tout)
        journal.info(f"📰 actualités : {nouveaux} nouvel(s) article(s)" + (f" ; flux muets : {', '.join(pannes)}" if pannes else ""))
        await occupe("Lecture des actualités", actualites.analyser, llm.discuter)
        await asyncio.to_thread(actualites.noter_effets, actualites.prix_a)

    async def capture_ecran(_):
        await occupe("Capture et analyse de mon graphique", analyser_sources, ["ecran"], flux)

    async def noter_verdicts(maintenant):
        """Recherche du 19/12/2026 : chaque Verdict (ATTENDRE compris) est noté par son résultat réel à 72 h."""
        from systeme import resultat
        await asyncio.to_thread(resultat.noter_en_attente)

    async def evaluation(maintenant):
        """3. Évaluation des résultats (apprentissage), alerte Santé des IA, Propositions en arrière-plan."""
        await occupe("Évaluation des résultats", evaluateur.evaluer)
        try:
            alerte = sante_ia.alerte_du_moment()  # même calcul que le tableau (pauses comprises)
            if sante_ia.a_signaler(alerte, maintenant):
                journal.warning(f"   ⚠ IA : {alerte}")
                evenements.emettre("alerte", texte=f"IA : {alerte}")
        except Exception as e:  # revue n°5 : une Santé des IA illisible ne saute plus les Propositions
            journal.debug(f"   santé des IA illisible : {e}")
        propositions.lancer_passe()  # IA locale lente : la boucle ne l'attend pas (une seule passe à la fois)

    async def surveillance(_):
        """3 bis. Surveillance rapprochée des positions (stop resserré, sorties), sans IA."""
        await asyncio.to_thread(evaluateur.evaluer_signaux)

    async def suivi_ordres(_):
        """3 ter. Suivi des ordres (remplissage vérifié, protection OCO, sortie)."""
        await asyncio.to_thread(ordres.suivre)

    async def sauvegarde(_):
        """4. Sauvegarde quotidienne de la mémoire (7 derniers jours), puis tri de nuit de la mémoire classée."""
        etat["jour"] = time.strftime("%Y-%m-%d")
        try:
            journal.info(f"💾 mémoire sauvegardée : {memoire.sauvegarder().name}")
        except Exception as e:
            journal.warning(f"   sauvegarde de la mémoire impossible : {str(e)[:150]}")
        souvenirs.tri_de_nuit()

    async def releve_prix(_):
        """Toutes les cryptos suivies sont surveillées (un relevé toutes les 30 s), pas seulement le BTC."""
        await asyncio.to_thread(sentinelle.relever)

    async def debat(maintenant):
        """5. Débat : à l'heure prévue, ou plus tôt si le marché bouge fort (sauf si en pause)."""
        mouvement = flux.variation_sur(CONFIG["declencheur_fenetre_minutes"])
        autre, variation_autre = sentinelle.plus_fort(CONFIG["declencheur_fenetre_minutes"], sauf=(CONFIG["symbole"],))
        tour = rythme.decider(maintenant, mouvement, autre, variation_autre)  # revue n°7 : le Rythme décide et note
        if not tour:
            return
        if tour["anticipe"]:
            texte = f"{tour['symbole']} : mouvement de {tour['mouvement']:+.2f} % en {CONFIG['declencheur_fenetre_minutes']} min"
            journal.info(f"⚡ {texte} : débat anticipé")
            evenements.emettre("alerte", texte=texte)
        await occupe("Débat " + (f"anticipé ({tour['symbole']} bouge)" if tour["anticipe"] else "de routine"),
                     cycle, flux, tour["situation"], tour["symbole"])

    actu = lambda: CONFIG.get("actualites") or {}  # noqa: E731
    calendrier = taches.Calendrier([
        taches.Tache("commandes de la ville", 0, commandes),
        taches.Tache("relecture des réglages", 5, reglages_disque),
        taches.Tache("vidéos déposées", 30, videos_deposees),
        taches.Tache("veille vidéo", lambda: veille.reglages()["minutes"] * 60, veille_video, quand=lambda: veille.reglages()["actif"]),
        taches.Tache("actualités", lambda: actu().get("minutes", 30) * 60, lire_actualites, quand=lambda: actu().get("actif", True)),
        taches.Tache("capture d'écran", lambda: CONFIG["capture_ecran"]["minutes"] * 60, capture_ecran,
                     quand=lambda: CONFIG["capture_ecran"]["active"] and not rythme.en_pause()),
        taches.Tache("évaluation", lambda: CONFIG["evaluation_minutes"] * 60, evaluation),
        taches.Tache("surveillance des positions", lambda: CONFIG.get("surveillance_sorties_minutes", 5) * 60, surveillance,
                     quand=registre_signaux.quelque_chose_a_suivre),
        taches.Tache("suivi des ordres", 60, suivi_ordres, quand=lambda: bool(ordres.a_suivre(limite=1))),
        taches.Tache("sauvegarde du jour", 0, sauvegarde, quand=lambda: etat["jour"] != time.strftime("%Y-%m-%d")),
        taches.Tache("relevé des prix", 30, releve_prix, discret=True),
        taches.Tache("résultat des Verdicts", 600, noter_verdicts, discret=True),
        taches.Tache("débat", 0, debat),
    ])

    try:
        while True:
            await calendrier.tic(time.time())
            await asyncio.sleep(2)
    finally:
        tache_flux.cancel()
        tache_coeur.cancel()
        coeur.anti_veille(False)
        erreur = sys.exc_info()[1]
        voulu = erreur is None or isinstance(erreur, (KeyboardInterrupt, asyncio.CancelledError, SystemExit))
        if not voulu:
            journal.error(f"   ✘ PLANTAGE du bot : {type(erreur).__name__} {str(erreur)[:200]}")
        try:
            # « arrete » = arrêt voulu (Ctrl+C, fermeture) : le surveillant ne relance pas ; « plante » : il relance.
            coeur.ecrire("arrete" if voulu else "plante", flux.dernier_message, flux.prix)
        except OSError:
            pass


def changer_mode(nom=None):
    """Affiche ou change le mode (economie, equilibre, qualite, auto) dans config.json."""
    from systeme.config import ecrire_config
    from systeme.llm import modeles_pour
    if nom:
        ecrire_config(mode=nom)
        print(f"Mode réglé sur : {nom} (si l'orchestrateur tourne, il le prend en compte en quelques secondes)")
    print(f"\nMode actuel : {CONFIG['mode']}")
    exemples = ["economie", "equilibre", "qualite"] if CONFIG["mode"] == "auto" else [CONFIG["mode"]]
    for mode in exemples:
        print(f"\n  {mode} :")
        for role in ("analyste", "haussier", "baissier", "juge"):
            niveau, liste = modeles_pour(role, mode)
            print(f"    {role:9s} niveau {niveau:10s} → essaie d'abord : {', '.join(liste[:3])}")


def etat():
    print(f"Mode : {CONFIG['mode']}")
    for a in AVERTISSEMENTS_CONFIG:
        print(f"⚠ Réglage corrigé au chargement : {a}")
    n = memoire.tailles()
    print(f"\nMémoire : {n['analyses']} analyses vidéo, {n['debats']} débats, {n['signaux']} signaux, {n['souvenirs']} souvenirs")
    print("Statistiques des signaux :", json.dumps(registre_signaux.bilan(), ensure_ascii=False))
    print("Fiabilité des sources :", json.dumps(sources.fiabilite_sources(), ensure_ascii=False))
    from systeme import fiabilite
    print("\n" + fiabilite.resume())
    from systeme import registre_debats as _rd, souvenirs as _souv  # 19/12/2026 : plus besoin du serveur HTTP ici
    c, r = _souv.classee(), _rd.dernier_regime()
    if r:
        print(f"Régime du marché (dernier débat) : {r.get('etat')} · volatilité {r.get('volatilite')} · ADX {r.get('adx14')}")
    if c:
        print(f"Mémoire : {c['exceptionnel']} exceptionnels, {c['situationnel']} situationnels, {c['durable']} durables, "
              f"{c['archives']} archivés, {c['mis_de_cote']} mis de côté ; {len(c['regles'])} règle(s) apprise(s)")
    print("\nDerniers signaux :")
    for s in registre_signaux.recents(8):
        resultat = "" if s["resultat_r"] is None else f"{s['resultat_r']:+.2f} R"
        print(f"  {s['id']}  {s['decision']:7s} {s['statut']:15s} {resultat}")
    print("\nDerniers verdicts :")
    for d in registre_debats.recents(5):
        if not d["decision"]:
            continue
        duree = f" ({d['duree_s']:.0f} s)" if d["duree_s"] else ""
        print(f"  {d['cree_le'][:16]}  {str(d['decision']):8s} confiance {d['confiance']}{duree}  — {(d['raisons'][:1] or [''])[0][:90]}")
    stats = registre_appels.stats_modeles(7)
    if stats:
        print("\nModèles sur 7 jours (appels, réussite, durée moyenne) :")
        for m in stats[:12]:
            duree = f"{m['duree_moyenne_s']:.0f} s" if m["duree_moyenne_s"] is not None else "—"
            print(f"  {m['modele'][:44]:44s} {m['appels']:4d} appels  {m['taux_reussite_pct']:3d} %  {duree:>6s}  dernier : {m['dernier_statut']}")
    lots = registre_rejeux.lots(1)
    if lots:
        print(f"\nDernier rejeu du passé ({lots[0]['lot']}) : {lots[0]['points']} date(s), jugements {json.dumps(lots[0]['jugements'], ensure_ascii=False)}")


def tester():
    """Lance les tests automatiques (ils n'utilisent ni le réseau ni les vraies données)."""
    import os
    import shutil
    import tempfile
    # Un seul bac à sable pour toute la série, effacé à la fin (avant le 18/12/2026, chaque série laissait
    # ses dossiers « orchestrateur-tests-* » dans le dossier temporaire : plus de 3 500 au total).
    bac = tempfile.mkdtemp(prefix="orchestrateur-tests-")
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=str(RACINE),
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "ORCHESTRATEUR_BAC_A_SABLE": bac, "TMP": bac, "TEMP": bac})
    finally:
        shutil.rmtree(bac, ignore_errors=True)
    fin = (r.stderr or "").strip().splitlines()
    resume = next((l for l in reversed(fin) if l.startswith("Ran ")), "")
    if r.returncode == 0:
        print(f"✔ Tous les tests passent. {resume.replace('Ran', 'Tests lancés :').replace('tests in', 'en')}")
    else:
        print("\n".join(fin[-40:]))
        print("\n✘ Des tests échouent : ne fais pas confiance aux signaux avant correction (montre ce message à Claude).")
    return r.returncode


def main():
    p = argparse.ArgumentParser(description="Orchestrateur multi-agents (un ordre ne part que sur clic humain, Testnet par défaut)")
    sp = p.add_subparsers(dest="commande", required=True)
    lc = sp.add_parser("lancer")
    lc.add_argument("--pause", action="store_true", help="démarre avec les débats automatiques en pause")
    lc.add_argument("--sans-navigateur", action="store_true", help="n'ouvre pas la ville 3D dans le navigateur")
    a = sp.add_parser("analyser")
    a.add_argument("sources", nargs="+")
    sp.add_parser("cycle")
    sp.add_parser("evaluer")
    rj = sp.add_parser("rejouer")
    rj.add_argument("--jours", type=int, default=CONFIG["rejeu"]["jours"])
    rj.add_argument("--points", type=int, default=CONFIG["rejeu"]["points"])
    rj.add_argument("--mode", default=CONFIG["rejeu"]["mode"], choices=["economie", "equilibre", "qualite"])
    rj.add_argument("--occasions", action="store_true", help="rejouer de vraies hausses et de vrais pièges du passé (toutes les cryptos)")
    rj.add_argument("--hausses", type=int, default=4)
    rj.add_argument("--baisses", type=int, default=2)
    rj.add_argument("--symboles", nargs="*")
    sp.add_parser("tester")
    sp.add_parser("mcp", help="serveur MCP en lecture seule (étape 20)")
    r = sp.add_parser("rechercher")
    r.add_argument("texte")
    r.add_argument("-k", type=int, default=5)
    sp.add_parser("etat")
    m = sp.add_parser("mode")
    m.add_argument("nom", nargs="?", choices=["economie", "equilibre", "qualite", "auto"])
    sp.add_parser("reindexer-memoire", help="recalcule les vecteurs de tous les souvenirs (après changement de modèle)")
    er = sp.add_parser("erreurs", help="erreurs qui attendent Claude (rapport automatique)")
    em = sp.add_parser("erreur-marquer", help="Claude note sa tentative : EN_COURS, RESOLUE ou ECHEC")
    em.add_argument("signature")
    em.add_argument("statut", choices=["EN_COURS", "RESOLUE", "ECHEC"])
    em.add_argument("tentative")
    args = p.parse_args()
    from systeme import erreurs
    if args.commande not in ("tester", "mcp"):
        erreurs.brancher(journal)
    if args.commande == "reindexer-memoire":
        print(f"{souvenirs.reindexer()} souvenirs recalculés ; il en reste {souvenirs.sans_vecteur()} sans vecteur")
        return
    if args.commande == "erreurs":
        print(json.dumps({"a_traiter": erreurs.a_traiter(), "resume": erreurs.resume()}, ensure_ascii=False, indent=1))
        return
    if args.commande == "erreur-marquer":
        e = erreurs.marquer(args.signature, args.statut, args.tentative)
        print(f"{e['signature']} → {e['statut']} (niveau {e['niveau']})")
        return

    if args.commande == "mode":
        changer_mode(args.nom)
    elif args.commande == "lancer":
        try:
            sys.exit(asyncio.run(boucle(pause=args.pause, navigateur=not args.sans_navigateur)) or 0)
        except KeyboardInterrupt:
            journal.info("arrêt demandé, à bientôt")
    elif args.commande == "analyser":
        for aid, fiche in analyser_sources(args.sources):
            print(json.dumps({"fiche": aid, **{k: v for k, v in fiche.items() if not k.startswith("_")}}, ensure_ascii=False, indent=2))
    elif args.commande == "cycle":
        verdict, signal = cycle()
        if signal:
            print(json.dumps(signal, ensure_ascii=False, indent=2))
    elif args.commande == "evaluer":
        from systeme import evaluateur
        evaluateur.evaluer()
        etat()
    elif args.commande == "rejouer":
        from systeme import rejeu
        r = (rejeu.rejouer_occasions(args.symboles, args.jours, args.hausses, args.baisses, args.mode) if args.occasions
             else rejeu.rejouer(args.jours, args.points, args.mode))
        print(f"\nRésumé : {json.dumps(r['resume'], ensure_ascii=False)}\nRapport : {r['rapport']}")
    elif args.commande == "mcp":
        from systeme import mcp_serveur
        mcp_serveur.tourner()
    elif args.commande == "tester":
        sys.exit(tester())
    elif args.commande == "rechercher":
        for s in souvenirs.rechercher(args.texte, args.k):
            print(f"[{s['similarite']:.2f}] {s['type']:8s} {s['cree_le'][:16]}  {s['texte'][:200]}")
    elif args.commande == "etat":
        etat()


if __name__ == "__main__":
    main()
