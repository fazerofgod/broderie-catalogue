"""Arbre des étiquettes : familles repliables, étiquettes en enfants, glisser-déposer sans déplacement Qt.

Chaque élément porte une CLÉ (`ROLE_KEY`) : id (int) pour une étiquette, « f:<id> » / « f:none » pour une
famille / « Sans famille », ou une chaîne spéciale (« all », « none », « pending »). Le widget n'écrit jamais
dans les données : un dépôt émet `drop_requested(clés glissées, clé cible, position)` et le panneau décide."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget

from ui import style

ROLE_KEY = Qt.ItemDataRole.UserRole
FAMILY_PREFIX = "f:"


def family_key(family_id: int | None) -> str:
    return FAMILY_PREFIX + ("none" if family_id is None else str(family_id))


def is_family_key(key: object) -> bool:
    return isinstance(key, str) and key.startswith(FAMILY_PREFIX)


def family_of(key: object) -> int | None:
    """Id de famille d'une clé de famille (None pour « Sans famille »)."""
    tail = str(key)[len(FAMILY_PREFIX):]
    return None if tail == "none" else int(tail)


class TagTree(QTreeWidget):
    drop_requested = Signal(list, object, str)      # clés glissées, clé cible, « on » | « above » | « below »

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        style.name(self, "Familles de mots-clés", "Arbre des familles et des mots-clés ; glisser pour réorganiser")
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
