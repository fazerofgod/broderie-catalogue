"""Paramètres : réglages groupés en cartes adaptées au contenu, groupes vides masqués, zones de danger marquées."""
from PySide6.QtWidgets import QLabel, QSizePolicy

from ui.settings import SettingsDialog
from ui.widgets.settings.base import SettingsPage


def test_groups_are_cards_and_empty_groups_hide(qtbot):
    page = SettingsPage("t", "Test", "settings")
    qtbot.addWidget(page)
    a = page.group("A")
    shown = page.add(QLabel("x"), "X")
    hidden_lab = QLabel("y")
    hidden_lab.hide()
    b = page.group("B", tone="danger")
    page.add(hidden_lab, "Y")
    page.finish()
    assert a.property("role") == "settingsgroup" and a.isAncestorOf(shown)
    assert b.property("tone") == "danger" and b.isHidden() and not a.isHidden()
    page.resize(400, 120)
    page.show()
    page.scroll_to(shown)                                    # cadre dans une carte : position relative au corps
    assert page.scroll.verticalScrollBar().value() >= 0


def test_key_stack_height_follows_current_panel(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    key = d.key
    cur = key.stack.currentIndex()
    pols = [key.stack.widget(i).sizePolicy().verticalPolicy() for i in range(key.stack.count())]
    assert pols[cur] == QSizePolicy.Policy.Preferred
    assert all(p == QSizePolicy.Policy.Ignored for i, p in enumerate(pols) if i != cur)
    assert d.pages["key"].maintenance.parentWidget().parentWidget().property("tone") == "danger"


def test_empty_status_lines_take_no_room(qtbot, ctx):
    from ui import style
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    d.show()
    k = d.key
    assert isinstance(k.find_status, style.StatusLabel) and not k.find_status.isVisibleTo(d)
    k.find_status.setText("Recherche en cours…")
    assert k.find_status.isVisibleTo(k.stack.currentWidget())
    k.find_status.setText("")
    assert not k.find_status.isVisibleTo(d)
    orphan = style.StatusLabel()
    orphan.setText("x")                                      # sans parent : jamais une fenêtre orpheline
    assert not orphan.isVisible()
    assert d.pages["general"].updates.version_label.property("role") == "tagbadge"
