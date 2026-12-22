"""Conventions visuelles macOS : police système, couleurs de QPalette uniquement."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QWidget

from core import i18n

MIN_POINT_SIZE = 11.0

_NNBSP, _NBSP = "\u202f", "\u00a0"
_RE_THIN = re.compile(r" (?=[;!?])")                       # avant ; ! ? : espace insécable fine
_RE_COLON = re.compile(r" (?=:)")                          # avant « : »
_RE_GUILLEMETS = re.compile(r"(?<=«) | (?=»)")             # après « et avant »
_RE_UNIT = re.compile(r"(?<=\d) (?=(?:mm|Mo|Ko|Go|%|pts)(?!\w))")


def nbsp(text: str) -> str:
    """Typographie : français = espaces insécables (les espaces déjà insécables ne sont pas touchées).
    shortcut: ne retouche que les espaces existantes, n'en ajoute jamais ; à n'appliquer qu'aux points d'entrée."""
    if i18n.language() != "en":                  # en anglais : pas d'espace avant « : ; ! ? » ni dans les guillemets
        text = _RE_THIN.sub(_NNBSP, text)
        text = _RE_COLON.sub(_NBSP, text)
        text = _RE_GUILLEMETS.sub(_NBSP, text)
    return _RE_UNIT.sub(_NBSP, text)


def tabular(font: QFont) -> QFont:
    """Copie de `font` à chiffres tabulaires (colonnes de nombres alignées), si la police les propose."""
    out = QFont(font)
    try:
        out.setFeature("tnum", 1)
    except (TypeError, AttributeError):
        pass
    return out


def ensure_min_font(app: QApplication) -> None:
    """Garde la police système mais garantit une taille d'au moins 11 pt."""
    font = QFont(app.font())
    if font.pointSizeF() < MIN_POINT_SIZE:
        font.setPointSizeF(MIN_POINT_SIZE)
        app.setFont(font)


def secondary_label(text: str = "", wrap: bool = True) -> QLabel:
    """Texte secondaire : text2 plein via le QSS role="secondary" (PlaceholderText est rendu à ~50 % d'alpha)."""
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setProperty("role", "secondary")
    return lab


def name(widget: QWidget, accessible: str, description: str = "") -> None:
    """Nom (et description) d'accessibilité pour VoiceOver."""
    widget.setAccessibleName(accessible)
    if description:
        widget.setAccessibleDescription(description)


# --- calculs de couleur (accessibilité) ---------------------------------------------------
# Alignement horizontal partagé (px) : bord du texte de la sidebar (marge de section 6 + padding d'en-tête 4)
# et bord gauche du contenu de la colonne centrale (barre de filtres, tirette du nuancier).
SIDEBAR_TEXT_X = 10
CENTER_CONTENT_X = 12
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


# Panneau droit de l'Atelier : une seule marge horizontale (onglets, listes, pieds, en-têtes et corps de section) et un seul
# espacement vertical entre blocs.
PANEL_X = 6
PANEL_GAP = 6
TILE_PT = 10                      # libellé des tuiles de type de point (QSS globale et mesure de la tuile)

HIT = 28                          # zone de clic (px) des boutons-icônes ; l'icône garde sa taille

# Échelle d'espacement (px) : grille de 4 avec demi-pas 2 et 6. Une valeur hors échelle s'arrondit vers le haut pour une
# marge (air), vers le bas pour un écart entre éléments (densité). Les bordures de 1 px restent littérales.
SP_XXS, SP_XS, SP_S, SP_M, SP_L, SP_XL, SP_XXL, SP_3XL = 2, 4, 6, 8, 12, 16, 20, 24
CARD_MARGINS = (SP_XL, SP_L, SP_XL, SP_L)        # cartes et bandeaux à l'intérieur des dialogues


class StatusLabel(QLabel):
    """Message d'état : masqué tant qu'il est vide (pas de ligne blanche sous un bouton). Ne pas forcer
    `setVisible` de l'extérieur : seul le texte décide."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - surcharge Qt
        super().setText(text)
        # shortcut: sans parent, on ne l'affiche pas (ce serait une fenêtre) ; poser le texte après l'ajout au layout
        if self.parentWidget() is not None or not text:
            self.setVisible(bool(text))


class ElidedLabel(QLabel):
    """Texte élidé au milieu (le texte complet reste en infobulle)."""

    def __init__(self, role: str = "secondary") -> None:
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setProperty("role", role)

    def set_full(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle,
                                                   max(20, self.width())))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._elide()
