"""Débat (réponses bancales des IA) et rejeu du passé (aucune donnée du futur, rien d'écrit dans les signaux)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest import mock

from systeme import config, debat, llm, memoire, rejeu, souvenirs
from systeme import registre_rejeux, registre_debats  # 19/12/2026 (revue n°4)

MARCHE = {"prix": 73000.0, "atr14_1h": 400.0, "atr14_1h_pct": 0.55, "variation_pct": {"24h": -1.0, "7j": -3.0},
          "rsi14": {"1h": 41.0}, "tendance_1h": {"ema20": 73100}}
OUVERTURE = {"these": "Le prix tient son support", "arguments": [{"point": "a", "preuve": "b"}], "niveaux": {"entree": "73 000"},
             "points_faibles": "volume faible", "confiance": "70 %"}
REPLIQUE = {"refutations": [{"argument_adverse": "x", "reponse": "y"}], "concessions": "le volume", "confiance_mise_a_jour": 0.6}
ATTENDRE = {"decision": "Attendre", "confiance": "0,8", "raisons": "pas d'avantage net", "lecon_a_retenir": "patience"}
ACHAT = {"decision": "acheter", "confiance": 0.8, "entree": 73000, "stop": "72 400", "objectif": 74500, "raisons": ["rebond"]}


class Validateurs(unittest.TestCase):
    def test_ouverture(self):
        d = debat.valider_ouverture(dict(OUVERTURE))
        self.assertEqual((d["confiance"], d["niveaux"]["entree"], d["niveaux"]["stop"], d["points_faibles"]), (0.7, 73000.0, None, ["volume faible"]))
        with self.assertRaises(llm.ReponseIncomplete) as c:
            debat.valider_ouverture({"these": "x"})
        self.assertEqual(c.exception.resultat["these"], "x")
        self.assertEqual(debat.valider_ouverture({"these": "x", "confidence": 0.5})["confiance"], 0.5)
        for mauvais in ([], "texte", {"these": ""}, {"confiance": 0.9}, None):
            with self.assertRaises(ValueError):
                debat.valider_ouverture(mauvais)
            self.assertNotIsInstance(self._erreur(debat.valider_ouverture, mauvais), llm.ReponseIncomplete)

    def test_confiance_vide_tracee(self):  # passe Opus 13/11 : jamais de valeur inventée
        with self.assertRaises(llm.ReponseIncomplete) as c:
            debat.valider_ouverture({"these": "x", "confiance": ""})
        self.assertIsNone(c.exception.resultat["confiance"])
        self.assertTrue(c.exception.resultat["confiance_absente"])
        with self.assertRaises(llm.ReponseIncomplete) as c:
            debat.valider_replique({"concessions": ["a"], "confiance_mise_a_jour": None})
        self.assertTrue(c.exception.resultat["confiance_absente"])
        self.assertNotIn("confiance_absente", debat.valider_ouverture(dict(OUVERTURE)))

    def test_consignes_du_juge(self):
        self.assertIn("au moins 3 analyses", debat.ROLE_JUGE)
        self.assertIn("ne calcule aucun ratio", debat.ROLE_JUGE)
        self.assertIn("Réponds UNIQUEMENT", debat.ROLE_JUGE)  # le juge d'appel découpe la consigne à cet endroit

    def _erreur(self, f, x):
        try:
            f(x)
        except ValueError as e:
            return e

    def test_replique(self):
        self.assertEqual(debat.valider_replique(dict(REPLIQUE))["concessions"], ["le volume"])
        with self.assertRaises(llm.ReponseIncomplete):
            debat.valider_replique({"concessions": ["oui"]})
        with self.assertRaises(ValueError):
            debat.valider_replique({"confiance_mise_a_jour": 0.5})

    def test_verdict_strict(self):
        v = debat.valider_verdict(dict(ATTENDRE))
        self.assertEqual((v["decision"], v["confiance"], v["raisons"], v["entree"], v["ce_qui_invaliderait"]),
                         ("ATTENDRE", 0.8, ["pas d'avantage net"], None, ""))
        v = debat.valider_verdict(dict(ACHAT))
        self.assertEqual((v["decision"], v["stop"]), ("ACHAT", 72400.0))
        refuses = ({"decision": "peut-être", "confiance": 0.9}, {"decision": "ACHAT"}, {"decision": "ACHAT", "confiance": "forte"},
                   {"decision": "ACHAT", "confiance": 0.9, "entree": 73000, "stop": None, "objectif": 75000},
                   {"decision": "ACHAT", "confiance": 0.9, "entree": "bientôt", "stop": 1, "objectif": 2}, [], "ACHAT", {})
        for mauvais in refuses:
            e = self._erreur(debat.valider_verdict, mauvais)
            self.assertIsInstance(e, ValueError, repr(mauvais))
            self.assertNotIsInstance(e, llm.ReponseIncomplete)  # jamais accepté « faute de mieux »


def faux_discuter(verdict):
    def f(role, messages, **k):
        if role == "juge":
            return k["valider"](dict(verdict), 0), "j/juge"
        est_replique = "Dossier adverse" in messages[1]["content"]
        return k["valider"](dict(REPLIQUE if est_replique else OUVERTURE), 0), f"m/{role}"
    return f


class Debat(unittest.TestCase):
    def setUp(self):
        for table in ("debats", "souvenirs", "signaux", "rejeux"):
            memoire.executer(f"delete from {table}")
        for cible, valeur in ((debat.memoire_classee, "rechercher"), (souvenirs, "vecteurs")):
            p = mock.patch.object(cible, valeur, side_effect=lambda *a, **k: [])
            p.start()
            self.addCleanup(p.stop)

    def test_debat_normal_enregistre(self):
        with mock.patch.object(debat, "discuter", faux_discuter(ATTENDRE)):
            did, verdict, contexte = debat.debattre(MARCHE, None, "economie")
        ligne = registre_debats.complet(did)
        self.assertEqual((verdict["decision"], ligne["mode"], ligne["modeles"]), ("ATTENDRE", "economie", ["m/haussier", "m/baissier", "j/juge"]))
        self.assertIsNotNone(ligne["duree_s"])
        self.assertEqual(memoire.lignes("select count(*) n from souvenirs")[0]["n"], 1)

    def test_achat_passe_en_appel(self):
        roles = []

        def f(role, messages, **k):
            roles.append((role, k.get("niveau")))
            return faux_discuter(ACHAT)(role, messages, **k)

        with mock.patch.object(debat, "discuter", f):
            _, verdict, _ = debat.debattre(MARCHE, None, "economie")
        self.assertEqual(roles[-1], ("juge", "fort"))  # un achat est toujours revu par un juge du niveau fort
        self.assertEqual(verdict["_premier_juge"]["decision"], "ACHAT")

    def test_rejeu_n_ecrit_rien(self):
        recherches = []
        date = datetime(2026, 11, 5, 10, tzinfo=timezone.utc)
        memoire.executer("insert into analyses(cree_le, source_type, titre, biais, json) values('2026-11-06T00:00:00Z', 'lien', 'FUTUR', 'haussier', '{}')")
        with mock.patch.object(debat, "discuter", faux_discuter(ATTENDRE)), \
                mock.patch.object(debat.memoire_classee, "rechercher", side_effect=lambda *a, **k: recherches.append(k) or []):
            did, verdict, contexte = debat.debattre(MARCHE, None, "economie", a_la_date=date)
        memoire.executer("delete from analyses")
        self.assertIsNone(did)
        self.assertEqual(memoire.lignes("select count(*) n from debats")[0]["n"], 0)
        self.assertEqual(memoire.lignes("select count(*) n from souvenirs")[0]["n"], 0)
        self.assertEqual(recherches[0]["avant"], "2026-11-05T10:00:00Z")
        self.assertEqual(contexte["analyses_video_recentes"], [])  # l'analyse du lendemain est invisible


class BoucleApprentissage(unittest.TestCase):
    """Bout en bout, sans réseau : un signal fictif perdant devient une leçon, et le débat suivant la reçoit."""
    def setUp(self):
        from systeme import evaluateur
        self.evaluateur = evaluateur
        index_absent = souvenirs._dimension() is None
        self.dim = souvenirs._dimension() or 4
        for table in ("debats", "souvenirs", "signaux"):
            memoire.executer(f"delete from {table}")
        if not index_absent:
            memoire.executer("delete from vec_souvenirs")
        # même vecteur pour tous les textes : on teste le circuit (ranger, retrouver, transmettre), pas la ressemblance
        p = mock.patch.object(souvenirs, "vecteurs", side_effect=lambda textes: [[1.0] + [0.0] * (self.dim - 1) for _ in textes])
        p.start(); self.addCleanup(p.stop)
        p = mock.patch.dict(debat.CONFIG, {"skills": {"actif": False}})
        p.start(); self.addCleanup(p.stop)
        self.addCleanup(self._nettoyer, index_absent)

    def _nettoyer(self, index_absent):
        for table in ("debats", "souvenirs", "signaux"):
            memoire.executer(f"delete from {table}")
        if index_absent:  # ne pas laisser un index de 4 nombres aux autres tests
            memoire.executer("drop table if exists vec_souvenirs")
            memoire.executer("delete from meta where cle='dimension'")
        else:
            memoire.executer("delete from vec_souvenirs")

    def test_la_lecon_d_un_signal_perdant_revient_dans_le_debat_suivant(self):
        from datetime import timedelta
        cree = config.maintenant() - timedelta(hours=3)
        signal = {"id": "S-test-lecon", "cree_le": config.iso(cree), "symbole": "BTCUSDT", "decision": "ACHAT", "confiance": 0.8,
                  "atr14_1h": 400.0, "entree": {"type": "LIMIT", "prix": "73000"}, "stop_loss": "72400", "take_profit": "74500",
                  "justification": {"raisons": ["rebond sur le support"]}}
        memoire.executer("insert into signaux(id, cree_le, symbole, decision, json, statut) values(?,?,?,?,?,?)",
                         (signal["id"], signal["cree_le"], "BTCUSDT", "ACHAT", memoire.dump(signal), "EN_ATTENTE"))
        ts = cree.timestamp()
        chute = [{"t": (ts + 60 * i) * 1000, "o": o, "h": h, "l": l, "c": c}
                 for i, (o, h, l, c) in enumerate([(73050, 73060, 72990, 73000), (73000, 73010, 72300, 72350)])]
        with mock.patch.object(self.evaluateur, "bougies_depuis", lambda *a, **k: chute):
            self.evaluateur.evaluer_signaux()
        ligne = memoire.lignes("select statut, resultat_r from signaux where id='S-test-lecon'")[0]
        self.assertEqual(ligne["statut"], "PERDANT")
        self.assertLess(ligne["resultat_r"], -1)  # la perte fictive compte les frais
        lecons = memoire.lignes("select texte, vectorise from souvenirs where type='lecon'")
        self.assertEqual(len(lecons), 1)
        self.assertEqual(lecons[0]["vectorise"], 1)
        self.assertIn("RÉSULTAT : PERDANT", lecons[0]["texte"])

        recus = []

        def f(role, messages, **k):
            recus.append((role, messages[1]["content"]))
            return faux_discuter(ATTENDRE)(role, messages, **k)

        with mock.patch.object(debat, "discuter", f):
            did, _, contexte = debat.debattre(MARCHE, None, "economie")
        trouves = [x for x in contexte["souvenirs_ressemblants"] if x["type"] == "lecon"]
        self.assertEqual(len(trouves), 1)
        self.assertIn("rebond sur le support", trouves[0]["texte"])
        self.assertEqual({r for r, _ in recus}, {"haussier", "baissier", "juge"})
        for role, texte in recus:  # les deux avocats ET le juge lisent la leçon
            self.assertIn("RÉSULTAT : PERDANT", texte, role)
        self.assertIsNotNone(did)

        # rejeu d'une date antérieure à la leçon : elle reste invisible (on ne voit jamais le futur)
        with mock.patch.object(debat, "discuter", faux_discuter(ATTENDRE)):
            _, _, passe = debat.debattre(MARCHE, None, "economie", a_la_date=cree - timedelta(days=1))
        self.assertEqual(passe["souvenirs_ressemblants"], [])

    def test_sans_vecteur_la_lecon_est_gardee_pour_plus_tard(self):
        """Service de vecteurs en panne : la leçon n'est pas perdue, elle est vectorisée au passage suivant."""
        with mock.patch.object(souvenirs, "vecteurs", side_effect=llm.ErreurLLM("saturé")):
            souvenirs.ajouter_souvenir("lecon", "S-x", "Signal d'achat. RÉSULTAT : GAGNANT (+1.90 R).")
        self.assertEqual(memoire.lignes("select vectorise from souvenirs")[0]["vectorise"], 0)
        self.assertEqual(souvenirs.vectoriser_en_attente(), 1)
        self.assertEqual([x["type"] for x in souvenirs.rechercher("BTCUSDT prix 73000", k=5, types=["lecon"])], ["lecon"])

    def test_vecteurs_incomplets_la_lecon_reste_en_attente(self):
        """Le service renvoie moins de vecteurs que demandé : rien n'est enregistré, le souvenir attend."""
        with mock.patch.object(souvenirs, "vecteurs", side_effect=llm.ErreurLLM("saturé")):
            souvenirs.ajouter_souvenir("lecon", "S-y", "Signal de vente. RÉSULTAT : PERDANT (-1 R).")
        with mock.patch.object(souvenirs, "vecteurs", return_value=[]):
            self.assertEqual(souvenirs.vectoriser_en_attente(), 0)
        self.assertEqual(memoire.lignes("select vectorise from souvenirs")[0]["vectorise"], 0)

    def test_recherche_service_en_panne_rend_liste_vide(self):
        """Recherche pendant une panne du service de vecteurs : liste vide, pas d'erreur."""
        souvenirs.ajouter_souvenir("lecon", "S-z", "Signal d'achat. RÉSULTAT : GAGNANT (+2 R).")
        with mock.patch.object(souvenirs, "vecteurs", side_effect=llm.ErreurLLM("saturé")):
            self.assertEqual(souvenirs.rechercher("BTCUSDT prix 73000", k=5), [])


class Rejeu(unittest.TestCase):
    def test_dates(self):
        maintenant = datetime(2026, 11, 11, 14, 37, tzinfo=timezone.utc)
        dates = rejeu.dates_a_rejouer(3, 4, maintenant, 48)
        self.assertEqual(dates[-1], datetime(2026, 11, 9, 14, tzinfo=timezone.utc))   # 48 h avant, heure pleine
        self.assertEqual(dates[0], datetime(2026, 11, 6, 14, tzinfo=timezone.utc))
        self.assertTrue(all(d.minute == 0 and d.second == 0 for d in dates))
        self.assertEqual(len(rejeu.dates_a_rejouer(99, 99, maintenant, 48)), 24)       # bornes : 14 jours, 24 points
        self.assertEqual(rejeu.dates_a_rejouer(3, 1, maintenant, 48), [dates[-1]])

    def test_jugements(self):
        plan = object()
        j = rejeu.juger
        self.assertEqual(j("ACHAT", None, {"statut": None, "r": None}, 1.0), "achat_refuse_par_le_code")
        self.assertEqual(j("ACHAT", plan, {"statut": "GAGNANT", "r": 1.9}, -1), "achat_gagnant")
        self.assertEqual(j("ACHAT", plan, {"statut": "PERDANT", "r": -1.1}, 1), "achat_perdant")
        self.assertEqual(j("ACHAT", plan, {"statut": "CLOTURE", "r": 0.3}, 1), "achat_gagnant")
        self.assertEqual(j("ACHAT", plan, {"statut": "EXPIRE", "r": None}, 1), "achat_non_execute")
        self.assertEqual(j("ACHAT", plan, {"statut": "EN_COURS", "r": None}, 1), "indetermine")
        self.assertEqual(j("ATTENDRE", None, {"statut": None, "r": None}, -1.1), "attente_justifiee")
        self.assertEqual(j("ATTENDRE", None, {"statut": None, "r": None}, 1.9), "occasion_manquee")
        self.assertEqual(j("ATTENDRE", None, {"statut": None, "r": None}, None), "indetermine")

    def rejouer(self, verdict, minutes):
        date = datetime(2026, 11, 5, 10, tzinfo=timezone.utc)
        ts = date.timestamp()
        bougies = [{"t": (ts + 60 * i) * 1000, "o": o, "h": h, "l": l, "c": c} for i, (o, h, l, c) in enumerate(minutes)]
        bougies.append({"t": (ts + 86400) * 1000, "o": 74000, "h": 74000, "l": 74000, "c": 74460})
        regles = {"pas_prix": Decimal("0.01"), "pas_quantite": Decimal("0.00001"), "quantite_min": Decimal("0.00001"), "montant_min": Decimal("5")}
        vus = {}

        def faux_debat(photo, position, mode, a_la_date=None, enregistrer=True):
            vus.update(a_la_date=a_la_date, enregistrer=enregistrer)
            v = debat.valider_verdict(dict(verdict))
            v["_modeles"] = ["a", "b", "c"]
            return None, v, {}

        with mock.patch.object(rejeu.marche, "instantane", lambda s, a_la_date=None: dict(MARCHE)), \
                mock.patch.object(rejeu.marche, "bougies_depuis", lambda *a, **k: bougies), \
                mock.patch.object(rejeu.marche, "regles", lambda s: regles), \
                mock.patch.object(rejeu.debat, "debattre", faux_debat), \
                mock.patch.object(rejeu, "dates_a_rejouer", lambda j, p: [date]), \
                mock.patch.object(rejeu, "RAPPORTS", config.JOURNAUX):
            r = rejeu.rejouer(1, 1, "economie")
        self.assertEqual((vus["a_la_date"], vus["enregistrer"]), (date, False))
        return r

    def test_rejeu_achat_gagnant(self):
        for table in ("signaux", "rejeux"):
            memoire.executer(f"delete from {table}")
        monte = [(73000, 73050, 72950, 73000), (73000, 74600, 72990, 74500)]
        r = self.rejouer(ACHAT, monte)
        p = r["points"][0]
        self.assertEqual((p["jugement"], p["resultat"], p["variation_24h_pct"]), ("achat_gagnant", "GAGNANT", 2.0))
        self.assertGreater(p["resultat_r"], 2)
        # revue n°8 : référence = Sortie mesurée (stop 3 ATR = 1 200, objectif 8 ATR, 72 h) ; ici revendue à la dernière bougie
        self.assertEqual(p["reference_r"], round((74460 * 0.9985 - 73000 * 1.0015) / 1200, 2))  # frais 0,1 % + glissement 0,05 %
        # un rejeu n'écrit JAMAIS de signal : ni dans la table, ni dans le dossier
        self.assertEqual(memoire.lignes("select count(*) n from signaux")[0]["n"], 0)
        self.assertEqual(list(config.SIGNAUX.glob("**/*.json")) + list(config.SIGNAUX.glob("*.jsonl")), [])
        self.assertEqual(registre_rejeux.lots()[0]["jugements"], {"achat_gagnant": 1})
        self.assertTrue(os.path.exists(r["rapport"]))

    def test_rejeu_attente_justifiee_et_erreur(self):
        baisse = [(73000, 73050, 72950, 73000), (73000, 73010, 71700, 71750)]  # sous le stop à 3 ATR (71 800)
        p = self.rejouer(ATTENDRE, baisse)["points"][0]
        self.assertEqual((p["jugement"], p["resultat"], p["signal"]), ("attente_justifiee", None, None))
        self.assertLess(p["reference_r"], -1)
        with mock.patch.object(rejeu, "_rejouer_un", side_effect=RuntimeError("panne")), mock.patch.object(rejeu, "RAPPORTS", config.JOURNAUX):
            r = rejeu.rejouer(1, 2, "economie")
        self.assertEqual(r["resume"]["jugements"], {"erreur": 2})  # une date en erreur n'arrête pas les autres

    def test_rejeu_atr_nul_sans_reference(self):
        # ATR nul (donnée manquante) : pas d'achat de référence simulé, donc attente « indéterminée » et non « justifiée »
        baisse = [(73000, 73050, 72950, 73000), (73000, 73010, 72300, 72350)]
        with mock.patch.dict(MARCHE, {"atr14_1h": 0.0}):
            p = self.rejouer(ATTENDRE, baisse)["points"][0]
        self.assertEqual((p["reference_r"], p["jugement"]), (None, "indetermine"))


if __name__ == "__main__":
    unittest.main()
