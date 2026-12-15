"""Règles (haut et gauche) synchronisées avec la vue : graduations en mm ou en cm, 0 au centre du cadre."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from ui.atelier.scene import AtelierView
from ui.theme import tokens as tk

THICK = 22
NICE_MM = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000)
LABEL_PX = 60                       # écart minimal entre deux étiquettes


def fmt_label(mm: float, unit: str) -> str:
    """Étiquette d'une graduation : « 20 » en mm, « 2 » en cm (valeurs entières sans décimale)."""
    v = round(mm / 10 if unit == "cm" else mm, 3)
    return f"{v + 0.0:g}"            # + 0.0 : « -0 » devient « 0 »


def label_step(px_per_mm: float, unit: str) -> float:
    """Pas des étiquettes (mm) : le plus petit pas « rond » qui laisse LABEL_PX entre deux étiquettes (cm : au moins 5 mm)."""
    return next((n for n in NICE_MM if n * px_per_mm >= LABEL_PX and (unit == "mm" or n >= 5)), NICE_MM[-1])


class Ruler(QWidget):
    def __init__(self, view: AtelierView, horizontal: bool, parent=None) -> None:
        super().__init__(parent)
        self.view, self.horizontal = view, horizontal
        if horizontal:
            self.setFixedHeight(THICK)
        else:
            self.setFixedWidth(THICK)
        view.view_changed.connect(self.update)

    def paintEvent(self, _e) -> None:
        v, t, h = self.view, self.view.tokens(), self.horizontal
        p = QPainter(self)
        p.fillRect(self.rect(), tk.qcolor(t.bar_a))
        ppm = v.scale_px * 10                                       # pixels par mm
        step = label_step(ppm, v.unit)
        vp = v.viewport()
        a, b = (v.mapToScene(0, 0), v.mapToScene(vp.width(), vp.height()))
        lo, hi = ((a.x(), b.x()) if h else (a.y(), b.y()))
        p.setPen(tk.qcolor(t.text2))
        thick = THICK
        k = math.ceil(lo / 10 / (step / 5))
        while k * step / 5 <= hi / 10:
            mm = k * step / 5
            pos = v.mapFromScene(QPointF(mm * 10, 0) if h else QPointF(0, mm * 10))
            c = pos.x() if h else pos.y()
            major = k % 5 == 0
            if major or step / 5 * ppm >= 5:
                ln = thick if major else thick // 3
                if h:
                    p.drawLine(c, thick - ln, c, thick)
                else:
                    p.drawLine(thick - ln, c, thick, c)
            if major:
                txt = fmt_label(mm, v.unit)
                if h:
                    p.drawText(c + 3, 0, 80, thick - 8, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, txt)
                else:
                    p.save()
                    p.translate(0, c - 3)
                    p.rotate(-90)
                    p.drawText(0, 0, 80, thick - 8, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, txt)
                    p.restore()
            k += 1
        p.setPen(tk.qcolor(t.border))
        p.drawLine(0, thick - 1, self.width(), thick - 1) if h else p.drawLine(thick - 1, 0, thick - 1, self.height())
        p.end()


def fmt_size(w_mm: float, h_mm: float, unit: str) -> str:
    """« 40 × 30 mm » ou « 4 × 3 cm » (une décimale au plus)."""
    k = 10 if unit == "cm" else 1
    return f"{round(w_mm / k, 1):g} × {round(h_mm / k, 1):g} {unit}"
