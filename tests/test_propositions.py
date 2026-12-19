"""Chaîne proposition → validation par l'IA locale → exécuteur fictif sans IA."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import shutil
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone

from systeme import propositions as P

CFG = {"capital_fictif_usdt": 10000, "risque_par_signal_pct": 1.0, "position_max_pct_capital": 25, "confiance_min": 0.6,
       "ratio_gain_risque_min": 1.5, "validite_entree_heures": 2, "horizon_max_heures": 48, "frais_pct": 0.1}
T0 = datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc)


def signal(conf=0.8, entree=70000.0, stop=69300.0, objectif=71750.0, sid="sig-20261112-100000-BTCUSDT"):
    q = round(min(100 / (entree - stop), 2500 / entree), 5)  # risque 1 % de 10 000, taille 25 % au plus (comme signaux.py)
    return {"id": sid, "cree_le": T0.isoformat(), "symbole": "BTCUSDT", "decision": "ACHAT", "confiance": conf,
            "ratio_gain_risque": round((objectif - entree) / (entree - stop), 2),
            "entree": {"type": "LIMIT", "prix": str(entree), "valide_heures": 2}, "stop_loss": str(stop), "take_profit": str(objectif),
            "taille": {"quantite": str(q), "valeur_usdt": str(round(q * entree, 2)), "risque_usdt": str(round(q * (entree - stop), 2))},
            "justification": {"raisons": ["tendance haussière confirmée"]}}


def proposition(**k):
    p, _ = P.proposer(signal(**k), [], CFG, T0)
    return p


class Seuils(unittest.TestCase):
    def test_toujours_plus_strict_que_les_garde_fous(self):
        s = P.seuils([], CFG)
        self.assertGreater(s["confiance"], CFG["confiance_min"])
        self.assertGreater(s["ratio"], CFG["ratio_gain_risque_min"])

    def test_au_dessus_de_la_moyenne(self):
        s = P.seuils([(0.9, 3.0)] * 6, CFG)
        self.assertEqual((s["confiance"], s["ratio"]), (0.9, 3.0))
        s = P.seuils([(0.62, 1.6)] * 6, CFG)  # moyenne faible : les garde-fous + marge restent le plancher
        self.assertEqual((s["confiance"], s["ratio"]), (0.7, 2.0))

    def test_proposer_refuse_sous_la_moyenne(self):
        self.assertIsNone(P.proposer(signal(conf=0.65), [], CFG, T0)[0])
        self.assertIsNone(P.proposer(signal(objectif=71200.0), [], CFG, T0)[0])  # ratio 1,71 < 2,0
        self.assertIsNone(P.proposer(signal(conf=0.8), [(0.85, 2.6)] * 6, CFG, T0)[0])
        self.assertIsNone(P.proposer({"decision": "SORTIE"}, [], CFG, T0)[0])
        p = proposition()
        self.assertEqual((p["mode"], p["sens"], p["id"]), ("fictif", "ACHAT", "P-sig-20261112-100000-BTCUSDT"))

    def test_signal_trop_ancien_pas_de_proposition(self):
        p, raison = P.proposer(signal(), [], CFG, T0 + timedelta(hours=3))  # délai d'entrée de 2 h dépassé
        self.assertIsNone(p)
        self.assertIn("trop ancien", raison)


class Verifier(unittest.TestCase):
    def test_proposition_conforme(self):
        self.assertEqual(P.verifier(proposition(), CFG, T0), [])

    def test_chaque_regle(self):
        cas = {"mode": "reel", "stop": 70500.0, "quantite": 0.5, "confiance": 0.3, "valide_jusqu_a": "2026-11-12T09:00:00+00:00",
               "entree": "abc", "ratio": 9.0, "sens": "VENTE", "id": "P-../x"}
        for champ, valeur in cas.items():
            p = proposition()
            p[champ] = valeur
            self.assertTrue(P.verifier(p, CFG, T0), champ)
        p = proposition()
        del p["stop"]
        self.assertTrue(P.verifier(p, CFG, T0))
        self.assertTrue(P.verifier(proposition(), CFG, T0 + timedelta(hours=3)))  # périmée
        self.assertTrue(P.verifier("x", CFG, T0))

    def test_quantite_negative_et_valeur_incoherente(self):
        p = proposition()
        p["quantite"] = -p["quantite"]
        self.assertIn("quantité nulle ou négative", P.verifier(p, CFG, T0))
        p = proposition()
        p["valeur"] = p["valeur"] * 2  # la valeur ne correspond plus à prix × quantité
        self.assertIn("valeur ou risque annoncés ne correspondent pas aux prix et à la quantité", P.verifier(p, CFG, T0))


class Valider(unittest.TestCase):
    def test_avis_de_l_ia(self):
        self.assertEqual(P.lire_avis('{"decision": "VALIDE", "raison": "ok"}'), ("VALIDE", "ok"))
        self.assertEqual(P.lire_avis('```json\n{"decision": "validé"}\n```')[0], "VALIDE")
        for texte in ('{"decision": "PEUT-ETRE"}', "oui je valide", "", '["VALIDE"]', '{"decision": "REFUSE"}'):
            self.assertEqual(P.lire_avis(texte)[0], "REFUSE", texte)

    def test_ia_ne_peut_pas_sauver_une_proposition_hors_regles(self):
        p = proposition()
        p["mode"] = "reel"
        self.assertEqual(P.valider(p, lambda *a: '{"decision": "VALIDE"}', CFG, T0)[0], "REFUSE")

    def test_ia_injoignable_laisse_en_attente(self):
        def panne(*a):
            raise urllib.error.URLError("refused")
        self.assertIsNone(P.valider(proposition(), panne, CFG, T0))


class Executeur(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(P.BASE, ignore_errors=True)

    def _deposer(self, p, dossier="a-valider"):
        P._ecrire(P.DOSSIERS[dossier] / f"{p['id']}.json", p)

    def test_chaine_complete_et_une_seule_fois(self):
        self._deposer(proposition())
        r = P.traiter(lambda *a: '{"decision": "VALIDE", "raison": "conforme"}', CFG, T0)
        self.assertEqual((r["valide"], r["passe"]), (1, ["P-sig-20261112-100000-BTCUSDT"]))
        lignes = P.CARNET.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lignes), 1)
        self.assertEqual(json.loads(lignes[0])["mode"], "fictif")
        # la même proposition revient (copie) : jamais passée deux fois
        p = proposition()
        p["validation"] = {"decision": "VALIDE"}
        self._deposer(p, "validees")
        self.assertEqual(P.executer(CFG, T0), [])
        self.assertEqual(len(P.CARNET.read_text(encoding="utf-8").splitlines()), 1)
        self.assertTrue((P.DOSSIERS["refusees"] / f"{p['id']}.json").exists())

    def test_refus_par_l_ia(self):
        self._deposer(proposition())
        r = P.traiter(lambda *a: '{"decision": "REFUSE", "raison": "raisons trop faibles"}', CFG, T0)
        self.assertEqual((r["refuse"], r["passe"]), (1, []))
        self.assertFalse(P.CARNET.exists())

    def test_sans_tampon_ou_modifiee_apres_validation(self):
        p = proposition(sid="sig-a")
        self._deposer(p, "validees")  # pas de tampon
        q = proposition(sid="sig-b")
        q["validation"] = {"decision": "VALIDE"}
        q["quantite"] = q["quantite"] * 10  # quelqu'un a grossi l'ordre après la validation
        self._deposer(q, "validees")
        self.assertEqual(P.executer(CFG, T0), [])
        self.assertFalse(P.CARNET.exists())

    def test_fichier_a_moitie_ecrit(self):
        P.DOSSIERS["validees"].mkdir(parents=True, exist_ok=True)
        (P.DOSSIERS["validees"] / "P-casse.json").write_text('{"id": "P-cas', encoding="utf-8")
        self.assertEqual(P.executer(CFG, T0), [])
        self.assertTrue((P.DOSSIERS["validees"] / "P-casse.json").exists())  # laissé tel quel, rien d'inventé

    def test_ia_injoignable_rien_ne_bouge(self):
        self._deposer(proposition())
        def panne(*a):
            raise TimeoutError()
        r = P.traiter(panne, CFG, T0)
        self.assertEqual((r["valide"], r["refuse"], r["passe"]), (0, 0, []))
        self.assertTrue(any(P.DOSSIERS["a-valider"].glob("P-*.json")))

    def test_coupure_apres_le_carnet(self):
        # l'ordre a été écrit au carnet, puis le PC s'est coupé avant le rangement de la fiche
        self._deposer(proposition())
        P.traiter(lambda *a: '{"decision": "VALIDE", "raison": "conforme"}', CFG, T0)
        fiche = P.DOSSIERS["executees"] / "P-sig-20261112-100000-BTCUSDT.json"
        P._ecrire(P.DOSSIERS["validees"] / fiche.name, json.loads(fiche.read_text(encoding="utf-8")))
        fiche.unlink()
        self.assertEqual(P.executer(CFG, T0), [])
        self.assertEqual(len(P.CARNET.read_text(encoding="utf-8").splitlines()), 1)  # toujours une seule fois
        self.assertTrue(fiche.exists())
        self.assertFalse((P.DOSSIERS["refusees"] / fiche.name).exists())

    def test_liste_pour_la_ville(self):
        vide = P.liste(cfg=CFG)
        self.assertEqual((vide["total"], vide["carnet"], vide["mode"]), (0, 0, "fictif"))
        self._deposer(proposition(sid="sig-20261112-090000-BTCUSDT"))
        P.traiter(lambda *a: '{"decision": "VALIDE", "raison": "conforme"}', CFG, T0)  # → passée
        self._deposer(proposition(sid="sig-20261112-100000-BTCUSDT"))  # → reste à valider
        P.DOSSIERS["refusees"].mkdir(parents=True, exist_ok=True)
        (P.DOSSIERS["refusees"] / "P-casse.json").write_text("{pas du json", encoding="utf-8")  # ignoré, sans erreur
        d = P.liste(cfg=CFG)
        self.assertEqual(d["compte"], {"a_valider": 1, "validee": 0, "refusee": 0, "passee": 1})
        self.assertEqual((d["total"], d["carnet"]), (2, 1))
        self.assertEqual({p["etat"] for p in d["propositions"]}, {"a_valider", "passee"})
        passee = next(p for p in d["propositions"] if p["etat"] == "passee")
        self.assertEqual((passee["validation"]["decision"], passee["execution"]["passe"]), ("VALIDE", True))
        self.assertEqual(d["garde_fous"]["risque_max_usdt"], 100.0)
        self.assertEqual(len(P.liste(limite=1, cfg=CFG)["propositions"]), 1)


if __name__ == "__main__":
    unittest.main()
