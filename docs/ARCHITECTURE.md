# Comment le bot fonctionne

Cette page, c'est la visite technique. J'y explique tout le trajet, du prix qui arrive de Binance jusqu'à l'ordre, puis la façon dont le bot apprend de ses résultats. J'ai mis un schéma par partie et le nom des fichiers, pour pouvoir aller lire le code directement.

Si un mot n'est pas clair (Verdict, Signal, Souvenir…), il est défini dans [GLOSSARY.md](../GLOSSARY.md).

## Sommaire

1. [Vue d'ensemble](#1-vue-densemble)
2. [Organisation du code](#2-organisation-du-code)
3. [La boucle principale](#3-la-boucle-principale)
4. [Le Tour de décision](#4-le-tour-de-décision)
5. [Le Débat](#5-le-débat)
6. [Choix des IA et mode économie](#6-choix-des-ia-et-mode-économie)
7. [Du Verdict au Signal : les garde-fous](#7-du-verdict-au-signal--les-garde-fous)
8. [Cycle de vie d'un Signal](#8-cycle-de-vie-dun-signal)
9. [Cycle de vie d'un Ordre Binance](#9-cycle-de-vie-dun-ordre-binance)
10. [L'apprentissage](#10-lapprentissage)
11. [Notation des Verdicts : la triple barrière](#11-notation-des-verdicts--la-triple-barrière)
12. [Le Rejeu sans fuite du futur](#12-le-rejeu-sans-fuite-du-futur)
13. [La mémoire : schéma de la base](#13-la-mémoire--schéma-de-la-base)
14. [Le tableau de bord et sa sécurité](#14-le-tableau-de-bord-et-sa-sécurité)
15. [Les principes que je me suis fixés](#15-les-principes-que-je-me-suis-fixés)

---

## 1. Vue d'ensemble

Tout tourne dans un seul programme Python, `orchestrateur.py`. Il discute avec plusieurs services, mais j'ai gardé une règle de base : les IA proposent, et c'est le code qui décide. Les garde-fous ne sont jamais confiés à un modèle.

```mermaid
flowchart LR
    subgraph Entrees["Sources d'information"]
        WS["Binance WebSocket public<br/>prix, bougies 1 min, carnet"]
        REST["Binance REST public<br/>historique, règles de cotation"]
        NEWS["Flux d'actualités RSS"]
        VID["Vidéos YouTube / X / Reddit<br/>via yt-dlp + ffmpeg"]
        WEB["Recherche web"]
    end

    subgraph IA["IA gratuites"]
        OMNI["OmniRoute<br/>127.0.0.1:20128"]
        PROV["Groq, OpenRouter, Gemini,<br/>NVIDIA, Cohere, Cerebras..."]
        OLL["Ollama local<br/>127.0.0.1:11434"]
        OMNI --> PROV
    end

    BOT(["orchestrateur.py<br/>le bot"])
    DB[("memoire.sqlite<br/>+ index vectoriel sqlite-vec")]
    VILLE["Tableau de bord « la ville »<br/>127.0.0.1:8770"]
    HUMAIN((Humain))
    BIN["API d'ordres Binance<br/>Testnet ou réel"]

    WS --> BOT
    REST --> BOT
    NEWS --> BOT
    VID --> BOT
    WEB --> BOT
    BOT <--> OMNI
    BOT <--> OLL
    BOT <--> DB
    BOT <--> VILLE
    HUMAIN -- "regarde, pilote,<br/>valide les ordres réels" --> VILLE
    BOT -- "ordres signés HMAC" --> BIN
```

| Service | À quoi il sert | Indispensable ? |
|---|---|---|
| OmniRoute | Donne accès à des dizaines d'IA gratuites depuis une seule adresse, au format OpenAI | Oui |
| Ollama | Fait tourner des IA sur le PC (la mémoire avec `nomic-embed-text`, les petites tâches avec Ministral) | Conseillé |
| Binance public | Les prix en direct et l'historique, sans clé | Oui |
| Binance Testnet | Les ordres en argent fictif (la clé est gratuite) | Pour trader |

---

## 2. Organisation du code

`systeme/` compte une cinquantaine de modules. Je les range dans ma tête en six familles : le marché, les sources, la décision, l'exécution, l'apprentissage et le socle commun.

```mermaid
flowchart TB
    ORCH["orchestrateur.py<br/>calendrier des tâches"]

    subgraph Marche["Marché"]
        marche["marche.py<br/>photo du marché"]
        indic["indicateurs.py<br/>RSI, ATR, ADX, EMA..."]
        regime["regime.py<br/>tendance / range / volatil"]
        cond["conditions.py"]
    end

    subgraph Sources["Sources"]
        actu["actualites.py"]
        video["video.py + analyste.py"]
        veille["veille.py"]
        rweb["recherche_web.py"]
        skills["skills.py"]
    end

    subgraph Decision["Décision"]
        tour["tour_decision.py"]
        debat["debat.py"]
        llm["llm.py"]
        sante["sante_ia.py"]
        rythme["rythme.py"]
    end

    subgraph Execution["Exécution"]
        signaux["signaux.py<br/>garde-fous"]
        ordres["ordres.py<br/>Binance"]
        position["position.py"]
        props["propositions.py"]
    end

    subgraph Apprentissage["Apprentissage"]
        resultat["resultat.py<br/>notation + calibration"]
        evalu["evaluateur.py"]
        souv["souvenirs.py"]
        regles["regles.py"]
        appr["apprentissage.py<br/>méta-étiquetage"]
        tdb["taux_de_base.py"]
        rejeu["rejeu.py"]
    end

    subgraph Socle["Socle"]
        mem["memoire.py<br/>SQLite"]
        config["config.py"]
        evt["evenements.py"]
        ville["ville.py + controle.py"]
    end

    ORCH --> tour
    tour --> marche
    tour --> debat
    debat --> llm
    llm --> sante
    debat --> Sources
    debat --> souv
    debat --> regles
    tour --> signaux
    signaux --> ordres
    ORCH --> evalu
    ORCH --> resultat
    evalu --> souv
    resultat --> souv
    Decision --> mem
    Execution --> mem
    Apprentissage --> mem
    ORCH --> ville
```

---

## 3. La boucle principale

`orchestrateur.py` tient une liste de tâches (voir `systeme/taches.py`). Chacune a son intervalle et parfois une condition pour se lancer. Si une tâche plante, l'erreur part dans le journal et les autres continuent.

| Tâche | Fréquence | Rôle |
|---|---|---|
| commandes de la ville | à chaque tour | Exécute les boutons cliqués dans le tableau de bord |
| relecture des réglages | 5 s | Recharge `config.json` sans redémarrer |
| vidéos déposées | 30 s | Analyse ce qui est déposé dans `videos/a-analyser` |
| relevé des prix | 30 s | Garde les prix pour les courbes |
| suivi des ordres | 60 s | Suit les ordres Binance en cours, s'il y en a |
| surveillance des positions | 5 min | Vérifie le stop, l'objectif et les sorties |
| évaluation | 15 min | Clôture les Signaux et écrit les leçons |
| résultat des Verdicts | 10 min | Note les Verdicts qui ont plus de 73 h |
| actualités, veille vidéo | réglable | Lit les flux et les chaînes suivies |
| sauvegarde du jour | une fois par jour | Copie la base |
| débat | selon le rythme | Lance un Tour de décision |

```mermaid
flowchart TD
    A([Démarrage]) --> B["Vérifie services<br/>OmniRoute, Ollama, flux Binance"]
    B --> C{"Pour chaque tâche :<br/>intervalle écoulé<br/>et condition vraie ?"}
    C -- non --> C
    C -- oui --> D["Exécute la tâche<br/>dans un fil séparé si lente"]
    D --> E{"Erreur ?"}
    E -- oui --> F["Journal des erreurs<br/>+ alerte dans la ville"]
    E -- non --> G["Battement de cœur<br/>coeur.ecrire : état, rythme"]
    F --> G
    G --> C
    H["Mouvement brusque<br/>1,5 % en 15 min"] -. "débat anticipé" .-> D
```

Pour le cas où le bot s'arrête, un petit surveillant (`systeme/surveillant.py`, lancé par le planificateur de tâches Windows) le relance quand il ne donne plus signe de vie.

---

## 4. Le Tour de décision

C'est la fonction `jouer` de `systeme/tour_decision.py`. Elle fait tout le trajet, de la photo du marché jusqu'à l'ordre. Je l'ai écrite pour qu'elle ne plante jamais : quoi qu'il arrive, elle range ce qui s'est passé dans un objet `Resultat`.

```mermaid
sequenceDiagram
    autonumber
    participant O as Orchestrateur
    participant T as Tour de décision
    participant M as Marché
    participant D as Débat
    participant S as Signaux
    participant P as Propositions
    participant B as Ordres Binance

    O->>T: jouer(symbole, mode)
    T->>M: photo(symbole)
    M-->>T: prix, indicateurs, régime, carnet
    T->>D: debattre(photo, position, mode)
    D-->>T: debat_id, Verdict, contexte
    T->>S: construire(Verdict, photo)
    alt Garde-fous passés
        S-->>T: Signal ACHAT
    else Refusé
        S-->>T: rien + raison notée dans « blocages »
        opt Testnet seulement
            T->>S: achat_mesure : achat d'essai de taille mesurée
        end
    end
    opt Signal ACHAT
        T->>P: proposer(Signal)
        T->>B: preparer(Signal)
        alt Testnet
            B->>B: contrôles puis envoi automatique
        else Argent réel
            B-->>O: Ordre A_VALIDER, attend le clic humain
        end
    end
```

---

## 5. Le Débat

Le débat (`systeme/debat.py`) met en scène trois rôles, et je fais en sorte que ce soit trois IA différentes :

- l'avocat haussier, qui monte le meilleur dossier honnête pour acheter ;
- l'avocat baissier, qui monte celui pour ne pas acheter, ou pour sortir ;
- le juge, qui pèse le tout et répond `ACHAT`, `ATTENDRE` ou `SORTIR`, avec une confiance entre 0 et 1. Quand il hésite, c'est `ATTENDRE`.

Ils reçoivent tous le même dossier : le marché, la position en cours, les actualités, les analyses de vidéos, des recherches web, les taux de base historiques, les Souvenirs qui ressemblent à la situation et les Règles apprises. Je limite sa taille (18 000 caractères par défaut), sinon les IA gratuites saturent.

```mermaid
flowchart TD
    DOS["Dossier commun<br/>marché + sources + Souvenirs + Règles"] --> PAR

    subgraph PAR["En parallèle"]
        H1["Haussier : ouverture"]
        B1["Baissier : ouverture"]
        J0["Juge : avis seul,<br/>sans le débat"]
    end

    PAR --> Q{"Les deux avocats<br/>sont-ils en désaccord<br/>assez fort ?"}
    Q -- oui --> REP["Répliques croisées<br/>chacun lit le dossier adverse,<br/>fait des concessions,<br/>met à jour sa confiance"]
    Q -- non --> SANS["Pas de réplique<br/>économise des appels"]
    REP --> ORD
    SANS --> ORD
    ORD["Ordre de présentation tiré au hasard<br/>contre le biais de position"] --> J["Juge : Verdict<br/>IA différente des deux avocats"]
    J --> V{"Verdict ACHAT<br/>par un juge léger ?"}
    V -- oui --> AP["Juge d'appel<br/>niveau « fort »"]
    V -- non --> FIN
    AP -- "indisponible" --> ATT["Verdict ATTENDRE<br/>par prudence"]
    AP -- "confirme ou change" --> FIN
    ATT --> FIN(["Verdict enregistré<br/>table debats"])
```

Toutes les réponses des IA passent par une vérification dans le code (JSON strict, champs et bornes). Si une réponse est illisible, je la redemande, puis je passe à une autre IA. L'avis que le juge donne seul, avant le débat, me sert à mesurer ce que le débat apporte vraiment.

---

## 6. Choix des IA et mode économie

Pour chaque rôle, `systeme/llm.py` choisit une IA dans une liste par niveau (`rapide`, `standard`, `fort`, `vision`). `systeme/sante_ia.py` garde les statistiques de chaque modèle, et `systeme/rythme.py` règle la fréquence des débats.

```mermaid
flowchart LR
    R["Rôle demandé<br/>ex. juge, niveau fort"] --> L["Liste des IA candidates"]
    L --> F1["Retire : en pause,<br/>quota épuisé, exclues"]
    F1 --> TRI["Tri par :<br/>1. fiable : peu d'échecs récents<br/>2. juste : calibration du juge<br/>3. rapide<br/>4. lents en dernier"]
    TRI --> APPEL["Appel via OmniRoute ou Ollama"]
    APPEL --> OK{"Réponse valide ?"}
    OK -- oui --> STAT["Stats : succès, durée"]
    OK -- non --> ECH["Stats : échec<br/>pause si trop d'échecs"]
    ECH --> SUIV["IA suivante<br/>dans la limite du budget de temps"]
    SUIV --> APPEL
```

Le mode économie est né d'un vrai problème : avec les IA gratuites, il y a des moments où une bonne partie des modèles échoue ou est en pause. Dans ce cas, `rythme.py` espace les débats de routine, puis revient au rythme normal dès que ça répond de nouveau. Un gros mouvement de marché déclenche quand même un débat.

| Mode | Avocats | Juge | Juge d'appel |
|---|---|---|---|
| `economie` | rapide | standard | fort |
| `equilibre` | standard | fort | fort |
| `qualite` | fort | fort | fort |
| `auto` | économie en temps normal, équilibre quand le marché bouge fort | | |

---

## 7. Du Verdict au Signal : les garde-fous

C'est la partie dont je suis le plus content. `signaux.calculer` est une fonction pure : elle prend le Verdict, le marché, les règles et la position, et rend soit un plan d'ordre, soit la raison du refus. Aucune IA ne peut modifier ces seuils.

```mermaid
flowchart TD
    V["Verdict du juge"] --> D{"ACHAT ?"}
    D -- "ATTENDRE" --> X1["Rien"]
    D -- "SORTIR sans position" --> X1
    D -- oui --> C{"Confiance ≥ 0,6 ?"}
    C -- non --> BL["Refus noté<br/>table blocages"]
    C -- oui --> PO{"Position déjà ouverte ?"}
    PO -- oui --> BL
    PO -- non --> ATR{"Prix et ATR présents ?"}
    ATR -- non --> BL
    ATR -- oui --> CALC["Calcule entrée, stop, objectif<br/>stop = k × ATR<br/>risque = 1 % du capital"]
    CALC --> ARR["Arrondis aux règles Binance<br/>pas de prix, pas de quantité"]
    ARR --> RR{"Gain / risque ≥ minimum<br/>du régime ?<br/>1,5 par défaut"}
    RR -- non --> BL
    RR -- oui --> MIN{"Taille ≥ minimum Binance ?"}
    MIN -- non --> BL
    MIN -- oui --> P["Chance de gain estimée p<br/>= taux historique lissé<br/>plafonnée par la calibration du juge"]
    P --> ESP{"Espérance nette de frais<br/>≥ +0,1 R ?"}
    ESP -- non --> BL
    ESP -- oui --> META{"Filtre de méta-étiquetage<br/>actif à 300 notes<br/>suivre le juge ?"}
    META -- non --> BL
    META -- oui --> SIG(["Signal ACHAT<br/>table signaux"])
```

Pour l'espérance, je calcule `E = p × gain_net − (1 − p) × perte_nette`, en multiples du risque (R), avec les frais Binance (0,1 % à l'achat et à la vente). Le bot reste en spot : pas de levier, pas de vente à découvert.

---

## 8. Cycle de vie d'un Signal

Les changements de statut autorisés sont listés dans `registre_signaux.TRANSITIONS`. Un passage qui n'est pas prévu est refusé directement par la base (`update ... where statut in (...)`), ce qui évite les états bizarres.

```mermaid
stateDiagram-v2
    [*] --> EN_ATTENTE : Signal créé
    EN_ATTENTE --> EN_COURS : prix d'entrée atteint
    EN_ATTENTE --> EXPIRE : pas rempli à temps
    EN_ATTENTE --> ANNULE
    EN_ATTENTE --> CLOTURE
    EN_COURS --> GAGNANT : objectif touché
    EN_COURS --> PERDANT : stop touché
    EN_COURS --> CLOTURE : sortie autre
    GAGNANT --> [*]
    PERDANT --> [*]
    EXPIRE --> [*]
    ANNULE --> [*]
    CLOTURE --> [*]
```

À chaque clôture, l'évaluateur (`systeme/evaluateur.py`) calcule le résultat en R et en tire une leçon (voir partie 10).

---

## 9. Cycle de vie d'un Ordre Binance

Un seul module parle à l'API d'ordres de Binance : `systeme/ordres.py`. Ses statuts sont listés dans `ordres.TRANSITIONS`, et un `assert` vérifie au chargement que je n'en ai oublié aucun.

```mermaid
stateDiagram-v2
    [*] --> A_VALIDER : preparer(Signal)
    A_VALIDER --> ENVOYE : Testnet, contrôles OK<br/>ou clic humain « Valider » en réel
    A_VALIDER --> REFUSE : clic « Refuser »
    A_VALIDER --> EXPIRE : pas validé en 20 min
    A_VALIDER --> BLOQUE : contrôle avant envoi échoué
    ENVOYE --> A_PROTEGER : achat rempli
    ENVOYE --> ANNULE : achat jamais rempli
    A_PROTEGER --> PROTEGE : OCO posé<br/>stop + objectif
    A_PROTEGER --> NON_PROTEGE : OCO impossible
    A_PROTEGER --> A_REVENDRE
    A_PROTEGER --> FERME
    PROTEGE --> FERME : stop ou objectif exécuté
    PROTEGE --> A_REVENDRE : sortie demandée
    PROTEGE --> NON_PROTEGE
    A_REVENDRE --> FERME : revendu
    REFUSE --> [*]
    EXPIRE --> [*]
    BLOQUE --> [*]
    ANNULE --> [*]
    FERME --> [*]
```

Avant d'envoyer, `verifier_avant_envoi` contrôle le montant maximum (200 USDT par défaut), l'écart entre le prix prévu et le prix actuel (0,5 % au plus), le solde et la présence des clés. Les requêtes sont signées en HMAC-SHA256, avec des clés lues dans les variables d'environnement.

> [!IMPORTANT]
> En argent réel, le passage `A_VALIDER → ENVOYE` n'existe que depuis un clic humain dans le tableau de bord (`valider(oid, par=...)`, où `par` est obligatoire). C'est dans le code, aucune IA ne peut le contourner.

---

## 10. L'apprentissage

Le bot apprend par plusieurs boucles. Elles partent toutes des résultats mesurés sur les vrais prix. Je n'ai jamais voulu qu'une IA juge son propre travail.

```mermaid
flowchart LR
    subgraph Decider["Décider"]
        DEB["Débat"] --> VER["Verdict"]
        VER --> SIG["Signal / Ordre"]
    end

    subgraph Mesurer["Mesurer sur les vrais prix"]
        NOTE["Notation du Verdict<br/>triple barrière, 72 h<br/>resultat.py"]
        EVAL["Résultat du trade en R<br/>evaluateur.py"]
    end

    subgraph Apprendre["Apprendre"]
        SOUV["Souvenirs et leçons<br/>souvenirs.py"]
        REG["Règles apprises<br/>regles.py"]
        CAL["Calibration par juge<br/>Brier, dès 30 notes"]
        META["Méta-étiquetage<br/>dès 300 notes"]
        TDB["Taux de base historiques<br/>taux_de_base.py"]
    end

    VER --> NOTE
    SIG --> EVAL
    NOTE --> SOUV
    NOTE --> REG
    NOTE --> CAL
    NOTE --> META
    EVAL --> SOUV
    EVAL --> REG

    SOUV -- "rappelés dans le dossier" --> DEB
    REG -- "injectées dans les consignes" --> DEB
    TDB -- "dans le dossier" --> DEB
    CAL -- "choix du juge<br/>plafond de la chance p" --> SIG
    META -- "peut bloquer un achat" --> SIG
```

| Mécanisme | Fichier | Quand ça démarre | Ce que ça fait |
|---|---|---|---|
| Souvenirs | `souvenirs.py` | Tout de suite | Trois couches (court, moyen et long terme), comme dans l'article FinMem. Leur importance dépend des résultats. Le bot retrouve les plus proches par similarité. |
| Leçon d'occasion manquée | `resultat.py` | Tout de suite | Un `ATTENDRE` suivi d'une montée jusqu'à l'objectif donne une leçon, écrite par le code. |
| Règles apprises | `regles.py` | À 3 cas concordants | Des règles « bonne » ou « à éviter » selon le sens, le régime et la force de la tendance (ADX). Elles apparaissent et disparaissent selon les résultats. |
| Calibration | `resultat.py` | À 30 notes par juge | La chance de gain `p` est plafonnée par le taux de réussite réel de ce juge, à ce niveau de confiance. |
| Choix du juge | `llm.py` | À 30 notes par juge | Un juge avec un mauvais score de Brier passe après les autres. |
| Méta-étiquetage | `apprentissage.py` | À 300 notes, s'il bat la base en test « marche en avant » | Un modèle apprend quand suivre le juge. Il ne peut que bloquer un achat. |

Quand un de ces seuils est atteint, le bot me prévient une seule fois : une ligne `🔔 IMPORTANT` dans le journal, une alerte dans la ville et une ligne dans `A FAIRE - IMPORTANT.md`.

---

## 11. Notation des Verdicts : la triple barrière

Chaque Verdict est noté 72 h après le débat, y compris les `ATTENDRE`. J'utilise la méthode des trois barrières de López de Prado : on simule un achat au prix du débat et on suit les bougies d'une minute qui viennent ensuite.

```mermaid
flowchart TD
    D["Débat à l'heure t<br/>prix P, ATR"] --> SIM["Simulation sur les bougies 1 min<br/>de t à t + 72 h"]
    SIM --> B1{"Quelle barrière<br/>est touchée en premier ?"}
    B1 -- "haute : P + 8 ATR" --> OBJ["objectif<br/>r > 0"]
    B1 -- "basse : P − 3 ATR" --> STOP["stop<br/>r < 0"]
    B1 -- "aucune en 72 h" --> TEMPS["temps<br/>r = résultat à 72 h"]
    OBJ --> J
    STOP --> J
    TEMPS --> J
    J{"Décision du juge"} -- "ACHAT" --> JA["juste si r > 0"]
    J -- "ATTENDRE / SORTIR" --> JB["juste si r ≤ 0<br/>sinon occasion manquée"]
    JA --> T[("verdicts_notes")]
    JB --> T
```

Le résultat `r` est calculé net de frais, en multiples du risque. Une seule fonction le calcule (`resultat.r_net`), et elle sert partout : l'évaluateur, le rejeu, les taux de base et le modèle appris. Comme ça, il n'existe qu'une seule définition d'un « bon résultat ».

Pour la calibration, je compare la chance annoncée par chaque juge (sa confiance pour un `ACHAT`, `1 − confiance` sinon) à ce qui s'est vraiment passé, avec le score de Brier : la moyenne de `(p − résultat)²`. Plus il est bas, mieux le juge connaît ses propres limites.

---

## 12. Le Rejeu sans fuite du futur

`systeme/rejeu.py` refait des débats à des dates passées. L'erreur classique, c'est de laisser l'IA voir des informations postérieures à la date rejouée. Ici, tout ce qu'elle voit est coupé à cette date.

```mermaid
sequenceDiagram
    participant R as Rejeu
    participant H as Historique Binance
    participant D as Débat
    participant M as Mémoire
    participant N as Notation

    R->>H: bougies jusqu'à la date t, pas au-delà
    R->>M: Souvenirs connus avant t
    R->>M: Règles actives à la date t
    R->>D: debattre(photo à t, a_la_date = t)
    D-->>R: Verdict
    R->>H: bougies de t à t + 73 h
    R->>N: resultat_reference : triple barrière
    N-->>R: r, juste ou faux
    Note over R,N: Aucun Signal ni Ordre n'est créé pendant un Rejeu
```

Côté statistiques, je ne voulais pas me raconter d'histoires : Sharpe dégonflé selon le nombre d'essais, probabilité que le Sharpe soit vraiment positif (PSR), et comparaison avec « acheter et garder » (`systeme/evaluation.py`, `systeme/statistiques.py`).

---

## 13. La mémoire : schéma de la base

Tout est stocké dans `donnees/memoire.sqlite`, qui n'est pas dans le dépôt. Voici les tables principales :

```mermaid
erDiagram
    debats ||--o| verdicts_notes : "noté 72 h après"
    debats ||--o{ blocages : "achat refusé"
    debats ||--o{ signaux : "produit"
    signaux ||--o{ ordres : "devient"
    analyses }o--o{ debats : "citées dans le dossier"
    souvenirs }o--o{ debats : "rappelés dans le dossier"
    regles }o--o{ debats : "injectées dans les consignes"

    debats {
        int id PK
        text cree_le
        text symbole
        text contexte "dossier envoyé aux IA"
        text echanges "ouvertures et répliques"
        text verdict
        text modeles
    }
    verdicts_notes {
        int debat_id PK
        text decision
        real confiance
        text modele_juge
        real prix
        real r "net de frais"
        text barriere "objectif, stop, temps"
        int juste
    }
    signaux {
        text id PK
        text decision
        text json "plan, debat_id"
        text statut
        real prix_entree_reel
        real resultat_r
    }
    ordres {
        text id PK
        text signal_id FK
        text mode "testnet ou reel"
        text sens
        text quantite
        text statut
    }
    souvenirs {
        int id PK
        text type "analyse, débat, leçon"
        text ref
        text texte
        int vectorise "index sqlite-vec"
    }
    regles {
        text cle PK
        text type PK "bonne ou à éviter"
        int soutiens
        int contradictions
        int active
    }
    blocages {
        int id PK
        int debat_id FK
        text decision
        text raison
    }
    analyses {
        int id PK
        text source
        text biais
        real confiance
        real qualite
        int correcte "vérifié après coup"
    }
```

Les appels aux IA sont notés dans la table `appels` (modèle, rôle, succès, durée). Il y a aussi `actualites`, `sources_vues`, `rejeux`, `essais`, `mesures`, `comptabilite`, `consommation`, `peur_avidite`, `rappels`, `souvenirs_attente` et `meta`.

---

## 14. Le tableau de bord et sa sécurité

`systeme/ville.py` sert le tableau de bord : la vue 3D, les placements et la page de contrôle. Il n'écoute que sur `127.0.0.1`. Comme c'est aussi là qu'on valide les ordres réels, je l'ai protégé sérieusement.

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant V as ville.py
    participant O as ordres.py

    N->>V: GET / avec Host 127.0.0.1:8770
    V->>V: vérifie l'en-tête Host contre le DNS rebinding
    V-->>N: page + jeton secret 128 bits + CSP avec nonce
    N->>V: GET /api/etat avec en-tête X-Jeton
    V->>V: compare_digest du jeton
    V-->>N: état en JSON, textes échappés à l'affichage
    N->>V: POST /api/action avec JSON, X-Jeton et action valider
    V->>V: Content-Type JSON obligatoire, action dans une liste fermée
    V->>O: valider(oid, par = humain)
    O->>O: contrôles avant envoi
    O-->>V: Ordre ENVOYE ou BLOQUE
```

| Protection | Ce qu'elle empêche |
|---|---|
| Écoute sur `127.0.0.1` uniquement | L'accès depuis le réseau |
| Vérification de l'en-tête `Host` | Le DNS rebinding |
| Jeton secret dans un en-tête | Les requêtes venues d'autres sites (CSRF) |
| `Content-Type: application/json` obligatoire | Les formulaires piégés |
| Liste fermée d'actions | Les actions non prévues |
| CSP avec nonce, `X-Frame-Options: DENY` | Les scripts injectés (XSS) et le clickjacking |
| Liste blanche de fichiers | La lecture de fichiers hors du dossier |

---

## 15. Les principes que je me suis fixés

1. Les IA proposent, le code décide. Les garde-fous, la taille des positions, l'espérance et l'envoi d'ordre sont en Python et testés.
2. Dans le doute, ne rien faire. `ATTENDRE` est la réponse par défaut, et une IA en panne ou une réponse illisible mène à ne pas trader.
3. Chaque chose est définie à un seul endroit : un seul calcul de résultat (`r_net`), une seule liste de transitions par objet, un seul module qui parle à Binance (voir l'[ADR 0001](adr/0001-ordres-binance-sans-seam-bourse-commun.md)).
4. Rien ne vient du futur. Toutes les lectures de données acceptent une date limite (`a_la_date`, `avant`).
5. On apprend des résultats, pas des opinions. Importances, règles et calibrations viennent de résultats mesurés.
6. Le gratuit d'abord : IA gratuites via OmniRoute, IA locales via Ollama, et un mode économie quand les quotas manquent.
7. Tout est testé : environ 450 tests (`python -m unittest discover -s tests`).
