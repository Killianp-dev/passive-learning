#!/usr/bin/python3
"""Prépare cartes/_data à partir des archives de Natural Earth.

  outils/alleger_donnees.py <dossier des archives décompressées> <dossier de sortie>

Le dossier d'entrée contient un sous-dossier par couche, comme les archives de https://www.naturalearthdata.com/downloads/.
On garde les couches et les colonnes que le générateur nomme, rien d'autre : 190 Mo deviennent une trentaine.
Aucune géométrie n'est simplifiée, les cartes obtenues sont les mêmes.
"""

import re
import sys
from pathlib import Path

import pyogrio
from PIL import Image

CARTES = Path(__file__).resolve().parents[1] / "cartes"


def main() -> None:
    entree, sortie = Path(sys.argv[1]), Path(sys.argv[2])
    sortie.mkdir(parents=True, exist_ok=True)
    source = "".join((CARTES / f).read_text(encoding="utf-8") for f in ("generate_cartes.py", "_gen/engine.py"))
    mots = {m.upper() for m in re.findall(r"""["'](\w+)["']""", source)}
    for couche in sorted(set(re.findall(r'"(ne_\d+m_\w+)"', source))):
        colonnes = [c for c in pyogrio.read_info(entree / couche)["fields"] if c.upper() in mots]
        donnees = pyogrio.read_dataframe(entree / couche, columns=colonnes)
        fichier = sortie / f"{couche}.gpkg"
        fichier.unlink(missing_ok=True)
        pyogrio.write_dataframe(donnees, fichier, driver="GPKG", layer_options={"SPATIAL_INDEX": "NO"})
        print(f"{couche} : {len(donnees)} objets, {len(colonnes)} colonnes, {fichier.stat().st_size / 1e6:.1f} Mo")
    Image.MAX_IMAGE_PIXELS = None
    relief = sortie / "GRAY_50M_SR_W.tif"
    with Image.open(entree / "GRAY_50M_SR_W" / "GRAY_50M_SR_W.tif") as image:
        image.save(relief, compression="tiff_adobe_deflate", tiffinfo={317: 2})  # 317 : prédicteur, sans perte
    print(f"relief : {relief.stat().st_size / 1e6:.1f} Mo")


if __name__ == "__main__":
    main()
