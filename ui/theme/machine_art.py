"""Illustration vectorielle originale d'une machine à broder type B 570 QE (aucune image du fabricant)."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QImageReader, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui.theme.tokens import Tokens

RATIO = 64 / 48

_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 48">
<rect x="4" y="38.500" width="56" height="5" rx="2.500" fill="{shade}"/>
<path d="M14 9.500 Q14 5 18.500 5 H54 Q59 5 59 10 V39 H45.500 V22.500 Q45.500 19.500 42.500 19.500 H26 V24.500 H14 Z"
 fill="{body}" stroke="{line}" stroke-width="1"/>
<path d="M14 9.500 Q14 5 18.500 5 H54 Q59 5 59 10 V11.500 H14 Z" fill="{top}"/>
<rect x="47.300" y="14" width="9.400" height="13" rx="1.500" fill="{screen}"/>
<path d="M49.500 24 q2 -6 5 -7" fill="none" stroke="{thread}" stroke-width="1.200" stroke-linecap="round"/>
<circle cx="52" cy="32.500" r="2.800" fill="{top}" stroke="{line}" stroke-width=".8"/>
<rect x="17" y="24.500" width="6" height="4.500" rx="1" fill="{top}" stroke="{line}" stroke-width=".8"/>
<path d="M20 29 V34.500" stroke="{line}" stroke-width="1.400" stroke-linecap="round"/>
<rect x="7" y="33.500" width="31" height="5.500" rx="2" fill="{body}" stroke="{line}" stroke-width="1"/>
<rect x="9" y="31.800" width="23" height="3" rx="1.500" fill="none" stroke="{thread}" stroke-width="1.300"/>
<path d="M27 5 V2.500 M27 2.500 H34 M34 2.500 V5" stroke="{line}" stroke-width="1" fill="none" stroke-linecap="round"/>
<circle cx="18.500" cy="15.500" r="1.300" fill="{thread}"/>
</svg>"""


def _svg(t: Tokens) -> bytes:
    light = dict(body="#fdfdfd", top="#e9e9ee", line="#9a9aa6", shade="#d9d9e0", screen="#33333c")
    dark = dict(body="#e9e9ee", top="#cfcfd8", line="#70707c", shade="#34353d", screen="#1c1d21")
    return _SVG.format(thread="#d8414f", **(dark if t.dark else light)).encode()


def pixmap(t: Tokens, width: int, dpr: float = 2.0, custom: str | None = None) -> QPixmap:
    """Illustration à `width` px ; `custom` : image choisie par l'utilisateur (repli si illisible)."""
    h = round(width / RATIO)
    px = QPixmap(round(width * dpr), round(h * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    drawn = False
    if custom:
        rd = QImageReader(custom)
        rd.setAutoTransform(True)
        size = rd.size()
        if size.isValid():
            rd.setScaledSize(size.scaled(px.size(), Qt.AspectRatioMode.KeepAspectRatio))
            img = rd.read()
            if not img.isNull():
                p.drawImage((px.width() - img.width()) // 2, (px.height() - img.height()) // 2, img)
                drawn = True
    if not drawn:
        QSvgRenderer(QByteArray(_svg(t))).render(p, QRectF(0, 0, px.width(), px.height()))
    p.end()
    px.setDevicePixelRatio(dpr)
    return px
