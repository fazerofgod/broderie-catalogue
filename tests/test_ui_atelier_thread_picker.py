"""Sélecteur de fil de l'Atelier (popover)."""
from PySide6.QtGui import QColor

from ui.atelier import thread_picker as tp


def picker(qtbot, rgb=0xF1BBC8):
    w = tp.ThreadPicker(None, rgb)
    qtbot.addWidget(w)
    w.show()
    return w


def test_brother_default_and_header(qtbot):
    w = picker(qtbot)
    assert w.combo.currentText() == tp.BROTHER and w.grid.count() > 10
    assert w.hex.text() == "#f1bbc8"


def test_search_filters(qtbot):
    w = picker(qtbot)
    n = w.grid.count()
    w.search.setText("salmon")
    assert 0 < w.grid.count() < n


def test_click_emits_and_hex_follows(qtbot):
    w = picker(qtbot)
    got = []
    w.color_chosen.connect(lambda c, n: got.append((c, n)))
    it = w.grid.item(0)
    w._item_clicked(it)
    rgb, name = it.data(tp._REF)
    assert got and got[0][0].rgb() & 0xFFFFFF == rgb and got[0][1] == name
    assert w.hex.text() == f"#{rgb:06x}" and w.title.text() == name
    assert w.isVisible()                                   # reste ouvert pour les essais


def test_other_brands_and_custom(qtbot):
    w = picker(qtbot)
    w.fold_others.btn.setChecked(True)
    assert w.others.count() > 0
    w.dialog.setCurrentColor(QColor("#102030"))
    assert w.hex.text() == "#102030"


def test_close_button(qtbot):
    w = picker(qtbot)
    w.findChildren(type(w.fold_others.btn))[0].click()     # premier QToolButton : ×
    assert not w.isVisible()
