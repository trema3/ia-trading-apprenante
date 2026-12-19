"""Socle : lecture des nombres, réglages protégés, choix des modèles, mémoire, prix sans futur, sécurité."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import copy
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from systeme import config, llm, marche, memoire, registre_signaux, valeurs
from systeme import sources, registre_appels, registre_rejeux, registre_debats  # 19/12/2026 (revue n°4)

RACINE = Path(__file__).resolve().parent.parent


class Valeurs(unittest.TestCase):
    def test_nombre(self):
        cas = {"73 000": 73000, "73,000.5": 73000.5, "73.000,5": 73000.5, "0,85": 0.85, "73,000": 73000, "1 234,56 $": 1234.56,
               "72400 USDT": 72400, 12: 12.0, "-3,5": -3.5}
        for texte, attendu in cas.items():
            self.assertEqual(valeurs.nombre(texte), attendu, texte)
        for mauvais in (None, "", "abc", "élevée", [], {}, True, float("nan"), float("inf"), "null"):
            self.assertIsNone(valeurs.nombre(mauvais), repr(mauvais))

    def test_confiance(self):
        for texte, attendu in {0.7: 0.7, "0,7": 0.7, "70 %": 0.7, 70: 0.7, "85%": 0.85, 1: 1.0, 0: 0.0}.items():
            self.assertEqual(valeurs.confiance(texte), attendu, repr(texte))
        for mauvais in (None, "forte", -0.2, 250, "150 %", [], float("nan")):
            self.assertIsNone(valeurs.confiance(mauvais), repr(mauvais))

    def test_decision_et_listes(self):
        self.assertEqual([valeurs.decision(x) for x in ("Achat", "acheter", "BUY", "sortir", "Vendre", "attendre", None, 3, "??")],
                         ["ACHAT", "ACHAT", "ACHAT", "SORTIR", "SORTIR", "ATTENDRE", "ATTENDRE", "ATTENDRE", "ATTENDRE"])
        self.assertFalse(valeurs.decision_reconnue("peut-être"))
        self.assertTrue(valeurs.decision_reconnue("Attendre"))
        self.assertEqual(valeurs.liste_de_textes("une raison"), ["une raison"])
        self.assertEqual(valeurs.liste_de_textes([{"point": "a", "preuve": "b"}, None, " c "]), ["a — b", "None", "c"][:1] + ["None", "c"])
        self.assertEqual(valeurs.liste_de_textes(None), [])


class Config(unittest.TestCase):
    def setUp(self):
        self.base = json.loads((RACINE / "config.json").read_text(encoding="utf-8"))

    def test_bornes_cote_prudent(self):
        cfg = copy.deepcopy(self.base)
        cfg.update(risque_par_signal_pct=10, position_max_pct_capital=90, confiance_min=0.1, ratio_gain_risque_min=0.2)
        propre, alertes = config.verifier(cfg)
        self.assertEqual((propre["risque_par_signal_pct"], propre["position_max_pct_capital"]), (2.0, 50))
        self.assertEqual((propre["confiance_min"], propre["ratio_gain_risque_min"]), (0.5, 1.0))
        self.assertEqual(len(alertes), 4)

    def test_valeurs_illisibles(self):
        cfg = copy.deepcopy(self.base)
        cfg.update(risque_par_signal_pct="beaucoup", mode="turbo", symbole="btc/usdt", omniroute="http://exemple.test/v1")
        propre, _ = config.verifier(cfg)
        self.assertEqual((propre["risque_par_signal_pct"], propre["mode"], propre["symbole"]), (1.0, "auto", "BTCUSDT"))
        self.assertTrue(propre["omniroute"].startswith("http://127.0.0.1"))

    def test_config_reelle_sans_alerte(self):
        self.assertEqual(config.verifier(copy.deepcopy(self.base))[1], [])

    def test_ecrire_et_repli(self):
        dossier = Path(tempfile.mkdtemp())
        fichier = dossier / "config.json"
        fichier.write_text(json.dumps(self.base), encoding="utf-8")
        with mock.patch.object(config, "FICHIER_CONFIG", fichier), mock.patch.dict(config.CONFIG, copy.deepcopy(config.CONFIG)):
            config.ecrire_config(mode="qualite", capture_ecran={"active": True})
            ecrit = json.loads(fichier.read_text(encoding="utf-8"))
            self.assertEqual((ecrit["mode"], ecrit["capture_ecran"]["active"], ecrit["capture_ecran"]["minutes"]), ("qualite", True, 15))
            self.assertEqual(json.loads((dossier / "config.json.bak").read_text(encoding="utf-8"))["mode"], self.base["mode"])
            fichier.write_text("{ abîmé", encoding="utf-8")
            self.assertEqual(config.charger_config()["mode"], self.base["mode"])  # reprend la copie de secours


class Modeles(unittest.TestCase):
    NIVEAUX = {"rapide": ["a/1", "b/2", "c/3", "d/4", "e/5", "f/6"], "standard": ["g/7", "a/1"], "fort": ["h/8"],
               "vision": ["v/1"], "vision_eco": ["v/2"]}

    def setUp(self):
        llm.lever_pauses()
        llm._historique.clear()
        patch = mock.patch.dict(llm.CONFIG, {"niveaux": self.NIVEAUX, "modeles_lents": ["b/2"], "mode": "economie",
                                             "limites_par_minute": {"e": 1}})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(llm.lever_pauses)

    def test_ordre_par_role(self):
        self.assertEqual(llm.modeles_pour("haussier")[1][0], "a/1")
        self.assertEqual(llm.modeles_pour("baissier")[1][0], "d/4")          # milieu de la liste
        self.assertEqual(llm.modeles_pour("juge", niveau="rapide")[1][0], "e/5")  # aux deux tiers
        _, liste = llm.modeles_pour("haussier")
        self.assertEqual(liste[-1], "b/2")                                    # modèle lent en dernier
        self.assertEqual(liste, ["a/1", "c/3", "d/4", "e/5", "f/6", "g/7", "h/8", "b/2"])  # escalade vers le haut
        self.assertNotIn("a/1", llm.modeles_pour("juge", niveau="fort")[1])  # jamais vers le bas

    def test_ordre_avec_la_vraie_config(self):
        vraie = json.loads((RACINE / "config.json").read_text(encoding="utf-8"))
        with mock.patch.dict(llm.CONFIG, vraie):
            for mode in ("economie", "equilibre", "qualite"):
                h, b = llm.modeles_pour("haussier", mode)[1], llm.modeles_pour("baissier", mode)[1]
                self.assertNotEqual(h[0].split("/")[0], b[0].split("/")[0], mode)  # fournisseurs différents
                self.assertEqual(sorted(h), sorted(b))
                lents, secours = set(vraie["modeles_lents"]), set(vraie.get("modeles_secours", []))
                # 18/12/2026 : tout au bout, les lents puis les secours (modèles faibles ou « auto »)
                queue = [m for m in h if m in lents or m in secours]
                self.assertEqual(h[len(h) - len(queue):], queue)
                self.assertTrue(all(m in secours for m in h[len(h) - len([m for m in h if m in secours]):]))

    def reponse(self, contenu):
        return {"choices": [{"message": {"content": contenu}}], "usage": {"total_tokens": 10}}

    def test_disjoncteur_et_repli(self):
        appels = []

        def post(chemin, corps, timeout=300):
            appels.append(corps["model"])
            if corps["model"] == "a/1":
                raise llm.ErreurLLM("HTTP 401 : Invalid API key")
            return self.reponse('{"ok": 1}')

        with mock.patch.object(llm, "_post", post):
            self.assertEqual(llm.discuter("haussier", [])[1], "c/3")
            self.assertEqual(llm.discuter("haussier", [])[1], "c/3")
        self.assertEqual(appels, ["a/1", "c/3", "c/3"])  # a/1 n'est pas rappelé : il est en pause
        self.assertEqual(llm.pauses()["a/1"]["statut"], "cle_refusee")

    def test_limite_par_minute(self):
        with mock.patch.object(llm, "_post", lambda *a, **k: self.reponse('{"ok": 1}')):
            self.assertEqual(llm.discuter("juge", [], niveau="rapide")[1], "e/5")
            self.assertEqual(llm.discuter("juge", [], niveau="rapide")[1], "f/6")  # e est limité à 1 appel par minute

    def test_reponse_illisible_puis_modele_suivant(self):
        with mock.patch.object(llm, "_post", lambda c, corps, timeout=300: self.reponse("bla" if corps["model"] == "a/1" else '{"ok": 1}')):
            self.assertEqual(llm.discuter("haussier", [])[1], "c/3")

    def test_reponse_incomplete(self):
        vus = []

        def valider(d, essai):
            vus.append(essai)
            if "confiance" not in d:
                raise llm.ReponseIncomplete("pas de confiance", {**d, "confiance": None})
            return d

        with mock.patch.object(llm, "_post", lambda *a, **k: self.reponse('{"these": "x"}')):
            resultat, modele = llm.discuter("haussier", [], valider=valider)
        self.assertEqual((resultat, modele, vus), ({"these": "x", "confiance": None}, "a/1", [0, 1]))

    def test_preferer_eviter_et_tout_en_panne(self):
        with mock.patch.object(llm, "_post", lambda *a, **k: self.reponse('{"ok": 1}')):
            self.assertEqual(llm.discuter("haussier", [], preferer="f/6")[1], "f/6")
            self.assertEqual(llm.discuter("haussier", [], eviter=("a/1", "c/3"))[1], "d/4")

        def panne(*a, **k):
            raise llm.ErreurLLM("HTTP 503 : high demand")

        with mock.patch.object(llm, "_post", panne), mock.patch.object(llm.time, "sleep", lambda s: None):
            with self.assertRaises(llm.ErreurLLM):
                llm.discuter("haussier", [])

    def test_extraire_json(self):
        self.assertEqual(llm.extraire_json('<think>hum {"a": 0}</think>```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(llm.extraire_json('Voici : {"a": {"b": "}"}} fin'), {"a": {"b": "}"}})
        with self.assertRaises(ValueError):
            llm.extraire_json("rien du tout")
        # Un objet dont les valeurs sont des listes reste un objet valide (relecture T09, 16/12).
        self.assertEqual(llm.extraire_json('```json\n{"choix": []}\n```'), {"choix": []})

    def test_reserver_fournisseur_sans_limite(self):
        self.assertTrue(llm._reserver("fournisseur_absent_xyz/modele"))

    def test_discuter_sans_aucun_modele(self):
        appels = []
        with mock.patch.object(llm, "modeles_pour", lambda *a, **k: ("standard", [])), \
                mock.patch.object(llm, "_post", lambda *a, **k: appels.append(a)), \
                mock.patch.object(llm.time, "sleep", lambda s: None):
            with self.assertRaises(llm.ErreurLLM):
                llm.discuter("haussier", [])
        self.assertEqual(appels, [])


class Memoire(unittest.TestCase):
    def test_appels_et_statistiques(self):
        memoire.executer("delete from appels")
        registre_appels.noter_appel("juge", "x/modele", True, "ok", 2.0, 100)
        registre_appels.noter_appel("juge", "x/modele", True, "ok", 4.0, 300)
        registre_appels.noter_appel("haussier", "x/modele", False, "sature", 1.0, None)
        registre_appels.noter_appel(None, None, None, None, "abc", None)  # ne doit jamais planter
        s = [m for m in registre_appels.stats_modeles() if m["modele"] == "x/modele"][0]
        self.assertEqual((s["appels"], s["reussis"], s["taux_reussite_pct"], s["duree_moyenne_s"], s["tokens"]), (3, 2, 67, 3.0, 400))
        self.assertEqual((s["roles"], s["dernier_statut"], s["fournisseur"]), (["juge", "haussier"], "sature", "x"))

    def test_migrations_rejouables(self):
        import sqlite3
        chemin = Path(tempfile.mkdtemp()) / "ancienne.sqlite"
        ancienne = sqlite3.connect(chemin)
        ancienne.execute("create table debats (id integer primary key, cree_le text, symbole text, contexte text, echanges text, verdict text, modeles text)")
        ancienne.execute("insert into debats(cree_le, verdict) values('2026-11-10T17:00:00Z', '{}')")
        ancienne.commit()
        ancienne.close()
        for _ in range(2):  # deux fois : la mise à niveau est rejouable
            db = memoire.connexion(chemin)
            self.assertIn("duree_s", {r[1] for r in db.execute("pragma table_info(debats)")})
            self.assertEqual(db.execute("select count(*) from debats").fetchone()[0], 1)
            db.close()

    def test_chronologie_rejeux_et_avant(self):
        for table in ("debats", "signaux", "rejeux", "analyses"):
            memoire.executer(f"delete from {table}")
        memoire.executer("insert into debats(cree_le, verdict, modeles, duree_s, mode) values(?,?,?,?,?)",
                         ("2026-11-10T10:00:00Z", '{"decision": "ATTENDRE", "confiance": 0.8, "raisons": ["tendance baissière"]}', '["a", "b", "c"]', 61.5, "economie"))
        for sid, statut, r, fin in (("s1", "GAGNANT", 1.9, "2026-11-09T00:00:00Z"), ("s2", "PERDANT", -1.1, "2026-11-10T12:00:00Z"),
                                    ("s3", "ANNULE", None, "2026-11-10T12:00:00Z"), ("s4", "EXPIRE", None, "2026-11-08T00:00:00Z")):
            memoire.executer("insert into signaux(id, cree_le, decision, statut, resultat_r, cloture_le, json) values(?,?,?,?,?,?,'{}')",
                             (sid, "2026-11-08T00:00:00Z", "ACHAT", statut, r, fin))
        registre_rejeux.ajouter(lot="L1", date_rejouee="2026-11-07T10:00:00Z", prix=70000, mode="economie", verdict={"decision": "ACHAT"},
                              modeles=["a"], duree_s=50, signal=None, resultat="GAGNANT", resultat_r=1.9, reference_r=-1.1,
                              variation_24h_pct=2.0, jugement="achat_gagnant")
        chrono = memoire.chronologie()
        self.assertEqual({c["type"] for c in chrono}, {"debat", "signal", "rejeu"})
        self.assertEqual(chrono, sorted(chrono, key=lambda c: c["le"], reverse=True))
        d = [c for c in chrono if c["type"] == "debat"][0]
        self.assertEqual((d["decision"], d["detail"], d["duree_s"], d["mode"]), ("ATTENDRE", "tendance baissière", 61.5, "economie"))
        self.assertEqual(registre_debats.complet(d["id"])["verdict"]["confiance"], 0.8)
        self.assertIsNone(registre_debats.complet(999999))
        self.assertEqual(registre_signaux.bilan(), {"signaux_termines": 2, "taux_reussite_pct": 50.0, "resultat_moyen_R": 0.4,
                                                   "resultat_total_R": 0.8, "expires": 1})
        self.assertEqual(registre_signaux.bilan(avant="2026-11-10T00:00:00Z")["signaux_termines"], 1)  # s2 n'était pas encore clos
        self.assertEqual(registre_signaux.bilan(avant="2026-11-01T00:00:00Z"), {"signaux_termines": 0})
        lot = registre_rejeux.lots()[0]
        self.assertEqual((lot["lot"], lot["points"], lot["achats"], lot["resultat_total_r"], lot["jugements"]), ("L1", 1, 1, 1.9, {"achat_gagnant": 1}))
        self.assertEqual(registre_rejeux.liste("L1")[0]["verdict"], {"decision": "ACHAT"})

    def test_fiabilite_avant(self):
        memoire.executer("delete from analyses")
        for cree, correcte in (("2026-11-01T00:00:00Z", 1), ("2026-11-09T00:00:00Z", 0)):
            memoire.executer("insert into analyses(cree_le, source_type, auteur, horizon_heures, evaluee, correcte) values(?,?,?,?,1,?)",
                             (cree, "lien", "Chaîne A", 24, correcte))
        cles = ("source", "analyses_evaluees", "justes_pct")
        self.assertEqual([{k: f[k] for k in cles} for f in sources.fiabilite_sources()], [{"source": "Chaîne A", "analyses_evaluees": 2, "justes_pct": 50}])
        self.assertEqual([{k: f[k] for k in cles} for f in sources.fiabilite_sources(avant="2026-11-05T00:00:00Z")],
                         [{"source": "Chaîne A", "analyses_evaluees": 1, "justes_pct": 100}])


def serie(n, pas_ms, fin_ms, prix=100.0):
    """n bougies régulières dont la dernière se CLÔT à fin_ms (prix qui montent doucement)."""
    return [{"t": fin_ms - (n - i) * pas_ms, "o": prix + i, "h": prix + i + 2, "l": prix + i - 2, "c": prix + i + 1, "v": 10.0,
             "fin": fin_ms - (n - i - 1) * pas_ms - 1} for i in range(n)]


class Marche(unittest.TestCase):
    H = 3_600_000
    DATE = 1_780_000_000_000 - 1_780_000_000_000 % 86_400_000 + 10 * 3_600_000  # un jour à 10 h UTC

    def test_photo(self):
        h1, m15, j1 = serie(300, self.H, self.DATE), serie(100, self.H // 4, self.DATE), serie(40, 24 * self.H, self.DATE)
        p = marche.photo("BTCUSDT", h1, m15, j1, 400.0, "2026-01-01 10:00")
        self.assertEqual((p["prix"], p["variation_pct"]["1h"]), (400.0, round(100 * (400 / 399 - 1), 2)))
        self.assertEqual(p["atr14_1h"], 4.0)
        self.assertEqual(p["rsi14"]["1h"], 100.0)
        self.assertEqual(json.loads(json.dumps(p))["symbole"], "BTCUSDT")
        with self.assertRaises(marche.ErreurMarche):
            marche.photo("BTCUSDT", h1[:5], m15, j1, 400.0, "x")

    def test_a_la_date_sans_futur(self):
        POISON = 9_999_999.0
        futur = {"o": POISON, "h": POISON, "l": POISON, "c": POISON, "v": POISON}

        def fausses_bougies(symbole, intervalle, limite=500, debut_ms=None, fin_ms=None):
            pas = {"1h": self.H, "15m": self.H // 4, "1d": 24 * self.H}[intervalle]
            n = {"1h": 300, "15m": 100, "1d": 40}[intervalle]
            dernier_debut = self.DATE - self.DATE % pas  # la bougie en cours à la date : elle contient le futur
            passe = serie(n, pas, dernier_debut)
            if intervalle == "1d":  # la bougie du jour, encore ouverte à 10 h : son contenu est le futur
                return passe + [{"t": dernier_debut, **futur, "fin": dernier_debut + pas - 1}]
            return passe + [{"t": self.DATE, **futur, "fin": self.DATE + pas - 1}]

        from datetime import datetime, timezone
        with mock.patch.object(marche, "bougies", fausses_bougies):
            p = marche.instantane("BTCUSDT", a_la_date=datetime.fromtimestamp(self.DATE / 1000, timezone.utc))
        self.assertNotIn("9999999", json.dumps(p))
        self.assertEqual(p["prix"], 400.0)  # la dernière clôture connue
        self.assertEqual(p["heure_utc"][-5:], "10:00")


class Securite(unittest.TestCase):
    """Le système ne peut pas envoyer d'ordre : ni signature, ni clé, ni hôte de trading."""
    # cdn.jsdelivr.net : écrit seulement dans l'en-tête de sécurité de la page (le navigateur y charge three.js).
    AUTORISES = {"127.0.0.1", "data-api.binance.vision", "data-stream.binance.vision", "oai.endpoints.kepler.ai.cloud.ovh.net",
                 "cdn.jsdelivr.net",
                 "www.youtube.com",  # veille vidéo : flux RSS publics des chaînes validées par l'utilisateur (12/11/2026)
                 # étape 13 (17/12/2026) : actualités publiques en LECTURE seule, sans clé
                 "www.coindesk.com", "cointelegraph.com", "decrypt.co", "www.theblock.co", "bitcoinmagazine.com",
                 "cryptopotato.com", "www.reddit.com",
                 # 18/12/2026 : flux d'actualités de remplacement, lecture seule
                 "news.bitcoin.com", "www.newsbtc.com", "beincrypto.com", "cryptonews.com", "journalducoin.com", "api.alternative.me", "api.coingecko.com", "api.llama.fi"}

    def sources(self):
        return [RACINE / "orchestrateur.py", *sorted((RACINE / "systeme").glob("*.py"))]

    # Étape 19 (règle changée par l'utilisateur le 17/12/2026) : UN SEUL fichier peut signer un ordre, ordres.py,
    # et seulement après un clic humain. Partout ailleurs, l'interdiction reste totale.
    SEUL_ORDRES = "ordres.py"

    def test_aucune_signature_ni_cle(self):
        for f in self.sources():
            if f.name == self.SEUL_ORDRES:
                continue
            texte = f.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"^\s*(import|from)\s+hmac\b", texte, re.M), f.name)
            for interdit in ("X-MBX-APIKEY", "api.binance.com", "fapi.binance", "testnet.binance", "hmac.new", "api_secret", "secret_key"):
                self.assertNotIn(interdit.lower(), texte.lower(), f"{f.name} : {interdit}")

    def test_ordres_jamais_de_retrait_et_testnet_par_defaut(self):
        texte = (RACINE / "systeme" / self.SEUL_ORDRES).read_text(encoding="utf-8").lower()
        for interdit in ("withdraw", "/sapi", "futures", "fapi.", "margin", "transfer"):
            self.assertNotIn(interdit, texte, f"ordres.py : {interdit}")
        from systeme import ordres
        with mock.patch.dict(ordres.CONFIG, {"ordres": {}}), mock.patch.dict(os.environ, {}, clear=False):
            self.assertEqual(ordres.mode_actif(), "testnet")
        with mock.patch.dict(ordres.CONFIG, {"ordres": {"mode": "reel"}}), mock.patch.dict(os.environ, {"BINANCE_REEL_AUTORISE": ""}):
            self.assertIsNone(ordres.mode_actif())  # réel sans l'autorisation posée par l'humain : rien

    def test_seul_l_action_humaine_envoie(self):
        for f in self.sources():
            if f.name not in (self.SEUL_ORDRES, "ville.py"):
                self.assertNotIn("ordres.valider(", f.read_text(encoding="utf-8"), f.name)

    def test_hotes_autorises(self):
        for f in self.sources():
            if f.name == self.SEUL_ORDRES:
                hotes = re.findall(r"(?:https?|wss?)://([A-Za-z0-9.\-]+)", f.read_text(encoding="utf-8"))
                self.assertEqual(set(hotes), {"testnet.binance.vision", "api.binance.com"})
                continue
            for hote in re.findall(r"(?:https?|wss?)://([A-Za-z0-9.\-]+)", f.read_text(encoding="utf-8")):
                self.assertIn(hote.rstrip("."), self.AUTORISES, f"{f.name} contacte {hote}")

    def test_le_controle_attrape_une_violation(self):
        self.assertTrue(re.search(r"^\s*(import|from)\s+hmac\b", "import os\nimport hmac\n", re.M))
        self.assertEqual(re.findall(r"(?:https?|wss?)://([A-Za-z0-9.\-]+)", 'x = "https://api.binance.com/api/v3/order"'), ["api.binance.com"])


if __name__ == "__main__":
    unittest.main()
