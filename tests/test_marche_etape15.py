"""Étape 15 : carnet d'ordres, pression des transactions, plusieurs cryptos, paires mortes (idées de qrak/LLM_trader, MIT)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import unittest
from unittest import mock
from systeme import config, marche, memoire, signaux

class Etape15(unittest.TestCase):
    def test_carnet_desequilibre_et_murs(self):
        r = marche.resume_carnet([(99.9, 10), (99.5, 50), (90, 1000)], [(100.1, 5), (100.5, 5)], 100)
        self.assertGreater(r["desequilibre_1pct"], 0)  # plus d'acheteurs près du prix
        self.assertEqual(r["plus_gros_mur_achat"]["prix"], 90)  # hors bande mais plus gros mur
        self.assertEqual(r["volume_achat_usdt"], round(99.9 * 10 + 99.5 * 50))
        self.assertIsNone(marche.resume_carnet([], [(1, 1)], 1))

    def test_pression_des_transactions(self):
        f = marche.FluxTempsReel("BTCUSDT")
        self.assertIsNone(f.pression(5, maintenant_ms=1_000_000))
        f.transactions.extend([(990_000, 300.0, True), (995_000, 100.0, False), (1, 999.0, False)])
        p = f.pression(5, maintenant_ms=1_000_000)
        self.assertEqual((p["transactions"], p["part_achats_pct"]), (2, 75.0))

    def test_liste_des_cryptos(self):
        with mock.patch.dict(config.CONFIG, {"symbole": "BTCUSDT", "symboles": ["ethusdt", "BTCUSDT", ""]}):
            self.assertEqual(config.symboles(), ["BTCUSDT", "ETHUSDT"])
        with mock.patch.dict(config.CONFIG, {"symbole": "BTCUSDT", "symboles": None}):
            self.assertEqual(config.symboles(), ["BTCUSDT"])

    def test_paire_morte(self):
        with mock.patch.object(marche, "regles", return_value={"statut": "BREAK"}):
            self.assertFalse(marche.paire_vivante("XUSDT")[0])
        with mock.patch.object(marche, "regles", return_value={"statut": "TRADING"}), \
             mock.patch.object(marche, "ticker_24h", return_value={"quoteVolume": "1000"}):
            self.assertIn("volume", marche.paire_vivante("XUSDT")[1])

    def test_position_par_crypto(self):
        memoire.executer("insert or replace into signaux(id, cree_le, symbole, decision, json, statut) values(?,?,?,?,?,?)",
                         ("sig-test-eth", "2026-12-17T00:00:00Z", "ETHUSDT", "ACHAT",
                          '{"entree": {"prix": 1}, "stop_loss": 0.9, "take_profit": 1.2, "taille": {"quantite": 1}}', "EN_COURS"))
        self.assertIsNone(signaux.position_ouverte("SOLUSDT"))
        self.assertEqual(signaux.position_ouverte("ETHUSDT")["signal"], "sig-test-eth")
        memoire.executer("delete from signaux where id='sig-test-eth'")

if __name__ == "__main__":
    unittest.main()
