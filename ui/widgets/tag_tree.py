"""Arbre des tags : familles repliables, tags en enfants, glisser-déposer sans déplacement Qt.

Chaque élément porte une CLÉ (`ROLE_KEY`) : id (int) pour un tag, « f:<id> » / « f:none » pour une
famille / « Sans famille », ou une chaîne spéciale (« none », « pending » ; « sep » : filet de séparation inerte). Le widget n'écrit jamais
dans les données : un dépôt émet `drop_requested(clés glissées, clé cible, position)` et le panneau décide."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView

from core.i18n import tr
from ui import style
from ui.theme import tokens as tk
from ui.widgets.active_bar import ActiveBarTree

ROLE_KEY = Qt.ItemDataRole.UserRole
FAMILY_PREFIX = "f:"
ROW_HEIGHT = 24                  # hauteur d'une ligne (alignée sur `ROW` du panneau)
KEY_SEP = "sep"                  # filet discret entre les familles et les entrées de classement
SEP_HEIGHT = ROW_HEIGHT          # le QSS impose 24 px mini par ligne : filet tracé au milieu d'une ligne vide


def family_key(family_id: int | None) -> str:
    return FAMILY_PREFIX + ("none" if family_id is None else str(family_id))


def is_family_key(key: object) -> bool:
    return isinstance(key, str) and key.startswith(FAMILY_PREFIX)


def family_of(key: object) -> int | None:
    """Id de famille d'une clé de famille (None pour « Sans famille »)."""
    tail = str(key)[len(FAMILY_PREFIX):]
    return None if tail == "none" else int(tail)


class TagTree(ActiveBarTree):
    drop_requested = Signal(list, object, str)      # clés glissées, clé cible, « on » | « above » | « below »

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        style.name(self, tr("Familles de tags"), tr("Arbre des familles et des tags ; glisser pour réorganiser"))
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setIndentation(14)
        self.setExpandsOnDoubleClick(False)         # le double-clic renomme
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def content_height(self) -> int:
        """Hauteur de toutes les lignes visibles (familles dépliées, éléments masqués exclus), sans défilement."""
        def h(it) -> int:
            return SEP_HEIGHT if it.data(0, ROLE_KEY) == KEY_SEP else ROW_HEIGHT

        def rows(it) -> int:
            if it.isHidden():
                return 0
            return h(it) + (sum(rows(it.child(i)) for i in range(it.childCount())) if it.isExpanded() else 0)
        n = sum(rows(self.topLevelItem(i)) for i in range(self.topLevelItemCount()))
        return max(ROW_HEIGHT, n) + 2 * self.frameWidth()

    def drawRow(self, painter, option, index) -> None:
        if index.data(ROLE_KEY) == KEY_SEP:                      # simple filet : ni survol ni sélection
            if self.tokens is not None:
                r = option.rect
                painter.fillRect(10, r.center().y(), max(0, self.viewport().width() - 20), 1,
                                 tk.qcolor(self.tokens.border))
            return
        super().drawRow(painter, option, index)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, ROW_HEIGHT)

    def key_of(self, item) -> object:
        return None if item is None else item.data(0, ROLE_KEY)

    def draggable_keys(self) -> list:
        return [it.data(0, ROLE_KEY) for it in self.selectedItems()
                if it.flags() & Qt.ItemFlag.ItemIsDragEnabled]

    def find(self, key: object):
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            it = stack.pop(0)
            if it.data(0, ROLE_KEY) == key:
                return it
            stack += [it.child(i) for i in range(it.childCount())]
        return None

    def dropEvent(self, event) -> None:
        target = self.itemAt(event.position().toPoint())
        pos = self.dropIndicatorPosition()
        where = {QAbstractItemView.DropIndicatorPosition.AboveItem: "above",
                 QAbstractItemView.DropIndicatorPosition.BelowItem: "below"}.get(pos, "on")
        dragged = self.draggable_keys() if event.source() is self else []
        event.setDropAction(Qt.DropAction.IgnoreAction)     # jamais de déplacement par Qt (pas de suppression de la source)
        event.accept()
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        if target is not None and dragged:
            self.drop_requested.emit(dragged, target.data(0, ROLE_KEY), where)
