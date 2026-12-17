"""Onglet Séquence : arbre des blocs de couleur dans l'ordre de couture, les objets de chaque bloc en enfants."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from core.atelier.document import metrics
from core.i18n import tr, trn
from ui import style
from ui.atelier import rows
from ui.atelier.rows import BLOCK_ROLE, COUNT_ROLE, ROW_ROLE, HoverWatch, as_objects
from ui.atelier.sections import ThreadsSection, block_counts, recolor, sequence_rows
from ui.theme import tokens as tk


class _SequenceDelegate(rows.RowDelegate):
    def lead(self, index) -> str | None:
        return "skip" if index.parent().isValid() else ("open" if index.model().hasChildren(index) else None)

    def layout(self, option, index):
        z = super().layout(option, index)
        if not index.parent().isValid() and "icon" in z:
            z["swatch"] = z["icon"]                 # la pastille d'un bloc change son fil
        return z


class _SequenceTree(QTreeWidget):
    """Arbre dont le glisser-déposer n'est qu'une demande : `dropped(ligne cible, après ?)` ; l'ordre est recalculé puis l'arbre reconstruit."""
    dropped = Signal(object, bool)

    def dropEvent(self, e) -> None:
        pos = e.position().toPoint()
        it, where = self.itemAt(pos), self.dropIndicatorPosition()
        e.ignore()                                  # Qt ne déplace rien lui-même
        if it is not None:
            after = where == self.DropIndicatorPosition.BelowItem or (
                where == self.DropIndicatorPosition.OnItem and pos.y() > self.visualItemRect(it).center().y())
            self.dropped.emit(it.data(0, Qt.ItemDataRole.UserRole), after)


class SequenceTab(QWidget):
    """Un parent par bloc de couleur (œil, chevron, pastille, « N nom », points), les objets en enfants (œil, vignette, nom, ⚠, points).
    `objects` : l'onglet Calques, dont on réutilise le calcul de ⚠, la visibilité et le déplacement."""

    def __init__(self, page, objects) -> None:
        super().__init__()
        self.page, self.objects, self._busy, self._t = page, objects, False, tk.JOUR
        self._closed: set[int] = set()                      # blocs repliés (rang), conservés d'un rafraîchissement à l'autre
        self.tree = _SequenceTree()
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDropIndicatorShown(True)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(0)
        self.tree.setRootIsDecorated(False)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setIconSize(rows.ICON_SIZE)
        self.tree.setFrameShape(QTreeWidget.Shape.NoFrame)
        self.delegate = _SequenceDelegate(self.tree)
        self.tree.setItemDelegate(self.delegate)
        style.name(self.tree, tr("Séquence de couture"), tr("Un bloc par changement de fil, dans l'ordre de couture"))
        self.empty = style.secondary_label(tr("Aucun fil"))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.foot = rows.Foot(page, (tr("Coudre plus tôt"), tr("Coudre plus tard")))        # en haut : cousu en premier
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, style.PANEL_GAP)
        lay.setSpacing(style.PANEL_GAP)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.empty)
        lay.addLayout(self.foot.layout)
        self.tree.itemSelectionChanged.connect(self._selected)
        self.tree.dropped.connect(lambda d, after: QTimer.singleShot(0, lambda: self._drop(d, after)))
        self.tree.itemExpanded.connect(lambda it: self._fold(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._fold(it, False))
        self.delegate.hit.connect(lambda *a: QTimer.singleShot(0, lambda: self._hit(*a)))      # l'arbre se reconstruit : pas pendant son clic
        self.hover = HoverWatch(self.tree)
        self.hover.changed.connect(lambda d: self.page.view.set_hover(as_objects(d)))
        self.foot.up.clicked.connect(lambda: self.objects.move("earlier"))
        self.foot.down.clicked.connect(lambda: self.objects.move("later"))
        self.set_tokens(self._t)

    def set_tokens(self, t) -> None:
        self._t = self.delegate.t = t
        self.delegate.color = t.text2
        self.foot.set_tokens(t)
        self.refresh()

    def _fold(self, it: QTreeWidgetItem, open_: bool) -> None:
        if not self._busy:
            (self._closed.discard if open_ else self._closed.add)(self.tree.indexOfTopLevelItem(it))

    def refresh(self, m: dict | None = None) -> None:
        self._busy = True
        self.tree.clear()
        doc = self.page.doc
        data = sequence_rows(doc, only_visible=False)
        for i, (rgb, n, refs) in enumerate(data):
            objs = [o for o, _b in refs]
            name, detail = ThreadsSection.thread_name(rgb)
            parent = QTreeWidgetItem([f"{i + 1} {name}"])
            parent.setIcon(0, rows.swatch_icon(rgb, self._t))
            parent.setToolTip(0, detail)
            parent.setData(0, Qt.ItemDataRole.UserRole, objs)
            parent.setData(0, COUNT_ROLE, n)
            parent.setData(0, BLOCK_ROLE, (rgb, refs))
            parent.setData(0, ROW_ROLE, (all(o.visible for o in objs), False, 0, None))
            self.tree.addTopLevelItem(parent)
            for o, b in refs:
                pile = self.objects._pileup(o)
                it = QTreeWidgetItem([o.name])
                it.setIcon(0, rows.obj_icon(o, self._t))
                it.setToolTip(0, tr("Le fil s'accumule sur {a} mm²", a=f"{pile:.2f}") if pile > 0 else "")
                it.setData(0, Qt.ItemDataRole.UserRole, o)
                it.setData(0, COUNT_ROLE, block_counts(o)[b][1])
                it.setData(0, ROW_ROLE, (o.visible, False, pile, None))
                parent.addChild(it)
            parent.setExpanded(i not in self._closed)
        self.hover.reset()
        self.tree.setVisible(bool(data))
        self.empty.setVisible(not data)
        trims = (m or metrics(doc.page, doc.settings.hat))["trims"] if doc is not None else 0
        self.foot.label.setText(f"{trn(len(data), '{n} bloc de couleur', '{n} blocs de couleur')} · "
                                f"{trn(trims, '{n} coupe', '{n} coupes')}")
        self._busy = False
        self.sync_selection()

    def sync_selection(self) -> None:
        sel = self.page.selected()
        self._busy = True
        self.tree.clearSelection()
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            kids = [parent.child(k) for k in range(parent.childCount())]
            chosen = [any(k.data(0, Qt.ItemDataRole.UserRole) is o for o in sel) for k in kids]
            for k, on in zip(kids, chosen):
                k.setSelected(on)
            parent.setSelected(bool(kids) and all(chosen))
        self.foot.delete.setEnabled(bool(sel))
        self.foot.up.setEnabled(self.objects.down_btn.isEnabled())          # ↑ ici = cousu plus tôt = ↓ de Calques
        self.foot.down.setEnabled(self.objects.up_btn.isEnabled())
        self.foot.up.setToolTip(self.objects.down_btn.toolTip())
        self.foot.down.setToolTip(self.objects.up_btn.toolTip())
        self._busy = False

    def _selected(self) -> None:
        if self._busy:
            return
        picked: list = []
        for it in self.tree.selectedItems():
            data = it.data(0, Qt.ItemDataRole.UserRole)
            picked += data if isinstance(data, list) else [data]
        self.page.select([o for i, o in enumerate(picked) if not any(o is x for x in picked[:i])])

    def _drop(self, target, after: bool) -> None:
        """Déplace la sélection (objet ou bloc glissé) avant / après les objets de la ligne `target`, en une action annulable."""
        doc = self.page.doc
        if doc is None or doc.settings.hat:
            return
        objs, tgt = doc.page.objects, as_objects(target)
        sel = self.page.selected()
        moving = [o for o in objs if any(o is s for s in sel)]
        if not moving or not tgt or any(t is m for t in tgt for m in moving):
            return
        rest = [o for o in objs if not any(o is m for m in moving)]
        i = next((k for k, o in enumerate(rest) if o is tgt[-1 if after else 0]), None)
        if i is None:                                       # dépôt différé : la cible a pu quitter la page entre-temps
            return
        i += after
        new = rest[:i] + moving + rest[i:]
        if any(a is not b for a, b in zip(new, objs)):
            with self.page.edit(tr("Ordre de couture")):
                self.page.reorder(new)

    def _hit(self, data, zone: str, mods) -> None:
        """Œil d'un objet (comme dans Calques) ou d'un bloc entier ; pastille d'un bloc : changer son fil."""
        if zone == "swatch":
            recolor(self.page, self, *data)
        elif isinstance(data, list):
            on = not all(o.visible for o in data)
            with self.page.edit(tr("Visibilité")):
                for o in data:
                    o.visible = on
            self.objects._touched(data)
        else:
            self.objects._hit(data, zone, mods)
