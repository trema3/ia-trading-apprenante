"""Registre des débats : seul module de la table `debats` ; l'option B (verdict imposé) testée sur la vraie base."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import debat, registre_debats


class Registre(unittest.TestCase):
    def _debat(self, decision="ATTENDRE"):
        return registre_debats.enregistrer("2099-01-01T00:00:00Z", "ZZZTESTUSDT",
                                           {"marche": {"regime": {"etat": "baissier"}}}, [], {"decision": decision, "confiance": 0.8},
                                           ["a", "b", "c"], 12.0, "equilibre")

    def test_ecrire_puis_relire(self):
        did = self._debat()
        d = registre_debats.complet(did)
        self.assertEqual((d["symbole"], d["verdict"]["decision"], d["modeles"]), ("ZZZTESTUSDT", "ATTENDRE", ["a", "b", "c"]))
        self.assertEqual(registre_debats.regime(did), "baissier")
        self.assertIn(did, [r["id"] for r in registre_debats.recents(5)])
        self.assertEqual(registre_debats.dernier_par_crypto()["ZZZTESTUSDT"], "2099-01-01T00:00:00Z")

    def test_option_b_garde_l_avis_du_juge(self):
        did = self._debat()
        final = debat.imposer_achat_mesure(did, registre_debats.verdict(did), {"id": "sig-x"})
        relu = registre_debats.verdict(did)
        self.assertEqual((relu["decision"], relu["decision_juge"], relu["signal_impose"]), ("ACHAT", "ATTENDRE", "sig-x"))
        self.assertEqual(final, relu)

    def test_debat_absent(self):
        self.assertIsNone(registre_debats.complet(-1))
        self.assertEqual((registre_debats.verdict(None), registre_debats.regime(None)), ({}, ""))


if __name__ == "__main__":
    unittest.main()
