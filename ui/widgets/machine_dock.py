"""Bloc Machine épinglé : carte flottante opaque par-dessus la zone de contenu (coin bas gauche)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QVBoxLayout, QWidget

from core.i18n import tr
from ui import anim, style
from ui.theme import tokens as tk

WIDTH = 268                 # largeur de la carte (hors marge d'ombre)
MARGIN = 14                 # distance au bord de la zone de contenu
SHADOW = 12                 # marge réservée à l'ombre autour de la carte
SLIDE = 10                  # glissement d'apparition (px)


class MachineOverlay(QWidget):
    """Hôte flottant du bloc Machine. Enfant de `host` (comme Toast) mais SANS transparence aux clics :
    la carte reste entièrement interactive (lien, menu « … », simulation, dépôt de motifs)."""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self.setObjectName("MachineOverlay")
        style.name(self, tr("Machine"), tr("Carte de la machine et de la clé : connexion, envoi, simulation"))
        self._host = host
        self._slide = 0
        self.panel = QFrame()
        self.panel.setProperty("role", "popup")             # surface opaque arrondie, bordure fine (QSS central)
        self._shadow = QGraphicsDropShadowEffect(self.panel)
        self._shadow.setBlurRadius(26)
        self._shadow.setOffset(0, 4)
        self._shadow.setColor(tk.alpha(tk.JOUR.shadow, 0.12))
        self.panel.setGraphicsEffect(self._shadow)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        outer.addWidget(self.panel)
        self._inner = QVBoxLayout(self.panel)
        self._inner.setContentsMargins(4, 6, 4, 6)
        self._inner.setSpacing(0)
        self.section = None
        host.installEventFilter(self)
        self.hide()

    # --- hébergement du bloc -------------------------------------------------------------------------
    def adopt(self, section) -> None:
        shown = not section.isHidden()
        self._inner.addWidget(section)
        section.setVisible(shown)                           # le re-parentage masque : on restaure l'état voulu
        self.section = section
        self._fit()

    def release(self):
        sec, self.section = self.section, None
        if sec is not None:
            self._inner.removeWidget(sec)
        self.hide()
        return sec

    def set_tokens(self, t: tk.Tokens) -> None:
        self._shadow.setColor(tk.alpha(t.shadow, 0.45 if t.dark else 0.12))

    # --- visibilité et position ----------------------------------------------------------------------
    def sync(self, wanted: bool, animate: bool = False) -> None:
        """Visible si épinglé ET bloc non masqué ; apparition en fondu + glissement court."""
        on = bool(wanted) and self.section is not None and not self.section.isHidden()
        if on == (not self.isHidden()):
            return
        if not on:
            self.hide()
            return
        self._fit()
        self.show()
        self.raise_()
        if animate:
            anim.fade_in(self, anim.NORMAL)
            anim.value(self, SLIDE, 0, self._set_slide, ms=anim.NORMAL)
        else:
            self._set_slide(0)

    def _set_slide(self, v: float) -> None:
        self._slide = int(v)
        self._place()

    def _fit(self) -> None:
        w = max(120, min(WIDTH, self._host.width() - 2 * (MARGIN - SHADOW)) if self._host.width() > 0 else WIDTH)
        if self.width() != w + 2 * SHADOW:
            self.setFixedWidth(w + 2 * SHADOW)
        lay = self.layout()
        lay.activate()
        h = max(lay.sizeHint().height(), lay.minimumSize().height())
        if self.height() != h:
            self.setFixedHeight(h)
        self._place()

    def _place(self) -> None:
        x = MARGIN - SHADOW
        y = self._host.height() - self.height() - (MARGIN - SHADOW) + self._slide
        self.move(QPoint(x, y))

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.LayoutRequest and not self.isHidden():
            ret = super().event(e)
            self._fit()
            return ret
        return super().event(e)

    def eventFilter(self, obj, e) -> bool:
        if obj is self._host and e.type() == QEvent.Type.Resize and not self.isHidden():
            self._fit()
        return False
