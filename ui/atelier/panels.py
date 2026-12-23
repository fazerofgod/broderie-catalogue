"""Panneaux de droite de l'Atelier : Calques et Séquence (+ Pages) en haut, inspecteur (Point, Transformation, Fils, Document, Affichage) en bas."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QAction, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QSizePolicy, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from core.atelier import scale, transform
from core.atelier.document import StitchObject, cached_pileup, thread_pileup
from core.i18n import tr, trn
from ui import style
from ui.atelier.rulers import fmt_size
from ui.atelier.rows import ICON_SIZE, ROW_H, ROW_ROLE, Foot, HoverWatch, RowDelegate, as_objects, obj_icon
from ui.atelier.sections import (COUNT_ROLE, DocumentSection, PointsSection, SectionsTab, ThreadsSection, block_counts, moved, stitch_count)
from ui.atelier.sequence import SequenceTab
from ui.theme import icons
from ui.theme import tokens as tk
from ui.widgets.right_panel import TabStrip

MAX_ROWS = 12                                # lignes de Calques visibles avant défilement
MAX_PAGE_ROWS = 6                            # lignes de Pages visibles avant défilement
QT_MAX = 16777215                            # QWIDGETSIZE_MAX


def choose_color(parent: QWidget, rgb: int) -> int | None:
    """Sélecteur de fil en popover (remplaçable en test) ; None si aucune couleur choisie."""
    from ui.atelier.thread_picker import pick                  # import tardif : thread_picker importe sections
    return pick(parent, rgb)


def _list(name: str) -> QListWidget:
    lw = QListWidget()
    lw.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    style.name(lw, name)
    return lw


class _ObjectList(QListWidget):
    delete_requested = Signal()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.state() != QAbstractItemView.State.EditingState:
            self.delete_requested.emit()
            return
        super().keyPressEvent(e)


class ObjectsTab(QWidget):
    """Calques : le dernier cousu en haut, le premier en bas ; glisser ou ↑ ↓ pour réordonner ; nom éditable ; œil, cadenas,
    ⚠ accumulation de fil et badge de fin (ligne active)."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page, self._busy, self._t = page, False, tk.JOUR
        self.list = _ObjectList()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setIconSize(ICON_SIZE)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.delegate = RowDelegate(self.list, locks=True)
        self.list.setItemDelegate(self.delegate)
        style.name(self.list, tr("Objets de la page"), tr("Ordre de couture ; glisser pour réordonner"))
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.caption.setProperty("role", "secondary")
        self.empty = QLabel(tr("Aucun objet"))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("role", "secondary")
        self.empty.setContentsMargins(0, 6, 0, 6)                   # état vide compact
        self.foot = Foot(page, (tr("Coudre plus tard"), tr("Coudre plus tôt")))       # ↑ cousu plus tard, ↓ cousu plus tôt
        self.add_btn, self.del_btn, self.up_btn, self.down_btn, self.count_label = (
            self.foot.add, self.foot.delete, self.foot.up, self.foot.down, self.foot.label)
        self.card = QFrame()                                        # bloc encadré : liste (ou « Aucun objet ») + actions
        self.card.setProperty("role", "panel-block")
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(6, 6, 6, 4)
        cl.setSpacing(4)
        cl.addWidget(self.list)
        cl.addWidget(self.empty)
        cl.addLayout(self.foot.layout)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 2, style.PANEL_X, style.PANEL_GAP)
        lay.setSpacing(style.PANEL_GAP)
        lay.addWidget(self.caption)
        lay.addWidget(self.card)
        lay.addStretch(1)                                           # volet volant : le bloc reste en haut
        self.list.itemChanged.connect(self._renamed)
        self.list.itemSelectionChanged.connect(self._selected)
        self.list.model().rowsMoved.connect(self._reordered)
        self.list.delete_requested.connect(page.delete_selected)
        self.delegate.hit.connect(self._hit)
        self.hover = HoverWatch(self.list)
        self.hover.changed.connect(lambda d: self.page.view.set_hover(as_objects(d)))
        self.up_btn.clicked.connect(lambda: self.move("later"))
        self.down_btn.clicked.connect(lambda: self.move("earlier"))
        for mode, keys in (("earlier", ("Ctrl+[",)), ("later", ("Ctrl+]",)), ("first", ("Ctrl+Shift+[", "Ctrl+Shift+{")),
                           ("last", ("Ctrl+Shift+]", "Ctrl+Shift+}"))):
            for k in keys:                                 # ni la fenêtre ni la vue n'utilisent ces touches (seul l'aperçu : autre fenêtre)
                sc = QShortcut(QKeySequence(k), page, lambda m=mode: self.move(m))
                sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.set_tokens(self._t)

    def set_tokens(self, t) -> None:
        self._t = t
        self.delegate.color, self.delegate.t = t.text2, t
        self.foot.set_tokens(t)
        self.refresh()

    def _hat(self) -> bool:
        return self.page.doc is not None and self.page.doc.settings.hat

    def _pileup(self, obj: StitchObject) -> float:
        """Surface d'accumulation, recalculée seulement si l'objet change (cache partagé avec la section Points)."""
        return cached_pileup(obj, thread_pileup)

    def _decorate(self, it: QListWidgetItem, obj: StitchObject, active: bool) -> None:
        pile = self._pileup(obj)
        it.setData(ROW_ROLE, (obj.visible, obj.locked, pile, (obj.trim_after, obj.stop_after) if active else None))
        it.setToolTip(tr("Le fil s'accumule sur {a} mm²", a=f"{pile:.2f}") if pile > 0 else "")

    def _decorate_all(self) -> None:
        sel = self.page.selected()
        first = sel[0] if sel else None
        for i, obj in enumerate(self.objects()[::-1]):
            self._decorate(self.list.item(i), obj, obj is first)

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.list.clear()
        doc = self.page.doc
        objs = doc.page.objects if doc is not None else []
        hat = self._hat()
        if hat:                                             # ordre calculé : la liste montre l'ordre réellement cousu
            objs = transform.cap_order(objs)
        for obj in reversed(objs):                          # dernier cousu en haut
            it = QListWidgetItem(obj_icon(obj, self._t), obj.name)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            it.setData(Qt.ItemDataRole.UserRole, obj)
            it.setData(COUNT_ROLE, stitch_count(obj))
            self.list.addItem(it)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop if hat else QAbstractItemView.DragDropMode.InternalMove)
        self.caption.setText(tr("Ordre casquette : ordre calculé") if hat else
                             tr("Ordre de couture : le dernier cousu est en haut, il recouvre les autres"))
        self.list.setFixedHeight(min(len(objs), MAX_ROWS) * ROW_H + 2 * self.list.frameWidth())     # toutes les lignes si elles tiennent, sinon défilement
        self.list.setVisible(bool(objs))
        self.empty.setVisible(not objs)
        self.hover.reset()
        self.count_label.setText(trn(len(objs), "{n} calque", "{n} calques"))
        self._busy = False
        self.sync_selection()

    def objects(self) -> list[StitchObject]:
        """Objets dans l'ordre de couture (le premier cousu d'abord), soit la liste affichée à l'envers."""
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in reversed(range(self.list.count()))]

    def sync_selection(self) -> None:
        sel = self.page.selected()
        self._busy = True
        for i, obj in enumerate(self.objects()[::-1]):
            self.list.item(i).setSelected(any(obj is o for o in sel))
        self._decorate_all()
        self.del_btn.setEnabled(bool(sel))
        hat = self._hat()
        objs = self.objects()
        at_last = bool(sel) and objs and any(objs[-1] is o for o in sel)
        at_first = bool(sel) and objs and any(objs[0] is o for o in sel)
        for b, tip, edge in ((self.up_btn, tr("Coudre plus tard : monte la sélection dans l'ordre de couture (⌘] ; ⇧⌘] pour la coudre en dernier)"), at_last),
                             (self.down_btn, tr("Coudre plus tôt : descend la sélection dans l'ordre de couture (⌘[ ; ⇧⌘[ pour la coudre en premier)"), at_first)):
            b.setEnabled(bool(sel) and not hat and not edge)
            b.setToolTip(tr("Ordre casquette : l'ordre est calculé, la réorganisation est désactivée") if hat else tip)
        self._busy = False

    def move(self, mode: str) -> None:
        """Déplace la sélection dans l'ordre de couture : « earlier » / « later » d'un cran, « first » / « last »."""
        doc, sel = self.page.doc, self.page.selected()
        if doc is None or not sel or self._hat():
            return
        new = moved(doc.page.objects, sel, mode)
        if any(a is not b for a, b in zip(new, doc.page.objects)):
            self.page.reorder(new)                          # rafraîchit les panneaux, la liste comprise

    def _selected(self) -> None:
        if not self._busy:
            self.page.select([i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()])

    def _touched(self, objs: list[StitchObject]) -> None:
        if objs:
            self._busy = True                       # pas de reconstruction de la liste pendant son propre signal
            self.page._touched(objs)
            self._decorate_all()
            self._busy = False

    def _renamed(self, it: QListWidgetItem) -> None:
        if self._busy:
            return
        obj, name = it.data(Qt.ItemDataRole.UserRole), it.text().strip()
        if name and name != obj.name:
            with self.page.edit(tr("Renommer")):
                obj.name = name
            self._touched([obj])
        with QSignalBlocker(self.list):
            it.setText(obj.name)

    def _hit(self, obj: StitchObject, zone: str, mods) -> None:
        """Clic sur l'œil, le cadenas ou le badge de fin ; Option : appliqué à tous les autres objets (œil : isoler / tout montrer)."""
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        others = [o for o in self.objects() if o is not obj]
        if zone == "end":
            self.end_menu(obj).exec(QCursor.pos())
            return
        if zone == "eye":
            solo = obj.visible and not any(o.visible for o in others)
            changes = [(obj, True)] + [(o, solo) for o in others] if alt else [(obj, not obj.visible)]
            label, attr = tr("Visibilité"), "visible"
        else:
            new = not obj.locked
            changes = [(o, new) for o in ([obj] + others if alt else [obj])]
            label, attr = tr("Verrouillage"), "locked"
        changed = [o for o, v in changes if getattr(o, attr) != v]
        with self.page.edit(label):
            for o, v in changes:
                setattr(o, attr, v)
        self._touched(changed)

    def end_menu(self, obj: StitchObject) -> QMenu:
        """Menu du badge de fin : Couper après / Arrêt après (cases, annulables)."""
        m = QMenu(self)
        for attr, text in (("trim_after", tr("Couper après")), ("stop_after", tr("Arrêt après"))):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(getattr(obj, attr))
            a.toggled.connect(lambda on, at=attr: self._set_end(obj, at, on))
        return m

    def _set_end(self, obj: StitchObject, attr: str, on: bool) -> None:
        with self.page.edit(tr("Fin de l'objet")):
            setattr(obj, attr, on)
        self._touched([obj])

    def _reordered(self, *_a) -> None:
        if not self._busy:
            self._busy = True
            self.page.reorder(self.objects())
            self._busy = False


class PropertiesTab(QWidget):
    """Section « Transformation » : position, angle, taille et échelle ; rotation relative et symétries."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self.empty = QLabel(tr("Rien de sélectionné"))
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("role", "secondary")
        self.name_edit = QLineEdit()
        style.name(self.name_edit, tr("Nom de l'objet"))
        self.x_spin, self.y_spin = self._spin(-2000, 2000), self._spin(-2000, 2000)
        self.angle_spin = self._spin(-361, 360, "°")             # -361 : « — » (angles différents)
        self.angle_spin.setSpecialValueText("—")
        for sp, nm in ((self.x_spin, tr("Position X")), (self.y_spin, tr("Position Y")), (self.angle_spin, tr("Angle"))):
            style.name(sp, nm)
        self.width_spin, self.height_spin = self._spin(0.1, 30000), self._spin(0.1, 30000)
        self.scale_spin = self._spin(1, 10000, " %")
        self.scale_spin.setDecimals(0)
        self.ratio_box = QCheckBox(tr("Proportions verrouillées"))
        self.ratio_box.setChecked(True)
        self.ratio_box.setEnabled(False)           # un seul facteur d'échelle par objet (StitchObject.scale) : pas d'étirement séparé
        self.ratio_box.setToolTip(tr("La mise à l'échelle est toujours proportionnelle : largeur, hauteur et échelle changent ensemble"))
        self.origin_group = QButtonGroup(self)
        self.origin_group.setExclusive(True)
        self.origin_btns: list[QToolButton] = []
        origin = QGridLayout()
        origin.setSpacing(2)
        for i, nm in enumerate((tr("Haut gauche"), tr("Haut centre"), tr("Haut droite"), tr("Milieu gauche"), tr("Centre"),
                                tr("Milieu droite"), tr("Bas gauche"), tr("Bas centre"), tr("Bas droite"))):
            b = QToolButton()
            b.setCheckable(True)
            b.setProperty("role", "control")
            b.setFixedSize(24, 24)                      # cible minimale (WCAG 2.5.8)
            b.setToolTip(tr("Point de référence : {n}", n=nm))
            style.name(b, nm, b.toolTip())
            self.origin_group.addButton(b, i)
            self.origin_btns.append(b)
            origin.addWidget(b, i // 3, i % 3)
        self.origin_btns[page.prefs["origin"]].setChecked(True)
        origin_row = QHBoxLayout()
        origin_row.addLayout(origin)
        origin_row.addStretch(1)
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
        self.rotate_spin = self._spin(-180, 180, "°")
        self.rotate_spin.setToolTip(tr("Fait pivoter la sélection de cet angle (sens horaire) autour de son centre ; Entrée ou Appliquer pour valider"))
        style.name(self.rotate_spin, tr("Faire pivoter de"))
        self.apply_btn = QPushButton(tr("Appliquer"))
        self.apply_btn.setToolTip(tr("Applique la rotation (comme Entrée)"))
        self.rot_left, self.rot_right = QToolButton(), QToolButton()
        self.flip_btn, self.frame_btn = QToolButton(), QToolButton()
        self.flip_h = QAction(tr("Symétrie H"), self)
        self.flip_h.setToolTip(tr("Miroir gauche / droite autour du centre de la sélection"))
        self.flip_v = QAction(tr("Symétrie V"), self)
        self.flip_v.setToolTip(tr("Miroir haut / bas autour du centre de la sélection"))
        self.center_act = QAction(tr("Centrer dans le cadre"), self)
        self.fit_act = QAction(tr("Ajuster au cadre"), self)
        self.fit_act.setToolTip(tr("Met la sélection à l'échelle pour qu'elle tienne dans le cadre, puis la centre"))
        for b, acts, text in ((self.flip_btn, (self.flip_h, self.flip_v), tr("Symétrie")),
                              (self.frame_btn, (self.center_act, self.fit_act), tr("Cadre"))):
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            b.setMenu(QMenu(b))
            b.menu().addActions(acts)
            b.setText(text)
            b.setToolTip(text)
        for b, text, tip in ((self.rot_left, "−90°", tr("Pivoter de 90° vers la gauche")),
                             (self.rot_right, "+90°", tr("Pivoter de 90° vers la droite")),
                             (self.flip_btn, tr("Symétrie"), tr("Symétrie")),
                             (self.frame_btn, tr("Cadre"), tr("Cadre"))):
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setProperty("role", "control")
            b.setToolTip(tip)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            style.name(b, tip)
        self.form = QWidget()
        of = self.fl = QFormLayout(self.form)
        of.setContentsMargins(0, 0, 0, 0)
        of.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        of.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        of.addRow(tr("Nom"), self.name_edit)
        of.addRow(tr("Référence"), origin_row)
        of.addRow(tr("Position X"), self.x_spin)
        of.addRow(tr("Position Y"), self.y_spin)
        of.addRow(tr("Angle"), self.angle_spin)
        of.addRow(tr("Taille"), self.size_label)
        of.addRow(tr("Largeur"), self.width_spin)
        of.addRow(tr("Hauteur"), self.height_spin)
        of.addRow(tr("Échelle"), self.scale_spin)
        of.addRow(self.ratio_box)
        of.addRow(self.warn_label)
        of.addRow(tr("Points"), self.stitch_label)
        of.addRow(tr("Couleurs"), self.color_label)
        rot_row = QHBoxLayout()
        rot_row.addWidget(self.rotate_spin, 1)
        rot_row.addWidget(self.apply_btn)
        of.addRow(tr("Faire pivoter de"), rot_row)
        btns = QGridLayout()
        btns.setSpacing(4)
        for i, b in enumerate((self.rot_left, self.rot_right, self.flip_btn, self.frame_btn)):
            btns.addWidget(b, i // 2, i % 2)
        of.addRow(btns)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        lay.addWidget(self.empty)
        lay.addWidget(self.form)
        self.name_edit.editingFinished.connect(self._name)
        self.x_spin.editingFinished.connect(lambda: self._moved(0))
        self.y_spin.editingFinished.connect(lambda: self._moved(1))
        self.angle_spin.editingFinished.connect(self._angle)
        self.width_spin.editingFinished.connect(lambda: self._resize(0))
        self.height_spin.editingFinished.connect(lambda: self._resize(1))
        self.scale_spin.editingFinished.connect(self._scale)
        self.rotate_spin.editingFinished.connect(self._rotate)
        self.rot_left.clicked.connect(lambda: page.rotate_selection(-90))
        self.rot_right.clicked.connect(lambda: page.rotate_selection(90))
        self.apply_btn.clicked.connect(self._rotate)
        self.flip_h.triggered.connect(lambda: page.flip_selection("h"))
        self.flip_v.triggered.connect(lambda: page.flip_selection("v"))
        self.center_act.triggered.connect(page.center_selection)
        self.fit_act.triggered.connect(page.fit_selection_to_frame)
        self.origin_group.idClicked.connect(self._origin)
        self.set_tokens(tk.JOUR)
        self.refresh()

    def set_tokens(self, t) -> None:
        for b, name in ((self.rot_left, "rotate-left"), (self.rot_right, "rotate-right"), (self.flip_btn, "flip-h"),
                        (self.frame_btn, "zoom-fit")):
            b.setIcon(icons.icon(name, t, 16))

    @staticmethod
    def _spin(lo: float, hi: float, suffix: str = " mm") -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    @property
    def frac(self) -> tuple[float, float]:
        """Point de référence choisi, en fractions de la boîte englobante (0 = gauche / haut, 1 = droite / bas)."""
        i = self.page.prefs["origin"]
        return (i % 3) / 2, (i // 3) / 2

    def _origin(self, i: int) -> None:
        self.page.set_pref("origin", i)
        self.refresh()

    def current_object(self) -> StitchObject | None:
        sel = self.page.selected()
        return sel[0] if len(sel) == 1 else None

    def refresh(self) -> None:
        sel = self.page.selected()
        n = len(sel)
        self.form.setVisible(n > 0)
        self.empty.setVisible(n == 0)
        if n == 0:
            return
        obj = sel[0] if n == 1 else None
        x0, y0, x1, y1 = transform.union_bounds(sel)
        cx, cy = x0 + self.frac[0] * (x1 - x0), y0 + self.frac[1] * (y1 - y0)
        blocks = [b for o in sel for b in block_counts(o)]
        w, h = scale.size(obj) if obj is not None else (x1 - x0, y1 - y0)
        angles = {round(o.angle, 3) for o in sel}
        with QSignalBlocker(self.name_edit), QSignalBlocker(self.x_spin), QSignalBlocker(self.y_spin), \
                QSignalBlocker(self.angle_spin), QSignalBlocker(self.width_spin), QSignalBlocker(self.height_spin), \
                QSignalBlocker(self.scale_spin):
            self.width_spin.setValue(w / 10)
            self.height_spin.setValue(h / 10)
            self.scale_spin.setValue(obj.scale * 100 if obj is not None else 100)
            self.name_edit.setText(obj.name if obj is not None else "")
            self.x_spin.setValue(cx / 10)
            self.y_spin.setValue(cy / 10)
            self.angle_spin.setValue(obj.angle if obj is not None else next(iter(angles)) if len(angles) == 1
                                     else self.angle_spin.minimum())
        all_locked = all(o.locked for o in sel)
        for row, shown in ((self.name_edit, obj is not None), (self.scale_spin, obj is not None),
                           (self.ratio_box, obj is not None)):
            self.fl.setRowVisible(row, shown)
        for sp in (self.x_spin, self.y_spin):
            sp.setEnabled(not all_locked)
        self.angle_spin.setEnabled(obj is not None and not obj.locked)
        self.angle_spin.setToolTip(tr("Utiliser Faire pivoter de pour un groupe") if obj is None else "")
        for sp in (self.width_spin, self.height_spin):
            sp.setEnabled(not all_locked)                       # groupe : mise à l'échelle autour du centre de l'union
        self.scale_spin.setEnabled(obj is not None and not obj.locked)
        for w_ in (self.rotate_spin, self.apply_btn, self.rot_left, self.rot_right, self.flip_btn, self.frame_btn):
            w_.setEnabled(not all_locked)
        self.warn_label.setVisible(obj is not None and self._warn is obj)
        self.size_label.setText(fmt_size((x1 - x0) / 10, (y1 - y0) / 10, self.page.unit))
        self.stitch_label.setText(str(sum(c for _r, c in blocks)))
        self.color_label.setText(str(len(blocks) if obj is not None else len({r for r, _c in blocks})))

    def _name(self) -> None:
        obj = self.current_object()
        name = self.name_edit.text().strip()
        if obj is not None and name and name != obj.name:
            with self.page.edit(tr("Renommer")):
                obj.name = name
            self.page.touch(obj)

    def _moved(self, axis: int) -> None:
        """Position (X ou Y, mm) validée : un objet seul va à cette position, un groupe déplace son centre ; une seule entrée d'historique."""
        sel = self.page.selected()
        movable = [o for o in sel if not o.locked]
        if not movable:
            return
        spin = (self.x_spin, self.y_spin)[axis]
        x0, y0, x1, y1 = transform.union_bounds(sel)
        cur = (x0 + self.frac[0] * (x1 - x0), y0 + self.frac[1] * (y1 - y0))[axis]
        delta = spin.value() * 10 - cur
        if abs(delta) <= 0.5:                                  # 0,05 mm : arrondi de l'affichage, pas une saisie
            return
        with self.page.edit(tr("Position")):
            for o in movable:
                if axis == 0:
                    o.dx += delta
                else:
                    o.dy += delta
        self.page._touched(movable)

    def _angle(self) -> None:
        obj = self.current_object()
        v = self.angle_spin.value()
        if obj is not None and not obj.locked and v > self.angle_spin.minimum() and abs(v - obj.angle) > 0.05:
            self.page.set_angle(v)

    def _rotate(self) -> None:
        v = self.rotate_spin.value()
        self.rotate_spin.setValue(0)
        if v:
            self.page.rotate_selection(v)

    def _resize(self, axis: int) -> None:
        """Largeur ou hauteur voulue : l'échelle est proportionnelle."""
        sel = self.page.selected()
        obj = self.current_object()
        if not sel:
            return
        b = transform.union_bounds(sel)
        cur = scale.size(obj)[axis] if obj is not None else (b[2] - b[0], b[3] - b[1])[axis]
        value = (self.width_spin, self.height_spin)[axis].value() * 10
        if cur > 0 and abs(value - cur) > 0.5:
            if obj is not None:
                self._rescale(obj.scale * value / cur)
            else:
                self.page.scale_group(value / cur, self.frac)
                self.refresh()                                  # valeur refusée : les champs reprennent la taille réelle

    def _scale(self) -> None:
        obj = self.current_object()
        if obj is not None and abs(self.scale_spin.value() / 100 - obj.scale) > 0.005:
            self._rescale(self.scale_spin.value() / 100)

    def _rescale(self, target: float) -> None:
        obj = self.current_object()
        if obj is not None and not obj.locked and abs(target - obj.scale) > 1e-6:
            self._warn = obj if self.page.set_scale(obj, target, self.frac) else None
            self.refresh()                                  # le label d'avertissement dépend de `_warn`


class PagesTab(QWidget):
    def __init__(self, page) -> None:
        super().__init__()
        self.page, self._busy = page, False
        self.list = _list(tr("Pages du modèle"))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.add_btn, self.del_btn = QPushButton(tr("Ajouter")), QPushButton(tr("Supprimer"))
        row = QHBoxLayout()
        row.setSpacing(6)
        for b in (self.add_btn, self.del_btn):
            b.setProperty("size", "small")                          # boutons denses, collés à la liste
            row.addWidget(b)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        lay.setSpacing(6)
        lay.addWidget(self.list)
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
        row_h = self.list.sizeHintForRow(0) if self.list.count() else self.list.fontMetrics().height() + 8
        self.list.setFixedHeight(max(1, min(self.list.count(), MAX_PAGE_ROWS)) * row_h + 2 * self.list.frameWidth())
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
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)    # selects alignés, pleine largeur
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        form.addRow(tr("Molette de la souris"), self.wheel_box)
        form.addRow(tr("Unité"), self.unit_box)
        checks = QVBoxLayout()
        checks.setSpacing(4)
        for c in self.checks.values():
            checks.addWidget(c)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        lay.setSpacing(10)
        lay.addLayout(form)
        lay.addLayout(checks)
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


STRIP_W, POPUP_W, POPUP_H = 40, 304, 440        # colonne d'icônes, largeur normale du panneau, hauteur d'un onglet déplié (px)
STRIP_ENTRIES = (("Calques", "rows"), ("Séquence", "list"), ("Point", "tool-nodes"), ("Transformation", "tool-rotate"),
                 ("Fils", "spool"), ("Document", "note"))


class _Popup(QFrame):
    """Volet volant : se ferme au clic extérieur ou sur Échap, puis rend son contenu à `on_close`."""

    def __init__(self, parent, on_close) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._on_close = on_close
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self._on_close()


class _FitTop(QWidget):
    """Haut du panneau (onglets + Calques) : réajuste sa hauteur maximale dès que le contenu change (liste, légende)."""

    def __init__(self, panels) -> None:
        super().__init__()
        self._panels = panels

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.LayoutRequest or (e.type() == QEvent.Type.Resize and e.size().width() != e.oldSize().width()):
            self._panels._fit_top()                         # largeur : la légende peut changer de nombre de lignes
        return super().event(e)


class AtelierPanels(QWidget):
    """Onglet Calques : liste puis inspecteur (Point, Transformation, Fils, Pages, Document, Affichage) ; onglet Séquence : l'arbre seul,
    sur toute la hauteur (inspecteur masqué) ; séparateur réglable. Le » replie le tout en colonne d'icônes (volet volant au clic)."""
    strip_changed = Signal(bool)

    def __init__(self, page) -> None:
        super().__init__()
        self.page, self._popup, self._t = page, None, tk.JOUR
        self._home = None                                   # (widget déplacé, mise en page d'origine, rang, section forcée ouverte ?)
        self.objects, self.props = ObjectsTab(page), PropertiesTab(page)
        self.points, self.document = PointsSection(page), DocumentSection(page)
        self.threads = ThreadsSection(page)
        self.pages, self.settings = PagesTab(page), SettingsTab(page)
        self.sequence = SequenceTab(page, self.objects)
        self.inspector = SectionsTab(page, [("points", "Point", self.points, True), ("transform", "Transformation", self.props, True),
                                            ("threads", "Fils", self.threads, True), ("pages", "Pages", self.pages, False),
                                            ("document", "Document", self.document, True), ("display", "Affichage", self.settings, True)])
        self._tabs = (self.objects, self.sequence)
        self.strip = TabStrip()
        self.strip.titles = [tr("Calques"), tr("Séquence")]
        self.stack = QStackedWidget()
        for w in self._tabs:
            self.stack.addWidget(w)
        self.setObjectName("AtelierPanels")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        top = self.top = _FitTop(self)
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 4, 0, 0)
        tl.setSpacing(style.PANEL_GAP)
        strip_row = self._strip_row = QHBoxLayout()
        strip_row.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        strip_row.addWidget(self.strip)
        self.collapse_btn = QToolButton()
        self.collapse_btn.setText("»")
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.setToolTip(tr("Replier en colonne d'icônes"))
        style.name(self.collapse_btn, tr("Replier le panneau en colonne d'icônes"))
        strip_row.addWidget(self.collapse_btn)
        tl.addLayout(strip_row)
        tl.addWidget(self.stack, 1)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(top)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 0)                # Calques : hauteur du contenu (_fit_top), le reste à l'inspecteur
        self.splitter.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.splitter)
        self.rail = QWidget()                               # colonne d'icônes du mode replié
        self.rail.setFixedWidth(STRIP_W)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(4, 4, 4, 4)
        self.expand_btn = QToolButton()
        self.expand_btn.setText("«")
        self.expand_btn.setAutoRaise(True)
        self.expand_btn.setToolTip(tr("Déplier le panneau"))
        style.name(self.expand_btn, tr("Déplier le panneau"))
        rl.addWidget(self.expand_btn)
        self.rail_btns: dict[str, QToolButton] = {}
        for i, (title, _ic) in enumerate(STRIP_ENTRIES):
            b = QToolButton()
            b.setIconSize(QSize(18, 18))
            b.setAutoRaise(True)
            b.setToolTip(tr(title))
            style.name(b, tr("Ouvrir : {title}", title=tr(title)))
            b.clicked.connect(lambda _c=False, i=i: self._fly(i))
            rl.addWidget(b)
            self.rail_btns[title] = b
        rl.addStretch(1)
        lay.addWidget(self.rail)
        self.collapse_btn.clicked.connect(lambda: self.set_strip(True))
        self.expand_btn.clicked.connect(lambda: self.set_strip(False))
        self.strip.chosen.connect(self.show_index)
        self.strip.set_current(0)
        self.strip_on = False
        self.set_strip(bool(page.prefs["panel_strip"]), save=False)

    def set_strip(self, on: bool, save: bool = True) -> None:
        self._close_popup()
        self.strip_on = on
        self.splitter.setVisible(not on)
        self.rail.setVisible(on)
        if save:
            self.page._save_pref("panel_strip", on)
        self.strip_changed.emit(on)

    def reset_panels(self) -> None:
        self.set_strip(False)
        self.inspector.set_all_open(True)
        self.page._save_pref("sections", {})
        self.splitter.setSizes([1, 1])

    def _widget_for(self, i: int) -> QWidget:
        return (*self._tabs, *(self.inspector.sections[k] for k in ("points", "transform", "threads", "document")))[i]

    def _fly(self, i: int) -> None:
        """Volet volant : le widget de la section quitte sa mise en page le temps du volet, puis y revient."""
        self._close_popup()
        w = self._widget_for(i)
        lay = w.parentWidget().layout()
        forced = i >= 2 and not w.is_open
        if forced:                                          # section repliée : ouverte le temps du volet, sans toucher au réglage
            with QSignalBlocker(w):
                w.set_open(True, animate=False)
            w.body.refresh()                                # signal bloqué : _toggled ne rafraîchit pas la section (Fils vide sinon)
        self._home = (w, lay, lay.indexOf(w), forced)
        pop = self._popup = _Popup(self, self._close_popup)
        pop.layout().addWidget(w)
        w.show()
        pop.resize(POPUP_W, POPUP_H if i < 2 else max(w.sizeHint().height() + 8, 120))
        btn = self.rail_btns[STRIP_ENTRIES[i][0]]
        pop.move(self.rail.mapToGlobal(QPoint(0, 0)).x() - POPUP_W, btn.mapToGlobal(QPoint(0, 0)).y())
        pop.show()

    def _close_popup(self) -> None:
        pop, home, self._popup, self._home = self._popup, self._home, None, None
        if home is None:
            return
        w, lay, idx, forced = home
        lay.insertWidget(idx, w)
        if forced:
            with QSignalBlocker(w):
                w.set_open(False, animate=False)
        if w in self._tabs:
            self.stack.setCurrentIndex(self.strip.current())
        else:
            w.show()
        pop.hide()
        pop.deleteLater()

    def show_index(self, i: int) -> None:
        self.strip.set_current(i)
        self.stack.setCurrentIndex(i)
        self.inspector.setVisible(i == 0)                   # Séquence : l'arbre occupe toute la hauteur
        self._fit_top()

    def _fit_top(self) -> None:
        """Onglet Calques : le haut ne dépasse pas son contenu (pas de vide sous la liste) ; Séquence : toute la hauteur."""
        top = getattr(self, "top", None)
        if top is None or self.stack.currentIndex() != 0 or self.objects.parentWidget() is not self.stack:
            if top is not None:
                top.setMaximumHeight(QT_MAX)
            return
        o, lay = self.objects, top.layout()
        m = lay.contentsMargins()
        body = o.heightForWidth(top.width()) if o.hasHeightForWidth() else -1
        want = (m.top() + m.bottom() + self._strip_row.sizeHint().height() + lay.spacing()
                + (body if body > 0 else o.sizeHint().height()))
        top.setMaximumHeight(want)
        sizes = self.splitter.sizes()
        if sizes[0] != want and sum(sizes) > want:          # le séparateur ne regrandit pas seul un bloc non extensible
            self.splitter.setSizes([want, sum(sizes) - want])

    def refresh(self, m: dict | None = None) -> None:
        """`m` : métriques de la page déjà calculées (évite un second aplatissement dans la Séquence)."""
        for w in (*self._tabs, self.inspector):
            w.refresh(m) if w is self.sequence else w.refresh()

    def sync_selection(self) -> None:
        self.objects.sync_selection()
        self.sequence.sync_selection()
        self.props.refresh()
        self.points.refresh()

    def focus_transform(self) -> None:
        """Ouvre la section Transformation de l'inspecteur (onglet Calques) et place le curseur dans le champ de rotation."""
        self.show_index(0)
        self.inspector.open_section("transform")
        field = self.props.angle_spin if self.props.angle_spin.isEnabled() else self.props.rotate_spin
        if field.isVisibleTo(self):
            field.setFocus()
            field.selectAll()
        else:                                               # rien de sélectionné : les champs sont masqués
            self.inspector.sections["transform"].header.setFocus()

    def set_tokens(self, t) -> None:
        self._t = t
        for (title, name), b in zip(STRIP_ENTRIES, self.rail_btns.values()):
            b.setIcon(icons.icon(name, t, 18))
        self.strip.set_tokens(t)
        self.objects.set_tokens(t)
        self.sequence.set_tokens(t)
        self.inspector.set_tokens(t)
