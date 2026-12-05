"""Jetons de couleur : SEUL endroit de l'application où des couleurs sont écrites en dur."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor

MODE_NUIT, MODE_JOUR = "nuit", "jour"


@dataclass(frozen=True)
class Tokens:
    name: str
    bar_a: str                  # barre supérieure, barre d'outils, barre d'état
    bar_b: str                  # en-têtes
    left_a: str                 # barre latérale
    left_b: str                 # fenêtre, dialogues, fond de grille
    right_a: str                # panneau droit
    right_b: str                # menus, info-bulles, surfaces flottantes
    text: str
    text2: str
    disabled: str
    border: str                 # filets discrets
    control_border: str         # contours porteurs de sens (>= 3:1)
    field: str
    hover: str
    selection: str
    selection_text: str
    selection_inactive: str
    focus: str
    accent: str
    danger: str
    success: str
    success_soft: str           # fond discret d'une vignette traitée avec succès (comme `hover`, en vert)
    warning: str
    soft: str                   # fond d'élément sélectionné (arbre, onglet, carte)
    paper: str                  # fond clair des vignettes : fils lisibles dans les deux thèmes
    paper_dark: str             # fond des vignettes aux fils clairs (jaune, blanc), jour et nuit
    paper_text: str
    badge: str
    heart: str

    @property
    def dark(self) -> bool:
        return self.name == MODE_NUIT


NUIT = Tokens(
    MODE_NUIT, bar_a="#18191b", bar_b="#1c1d21", left_a="#18191b", left_b="#202124", right_a="#18191b",
    right_b="#232429", text="#ecece9", text2="#a2a7ae", disabled="#93939f", border="#2c2d33",
    control_border="#7a7a87", field="#232429", hover="#2a2b31", selection="#1f7f7a",
    selection_text="#ffffff", selection_inactive="#34353d", focus="#3baea8", accent="#3baea8",
    danger="#ff7b72", success="#4ade80", success_soft="#1f3a2a", warning="#fbbf24", soft="#193634", paper="#dcdcd8",
    paper_dark="#3b3d42",
    paper_text="#4a4a55", badge="#2a2b31", heart="#ff6b81")
JOUR = Tokens(
    MODE_JOUR, bar_a="#ecedea", bar_b="#f5f5f7", left_a="#ecedea", left_b="#f6f6f4", right_a="#ecedea",
    right_b="#ffffff", text="#1f2328", text2="#5e646c", disabled="#686873", border="#e6e6eb",
    control_border="#83838d", field="#f1f1f4", hover="#ececf0", selection="#0f6e6b",
    selection_text="#ffffff", selection_inactive="#d9dcdb", focus="#0f6e6b", accent="#0f6e6b",
    danger="#b42318", success="#166534", success_soft="#dcf3e3", warning="#8a4b08", soft="#d9eeec", paper="#ffffff",
    paper_dark="#3b3d42",
    paper_text="#4a4a55", badge="#ececf0", heart="#d6264a")

# Papier : impressions et PDF (toujours fond blanc, quel que soit le thème).
GRID_BG = "#ffffff"
GRID_TEXT = "#111827"
GRID_TEXT2 = "#4b5563"
GRID_PLACEHOLDER = "#e5e7eb"
TAG_NEUTRAL = "#808080"
SHADOW = "#000000"
ON_COLOR = "#FFFFFF"                      # glyphe posé sur une pastille de couleur vive
# Pastilles des icônes de bibliothèque (nom -> couleur ; identiques en jour et en nuit)
LIBRARY_COLORS = {"bleu": "#3b82f6", "violet": "#8b5cf6", "vert": "#16a34a", "orange": "#ea7a12",
                  "rose": "#e0457b", "gris": "#6b7280"}

TOKENS = {MODE_NUIT: NUIT, MODE_JOUR: JOUR}


def qcolor(value: str) -> QColor:
    """QColor depuis « #RRGGBB » (jeton ou couleur d'étiquette stockée en base)."""
    return QColor(value)


def alpha(value: str, a: float) -> QColor:
    c = QColor(value)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def mix(a: str, b: str, t: float) -> QColor:
    """Couleur intermédiaire entre deux jetons (animations de survol)."""
    ca, cb = QColor(a), QColor(b)
    return QColor.fromRgbF(ca.redF() + (cb.redF() - ca.redF()) * t, ca.greenF() + (cb.greenF() - ca.greenF()) * t,
                           ca.blueF() + (cb.blueF() - ca.blueF()) * t)
