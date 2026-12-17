"""Bloc « Collections » du panneau gauche : collections et projets (regroupements nommés de motifs).

Clic = affiche la collection dans la grille (navigation exclusive : `state.set_collection`). Menu « … » du bloc et
clic droit : nouvelle collection / nouveau projet, renommer, supprimer (les motifs ne sont jamais supprimés).
Glisser des motifs de la grille sur une ligne les y ajoute. Se rafraîchit sur `state.collections_changed`."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QLabel, QLineEdit, QMenu, QToolButton, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from core.i18n import tr, trn
from core.repos import CollectionRepo
from core.repositories import RepoError
from core.textutil import fold_text
from ui import anim, dialogs, style
from ui.widgets.sidebar import HEAD_BTN
from ui.state import SCOPE_COLLECTION, CatalogueState
from ui.theme import icons
from ui.widgets import motif_drag
from ui.widgets.folders_tree import ROLE_DIR, ROLE_SCOPE, ROW_HEIGHT, _Tree

ICONS = {"collection": "library", "project": "pin"}


LINK_CREATE = "create"


def empty_text() -> str:
    """Phrase en texte riche : seul « créer » est un lien (souligné, couleur Link de la palette = accent)."""
    return tr("Aucune collection pour l'instant, {create}\u00a0?", create=f'<a href="{LINK_CREATE}">{tr("créer")}</a>')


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
        self.set_drop_hover(it)
        e.acceptProposedAction()

    def dragLeaveEvent(self, e) -> None:
        self.set_drop_hover(None)
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        self.set_drop_hover(None)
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
        self.empty.setTextFormat(Qt.TextFormat.RichText)
        self.empty.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                           | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.empty.setProperty("role", "secondary")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(8, 4, 8, 4)
        style.name(self.empty, tr("Aucune collection"))
        # boutons d'en-tête (placés par la fenêtre dans l'en-tête du bloc) et champ de filtre
        self.search_btn = self._btn("search", tr("Rechercher dans les collections"), tr("Rechercher dans les collections"))
        self.search_btn.setCheckable(True)
        self.add_btn = self._btn("plus", tr("Nouvelle collection…"), tr("Nouvelle collection"))
        self.edit_btn = self._btn("edit", tr("Renommer la collection"), tr("Renommer la collection"))
        self.edit_btn.setEnabled(False)
        self._search_open = False
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Filtrer les collections…"))
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)                          # Échap : efface et referme
        style.name(self.search, tr("Filtrer les collections"), tr("Filtre la liste des collections"))
        for b in self.search.findChildren(QToolButton):              # bouton « effacer » interne du champ
            style.name(b, tr("Effacer le filtre des collections"))
        self.search_row = QWidget()
        sl = QVBoxLayout(self.search_row)
        sl.setContentsMargins(0, 2, 0, 4)
        sl.addWidget(self.search)
        self.search_row.setVisible(False)
        self._search_collapser = anim.Collapser(self.search_row)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(0)
        lay.addWidget(self.search_row)
        lay.addWidget(self.tree)
        lay.addWidget(self.empty)
        self.tree.itemSelectionChanged.connect(self._chosen)
        self.tree.itemSelectionChanged.connect(self._sync_edit)
        self.search_btn.toggled.connect(self.set_search_open)
        self.add_btn.clicked.connect(lambda: self.create_interactive("collection"))
        self.empty.linkActivated.connect(lambda _h: self.create_interactive("collection"))   # même action que « + »
        self.edit_btn.clicked.connect(lambda: self.rename_interactive(self.current_id()))
        self.search.textChanged.connect(lambda _t: self._apply_search())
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

    @staticmethod
    def _btn(icon: str, tip: str, name: str) -> QToolButton:
        b = QToolButton()
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setProperty("iconname", icon)
        b.setIconSize(QSize(14, 14))
        b.setFixedSize(HEAD_BTN, HEAD_BTN)
        style.name(b, name)
        return b

    def set_tokens(self, t) -> None:
        self.tree.set_tokens(t)
        for b in (self.search_btn, self.add_btn, self.edit_btn):
            b.setIcon(icons.icon(b.property("iconname"), t, 14))
        self.refresh()

    def _sync_edit(self) -> None:
        cur = self.tree.currentItem()                # une collection masquée par le filtre ne se renomme pas
        self.edit_btn.setEnabled(self.current_id() is not None and cur is not None and not cur.isHidden())

    # --- recherche (loupe de l'en-tête) ----------------------------------------------------------
    @property
    def search_open(self) -> bool:
        return self._search_open

    def set_search_open(self, on: bool) -> None:
        """Affiche/masque le champ de filtre ; ouvrir donne le focus, fermer efface le filtre."""
        on = bool(on)
        if self.search_btn.isChecked() != on:
            self.search_btn.blockSignals(True)
            self.search_btn.setChecked(on)
            self.search_btn.blockSignals(False)
        if on == self._search_open:
            return
        self._search_open = on
        if not on:
            self.search.clear()
            if self.search.hasFocus():
                self.tree.setFocus()
        self._search_collapser.set_open(on)
        if on:
            anim.fade_in(self.search)
            self.search.setFocus()
        self._fit()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.search and ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
            self.set_search_open(False)
            return True
        return super().eventFilter(obj, ev)

    def _apply_search(self) -> None:
        q = fold_text(self.search.text().strip())
        for it in self.tree._items:
            it.setHidden(bool(q) and q not in fold_text(it.text(0)))
        self._fit()

    def _fit(self) -> None:
        """Hauteur de l'arbre = lignes visibles ; la liste vide (ou filtrée à rien) laisse la place au texte d'état."""
        n = self.tree.topLevelItemCount()
        shown = any(not it.isHidden() for it in self.tree._items)
        self.tree.setFixedHeight(self.tree.content_height())
        self.tree.setVisible(shown)
        self.empty.setText(empty_text() if n == 0 else tr("Aucune collection ne correspond."))
        self.empty.setVisible(not shown)
        self._sync_edit()
        self.content_changed.emit()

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
        self._apply_search()
        if self._state.scope == SCOPE_COLLECTION and self._state.collection not in {c.id for c in rows}:
            self._state.set_collection(None)              # collection supprimée ailleurs
        self.sync()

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
        e = self.empty                                  # phrase repliée sur 2 lignes si le panneau est étroit
        inner = self.tree.height() if not self.tree.isHidden() else (
            e.heightForWidth(e.width()) if e.width() > 0 else e.sizeHint().height())
        h = m.top() + m.bottom() + max(inner, ROW_HEIGHT if self.tree.isHidden() else 0)
        return h + (self.search_row.sizeHint().height() if self._search_open else 0)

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
