"""Analyste vidéo : une source sans rien d'exploitable est refusée proprement (sans appeler aucun modèle)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from unittest import mock

from systeme import analyste, video

VIDE = {"type": "lien", "source": "x", "titre": "vide", "auteur": None, "plateforme": "youtube", "date": None,
        "duree_s": 0, "description": "", "transcription": "", "audio_mp3": None, "images": []}


class TestAnalyste(unittest.TestCase):
    def test_source_vide_refusee(self):
        emis, etats = [], []
        with mock.patch.object(analyste.video, "preparer", lambda s: dict(VIDE)), \
                mock.patch.object(analyste.evenements, "emettre", lambda nom, **k: emis.append((nom, k.get("phase")))), \
                mock.patch.object(analyste.evenements, "agent", lambda nom, etat, *a: etats.append(etat)), \
                mock.patch.object(analyste, "discuter", side_effect=AssertionError("aucun modèle ne doit être appelé")):
            with self.assertRaises(video.ErreurVideo):
                analyste.analyser("x")
        self.assertEqual(emis, [("analyse", "debut"), ("analyse", "erreur")])
        self.assertEqual(etats[-1], "repos")  # l'agent revient au repos même après l'erreur


if __name__ == "__main__":
    unittest.main()
