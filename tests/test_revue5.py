"""19/12/2026 (revue n°5) : comptabilité par mode, pannes réseau ≠ refus, Protection déjà terminée, solde vide."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import comptabilite, memoire, ordres
from systeme.config import iso


def _ordre(oid, statut, ref_oco=None, ref_achat="11"):
    memoire.executer("delete from ordres where id=?", (oid,))
    memoire.executer("insert into ordres (id, signal_id, cree_le, mode, symbole, sens, prix, quantite, stop, stop_limite, objectif, "
                     "statut, valide_le, ref_achat, ref_oco, rempli_le, json) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (oid, "sig-" + oid, iso(), "testnet", "BTCUSDT", "ACHAT", "100", "1.0", "95", "94.9", "110", statut, iso(),
                      ref_achat, ref_oco, iso(), "{}"))
    return memoire.lignes("select * from ordres where id=?", (oid,))[0]


def _statut(oid):
    return memoire.lignes("select statut from ordres where id=?", (oid,))[0]["statut"]


class Faux:
    def __init__(self, reponses):
        self.reponses, self.appels = reponses, []

    def __call__(self, methode, chemin, params, mode):
        self.appels.append((methode, chemin, params))
        r = self.reponses.get((methode, chemin))
        if isinstance(r, Exception):
            raise r
        if r is None:
            raise ordres.ErreurOrdre("-2011 inconnu")
        return r(params) if callable(r) else r


def tearDownModule():  # les autres tests appellent suivre() sur TOUS les ordres : rien ne doit traîner
    memoire.executer("delete from ordres where id like 'o-r5-%'")


class ComptaParMode(unittest.TestCase):
    def test_fictif_et_testnet_du_meme_signal_sont_gardes(self):
        memoire.executer("delete from comptabilite where signal_id='sig-cpm'")
        s = {"id": "sig-cpm", "symbole": "BTCUSDT"}
        self.assertTrue(comptabilite.noter(s, "VENTE", 100, mode="fictif", quantite=1))
        self.assertTrue(comptabilite.noter(s, "VENTE", 101, mode="testnet", quantite=1))
        self.assertFalse(comptabilite.noter(s, "VENTE", 101, mode="testnet", quantite=1))  # doublon : ignoré
        self.assertEqual(memoire.lignes("select count(*) n from comptabilite where signal_id='sig-cpm'")[0]["n"], 2)

    def test_ancienne_table_migree_sans_perte(self):
        with memoire.transaction() as db:
            db.execute("alter table comptabilite rename to comptabilite_test_sauve")
            db.execute("create table comptabilite (id integer primary key, quand text, signal_id text, symbole text, sens text, "
                       "quantite real, prix real, frais_usdt real, mode text, ref_echange text, verifie integer default 1, "
                       "unique(signal_id, sens))")
            db.execute("insert into comptabilite (quand, signal_id, symbole, sens, quantite, prix, frais_usdt, mode) "
                       "values ('x', 'sig-mig', 'BTCUSDT', 'ACHAT', 1, 100, 0.1, 'fictif')")
        try:
            self.assertTrue(comptabilite._migrer_cle_unique())
            self.assertFalse(comptabilite._migrer_cle_unique())  # une seule fois
            self.assertEqual(memoire.lignes("select count(*) n from comptabilite where signal_id='sig-mig'")[0]["n"], 1)
            self.assertTrue(comptabilite.noter({"id": "sig-mig", "symbole": "BTCUSDT"}, "ACHAT", 100, mode="testnet", quantite=1))
        finally:
            with memoire.transaction() as db:
                db.execute("drop table comptabilite")
                db.execute("alter table comptabilite_test_sauve rename to comptabilite")


class PanneReseau(unittest.TestCase):
    def test_panne_pendant_la_protection_ne_vend_pas(self):
        o = _ordre("o-r5-1", "A_PROTEGER")
        faux = Faux({("GET", "/v3/account"): {"balances": [{"asset": "BTC", "free": "1"}]},
                     ("POST", "/v3/orderList/oco"): ordres.Injoignable("délai dépassé")})
        with self.assertRaises(ordres.Injoignable):
            ordres._proteger(o, faux)
        self.assertEqual(_statut("o-r5-1"), "A_PROTEGER")
        self.assertFalse(any(a[1] == "/v3/order" for a in faux.appels))

    def test_achat_sans_reponse_retrouve_par_son_nom(self):
        o = _ordre("o-r5-2", "ENVOYE", ref_achat=None)
        faux = Faux({("GET", "/v3/order"): lambda p: {"orderId": 77, "status": "NEW", "executedQty": "0"}})
        ordres._suivre_achat(o, faux, public=None)
        self.assertEqual(faux.appels[0][2].get("origClientOrderId"), "o-r5-2")
        self.assertEqual(memoire.lignes("select ref_achat from ordres where id='o-r5-2'")[0]["ref_achat"], "77")

    def test_achat_jamais_arrive_annule(self):
        o = _ordre("o-r5-3", "ENVOYE", ref_achat=None)
        faux = Faux({("GET", "/v3/order"): ordres.ErreurOrdre("Binance a refusé (400) : {\"code\":-2013}")})
        ordres._suivre_achat(o, faux, public=None)
        self.assertEqual(_statut("o-r5-3"), "ANNULE")


class ProtectionDejaTerminee(unittest.TestCase):
    def test_protection_qui_a_vendu_ferme_l_ordre(self):
        memoire.executer("delete from comptabilite where signal_id='sig-o-r5-4'")
        o = _ordre("o-r5-4", "A_PROTEGER")
        faux = Faux({("GET", "/v3/orderList"): {"orderListId": 9, "listOrderStatus": "ALL_DONE", "orders": [{"orderId": 3}]},
                     ("GET", "/v3/order"): {"status": "FILLED", "executedQty": "1.0", "cummulativeQuoteQty": "110"}})
        ordres._proteger(o, faux)
        self.assertEqual(_statut("o-r5-4"), "FERME")
        self.assertFalse(any(a[1] == "/v3/orderList/oco" for a in faux.appels))
        self.assertEqual(memoire.lignes("select count(*) n from comptabilite where signal_id='sig-o-r5-4' and sens='VENTE'")[0]["n"], 1)

    def test_rien_a_vendre_ne_boucle_pas(self):
        o = _ordre("o-r5-5", "A_REVENDRE")
        faux = Faux({("GET", "/v3/account"): {"balances": [{"asset": "BTC", "free": "0"}]}})
        self.assertFalse(ordres._vendre_au_marche(o, faux, "revente"))
        self.assertEqual(_statut("o-r5-5"), "FERME")
        self.assertFalse(any(a[0] == "POST" for a in faux.appels))



class PositionEtOrdre(unittest.TestCase):
    def test_pas_de_deuxieme_achat_quand_un_ordre_tient_la_crypto(self):
        from systeme import signaux
        _ordre("o-r5-6", "PROTEGE", ref_oco="5")
        memoire.executer("update ordres set symbole='ZZZUSDT' where id='o-r5-6'")
        p = signaux.position_ouverte("ZZZUSDT")
        self.assertIsNotNone(p)
        self.assertEqual(p["statut"], "ORDRE_PROTEGE")
        memoire.executer("delete from ordres where id='o-r5-6'")
        self.assertIsNone(signaux.position_ouverte("ZZZUSDT"))

    def test_sortie_du_juge_atteint_l_ordre_meme_sans_position_fictive(self):
        from systeme import evaluateur, registre_signaux
        _ordre("o-r5-7", "PROTEGE", ref_oco="5")
        memoire.executer("delete from signaux where id in ('sig-o-r5-7', 'sort-r5-7')")
        registre_signaux.enregistrer({"id": "sig-o-r5-7", "cree_le": iso(), "symbole": "BTCUSDT", "decision": "ACHAT"}, "EN_ATTENTE")
        evaluateur._sortie_demandee({"id": "sort-r5-7", "position_fermee": "sig-o-r5-7", "prix_reference": "100", "cree_le": iso()})
        self.assertEqual(memoire.lignes("select sortie_demandee s from ordres where id='o-r5-7'")[0]["s"], "sortie décidée par le Juge")
        memoire.executer("delete from signaux where id in ('sig-o-r5-7', 'sort-r5-7')")


if __name__ == "__main__":
    unittest.main()
