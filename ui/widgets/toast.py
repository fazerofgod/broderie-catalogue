"""Message bref en bas de la grille (envoi, scan, favori) ; ne prend jamais le focus."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from core.i18n import tr
from ui import a11y, anim, style

SHOW_MS = 2600
MARGIN = 18                                        # marge sous le toast (bord du host) ou au-dessus d'un obstacle
AVOID_GAP = 12                                     # écart au-dessus d'une barre flottante (absorbe le soulèvement au survol)


class Toast(QFrame):
    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self.setProperty("role", "toast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._host = host
        self._out = None
        self._gen = 0
        self._avoid: list[QWidget] = []
        self.label = QLabel()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.addWidget(self.label)
        self.action_btn = QPushButton()                # « Annuler » d'un message annulable ; absent sans action
        self.action_btn.setFlat(True)
        self.action_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_btn.clicked.connect(self._clicked)
        style.name(self.action_btn, tr("Annuler le retrait"))     # nom remplacé par le libellé de l'action à chaque message
        self.action_btn.hide()
        lay.addWidget(self.action_btn)
        self._action = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._leave)
        host.installEventFilter(self)
        self.hide()

    def say(self, text: str, ms: int = SHOW_MS, action: tuple[str, Callable[[], None]] | None = None) -> None:
        """`action` = (libellé, rappel) : bouton cliquable (le toast cesse d'être transparent à la souris) ; le minuteur
        est suspendu pendant le survol."""
        self._action = action
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, action is None)
        self.action_btn.setVisible(action is not None)
        if action is not None:
            self.action_btn.setText(action[0])
            style.name(self.action_btn, action[0])
        self.label.setText(style.nbsp(text))
        style.name(self, text)
        a11y.announce(f"{text}. {action[0]}" if action else text)
        self.layout().activate()
        self.adjustSize()
        self._place()
        self._gen += 1                                # invalide une sortie en cours
        was_visible = self.isVisible()
        anim.stop(self._out)
        self.setGraphicsEffect(None)
        self.show()
        self.raise_()
        if not was_visible:
            anim.fade_in(self, anim.FAST)             # entrée en fondu ; un message qui en remplace un reste en place
        self._timer.start(max(ms, 1800 + 55 * len(text)))      # une phrase longue reste lisible (~4 s pour 40 mots)

    def _clicked(self) -> None:
        action, self._action = self._action, None
        self._timer.stop()
        self._leave()                                  # d'abord : l'action peut afficher son propre message
        if action is not None:
            action[1]()

    def enterEvent(self, e) -> None:
        if self._action is not None:
            self._timer.stop()                         # survolé : le message reste le temps de cliquer
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if self._action is not None and self.isVisible():
            self._timer.start(1200)
        super().leaveEvent(e)

    def _leave(self) -> None:
        """Sortie en fondu (immédiate si les animations sont coupées)."""
        gen = self._gen
        self._out = anim.fade_out(self, anim.FAST, lambda: self._hidden() if gen == self._gen else None)

    def _hidden(self) -> None:
        self.hide()
        self._action = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)      # remis : un toast sans action ne capte rien

    def avoid(self, widget: QWidget) -> None:
        """Barre flottante en bas du host (tirette, bloc épinglé…) au-dessus de laquelle le toast se pose quand elle est
        visible et recouvre sa largeur."""
        self._avoid.append(widget)
        widget.installEventFilter(self)

    def _bottom(self, x: int, w: int) -> int:
        """Bord bas du toast (coordonnées du host) : au-dessus des obstacles visibles qui le croisent à l'horizontale."""
        bottom = self._host.height() - MARGIN
        for o in self._avoid:
            if not o.isVisible():
                continue
            r = QRect(self._host.mapFromGlobal(o.mapToGlobal(QPoint(0, 0))), o.size())
            if r.right() >= x and r.left() <= x + w and r.top() < self._host.height():
                bottom = min(bottom, r.top() - AVOID_GAP)
        return bottom

    def _place(self) -> None:
        w = min(self.sizeHint().width(), max(120, self._host.width() - 32))
        h = self.sizeHint().height()
        self.resize(w, h)
        x = (self._host.width() - w) // 2
        self.move(x, self._bottom(x, w) - h)

    def eventFilter(self, obj, e) -> bool:
        if self.isVisible() and (obj is self._host and e.type() == QEvent.Type.Resize
                                 or obj in self._avoid and e.type() in (QEvent.Type.Show, QEvent.Type.Hide,
                                                                        QEvent.Type.Resize)):
            self._place()
        return False
