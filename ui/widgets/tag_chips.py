"""Pastilles des niveaux de tag actifs (famille, tag) posées DANS le champ de recherche, avant le texte."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QWidget

from core.i18n import tr
from ui import style


class TagChips(QWidget):
    closed = Signal(object)             # filtre à appliquer (un niveau plus haut, ou « tout »)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self.setVisible(False)

    def set_items(self, items: list[tuple[str, object]]) -> None:
        """`items` : (nom, filtre appliqué à la fermeture), du plus général au plus précis."""
        while self._lay.count():
            old = self._lay.takeAt(0).widget()
            old.hide()                  # sinon la pastille reste peinte jusqu'au deleteLater
            old.deleteLater()
        for name, target in items:
            chip = QFrame()
            chip.setProperty("role", "chip")
            chip.setProperty("compact", True)
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(8, 0, 2, 0)
            cl.setSpacing(0)
            cl.addWidget(QLabel(name))
            x = QToolButton()
            x.setProperty("role", "chipx")
            x.setText("×")
            x.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            style.name(x, tr("Retirer le filtre : {name}", name=name))
            x.clicked.connect(lambda _c=False, t=target: self.closed.emit(t))
            cl.addWidget(x)
            self._lay.addWidget(chip)
            chip.show()                 # le layout ne montre un enfant ajouté que plus tard : adjustSize le verrait vide
        self.setVisible(bool(items))
        self.adjustSize()
