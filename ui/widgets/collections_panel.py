"""Bloc « Collections » du panneau gauche : collections et projets (regroupements nommés de motifs).

Clic = affiche la collection dans la grille (navigation exclusive : `state.set_collection`). Menu « … » du bloc et
clic droit : nouvelle collection / nouveau projet, renommer, supprimer (les motifs ne sont jamais supprimés).
Glisser des motifs de la grille sur une ligne les y ajoute. Se rafraîchit sur `state.collections_changed`."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QLabel, QMenu, QTreeWidgetItem, QVBoxLayout, QWidget

from core.i18n import tr, trn
from core.repos import CollectionRepo
from core.repositories import RepoError
from ui import dialogs, style
from ui.state import SCOPE_COLLECTION, CatalogueState
from ui.widgets import motif_drag
from ui.widgets.folders_tree import ROLE_DIR, ROLE_SCOPE, ROW_HEIGHT, _Tree

ICONS = {"collection": "library", "project": "pin"}


def empty_text() -> str:
    return tr("Créez une collection (ex. Cadeaux Noël)")


class _CollectionTree(_Tree):
    """Liste des collections ; accepte le dépôt de motifs de la grille sur une ligne."""
    motifs_dropped = Signal(int, list)          # id de collection, ids de motifs

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setAcceptDrops(True)

    def _target(self, e) -> QTreeWidgetItem | None:
        return self.itemAt(e.position().toPoint()) if motif_drag.decode(e.mimeData()) else None

    def dragEnterEvent(self, e) -> None:
        e.acceptProposedAction() if motif_drag.decode(e.mimeData()) else e.ignore()

    def dragMoveEvent(self, e) -> None:
        it = self._target(e)
        if it is None:
            e.ignore()                                        # curseur « interdit » hors d'une ligne
            return
        self.setCurrentItem(it)
        e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        it = self._target(e)
        if it is None:
            e.ignore()
            return
        e.acceptProposedAction()
        self.motifs_dropped.emit(int(it.data(0, ROLE_SCOPE)[1]), motif_drag.decode(e.mimeData()))


class CollectionsPanel(QWidget):
    content_changed = Signal()           # hauteur de contenu modifiée (lignes, état vide)
    message = Signal(str)                # retour utilisateur (toast) : ajout par glisser-déposer

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self._building = False
        self.tree = _CollectionTree()
        self.list = self.tree
        style.name(self.tree, tr("Collections"), tr("Cliquer affiche la collection ; glisser des motifs dessus les y ajoute"))
        self.empty = QLabel(empty_text())
        self.empty.setProperty("role", "secondary")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(8, 4, 8, 4)
        style.name(self.empty, tr("Aucune collection"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tree)
        lay.addWidget(self.empty)
        self.tree.itemSelectionChanged.connect(self._chosen)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.rename_interactive(self._cid(it)))
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.motifs_dropped.connect(self.add_motifs)
        state.collections_changed.connect(self.refresh)
        state.scope_changed.connect(self.sync)
        state.collection_changed.connect(self.sync)
        sig = getattr(ctx, "database_changed", None)
        if sig is not None:
            sig.connect(self.refresh)
        self.refresh()

    @property
    def _repo(self) -> CollectionRepo:
        return CollectionRepo(self._ctx.db)

    @staticmethod
    def _cid(item) -> int | None:
        return None if item is None else int(item.data(0, ROLE_SCOPE)[1])

    def set_tokens(self, t) -> None:
        self.tree.set_tokens(t)
        self.refresh()

    def current_id(self) -> int | None:
        return self._cid(self.tree.currentItem()) if self.tree.selectedItems() else None

    def item_for(self, cid: int) -> QTreeWidgetItem | None:
        return next((it for it in self.tree._items if self._cid(it) == cid), None)

    # --- contenu -------------------------------------------------------------------------------
    def refresh(self) -> None:
        rows = self._repo.list()
        self._building = True
        self.tree.clear()
        self.tree._items = []
        for c in rows:
            it = self.tree._mk(self.tree, c.name, (SCOPE_COLLECTION, c.id), c.count, ICONS[c.kind], None)
            it.setData(0, ROLE_DIR, c.kind)
            kind = tr("projet") if c.kind == "project" else tr("collection")
            it.setToolTip(0, trn(c.count, "{name} ({kind}) : {n} motif", "{name} ({kind}) : {n} motifs",
                                 name=c.name, kind=kind))
        self._building = False
        self.tree.setFixedHeight(self.tree.content_height() if rows else 0)
        self.tree.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        if self._state.scope == SCOPE_COLLECTION and self._state.collection not in {c.id for c in rows}:
            self._state.set_collection(None)              # collection supprimée ailleurs
        self.sync()
        self.content_changed.emit()

    def sync(self) -> None:
        """Reflète la collection active sans rien déclencher (aucune ligne sélectionnée sinon)."""
        want = self._state.collection if self._state.scope == SCOPE_COLLECTION else None
        self._building = True
        self.tree.clearSelection()
        it = self.item_for(want) if want is not None else None
        if it is not None:
            self.tree.setCurrentItem(it)
        else:
            self.tree.setCurrentItem(None)
        self._building = False

    def content_height(self) -> int:
        m = self.layout().contentsMargins()
        inner = self.tree.height() if not self.tree.isHidden() else self.empty.sizeHint().height()
        return m.top() + m.bottom() + max(inner, ROW_HEIGHT if self.tree.isHidden() else 0)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, ROW_HEIGHT)

    def _chosen(self) -> None:
        if self._building:
            return
        sel = self.tree.selectedItems()
        if sel:
            self._state.set_collection(self._cid(sel[0]))

    # --- menus ---------------------------------------------------------------------------------
    def fill_menu(self, menu: QMenu, cid: int | None = None) -> None:
        menu.addAction(tr("Nouvelle collection…"), lambda: self.create_interactive("collection"))
        menu.addAction(tr("Nouveau projet…"), lambda: self.create_interactive("project"))
        menu.addSeparator()
        cid = cid if cid is not None else self.current_id()
        menu.addAction(tr("Renommer…"), lambda: self.rename_interactive(cid)).setEnabled(cid is not None)
        menu.addAction(tr("Supprimer…"), lambda: self.delete_interactive(cid)).setEnabled(cid is not None)

    def block_menu(self, menu: QMenu) -> None:
        """Entrées du menu « … » du bloc (agit sur la collection ouverte)."""
        self.fill_menu(menu)

    def _context_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        menu = QMenu(self.tree)
        self.fill_menu(menu, self._cid(it))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    # --- actions (dialogues via ui.dialogs) --------------------------------------------------------
    def create_interactive(self, kind: str = "collection") -> int | None:
        title = tr("Nouveau projet") if kind == "project" else tr("Nouvelle collection")
        name = dialogs.ask_text(self, title, tr("Nom :"))
        if name is None:
            return None
        try:
            cid = self._repo.create(name, kind).id
        except RepoError as exc:
            dialogs.notify(self, title, str(exc))
            return None
        self._state.notify_collections()
        return cid

    def rename_interactive(self, cid: int | None) -> bool:
        cur = next((c for c in self._repo.list() if c.id == cid), None)
        if cur is None:
            return False
        name = dialogs.ask_text(self, tr("Renommer"), tr("Nouveau nom :"), cur.name)
        if name is None or name.strip() == cur.name:
            return False
        try:
            self._repo.rename(cid, name)
        except RepoError as exc:
            dialogs.notify(self, tr("Renommer"), str(exc))
            return False
        self._state.notify_collections()
        self._state.collection_changed.emit()           # pastille de la barre de filtres : nouveau nom
        return True

    def delete_interactive(self, cid: int | None) -> bool:
        cur = next((c for c in self._repo.list() if c.id == cid), None)
        if cur is None:
            return False
        if not dialogs.confirm(self, tr("Supprimer"), tr("Supprimer « {name} » ?", name=cur.name),
                               tr("Seul le regroupement est supprimé : aucun motif ni fichier n'est touché."),
                               ok_text=tr("Supprimer")):
            return False
        self._repo.delete(cid)
        if self._state.scope == SCOPE_COLLECTION and self._state.collection == cid:
            self._state.set_collection(None)
        self._state.notify_collections()
        return True

    def add_motifs(self, cid: int, ids: list[int]) -> None:
        """Ajoute des motifs (dépôt de la grille) ; le message dit combien étaient déjà présents."""
        name = next((c.name for c in self._repo.list() if c.id == cid), "")
        n = self._repo.add(cid, ids)
        self._state.notify_collections()
        self.message.emit(trn(n, "{n} motif ajouté à « {name} »", "{n} motifs ajoutés à « {name} »", name=name) if n
                          else tr("Déjà dans « {name} »", name=name))
