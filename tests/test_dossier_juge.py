"""Dossier du Juge : les preuves en plus passent par des sources interchangeables (le Taux de base devient testable)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from datetime import datetime, timezone

from systeme import debat, taux_de_base

PHOTO = {"symbole": "ETHUSDT", "prix": 3000, "variation_pct": {"24h": -1, "7j": 2}, "rsi14": {"1h": 50},
         "tendance_1h": "x", "atr14_1h_pct": 1}


class Dossier(unittest.TestCase):
    def test_le_taux_de_base_arrive_au_juge_avec_sa_lecture(self):
        favorable = {"avantage": "oui", "lecture": taux_de_base.lecture("oui", {"cas": 309, "gagnants_pct": 27, "r_moyen": 0.41})}
        contexte, _ = debat._texte_contexte(PHOTO, None, sources={"taux_de_base": lambda s, d: favorable})
        self.assertTrue(contexte["taux_de_base"]["lecture"].startswith("FAVORABLE"))

    def test_source_en_panne_dit_indisponible(self):
        def panne(s, d):
            raise RuntimeError("réseau")
        contexte, _ = debat._texte_contexte(PHOTO, None, sources={"actualites": panne})
        self.assertIn("indisponible", contexte["actualites"])

    def test_chaque_source_recoit_la_date_du_rejeu(self):
        vues = []
        date = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)
        debat._texte_contexte(PHOTO, None, a_la_date=date, sources={"x": lambda s, d: vues.append((s, d))})
        self.assertEqual(vues, [("ETHUSDT", date)])

    def test_pas_de_reseau_pendant_les_tests(self):
        self.assertFalse(set(debat.SOURCES_RESEAU) & set(debat.sources_du_dossier()))


if __name__ == "__main__":
    unittest.main()
