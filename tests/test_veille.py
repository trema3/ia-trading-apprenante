"""Veille vidéo : lecture des flux RSS, nouvelles vidéos seulement, identification prudente des chaînes (aucun réseau)."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from systeme import veille as V

ID_A, ID_B = "UC" + "a" * 22, "UC" + "b" * 22


def flux(titre, videos):
    entrees = "".join(f"<entry><yt:videoId>{v}</yt:videoId><title>Vidéo {v}</title><published>{d}</published></entry>" for v, d in videos)
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">'
            f"<title>{titre}</title>{entrees}</feed>")


PAGES = {
    V.FLUX.format(ID_A): flux("Coin Bureau", [("AAAAAAAAAAA", "2026-11-12T10:00:00+00:00"), ("BBBBBBBBBBB", "2026-11-08T10:00:00+00:00")]),
    V.FLUX.format(ID_B): flux("Une Autre Chaîne", [("CCCCCCCCCCC", "2026-11-12T11:00:00+00:00")]),
}


def charger(url):
    if url in PAGES:
        return PAGES[url]
    if "results?search_query=Coin%20Bureau" in url:
        return f'... "channelId":"{ID_B}" ... "channelId":"{ID_A}" ...'  # la bonne chaîne n'est pas la première
    if "results?search_query=Zarch" in url:
        return f'... "channelId":"{ID_B}" ...'  # seule une chaîne sans rapport
    return "rien"


class Veille(unittest.TestCase):
    def setUp(self):
        self.fichier = Path(tempfile.mkdtemp()) / "chaines-video.json"
        self.fichier.write_text(json.dumps({"chaines": [{"nom": "Coin Bureau", "statut": "a_identifier", "channel_id": None},
                                                        {"nom": "Zarch", "statut": "a_identifier", "channel_id": None},
                                                        {"nom": "Inconnue Totale", "statut": "a_identifier", "channel_id": None}]}),
                                encoding="utf-8")
        self.p = mock.patch.object(V, "FICHIER", self.fichier)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_flux_lu_et_trie(self):
        titre, videos = V.lire_flux(ID_A, charger)
        self.assertEqual(titre, "Coin Bureau")
        self.assertEqual([v["id"] for v in videos], ["AAAAAAAAAAA", "BBBBBBBBBBB"])
        self.assertEqual(videos[0]["lien"], "https://www.youtube.com/watch?v=AAAAAAAAAAA")

    def test_identification_prudente(self):
        bilan = V.identifier_toutes(charger)
        self.assertEqual(bilan["identifiee"], ["Coin Bureau"])  # trouvée même si elle n'est pas la première du résultat
        self.assertEqual(bilan["douteuse"], ["Zarch"])           # titre sans rapport : PAS suivie
        self.assertEqual(bilan["introuvable"], ["Inconnue Totale"])
        doc = json.loads(self.fichier.read_text(encoding="utf-8"))
        zarch = next(c for c in doc["chaines"] if c["nom"] == "Zarch")
        self.assertIsNone(zarch["channel_id"])
        self.assertEqual(zarch["candidat"], ID_B)

    def test_seulement_les_nouvelles_et_recentes(self):
        V.identifier_toutes(charger)
        vues = {"https://www.youtube.com/watch?v=AAAAAAAAAAA"} - {"x"}
        maintenant = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
        self.assertEqual(V.nouvelles_videos(lambda l: False, charger, maintenant)[0]["id"], "AAAAAAAAAAA")  # BBBB : trop ancienne
        self.assertEqual(len(V.nouvelles_videos(lambda l: False, charger, maintenant)), 1)
        self.assertEqual(V.nouvelles_videos(lambda l: l in vues, charger, maintenant), [])  # déjà vue : rien

    def test_flux_en_panne_n_arrete_rien(self):
        V.identifier_toutes(charger)
        def panne(url):
            raise OSError("réseau coupé")
        self.assertEqual(V.nouvelles_videos(lambda l: False, panne), [])

    def test_ressemblance(self):
        self.assertTrue(V.ressemble("Roro Crypto InvestX", "RORO CRYPTO INVEST X"))
        self.assertTrue(V.ressemble("Alpha Trends (Brian Shannon)", "Alphatrends"))
        self.assertFalse(V.ressemble("Merov Crypto", "Cuisine du monde"))
        self.assertFalse(V.ressemble("Alpha Trends (Brian Shannon)", "Zero to Alpha"))  # erreur vue en vrai le 12/11

    def test_nom_sans_mot_important_ne_ressemble_a_rien(self):
        # idée de l'IA locale (V02), durcie : même comparé à lui-même, un nom vide ne valide aucune chaîne
        for nom in ("", "  \t\n", "( )", "(Coin Bureau)", "ab cd ef", "a b c", "pour les tous"):
            for titre in ("Coin Bureau", "", nom):
                self.assertFalse(V.ressemble(nom, titre), (nom, titre))

    def test_flux_vide_et_identifiants_invalides(self):
        # idée de l'IA locale (V01, son brouillon ne s'exécutait pas) : titre lu, entrées douteuses ignorées
        self.assertEqual(V.lire_flux("x", lambda url: flux("Chaîne Vide", [])), ("Chaîne Vide", []))
        mauvais = [("AAAAAAAAAA", "d"), ("AAAAAAAAAAAA", "d"), ("AAAAAAAAAA!", "d"), ("", "d"), ("CCCCCCCCCCC", "d")]
        titre, videos = V.lire_flux("x", lambda url: flux("Chaîne", mauvais))
        self.assertEqual([v["id"] for v in videos], ["CCCCCCCCCCC"])  # 10, 12 caractères, signe interdit, vide : ignorés

    def test_liste_abimee_ou_absente(self):
        # idée de l'IA locale (V03) : un fichier illisible ne plante pas, la veille n'a simplement rien à suivre
        self.fichier.write_text("{incomplet", encoding="utf-8")
        self.assertEqual(V.charger_liste(), {"chaines": []})
        self.assertEqual(V.nouvelles_videos(lambda l: False, charger), [])
        self.fichier.unlink()
        self.assertEqual(V.charger_liste(), {"chaines": []})


class Retentes(unittest.TestCase):
    def test_echec_retente_3_fois_puis_abandonne(self):
        f = Path(tempfile.mkdtemp()) / "essais.json"
        with mock.patch.object(V, "ESSAIS", f):
            statuts = {"ok": "ok", "ko": "échec : IA injoignable"}
            self.assertFalse(V.deja_traitee("neuve", statuts.get))
            self.assertTrue(V.deja_traitee("ok", statuts.get))
            for n in (1, 2):
                V.noter_essai("ko")
                self.assertFalse(V.deja_traitee("ko", statuts.get), n)  # encore retentée
            V.noter_essai("ko")
            self.assertTrue(V.deja_traitee("ko", statuts.get))  # 3 essais : abandon, pas de boucle sans fin


if __name__ == "__main__":
    unittest.main()
