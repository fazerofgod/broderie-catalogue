"""Aide-mémoire des raccourcis clavier (⌘/) : lecture seule, groupé, avec recherche."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from core.i18n import tr
from core.shortcuts import Shortcuts
from ui import popin
from ui import style
from ui.widgets.fit_list import FitTree
from ui.widgets.settings.base import fold, search_field

_MODS = (("Meta", "⌃"), ("Alt", "⌥"), ("Shift", "⇧"), ("Ctrl", "⌘"))        # ordre d'écriture macOS


def _keys() -> dict:
    return {"Return": "↩", "Enter": "⌤", "Up": "↑", "Down": "↓", "Left": "←", "Right": "→", "Escape": "⎋",
             "Space": tr("Espace"), "Backspace": "⌫", "Delete": "⌦", "Tab": "⇥"}


def pretty(seq: str) -> str:
    """« Ctrl+Shift+F » -> « ⇧⌘F » ; « » -> « — » (action sans raccourci)."""
    if not seq:
        return "—"
    parts = seq[:-1].split("+") if seq.endswith("++") else seq.split("+")
    key = "+" if seq.endswith("++") else parts.pop()
    mods = "".join(sym for name, sym in _MODS if name in parts)
    return mods + _keys().get(key, key)


class ShortcutsHelp(QDialog):
    def __init__(self, shortcuts: Shortcuts, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shortcuts = shortcuts
        self.setWindowTitle(tr("Raccourcis clavier"))
        self.setMinimumWidth(540)               # la hauteur suit les raccourcis (popin) ; la liste défile au plafond
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)
        self.search = search_field(tr("Rechercher un raccourci"), tr("Rechercher une action ou un raccourci"))
        self.tree = FitTree()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([tr("Action"), tr("Raccourci")])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        style.name(self.tree, tr("Liste des raccourcis clavier"))
        lay = QVBoxLayout(self)
        lay.addWidget(self.search)
        lay.addWidget(self.tree, 1)
        self.search.textChanged.connect(self.refresh)
        self.refresh()
        self.search.setFocus()
        popin.embed(self)

    def refresh(self, *_a) -> None:
        words = fold(self.search.text()).split()
        self.tree.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        for d in self._shortcuts.actions():
            shown = pretty(d.current)
            if words and not all(w in fold(f"{d.label} {d.group} {shown} {d.current}") for w in words):
                continue
            g = groups.get(d.group)
            if g is None:
                g = groups[d.group] = QTreeWidgetItem([d.group])
                g.setFlags(Qt.ItemFlag.ItemIsEnabled)
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                self.tree.addTopLevelItem(g)
            it = QTreeWidgetItem(g, [d.label, shown])
            it.setToolTip(1, d.current or tr("Aucun raccourci"))
        self.tree.expandAll()
