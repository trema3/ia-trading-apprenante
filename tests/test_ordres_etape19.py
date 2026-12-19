"""Étape 19 : ordres validés par l'humain, Testnet par défaut. Binance est SIMULÉ : aucun appel réseau, aucune vraie clé."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import unittest
from unittest import mock
from systeme import memoire, ordres, ville

SIGNAL = {"id": "sig-20261218-010000-BTCUSDT", "decision": "ACHAT", "symbole": "BTCUSDT", "entree": {"prix": "100.00"},
          "taille": {"quantite": "1.0"}, "stop_loss": "95.00", "stop_limite": "94.80", "take_profit": "110.00", "confiance": 0.8}

class FauxBinance:
    def __init__(self, solde_btc=0.0):
        self.appels, self.solde_btc = [], solde_btc

    def __call__(self, methode, chemin, params, mode):
        self.appels.append((methode, chemin, params, mode))
        if chemin == "/v3/account":
            return {"balances": [{"asset": "BTC", "free": str(self.solde_btc), "locked": "0"}, {"asset": "USDT", "free": "1000", "locked": "0"}]}
        if chemin == "/v3/order" and methode == "POST":
            return {"orderId": 42}
        if chemin == "/v3/order" and methode == "GET":
            return {"status": "FILLED", "executedQty": "1.0", "cummulativeQuoteQty": "100.0", "updateTime": 1_700_000_000_000}
        if chemin == "/v3/orderList/oco":
            return {"orderListId": 7}
        raise AssertionError(chemin)

class Ordres(unittest.TestCase):
    def setUp(self):
        memoire.executer("delete from ordres")
        memoire.executer("delete from comptabilite")

    def test_preparer_n_envoie_rien(self):
        faux = FauxBinance()
        with mock.patch.object(ordres, "_appel", faux):
            oid = ordres.preparer(SIGNAL)
        self.assertEqual(memoire.lignes("select statut, mode from ordres where id=?", (oid,))[0], {"statut": "A_VALIDER", "mode": "testnet"})
        self.assertEqual(faux.appels, [])

    def test_desactive_rien_n_est_prepare(self):
        with mock.patch.dict(ordres.CONFIG, {"ordres": {"mode": "desactive"}}):
            self.assertIsNone(ordres.preparer(SIGNAL))

    def test_valider_envoie_puis_protege(self):
        oid = ordres.preparer(SIGNAL)
        faux = FauxBinance()
        msg = ordres.valider(oid, par="humain", appel=faux, prix_actuel=lambda s: 100.1)
        self.assertIn("testnet", msg)
        achat = [a for a in faux.appels if a[1] == "/v3/order" and a[0] == "POST"][0]
        self.assertEqual((achat[2]["side"], achat[2]["type"], achat[2]["price"], achat[3]), ("BUY", "LIMIT", "100.00", "testnet"))
        with self.assertRaises(ordres.ErreurOrdre):  # un 2e clic ne renvoie jamais l'ordre
            ordres.valider(oid, par="humain", appel=faux, prix_actuel=lambda s: 100.1)
        ordres.suivre(appel=faux, public=lambda c, p, m: [[0, "99", "101", "99.5", "100", "1"]])
        o = memoire.lignes("select * from ordres where id=?", (oid,))[0]
        self.assertEqual((o["statut"], o["prix_verifie"], o["ref_oco"]), ("PROTEGE", 1, "7"))
        oco = [a for a in faux.appels if a[1] == "/v3/orderList/oco"][0][2]
        self.assertEqual((oco["abovePrice"], oco["belowStopPrice"]), ("110.00", "95.00"))

    def test_prix_rempli_non_verifie(self):
        self.assertFalse(ordres.prix_plausible(100.0, [0, "101", "105", "101", "102", "1"]))
        self.assertTrue(ordres.prix_plausible(100.0, [0, "99", "101", "99", "100", "1"]))

    def test_refus_et_blocages(self):
        oid = ordres.preparer(SIGNAL)
        self.assertEqual(ordres.refuser(oid), "Ordre refusé.")
        o = {"prix": "100", "quantite": "5", "stop": "95", "objectif": "110"}
        pb = ordres.verifier_avant_envoi(o, 101.0, {"montant_max_usdt": 200, "max_ordres_par_jour": 5, "ecart_prix_max_pct": 0.5},
                                         envoyes_aujourdhui=5, ecarts=[{"actif": "BTC"}])
        self.assertEqual(len(pb), 4)  # montant, nombre par jour, prix qui a bougé, compte qui ne concorde pas
        self.assertIn("incohérents", ordres.verifier_avant_envoi(dict(o, stop="120", quantite="1"), 100.0, {"montant_max_usdt": 200,
                      "max_ordres_par_jour": 5, "ecart_prix_max_pct": 0.5})[0])

    def test_compte_qui_ne_concorde_pas_bloque(self):
        ordres.preparer(SIGNAL)
        oid = ordres.preparer(dict(SIGNAL, id="sig-20261218-020000-BTCUSDT"))
        memoire.executer("insert into comptabilite (quand, signal_id, symbole, sens, quantite, prix, frais_usdt, mode) values "
                         "('2026-12-18', 'x', 'BTCUSDT', 'ACHAT', 2, 100, 0, 'testnet')")
        with self.assertRaises(ordres.ErreurOrdre) as e:
            ordres.valider(oid, par="humain", appel=FauxBinance(solde_btc=0.5), prix_actuel=lambda s: 100.0)
        self.assertIn("concorde", str(e.exception))

    def test_reel_impossible_sans_l_humain(self):
        with mock.patch.dict(ordres.CONFIG, {"ordres": {"mode": "reel"}}), mock.patch.dict(os.environ, {"BINANCE_REEL_AUTORISE": "oui"}):
            self.assertIsNone(ordres.mode_actif())
        with mock.patch.dict(ordres.CONFIG, {"ordres": {"mode": "reel"}}), mock.patch.dict(os.environ, {"BINANCE_REEL_AUTORISE": "OUI-JE-VALIDE"}):
            self.assertEqual(ordres.mode_actif(), "reel")

    def test_cle_absente_message_clair(self):
        with mock.patch.dict(os.environ, {"BINANCE_TESTNET_CLE": "", "BINANCE_TESTNET_SECRET": ""}):
            with self.assertRaises(ordres.ErreurOrdre) as e:
                ordres._appel("GET", "/v3/account", {}, "testnet", ouvrir=lambda *a, **k: None)
        self.assertIn("absente", str(e.exception))

    def test_action_de_la_page(self):
        oid = ordres.preparer(SIGNAL)
        self.assertEqual(ville.action({"action": "ordre_refuser", "id": oid}), "Ordre refusé.")
        with self.assertRaises(ValueError):
            ville.action({"action": "ordre_valider", "id": "inconnu"})

    def test_testnet_part_tout_seul(self):  # règle de l'utilisateur du 18/12/2026 : pas de clic en Testnet
        faux = FauxBinance()
        oid = ordres.preparer(SIGNAL, envoi_auto=True, appel=faux, prix_actuel=lambda s: 100.0)
        o = memoire.lignes("select statut, valide_par from ordres where id=?", (oid,))[0]
        self.assertEqual((o["statut"], o["valide_par"]), ("ENVOYE", "auto-testnet"))
        self.assertTrue(any(a[1] == "/v3/order" and a[0] == "POST" and a[3] == "testnet" for a in faux.appels))

    def test_reel_jamais_sans_clic(self):
        faux = FauxBinance()
        with mock.patch.dict(ordres.CONFIG, {"ordres": {"mode": "reel", "validation_auto_testnet": True}}), \
             mock.patch.dict(os.environ, {"BINANCE_REEL_AUTORISE": "OUI-JE-VALIDE", "BINANCE_CLE": "x", "BINANCE_SECRET": "y"}):
            self.assertFalse(ordres.envoi_auto_permis("reel"))
            oid = ordres.preparer(SIGNAL, envoi_auto=True, appel=faux, prix_actuel=lambda s: 100.0)  # même forcé
            self.assertEqual(memoire.lignes("select statut from ordres where id=?", (oid,))[0]["statut"], "A_VALIDER")
            with self.assertRaises(ordres.ErreurOrdre):
                ordres.valider(oid, par="auto-testnet", appel=faux, prix_actuel=lambda s: 100.0)
        self.assertFalse(any(a[0] == "POST" for a in faux.appels))

    def test_sans_limite_par_jour_a_zero(self):
        o = {"prix": "100", "quantite": "1", "stop": "95", "objectif": "110"}
        cfg = {"montant_max_usdt": 200, "max_ordres_par_jour": 0, "ecart_prix_max_pct": 0.5}
        self.assertEqual(ordres.verifier_avant_envoi(o, 100.0, cfg, envoyes_aujourdhui=500), [])

    def test_quantite_reduite_sous_le_maximum(self):
        from decimal import Decimal
        gros = dict(SIGNAL, taille={"quantite": "5.0"})  # 500 USDT > 200
        with mock.patch("systeme.marche.regles", lambda s: {"pas_quantite": Decimal("0.001")}):
            self.assertEqual(ordres._quantite_dans_le_maximum(gros), "2")
        self.assertEqual(ordres._quantite_dans_le_maximum(SIGNAL), "1.0")  # déjà sous le maximum : inchangé

if __name__ == "__main__":
    unittest.main()
