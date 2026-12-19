# Option 2 — argent réel automatique avec limites : questions à trancher

Statut : **proposé le 19/12/2026, rien n'est décidé ni codé.** C'est l'utilisateur qui tranche chaque point.
Aujourd'hui, en argent réel, chaque ordre attend toujours le clic « Valider » (garde-fou inchangé).
Chaque question vient avec la réponse que je recommande et sa raison. Une fois tranchées, les réponses deviennent
un ADR (`docs/adr/0002-...`), puis le code est écrit.

## A. Quand l'option 2 peut-elle s'allumer ?

1. **Faut-il d'abord atteindre le seuil de fiabilité déjà choisi** (100 Signaux terminés, 6 mois, gain net après frais ≥ 0,
   perte max 10 % du capital, réussite ≥ 45 %) ?
   *Recommandé : oui, sans exception.* C'est la seule preuve que la stratégie gagne. Aujourd'hui : 0 signal terminé.
2. **Qui allume l'option 2 ?** *Recommandé : toi seul, par un réglage écrit à la main + une confirmation sur le tableau.*
   Le bot ne peut jamais l'allumer lui-même, même si le seuil est atteint.

## B. Les limites fermes (codées, impossibles à dépasser par l'IA)

3. **Montant maximal par ordre ?** *Recommandé : un montant fixe en USDT (ex. 20 USDT), pas un % du capital.*
   Un montant fixe ne grossit pas tout seul si le capital ou une erreur de calcul gonfle.
4. **Nombre maximal d'ordres par jour ?** *Recommandé : 2.* Le bot ne débat qu'environ une fois par quart d'heure ;
   les achats mesurés sont rares (quelques-uns par semaine) : plus de 2 par jour signale un problème.
5. **Positions ouvertes en même temps ?** *Recommandé : 3 au maximum, une seule par crypto.*
6. **Stop obligatoire ?** *Recommandé : oui, ordre OCO posé chez Binance dans la minute qui suit le remplissage ;*
   si l'OCO échoue, revente immédiate au marché et arrêt de l'option 2.
7. **Perte du jour qui arrête tout ?** *Recommandé : 3 % du capital réel engagé, ou 2 stops touchés le même jour.*
   Arrêt jusqu'à ce que tu le relances toi-même (pas de reprise automatique le lendemain).
8. **Perte totale qui arrête tout ?** *Recommandé : 10 % du capital (même chiffre que le seuil de fiabilité).*

## C. Ce que l'option 2 a le droit d'acheter

9. **Seulement les Achats mesurés (rebond de capitulation, cassure 7 j avec BTC haussier), ou aussi les ACHAT du juge ?**
   *Recommandé : seulement les Achats mesurés, ET seulement si le juge ne s'y oppose pas avec un fait précis.*
   Ce sont les seules règles mesurées gagnantes sur une période jamais vue ; le juge seul n'a jamais été mesuré.
10. **Quelles cryptos ?** *Recommandé : la liste suivie actuelle, et seulement celles où le type mesuré était gagnant
    sur la période jamais vue.*

## D. Pannes et cas tordus

11. **Si les IA ne répondent plus ?** *Recommandé : aucun nouvel achat ; les positions restent protégées par l'OCO et la
    revente à 72 h (sans IA).*
12. **Si Binance ne répond pas, ou répond une erreur inconnue ?** *Recommandé : aucun nouvel essai d'achat ce jour-là,
    alerte sur le tableau ; ne jamais réessayer un ordre d'achat sans vérifier qu'il n'est pas déjà passé.*
13. **Si le PC s'éteint ?** *Recommandé : rien à faire de spécial : l'OCO est chez Binance. Au redémarrage, le bot relit
    les ordres ouverts avant toute chose.*
14. **Revente forcée à 72 h en argent réel ?** *Recommandé : oui, mais seulement pour les ordres de l'option 2*
    (aujourd'hui elle ne concerne que les achats mesurés ; à vérifier qu'elle ne touche jamais un ordre que tu as passé
    toi-même).

## E. Clés et contrôle

15. **Clé API Binance réelle :** *Recommandé : clé « trading spot » seulement, retrait DÉSACTIVÉ, liste d'adresses IP
    autorisées = ton PC.* C'est toi qui la crées et la saisis (Claude ne saisit jamais de clé).
16. **Comment tu suis ?** *Recommandé : chaque ordre réel apparaît en rouge sur le tableau + note dans le journal ;
    un bouton « Tout arrêter » coupe l'option 2 et annule les ordres d'achat en attente (sans toucher aux stops).*
