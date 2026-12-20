# Sécurité

## Tu as trouvé une faille ?

Merci de ne pas ouvrir d'issue publique. Passe plutôt par l'onglet **Security**, puis **Report a vulnerability** : le message n'arrive qu'à moi. Je réponds dès que je peux.

## Ce que j'ai mis en place

Le bot peut envoyer des ordres, donc j'ai été assez strict là-dessus :

- Aucune clé dans le code. Les clés Binance sont lues dans les variables d'environnement, celles des IA restent dans OmniRoute.
- Le tableau de bord n'écoute que sur `127.0.0.1`. La page reçoit un jeton secret, le serveur vérifie l'en-tête `Host` et n'accepte qu'une courte liste d'actions. Il envoie aussi une politique CSP avec nonce, `X-Frame-Options: DENY` et `nosniff`.
- En argent réel, un ordre ne part que si quelqu'un clique sur « Valider » dans le tableau de bord. C'est écrit dans le code, pas confié à une IA.
- Les limites de risque (risque par trade, taille maximale, rapport gain/risque, espérance minimum) sont dans le code aussi, et aucune IA ne peut les assouplir.
- Les réponses des IA sont vérifiées (JSON strict) avant d'être utilisées.

## Si tu l'utilises

- Commence par le Testnet Binance, toujours.
- Ne donne jamais le droit de retrait à une clé Binance.
- N'ouvre pas le port 8770 sur Internet : pas de redirection de port, pas de proxy public.
