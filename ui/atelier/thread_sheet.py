"""Fiche des fils (PDF) de l'Atelier : aperçu du motif puis une ligne par couleur avec le fil le plus proche de la marque par défaut.

Une ligne par couleur UNIQUE (ordre de première couture, points cumulés) : la fiche sert à préparer les bobines, pas à
suivre les changements de fil. `prepare_rows` est pur ; `draw_sheet` dessine noir sur blanc comme `workshop_sheet`."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QImage, QPainter, QPdfWriter

from core import nuancier
from core.i18n import tr
from ui import printing
from ui.atelier import export
from ui.theme import tokens as tk

WEIGHTS = [3, 3.4, 1.4, 1.1, 1]


@dataclass(frozen=True)
class ThreadRow:
    rgb: int
    name: str
    ref: str                 # « 1147 · Red » ; vide si la marque n'a pas de fil proche
    hex: str                 # hexadécimal du fil de la marque (celui de la couleur à défaut)
    delta: float | None
    stitches: int


def prepare_rows(runs: list[tuple[int, int, str]], brand: str) -> list[ThreadRow]:
    """`runs` = [(rgb, points, nom)] dans l'ordre de couture -> une ligne par rgb (points cumulés)."""
    merged: dict[int, list] = {}
    for rgb, n, name in runs:
        merged.setdefault(rgb, [name, 0])[1] += n
    out = []
    for rgb, (name, n) in merged.items():
        near = nuancier.nearest_in_brand(rgb, brand)
        out.append(ThreadRow(rgb, name, f"{near[0]} · {near[1]}" if near else "", near[2] if near else f"#{rgb:06X}",
                             near[3] if near else None, n))
    return out


def table_rows(rows: list[ThreadRow]) -> list[tuple[int | None, tuple[str, ...]]]:
    return [(r.rgb, (r.name, r.ref or "—", r.hex, "" if r.delta is None else f"{r.delta:.1f}", f"{r.stitches:,}".replace(",", " ")))
            for r in rows]


def _headers(brand: str) -> list[str]:
    return [tr("Couleur"), tr("Fil {brand}", brand=brand), tr("Hexa"), "ΔE", tr("Points")]


def draw_sheet(p: QPainter, w: QPdfWriter, title: str, brand: str, rows: list[ThreadRow], img: QImage | None) -> None:
    pt = printing.px_per_pt(p)
    area = QRect(0, 0, p.device().width(), p.device().height())
    p.fillRect(area, tk.qcolor(tk.GRID_BG))
    f = QFont(p.font())

    def text(rect, flags, s, size, bold=False, dim=False):
        f.setPixelSize(pt(size))
        f.setBold(bold)
        p.setFont(f)
        p.setPen(tk.qcolor(tk.GRID_TEXT2 if dim else tk.GRID_TEXT))
        p.drawText(rect, flags, s)

    L, V = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter
    head = pt(28)
    text(QRect(0, 0, area.width() * 3 // 4, head), L | V, title, 16, True)
    text(QRect(0, 0, area.width(), head), Qt.AlignmentFlag.AlignRight | V, printing.today_text(), 10, dim=True)
    p.setPen(tk.qcolor(tk.GRID_PLACEHOLDER))
    p.drawLine(0, head, area.width(), head)
    text(QRect(0, head + pt(4), area.width(), pt(16)), L | V, tr("Fiche des fils · marque : {brand}", brand=brand), 11)
    box = QRect(0, head + pt(24), area.width(), area.height() * 36 // 100)
    p.drawRect(box)
    if img is not None:
        s = img.scaled(box.width() - pt(8), box.height() - pt(8), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRectF(box.center().x() - s.width() / 2, box.center().y() - s.height() / 2, s.width(), s.height()), s)
    else:
        text(box, Qt.AlignmentFlag.AlignCenter, tr("Aperçu indisponible"), 10, dim=True)
    table, hd = table_rows(rows), _headers(brand)
    y = box.bottom() + pt(10)
    n = printing.draw_table(p, QRect(0, y, area.width(), area.height() - y), hd, table, WEIGHTS, right=(3, 4))
    rest = table[n:]
    while rest:
        w.newPage()
        p.fillRect(area, tk.qcolor(tk.GRID_BG))
        n = printing.draw_table(p, QRect(0, pt(10), area.width(), area.height() - pt(10)), hd, rest, WEIGHTS, right=(3, 4))
        rest = rest[max(n, 1):]


def write_thread_sheet(path: str, doc, runs: list[tuple[int, int, str]], brand: str) -> str | None:
    """Écrit la fiche de la page courante de `doc` ; retourne une erreur ou None."""
    rows = prepare_rows(runs, brand)
    img = None
    with tempfile.TemporaryDirectory() as d:
        png = os.path.join(d, "apercu.png")
        try:
            export.render_image(doc.page, png, "png", doc.settings.hat)
            raw = QImage(png)
            if not raw.isNull():                         # PNG transparent : à plat sur fond blanc pour le PDF
                img = QImage(raw.size(), QImage.Format.Format_RGB32)
                img.fill(Qt.GlobalColor.white)
                q = QPainter(img)
                q.drawImage(0, 0, raw)
                q.end()
        except ValueError:                               # aucun point : tableau seul
            pass
    return printing.write_pdf(path, doc.title, lambda p, w: draw_sheet(p, w, doc.title, brand, rows, img))
