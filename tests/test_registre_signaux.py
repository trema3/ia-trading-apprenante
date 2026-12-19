"""Registre des signaux : le cycle de vie complet d'un signal, testé par son interface."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import memoire
from systeme import registre_signaux as registre


def sig(sid, decision="ACHAT", symbole="ZZZTESTUSDT", cree_le="2099-01-01T00:00:00+00:00"):
    return {"id": sid, "cree_le": cree_le, "symbole": symbole, "decision": decision}


class CycleDeVie(unittest.TestCase):
    def setUp(self):
        memoire.executer("delete from signaux where id like 'reg-test-%'")

    tearDown = setUp

    def test_achat_rempli_puis_gagnant(self):
        registre.enregistrer(sig("reg-test-1"), "EN_ATTENTE")
        self.assertEqual(registre.achats_ouverts("ZZZTESTUSDT")[0]["id"], "reg-test-1")
        self.assertTrue(registre.quelque_chose_a_suivre())
        registre.marquer_rempli("reg-test-1", 100.0, "2099-01-01T01:00:00+00:00")
        s = registre.lire("reg-test-1")
        self.assertEqual((s["statut"], s["prix_entree_reel"]), ("EN_COURS", 100.0))
        registre.clore("reg-test-1", "GAGNANT", 1.5, "2099-01-02T00:00:00+00:00")
        self.assertEqual(registre.lire("reg-test-1")["statut"], "GAGNANT")
        self.assertEqual(registre.achats_ouverts("ZZZTESTUSDT"), [])
        self.assertIn("reg-test-1", [t["id"] for t in registre.termines()])

    def test_annulation_seulement_en_attente(self):
        registre.enregistrer(sig("reg-test-2"), "EN_ATTENTE")
        registre.marquer_rempli("reg-test-2", 100.0, "2099-01-01T01:00:00+00:00")
        self.assertFalse(registre.annuler_en_attente("reg-test-2", "2099-01-01T02:00:00+00:00", "trop tard"))
        registre.enregistrer(sig("reg-test-3"), "EN_ATTENTE")
        self.assertTrue(registre.annuler_en_attente("reg-test-3", "2099-01-01T02:00:00+00:00", "renonce"))
        self.assertEqual(registre.lire("reg-test-3")["statut"], "ANNULE")

    def test_expire_et_sortie(self):
        registre.enregistrer(sig("reg-test-4"), "EN_ATTENTE")
        registre.expirer("reg-test-4", "2099-01-01T03:00:00+00:00")
        self.assertIn("reg-test-4", [e["id"] for e in registre.expires()])
        registre.enregistrer(sig("reg-test-5", decision="SORTIE"), "SORTIE_DEMANDEE")
        self.assertIn("reg-test-5", [a["id"] for a in registre.a_suivre()])
        registre.marquer_traite("reg-test-5")
        self.assertEqual(registre.lire("reg-test-5")["statut"], "TRAITE")

    def test_passages_gardes(self):
        # revue n°7 : un signal terminé ne peut plus être re-clôturé ni re-rempli
        registre.enregistrer(sig("reg-test-7"), "EN_ATTENTE")
        self.assertFalse(registre.clore("reg-test-7", "GAGNANT", 1.0, "2099-01-01T02:00:00+00:00"))  # pas encore rempli
        self.assertTrue(registre.marquer_rempli("reg-test-7", 100.0, "2099-01-01T01:00:00+00:00"))
        self.assertTrue(registre.clore("reg-test-7", "CLOTURE", 0.4, "2099-01-01T02:00:00+00:00", note="sortie"))
        self.assertFalse(registre.clore("reg-test-7", "PERDANT", -1.0, "2099-01-01T03:00:00+00:00"))
        self.assertFalse(registre.marquer_rempli("reg-test-7", 90.0, "2099-01-01T04:00:00+00:00"))
        self.assertFalse(registre.expirer("reg-test-7", "2099-01-01T04:00:00+00:00"))
        s = registre.lire("reg-test-7")
        self.assertEqual((s["statut"], s["resultat_r"], s["prix_entree_reel"]), ("CLOTURE", 0.4, 100.0))

    def test_clore_refuse_un_statut_inconnu(self):
        registre.enregistrer(sig("reg-test-6"), "EN_ATTENTE")
        with self.assertRaises(ValueError):
            registre.clore("reg-test-6", "EXPIRE", 0, "2099-01-01T03:00:00+00:00")

    def test_reussite_achats(self):
        avant = registre.reussite_achats()
        registre.enregistrer(sig("reg-test-7"), "EN_ATTENTE")
        registre.marquer_rempli("reg-test-7", 100.0, "2099-01-01T01:00:00+00:00")
        registre.clore("reg-test-7", "PERDANT", -1.0, "2099-01-02T00:00:00+00:00")
        g, n = registre.reussite_achats()
        self.assertEqual((g, n), (avant[0], avant[1] + 1))


if __name__ == "__main__":
    unittest.main()
