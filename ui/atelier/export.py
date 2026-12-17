"""Export d'une page de l'Atelier : formats de broderie (core.atelier.io) ou image PNG / JPG."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from core.atelier import io
from core.atelier.document import Page, color_runs, flatten, metrics

IMAGE_FORMATS = ("png", "jpg")
FORMATS = io.EMB_FORMATS + IMAGE_FORMATS
PX_PER_MM = 10
MARGIN_MM = 5


def render_image(page: Page, path: str, fmt: str, hat: bool = False, opts: dict | None = None) -> None:
    """Dessin de la page aplatie aux limites du motif (+5 mm) ; fond transparent en PNG, blanc en JPG."""
    m = metrics(page, hat)
    if not m["stitches"]:
        raise ValueError("Rien à exporter : aucun point.")
    x0, y0, x1, y1 = m["bounds"]
    k = PX_PER_MM / 10                                           # pixels par unité (0,1 mm)
    pad = MARGIN_MM * 10
    img = QImage(int((x1 - x0 + 2 * pad) * k) + 1, int((y1 - y0 + 2 * pad) * k) + 1, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.white if fmt == "jpg" else Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(k, k)
    p.translate(pad - x0, pad - y0)
    for rgb, runs in color_runs(flatten(page, hat, opts)):
        pen = QPen(QColor.fromRgb(rgb), 3.5)                     # fil d'environ 0,35 mm
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for run in runs:
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in run]))
    p.end()
    if not img.save(path, "JPG" if fmt == "jpg" else "PNG"):
        raise OSError(f"Écriture impossible : {path}")


def write(page: Page, path: str, fmt: str, hat: bool = False, opts: dict | None = None) -> None:
    if fmt in IMAGE_FORMATS:
        render_image(page, path, fmt, hat, opts)
    else:
        io.export(page, path, fmt, hat, opts)
