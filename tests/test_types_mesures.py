"""Types d'achat mesurés : une seule règle de sortie, appliquée aussi par l'ordre Testnet (revente forcée)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import unittest

from systeme import memoire, modele_appris, ordres, taux_de_base, types_mesures
from systeme.config import iso, maintenant
from datetime import timedelta


class Regle(unittest.TestCase):
    def test_une_seule_sortie_partout(self):
        s = types_mesures.SORTIE
        self.assertEqual((taux_de_base.HORIZON, taux_de_base.STOP_ATR), (s["duree_h"], s["stop_atr"]))
        self.assertEqual((modele_appris.HORIZON, modele_appris.STOP_ATR, modele_appris.OBJ_ATR),
                         (s["duree_h"], s["stop_atr"], s["objectif_atr"]))

    def test_plan_de_sortie(self):
        p = types_mesures.plan_de_sortie(100.0, 2.0)
        self.assertEqual((p["stop"], p["objectif"], p["duree_h"]), (94.0, 116.0, 72))

    def test_duree_de_sortie(self):
        self.assertEqual(types_mesures.duree_de_sortie({"sortie": types_mesures.sortie_du_signal()}), 72)
        self.assertEqual(types_mesures.duree_de_sortie({"modele_juge": "achat-mesure", "horizon_heures": 96}), 96)
        self.assertIsNone(types_mesures.duree_de_sortie({"modele_juge": "groq/x"}))

    def test_eligibilite_unique(self):
        bon = {"valable_avec_tes_frais": True, "mesure": {"r_moyen": 0.15}}
        self.assertTrue(types_mesures.eligible(bon))
        self.assertFalse(types_mesures.eligible(dict(bon, valable_avec_tes_frais=False)))
        self.assertFalse(types_mesures.eligible(dict(bon, mesure={"r_moyen": 0.01})))


class FauxBinanceOCO:
    def __init__(self):
        self.appels = []

    def __call__(self, methode, chemin, params, mode):
        self.appels.append((methode, chemin, params))
        if chemin == "/v3/orderList" and methode == "GET":
            return {"listOrderStatus": "EXECUTING", "orders": []}
        if chemin == "/v3/orderList" and methode == "DELETE":
            return {}
        if chemin == "/v3/order" and methode == "POST":
            return {"orderId": 99, "executedQty": "1.0", "cummulativeQuoteQty": "103.0"}
        raise AssertionError(chemin)


class ReventeForcee(unittest.TestCase):
    def setUp(self):
        memoire.executer("delete from ordres where id like 'o-tm-%'")

    tearDown = setUp

    def _ordre(self, oid, heures, sortie=True):
        details = {"sortie": types_mesures.sortie_du_signal()} if sortie else {}
        memoire.executer("insert into ordres (id, signal_id, cree_le, mode, symbole, sens, prix, quantite, statut, valide_le, "
                         "ref_oco, rempli_le, json) values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (oid, "sig-tm", iso(), "testnet", "BTCUSDT", "ACHAT", "100", "1.0", "PROTEGE", iso(),
                          "7", iso(maintenant() - timedelta(hours=heures)), json.dumps(details)))

    def test_revend_apres_72_h(self):
        self._ordre("o-tm-1", 73)
        faux = FauxBinanceOCO()
        ordres.suivre(appel=faux, public=None)
        self.assertEqual(memoire.lignes("select statut from ordres where id='o-tm-1'")[0]["statut"], "FERME")
        vente = [a for a in faux.appels if a[0] == "POST"][0][2]
        self.assertEqual((vente["side"], vente["type"], float(vente["quantity"])), ("SELL", "MARKET", 1.0))
        self.assertTrue(any(a[0] == "DELETE" for a in faux.appels))

    def test_attend_avant_72_h_et_sans_sortie_mesuree(self):
        self._ordre("o-tm-2", 10)
        self._ordre("o-tm-3", 100, sortie=False)
        faux = FauxBinanceOCO()
        ordres.suivre(appel=faux, public=None)
        statuts = {r["id"]: r["statut"] for r in memoire.lignes("select id, statut from ordres where id like 'o-tm-%'")}
        self.assertEqual(statuts, {"o-tm-2": "PROTEGE", "o-tm-3": "PROTEGE"})
        self.assertFalse(any(a[0] == "POST" for a in faux.appels))

    def _ordre_mode(self, oid, heures, mode):
        self._ordre(oid, heures)
        memoire.executer("update ordres set mode=? where id=?", (mode, oid))

    def test_jamais_de_revente_forcee_en_argent_reel(self):
        self._ordre_mode("o-tm-4", 100, "reel")
        faux = FauxBinanceOCO()
        ordres.suivre(appel=faux, public=None)
        self.assertEqual(memoire.lignes("select statut from ordres where id='o-tm-4'")[0]["statut"], "PROTEGE")
        self.assertFalse(any(a[0] in ("POST", "DELETE") for a in faux.appels))

    def test_vente_ratee_retentee_et_jamais_oubliee(self):
        self._ordre("o-tm-5", 73)

        class Panne(FauxBinanceOCO):
            def __call__(self, methode, chemin, params, mode):
                if chemin == "/v3/order" and methode == "POST":
                    self.appels.append((methode, chemin, params))
                    raise ordres.ErreurOrdre("réseau coupé")
                return super().__call__(methode, chemin, params, mode)
        ordres.suivre(appel=Panne(), public=None)
        self.assertEqual(memoire.lignes("select statut from ordres where id='o-tm-5'")[0]["statut"], "A_REVENDRE")
        ordres.suivre(appel=FauxBinanceOCO(), public=None)  # passage suivant : la vente réussit
        self.assertEqual(memoire.lignes("select statut from ordres where id='o-tm-5'")[0]["statut"], "FERME")

    def test_oco_termine_sans_vente_revendu_en_testnet(self):
        self._ordre("o-tm-6", 1)

        class OcoDisparu(FauxBinanceOCO):
            def __call__(self, methode, chemin, params, mode):
                if chemin == "/v3/orderList" and methode == "GET":
                    self.appels.append((methode, chemin, params))
                    return {"listOrderStatus": "ALL_DONE", "orders": [{"orderId": 5}]}
                if chemin == "/v3/order" and methode == "GET":
                    return {"status": "CANCELED"}
                return super().__call__(methode, chemin, params, mode)
        ordres.suivre(appel=OcoDisparu(), public=None)
        self.assertEqual(memoire.lignes("select statut from ordres where id='o-tm-6'")[0]["statut"], "FERME")


if __name__ == "__main__":
    unittest.main()
