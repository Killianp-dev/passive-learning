"""Emplacements et réglages."""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import CARTES

APP_ID = "fr.killianp_dev.PassiveLearning"
NOM = "Passive Learning"


def _xdg(variable: str, defaut: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / defaut) / "passive-learning"


CONFIG = _xdg("XDG_CONFIG_HOME", ".config") / "config.json"
ETAT = _xdg("XDG_STATE_HOME", ".local/state")
CACHE = _xdg("XDG_CACHE_HOME", ".cache")
FONDS_LOCAUX = _xdg("XDG_DATA_HOME", ".local/share") / "fonds"  # complète la collection livrée, sur ce PC seulement
COMPOSITION = ETAT / "composition.json"  # ce qui est à l'écran : écrit par la rotation, lu par la fenêtre et le widget
DEMANDE = ETAT / "demande"  # carte choisie à la main, pour la prochaine exécution de la rotation
PAUSE = ETAT / "pause"  # lu aussi par le timer (ConditionPathExists)
FOND_AVANT = ETAT / "fond-avant"  # fond d'écran d'origine ; présent tant que l'application est en route
POSITION = ETAT / "position-widget.json"

ORDRE = [
    "amerique-du-nord", "amerique-du-sud", "europe", "afrique", "asie", "oceanie", "moyen-orient", "monde",
    "petits-etats", "france", "france-fleuves-villes", "fuseaux-horaires", "coordonnees-gps",
]
NOMS = {
    "amerique-du-nord": "Amérique du Nord",
    "amerique-du-sud": "Amérique du Sud",
    "oceanie": "Océanie",
    "moyen-orient": "Moyen-Orient",
    "coordonnees-gps": "Coordonnées GPS",
    "france": "France : régions",
    "france-fleuves-villes": "France : fleuves et villes",
    "petits-etats": "Petits États et îles",
}
DEFAUT = {
    "disposition": "dual",  # « single » : des cartes sur tous les écrans, même s'il y en a plusieurs
    "fond": "",  # image des écrans sans carte
    "dossier_fonds": "",
    "mode_fond": "fit_blur",  # ou « zoom »
    "couleurs_fonds": {},  # fond → couleur choisie à la main ; sinon la dominante
    "couleur_seul": "origine",  # couleur des cartes en mode « Singlescreen »
    "ecran_cartes": "",  # identifiant de l'écran ; vide : le plus à droite
    "minutes": 20,
    "ordre": ORDRE,
    "masquees": [],
}


def nom(carte: str) -> str:
    return NOMS.get(carte, carte.replace("-", " ").capitalize())


def ecrire(chemin: Path, texte: str) -> None:
    """Écriture d'un bloc : un lecteur voit l'ancien fichier ou le nouveau, jamais la moitié."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    brouillon = chemin.with_name(f"{chemin.name}.{os.getpid()}.tmp")
    brouillon.write_text(texte, encoding="utf-8")
    os.replace(brouillon, chemin)


def lire_json(chemin: Path, defaut):
    try:
        valeur = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut
    return valeur if isinstance(valeur, type(defaut)) else defaut


def lire() -> dict:
    lus = lire_json(CONFIG, {})
    cfg = {cle: lus[cle] if isinstance(lus.get(cle), type(defaut)) else defaut for cle, defaut in DEFAUT.items()}
    # Une carte ajoutée au générateur apparaît d'elle-même ; une carte supprimée disparaît.
    connues = {f.stem for f in CARTES.glob("*.png")} or set(ORDRE)
    cfg["ordre"] = [c for c in cfg["ordre"] if c in connues]
    cfg["ordre"] += sorted(connues - set(cfg["ordre"]))
    cfg["minutes"] = min(240, max(1, cfg["minutes"]))
    return cfg


def modifier(**changements) -> dict:
    cfg = lire() | changements
    ecrire(CONFIG, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    return cfg


def seul(cfg: dict, nombre_ecrans: int) -> bool:
    """Mode « Singlescreen » : imposé par un écran unique, ou choisi dans la fenêtre."""
    return nombre_ecrans < 2 or cfg["disposition"] == "single"


def actives(cfg: dict) -> list[str]:
    return [c for c in cfg["ordre"] if c not in cfg["masquees"]] or cfg["ordre"]


def composition() -> dict:
    return lire_json(COMPOSITION, {})
