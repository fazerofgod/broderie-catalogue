"""Listes et zones défilantes qui épousent leur contenu (popins adaptatives) : elles montrent tout, sans hauteur fixe ;
le défilement n'apparaît que si le conteneur est plafonné (popin plus haute que la fenêtre)."""
from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QPlainTextEdit, QListWidget, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
                               QTabWidget, QTreeWidget)

MIN_ROWS = 3                      # lignes toujours visibles quand la place manque


class FitList(QListWidget):
    """Hauteur préférée = toutes les lignes visibles (au moins une, pour que la liste vide reste un cadre lisible)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # une ligne longue est tronquée, pas défilée
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.model().rowsInserted.connect(lambda *_a: self.updateGeometry())
        self.model().rowsRemoved.connect(lambda *_a: self.updateGeometry())
        self.model().modelReset.connect(self.updateGeometry)

    def _rows_height(self, n: int | None = None) -> int:
        rows = [i for i in range(self.count()) if not self.item(i).isHidden()]
        hs = [max(self.sizeHintForRow(i), 1) for i in rows]
        if n is not None:
            hs = (hs + [hs[-1] if hs else 24] * n)[:n]
        return sum(hs or [24]) + 2 * self.frameWidth()

    def refit(self) -> None:
        """À appeler après un masquage de lignes (filtre) : le modèle n'émet rien."""
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self._rows_height())

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), self._rows_height(MIN_ROWS))


class FitScroll(QScrollArea):
    """Zone défilante dont la taille préférée est celle de son contenu (le défilement ne sert qu'au plafond)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)

    def sizeHint(self) -> QSize:
        w = self.widget()
        return w.sizeHint() + QSize(2 * self.frameWidth(), 2 * self.frameWidth()) if w is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), 120)


class FitTabs(QTabWidget):
    """Onglets dont la taille préférée est celle de la page affichée (QTabWidget prend sinon la plus haute des pages)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(lambda _i: self.updateGeometry())

    def _wrap(self, page: QSize) -> QSize:
        return QSize(page.width(), page.height() + self.tabBar().sizeHint().height() + 2)

    def sizeHint(self) -> QSize:
        w = self.currentWidget()
        return self._wrap(w.sizeHint()) if w is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        w = self.currentWidget()
        return self._wrap(w.minimumSizeHint()) if w is not None else super().minimumSizeHint()


class FitStack(QStackedWidget):
    """Pile dont la taille préférée est celle de la page affichée (et non de la plus haute)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(lambda _i: self.updateGeometry())

    def sizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super().minimumSizeHint()


class FitTable(QTableWidget):
    """Tableau dont la hauteur préférée montre toutes les lignes (le défilement ne sert qu'au plafond de la popin)."""

    def __init__(self, *a) -> None:
        super().__init__(*a)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        for sig in (self.model().rowsInserted, self.model().rowsRemoved):
            sig.connect(lambda *_a: self.updateGeometry())
        self.verticalHeader().sectionResized.connect(lambda *_a: self.updateGeometry())

    def sizeHint(self) -> QSize:
        h = self.horizontalHeader().height() + self.verticalHeader().length() + 2 * self.frameWidth()
        return QSize(super().sizeHint().width(), h)

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), 120)


class FitTree(QTreeWidget):
    """Arbre (déplié, sans sous-niveaux imbriqués) dont la hauteur préférée montre toutes les lignes visibles."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        for sig in (self.model().rowsInserted, self.model().rowsRemoved, self.model().modelReset):
            sig.connect(self._changed)

    def _changed(self, *_a) -> None:
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        n = sum(1 + self.topLevelItem(i).childCount() for i in range(self.topLevelItemCount()))
        row = max(self.sizeHintForRow(0), 22) if n else 22
        return QSize(super().sizeHint().width(), self.header().height() + max(n, 1) * row + 2 * self.frameWidth())

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), 160)


class FitText(QPlainTextEdit):
    """Texte lecture seule dont la hauteur suit le nombre de lignes (au moins 2) : pas de défilement interne."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.textChanged.connect(self.updateGeometry)

    def sizeHint(self) -> QSize:
        lines = max(2, round(self.document().size().height()))          # QPlainTextEdit : hauteur du document en lignes
        h = lines * self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin() + 2 * self.frameWidth()
        return QSize(super().sizeHint().width(), int(h))

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), 2 * self.fontMetrics().lineSpacing() + 12)
