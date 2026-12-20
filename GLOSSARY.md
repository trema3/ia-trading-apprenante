# Vocabulaire du projet

À force de travailler sur le bot, j'ai fini par fixer des mots précis pour chaque chose. Je les utilise partout : dans le code, dans les docs et dans les journaux. Quand un mot a un synonyme tentant que j'évite, je le signale, pour éviter les confusions.

## Décider

**Tour de décision**
Un passage complet sur une crypto : la Photo du marché, le Débat, le Verdict, puis parfois un Signal, une Proposition et un Ordre. (J'évite « cycle », l'ancien nom de la commande, et « boucle ».)

**Photo du marché**
L'état d'une crypto à un instant donné : prix, bougies, indicateurs et Régime. (Pas « snapshot ».)

**Débat**
L'échange entre l'avocat haussier, l'avocat baissier et le Juge, à partir d'une Photo du marché.

**Juge**
L'IA qui tranche le Débat et rend le Verdict.

**Verdict**
La décision du Juge : ACHAT, ATTENDRE ou SORTIE, avec sa confiance et ses raisons. (Je garde le mot « avis » pour l'avis que le juge donne seul, avant le débat.)

**Dossier du Juge**
Tout ce que le Juge reçoit pour un Débat : la Photo du marché, les analyses vidéo, les actualités, les Taux de base, les Souvenirs et les Règles apprises. (Dans le code, ça s'appelle encore « contexte ».)

**Régime**
L'état de fond du marché au moment de la Photo : tendance, range, etc.

**Taux de base**
Ce qui s'est passé en moyenne, dans le passé, dans des situations pareilles à celle d'aujourd'hui.

**Type d'achat mesuré**
Une situation précise dont j'ai mesuré l'avantage sur 4 ans et 10 cryptos, avec sa façon de sortir. Exemples : un rebond après une forte chute, ou la cassure du plus haut sur 7 jours quand le BTC monte.

**Sortie mesurée**
La façon de sortir mesurée avec les Types d'achat mesurés : stop à 3 ATR, objectif lointain, et Revente forcée au bout de 72 h.

**Revente forcée**
La vente au marché d'une Position quand la durée de sa Sortie mesurée est écoulée sans que le stop ni l'objectif aient été touchés. Seulement sur le Testnet : en Argent réel, aucune vente ne part sans clic.

**Achat mesuré**
Un Signal d'achat créé automatiquement quand un Type d'achat mesuré est présent, même si le Verdict dit ATTENDRE. Testnet uniquement.

## Signaux et ordres

**Signal**
Une décision chiffrée tirée d'un Verdict : un achat (entrée, stop, objectif, taille) ou la sortie d'une Position. (J'évite « trade » et « alerte ».)

**Position**
Un Signal d'achat dont l'entrée a été exécutée et qui n'est pas encore clos.

**Statut d'un signal**
Où en est un Signal : en attente, en cours, sortie demandée, puis gagnant, perdant, clôturé, expiré, annulé ou traité.

**Signal terminé**
Un Signal gagnant, perdant ou clôturé. C'est le seul qui compte dans le taux de réussite (un Signal expiré ou annulé ne compte pas).

**R**
Le résultat d'un Signal en multiples du risque pris. Une perte au stop vaut −1 R.

**Proposition**
Un Signal d'achat rejoué en argent fictif et relu par l'IA locale.

**Ordre**
Un Signal d'achat envoyé sur Binance (ou prêt à l'être), en Testnet ou en Argent réel.

**Statut d'un ordre**
Où en est un Ordre : à valider, puis refusé, expiré, bloqué ou envoyé. Une fois acheté : à protéger, protégé, à revendre ou non protégé. Et à la fin : fermé ou annulé. Seuls certains passages sont permis : par exemple, un ordre fermé ne redevient jamais protégé.

**Protection**
Le stop et l'objectif posés chez Binance juste après l'achat. Tant qu'ils ne sont pas posés, l'Ordre reste « à protéger ».

**Sortie demandée**
Quand le Juge décide de fermer une Position. Ça ferme la Position fictive et, sur le Testnet, revend l'Ordre lié. En Argent réel, ça déclenche seulement une alerte.

**Testnet**
Le Binance d'essai, en faux argent. Les Ordres y partent sans clic. (J'évite « démo » et « papier ».)

**Argent réel**
Le vrai compte Binance. Un Ordre n'y part qu'après un clic humain sur « Valider ».

## Mémoire et apprentissage

**Souvenir**
Un texte figé (une analyse, un débat ou une leçon) rangé avec sa date, sa source et son importance. Le bot retrouve les plus ressemblants avant chaque Débat.

**Leçon**
Un Souvenir qui relie une situation passée à ce qui s'est vraiment passé ensuite.

**Tiroir**
La durée de vie d'un Souvenir : exceptionnel (court), situationnel (moyen) ou durable (long). (Dans le code, c'est la « couche ».)

**Règle apprise**
Une conclusion tirée des Signaux terminés et des Verdicts notés, selon les conditions de marché, puis donnée au Juge.

**Verdict noté**
Un Verdict dont on a mesuré le résultat 72 h plus tard sur les vrais prix, avec la méthode des trois barrières. ATTENDRE et SORTIE sont notés aussi.

**Occasion manquée**
Un ATTENDRE suivi d'une montée jusqu'à l'objectif. Le bot en fait une Leçon.

**Calibration**
L'écart entre la confiance annoncée par un Juge et son taux de réussite réel, mesuré par le score de Brier.

**Méta-étiquetage**
Un modèle qui apprend, à partir des Verdicts notés, quand il vaut mieux suivre le Juge. Il peut seulement bloquer un achat.

**Rejeu**
Un Tour de décision joué à une date passée, sans rien savoir de ce qui a suivi. (J'évite « backtest ».)

## IA

**Fournisseur**
Un service qui fournit des modèles d'IA (Cohere, Gemini, Groq…), ou l'IA locale du PC.

**Santé des IA**
Ce que les appels des dernières heures disent de chaque modèle et de chaque Fournisseur : fiable, fragile, en panne ou pas encore essayé. (À ne pas confondre avec les statistiques des modèles sur 7 jours, qui servent seulement d'historique.)

**Tâche périodique**
Un travail que le bot refait à intervalle régulier (débat, évaluation, actualités, suivi des Ordres…), avec sa fréquence et sa condition.

**Choix du modèle**
L'ordre dans lequel les modèles sont essayés pour un rôle du Débat. Il découle de la Santé des IA et, pour les juges, de leur Calibration. Les modèles en panne passent en dernier, et le Juge vient si possible d'un autre Fournisseur que les avocats.
