# IA Trading Apprenante

[![tests](https://github.com/trema3/ia-trading-apprenante/actions/workflows/tests.yml/badge.svg)](https://github.com/trema3/ia-trading-apprenante/actions/workflows/tests.yml)
[![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Binance Testnet](https://img.shields.io/badge/Binance-Testnet-F0B90B?logo=binance&logoColor=black)
![LLM gratuits](https://img.shields.io/badge/LLM-gratuits-8A2BE2)

![IA Trading Apprenante : avocats haussier et baissier, juge, garde-fous, Binance](docs/images/apercu.png)

> **In English:** a self-learning crypto trading bot written in Python. Several free LLMs debate every decision (bull, bear, judge, appeal judge), but hard-coded risk rules make the final call. Every verdict, even "wait", is scored 72 h later on real prices (triple-barrier method), and those scores drive judge calibration (Brier score), model selection, learned rules and a meta-labeling filter. Binance Testnet by default, real-money orders need a human click. The docs are in French, but the [architecture page](docs/ARCHITECTURE.md) is mostly diagrams.

C'est mon bot de trading crypto. Je voulais voir si on pouvait faire réfléchir des IA gratuites sur un trade sans leur laisser le volant, et surtout faire un bot qui **apprend de ses erreurs** au lieu de répéter les mêmes.

L'idée est simple. Pour chaque décision, deux IA se disputent : une défend l'achat, l'autre défend le contraire. Une troisième fait le juge. Ensuite, c'est mon code qui tranche, avec des règles de risque que les IA ne peuvent pas toucher. Et 72 h plus tard, le bot regarde ce que le prix a vraiment fait et note le juge. Avec le temps, ces notes lui servent à savoir quelles IA écouter et quand se méfier.

**Attention :** c'est un projet d'apprentissage, pas un conseil en investissement. Par défaut il ne trade que sur le Testnet de Binance (de l'argent fictif). En argent réel, aucun ordre ne part sans que je clique moi-même sur « Valider ». Pour être honnête, il n'a encore rien prouvé : un seul trade Testnet complet pour l'instant, et le juge dit « attendre » la plupart du temps. La plupart des bots à base d'IA ne battent pas le simple « acheter et garder », et je ne prétends pas faire mieux pour le moment.

## Comment ça marche, en bref

À chaque tour (environ toutes les 15 minutes, plus espacé quand les IA gratuites saturent, plus tôt si le marché bouge fort) :

1. Le bot prend une photo du marché : prix, indicateurs (RSI, ATR, ADX…), régime (tendance, range, volatil).
2. Il prépare un dossier avec les actualités, les vidéos qu'il a analysées, des recherches web, les situations passées qui ressemblent à celle-ci et les règles qu'il a apprises.
3. L'avocat haussier et l'avocat baissier écrivent leur plaidoirie, puis se répondent s'ils ne sont pas d'accord.
4. Le juge rend son verdict : `ACHAT`, `ATTENDRE` ou `SORTIR`, avec un niveau de confiance. Si un petit juge veut acheter, un juge plus costaud refait le travail en appel.
5. Le code vérifie tout : 1 % de risque maximum par trade, un rapport gain/risque suffisant, une espérance positive une fois les frais payés, pas de levier, pas de vente à découvert.
6. Si tout passe, l'ordre part sur le Testnet (ou attend mon clic en réel).

Le détail, avec 14 schémas, est dans [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Comment il apprend

C'est la partie qui m'intéresse le plus. Je ne voulais pas d'une IA qui se note elle-même, alors tout part des vrais prix :

- **Chaque verdict est noté**, même « attendre ». J'utilise la méthode des trois barrières (objectif à 8 ATR, stop à 3 ATR, ou 72 h écoulées). Un « attendre » suivi d'une grosse hausse compte comme une occasion manquée, et le bot en tire une leçon.
- **Les règles apprises** naissent quand trois cas vont dans le même sens, et disparaissent quand les résultats les contredisent.
- **Chaque IA juge a sa note de calibration** (score de Brier) dès qu'elle a 30 verdicts notés. Un juge trop sûr de lui voit sa confiance plafonnée, et un juge souvent faux passe en dernier.
- **Un filtre de méta-étiquetage** (l'idée vient de López de Prado) apprendra quand suivre le juge. Il se lance tout seul à 300 verdicts notés, seulement s'il fait mieux que la base sur des données qu'il n'a jamais vues. Il ne peut que bloquer un achat, jamais en créer un.

Pour les tests sur le passé, j'ai fait attention à ne jamais laisser fuiter le futur : un débat rejoué à une date ne voit que ce qui était connu à cette date. Les statistiques utilisent le Sharpe dégonflé et le PSR, et tout est comparé à « acheter et garder ».

## Ce qu'il faut pour le lancer

- Windows 10 ou 11. Les lanceurs sont des `.bat`, mais le code Python lui-même tourne ailleurs.
- Python 3.12 ou plus récent.
- [OmniRoute](https://www.npmjs.com/package/omniroute) (`npm install -g omniroute`). C'est un petit routeur local qui donne accès à plein d'IA gratuites (Groq, OpenRouter, Gemini, NVIDIA, Cohere…) depuis une seule adresse : `http://127.0.0.1:20128`.
- [Ollama](https://ollama.com), facultatif mais conseillé. Je m'en sers pour la mémoire (`nomic-embed-text`) et pour les petites tâches (Ministral 3B).
- Une clé du [Testnet Binance](https://testnet.binance.vision), gratuite.

## Installation

```powershell
git clone https://github.com/trema3/ia-trading-apprenante.git
cd ia-trading-apprenante
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m unittest discover -s tests
```

Les clés ne vont jamais dans le code ni dans `config.json`. Celles de Binance se mettent en variables d'environnement :

```powershell
setx BINANCE_TESTNET_CLE "votre-cle"
setx BINANCE_TESTNET_SECRET "votre-secret"
```

Celles des IA se rangent dans OmniRoute. Dernier détail : dans `config.json`, remplace `votre-email@exemple.com` (champ `skills.sec_user_agent`) par ton adresse. La SEC la demande pour lire ses données.

## Utilisation

J'ai fait des lanceurs pour ne pas avoir à taper de commandes :

| Lanceur | Ce qu'il fait |
|---|---|
| `Lancer l'orchestrateur.bat` | Lance le bot en continu |
| `Tout relancer.bat` / `Tout arreter.bat` | Relance ou coupe tout (Ollama, OmniRoute, le bot) |
| `Ouvrir la ville 3D.bat` | Ouvre le tableau de bord sur `http://127.0.0.1:8770` |
| `Rejouer le passe.bat` | Rejoue des débats à des dates passées |
| `Tester le systeme.bat` | Lance les tests (environ 450) |
| `Changer de mode.bat` | `economie`, `equilibre`, `qualite` ou `auto` |

Pour démarrer sans débat automatique : `python orchestrateur.py lancer --pause`.

Avec des IA gratuites, la vraie limite, ce sont les quotas. Il y a des jours où 30 à 40 % des modèles ne répondent pas. Le bot passe alors tout seul en mode économie : il espace les débats de routine et reprend le rythme normal dès que les IA reviennent.

## Le tableau de bord

Je l'appelle « la ville » : une vue 3D où chaque IA a son bâtiment, plus des pages plus classiques pour les placements (courbes, positions, ordres) et le contrôle. C'est là que je valide les ordres en argent réel. Il n'écoute que sur mon PC (`127.0.0.1`) et il est protégé par un jeton secret.

## Organisation du dépôt

```text
orchestrateur.py        la boucle principale
systeme/                le cœur du bot
  debat.py              le débat (haussier, baissier, juge, appel)
  llm.py, sante_ia.py   les appels aux IA et leur état de santé
  resultat.py           la notation des verdicts et la calibration
  signaux.py            les garde-fous
  ordres.py, position.py  les ordres Binance
  souvenirs.py, regles.py, apprentissage.py   la mémoire et l'apprentissage
  rejeu.py, evaluation.py, statistiques.py    les tests sur le passé
  ville.py, controle.py le tableau de bord
ville/                  les pages du tableau de bord
tests/                  les tests
docs/                   l'architecture, mes décisions (ADR), des listes de contrôle
GLOSSARY.md             le vocabulaire du projet
LISEZ-MOI.md            le guide détaillé : réglages, garde-fous, limites
```

## Comment je l'ai construit

J'ai développé ce projet avec l'aide de Claude Code (Anthropic), qui a écrit une bonne partie du code sous ma direction. Les choix (les garde-fous, la façon d'apprendre, ce que le bot a le droit de faire) sont les miens, et chaque morceau est couvert par des tests.

Plusieurs idées viennent d'ailleurs, et c'est cité dans le code : [qrak/LLM_trader](https://github.com/qrak/LLM_trader) (MIT), les articles FinMem, FinCon et Reflexion, et les travaux de López de Prado pour l'étiquetage et les statistiques.

## Contribuer, signaler un problème

Les retours sont les bienvenus dans les Issues ou les Discussions. Pour une faille de sécurité, merci de passer par le signalement privé (voir [SECURITY.md](SECURITY.md)).

Licence : [AGPL-3.0](LICENSE).
