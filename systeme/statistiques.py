"""Statistiques honnêtes en Python pur — étape 9, rubrique 6 de la Méthode (Q4, Q11 ; 17/12/2026).

Tout est calculé ici sans bibliothèque en plus. Rien ne décide : ces chiffres s'AJOUTENT au seuil de l'utilisateur
(jamais à la place, jamais pour l'assouplir).

- Sharpe, Sortino, perte maximale sur des rendements journaliers (jours sans position = 0 %, taux sans risque 0).
- PSR (Sharpe probabiliste, Bailey et López de Prado 2012), MinTRL, Sharpe dégonflé par le nombre d'essais.
- Longueur des blocs de Politis-White (2004, corrigée par Patton, Politis et White 2009), bootstrap circulaire.
- Test de Ledoit et Wolf (2008) studentisé sur la différence de deux Sharpe.
- t de Newey-West (correction de Harvey, Leybourne et Newbold 1997) sur la différence quotidienne.
- Test de direction de Pesaran et Timmermann (1992).
"""
import math
import random
from statistics import NormalDist

N01 = NormalDist()
EULER = 0.5772156649015329


def phi(x):
    return N01.cdf(x)


def moyenne(x):
    return sum(x) / len(x) if x else 0.0


def _moments(x):
    """Moyenne, écart-type (population), asymétrie, aplatissement (non centré sur 3 : normal = 3)."""
    n = len(x)
    m = moyenne(x)
    c2 = sum((v - m) ** 2 for v in x) / n
    if c2 <= 0:
        return m, 0.0, 0.0, 3.0
    c3 = sum((v - m) ** 3 for v in x) / n
    c4 = sum((v - m) ** 4 for v in x) / n
    return m, math.sqrt(c2), c3 / c2 ** 1.5, c4 / c2 ** 2


def sharpe(x):
    """Sharpe par période (pas annualisé), écart-type de l'échantillon (n-1)."""
    if len(x) < 2:
        return None
    m = moyenne(x)
    s = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))
    return m / s if s > 0 else None


def sortino(x):
    if len(x) < 2:
        return None
    bas = math.sqrt(sum(min(v, 0.0) ** 2 for v in x) / len(x))
    return moyenne(x) / bas if bas > 0 else None


def perte_max(x):
    """Plus grande baisse de la courbe cumulée (rendements composés), en fraction (0,12 = -12 %)."""
    valeur = sommet = 1.0
    pire = 0.0
    for r in x:
        valeur *= 1 + r
        sommet = max(sommet, valeur)
        pire = max(pire, 1 - valeur / sommet)
    return pire


def _denominateur_psr(sr, asym, aplat):
    return 1 - asym * sr + (aplat - 1) / 4 * sr * sr


def psr(x, sr_ref=0.0):
    """Probabilité que le vrai Sharpe dépasse sr_ref (par période), en tenant compte de l'asymétrie et des queues."""
    n = len(x)
    sr = sharpe(x)
    if sr is None or n < 3:
        return None
    _, _, asym, aplat = _moments(x)
    d = _denominateur_psr(sr, asym, aplat)
    if d <= 0:
        return None
    return phi((sr - sr_ref) * math.sqrt(n - 1) / math.sqrt(d))


def min_trl(x, sr_ref=0.0, confiance=0.95):
    """Nombre minimal de jours pour que PSR atteigne `confiance` (None si le Sharpe ne dépasse pas la référence)."""
    sr = sharpe(x)
    if sr is None or sr <= sr_ref:
        return None
    _, _, asym, aplat = _moments(x)
    d = _denominateur_psr(sr, asym, aplat)
    return math.ceil(1 + d * (N01.inv_cdf(confiance) / (sr - sr_ref)) ** 2) if d > 0 else None


def sharpe_attendu_au_hasard(x, essais):
    """Meilleur Sharpe attendu par pur hasard après `essais` réglages essayés (référence du Sharpe dégonflé)."""
    n, sr = len(x), sharpe(x)
    if sr is None or n < 3 or essais <= 1:
        return 0.0
    _, _, asym, aplat = _moments(x)
    v = max(_denominateur_psr(sr, asym, aplat), 1e-12) / (n - 1)
    return math.sqrt(v) * ((1 - EULER) * N01.inv_cdf(1 - 1 / essais) + EULER * N01.inv_cdf(1 - 1 / (essais * math.e)))


def psr_degonfle(x, essais):
    return psr(x, sharpe_attendu_au_hasard(x, essais))


# ---------- longueur des blocs (Politis-White corrigé) ----------

def _autocov(x, k):
    n, m = len(x), moyenne(x)
    return sum((x[t] - m) * (x[t + k] - m) for t in range(n - k)) / n


def longueur_blocs_brute(x):
    """Longueur optimale des blocs du bootstrap CIRCULAIRE (Politis-White 2004, Patton-Politis-White 2009), non bornée."""
    n = len(x)
    if n < 8:
        return 1.0
    kn = max(5, int(math.sqrt(math.log10(n))))
    mmax = min(int(math.ceil(math.sqrt(n))) + kn, n - 1)
    acv = [_autocov(x, k) for k in range(mmax + 1)]
    if acv[0] <= 0:
        return 1.0
    rho = [a / acv[0] for a in acv]
    seuil = 2 * math.sqrt(math.log10(n) / n)
    mhat = None
    for m in range(0, mmax - kn + 1):
        if all(abs(rho[m + j]) < seuil for j in range(1, kn + 1)):
            mhat = m
            break
    if mhat is None:  # aucune zone calme : dernier retard significatif
        signif = [k for k in range(1, mmax + 1) if abs(rho[k]) >= seuil]
        mhat = signif[-1] if signif else 1
    grand_m = max(1, min(2 * mhat, mmax))

    def lam(s):
        s = abs(s)
        return 1.0 if s <= 0.5 else (2 * (1 - s) if s <= 1 else 0.0)

    g = 2 * sum(lam(k / grand_m) * k * acv[k] for k in range(1, grand_m + 1))
    g0 = acv[0] + 2 * sum(lam(k / grand_m) * acv[k] for k in range(1, grand_m + 1))
    d_cb = 4 / 3 * g0 * g0
    if d_cb <= 0 or g == 0:
        return 1.0
    b = (2 * g * g / d_cb) ** (1 / 3) * n ** (1 / 3)
    return min(b, math.ceil(min(3 * math.sqrt(n), n / 3)))


def longueur_blocs(x, bas=2, haut=20):
    return int(min(haut, max(bas, round(longueur_blocs_brute(x)))))


def _tirage_circulaire(n, longueur, l, hasard):
    """`longueur` indices tirés par blocs de l dans une série de n valeurs refermée en cercle."""
    idx = []
    while len(idx) < longueur:
        debut = hasard.randrange(n)
        idx.extend((debut + j) % n for j in range(l))
    return idx[:longueur]


# ---------- Ledoit-Wolf : différence de deux Sharpe ----------

def _sharpe_diff_et_z(a, b):
    """Δ = Sharpe(a) − Sharpe(b) (moments non centrés) et la série z_t = ∇f · y_t (méthode delta)."""
    n = len(a)
    ma, mb = moyenne(a), moyenne(b)
    ga, gb = sum(v * v for v in a) / n, sum(v * v for v in b) / n
    va, vb = ga - ma * ma, gb - mb * mb
    if va <= 0 or vb <= 0:
        return None, None
    delta = ma / math.sqrt(va) - mb / math.sqrt(vb)
    grad = (ga / va ** 1.5, -gb / vb ** 1.5, -0.5 * ma / va ** 1.5, 0.5 * mb / vb ** 1.5)
    z = [grad[0] * (a[t] - ma) + grad[1] * (b[t] - mb) + grad[2] * (a[t] * a[t] - ga) + grad[3] * (b[t] * b[t] - gb)
         for t in range(n)]
    return delta, z


def variance_hac(z, retards):
    """Variance de long terme (noyau de Bartlett, Newey-West)."""
    n, m = len(z), moyenne(z)
    c = [x - m for x in z]
    v = sum(x * x for x in c) / n
    for k in range(1, min(retards, n - 1) + 1):
        poids = 1 - k / (retards + 1)
        v += 2 * poids * sum(c[t] * c[t + k] for t in range(n - k)) / n
    return max(v, 0.0)


def ledoit_wolf(a, b, tirages=2000, l=None, graine=12345):
    """Test studentisé de H0 : Sharpe(a) = Sharpe(b). Renvoie delta, p, longueur des blocs."""
    n = len(a)
    if n != len(b) or n < 10:
        return None
    delta, z = _sharpe_diff_et_z(a, b)
    if delta is None:
        return None
    l = l or longueur_blocs([x - y for x, y in zip(a, b)])
    se = math.sqrt(variance_hac(z, l) / n)
    if se <= 0:
        return None
    t_obs = abs(delta) / se
    hasard = random.Random(graine)
    k = max(1, n // l)
    depassements = valides = 0
    for _ in range(tirages):
        idx = _tirage_circulaire(n, k * l, l, hasard)
        aa, bb = [a[i] for i in idx], [b[i] for i in idx]
        d_et, z_et = _sharpe_diff_et_z(aa, bb)
        if d_et is None:
            continue
        psi = sum(sum(z_et[j * l:(j + 1) * l]) ** 2 / l for j in range(k)) / k
        se_et = math.sqrt(psi / (k * l)) if psi > 0 else 0
        if se_et <= 0:
            continue
        valides += 1
        if abs(d_et - delta) / se_et >= t_obs:
            depassements += 1
    if not valides:
        return None
    return {"delta_sharpe": round(delta, 4), "p": (depassements + 1) / (valides + 1), "blocs": l, "tirages": valides}


# ---------- Newey-West avec la correction de Harvey et al. ----------

def _t_student_cdf(t, df):
    """Fonction de répartition de Student (bêta incomplète régularisée)."""
    x = df / (df + t * t)
    p = 0.5 * _beta_inc(df / 2, 0.5, x)
    return 1 - p if t > 0 else p


def _beta_inc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    ln = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(ln) * _fraction_continue(a, b, x) / a
    return 1 - math.exp(ln) * _fraction_continue(b, a, 1 - x) / b


def _fraction_continue(a, b, x, iterations=300, eps=1e-14):
    """Fraction continue de la bêta incomplète (méthode de Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, iterations + 1):
        m2 = 2 * m
        delta = 1.0
        for aa in (m * (b - m) * x / ((qam + m2) * (a + m2)), -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1 + aa * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + aa / c
            c = c if abs(c) > tiny else tiny
            delta = d * c
            h *= delta
        if abs(delta - 1) < eps:
            break
    return h


def newey_west(a, b):
    """t sur la différence quotidienne a − b, variance de Newey-West, correction de Harvey et al. (h = 1)."""
    d = [x - y for x, y in zip(a, b)]
    n = len(d)
    if n < 10:
        return None
    retards = int(4 * (n / 100) ** (2 / 9))
    v = variance_hac(d, retards)
    if v <= 0:
        return None
    t = moyenne(d) / math.sqrt(v / n) * math.sqrt((n - 1) / n)
    p = 2 * (1 - _t_student_cdf(abs(t), n - 1))
    return {"ecart_moyen_jour": moyenne(d), "t": round(t, 3), "p": p, "retards": retards}


def comparer_a_reference(bot, ref, jours_min=180, alpha=0.05, tirages=2000):
    """« mieux / pas de différence prouvée / moins bien » : seulement si les DEUX tests sont d'accord."""
    lw, nw = ledoit_wolf(bot, ref, tirages=tirages), newey_west(bot, ref)
    verdict = "pas de différence prouvée"
    if lw and nw and lw["p"] < alpha and nw["p"] < alpha:
        if lw["delta_sharpe"] > 0 and nw["t"] > 0:
            verdict = "mieux"
        elif lw["delta_sharpe"] < 0 and nw["t"] < 0:
            verdict = "moins bien"
    indicatif = len(bot) < jours_min
    return {"verdict": verdict, "indicatif": indicatif, "ledoit_wolf": lw, "newey_west": nw, "jours": len(bot),
            "explication": ("Indicatif : moins de 180 jours. « Pas de différence prouvée » est NORMAL pendant des mois, "
                            "même pour un bon système." if indicatif else "")}


# ---------- direction : Pesaran-Timmermann ----------

def pesaran_timmermann(prevu, reel):
    """Les prévisions de direction battent-elles le hasard, compte tenu de la tendance de fond ? p unilatéral."""
    n = len(prevu)
    if n < 10 or n != len(reel):
        return None
    p = sum(1 for x, y in zip(prevu, reel) if bool(x) == bool(y)) / n
    px, py = sum(map(bool, prevu)) / n, sum(map(bool, reel)) / n
    p_et = py * px + (1 - py) * (1 - px)
    v_p = p_et * (1 - p_et) / n
    v_pet = ((2 * py - 1) ** 2 * px * (1 - px) / n + (2 * px - 1) ** 2 * py * (1 - py) / n
             + 4 * py * px * (1 - py) * (1 - px) / n ** 2)
    if v_p - v_pet <= 0:
        return None
    stat = (p - p_et) / math.sqrt(v_p - v_pet)
    return {"taux": round(p, 3), "attendu_au_hasard": round(p_et, 3), "stat": round(stat, 3), "p": 1 - phi(stat)}


def brier(probas, resultats):
    """Score de Brier (0 = parfait, 0,25 = pile ou face)."""
    paires = [(float(p), 1.0 if r else 0.0) for p, r in zip(probas, resultats) if p is not None]
    return round(sum((p - r) ** 2 for p, r in paires) / len(paires), 4) if paires else None
