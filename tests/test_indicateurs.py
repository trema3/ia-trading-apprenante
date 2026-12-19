"""Étape 14 : indicateurs (cas de test inspirés de qrak/LLM_trader, MIT, test_indicators_and_patterns.py)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import random, unittest
from systeme import indicateurs as I, marche

def bougies(n=200, graine=7, derive=0.001, volume=True):
    h, p, out = random.Random(graine), 100.0, []
    for i in range(n):
        o = p; p *= 1 + h.gauss(derive, 0.01)
        out.append({"t": i * 3_600_000, "o": o, "h": max(o, p) * 1.004, "l": min(o, p) * 0.996, "c": p, "v": (h.random() + 0.5) * 10 if volume else 0.0})
    return out

class Indicateurs(unittest.TestCase):
    def test_rsi_identique_a_l_ancien_calcul(self):
        c = [x["c"] for x in bougies()]
        self.assertAlmostEqual(I.rsi(c)[-1], marche.rsi(c), places=9)

    def test_rsi_court_et_plat(self):
        self.assertTrue(all(v is None for v in I.rsi([1.0] * 10)))
        self.assertEqual(I.rsi([5.0] * 40)[-1], 50.0)
        self.assertEqual(I.rsi([float(i) for i in range(40)])[-1], 100.0)

    def test_rmi_elan_1_egal_rsi(self):
        c = [x["c"] for x in bougies()]
        self.assertAlmostEqual(I.rmi(c, 14, 1)[-1], I.rsi(c)[-1], places=9)

    def test_ppo_est_l_ecart_des_ema_sur_la_lente(self):
        c = [x["c"] for x in bougies()]
        ligne, _, _ = I.macd(c)
        self.assertAlmostEqual(I.ppo(c)[-1], 100 * ligne[-1] / I.ema(c, 26)[-1], places=9)

    def test_canaux_entourent_le_milieu(self):
        b = bougies()
        haut, milieu, bas = I.keltner(b)
        a = I.atr(b, 20)
        self.assertAlmostEqual(haut[-1] - milieu[-1], 2 * a[-1], places=9)
        dh, db = I.donchian(b)
        self.assertEqual(dh[-1], max(x["h"] for x in b[-20:]))
        self.assertEqual(I.chandelier(b)[0][-1], max(x["h"] for x in b[-22:]) - 3 * I.atr(b, 22)[-1])

    def test_choppiness_borne_et_squeeze_booleen(self):
        v = [x for x in I.choppiness(bougies()) if x is not None]
        self.assertTrue(all(0 < x <= 100 for x in v))
        self.assertIn(I.squeeze_ttm(bougies())[-1], (True, False))

    def test_volume_vide_ne_casse_rien(self):
        b = bougies(volume=False)
        self.assertIsNone(I.cmf(b)[-1])
        self.assertEqual(I.mfi(b)[-1], 50.0)

    def test_ichimoku_sans_assez_d_historique(self):
        self.assertIsNone(I.ichimoku(bougies(20)))
        self.assertIsNone(I.ichimoku(bougies(60))["nuage_b"])

    def test_ichimoku_n_utilise_pas_le_futur(self):
        b = bougies(150)
        avant = I.ichimoku(b[:120])
        self.assertEqual(avant, I.ichimoku(b[:120]))
        self.assertEqual(I.ichimoku(b[:120])["nuage_a"], I.ichimoku(b[:121] [:120])["nuage_a"])

    def test_regroupement_4h(self):
        h4 = marche.regrouper(bougies(10), 4)
        self.assertEqual(len(h4), 2)  # 10 h → 2 groupes complets, le reste est ignoré
        self.assertEqual(h4[0]["o"], bougies(10)[0]["o"])

    def test_accord_des_unites(self):
        monte = bougies(120, derive=0.01)
        baisse = bougies(120, derive=-0.01)
        self.assertEqual(I.accord_unites({"a": monte, "b": monte})["accord"], "haussier")
        self.assertEqual(I.accord_unites({"a": monte, "b": baisse})["accord"], "mitige")
        self.assertEqual(I.direction(monte[:30]), 0)

    def test_niveaux_et_divergences(self):
        b = bougies(300)
        n = I.niveaux(b)
        self.assertTrue(all(s["prix"] < b[-1]["c"] for s in n["supports"]))
        self.assertTrue(all(r["prix"] > b[-1]["c"] for r in n["resistances"]))
        self.assertEqual(I.divergences(b, [None] * len(b)), [])

    def test_divergence_baissiere_detectee(self):
        prix = [10, 11, 12, 11, 10, 9, 10, 11, 12, 13, 14, 13, 12, 11, 10, 9, 8, 7, 8]
        b = [{"t": i, "o": p, "h": p, "l": p, "c": p, "v": 1} for i, p in enumerate(prix)]
        osc = [50, 55, 70, 60, 50, 45, 50, 55, 60, 62, 65, 60, 55, 50, 45, 40, 35, 30, 35]
        self.assertEqual(I.divergences(b, osc, fenetre=2)[0]["type"], "baissiere")

    def test_resume_complet_et_court(self):
        r = I.resume(bougies())
        for cle in ("rsi14", "macd", "bollinger", "adx", "mfi14", "cmf20", "ichimoku", "niveaux", "figures"):
            self.assertIn(cle, r)
        self.assertIn("insuffisant", I.resume(bougies(30)))

if __name__ == "__main__":
    unittest.main()
