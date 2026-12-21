"""Lecture point par point : le motif se brode sous les yeux (points, sauts, coupes), à vitesse réglable."""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider,
                               QVBoxLayout, QWidget)

from core.design_check import estimate_seconds, format_duration
from core.i18n import tr
from core.preview.playback import Playback
from ui import popin, style
from ui.theme import tokens as tk
from ui.thumbs import threads_are_light

MARGIN = 18
TICK_MS = 30
SPEEDS = (1, 4, 16, 64)         # pas par tic


class _Canvas(QWidget):
    def sizeHint(self) -> QSize:
        return QSize(640, 480)


class StitchPlayer(QWidget):
    def __init__(self, pb: Playback, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pb = pb
        self.pos = 0                                # nombre de pas appliqués
        self._drawn = 0                             # pas déjà peints dans le cache
        self._img: QImage | None = None
        self._scale, self._ox, self._oy = 1.0, 0.0, 0.0
        self._bg = tk.qcolor(tk.JOUR.paper_dark if threads_are_light(pb.rgbs) else tk.JOUR.paper)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

        self.canvas = _Canvas()
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.canvas.setMinimumSize(240, 200)
        self.canvas.paintEvent = self._paint
        self.canvas.resizeEvent = self._resized
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, len(pb.steps))
        style.name(self.slider, tr("Position dans la lecture"))
        self.slider.valueChanged.connect(self.seek)
        self.play_btn = QPushButton(tr("Lancer"))
        style.name(self.play_btn, tr("Lancer ou suspendre la lecture"))
        self.play_btn.clicked.connect(self.toggle)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"×{s}", s)
        style.name(self.speed, tr("Vitesse de lecture"))
        self.label = QLabel()
        self.label.setProperty("role", "secondary")
        bar = QHBoxLayout()
        bar.addWidget(self.play_btn)
        bar.addWidget(self.speed)
        bar.addWidget(self.slider, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.canvas, 1)
        lay.addLayout(bar)
        lay.addWidget(self.label)
        self._total_s = self._elapsed_s(len(pb.steps))
        self._update_label()

    # --- lecture
    @property
    def playing(self) -> bool:
        return self._timer.isActive()

    def toggle(self) -> None:
        if self.playing:
            self._timer.stop()
            self.play_btn.setText(tr("Lancer"))
            return
        if self.pos >= len(self.pb.steps):
            self.slider.setValue(0)
        self._timer.start()
        self.play_btn.setText(tr("Pause"))

    def _tick(self) -> None:
        self.slider.setValue(min(len(self.pb.steps), self.pos + self.speed.currentData()))
        if self.pos >= len(self.pb.steps):
            self.toggle()

    def seek(self, n: int) -> None:
        self.pos = max(0, min(len(self.pb.steps), n))
        if self.slider.value() != self.pos:
            self.slider.setValue(self.pos)
        self._update_label()
        self.canvas.update()

    def _elapsed_s(self, n: int) -> int:
        if n == 0:
            return 0
        return estimate_seconds(self.pb.stitched[n - 1], self.pb.trims[n - 1], self.pb.steps[n - 1][3])

    def _update_label(self) -> None:
        n, pb = self.pos, self.pb
        self.label.setText(tr("Point {n} / {total} · couleur {k}/{ks} · ≈ {el} / {tot}").format(
            n=pb.stitched[n - 1] if n else 0, total=pb.stitched[-1], k=(pb.steps[n - 1][3] if n else 0) + 1,
            ks=len(pb.rgbs), el=format_duration(self._elapsed_s(n)), tot=format_duration(self._total_s)))

    # --- dessin
    def _resized(self, _e) -> None:
        self._img = None            # ajustement recalculé, tout est repeint

    def _map(self, x: float, y: float) -> QPointF:
        return QPointF(self._ox + x * self._scale, self._oy + y * self._scale)

    def _paint_steps(self, p: QPainter, a: int, b: int) -> None:
        steps = self.pb.steps
        for i in range(a, b):
            kind, x, y, blk = steps[i]
            prev = steps[i - 1] if i else steps[i]
            p0, p1 = self._map(prev[1], prev[2]), self._map(x, y)
            if kind == "stitch":
                p.setPen(QPen(QColor.fromRgb(self.pb.rgbs[blk]), 1.2))
                p.drawLine(p0, p1)
            elif kind == "trim":
                p.setPen(QPen(tk.qcolor(tk.JOUR.paper_text), 1))
                p.drawLine(p1 + QPointF(-3, -3), p1 + QPointF(3, 3))
                p.drawLine(p1 + QPointF(-3, 3), p1 + QPointF(3, -3))
            else:                   # jump, color : déplacement non cousu
                pen = QPen(tk.qcolor(tk.JOUR.paper_text), 0.6, Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.drawLine(p0, p1)

    def _paint(self, _e) -> None:
        c = self.canvas
        w, h = c.width(), c.height()
        if self._img is None or self._img.size() != c.size() * c.devicePixelRatio():
            x0, y0, x1, y1 = self.pb.bounds
            self._scale = min((w - 2 * MARGIN) / max(1.0, x1 - x0), (h - 2 * MARGIN) / max(1.0, y1 - y0))
            self._ox = (w - (x1 - x0) * self._scale) / 2 - x0 * self._scale
            self._oy = (h - (y1 - y0) * self._scale) / 2 - y0 * self._scale
            self._img = QImage(c.size() * c.devicePixelRatio(), QImage.Format.Format_ARGB32_Premultiplied)
            self._img.setDevicePixelRatio(c.devicePixelRatio())
            self._img.fill(self._bg)
            self._drawn = 0
        if self.pos < self._drawn:      # retour en arrière : repeindre depuis le début
            self._img.fill(self._bg)
            self._drawn = 0
        if self.pos > self._drawn:
            ip = QPainter(self._img)
            ip.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint_steps(ip, self._drawn, self.pos)
            ip.end()
            self._drawn = self.pos
        p = QPainter(c)
        p.drawImage(0, 0, self._img)
        if self.pos:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(tk.JOUR.accent))
            s = self.pb.steps[self.pos - 1]
            p.drawEllipse(self._map(s[1], s[2]), 3.5, 3.5)
        p.end()


class StitchPlayerDialog(QDialog):
    def __init__(self, pb: Playback, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)               # la hauteur suit le dessin (popin)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)
        self.player = StitchPlayer(pb)
        lay = QVBoxLayout(self)
        lay.addWidget(self.player)
        popin.embed(self)


def open_playback(parent: QWidget | None, path: str) -> None:
    """Ouvre la lecture du fichier `path` ; message d'erreur si le fichier est illisible ou sans point."""
    from core.preview.playback import load_playback
    from ui import dialogs
    pb = load_playback(path) if path else None
    if pb is None:
        dialogs.notify(parent, tr("Lecture point par point"), tr("Ce fichier ne peut pas être rejoué."))
        return
    dlg = StitchPlayerDialog(pb, os.path.basename(path), parent)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.show()
