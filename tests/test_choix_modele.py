"""Choix du modèle (llm.classer) et Santé des IA (sante_ia) : ordre final testé avec une fausse photo, sans base."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from unittest import mock

from systeme import llm, sante_ia


def photo(modeles=None, roles=None, durees=None):
    return {"modeles": modeles or {}, "roles": roles or {}, "durees": durees or {}}


class Classer(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(llm.CONFIG, {"modeles_lents": ["lent/x"], "modeles_secours": []})
        p.start(); self.addCleanup(p.stop)

    def test_le_plus_rapide_ne_revient_pas_devant_un_modele_evite(self):
        # le défaut B1 : cohere/a, le plus rapide, était remis en tête du juge alors qu'un avocat l'avait déjà
        p = photo(durees={("cohere/a", "juge"): 2.0, ("gemini/g", "juge"): 40.0, ("cf/c", "juge"): 8.0})
        sortie = llm.classer(["cohere/a", "gemini/g", "cf/c", "cohere/b"], "juge", p, eviter=("cohere/a",), par_vitesse=True)
        self.assertEqual(sortie, ["cf/c", "gemini/g", "cohere/b", "cohere/a"])

    def test_autre_fournisseur_prefere_a_un_autre_modele_du_meme(self):
        sortie = llm.classer(["cohere/b", "nvidia/n"], "juge", photo(), eviter=("cohere/a",))
        self.assertEqual(sortie, ["nvidia/n", "cohere/b"])

    def test_rotation_gardee_entre_modeles_rapides(self):
        p = photo(durees={("a/1", "haussier"): 3.0, ("b/2", "haussier"): 9.0})
        self.assertEqual(llm.classer(["b/2", "a/1"], "haussier", p, par_vitesse=True), ["b/2", "a/1"])

    def test_malades_lents_et_prefere(self):
        p = photo(modeles={"m/x": (5, 0)})
        self.assertEqual(llm.classer(["m/x", "lent/x", "s/y"], "juge", p), ["s/y", "lent/x", "m/x"])
        self.assertEqual(llm.classer(["m/x", "s/y"], "juge", p, preferer="m/x")[0], "m/x")


class Sante(unittest.TestCase):
    def test_fournisseur_a_zero_sur_trois_en_panne(self):
        # le défaut B2 : NVIDIA à 0/6 réparti sur 6 modèles n'était jamais rétrogradé
        p = photo(modeles={"nvidia/a": (1, 0), "nvidia/b": (1, 0), "nvidia/c": (1, 0), "cohere/a": (3, 3)})
        self.assertEqual(sante_ia.malades(p, ["nvidia/z", "cohere/a"]), {"nvidia/z"})

    def test_bilan_alerte_un_seul_fiable(self):
        p = photo(modeles={"cohere/a": (60, 58), "gemini/g": (10, 3), "local/l": (40, 40), "ancien/x": (5, 5)})
        b = sante_ia.bilan(["cohere/a", "gemini/g", "nvidia/n", "local/l"], {}, p)
        self.assertEqual(b["fiables"], ["cohere"])
        self.assertIn("un seul fournisseur", b["alerte"])
        self.assertEqual((b["modeles_qui_repondent"], b["modeles_dans_les_listes"]), (3, 4))
        etats = {f["fournisseur"]: f["etat"] for f in b["fournisseurs"]}
        self.assertEqual((etats["nvidia"], etats["gemini"], etats["ancien"]), ("pas essayé", "fragile", "fiable"))
        self.assertFalse(next(f for f in b["fournisseurs"] if f["fournisseur"] == "ancien")["dans_les_listes"])


class Raccourcir(unittest.TestCase):
    def test_dossier_raccourci_pour_groq(self):
        with mock.patch.dict(llm.CONFIG, {"tokens_par_minute": {"groq": 8000}, "tokens_reponse_minimum": 1500}):
            msgs = [{"role": "system", "content": "consigne"}, {"role": "user", "content": "DEBUT" + "x" * 30000 + "FORMAT"}]
            self.assertIsNone(llm.place_tokens("groq/m", msgs, 4000))
            court = llm.raccourcir(msgs, "groq/m")
            self.assertTrue(court[1]["content"].startswith("DEBUT") and court[1]["content"].endswith("FORMAT"))
            self.assertIn("dossier raccourci", court[1]["content"])
            self.assertIsNotNone(llm.place_tokens("groq/m", court, 4000))
            self.assertIsNone(llm.raccourcir([{"content": "x" * 200000}], "groq/m"))  # trop à couper : on saute


class EchecsParFournisseur(unittest.TestCase):
    def test_deux_echecs_du_meme_fournisseur_suffisent(self):
        envois = []

        def _post(chemin, corps, timeout=300):
            envois.append(corps["model"])
            if corps["model"].startswith("nv/"):
                raise llm.ErreurLLM("HTTP 500")
            return {"choices": [{"message": {"content": '{"ok": 1}'}}], "usage": {}}
        with mock.patch.multiple(llm, _post=_post, modeles_pour=lambda r, m, n: ("t", ["nv/1", "nv/2", "nv/3", "co/a"]),
                                 _reserver=lambda m: True, _noter=lambda *a: None, mettre_en_pause=lambda *a: None):
            self.assertEqual(llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1)[1], "co/a")
        self.assertEqual(envois, ["nv/1", "nv/2", "co/a"])


if __name__ == "__main__":
    unittest.main()


class FiablesEtEconomie(unittest.TestCase):
    """19/12/2026 : le juge passe d'abord par les IA fiables ; mode économie automatique."""

    def test_juge_fiables_d_abord(self):
        p = photo(modeles={"nv/lent": (4, 1), "gem/ok": (10, 9)})
        with mock.patch.dict(llm.CONFIG, {"modeles_lents": [], "modeles_secours": [],
                                          "vitesse": {"fiables_d_abord": ["juge"]}}):
            self.assertEqual(llm.classer(["neuf/x", "gem/ok"], "juge", p), ["gem/ok", "neuf/x"])
            # le haussier garde l'ordre du roulement
            self.assertEqual(llm.classer(["neuf/x", "gem/ok"], "haussier", p), ["neuf/x", "gem/ok"])

    def test_fiable(self):
        p = photo(modeles={"a/1": (10, 6), "b/2": (10, 5), "c/3": (2, 2)})
        self.assertEqual([sante_ia.fiable(p, m) for m in ("a/1", "b/2", "c/3", "d/4")], [True, False, False, False])

    def test_facteur_rythme(self):
        from systeme import rythme
        cfg = {"actif": True, "minimum_appels": 10, "paliers": [[0.3, 2], [0.5, 3]]}
        def p(n, ok):
            return photo(roles={("m/a", "juge"): (n, ok), ("m/a", "archiviste"): (50, 0)})
        def f(ph, pauses=None, listes=("m/a", "m/b", "m/c", "m/d"), c=cfg):
            return rythme.facteur(1, ph, pauses or {}, list(listes), c)
        self.assertEqual(f(p(20, 18)), 1)
        self.assertEqual(f(p(20, 13)), 2)
        self.assertEqual(f(p(20, 8)), 3)
        self.assertEqual(f(p(5, 0)), 1)   # trop peu d'appels pour juger
        self.assertEqual(f(p(20, 0), c={"actif": False}), 1)
        # revue n°7 : presque tout en pause, presque aucun appel noté → le mode économie reste actif
        self.assertEqual(f(p(2, 2), pauses={"m/a": 1, "m/b": 1, "m/c": 1}), 3)
        self.assertEqual(f(p(2, 2), pauses={"m/a": 1, "m/b": 1, "m/c": 1, "m/d": 1}), 3)

    def test_tableau_hors_du_bot_lit_le_coeur(self):
        from systeme import coeur, controle
        import tempfile, pathlib
        fichier = pathlib.Path(tempfile.mkdtemp()) / "coeur.json"
        coeur.ecrire("pause", fichier=fichier, bot={"pause": True, "occupe": "Débat", "dernier_cycle": 0.0, "facteur_rythme": 2})
        with mock.patch.object(coeur, "FICHIER", fichier):
            bot = controle.tableau()["bot"]
        self.assertEqual((bot["pause"], bot["occupe"], bot["rythme_economie"]), (True, "Débat", 2))

    def test_essai_court_pour_un_modele_peu_fiable(self):
        delais = []

        def _post(chemin, corps, timeout=300):
            delais.append((corps["model"], timeout))
            raise llm.ErreurLLM("OmniRoute injoignable ou trop lent")
        p = photo(modeles={"gem/ok": (10, 9)})
        with mock.patch.object(llm, "modeles_pour", lambda role, mode, niveau: ("t", ["nv/x", "gem/ok"])), \
             mock.patch.object(llm, "classer", lambda l, role, photo, **k: l), \
             mock.patch.object(llm.sante_ia if hasattr(llm, "sante_ia") else sante_ia, "photo", lambda *a, **k: p), \
             mock.patch.object(llm, "_post", _post), mock.patch.object(llm, "_noter", lambda *a: None), \
             mock.patch.object(llm, "mettre_en_pause", lambda *a: None), mock.patch.object(llm, "_reserver", lambda m: True), \
             mock.patch.object(llm, "_en_pause", lambda *a, **k: None), \
             mock.patch.dict(llm.CONFIG, {"vitesse": {"delai_essai_peu_fiable_s": 60}}):
            with self.assertRaises(llm.ErreurLLM):
                llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1, delai_max_s=240)
        self.assertEqual(delais[0][0], "nv/x")
        self.assertLessEqual(delais[0][1], 60)
        self.assertGreater(delais[1][1], 60)
