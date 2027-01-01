"""Composition de l'image de fond : une seule image couvre tous les écrans."""

from __future__ import annotations

import time
from pathlib import Path

from gi.repository import Gio
from PIL import Image, ImageFilter, ImageOps

from . import config
from .ecrans import Ecran, toile

SCHEMA = "org.gnome.desktop.background"
TOUT = (0.0, 0.0, 1.0, 1.0)


def rect_carte(ecran: Ecran, zone, ratio: float) -> tuple[int, int, int, int]:
    """Plus grand rectangle de ce rapport dans la partie libre de l'écran : carte entière, jamais déformée."""
    zx, zy = round(zone[0] * ecran.l), round(zone[1] * ecran.h)
    zl, zh = round(zone[2] * ecran.l), round(zone[3] * ecran.h)
    l, h = (zl, round(zl / ratio)) if zl / zh <= ratio else (round(zh * ratio), zh)
    return zx + (zl - l) // 2, zy + (zh - h) // 2, max(1, l), max(1, h)


def _couvrir(image: Image.Image, l: int, h: int) -> Image.Image:
    return ImageOps.fit(image, (l, h), Image.LANCZOS)


def habiller(image: Image.Image, l: int, h: int, mode: str) -> Image.Image:
    """Fond d'un écran sans carte. « zoom » remplit en rognant ; « fit_blur » montre tout, sur un flou de l'image."""
    if mode == "zoom":
        return _couvrir(image, l, h)
    petit = _couvrir(image, max(1, l // 4), max(1, h // 4))  # flouter en petit : même rendu, bien plus rapide
    flou = petit.filter(ImageFilter.GaussianBlur(h / 54 / 4)).resize((l, h), Image.BILINEAR)
    entier = ImageOps.contain(image, (l, h), Image.LANCZOS)
    flou.paste(entier, ((l - entier.width) // 2, (h - entier.height) // 2))
    return flou


def ouvrir(chemin: Path) -> Image.Image:
    with Image.open(chemin) as source:
        return ImageOps.exif_transpose(source).convert("RGB")


def composer(ecrans: list[Ecran], porteur: Ecran, carte: Path, fond: Path | None, mode: str, zones: dict,
             teinte_fond: str, partout: bool = False):
    """Image complète, et place de la carte sur son écran. « partout » : la carte sur tous les écrans."""
    image = Image.new("RGB", toile(ecrans), teinte_fond)
    papier, place = None, (0, 0, porteur.l, porteur.h)
    dessin = ouvrir(carte)
    for ecran in ecrans:
        if ecran is porteur or partout:
            x, y, l, h = rect_carte(ecran, zones.get(ecran.prise, TOUT), dessin.width / dessin.height)
            image.paste(dessin.resize((l, h), Image.LANCZOS, reducing_gap=3.0), (ecran.x + x, ecran.y + y))
            if ecran is porteur:
                place = x, y, l, h
        elif fond:
            papier = papier or ouvrir(fond)
            image.paste(habiller(papier, ecran.l, ecran.h, mode), (ecran.x, ecran.y))
    return image, place


def reglages() -> Gio.Settings:
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup(SCHEMA, True) is None:
        raise RuntimeError("Passive Learning a besoin du bureau GNOME (Ubuntu).")
    return Gio.Settings.new(SCHEMA)


def poser(image: Image.Image) -> Path:
    """Enregistre l'image sous un nouveau nom (GNOME garde les anciennes en mémoire) et la met en fond."""
    bureau = reglages()
    config.CACHE.mkdir(parents=True, exist_ok=True)
    anciennes = sorted(config.CACHE.glob("fond-*.png"))
    chemin = config.CACHE / f"fond-{time.time_ns()}.png"
    image.save(chemin, compress_level=1)
    bureau.set_string("picture-options", "spanned")
    for cle in ("picture-uri", "picture-uri-dark"):
        bureau.set_string(cle, chemin.as_uri())
    Gio.Settings.sync()
    for ancienne in anciennes[:-1]:  # l'avant-dernière sert encore au fondu
        ancienne.unlink(missing_ok=True)
    return chemin
