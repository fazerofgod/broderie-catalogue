"""Carte de densité de l'Atelier (menu Présentation) : jaune où le fil s'épaissit, rouge où il y en a trop."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from core.atelier.document import PILE_MM, thread_density

CELL_MM = 1.0
RED_MM = PILE_MM * 1.5      # shortcut: seuil « trop de fil » déduit (ZigZag ne le publie pas), à calibrer sur une broderie réelle
YELLOW = (255, 200, 0, 150)
RED = (230, 40, 30, 170)


def signature(objs) -> tuple:
    """Change dès qu'un objet visible bouge, tourne ou change de points : la carte n'est recalculée qu'alors."""
    return tuple((id(o.pattern.stitches), len(o.pattern.stitches), o.dx, o.dy, o.angle, o.scale, o.mirror_x, o.mirror_y)
                 for o in objs if o.visible)


def smooth(grid: np.ndarray) -> np.ndarray:
    """Lissage [1 2 1] / 4 dans les deux sens : des rangs à 0,4 mm tombent 2 ou 3 par cellule de 1 mm, et ce noyau
    efface exactement cette alternance (moyenne 2,5) au lieu de zébrer la carte autour du seuil."""
    g = np.pad(grid, 1)
    g = (g[:-2] + 2 * g[1:-1] + g[2:]) / 4
    return (g[:, :-2] + 2 * g[:, 1:-1] + g[:, 2:]) / 4


def overlay(objs) -> tuple[QImage, QRectF] | None:
    """Image (une cellule = un pixel, transparente sous le seuil) et sa place en scène (0,1 mm) ; None sans point cousu."""
    res = thread_density([o.transformed() for o in objs if o.visible], CELL_MM)
    if res is None:
        return None
    grid, x0, y0 = res
    grid = smooth(grid)
    rgba = np.zeros((*grid.shape, 4), dtype=np.uint8)
    rgba[grid > PILE_MM] = YELLOW
    rgba[grid > RED_MM] = RED
    if not rgba[..., 3].any():
        return None
    h, w = grid.shape
    img = QImage(rgba.tobytes(), w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()     # copie : le tampon numpy est libéré
    s = CELL_MM * 10
    return img, QRectF(x0 * s, y0 * s, w * s, h * s)
