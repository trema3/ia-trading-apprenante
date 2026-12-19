"""Sources vidéo (étape 7) : poids lissé, écart à acheter-et-garder, motifs de pub, promo cachée, glossaire."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import memoire, sources


class Poids(unittest.TestCase):
    def test_lissage_0_1_20_analyses(self):
        m = 0.35
        self.assertAlmostEqual(sources.poids(0, 0, m), 0.35)          # rien de noté : la moyenne
        self.assertAlmostEqual(sources.poids(1, 1, m), round(2.75 / 6, 3))  # 1 sur 1 ne vaut pas 100 %
        self.assertAlmostEqual(sources.poids(20, 20, m), round(21.75 / 25, 3))
        self.assertAlmostEqual(sources.poids(1, 6, 0.35), round(2.75 / 11, 3))  # ~0,25 au lieu de 0,17

    def test_fiabilite_en_base(self):
        memoire.executer("delete from analyses")
        for auteur, biais, var, ok in (("A", "haussier", 3.0, 1), ("A", "haussier", -2.0, 0), ("B", "baissier", -4.0, 1)):
            memoire.executer("insert into analyses(cree_le, source_type, auteur, biais, variation_pct, horizon_heures, evaluee, correcte)"
                             " values('2026-11-01T00:00:00Z','lien',?,?,?,24,1,?)", (auteur, biais, var, ok))
        f = {x["source"]: x for x in sources.fiabilite_sources()}
        self.assertEqual(f["A"]["moyenne_toutes_sources_pct"], 67)
        self.assertEqual(f["A"]["ecart_vs_acheter_garder_pct"], 0.0)  # suivre un haussier = acheter et garder
        self.assertEqual(f["B"]["ecart_vs_acheter_garder_pct"], 4.0)  # rester dehors pendant -4 %
        self.assertIsNone(f["A"]["justesse_inverse_pct"])  # jamais avant 30 prédictions
        self.assertAlmostEqual(sources.poids_source("inconnue"), 0.667)
        memoire.executer("delete from analyses")


class Promo(unittest.TestCase):
    def test_motifs(self):
        motifs, cachee = sources.detecter_promo("Analyse BTC", "Inscris-toi ici https://www.bybit.com/invite?ref=ABC123 bonus de 400€")
        self.assertTrue(motifs)
        self.assertTrue(cachee)
        self.assertEqual(sources.facteur_promo(False, motifs, cachee), 0.25)

    def test_promo_declaree(self):
        motifs, cachee = sources.detecter_promo("", "Collaboration commerciale avec OKX, code promo BTC10")
        self.assertTrue(motifs)
        self.assertFalse(cachee)
        self.assertEqual(sources.facteur_promo(False, motifs, cachee), 0.5)

    def test_rien(self):
        self.assertEqual(sources.detecter_promo("Le RSI est à 70", "Analyse technique du bitcoin"), ([], False))
        self.assertEqual(sources.facteur_promo(False, [], False), 1.0)
        self.assertEqual(sources.facteur_promo(True, [], False), 0.5)  # l'avis de l'analyste compte aussi


class Glossaire(unittest.TestCase):
    def test_jargon(self):
        self.assertEqual(sources.corriger_jargon("le air ess i du bit coin et la M A C D"), "le RSI du Bitcoin et la MACD")
        self.assertEqual(sources.corriger_jargon("I am a trader"), "I am a trader")


if __name__ == "__main__":
    unittest.main()
