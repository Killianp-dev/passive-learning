"""Couleurs proposées pour les cartes.

Une couleur s'écrit « teinte:vivacité » (OKLCH), ou « origine » pour le magenta des cartes livrées.
Les valeurs sont arrondies : deux fonds proches partagent ainsi les mêmes cartes déjà dessinées.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image

from _gen import theme

ORIGINE = "origine"
PAS = 10  # degrés
VIVACITES = (0.12, 0.5, 0.75, 1.0)
GRIS = f"250:{VIVACITES[0]}"
ECART = 35  # degrés entre deux pastilles
REF_L = 0.6


def arrondir(teinte: float, vivacite: float) -> str:
    vivacite = min(VIVACITES, key=lambda v: abs(v - vivacite))
    if vivacite == VIVACITES[0]:
        return GRIS
    if vivacite >= 0.75 and abs((teinte - theme.REF_TEINTE + 180) % 360 - 180) <= PAS:
        return ORIGINE
    return f"{round(teinte / PAS) * PAS % 360}:{vivacite}"


def depuis_rgb(rgb) -> str:
    _, c, h = theme.vers_oklch(rgb)
    return arrondir(h, c / theme.REF_VIVACITE)


def apparence(couleur: str, reference: str = theme.REF_ACCENT) -> str:
    """Couleur réellement obtenue sur les cartes, en #RRVVBB."""
    return theme.recolorer(reference, theme.lire_couleur(couleur))


# Mode « Singlescreen » : le tour des teintes, le magenta d'origine en premier, le gris en dernier.
AU_CHOIX = [ORIGINE, *(f"{h}:1.0" for h in (0, 30, 60, 90, 140, 180, 220, 250, 280, 310)), GRIS]


def extraire(image: Path, combien: int = 5) -> list[str]:
    """Couleurs d'un fond, la dominante en premier."""
    with Image.open(image) as source:
        source.draft("RGB", (256, 256))  # JPEG : décodage réduit, bien plus rapide
        petit = source.convert("RGB")
    petit.thumbnail((96, 96))
    donnees = petit.tobytes()
    poids, vives = [0.0] * 36, [[] for _ in range(36)]
    total = 0
    for i in range(0, len(donnees), 3):
        L, c, h = theme.vers_oklch([v / 255 for v in donnees[i:i + 3]])
        total += 1
        if c > 0.03 and L > 0.15:
            case = int(h / 10) % 36
            poids[case] += c * min(1.0, L / 0.4)  # une ombre compte moins qu'une couleur franche
            # Une couleur sombre ne peut pas être très vive : on la juge à la luminosité des cartes.
            vives[case].append(c * max(1.0, REF_L / max(L, 0.25)))
    somme = sum(poids)
    if somme / total < 0.004:
        return [GRIS, ORIGINE]
    lisse = [0.5 * poids[i - 1] + poids[i] + 0.5 * poids[(i + 1) % 36] for i in range(36)]
    choix, trouvees = [], []
    for case in sorted(range(36), key=lambda i: -lisse[i]):
        voisines = [(case + d) % 36 for d in (-1, 0, 1)]
        masse = sum(poids[v] for v in voisines)
        if masse < 0.03 * somme or len(choix) == combien:
            break
        if any(abs((case - autre + 18) % 36 - 18) * 10 < ECART for autre in choix):
            continue
        x = sum(poids[v] * math.cos(math.radians(v * 10 + 5)) for v in voisines)
        y = sum(poids[v] * math.sin(math.radians(v * 10 + 5)) for v in voisines)
        tri = sorted(c for v in voisines for c in vives[v])
        couleur = arrondir(math.degrees(math.atan2(y, x)) % 360, tri[int(0.8 * (len(tri) - 1))] / theme.REF_VIVACITE)
        choix.append(case)
        if couleur not in trouvees:
            trouvees.append(couleur)
    return trouvees or [GRIS]


def voulue(cfg: dict, seul: bool) -> str:
    """Couleur des cartes selon les réglages et le mode."""
    if seul:
        couleur = cfg["couleur_seul"]
    elif not cfg["fond"]:
        return ORIGINE
    else:
        couleur = cfg["couleurs_fonds"].get(cfg["fond"])
        if not couleur:
            try:
                couleur = extraire(Path(cfg["fond"]))[0]
            except OSError:
                return ORIGINE
    try:
        theme.lire_couleur(couleur)
    except ValueError:
        return ORIGINE
    return couleur
