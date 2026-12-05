"""Pastille de couleur : remplissage, texture de fil optionnelle, code et badge de stock."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from core.paths import resource_path
from ui.theme import tokens as tk
from ui.widgets.color_model import tokens_for

TEXTURE_OPACITY = 0.35
_texture: list[QPixmap] = []            # chargée une seule fois


def texture() -> QPixmap:
    if not _texture:
        _texture.append(QPixmap(str(resource_path("assets", "textures", "thread.png"))))
    return _texture[0]


def text_on(color: QColor) -> QColor:
    return tk.qcolor("black" if color.lightness() > 140 else "white")


class Swatch(QWidget):
    clicked = Signal()

    def __init__(self, size: int = 44, radius: float = 8, caption: str = "", clickable: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = tk.qcolor("lightgray")
        self._textured = False
        self._caption = caption
        self._qty = 0
        self._selected = False
        self._radius = radius
        self._clickable = clickable
        self.setFixedSize(QSize(size, size))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_color(self, hex_: str) -> None:
        self._color = tk.qcolor(hex_)
        self.update()

    def set_texture(self, on: bool) -> None:
        self._textured = bool(on)
        self.update()

    def set_qty(self, qty: int) -> None:
        self._qty = max(0, int(qty))
        self.update()

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.update()

    def stretch(self, height: int) -> None:
        """Pleine largeur disponible, hauteur fixe (aperçu de la carte de détail)."""
        self.setMinimumSize(0, height)
        self.setMaximumSize(16777215, height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_size(self, size: int) -> None:
        self.setFixedSize(QSize(size, size))

    def mousePressEvent(self, e) -> None:
        if self._clickable and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def keyPressEvent(self, e) -> None:
        if self._clickable and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, self._radius, self._radius)
        p.fillPath(path, self._color)
        tex = texture()
        if self._textured and not tex.isNull():
            p.save()
            p.setClipPath(path)
            p.setOpacity(TEXTURE_OPACITY)
            p.drawTiledPixmap(self.rect(), tex)
            p.restore()
        t = tokens_for(self)
        hot = self._selected or self.hasFocus()
        p.setPen(QPen(tk.qcolor(t.accent), 2.0) if hot else QPen(tk.alpha(t.text2, 0.45)))
        p.drawPath(path)
        if self._caption:
            f = QFont(self.font())
            f.setPointSizeF(max(8.0, f.pointSizeF() - 2))
            p.setFont(f)
            p.setPen(text_on(self._color))
            p.drawText(self.rect().adjusted(0, 0, 0, -2), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                       self._caption)
        if self._qty:
            f = QFont(self.font())
            f.setPointSizeF(max(8.0, f.pointSizeF() - 3))
            f.setBold(True)
            p.setFont(f)
            txt = f"×{self._qty}"
            w = p.fontMetrics().horizontalAdvance(txt) + 8
            badge = QRectF(self.width() - w - 2, 2, w, 14)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(t.accent))
            p.drawRoundedRect(badge, 7, 7)
            p.setPen(tk.qcolor("white"))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, txt)
