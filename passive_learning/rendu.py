"""Cartes redessinées dans la couleur et le format voulus, en arrière-plan.

Un « jeu » est un dossier de cartes pour une couleur et un format. Le jeu d'origine (magenta, 16:9) est livré
dans cartes/ ; les autres sont dessinés à la demande dans le cache, et les plus anciens effacés.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from _gen import theme

from . import CARTES, config, couleurs

SERVICE = "passive-learning-render.service"
JEUX = config.CACHE / "cartes"
REFERENCE = f"{theme.REF_W}x{theme.REF_H}"
BANDES = 0.04  # part d'écran perdue en bandes en dessous de laquelle la carte 16:9 suffit
GARDES = 6  # jeux conservés, celui à l'écran compris
MEMOIRE = 3_000_000  # Ko par dessinateur (mesuré : 2,4 Go au plus)


def format_pour(largeur: float, hauteur: float) -> str:
    ratio, ref = largeur / hauteur, theme.REF_W / theme.REF_H
    if 1 - min(ratio / ref, ref / ratio) <= BANDES:
        return REFERENCE
    return "%dx%d" % theme.taille(ratio)


@functools.cache
def _empreinte() -> str:
    """Change quand le générateur ou ses données changent : les jeux dessinés avant sont alors périmés."""
    somme = hashlib.sha256()
    for fichier in (CARTES / "generate_cartes.py", CARTES / "_gen/engine.py", CARTES / "_gen/theme.py",
                    *sorted((CARTES / "_data").glob("**/*.csv"))):
        somme.update(fichier.read_bytes())
    return somme.hexdigest()[:8]


def dossier(couleur: str, format_: str) -> Path:
    if couleur == couleurs.ORIGINE and format_ == REFERENCE:
        return CARTES
    return JEUX / f"{couleur.replace(':', '-')}-{format_}-{_empreinte()}"


def chemin(carte: str, couleur: str, format_: str) -> Path:
    """Fichier d'une carte. Un planisphère ne s'élargit pas : sur un écran très large, il reste en 16:9."""
    l, h = (int(v) for v in format_.split("x"))
    if carte in theme.PLANISPHERES and l / h > theme.REF_W / theme.REF_H:
        format_ = REFERENCE
    return dossier(couleur, format_) / f"{carte}.png"


def trouver(carte: str, couleur: str, format_: str) -> tuple[Path, str] | None:
    """Carte voulue, ou la plus proche déjà dessinée, avec sa couleur réelle."""
    for c, f in ((couleur, format_), (couleur, REFERENCE), (couleurs.ORIGINE, format_), (couleurs.ORIGINE, REFERENCE)):
        fichier = chemin(carte, c, f)
        if fichier.is_file():
            return fichier, c
    return None


def manquantes(cartes: list[str], couleur: str, format_: str) -> list[str]:
    return [c for c in cartes if not chemin(c, couleur, format_).is_file()]


def _systemctl(*args: str) -> None:
    subprocess.run(["systemctl", "--user", *args], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def demander(couleur: str, format_: str) -> None:
    """Lance le dessin, ou le redirige s'il travaillait pour une autre couleur."""
    en_cours = config.lire_json(config.ETAT / "rendu.json", {})
    change = en_cours.get("jeu") != dossier(couleur, format_).name
    _systemctl("reset-failed", SERVICE)
    _systemctl("restart" if change else "start", "--no-block", SERVICE)


# --- Dans le service -------------------------------------------------------

def _dessinateurs() -> int:
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            libre = next(int(ligne.split()[1]) for ligne in f if ligne.startswith("MemAvailable"))
    except (OSError, StopIteration):
        libre = MEMOIRE
    return max(1, min(4, (os.cpu_count() or 2) // 2, libre // MEMOIRE))


def _dessiner(cartes: list[str], couleur: str, sortie: Path) -> subprocess.Popen:
    format_ = REFERENCE if sortie == CARTES else sortie.name.split("-")[-2]
    env = os.environ | {
        "PL_TEINTE": "" if couleur == couleurs.ORIGINE else couleur, "PL_FORMAT": format_,
        "PL_SORTIE": str(sortie), "MPLCONFIGDIR": str(config.CACHE / "matplotlib"),
        "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "2",
    }
    python = os.environ.get("PL_PYTHON", sys.executable)
    return subprocess.Popen([python, str(CARTES / "generate_cartes.py"), *cartes], env=env, stdout=subprocess.DEVNULL)


def _nettoyer(garder: set[Path]) -> None:
    """Efface les jeux périmés ou trop anciens, et les restes d'un dessin interrompu."""
    jeux = sorted((d for d in JEUX.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)
    valables = [d for d in jeux if d.name.endswith(_empreinte())]
    for d in set(jeux) - set(valables[:GARDES]) - garder:
        shutil.rmtree(d, ignore_errors=True)
    for brouillon in (b for d in garder for b in d.glob(".*.png.*")):
        brouillon.unlink(missing_ok=True)


def principal() -> int:
    from . import rotation

    affiche = config.composition()
    couleur, format_ = affiche.get("couleur_voulue"), affiche.get("format_voulu")
    if not couleur or not format_:
        return 0
    cfg = config.lire()
    jeux = {chemin(c, couleur, format_).parent for c in cfg["ordre"]} - {CARTES}
    if not jeux:
        return 0
    for jeu in jeux:
        jeu.mkdir(parents=True, exist_ok=True)
        os.utime(jeu)
    _nettoyer(jeux)
    config.ecrire(config.ETAT / "rendu.json", json.dumps({"jeu": dossier(couleur, format_).name}))

    # La carte à l'écran d'abord, puis dans l'ordre où la rotation les montrera, masquées en dernier.
    ordre = config.actives(cfg)
    depart = ordre.index(affiche["carte"]) if affiche.get("carte") in ordre else 0
    ordre = ordre[depart:] + ordre[:depart]
    ordre += [c for c in cfg["ordre"] if c not in ordre]
    reste = manquantes(ordre, couleur, format_)
    if affiche.get("carte") in reste:
        carte = affiche["carte"]
        reste.remove(carte)
        _dessiner([carte], couleur, chemin(carte, couleur, format_).parent).wait()
        rotation.appliquer()

    # Charger les données prend la moitié du temps : chaque dessinateur reçoit donc plusieurs cartes.
    n = _dessinateurs()
    lots = []
    for jeu in sorted({chemin(c, couleur, format_).parent for c in reste}):
        ici = [c for c in reste if chemin(c, couleur, format_).parent == jeu]
        lots += [(ici[i::n], jeu) for i in range(n) if ici[i::n]]
    travaux: list[subprocess.Popen] = []
    while lots or any(t.poll() is None for t in travaux):
        while lots and sum(t.poll() is None for t in travaux) < n:
            cartes, jeu = lots.pop(0)
            travaux.append(_dessiner(cartes, couleur, jeu))
        time.sleep(0.5)
    if manquantes(ordre, couleur, format_):
        print("Des cartes n'ont pas pu être dessinées ; les cartes d'origine les remplacent.", file=sys.stderr)
        return 1
    return 0
