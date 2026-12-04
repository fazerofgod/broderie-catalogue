"""Bibliothèque (Tous, Favoris, Récents, Alertes, À convertir) et arbre des dossiers sources (⌘-clic : plusieurs dossiers)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QFrame, QMenu, QTreeWidget, QTreeWidgetItem

from core.models import Dossier, Filtres
from core.repos import MotifRepo
from ui import anim, style
from ui.state import (CatalogueState, SCOPE_ALERTS, SCOPE_ALL, SCOPE_CONVERT, SCOPE_FAVORITES, SCOPE_FOLDER,
                      SCOPE_RECENT)
from ui.theme import icons, tokens as tk

ROLE_SCOPE = Qt.ItemDataRole.UserRole
ROLE_DIR = Qt.ItemDataRole.UserRole + 1
ROW_HEIGHT = 24
# cartes affichées : au moins une variante lisible
_READABLE = ("SELECT unit_id FROM pattern WHERE parse_error IS NULL AND format<>'vip'")


def build_counts(db) -> dict[tuple[int, str], set[int]]:
    """Unités (cartes ou familles de tailles ; ensembles d'ids) par (source, dossier relatif), récursif ; « » = racine."""
    out: dict[tuple[int, str], set[int]] = {}
    for r in db.connection().execute(
            "SELECT p.unit_id AS cid, f.folder_id, f.rel_path FROM pattern_file f JOIN pattern p ON "
            "p.id=f.pattern_id WHERE f.missing_since IS NULL AND f.folder_id IN "
            f"(SELECT id FROM source_folder WHERE enabled=1) AND p.unit_id IN ({_READABLE})"):
        parts = r["rel_path"].split("/")[:-1]
        for i in range(len(parts) + 1):
            out.setdefault((r["folder_id"], "/".join(parts[:i])), set()).add(r["cid"])
    return out


class _Tree(QTreeWidget):
    """Style commun : deux colonnes (nom, compteur), sans cadre ni case."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.header().setStretchLastSection(False)
        self.header().setMinimumSectionSize(10)
        self.header().setSectionResizeMode(0, self.header().ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, self.header().ResizeMode.ResizeToContents)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setIndentation(11)
        self.setIconSize(QSize(15, 15))
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setUniformRowHeights(True)
        self.tokens: tk.Tokens | None = None
        self._items: list[QTreeWidgetItem] = []
        self._building = False

    def set_tokens(self, t) -> None:
        self.tokens = t

    def _mk(self, parent, text: str, scope, count: int | None, icon: str,
            dossier: Dossier | None = None) -> QTreeWidgetItem:
        it = QTreeWidgetItem(parent, [text, "" if count is None else str(count)])
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)      # jamais de case
        it.setData(0, ROLE_SCOPE, scope)
        it.setData(0, ROLE_DIR, dossier)
        it.setSizeHint(0, QSize(0, ROW_HEIGHT))
        small = it.font(1)
        small.setPointSizeF(11.0)
        it.setFont(1, small)
        it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.tokens is not None:
            it.setIcon(0, icons.icon(icon, self.tokens, 15))
            it.setForeground(1, tk.qcolor(self.tokens.text2))
        self._items.append(it)
        return it


class LibraryList(_Tree):
    """Tous, Favoris, Récents, Alertes (unités en alerte), À convertir (unités sans aucun EXP)."""

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(5 * ROW_HEIGHT + 4)
        style.name(self, "Bibliothèque", "Tous les motifs, favoris, récents, alertes ou motifs à convertir")
        self.itemSelectionChanged.connect(self._chosen)
        state.scope_changed.connect(self.sync)

    def rebuild(self, total: int) -> None:
        fav = self._ctx.db.connection().execute(
            "SELECT count(DISTINCT p.unit_id) FROM pattern p WHERE p.favorite=1 AND "
            f"p.unit_id IN ({_READABLE}) AND EXISTS (SELECT 1 FROM pattern_file f JOIN source_folder s ON "
            "s.id=f.folder_id WHERE f.pattern_id=p.id AND f.missing_since IS NULL AND s.enabled=1)").fetchone()[0]
        repo = MotifRepo(self._ctx.db)            # mêmes critères que la grille : compteur = nombre de vignettes
        n_alerts = repo.count(Filtres(alerts_only=True, inclure_illisibles=False))
        n_convert = repo.count(Filtres(to_convert=True, inclure_illisibles=False))
        self._building = True
        self.clear()
        self._items = []
        self.all_item = self._mk(self, "Tous les motifs", (SCOPE_ALL, None), total, "grid")
        self.fav_item = self._mk(self, "Favoris", (SCOPE_FAVORITES, None), fav, "heart")
        self.recent_item = self._mk(self, "Récents", (SCOPE_RECENT, None), None, "clock")
        self.alerts_item = self._mk(self, "Alertes", (SCOPE_ALERTS, None), n_alerts, "alert")
        self.convert_item = self._mk(self, "À convertir", (SCOPE_CONVERT, None), n_convert, "convert")
        self._building = False
        self.sync()

    def sync(self) -> None:
        """Reflète la portée active sans rien déclencher."""
        self._building = True
        self.clearSelection()
        if not self._state.multi_dirs:
            for it in self._items:
                if it.data(0, ROLE_SCOPE)[0] == self._state.scope:
                    self.setCurrentItem(it)
        self._building = False

    def _chosen(self) -> None:
        sel = self.selectedItems()
        if not self._building and sel:
            self._state.set_multi_dirs(())
            self._state.set_scope(*sel[0].data(0, ROLE_SCOPE))


class DossiersTree(_Tree):
    remove_requested = Signal(int)          # id de source
    add_requested = Signal()
    reveal_requested = Signal(str)          # chemin du dossier

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self.setAnimated(True)
        self.setExpandsOnDoubleClick(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        style.name(self, "Dossiers", "Arbre des dossiers ; Commande-clic pour en afficher plusieurs")
        self.itemSelectionChanged.connect(self._chosen)
        state.scope_changed.connect(self.sync)
        self.total = 0

    def rebuild(self) -> None:
        """Reconstruit l'arbre depuis la base en conservant sélection et dépliages."""
        self.setAnimated(anim.enabled())
        expanded = {it.data(0, ROLE_DIR) for it in self._items if it.isExpanded()}
        first = not self._items
        self._building = True
        self.clear()
        self._items = []
        counts = build_counts(self._ctx.db)
        self.total = len(set().union(*(v for (_s, rel), v in counts.items() if not rel))) if counts else 0
        subdirs: dict[tuple[int, str], set[str]] = {}
        for (sid, rel) in counts:
            if rel:
                subdirs.setdefault((sid, rel.rsplit("/", 1)[0] if "/" in rel else ""), set()).add(rel)

        def add_dir(parent, sid: int, rel: str, name: str, path: str) -> QTreeWidgetItem:
            d = Dossier(sid, rel)
            it = self._mk(parent, name, (SCOPE_FOLDER, d), len(counts.get((sid, rel), ())), "folder", d)
            it.setToolTip(0, path)
            for sub in sorted(subdirs.get((sid, rel), ()), key=str.casefold):
                leaf = sub.rsplit("/", 1)[-1]
                add_dir(it, sid, sub, leaf, f"{path}/{leaf}")
            if d in expanded:
                it.setExpanded(True)
            return it

        sources = [f for f in self._ctx.folders.list() if f.enabled]
        for src in sources:
            root = add_dir(self, src.id, "", src.path.rstrip("/").rsplit("/", 1)[-1] or src.path, src.path)
            if first and len(sources) == 1:
                root.setExpanded(True)
        self._building = False
        alive = {it.data(0, ROLE_DIR) for it in self._items}
        if any(d not in alive for d in self._state.multi_dirs):
            self._state.set_multi_dirs(d for d in self._state.multi_dirs if d in alive)
        if self._state.scope == SCOPE_FOLDER and self._state.selected_dir not in alive:
            self._state.set_scope(SCOPE_ALL)
        self.sync()

    def sync(self) -> None:
        wanted = set(self._state.multi_dirs)
        if not wanted and self._state.scope == SCOPE_FOLDER:
            wanted = {self._state.selected_dir}
        if {it.data(0, ROLE_DIR) for it in self.selectedItems()} == wanted:
            return
        self._building = True
        self.clearSelection()
        for it in self._items:
            if it.data(0, ROLE_DIR) in wanted:
                it.setSelected(True)
        self._building = False

    def _chosen(self) -> None:
        if self._building:
            return
        dirs = [it.data(0, ROLE_DIR) for it in self._items if it.isSelected()]
        if not dirs:
            if self._state.multi_dirs or self._state.scope == SCOPE_FOLDER:
                self._state.set_multi_dirs(())
                self._state.set_scope(SCOPE_ALL)
            return
        self._state.set_multi_dirs(dirs if len(dirs) > 1 else ())
        self._state.set_scope(SCOPE_FOLDER, dirs[0])

    def current_source_id(self) -> int | None:
        sel = self.selectedItems()
        return sel[0].data(0, ROLE_DIR).source_id if len(sel) == 1 else None

    def source_id_of(self, it: QTreeWidgetItem | None) -> int | None:
        d = it.data(0, ROLE_DIR) if it else None
        return d.source_id if d is not None and d.rel == "" else None

    def build_menu(self, it: QTreeWidgetItem | None) -> QMenu:
        menu = QMenu(self)
        if it is not None:
            menu.addAction("Afficher dans le Finder", lambda: self.reveal_requested.emit(it.toolTip(0)))
            menu.addSeparator()
        menu.addAction("Ajouter un dossier…", self.add_requested.emit)
        sid = self.source_id_of(it)
        if sid is not None:
            menu.addAction("Retirer le dossier du catalogue…", lambda: self.remove_requested.emit(sid))
        return menu

    def _menu(self, pos) -> None:
        self.build_menu(self.itemAt(pos)).exec(self.viewport().mapToGlobal(pos))
