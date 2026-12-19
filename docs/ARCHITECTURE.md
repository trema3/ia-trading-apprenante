# Architecture technique

Ce document explique comment fonctionne **IA Trading Apprenante**, du flux de prix jusqu'à l'ordre Binance, puis comment le bot apprend de ses résultats. Chaque partie a un schéma (Mermaid, affiché directement par GitHub) et le nom des fichiers concernés.

Le vocabulaire (Tour de décision, Verdict, Signal, Ordre, Souvenir…) est défini dans [GLOSSARY.md](../GLOSSARY.md).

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
15. [Principes de conception](#15-principes-de-conception)

---

## 1. Vue d'ensemble

Le bot est un seul programme Python (`orchestrateur.py`). Il parle à des services externes, mais **toutes les décisions finales et tous les garde-fous sont dans son code**. Les IA ne font que proposer.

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

| Service | Rôle | Obligatoire |
|---|---|---|
| OmniRoute | Routeur local vers des dizaines d'IA gratuites, une seule adresse compatible OpenAI | Oui |
| Ollama | IA locales (embeddings `nomic-embed-text`, modèles Ministral) | Conseillé |
| Binance public | Prix en direct et historiques, sans clé | Oui |
| Binance Testnet | Ordres en faux argent (clé gratuite) | Pour trader |

---

## 2. Organisation du code

Le dossier `systeme/` contient environ 50 modules. Ils se rangent en six familles :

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

`orchestrateur.py` déclare une liste de tâches (`systeme/taches.py`). Chaque tâche a un intervalle et, parfois, une condition. Une tâche qui plante est notée dans le journal des erreurs sans arrêter les autres.

| Tâche | Intervalle | Ce qu'elle fait |
|---|---|---|
| commandes de la ville | à chaque tour | Exécute les boutons cliqués dans le tableau de bord |
| relecture des réglages | 5 s | Recharge `config.json` sans redémarrer |
| vidéos déposées | 30 s | Analyse les fichiers mis dans `videos/a-analyser` |
| relevé des prix | 30 s | Garde les prix pour les courbes |
| suivi des ordres | 60 s | Suit les ordres Binance vivants (seulement s'il y en a) |
| surveillance des positions | 5 min | Vérifie stop, objectif et sorties |
| évaluation | 15 min | Clôture les Signaux et écrit les leçons |
| résultat des Verdicts | 10 min | Note les Verdicts de plus de 73 h |
| actualités, veille vidéo | réglable | Lit les flux et les chaînes suivies |
| sauvegarde du jour | 1 fois par jour | Copie la base |
| **débat** | selon le rythme | Lance un Tour de décision |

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

Un **surveillant** (`systeme/surveillant.py`, tâche planifiée Windows) relance le bot s'il ne bat plus.

---

## 4. Le Tour de décision

Un Tour de décision (`systeme/tour_decision.py`, fonction `jouer`) enchaîne toutes les étapes, de la photo du marché à l'ordre. Il ne lève jamais d'exception : tout est rangé dans un objet `Resultat`.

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

Le Débat (`systeme/debat.py`) réunit trois rôles, chacun joué par une IA différente :

- **Avocat haussier** : le meilleur dossier honnête pour acheter.
- **Avocat baissier** : le meilleur dossier pour ne pas acheter ou sortir.
- **Juge** : pèse les preuves et rend un Verdict `ACHAT`, `ATTENDRE` (par défaut) ou `SORTIR`, avec une confiance entre 0 et 1.

Le dossier envoyé aux IA réunit le marché, la position, les actualités, les analyses vidéo, la recherche web, les taux de base historiques, les **Souvenirs** ressemblants et les **Règles apprises**. Sa taille est bornée (18 000 caractères par défaut).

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

Chaque réponse d'IA est **validée par le code** (JSON strict, champs et bornes vérifiés). Une réponse illisible est redemandée, puis le rôle passe à une autre IA. L'avis seul du juge sert à mesurer ce que le débat apporte vraiment.

---

## 6. Choix des IA et mode économie

`systeme/llm.py` choisit l'IA de chaque rôle parmi une liste par niveau (`rapide`, `standard`, `fort`, `vision`). `systeme/sante_ia.py` tient les statistiques de chaque IA, et `systeme/rythme.py` décide du rythme des débats.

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

**Mode économie automatique** : quand une grande part des IA échoue ou est en pause, `rythme.py` espace les débats de routine. Dès qu'elles répondent de nouveau, le rythme normal revient. Un mouvement brusque du marché déclenche quand même un débat.

| Mode | Avocats | Juge | Juge d'appel |
|---|---|---|---|
| `economie` | rapide | standard | fort |
| `equilibre` | standard | fort | fort |
| `qualite` | fort | fort | fort |
| `auto` | économie en routine, équilibre quand le marché bouge fort | | |

---

## 7. Du Verdict au Signal : les garde-fous

`signaux.calculer` est une **fonction pure** : elle reçoit le Verdict, le marché, les règles et la position, et renvoie soit un plan d'ordre, soit la raison du refus. Aucune IA ne peut changer ces seuils.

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

**Espérance** : `E = p × gain_net − (1 − p) × perte_nette`, en multiples du risque (R), frais Binance compris (0,1 % par côté). Spot uniquement : ni levier, ni vente à découvert.

---

## 8. Cycle de vie d'un Signal

Les passages entre statuts sont listés dans `registre_signaux.TRANSITIONS`. Un passage non prévu est refusé par la base elle-même (`update ... where statut in (...)`).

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

À chaque clôture, l'Évaluateur (`systeme/evaluateur.py`) calcule le résultat en R et écrit une leçon (voir partie 10).

---

## 9. Cycle de vie d'un Ordre Binance

`systeme/ordres.py` est le **seul** module qui parle à l'API d'ordres. Ses statuts sont listés dans `ordres.TRANSITIONS`, et un `assert` vérifie au chargement qu'aucun statut n'est oublié.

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

**Contrôles avant envoi** (`verifier_avant_envoi`) : montant maximum (200 USDT par défaut), écart entre le prix prévu et le prix actuel (0,5 % maximum), solde suffisant, clés présentes. Les requêtes sont signées en HMAC-SHA256 avec les clés lues dans les variables d'environnement.

> [!IMPORTANT]
> En argent réel, le passage `A_VALIDER → ENVOYE` n'existe **que** depuis un clic humain dans le tableau de bord (`valider(oid, par=...)`, paramètre `par` obligatoire). Ce garde-fou est dans le code, pas dans une IA.

---

## 10. L'apprentissage

Le bot apprend par plusieurs boucles de rétroaction. Elles partent toutes des **résultats mesurés sur les vrais prix**, jamais du jugement d'une IA sur elle-même.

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

| Mécanisme | Fichier | Démarre | Effet |
|---|---|---|---|
| Souvenirs | `souvenirs.py` | Toujours | Trois couches (court, moyen, long terme), comme dans l'article FinMem. Leur importance vient des résultats. Les plus proches sont retrouvés par similarité vectorielle. |
| Leçon d'occasion manquée | `resultat.py` | Toujours | Un `ATTENDRE` suivi d'une hausse jusqu'à l'objectif crée une leçon, écrite par le code. |
| Règles apprises | `regles.py` | 3 cas concordants | Règles « bonne » ou « à éviter » par sens, régime et tranche d'ADX. Elles naissent et meurent selon les résultats. |
| Calibration | `resultat.py` | 30 notes par juge | La chance de gain `p` est plafonnée par le taux réel observé pour ce juge à cette confiance. |
| Choix du juge | `llm.py` | 30 notes par juge | Un juge dont le score de Brier est mauvais passe après les autres. |
| Méta-étiquetage | `apprentissage.py` | 300 notes, et seulement s'il bat la base en test « marche en avant » | Un modèle apprend quand suivre le juge. Il ne peut que bloquer un achat. |

Quand un seuil est atteint, le bot prévient une seule fois : une ligne `🔔 IMPORTANT` dans le journal, une alerte dans la ville et une ligne dans `A FAIRE - IMPORTANT.md`.

---

## 11. Notation des Verdicts : la triple barrière

Chaque Verdict, même `ATTENDRE`, est noté 72 h après le débat avec la méthode des **trois barrières** (López de Prado). On simule un achat au prix du débat sur les bougies de 1 minute qui suivent.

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

Le résultat `r` est **net de frais** et exprimé en multiples du risque. La même fonction (`resultat.r_net`) sert partout : Évaluateur, Rejeu, taux de base et modèle appris. Il n'y a donc qu'une seule définition du « bon résultat ».

**Calibration** : pour chaque juge, on compare la chance annoncée (la confiance pour `ACHAT`, `1 − confiance` sinon) au taux réel de réussite, avec le score de Brier : `moyenne de (p − résultat)²`. Plus il est bas, mieux le juge sait ce qu'il sait.

---

## 12. Le Rejeu sans fuite du futur

`systeme/rejeu.py` refait des débats à des dates passées. Tout ce que voit l'IA est coupé à la date rejouée.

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

Les statistiques sont honnêtes : Sharpe dégonflé par le nombre d'essais, probabilité que le Sharpe soit positif (PSR), comparaison avec « acheter et garder » (`systeme/evaluation.py`, `systeme/statistiques.py`).

---

## 13. La mémoire : schéma de la base

Tout est dans `donnees/memoire.sqlite` (jamais publié). Les tables principales :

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

Les appels aux IA sont notés dans `appels` (modèle, rôle, succès, durée). Autres tables : `actualites`, `sources_vues`, `rejeux`, `essais`, `mesures`, `comptabilite`, `consommation`, `peur_avidite`, `rappels`, `souvenirs_attente`, `meta`.

---

## 14. Le tableau de bord et sa sécurité

`systeme/ville.py` sert le tableau de bord (vue 3D, placements, contrôle). Il n'écoute que sur `127.0.0.1`.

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

| Protection | Contre |
|---|---|
| Écoute sur `127.0.0.1` seulement | Accès depuis le réseau |
| Vérification de l'en-tête `Host` | DNS rebinding |
| Jeton secret dans un en-tête | Requêtes d'autres sites (CSRF) |
| `Content-Type: application/json` obligatoire | Formulaires piégés |
| Liste fermée d'actions | Actions imprévues |
| CSP avec nonce, `X-Frame-Options: DENY` | Scripts injectés (XSS), clickjacking |
| Fichiers en liste blanche | Lecture de fichiers hors du dossier |

---

## 15. Principes de conception

1. **Les IA proposent, le code décide.** Garde-fous, tailles, espérance et envoi d'ordre sont en Python, testés.
2. **Par défaut : ne rien faire.** `ATTENDRE` est le Verdict par défaut. Une IA indisponible ou une réponse illisible mène à ne pas trader.
3. **Une seule définition de chaque chose.** Un calcul de résultat (`r_net`), une liste de transitions par objet, un module qui parle à Binance (voir l'[ADR 0001](adr/0001-ordres-binance-sans-seam-bourse-commun.md)).
4. **Rien ne vient du futur.** Toute lecture de données accepte une date limite (`a_la_date`, `avant`).
5. **Apprendre des résultats, pas des opinions.** Les importances, règles et calibrations viennent de résultats mesurés, jamais d'une IA qui se note elle-même.
6. **Gratuit d'abord.** Des IA gratuites via OmniRoute, des IA locales via Ollama, un mode économie quand les quotas manquent.
7. **Tout est testé.** Environ 450 tests automatiques (`python -m unittest discover -s tests`).
