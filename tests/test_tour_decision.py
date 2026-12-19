"""Tour de décision : la chaîne débat → signal → proposition → ordre, testée sans réseau avec des faux."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from systeme import tour_decision
from systeme.llm import ErreurLLM


def faux(decision="ACHAT", signal_juge=True, mesure=None, debat_plante=None, ordre_plante=False):
    appels = []

    def debattre(photo, position, mode):
        if debat_plante:
            raise debat_plante
        return 7, {"decision": decision}, {"analyses_video_recentes": [{"n": 1}, {"n": 2}]}

    def construire(verdict, photo, did, ids):
        appels.append(("construire", did, tuple(ids)))
        return {"id": "s1", "decision": decision} if signal_juge else None

    def preparer(signal):
        appels.append(("ordre", signal["id"]))
        if ordre_plante:
            raise RuntimeError("Binance indisponible")

    b = tour_decision.Branchements(
        photo=lambda s, f: {"symbole": s, "prix": 100}, position=lambda s: None, debattre=debattre,
        construire=construire, achat_mesure=lambda *a: mesure,
        proposer=lambda s: appels.append(("proposition", s["id"])), preparer_ordre=preparer)
    return b, appels


class Tour(unittest.TestCase):
    def test_achat_du_juge_va_jusqu_a_l_ordre(self):
        b, appels = faux()
        r = tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertEqual(r.signal["id"], "s1")
        self.assertEqual(appels, [("construire", 7, (1, 2)), ("proposition", "s1"), ("ordre", "s1")])
        self.assertIsNone(r.erreur)

    def test_attendre_sans_achat_mesure_ne_prepare_rien(self):
        b, appels = faux(decision="ATTENDRE", signal_juge=False)
        r = tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertIsNone(r.signal)
        self.assertNotIn("ordre", [a[0] for a in appels])

    def test_achat_mesure_prend_le_relais(self):
        b, appels = faux(decision="ATTENDRE", signal_juge=False, mesure={"id": "m1", "decision": "ACHAT"})
        r = tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertEqual(r.signal["id"], "m1")
        self.assertIn(("ordre", "m1"), appels)

    def test_option_b_le_verdict_final_devient_achat(self):
        b, appels = faux(decision="ATTENDRE", signal_juge=False, mesure={"id": "m1", "decision": "ACHAT"})
        b.imposer_achat = lambda did, v, s: dict(v, decision="ACHAT", decision_juge=v["decision"])
        r = tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertEqual((r.verdict["decision"], r.verdict["decision_juge"]), ("ACHAT", "ATTENDRE"))

    def test_option_b_sans_type_mesure_le_juge_decide(self):
        b, _ = faux(decision="ATTENDRE", signal_juge=False)
        b.imposer_achat = lambda *a: self.fail("ne doit pas imposer sans type mesuré")
        self.assertEqual(tour_decision.jouer("BTCUSDT", "routine", b=b).verdict["decision"], "ATTENDRE")

    def test_sortie_ne_passe_pas_d_ordre_d_achat(self):
        b, appels = faux(decision="SORTIE")
        tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertNotIn("ordre", [a[0] for a in appels])

    def test_panne_d_ordre_est_un_incident_pas_un_arret(self):
        b, _ = faux(ordre_plante=True)
        r = tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertEqual(r.signal["id"], "s1")
        self.assertTrue(any("ordre non préparé" in i for i in r.incidents))
        self.assertIsNone(r.erreur)

    def test_debat_impossible(self):
        b, appels = faux(debat_plante=ErreurLLM("tous les modèles en pause"))
        r = tour_decision.jouer("BTCUSDT", "routine", b=b)
        self.assertIn("débat impossible", r.erreur)
        self.assertEqual(appels, [])


if __name__ == "__main__":
    unittest.main()
