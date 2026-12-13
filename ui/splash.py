"""Écran de démarrage : logo, nom et « Chargement… » peints dans un QSplashScreen sans bordure."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QSplashScreen

from core.i18n import tr
from ui import anim
from ui.theme.illustrations import BRANDING, pixmap
from ui.theme.tokens import Tokens, qcolor

W, H, LOGO = 360, 240, 96
FADE_MS = 150


def create(t: Tokens) -> QSplashScreen:
    """Splash aux couleurs du thème `t` (jetons résolus par l'appelant : la fenêtre n'existe pas encore)."""
    scr = QGuiApplication.primaryScreen()
    dpr = scr.devicePixelRatio() if scr else 1.0
    px = QPixmap(round(W * dpr), round(H * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(qcolor(t.left_b))
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.drawPixmap(round((W - LOGO) / 2), 36, pixmap("logo-mark", LOGO, t.accent, BRANDING, dpr))
    font = QFont(p.font())
    font.setPointSize(18)
    font.setBold(True)
    p.setFont(font)
    p.setPen(qcolor(t.text))
    p.drawText(0, 150, W, 32, Qt.AlignmentFlag.AlignCenter, "Broderie Catalogue")
    font.setPointSize(11)
    font.setBold(False)
    p.setFont(font)
    p.setPen(qcolor(t.text2))
    p.drawText(0, 190, W, 24, Qt.AlignmentFlag.AlignCenter, tr("Chargement…"))
    p.end()
    return QSplashScreen(px, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)


def finish(splash: QSplashScreen | None) -> None:
    """Fondu de sortie puis fermeture ; sans animation (réduire les animations), fermeture immédiate."""
    if splash is None:
        return

    def done() -> None:
        splash.close()
        splash.deleteLater()

    anim.value(splash, 1.0, 0.0, splash.setWindowOpacity, done, FADE_MS)
