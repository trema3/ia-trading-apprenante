"""19/12/2026 (revue n°6) : module Position, renoncement, Protection retrouvée à la sortie, quantité nette, heure réelle."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
import unittest
from decimal import Decimal
from unittest import mock

from systeme import memoire, ordres, position, signaux
from systeme.taches import Calendrier, Tache
from test_revue5 import Faux, _ordre, _statut


def _ordre6(oid, statut, **k):  # une crypto à part : d'autres tests laissent des Ordres BTCUSDT dans la base commune
    _ordre(oid, statut, **k)
    memoire.executer("update ordres set symbole='RSIXUSDT' where id=?", (oid,))
    return memoire.lignes("select * from ordres where id=?", (oid,))[0]


def tearDownModule():
    memoire.executer("delete from ordres where id like 'o-r6-%'")


class Position_(unittest.TestCase):
    def test_sortie_du_juge_sur_un_ordre_protege_sans_fictif(self):  # B1
        _ordre6("o-r6-a", "PROTEGE", ref_oco="77")
        with mock.patch.object(position.registre, "achats_ouverts", lambda s=None: []):
            p = position.ouverte("RSIXUSDT")
        self.assertEqual(p["statut"], "ORDRE_PROTEGE")
        plan, _ = signaux.calculer({"decision": "SORTIR", "confiance": 0.8}, {"prix": 100}, {}, p)
        self.assertEqual(plan["decision"], "SORTIE")
        self.assertEqual(position.sortir(p["signal"]), 1)
        self.assertTrue(memoire.lignes("select sortie_demandee from ordres where id='o-r6-a'")[0]["sortie_demandee"])
        memoire.executer("delete from ordres where id='o-r6-a'")

    def test_achat_envoye_annule_chez_binance_quand_le_juge_renonce(self):  # B2
        o = _ordre6("o-r6-b", "ENVOYE")
        plan, _ = signaux.calculer({"decision": "SORTIR", "confiance": 0.8}, {"prix": 100}, {},
                                   {"signal": o["signal_id"], "statut": "ORDRE_ENVOYE", "quantite": "1"})
        self.assertEqual(plan["decision"], "ANNULATION")
        self.assertTrue(position.renoncer(o["signal_id"], "2026-12-19T05:00:00Z"))
        faux = Faux({("DELETE", "/v3/order"): {}, ("GET", "/v3/order"): {"status": "CANCELED", "executedQty": "0"}})
        ordres.suivre(appel=faux, public=lambda *a: [])
        self.assertEqual(_statut("o-r6-b"), "ANNULE")
        self.assertIn(("DELETE", "/v3/order"), [(m, c) for m, c, _ in faux.appels])

    def test_non_protege_tient_la_crypto(self):  # B5
        _ordre6("o-r6-c", "NON_PROTEGE")
        self.assertEqual(ordres.vivant_sur("RSIXUSDT")["id"], "o-r6-c")
        memoire.executer("delete from ordres where id='o-r6-c'")


class Protection(unittest.TestCase):
    def test_sortie_d_un_ordre_a_proteger_annule_l_oco_retrouve(self):  # B3
        o = _ordre("o-r6-d", "A_PROTEGER")
        faux = Faux({("GET", "/v3/orderList"): {"orderListId": 55, "listOrderStatus": "EXECUTING"},
                     ("DELETE", "/v3/orderList"): {},
                     ("GET", "/v3/account"): {"balances": [{"asset": "BTC", "free": "1.0", "locked": "0"}]},
                     ("POST", "/v3/order"): {"orderId": 9, "executedQty": "1.0", "cummulativeQuoteQty": "100", "fills": []}})
        ordres._sortir(o, faux, "test")
        self.assertIn(("DELETE", "/v3/orderList"), [(m, c) for m, c, _ in faux.appels])
        self.assertEqual(_statut("o-r6-d"), "FERME")


class QuantiteNette(unittest.TestCase):
    def test_frais_pris_dans_la_crypto_deduits(self):  # B4
        rep = {"executedQty": "1.000", "fills": [{"commission": "0.001", "commissionAsset": "BTC"},
                                                {"commission": "0.5", "commissionAsset": "BNB"}]}
        self.assertEqual(ordres.quantite_nette(rep, "BTCUSDT"), Decimal("0.999"))


class HeureReelle(unittest.TestCase):
    def test_une_tache_longue_ne_antidate_pas_la_suivante(self):  # B6
        vu = []

        async def lente(t):
            time.sleep(1.1)

        async def note(t):
            vu.append(t)
        asyncio.run(Calendrier([Tache("lente", 0, lente), Tache("note", 0, note)]).tic(1000))
        self.assertGreaterEqual(vu[0], 1001)
