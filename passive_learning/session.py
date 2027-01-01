"""Mise en route et arrêt pour la personne connectée. Rien ne change sur son bureau avant qu'elle le demande.

Le paquet pose les mêmes fichiers pour tout le monde ; ici, on active le timer et le widget dans une session, après
avoir noté le fond d'écran en place. L'arrêt remet ce fond, sauf si un autre a été choisi entre-temps.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from gi.repository import Gio, GLib
from PIL import Image

from . import config, ecrans, fond, pilote, rendu, rotation

WIDGET = "passive-learning-widget.service"
CLES = ("picture-uri", "picture-uri-dark", "picture-options")


class Echec(RuntimeError):
    """Message à montrer tel quel."""


def active() -> bool:
    return config.FOND_AVANT.exists()


def _systemctl(*args: str) -> bool:
    return subprocess.run(["systemctl", "--user", *args], check=False).returncode == 0


def _image_du_bureau(bureau: Gio.Settings) -> str:
    """Image en place, si c'est un fichier que Pillow sait lire : elle habillera les écrans sans carte."""
    sombre = Gio.Settings.new("org.gnome.desktop.interface").get_string("color-scheme") == "prefer-dark"
    fichier = Gio.File.new_for_uri(bureau.get_string("picture-uri-dark" if sombre else "picture-uri")).get_path()
    if not fichier or bureau.get_string("picture-options") == "none" or Path(fichier).parent == config.CACHE:
        return ""
    try:
        with Image.open(fichier) as image:
            image.load()
    except Exception as err:  # diaporama XML, format inconnu, fichier abîmé
        print(f"Fond actuel non repris : {fichier} ({err})", file=sys.stderr)
        return ""
    return fichier


def activer() -> None:
    try:
        ecrans.lire()
        bureau = fond.reglages()
    except (GLib.Error, RuntimeError) as err:
        raise Echec("Passive Learning a besoin du bureau GNOME, celui d'Ubuntu par défaut.") from err
    nouveau = not active()
    if nouveau:
        if not config.lire()["fond"]:
            config.modifier(fond=_image_du_bureau(bureau))
        config.ecrire(config.FOND_AVANT, "".join(f"{cle} {bureau.get_value(cle).print_(True)}\n" for cle in CLES))
    try:
        rotation.appliquer()
        pilote.regler_intervalle(config.lire()["minutes"])
        if not (_systemctl("enable", pilote.TIMER, WIDGET) and _systemctl("start", pilote.TIMER)
                and _systemctl("restart", WIDGET)):
            raise Echec("La rotation n'a pas pu démarrer. Détails : journalctl --user -u 'passive-learning-*'")
    except BaseException:
        if nouveau:
            desactiver()
        raise


def desactiver() -> None:
    _systemctl("disable", "--now", pilote.TIMER, WIDGET)
    _systemctl("stop", pilote.SERVICE, rendu.SERVICE)
    if not active():
        return
    bureau = fond.reglages()
    en_place = Gio.File.new_for_uri(bureau.get_string("picture-uri")).get_path()
    if en_place and Path(en_place).parent == config.CACHE:
        for ligne in config.FOND_AVANT.read_text(encoding="utf-8").splitlines():
            cle, _, valeur = ligne.partition(" ")
            if cle in CLES:
                bureau.set_value(cle, GLib.Variant.parse(GLib.VariantType.new("s"), valeur, None, None))
        Gio.Settings.sync()
    config.FOND_AVANT.unlink()
