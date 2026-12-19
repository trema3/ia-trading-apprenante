"""Mémoire classée (étape 6) : décroissance par couche, score de rappel, importance Q9, promotion, archivage,
filtre à l'écriture, anti-fuite (publie_le), doublons, règles apprises, migration d'une ancienne base."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import random
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from systeme import memoire, regles
from systeme import souvenirs
from systeme import souvenirs as S

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def c(id_, sim=0.5, couche="moyen", jours=0, juste=0, faux=0, regime="", cite=0):
    return {"id": id_, "similarite": sim, "couche": couche, "publie_le": iso(T0 - timedelta(days=jours)),
            "cree_le": iso(T0 - timedelta(days=jours)), "nb_juste": juste, "nb_faux": faux, "regime": regime, "nb_cite": cite}


class Calculs(unittest.TestCase):
    def test_decroissance_par_couche(self):
        """30 jours sans citation : l'exceptionnel s'efface vite, le durable presque pas."""
        r = {k: S.recence(c(1, couche=k, jours=30), T0) for k in ("court", "moyen", "long")}
        self.assertAlmostEqual(r["court"], 0.9 ** 30, places=6)
        self.assertLess(r["court"], 0.05)
        self.assertGreater(r["long"], 0.69)
        self.assertTrue(r["court"] < r["moyen"] < r["long"])

    def test_citation_remet_l_horloge(self):
        vieux = dict(c(1, couche="court", jours=40), derniere_utilisation=iso(T0 - timedelta(days=1)))
        self.assertAlmostEqual(S.recence(vieux, T0), 0.9, places=6)

    def test_importance_q9(self):
        """Lissage bayésien vers la moyenne m : 0 jugement → 100·m ; jamais notée par une IA."""
        self.assertEqual(S.importance(c(1), m=0.5), 50.0)
        self.assertAlmostEqual(S.importance(c(1, juste=8, faux=0), m=0.5), 90.0)
        self.assertAlmostEqual(S.importance(c(1, juste=0, faux=8), m=0.5), 10.0)
        self.assertEqual(S.importance(dict(c(1), malus=60), m=0.5), 0.0)  # jamais négative
        self.assertAlmostEqual(S.importance(dict(c(1), facteur_depart=0.8), m=0.5), 40.0)  # contenu promotionnel

    def test_score_et_penalite_de_regime(self):
        cands = [c(1, sim=0.9, regime="baissier"), c(2, sim=0.9, regime="haussier"), c(3, sim=0.1),
                 c(4, sim=0.2), c(5, sim=0.3), c(6, sim=0.4)]
        classes = S.classer(cands, "haussier", T0, m=0.5)
        self.assertEqual(classes[0]["id"], 2)
        self.assertTrue(next(x for x in classes if x["id"] == 1)["autre_regime"])
        self.assertEqual(classes, sorted(classes, key=lambda x: -x["score"]))

    def test_peu_de_candidats_rrf(self):
        classes = S.classer([c(1, sim=0.2), c(2, sim=0.9)], None, T0, m=0.5)
        self.assertEqual(classes[0]["id"], 2)
        self.assertLess(classes[0]["score"], 0.1)  # échelle RRF : 3/(60+rang)

    def test_exploration_une_sur_cinq(self):
        classes = S.classer([c(i, sim=1 - i / 100, cite=5 if i < 8 else 0) for i in range(20)], None, T0, m=0.5)
        choisis = S.choisir(classes, k=5, hasard=random.Random(1))
        self.assertEqual(len(choisis), 5)
        self.assertEqual(sum(x["exploration"] for x in choisis), 1)
        expl = next(x for x in choisis if x["exploration"])
        self.assertLessEqual(expl["nb_cite"], 1)
        self.assertEqual([x["id"] for x in choisis[:4]], [x["id"] for x in classes[:4]])


class Vie(unittest.TestCase):
    def setUp(self):
        for t in ("souvenirs", "souvenirs_attente", "rappels"):
            memoire.executer(f"delete from {t}")
        if souvenirs._dimension() is not None:
            memoire.executer("delete from vec_souvenirs")
        p = mock.patch.object(souvenirs, "vecteurs", side_effect=lambda textes: [[1.0] + [0.0] * ((souvenirs._dimension() or 4) - 1) for _ in textes])
        p.start(); self.addCleanup(p.stop)

    def _un(self, type_="lecon", texte="Signal d'achat. RÉSULTAT : GAGNANT.", **k):
        return souvenirs.ajouter_souvenir(type_, k.pop("ref", "x"), texte, **k)

    def test_filtre_a_l_ecriture(self):
        self.assertIsNone(self._un(texte="  "))
        self.assertIsNone(self._un(source=""))
        self.assertEqual(memoire.lignes("select count(*) n from souvenirs")[0]["n"], 0)
        self.assertEqual(memoire.lignes("select count(*) n from souvenirs_attente")[0]["n"], 2)
        self.assertIsNotNone(self._un())

    def test_anti_fuite_sur_publie_le(self):
        """Une vidéo publiée APRÈS la date rejouée reste invisible, même si elle a été rangée avant."""
        self._un("analyse", "Analyse vidéo haussière", publie_le="2030-01-01T00:00:00Z")
        self.assertEqual(souvenirs.rechercher("btc", k=5, avant="2029-12-31T00:00:00Z"), [])
        self.assertEqual(len(souvenirs.rechercher("btc", k=5, avant="2030-01-02T00:00:00Z")), 1)

    def test_citation_promotion_et_jugement(self):
        sid = self._un()
        for d in range(3):
            S.noter_rappels(1000 + d, [{"id": sid}], cites_juge={sid})
        memoire.executer("update souvenirs set nb_juste=2 where id=?", (sid,))
        S._mettre_a_jour(ids=[sid])
        l = memoire.lignes("select * from souvenirs where id=?", (sid,))[0]
        self.assertEqual(l["couche"], "long")
        self.assertIsNotNone(l["derniere_utilisation"])

    def test_juger_debat_poids(self):
        a, b, c_ = self._un(ref="a"), self._un(ref="b"), self._un(ref="c")
        S.noter_rappels(7, [{"id": a}, {"id": b}, {"id": c_}], cites_juge={a}, cites_b={b})
        S.juger_debat(7, juste=True, suivi="haussier")
        j = {l["id"]: l["nb_juste"] for l in memoire.lignes("select id, nb_juste from souvenirs")}
        self.assertEqual((j[a], j[b], j[c_]), (1.0, 0.5, 0.0))
        S.juger_debat(7, juste=True)  # jamais compté deux fois
        self.assertEqual(memoire.lignes("select nb_juste from souvenirs where id=?", (a,))[0]["nb_juste"], 1.0)

    def test_archivage_jamais_efface(self):
        faux = self._un(ref="f")
        memoire.executer("update souvenirs set nb_faux=4 where id=?", (faux,))
        vieux = self._un(ref="v", couche="court", publie_le="2025-01-01T00:00:00Z")
        S._mettre_a_jour(ids=None)
        l = {x["id"]: x for x in memoire.lignes("select * from souvenirs")}
        self.assertEqual((l[faux]["archive"], l[vieux]["archive"]), (1, 1))
        self.assertIn("faux", l[faux]["archive_raison"])
        self.assertEqual(S.rappeler("btc", k=5), [])  # archivés : plus rappelés, mais toujours là
        self.assertEqual(len(l), 2)

    def test_malus_apres_dix_rappels_ignores(self):
        sid = self._un()
        for d in range(10):
            S.noter_rappels(2000 + d, [{"id": sid}])
        self.assertEqual(memoire.lignes("select malus from souvenirs where id=?", (sid,))[0]["malus"], 5)

    def test_doublons_fusionnes_le_plus_ancien_garde(self):
        a, b = self._un(ref="a"), self._un(ref="b")
        memoire.executer("update souvenirs set nb_juste=1 where id=?", (b,))
        fusions = S.fusionner_doublons(seuil=0.9)
        self.assertEqual([(f[0], f[1]) for f in fusions], [(a, b)])
        l = {x["id"]: x for x in memoire.lignes("select * from souvenirs")}
        self.assertEqual((l[a]["archive"], l[b]["archive"], l[a]["nb_juste"]), (0, 1, 1.0))

    def test_rejeu_neutralise_les_compteurs_futurs(self):
        sid = self._un(publie_le="2026-01-01T00:00:00Z")
        memoire.executer("update souvenirs set nb_juste=9, nb_cite=9 where id=?", (sid,))
        r = S.rappeler("btc", k=5, avant="2099-06-01T00:00:00Z")
        self.assertEqual((r[0]["nb_juste"], r[0]["importance"]), (0, 50.0))

    def test_rejeu_voit_les_archives_sauf_doublons(self):
        # revue n°7 : l'archivage vient de résultats futurs ; en Rejeu le juge doit encore voir ces souvenirs
        faux = self._un(ref="f", publie_le="2026-01-01T00:00:00Z")
        double = self._un(ref="d", publie_le="2026-01-01T00:00:00Z")
        memoire.executer("update souvenirs set archive=1, archive_raison='importance 2 < 5' where id=?", (faux,))
        memoire.executer("update souvenirs set archive=1, archive_raison='doublon de #1 (0.95)' where id=?", (double,))
        self.assertEqual(S.rappeler("btc", k=5), [])
        self.assertEqual([r["id"] for r in S.rappeler("btc", k=5, avant="2099-06-01T00:00:00Z")], [faux])

    def test_regles_a_la_date_du_rejeu(self):
        # revue n°8 : en Rejeu, seules les règles nées de résultats connus AVANT la date rejouée
        k = regles.cle("achat", "tendance", 30)
        res = [(k, True, f"2026-11-0{i}T00:00:00Z") for i in range(1, 5)]
        with mock.patch.object(regles, "_tous_les_resultats", lambda: res):
            self.assertEqual(regles.actives_a_la_date("2026-11-02T12:00:00Z"), [])
            self.assertEqual(len(regles.actives_a_la_date("2026-11-05T00:00:00Z")), 1)

    def test_export_lisible(self):
        self._un()
        chemin = S.exporter(Path(tempfile.mkdtemp()) / "m.md")
        texte = chemin.read_text(encoding="utf-8")
        self.assertIn("Situationnel", texte)
        self.assertIn("RÉSULTAT : GAGNANT", texte)


class Regles(unittest.TestCase):
    def test_naissance_et_retrait(self):
        k = regles.cle("achat", "haussier", 30)
        self.assertEqual(k, "achat|haussier|adx fort")
        res = [(k, True, f"2026-01-0{i}") for i in range(1, 4)]
        r = regles.calculer(res)
        self.assertEqual(r[(k, "bonne")]["active"], 1)
        r = regles.calculer(res + [(k, False, "2026-02-01")] * 3)
        self.assertEqual(r[(k, "bonne")]["active"], 0)  # 3 contradictions ≥ max(3, 3/2) et > 0 validation

    def test_pas_de_regle_avant_trois_cas(self):
        k = regles.cle("achat", "plat", 10)
        self.assertEqual(regles.calculer([(k, j, "2026-01-01") for j in (True, False, True, False)]), {})
        r = regles.calculer([(k, True, "2026-01-01")] * 3 + [(k, False, "2026-01-02")] * 3)
        self.assertEqual(set(r), {(k, "bonne")})  # 3/3 = 100 % : née ; les échecs n'ont que 50 %, pas de règle « à éviter »


class Migration(unittest.TestCase):
    def test_ancienne_base_mise_a_niveau(self):
        chemin = Path(tempfile.mkdtemp()) / "ancienne.sqlite"
        db = sqlite3.connect(chemin)
        db.execute("create table souvenirs (id integer primary key, cree_le text, type text, ref text, texte text, vectorise integer default 0)")
        db.execute("create table analyses (id integer primary key, cree_le text, source text, json text)")
        db.execute("insert into analyses values(5, '2026-11-12T10:00:00Z', 'https://v', '{\"_source\": {\"date\": \"20261110\"}, \"signaux_promotionnels\": [\"Patreon\"]}')")
        db.execute("insert into souvenirs(cree_le, type, ref, texte) values('2026-11-12T10:00:00Z', 'analyse', '5', 'vidéo')")
        db.execute("insert into souvenirs(cree_le, type, ref, texte) values('2026-11-13T10:00:00Z', 'lecon', 'S1', 'leçon')")
        db.commit(); db.close()
        for _ in range(2):  # rejouable
            db = memoire.connexion(chemin)
            db.row_factory = sqlite3.Row
            l = {r["type"]: dict(r) for r in db.execute("select * from souvenirs")}
            db.close()
        self.assertEqual((l["analyse"]["couche"], l["analyse"]["publie_le"], l["analyse"]["facteur_depart"]),
                         ("court", "2026-11-10T00:00:00Z", 0.8))
        self.assertEqual((l["lecon"]["couche"], l["lecon"]["publie_le"], l["lecon"]["archive"]), ("moyen", "2026-11-13T10:00:00Z", 0))


if __name__ == "__main__":
    unittest.main()
