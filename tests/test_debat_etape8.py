"""Débat (étape 8) : familles de modèles, local refusé, avis seul, ordre au hasard, plafond, alerte « attendre », skills absents."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import unittest
from unittest import mock

from systeme import debat, llm, memoire, skills, souvenirs
from systeme import registre_debats  # 19/12/2026 (revue n°4)
from tests.test_debat_rejeu import ATTENDRE, MARCHE, faux_discuter


class Modeles(unittest.TestCase):
    def test_familles(self):
        self.assertEqual(llm.famille("ovh/gpt-oss-120b"), llm.famille("groq/openai/gpt-oss-20b"))
        self.assertEqual(llm.famille("ovh/Qwen3.5-397B-A17B"), "qwen")
        self.assertEqual(llm.famille("local/ministral-rapide"), "mistral")
        self.assertNotEqual(llm.famille("gemini/gemini-3-flash-preview"), llm.famille("nvidia/nvidia/nemotron-3-ultra-550b-a55b"))

    def test_local_jamais_avocat_ni_juge(self):
        for mode in ("economie", "equilibre", "qualite"):
            for role in ("haussier", "baissier", "juge"):
                self.assertFalse([m for m in llm.modeles_pour(role, mode)[1] if m.startswith("local/")], (mode, role))
        self.assertTrue(any(m.startswith("local/") for m in llm.modeles_pour("x", niveau="rapide")[1]))


class Deroule(unittest.TestCase):
    def setUp(self):
        for table in ("debats", "souvenirs"):
            memoire.executer(f"delete from {table}")
        for cible, valeur in ((debat.memoire_classee, "rechercher"), (souvenirs, "vecteurs")):
            p = mock.patch.object(cible, valeur, side_effect=lambda *a, **k: [])
            p.start(); self.addCleanup(p.stop)

    def test_avis_seul_et_ordre_enregistres(self):
        with mock.patch.object(debat, "discuter", faux_discuter(ATTENDRE)):
            did, verdict, _ = debat.debattre(MARCHE, None, "economie")
        v = registre_debats.complet(did)["verdict"]
        self.assertEqual(v["_avis_seul"]["decision"], "ATTENDRE")
        self.assertEqual(sorted(v["_ordre_presente"]), ["baissier", "haussier"])

    def test_avis_seul_en_panne_ne_bloque_pas(self):
        def f(role, messages, **k):
            if role == "juge" and "Aucun avocat" in messages[1]["content"]:
                raise llm.ErreurLLM("saturé")
            return faux_discuter(ATTENDRE)(role, messages, **k)
        with mock.patch.object(debat, "discuter", f):
            _, verdict, _ = debat.debattre(MARCHE, None, "economie")
        self.assertIsNone(verdict["_avis_seul"]["decision"])
        self.assertEqual(verdict["decision"], "ATTENDRE")

    def test_juge_appel_en_panne_garde_le_debat(self):
        # revue n°7 : le 19/12, un ACHAT a été jeté avec tout le débat quand le juge d'appel n'a pas répondu
        from tests.test_debat_rejeu import ACHAT
        etiquettes = []

        def f(role, messages, **k):
            etiquettes.append(k.get("etiquette"))
            if k.get("etiquette") == "juge_appel":
                raise llm.ErreurLLM("saturé")
            return faux_discuter(ACHAT)(role, messages, **k)
        with mock.patch.object(debat, "discuter", f), mock.patch.dict(debat.CONFIG["vitesse"], {"pause_deuxieme_chance_s": 0}):
            did, verdict, _ = debat.debattre(MARCHE, None, "economie")
        self.assertIsNotNone(did)
        self.assertEqual(verdict["decision"], "ATTENDRE")
        self.assertTrue(verdict["_appel_indisponible"])
        self.assertEqual(verdict["_premier_juge"]["decision"], "ACHAT")
        self.assertIn("juge_avis", etiquettes)
        self.assertEqual(registre_debats.complet(did)["verdict"]["decision"], "ATTENDRE")

    def test_alerte_attendre(self):
        for _ in range(50):
            memoire.executer("insert into debats(cree_le, verdict) values('2026-12-01T00:00:00Z', ?)", (json.dumps({"decision": "ATTENDRE"}),))
        self.assertTrue(debat._alerte_attendre())
        memoire.executer("update debats set verdict=? where id=(select max(id) from debats)", (json.dumps({"decision": "ACHAT"}),))
        for _ in range(5):
            memoire.executer("insert into debats(cree_le, verdict) values('2026-12-02T00:00:00Z', ?)", (json.dumps({"decision": "ACHAT"}),))
        self.assertFalse(debat._alerte_attendre())


class Concerne(unittest.TestCase):
    def test_seules_les_videos_du_symbole(self):
        f = lambda actif, j: {"actif": actif, "json": json.dumps(j)}
        self.assertTrue(debat._concerne(f("BTCUSDT", {}), "BTCUSDT"))
        self.assertFalse(debat._concerne(f("NVDA", {}), "BTCUSDT"))
        self.assertFalse(debat._concerne(f(None, {"actifs": ["Jabil"], "concerne_crypto": False}), "BTCUSDT"))
        self.assertTrue(debat._concerne(f(None, {"actifs": ["BTC", "ETH"], "concerne_crypto": True}), "BTCUSDT"))


class Plafond(unittest.TestCase):
    def test_meme_plafond(self):
        d = debat._plafonner({"these": "x" * 2000, "arguments": [{"point": "p"}] * 20, "confiance": 0.7})
        self.assertEqual((len(d["these"]), len(d["arguments"]), d["confiance"]), (debat.PLAFOND_TEXTE, 6, 0.7))


class SkillsAbsents(unittest.TestCase):
    def test_absent_ignore_ensuite(self):
        skills._ABSENTS.clear(); skills._CACHE.clear()
        appels = []
        def lancer(nom, sym, tache, executer):
            appels.append(nom)
            return {"skill": nom, "symbole": sym, "tache": tache, "consulte_le": "x", "source": "s", "version": None,
                    "fraicheur": None, "donnees": None, "erreurs": ["script absent : x.py"]}
        with mock.patch.object(skills, "lancer", lancer):
            skills.consulter("BTCUSDT", {"actualites", "prix"}, executer=lambda *a: None)
            n = len(appels)
            skills._CACHE.clear()
            self.assertEqual(skills.consulter("BTCUSDT", {"actualites", "prix"}, executer=lambda *a: None), [])
        self.assertEqual(len(appels), n)
        skills._ABSENTS.clear(); skills._CACHE.clear()


if __name__ == "__main__":
    unittest.main()
