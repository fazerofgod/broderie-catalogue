"""Logo et illustrations SVG (assets/branding, assets/illustrations), rendus HiDPI comme ui/theme/icons.py.

Un SVG qui écrit `currentColor` est recoloré avec le jeton passé en `color` (suit le thème) ;
`subs` remplace d'autres marqueurs (le logo tricolore écrit `var(--text2)` et `var(--accent)`).
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from core.paths import resource_path

BRANDING, ILLUSTRATIONS = "branding", "illustrations"


def pixmap(name: str, width: int, color: str | None = None, folder: str = ILLUSTRATIONS,
           dpr: float | None = None, subs: dict[str, str] | None = None) -> QPixmap:
    """Pixmap de `assets/<folder>/<name>.svg` à la largeur demandée (proportions gardées) ; vide si absent."""
    path = resource_path("assets", folder, f"{name}.svg")
    if not path.is_file():
        return QPixmap()
    data = path.read_bytes()
    if color:
        data = data.replace(b"currentColor", color.encode())
    for key, value in (subs or {}).items():
        data = data.replace(key.encode(), value.encode())
    renderer = QSvgRenderer(QByteArray(data))
    if not renderer.isValid():
        return QPixmap()
    size = renderer.defaultSize()
    height = round(width * size.height() / size.width()) if size.width() > 0 else width
    if dpr is None:
        scr = QGuiApplication.primaryScreen()
        dpr = scr.devicePixelRatio() if scr else 1.0
    px = QPixmap(round(width * dpr), round(height * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, px.width(), px.height()))
    p.end()
    px.setDevicePixelRatio(dpr)
    return px


def logo(width: int, t, dpr: float | None = None) -> QPixmap:
    """Logo tricolore aux couleurs du jeu de jetons `t` (lames texte / texte secondaire, aiguille accent)."""
    return pixmap("logo-mark", width, t.text, BRANDING, dpr, {"var(--text2)": t.text2, "var(--accent)": t.accent})
