# IA Trading Apprenante

[![tests](https://github.com/trema3/ia-trading-apprenante/actions/workflows/tests.yml/badge.svg)](https://github.com/trema3/ia-trading-apprenante/actions/workflows/tests.yml)
[![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Binance Testnet](https://img.shields.io/badge/Binance-Testnet-F0B90B?logo=binance&logoColor=black)
![LLM gratuits](https://img.shields.io/badge/LLM-gratuits-8A2BE2)

![IA Trading Apprenante : avocats haussier et baissier, juge, garde-fous, Binance](docs/images/apercu.png)

> **In English:** a self-learning crypto trading bot written in Python. Several free LLMs debate every decision (bull advocate, bear advocate, judge, appeal judge), but hard-coded risk guards make the final call. Every verdict, even "wait", is scored 72 h later on real prices (triple-barrier method), and these scores drive judge calibration (Brier score), model selection, learned rules and a meta-labeling filter. Binance Testnet by default; real-money orders require a human click. Docs are in French: see the [illustrated architecture](docs/ARCHITECTURE.md) (14 Mermaid diagrams).

Un bot de trading crypto qui fait réfléchir plusieurs IA **gratuites** sur chaque décision, garde tout en mémoire, puis **apprend de ses propres résultats** : chaque décision est notée 72 h plus tard sur les vrais prix, et ces notes règlent sa prudence, le choix de ses IA et ses filtres.

> [!WARNING]
> Projet expérimental, **pas un conseil en investissement**. Par défaut, il ne trade que sur le **Testnet Binance** (faux argent). En argent réel, aucun ordre ne part sans un clic humain « Valider » (codé en dur). Les études récentes montrent que la plupart des agents IA ne battent pas le simple « acheter et garder » : utilisez-le pour apprendre, à vos risques.

> [!NOTE]
> Pour comprendre en détail comment tout fonctionne, lisez **[l'architecture technique illustrée](docs/ARCHITECTURE.md)**.

## Ce qu'il fait

- **Tour de décision** : trois IA (un avocat haussier, un avocat baissier et un juge) étudient le même dossier : prix et indicateurs, actualités, analyses vidéo, souvenirs ressemblants, règles apprises, taux de base historiques. Le juge rend un Verdict : `ACHAT`, `ATTENDRE` (par défaut) ou `SORTIR`. Un achat proposé par un juge léger est revu par un juge d'appel.
- **Garde-fous dans le code, pas dans les IA** : risque par trade, taille maximale, ratio gain/risque, espérance minimum frais compris, spot uniquement (ni levier, ni vente à découvert).
- **Ordres Binance** : sur le Testnet, envoi automatique après contrôles ; en réel, chaque ordre attend votre clic.
- **Mémoire** : SQLite + index vectoriel (`sqlite-vec`), souvenirs en trois couches (inspiré de FinMem), importance calculée sur les résultats, jamais notée par une IA.
- **Tableau de bord local** (« la ville », en 3D) : `http://127.0.0.1:8770`. On y suit les débats en direct et les positions, et on y valide les ordres réels.

## Comment il apprend

| Mécanisme | Ce qu'il apprend | Quand il agit |
|---|---|---|
| **Verdicts notés** (`systeme/resultat.py`) | Chaque Verdict, même `ATTENDRE`, est noté par la méthode des trois barrières (objectif à 8 ATR, stop à 3 ATR ou 72 h). | Toujours, 72 h après le débat |
| **Leçons et autopsies** | Leçons écrites après chaque trade et chaque occasion manquée. | Toujours |
| **Règles apprises** (`systeme/regles.py`) | Règles « bonne » ou « à éviter » par sens, régime de marché et tranche d'ADX. Elles naissent et meurent selon les résultats. | Dès 3 cas concordants |
| **Calibration du juge** | Compare la confiance annoncée par chaque IA juge à ses résultats réels (score de Brier). | À partir de 30 Verdicts notés par juge |
| **Choix du modèle** | Un juge souvent faux passe après les autres. | À partir de 30 Verdicts notés par juge |
| **Méta-étiquetage** (`systeme/apprentissage.py`) | Apprend quand il vaut mieux suivre le juge. Ce filtre peut seulement bloquer un achat. | À partir de 300 Verdicts notés, et seulement s'il bat le taux simple en test « marche en avant » |
| **Rejeu** (`systeme/rejeu.py`) | Rejoue des débats à des dates passées, sans aucune donnée future. | À la demande |

Toutes les statistiques sont calculées honnêtement : Sharpe dégonflé par le nombre d'essais, PSR, comparaison à « acheter et garder », et rien qui vienne du futur.

## Prérequis

- Windows 10/11 (les lanceurs sont des `.bat` ; le code Python est portable)
- Python 3.12+
- [OmniRoute](https://www.npmjs.com/package/omniroute) (`npm install -g omniroute`), un routeur local vers les IA gratuites (Groq, OpenRouter, Cohere, Gemini, NVIDIA…), sur `http://127.0.0.1:20128`
- [Ollama](https://ollama.com) (facultatif), pour les IA locales
- Pour les ordres : une clé du [Testnet Binance](https://testnet.binance.vision) (gratuite)

## Installation

```powershell
git clone https://github.com/<votre-compte>/ia-trading-apprenante.git
cd ia-trading-apprenante
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m unittest discover -s tests
```

Les clés ne sont **jamais** dans le code ni dans `config.json` :

```powershell
setx BINANCE_TESTNET_CLE "votre-cle"
setx BINANCE_TESTNET_SECRET "votre-secret"
```

Les clés des IA se rangent dans OmniRoute. Dans `config.json`, remplacez `votre-email@exemple.com` (champ `skills.sec_user_agent`, demandé par la SEC pour lire ses données) par votre adresse.

## Utilisation

| Lanceur | Action |
|---|---|
| `Lancer l'orchestrateur.bat` | Lance le bot en continu (débats, évaluation, notation des Verdicts) |
| `Tout relancer.bat` / `Tout arreter.bat` | Relance ou arrête IA locale, OmniRoute et bot |
| `Ouvrir la ville 3D.bat` | Ouvre le tableau de bord local |
| `Rejouer le passe.bat` | Rejoue des débats passés sans connaître la suite |
| `Tester le systeme.bat` | Lance les tests automatiques (environ 450) |
| `Changer de mode.bat` | Choisit `economie`, `equilibre`, `qualite` ou `auto` |

En ligne de commande : `python orchestrateur.py lancer --pause` démarre le bot sans débats automatiques.

> [!TIP]
> Avec des IA gratuites, les quotas sont la vraie limite. Le **mode économie automatique** espace les débats de routine quand trop d'IA échouent ou sont en pause, et les relance dès qu'elles répondent.

## Structure

```text
orchestrateur.py        boucle principale (calendrier des tâches)
systeme/                tout le cœur du bot
  debat.py              débat haussier / baissier / juge (+ juge d'appel)
  llm.py, sante_ia.py   appels aux IA, choix du modèle, santé des IA
  resultat.py           notation des Verdicts, calibration, rappels
  signaux.py            garde-fous et calcul des ordres
  ordres.py, position.py  ordres Binance (Testnet / réel avec clic)
  souvenirs.py, regles.py, apprentissage.py   mémoire et apprentissage
  rejeu.py, evaluation.py, statistiques.py    tests honnêtes sur le passé
  ville.py, controle.py tableau de bord local (127.0.0.1)
ville/                  pages du tableau de bord
tests/                  tests automatiques
docs/                   décisions d'architecture (ADR) et listes de contrôle
GLOSSARY.md             vocabulaire du projet
LISEZ-MOI.md            mode d'emploi détaillé (historique)
```

## Ressources

- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) : explication technique détaillée, avec 14 schémas** (débat, garde-fous, ordres, apprentissage, base de données, sécurité)
- [GLOSSARY.md](GLOSSARY.md) : vocabulaire du domaine (Tour de décision, Verdict, Signal, Ordre…)
- [docs/adr](docs/adr) : décisions d'architecture
- [SECURITY.md](SECURITY.md) : sécurité et signalement de failles
- Des idées sont reprises de [qrak/LLM_trader](https://github.com/qrak/LLM_trader) (MIT) et des articles FinMem, FinCon et Reflexion, citées dans le code.
