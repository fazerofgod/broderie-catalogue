"""« Motifs comme X » : calcul en arrière-plan, pastille de la barre de filtres, ✕ pour revenir."""
import pytest
from PySide6.QtCore import Qt

from core import similar
from core.repos import CollectionRepo
from tests.helpers_send import make_pattern
from tests.test_embroidery import add_pattern
from ui import catalogue_actions
from ui.state import SCOPE_ALL, SCOPE_COLLECTION, SCOPE_SIMILAR, CatalogueState
from ui.widgets.filter_bar import FilterBar


@pytest.fixture
def env(qtbot, ctx, tmp_path):
    ids = []
    for i in range(3):
        f = tmp_path / "s" / f"r{i}.exp"
        make_pattern(f, seed=i + 1)
        ids.append(add_pattern(ctx.db, f, title=f"Rose {i}"))
    state = CatalogueState(ctx, debounce_ms=0)
    bar = FilterBar(state)
    qtbot.addWidget(bar)
    bar.resize(900, 40)
    bar.show()
    return ctx, state, bar, ids


def test_show_similar_pill_and_clear(qtbot, env, monkeypatch):
    ctx, state, bar, ids = env
    monkeypatch.setattr(similar, "similar_in_library", lambda db, pid, limit=60: [ids[2], ids[1]])
    assert not bar.nav_pill.isVisible()
    catalogue_actions.show_similar(ctx, state, ids[0], "Rose")
    qtbot.waitUntil(lambda: state.scope == SCOPE_SIMILAR, timeout=5000)
    assert state.similar_ids == (ids[2], ids[1]) and state.similar_to == ids[0]
    assert bar.nav_pill.isVisible() and bar.nav_pill.text() == "Motifs comme « Rose » (2) ✕"
    qtbot.mouseClick(bar.nav_pill, Qt.MouseButton.LeftButton)
    assert state.scope == SCOPE_ALL and not bar.nav_pill.isVisible()


def test_nothing_found_says_so(qtbot, env, monkeypatch):
    ctx, state, bar, ids = env
    monkeypatch.setattr(similar, "similar_in_library", lambda db, pid, limit=60: [])
    said = []
    catalogue_actions.show_similar(ctx, state, ids[0], "Rose", say=said.append)
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    assert said == ["Aucun motif ne ressemble à « Rose »"] and state.scope == SCOPE_ALL


def test_pill_for_collection(qtbot, env):
    ctx, state, bar, ids = env
    col = CollectionRepo(ctx.db).create("Cadeaux")
    state.set_collection(col.id)
    assert bar.nav_pill.isVisible() and bar.nav_pill.text() == "Collection « Cadeaux » ✕"
    bar.nav_pill.click()
    assert state.scope == SCOPE_ALL and not bar.nav_pill.isVisible()
    state.set_collection(col.id)
    CollectionRepo(ctx.db).rename(col.id, "Fêtes")
    state.collection_changed.emit()
    assert bar.nav_pill.text() == "Collection « Fêtes » ✕" and state.scope == SCOPE_COLLECTION
