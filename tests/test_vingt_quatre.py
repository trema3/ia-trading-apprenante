"""Étape 4 (17/12/2026) : fonctionnement 24 h/24 (flux muet, cœur, surveillant, redémarrage sans doublon)."""
import os
import sys
import tempfile

os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

from systeme import coeur, marche, surveillant  # noqa: E402

VIVANT = lambda pid: True  # noqa: E731
MORT = lambda pid: False  # noqa: E731


class Surveillant(unittest.TestCase):
    def test_vivant_rien(self):
        c = {"heure": time.time(), "pid": 1, "etat": "marche"}
        self.assertEqual(surveillant.decider(c, time.time(), [], False, VIVANT)[0], "rien")

    def test_coeur_vieux_relance(self):
        c = {"heure": time.time() - 11 * 60, "pid": 1, "etat": "marche"}
        self.assertEqual(surveillant.decider(c, time.time(), [], False, VIVANT)[0], "relancer")

    def test_processus_disparu_relance(self):
        c = {"heure": time.time(), "pid": 1, "etat": "marche"}
        self.assertEqual(surveillant.decider(c, time.time(), [], False, MORT), ("relancer", "processus disparu"))

    def test_plantage_relance(self):
        c = {"heure": time.time(), "pid": 1, "etat": "plante"}
        self.assertEqual(surveillant.decider(c, time.time(), [], False, VIVANT)[0], "relancer")

    def test_sixieme_relance_bloquee(self):
        t = time.time()
        c = {"heure": t - 3600, "pid": 1, "etat": "marche"}
        self.assertEqual(surveillant.decider(c, t, [t - 60 * i for i in range(5)], False, MORT)[0], "bloque")
        self.assertEqual(surveillant.decider(c, t, [t - 4000] * 5, False, MORT)[0], "relancer")

    def test_arret_volontaire_jamais_relance(self):
        t = time.time()
        self.assertEqual(surveillant.decider({"heure": t - 9999, "pid": 1, "etat": "arrete"}, t, [], False, MORT)[0], "rien")
        self.assertEqual(surveillant.decider(None, t, [], True, MORT)[0], "rien")


class Coeur(unittest.TestCase):
    def test_prix_frais_ou_non(self):
        f = Path(tempfile.mkdtemp()) / "coeur.json"
        self.assertTrue(coeur.ecrire("marche", time.time(), 45000.0, f)["prix_ok"])
        self.assertFalse(coeur.ecrire("marche", time.time() - 300, 45000.0, f)["prix_ok"])
        self.assertFalse(coeur.ecrire("marche", 0.0, None, f)["prix_ok"])
        lu = coeur.lire(f)
        self.assertEqual(lu["etat"], "marche")
        self.assertEqual(lu["pid"], os.getpid())

    def test_flux_muet_reconnecte(self):
        connexions = []

        class FauxWS:
            async def __aenter__(self):
                connexions.append(time.time())
                return self

            async def __aexit__(self, *a):
                return False

            async def recv(self):
                await _vrai_sommeil(10)  # Binance ne dit plus rien

        async def essai():
            flux = marche.FluxTempsReel("BTCUSDT")
            with mock.patch.object(marche, "SILENCE_MAX", 0.05), \
                    mock.patch.object(marche.FluxTempsReel, "_charger_historique", lambda self: None), \
                    mock.patch("websockets.asyncio.client.connect", lambda *a, **k: FauxWS()), \
                    mock.patch.object(marche.asyncio, "sleep", new=_sommeil_court):
                t = asyncio.create_task(flux.tourner())
                await _attendre(lambda: len(connexions) >= 2)
                t.cancel()

        with self.assertLogs(marche.journal, "WARNING") as logs:
            asyncio.run(essai())
        self.assertGreaterEqual(len(connexions), 2)
        self.assertTrue(any("flux muet" in l for l in logs.output), logs.output)

    def test_server_shutdown_reconnecte(self):
        connexions = []

        class FauxWS:
            async def __aenter__(self):
                connexions.append(1)
                return self

            async def __aexit__(self, *a):
                return False

            async def recv(self):
                await _vrai_sommeil(0)
                return json.dumps({"e": "serverShutdown", "E": 1})

        async def essai():
            flux = marche.FluxTempsReel("BTCUSDT")
            with mock.patch.object(marche.FluxTempsReel, "_charger_historique", lambda self: None), \
                    mock.patch("websockets.asyncio.client.connect", lambda *a, **k: FauxWS()), \
                    mock.patch.object(marche.asyncio, "sleep", new=_sommeil_court):
                t = asyncio.create_task(flux.tourner())
                await _attendre(lambda: len(connexions) >= 2)
                t.cancel()

        asyncio.run(essai())
        self.assertGreaterEqual(len(connexions), 2)


_vrai_sommeil = asyncio.sleep


async def _sommeil_court(s, *a, **k):
    await _vrai_sommeil(min(s, 0.01))


async def _attendre(condition, limite=3.0):
    debut = time.time()
    while not condition() and time.time() - debut < limite:
        await _vrai_sommeil(0.01)


if __name__ == "__main__":
    unittest.main()
