"""Étape 5 (17/12/2026) : état du marché (régime) — Q10."""
import math
import os
import sys
import tempfile

os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest  # noqa: E402

from systeme import regime  # noqa: E402


def bougies(prix, ecart=0.002):
    sortie, avant = [], prix[0]
    for p in prix:
        h, l = max(p, avant) * (1 + ecart), min(p, avant) * (1 - ecart)
        sortie.append({"o": avant, "h": h, "l": l, "c": p, "v": 1.0})
        avant = p
    return sortie


def montee(n=200, pas=0.004):
    return [100 * (1 + pas) ** i for i in range(n)]


def plat(n=200):
    return [100 + 0.3 * math.sin(i * 1.7) for i in range(n)]


class Regime(unittest.TestCase):
    def test_hausse(self):
        self.assertEqual(regime.calculer(bougies(montee()))["etat"], "haussier")

    def test_baisse(self):
        self.assertEqual(regime.calculer(bougies(list(reversed(montee()))))["etat"], "baissier")

    def test_plat(self):
        self.assertEqual(regime.calculer(bougies(plat()))["etat"], "plat")

    def test_pas_assez_de_bougies(self):
        self.assertEqual(regime.calculer(bougies(montee(30)))["etat"], "inconnu")

    def test_bougie_en_cours_ignoree(self):
        b = bougies(montee())
        avant = regime.calculer(b)
        b[-1] = {"o": 1, "h": 1e9, "l": 0.5, "c": 1, "v": 1}  # bougie en cours délirante
        self.assertEqual(regime.calculer(b), avant)

    def test_zone_tampon(self):
        # Montée nette puis UNE seule bougie plate en bout : pas assez pour changer d'état.
        p = montee()
        b = bougies(p + [p[-1]])
        self.assertEqual(regime.calculer(b, bougie_en_cours=False)["etat"], "haussier")

    def test_volatilite_haute_puis_bande_tampon(self):
        calme = [100 + 0.05 * math.sin(i) for i in range(400)]
        agite = calme + [100 + (8 if i % 2 else -8) for i in range(30)]
        self.assertEqual(regime.calculer(bougies(agite, 0.0005), {"historique_etats": 60})["volatilite"], "haute")
        self.assertEqual(regime.calculer(bougies(calme, 0.0005))["volatilite"], "normale")

    def test_efficacite(self):
        self.assertAlmostEqual(regime.efficacite(list(range(30))), 1.0)
        self.assertLess(regime.efficacite([100, 101] * 15), 0.1)

    def test_seuils_lus_dans_les_reglages(self):
        # ADX impossible à atteindre → jamais « haussier ».
        self.assertNotEqual(regime.calculer(bougies(montee()), {"adx_tendance": 101})["etat"], "haussier")




class LectureTauxDeBase(unittest.TestCase):
    """19/12/2026 : la conclusion du taux de base est écrite par le code (le juge lisait 27 % / +0,41 R à l'envers)."""
    def test_peu_de_gagnants_mais_r_positif_est_favorable(self):
        from systeme import taux_de_base
        t = taux_de_base.lecture("oui", {"cas": 309, "gagnants_pct": 27, "r_moyen": 0.41})
        self.assertTrue(t.startswith("FAVORABLE"))
        self.assertIn("+0.41 R", t)

    def test_les_autres_cas(self):
        from systeme import taux_de_base
        self.assertTrue(taux_de_base.lecture("non", {"cas": 300, "gagnants_pct": 40, "r_moyen": -0.2}).startswith("DÉFAVORABLE"))
        self.assertTrue(taux_de_base.lecture("faible", {"cas": 300, "gagnants_pct": 30, "r_moyen": 0.05}).startswith("NEUTRE"))
        self.assertTrue(taux_de_base.lecture(None, {"cas": 12}).startswith("PAS DE CONCLUSION"))


if __name__ == "__main__":
    unittest.main()
