"""Navigation exclusive collection / « motifs comme X » dans l'état, panneau Collections, sous-menu d'ajout."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu

from core.repos import CollectionRepo
from tests.helpers_send import make_pattern
from tests.test_embroidery import add_pattern
from ui import catalogue_actions, dialogs
from ui.state import (SCOPE_ALL, SCOPE_COLLECTION, SCOPE_FAVORITES, SCOPE_SIMILAR, TAG_ALL, TAG_NONE, CatalogueState)
from ui.widgets.collections_panel import CollectionsPanel


@pytest.fixture
def env(qtbot, ctx, tmp_path):
    ids = []
    for i in range(4):
        f = tmp_path / "s" / f"m{i}.exp"
        make_pattern(f, seed=i + 1)
        ids.append(add_pattern(ctx.db, f, title=f"Motif {i}"))
    state = CatalogueState(ctx, debounce_ms=0)
    return ctx, state, ids


def _load(qtbot, state):
    state.reload()
    qtbot.waitUntil(lambda: not state.query_pending, timeout=5000)


def test_collection_is_exclusive(env):
    ctx, state, ids = env
    col = CollectionRepo(ctx.db).create("Noël")
    seen = []
    state.collection_changed.connect(lambda: seen.append(1))
    state.set_tag_filter(TAG_NONE)
    state.set_collection(col.id)
    assert (state.scope, state.collection, state.tag_filter) == (SCOPE_COLLECTION, col.id, TAG_ALL)
    assert state.build_filtres().collection_id == col.id and seen
    state.set_tag_filter(TAG_NONE)                                  # un tag remplace la collection
    assert state.scope == SCOPE_ALL and state.collection is None and state.build_filtres().collection_id is None
    state.set_collection(col.id)
    state.set_scope(SCOPE_FAVORITES)
    assert state.collection is None and state.scope == SCOPE_FAVORITES
    state.set_collection(col.id)
    state.set_collection(None)
    assert state.scope == SCOPE_ALL and state.collection is None


def test_similar_exclusive_and_ordered(qtbot, env):
    ctx, state, ids = env
    a, b, c, d = ids
    state.set_similar(a, [c, b, d], "Motif 0")
    assert state.scope == SCOPE_SIMILAR and state.build_filtres().only_ids == (c, b, d)
    got = []
    state.reset.connect(lambda res: got.append([m.id for m in res.motifs]))
    _load(qtbot, state)
    assert got[-1] == [c, b, d]                                      # ordre de similarité, pas alphabétique
    col = CollectionRepo(ctx.db).create("X")
    state.set_collection(col.id)                                     # remplace « comme X »
    assert state.similar_to is None and state.similar_ids == () and state.build_filtres().only_ids == ()
    state.set_similar(a, [b], "Motif 0")
    state.clear_similar()
    assert state.scope == SCOPE_ALL and state.similar_to is None
    state.set_similar(a, [], "Vide")                                 # aucun résultat : grille vide, pas tout le catalogue
    _load(qtbot, state)
    assert state.total == 0


def test_panel_create_filter_rename_delete(qtbot, env, monkeypatch):
    ctx, state, ids = env
    panel = CollectionsPanel(ctx, state)
    qtbot.addWidget(panel)
    panel.show()
    assert panel.empty.isVisible() and not panel.tree.isVisible()
    assert panel.empty.text() == 'Aucune collection pour l\'instant, <a href="create">créer</a>\u00a0?'
    assert panel.empty.textFormat() == Qt.TextFormat.RichText                # seul « créer » est un lien
    answers = iter(["Cadeaux", "Nappe", "cadeaux"])
    monkeypatch.setattr(dialogs, "ask_text", lambda *a, **k: next(answers))
    notes = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: notes.append(a))
    cid = panel.create_interactive("collection")
    pid = panel.create_interactive("project")
    assert panel.create_interactive("collection") is None and notes          # doublon refusé
    assert not panel.empty.isVisible() and panel.tree.topLevelItemCount() == 2
    CollectionRepo(ctx.db).add(cid, ids[:2])
    panel.refresh()
    it = panel.item_for(cid)
    assert it.text(1) == "2" and panel.item_for(pid).text(1) == "0"
    panel.tree.setCurrentItem(it)                                          # clic : filtre la grille
    assert state.scope == SCOPE_COLLECTION and state.collection == cid
    _load(qtbot, state)
    assert state.total == 2
    state.set_scope(SCOPE_ALL)                                             # navigation ailleurs : ligne désélectionnée
    assert not panel.tree.selectedItems()
    monkeypatch.setattr(dialogs, "ask_text", lambda *a, **k: "Fêtes")
    assert panel.rename_interactive(cid) and panel.item_for(cid).text(0) == "Fêtes"
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    assert not panel.delete_interactive(cid)
    state.set_collection(cid)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert panel.delete_interactive(cid)
    assert state.scope == SCOPE_ALL and panel.item_for(cid) is None
    assert CollectionRepo(ctx.db).list()[0].name == "Nappe"
    from core.repos import MotifRepo
    assert MotifRepo(ctx.db).count() == 4                                  # aucun motif supprimé


def test_panel_drop_adds_motifs(qtbot, env):
    ctx, state, ids = env
    col = CollectionRepo(ctx.db).create("Dépôt")
    panel = CollectionsPanel(ctx, state)
    qtbot.addWidget(panel)
    msgs = []
    panel.message.connect(msgs.append)
    panel.add_motifs(col.id, ids[:3])
    assert panel.item_for(col.id).text(1) == "3" and "3 motifs ajoutés" in msgs[-1]
    panel.add_motifs(col.id, ids[:3])
    assert msgs[-1].startswith("Déjà")


def test_add_menu_and_remove(qtbot, env, monkeypatch):
    ctx, state, ids = env
    repo = CollectionRepo(ctx.db)
    a, p = repo.create("R&B"), repo.create("Plan", "project")
    menu = QMenu()
    qtbot.addWidget(menu)
    sub = catalogue_actions.collections_menu(menu, ctx, state, ids[:2])
    texts = [x.text() for x in sub.actions() if x.text()]
    assert texts == ["Plan (projet)", "R&&B", "Nouvelle collection…"]
    assert not [x for x in menu.actions() if x.text().startswith("Retirer")]
    sub.actions()[0].trigger()                                             # « Plan » (tri alphabétique) : ajout
    assert [c.count for c in repo.list() if c.name == "Plan"] == [2]
    monkeypatch.setattr(dialogs, "ask_text", lambda *a, **k: "Neuve")
    sub.actions()[-1].trigger()
    assert [c.count for c in repo.list() if c.name == "Neuve"] == [2]
    state.set_collection(p.id)
    menu2 = QMenu()
    qtbot.addWidget(menu2)
    catalogue_actions.collections_menu(menu2, ctx, state, ids[:1])
    rem = [x for x in menu2.actions() if x.text().startswith("Retirer")]
    assert rem[0].text() == "Retirer de « Plan »"
    rem[0].trigger()
    assert [c.count for c in repo.list() if c.name == "Plan"] == [1]
    assert not catalogue_actions.collections_menu(QMenu(), ctx, state, []).isEnabled()


def test_panel_search_filters_and_guards_rename(qtbot, env):
    ctx, state, _ids = env
    repo = CollectionRepo(ctx.db)
    noel, ete = repo.create("Noël"), repo.create("Été")
    panel = CollectionsPanel(ctx, state)
    qtbot.addWidget(panel)
    state.set_collection(noel.id)
    assert panel.edit_btn.isEnabled()
    panel.search_btn.click()
    assert panel.search_open
    panel.search.setText("ete")                                     # sans accents ni casse
    assert panel.item_for(noel.id).isHidden() and not panel.item_for(ete.id).isHidden()
    assert not panel.edit_btn.isEnabled()                           # la collection active est masquée
    panel.search.setText("zzz")
    assert panel.tree.isHidden() and not panel.empty.isHidden()
    assert panel.empty.text() == "Aucune collection ne correspond."
    assert "<a " not in panel.empty.text()                           # le lien n'apparaît que sans aucune collection
    panel.set_search_open(False)                                    # fermer efface le filtre
    assert not panel.item_for(noel.id).isHidden() and panel.edit_btn.isEnabled()


def test_empty_link_creates_a_collection(qtbot, env, monkeypatch):
    ctx, state, ids = env
    panel = CollectionsPanel(ctx, state)
    qtbot.addWidget(panel)
    panel.show()
    monkeypatch.setattr(dialogs, "ask_text", lambda *a, **k: "Cadeaux")
    panel.empty.linkActivated.emit("create")                        # même action que le bouton « + »
    assert panel.tree.topLevelItemCount() == 1 and panel.empty.isHidden()
