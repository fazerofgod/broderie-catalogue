"""Catalogue paginé (PDF ou imprimante) : grille de vignettes sur fond blanc, rendu progressif."""
from __future__ import annotations

from PySide6.QtCore import QMarginsF, QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtPrintSupport import QPrinter

from core.textutil import plural
from core.models import Motif
from ui import thumbs
from ui.theme import tokens as tk

COLS, ROWS = 4, 5
PER_PAGE = COLS * ROWS
THUMB_PX = 256
WARN_THRESHOLD = 500


def make_pdf_writer(path: str, title: str = "Catalogue de broderie") -> QPdfWriter:
    from core import source_guard
    source_guard.assert_writable(path)
    w = QPdfWriter(path)
    w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    w.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
    w.setResolution(150)
    w.setTitle(title)
    w.setCreator("Broderie Catalogue")
    return w


def apply_printer_defaults(printer: QPrinter) -> None:
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)


def points_text(m: Motif) -> str:
    return f"{m.stitch_count:,} points".replace(",", " ") if m.stitch_count is not None else ""


class CatalogueJob(QObject):
    """Dessine les pages une à une (timer) : l'interface reste réactive, annulable."""
    progress = Signal(int, int)             # pages faites, pages totales
    finished = Signal(bool, str)            # terminé sans annulation, message

    def __init__(self, device, motifs: list[Motif], db, store, title: str = "Catalogue de broderie",
                 extras: dict | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.device, self.motifs, self.db, self.store, self.title = device, motifs, db, store, title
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
            self.finished.emit(False, "Impossible d'écrire le document.")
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
            self._end(False, "Opération annulée.")
            return
        try:
            if self.page > 0:
                self.device.newPage()
            self._draw_page(self.page)
        except Exception as exc:  # noqa: BLE001
            self._end(False, f"Échec : {type(exc).__name__}")
            return
        self.page += 1
        self.progress.emit(self.page, self.pages)
        if self.page >= self.pages:
            self._end(True, f"{plural(len(self.motifs), 'motif', 'motifs')} sur {plural(self.pages, 'page', 'pages')}.")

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
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"Page {n + 1} / {self.pages}")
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
                p.drawText(img_box, Qt.AlignmentFlag.AlignCenter, "Aperçu indisponible")
            tr = QRect(cell.left(), img_box.bottom() + pt(2), cell.width(), fm.height())
            p.setPen(tk.qcolor(tk.GRID_TEXT))
            p.drawText(tr, Qt.AlignmentFlag.AlignHCenter,
                       fm.elidedText(f"{m.title}.{m.format}", Qt.TextElideMode.ElideMiddle, tr.width()))
            p.setPen(tk.qcolor(tk.GRID_TEXT2))
            for k, line in enumerate((_dims(m), points_text(m)), 1):
                p.drawText(tr.translated(0, fm.height() * k), Qt.AlignmentFlag.AlignHCenter, line)


def _dims(m: Motif) -> str:
    if m.width_mm is None or m.height_mm is None:
        return ""
    return f"{round(m.width_mm)}mm x {round(m.height_mm)}mm"
