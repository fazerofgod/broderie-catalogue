"""Catalogue paginé (PDF ou imprimante) : grille de vignettes sur fond blanc, rendu progressif."""
from __future__ import annotations

import os
from datetime import date
from typing import Callable

from PySide6.QtCore import QMarginsF, QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtPrintSupport import QPrinter

from core import i18n
from core.i18n import tr, trn
from core.models import Motif
from ui import thumbs
from ui.theme import tokens as tk

COLS, ROWS = 4, 5
PER_PAGE = COLS * ROWS
THUMB_PX = 256
WARN_THRESHOLD = 500


def make_pdf_writer(path: str, title: str | None = None) -> QPdfWriter:
    title = title or tr("Catalogue de broderie")
    from core import source_guard
    source_guard.assert_writable(path)
    w = QPdfWriter(path)
    w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    w.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
    w.setResolution(150)
    w.setTitle(title)
    w.setCreator("Broderie Catalogue")
    return w


def today_text() -> str:
    return date.today().strftime("%m/%d/%Y" if i18n.language() == "en" else "%d/%m/%Y")


def thread_label(brand: str | None, ref: str | None, name: str | None, rgb: int) -> str:
    """« Madeira 1147 — Rouge » (parties vides omises ; à défaut, le code hexadécimal)."""
    head = " ".join(p for p in (brand, ref) if p)
    return " — ".join(p for p in (head, name) if p) or f"#{rgb & 0xFFFFFF:06X}"


def write_atomic(path: str, write: Callable[[str], None]) -> str | None:
    """`write(chemin_temporaire)` puis remplacement atomique de `path` (jamais dans un dossier source).
    Retourne un message d'erreur en français, ou None."""
    from core import source_guard
    try:
        source_guard.assert_writable(path)
    except source_guard.SourceWriteRefused:
        return tr("Écriture refusée : dossier source protégé.")
    tmp = os.path.join(os.path.dirname(path) or ".", f".{os.path.basename(path)}.{os.getpid()}.part")
    try:
        write(tmp)
        os.replace(tmp, path)
        return None
    except OSError as exc:
        return tr("Écriture impossible : {err}", err=exc.strerror or exc)
    except Exception as exc:  # noqa: BLE001
        return tr("Échec : {kind}", kind=type(exc).__name__)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def write_pdf(path: str, title: str, draw: Callable[[QPainter, QPdfWriter], None]) -> str | None:
    """PDF A4 écrit via `write_atomic` ; `draw(painter, writer)` dessine toutes les pages (newPage à sa charge)."""
    def write(tmp: str) -> None:
        w = make_pdf_writer(tmp, title)
        p = QPainter()
        if not p.begin(w):
            raise OSError(tr("Impossible d'écrire le document."))
        try:
            draw(p, w)
        finally:
            p.end()
    return write_atomic(path, write)


def px_per_pt(p: QPainter):
    dpi = p.device().logicalDpiX() or 150
    return lambda v: round(v * dpi / 72)


def draw_table(p: QPainter, rect: QRect, headers: list[str], rows: list[tuple[int | None, tuple[str, ...]]],
               weights: list[float], right: tuple[int, ...] = ()) -> int:
    """Tableau noir sur blanc dans `rect` : colonne pastille (rgb de la ligne) + colonnes de texte.
    Dessine les lignes tant qu'elles tiennent ; retourne leur nombre."""
    pt = px_per_pt(p)
    f = QFont(p.font())
    f.setPixelSize(pt(9))
    p.setFont(f)
    fm = QFontMetrics(f)
    rh, sw = fm.height() + pt(5), fm.height() + pt(5)
    pad = pt(3)
    widths = [(rect.width() - sw) * w / sum(weights) for w in weights]
    xs = [rect.left() + sw]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)
    al = lambda i: (Qt.AlignmentFlag.AlignRight if i in right else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter  # noqa: E731

    def line(y: int, cells, bold: bool) -> None:
        f.setBold(bold)
        p.setFont(f)
        p.setPen(tk.qcolor(tk.GRID_TEXT))
        for i, text in enumerate(cells):
            r = QRect(round(xs[i]) + pad, y, round(widths[i]) - 2 * pad, rh)
            p.drawText(r, al(i), fm.elidedText(text, Qt.TextElideMode.ElideRight, r.width()))
        p.setPen(tk.qcolor(tk.GRID_PLACEHOLDER))
        p.drawLine(rect.left(), y + rh, rect.right(), y + rh)

    y = rect.top()
    line(y, headers, True)
    y += rh
    n = 0
    for rgb, cells in rows:
        if y + rh > rect.bottom():
            break
        if rgb is not None:
            p.setPen(tk.qcolor(tk.GRID_TEXT2))
            p.setBrush(QColor.fromRgb(rgb))
            p.drawRect(QRect(rect.left() + pad, y + pad, sw - 2 * pad, rh - 2 * pad))
            p.setBrush(Qt.BrushStyle.NoBrush)
        line(y, cells, False)
        y += rh
        n += 1
    return n


def write_table_pdf(path: str, title: str, headers: list[str], rows: list[tuple[int | None, tuple[str, ...]]],
                    weights: list[float], right: tuple[int, ...] = ()) -> str | None:
    """Tableau simple multi-pages (titre + date, pied « Page n / N »). Retourne une erreur ou None."""
    def draw(p: QPainter, w: QPdfWriter) -> None:
        pt = px_per_pt(p)
        area = QRect(0, 0, p.device().width(), p.device().height())
        top, foot = pt(26), pt(16)
        f = QFont(p.font())
        i, page = 0, 0
        while True:
            if page:
                w.newPage()
            p.fillRect(area, tk.qcolor(tk.GRID_BG))
            f.setPixelSize(pt(13))
            f.setBold(True)
            p.setFont(f)
            p.setPen(tk.qcolor(tk.GRID_TEXT))
            p.drawText(QRect(0, 0, area.width(), top), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{title} — {today_text()}")
            n = draw_table(p, QRect(0, top, area.width(), area.height() - top - foot), headers, rows[i:], weights,
                           right)
            i, page = i + max(n, 1), page + 1
            f.setPixelSize(pt(8))
            f.setBold(False)
            p.setFont(f)
            p.setPen(tk.qcolor(tk.GRID_TEXT2))
            p.drawText(QRect(0, area.height() - foot, area.width(), foot),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tr("Page {page}", page=page))
            if i >= len(rows):
                return
    return write_pdf(path, title, draw)


def apply_printer_defaults(printer: QPrinter) -> None:
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)


def points_text(m: Motif) -> str:
    if m.stitch_count is None:
        return ""
    count = f"{m.stitch_count:,}"
    return tr("{count} points", count=count if i18n.language() == "en" else count.replace(",", " "))


class CatalogueJob(QObject):
    """Dessine les pages une à une (timer) : l'interface reste réactive, annulable."""
    progress = Signal(int, int)             # pages faites, pages totales
    finished = Signal(bool, str)            # terminé sans annulation, message

    def __init__(self, device, motifs: list[Motif], db, store, title: str | None = None,
                 extras: dict | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.device, self.motifs, self.db, self.store, self.title = device, motifs, db, store, title or tr("Catalogue de broderie")
        self.extras = extras or {}
        self.pages = max(1, -(-len(motifs) // PER_PAGE))
        self.page = 0
        self._painter: QPainter | None = None
        self._cancel = False
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._step)
        self.running = False

    def start(self) -> None:
        self._painter = QPainter()
        if not self._painter.begin(self.device):
            self._painter = None
            self.finished.emit(False, tr("Impossible d'écrire le document."))
            return
        self.running = True
        self._timer.start()

    def cancel(self) -> None:
        self._cancel = True

    def _end(self, ok: bool, msg: str) -> None:
        self._timer.stop()
        self.running = False
        if self._painter is not None:
            self._painter.end()
            self._painter = None
        self.finished.emit(ok, msg)

    def _step(self) -> None:
        if self._cancel:
            self._end(False, tr("Opération annulée."))
            return
        try:
            if self.page > 0:
                self.device.newPage()
            self._draw_page(self.page)
        except Exception as exc:  # noqa: BLE001
            self._end(False, tr("Échec : {kind}", kind=type(exc).__name__))
            return
        self.page += 1
        self.progress.emit(self.page, self.pages)
        if self.page >= self.pages:
            self._end(True, tr("{motifs} sur {pages}.", motifs=trn(len(self.motifs), "{n} motif", "{n} motifs"),
                               pages=trn(self.pages, "{n} page", "{n} pages")))

    # --- dessin -----------------------------------------------------------------------------
    def _draw_page(self, n: int) -> None:
        p = self._painter
        assert p is not None
        area = QRect(0, 0, p.device().width(), p.device().height())
        p.fillRect(area, tk.qcolor(tk.GRID_BG))                       # fond blanc
        dpi = p.device().logicalDpiX() or 150
        pt = lambda v: round(v * dpi / 72)                           # noqa: E731
        head_f = QFont(p.font())
        head_f.setPixelSize(pt(11))
        head_f.setBold(True)
        small = QFont(p.font())
        small.setPixelSize(pt(8))
        p.setFont(head_f)
        p.setPen(tk.qcolor(tk.GRID_TEXT))
        head_h = pt(22)
        p.drawText(QRect(0, 0, area.width(), head_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.title)
        p.setFont(small)
        p.setPen(tk.qcolor(tk.GRID_TEXT2))
        p.drawText(QRect(0, area.height() - pt(14), area.width(), pt(14)),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tr("Page {page} / {pages}", page=n + 1, pages=self.pages))
        grid = QRect(0, head_h, area.width(), area.height() - head_h - pt(16))
        cw, ch = grid.width() // COLS, grid.height() // ROWS
        fm = QFontMetrics(small)
        chunk = self.motifs[n * PER_PAGE:(n + 1) * PER_PAGE]
        for i, m in enumerate(chunk):
            r, c = divmod(i, COLS)
            cell = QRect(grid.left() + c * cw, grid.top() + r * ch, cw, ch).adjusted(pt(3), pt(3), -pt(3), -pt(3))
            text_h = fm.height() * 3 + pt(4)
            img_box = QRect(cell.left(), cell.top(), cell.width(), cell.height() - text_h)
            p.setPen(tk.qcolor(tk.GRID_PLACEHOLDER))
            p.setBrush(tk.qcolor(tk.GRID_BG))
            p.drawRect(img_box)
            img = self.extras.get(m.id) or thumbs.render_image(self.db, self.store, m, THUMB_PX)
            if img is not None:
                side = min(img_box.width(), img_box.height()) - pt(6)
                scaled = img.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
                p.drawImage(QRectF(img_box.center().x() - scaled.width() / 2,
                                   img_box.center().y() - scaled.height() / 2,
                                   scaled.width(), scaled.height()), scaled)
            else:
                p.setPen(tk.qcolor(tk.GRID_TEXT2))
                p.drawText(img_box, Qt.AlignmentFlag.AlignCenter, tr("Aperçu indisponible"))
            trect = QRect(cell.left(), img_box.bottom() + pt(2), cell.width(), fm.height())
            p.setPen(tk.qcolor(tk.GRID_TEXT))
            p.drawText(trect, Qt.AlignmentFlag.AlignHCenter,
                       fm.elidedText(f"{m.title}.{m.format}", Qt.TextElideMode.ElideMiddle, trect.width()))
            p.setPen(tk.qcolor(tk.GRID_TEXT2))
            for k, line in enumerate((_dims(m), points_text(m)), 1):
                p.drawText(trect.translated(0, fm.height() * k), Qt.AlignmentFlag.AlignHCenter, line)


def _dims(m: Motif) -> str:
    if m.width_mm is None or m.height_mm is None:
        return ""
    return f"{round(m.width_mm)}mm x {round(m.height_mm)}mm"
