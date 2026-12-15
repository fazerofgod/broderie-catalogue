"""« Réorganiser… » : ordre des blocs de la barre latérale et des lignes de la bibliothèque."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from core.i18n import tr
from ui import popin
from ui import style
from ui.widgets.folders_tree import ROW_DEFS
from ui.widgets.sidebar import BLOCKS, BOTTOM

BLOCK_DEFS = tuple((b, t) for b, t in BLOCKS if b not in BOTTOM)


class _OrderList(QGroupBox):
    """Liste réordonnable (glisser-déposer ou ↑/↓) d'éléments (id, libellé)."""

    def __init__(self, title: str, defs: tuple, order: list[str]) -> None:
        super().__init__(title)
        self.defs, self.labels = defs, dict(defs)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        style.name(self.list, title)
        self.up, self.down = QPushButton("↑"), QPushButton("↓")
        style.name(self.up, tr("Monter l'élément sélectionné, {title}", title=title))
        style.name(self.down, tr("Descendre l'élément sélectionné, {title}", title=title))
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        btns = QVBoxLayout()
        btns.addWidget(self.up)
        btns.addWidget(self.down)
        btns.addStretch(1)
        row = QHBoxLayout(self)
        row.addWidget(self.list, 1)
        row.addLayout(btns)
        self.set_order(order)

    def set_order(self, ids: list[str]) -> None:
        self.list.clear()
        for i in ids:
            it = QListWidgetItem(tr(self.labels[i]))
            it.setData(Qt.ItemDataRole.UserRole, i)
            self.list.addItem(it)
        self.list.setCurrentRow(0)
        self.list.setFixedHeight(len(ids) * self.list.sizeHintForRow(0) + 8)      # courte : pas de vide

    def ids(self) -> list[str]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def move(self, d: int) -> None:
        r = self.list.currentRow()
        if 0 <= r + d < self.list.count():
            self.list.insertItem(r + d, self.list.takeItem(r))
            self.list.setCurrentRow(r + d)


class ReorderDialog(QDialog):
    def __init__(self, blocks: list[str], rows: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Réorganiser la barre latérale"))
        self.setMinimumWidth(460)
        self.blocks = _OrderList(tr("Ordre des blocs"), BLOCK_DEFS, blocks)
        self.rows = _OrderList(tr("Lignes de la bibliothèque"), ROW_DEFS, rows)
        note = QLabel(tr("Le bloc Machine reste en bas de la barre latérale."))
        note.setProperty("role", "secondary")
        self.reset_btn = QPushButton(tr("Rétablir l'ordre par défaut"))
        style.name(self.reset_btn, tr("Rétablir l'ordre par défaut"))
        self.reset_btn.clicked.connect(self.reset)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("OK")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Annuler"))
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        foot = QHBoxLayout()
        foot.addWidget(self.reset_btn)
        foot.addStretch(1)
        foot.addWidget(box)
        lay = QVBoxLayout(self)
        for w in (self.blocks, note, self.rows):
            lay.addWidget(w)
        lay.addLayout(foot)
        popin.embed(self)

    def reset(self) -> None:
        self.blocks.set_order([b for b, _t in BLOCK_DEFS])
        self.rows.set_order([s for s, _t in ROW_DEFS])

    def block_ids(self) -> list[str]:
        return self.blocks.ids()

    def row_ids(self) -> list[str]:
        return self.rows.ids()
