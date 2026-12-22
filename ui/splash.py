"""Écran de démarrage (design Lovable) : logo, nom, « Chargement de la bibliothèque… », barre de progression et version."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QSplashScreen

from core.i18n import tr
from core.version import current_version
from ui import anim
from ui.theme.illustrations import logo
from ui.theme.tokens import Tokens, qcolor

W, H, LOGO = 360, 260, 88
TRACK_W, TRACK_H = 128, 2
FADE_MS = 200


def create(t: Tokens, version: str | None = None) -> QSplashScreen:
    """Splash aux couleurs du thème `t` (jetons résolus par l'appelant : la fenêtre n'existe pas encore) ;
    `version` : celle de l'application en cours par défaut."""
    scr = QGuiApplication.primaryScreen()
    dpr = scr.devicePixelRatio() if scr else 1.0
    px = QPixmap(round(W * dpr), round(H * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(qcolor(t.left_b))
    p = QPainter(px)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.drawPixmap(round((W - LOGO) / 2), 34, logo(LOGO, t, dpr))
    font = QFont(p.font())
    font.setPointSize(24)
    font.setWeight(QFont.Weight.DemiBold)
    p.setFont(font)
    p.setPen(qcolor(t.text))
    p.drawText(0, 142, W, 36, Qt.AlignmentFlag.AlignCenter, "Broderie Catalogue")
    font.setPointSize(11)
    font.setWeight(QFont.Weight.Normal)
    p.setFont(font)
    p.setPen(qcolor(t.text2))
    p.drawText(0, 186, W, 20, Qt.AlignmentFlag.AlignCenter, tr("Chargement de la bibliothèque…"))
    # shortcut: barre fixe (le tiers central) — la boucle d'événements est bloquée pendant la construction
    # de la fenêtre, une barre animée y resterait figée ; à animer si le chargement passe en tâche de fond.
    track = QRectF((W - TRACK_W) / 2, 222, TRACK_W, TRACK_H)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(qcolor(t.hover))
    p.drawRoundedRect(track, 1, 1)
    p.setBrush(qcolor(t.accent))
    p.drawRoundedRect(QRectF(track.x() + TRACK_W / 3, track.y(), TRACK_W / 3, TRACK_H), 1, 1)
    font.setPointSize(10)
    p.setFont(font)
    p.setPen(qcolor(t.text2))
    p.drawText(0, 234, W, 18, Qt.AlignmentFlag.AlignCenter, tr("Version {v}", v=version or current_version()))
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
