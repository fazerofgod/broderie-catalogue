"""Conventions visuelles macOS : police système, couleurs de QPalette uniquement."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QWidget

MIN_POINT_SIZE = 11.0


def ensure_min_font(app: QApplication) -> None:
    """Garde la police système mais garantit une taille d'au moins 11 pt."""
    font = QFont(app.font())
    if font.pointSizeF() < MIN_POINT_SIZE:
        font.setPointSizeF(MIN_POINT_SIZE)
        app.setFont(font)


def secondary_label(text: str = "", wrap: bool = True) -> QLabel:
    """Texte secondaire : rôle de palette (s'adapte au mode clair/sombre), même taille de police."""
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    lab.setProperty("role", "secondary")
    return lab


def name(widget: QWidget, accessible: str, description: str = "") -> None:
    """Nom (et description) d'accessibilité pour VoiceOver."""
    widget.setAccessibleName(accessible)
    if description:
        widget.setAccessibleDescription(description)


# --- calculs de couleur (accessibilité) ---------------------------------------------------
SECONDARY_ALPHA = 0.7      # >= 0,65 : le rôle PlaceholderText ne donne que ~3,95:1 en clair


def secondary_color(palette: QPalette) -> QColor:
    """Texte secondaire lisible (>= 4,5:1) : WindowText atténué par la transparence."""
    c = palette.color(QPalette.ColorRole.WindowText)     # copie par valeur
    c.setAlphaF(SECONDARY_ALPHA)
    return c


def composite(fg: QColor, bg: QColor) -> QColor:
    """Couleur opaque de `fg` (avec son alpha) posée sur `bg`."""
    a = fg.alphaF()
    return QColor.fromRgbF(fg.redF() * a + bg.redF() * (1 - a),
                           fg.greenF() * a + bg.greenF() * (1 - a),
                           fg.blueF() * a + bg.blueF() * (1 - a))


def _lin(v: float) -> float:
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def relative_luminance(c: QColor) -> float:
    return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())


def contrast_ratio(a: QColor, b: QColor) -> float:
    """Rapport de contraste WCAG entre deux couleurs opaques."""
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)
