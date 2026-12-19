"""Étape 20 : tableau de contrôle, mesures, serveur MCP en lecture seule, apprentissage éteint."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import io, json, random, unittest
from unittest import mock
from systeme import apprentissage as A, controle, mcp_serveur, memoire

class Etape20(unittest.TestCase):
    def test_tableau_complet(self):
        controle.mesurer("Débat de routine", 120)
        t = controle.tableau({"pause": False, "dernier_cycle": 0})
        for cle in ("bot", "ordres", "comptabilite", "positions", "blocages", "temps", "apprentissage", "actualites"):
            self.assertIn(cle, t)
        self.assertEqual(t["temps"]["débat"]["max_s"], 120)
        json.dumps(t, default=str)

    def test_mcp_lecture_seule(self):
        noms = [o["name"] for o in mcp_serveur.repondre({"id": 1, "method": "tools/list"})["result"]["tools"]]
        self.assertTrue(noms)
        for interdit in ("valider", "envoyer", "annuler", "refuser", "mode", "reglage"):
            self.assertFalse(any(interdit in n for n in noms), interdit)
        r = mcp_serveur.repondre({"id": 2, "method": "tools/call", "params": {"name": "ordres"}}, tableau=lambda: {"ordres": {"a_valider": []}})
        self.assertIn("a_valider", r["result"]["content"][0]["text"])
        self.assertIn("error", mcp_serveur.repondre({"id": 3, "method": "tools/call", "params": {"name": "ordre_valider"}}))
        self.assertIsNone(mcp_serveur.repondre({"method": "notifications/initialized"}))
        sortie = io.StringIO()
        mcp_serveur.tourner(io.StringIO('{"jsonrpc":"2.0","id":1,"method":"initialize"}\npas du json\n'), sortie)
        lignes = sortie.getvalue().splitlines()
        self.assertEqual(json.loads(lignes[0])["result"]["serverInfo"]["name"], "bot-trading-lecture-seule")
        self.assertEqual(json.loads(lignes[1])["error"]["code"], -32700)

    def test_apprentissage_eteint_avant_300(self):
        e = A.etat()
        self.assertFalse(e["allume"])
        self.assertEqual(A.filtre({"adx": 30}), (True, ""))

    def test_apprentissage_apprend_un_motif_clair(self):
        h = random.Random(3)
        ex = []
        for _ in range(400):
            adx = h.uniform(5, 50)
            ex.append(({"adx": adx, "rsi": h.uniform(20, 80)}, (adx > 25) == (h.random() < 0.85)))
        w = A.entrainer(ex[:300])
        self.assertGreater(A.predire(w, {"adx": 45}), A.predire(w, {"adx": 8}))
        t = A.marche_en_avant(ex)
        self.assertLess(t["brier_modele"], t["brier_simple"])

    def test_allume_seulement_si_l_humain_le_demande(self):
        h = random.Random(4)
        ex = [({"adx": a}, a > 25) for a in (h.uniform(5, 50) for _ in range(320))]
        with mock.patch.object(A, "exemples_fermes", return_value=ex):
            with mock.patch.dict(A.CONFIG, {"apprentissage": {"actif": False}}):
                self.assertFalse(A.etat()["allume"])
            with mock.patch.dict(A.CONFIG, {"apprentissage": {"actif": True}}):
                self.assertTrue(A.etat()["allume"])
                self.assertFalse(A.filtre({"adx": 6})[0])

if __name__ == "__main__":
    unittest.main()

class ContexteReel(unittest.TestCase):
    def test_contexte_lit_la_colonne_actif(self):
        """Bug du 18/12 : la requête des analyses oubliait « actif » → KeyError au premier débat réel.
        19/12 : la requête vit dans le registre des analyses ; on la lance sur la vraie table."""
        from systeme import registre_analyses
        self.assertIn("actif", registre_analyses.POUR_LE_JUGE)
        registre_analyses.avant("9999")  # la requête est valide sur la vraie table
