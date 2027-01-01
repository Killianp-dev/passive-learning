#!/usr/bin/python3
"""Dessine les 4 paysages maison livrés dans fonds/ (3840 × 2160). Demande python3-numpy et python3-pil.

  outils/dessiner_paysages.py [dossier]    fonds/ par défaut
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

W, H = 3840, 2160
X = np.arange(W) / W

# haut, bas : ciel ; pres : plan le plus proche ; graine : tirage du relief. Le reste est facultatif (voir paysage()).
PAYSAGES = {
    "collines-bleues": dict(haut=(22, 58, 120), bas=(120, 190, 225), pres=(8, 22, 48), graine=3),
    "crepuscule-magenta": dict(haut=(40, 12, 62), bas=(232, 84, 150), pres=(26, 4, 34), graine=33, relief="pics",
                               astre=(.56, .46, 300), depart=.58),
    "dunes-du-soir": dict(haut=(84, 34, 74), bas=(246, 150, 84), pres=(48, 14, 30), graine=8),
    "nuit-etoilee": dict(haut=(8, 12, 44), bas=(66, 84, 168), pres=(4, 6, 24), graine=26, relief="pics", astre=(.74, .24, 95),
                         croissant=True, etoiles=1300, depart=.56, bois=True),
}


def crete(relief, k, hasard):
    """Ligne d'un plan, autour de 0 et en part de la hauteur ; k = 0 pour le plus lointain."""
    if relief == "collines":
        return sum(np.sin(X * 2 * np.pi * f * (1 + .15 * k) + hasard.uniform(0, 7)) * a
                   for f, a in ((1.3, .05), (2.9, .028), (6.1, .012), (13, .004)))
    points, hauteur = hasard.uniform(-.07, .07, 7), .055  # pics : ligne brisée, affinée de proche en proche
    for _ in range(7):
        milieux = (points[1:] + points[:-1]) / 2 + hasard.normal(0, hauteur, len(points) - 1)
        points = np.insert(points, np.arange(1, len(points)), milieux)
        hauteur *= .47
    return np.interp(X, np.linspace(0, 1, len(points)), points)


def sapins(sol, hasard, taille):
    """Abaisse la ligne du sol (donc monte le plan) là où se dresse un sapin."""
    ligne, x = sol.copy(), np.arange(W)
    place = hasard.uniform(0, 40)
    while place < W:
        if hasard.random() < .82:
            haut = taille * hasard.uniform(.55, 1.15)
            pente = np.abs(x - place) / (haut * .21)
            branche = 1 - pente + .07 * (np.floor(pente * 6) % 2)
            ligne = np.where(pente < 1, np.minimum(ligne, sol[int(place)] - haut * branche), ligne)
        place += taille * hasard.uniform(.16, .5)
    return ligne


def paysage(haut, bas, pres, graine, relief="collines", astre=(.68, .40, 150), croissant=False, etoiles=0, depart=.50, bois=False) -> Image.Image:
    """astre : position et rayon ; depart : hauteur du plan le plus lointain ; bois : des sapins au premier plan."""
    hasard = np.random.default_rng(graine)
    haut, bas, pres = map(np.array, (haut, bas, pres))
    y = np.linspace(0, 1, H)[:, None, None]
    image = np.repeat(haut * (1 - y) + bas * y, W, 1)
    colonnes, lignes = np.meshgrid(np.arange(W), np.arange(H))
    if etoiles:
        ex, ey = hasard.integers(4, W - 4, etoiles), (hasard.beta(1, 1.7, etoiles) * H * .72).astype(int) + 4
        for cx, cy, eclat in zip(ex, ey, hasard.pareto(2.6, etoiles)):
            boite = (slice(max(0, cy - 8), cy + 9), slice(max(0, cx - 8), cx + 9))
            d = np.hypot(colonnes[boite] - cx, lignes[boite] - cy)
            image[boite] += (np.exp(-(d / (1 + min(3, eclat * 1.5))) ** 2) * (130 + 60 * min(1, eclat)))[..., None]
    ax, ay, rayon = astre
    distance = np.hypot(colonnes - W * ax, lignes - H * ay)
    image += (np.exp(-(distance / (520 * (rayon / 150) ** .5)) ** 2) * 70)[..., None]
    disque = distance < rayon
    if croissant:
        disque &= np.hypot(colonnes - W * ax - rayon * .46, lignes - H * ay + rayon * .22) > rayon * .88
    image[disque] = bas * .25 + np.array([255, 250, 240]) * .75
    for k in range(6):
        t = k / 5
        sol = H * (depart + .17 * (1 - depart) * k + crete(relief, k, hasard) * (1 - .3 * t))
        if bois and k == 5:
            sol = sapins(sol, hasard, 170)
        image[lignes > sol[None, :]] = (bas * (1 - t) * .75 + pres * (.25 + t * .75)) * .97
    image += hasard.normal(0, 1.2, image.shape[:2])[..., None]  # un grain léger évite les bandes dans les dégradés
    return Image.fromarray(np.clip(image, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.2))


def enregistrer(nom: str, sortie: Path) -> None:
    paysage(**PAYSAGES[nom]).save(sortie / f"{nom}.jpg", quality=92)


if __name__ == "__main__":
    sortie = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "fonds"
    sortie.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(3) as travailleurs:
        list(travailleurs.map(enregistrer, PAYSAGES, [sortie] * len(PAYSAGES)))
