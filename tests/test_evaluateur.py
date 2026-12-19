"""Évaluateur : rejoue un achat fictif sur des bougies 1 min, avec des règles prudentes."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme.evaluateur import simuler

T0 = 1_000_000  # création du signal (secondes)


def b(minute, o, h, l, c):
    return {"t": (T0 + minute * 60) * 1000, "o": o, "h": h, "l": l, "c": c}


def sim(bougies, **k):
    return simuler(100, 98, 104, T0, bougies, 2, 48, 0.1, **k)


class Simuler(unittest.TestCase):
    def test_en_attente(self):
        self.assertEqual(sim([b(0, 101, 102, 100.5, 101)])["statut"], "EN_ATTENTE")
        self.assertEqual(sim([])["statut"], "EN_ATTENTE")

    def test_expire(self):
        r = sim([b(0, 101, 102, 100.5, 101), b(121, 101, 101, 99, 100)])
        self.assertEqual((r["statut"], r["cloture_ts"], r["r"]), ("EXPIRE", T0 + 7200, None))
        self.assertEqual(sim([], fin_ts=T0 + 7201)["statut"], "EXPIRE")

    def test_execute_puis_objectif(self):
        r = sim([b(0, 101, 101, 99.5, 100), b(1, 100, 104.5, 100, 104)])
        self.assertEqual((r["statut"], r["rempli_ts"], r["cloture_ts"], r["prix_sortie"]), ("GAGNANT", T0, T0 + 60, 104))
        self.assertEqual(r["r"], round((104 * 0.999 - 100 * 1.001) / 2, 2))  # 1,9 R avec 0,1 % de frais

    def test_stop(self):
        r = sim([b(0, 101, 101, 99.5, 100), b(1, 100, 100, 97.5, 98)])
        self.assertEqual((r["statut"], r["prix_sortie"], r["r"]), ("PERDANT", 98, round((98 * 0.999 - 100.1) / 2, 2)))

    def test_meme_minute_compte_le_stop(self):
        self.assertEqual(sim([b(0, 101, 101, 99.5, 100), b(1, 100, 105, 97, 99)])["statut"], "PERDANT")

    def test_minute_de_l_entree(self):
        # entrée et objectif dans la même minute : l'objectif n'est pas compté ; entrée et stop : le stop l'est
        self.assertEqual(sim([b(0, 101, 105, 99.5, 104)])["statut"], "EN_COURS")
        r = sim([b(0, 101, 105, 97, 99)])
        self.assertEqual((r["statut"], r["prix_sortie"]), ("PERDANT", 98))

    def test_trou_de_cotation(self):
        r = sim([b(0, 101, 101, 99.5, 100), b(1, 95, 96, 94, 95)])
        self.assertEqual((r["statut"], r["prix_sortie"]), ("PERDANT", 95))
        self.assertLess(r["r"], -2)

    def test_rien_apres_l_horizon(self):
        apres = 48 * 60 + 5
        r = sim([b(0, 101, 101, 99.5, 100), b(1, 100, 101, 99, 100.5), b(apres, 101, 110, 90, 100)])
        self.assertEqual((r["statut"], r["cloture_ts"], r["prix_sortie"]), ("CLOTURE", T0 + 48 * 3600, 101))
        r = sim([b(0, 101, 101, 99.5, 100), b(1, 100, 101, 99, 100.5)], fin_ts=T0 + 49 * 3600)
        self.assertEqual((r["statut"], r["prix_sortie"]), ("CLOTURE", 100.5))
        self.assertEqual(sim([b(0, 101, 101, 99.5, 100)], fin_ts=T0 + 3600)["statut"], "EN_COURS")

    def test_reprise_et_achat_immediat(self):
        r = sim([b(5, 100, 104.2, 100, 104)], rempli_ts=T0 + 120)
        self.assertEqual((r["statut"], r["rempli_ts"]), ("GAGNANT", T0 + 120))
        self.assertEqual(sim([b(0, 101, 106, 100.5, 105)], rempli_ts=T0)["statut"], "EN_COURS")
        self.assertEqual(sim([b(0, 101, 106, 100.5, 105), b(1, 105, 106, 104, 105)], rempli_ts=T0)["statut"], "GAGNANT")

    def test_bougies_avant_le_signal_ignorees(self):
        self.assertEqual(sim([b(-3, 100, 105, 97, 99)])["statut"], "EN_ATTENTE")

    def test_signal_incoherent(self):
        res = simuler(100, 100, 104, T0, [b(0, 101, 101, 99, 100)], 2, 48, 0.1)
        self.assertEqual(res["statut"], "EXPIRE")  # écarté, pour ne pas bloquer les achats suivants
        self.assertIsNone(res["prix_sortie"])
        # déjà rempli : fermé au prix d'entrée et compté 0 R, au lieu de rester EN_COURS pour toujours
        res = simuler(100, 100, 104, T0, [b(0, 101, 101, 99, 100)], 2, 48, 0.1, rempli_ts=T0)
        self.assertEqual((res["statut"], res["cloture_ts"], res["prix_sortie"], res["r"]), ("CLOTURE", T0, 100, 0.0))


class AnalysesNeutres(unittest.TestCase):
    """Passe Opus 13/11 : une analyse « neutre » est jugée avec une tolérance qui grandit avec l'horizon."""
    def test_tolerance(self):
        from systeme.evaluateur import analyse_juste, tolerance_neutre_pct
        self.assertEqual(tolerance_neutre_pct(4), 2.0)
        self.assertAlmostEqual(tolerance_neutre_pct(24), 2.449, places=2)
        self.assertEqual(tolerance_neutre_pct(24 * 30), 8.0)
        self.assertTrue(analyse_juste("neutre", 2.07, 24))    # cas réel du 12/11 (Crypto Le Trone)
        self.assertFalse(analyse_juste("neutre", 3.0, 24))
        self.assertFalse(analyse_juste("neutre", -2.1, 4))
        self.assertTrue(analyse_juste("haussier", 0.5, 24) and analyse_juste("baissier", -0.5, 24))
        self.assertFalse(analyse_juste("haussier", 0.4, 24) or analyse_juste("baissier", -0.4, 24))
        with self.assertRaises(ValueError):
            analyse_juste("non_applicable", 0, 24)


class AnalysesAutreActif(unittest.TestCase):
    """18/12 (relecture Q05) : une analyse sur un autre actif que celui suivi n'est pas jugée avec son prix."""
    def test_meme_actif(self):
        from systeme import evaluateur
        from unittest import mock
        with mock.patch.dict(evaluateur.CONFIG, {"symbole": "BTCUSDT"}):
            for actif in (None, "", "BTCUSDT", "btc", "BTC/USDT"):
                self.assertTrue(evaluateur._meme_actif(actif), actif)
            for actif in ("ETHUSDT", "NVDA", "HYPE"):
                self.assertFalse(evaluateur._meme_actif(actif), actif)

    def test_autre_actif_ecarte_sans_prix(self):
        from systeme import evaluateur, memoire
        from unittest import mock
        aid = memoire.executer(
            "insert into analyses(cree_le, source_type, actif, biais, horizon_heures, prix_au_moment) values(?,?,?,?,?,?)",
            ("2020-01-01T00:00:00+00:00", "video", "ETHUSDT", "haussier", 4, 2000.0)).lastrowid
        with mock.patch.dict(evaluateur.CONFIG, {"symbole": "BTCUSDT"}), \
                mock.patch.object(evaluateur, "bougies", side_effect=AssertionError("prix BTC demandé")):
            evaluateur.evaluer_analyses()
        ligne = memoire.lignes("select evaluee, correcte from analyses where id=?", (aid,))[0]
        self.assertEqual((ligne["evaluee"], ligne["correcte"]), (1, None))


if __name__ == "__main__":
    unittest.main()
