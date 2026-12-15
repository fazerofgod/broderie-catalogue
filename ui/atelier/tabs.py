"""Onglets de l'Atelier : un onglet = un modèle (AtelierDoc). Le « × » n'apparaît que sur l'onglet survolé."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTabBar, QToolButton

from core.atelier.document import AtelierDoc
from core.i18n import tr
from ui import style


def tab_title(doc: AtelierDoc) -> str:
    return ("• " if doc.dirty else "") + doc.title


class ModelTabBar(QTabBar):
    new_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._hover = -1
        self.setObjectName("AtelierTabs")                    # styles : QSS global (ui/theme/apply.py)
        self.plus = QToolButton(self)
        self.setTabsClosable(True)
        self.setMovable(False)
        self.setExpanding(False)
        self.setDrawBase(False)
        self.setMouseTracking(True)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.plus.setText("+")
        self.plus.setAutoRaise(True)
        self.plus.setToolTip(tr("Nouveau modèle"))
        style.name(self.plus, tr("Nouveau modèle"))
        self.plus.clicked.connect(self.new_requested)

    def add_doc(self, doc: AtelierDoc) -> int:
        i = self.addTab(tab_title(doc))
        self.setCurrentIndex(i)
        return i

    def set_title(self, i: int, doc: AtelierDoc) -> None:
        self.setTabText(i, tab_title(doc))
        self.setTabToolTip(i, doc.path or doc.title)

    # --- « × » au survol ---------------------------------------------------------------------------
    def close_visible(self, i: int) -> bool:
        """Le « × » de l'onglet `i` est-il montré ? Seulement sur l'onglet survolé."""
        return i == self._hover

    def set_hover(self, i: int) -> None:
        self._hover = i
        self._sync_close()

    def _sync_close(self) -> None:
        for i in range(self.count()):
            for side in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
                b = self.tabButton(i, side)
                if b is not None:
                    b.setVisible(self.close_visible(i))
                    style.name(b, tr("Fermer le modèle"))

    def tabLayoutChange(self) -> None:
        super().tabLayoutChange()
        self._sync_close()
        self._place_plus()

    def _place_plus(self) -> None:
        n = self.count()
        x = self.tabRect(n - 1).right() + 6 if n else 4
        self.plus.move(x, max(0, (self.height() - self.plus.sizeHint().height()) // 2))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place_plus()

    def mouseMoveEvent(self, e) -> None:
        self.set_hover(self.tabAt(e.position().toPoint()))
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:
        self.set_hover(-1)
        super().leaveEvent(e)
