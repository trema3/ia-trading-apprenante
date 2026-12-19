"""Étape 18 : stop qui se resserre, taille par régime, comptabilité (idées de qrak/LLM_trader, MIT)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import unittest
from decimal import Decimal
from systeme import comptabilite as K, memoire, signaux
from systeme.evaluateur import simuler

R = {"a_r": 1.0, "suivi_atr": 2.5}

def b(i, o, h, l, c):
    return {"t": (1000 + i * 60) * 1000, "o": o, "h": h, "l": l, "c": c}

class Positions(unittest.TestCase):
    def test_stop_monte_au_prix_d_entree_puis_suit(self):
        # entrée 100, stop 90, objectif 200 ; monte à 115 (+1,5 R) puis redescend à 99 → sortie au prix d'entrée frais compris
        bougies = [b(0, 100, 100, 99, 100), b(1, 100, 115, 100, 114), b(2, 114, 114, 98, 99)]
        res = simuler(100, 90, 200, 1000, bougies, 24, 72, 0.1, fin_ts=5000, resserrer=R, atr=4)
        self.assertEqual(res["detail"], "stop resserré touché")
        self.assertAlmostEqual(res["prix_sortie"], 100.2)
        self.assertAlmostEqual(res["r"], 0.0, places=6)
        sans = simuler(100, 90, 200, 1000, bougies, 24, 72, 0.1, fin_ts=5000)
        self.assertEqual(sans["statut"], "EN_COURS")  # sans resserrage, le stop à 90 n'est pas touché

    def test_stop_suiveur_et_jamais_dans_la_meme_bougie(self):
        bougies = [b(0, 100, 100, 99, 100), b(1, 100, 130, 100, 129), b(2, 129, 129, 118, 120)]
        res = simuler(100, 90, 200, 1000, bougies, 24, 72, 0.0, fin_ts=5000, resserrer=R, atr=4)
        self.assertEqual(res["prix_sortie"], 120.0)  # 130 − 2,5×4
        self.assertEqual(res["statut"], "GAGNANT")
        une = simuler(100, 90, 200, 1000, [b(0, 100, 130, 89, 100)], 24, 72, 0.0, fin_ts=5000, resserrer=R, atr=4)
        self.assertEqual(une["statut"], "PERDANT")  # la bougie qui monte ET touche le stop : stop d'origine

    def test_taille_reduite_hors_marche_haussier(self):
        regles = {"pas_prix": Decimal("0.01"), "pas_quantite": Decimal("0.00001"), "quantite_min": Decimal("0.00001"), "montant_min": Decimal("5")}
        v = {"decision": "ACHAT", "confiance": 0.8, "entree": 73000, "stop": 72400, "objectif": 75000}
        haut, _ = signaux.calculer(v, {"prix": 73000.0, "atr14_1h": 400.0, "regime": {"etat": "haussier"}}, regles, None)
        plat, _ = signaux.calculer(v, {"prix": 73000.0, "atr14_1h": 400.0, "regime": {"etat": "plat"}}, regles, None)
        self.assertLess(plat["quantite"], haut["quantite"])

    def test_comptabilite_et_rapprochement(self):
        memoire.executer("delete from comptabilite")
        s = {"id": "k1", "symbole": "ETHUSDT", "taille": {"quantite": "2"}}
        self.assertTrue(K.noter(s, "ACHAT", 100, frais_usdt=0.2))
        self.assertFalse(K.noter(s, "ACHAT", 100, frais_usdt=0.2))  # jamais compté deux fois
        bil = K.bilan()
        self.assertEqual(bil["positions_ouvertes"], {"ETHUSDT": 2.0})
        self.assertEqual(K.rapprocher({"ETH": 2.0}, "fictif"), [])
        self.assertEqual(K.rapprocher({"ETH": 0.5}, "fictif")[0]["actif"], "ETH")
        K.noter(s, "VENTE", 110, frais_usdt=0.22)
        bil = K.bilan()
        self.assertEqual(bil["positions_ouvertes"], {})
        self.assertAlmostEqual(bil["especes"] - bil["capital_depart"], 20 - 0.42, places=2)

if __name__ == "__main__":
    unittest.main()
