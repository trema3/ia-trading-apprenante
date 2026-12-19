# Les ordres Binance gardent leur propre accès, séparé de la lecture du marché

Revue d'architecture du 18/12/2026 : un seam « Bourse » commun (Testnet / argent réel / faux) a été proposé puis écarté.
`ordres.py` est déjà testable (`appel=` / `public=` remplacés par un faux Binance) et contient les garde-fous de l'argent réel
(clic humain « Valider » codé en dur, spot seulement) : le remanier apporte peu et risque de les affaiblir.
`marche.py` lit les prix publics du vrai Binance même quand les ordres partent sur Testnet : ce n'est pas le même accès.

## Considered Options

- Un seul adapter Binance pour le marché et les ordres : refusé, les deux ne parlent pas au même Binance.
- Un objet Bourse par mode passé à `preparer` / `valider` / `suivre` : refusé pour l'instant, gain surtout cosmétique.
