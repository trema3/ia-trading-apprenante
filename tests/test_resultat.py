"""Résultat d'un Verdict (recherche et revue n°8 du 19/12/2026) : chaque Verdict noté par les trois barrières."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import unittest
from unittest import mock

from systeme import memoire, resultat, souvenirs

T0 = 1_800_000_000  # secondes


def bougies(chemin):
    """Bougies 1 min à partir de T0 : liste de (high, low, close) répétées 60 fois par heure."""
    sortie, t = [], T0 * 1000
    for h, l, c in chemin:
        for _ in range(60):
            sortie.append({"t": t, "o": c, "h": h, "l": l, "c": c})
            t += 60_000
    return sortie


def debat(did, decision, confiance=0.8, modele="m/juge"):
    from systeme.config import iso_depuis_s
    memoire.executer("insert into debats(id, cree_le, symbole, contexte, verdict, modeles) values(?,?,?,?,?,?)",
                     (did, iso_depuis_s(T0), "ZZZUSDT", json.dumps({"marche": {"prix": 100.0, "atr14_1h": 1.0}}),
                      json.dumps({"decision": decision, "confiance": confiance}), json.dumps(["h", "b", modele])))


class Resultat(unittest.TestCase):
    def setUp(self):
        resultat._table()
        for t in ("debats", "verdicts_notes", "rappels"):
            memoire.executer(f"delete from {t}")

    def noter(self, chemin):
        return resultat.noter_en_attente(T0 + 80 * 3600, bougies_fn=lambda *a, **k: bougies(chemin))

    def test_achat_juste_quand_objectif_touche(self):
        debat(1, "ACHAT")
        self.assertEqual(self.noter([(100.5, 99.5, 100)] * 2 + [(109, 100, 108.5)] + [(108, 107, 108)] * 75), 1)
        l = memoire.lignes("select * from verdicts_notes")[0]
        self.assertEqual((l["barriere"], l["juste"]), ("objectif", 1))
        self.assertGreater(l["r"], 2)

    def test_attendre_juste_quand_stop_touche_et_souvenirs_juges(self):
        debat(2, "ATTENDRE", 0.7)
        with mock.patch.object(souvenirs, "juger_debat") as juger:
            self.noter([(100.5, 96.5, 97)] + [(97, 96, 96.5)] * 76)
        l = memoire.lignes("select * from verdicts_notes")[0]
        self.assertEqual((l["decision"], l["barriere"], l["juste"]), ("ATTENDRE", "stop", 1))
        juger.assert_called_once_with(2, True, suivi="baissier")

    def test_pas_avant_72h_et_jamais_deux_fois(self):
        debat(3, "ATTENDRE")
        self.assertEqual(resultat.noter_en_attente(T0 + 10 * 3600, bougies_fn=lambda *a, **k: []), 0)
        chemin = [(100.5, 99.5, 100)] * 77
        self.assertEqual(self.noter(chemin), 1)
        self.assertEqual(self.noter(chemin), 0)
        self.assertEqual(memoire.lignes("select barriere from verdicts_notes")[0]["barriere"], "duree")

    def test_calibration(self):
        debat(4, "ATTENDRE", 0.9)
        debat(5, "ATTENDRE", 0.9)
        with mock.patch.object(souvenirs, "juger_debat"):
            self.noter([(100.5, 99.5, 100)] * 2 + [(109, 100, 108.5)] + [(108, 107, 108)] * 75)  # hausse : ATTENDRE faux
        c = resultat.calibration()
        self.assertEqual((c["tous"]["n"], c["tous"]["justes_pct"], c["tous"]["occasions_manquees"]), (2, 0.0, 2))
        self.assertEqual(c["tous"]["brier"], 0.81)
        self.assertIn("90-100 %", c["par_tranche_de_confiance"])

    def test_occasion_manquee_devient_une_lecon(self):
        debat(6, "ATTENDRE", 0.8)
        with mock.patch.object(souvenirs, "juger_debat"), mock.patch.object(souvenirs, "ajouter_souvenir") as ajout:
            self.noter([(100.5, 99.5, 100)] * 2 + [(109, 100, 108.5)] + [(108, 107, 108)] * 75)
        type_, ref, texte = ajout.call_args[0][:3]
        self.assertEqual((type_, ref), ("lecon", "occasion-manquee-6"))
        self.assertIn("Occasion manquée", texte)


if __name__ == "__main__":
    unittest.main()


def note(did, decision, confiance, r, modele="m/a", connu="2026-12-01T00:00:00Z"):
    memoire.executer("insert into verdicts_notes values(?,?,?,?,?,?,?,?,?,?,?)",
                     (did, "ZZZUSDT", connu, decision, confiance, modele, 100.0, r, "duree", int(resultat.est_juste(decision, r)), connu))


class OutilsQuiSAllument(unittest.TestCase):
    """Recherche du 19/12/2026 : outils prêts, éteints tant qu'il n'y a pas assez de Verdicts notés."""
    def setUp(self):
        resultat._table()
        memoire.executer("delete from verdicts_notes")
        resultat._juges.update(t=0.0, mauvais=set())

    def test_chance_calibree_attend_30_verdicts_par_modele(self):
        for i in range(29):
            note(i, "ATTENDRE", 0.7, -1.0)
        self.assertIsNone(resultat.chance_calibree("m/a", 0.7))
        note(29, "ATTENDRE", 0.7, -1.0)
        c = resultat.chance_calibree("m/a", 0.3)  # le modèle annonce 30 % de chance ; en réalité 0 gain sur 30
        self.assertIsNotNone(c)
        self.assertLess(c, 0.3)
        self.assertEqual(resultat.chance_calibree("m/inconnu", 0.7), None)

    def test_juge_peu_juste_passe_apres_les_autres(self):
        from systeme import llm, sante_ia
        for i in range(30):
            note(i, "ACHAT", 0.9, -1.0, "m/vantard")      # annonce 90 % de gain, perd toujours
            note(100 + i, "ATTENDRE", 0.9, -1.0, "m/sage")  # annonce 10 % de gain, juste
        self.assertEqual(resultat.juges_peu_justes(), {"m/vantard"})
        photo = {"modeles": {}, "roles": {}, "fournisseurs": {}}
        with mock.patch.object(sante_ia, "malades", lambda *a: set()):
            self.assertEqual(llm.classer(["m/vantard", "m/sage"], "juge", photo), ["m/sage", "m/vantard"])
            self.assertEqual(llm.classer(["m/vantard", "m/sage"], "haussier", photo), ["m/vantard", "m/sage"])

    def test_meta_etiquetage_eteint_avant_300(self):
        from systeme import apprentissage
        for i in range(50):
            note(i, "ATTENDRE", 0.7, -1.0)
        e = apprentissage.etat()
        self.assertEqual((e["allume"], e["trades"], e["trades_requis"]), (False, 50, 300))
        self.assertEqual(apprentissage.filtre({}, p_juge=0.7), (True, ""))


class Jalons(unittest.TestCase):
    def setUp(self):
        resultat._table()
        memoire.executer("delete from verdicts_notes")

    def test_rappel_une_seule_fois_a_30(self):
        import tempfile, pathlib
        f = pathlib.Path(tempfile.mkdtemp()) / "jalons.json"
        for i in range(29):
            note(i, "ATTENDRE", 0.7, -1.0, "m/x")
        self.assertEqual(resultat.verifier_jalons(f), [])
        note(29, "ATTENDRE", 0.7, -1.0, "m/x")
        self.assertEqual(resultat.verifier_jalons(f), ["calibration:m/x"])
        self.assertEqual(resultat.verifier_jalons(f), [])
