"""Politique de choix du modèle (llm.discuter), testée avec un faux transport à la place de _post : sans réseau."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from unittest import mock

from systeme import llm


def reponse(texte):
    return {"choices": [{"message": {"content": texte}}], "usage": {"total_tokens": 10}}


class Politique(unittest.TestCase):
    def setUp(self):
        self.pauses, self.envois = [], []
        for nom, valeur in (("modeles_pour", lambda role, mode, niveau: ("test", ["A", "B"])), ("classer", lambda l, role, photo, **k: l),
                            ("place_tokens", lambda m, msgs, mx: mx), ("_reserver", lambda m: True), ("_noter", lambda *a: None),
                            ("_en_pause", lambda *a, **k: None), ("reussite", lambda m: None),
                            ("mettre_en_pause", lambda m, statut: self.pauses.append(m))):
            p = mock.patch.object(llm, nom, valeur)
            p.start(); self.addCleanup(p.stop)

    def transport(self, *reponses):
        file = list(reponses)

        def _post(chemin, corps, timeout=300):
            self.envois.append((corps["model"], len(corps["messages"])))
            r = file.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        p = mock.patch.object(llm, "_post", _post)
        p.start(); self.addCleanup(p.stop)

    def test_illisible_compte_dans_les_echecs_du_fournisseur(self):
        # revue n°7 : 2 réponses illisibles chez le même fournisseur → son 3e modèle est sauté
        with mock.patch.object(llm, "modeles_pour", lambda role, mode, niveau: ("t", ["f/a", "f/b", "f/c", "g/d"])):
            self.transport(reponse("pas du json"), reponse("toujours pas"), reponse("non"), reponse("rien"), reponse('{"ok": 1}'))
            self.assertEqual(llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1), ({"ok": 1}, "g/d"))
        self.assertNotIn("f/c", [m for m, _ in self.envois])

    def test_reponse_vide_passe_au_modele_suivant(self):
        self.transport(reponse(""), reponse('{"ok": 1}'))
        self.assertEqual(llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1), ({"ok": 1}, "B"))
        self.assertEqual([m for m, _ in self.envois], ["A", "B"])

    def test_reponse_illisible_redemandee_une_fois_au_meme_modele(self):
        self.transport(reponse("pas du json"), reponse('{"ok": 2}'))
        self.assertEqual(llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1), ({"ok": 2}, "A"))
        self.assertEqual(self.envois[0][0], self.envois[1][0])
        self.assertGreater(self.envois[1][1], self.envois[0][1])  # le 2e essai voit sa réponse refusée

    def test_modele_en_panne_mis_en_pause(self):
        self.transport(llm.ErreurLLM("HTTP 429 rate limit"), reponse('{"ok": 3}'))
        self.assertEqual(llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1)[1], "B")
        self.assertEqual(self.pauses, ["A"])

    def test_tous_en_echec(self):
        self.transport(llm.ErreurLLM("HTTP 500"), llm.ErreurLLM("HTTP 500"))
        with self.assertRaises(llm.ErreurLLM):
            llm.discuter("juge", [{"role": "user", "content": "x"}], tours=1)


if __name__ == "__main__":
    unittest.main()
