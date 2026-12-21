"""Jetons de couleur : SEUL endroit de l'application où des couleurs sont écrites en dur.

Deux thèmes : « Atelier de jour » (JOUR) et « Atelier feutré » (NUIT). Papier/PDF : constantes GRID_*.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette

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
    paper: str                  # fond clair des vignettes, même gris neutre en jour et en nuit (fils lisibles)
    paper_dark: str             # fond des vignettes aux fils clairs (jaune, blanc), jour et nuit
    paper_text: str
    badge: str
    heart: str
    surface_raised: str         # cartes, boutons secondaires, segment actif
    border_strong: str          # contour de carte/bouton secondaire (décoratif)
    hover_strong: str
    badge_text: str
    shadow: str                 # base des ombres portées (alpha à l'usage)
    input_bg: str               # fond des champs de saisie
    handle: str                 # poignée de switch / curseur
    warning_soft: str
    danger_soft: str
    art_body: str               # illustration de la machine : carrosserie (reste claire en feutré)
    art_top: str                # illustration de la machine : capot et pièces claires
    art_line: str               # illustration de la machine : contours
    scrim: str                  # voile derrière une popin (alpha appliqué à la peinture)
    explore_bg: str             # fond de la grille en mode Explore (teinte discrète, distincte de `left_b`)
    origin_tint: str            # fond d'une carte de motif ajouté (NAS, import, dessin, web) : teinte discrète
    origin_badge: str           # pastille de provenance (fond)
    origin_text: str            # pastille de provenance (texte)

    @property
    def thumb_bg(self) -> str:
        return self.paper

    @property
    def dark(self) -> bool:
        return self.name == MODE_NUIT


NUIT = Tokens(
    MODE_NUIT, bar_a="#1b1d21", bar_b="#1e2028", left_a="#1a1c23", left_b="#16181d", right_a="#1a1c23",
    right_b="#23262f", text="#e8e9ec", text2="#a3a8b1", disabled="#7d828b", border="#282a2f",
    control_border="#80858f", field="#2a2d33", hover="#32353c", selection="#1f7f7a",
    selection_text="#ffffff", selection_inactive="#3a3e46", focus="#48b8b1", accent="#48b8b1",
    danger="#f2837a", success="#5fd38a", success_soft="#1f3a2c", warning="#e8b44a", soft="#1f3b3a",
    paper="#e6e6e2", paper_dark="#3b3d42", paper_text="#4a4a55", badge="#34373e", heart="#ff7a8c",
    surface_raised="#1e2028", border_strong="#3a3d46", hover_strong="#3b3f47", badge_text="#c4c8cf",
    shadow="#000000", input_bg="#16181d", handle="#e8e9ec", warning_soft="#3a3020", danger_soft="#3d2325",
    art_body="#e9e9ee", art_top="#cfcfd8", art_line="#70707c", scrim="#000000",
    explore_bg="#1a2023", origin_tint="#242030", origin_badge="#3a3050", origin_text="#d9ccff")
JOUR = Tokens(
    MODE_JOUR, bar_a="#f2f3f5", bar_b="#fafafa", left_a="#f2f3f5", left_b="#f8f9fa", right_a="#f2f3f5",
    right_b="#ffffff", text="#1d1d1f", text2="#5c6169", disabled="#85858f", border="#e5e7eb",
    control_border="#83838d", field="#f2f2f4", hover="#ebebef", selection="#0f6e6b",
    selection_text="#ffffff", selection_inactive="#dcdfe0", focus="#0f6e6b", accent="#0f6e6b",
    danger="#b42318", success="#166534", success_soft="#dcf3e3", warning="#8a4b08", soft="#dff0ee",
    paper="#f4f4f6", paper_dark="#3b3d42", paper_text="#4a4a55", badge="#ececf0", heart="#d6264a",
    surface_raised="#ffffff", border_strong="#d1d5db", hover_strong="#e0e0e6", badge_text="#4a4f57",
    shadow="#101828", input_bg="#ffffff", handle="#ffffff", warning_soft="#fbefd9", danger_soft="#fde8e6",
    art_body="#fdfdfd", art_top="#e9e9ee", art_line="#9a9aa6", scrim="#101828",
    explore_bg="#edf3f4", origin_tint="#f5f0fb", origin_badge="#e6dcf5", origin_text="#4b2f82")

# Papier : impressions et PDF (toujours fond blanc, quel que soit le thème).
GRID_BG = "#ffffff"
GRID_TEXT = "#111827"
GRID_TEXT2 = "#4b5563"
GRID_PLACEHOLDER = "#e5e7eb"
TAG_NEUTRAL = "#808080"
ON_COLOR = "#FFFFFF"                      # glyphe posé sur une pastille de couleur vive
# Pastilles des icônes de bibliothèque (nom -> couleur ; identiques en jour et en nuit)
LIBRARY_COLORS = {"bleu": "#3b82f6", "violet": "#8b5cf6", "vert": "#16a34a", "orange": "#d97011",
                  "rose": "#e0457b", "gris": "#6b7280"}

TOKENS = {MODE_NUIT: NUIT, MODE_JOUR: JOUR}


def for_palette(palette: QPalette) -> Tokens:
    """Jeu de jetons (jour/feutré) déduit d'une palette, pour les vues sans accès au contrôleur de thème."""
    return NUIT if palette.color(QPalette.ColorRole.Window).lightness() < 128 else JOUR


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
