"""Serveur de la ville : instance unique, jeton, actions en liste fermée, boucle du serveur qui ne meurt pas."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import orchestrateur
from systeme import config, ville


def demander(port, chemin, corps=None, entetes=None, brut=None):
    donnees = brut if brut is not None else (json.dumps(corps).encode() if corps is not None else None)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{chemin}", data=donnees, headers=entetes or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8"), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8"), dict(e.headers)


class Serveur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = ville.ouvrir(0)  # port libre choisi par Windows
        cls.port = cls.serveur.server_address[1]
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.jeton = {"X-Jeton": ville.JETON}
        cls.json = {"X-Jeton": ville.JETON, "Content-Type": "application/json"}

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def test_instance_unique(self):
        with self.assertRaises(OSError):  # un second serveur sur le même port est refusé
            ville.ouvrir(self.port)
        self.assertTrue(ville.repond(self.port))
        self.assertEqual(self.serveur.server_address[0], "127.0.0.1")

    def test_ping_page_et_jeton(self):
        code, corps, _ = demander(self.port, "/api/ping")
        self.assertEqual((code, json.loads(corps)["ville"]), (200, True))
        code, page, entetes = demander(self.port, "/")
        self.assertEqual(code, 200)
        self.assertIn(ville.JETON, page)
        self.assertNotIn("__NONCE__", page)
        self.assertIn("script-src 'self' https://cdn.jsdelivr.net 'nonce-", entetes["Content-Security-Policy"])
        self.assertEqual(demander(self.port, "/api/etat")[0], 403)
        self.assertEqual(demander(self.port, "/api/etat", entetes={"X-Jeton": "faux"})[0], 403)
        self.assertEqual(demander(self.port, "/api/ping", entetes={"Host": "mechant.example"})[0], 403)

    def test_etat(self):
        code, corps, _ = demander(self.port, "/api/etat", entetes=self.jeton)
        etat = json.loads(corps)
        self.assertEqual(code, 200)
        for cle in ("chronologie", "stats_modeles", "rejeux", "reglages", "pauses", "declencheur", "avertissements_config", "verdicts"):
            self.assertIn(cle, etat)
        self.assertEqual(etat["reglages"]["risque_par_signal_pct"], config.CONFIG["risque_par_signal_pct"])

    def test_fichiers_sans_traversee(self):
        self.assertEqual(demander(self.port, "/fichiers/ville.js")[0], 200)
        for chemin in ("/fichiers/../config.json", "/fichiers/..%2Fconfig.json", "/fichiers/index.html", "/fichiers/x/y.js"):
            self.assertEqual(demander(self.port, chemin)[0], 404, chemin)

    def test_routes_de_lecture(self):
        self.assertEqual(demander(self.port, "/api/debat?id=999999", entetes=self.jeton)[0], 404)
        self.assertEqual(demander(self.port, "/api/debat?id=abc", entetes=self.jeton)[0], 404)
        self.assertEqual(demander(self.port, "/api/rejeu?lot=../x", entetes=self.jeton)[0], 400)
        self.assertEqual(json.loads(demander(self.port, "/api/rejeu?lot=inconnu", entetes=self.jeton)[1]), [])

    def test_post_invalides(self):
        self.assertEqual(demander(self.port, "/api/action", {"action": "pause"}, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(demander(self.port, "/api/action", brut=b"{", entetes=self.json)[0], 400)
        self.assertEqual(demander(self.port, "/api/action", brut=b"[1]", entetes=self.json)[0], 400)
        self.assertEqual(demander(self.port, "/api/action", {"action": "pause"}, self.jeton)[0], 400)  # pas du JSON déclaré
        self.assertEqual(demander(self.port, "/api/action", brut=b"x" * 30000, entetes=self.json)[0], 413)

    def test_corps_trop_gros_refuse_sans_coupure(self):
        """Le refus 413 arrive entier au client, et un corps annoncé énorme mais jamais envoyé ne bloque pas le serveur."""
        import socket, time as t
        for _ in range(15):  # la coupure (WinError 10053) était intermittente
            self.assertEqual(demander(self.port, "/api/action", brut=b"x" * 30000, entetes=self.json)[0], 413)
        debut = t.monotonic()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall((f"POST /api/action HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: application/json\r\n"
                       f"X-Jeton: {ville.JETON}\r\nContent-Length: 50000000\r\n\r\n").encode())
            recu = b""
            while True:
                morceau = s.recv(4096)
                if not morceau:
                    break
                recu += morceau
        self.assertIn(b" 413 ", recu.split(b"\r\n")[0])
        self.assertLess(t.monotonic() - debut, 6)
        self.assertEqual(demander(self.port, "/api/etat", entetes=self.jeton)[0], 200)  # le serveur répond toujours

    def test_corps_trop_gros_envoye_au_compte_gouttes(self):
        """Après le refus 413, un client qui envoie un octet toutes les 0,1 s ne retient pas le serveur :
        la connexion est fermée 2 secondes au plus après le refus (échéance globale, revue de Codex du 13/11)."""
        import socket, time as t
        arret = threading.Event()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall((f"POST /api/action HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: application/json\r\n"
                       f"X-Jeton: {ville.JETON}\r\nContent-Length: 30000\r\n\r\n").encode())

            def goutte():
                try:
                    while not arret.is_set():
                        s.sendall(b"x")
                        arret.wait(0.1)
                except OSError:
                    pass

            emetteur = threading.Thread(target=goutte, daemon=True)
            debut = t.monotonic()
            emetteur.start()
            recu = b""
            try:
                while True:
                    morceau = s.recv(4096)
                    if not morceau:
                        break
                    recu += morceau
            except OSError:
                pass  # connexion coupée par le serveur pendant l'envoi : le serveur a bien lâché
            duree = t.monotonic() - debut
            arret.set()
            emetteur.join(2)
        self.assertIn(b" 413 ", recu.split(b"\r\n")[0])
        self.assertLess(duree, 3.5)  # 2 s promises + marge ; avant la correction : 10 s (délai du client)
        self.assertEqual(demander(self.port, "/api/etat", entetes=self.jeton)[0], 200)

    def test_actions(self):
        while not ville.COMMANDES.empty():
            ville.COMMANDES.get_nowait()
        self.assertEqual(demander(self.port, "/api/action", {"action": "pause"}, self.json)[0], 200)
        self.assertTrue(ville.ETAT["pause"])
        demander(self.port, "/api/action", {"action": "reprendre"}, self.json)
        self.assertFalse(ville.ETAT["pause"])
        self.assertEqual(demander(self.port, "/api/action", {"action": "rejouer", "jours": 2, "points": 3}, self.json)[0], 200)
        self.assertEqual(ville.COMMANDES.get_nowait(), ("rejouer", (2, 3)))
        refuses = ({"action": "rejouer", "jours": 99}, {"action": "rejouer", "points": 0}, {"action": "rejouer", "jours": "2"},
                   {"action": "analyser", "source": "file:///C:/secret"}, {"action": "mode", "mode": "turbo"},
                   {"action": "ordre"}, {"action": "reglage", "risque_par_signal_pct": 50}, {})
        for corps in refuses:
            self.assertEqual(demander(self.port, "/api/action", corps, self.json)[0], 400, corps)
        self.assertTrue(ville.COMMANDES.empty())

    def test_propositions_lecture_seule(self):
        self.assertEqual(demander(self.port, "/api/propositions")[0], 403)  # sans jeton
        code, corps, _ = demander(self.port, "/api/propositions", entetes=self.jeton)
        self.assertEqual(code, 200)
        d = json.loads(corps)
        self.assertEqual(d["mode"], "fictif")
        self.assertEqual(set(d["compte"]), {"a_valider", "validee", "refusee", "passee"})
        self.assertIn("garde_fous", d)
        code, corps, _ = demander(self.port, "/api/action", {"action": "valider_propositions"}, self.json)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(corps)["message"])

    def test_projet_lecture_seule(self):
        code, corps, _ = demander(self.port, "/api/projet", entetes=self.jeton)
        self.assertEqual(code, 200)
        zones = {z["id"]: z for z in json.loads(corps)["zones"]}
        self.assertIn("rapports", zones)
        self.assertTrue(all(f["nom"] in ville.DOCUMENTS for f in zones["documents"]["fichiers"]))
        self.assertEqual(demander(self.port, "/api/projet")[0], 403)  # sans jeton
        code, corps, _ = demander(self.port, "/api/projet/fichier?zone=documents&nom=config.json", entetes=self.jeton)
        self.assertEqual(code, 200)
        self.assertIn("symbole", json.loads(corps)["texte"])
        refuses = ("zone=documents&nom=orchestrateur.py", "zone=documents&nom=..%5Cconfig.json", "zone=rapports&nom=../config.json",
                   "zone=inconnue&nom=a.md", "zone=rapports&nom=.env", "zone=rapports&nom=cle-secret.txt", "zone=rapports&nom=")
        for q in refuses:
            self.assertEqual(demander(self.port, "/api/projet/fichier?" + q, entetes=self.jeton)[0], 403, q)
        self.assertEqual(demander(self.port, "/api/projet/fichier?zone=rapports&nom=absent.md", entetes=self.jeton)[0], 404)

    def test_secrets_masques(self):
        dossier = ville.ZONES["rapports"][0]
        dossier.mkdir(parents=True, exist_ok=True)
        f = dossier / "essai-masque.md"
        f.write_text('cle = "sk-abcdefghijklmnopqrstuvwxyz123"\napi_key: ABCDEFGHIJKLMNOP1234\nprix 73000', encoding="utf-8")
        try:
            r = ville.lire_fichier("rapports", "essai-masque.md")
        finally:
            f.unlink()
        self.assertNotIn("sk-abc", r["texte"])
        self.assertNotIn("ABCDEFGHIJKLMNOP1234", r["texte"])
        self.assertIn("prix 73000", r["texte"])
        self.assertEqual(r["masques"], 2)

    def test_taches_sures(self):
        faux = mock.Mock(returncode=0, stdout="✔ Tous les tests passent.", stderr="")
        with mock.patch.object(ville.subprocess, "run", return_value=faux) as run:
            self.assertEqual(demander(self.port, "/api/action", {"action": "tache", "tache": "tester"}, self.json)[0], 200)
            for _ in range(50):
                if ville.TACHES["en_cours"] is None:
                    break
                threading.Event().wait(0.05)
        self.assertTrue(ville.TACHES["derniere"]["ok"])
        self.assertIn("orchestrateur.py", run.call_args[0][0])
        for corps in ({"action": "tache", "tache": "supprimer"}, {"action": "tache", "tache": ["tester"]}, {"action": "tache"}):
            self.assertEqual(demander(self.port, "/api/action", corps, self.json)[0], 400, corps)

    def test_mode_ecrit_la_config(self):
        from pathlib import Path
        fichier = Path(tempfile.mkdtemp()) / "config.json"
        fichier.write_text((config.RACINE / "config.json").read_text(encoding="utf-8"), encoding="utf-8")
        with mock.patch.object(config, "FICHIER_CONFIG", fichier), mock.patch.dict(config.CONFIG, dict(config.CONFIG)):
            self.assertEqual(demander(self.port, "/api/action", {"action": "mode", "mode": "qualite"}, self.json)[0], 200)
            self.assertEqual(json.loads(fichier.read_text(encoding="utf-8"))["mode"], "qualite")
            ecrit = json.loads(fichier.read_text(encoding="utf-8"))
            for cle in ville.GARDE_FOUS:  # changer de mode ne touche à aucun garde-fou
                self.assertEqual(ecrit[cle], config.CONFIG[cle])


class Orchestrateur(unittest.TestCase):
    def test_liens_avec_bom_ou_ansi(self):
        from pathlib import Path
        dossier = Path(tempfile.mkdtemp())
        for contenu in ("\ufeffhttps://exemple.test/a\n# commentaire\nhttps://exemple.test/b\nhttps://exemple.test/a\n".encode("utf-8"),
                        "https://exemple.test/a\n# vidéo été\nhttps://exemple.test/b\n".encode("cp1252")):
            fichier = dossier / "liens.txt"
            fichier.write_bytes(contenu)
            with mock.patch.object(orchestrateur, "LIENS", fichier), mock.patch.object(orchestrateur.memoire, "deja_vue", lambda s: False):
                self.assertEqual(orchestrateur.nouveaux_liens(), ["https://exemple.test/a", "https://exemple.test/b"])

    def test_ranger_sans_ecraser(self):
        from pathlib import Path
        depot, rangement = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (rangement / "video.mp4").write_bytes(b"ancienne")
        (depot / "video.mp4").write_bytes(b"nouvelle")
        with mock.patch.object(orchestrateur, "VIDEOS_ANALYSEES", rangement):
            cible = orchestrateur.ranger_fichier(depot / "video.mp4")
        self.assertEqual((cible.name, (rangement / "video.mp4").read_bytes(), cible.read_bytes()), ("video (1).mp4", b"ancienne", b"nouvelle"))

    def test_une_video_en_panne_n_arrete_rien(self):
        from systeme import analyste
        with mock.patch.object(analyste, "analyser", side_effect=KeyError("fiche bancale")), \
                mock.patch.object(orchestrateur.memoire, "marquer_vue") as vue:
            self.assertEqual(orchestrateur.analyser_sources(["https://exemple.test/v"]), [])
        self.assertIn("échec", vue.call_args[0][1])

    def test_recharge_a_chaud(self):
        from pathlib import Path
        fichier = Path(tempfile.mkdtemp()) / "config.json"
        base = json.loads((config.RACINE / "config.json").read_text(encoding="utf-8"))
        fichier.write_text(json.dumps(base), encoding="utf-8")
        with mock.patch.object(config, "FICHIER_CONFIG", fichier), mock.patch.dict(config.CONFIG, dict(config.CONFIG)), \
                mock.patch.object(config, "_date_config", None):
            config.recharger_si_modifie()
            base.update(mode="qualite", risque_par_signal_pct=50)
            fichier.write_text(json.dumps(base), encoding="utf-8")
            os.utime(fichier, (1, 1))
            self.assertTrue(config.recharger_si_modifie())
            self.assertEqual((config.CONFIG["mode"], config.CONFIG["risque_par_signal_pct"]), ("qualite", 2.0))  # borné, même à chaud
            fichier.write_text("{ abîmé", encoding="utf-8")
            os.utime(fichier, (2, 2))
            self.assertFalse(config.recharger_si_modifie())
            self.assertEqual(config.CONFIG["mode"], "qualite")


if __name__ == "__main__":
    unittest.main()
