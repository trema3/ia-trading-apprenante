# Orchestrateur multi-agents de trading (argent fictif)

Un système de plusieurs IA gratuites qui :
- regarde des vidéos de marché (YouTube, X, Reddit, fichiers locaux) ;
- garde tout en mémoire (SQLite + index vectoriel) et apprend de ses résultats ;
- fait débattre des modèles entre eux (haussier / baissier / juge) ;
- produit des signaux précis sur le bitcoin (BTCUSDT), au format de l'API d'ordres Binance.

**Testnet (faux argent) : il envoie ses ordres tout seul ; argent réel : jamais sans toi.** Depuis le 18/12/2026, sur le Testnet Binance l'ordre part sans clic, après les contrôles (montant maximum, prix, compte), sans limite par jour. En argent réel, chaque ordre attend ton clic « Valider » dans le tableau de contrôle (codé en dur). Testnet par défaut ; le compte réel ne s'allume que si TU le décides (voir « Ordres »). Ce n'est pas un conseil en investissement.

## Les agents
| Agent | Rôle | Modèle (gratuit, via OmniRoute) |
|---|---|---|
| **Analyste vidéo** | Regarde 8 images clés et lit les sous-titres, ou écoute le son. Remplit une fiche : biais, niveaux, arguments, catalyseurs, qualité des preuves, contenu promotionnel. | Gemini 3 Flash, puis modèles de secours |
| **Mémoire** | Base `donnees/memoire.sqlite` + index `sqlite-vec`. Archive fiches, débats, signaux, résultats. Retrouve les situations ressemblantes. | `gemini-embedding-001` |
| **Avocat haussier** | Défend le meilleur dossier honnête pour acheter, puis réplique. | GPT-OSS 120B (NVIDIA), sinon Gemini |
| **Avocat baissier** | Défend le meilleur dossier pour ne pas acheter ou pour sortir, puis réplique. | Nemotron (NVIDIA), sinon Gemini |
| **Juge** | Pèse preuves, souvenirs, statistiques. Décide ACHAT, ATTENDRE (défaut) ou SORTIR. | Gemini 3 Flash |
| **Fabrique de signaux** (code, pas IA) | Applique les garde-fous et met en forme les requêtes Binance. | — |
| **Évaluateur** (code) | Vérifie avec les vrais prix ce qui s'est passé. Transforme chaque résultat en leçon et note la fiabilité de chaque source vidéo. | — |
| **Flux temps réel** | WebSocket public Binance : prix en direct, bougies 1 min, meilleur achat/vente. Mouvement brusque (1,5 % en 15 min) → débat anticipé. | — |

## S'en servir
Lanceurs `.bat` (ASCII, fins de ligne CRLF) (essayés hors de l app Claude le 12/11 : Tester, Etat du systeme, Centre de controle, Sauvegarder le projet) :

| Lanceur | Action |
|---|---|
| **Lancer l'orchestrateur.bat** | Tourne en continu. Débat toutes les 60 min (ou plus tôt si marché bouge), évaluation toutes les 15 min, sauvegarde mémoire quotidienne. Analyse aussi : liens dans `liens.txt` (un par ligne), fichiers dans `videos/a-analyser` (passent dans `videos/analysees`), capture d'écran si `"active": true` dans `config.json` (zone `[gauche, haut, droite, bas]` en pixels). |
| **Analyser une video.bat** | Analyse immédiate. Glisse un fichier dessus, ou double-clique et colle un lien, ou tape `ecran`. |
| **Etat du systeme.bat** | Affiche mémoire, derniers signaux/verdicts, taux de réussite, fiabilité des sources. |
| **Ouvrir la ville 3D.bat** | Ouvre `http://127.0.0.1:8770` dans le navigateur (accessible seulement depuis ton PC). |
| **Changer de mode.bat** | Change le mode (`economie`, `equilibre`, `qualite`, `auto`) sans redémarrer. |
| **Rejouer le passe.bat** | Refait des débats à des dates passées sans connaître la suite, compare aux vrais prix. Résultats en mémoire et rapport `rapports/rejeu-*.md`. Aucun signal écrit. |
| **Tester le systeme.bat** | Lance 74 tests automatiques (garde-fous, évaluateur, ordre modèles, réglages, mémoire, prix sans futur, débat, rejeu, serveur, absence d'envoi d'ordre). |
| **Centre de controle.bat** | Menu unique : état des 4 services, tester, rejouer, changer mode, analyser vidéo, IA locale, sauvegarde projet, rapport. |
| **Sauvegarder le projet.bat** | Zip de tout le dossier (10 derniers gardés). |
| `omniroute/Ajouter une cle.bat` | Ajoute une clé API gratuite (8 fournisseurs au choix), prise en compte immédiate. |
| `omniroute/Claude Code gratuit.bat` | Vérifie Claude Code installé et OmniRoute répondant, puis lance. |

**Démarrer sans débats auto** : `python orchestrateur.py lancer --pause` (les commandes de la ville marchent quand même).

## La ville 3D (tout voir en direct et piloter)
`http://127.0.0.1:8770` — **6 onglets** :

| Onglet | Contenu |
|---|---|
| **En direct** | Fil chronologique : chaque appel modèle, plaidoirie, verdict, signal, souvenir, résultat. |
| **Historique** | Frise par jour. Clic sur un débat → plaidoiries et verdict. |
| **Modèles** | Appels, réussite, durée, tokens, modèles en pause (7 jours). |
| **Journal** | Détail complet de tout ce qui s'est passé. |
| **Projet** | Lecture seule : rapports, signaux, journaux, réglages (liste blanche de dossiers, clés masquées). Actions sûres : lancer les tests, sauvegarder le projet (débat, évaluation, rejeu et analyse sont dans la barre du haut). |
| **Schéma** | 14 cases cliquables : architecture (vidéos → analyste → mémoire ; prix → débat → juge → signaux → évaluateur ; modèles via OmniRoute/OVH/Mistral local) avec flux en direct. |

**Ce qu'on voit (vue 3D refaite, 73 img/s sur RTX 4050, allégée sur téléphone) :**
- Centre : tour OmniRoute (tous les appels passent par elle).
- Quartier agents : Studio vidéo (dernière fiche), Tribunal (haussier/baissier/juge + bannière verdict), Bibliothèque-mémoire (bulles souvenirs), Bureau signaux (dernier signal + enveloppe par nouveau), Observatoire (évaluateur, drapeaux vert/rouge), Tour Binance (prix/bougies direct), QG Claude (superviseur, passe Opus, file « à revoir »).
- Anneau extérieur : un immeuble par fournisseur IA, un étage par modèle. Voyant toit + bandes : vert = répond, gris = clé présente, orange = saturé, rouge = clé refusée, sombre = pas de clé.
- Robots = agents. S'agitent + anneau tournant aux pieds quand ils travaillent, bulle action.
- Rayons = appels en cours : robot → OmniRoute → étage modèle. Vert si réponse, sinon couleur erreur.
- Ciel, 2 avenues avec marquage, 68 lampadaires, fenêtres éclairées (instances), toits/antennes, lueur (bloom), infobulles au survol.

**Actions possibles (haut de page) :** changer mode, lancer débat, analyser lien/écran, lancer évaluation, pause débats auto, activer « Visite » (caméra qui tourne).  
**Clic bâtiment/robot :** détails + actions (chercher souvenir, voir JSON signal, couper/activer capture écran).

## Les modes (pour consommer moins)
Choisis dans `config.json` (`"mode"`) ou via **Changer de mode.bat**.

| Mode | Analyste | Avocats | Juge |
|---|---|---|---|
| **economie** | Gemini Flash-Lite d'abord | Rapides (Groq GPT-OSS 20B, Qwen, Mistral Small…) | Moyens |
| **equilibre** | Gemini 3 Flash | Moyens (GPT-OSS 120B, Mistral Medium…) | Forts |
| **qualite** | Gemini 3 Flash | Forts (Mistral Large, DeepSeek, GLM…) | Forts |
| **auto** (défaut) | Comme équilibré | Économie en routine, équilibré si marché bouge fort | **Juge d'appel fort avant tout signal d'achat** |

- Listes modèles dans `config.json` → `niveaux`.
- Si tout un niveau indisponible → monte d'un cran (jamais l'inverse).
- Haussier et baissier commencent chez fournisseurs différents (débat vraiment contradictoire).
- Modèle sans clé = sauté en une fraction de seconde.

## Les signaux
Chaque signal écrit en 3 endroits :
- `signaux/AAAA-MM-JJ/<id>.json`
- `signaux/dernier-signal.json`
- `signaux/flux-signaux.jsonl` (une ligne par signal, lisible par autre programme)

**Signal d'achat contient :**
- Entrée (LIMIT, valable 2 h), stop, objectif, ratio gain/risque, taille, risque USDT.
- Raisons du juge.
- `api_binance` : requêtes prêtes **non signées** :
  1. `POST /api/v3/order` (achat LIMIT)
  2. `POST /api/v3/orderList/oco` (objectif + stop, après achat)
  3. Annulation si achat non exécuté à temps.

**Garde-fous imposés par le code (quoi que dise l'IA) :**
- Marché au comptant seulement (pas de levier, pas de vente à découvert).
- Stop entre 0,5 et 3 ATR.
- Gain visé ≥ 1,5 × risque.
- 1 % capital fictif risqué max, position ≤ 25 %.
- Un seul achat ouvert à la fois.
- Confiance juge ≥ 0,6.
- **Vérification après arrondis** (objectif ne dépasse pas son plafond).
- Si juge dit « sortir » pendant qu'un achat attend → achat annulé.

Tout se règle dans `config.json`.

## L'apprentissage continu (mémoire classée, depuis le 17/12/2026)
1. Chaque fiche vidéo, débat et signal devient un **souvenir** rangé dans un tiroir :
   - **exceptionnel** (vidéos) : s'efface en ~2 semaines s'il ne sert pas ;
   - **situationnel** (débats, leçons) : ~3 mois, étiqueté avec le **régime du marché** (haussier, baissier, plat, transition) ;
   - **durable** : un souvenir cité 3 fois et plus souvent juste que faux y monte (~1 an).
2. Avant chaque débat, 5 souvenirs sont choisis : récents + ressemblants + souvent justes ; un souvenir d'un autre régime compte moins ; 1 sur 5 est tiré au sort parmi les peu utilisés (exploration).
3. Les avocats et le juge citent les **numéros** des souvenirs utilisés. Le **vrai prix** les note ensuite : « juste » = le signal a fait **mieux qu'acheter et garder**, frais compris. Aucune IA ne note ni ne réécrit un souvenir.
4. Un souvenir souvent faux ou trop vieux est **archivé** (jamais effacé). Tri chaque nuit ; lisible dans `donnees/memoire-du-bot.md`.
5. **Règles apprises** : après au moins 3 signaux semblables (même sens, régime, force de tendance) et 60 % de réussite, une observation est donnée au juge ; elle est retirée si les faits la contredisent. Idée reprise de qrak/LLM_trader (licence MIT), code réécrit.
6. **Sources vidéo** : chaque chaîne a un **poids** tiré vers la moyenne de toutes les chaînes (une chaîne jugée 1 fois ne vaut ni 0 ni 100 %). Sous 0,35 : « source peu fiable ». Publicité repérée par le code : importance ÷ 2, publicité **non déclarée** : ÷ 4. Une prédiction sans échéance est une opinion, jamais notée.

Les modèles ne sont pas réentraînés : c'est leur mémoire qui s'enrichit.

## Le débat (depuis le 17/12/2026)
- Les deux avocats viennent de **familles de modèles différentes** ; un petit modèle local n'est jamais avocat ni juge.
- Le juge donne d'abord un **avis seul** (sans plaidoiries), puis son verdict après le débat : on mesure ainsi ce que le débat apporte.
- L'ordre haussier/baissier présenté au juge est **tiré au hasard** ; même longueur maximum pour les deux avocats ; on ne change d'avis que sur une preuve citée.
- Alerte si le bot dit « attendre » plus de 90 % du temps sur 50 débats (les garde-fous ne bougent pas).

## L'évaluation honnête (« Etat du systeme » et l'Observatoire de la ville)
- Seuil choisi par toi : **100 signaux terminés et 6 mois**, gain net > 0, perte max ≤ 10 %, ≥ 45 % de gagnants ; **en plus** : Sharpe probabiliste (PSR) ≥ 95 % et PSR dégonflé par le nombre de réglages essayés ≥ 95 %.
- Le bot est comparé, sur la même période et avec les mêmes frais (0,1 % + 0,05 % de glissement par côté), à **acheter et garder le BTC** et à une **règle EMA 20/50**. Verdict « mieux / pas de différence prouvée / moins bien » seulement si deux tests statistiques sont d'accord ; « indicatif » avant 180 jours (« pas de différence prouvée » est alors normal).
- Seuls les signaux créés **après le 17/12/2026** comptent (les modèles n'ont pas pu mémoriser la suite) ; les **rejeux du passé ne comptent jamais**.
- Chaque changement de réglage ou de consigne qui touche la décision est compté comme un **essai**.

## Deuxième chantier (18/12/2026, étapes 13 à 20, idées reprises de qrak/LLM_trader, licence MIT)
- **Actualités** : 6 sites crypto (flux RSS gratuits) + Reddit, texte mis en quarantaine, doublons fusionnés, archive, effet réel sur le prix 24 h après ; CoinGecko, DeFiLlama, indice Peur et avidité. Une IA gratuite (« analyste des news ») juge quelques articles par tour.
- **Indicateurs** (1 h, 4 h, jour) : RSI, RMI, MACD, PPO, Bollinger, Keltner, Donchian, Chandelier, squeeze TTM, choppiness, Ichimoku, OBV, MFI, CMF, ADX ; supports/résistances ; divergences ; figures notées ; accord des unités de temps.
- **Marché** : carnet d'ordres, transactions en direct, 5 cryptos (BTC, ETH, SOL, XRP, BNB) débattues à tour de rôle (`symboles` dans config.json), paires mortes sautées.
- **Décision** : l'IA corrige sa réponse refusée ; gain/risque plus exigeant hors marché haussier ; espérance calculée avant chaque achat ; décisions bloquées listées ; taille du prompt limitée.
- **Mémoire** : souvenirs rappelés aussi par conditions de marché identiques ; statistiques par condition ; distance de stop apprise ; autopsie de chaque trade par une IA ; aucune leçon tirée d'un prix non vérifié.
- **Positions** : stop qui se resserre (au prix d'entrée à +1 R, puis suiveur) ; taille réduite hors marché haussier ; surveillance toutes les 5 min ; comptabilité et rapprochement avec le compte.
- **Ordres** (`systeme/ordres.py`, seul fichier autorisé à signer) : voir ci-dessous.
- **Tableau de contrôle** : http://127.0.0.1:8770/controle — ordres à valider (Valider / Refuser), comptabilité, positions, débats, décisions bloquées, actualités, temps des tâches, apprentissage.
- **Placements** : http://127.0.0.1:8770/placements — courbe du capital fictif comparée à « acheter et garder du BTC », bougies de chaque crypto avec les débats et les placements, liste de tous les placements.
- **Rapport d'erreurs automatique** : chaque erreur est rangée dans `donnees/erreurs.json` ; une erreur nouvelle ou revenue réveille Claude (tâche planifiée « Bot de trading : résoudre les erreurs », toutes les heures), qui la corrige et l'écrit dans Cerveau → « Bot de trading - Journal des erreurs ». Voir : `python orchestrateur.py erreurs`.
- **Serveur MCP en lecture seule** : `python orchestrateur.py mcp` (une IA peut lire l'état, jamais valider un ordre).
- **Apprentissage automatique** : prêt mais ÉTEINT ; il ne s'allume qu'après 300 trades, s'il bat le taux de réussite simple, et si tu mets `apprentissage.actif` à true.

## Ordres (validés par toi)
1. Crée sur Binance Testnet (https://testnet.binance.vision) une clé, SANS droit de retrait.
2. Mets-la dans deux variables d'environnement Windows : `BINANCE_TESTNET_CLE` et `BINANCE_TESTNET_SECRET` (jamais dans un fichier, jamais dans le chat).
3. Relance le bot. Quand un achat passe tous les garde-fous, il apparaît dans le tableau de contrôle : tu cliques Valider ou Refuser. Contrôles finaux : 20 min pour valider, prix à ±0,5 %, 200 USDT max, 5 ordres par jour, compte qui concorde.
4. Compte réel : seulement si TU mets `"mode": "reel"` dans le bloc `ordres` de config.json ET crées la variable `BINANCE_REEL_AUTORISE=OUI-JE-VALIDE` (+ `BINANCE_CLE` / `BINANCE_SECRET`, sans retrait, limitée à ton IP). Attends d'abord les 100 signaux / 6 mois de preuve.

## Limites à connaître
- **Quotas gratuits.** Gemini souvent saturé (503), quotas petits. Système patiente et change de modèle seul. Un débat ≈ 2–3 min, 5 appels.
- **Modèles (17/12/2026) :** Groq (si tu crées la clé gratuite) → OVH sans clé (Qwen, GPT-OSS) → NVIDIA Nemotron → Gemini → Z.ai GLM (lent). OmniRoute doit être lancé (commande `omniroute`). Les détails ci-dessous datent de novembre.
  - **Qwen et GPT-OSS marchent SANS clé** via OVHcloud (hébergeur français, direct). Limite : 2 req/min/modèle.
  - **NVIDIA** (clé active depuis 10/11/2026) :
    - Nemotron 3 Ultra : rapide (1 s), juge/secours.
    - DeepSeek V4.1 Flash & GLM 5.3 Flash : lents (2–5 min, file gratuite) → dernier secours.
    - Kimi K2.6 : refusé (404).
  - **Pour DeepSeek/GLM rapides** : ajoute clés gratuites via `omniroute/Ajouter une cle.bat` :
    - SambaNova : DeepSeek V3.1/V3.2
    - Z.ai : GLM Flash
    - DeepSeek officiel : crédits offerts
    - Groq : Qwen très rapide
  - Débat aujourd'hui : 3–10 min selon charge services gratuits.
- **Mistral n'est plus gratuit pour l'API** (vérifié 10/11/2026 : plan Free sans clé API).
- **Vie privée.** Gratuit Gemini → peut servir à Google. Ne capture pas d'écran avec infos personnelles.
- **X, Reddit, forums** via yt-dlp **sans jamais se connecter à ton compte**. Posts X exigeant connexion : télécharge toi-même → `videos/a-analyser`.
- **Résultats passés.** Bon débat ≠ bon trade. Regarde taux de réussite dans « Etat du systeme » avant de faire confiance.

## Fichiers principaux
- `orchestrateur.py` : chef d'orchestre (boucle, commandes `lancer`, `rejouer`, `tester`, `etat`).
- `systeme/` : agents (`config.py`, `valeurs.py`, `llm.py`, `memoire.py`, `marche.py`, `signaux.py`, `evaluateur.py`, `debat.py`, `rejeu.py`, `ville.py`) ; depuis le 17/12 : `regime.py` (état du marché), `souvenirs.py` (tiroirs de la mémoire), `regles.py` (règles apprises), `sources.py` (poids des chaînes, publicité), `statistiques.py` et `evaluation.py` (évaluation honnête), `coeur.py` et `surveillant.py` (24 h/24).
- `Installer le surveillant du bot.bat` : relance le bot s'il plante (tâche planifiée Windows, sans droits admin) ; `Desinstaller…` pour l'enlever.
- `docs/listes-de-controle/` : 5 listes de contrôle (licence MIT) pour relire l'évaluation.
- `donnees/memoire.sqlite` : mémoire. Copie quotidienne dans `donnees/sauvegardes/` (7 jours).
- `journaux/orchestrateur.log` : tout ce qui s'est passé (rotation 5 × 2 Mo).
- `ville/` : `index.html`, `projet.js` (onglets Projet/Schéma), `decor.js` (ciel, avenues, lampadaires, fenêtres, toits, lueur), `style.css`, `ville.js` (la 3D et les panneaux).
- `outils/sauvegarder-projet.ps1` : zip projet (UTF-8 BOM).
- `omniroute/sauvegarder.ps1` & `ajouter-cle.ps1` : compression vérifiée (3 fichiers, base non vide), attente réponse OmniRoute 30 s max.

## Prévu (prochaines étapes validées)
1. **Poste de trading** : revoir `index.html` (états vides, confirmations, téléphone).
2. **Exécuteur automatique fictif** : lit propositions validées (seuil plus strict que garde-fous + IA locale Mistral « VALIDÉ/REFUSÉ »), passe ordres fictifs dans Poste de trading, journal strict.
3. **Boucle d'apprentissage continue** : débats/évaluation/leçons/rejeu auto, courbe fiabilité dans la ville, respect limites modèles gratuits.
4. **Multi-marchés** : crypto (Binance temps réel), actions (Yahoo/Stooq 15 min différé, Chine .SS/.SZ/.HK), petites capitalisations. Portefeuille fictif multi-marchés.
5. **Veille vidéo auto** : flux RSS YouTube (chaînes à valider avec toi).
6. **Style ville futuriste/soigné** : formes fines, verre/métal sombre, lignes lumière fines, palette bleu-cyan + alerte, textes/chiffres précis tableau de bord, détails soignés (remplace robots/gros toits colorés).
7. **Mode réel à un clic** : après le seuil de fiabilité atteint en fictif (100 signaux, 6 mois, PSR, voir plus haut). Utilisateur active mode réel, entre ses clés courtier, un clic par ordre (fiche complète prête). Courtier démo d'abord (Interactive Brokers, Kraken). Frais/écart/taxes comptés dans chaque proposition.

**Rappel :** en argent réel, aucun ordre ne part sans ton clic (en Testnet ils partent seuls) ; Testnet par défaut ; le réel demande deux réglages faits par toi seul ; la clé n'a jamais le droit de retrait.


## Rangement du 18/12/2026
La « Boucle des deux IA » (page /boucle, relais Claude ⇄ IA locale, canal Codex), l'ancien Poste de trading, les vieilles sauvegardes et les études externes ont été retirés puis effacés. Les idées encore utiles sont gardées dans le Cerveau : « Bot de trading - Idées retrouvées (18-12-2026) ».
