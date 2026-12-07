"""« Réorganiser… » (blocs et lignes de la bibliothèque) et en-tête contextuel de la barre de filtres."""
from ui.main_window import PAGE_FOLDERS, PAGE_LIST, PAGE_SPOOLS, MainWindow

import pytest

DEFAULT_BLOCKS = ["library", "folders", "tags", "collections"]
DEFAULT_ROWS = ["all", "spools", "favorites", "recent", "alerts", "to_convert", "fix"]


@pytest.fixture
def win(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def flow_order(sb):
    return [sb._lay.itemAt(i).widget().sid for i in range(sb._lay.count())
            if getattr(sb._lay.itemAt(i).widget(), "sid", None)]


def row_scopes(win):
    return win.library.row_order()


def test_every_block_menu_has_reorder(win):
    for sec in win.left_panel.sections.values():
        assert "Réorganiser…" in [a.text() for a in sec.build_menu().actions()]


def test_reorder_blocks_and_rows_persist_and_restore(qtbot, ctx, win):
    dlg = win.reorganize()
    qtbot.addWidget(dlg)
    assert dlg.block_ids() == DEFAULT_BLOCKS and dlg.row_ids() == DEFAULT_ROWS
    dlg.blocks.list.setCurrentRow(2)
    dlg.blocks.move(-1)
    dlg.blocks.move(-1)                       # étiquettes en tête
    dlg.rows.list.setCurrentRow(1)
    dlg.rows.move(-1)                         # bobines en tête
    win.library.setCurrentItem(win.library.fav_item)
    dlg.accept()
    assert flow_order(win.left_panel) == ["tags", "library", "folders", "collections", "machine"]
    assert row_scopes(win) == ["spools", "all", "favorites", "recent", "alerts", "to_convert", "fix"]
    assert win.library.currentItem() is win.library.fav_item
    assert ctx.settings.get("sidebar_order") == ["tags", "library", "folders", "collections"]
    assert ctx.settings.get("library_rows")[0] == "spools"
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    assert flow_order(w2.left_panel) == ["tags", "library", "folders", "collections", "machine"]
    assert row_scopes(w2) == ["spools", "all", "favorites", "recent", "alerts", "to_convert", "fix"]
    assert w2.library.spools_item is w2.library.topLevelItem(0)


def test_reset_restores_default(qtbot, ctx, win):
    ctx.settings.set("sidebar_order", ["tags", "bogus"])
    win.left_panel.apply_order(win.left_panel.order())
    assert flow_order(win.left_panel) == ["tags", "library", "folders", "collections", "machine"]
    dlg = win.reorganize()
    qtbot.addWidget(dlg)
    dlg.reset()
    dlg.accept()
    assert flow_order(win.left_panel) == DEFAULT_BLOCKS + ["machine"]
    assert row_scopes(win) == DEFAULT_ROWS


def test_cancel_changes_nothing(qtbot, ctx, win):
    dlg = win.reorganize()
    qtbot.addWidget(dlg)
    dlg.blocks.move(1)
    dlg.reject()
    assert ctx.settings.get("sidebar_order") is None
    assert flow_order(win.left_panel) == DEFAULT_BLOCKS + ["machine"]


# --- en-tête contextuel ----------------------------------------------------------------------------------------
def test_header_context(qtbot, dwin):
    fb, sm = dwin.filter_bar, dwin.spool_manager
    dwin.center.setCurrentIndex(PAGE_LIST)
    assert all(w.isVisibleTo(fb) for w in (fb.type_box, fb.texte, fb.zoom, fb.refresh_btn))
    fb.texte.setText("poire")
    assert dwin.state.texte == "poire"
    dwin.center.setCurrentIndex(PAGE_SPOOLS)
    assert not any(w.isVisibleTo(fb) for w in (fb.type_box, fb.zoom, fb.refresh_btn))
    assert fb.texte.isVisibleTo(fb) and fb.texte.placeholderText() == "Rechercher une bobine…"
    assert fb.texte.text() == "" and not sm.search.isVisibleTo(sm)
    fb.texte.setText("zzzz")
    assert sm.search.text() == "zzzz" and dwin.state.texte == "poire"
    dwin.center.setCurrentIndex(PAGE_LIST)
    assert fb.texte.text() == "poire" and fb.texte.placeholderText() == "Rechercher…"
    assert dwin.state.texte == "poire" and fb.type_box.isVisibleTo(fb)


def test_header_context_folders_hides_search(dwin):
    fb = dwin.filter_bar
    dwin.center.setCurrentIndex(PAGE_FOLDERS)
    assert not any(w.isVisibleTo(fb) for w in (fb.type_box, fb.texte, fb.zoom))
    assert fb.refresh_btn.isVisibleTo(fb) and fb.left_btn.isVisibleTo(fb) and fb.right_btn.isVisibleTo(fb)
