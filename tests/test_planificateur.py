"""Planificateur : quand lancer un Tour de décision (routine, anticipé, pause), sans attente ni réseau."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme.planificateur import decider_tour

CFG = {"declencheur_mouvement_pct": 1.5, "pause_min_entre_cycles_minutes": 5, "cycle_minutes": 15}
T = 100_000.0


class Tour(unittest.TestCase):
    def test_routine_apres_15_min(self):
        self.assertIsNone(decider_tour(T, T - 14 * 60, CFG, None, "BTCUSDT"))
        t = decider_tour(T, T - 15 * 60, CFG, None, "BTCUSDT")
        self.assertEqual((t["situation"], t["symbole"], t["anticipe"]), ("routine", None, False))

    def test_mouvement_anticipe_mais_pas_avant_la_pause_minimale(self):
        self.assertIsNone(decider_tour(T, T - 4 * 60, CFG, 2.0, "BTCUSDT"))
        t = decider_tour(T, T - 6 * 60, CFG, -2.0, "BTCUSDT")
        self.assertEqual((t["situation"], t["symbole"], t["mouvement"]), ("mouvement", "BTCUSDT", -2.0))

    def test_la_crypto_qui_bouge_le_plus_gagne(self):
        t = decider_tour(T, T - 6 * 60, CFG, 1.6, "BTCUSDT", autre="SOLUSDT", variation_autre=-3.1)
        self.assertEqual((t["symbole"], t["mouvement"]), ("SOLUSDT", -3.1))
        t = decider_tour(T, T - 6 * 60, CFG, 2.5, "BTCUSDT", autre="SOLUSDT", variation_autre=1.7)
        self.assertEqual(t["symbole"], "BTCUSDT")

    def test_petit_mouvement_ignore(self):
        self.assertIsNone(decider_tour(T, T - 6 * 60, CFG, 1.0, "BTCUSDT", autre="SOLUSDT", variation_autre=1.2))

    def test_rien_en_pause(self):
        self.assertIsNone(decider_tour(T, T - 60 * 60, CFG, 5.0, "BTCUSDT", en_pause=True))



class ChoixCrypto(unittest.TestCase):
    """19/12/2026 (revue n°4) : choix de la crypto à débattre, sans réseau."""
    from systeme.planificateur import choisir_crypto as choisir
    L = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    DATES = {"BTCUSDT": "2026-12-19T01:00", "ETHUSDT": "2026-12-18T20:00", "SOLUSDT": "2026-12-18T22:00"}

    def test_mouvement_prend_la_principale(self):
        self.assertEqual(ChoixCrypto.choisir("mouvement", self.L, "BTCUSDT", self.DATES, "2026-12-19T00:00")["symbole"], "BTCUSDT")

    def test_rotation_la_plus_ancienne(self):
        self.assertEqual(ChoixCrypto.choisir("routine", self.L, "BTCUSDT", self.DATES, "2026-12-19T00:00")["symbole"], "ETHUSDT")

    def test_type_mesure_passe_devant(self):
        c = ChoixCrypto.choisir("routine", self.L, "BTCUSDT", self.DATES, "2026-12-19T00:00",
                                type_present=lambda s: [{"type": "rebond", "detail": "-11 %"}] if s == "SOLUSDT" else [])
        self.assertEqual(c["symbole"], "SOLUSDT")

    def test_type_mesure_mais_debattue_recemment(self):
        c = ChoixCrypto.choisir("routine", self.L, "BTCUSDT", self.DATES, "2026-12-19T00:00",
                                type_present=lambda s: [{"type": "x", "detail": ""}] if s == "BTCUSDT" else [])
        self.assertEqual(c["symbole"], "ETHUSDT")

    def test_paire_morte_sautee(self):
        c = ChoixCrypto.choisir("routine", self.L, "BTCUSDT", self.DATES, "2026-12-19T00:00",
                                vivante=lambda s: (s != "ETHUSDT", "volume trop faible"))
        self.assertEqual((c["symbole"], c["sautees"]), ("SOLUSDT", [("ETHUSDT", "volume trop faible")]))


if __name__ == "__main__":
    unittest.main()


class EconomieAuto(unittest.TestCase):
    def test_facteur_retarde_la_routine_pas_le_mouvement(self):
        from systeme import planificateur as P
        cfg = {"declencheur_mouvement_pct": 1.0, "pause_min_entre_cycles_minutes": 10, "cycle_minutes": 15}
        self.assertIsNotNone(P.decider_tour(16 * 60, 0, cfg, None, "BTCUSDT"))
        self.assertIsNone(P.decider_tour(16 * 60, 0, cfg, None, "BTCUSDT", facteur=2))
        self.assertIsNotNone(P.decider_tour(31 * 60, 0, cfg, None, "BTCUSDT", facteur=2))
        self.assertTrue(P.decider_tour(16 * 60, 0, cfg, 2.0, "BTCUSDT", facteur=2)["anticipe"])
        self.assertEqual(P.prochain_debat_s(0, 1, cfg, 2), 1 + 30 * 60)
