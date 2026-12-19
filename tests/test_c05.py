"""Régressions du plan C02/C05 : aucun réseau ni lecture des skills privés."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="c05-"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from systeme import skills as S, veille as V

COURS = {"quotes": {"BTC-USD": {"price": 42, "time": "2026-11-13T08:00:00Z"}}}
ACTUALITES = {"items": [{"title": "Titre témoin", "time": "2026-11-13T08:00:00Z"}]}


class SkillsC05(unittest.TestCase):
    def setUp(self):
        temporaire = tempfile.TemporaryDirectory()
        self.addCleanup(temporaire.cleanup)
        base = Path(temporaire.name)
        for nom, script in (("trader-alerts", "alerts.py"), ("trader-news", "news.py")):
            dossier = base / nom
            dossier.mkdir()
            (dossier / script).write_text("# fixture non exécutée\n", encoding="utf-8")
        for nom, valeur in (("DOSSIER_SKILLS", base), ("TRAVAIL", base),
                            ("JOURNAL_SKILLS", base / "consultations.jsonl"), ("_CACHE", {})):
            p = mock.patch.object(S, nom, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.appels = []
        self.sorties = {"alerts.py": COURS, "news.py": ACTUALITES}

    def executer(self, cmd):
        script = Path(cmd[0]).name
        self.appels.append(script)
        return 0, json.dumps(self.sorties[script]), ""

    def consulter(self, **kwargs):
        return S.consulter("BTCUSDT", {"prix", "actualites"}, executer=self.executer, **kwargs)

    def test_formats_invalides_isoles_jusqu_au_debat(self):
        for script, invalide in (("alerts.py", {"quotes": [1]}),
                                 ("news.py", {"items": None}),
                                 ("alerts.py", {"errors": 5}),
                                 ("alerts.py", {"errors": "abc"})):
            with self.subTest(script=script, invalide=invalide):
                S._CACHE.clear()
                self.sorties = {"alerts.py": COURS, "news.py": ACTUALITES, script: invalide}
                res = self.consulter()
                mauvais = next(r for r in res if r["erreurs"])
                self.assertIsNone(mauvais["donnees"])
                self.assertTrue(mauvais["erreurs"][0].startswith("format inattendu :"))
                bloc = S.pour_le_debat(res)["consultations"]
                self.assertEqual(len(bloc), 2)
                sain = next(r for r in bloc if "indisponible" not in r)
                if script == "alerts.py":
                    self.assertEqual(sain["titres"][0]["titre"], "Titre témoin")
                    self.assertNotIn("cours", next(r for r in bloc if "indisponible" in r))
                else:
                    self.assertEqual(sain["cours"]["price"], 42)

    def test_exception_imprevue_isolee_par_consulter(self):
        original = S.lancer
        def lancer(nom, *args):
            if nom == "trader-alerts":
                raise RuntimeError("panne imprévue")
            return original(nom, *args)
        with mock.patch.object(S, "lancer", side_effect=lancer):
            res = self.consulter()
        bloc = S.pour_le_debat(res)["consultations"]
        self.assertIn("RuntimeError", bloc[0]["indisponible"])
        self.assertNotIn("cours", bloc[0])
        self.assertEqual(bloc[1]["titres"][0]["titre"], "Titre témoin")

    def test_pannes_reessayees_a_15_minutes(self):
        for sortie in ({"errors": ["indisponible"]},
                       {"quotes": {}, "errors": ["indisponible"]},
                       {"quotes": {"BTC-USD": 1}, "errors": ["indisponible"]},
                       {"quotes": [1]}):
            with self.subTest(sortie=sortie):
                S._CACHE.clear()
                self.appels.clear()
                self.sorties["alerts.py"] = sortie
                with mock.patch.object(S.time, "time", return_value=1000):
                    premier = self.consulter(ttl_minutes=60)
                with mock.patch.object(S.time, "time", return_value=1899):
                    cache = self.consulter(ttl_minutes=60)
                self.assertTrue(cache[0]["depuis_cache"])
                self.assertEqual(len(self.appels), 2)
                if "errors" in sortie:
                    self.assertEqual(premier[0]["donnees"], sortie)
                with mock.patch.object(S.time, "time", return_value=1900):
                    self.consulter(ttl_minutes=60)
                self.assertEqual(self.appels.count("alerts.py"), 2)
                self.assertEqual(self.appels.count("news.py"), 1)

    def test_panne_illisible_reessayee_apres_30_minutes(self):
        with mock.patch.object(S.time, "time", return_value=1000):
            S.consulter("BTCUSDT", {"prix"}, executer=lambda c: (1, "illisible", "panne"))
        with mock.patch.object(S.time, "time", return_value=2800):
            r = S.consulter("BTCUSDT", {"prix"}, executer=self.executer)
        self.assertEqual(self.appels, ["alerts.py"])
        self.assertEqual(r[0]["donnees"], COURS)

    def test_succes_partiels_conservent_le_delai_normal(self):
        self.sorties = {"alerts.py": {**COURS, "errors": ["source secondaire en panne"]},
                        "news.py": {**ACTUALITES, "errors": ["source secondaire en panne"]}}
        with mock.patch.object(S.time, "time", return_value=1000):
            self.consulter(ttl_minutes=60)
        with mock.patch.object(S.time, "time", return_value=2800):
            res = self.consulter(ttl_minutes=60)
        self.assertEqual(len(self.appels), 2)
        self.assertTrue(all(r["depuis_cache"] for r in res))
        with mock.patch.object(S.time, "time", return_value=4600):
            self.consulter(ttl_minutes=60)
        self.assertEqual(len(self.appels), 4)

    def test_exploitable_selon_le_schema_du_skill(self):
        self.assertTrue(S._exploitable("trader-alerts", COURS))
        self.assertTrue(S._exploitable("trader-news", ACTUALITES))
        for nom, d in (("inconnu", COURS), ("trader-alerts", None),
                       ("trader-alerts", {"quotes": [1]}), ("trader-news", {"items": [1]}),
                       ("trader-news", {"items": None})):
            self.assertFalse(S._exploitable(nom, d))

    def test_cache_tache_courante_et_trace_sans_changer_observation(self):
        premier = self.consulter(tache="t1")
        second = self.consulter(tache="t2")
        self.assertEqual(len(self.appels), 2)
        for a, b in zip(premier, second):
            self.assertEqual(a["tache"], "t1")
            self.assertEqual(b["tache"], "t2")
            self.assertTrue(b["depuis_cache"])
            self.assertIsNotNone(datetime.fromisoformat(b["reutilise_le"]).tzinfo)
            self.assertEqual((a["consulte_le"], a["fraicheur"]), (b["consulte_le"], b["fraicheur"]))
            self.assertNotIn("reutilise_le", a)
        lignes = [json.loads(l) for l in S.JOURNAL_SKILLS.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lignes), 4)
        self.assertEqual([l["tache"] for l in lignes], ["t1", "t1", "t2", "t2"])
        self.assertTrue(all(l["depuis_cache"] and l["reutilise_le"] for l in lignes[2:]))


class VeilleC05(unittest.TestCase):
    def test_dates_invalides_ne_perdent_pas_la_video_suivante(self):
        bonne = {"id": "AAAAAAAAAAA", "lien": "https://www.youtube.com/watch?v=AAAAAAAAAAA",
                 "publie": "2026-11-13T08:00:00+01:00"}
        liste = {"chaines": [{"nom": "Témoin", "statut": "identifiee", "channel_id": "fixture"}]}
        for date in ({}, {"publie": None}, {"publie": 3}, {"publie": "illisible"},
                     {"publie": "2026-11-13T08:00:00"}):
            with self.subTest(date=date), mock.patch.object(V, "charger_liste", return_value=liste), \
                    mock.patch.object(V, "lire_flux", return_value=("Témoin", [date, bonne])):
                res = V.nouvelles_videos(lambda lien: False,
                                        maintenant=datetime(2026, 11, 13, 12, tzinfo=timezone.utc))
                self.assertEqual([v["id"] for v in res], ["AAAAAAAAAAA"])
                self.assertEqual(res[0]["publie"], bonne["publie"])


if __name__ == "__main__":
    unittest.main()
