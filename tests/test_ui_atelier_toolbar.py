"""Barre gauche de l'Atelier : outils groupés, tooltips à 2 s, curseurs, pastille de fil."""
import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication

from ui.atelier import toolbar as tb
from ui.atelier.cursors import cursor_for
from ui.theme import tokens as tk
from ui.widgets import tooltip


def bar(qtbot, monkeypatch, available=None):
    if available is not None:
        real = tb.tool_specs
        monkeypatch.setattr(tb, "tool_specs", lambda: [s._replace(available=s.name in available) for s in real()])
    w = tb.ToolBar()
    qtbot.addWidget(w)
    w.show()
    return w


def test_unavailable_groups_hidden_and_triangle_only_for_multi(qtbot, monkeypatch):
    w = bar(qtbot, monkeypatch)
    assert "pen" not in w.group_buttons and "lasso" not in w.buttons
    assert w.group_buttons and {k for k, b in w.group_buttons.items() if b.multi} == {"pick", "shapes"}      # Pipette + Mesure ; les cinq formes
    w = bar(qtbot, monkeypatch, {"select", "nodes", "lasso", "pipette"})
    assert w.group_buttons["direct"].multi and not w.group_buttons["select"].multi and not w.group_buttons["pick"].multi


def test_context_menu_picks_tool_and_changes_face(qtbot, monkeypatch):
    w = bar(qtbot, monkeypatch, {"select", "nodes", "lasso"})
    got = []
    w.tool_chosen.connect(got.append)
    b = w.group_buttons["direct"]
    assert b.face.name == "nodes"
    b.contextMenuEvent(type("E", (), {"accept": lambda self: None})())
    texts = [a.text() for a in b._menu.actions()]
    assert texts == ["Outil Sélection directe (A)", "Outil Lasso (Q)"]
    b._menu.actions()[1].trigger()
    assert got == ["lasso"] and b.face.name == "lasso" and b.isChecked()
    w.set_current("nodes")                                  # raccourci : la face suit
    assert b.face.name == "nodes"


def test_tooltip_delay_cancel_and_content(qtbot, monkeypatch):
    w = bar(qtbot, monkeypatch)
    b = w.buttons["rotate"]
    assert b.property("tooltip_delay_ms") == 2000 and b.toolTip() == "Rotation (Shift+R)"
    assert w.buttons["select"].toolTip() == "Sélection (V)" and w.fit_btn.toolTip().startswith("Ajuster à la fenêtre")
    f = tooltip.install()
    try:
        ev = lambda: QHelpEvent(QEvent.Type.ToolTip, QPoint(2, 2), b.mapToGlobal(QPoint(2, 2)))
        assert f.eventFilter(b, ev()) is True and not f._text and f._timer.isActive()
        wake = b.style().styleHint(b.style().StyleHint.SH_ToolTip_WakeUpDelay)
        assert f._timer.interval() + wake == 2000            # la bulle ne part pas avant 2000 ms
        f.eventFilter(b, QEvent(QEvent.Type.Leave))
        assert not f._timer.isActive() and f._pending is None
        f.eventFilter(b, ev())
        f.eventFilter(b, QEvent(QEvent.Type.MouseButtonPress))
        assert not f._timer.isActive()
        f.eventFilter(b, ev())
        f._fire()
        assert f._text == "Rotation (Shift+R)"
        f.hide()
        other = tb.ThreadChip()                             # sans propriété : comportement inchangé
        qtbot.addWidget(other)
        other.setProperty("tooltip_delay_ms", None)
        other.show()
        f.eventFilter(other, QHelpEvent(QEvent.Type.ToolTip, QPoint(2, 2), QPoint(2, 2)))
        assert f._text and not f._timer.isActive()
    finally:
        tooltip.uninstall()


def test_cursor_differs_with_option_and_hand_is_native(qtbot):
    t = tk.for_palette(QApplication.palette())
    z, za = cursor_for("zoom", Qt.KeyboardModifier.NoModifier, t), cursor_for("zoom", Qt.KeyboardModifier.AltModifier, t)
    assert z.pixmap().toImage() != za.pixmap().toImage()
    assert cursor_for("hand", Qt.KeyboardModifier.NoModifier, t).shape() == Qt.CursorShape.OpenHandCursor
    assert cursor_for("measure", Qt.KeyboardModifier.NoModifier, t) is cursor_for("measure", Qt.KeyboardModifier.NoModifier, t)


def test_thread_chip_tooltip_follows_selection(qtbot, monkeypatch):
    chip = bar(qtbot, monkeypatch).thread_chip
    assert chip.toolTip() == "Sélectionnez des calques pour définir la couleur de leur fil"
    chip.set_threads([0xFF0000])
    assert chip.toolTip().startswith("Fil : ") and chip.toolTip().endswith("cliquez pour changer")
    chip.set_threads([0xFF0000, 0x00FF00])
    assert chip.toolTip().startswith("Fils mélangés")


def test_hint_for_every_tool():
    specs = tb.tool_specs()
    assert len(specs) >= 30 and all(tb.hint_for(s.name) for s in specs) and tb.hint_for("nope") == ""


def test_page_chip_follows_selection_and_click_recolors(qtbot, tmp_path, monkeypatch):
    from tests.test_ui_atelier import make_pes
    from ui.atelier import panels
    from ui.atelier.page import AtelierPage
    p = AtelierPage()
    qtbot.addWidget(p)
    p.open_path(make_pes(tmp_path / "a.pes", blocks=2))
    chip = p.toolbar.thread_chip
    assert not chip.rgbs
    p.select(p.doc.page.objects)
    assert len(chip.rgbs) == 2 and chip.toolTip().startswith("Fils mélangés")
    monkeypatch.setattr(panels, "choose_color", lambda _w, _rgb: 0x123456)
    chip.click()
    assert chip.rgbs == [0x123456]


def test_toolbar_buttons_and_margins(qtbot):
    from ui.atelier.toolbar import ToolBar
    bar = ToolBar()
    qtbot.addWidget(bar)
    m = bar.layout().contentsMargins()
    assert (m.left(), m.right()) == (8, 8)
    assert bar.fit_btn.size().width() == 40 and all(b.width() == 40 for b in bar.group_buttons.values())


def test_buttons_reachable_by_tab_without_stealing_focus(qtbot, monkeypatch):
    w = bar(qtbot, monkeypatch)
    btns = [*w.buttons.values(), *w.group_buttons.values(), w.fit_btn]
    assert btns and all(b.focusPolicy() & Qt.FocusPolicy.TabFocus for b in btns)
    assert not any(b.focusPolicy() & Qt.FocusPolicy.ClickFocus for b in btns)     # un clic ne déplace pas le focus du canevas
