"""Rejeux du passé (table « rejeux »), seul module qui la lit et l'écrit.
19/12/2026 (revue n°4) : sorti de memoire.py, qui ne garde que le stockage."""
from . import memoire
from .config import iso


CHAMPS_REJEU = ("lot", "date_rejouee", "prix", "mode", "verdict", "modeles", "duree_s", "signal", "resultat",
                "resultat_r", "reference_r", "variation_24h_pct", "jugement")


def ajouter(**champs):
    valeurs = [memoire.dump(champs.get(c)) if c in ("verdict", "modeles", "signal") else champs.get(c) for c in CHAMPS_REJEU]
    return memoire.executer(f"insert into rejeux(cree_le, {', '.join(CHAMPS_REJEU)}) values({','.join('?' * (len(CHAMPS_REJEU) + 1))})",
                    (iso(), *valeurs)).lastrowid


def liste(lot=None, limite=50):
    rangs = memoire.lignes("select * from rejeux where (? is null or lot = ?) order by id desc limit ?", (lot, lot, limite))
    for r in rangs:
        for champ in ("verdict", "modeles", "signal"):
            r[champ] = memoire._json(r[champ])
    return rangs


def lots(limite=10):
    """Un résumé par lancement de rejeu, du plus récent au plus ancien."""
    lots = {}
    for r in memoire.lignes("select * from rejeux order by id"):
        d = lots.setdefault(r["lot"], {"lot": r["lot"], "cree_le": r["cree_le"], "mode": r["mode"], "points": 0, "achats": 0,
                                       "attentes": 0, "resultat_total_r": 0.0, "reference_total_r": 0.0, "jugements": {}})
        d["points"] += 1
        decision = (memoire._json(r["verdict"], {}) or {}).get("decision")
        d["achats" if decision == "ACHAT" else "attentes"] += 1
        d["resultat_total_r"] = round(d["resultat_total_r"] + (r["resultat_r"] or 0), 2)
        d["reference_total_r"] = round(d["reference_total_r"] + (r["reference_r"] or 0), 2)
        d["jugements"][r["jugement"]] = d["jugements"].get(r["jugement"], 0) + 1
    return sorted(lots.values(), key=lambda d: d["cree_le"], reverse=True)[:limite]


def recents(limite=80):
    return memoire.lignes("select id, cree_le, date_rejouee, verdict, jugement, resultat_r, mode, lot from rejeux order by id desc limit ?",
                          (limite,))
