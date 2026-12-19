"""Étape 3 (17/12/2026) : niveaux de modèles et disjoncteur."""
import json
import os
import sys
import unittest

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)

from systeme import evenements  # noqa: E402


class Modeles(unittest.TestCase):
    def test_modele_arrete_saute(self):
        for m in ('HTTP 410 : {"code":"model_shutdown"}', "HTTP 404 : model not found",
                  "This model is no longer available to new users"):
            self.assertEqual(evenements.statut_erreur(m), "modele_inconnu", m)

    def test_fournisseur_sans_cle(self):
        self.assertEqual(evenements.statut_erreur("No active credentials for provider: groq."), "sans_cle")

    def test_local_jamais_avocat_ni_juge(self):
        with open(os.path.join(RACINE, "config.json"), encoding="utf-8") as f:
            niveaux = json.load(f)["niveaux"]
        for n in ("standard", "fort"):
            self.assertFalse([m for m in niveaux[n] if m.startswith("local/")], n)

    def test_deux_familles_au_moins_par_niveau_de_debat(self):
        with open(os.path.join(RACINE, "config.json"), encoding="utf-8") as f:
            niveaux = json.load(f)["niveaux"]
        for n in ("standard", "fort"):
            self.assertGreaterEqual(len({m.split("/")[0] for m in niveaux[n]}), 3, n)


if __name__ == "__main__":
    unittest.main()
