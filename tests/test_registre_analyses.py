"""Registre des analyses vidéo : enregistrer, lire avant une date, noter."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import registre_analyses as reg


class Registre(unittest.TestCase):
    def test_cycle_complet(self):
        v = {"type": "youtube", "source": "https://exemple.test/x", "auteur": "Testeur", "titre": "BTC monte"}
        id_ = reg.enregistrer(v, {"biais": "haussier", "actif_principal": "BTC", "horizon_heures": 24}, "100000")
        self.assertIn(id_, [a["id"] for a in reg.dernieres(50)])
        self.assertIn(id_, [a["id"] for a in reg.a_evaluer()])
        self.assertNotIn(id_, [a["id"] for a in reg.avant("2000-01-01T00:00:00Z")])  # jamais le futur au rejeu
        reg.noter(id_, True, 2.5)
        self.assertNotIn(id_, [a["id"] for a in reg.a_evaluer()])
        self.assertIn({"biais": "haussier", "variation_pct": 2.5}, reg.directions_notees())
        self.assertTrue(any(r["source"] == "Testeur" and r["correcte"] == 1 for r in reg.notees_par_source()))


if __name__ == "__main__":
    unittest.main()
