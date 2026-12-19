# Sécurité

## Signaler une faille

Merci de **ne pas ouvrir d'issue publique** pour une faille. Utilisez l'onglet **Security → Report a vulnerability** de ce dépôt (signalement privé GitHub).

## Ce que le projet protège

- **Aucune clé dans le code** : clés Binance lues dans les variables d'environnement, clés d'IA rangées dans OmniRoute.
- **Tableau de bord local seulement** : il n'écoute que sur `127.0.0.1`. Un jeton secret est injecté dans la page, l'en-tête `Host` est vérifié et les actions forment une liste fermée. En-têtes `X-Frame-Options: DENY`, `nosniff` et CSP avec nonce.
- **Argent réel** : un ordre réel ne part **que** sur un clic humain « Valider » dans le tableau de bord. Ce garde-fou est dans le code, pas dans une IA.
- **Garde-fous de risque** dans le code : risque par trade, taille maximale, ratio gain/risque, espérance minimum. Aucune IA ne peut les assouplir.
- **Les IA ne font que proposer** : leurs réponses sont validées par le code (JSON strict) avant tout usage.

## Bonnes pratiques pour vous

- Commencez **toujours** par le Testnet Binance.
- Ne donnez jamais à une clé Binance le droit de **retrait**.
- N'exposez jamais le port 8770 sur Internet (pas de redirection de port, pas de proxy public).
