"""Fiabilité : calcul du seuil « Prudent » en argent fictif. Tout doute doit être compté du côté prudent."""
import os, sys, tempfile
os.environ.setdefault("ORCHESTRATEUR_BAC_A_SABLE", tempfile.mkdtemp(prefix="orchestrateur-tests-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import inspect
import json
import unittest
from datetime import datetime, timedelta, timezone

from systeme import fiabilite as F

DEBUT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def sig(jour, r, risque="100.00", duree_h=2):
    """Un signal terminé : créé au jour donné, clos `duree_h` heures après, `risque` USDT fictifs risqués."""
    cree = DEBUT + timedelta(days=jour)
    taille = {} if risque is None else {"risque_usdt": risque}
    return {"cree_le": _iso(cree), "cloture_le": _iso(cree + timedelta(hours=duree_h)), "resultat_r": r,
            "json": json.dumps({"taille": taille})}


def serie(n=60, jours=40):
    """n signaux étalés sur `jours` jours : 1 gagnant (+2 R) puis 1 perdant (-1 R), en alternance."""
    return [sig(i * jours / n, 2.0 if i % 2 == 0 else -1.0) for i in range(n)]


# Les tests de calcul gardent l'ancien seuil (50 signaux, 30 jours) : ils vérifient la LOGIQUE, pas le niveau.
# Le niveau Prudent actuel (100 signaux, 180 jours, relevé le 17/12/2026) est vérifié à part.
ANCIEN = {"signaux_termines_min": 50, "jours_min": 30, "gain_net_apres_frais_min_usdt": 0.0,
          "perte_max_pct_capital": 10.0, "taux_reussite_min_pct": 45.0}


def calc(signaux, reglage=ANCIEN, capital=10000, risque_max=100):
    return F.calculer(signaux, reglage, capital, risque_max)


def cond(b, debut_du_nom):
    return next(c for c in b["conditions"] if c["nom"].startswith(debut_du_nom))


class Seuil(unittest.TestCase):
    def test_aucun_signal_rien_n_est_atteint(self):
        b = calc([])
        self.assertFalse(b["atteint"])
        self.assertEqual(b["mesures"]["signaux_termines"], 0)
        # Seule la perte maximale (0 %) est « remplie » sans aucun signal : les quatre autres ne le sont pas.
        self.assertEqual([c["atteint"] for c in b["conditions"]], [False, False, False, True, False])
        self.assertEqual(b["argent"], "fictif")

    def test_serie_suffisante_atteint_le_seuil(self):
        b = calc(serie())
        m = b["mesures"]
        self.assertEqual((m["signaux_termines"], m["taux_reussite_pct"]), (60, 50.0))
        self.assertEqual(m["gain_net_usdt"], 30 * 200 - 30 * 100)
        self.assertEqual(m["perte_max_usdt"], 100.0)  # jamais plus d'une perte de suite
        self.assertEqual(m["perte_max_pct_capital"], 1.0)
        self.assertGreaterEqual(m["jours"], 30)
        self.assertTrue(b["atteint"], b["conditions"])
        self.assertIn("utilisateur", b["rappel"])

    def test_chaque_condition_manquante_bloque(self):
        self.assertFalse(calc(serie(n=49, jours=40))["atteint"])                       # 49 signaux : pas assez
        self.assertFalse(cond(calc(serie(n=49, jours=40)), "signaux terminés")["atteint"])
        self.assertFalse(cond(calc(serie(n=60, jours=20)), "jours")["atteint"])        # 20 jours : pas assez
        perdants = [sig(i, 1.0 if i % 3 == 0 else -1.0) for i in range(60)]            # 33 % de gagnants, perte nette
        b = calc(perdants)
        self.assertFalse(cond(b, "gain net")["atteint"])
        self.assertFalse(cond(b, "signaux gagnants")["atteint"])
        self.assertFalse(b["atteint"])

    def test_gain_nul_ne_suffit_pas(self):
        b = calc([sig(i, 1.0 if i % 2 == 0 else -1.0) for i in range(60)])  # +1, -1, … : gain net de 0
        self.assertEqual(b["mesures"]["gain_net_usdt"], 0.0)
        self.assertFalse(cond(b, "gain net")["atteint"])

    def test_perte_maximale_mesuree_depuis_le_sommet(self):
        # +2 R, puis 11 pertes de suite : creux de 1 100 USDT depuis le sommet, soit 11 % de 10 000.
        signaux = [sig(0, 2.0)] + [sig(i, -1.0) for i in range(1, 12)] + [sig(i, 2.0) for i in range(12, 62)]
        b = calc(signaux)
        self.assertEqual(b["mesures"]["perte_max_usdt"], 1100.0)
        self.assertEqual(b["mesures"]["perte_max_pct_capital"], 11.0)
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])  # malgré un gain net largement positif
        self.assertGreater(b["mesures"]["gain_net_usdt"], 0)

    def test_courbe_un_point_par_signal_dans_l_ordre_des_clotures(self):
        b = calc([sig(2, -1.0), sig(0, 2.0), sig(1, 0.5, risque="50")])
        self.assertEqual([p["gain_usdt"] for p in b["courbe"]], [200.0, 25.0, -100.0])
        self.assertEqual([p["cumul_usdt"] for p in b["courbe"]], [200.0, 225.0, 125.0])
        self.assertEqual(b["courbe"][-1]["creux_usdt"], 100.0)


class DoutesComptesPrudemment(unittest.TestCase):
    def test_resultat_illisible_compte_comme_une_perte(self):
        for mauvais in (None, "abc", float("nan"), float("inf"), True):
            b = calc([sig(0, mauvais)])
            self.assertEqual(b["mesures"]["resultats_illisibles"], 1, repr(mauvais))
            self.assertEqual(b["mesures"]["gain_net_usdt"], -100.0, repr(mauvais))
            self.assertEqual(b["mesures"]["taux_reussite_pct"], 0.0, repr(mauvais))

    def test_taille_illisible_perte_au_maximum_et_gain_ignore(self):
        b = calc([sig(0, 3.0, risque=None), sig(1, -1.0, risque=None)], risque_max=100)
        self.assertEqual(b["mesures"]["tailles_illisibles"], 2)
        self.assertEqual([p["gain_usdt"] for p in b["courbe"]], [0.0, -100.0])
        for json_abime in ("pas du json", "[]", '{"taille": 5}', '{"taille": {"risque_usdt": -3}}', None):
            s = dict(sig(0, 2.0), json=json_abime)
            self.assertEqual(calc([s])["mesures"]["gain_net_usdt"], 0.0, repr(json_abime))

    def test_taille_illisible_sans_risque_maximal_connu_bloque_la_perte(self):
        b = calc(serie() + [sig(41, -1.0, risque=None)], risque_max=None)
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])

    def test_capital_inconnu_bloque(self):
        for capital in (None, 0, -5, "abc"):
            b = calc(serie(), capital=capital)
            self.assertIsNone(b["mesures"]["perte_max_pct_capital"], repr(capital))
            self.assertFalse(b["atteint"], repr(capital))

    def test_texte_affiche_capital_inconnu_jamais_coche(self):
        # Idée du brouillon Y02 de l'IA locale, réécrite : ce que LIT l'utilisateur ne doit jamais faire croire
        # qu'une perte inconnue est une perte acceptable.
        texte = F.resume(calc(serie(), capital=None))
        ligne = next(l for l in texte.splitlines() if "perte maximale" in l)
        self.assertIn("inconnue", ligne)
        self.assertIn("[ ]", ligne)
        self.assertIn("PAS encore atteint", texte)
        self.assertIn("clic", texte)  # rappel : chaque ordre réel exige le clic de l'utilisateur

    def test_date_illisible_donne_zero_jour(self):
        b = calc(serie() + [dict(sig(41, 2.0), cloture_le="hier")])
        self.assertEqual(b["mesures"]["jours"], 0.0)
        self.assertFalse(b["atteint"])

    def test_nombre_demesure_bloque_le_gain_et_la_perte(self):
        # Sans cette garde, un gain « infini » cachait toutes les pertes suivantes (infini - infini = pas un nombre).
        pertes = [sig(41 + i, -1.0, risque="900") for i in range(3)]  # 2 700 USDT perdus = 27 % du capital
        for abime in (sig(40.5, 1e308, risque="1e10"),                      # un seul produit qui déborde
                      sig(40.5, 1.0, risque="1e308")):                      # une somme qui déborde (deux fois)
            b = calc(serie() + [abime, dict(abime)] + pertes)
            self.assertGreaterEqual(b["mesures"]["calculs_impossibles"], 1)
            self.assertFalse(cond(b, "gain net")["atteint"])
            self.assertFalse(cond(b, "perte maximale")["atteint"])
            self.assertFalse(b["atteint"])
            json.dumps(b, allow_nan=False)  # le bilan reste affichable : aucun infini ni « pas un nombre »

    # Les quatre tests suivants viennent de la revue de Codex du 13/11 (revue-c07-2026-11-13.md).
    def test_gain_fini_mais_demesure_ne_cache_pas_les_pertes(self):
        # 1e18 R x 100 USDT = 1e20 : fini, mais un nombre à virgule ne distingue plus 1e20 et 1e20 - 900.
        pertes = [sig(41 + i, -1.0, risque=900) for i in range(3)]  # 27 % du capital perdus depuis le sommet
        b = calc(serie() + [sig(40.5, 1e18, risque=100)] + pertes)
        self.assertEqual(b["mesures"]["calculs_impossibles"], 1)
        self.assertFalse(cond(b, "gain net")["atteint"])
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])

    def test_gros_gain_sous_la_borne_les_pertes_suivantes_restent_comptees(self):
        # Juste sous la borne, le calcul reste exact : la perte de 27 % est vue et refusée.
        pertes = [sig(41 + i, -1.0, risque=900) for i in range(3)]
        b = calc(serie() + [sig(40.5, 1.0, risque=F.MONTANT_MAX_USDT / 2)] + pertes)
        self.assertEqual(b["mesures"]["calculs_impossibles"], 0)
        self.assertEqual(b["mesures"]["perte_max_usdt"], 2700)
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])

    def test_entier_demesure_compte_comme_illisible(self):
        # 10**400 est un entier JSON valide, mais trop grand pour un nombre à virgule.
        b = calc(serie() + [sig(41, -1.0, risque=10 ** 400)])
        self.assertEqual(b["mesures"]["tailles_illisibles"], 1)
        self.assertEqual(b["courbe"][-1]["gain_usdt"], -100)
        b = calc(serie() + [sig(41, 10 ** 400)])
        self.assertEqual(b["mesures"]["resultats_illisibles"], 1)
        self.assertEqual(b["courbe"][-1]["r"], -1)
        self.assertFalse(calc(serie(), capital=10 ** 400)["atteint"])
        seuil, remplaces = F.seuil_applique({"signaux_termines_min": 10 ** 400})
        self.assertEqual(seuil["signaux_termines_min"], 100)
        self.assertIn("signaux_termines_min", remplaces)

    def test_valeurs_derivees_jamais_infinies(self):
        # Produits et cumuls finis, mais le creux (sommet - cumul) débordait.
        b = calc([sig(0, 1.0, risque=1e308), sig(1, -1.0, risque=1e308), sig(2, -1.0, risque=1e308)])
        self.assertEqual(b["mesures"]["calculs_impossibles"], 3)
        self.assertFalse(b["atteint"])
        json.dumps(b, allow_nan=False)
        # Capital minuscule : le pourcentage de perte déborde, il devient inconnu et la condition est refusée.
        b = calc(serie(), capital=5e-324)
        self.assertIsNone(b["mesures"]["perte_max_pct_capital"])
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])
        json.dumps(b, allow_nan=False)

    # Les quatre tests suivants viennent de la seconde revue de Codex du 13/11 (précision sous la borne).
    def test_perte_juste_au_dessus_du_seuil_apres_un_gros_gain_refusee(self):
        # 3 x 333,33334 = 1 000,00002 USDT : juste AU-DESSUS de 10 % de 10 000. Un nombre à virgule l'arrondissait.
        pertes = [sig(41 + i, -1.0, risque=333.33334) for i in range(3)]
        b = calc(serie() + [sig(40.5, 1.0, risque=5e11)] + pertes)
        self.assertEqual(b["mesures"]["calculs_impossibles"], 0)
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])

    def test_perte_exactement_au_seuil_acceptee_un_cheveu_au_dessus_refusee(self):
        gros = sig(40.5, 1.0, risque=5e11)
        self.assertTrue(calc(serie() + [gros, sig(41, -1.0, risque=1000)])["atteint"])            # 10 % pile
        self.assertFalse(calc(serie() + [gros, sig(41, -1.0, risque=1000.000001)])["atteint"])   # un cheveu de plus
        # 0,1 + 0,2 font exactement 0,3 (3 % de 10) : accepté au seuil de 3 %, refusé un cheveu au-dessus.
        petit = [sig(41, -1.0, risque=0.1), sig(42, -1.0, risque=0.2)]
        base = [sig(i * 40 / 60, 2.0 if i % 2 == 0 else -1.0, risque=0.01) for i in range(60)]
        base.append(sig(40.5, 2.0, risque=0.01))  # un gain : le creux repart de zéro avant les deux pertes
        seuil3 = {"perte_max_pct_capital": 3}
        self.assertTrue(cond(calc(base + petit, seuil3, capital=10, risque_max=0.01), "perte maximale")["atteint"])
        petit[1] = sig(42, -1.0, risque=0.2000001)
        self.assertFalse(cond(calc(base + petit, seuil3, capital=10, risque_max=0.01), "perte maximale")["atteint"])

    def test_risque_lu_tel_qu_il_est_ecrit_meme_avec_beaucoup_de_chiffres(self):
        # 1000,000000000000000001 : un nombre à virgule le lit comme 1000 pile. Lu tel qu'il est écrit, il dépasse.
        gros = sig(40.5, 1.0, risque=5e11)
        for ecrit in ('{"taille": {"risque_usdt": 1000.000000000000000001}}',
                      '{"taille": {"risque_usdt": "1000,000000000000000001"}}'):
            b = calc(serie() + [gros, dict(sig(41, -1.0), json=ecrit)])
            self.assertEqual(b["mesures"]["tailles_illisibles"], 0, ecrit)
            self.assertFalse(cond(b, "perte maximale")["atteint"], ecrit)
        for abime in ('{"taille": {"risque_usdt": "1e-999999999"}}', '{"taille": {"risque_usdt": 1e999999999}}',
                      '{"taille": {"risque_usdt": "NaN"}}', '{"taille": {"risque_usdt": NaN}}',
                      '{"taille": {"risque_usdt": "sNaN"}}', '{"taille": {"risque_usdt": "1__0"}}'):
            b = calc([dict(sig(0, -1.0), json=abime)])
            self.assertEqual(b["mesures"]["tailles_illisibles"], 1, abime)
            self.assertEqual(b["mesures"]["gain_net_usdt"], -100.0, abime)

    def test_petit_capital_les_petites_pertes_ne_disparaissent_pas(self):
        # Capital de 0,001 : six pertes de 0,00002 = 12 %, après un gain de 5e11 qui les « avalait ».
        base = [sig(i * 40 / 60, 2.0 if i % 2 == 0 else -1.0, risque=0.00001) for i in range(60)]
        pertes = [sig(41 + i, -1.0, risque=0.00002) for i in range(6)]
        b = calc(base + [sig(40.5, 1.0, risque=5e11)] + pertes, capital=0.001, risque_max=0.00001)
        self.assertEqual(b["mesures"]["perte_max_pct_capital"], 12.0)
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])

    def test_gain_net_et_taux_compares_sans_arrondi(self):
        # +0,1 +0,2 -0,3 font exactement 0 : le gain net n'est PAS « plus de 0 » (en nombres à virgule : 5,5e-17).
        b = calc([sig(0, 1.0, risque=0.1), sig(1, 1.0, risque=0.2), sig(2, -1.0, risque=0.3)])
        self.assertFalse(cond(b, "gain net")["atteint"])
        # 29 gagnants sur 60 = 48,33 % : refusé à 48,34 %, accepté à 48,33 %.
        s = [sig(i * 40 / 60, 2.0 if i < 29 else -0.1) for i in range(60)]
        self.assertFalse(cond(calc(s, {"taux_reussite_min_pct": 48.34}), "signaux gagnants")["atteint"])
        self.assertTrue(cond(calc(s, {"taux_reussite_min_pct": 48.33}), "signaux gagnants")["atteint"])

    def _trois_du_meme_jour(self, heure_de_la_premiere_perte):
        """La série témoin, puis le même jour : perte de 600, perte de 600, gain de 1 200 (creux réel : 1 300)."""
        lignes = serie()
        for heure, r, risque in ((heure_de_la_premiere_perte, -1.0, 600), ("10:00:00Z", -1.0, 600),
                                 ("11:00:00Z", 1.0, 1200)):
            s = sig(45, r, risque=risque)
            s["cloture_le"] = "2026-06-01T" + heure
            lignes.append(s)
        return lignes

    def test_ordre_d_apres_l_instant_pas_d_apres_le_texte(self):
        # Revue de Codex (13/11) : « T2:00:00Z » est la même heure que « T02:00:00Z », mais le tri du texte la
        # rangeait après 11 h : la perte maximale passait de 13 % à 7 % et le seuil était atteint à tort.
        temoin = calc(self._trois_du_meme_jour("02:00:00Z"))
        self.assertEqual(temoin["mesures"]["perte_max_usdt"], 1300)
        self.assertFalse(temoin["atteint"])
        for ecriture in ("2:00:00Z", "2:0:0Z", "02:00:00z"):
            lignes = self._trois_du_meme_jour(ecriture)
            self.assertEqual(F._date(lignes[-3]["cloture_le"]), F._date("2026-06-01T02:00:00Z"), ecriture)
            b = calc(lignes)
            self.assertEqual(b["mesures"], temoin["mesures"], ecriture)
            self.assertFalse(b["atteint"], ecriture)
        # Même résultat si les lignes arrivent dans un autre ordre.
        self.assertEqual(calc(list(reversed(self._trois_du_meme_jour("2:00:00Z"))))["mesures"], temoin["mesures"])

    def test_meme_instant_les_pertes_sont_comptees_avant_les_gains(self):
        # Trois signaux clos à la même seconde, après un creux de 100 : l'ordre le plus défavorable est retenu.
        base = serie()  # finit par une perte de 100 : creux de 100 en cours
        meme = [sig(45, 1.0, risque=1200), sig(45, -1.0, risque=600), sig(45, -1.0, risque=600)]
        for ordre in (meme, list(reversed(meme))):
            b = calc(base + ordre)
            self.assertEqual(b["mesures"]["perte_max_usdt"], 1300)
            self.assertFalse(b["atteint"])

    def test_date_de_cloture_illisible_la_perte_n_est_pas_garantie(self):
        s = serie()
        s[10]["cloture_le"] = "hier"
        b = calc(s)
        self.assertEqual(b["mesures"]["dates_illisibles"], 1)
        self.assertFalse(cond(b, "perte maximale")["atteint"])
        self.assertFalse(b["atteint"])
        self.assertEqual(calc(serie())["mesures"]["dates_illisibles"], 0)

    def test_seuil_absent_ou_invalide_remplace_par_prudent(self):
        for reglage in (None, "abc", [], {}, {"signaux_termines_min": "beaucoup", "jours_min": -1,
                                               "perte_max_pct_capital": None, "taux_reussite_min_pct": float("nan"),
                                               "gain_net_apres_frais_min_usdt": True}):
            seuil, remplaces = F.seuil_applique(reglage)
            self.assertEqual(seuil, {k: float(v) for k, v in F.PRUDENT.items()}, repr(reglage))
            self.assertEqual(sorted(remplaces), sorted(F.PRUDENT), repr(reglage))
        seuil, remplaces = F.seuil_applique({"signaux_termines_min": 80, "note": "texte libre"})
        self.assertEqual((seuil["signaux_termines_min"], seuil["jours_min"]), (80.0, 180.0))
        self.assertNotIn("signaux_termines_min", remplaces)
        self.assertFalse(calc(serie(), reglage={"signaux_termines_min": 80})["atteint"])

    def test_niveau_prudent_est_celui_decide_par_l_utilisateur(self):
        self.assertEqual(F.PRUDENT, {"signaux_termines_min": 100, "jours_min": 180, "gain_net_apres_frais_min_usdt": 0.0,
                                     "perte_max_pct_capital": 10.0, "taux_reussite_min_pct": 45.0})


class LectureSeule(unittest.TestCase):
    def test_bilan_lit_la_memoire_sans_rien_ecrire(self):
        from systeme import memoire
        memoire.executer("delete from signaux")
        ajouter = "insert into signaux(id, cree_le, decision, statut, resultat_r, cloture_le, json) values(?,?,?,?,?,?,?)"
        for i, (statut, r) in enumerate([("GAGNANT", 2.0), ("PERDANT", -1.0), ("CLOTURE", 0.5), ("EXPIRE", None), ("EN_COURS", None)]):
            s = sig(i, r)
            memoire.executer(ajouter, (f"f{i}", s["cree_le"], "ACHAT", statut, r, s["cloture_le"], s["json"]))
        avant = memoire.lignes("select count(*) n from signaux")[0]["n"]
        b = F.bilan()
        self.assertEqual(b["mesures"]["signaux_termines"], 3)  # ni l'expiré ni celui en cours
        self.assertEqual(b["mesures"]["gain_net_usdt"], 150.0)
        self.assertFalse(b["atteint"])
        self.assertEqual(memoire.lignes("select count(*) n from signaux")[0]["n"], avant)
        self.assertIn("PAS encore atteint", F.resume(b))
        court = F.bilan(points_max=2)
        self.assertEqual([p["cumul_usdt"] for p in court["courbe"]], [100.0, 150.0])  # les 2 derniers points
        self.assertEqual(court["mesures"], b["mesures"])  # les mesures portent toujours sur tout
        memoire.executer("delete from signaux")

    def test_le_module_ne_peut_ni_ecrire_ni_envoyer(self):
        code = "\n".join(l for l in inspect.getsource(F).splitlines() if not l.strip().startswith("#"))
        for interdit in ("executer(", "ecrire_config", "requests", "urllib", "socket", "subprocess", "open(", "broker", "ordre_reel"):
            self.assertNotIn(interdit, code, interdit)


if __name__ == "__main__":
    unittest.main()
