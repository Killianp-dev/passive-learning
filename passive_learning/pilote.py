"""Commandes de la rotation, communes à la fenêtre et au widget. Ne connaît rien de l'affichage.

Aucun minuteur ici : le temps restant est lu dans le timer systemd. Pour changer de carte, on note la carte
voulue, on démarre le service de rotation, puis on relance le timer pour un intervalle entier. En pause, le
timer est arrêté et le fichier PAUSE l'empêche de repartir à l'ouverture de session.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from gi.repository import Gio, GLib

from . import RACINE, config

TIMER = "passive-learning-rotation.timer"
SERVICE = "passive-learning-rotation.service"
COMMANDE = str(RACINE / "passive-learning")
SYSTEMD = "org.freedesktop.systemd1"
UINT64_MAX = 2**64 - 1
RELECTURE = 5  # secondes entre deux lectures de systemd ; entre deux, simple décompte local


def regler_intervalle(minutes: int) -> None:
    """Intervalle du timer, dans un complément : le fichier livré avec l'application ne change pas."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    config.ecrire(base / "systemd/user" / f"{TIMER}.d" / "intervalle.conf",
                  f"[Timer]\nOnActiveSec=\nOnActiveSec={minutes}min\nOnUnitActiveSec={minutes}min\n")
    for args in (["daemon-reload"], ["try-restart", TIMER]):
        subprocess.run(["systemctl", "--user", *args], check=False)


def lancer(action: str, apres=None) -> None:
    """Exécute « passive-learning <action> » à part. Rappelle « apres » avec (réussi, dernière ligne d'erreur)."""
    processus = Gio.Subprocess.new([COMMANDE, action], Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE)

    def fini(p, resultat):
        _, _, erreurs = p.communicate_utf8_finish(resultat)
        if erreurs:
            print(erreurs.rstrip(), file=sys.stderr)
        if apres:
            apres(p.get_successful(), erreurs.strip().splitlines()[-1] if erreurs and erreurs.strip() else "")

    processus.communicate_utf8_async(None, None, fini)


def recomposer(apres=None) -> None:
    """Refait le fond avec les réglages du moment, sans changer de carte."""
    lancer("refresh", lambda reussi, _erreur: apres and apres(reussi))


class Pilote:
    def __init__(self) -> None:
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.chemins: dict[str, str] = {}
        self.cfg = config.lire()
        self.composition = config.composition()
        self.echeance: float | None = None  # secondes, CLOCK_MONOTONIC
        self.intervalle = 1200.0
        self.derniere_lecture = 0.0
        self.pause = False
        self.occupe = False
        self.cible: str | None = None  # carte demandée, pas encore affichée
        self.au_changement = lambda: None
        self.en_erreur = self._notifier
        self.lire()

    # --- Lecture ---

    def _appel(self, chemin, interface, methode, args):
        return self.bus.call_sync(
            SYSTEMD, chemin, interface, methode, args, None, Gio.DBusCallFlags.NONE, 2000).unpack()

    def _propriete(self, unite: str, interface: str, nom: str):
        if unite not in self.chemins:
            self.chemins[unite] = self._appel(
                "/org/freedesktop/systemd1", f"{SYSTEMD}.Manager", "LoadUnit", GLib.Variant("(s)", (unite,)))[0]
        return self._appel(
            self.chemins[unite], "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (f"{SYSTEMD}.{interface}", nom)))[0]

    def lire(self) -> None:
        self.derniere_lecture = time.monotonic()
        self.cfg = config.lire()
        self.composition = config.composition()
        try:
            actif = self._propriete(TIMER, "Unit", "ActiveState") == "active"
            fin = self._propriete(TIMER, "Timer", "NextElapseUSecMonotonic")
            for base, valeur, _ in self._propriete(TIMER, "Timer", "TimersMonotonic"):
                if base == "OnUnitActiveUSec" and valeur:
                    self.intervalle = valeur / 1e6
            self.pause = not actif
            self.echeance = fin / 1e6 if actif and 0 < fin < UINT64_MAX else None
        except GLib.Error as err:
            print(f"systemd injoignable : {err.message}", file=sys.stderr)
            self.echeance = None

    def restant(self) -> float | None:
        """Secondes avant la prochaine carte, ou None si le timer est arrêté."""
        maintenant = time.monotonic()
        expire = self.echeance is None or self.echeance <= maintenant
        if expire or maintenant - self.derniere_lecture >= RELECTURE:
            self.lire()
        return None if self.echeance is None else max(0.0, self.echeance - time.monotonic())

    def horloge(self) -> str:
        reste = self.restant()
        if reste is None:
            return "pause" if self.pause else "--:--"
        minutes, secondes = divmod(int(reste + 0.999), 60)
        return f"{minutes:02d}:{secondes:02d}"

    @property
    def carte(self) -> str | None:
        """Carte demandée si un changement est en cours, sinon carte à l'écran."""
        return self.cible or self.composition.get("carte")

    # --- Commandes ---

    def basculer_pause(self) -> None:
        pause = not self.pause
        if pause:
            config.ecrire(config.PAUSE, "")
        else:
            config.PAUSE.unlink(missing_ok=True)
        fait = subprocess.run(["systemctl", "--user", "stop" if pause else "start", TIMER], check=False)
        if fait.returncode and pause:
            config.PAUSE.unlink(missing_ok=True)
        self.lire()
        self.au_changement()

    def avancer(self, sens: int) -> None:
        ordre, actives = self.cfg["ordre"], config.actives(self.cfg)
        i = ordre.index(self.carte) if self.carte in ordre else -1
        for pas in range(1, len(ordre) + 1):
            carte = ordre[(i + sens * pas) % len(ordre)]
            if carte in actives:
                return self.montrer(carte)

    def montrer(self, carte: str) -> None:
        self.cible = carte
        if not self.occupe:
            self._lancer()
        self.au_changement()

    def _lancer(self) -> bool:
        """Applique la cible ; les clics reçus entre-temps sont repris à la fin."""
        self.occupe = True
        try:
            if self._propriete(SERVICE, "Unit", "ActiveState") == "activating":
                GLib.timeout_add(300, self._lancer)  # rotation automatique en cours
                return False
            config.ecrire(config.DEMANDE, self.cible)
            processus = Gio.Subprocess.new(["systemctl", "--user", "start", SERVICE], Gio.SubprocessFlags.NONE)
            processus.wait_async(None, self._lance, self.cible)
        except (GLib.Error, OSError) as err:
            print(f"Changement impossible : {err}", file=sys.stderr)
            self._finir(False)
        return False

    def _lance(self, processus, resultat, voulue) -> None:
        processus.wait_finish(resultat)
        if processus.get_successful() and self.cible != voulue:
            self._lancer()
            return
        self._finir(processus.get_successful())

    def _finir(self, reussi: bool) -> None:
        if reussi:
            # Démarrer le service à la main ne décale pas l'échéance. Un timer en pause le reste (try-restart).
            subprocess.run(["systemctl", "--user", "try-restart", TIMER], check=False)
        else:
            config.DEMANDE.unlink(missing_ok=True)
            self.en_erreur(f"Le changement de carte a échoué. Détails : journalctl --user -u {SERVICE}")
        self.occupe = False
        self.cible = None
        self.lire()
        self.au_changement()

    @staticmethod
    def _notifier(message: str) -> None:
        subprocess.Popen(["notify-send", "-a", config.NOM, config.NOM, message])
