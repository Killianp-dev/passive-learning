"""Couleur et format des cartes. Partagé entre le générateur et l'application : bibliothèque standard seulement.

Le dessin d'origine est magenta, en 3840×2160. Une autre teinte décale chaque couleur de référence dans
l'espace OKLCH : la luminosité ne bouge pas, donc les contrastes et la lisibilité non plus.
"""

from __future__ import annotations

import math
import os

REF_W, REF_H = 3840, 2160
REF_ACCENT = "#C24AAD"
RATIO_MIN, RATIO_MAX = 4 / 3, 2.39  # au-delà, la carte est centrée sur le fond au lieu d'être redessinée
PLANISPHERES = {"monde", "fuseaux-horaires"}  # 360° de large, pas plus : jamais élargis
GRIS = 0.5  # en dessous de cette vivacité, les pays se distinguent aussi par leur luminosité


# --- OKLCH -----------------------------------------------------------------

def _lin(v):
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _srgb(v):
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def vers_oklch(rgb):
    """(r, v, b) entre 0 et 1 → (luminosité, vivacité, teinte en degrés)."""
    r, g, b = (_lin(v) for v in rgb)
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360)


def _oklch_lineaire(L, c, h):
    a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def depuis_oklch(L, c, h):
    """Retour en (r, v, b). Une couleur impossible à l'écran perd de la vivacité, pas de la luminosité."""
    def tient(k):
        return all(-1e-4 <= v <= 1 + 1e-4 for v in _oklch_lineaire(L, k, h))

    if not tient(c):
        bas, haut = 0.0, c
        for _ in range(24):
            milieu = (bas + haut) / 2
            bas, haut = (milieu, haut) if tient(milieu) else (bas, milieu)
        c = bas
    return tuple(_srgb(min(1.0, max(0.0, v))) for v in _oklch_lineaire(L, c, h))


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(round(v * 255) for v in rgb)


def _rgb(hexa):
    return tuple(int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5))


_, REF_VIVACITE, REF_TEINTE = vers_oklch(_rgb(REF_ACCENT))


# --- Couleur ---------------------------------------------------------------

def lire_couleur(texte):
    """« 250:0.9 » → (250.0, 0.9) ; vide ou « origine » → None (magenta d'origine)."""
    if not texte or texte == "origine":
        return None
    teinte, vivacite = texte.split(":")
    return float(teinte) % 360, float(vivacite)


def recolorer(hexa, couleur):
    """Couleur de référence (#RRVVBB ou #RRVVBBAA) → la même, dans la teinte demandée."""
    if couleur is None:
        return hexa
    L, c, h = vers_oklch(_rgb(hexa))
    return _hex(depuis_oklch(L, c * couleur[1], h + couleur[0] - REF_TEINTE)) + hexa[7:]


def recolorer_pays(teintes, couleur):
    """Idem pour une série de pays voisins. Sans vivacité, seule la luminosité peut les séparer : on l'étale."""
    if couleur is None:
        return list(teintes)
    out = []
    ordre = sorted(range(len(teintes)), key=lambda i: vers_oklch(_rgb(teintes[i]))[0])
    poids = max(0.0, 1 - couleur[1] / GRIS)
    for i, hexa in enumerate(teintes):
        L, c, h = vers_oklch(_rgb(hexa))
        etale = 0.27 + 0.29 * ordre.index(i) / max(1, len(teintes) - 1)
        L += (etale - L) * poids
        out.append(_hex(depuis_oklch(L, c * couleur[1], h + couleur[0] - REF_TEINTE)))
    return out


# --- Format ----------------------------------------------------------------

def taille(ratio):
    """Dimensions de dessin pour un écran de ce rapport : on ajoute de la place, on n'en retire jamais."""
    ratio = min(RATIO_MAX, max(RATIO_MIN, ratio))
    if ratio >= REF_W / REF_H:
        return 2 * round(REF_H * ratio / 2), REF_H
    return REF_W, 2 * round(REF_W / ratio / 2)


def place_widget(w=REF_W, h=REF_H):
    """Zone de la carte laissée libre pour le widget : (x, y, largeur, hauteur), en parts, origine en bas."""
    if (w, h) == (REF_W, REF_H):
        return 0.6135, 0.9405, 0.1765, 0.0525
    large, haut, marge = 0.1765 * REF_W / w, 0.0525 * REF_H / h, 0.007 * REF_H / h
    return 0.79 - large, 1 - marge - haut, large, haut


# --- Réglages reçus par le générateur --------------------------------------

COULEUR = lire_couleur(os.environ.get("PL_TEINTE", ""))
W, H = (int(v) for v in os.environ.get("PL_FORMAT", f"{REF_W}x{REF_H}").split("x"))


def C(hexa):
    return recolorer(hexa, COULEUR)


def C01(rgb):
    """Comme C, pour un triplet entre 0 et 1."""
    if COULEUR is None:
        return rgb
    L, c, h = vers_oklch(rgb)
    return depuis_oklch(L, c * COULEUR[1], h + COULEUR[0] - REF_TEINTE)


def pays(teintes):
    return recolorer_pays(teintes, COULEUR)
