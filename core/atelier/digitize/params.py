"""Paramètres et modèle vectoriel du numériseur (sans Qt). Unités : mm, coordonnées de conception (Y vers le bas)."""
from __future__ import annotations

from dataclasses import dataclass

Pt = tuple[float, float]
Cubic = tuple[Pt, Pt, Pt, Pt]


@dataclass
class DigitizeParams:
    colors: int = 6               # taille de la palette après quantification (2..16)
    min_area_mm2: float = 2.0     # régions plus petites : supprimées ou fusionnées
    smoothing: float = 0.6        # 0..1 -> tolérance RDP / erreur d'ajustement des courbes
    width_mm: float = 100.0       # largeur cible du motif (la hauteur suit le ratio)
    fill_angle: float = 45.0      # degrés
    density_mm: float = 0.4       # écart entre rangées du tatami
    stitch_mm: float = 3.0        # longueur max d'un point (remplissage et contour)
    underlay: bool = True         # sous-couche perpendiculaire clairsemée
    pull_comp_mm: float = 0.2     # rallonge des rangées de chaque côté
    outline: bool = True          # contour au point droit par région
    ignore_background: bool = True  # ignore la couleur dominante du bord (et les pixels transparents)


@dataclass
class Region:
    """Une forme colorée : contour extérieur en premier, puis les trous."""
    rgb: int
    contours: list[list[Pt]]
    beziers: list[list[Cubic]]


@dataclass
class VectorSource:
    """Stocké dans StitchObject.source ; sert au bouton « Convertir »."""
    image_path: str
    params: DigitizeParams
    regions: list[Region]


@dataclass
class LetteringSource:
    """Stocké dans StitchObject.source : texte, police et contours (mm, centrés, Y vers le bas) pour réouvrir le lettrage."""
    text: str
    font: str
    height_mm: float              # hauteur des capitales
    align: str                    # "left" | "center" | "right"
    arc_mm: float                 # rayon de l'arc, 0 = ligne droite
    rgb: int
    params: DigitizeParams
    rings: list[list[Pt]]         # contours de toutes les lettres, règle pair-impair
