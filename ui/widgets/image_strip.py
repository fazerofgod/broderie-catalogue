"""Bandeau horizontal de vignettes à défilement automatique lent (pause au survol, statique si animations réduites)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QWidget

from ui import anim
from ui.theme import tokens as tk

SIZE = 72
STEP_MS = 40            # 1 px toutes les 40 ms : ~25 px/s


def placeholder(t: tk.Tokens, size: int = SIZE) -> QPixmap:
    """Carré gris barré : image indisponible."""
    pm = QPixmap(size, size)
    pm.fill(tk.qcolor(t.hover))
    p = QPainter(pm)
    p.setPen(QPen(tk.qcolor(t.disabled), 2))
    p.drawLine(8, 8, size - 8, size - 8)
    p.drawLine(size - 8, 8, 8, size - 8)
    p.end()
    return pm


class ImageStrip(QScrollArea):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setFixedHeight(SIZE + 4)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.labels: list[QLabel] = []
        self.timer = QTimer(self)
        self.timer.setInterval(STEP_MS)
        self.timer.timeout.connect(self._tick)
        self.setWidget(QWidget())
        self.widget().setLayout(QHBoxLayout())
        self.widget().layout().setContentsMargins(0, 0, 0, 0)
        self.widget().layout().setSpacing(6)

    def set_images(self, pixmaps: list) -> None:
        """`QPixmap` ou None (échec : carré gris barré)."""
        t = tk.for_palette(self.palette())
        for lab in self.labels:
            lab.deleteLater()
        self.labels = []
        lay = self.widget().layout()
        for pm in pixmaps:
            lab = QLabel()
            lab.setFixedSize(SIZE, SIZE)
            lab.setPixmap((pm.scaled(SIZE, SIZE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                           if pm is not None and not pm.isNull() else placeholder(t)))
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(lab)
            self.labels.append(lab)
        lay.addStretch(1)
        self.horizontalScrollBar().setValue(0)
        self.timer.stop()
        if anim.enabled() and pixmaps:
            self.timer.start()

    def _tick(self) -> None:
        bar = self.horizontalScrollBar()
        if bar.maximum() <= 0:
            return
        bar.setValue(0 if bar.value() >= bar.maximum() else bar.value() + 1)      # boucle : retour au début

    def enterEvent(self, e) -> None:
        self.timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if self.labels and anim.enabled():
            self.timer.start()
        super().leaveEvent(e)
