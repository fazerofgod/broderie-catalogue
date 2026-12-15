"""Une action d'en-tête ou du menu « … » rouvre d'abord un bloc replié ; « Masquer » non."""
from PySide6.QtWidgets import QToolButton, QWidget

from ui.widgets.sidebar import SidebarSection


def _section(sid="tags"):
    btn = QToolButton()
    btn.setCheckable(True)
    sec = SidebarSection(sid, "Tags", QWidget(), 0, (btn,))
    sec.set_open(False, animate=False)
    return sec, btn


def test_header_action_opens_collapsed_block(qtbot):
    sec, btn = _section()
    qtbot.addWidget(sec)
    assert not sec.is_open
    btn.click()
    assert sec.is_open


def test_block_menu_action_opens_but_hide_does_not(qtbot):
    sec, _btn = _section()
    qtbot.addWidget(sec)
    sec.extra_menu = lambda m: m.addAction("Nouveau")
    hidden = []
    sec.hide_requested.connect(hidden.append)
    menu = sec.build_menu()
    next(a for a in menu.actions() if a.text() == "Masquer ce bloc").trigger()
    assert hidden == ["tags"] and not sec.is_open
    next(a for a in menu.actions() if a.text() == "Nouveau").trigger()
    assert sec.is_open
