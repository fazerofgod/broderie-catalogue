"""En-tête qui défile avec la grille au lieu de rester docké en haut.

La molette vers le bas replie d'abord l'en-tête (le contenu ne bouge pas : défilement naturel), puis la grille
défile. Tout autre défilement (barre, clavier, sélection hors champ) le replie d'un coup ; revenu tout en haut
(valeur 0, y compris après une nouvelle recherche), il se déplie.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

QWIDGETSIZE_MAX = (1 << 24) - 1
WHEEL_NOTCH_PX = 40                     # souris à crans : 1 cran (120) ≈ 40 px


class CollapsingHeader(QObject):
    def __init__(self, header: QWidget, view: QAbstractScrollArea) -> None:
        super().__init__(header)
        self.header, self.view = header, view
        header.setMinimumHeight(0)
        view.viewport().installEventFilter(self)
        view.verticalScrollBar().valueChanged.connect(self._scrolled)

    def full(self) -> int:
        return self.header.sizeHint().height()

    def shown(self) -> int:
        m = self.header.maximumHeight()
        return self.full() if m >= QWIDGETSIZE_MAX else m

    def set_shown(self, h: int) -> None:
        full = self.full()
        h = max(0, min(full, int(h)))
        self.header.setMaximumHeight(QWIDGETSIZE_MAX if h >= full else h)

    def _scrolled(self, v: int) -> None:
        if v <= 0:
            self.set_shown(self.full())
        elif self.shown() > 0:
            self.set_shown(0)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.Wheel and self.view.verticalScrollBar().maximum() > 0:
            dy = e.pixelDelta().y() or e.angleDelta().y() * WHEEL_NOTCH_PX / 120
            if dy < 0 and self.shown() > 0:          # vers le bas : l'en-tête part d'abord
                self.set_shown(self.shown() + dy)
                return True
        return False
