"""Écrans branchés, tels que GNOME les dispose."""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass

from gi.repository import Gio, GLib


@dataclass(frozen=True)
class Ecran:
    ident: str  # stable d'une session à l'autre, contrairement au nom de la prise
    prise: str  # DP-1, HDMI-1, eDP-1…
    nom: str  # pour l'utilisateur
    x: int  # position et taille dans l'image à composer, en pixels
    y: int
    l: int
    h: int


def depuis_mutter(etat) -> list[Ecran]:
    """Réponse de GetCurrentState → écrans, de gauche à droite."""
    _, moniteurs, logiques, proprietes = etat
    modes = {}
    for (prise, *_rest), liste, infos in moniteurs:
        courant = next((m for m in liste if m[6].get("is-current")), None)
        if courant:
            modes[prise] = (courant[1], courant[2], infos.get("display-name") or prise)
    # Mode « logique » : GNOME place les écrans en unités déjà divisées par l'échelle.
    logique = proprietes.get("layout-mode", 1) == 1
    densite = max((lm[2] for lm in logiques), default=1.0) if logique else 1.0
    lus = []
    for x, y, echelle, rotation, _principal, branches, _ in logiques:
        prise, marque, modele, serie = branches[0]
        if prise not in modes:
            continue
        l, h, nom = modes[prise]
        if rotation % 2:  # quart de tour
            l, h = h, l
        k = densite / echelle if logique else 1.0
        lus.append((f"{marque} {modele} {serie}", prise, nom, round(x * densite), round(y * densite), round(l * k), round(h * k)))
    doublons = Counter(v[0] for v in lus)
    return sorted((Ecran(f"{v[0]} {v[1]}" if doublons[v[0]] > 1 else v[0], *v[1:]) for v in lus), key=lambda e: (e.x, e.y))


def lire() -> list[Ecran]:
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    etat = bus.call_sync(
        "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig",
        "GetCurrentState", None, None, Gio.DBusCallFlags.NONE, 5000,
    ).unpack()
    ecrans = depuis_mutter(etat)
    if not ecrans:
        raise RuntimeError("Aucun écran actif.")
    return ecrans


def ecran_des_cartes(ecrans: list[Ecran], voulu: str) -> Ecran:
    return next((e for e in ecrans if e.ident == voulu), ecrans[-1])


def toile(ecrans: list[Ecran]) -> tuple[int, int]:
    return max(e.x + e.l for e in ecrans), max(e.y + e.h for e in ecrans)


def gdk3():
    """GDK 3 par XWayland : seul moyen pour une application de connaître la place prise par la barre et le dock."""
    os.environ["GDK_BACKEND"] = "x11"
    import gi

    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk

    return Gdk


def zones_utiles(affichage) -> dict[str, tuple[float, float, float, float]]:
    """Prise → partie non couverte par la barre ou le dock, en parts de l'écran (x, y, largeur, hauteur)."""
    zones = {}
    for i in range(affichage.get_n_monitors()):
        moniteur = affichage.get_monitor(i)
        g, u = moniteur.get_geometry(), moniteur.get_workarea()
        if g.width and g.height and u.width and u.height:
            zones[moniteur.get_model() or str(i)] = tuple(
                round(v, 4) for v in ((u.x - g.x) / g.width, (u.y - g.y) / g.height, u.width / g.width, u.height / g.height))
    return zones


def signature(affichage) -> str:
    """Change dès qu'un écran est branché, débranché, redimensionné, ou que le dock bouge."""
    parts = []
    for i in range(affichage.get_n_monitors()):
        m = affichage.get_monitor(i)
        g, u = m.get_geometry(), m.get_workarea()
        parts.append(f"{m.get_model()}:{g.x},{g.y},{g.width},{g.height},{m.get_scale_factor()}:{u.x},{u.y},{u.width},{u.height}")
    return " ".join(sorted(parts))


def mesurer() -> tuple[dict, str]:
    """Zones utiles et signature ; sans XWayland, on fait comme si tout l'écran était libre."""
    try:
        affichage = gdk3().Display.get_default()
    except (ImportError, ValueError, GLib.Error):
        affichage = None
    return (zones_utiles(affichage), signature(affichage)) if affichage else ({}, "")
