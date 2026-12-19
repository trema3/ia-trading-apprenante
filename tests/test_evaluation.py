"""Évaluation honnête (étape 9) : statistiques sur des séries connues, références sur des bougies fabriquées,
compteur d'essais, date limite des modèles, « juste » = bat acheter-et-garder."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import math
import random
import unittest
from datetime import datetime, timezone
from unittest import mock

from systeme import evaluateur, evaluation as E, memoire, statistiques as S
from systeme.config import CONFIG, frais_effectifs_pct

H = random.Random(7)


def ar(phi, n):
    x = [0.0]
    for _ in range(n - 1):
        x.append(phi * x[-1] + H.gauss(0, 1))
    return x


class Statistiques(unittest.TestCase):
    def test_student_connu(self):
        self.assertAlmostEqual(S._t_student_cdf(2.0, 10), 0.96331, places=4)
        self.assertAlmostEqual(S._t_student_cdf(-1.0, 30), 0.16265, places=4)

    def test_psr_et_min_trl(self):
        bon = [0.002 + 0.01 * H.gauss(0, 1) for _ in range(500)]
        self.assertGreater(S.psr(bon), 0.95)
        self.assertLess(S.psr([-x for x in bon]), 0.05)
        self.assertIsNone(S.min_trl([-x for x in bon]))
        self.assertGreater(S.min_trl(bon), 10)
        self.assertLess(S.psr_degonfle(bon, 100), S.psr(bon))  # plus d'essais = moins de crédit
        self.assertEqual(S.sharpe_attendu_au_hasard(bon, 1), 0.0)

    def test_politis_white_sur_ar1(self):
        """AR(1) φ = 0,5 : longueur théorique ≈ 17 pour 2 000 points ; bruit blanc : très courte."""
        self.assertTrue(10 <= S.longueur_blocs_brute(ar(0.5, 2000)) <= 25)
        self.assertLessEqual(S.longueur_blocs_brute([H.gauss(0, 1) for _ in range(2000)]), 4)
        self.assertEqual(S.longueur_blocs([H.gauss(0, 1) for _ in range(500)]), 2)  # bornée 2-20

    def test_comparaison_deux_tests_d_accord(self):
        ref = [0.01 * H.gauss(0, 1) for _ in range(250)]
        pareil = [x + 0.0005 * H.gauss(0, 1) for x in ref]
        mieux = [x + 0.004 + 0.001 * H.gauss(0, 1) for x in ref]
        self.assertEqual(S.comparer_a_reference(pareil, ref, tirages=300)["verdict"], "pas de différence prouvée")
        self.assertEqual(S.comparer_a_reference(mieux, ref, tirages=300)["verdict"], "mieux")
        self.assertEqual(S.comparer_a_reference([-x for x in mieux], ref, tirages=300)["verdict"], "moins bien")
        court = S.comparer_a_reference(mieux[:60], ref[:60], tirages=200)
        self.assertTrue(court["indicatif"])
        self.assertIn("NORMAL", court["explication"])

    def test_pesaran_timmermann(self):
        reel = [H.random() < 0.6 for _ in range(400)]
        self.assertLess(S.pesaran_timmermann(reel, reel)["p"], 0.001)
        self.assertGreater(S.pesaran_timmermann([True] * 400, reel) or {"p": 1}["p"], 0.05)  # toujours « hausse » : aucun talent

    def test_brier(self):
        self.assertEqual(S.brier([0.5, 0.5], [True, False]), 0.25)
        self.assertEqual(S.brier([1.0, 0.0], [True, False]), 0.0)


def bougie(jour, prix, heure=0):
    t = datetime(2027, 1, jour, heure, tzinfo=timezone.utc).timestamp() * 1000
    return {"t": t, "o": prix, "h": prix, "l": prix, "c": prix}


class References(unittest.TestCase):
    def test_acheter_garder_et_ema(self):
        jours = [datetime(2027, 1, d).date() for d in range(1, 6)]
        g = E.serie_acheter_garder([bougie(d, 100 + 10 * d) for d in range(1, 6)], jours)
        f = frais_effectifs_pct() / 100
        self.assertAlmostEqual(g[jours[0]], -2 * f)
        self.assertAlmostEqual(g[jours[1]], 120 / 110 - 1)  # jour 1 = 110, jour 2 = 120
        h1 = [bougie(1 + i // 24, 100 + i, i % 24) for i in range(96)]  # hausse régulière : EMA20 > EMA50 → acheté
        e = E.serie_ema(h1, jours)
        self.assertGreater(e[jours[3]], 0)
        self.assertEqual(e[jours[0]], 0.0)  # avant 50 bougies : dehors

    def test_date_limite_et_series(self):
        sig = lambda cree, fin, r: {"cree_le": cree, "cloture_le": fin, "resultat_r": r,
                                   "json": json.dumps({"taille": {"risque_usdt": 100}})}
        avec = [sig("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", 2.0),
                sig("2027-01-01T00:00:00Z", "2027-01-02T10:00:00Z", 2.0),
                sig("2027-01-03T00:00:00Z", "2027-01-03T12:00:00Z", -1.0)]
        with mock.patch.dict(CONFIG, {"date_limite_modeles": "2026-12-17T00:00:00Z"}):
            v = E.evaluer(avec, 10000, quand=datetime(2027, 1, 5, tzinfo=timezone.utc))
        self.assertEqual((v["signaux_comptes"], v["ecartes_avant_date_limite"], v["jours"]), (2, 1, 5))
        self.assertAlmostEqual(v["bot"]["rendement_pct"], round(100 * ((1.02) * (0.99) - 1), 2))
        with mock.patch.dict(CONFIG, {"date_limite_modeles": "2028-01-01T00:00:00Z"}):
            self.assertEqual(E.evaluer(avec, 10000)["signaux_comptes"], 0)


class Essais(unittest.TestCase):
    def test_compteur(self):
        memoire.executer("delete from essais")
        self.assertEqual(E.noter_essai_si_change(), 1)
        self.assertEqual(E.noter_essai_si_change(), 1)  # rien n'a changé
        with mock.patch.dict(CONFIG, {"ratio_gain_risque_min": 9.9}):
            self.assertEqual(E.noter_essai_si_change(), 2)
        self.assertEqual(E.noter_essai("vérification"), 3)


class Juste(unittest.TestCase):
    SIG = {"entree": {"prix": 100.0}, "stop_loss": 98.0, "prix_reference": 100.0}

    def test_bat_acheter_garder(self):
        # +2 R = +4 % ; acheter et garder jusqu'à 104 ≈ +3,7 % après frais → le signal bat le marché
        self.assertTrue(evaluateur.bat_acheter_garder(self.SIG, 2.0, 104.0))
        # +0,5 R = +1 % alors que garder jusqu'à 110 rapportait ~+9,7 % : gagnant mais PAS juste
        self.assertFalse(evaluateur.bat_acheter_garder(self.SIG, 0.5, 110.0))
        # perte −1 R (−2 %) quand le marché a fait −5 % : le stop a protégé → juste
        self.assertTrue(evaluateur.bat_acheter_garder(self.SIG, -1.0, 95.0))
        self.assertTrue(evaluateur.bat_acheter_garder({}, 1.0, None))  # prix illisibles : R > 0

    def test_glissement_jamais_baisse(self):
        with mock.patch.dict(CONFIG, {"glissement_pct": 0.0, "frais_pct": 0.1}):
            self.assertAlmostEqual(frais_effectifs_pct(), 0.15)


if __name__ == "__main__":
    unittest.main()
