"""Séparateur des deux colonnes du nuancier : poignée de 12 px, filet de 1 px, 2 px accent au survol ou pendant la glisse."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QSplitter, QSplitterHandle

from core.i18n import tr
from ui import style
from ui.theme import tokens as tk

HANDLE = 12


class _Handle(QSplitterHandle):
    def __init__(self, orientation, parent: QSplitter) -> None:
        super().__init__(orientation, parent)
        self._hot = False
        self.t = tk.JOUR
        self.setCursor(Qt.CursorShape.SplitHCursor)
        style.name(self, tr("Redimensionner les colonnes"))

    def enterEvent(self, e) -> None:
        self._hot = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hot = False
        self.update()

    def mousePressEvent(self, e) -> None:
        self._hot = True
        super().mousePressEvent(e)
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        self._hot = self.underMouse()
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        x = r.center().x()
        if self._hot:
            p.setPen(QPen(tk.qcolor(self.t.accent), 2.0))
            p.drawLine(x, r.top(), x, r.bottom())
        else:
            p.setPen(QPen(tk.qcolor(self.t.border), 1.0))
            p.drawLine(x, r.top(), x, r.bottom())
        p.end()


class NuancierSplit(QSplitter):
    """Deux colonnes redimensionnables ; `ratio` = part de la première colonne au premier affichage."""
    layout_saved = Signal(list)

    def __init__(self, *, first_min: int, second_min: int, ratio: float = 0.6, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setObjectName("NuancierSplit")
        self.setChildrenCollapsible(False)
        self.setHandleWidth(HANDLE)
        self._mins = (first_min, second_min)
        self._ratio = ratio
        self._sized = False
        self.splitterMoved.connect(lambda *_: self.layout_saved.emit(self.sizes()))
        self.saved: list[int] | None = None           # tailles mémorisées à restaurer (ou None)

    def createHandle(self) -> QSplitterHandle:
        return _Handle(self.orientation(), self)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if not self._sized and self.width() > HANDLE:          # premier affichage avec une vraie largeur
            self._sized = True
            self.apply_sizes(self.saved)

    def apply_sizes(self, saved: list[int] | None = None) -> None:
        """Tailles mémorisées si elles existent (remises à l'échelle), sinon 60/40 ; bornées par les minimums."""
        total = self.width() - HANDLE
        first = None
        if saved and len(saved) == 2 and sum(saved) > 0:
            first = round(total * saved[0] / sum(saved))
        if first is None:
            first = round(total * self._ratio)
        first = max(self._mins[0], min(first, total - self._mins[1]))
        self.setSizes([first, total - first])
