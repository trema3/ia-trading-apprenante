"""Garde-fous de la fabrique de signaux : aucun verdict d'IA ne doit produire un signal hors règles."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import random
import unittest
from decimal import Decimal

from systeme import signaux

CFG = {"confiance_min": 0.6, "ratio_gain_risque_min": 1.5, "capital_fictif_usdt": 10000,
       "risque_par_signal_pct": 1.0, "position_max_pct_capital": 25}
REGLES = {"pas_prix": Decimal("0.01"), "pas_quantite": Decimal("0.00001"),
          "quantite_min": Decimal("0.00001"), "montant_min": Decimal("5")}
MARCHE = {"prix": 73000.0, "atr14_1h": 400.0}


def achat(**k):
    return {"decision": "ACHAT", "confiance": 0.8, "entree": 73000, "stop": 72400, "objectif": 74500, **k}


def calc(v, marche=MARCHE, regles=REGLES, pos=None, cfg=CFG):
    return signaux.calculer(v, marche, regles, pos, cfg)


class Invariants(unittest.TestCase):
    def verifier(self, p, marche, regles, cfg):
        prix, atr = Decimal(str(marche["prix"])), Decimal(str(marche["atr14_1h"]))
        pp = regles["pas_prix"]
        self.assertLess(p["stop"], p["entree"])
        self.assertGreaterEqual(p["stop"], p["entree"] - 3 * atr)
        self.assertLessEqual(p["stop"], p["entree"] - Decimal("0.5") * atr)
        self.assertGreaterEqual(p["entree"], prix * Decimal("0.994") - pp)
        self.assertLessEqual(p["entree"], prix * Decimal("1.002"))
        self.assertGreaterEqual(p["ratio"], Decimal(str(cfg["ratio_gain_risque_min"])))
        self.assertLessEqual(p["objectif"], p["entree"] + 8 * atr)
        cap = Decimal(str(cfg["capital_fictif_usdt"]))
        self.assertLessEqual(p["quantite"] * (p["entree"] - p["stop"]), cap * Decimal(str(cfg["risque_par_signal_pct"])) / 100)
        self.assertLessEqual(p["quantite"] * p["entree"], cap * Decimal(str(cfg["position_max_pct_capital"])) / 100)
        self.assertEqual(p["quantite"] % regles["pas_quantite"], 0)
        self.assertGreaterEqual(p["confiance"], cfg["confiance_min"])

    def test_achat_normal(self):
        p, _ = calc(achat())
        self.assertEqual(p["decision"], "ACHAT")
        self.assertEqual(p["corrections"], ["taille plafonnée à 25 % du capital"])
        self.verifier(p, MARCHE, REGLES, CFG)

    def test_aleatoire(self):
        r = random.Random(20261111)
        bizarres = [None, "", "null", "élevée", "73 000", "0,85", "85 %", [], {}, float("nan"), float("inf"), -1, 0, True]
        n = 0
        for _ in range(20000):
            prix = r.choice([0.0004, 1.2, 250, 73000, 1e6]) * r.uniform(0.5, 2)
            marche = {"prix": prix, "atr14_1h": prix * r.uniform(0.0001, 0.2)}
            regles = {"pas_prix": Decimal(r.choice(["0.00000001", "0.0001", "0.01", "1", "50"])),
                      "pas_quantite": Decimal(r.choice(["0.00001", "0.001", "1"])),
                      "quantite_min": Decimal("0.00001"), "montant_min": Decimal("5")}
            cfg = {**CFG, "ratio_gain_risque_min": r.choice([1.0, 1.5, 3.0]), "risque_par_signal_pct": r.choice([0.05, 1, 2]),
                   "position_max_pct_capital": r.choice([1, 25, 50])}

            def val():
                return r.choice(bizarres) if r.random() < 0.25 else prix * r.uniform(0.8, 1.3)

            v = {"decision": r.choice(["ACHAT", "achat", "Acheter", "BUY"]),
                 "confiance": r.choice(bizarres) if r.random() < 0.2 else r.uniform(0, 1.2),
                 "entree": val(), "stop": val(), "objectif": val(), "horizon_heures": r.choice(bizarres + [24])}
            p, raison = signaux.calculer(v, marche, regles, None, cfg)
            self.assertIsInstance(raison, str)
            if p:
                n += 1
                self.verifier(p, marche, regles, cfg)
        self.assertGreater(n, 500)  # le test attaque bien de vrais signaux


class Refus(unittest.TestCase):
    def refuse(self, v, **k):
        p, raison = calc(v, **k)
        self.assertIsNone(p, raison)

    def test_confiance(self):
        self.refuse(achat(confiance=0.59))
        for c in (None, "élevée", "", [], float("nan")):
            self.refuse(achat(confiance=c))
        self.assertIsNotNone(calc(achat(confiance="85 %"))[0])

    def test_position_deja_ouverte(self):
        for st in ("EN_ATTENTE", "EN_COURS"):
            self.refuse(achat(), pos={"signal": "s", "statut": st, "quantite": "0.1"})

    def test_marche_illisible(self):
        for m in ({"prix": 73000, "atr14_1h": None}, {"prix": 73000, "atr14_1h": 0}, {"prix": None, "atr14_1h": 400},
                  {"prix": 73000, "atr14_1h": -5}, {}, None):
            self.refuse(achat(), marche=m)

    def test_entrees_absurdes(self):
        for v in (None, [], "ACHAT", {}, {"decision": "ATTENDRE"}, {"decision": None, "confiance": 1}):
            self.refuse(v)

    def test_taille_minimum(self):
        self.refuse(achat(), cfg={**CFG, "capital_fictif_usdt": 100, "position_max_pct_capital": 1})


class Corrections(unittest.TestCase):
    def test_stop_trop_loin_ou_trop_pres(self):
        for stop in (60000, 72990, 74000, None, "abc"):
            p, _ = calc(achat(stop=stop))
            self.assertEqual(p["stop"], Decimal("72400.00"))
            self.assertTrue(any("stop" in c for c in p["corrections"]))

    def test_objectif_trop_bas(self):
        p, _ = calc(achat(objectif=73100))
        self.assertEqual(p["objectif"], Decimal("74200.00"))  # 2 fois le risque de 600

    def test_objectif_plafonne(self):
        p, _ = calc(achat(objectif=99000))
        self.assertEqual(p["objectif"], Decimal("76200.00"))

    def test_entree_trop_loin(self):
        p, _ = calc(achat(entree=70000))
        self.assertEqual(p["entree"], Decimal("73000.00"))

    def test_texte_francais(self):
        p, _ = calc(achat(entree="73 000", stop="72 400,00", objectif="74 500"))
        self.assertEqual((p["entree"], p["stop"], p["objectif"]), (Decimal("73000"), Decimal("72400"), Decimal("74500")))

    def test_taille(self):
        p, _ = calc(achat())  # risque 100 USDT / 600 = 0,1666 BTC = 12 166 USDT : plafonné à 2 500 USDT
        self.assertEqual(p["quantite"], Decimal("0.03424"))


class Sortie(unittest.TestCase):
    def test_sortir(self):
        v = {"decision": "SORTIR", "confiance": 0.9}
        self.assertIsNone(calc(v)[0])
        self.assertEqual(calc(v, pos={"signal": "s1", "statut": "EN_COURS", "quantite": "0.1"})[0]["decision"], "SORTIE")
        self.assertEqual(calc(v, pos={"signal": "s1", "statut": "EN_ATTENTE", "quantite": "0.1"})[0]["decision"], "ANNULATION")




class Bug18Decembre(unittest.TestCase):
    """Trouvés par l'essai d'achat bout à bout du 18/12/2026."""

    def test_objectif_par_defaut_pas_refuse_pour_un_arrondi(self):
        # Avant : objectif par défaut = 2 R pile, arrondi vers le bas -> « gain/risque 2.00 < 2.0 » : AUCUN achat possible.
        cfg = {**CFG, "ratio_gain_risque_min": 2.0}
        p, raison = calc({"decision": "ACHAT", "confiance": 0.8}, marche={"prix": 46831.35, "atr14_1h": 625.35}, cfg=cfg)
        self.assertIsNotNone(p, raison)
        self.assertGreaterEqual(p["ratio"], Decimal("2.0"))

    def test_page_placements_lit_les_nombres_en_texte(self):
        import json
        from systeme import memoire, placements
        s = {"entree": {"prix": "46831.35"}, "stop_loss": "45893.32", "take_profit": "48707.41",
             "taille": {"quantite": "0.02669"}, "confiance": 0.8}
        memoire.executer("insert into signaux(id, cree_le, symbole, decision, json, statut) values(?,?,?,?,?,?)",
                         ("sig-essai-texte", "2026-12-08T03:00:00Z", "BTCUSDT", "ACHAT", json.dumps(s), "EN_ATTENTE"))
        p = [x for x in placements._placements() if x["id"] == "sig-essai-texte"][0]
        self.assertEqual(p["montant"], round(0.02669 * 46831.35, 2))
        self.assertAlmostEqual(p["risque_usdt"], round(0.02669 * (46831.35 - 45893.32), 2))


if __name__ == "__main__":
    unittest.main()
