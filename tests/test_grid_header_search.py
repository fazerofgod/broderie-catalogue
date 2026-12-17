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


def test_sort_box_icon_only_when_closed_labels_in_popup(qtbot, dwin):
    box = dwin.sort_box
    assert box.accessibleName() == "Trier les motifs" and box.toolTip()
    assert box.width() < box.fontMetrics().horizontalAdvance(box.currentText()) + 60       # pas de libellé
    assert not box.itemIcon(box.currentIndex()).isNull()
    assert all(box.itemText(i) for i in range(box.count()))                              # libellés dans la liste


def test_sort_chosen_twice_toggles_direction(qtbot, dwin):
    box = dwin.sort_box
    i = box.findData("titre")
    box.setCurrentIndex(i)
    box.activated.emit(i)
    refilter(qtbot, dwin)
    assert dwin.state.sort in (("titre", False), ("titre", True))
    before = dwin.state.sort
    i = box.currentIndex()
    box.activated.emit(i)                                                                  # même tri : sens inversé
    assert dwin.state.sort == (before[0], not before[1])
    assert ("décroissant" in box.toolTip()) == dwin.state.sort[1]
    assert dwin.state._ctx.settings.get(st.KEY_SORT) == "titre" + (":desc" if dwin.state.sort[1] else "")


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
