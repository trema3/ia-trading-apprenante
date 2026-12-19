"""Étape 17 : conditions, statistiques, stop appris, autopsie (cas inspirés de qrak/LLM_trader, MIT, test_vector_memory.py)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json, unittest
from datetime import timedelta
from systeme import conditions as C, evaluateur, memoire, souvenirs
from systeme.config import iso, maintenant

BASE = {"adx": 30, "rsi": 55, "choppiness": 45, "atr_pct": 1.0, "mfi": 50, "cmf": 0.05, "accord": "haussier", "regime": "haussier"}

def signal(i, stop_atr, r, jours=1, cond=None, verifie=None):
    j = {"id": f"s{i}", "entree": {"prix": 100}, "stop_loss": 100 - stop_atr * 2, "atr14_1h": 2, "conditions": cond or BASE}
    if verifie is not None:
        j["execution"] = {"prix_verifie": verifie}
    memoire.executer("insert into signaux(id, cree_le, symbole, decision, json, statut, resultat_r) values(?,?,?,?,?,?,?)",
                     (f"test17-{i}", iso(maintenant() - timedelta(days=jours)), "BTCUSDT", "ACHAT", json.dumps(j), "GAGNANT", r))

class Etape17(unittest.TestCase):
    def setUp(self):
        memoire.executer("delete from signaux where id like 'test17-%'")

    def test_correspondance(self):
        self.assertEqual(C.correspondance(BASE, BASE), 1.0)
        self.assertEqual(C.correspondance(BASE, dict(BASE, adx=33, rsi=63)), 1.0)  # petits écarts = même condition
        self.assertLess(C.correspondance(BASE, dict(BASE, atr_pct=2.0, choppiness=70)), 1.0)
        self.assertEqual(C.correspondance(BASE, dict(BASE, mfi=0)) < 1, True)  # un MFI mesuré à 0 compte
        self.assertIsNone(C.correspondance({"adx": 1, "rsi": 2}, {"adx": 1, "rsi": 2}))  # moins de 4 comparables
        self.assertIsNone(C.correspondance(BASE, None))

    def test_extraire_depuis_la_photo(self):
        m = {"atr14_1h_pct": 1.2, "regime": {"etat": "plat"}, "accord_unites_de_temps": {"accord": "mitige"},
             "indicateurs": {"1h": {"adx": {"adx": 22}, "rsi14": 48, "choppiness": None}}}
        self.assertEqual(C.extraire(m), {"adx": 22, "rsi": 48, "atr_pct": 1.2, "accord": "mitige", "regime": "plat"})

    def test_rappel_favorise_les_memes_conditions(self):
        q = maintenant()
        c = [{"id": 1, "similarite": 0.8, "couche": "moyen", "publie_le": iso(q), "conditions": json.dumps(BASE)},
             {"id": 2, "similarite": 0.8, "couche": "moyen", "publie_le": iso(q), "conditions": json.dumps(dict(BASE, adx=10, rsi=20, choppiness=80, accord="baissier"))}]
        self.assertEqual(souvenirs.classer(c, None, q, m=0.5, conditions=BASE)[0]["id"], 1)

    def test_stats_par_condition(self):
        for i in range(6):
            signal(i, 1.5, 1.0 if i % 2 else -1.0)
        s = C.stats_par_condition()
        self.assertEqual(s["adx"][">30"]["n"], 6)
        self.assertEqual(s["adx"][">30"]["gagnants_pct"], 50)

    def test_stop_appris(self):
        self.assertIsNone(C.stop_appris())
        for i in range(10):
            signal(i, 2.2, 0.8)
            signal(100 + i, 0.7, -0.5)
        self.assertEqual(C.stop_appris(), 2.5)
        self.assertIsNone(C.stop_appris(avant=iso(maintenant() - timedelta(days=5))))  # le futur ne compte jamais

    def test_prix_non_verifie_n_enseigne_rien(self):
        self.assertTrue(C.apprenable({}))
        self.assertFalse(C.apprenable({"execution": {"prix_verifie": False}}))
        for i in range(6):
            signal(i, 1.5, 1.0, verifie=False)
        self.assertEqual(C.stats_par_condition(), {})

    def test_autopsie(self):
        memoire.executer("delete from souvenirs where ref='s-autop-autopsie'")
        def ia(role, messages):
            self.assertEqual(role, "autopsie")
            return {"cause_principale": "entrée contre la tendance 4 h", "lecon": "Attendre l'accord 4 h."}, "test/m"
        sig = {"id": "s-autop", "conditions": BASE, "debat_id": None}
        self.assertIsNotNone(evaluateur.autopsie(sig, "PERDANT", -1.0, "stop touché", discuter=ia))
        self.assertIn("Attendre l'accord", memoire.lignes("select texte from souvenirs where ref='s-autop-autopsie'")[0]["texte"])
        self.assertIsNone(evaluateur.autopsie(sig, "PERDANT", -1.0, "x", discuter=lambda r, m: ({"lecon": ""}, "m")))

if __name__ == "__main__":
    unittest.main()
