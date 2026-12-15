"""Vue par dossiers : grille de tambours à broder, fil d'Ariane, navigation clavier/souris."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import (QAbstractListModel, QEvent, QMimeData, QModelIndex, QRect, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import (QFont, QFontMetrics, QPainter, QPalette, QPixmap, QTextLayout, QTextOption,
                           QTransform)
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QListView, QMenu,
                               QPushButton, QStackedWidget, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr, trn
from ui import folder_query as fq
from ui import style
from ui.widgets import motif_drag
from ui.catalogue_query import Scope
from core.repos import SpoolMapRepo
from ui.context import AppContext
from ui.folder_query import Node, PatternEntry
from ui.hoop_cover import CoverLoader, CoverSpec, Theme

TILE_W, TILE_H = 176, 236
ICON = 148
SPACING = 8
NAME_PT, COUNT_PT = 13.0, 11.0
ENTRY_ROLE = Qt.ItemDataRole.UserRole + 1


@dataclass(frozen=True)
class Entry:
    kind: str                    # "dir" | "pattern"
    label: str
    tooltip: str
    node: Node | None            # dossier ouvert (bout de chaîne) pour kind == "dir"
    pattern: PatternEntry | None
    count: int                   # motifs distincts (dossier)
    subdirs: int                 # sous-dossiers directs (dossier)
    cover: PatternEntry | None
    hue_key: str

    @property
    def stacked(self) -> bool:
        return self.kind == "dir" and self.subdirs > 0

    @property
    def counter(self) -> str:
        return fq.count_text(self.count, self.subdirs) if self.kind == "dir" else ""

    @property
    def accessible(self) -> str:
        if self.kind == "pattern":
            return tr("Motif {label}, formats {formats}", label=self.label, formats=", ".join(self.pattern.formats))
        parts = [trn(self.count, "{n} motif", "{n} motifs")]
        if self.subdirs:
            parts.append(trn(self.subdirs, "{n} dossier", "{n} dossiers"))
        return tr("Dossier {label}, {parts}", label=self.label, parts=", ".join(parts))

    @property
    def formats_text(self) -> str:
        """Ligne secondaire de la tuile motif : « EXP · PES · VP3 »."""
        return " · ".join(self.pattern.formats) if self.pattern is not None else ""

    @property
    def identity(self) -> tuple:
        return ("dir", self.node.key) if self.kind == "dir" else ("pattern", self.pattern.pattern_id)


def entries_for(node: Node) -> list[Entry]:
    """Dossiers d'abord (chaînes condensées), puis motifs directs."""
    out: list[Entry] = []
    for d in node.dirs:
        t = d.tail()
        tip = d.abs_dir if d.is_source else "/".join(n.name for n in d.chain())
        out.append(Entry("dir", d.label, tip, t, None, t.count, len(t.dirs), t.cover_entry,
                         t.hue_key))
    for p in node.patterns:
        tip = tr("{filename}\nFormats : {formats}", filename=p.filename, formats=", ".join(p.formats))
        out.append(Entry("pattern", fq.display_label(p.name), tip, None, p, 1, 0, p,
                         node.hue_key))
    return out


class FolderModel(QAbstractListModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.entries: list[Entry] = []

    def set_entries(self, entries: list[Entry]) -> None:
        self.beginResetModel()
        self.entries = entries
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.entries)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return None
        e = self.entries[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return e.label
        if role == Qt.ItemDataRole.ToolTipRole:
            return e.tooltip
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return e.accessible
        if role == ENTRY_ROLE:
            return e
        return None

    def flags(self, index):
        base = super().flags(index)
        e = self.entries[index.row()] if index.isValid() and 0 <= index.row() < len(self.entries) else None
        return base | Qt.ItemFlag.ItemIsDragEnabled if e is not None and e.kind == "pattern" else base


def wrap_elide(text: str, font: QFont, width: int, max_lines: int = 2) -> list[str]:
    """Coupe `text` sur `max_lines` lignes au plus ; la dernière est élidée si besoin."""
    fm = QFontMetrics(font)
    layout = QTextLayout(text, font)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(opt)
    lines: list[str] = []
    layout.beginLayout()
    try:
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            start = line.textStart()
            if len(lines) == max_lines - 1:
                rest = text[start:].strip()
                lines.append(fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)
                             if fm.horizontalAdvance(rest) > width else rest)
                break
            lines.append(text[start:start + line.textLength()].strip())
    finally:
        layout.endLayout()
    return lines or [""]


class FolderDelegate(QStyledItemDelegate):
    """Tuile : tambour, nom (13 pt semi-gras, 2 lignes), compteur (11 pt)."""

    def __init__(self, loader: CoverLoader, spec_fn, parent=None) -> None:
        super().__init__(parent)
        self._loader = loader
        self._spec_fn = spec_fn
        self.turns: dict[int, int] = {}                    # id de motif -> quarts de tour mémorisés (affichage)
        self._rotated: OrderedDict[tuple, QPixmap] = OrderedDict()

    def cover_pixmap(self, e: Entry, spec: CoverSpec) -> QPixmap:
        """Couverture de la tuile ; la tuile d'un motif est pivotée selon l'orientation mémorisée de son
        fichier (pixmap en cache seulement, mémorisé : pas de rotation à chaque peinture)."""
        pm = self._loader.pixmap(spec)
        qt = self.turns.get(e.pattern.pattern_id, 0) % 4 if e.kind == "pattern" and e.pattern else 0
        if not qt or self._loader.cached(spec.key) is None:
            return pm
        key = (spec.key, pm.cacheKey(), qt)
        out = self._rotated.get(key)
        if out is None:
            out = pm.transformed(QTransform().rotate(90 * qt), Qt.TransformationMode.SmoothTransformation)
            out.setDevicePixelRatio(pm.devicePixelRatio())
            self._rotated[key] = out
            while len(self._rotated) > 120:
                self._rotated.popitem(last=False)
        else:
            self._rotated.move_to_end(key)
        return out

    def sizeHint(self, option, index) -> QSize:
        return QSize(TILE_W, TILE_H)

    @staticmethod
    def name_font(base: QFont) -> QFont:
        f = QFont(base)
        f.setPointSizeF(NAME_PT)
        f.setWeight(QFont.Weight.DemiBold)
        return f

    @staticmethod
    def count_font(base: QFont) -> QFont:
        f = QFont(base)
        f.setPointSizeF(COUNT_PT)
        f.setWeight(QFont.Weight.Normal)
        return f

    @staticmethod
    def counter_color(palette: QPalette, selected: bool):
        if selected:
            return palette.color(QPalette.ColorRole.HighlightedText)
        return style.secondary_color(palette)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        e: Entry = index.data(ENTRY_ROLE)
        if e is None:
            return
        pal = option.palette
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focus = bool(option.state & QStyle.StateFlag.State_HasFocus)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tile = r.adjusted(2, 2, -2, -2)
        text_role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.WindowText
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pal.color(QPalette.ColorRole.Highlight))
            painter.drawRoundedRect(tile, 12, 12)
        elif hover:                                        # anneau renforcé + léger fond
            fill = pal.color(QPalette.ColorRole.WindowText)
            fill.setAlphaF(0.06)
            edge = pal.color(QPalette.ColorRole.WindowText)
            edge.setAlphaF(0.30)
            painter.setBrush(fill)
            pen = painter.pen()
            pen.setColor(edge)
            pen.setWidthF(1.5)
            painter.setPen(pen)
            painter.drawRoundedRect(tile, 12, 12)
        if focus:                                          # focus clavier visible
            ring = pal.color(QPalette.ColorRole.HighlightedText if selected
                             else QPalette.ColorRole.Highlight)
            pen = painter.pen()
            pen.setColor(ring)
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(r.adjusted(5, 5, -5, -5), 9, 9)
        # couverture
        dpr = option.widget.devicePixelRatioF() if option.widget is not None else 1.0
        spec = self._spec_fn(e, dpr)
        painter.drawPixmap(r.left() + (r.width() - ICON) // 2, r.top() + 6,
                           self.cover_pixmap(e, spec))
        # texte
        text_w = r.width() - 20
        x = r.left() + 10
        y = r.top() + 6 + ICON + 4
        base = option.font
        nf = self.name_font(base)
        fm = QFontMetrics(nf)
        painter.setFont(nf)
        painter.setPen(pal.color(text_role))
        for line in wrap_elide(e.label, nf, text_w, 2):
            painter.drawText(QRect(x, y, text_w, fm.height()), Qt.AlignmentFlag.AlignHCenter
                             | Qt.AlignmentFlag.AlignVCenter, line)
            y += fm.height()
        if e.formats_text:                                 # formats disponibles, 2 lignes au plus
            cf = self.count_font(base)
            cfm = QFontMetrics(cf)
            painter.setFont(cf)
            painter.setPen(self.counter_color(pal, selected))
            for line in wrap_elide(e.formats_text, cf, text_w, 2):
                painter.drawText(QRect(x, y + 1, text_w, cfm.height()),
                                 Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line)
                y += cfm.height()
        if e.counter:
            cf = self.count_font(base)
            painter.setFont(cf)
            painter.setPen(self.counter_color(pal, selected))
            painter.drawText(QRect(x, y + 1, text_w, QFontMetrics(cf).height()),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetrics(cf).elidedText(e.counter, Qt.TextElideMode.ElideRight, text_w))
        painter.restore()


class _TileView(QListView):
    open_requested = Signal(QModelIndex)
    parent_requested = Signal()
    viewport_changed = Signal()
    preview_key = Signal()                                # Espace : aperçu du motif courant
    drag_requested = Signal(list)                         # index des tuiles motif à glisser vers la machine

    def startDrag(self, supported_actions) -> None:
        idx = [i for i in sorted(self.selectionModel().selectedIndexes(), key=lambda i: i.row())
               if getattr(i.data(ENTRY_ROLE), "kind", "") == "pattern"]
        if idx:
            self.drag_requested.emit(idx)

    def keyPressEvent(self, ev) -> None:
        key, cmd = ev.key(), bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Space and not ev.modifiers():
            e = self.currentIndex().data(ENTRY_ROLE)
            if e is not None and e.kind == "pattern":
                self.preview_key.emit()
                ev.accept()
                return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) or (cmd and key == Qt.Key.Key_Down):
            if self.currentIndex().isValid():
                self.open_requested.emit(self.currentIndex())
            ev.accept()
            return
        if cmd and key == Qt.Key.Key_Up:                  # Cmd+Haut sur macOS (Qt échange Ctrl/Cmd)
            self.parent_requested.emit()
            ev.accept()
            return
        super().keyPressEvent(ev)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.viewport_changed.emit()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.viewport_changed.emit()


# --- fil d'Ariane --------------------------------------------------------------------------
class BreadcrumbBar(QWidget):
    navigate = Signal(object)            # Node cible
    MAX_SEGMENT = 220

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segments: list[tuple[str, str, Node]] = []
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        self.buttons: list[QToolButton] = []
        self.overflow: QToolButton | None = None
        self.last: QLabel | None = None
        self.hidden: list[tuple[str, str, Node]] = []
        self.setMinimumWidth(0)
        self._width = -1
        style.name(self, tr("Fil d'Ariane"))

    def set_path(self, segments: list[tuple[str, str, Node]]) -> None:
        self._segments = segments
        self._rebuild()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self.width() != self._width:
            self._rebuild()

    def _rebuild(self) -> None:
        self._width = self.width()
        while self._lay.count():
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.buttons, self.overflow, self.last, self.hidden = [], None, None, []
        segs = self._segments
        if not segs:
            return
        fm = self.fontMetrics()
        bold = QFont(self.font())
        bold.setBold(True)
        bfm = QFontMetrics(bold)

        def text(label: str, metrics) -> str:
            return metrics.elidedText(label, Qt.TextElideMode.ElideMiddle, self.MAX_SEGMENT)

        sep_w = fm.horizontalAdvance("›") + 10
        widths = [fm.horizontalAdvance(text(s[0], fm)) + 22 for s in segs]
        widths[-1] = bfm.horizontalAdvance(text(segs[-1][0], bfm)) + 10
        avail = max(self.width(), 1)
        n = len(segs)
        first_hidden = last_hidden = -1          # segments cachés : [first_hidden, last_hidden]
        if n > 2:
            total = sum(widths) + sep_w * (n - 1)
            hide_to = 0
            ell_w = fm.horizontalAdvance("…") + 22 + sep_w
            while total + (ell_w if hide_to else 0) > avail and hide_to < n - 2:
                hide_to += 1
                total -= widths[hide_to] + sep_w
            if hide_to:
                first_hidden, last_hidden = 1, hide_to
        for i, (label, tip, node) in enumerate(segs):
            if first_hidden <= i <= last_hidden:
                if i == first_hidden:
                    self._add_overflow(segs[first_hidden:last_hidden + 1])
                    self._add_sep()
                continue
            if i == n - 1:
                lab = QLabel(text(label, bfm))
                lab.setFont(bold)
                lab.setToolTip(tip)
                style.name(lab, tr("Dossier actuel : {label}", label=label))
                self._lay.addWidget(lab)
                self.last = lab
            else:
                btn = QToolButton()
                btn.setAutoRaise(True)
                btn.setText(text(label, fm))
                btn.setToolTip(tip)
                style.name(btn, tr("Aller au dossier {label}", label=label))
                btn.clicked.connect(lambda _c=False, nd=node: self.navigate.emit(nd))
                self._lay.addWidget(btn)
                self.buttons.append(btn)
                self._add_sep()
        self._lay.addStretch(1)

    def _add_sep(self) -> None:
        sep = QLabel("›")
        sep.setForegroundRole(QPalette.ColorRole.WindowText)
        self._lay.addWidget(sep)

    def _add_overflow(self, hidden: list[tuple[str, str, Node]]) -> None:
        self.hidden = hidden
        btn = QToolButton()
        btn.setAutoRaise(True)
        btn.setText("…")
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        style.name(btn, tr("Dossiers intermédiaires"))
        menu = QMenu(btn)
        for label, tip, node in hidden:
            act = menu.addAction(label)
            act.setToolTip(tip)
            act.triggered.connect(lambda _c=False, nd=node: self.navigate.emit(nd))
        btn.setMenu(menu)
        self._lay.addWidget(btn)
        self.overflow = btn


# --- vue --------------------------------------------------------------------------------------
class FolderView(QWidget):
    location_changed = Signal()
    index_requested = Signal()
    selection_changed = Signal(list)         # ids de carte des motifs sélectionnés (comme la grille)
    preview_requested = Signal(int)          # id de carte
    context_requested = Signal(object)       # position globale

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._scope = Scope()
        self._tree: fq.FolderTree | None = None
        self._location: Node | None = None
        self._theme = Theme.from_palette(self.palette())
        self._quiet = False                  # vrai pendant un rechargement : pas d'écho vers l'état
        self.loader = CoverLoader(ctx.runner, parent=self)
        self.loader.ready.connect(lambda: self.list.viewport().update())

        self.model = FolderModel(self)
        self.list = _TileView()
        self.list.setModel(self.model)
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(True)
        self.list.setUniformItemSizes(True)
        self.list.setSpacing(SPACING)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setSelectionRectVisible(True)     # lasso : glisser depuis l'espace entre les tuiles
        self.list.setDragEnabled(True)              # tuiles motif seulement (flags du modèle) vers le bloc Machine
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.list.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.list.drag_requested.connect(self._drag)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFrameShape(QListView.Shape.NoFrame)
        self.list.setMouseTracking(True)
        self.list.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.delegate = FolderDelegate(self.loader, self.spec_for, self.list)
        self.list.setItemDelegate(self.delegate)
        self.model.modelReset.connect(self._load_turns)
        sig = getattr(ctx, "orientation_changed", None)
        if sig is not None:
            sig.connect(self._turns_changed)
        style.name(self.list, tr("Dossiers et motifs"))
        self.list.doubleClicked.connect(self._open_index)
        self.list.open_requested.connect(self._open_index)
        self.list.parent_requested.connect(self.go_parent)
        self.list.viewport_changed.connect(self._schedule_visible)
        self.list.preview_key.connect(self._preview_current)
        self.list.selectionModel().selectionChanged.connect(self._emit_selection)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context)

        self.breadcrumb = BreadcrumbBar()
        self.breadcrumb.navigate.connect(self.navigate_to)
        self.total_label = QLabel()
        self.total_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header = QHBoxLayout()
        header.setContentsMargins(12, 6, 12, 6)
        header.addWidget(self.breadcrumb, 1)
        header.addWidget(self.total_label)
        browse = QWidget()
        bl = QVBoxLayout(browse)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        bl.addLayout(header)
        bl.addWidget(self.list, 1)

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch(1)
        self.empty_label = QLabel(tr("Rien n'est encore indexé.\nLancez l'indexation pour voir "
                                     "vos dossiers et vos motifs."))
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_btn = QPushButton(tr("Lancer l'indexation"))
        self.empty_btn.clicked.connect(self.index_requested)
        el.addWidget(self.empty_label)
        el.addWidget(self.empty_btn, 0, Qt.AlignmentFlag.AlignCenter)
        el.addStretch(1)

        self.stack = QStackedWidget()
        self.stack.addWidget(browse)
        self.stack.addWidget(empty)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)

        self._vis_timer = QTimer(self)
        self._vis_timer.setSingleShot(True)
        self._vis_timer.setInterval(40)
        self._vis_timer.timeout.connect(self._update_visible)
        self._apply_palette()

    # --- état ---------------------------------------------------------------------------------
    @property
    def location(self) -> Node | None:
        return self._location

    @property
    def can_go_parent(self) -> bool:
        return self._location is not None and len(self._location.breadcrumb()) > 1

    @property
    def is_empty(self) -> bool:
        return self.stack.currentIndex() == 1

    def entries(self) -> list[Entry]:
        return self.model.entries

    def current_entry(self) -> Entry | None:
        idx = self.list.currentIndex()
        return self.model.entries[idx.row()] if idx.isValid() else None

    def selected_pattern_ids(self) -> list[int]:
        """Ids de motif des tuiles motif sélectionnées (dossiers ignorés), dans l'ordre d'affichage."""
        rows = sorted(i.row() for i in self.list.selectionModel().selectedIndexes())
        return [e.pattern.pattern_id for e in (self.model.entries[r] for r in rows)
                if e.kind == "pattern"]

    def selected_card_ids(self) -> list[int]:
        return fq.card_ids(self._ctx.db, self.selected_pattern_ids())

    def mimeData(self, indexes) -> QMimeData:
        """Ids de carte (comme la sélection globale) des tuiles motif parmi `indexes`."""
        pids = [e.pattern.pattern_id for e in (i.data(ENTRY_ROLE) for i in indexes if i.isValid())
                if e is not None and e.kind == "pattern"]
        return motif_drag.encode(fq.card_ids(self._ctx.db, pids))

    def _drag(self, indexes: list) -> None:
        mime = self.mimeData(indexes)
        motif_drag.start_drag(self.list, mime, indexes, len(motif_drag.decode(mime)))

    def _emit_selection(self, *_a) -> None:
        if not self._quiet:
            self.selection_changed.emit(self.selected_card_ids())

    def _preview_current(self) -> None:
        e = self.current_entry()
        if e is not None and e.kind == "pattern":
            self.preview_requested.emit(fq.card_ids(self._ctx.db, [e.pattern.pattern_id])[0])

    def _context(self, pt) -> None:
        """Clic droit : la tuile visée devient la sélection si elle n'en fait pas partie."""
        idx = self.list.indexAt(pt)
        if not idx.isValid():
            return
        sm = self.list.selectionModel()
        if not sm.isSelected(idx):
            sm.setCurrentIndex(idx, sm.SelectionFlag.ClearAndSelect)
        if self.selected_pattern_ids():           # seuls les motifs ont un menu
            self.context_requested.emit(self.list.viewport().mapToGlobal(pt))

    def select_row(self, row: int) -> None:
        idx = self.model.index(row)
        self.list.setCurrentIndex(idx)
        self.list.scrollTo(idx)

    # --- données --------------------------------------------------------------------------------
    def set_scope(self, scope: Scope) -> None:
        """Change de portée (retour à la racine) ou, à portée égale, recharge en gardant la place."""
        if scope != self._scope:
            self._scope = scope
            self._location = None
        self.refresh()

    def refresh(self) -> None:
        """Relit la base ; reste dans le dossier courant, sinon dans l'ancêtre le plus proche."""
        prev = self._location.key if self._location is not None else None
        cur = self.current_entry()
        keep = cur.identity if cur is not None else None
        self._tree = fq.load_tree(self._ctx.db, self._scope)
        if self._tree.empty:
            self._location = None
            self.model.set_entries([])
            self.breadcrumb.set_path([])
            self.total_label.setText("")
            self.stack.setCurrentIndex(1)
            self.location_changed.emit()
            return
        node = self._tree.nearest(prev) if prev is not None else self._tree.root
        self._show(node.tail() if node.condensible else node, keep=keep)

    def _show(self, node: Node, came_from: Node | None = None, keep: tuple | None = None) -> None:
        self._location = node
        self.stack.setCurrentIndex(0)
        entries = entries_for(node)
        self.loader.set_wanted(None)
        self._quiet = True
        self.model.set_entries(entries)
        self.breadcrumb.set_path(node.breadcrumb())
        total = trn(node.count, "{n} motif", "{n} motifs")
        self.total_label.setText(total)
        style.name(self.total_label, tr("Total du dossier : {total}", total=total))
        row = 0
        if came_from is not None:
            row = next((i for i, e in enumerate(entries)
                        if e.kind == "dir" and came_from.is_within(e.node)), 0)
        elif keep is not None:
            row = next((i for i, e in enumerate(entries) if e.identity == keep), 0)
        if entries:
            self.select_row(row)
        self._quiet = False
        if self.isVisible():                      # la sélection globale suit ce que l'on voit
            self._emit_selection()
        self._schedule_visible()
        self.location_changed.emit()

    # --- navigation -------------------------------------------------------------------------------
    def navigate_to(self, node: Node) -> None:
        """Va au dossier `node` ; si on en vient (descendant), le resélectionne."""
        if self._location is None or node is self._location:
            return
        old = self._location
        self._show(node, came_from=old if old.is_within(node) else None)

    def go_parent(self) -> None:
        if self._location is None:
            return
        segs = self._location.breadcrumb()
        if len(segs) > 1:
            self.navigate_to(segs[-2][2])

    def _open_index(self, index: QModelIndex) -> None:
        e = self.model.entries[index.row()] if index.isValid() else None
        if e is None:
            return
        if e.kind == "dir":
            self.navigate_to(e.node)
        else:                                         # motif : aperçu ajusté
            self.preview_requested.emit(fq.card_ids(self._ctx.db, [e.pattern.pattern_id])[0])

    # --- orientation mémorisée (affichage) ------------------------------------------------------------
    def _read_turns(self) -> dict[int, int]:
        ids = [e.pattern.pattern_id for e in self.model.entries if e.kind == "pattern" and e.pattern]
        db = getattr(self._ctx, "db", None)
        if not ids or db is None:
            return {}
        try:
            infos = []
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                infos += [(r["id"], r["card_id"], r["family_id"]) for r in db.connection().execute(
                    f"SELECT id, card_id, family_id FROM pattern WHERE id IN ({','.join('?' * len(part))})", part)]
            return SpoolMapRepo(db).turns_for(infos)
        except Exception:  # noqa: BLE001 - base fermée : tuiles à l'endroit
            return {}

    def _load_turns(self) -> None:
        self.delegate.turns = self._read_turns()

    def _turns_changed(self, _ids=None) -> None:
        """Orientation modifiée ailleurs (aperçu, envoi) : les tuiles concernées se repeignent sur place."""
        old, new = self.delegate.turns, self._read_turns()
        self.delegate.turns = new
        for row, e in enumerate(self.model.entries):
            if e.kind == "pattern" and e.pattern and old.get(e.pattern.pattern_id, 0) != new.get(e.pattern.pattern_id, 0):
                idx = self.model.index(row)
                self.model.dataChanged.emit(idx, idx)

    # --- couvertures ------------------------------------------------------------------------------
    def spec_for(self, e: Entry, dpr: float) -> CoverSpec:
        c = e.cover
        return CoverSpec("folder" if e.kind == "dir" else "pattern", c.path if c else "",
                         c.sha if c else "", fq.stable_hue(e.hue_key), ICON, dpr, e.stacked,
                         self._theme, c.sources if c else ())

    def _schedule_visible(self) -> None:
        self._vis_timer.start()

    def _update_visible(self) -> None:
        """Ne garde en file que les tuiles visibles (plus une marge d'un écran de tuile)."""
        vp = self.list.viewport().rect().adjusted(0, -TILE_H, 0, TILE_H)
        dpr = self.list.devicePixelRatioF()
        keys = set()
        for row, e in enumerate(self.model.entries):
            if self.list.visualRect(self.model.index(row)).intersects(vp):
                keys.add(self.spec_for(e, dpr).key)
        self.loader.set_wanted(keys)

    def _apply_palette(self) -> None:
        pal = self.total_label.palette()
        pal.setColor(QPalette.ColorRole.WindowText, style.secondary_color(self.palette()))
        self.total_label.setPalette(pal)

    def changeEvent(self, ev) -> None:
        if ev.type() == QEvent.Type.PaletteChange:
            theme = Theme.from_palette(self.palette())
            if theme != self._theme:
                self._theme = theme
                self.loader.clear()               # régénéré au changement de palette
                self.list.viewport().update()
            self._apply_palette()
        super().changeEvent(ev)

    def hideEvent(self, ev) -> None:
        self.loader.set_wanted(set())             # rien de visible : plus de rendus inutiles
        super().hideEvent(ev)

    def showEvent(self, ev) -> None:
        self.loader.set_wanted(None)
        self._schedule_visible()
        super().showEvent(ev)
