"""Actions de catalogue sur collections, motifs similaires et doublons, à brancher depuis la fenêtre principale
(menus, clic droit de la grille, barre de menus). Aucune ne dépend de MainWindow : on lui passe ctx et l'état."""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QApplication, QMenu

from core import similar
from core.repos import CollectionRepo
from core.repositories import RepoError
from ui import dialogs
from ui.state import SCOPE_COLLECTION, CatalogueState
from ui.widgets.duplicates_dialog import DuplicatesDialog
from core.i18n import tr, trn


def _label(name: str) -> str:
    return name.replace("&", "&&")                    # « & » : pas d'accélérateur dans un menu


def _parent(menu: QMenu):
    return menu.parentWidget() or QApplication.activeWindow()


def add_to_collection(ctx, state: CatalogueState, cid: int, ids: list[int], say: Callable[[str], None] | None = None) -> int:
    repo = CollectionRepo(ctx.db)
    n = repo.add(cid, ids)
    state.notify_collections()
    if say:
        name = next((c.name for c in repo.list() if c.id == cid), "")
        say(trn(n, "{n} motif ajouté à « {name} »", "{n} motifs ajoutés à « {name} »", name=name) if n
            else tr("Déjà dans « {name} »", name=name))
    return n


def new_collection_with(parent, ctx, state: CatalogueState, ids: list[int], say=None) -> int | None:
    name = dialogs.ask_text(parent, tr("Nouvelle collection"), tr("Nom :"))
    if name is None:
        return None
    try:
        cid = CollectionRepo(ctx.db).create(name).id
    except RepoError as exc:
        dialogs.notify(parent, tr("Nouvelle collection"), str(exc))
        return None
    add_to_collection(ctx, state, cid, ids, say)
    return cid


def collections_menu(parent_menu: QMenu, ctx, state: CatalogueState, ids: list[int], say=None) -> QMenu:
    """Ajoute à `parent_menu` le sous-menu « Ajouter à une collection » (liste + « Nouvelle collection… ») et, si une
    collection est ouverte, « Retirer de « X » ». Désactivé sans motif."""
    ids = list(ids)
    repo = CollectionRepo(ctx.db)
    sub = parent_menu.addMenu(tr("Ajouter à une collection"))
    sub.setEnabled(bool(ids))
    cols = repo.list()
    for c in cols:
        sub.addAction(_label(c.name) + (tr(" (projet)") if c.kind == "project" else ""),
                      lambda cid=c.id: add_to_collection(ctx, state, cid, ids, say))
    if cols:
        sub.addSeparator()
    sub.addAction(tr("Nouvelle collection…"), lambda: new_collection_with(_parent(parent_menu), ctx, state, ids, say))
    if state.scope == SCOPE_COLLECTION and state.collection is not None:
        cid = state.collection
        cur = next((c for c in cols if c.id == cid), None)
        if cur is not None:
            parent_menu.addAction(tr("Retirer de « {name} »", name=_label(cur.name)), lambda: _remove(ctx, state, cid, ids)).setEnabled(bool(ids))
    return sub


def _remove(ctx, state: CatalogueState, cid: int, ids: list[int]) -> None:
    CollectionRepo(ctx.db).remove(cid, ids)
    state.notify_collections()


def show_similar(ctx, state: CatalogueState, pattern_id: int, title: str, say: Callable[[str], None] | None = None) -> None:
    """« Motifs comme X » : classement calculé en arrière-plan puis affiché (state.set_similar) ; sinon un message."""
    db = ctx.db

    def done(ids: list[int]) -> None:
        if ids:
            state.set_similar(pattern_id, ids, title)
        elif say:
            say(tr("Aucun motif ne ressemble à « {title} »", title=title))
        else:
            dialogs.notify(None, tr("Motifs similaires"), tr("Aucun motif ne ressemble à « {title} ».", title=title))

    ctx.runner.submit(lambda _c: similar.similar_in_library(db, pattern_id), key="similar", on_result=done,
                      on_error=lambda m: dialogs.notify(None, tr("Motifs similaires"), m))


def open_duplicates(parent, ctx, state: CatalogueState | None = None) -> DuplicatesDialog:
    """Ouvre « Doublons » (fenêtre modale sans blocage). Avec `state`, le catalogue est rechargé après chaque fusion ;
    les vignettes viennent de `parent.loader` s'il existe."""
    dlg = DuplicatesDialog(ctx, parent, loader=getattr(parent, "loader", None))
    if state is not None:
        dlg.changed.connect(lambda: (state.reload(keep=True), state.notify_collections()))
    dlg.open()
    return dlg
