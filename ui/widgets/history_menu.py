"""Historique des recherches Explorer (chevron du champ vide) : volet collé sous le champ, une ligne par recherche
« texte (N) » + ×, « Tout supprimer » en lien en haut à droite. Se déroule vers le bas (fondu) et se replie."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from core import explore_saved
from core.i18n import tr
from ui import anim, style

ROW_H = 22


def _hot(w: QWidget, on: bool) -> None:
    w.setProperty("hot", on)
    w.style().unpolish(w)
    w.style().polish(w)


class _Row(QWidget):
    """Ligne : le survol ne change que la couleur du texte et du × (règles QSS `hot`)."""

    def __init__(self, pick: QToolButton, x: QToolButton) -> None:
        super().__init__()
        self._kids = (pick, x)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(0)
        lay.addWidget(pick, 1)
        lay.addWidget(x)
        self.setFixedHeight(ROW_H)

    def enterEvent(self, e) -> None:                                        # noqa: N802
        for k in self._kids:
            _hot(k, True)

    def leaveEvent(self, e) -> None:                                        # noqa: N802
        for k in self._kids:
            _hot(k, False)


class HistoryMenu(QFrame):
    chosen = Signal(str)            # recherche choisie : cache affiché puis actualisation discrète
    removed = Signal(str)           # × d'une ligne
    cleared = Signal()              # « Tout supprimer » (historique seulement, jamais les sauvegardées)

    def __init__(self, queries: list[str], parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setProperty("role", "histmenu")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.rows: dict[str, QWidget] = {}
        self._closing = False
        self._anim = None
        self.body = QWidget(self)
        lay = self._lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 2, 0, 6)
        lay.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 8, 0)
        top.addStretch(1)
        if queries:
            link = QPushButton(tr("Tout supprimer"))
            link.setProperty("role", "link")
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.clicked.connect(self._clear)
            top.addWidget(link)
        else:
            empty = QLabel(tr("Aucune recherche"))
            empty.setProperty("role", "secondary")
            top.insertWidget(0, empty)
        lay.addLayout(top)
        for q in queries:
            got = explore_saved.load(q)
            pick = QToolButton()
            pick.setText(f"{q} ({len(got[0])})" if got else q)
            pick.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            pick.setProperty("role", "histpick")
            pick.setCursor(Qt.CursorShape.PointingHandCursor)
            pick.clicked.connect(lambda _c=False, t=q: (self.close(), self.chosen.emit(t)))
            x = QToolButton()
            x.setText("×")
            x.setProperty("role", "histx")
            x.setCursor(Qt.CursorShape.PointingHandCursor)
            x.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            style.name(x, tr("Supprimer la recherche : {q}", q=q))
            x.clicked.connect(lambda _c=False, t=q: self._remove(t))
            row = _Row(pick, x)
            lay.addWidget(row)
            self.rows[q] = row

    def popup_under(self, field: QLineEdit) -> None:
        """Colle le volet sous `field` : du début de la zone de texte (après le signet) au bord droit du champ."""
        left = field.textMargins().left()
        w = max(120, field.width() - left)
        self.setFixedWidth(w)
        self.body.setFixedWidth(w)
        self._h = self._lay.sizeHint().height()
        self.body.setFixedHeight(self._h)
        self.move(field.mapToGlobal(QPoint(left, field.height())))
        self.setFixedHeight(1 if anim.enabled() else self._h)
        self.show()
        self._roll(0.0, 1.0)

    def _roll(self, a: float, b: float, done=None) -> None:
        def step(v: float) -> None:
            self.setFixedHeight(max(1, round(self._h * v)))
            self.setWindowOpacity(v)
        anim.stop(self._anim)
        self._anim = anim.value(self, a, b, step, done, anim.POPUP)

    def closeEvent(self, e: QCloseEvent) -> None:                           # noqa: N802
        """Fermeture (clic dehors, Échap, choix) : repli animé, puis masquage."""
        if self._closing or not self.isVisible() or not anim.enabled():
            e.accept()
            return
        e.ignore()
        self._closing = True
        self._roll(1.0, 0.0, self.hide)

    def _remove(self, q: str) -> None:
        row = self.rows.pop(q, None)
        if row is not None:
            row.hide()
            self._lay.removeWidget(row)
            self._h = self._lay.sizeHint().height()
            self.body.setFixedHeight(self._h)
            self.setFixedHeight(self._h)
        self.removed.emit(q)
        if not self.rows:
            self.close()

    def _clear(self) -> None:
        self.rows.clear()
        self.cleared.emit()
        self.close()
