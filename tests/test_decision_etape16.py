"""Étape 16 : décision (idées de qrak/LLM_trader, MIT : risk_reward_validator, ev_diagnostics, decision_gate, prompt_budget)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import unittest
from decimal import Decimal
from systeme import debat, llm, signaux
from systeme.config import CONFIG

REGLES = {"pas_prix": Decimal("0.01"), "pas_quantite": Decimal("0.00001"), "quantite_min": Decimal("0.00001"), "montant_min": Decimal("5")}
VERDICT = {"decision": "ACHAT", "confiance": 0.8, "entree": 73000, "stop": 72400, "objectif": 74000}

class Decision(unittest.TestCase):
    def marche(self, etat):
        return {"prix": 73000.0, "atr14_1h": 400.0, "regime": {"etat": etat}}

    def test_ratio_selon_regime_jamais_sous_le_minimum(self):
        cfg = dict(CONFIG, ratio_gain_risque_min=1.5, ratio_par_regime={"haussier": 1.0, "baissier": 2.5})
        self.assertEqual(signaux.ratio_min_pour("haussier", cfg), 1.5)
        self.assertEqual(signaux.ratio_min_pour("baissier", cfg), 2.5)
        self.assertEqual(signaux.ratio_min_pour("inconnu", cfg), 1.5)

    def test_objectif_remonte_en_marche_baissier(self):
        plan, _ = signaux.calculer(VERDICT, self.marche("baissier"), REGLES, None)
        self.assertGreaterEqual(plan["ratio"], Decimal("2.5"))
        self.assertEqual(plan["regime"], "baissier")

    def test_esperance(self):
        self.assertAlmostEqual(signaux.esperance_r(0.5, 2.0, 100, 10000, 0.0), 0.5)
        self.assertLess(signaux.esperance_r(0.5, 2.0, 100, 10000, 0.15), 0.5)

    def test_mauvais_historique_bloque_l_achat(self):
        plan, raison = signaux.calculer(VERDICT, self.marche("haussier"), REGLES, None, historique=(2, 40))
        self.assertIsNone(plan)
        self.assertIn("espérance", raison)
        plan, _ = signaux.calculer(VERDICT, self.marche("haussier"), REGLES, None, historique=(30, 40))
        self.assertLessEqual(plan["chance_estimee"], 0.8)

    def test_budget_garde_l_essentiel(self):
        c = {"marche": {"prix": 1, "regime": {"etat": "plat"}, "dernieres_bougies_1h": ["x" * 500] * 10},
             "actualites": {"articles": [{"titre": "t" * 400}] * 8},
             "analyses_video_recentes": [{"resume": "r" * 2000}] * 8, "souvenirs_ressemblants": [{"texte": "s" * 1000}] * 5}
        petit, coupes = debat.budget(c, 4000)
        self.assertTrue(coupes)
        self.assertEqual(petit["marche"]["prix"], 1)
        self.assertEqual(len(c["actualites"]["articles"]), 8)  # l'original n'est pas modifié
        self.assertEqual(debat.budget(c, 10 ** 7)[1], [])

    def test_auto_correction(self):
        self.assertEqual(llm._corriger("", ValueError("x")), [])
        m = llm._corriger('{"decision": "ACHAT"', ValueError("JSON tronqué"))
        self.assertEqual(m[0]["role"], "assistant")
        self.assertIn("JSON tronqué", m[1]["content"])

if __name__ == "__main__":
    unittest.main()
