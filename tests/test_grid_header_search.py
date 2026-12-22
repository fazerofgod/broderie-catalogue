"""En-tête de grille docké, tri icône seule + inversion, champ de recherche aligné à gauche avec filet."""
from PySide6.QtCore import Qt

from ui import state as st
from ui.widgets.filter_bar import SEARCH_EXPLORE, SEARCH_LIBRARY
from tests.test_ui_catalogue import refilter


def _scroll_down(w):
    sb = w.grid.verticalScrollBar()
    sb.setValue(sb.maximum())


def test_grid_head_stays_docked_in_every_context(qtbot, dwin):
    dwin.resize(900, 500)
    dwin.show()
    h = dwin.grid_head.height()
    assert h > 0
    for prep in (lambda: dwin.state.set_scope(st.SCOPE_ALL),
                 lambda: dwin.state.set_texte("a"),
                 lambda: dwin.state.set_explore(True)):
        prep()
        refilter(qtbot, dwin)
        _scroll_down(dwin)
        assert dwin.grid_head.isVisibleTo(dwin) and dwin.grid_head.height() == h
        assert dwin.grid_head.geometry().bottom() <= dwin.grid_stack.geometry().top() + 1
    dwin.state.set_explore(False)


def view_acts(win) -> list:
    m = win.view_btn.view_menu
    m.aboutToShow.emit()
    return m.actions()


def act(win, text):
    return next(a for a in view_acts(win) if a.text() == text)


def test_view_button_shows_direction_and_active_sort(qtbot, dwin):
    btn = dwin.view_btn
    assert btn.accessibleName() == "Trier et afficher" and btn.text() == "Nom" and not btn.icon().isNull()
    assert "a → z" in btn.toolTip().lower()
    act(dwin, "Date d'ajout").trigger()                                    # date : du plus récent par défaut
    refilter(qtbot, dwin)
    assert dwin.state.sort == ("ajout", True) and btn.text() == "Date d'ajout" and "plus récents" in btn.toolTip().lower()


def test_view_menu_three_sections_one_line_per_criterion(qtbot, dwin):
    names = [a.text() for a in view_acts(dwin)]
    assert names[0] == "Trier par" and names.index("Ordre") == 11 and names.index("Afficher sur les cartes") == 14
    assert names[1:11] == ["Date d'ajout", "Nom", "Genre (tags)", "Format", "Nombre de points", "Largeur", "Hauteur",
                           "Surface", "Nombre de couleurs", "Durée"]                     # plus de doublons asc / desc
    crit = [a for a in view_acts(dwin)[1:11]]
    assert [a.text() for a in crit if a.isChecked()] == ["Nom"]
    m = dwin.view_btn.view_menu
    assert m.sizeHint().width() >= 240 and m.sizeHint().height() < 700                    # ni troncature ni défilement
    fm = m.fontMetrics()
    assert all(fm.horizontalAdvance(a.text()) + 48 <= m.sizeHint().width() for a in view_acts(dwin))


def test_order_labels_follow_criterion_and_persist(qtbot, dwin):
    order = lambda: [a.text() for a in view_acts(dwin)[12:14]]           # noqa: E731
    assert order() == ["↑  A → Z", "↓  Z → A"]
    act(dwin, "↓  Z → A").trigger()
    refilter(qtbot, dwin)
    assert dwin.state.sort == ("titre", True) and dwin.state._ctx.settings.get(st.KEY_SORT) == "titre:desc"
    act(dwin, "Date d'ajout").trigger()
    refilter(qtbot, dwin)
    assert order() == ["↑  Plus anciens d'abord", "↓  Plus récents d'abord"]
    act(dwin, "Largeur").trigger()
    refilter(qtbot, dwin)
    assert order() == ["↑  Croissant", "↓  Décroissant"] and view_acts(dwin)[13].isChecked()
    act(dwin, "↑  Croissant").trigger()
    refilter(qtbot, dwin)
    assert dwin.state.sort == ("largeur", False) and dwin.state._ctx.settings.get(st.KEY_SORT) == "largeur"


def test_card_checkbox_keeps_menu_open(qtbot, dwin):
    from PySide6.QtTest import QTest
    m = dwin.view_btn.view_menu
    m.aboutToShow.emit()
    m.popup(dwin.view_btn.mapToGlobal(dwin.view_btn.rect().bottomLeft()))
    qtbot.waitUntil(m.isVisible, timeout=2000)
    a = next(x for x in m.actions() if x.text() == "Formats")
    QTest.mouseMove(m, m.actionGeometry(a).center())
    QTest.mouseClick(m, Qt.MouseButton.LeftButton, pos=m.actionGeometry(a).center())
    assert m.isVisible() and not a.isChecked() and "formats" not in dwin._card_fields()   # le menu reste ouvert
    m.setActiveAction(next(x for x in m.actions() if x.text() == "Dimensions"))
    QTest.keyClick(m, Qt.Key.Key_Space)
    assert m.isVisible() and "dims" not in dwin._card_fields()
    m.close()


def test_search_field_left_aligned_cursor_home_and_separator(qtbot, dwin):
    fb = dwin.filter_bar
    dwin.resize(900, 500)
    dwin.show()
    t = fb.texte
    assert t.alignment() & Qt.AlignmentFlag.AlignLeft
    dwin._search_picked("une recherche assez longue pour dépasser la largeur du champ de recherche " * 3)
    assert t.cursorPosition() == 0
    fb.set_search_scope(SEARCH_EXPLORE)
    fb.set_search_scope(SEARCH_LIBRARY)
    assert t.cursorPosition() == 0
    sep = fb.scope_sep
    assert sep.isVisibleTo(fb) and sep.width() == 1
    assert sep.x() > fb.scope_btn.geometry().right() - 1
    assert 0.5 * t.height() <= sep.height() <= 0.7 * t.height()
    assert t.textMargins().left() >= sep.x() + sep.width()
