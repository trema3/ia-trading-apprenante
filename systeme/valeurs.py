"""Lecture prudente des nombres écrits par les IA.

Les modèles écrivent parfois « 73 000 », « 73,000.5 », « 0,85 », « 85 % » ou même « élevée ».
Ces fonctions renvoient un nombre propre, ou None quand il n'y a rien de sûr à lire : le code qui
les appelle choisit alors l'option prudente (pas de signal, valeur par défaut corrigée...).
"""
import math
import re

_NETTOYAGE = re.compile(r"[\s  $€£¥≈~]|usdt|usd|btc", re.I)


def nombre(x, defaut=None):
    """'73 000' -> 73000.0 ; '73,000.5' -> 73000.5 ; '0,85' -> 0.85 ; 'abc' -> defaut."""
    if isinstance(x, bool) or x is None:
        return defaut
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else defaut
    if not isinstance(x, str):
        return defaut
    s = _NETTOYAGE.sub("", x.strip())
    s = s.replace("'", "")
    if not s:
        return defaut
    if "," in s and "." in s:
        # le dernier séparateur est la virgule décimale : 73.000,5 ou 73,000.5
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        entier, _, decimales = s.rpartition(",")
        # « 73,000 » (séparateur de milliers anglais) contre « 0,85 » (décimale française)
        if len(decimales) == 3 and entier.replace(",", "").lstrip("-").isdigit() and entier.lstrip("-") not in ("", "0"):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        m = re.fullmatch(r"(-?\d+(?:\.\d+)?)%?", s)
        if not m:
            return defaut
        v = float(m.group(1))
    return v if math.isfinite(v) else defaut


def confiance(x):
    """Confiance entre 0 et 1, ou None. Accepte 0.7, '0,7', '70 %', 70 (pour cent)."""
    if isinstance(x, str) and "%" in x:
        v = nombre(x.replace("%", ""))
        return None if v is None or not 0 <= v <= 100 else round(v / 100, 4)
    v = nombre(x)
    if v is None or v < 0:
        return None
    if v <= 1:
        return round(v, 4)
    if v <= 100:  # « 85 » veut dire 85 %
        return round(v / 100, 4)
    return None


def liste_de_textes(x, maxi=12):
    """Une liste de phrases propres, quoi que le modèle ait renvoyé (texte, liste, dicts...)."""
    if x is None:
        return []
    if isinstance(x, str):
        return [x.strip()] if x.strip() else []
    if isinstance(x, dict):
        x = [x]
    sortie = []
    for el in x if isinstance(x, list) else [x]:
        if isinstance(el, dict):
            el = " — ".join(str(v) for v in el.values() if v not in (None, ""))
        el = str(el).strip()
        if el:
            sortie.append(el)
    return sortie[:maxi]


def decision(x):
    """'Achat', 'acheter', 'BUY' -> 'ACHAT' ; 'sortir', 'SELL' -> 'SORTIR' ; le reste -> 'ATTENDRE'."""
    t = str(x or "").strip().upper()
    t = t.replace("É", "E").replace("È", "E")
    if t.startswith(("ACHAT", "ACHET", "BUY", "LONG")):
        return "ACHAT"
    if t.startswith(("SORT", "SELL", "VEND", "EXIT")):
        return "SORTIR"
    return "ATTENDRE"


def decision_reconnue(x):
    t = str(x or "").strip().upper().replace("É", "E")
    return t.startswith(("ACHAT", "ACHET", "BUY", "LONG", "SORT", "SELL", "VEND", "EXIT", "ATTEN", "WAIT", "HOLD", "NEUTR"))
