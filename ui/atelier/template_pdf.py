"""Gabarit à imprimer (PDF) de l'Atelier : le motif à taille réelle, sa croix de centrage et le cadre, pour le placer sur le tissu.

La machine centre le motif dans le cadre : la croix marque donc le centre du motif. Un motif plus grand qu'une page A4 est
réparti sur plusieurs pages, la croix et le cadre continuent d'une page à l'autre pour les raccorder."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPdfWriter, QPen, QPolygonF

from core.atelier.document import color_runs, flatten, metrics
from core.i18n import tr
from ui import printing

HEAD_MM = 24            # titre, consigne et barre de contrôle en haut de chaque page
PAD_MM = 10             # marge autour du motif
CHECK_MM = 50           # barre de contrôle de l'échelle


def tiles(bounds: tuple[float, float, float, float], page_mm: tuple[float, float]) -> tuple[int, int, float, float]:
    """(colonnes, rangées, x, y du coin haut-gauche de la première page) en 0,1 mm pour couvrir `bounds` (0,1 mm) et sa marge
    avec des pages de `page_mm` (zone imprimable, en-tête compris) ; le motif est centré sur l'ensemble des pages."""
    x0, y0, x1, y1 = bounds
    pad, aw, ah = PAD_MM * 10, page_mm[0] * 10, (page_mm[1] - HEAD_MM) * 10
    cols, rows = max(1, math.ceil((x1 - x0 + 2 * pad) / aw)), max(1, math.ceil((y1 - y0 + 2 * pad) / ah))
    return cols, rows, (x0 + x1) / 2 - cols * aw / 2, (y0 + y1) / 2 - rows * ah / 2


def draw_template(p: QPainter, w: QPdfWriter, title: str, page, hat: bool, hoop_mm: tuple[float, float], opts: dict | None) -> None:
    m = metrics(page, hat)
    x0, y0, x1, y1 = m["bounds"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    runs = color_runs(flatten(page, hat, opts))
    dev = p.device()
    k = dev.logicalDpiX() / 254                                    # pixels par 0,1 mm : taille réelle
    page_mm = (dev.width() / k / 10, dev.height() / k / 10)
    cols, rows, ox, oy = tiles((x0, y0, x1, y1), page_mm)
    aw, ah = page_mm[0] * 10, (page_mm[1] - HEAD_MM) * 10
    hw, hh = hoop_mm[0] * 5, hoop_mm[1] * 5
    f = QFont(p.font())
    f.setPixelSize(round(3.2 * 10 * k))                            # ≈ 9 pt
    for i, (r, c) in enumerate((r, c) for r in range(rows) for c in range(cols)):
        if i:
            w.newPage()
        p.resetTransform()
        p.scale(k, k)                                              # unités : 0,1 mm
        p.setFont(f)
        p.setPen(Qt.GlobalColor.black)
        where = tr(" · page {n}/{total} (rangée {r}, colonne {c})", n=i + 1, total=rows * cols, r=r + 1, c=c + 1) if rows * cols > 1 else ""
        p.drawText(QPointF(0, 50), title + where)
        p.drawText(QPointF(0, 100), tr("Gabarit à taille réelle : imprimez à 100 %, sans « Ajuster à la page »."))
        p.setPen(QPen(Qt.GlobalColor.black, 4))
        p.drawLine(QPointF(0, 170), QPointF(CHECK_MM * 10, 170))
        for x in (0, CHECK_MM * 10):
            p.drawLine(QPointF(x, 150), QPointF(x, 190))
        p.setPen(Qt.GlobalColor.black)
        p.drawText(QPointF(CHECK_MM * 10 + 40, 182), tr("Cette barre doit mesurer {n} cm.", n=CHECK_MM // 10))
        p.save()
        p.translate(0, HEAD_MM * 10)
        p.setClipRect(QRectF(0, 0, aw, ah))
        p.translate(-(ox + c * aw), -(oy + r * ah))
        for rgb, polylines in runs:                                # le motif en couleurs claires : l'encre reste lisible
            col = QColor.fromRgb(rgb)
            col.setAlphaF(0.45)
            p.setPen(QPen(col, 2))
            for run in polylines:
                p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in run]))
        p.setPen(QPen(Qt.GlobalColor.black, 3, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(cx - hw, cy - hh, 2 * hw, 2 * hh))       # le cadre monté, centré sur le motif comme sur la machine
        p.setPen(QPen(Qt.GlobalColor.black, 3))
        p.drawLine(QPointF(cx - hw, cy), QPointF(cx + hw, cy))     # croix de centrage, d'un bord du cadre à l'autre
        p.drawLine(QPointF(cx, cy - hh), QPointF(cx, cy + hh))
        p.drawEllipse(QPointF(cx, cy), 30, 30)
        p.drawText(QPointF(cx + 40, cy - 40), tr("Centre"))
        p.restore()


def write_template(path: str, doc, opts: dict | None = None) -> str | None:
    """Écrit le gabarit de la page courante de `doc` ; retourne une erreur ou None."""
    if not metrics(doc.page, doc.settings.hat)["stitches"]:
        return tr("Rien à exporter : aucun point.")
    return printing.write_pdf(path, doc.title,
                              lambda p, w: draw_template(p, w, doc.title, doc.page, doc.settings.hat, doc.hoop_mm, opts))
