"""Bloc « Recherches » : historique des recherches (push, enregistrement, suppression, clic)."""
from PySide6.QtCore import QPersistentModelIndex, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QToolButton

from ui.main_window import MainWindow
from ui.widgets.filter_bar import SEARCH_EXPLORE, SEARCH_LIBRARY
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
    assert fb.search_scope == SEARCH_EXPLORE and fb.texte.placeholderText() == "Explorer d'autres sites…"
    fb.texte.setText("lapin")
    assert w.state.texte == ""                            # le texte ne filtre plus la bibliothèque
    QTest.keyClick(fb.texte, Qt.Key.Key_Return)
    assert got == ["lapin"] and not w.search_history.has_external()       # plus d'enregistrement automatique
    w.explore.query = "lapin"
    w.explore_save_btn.setEnabled(True)
    w.explore_save_btn.click()                                           # seul le bouton « Sauvegarder » mémorise
    assert w.search_history.has_external() and ctx.settings.get(KEY)[0] == "lapin"
    fb.set_search_scope(SEARCH_LIBRARY)
    assert w.state.texte == "lapin" and fb.texte.placeholderText() == "Rechercher…"


def test_startup_always_collection_all_motifs(qtbot, ctx):
    ctx.settings.set("search_scope", "explore")           # ancien réglage mémorisé : ignoré
    w = make(qtbot, ctx)
    assert w.filter_bar.search_scope == SEARCH_LIBRARY and not w.state.explore and w.state.scope == "all"
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    assert ctx.settings.get("search_scope") == "explore"   # inchangé : la portée n'est plus écrite


def test_navigation_leaves_explore(qtbot, ctx):
    w = make(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    w.state.set_explore(True)
    w.state.set_scope("favorites")
    assert not w.state.explore and w.filter_bar.search_scope == SEARCH_LIBRARY


def _saved_external(w, q="lapin"):
    from core import explore_saved
    from tests.test_explore_view import RES
    w.search_history.record(q, external=True)
    explore_saved.save(q, [RES])
    return explore_saved


def test_cross_on_saved_search_deletes_everything(qtbot, ctx):
    w = make(qtbot, ctx)
    es = _saved_external(w)
    p = w.search_history
    it = p.tree.topLevelItem(0)
    it.setText(1, "×")
    p._clicked(it, 1)
    assert p.entries() == [] and ctx.settings.get(KEY_EXTERNAL) == [] and p.tree.topLevelItemCount() == 0
    assert es.load("lapin") is None and es.history() == []


def test_unbookmark_returns_to_history_keeping_cache(qtbot, ctx):
    w = make(qtbot, ctx)
    es = _saved_external(w)
    w.explore.query = "lapin"
    w._save_search()
    assert not w.search_history.has("lapin") and es.history() == ["lapin"] and es.load("lapin") is not None
    w.delete_search_and_cache("lapin")
    assert es.load("lapin") is None


# --- événements souris réels, fenêtre AVEC dossier source (sans dossier la page vide masquait le champ) ---------
def real_win(qtbot, ctx, corpus):
    from ui import anim
    ctx.folders.add(corpus)
    anim.set_enabled(False)
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    return w


def _click_at(view, pos):
    QTest.mouseMove(view, pos)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pos)


def test_real_click_on_cross_of_saved_search_deletes_it(qtbot, ctx, corpus):
    w = real_win(qtbot, ctx, corpus)
    es = _saved_external(w)
    p = w.search_history
    tree, chosen = p.tree, []
    p.chosen.connect(chosen.append)
    r = tree.visualRect(tree.indexFromItem(tree.topLevelItem(0), 0))
    _click_at(tree.viewport(), QPoint(tree.viewport().width() - 8, r.center().y()))     # × peint au bord droit
    assert chosen == [] and p.entries() == [] and ctx.settings.get(KEY_EXTERNAL) == []
    assert es.load("lapin") is None and es.history() == []


def test_real_click_on_label_still_relaunches(qtbot, ctx, corpus):
    w = real_win(qtbot, ctx, corpus)
    _saved_external(w)
    p, chosen = w.search_history, []
    p.chosen.connect(chosen.append)
    r = p.tree.visualRect(p.tree.indexFromItem(p.tree.topLevelItem(0), 0))
    _click_at(p.tree.viewport(), QPoint(15, r.center().y()))
    assert chosen == ["lapin"] and p.entries() == ["lapin"]


def test_right_tab_is_named_details(qtbot, ctx, corpus):
    w = real_win(qtbot, ctx, corpus)
    assert w.right.tabs[0].title == "Détails" and w.right.tabs[0].id == "properties"


def test_explorer_usable_without_source_folder(qtbot, ctx):
    from ui.main_window import PAGE_EMPTY
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    fb = w.filter_bar
    assert w.center.currentIndex() == PAGE_EMPTY
    assert fb.texte.isVisible() and fb.scope_btn.isVisible()          # de quoi passer en Explorer
    fb.set_search_scope(SEARCH_EXPLORE)
    assert w.center.currentIndex() != PAGE_EMPTY and fb.texte.isVisible()
    fb.set_search_scope(SEARCH_LIBRARY)
    assert w.center.currentIndex() == PAGE_EMPTY and fb.texte.isVisible()


def test_clear_cross_hidden_while_busy_and_spinner_18(qtbot, ctx, corpus):
    w = real_win(qtbot, ctx, corpus)
    fb = w.filter_bar
    fb.set_search_scope(SEARCH_EXPLORE)
    fb.texte.setText("lapin")
    assert fb._clear_act.isVisible()
    fb.set_explore_busy(True)
    assert not fb._clear_act.isVisible() and fb.explore_spin.iconSize().width() == 18
    fb.texte.setText("lapin2")
    assert not fb._clear_act.isVisible()
    fb.set_explore_busy(False)
    assert fb._clear_act.isVisible()


def _hist_win(qtbot, ctx, corpus, n=3):
    from core import explore_saved
    from tests.test_explore_view import RES
    for q in ("aa", "bb", "cc")[:n]:
        explore_saved.record(q, [RES, RES])
    w = real_win(qtbot, ctx, corpus)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    return w


def test_history_dropdown_real_events(qtbot, ctx, corpus):
    from core import explore_saved
    w = _hist_win(qtbot, ctx, corpus)
    fb = w.filter_bar
    QTest.mouseClick(fb.explore_hist_btn, Qt.MouseButton.LeftButton)
    m = w._history_menu
    assert m.isVisible() and list(m.rows) == ["cc", "bb", "aa"]
    t = fb.texte
    left = t.mapToGlobal(QPoint(t.textMargins().left(), t.height()))
    assert m.pos() == left and m.width() == t.width() - t.textMargins().left()      # collé sous le champ, sans écart
    pick = m.rows["bb"].findChildren(QToolButton)[0]
    assert pick.text() == "bb (2)" and pick.property("hot") is not True
    QTest.mouseMove(pick, pick.rect().center())
    assert m.rows["bb"].findChildren(QToolButton)[1].property("hot") is True          # survol : texte + ×, pas de fond
    x = m.rows["bb"].findChildren(QToolButton)[1]
    QTest.mouseClick(x, Qt.MouseButton.LeftButton)
    assert explore_saved.history() == ["cc", "aa"] and m.isVisible()
    QTest.mouseClick(m.findChildren(QPushButton)[0], Qt.MouseButton.LeftButton)
    assert explore_saved.history() == [] and not m.isVisible()


def test_history_pick_real_click_and_animated_roll(qtbot, ctx, corpus, monkeypatch):
    from ui import anim
    from core import explore
    monkeypatch.setattr(explore, "search", lambda q, **k: ([], [], []))
    w = _hist_win(qtbot, ctx, corpus, n=2)
    anim.set_enabled(True)
    try:
        QTest.mouseClick(w.filter_bar.explore_hist_btn, Qt.MouseButton.LeftButton)
        m = w._history_menu
        qtbot.waitUntil(lambda: m.height() == m._h and m.windowOpacity() == 1.0, timeout=2000)     # déroulé terminé
        pick = m.rows["bb"].findChildren(QToolButton)[0]
        QTest.mouseClick(pick, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(lambda: not m.isVisible(), timeout=2000)                                   # repli animé puis masquage
        assert w.filter_bar.texte.text() == "bb"
    finally:
        anim.set_enabled(False)


def test_bookmark_spacing_symmetric_with_second_separator(qtbot, ctx, corpus):
    """Filet | bookmark | filet : même écart des deux côtés, et le texte commence juste après le second filet."""
    w = real_win(qtbot, ctx, corpus)
    fb = w.filter_bar
    fb.set_search_scope(SEARCH_EXPLORE)
    fb.texte.setText("lapin")
    fb._place_chips()
    bm, s1, s2 = fb.explore_save_btn, fb.scope_sep, fb.bookmark_sep
    assert bm.isVisible() and s2.isVisible()
    left, right = bm.x() - s1.geometry().right(), s2.x() - bm.geometry().right()
    assert left == right
    fb.texte.setCursorPosition(0)
    text_x = fb.texte.cursorRect().center().x()
    assert 0 < text_x - s2.geometry().right() <= 8
    fb.set_search_scope(SEARCH_LIBRARY)
    fb._place_chips()
    assert not s2.isVisible()


def test_explore_title_row_controls_real_window(qtbot, ctx, corpus):
    w = real_win(qtbot, ctx, corpus)
    assert not hasattr(w.filter_bar, "price_box")
    seg, grp, fld = w.price_seg, w.explore_group_box, w.explore_fields_btn
    assert not any(c.isVisible() for c in (seg, grp, fld))                    # Collection : groupe masqué
    h0 = w.grid_head.height()
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    qtbot.waitUntil(lambda: seg.isVisible() and grp.isVisible() and fld.isVisible())
    title = w.head_title
    assert title.x() < seg.x() < grp.x() < fld.x() and seg.x() > title.geometry().right()
    head = w.grid_head
    assert head.height() == h0                                                 # hauteur d'en-tête stable
    assert head.width() - 24 - fld.mapTo(head, QPoint(fld.width(), 0)).x() <= 4       # bord droit sur la marge de l'en-tête
    assert grp.height() == fld.height()
    assert grp.width() == fld.width() == 34                                           # icône 16 + padding 16 + liseré 2 : ni chevron ni indicateur de menu
    assert abs(seg.mapTo(head, QPoint(0, seg.height() // 2)).y() - title.mapTo(head, QPoint(0, title.height() // 2)).y()) <= 2
    btn = w.price_btns["paid"]
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert w.explore.price_filter == "paid" and btn.isChecked()
    w.filter_bar.set_search_scope("library")
    qtbot.waitUntil(lambda: not seg.isVisible() and not grp.isVisible() and not fld.isVisible())
    for name, dark in (("light", False), ("dark", True)):
        w.theme.set_mode("nuit" if dark else "jour")
        w.filter_bar.set_search_scope(SEARCH_EXPLORE)
        qtbot.wait(100)
        w.grid_head.grab().save(f"/tmp/explore_head_{name}.png")


def test_cross_always_visible_keeps_row_hover_and_turns_red(qtbot, ctx, corpus):
    w = real_win(qtbot, ctx, corpus)
    _saved_external(w)
    tree = w.search_history.tree
    vp = tree.viewport()
    r = tree.visualRect(tree.indexFromItem(tree.topLevelItem(0), 0))
    QTest.mouseMove(vp, QPoint(15, r.center().y()))
    assert tree._hover is not None and not tree._on_x
    row_hover = QPersistentModelIndex(tree._hover)
    QTest.mouseMove(vp, QPoint(vp.width() - 8, r.center().y()))       # sur la croix
    assert tree._hover == row_hover and tree._on_x                      # la ligne reste survolée
    QTest.mouseMove(vp, QPoint(15, r.center().y()))
    assert not tree._on_x
