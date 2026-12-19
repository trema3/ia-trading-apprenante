"""Tâches périodiques de la boucle (19/12/2026, revue d'architecture n°4).

Avant, la boucle tenait 9 horloges « dernier_* » et répétait pour chaque tâche : « l'heure est-elle venue ? », « faut-il
la faire ? », « et si elle plante ? ». Ici, chaque tâche est une ligne (nom, période, condition, action) et un seul
Calendrier décide qui tourne à chaque tic, dans l'ordre de la liste, et applique la même règle d'échec à toutes :
une tâche qui plante est reportée (message au journal) et n'empêche jamais les suivantes de tourner.

- période : en secondes, nombre ou fonction (relue à chaque tic : un changement de config.json compte tout de suite) ;
  0 = à chaque tic.
- quand : fonction sans argument ; faux → la tâche attend, et son horloge n'est PAS remise à zéro (elle tournera dès
  que la condition sera vraie).
- action : fonction async qui reçoit l'heure du tic (secondes).
L'horloge est passée à tic() : les tests avancent le temps à la main.
"""
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional, Union

from .config import journal


@dataclass
class Tache:
    nom: str
    periode: Union[float, Callable[[], float]]
    action: Callable[[float], Awaitable[None]]
    quand: Optional[Callable[[], bool]] = None
    discret: bool = False  # échec noté en « debug » seulement (ex. relevé des prix toutes les 30 s)
    derniere: float = field(default=0.0)

    def due(self, maintenant):
        periode = self.periode() if callable(self.periode) else self.periode
        return maintenant - self.derniere >= float(periode) and (self.quand is None or bool(self.quand()))


class Calendrier:
    def __init__(self, taches):
        self.taches = list(taches)

    def tache(self, nom):
        return next(t for t in self.taches if t.nom == nom)

    async def tic(self, maintenant):
        """Fait tourner, dans l'ordre, les tâches dont l'heure est venue. → noms des tâches lancées."""
        faites, depart, t0 = [], maintenant, time.monotonic()
        for t in self.taches:
            maintenant = depart + int(time.monotonic() - t0)  # revue n°6 (B6) : heure réelle (à la seconde), pas celle du début du tic
            try:
                if not t.due(maintenant):
                    continue
            except Exception as e:
                journal.warning(f"   {t.nom} : condition illisible ({type(e).__name__} {str(e)[:120]})")
                continue
            t.derniere = maintenant
            faites.append(t.nom)
            try:
                await t.action(maintenant)
            except Exception as e:
                (journal.debug if t.discret else journal.warning)(f"   {t.nom} reporté : {type(e).__name__} {str(e)[:150]}")
        return faites
