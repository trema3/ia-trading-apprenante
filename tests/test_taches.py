"""19/12/2026 (revue n°4) : le Calendrier des tâches périodiques, testé avec une horloge avancée à la main."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import unittest

from systeme.taches import Calendrier, Tache


def _tic(cal, t):
    return asyncio.run(cal.tic(t))


class Calendrier_(unittest.TestCase):
    def setUp(self):
        self.faits = []

        def action(nom, plante=False):
            async def f(_):
                self.faits.append(nom)
                if plante:
                    raise RuntimeError("panne")
            return f
        self.action = action

    def test_periodes_et_ordre(self):
        cal = Calendrier([Tache("a", 0, self.action("a")), Tache("b", 60, self.action("b"))])
        self.assertEqual(_tic(cal, 1000), ["a", "b"])
        self.assertEqual(_tic(cal, 1030), ["a"])
        self.assertEqual(_tic(cal, 1060), ["a", "b"])

    def test_une_panne_n_arrete_pas_les_suivantes(self):
        cal = Calendrier([Tache("plante", 0, self.action("plante", plante=True)), Tache("ok", 0, self.action("ok"))])
        _tic(cal, 10)
        self.assertEqual(self.faits, ["plante", "ok"])

    def test_condition_fausse_garde_l_horloge(self):
        ouvert = {"v": False}
        cal = Calendrier([Tache("c", 60, self.action("c"), quand=lambda: ouvert["v"])])
        _tic(cal, 1000)
        ouvert["v"] = True
        self.assertEqual(_tic(cal, 1001), ["c"])  # pas besoin d'attendre 60 s de plus

    def test_periode_relue_a_chaque_tic(self):
        reglage = {"s": 100}
        cal = Calendrier([Tache("p", lambda: reglage["s"], self.action("p"))])
        _tic(cal, 1000)
        reglage["s"] = 10
        self.assertEqual(_tic(cal, 1010), ["p"])


if __name__ == "__main__":
    unittest.main()
