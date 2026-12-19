"""Trader Skills dans l'orchestrateur (scénario K) : choix des skills utiles, résultat structuré, jamais d'ordre, jamais dans un rejeu."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from systeme import skills as S

# Faux dossier de skills : les tests ne dépendent pas des skills installés sur ce PC (rangés dans skills-archive le 20/11).
FAUX_SKILLS = tempfile.mkdtemp(prefix="faux-skills-")
for _nom, _script in (("trader-alerts", "alerts.py"), ("trader-news", "news.py"), ("trader-analyst", "facts.py")):
    os.makedirs(os.path.join(FAUX_SKILLS, _nom), exist_ok=True)
    open(os.path.join(FAUX_SKILLS, _nom, _script), "w").close()


def setUpModule():
    global _ancien_dossier
    _ancien_dossier, S.DOSSIER_SKILLS = S.DOSSIER_SKILLS, S.Path(FAUX_SKILLS)


def tearDownModule():
    S.DOSSIER_SKILLS = _ancien_dossier

COURS = {"quotes": {"BTC-USD": {"symbol": "BTC-USD", "price": 71830.38, "prev_close": 73925.19, "high": 74072.29, "low": 71261.95,
                                "currency": "USD", "time": "2026-11-12T17:56:35Z"}}, "errors": []}
NOUVELLES = {"items": [{"title": "Bitcoin recule avec les marchés", "time": "2026-11-12T17:36:38+00:00"},
                       {"title": "Ancienne nouvelle", "time": "2026-11-11T08:00:00+00:00"}]}


def faux(appels):
    def executer(cmd):
        appels.append(cmd)
        script = os.path.basename(cmd[0])
        if script == "alerts.py":
            return 0, json.dumps(COURS), ""
        if script == "news.py":
            assert "--dry-run" in cmd and "--no-sec" in cmd  # rien d'écrit, pas d'appel SEC sans contact
            return 0, json.dumps(NOUVELLES), ""
        return 1, "", "inconnu"
    return executer


class Choix(unittest.TestCase):
    def setUp(self):
        S._CACHE.clear()

    def test_symboles_et_marches(self):
        self.assertEqual(S.symbole_skill("BTCUSDT"), "BTC-USD")
        self.assertEqual(S.symbole_skill("AAPL"), "AAPL")
        self.assertEqual((S.marche_de("BTCUSDT"), S.marche_de("0700.HK")), ("crypto", "actions"))

    def test_seulement_les_skills_utiles(self):
        self.assertEqual(set(S.choisir({"actualites", "prix"}, "crypto")), {"trader-news", "trader-alerts"})
        self.assertNotIn("trader-analyst", S.choisir({"entreprise"}, "crypto"))  # pas de comptes SEC pour le bitcoin
        self.assertIn("trader-analyst", S.choisir({"entreprise"}, "actions"))
        for besoins in ({"ordre"}, {"actualites", "prix", "entreprise", "ordre", "risque"}):
            self.assertNotIn("trader-broker", S.choisir(besoins, "actions"))

    def test_broker_interdit_meme_si_demande(self):
        r = S.lancer("trader-broker", "AAPL", executer=lambda c: self.fail("jamais lancé"))
        self.assertTrue(r["erreurs"] and "interdit" in r["erreurs"][0])
        self.assertIsNone(r["donnees"])

    def test_sec_sans_contact_refuse_sans_inventer(self):
        with mock.patch.dict(S.CONFIG, {"skills": {"sec_user_agent": ""}}):
            r = S.lancer("trader-analyst", "AAPL", executer=lambda c: self.fail("jamais lancé sans contact"))
        self.assertIn("non configurés", r["erreurs"][0])

    # Cas relevés par l'IA locale (T11), vérifiés dans skills.py par Claude le 15/12 : aucun ne plante, tout va dans « erreurs ».
    def test_skill_inconnu_jamais_lance(self):
        r = S.lancer("trader-inconnu", "BTCUSDT", executer=lambda c: self.fail("jamais lancé"))
        self.assertIn("pas utilisé automatiquement", r["erreurs"][0])
        self.assertIsNone(r["donnees"])

    def test_sortie_illisible(self):
        for sortie in ("pas du JSON", "[1, 2]"):
            r = S.lancer("trader-alerts", "BTCUSDT", executer=lambda c, s=sortie: (2, s, ""))
            self.assertTrue(r["erreurs"][0].startswith("sortie illisible (code 2)"), r["erreurs"])
            self.assertIsNone(r["donnees"])

    def test_delai_depasse(self):
        def lent(cmd):
            raise S.subprocess.TimeoutExpired(cmd, 90)
        r = S.lancer("trader-alerts", "BTCUSDT", executer=lent)
        self.assertEqual(r["erreurs"], ["trop long (plus de 90 s)"])
        self.assertIsNone(r["donnees"])

    def test_lancement_impossible(self):
        def casse(cmd):
            raise PermissionError("accès refusé")
        r = S.lancer("trader-alerts", "BTCUSDT", executer=casse)
        self.assertTrue(r["erreurs"][0].startswith("lancement impossible"), r["erreurs"])
        self.assertIsNone(r["donnees"])


class CycleK(unittest.TestCase):
    def setUp(self):
        S._CACHE.clear()

    def test_K_cycle_complet_vers_le_debat(self):
        appels = []
        res = S.consulter("BTCUSDT", {"actualites", "prix"}, tache="debat-42", executer=faux(appels))
        self.assertEqual({r["skill"] for r in res}, {"trader-news", "trader-alerts"})
        for r in res:  # résultat structuré
            self.assertEqual((r["tache"], r["nature"], r["erreurs"]), ("debat-42", "observe", []))
            self.assertTrue(r["consulte_le"] and r["source"] and r["fraicheur"])
        bloc = S.pour_le_debat(res)
        cours = next(c for c in bloc["consultations"] if c["skill"] == "trader-alerts")["cours"]
        self.assertEqual(cours["price"], 71830.38)
        titres = next(c for c in bloc["consultations"] if c["skill"] == "trader-news")["titres"]
        self.assertEqual(titres[0]["titre"], "Bitcoin recule avec les marchés")  # le plus récent d'abord
        self.assertIn("observées", bloc["note"])
        # deuxième cycle dans l'heure : rien n'est relancé (cache)
        S.consulter("BTCUSDT", {"actualites", "prix"}, executer=faux(appels))
        self.assertEqual(len(appels), 2)

    def test_skill_en_panne_dit_en_panne(self):
        res = S.consulter("BTCUSDT", {"prix"}, executer=lambda c: (1, "pas du json", "erreur réseau"))
        self.assertTrue(res[0]["erreurs"])
        bloc = S.pour_le_debat(res)
        self.assertIn("indisponible", bloc["consultations"][0])
        self.assertNotIn("cours", bloc["consultations"][0])  # rien d'inventé à la place

    def test_pas_de_reseau_dans_le_bac_a_sable(self):
        self.assertEqual(S.consulter("BTCUSDT", {"prix"}), [])

    def test_jamais_dans_un_rejeu(self):
        from systeme import debat
        photo = {"prix": 70000, "variation_pct": {"24h": 1, "7j": 2}, "rsi14": {"1h": 50}, "tendance_1h": "x", "atr14_1h_pct": 1}
        with mock.patch.object(S, "consulter", return_value=[]) as appel:
            debat._texte_contexte(photo, None, a_la_date=datetime(2026, 11, 10, 12, tzinfo=timezone.utc))
            appel.assert_not_called()
            debat._texte_contexte(photo, None)
            appel.assert_called_once()

    def test_les_11_sont_recenses(self):
        etat = S.installes()
        self.assertEqual(len(etat), 11)
        self.assertEqual(etat["trader-broker"]["role"], "interdit")


class Fraicheur(unittest.TestCase):
    """Idée du brouillon W01 de l'IA locale (13/11), réécrite : la date gardée est celle de la donnée la plus récente."""

    def test_date_la_plus_recente_et_valeurs_abimees_ignorees(self):
        cours = {"quotes": {"A": {"time": "2026-11-13T15:30"}, "B": {"time": "2026-11-14T15:30"}, "C": 1.2,
                            "D": {"time": 1700000000}, "E": {}}}
        self.assertEqual(S._fraicheur("trader-alerts", cours), "2026-11-14T15:30")
        titres = {"items": [{"time": "2026-11-12T08:00"}, "texte", {"time": None}, {"time": "2026-11-13T09:00"}]}
        self.assertEqual(S._fraicheur("trader-news", titres), "2026-11-13T09:00")
        for vide in ({}, {"quotes": {}}, {"quotes": None}, {"quotes": {"A": 1.2}}, {"quotes": {"A": {"time": 5}}}):
            self.assertIsNone(S._fraicheur("trader-alerts", vide), vide)
        self.assertIsNone(S._fraicheur("trader-news", {}))
        self.assertIsNone(S._fraicheur("skill-inconnu", cours))


if __name__ == "__main__":
    unittest.main()
