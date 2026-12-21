"""Onglet Favoris : accès rapide aux motifs favoris, indépendant des filtres de la grille."""
from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QMimeData, QModelIndex, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QLabel, QListView, QStackedLayout, QStyle,
                               QStyledItemDelegate, QWidget)

from core import currency, explore
from core.explore_sources.pricing import FREE, pricing
from core.i18n import tr
from core.models import Filtres, Motif
from core.repos import MotifRepo
from ui import style
from ui.state import CatalogueState
from ui.theme import tokens as tk
from ui.thumbs import ThumbLoader
from ui.widgets import motif_drag
from ui.widgets.cards import paint_badges

MotifRole = Qt.ItemDataRole.UserRole + 1
SubRole = Qt.ItemDataRole.UserRole + 2     # 2e ligne des bookmarks (site · prix · dimensions)
ROW_H, THUMB = 60, 48
REMOTE_BASE = -1_000_000        # favoris distants (liens Explorer) : ids synthétiques REMOTE_BASE - n, jamais en base
LIMIT = 500


class _Model(QAbstractListModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[Motif] = []
        self.subs: dict[int, str] = {}

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        m = self.rows[index.row()]
        if role == MotifRole:
            return m
        if role == SubRole:
            return self.subs.get(m.id, "")
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
            return m.title
        return None

    def flags(self, index):
        base = super().flags(index)
        return base | Qt.ItemFlag.ItemIsDragEnabled if index.isValid() else base

    def set_rows(self, rows: list[Motif]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def refresh_turns(self, new: list[Motif]) -> None:
        """Remplace les lignes dont l'orientation a changé (dataChanged ciblé, sans réinitialiser la liste)."""
        for i, (a, b) in enumerate(zip(self.rows, new)):
            if a is not b:
                self.rows[i] = b
                self.dataChanged.emit(self.index(i), self.index(i))


class _Delegate(QStyledItemDelegate):
    def __init__(self, loader: ThumbLoader, parent=None) -> None:
        super().__init__(parent)
        self._loader = loader
        self.tokens: tk.Tokens = tk.JOUR

    def sizeHint(self, option, index) -> QSize:
        return QSize(100, ROW_H)

    def paint(self, p: QPainter, option, index) -> None:
        m: Motif | None = index.data(MotifRole)
        if m is None:
            return
        t = self.tokens
        r = option.rect.adjusted(8, 2, -8, -2)
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(Qt.PenStyle.NoPen)
        if option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver):
            p.setBrush(tk.qcolor(t.soft if option.state & QStyle.StateFlag.State_Selected else t.hover))
            p.drawRoundedRect(QRectF(r), 8, 8)
            if option.state & QStyle.StateFlag.State_Selected:
                p.setBrush(tk.qcolor(t.accent))
                p.drawRect(option.rect.left(), r.top(), 3, r.height())          # barre active (comme les arbres)
        img = QRect(r.left() + 4, r.top() + (r.height() - THUMB) // 2, THUMB, THUMB)
        p.setBrush(tk.qcolor(t.paper))
        p.drawRoundedRect(QRectF(img), 6, 6)
        dpr = p.device().devicePixelRatioF() if p.device() else 1.0
        size = self._loader.bucket_for(THUMB, dpr)
        found, pm = self._loader.peek(m.id, size)
        if not found and m.showable:
            self._loader.request(m, size)
            pm = self._loader.best(m.id)
        if pm is not None:
            if m.quarter_turns % 4:
                pm = self._loader.rotated(m.id, pm, m.quarter_turns)
            k = min((THUMB - 6) / pm.width(), (THUMB - 6) / pm.height())
            w, h = pm.width() * k, pm.height() * k
            p.drawPixmap(QRectF(img.center().x() - w / 2, img.center().y() - h / 2, w, h), pm,
                         QRectF(0, 0, pm.width(), pm.height()))
        x = img.right() + 10
        f = QFont(p.font())
        f.setPointSizeF(12.0)
        p.setFont(f)
        fm = QFontMetrics(f)
        line = QRect(x, r.top() + 9, r.right() - x - 6, fm.height())
        p.setPen(tk.qcolor(t.text))
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter, fm.elidedText(m.title, Qt.TextElideMode.ElideMiddle,
                                                                    line.width()))
        if m.id <= REMOTE_BASE:                                                   # bookmark Explorer, pas un fichier local
            f.setPointSizeF(10.0)
            p.setFont(f)
            p.setPen(tk.qcolor(t.text2))
            sub = index.data(SubRole)
            p.drawText(QRect(x, line.bottom() + 3, line.width(), 16), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f).elidedText(sub, Qt.TextElideMode.ElideRight, line.width()))
        else:
            paint_badges(p, QRect(x, line.bottom() + 3, line.width(), 16), m, t)
        if option.state & QStyle.StateFlag.State_HasFocus:                        # anneau de focus clavier
            p.setPen(QPen(tk.qcolor(t.focus), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(r).adjusted(1, 1, -1, -1), 8, 8)
        p.restore()


def _subtitle(r) -> str:
    """« Site · prix (ou Gratuit) · 10 × 15 cm » ; rien pour un payant sans prix connu."""
    free = pricing(r.price, explore.site_type(r.source)) == FREE
    parts = [explore.source_names().get(r.source, r.source), tr("Gratuit") if free else currency.to_eur(r.price)]
    parts = [p for p in parts if p]
    try:
        w, h = (float(v) / 10 for v in r.dims.lower().replace("×", "x").split("x"))
        parts.append(f"{w:g} × {h:g} cm")
    except ValueError:
        pass
    return " · ".join(parts)


class _FavList(QListView):
    """Liste des favoris : les lignes se glissent vers le bloc Machine."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)

    def mimeData(self, indexes) -> QMimeData:
        rows = self.model().rows
        return motif_drag.encode(rows[i.row()].id for i in sorted(indexes, key=lambda i: i.row())
                                 if i.isValid() and 0 <= i.row() < len(rows))

    def startDrag(self, supported_actions) -> None:
        idx = sorted(self.selectionModel().selectedIndexes(), key=lambda i: i.row())
        motif_drag.start_drag(self, self.mimeData(idx), idx, len(idx))


class FavoritesPanel(QWidget):
    chosen = Signal(int)
    preview_requested = Signal(int)
    context_requested = Signal(int, object)          # id, position globale
    count_changed = Signal(int)

    def __init__(self, ctx, state: CatalogueState, loader: ThumbLoader, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._loader = loader
        self._serial = 0
        self.model = _Model(self)
        self.view = _FavList()
        self.view.setObjectName("FavoritesView")
        self.view.setModel(self.model)
        self.view.setDragEnabled(True)
        self.view.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.view.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.delegate = _Delegate(loader, self)
        self.view.setItemDelegate(self.delegate)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setUniformItemSizes(True)
        self.view.setMouseTracking(True)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        style.name(self.view, tr("Favoris"), tr("Entrée : sélectionner ; double-clic : grand aperçu"))
        self.empty = QLabel(tr("Aucun favori.\n⌘D ajoute le motif sélectionné."))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("role", "secondary")
        self._stack = QStackedLayout(self)
        self._stack.addWidget(self.empty)
        self._stack.addWidget(self.view)
        self.view.clicked.connect(lambda i: self._chosen(i.data(MotifRole).id))
        self.view.activated.connect(lambda i: self._chosen(i.data(MotifRole).id))
        self.view.doubleClicked.connect(lambda i: self._preview(i.data(MotifRole).id))
        self.view.customContextMenuRequested.connect(self._context)
        loader.loaded.connect(lambda _i: self.view.viewport().update() if self.isVisible() else None)
        self._timer = QTimer(self)                   # regroupe les rafales de signaux
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self.reload)
        state.data_changed.connect(self._timer.start)
        ctx.database_changed.connect(self._timer.start)
        state.orientation_changed.connect(self._turns_changed)
        self._remote: list = []                      # bookmarks Explorer (core.explore.Result)
        self._explore = False                        # False : favoris locaux seuls ; True : bookmarks seuls
        self._local_rows: list[Motif] = []
        self._actions = None

    def _turns_changed(self, ids) -> None:
        db = getattr(self._ctx, "db", None)
        if db is None or not self.model.rows:
            return
        try:
            self.model.refresh_turns(MotifRepo(db).with_turns(self.model.rows, {int(i) for i in ids}))
        except Exception:  # noqa: BLE001 - base fermée
            pass

    def mimeData(self, indexes) -> QMimeData:
        return self.view.mimeData(indexes)

    def set_tokens(self, t) -> None:
        self.delegate.tokens = t
        self.view.viewport().update()

    def schedule(self) -> None:
        self._timer.start()

    def reload(self) -> None:
        self._serial += 1
        serial, db = self._serial, self._ctx.db
        f = Filtres(favoris=True, inclure_illisibles=False)
        self._ctx.runner.submit(lambda _c: MotifRepo(db).query(f, "titre", 0, LIMIT), key="favorites",
                                on_result=lambda rows: self._fill(serial, rows))

    def _fill(self, serial: int, rows: list[Motif]) -> None:
        if serial != self._serial:
            return
        self._local_rows = rows
        self._show_rows()

    def _show_rows(self) -> None:
        if self._explore:
            rows = [Motif(id=REMOTE_BASE - i, sha256=r.key, title=r.title, format="") for i, r in enumerate(self._remote)]
            self.model.subs = {REMOTE_BASE - i: _subtitle(r) for i, r in enumerate(self._remote)}
        else:
            rows, self.model.subs = self._local_rows, {}
        self.empty.setText(tr("Aucun bookmark d'exploration.\nLe signet d'une fiche l'ajoute ici.") if self._explore
                           else tr("Aucun favori.\n⌘D ajoute le motif sélectionné."))
        self.model.set_rows(rows)
        self._stack.setCurrentIndex(1 if rows else 0)
        self.count_changed.emit(len(rows))

    # --- bookmarks (liens Explorer) ----------------------------------------------------------------------------
    def set_explore(self, on: bool) -> None:
        """Mode Explorer : bookmarks seuls ; sinon favoris locaux seuls."""
        if on == self._explore:
            return
        self._explore = on
        if on and self._actions is not None:
            self._remote_changed()
        else:
            self._show_rows()

    def set_remote(self, actions) -> None:
        """Branche le contrôleur Explorer : ses favoris distants s'affichent à la suite des favoris locaux."""
        self._actions = actions
        actions.favorites_changed.connect(self._remote_changed)
        self._remote_changed()

    def _remote_changed(self) -> None:
        self._remote = self._actions.favorites()
        self._show_rows()
        if not self._explore:
            return
        todo = [(REMOTE_BASE - i, r) for i, r in enumerate(self._remote)]

        def thumbs(tc) -> None:
            for mid, r in todo:
                if tc.cancelled:
                    return
                try:
                    if r.thumb_url and not self._loader.peek(mid, 0)[0]:
                        tc.event((mid, explore.thumbnail(r.thumb_url, r.source, cancel=tc.cancel)))
                except Exception:                    # vignette indisponible : la ligne reste sans image
                    continue

        self._ctx.runner.submit(thumbs, key="explore-fav-thumbs", on_event=self._remote_thumb)

    def _remote_thumb(self, item) -> None:
        pm = QPixmap()
        if pm.loadFromData(item[1]):
            self._loader.set_external(item[0], pm)

    def _remote_of(self, motif_id: int):
        i = REMOTE_BASE - motif_id
        return self._remote[i] if motif_id <= REMOTE_BASE and 0 <= i < len(self._remote) else None

    def _chosen(self, motif_id: int) -> None:
        if self._remote_of(motif_id) is None:
            self.chosen.emit(motif_id)

    def _preview(self, motif_id: int) -> None:
        r = self._remote_of(motif_id)
        if r is not None:
            self._actions.open_page(r)
        else:
            self.preview_requested.emit(motif_id)

    def _context(self, pt) -> None:
        idx = self.view.indexAt(pt)
        if idx.isValid():
            mid = idx.data(MotifRole).id
            if (r := self._remote_of(mid)) is not None:
                self._actions.build_menu(r, "", self, remote=True).exec(self.view.viewport().mapToGlobal(pt))
                return
            self.chosen.emit(mid)
            self.context_requested.emit(mid, self.view.viewport().mapToGlobal(pt))
