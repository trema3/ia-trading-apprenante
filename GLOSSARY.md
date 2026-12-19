# Orchestrateur de trading

Un bot qui fait débattre des IA sur une crypto, transforme le verdict en signal d'achat ou de sortie, puis le suit jusqu'à son résultat pour apprendre.

## Décider

**Tour de décision** :
Un passage complet sur une crypto : **Photo du marché**, **Débat**, **Verdict**, puis éventuellement un **Signal**, une **Proposition** et un **Ordre**.
_Avoid_ : cycle (nom historique de la commande), boucle

**Photo du marché** :
L'état d'une crypto à un instant : prix, bougies, indicateurs, **Régime**.
_Avoid_ : instantané, snapshot

**Débat** :
L'échange entre l'avocat haussier, l'avocat baissier et le **Juge** sur une **Photo du marché**.

**Juge** :
L'IA qui tranche le **Débat** et rend le **Verdict**.

**Verdict** :
La décision du **Juge** : ACHAT, ATTENDRE ou SORTIE, avec sa confiance et ses raisons.
_Avoid_ : avis (réservé à l'avis seul du juge avant le débat)

**Dossier du Juge** :
Toutes les preuves données au **Juge** pour un **Débat** : **Photo du marché**, analyses vidéo, actualités, **Taux de base**, **Souvenirs**, **Règles apprises**.
_Avoid_ : contexte (nom interne)

**Régime** :
L'état de fond du marché (tendance, range…) au moment d'une **Photo du marché**.

**Taux de base** :
Ce qui s'est passé, en moyenne, dans les situations passées pareilles à celle d'aujourd'hui.

**Type d'achat mesuré** :
Une situation (rebond après forte chute, cassure du plus haut 7 j avec BTC en hausse) dont l'avantage est mesuré sur 4 ans et 10 cryptos, avec sa sortie.

**Sortie mesurée** :
La façon de sortir qui a été mesurée avec les **Types d'achat mesurés** : stop à 3 ATR, objectif lointain, et **Revente forcée** après 72 h.

**Revente forcée** :
La vente au marché d'une **Position** à la fin de la durée de sa **Sortie mesurée**, si ni le stop ni l'objectif n'ont été touchés. Sur **Testnet** seulement : en **Argent réel**, aucune vente ne part sans clic.

**Achat mesuré** :
Un **Signal** d'achat créé automatiquement, sur Testnet seulement, quand un **Type d'achat mesuré** est présent, même si le **Verdict** dit ATTENDRE.

## Signaux et ordres

**Signal** :
Une décision chiffrée tirée d'un **Verdict** : achat (entrée, stop, objectif, taille) ou sortie d'une **Position**.
_Avoid_ : trade, alerte

**Position** :
Un **Signal** d'achat dont l'entrée a été exécutée et qui n'est pas encore clos.

**Statut d'un signal** :
Où en est un **Signal** : en attente, en cours, sortie demandée, puis gagnant, perdant, clôturé, expiré, annulé ou traité.

**Signal terminé** :
Un **Signal** gagnant, perdant ou clôturé : le seul qui compte dans la réussite (ni expiré ni annulé).

**R** :
Le résultat d'un **Signal** mesuré en multiples du risque pris (perte au stop = −1 R).

**Proposition** :
Un **Signal** d'achat rejoué en argent fictif et revu par l'IA locale.

**Ordre** :
Un **Signal** d'achat envoyé (ou prêt à l'être) sur Binance, en Testnet ou en argent réel.

**Statut d'un ordre** :
Où en est un **Ordre** : à valider, puis refusé, expiré, bloqué ou envoyé ; une fois acheté, à protéger, protégé, à revendre ou non protégé ; enfin fermé ou annulé. Seuls certains passages sont permis (un ordre fermé ne redevient jamais protégé).

**Protection** :
Le stop et l'objectif posés chez Binance juste après l'achat d'un **Ordre**. Un **Ordre** acheté sans protection est « à protéger » jusqu'à ce qu'elle soit posée.

**Sortie demandée** :
La décision du **Juge** de fermer une **Position** ; elle ferme la **Position** fictive et, sur **Testnet**, revend l'**Ordre** lié (en **Argent réel** : alerte seulement).

**Testnet** :
Le Binance d'essai, en faux argent : les **Ordres** y partent sans clic.
_Avoid_ : démo, papier

**Argent réel** :
Le vrai compte Binance : un **Ordre** n'y part qu'après le clic « Valider » de l'humain.

## Mémoire

**Souvenir** :
Un texte figé (analyse, débat ou leçon) rangé avec sa date, sa source et son importance, retrouvé par ressemblance avant un **Débat**.

**Leçon** :
Un **Souvenir** qui relie une situation passée à ce qui s'est vraiment passé ensuite.

**Tiroir** :
La durée de vie d'un **Souvenir** : exceptionnel (court), situationnel (moyen) ou durable (long).
_Avoid_ : couche (nom interne)

**Règle apprise** :
Une conclusion tirée des **Signaux terminés** (par condition de marché) et donnée au **Juge**.

**Rejeu** :
Un **Tour de décision** joué à une date passée, sans rien savoir de ce qui a suivi.
_Avoid_ : backtest

## IA

**Fournisseur** :
Un service qui loue des modèles d'IA (Cohere, Gemini, Groq…), ou l'IA locale du PC.

**Santé des IA** :
Ce que les appels des dernières heures disent de chaque modèle et de chaque **Fournisseur** : fiable, fragile, en panne ou pas essayé.
_Avoid_ : statistiques des modèles (vue sur 7 jours, pour l'historique seulement)

**Tâche périodique** :
Un travail que le bot refait à intervalle régulier (débat, évaluation, actualités, suivi des **Ordres**…), avec sa période et sa condition.

**Choix du modèle** :
L'ordre dans lequel les modèles sont essayés pour un rôle du **Débat**, tiré de la **Santé des IA** : les modèles en panne en dernier, et le **Juge** chez un autre **Fournisseur** que les avocats quand c'est possible.
