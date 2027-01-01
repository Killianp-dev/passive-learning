"""Passive Learning : des cartes à apprendre en fond d'écran."""

__version__ = "1.2.1"

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
CARTES = RACINE / "cartes"
FONDS = RACINE / "fonds"  # fonds d'écran livrés avec l'application
if str(CARTES) not in sys.path:
    sys.path.insert(1, str(CARTES))  # pour partager _gen/theme.py avec le générateur
