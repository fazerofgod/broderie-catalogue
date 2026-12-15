"""Icône du .app (assets/icon.png, 1024×1024) depuis assets/branding/logo-mark.svg.

À relancer si le logo change : .venv/bin/python packaging/make_icon_png.py
Grille macOS : carré arrondi de 824 px centré (marges transparentes de 100 px).
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.theme.illustrations import logo  # noqa: E402
from ui.theme.tokens import JOUR  # noqa: E402

SIZE, TILE, MARK = 1024, 824, 560

app = QApplication([])
img = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor(JOUR.hover_strong))    # tuile gris clair derrière le logo (Dock)
m = (SIZE - TILE) / 2
p.drawRoundedRect(QRectF(m, m, TILE, TILE), TILE * 0.225, TILE * 0.225)
mark = logo(MARK, JOUR, dpr=1)
p.drawPixmap((SIZE - MARK) // 2, (SIZE - mark.height()) // 2, mark)
p.end()
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icon.png")
assert img.save(out), out
print(out)
