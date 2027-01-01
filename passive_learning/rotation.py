"""Changement de carte : choisit la carte, compose l'image et la pose en fond d'écran."""

from __future__ import annotations

import contextlib
import fcntl
import json
import sys
from pathlib import Path

from _gen import theme
from PIL import Image

from . import config, couleurs, ecrans, fond, rendu


@contextlib.contextmanager
def _seul():
    """Une seule composition à la fois : timer, fenêtre, widget et rendu peuvent la demander ensemble."""
    config.ETAT.mkdir(parents=True, exist_ok=True)
    with open(config.ETAT / "verrou", "w", encoding="ascii") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        yield


def _prendre_demande() -> str | None:
    try:
        carte = config.DEMANDE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    config.DEMANDE.unlink(missing_ok=True)
    return carte or None


def suivante(actives: list[str], courante: str | None, ordre: list[str]) -> str:
    """Carte active qui suit, même si la carte affichée vient d'être masquée."""
    if courante not in ordre:
        return actives[0]
    i = ordre.index(courante)
    return next(c for c in ordre[i + 1:] + ordre[:i + 1] if c in actives)


def choisir(cfg: dict, courante: str | None, avancer: bool, demande: str | None) -> str:
    actives = config.actives(cfg)
    if demande in cfg["ordre"]:
        return demande
    if avancer or courante not in cfg["ordre"]:
        return suivante(actives, courante, cfg["ordre"])
    return courante


def appliquer(avancer: bool = False) -> dict:
    """Recompose le fond. Sans « avancer », garde la carte et reprend les réglages du moment."""
    with _seul():
        cfg = config.lire()
        avant = config.composition()
        tous = ecrans.lire()
        zones, signature = ecrans.mesurer()
        porteur = ecrans.ecran_des_cartes(tous, cfg["ecran_cartes"])
        seul = config.seul(cfg, len(tous))
        zone = zones.get(porteur.prise, fond.TOUT)

        couleur = couleurs.voulue(cfg, seul)
        format_ = rendu.format_pour(zone[2] * porteur.l, zone[3] * porteur.h)
        carte = choisir(cfg, avant.get("carte"), avancer, _prendre_demande() if avancer else None)
        trouvee = rendu.trouver(carte, couleur, format_)
        while trouvee is None:  # fichier absent : on passe à la suivante
            print(f"Carte introuvable : {carte}", file=sys.stderr)
            cfg["ordre"].remove(carte)
            if not cfg["ordre"]:
                raise RuntimeError("Aucune carte à afficher.")
            carte = choisir(cfg, None, True, None)
            trouvee = rendu.trouver(carte, couleur, format_)
        chemin, couleur_reelle = trouvee

        papier = Path(cfg["fond"]) if cfg["fond"] and not seul else None
        if papier and not papier.is_file():
            print(f"Fond introuvable : {papier}", file=sys.stderr)
            papier = None
        image, (x, y, l, h) = fond.composer(
            tous, porteur, chemin, papier, cfg["mode_fond"], zones,
            couleurs.apparence(couleur_reelle, "#08010A"), partout=seul)
        pose = fond.poser(image)
        apercu = config.CACHE / "apercu.jpg"
        brouillon = apercu.with_suffix(".tmp")
        if seul:  # la même carte partout : la montrer une fois suffit
            image = image.crop((porteur.x, porteur.y, porteur.x + porteur.l, porteur.y + porteur.h))
        image.thumbnail((1600, 900), Image.LANCZOS)
        image.save(brouillon, "JPEG", quality=88)
        brouillon.replace(apercu)

        with Image.open(chemin) as dessin:
            format_reel = list(dessin.size)
        etat = {
            "carte": carte, "couleur": couleur_reelle, "couleur_voulue": couleur, "format_voulu": format_,
            "format": format_reel, "image": str(pose), "signature": signature,
            "prise": porteur.prise, "ident": porteur.ident, "rang": tous.index(porteur),
            "rect": [x / porteur.l, y / porteur.h, l / porteur.l, h / porteur.h],  # place de la carte sur son écran
            "ecrans": [{"ident": e.ident, "nom": f"{e.nom} ({e.prise})"} for e in tous],
        }
        config.ecrire(config.COMPOSITION, json.dumps(etat, ensure_ascii=False, indent=1))
    if rendu.manquantes(cfg["ordre"], couleur, format_):
        rendu.demander(couleur, format_)
    print(f"{config.nom(carte)} : {chemin}")
    return etat
