"""Bloc « Recherches » : historique des recherches (push, enregistrement, suppression, clic)."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ui.main_window import MainWindow
from ui.widgets.filter_bar import KEY_SCOPE, SEARCH_EXPLORE, SEARCH_LIBRARY
from ui.widgets.search_history import KEY, KEY_EXTERNAL, push


def test_push_dedup_limit():
    h = push(["b", "Rose"], "rose")
    assert h == ["rose", "b"]
    assert push([], "  ") == []
    assert len(push([str(i) for i in range(20)], "new")) == 20 and push(["a"] * 3, "new", 2) == ["new", "a"]


def make(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def test_enter_records_and_click_fills(qtbot, ctx):
    w = make(qtbot, ctx)
    w.filter_bar.texte.setText("rose")
    QTest.keyClick(w.filter_bar.texte, Qt.Key.Key_Return)
    assert ctx.settings.get(KEY) == ["rose"]
    assert w.search_history.tree.topLevelItemCount() == 1
    w.filter_bar.texte.clear()
    w.search_history._clicked(w.search_history.tree.topLevelItem(0), 0)
    assert w.filter_bar.texte.text() == "rose"


def test_idle_records_once_and_short_ignored(qtbot, ctx):
    w = make(qtbot, ctx)
    w.filter_bar.texte.setText("a")
    w.filter_bar._idle.timeout.emit()
    assert ctx.settings.get(KEY, []) == []
    w.filter_bar.texte.setText("fleur")
    qtbot.waitUntil(lambda: ctx.settings.get(KEY) == ["fleur"], timeout=4000)


def test_spools_context_not_recorded(qtbot, ctx):
    w = make(qtbot, ctx)
    w.filter_bar.set_context("spools")
    w.filter_bar.texte.setText("rouge")
    w.filter_bar._record_search()
    assert ctx.settings.get(KEY, []) == []


def test_delete_via_cross(qtbot, ctx):
    w = make(qtbot, ctx)
    p = w.search_history
    for t in ("un", "deux"):
        p.record(t)
    assert p.entries() == ["deux", "un"]
    it = p.tree.topLevelItem(0)
    it.setText(1, "×")                      # ligne survolée
    p._clicked(it, 1)
    assert p.entries() == ["un"] and w.filter_bar.texte.text() == ""
    assert not p.empty.isVisibleTo(p)
    p.remove("un")
    assert p.empty.isVisibleTo(p)


def test_block_hidden_until_external_search(qtbot, ctx):
    w = make(qtbot, ctx)
    sec = w.left_panel.sections["searches"]
    assert sec.isHidden()
    w.search_history.record("rose")                       # recherche de bibliothèque : le bloc reste caché
    assert sec.isHidden()
    w.search_history.record("lapin", external=True)
    assert not sec.isHidden() and w.search_history.has_external()
    w.search_history.remove("lapin")
    assert sec.isHidden()


def test_block_shown_at_start_when_history_has_external(qtbot, ctx):
    ctx.settings.set(KEY, ["lapin"])
    ctx.settings.set(KEY_EXTERNAL, ["lapin"])
    assert not make(qtbot, ctx).left_panel.sections["searches"].isHidden()


def test_scope_menu_setting_placeholder_and_enter(qtbot, ctx):
    w = make(qtbot, ctx)
    fb, got = w.filter_bar, []
    w.explore.run = got.append                            # pas de réseau
    assert fb.search_scope == SEARCH_LIBRARY and fb.texte.placeholderText() == "Rechercher…"
    fb.set_search_scope(SEARCH_EXPLORE)
    assert ctx.settings.get(KEY_SCOPE) == SEARCH_EXPLORE and fb.texte.placeholderText() == "Explorer d'autres sites…"
    fb.texte.setText("lapin")
    assert w.state.texte == ""                            # le texte ne filtre plus la bibliothèque
    QTest.keyClick(fb.texte, Qt.Key.Key_Return)
    assert got == ["lapin"] and w.search_history.has_external() and ctx.settings.get(KEY) == ["lapin"]
    fb.set_search_scope(SEARCH_LIBRARY)
    assert w.state.texte == "lapin" and fb.texte.placeholderText() == "Rechercher…"


def test_scope_restored_from_settings(qtbot, ctx):
    ctx.settings.set(KEY_SCOPE, SEARCH_EXPLORE)
    assert make(qtbot, ctx).filter_bar.search_scope == SEARCH_EXPLORE


def test_navigation_leaves_explore(qtbot, ctx):
    w = make(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    w.state.set_explore(True)
    w.state.set_scope("favorites")
    assert not w.state.explore and w.filter_bar.search_scope == SEARCH_LIBRARY
