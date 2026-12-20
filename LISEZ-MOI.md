# Guide détaillé

Le [README](README.md) donne l'idée générale, et [l'architecture](docs/ARCHITECTURE.md) montre comment le code est organisé. Ici, je rentre dans le concret : les réglages, ce que fait chaque partie au quotidien, et les limites que j'ai rencontrées en le faisant tourner.

## Le principe en une phrase

Le bot fait débattre des IA gratuites sur une crypto, transforme le verdict en signal précis (entrée, stop, objectif, taille), le suit jusqu'au bout, puis apprend du résultat.

Les cryptos suivies sont dans `config.json` (`symboles`). Par défaut : BTC, ETH, SOL, XRP et BNB contre USDT, débattues à tour de rôle. Les paires sans volume sont sautées.

## Les rôles

| Rôle | Ce qu'il fait |
|---|---|
| Analyste vidéo | Regarde 8 images clés d'une vidéo et lit les sous-titres (ou écoute le son). Il remplit une fiche : biais, niveaux de prix, arguments, catalyseurs, qualité des preuves, contenu promotionnel ou non. |
| Analyste des actualités | Juge quelques articles par tour (petit modèle local d'abord). |
| Avocat haussier | Défend le meilleur dossier honnête pour acheter, puis répond à l'autre avocat. |
| Avocat baissier | Défend le meilleur dossier pour ne pas acheter ou pour sortir, puis répond. |
| Juge | Pèse les preuves, les souvenirs et les statistiques, et décide. Par défaut, c'est ATTENDRE. |
| Juge d'appel | Un modèle plus costaud qui refait le travail quand un juge léger veut acheter. |
| Fabrique de signaux (code) | Applique les garde-fous et prépare les requêtes Binance. |
| Évaluateur (code) | Regarde ce qui s'est vraiment passé, transforme chaque résultat en leçon et note la fiabilité de chaque source. |
| Flux temps réel (code) | Écoute le WebSocket public de Binance : prix, bougies d'une minute, carnet. Un mouvement de 1,5 % en 15 minutes déclenche un débat en avance. |

Les deux avocats viennent de familles de modèles différentes, pour que le débat soit vraiment contradictoire. Un petit modèle local n'est jamais avocat ni juge.

## Le rythme

Le bot vise un débat environ toutes les 15 minutes (`cycle_minutes`), avec au moins 10 minutes entre deux (`pause_min_entre_cycles_minutes`). Quand trop d'IA gratuites échouent, il passe en mode économie et espace les débats de routine. Un débat prend en général 2 à 10 minutes, selon la charge des services gratuits.

À côté, il évalue les signaux toutes les 15 minutes, surveille les positions toutes les 5 minutes et note les verdicts toutes les 10 minutes.

## Les modes

Le mode se choisit dans `config.json` (`"mode"`) ou avec `Changer de mode.bat`, sans redémarrer.

| Mode | Avocats | Juge | Juge d'appel |
|---|---|---|---|
| `economie` | rapides | standard | fort |
| `equilibre` | standard | forts | fort |
| `qualite` | forts | forts | fort |
| `auto` | économie en temps normal, équilibre quand le marché bouge fort | | fort avant tout achat |

Les listes de modèles de chaque niveau sont dans `config.json` (`niveaux`). Si tout un niveau est indisponible, le bot monte d'un cran, jamais l'inverse. Un modèle sans clé est sauté tout de suite.

## Le débat

- Avant le débat, le juge donne d'abord un avis seul. Je compare ensuite cet avis au verdict final, pour mesurer ce que le débat apporte vraiment.
- L'ordre dans lequel le juge lit les deux avocats est tiré au hasard, et les deux ont la même longueur maximum. Un avocat ne change d'avis que sur une preuve citée.
- Si les avocats sont trop proches, on saute les répliques pour économiser des appels.
- Si le bot dit « attendre » plus de 90 % du temps sur 50 débats, il me prévient et me dit combien de ces ATTENDRE étaient des occasions manquées. Les garde-fous, eux, ne bougent pas.

## Les signaux

Chaque signal est écrit à trois endroits :
- `signaux/AAAA-MM-JJ/<id>.json`
- `signaux/dernier-signal.json`
- `signaux/flux-signaux.jsonl`, une ligne par signal, pratique pour un autre programme

Un signal d'achat contient l'entrée (un ordre LIMIT valable 2 h), le stop, l'objectif, le rapport gain/risque, la taille, le risque en USDT et les raisons du juge. Il contient aussi les requêtes Binance prêtes à l'emploi : l'achat, puis l'OCO (objectif et stop) une fois l'achat rempli.

Les garde-fous sont dans le code, quoi que dise l'IA :
- Marché au comptant seulement : pas de levier, pas de vente à découvert.
- Stop entre 0,5 et 3 ATR.
- Gain visé d'au moins 1,5 fois le risque, et davantage hors marché haussier.
- 1 % du capital fictif risqué au maximum, une position limitée à 25 % du capital.
- Taille réduite hors marché haussier (moitié en marché baissier ou plat).
- Un seul achat ouvert à la fois par crypto.
- Confiance du juge d'au moins 0,6.
- Espérance positive après frais, calculée avant chaque achat.
- Tout est revérifié après les arrondis de Binance.

Toutes les décisions bloquées sont gardées avec leur raison, et on les voit dans le tableau de contrôle.

Une fois en position, le stop remonte : il passe au prix d'entrée à +1 R, puis il suit le prix à 2,5 ATR.

## La mémoire

1. Chaque fiche vidéo, débat et signal devient un souvenir, rangé dans un tiroir :
   - **exceptionnel** (vidéos, actualités) : il s'efface en deux semaines environ s'il ne sert pas ;
   - **situationnel** (débats, leçons) : environ trois mois, étiqueté avec le régime du marché ;
   - **durable** : un souvenir cité au moins trois fois, et plus souvent juste que faux, y monte pour environ un an.
2. Avant chaque débat, le bot choisit 5 souvenirs : récents, ressemblants et souvent justes. Un souvenir d'un autre régime compte moins, et un sur cinq est tiré au sort parmi les moins utilisés, pour explorer.
3. Les avocats et le juge citent les numéros des souvenirs qu'ils utilisent. C'est le vrai prix qui les note ensuite. Aucune IA ne note ni ne réécrit un souvenir.
4. Un souvenir souvent faux ou trop vieux est archivé, jamais effacé. Le tri se fait chaque nuit.

## L'apprentissage

- **Verdicts notés** : 72 h après chaque débat, le bot note le verdict avec la méthode des trois barrières (objectif à 8 ATR, stop à 3 ATR, ou 72 h). Les ATTENDRE aussi.
- **Règles apprises** : à partir de 3 cas semblables (même sens, même régime, même force de tendance) et 60 % de réussite, une observation est donnée au juge. Elle est retirée quand les faits la contredisent. L'idée vient de qrak/LLM_trader (MIT), mais j'ai réécrit le code.
- **Calibration** : à 30 verdicts notés, chaque juge a son score de Brier. Sa confiance est alors plafonnée par son taux de réussite réel, et les juges mal calibrés passent après les autres.
- **Méta-étiquetage** : à 300 verdicts notés, un modèle apprend quand suivre le juge. Il ne s'allume que s'il fait mieux que la base sur des données qu'il n'a jamais vues (test « marche en avant »), et il ne peut que bloquer un achat.
- **Sources vidéo** : chaque chaîne a un poids, ramené vers la moyenne tant qu'elle a peu de résultats (une chaîne jugée une seule fois ne vaut ni 0 ni 100 %). En dessous de 0,35, elle est marquée « peu fiable ». Une publicité repérée par le code divise l'importance par 2, et une publicité non déclarée la divise par 4. Une prédiction sans échéance est une opinion : elle n'est jamais notée.

Les modèles d'IA eux-mêmes ne sont pas réentraînés. Ce qui s'enrichit, c'est leur mémoire, leurs règles et le choix de qui on écoute.

## L'évaluation honnête

Je me suis fixé un seuil avant de faire confiance au bot :
- au moins 100 signaux terminés et 6 mois de recul ;
- un gain net positif, une perte maximale de 10 % au plus, au moins 45 % de gagnants ;
- en plus, un Sharpe probabiliste (PSR) d'au moins 95 %, même après correction pour le nombre de réglages essayés.

Le bot est comparé, sur la même période et avec les mêmes frais (0,1 % plus 0,05 % de glissement par côté), à « acheter et garder le BTC » et à une simple règle de moyennes mobiles EMA 20/50. Je ne conclus « mieux » ou « moins bien » que si deux tests statistiques sont d'accord. Avant 180 jours, c'est seulement indicatif.

Seuls les signaux créés après le 17/12/2026 comptent, pour que les modèles n'aient pas pu mémoriser la suite. Les rejeux du passé ne comptent jamais dans ce bilan. Chaque changement de réglage ou de consigne qui touche à la décision est compté comme un essai.

## Les sources

- **Actualités** : 6 sites crypto (flux RSS gratuits) et Reddit. Le texte passe en quarantaine, les doublons sont fusionnés, et l'effet réel sur le prix est mesuré 24 h après.
- **Données** : CoinGecko, DeFiLlama et l'indice Peur et avidité.
- **Indicateurs** (1 h, 4 h, jour) : RSI, RMI, MACD, PPO, Bollinger, Keltner, Donchian, Chandelier, squeeze TTM, choppiness, Ichimoku, OBV, MFI, CMF, ADX, plus les supports et résistances, les divergences et l'accord entre unités de temps.
- **Vidéos** : YouTube, X, Reddit ou un fichier local, via yt-dlp. Le bot ne se connecte jamais à un compte. Un lien par ligne dans `liens.txt`, ou un fichier déposé dans `videos/a-analyser`.

## Le tableau de bord

Il s'ouvre sur `http://127.0.0.1:8770` et n'est accessible que depuis le PC.

- **La ville 3D** : chaque IA a son bâtiment et chaque fournisseur son immeuble, avec un étage par modèle. Le voyant est vert quand le modèle répond, orange quand il sature, rouge quand la clé est refusée. On voit les appels passer en direct.
- **Les onglets** : En direct, Historique (frise par jour, clic sur un débat pour lire les plaidoiries), Modèles (réussite, durée, pauses), Journal, Projet (fichiers en lecture seule, clés masquées) et Schéma.
- **Contrôle** (`/controle`) : ordres à valider, comptabilité, positions, débats, décisions bloquées, actualités, apprentissage.
- **Placements** (`/placements`) : la courbe du capital fictif comparée à « acheter et garder », les bougies de chaque crypto avec les débats et les placements.

## Passer des ordres

1. Crée une clé sur le [Testnet Binance](https://testnet.binance.vision), **sans droit de retrait**.
2. Mets-la dans deux variables d'environnement Windows : `BINANCE_TESTNET_CLE` et `BINANCE_TESTNET_SECRET`. Jamais dans un fichier.
3. Relance le bot. Sur le Testnet, un achat qui passe tous les garde-fous part tout seul, après les derniers contrôles : prix à ±0,5 %, 200 USDT au maximum, compte cohérent.
4. Pour l'argent réel, il faut deux gestes volontaires : mettre `"mode": "reel"` dans le bloc `ordres` de `config.json`, **et** créer la variable `BINANCE_REEL_AUTORISE=OUI-JE-VALIDE` (avec `BINANCE_CLE` et `BINANCE_SECRET`, sans retrait, limitées à ton IP). Chaque ordre attend alors un clic sur « Valider », et tout ordre non validé expire au bout de 20 minutes. Mon conseil : attends d'avoir atteint le seuil de l'évaluation honnête avant.

## Les commandes

```powershell
python orchestrateur.py lancer          # le bot en continu
python orchestrateur.py lancer --pause  # sans débat automatique
python orchestrateur.py rejouer         # rejouer des débats passés
python orchestrateur.py etat            # état de la mémoire et des résultats
python orchestrateur.py erreurs         # les erreurs rangées
python orchestrateur.py mcp             # serveur MCP en lecture seule
```

Le serveur MCP permet à un assistant IA de lire l'état du bot. Il ne peut jamais valider un ordre.

Pour que le bot tourne en permanence, `Installer le surveillant du bot.bat` crée une tâche planifiée Windows (sans droits administrateur) qui le relance s'il s'arrête. `Desinstaller le surveillant du bot.bat` l'enlève.

## Les limites que j'ai rencontrées

- **Les quotas gratuits.** C'est la vraie contrainte. Gemini est souvent saturé et certains fournisseurs limitent à quelques requêtes par minute. Le bot patiente et change de modèle tout seul, mais il y a des heures creuses.
- **Les modèles lents.** Certains modèles gratuits mettent plusieurs minutes à répondre. Ils sont listés dans `modeles_lents` et toujours essayés en dernier.
- **La vie privée.** Les offres gratuites de certains fournisseurs peuvent servir à entraîner leurs modèles. Ne fais pas analyser de capture d'écran avec des infos personnelles.
- **Un bon débat n'est pas un bon trade.** Regarde les résultats dans `Etat du systeme.bat` avant de faire confiance à quoi que ce soit.

## Où sont les choses

- `donnees/memoire.sqlite` : toute la mémoire, avec une copie quotidienne gardée 7 jours.
- `journaux/orchestrateur.log` : le journal complet (5 fichiers de 2 Mo qui tournent).
- `donnees/erreurs.json` : les erreurs rangées par type.
- `docs/listes-de-controle/` : 5 listes de contrôle (MIT) pour relire l'évaluation sans se tromper.
- `docs/adr/` : les décisions d'architecture que j'ai prises et pourquoi.
