"""Panneaux de droite de l'Atelier : Objets, Propriétés, Couleurs, Pages (remplacent les onglets du catalogue)."""
from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from core import hoops
from core.atelier import scale
from core.atelier.document import StitchObject, color_runs
from core.i18n import tr
from ui import style
from ui.atelier.rulers import fmt_size
from ui.widgets.right_panel import TabStrip


def choose_color(parent: QWidget, rgb: int) -> int | None:
    """Sélecteur de fil (remplaçable en test) ; None si annulé."""
    c = QColorDialog.getColor(QColor.fromRgb(rgb), parent, tr("Couleur du fil"))
    return c.rgb() & 0xFFFFFF if c.isValid() else None


def _swatch(rgb: int) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(QColor.fromRgb(rgb))
    return QIcon(pm)


def _list(name: str) -> QListWidget:
    lw = QListWidget()
    lw.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    style.name(lw, name)
    return lw


class _ObjectList(QListWidget):
    delete_requested = Signal()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_requested.emit()
            return
        super().keyPressEvent(e)


class ObjectsTab(QWidget):
    """Liste = ordre de couture ; glisser pour réordonner, case = visibilité."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page, self._busy = page, False
        self.list = _ObjectList()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        style.name(self.list, tr("Objets de la page"), tr("Ordre de couture ; glisser pour réordonner"))
        self.lock_btn = QPushButton(tr("Verrouiller"))
        self.lock_btn.setCheckable(True)
        self.lock_btn.setToolTip(tr("Empêche de déplacer l'objet sélectionné"))
        self.del_btn = QPushButton(tr("Supprimer"))
        row = QHBoxLayout()
        row.addWidget(self.lock_btn)
        row.addWidget(self.del_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(self.list, 1)
        lay.addLayout(row)
        self.list.itemChanged.connect(self._checked)
        self.list.itemSelectionChanged.connect(self._selected)
        self.list.model().rowsMoved.connect(self._reordered)
        self.list.delete_requested.connect(page.delete_selected)
        self.del_btn.clicked.connect(page.delete_selected)
        self.lock_btn.clicked.connect(self._lock)

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.list.clear()
        if self.page.doc is not None:
            for obj in self.page.doc.page.objects:
                it = QListWidgetItem(obj.name + (" " + tr("(verrouillé)") if obj.locked else ""))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if obj.visible else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, obj)
                self.list.addItem(it)
        self._busy = False
        self.sync_selection()

    def objects(self) -> list[StitchObject]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def sync_selection(self) -> None:
        sel = self.page.selected()
        self._busy = True
        for i, obj in enumerate(self.objects()):
            self.list.item(i).setSelected(any(obj is o for o in sel))
        self.lock_btn.setChecked(bool(sel) and all(o.locked for o in sel))
        self.lock_btn.setEnabled(bool(sel))
        self.del_btn.setEnabled(bool(sel))
        self._busy = False

    def _selected(self) -> None:
        if not self._busy:
            self.page.select([i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()])

    def _checked(self, it: QListWidgetItem) -> None:
        if not self._busy:
            obj = it.data(Qt.ItemDataRole.UserRole)
            obj.visible = it.checkState() == Qt.CheckState.Checked
            self._busy = True                       # pas de reconstruction de la liste pendant son propre signal
            self.page.touch(obj)
            self._busy = False

    def _reordered(self, *_a) -> None:
        if not self._busy:
            self._busy = True
            self.page.reorder(self.objects())
            self._busy = False

    def _lock(self, on: bool) -> None:
        for obj in self.page.selected():
            obj.locked = on
            self.page.touch(obj)


class PropertiesTab(QWidget):
    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        # --- page (cadre) : toujours visible
        self.hoop_box = QComboBox()
        style.name(self.hoop_box, tr("Cadre"))
        pf = QFormLayout()
        pf.addRow(tr("Cadre"), self.hoop_box)
        # --- objet
        self.empty = QLabel(tr("Aucune propriété à afficher."))
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("role", "secondary")
        self.name_edit = QLineEdit()
        style.name(self.name_edit, tr("Nom de l'objet"))
        self.x_spin, self.y_spin = self._spin(-2000, 2000), self._spin(-2000, 2000)
        self.angle_spin = self._spin(-360, 360, "°")
        for sp, nm in ((self.x_spin, tr("Position X")), (self.y_spin, tr("Position Y")), (self.angle_spin, tr("Angle"))):
            style.name(sp, nm)
        self.width_spin, self.height_spin = self._spin(0.1, 30000), self._spin(0.1, 30000)
        self.scale_spin = self._spin(1, 10000, " %")
        self.scale_spin.setDecimals(0)
        self.warn_label = QLabel(tr("Limité à ±20 % pour un fichier de points : numérisez l'image pour aller plus loin."))
        self.warn_label.setWordWrap(True)
        self.warn_label.setProperty("role", "secondary")
        self.warn_label.setVisible(False)
        self._warn: StitchObject | None = None                  # objet dont la dernière échelle demandée a été bornée
        for sp, nm in ((self.width_spin, tr("Largeur")), (self.height_spin, tr("Hauteur")),
                       (self.scale_spin, tr("Échelle"))):
            style.name(sp, nm)
        style.name(self.warn_label, tr("Avertissement d'échelle"))
        self.size_label, self.stitch_label, self.color_label = QLabel(), QLabel(), QLabel()
        self.form = QWidget()
        of = QFormLayout(self.form)
        of.setContentsMargins(0, 0, 0, 0)
        of.addRow(tr("Nom"), self.name_edit)
        of.addRow(tr("Position X"), self.x_spin)
        of.addRow(tr("Position Y"), self.y_spin)
        of.addRow(tr("Angle"), self.angle_spin)
        of.addRow(tr("Taille"), self.size_label)
        of.addRow(tr("Largeur"), self.width_spin)
        of.addRow(tr("Hauteur"), self.height_spin)
        of.addRow(tr("Échelle"), self.scale_spin)
        of.addRow(self.warn_label)
        of.addRow(tr("Points"), self.stitch_label)
        of.addRow(tr("Couleurs"), self.color_label)
        lay = QVBoxLayout(self)
        lay.addLayout(pf)
        lay.addWidget(self.empty)
        lay.addWidget(self.form)
        lay.addStretch(1)
        self.hoop_box.activated.connect(self._hoop)
        self.name_edit.editingFinished.connect(self._name)
        self.x_spin.valueChanged.connect(lambda v: self._move("dx", v * 10))
        self.y_spin.valueChanged.connect(lambda v: self._move("dy", v * 10))
        self.angle_spin.valueChanged.connect(lambda v: self._move("angle", v))
        self.width_spin.valueChanged.connect(lambda v: self._resize(v * 10, 0))
        self.height_spin.valueChanged.connect(lambda v: self._resize(v * 10, 1))
        self.scale_spin.valueChanged.connect(lambda v: self._rescale(v / 100))
        self.refresh()

    @staticmethod
    def _spin(lo: float, hi: float, suffix: str = " mm") -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    def current_object(self) -> StitchObject | None:
        sel = self.page.selected()
        return sel[0] if len(sel) == 1 else None

    def refresh(self) -> None:
        doc = self.page.doc
        with QSignalBlocker(self.hoop_box):
            self.hoop_box.clear()
            cur = doc.hoop_mm if doc else (200.0, 200.0)
            for info in hoops.catalogue():
                h = info.hoop
                self.hoop_box.addItem(f"{h.name} ({h.width_mm:g} × {h.height_mm:g} mm)", (h.width_mm, h.height_mm))
            i = self.hoop_box.findData(cur)
            if i < 0:                                           # cadre propre au document (ex. choisi à l'ouverture)
                self.hoop_box.addItem(tr("Personnalisé") + f" ({cur[0]:g} × {cur[1]:g} mm)", cur)
                i = self.hoop_box.count() - 1
            self.hoop_box.setCurrentIndex(i)
        sel = self.page.selected()
        obj = self.current_object()
        self.form.setVisible(obj is not None)
        self.empty.setVisible(obj is None)
        self.empty.setText(tr("Aucune propriété à afficher.") if not sel else tr("{n} objets sélectionnés", n=len(sel)))
        if obj is None:
            return
        x0, y0, x1, y1 = obj.bounds()
        blocks = color_runs(obj.pattern)
        w, h = scale.size(obj)
        with QSignalBlocker(self.name_edit), QSignalBlocker(self.x_spin), QSignalBlocker(self.y_spin), \
                QSignalBlocker(self.angle_spin), QSignalBlocker(self.width_spin), QSignalBlocker(self.height_spin), \
                QSignalBlocker(self.scale_spin):
            self.width_spin.setValue(w / 10)
            self.height_spin.setValue(h / 10)
            self.scale_spin.setValue(obj.scale * 100)
            self.name_edit.setText(obj.name)
            self.x_spin.setValue(obj.dx / 10)
            self.y_spin.setValue(obj.dy / 10)
            self.angle_spin.setValue(obj.angle)
        for sp in (self.width_spin, self.height_spin, self.scale_spin):
            sp.setEnabled(not obj.locked)
        self.warn_label.setVisible(self._warn is obj)
        self.size_label.setText(fmt_size((x1 - x0) / 10, (y1 - y0) / 10, self.page.unit))
        self.stitch_label.setText(str(sum(len(r) for _c, runs in blocks for r in runs)))
        self.color_label.setText(str(len(blocks)))

    def _hoop(self, _i: int) -> None:
        w, h = self.hoop_box.currentData()
        self.page.set_hoop(w, h)

    def _name(self) -> None:
        obj = self.current_object()
        if obj is not None and self.name_edit.text().strip() and self.name_edit.text() != obj.name:
            obj.name = self.name_edit.text().strip()
            self.page.touch(obj)

    def _resize(self, value: float, axis: int) -> None:
        """Largeur ou hauteur voulue (0,1 mm) : l'échelle est proportionnelle."""
        obj = self.current_object()
        cur = scale.size(obj)[axis] if obj is not None else 0
        if cur > 0:
            self._rescale(obj.scale * value / cur)

    def _rescale(self, target: float) -> None:
        obj = self.current_object()
        if obj is not None and not obj.locked and abs(target - obj.scale) > 1e-6:
            self._warn = obj if self.page.set_scale(obj, target) else None
            self.refresh()                                  # le label d'avertissement dépend de `_warn`

    def _move(self, attr: str, value: float) -> None:
        obj = self.current_object()
        if obj is not None and not obj.locked and getattr(obj, attr) != value:
            setattr(obj, attr, value)
            self.page.touch(obj)


class ColorsTab(QWidget):
    """Blocs de couleur de l'objet sélectionné (sinon de toute la page) ; un clic change le fil."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self.list = _list(tr("Couleurs de l'objet"))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.regroup_btn = QPushButton(tr("Regrouper les couleurs"))
        self.regroup_btn.setToolTip(tr("Fusionne les blocs voisins de même fil, sans jamais changer l'ordre de couture"))
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.result_label.setProperty("role", "secondary")
        style.name(self.regroup_btn, self.regroup_btn.text(), self.regroup_btn.toolTip())
        style.name(self.result_label, tr("Changements de couleur"))
        lay = QVBoxLayout(self)
        lay.addWidget(self.list)
        lay.addWidget(self.regroup_btn)
        lay.addWidget(self.result_label)
        self.list.itemClicked.connect(self._clicked)
        self.regroup_btn.clicked.connect(self._regroup)

    def refresh(self) -> None:
        self.list.clear()
        self.regroup_btn.setEnabled(self.page.doc is not None and not self.page.doc.is_empty())
        if self.page.doc is None:
            return
        objs = self.page.selected() or self.page.doc.page.objects
        for obj in objs:
            for i, (rgb, _runs) in enumerate(color_runs(obj.pattern)):
                label = f"{i + 1}. #{rgb:06X}"
                it = QListWidgetItem(_swatch(rgb), f"{obj.name} · {label}" if len(objs) > 1 else label)
                it.setData(Qt.ItemDataRole.UserRole, (obj, i, rgb))
                self.list.addItem(it)

    def _regroup(self) -> None:
        r = self.page.regroup_colors()
        if r is not None:
            self.result_label.setText(tr("Changements de couleur : {a} avant, {b} après", a=r[0], b=r[1]))

    def _clicked(self, it: QListWidgetItem) -> None:
        obj, block, rgb = it.data(Qt.ItemDataRole.UserRole)
        self.page.change_color(obj, block, choose_color(self, rgb))


class PagesTab(QWidget):
    def __init__(self, page) -> None:
        super().__init__()
        self.page, self._busy = page, False
        self.list = _list(tr("Pages du modèle"))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.add_btn, self.del_btn = QPushButton(tr("Ajouter")), QPushButton(tr("Supprimer"))
        row = QHBoxLayout()
        row.addWidget(self.add_btn)
        row.addWidget(self.del_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(self.list, 1)
        lay.addLayout(row)
        self.list.currentRowChanged.connect(self._goto)
        self.add_btn.clicked.connect(page.add_page)
        self.del_btn.clicked.connect(lambda: page.remove_page(self.list.currentRow()))

    def refresh(self) -> None:
        self._busy = True
        self.list.clear()
        doc = self.page.doc
        if doc is not None:
            self.list.addItems([p.name for p in doc.pages])
            self.list.setCurrentRow(doc.current)
        self.del_btn.setEnabled(doc is not None and len(doc.pages) > 1)
        self._busy = False

    def _goto(self, row: int) -> None:
        if not self._busy and row >= 0:
            self.page.goto_page(row)


class SettingsTab(QWidget):
    """Réglages de l'Atelier (enregistrés avec les réglages de l'application)."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self.wheel_box, self.unit_box = QComboBox(), QComboBox()
        self.wheel_box.addItem(tr("Zoomer"), "zoom")
        self.wheel_box.addItem(tr("Faire défiler"), "scroll")
        self.wheel_box.setToolTip(tr("Le pavé tactile fait toujours défiler ; Cmd + molette zoome toujours"))
        self.unit_box.addItem("mm", "mm")
        self.unit_box.addItem("cm", "cm")
        self.checks = {"grid": QCheckBox(tr("Afficher la grille")), "jumps": QCheckBox(tr("Afficher les sauts")),
                       "needles": QCheckBox(tr("Afficher les points d'aiguille"))}
        style.name(self.wheel_box, tr("Molette de la souris"), self.wheel_box.toolTip())
        style.name(self.unit_box, tr("Unité"))
        form = QFormLayout()
        form.addRow(tr("Molette de la souris"), self.wheel_box)
        form.addRow(tr("Unité"), self.unit_box)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        for c in self.checks.values():
            lay.addWidget(c)
        lay.addStretch(1)
        self.wheel_box.activated.connect(lambda _i: page.set_pref("wheel", self.wheel_box.currentData()))
        self.unit_box.activated.connect(lambda _i: page.set_unit(self.unit_box.currentData()))
        for name, c in self.checks.items():
            c.toggled.connect(lambda on, n=name: page.set_pref(n, on))
        self.refresh()

    def refresh(self) -> None:
        with QSignalBlocker(self.wheel_box), QSignalBlocker(self.unit_box):
            self.wheel_box.setCurrentIndex(self.wheel_box.findData(self.page.prefs["wheel"]))
            self.unit_box.setCurrentIndex(self.unit_box.findData(self.page.unit))
        for name, c in self.checks.items():
            with QSignalBlocker(c):
                c.setChecked(self.page.prefs[name])


class AtelierPanels(QWidget):
    def __init__(self, page) -> None:
        super().__init__()
        self.objects, self.props = ObjectsTab(page), PropertiesTab(page)
        self.colors, self.pages, self.settings = ColorsTab(page), PagesTab(page), SettingsTab(page)
        self._tabs = (self.objects, self.props, self.colors, self.pages, self.settings)
        self.strip = TabStrip()
        self.strip.titles = [tr("Objets"), tr("Propriétés"), tr("Couleurs"), tr("Pages"), tr("Réglages")]
        self.stack = QStackedWidget()
        for w in self._tabs:
            self.stack.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.strip)
        lay.addWidget(self.stack, 1)
        self.strip.chosen.connect(self.show_index)
        self.strip.set_current(0)

    def show_index(self, i: int) -> None:
        self.strip.set_current(i)
        self.stack.setCurrentIndex(i)

    def refresh(self) -> None:
        for w in self._tabs:
            w.refresh()

    def sync_selection(self) -> None:
        self.objects.sync_selection()
        self.props.refresh()
        self.colors.refresh()

    def set_tokens(self, t) -> None:
        self.strip.set_tokens(t)
