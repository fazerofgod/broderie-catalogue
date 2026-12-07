"""Interrupteur à pastille animée ; reste un QCheckBox (API, clavier, accessibilité)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton, QWidget

from ui import anim
from ui.theme.tokens import for_palette, qcolor

TRACK_W, TRACK_H, GAP, MARGIN = 38, 22, 10, 2


class Switch(QCheckBox):
    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._pos = 1.0 if self.isChecked() else 0.0
        self._anim = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._on_toggled)

    # --- animation -------------------------------------------------------------
    def _on_toggled(self, on: bool) -> None:
        anim.stop(self._anim)
        self._anim = anim.value(self, self._pos, 1.0 if on else 0.0, self._set_pos)

    def _set_pos(self, v) -> None:
        self._pos = float(v)
        self.update()

    def setChecked(self, on: bool) -> None:      # noqa: N802 - API Qt
        super().setChecked(on)
        if not self.isVisible():                 # pas d'animation avant l'affichage
            anim.stop(self._anim)
            self._pos = 1.0 if self.isChecked() else 0.0

    # --- géométrie -------------------------------------------------------------
    def sizeHint(self) -> QSize:                 # noqa: N802
        fm = self.fontMetrics()
        w = TRACK_W + 2 * MARGIN
        if self.text():
            w += GAP + fm.horizontalAdvance(self.text())
        return QSize(w, max(TRACK_H + 2 * MARGIN, fm.height() + 6))

    def minimumSizeHint(self) -> QSize:          # noqa: N802
        return self.sizeHint()

    def hitButton(self, pos) -> bool:            # noqa: N802
        return self.rect().contains(pos)

    # --- dessin ----------------------------------------------------------------
    def paintEvent(self, _event) -> None:        # noqa: N802
        pal = self.palette()
        on = self.isEnabled()
        track_off = pal.color(QPalette.ColorRole.Mid)
        track_on = pal.color(QPalette.ColorRole.Highlight)
        knob = qcolor(for_palette(pal).handle)
        t = self._pos
        track = QColor.fromRgbF(*(a + (b - a) * t for a, b in zip(
            (track_off.redF(), track_off.greenF(), track_off.blueF()),
            (track_on.redF(), track_on.greenF(), track_on.blueF()))))
        if not on:
            track.setAlphaF(0.5)
            knob.setAlphaF(0.8)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = (self.height() - TRACK_H) / 2
        rect = QRectF(MARGIN, y, TRACK_W, TRACK_H)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(rect, TRACK_H / 2, TRACK_H / 2)
        d = TRACK_H - 6
        x = rect.left() + 3 + (TRACK_W - 6 - d) * t
        p.setBrush(knob)
        p.drawEllipse(QPointF(x + d / 2, rect.center().y()), d / 2, d / 2)
        if self.text():
            p.setPen(pal.color(QPalette.ColorGroup.Disabled if not on else QPalette.ColorGroup.Active,
                               QPalette.ColorRole.WindowText))
            tr = QRectF(rect.right() + GAP, 0, self.width() - rect.right() - GAP, self.height())
            p.drawText(tr, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        if self.hasFocus():
            ring = pal.color(QPalette.ColorRole.Highlight)
            p.setPen(QPen(ring, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), TRACK_H / 2 + 2, TRACK_H / 2 + 2)
        p.end()
