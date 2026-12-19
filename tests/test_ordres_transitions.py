"""19/12/2026 (revue n°4) : statuts d'un Ordre écrits à un seul endroit, et plus d'Ordre « protégé » sans OCO."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import memoire, ordres
from systeme.config import iso


def _ordre(oid, statut, ref_oco=None):
    memoire.executer("insert into ordres (id, signal_id, cree_le, mode, symbole, sens, prix, quantite, stop, stop_limite, objectif, "
                     "statut, valide_le, ref_oco, rempli_le, json) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (oid, "sig-tr", iso(), "testnet", "BTCUSDT", "ACHAT", "100", "1.0", "95", "94.9", "110", statut, iso(),
                      ref_oco, iso(), "{}"))


def _statut(oid):
    return memoire.lignes("select statut, ref_oco from ordres where id=?", (oid,))[0]


class FauxBinance:
    def __init__(self, oco_existant=None):
        self.appels, self.oco_existant = [], oco_existant

    def __call__(self, methode, chemin, params, mode):
        self.appels.append((methode, chemin, params))
        if chemin == "/v3/orderList" and methode == "GET":
            if self.oco_existant is not None and "origClientOrderId" in params:
                return {"orderListId": self.oco_existant, "listOrderStatus": "EXECUTING"}
            raise ordres.ErreurOrdre("-2011 inconnu")
        if chemin == "/v3/orderList/oco":
            return {"orderListId": 4242}
        if chemin == "/v3/account":
            return {"balances": [{"asset": "BTC", "free": "1.0"}]}
        raise AssertionError((methode, chemin))


class Transitions(unittest.TestCase):
    def setUp(self):
        memoire.executer("delete from ordres where id like 'o-tr-%'")

    tearDown = setUp

    def test_passage_interdit_refuse(self):
        _ordre("o-tr-1", "FERME")
        o = memoire.lignes("select * from ordres where id='o-tr-1'")[0]
        with self.assertRaises(ordres.ErreurOrdre):
            ordres._passer(o, "PROTEGE")
        self.assertEqual(_statut("o-tr-1")["statut"], "FERME")

    def test_ordre_change_entre_temps_rien_ecrit(self):
        _ordre("o-tr-2", "ENVOYE")
        o = memoire.lignes("select * from ordres where id='o-tr-2'")[0]
        memoire.executer("update ordres set statut='ANNULE' where id='o-tr-2'")
        with self.assertRaises(ordres.ErreurOrdre):
            ordres._passer(o, "A_PROTEGER")
        self.assertEqual(_statut("o-tr-2")["statut"], "ANNULE")

    def test_achete_sans_oco_est_protege_au_passage_suivant(self):
        _ordre("o-tr-3", "A_PROTEGER")
        faux = FauxBinance()
        ordres.suivre(appel=faux, public=None)
        self.assertEqual(dict(_statut("o-tr-3")), {"statut": "PROTEGE", "ref_oco": "4242"})
        oco = [a for a in faux.appels if a[1] == "/v3/orderList/oco"][0][2]
        self.assertEqual(oco["listClientOrderId"], "o-tr-3-oco")

    def test_oco_deja_pose_pas_de_doublon(self):
        _ordre("o-tr-4", "A_PROTEGER")
        faux = FauxBinance(oco_existant=77)
        ordres.suivre(appel=faux, public=None)
        self.assertEqual(dict(_statut("o-tr-4")), {"statut": "PROTEGE", "ref_oco": "77"})
        self.assertFalse(any(a[1] == "/v3/orderList/oco" for a in faux.appels))

    def test_erreur_reseau_laisse_a_proteger(self):
        _ordre("o-tr-5", "A_PROTEGER")

        class Coupure(FauxBinance):
            def __call__(self, methode, chemin, params, mode):
                if chemin == "/v3/orderList/oco":
                    raise ConnectionError("réseau coupé")
                return super().__call__(methode, chemin, params, mode)
        ordres.suivre(appel=Coupure(), public=None)
        self.assertEqual(_statut("o-tr-5")["statut"], "A_PROTEGER")


class SortieDuJuge(unittest.TestCase):
    def setUp(self):
        memoire.executer("delete from ordres where id like 'o-sj-%'")

    tearDown = setUp

    class Vente(FauxBinance):
        def __call__(self, methode, chemin, params, mode):
            if chemin == "/v3/orderList" and methode == "DELETE":
                self.appels.append((methode, chemin, params))
                return {}
            if chemin == "/v3/order" and methode == "POST":
                self.appels.append((methode, chemin, params))
                return {"orderId": 5, "executedQty": "1.0", "cummulativeQuoteQty": "101.0"}
            return super().__call__(methode, chemin, params, mode)

    def test_testnet_revend_au_marche(self):
        _ordre("o-sj-1", "PROTEGE", ref_oco="9")
        memoire.executer("update ordres set signal_id='sig-sj-1' where id='o-sj-1'")
        self.assertEqual(ordres.demander_sortie("sig-sj-1", "sortie décidée par le Juge"), 1)
        faux = self.Vente()
        ordres.suivre(appel=faux, public=None)
        self.assertEqual(_statut("o-sj-1")["statut"], "FERME")
        self.assertTrue(any(a[0] == "DELETE" for a in faux.appels))

    def test_argent_reel_alerte_sans_vendre(self):
        _ordre("o-sj-2", "PROTEGE", ref_oco="9")
        memoire.executer("update ordres set signal_id='sig-sj-2', mode='reel' where id='o-sj-2'")
        ordres.demander_sortie("sig-sj-2", "sortie décidée par le Juge")
        faux = self.Vente()
        ordres._sortir(memoire.lignes("select * from ordres where id='o-sj-2'")[0], faux, "sortie demandée")
        self.assertEqual(_statut("o-sj-2")["statut"], "PROTEGE")
        self.assertFalse(any(a[0] in ("POST", "DELETE") for a in faux.appels))
        self.assertTrue(memoire.lignes("select sortie_demandee s from ordres where id='o-sj-2'")[0]["s"].startswith("ALERTE"))

    def test_prix_non_verifie_n_enseigne_rien(self):
        from systeme import conditions, registre_signaux
        memoire.executer("delete from signaux where id='sig-sj-3'")
        registre_signaux.enregistrer({"id": "sig-sj-3", "cree_le": iso(), "symbole": "BTCUSDT", "decision": "ACHAT"}, "EN_ATTENTE")
        registre_signaux.noter_execution("sig-sj-3", "reel", 100.0, False)
        import json
        s = json.loads(memoire.lignes("select json from signaux where id='sig-sj-3'")[0]["json"])
        self.assertFalse(conditions.apprenable(s))
        memoire.executer("delete from signaux where id='sig-sj-3'")


class TransactionAvecExecuter(unittest.TestCase):
    def test_executer_dans_une_transaction_annulee_n_ecrit_rien(self):
        memoire.executer("delete from ordres where id='o-tr-6'")
        with self.assertRaises(RuntimeError):
            with memoire.transaction():
                _ordre("o-tr-6", "ENVOYE")
                raise RuntimeError("arrêt au milieu")
        self.assertEqual(memoire.lignes("select count(*) n from ordres where id='o-tr-6'")[0]["n"], 0)


if __name__ == "__main__":
    unittest.main()
