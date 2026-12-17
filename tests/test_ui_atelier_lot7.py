"""Atelier lot 7 : bandeau d'instructions, barre d'état propre à la page, barre de tâches contextuelle."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from core.atelier import zigzag
from core.i18n import tr
from core.atelier.digitize.params import KINDS
from tests.test_ui_atelier_lot6 import make_plain, make_vector
from ui.atelier import page as page_mod
from ui.atelier.hint import selection_line
from ui.atelier.page import AtelierPage
from ui.atelier.sections import KIND_NAMES, kind_of, stitch_count
from ui.atelier.statusbar import px_per_mm, scale_from_pct
from ui.atelier.toolbar import hint_for

needs_zigzag = pytest.mark.skipif(not zigzag.available(), reason="moteur ZigZag absent")


@pytest.fixture
def atelier(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(1000, 800)
    p.show()
    page_mod.clipboard.clear()
    return p


@pytest.fixture
def two(atelier):
    a, b = make_plain(0xFF0000, "a"), make_vector(0x00AA00)
    atelier.doc.page.objects += [a, b]
    atelier._reload()
    return atelier, a, b


def test_hint_text_per_tool_and_selection(two):
    p, a, b = two
    h = p.hint
    p.select([])
    assert h.text == f"{hint_for('select')}\n{selection_line([])}"
    p.choose_tool("hand")
    assert h.text.startswith(hint_for("hand"))
    p.select([b])
    assert h.text.endswith("1 objet : Remplissage · fil " + h.text.split("fil ")[1])
    assert "Point et Transformation s'appliquent à lui" in h.text
    p.select([a])
    assert "fichier de points" in h.text
    p.select([a, b])
    assert h.text.endswith("2 objets : les réglages s'appliquent à tous · Maj-clic retire · ⌘A tout sélectionner")
    assert not h.isHidden() and h.label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_hint_modifier_gesture_and_menu(two):
    p, a, _b = two
    h = p.hint
    assert "<b>" not in h.label.text()
    p.view.mods = Qt.KeyboardModifier.ShiftModifier
    p.view.modifiers_changed.emit()                     # émis par la vue sur keyPress / keyRelease de Option ou Maj
    assert "<b>" in h.label.text()                      # « Maj ajoute ou retire » en gras
    p.view.mods = Qt.KeyboardModifier.NoModifier
    p.view.modifiers_changed.emit()
    assert "<b>" not in h.label.text()
    p.view.gesture.emit(True)
    assert h.isHidden()
    p.view.gesture.emit(False)
    assert h.isHidden()                                 # même consigne : pas de réapparition à chaque geste
    p.choose_tool("hand")
    assert not h.isHidden()                             # nouvelle consigne : le bandeau revient
    p.cmd["hints"].setChecked(False)
    assert h.isHidden() and p.prefs["hints"] is False
    p.cmd["hints"].setChecked(True)
    assert not h.isHidden()


def test_zoom_combo_drives_and_follows_view(atelier):
    p, z = atelier, atelier.statusbar.zoom
    assert z.isEditable() and [z.itemText(i) for i in range(z.count())] == ["Ajuster", "25 %", "50 %", "100 %", "200 %", "400 %", "800 %"]
    ppm = px_per_mm(p.statusbar)
    z.lineEdit().setText("200 %")
    QTest.keyClick(z.lineEdit(), Qt.Key.Key_Return)
    assert p.view.scale_px == pytest.approx(scale_from_pct(200, ppm)) and z.currentText() == "200 %"
    z.lineEdit().setText("150")
    QTest.keyClick(z.lineEdit(), Qt.Key.Key_Return)
    assert p.view.scale_px == pytest.approx(scale_from_pct(150, ppm))
    p.view.zoom_by(1)
    assert z.currentText() == p.statusbar.zoom_label(p.view.scale_px)
    z.lineEdit().setText("n'importe quoi")
    QTest.keyClick(z.lineEdit(), Qt.Key.Key_Return)
    assert z.currentText() == p.statusbar.zoom_label(p.view.scale_px)
    z.lineEdit().setText("Ajuster")
    QTest.keyClick(z.lineEdit(), Qt.Key.Key_Return)
    assert p.view.scale_px < scale_from_pct(150, ppm) and not hasattr(p, "slider")


def test_needles_toggle_synced_with_command_and_panel(two, qtbot):
    p, _a, _b = two
    p.cmd["needles"].setChecked(True)
    assert p.view.show_needles and p.panels.settings.checks["needles"].isChecked()
    p.panels.settings.checks["needles"].setChecked(False)
    assert not p.cmd["needles"].isChecked()


def test_main_menu_has_toggles_and_count_label_empty(dwin):
    from ui.main_window import PAGE_ATELIER
    dwin.center.setCurrentIndex(PAGE_ATELIER)
    dwin.state.set_scope("atelier")
    view = next(m for m in dwin._atelier_menus if m.title() == "Présentation")
    acts = view.actions()
    cmd = dwin.atelier.cmd
    for cid in ("view_shapes", "view_thread", "view_lines", "needles", "hints", "taskbar"):
        assert cmd[cid] in acts and cmd[cid].isCheckable() and cmd[cid] in dwin._atelier_actions
    assert dwin.count_label.text() == ""


def test_history_message_undo_and_expiry(two, qtbot):
    p, a, _b = two
    sb = p.statusbar
    p.select([a])
    p.delete_selected()
    assert sb.msg.text() == "Suppression"
    p.cmd["undo"].trigger()
    assert sb.msg.text() == "Action annulée."
    p.cmd["redo"].trigger()
    assert sb.msg.text() == "Action rétablie."
    sb.say("x")
    qtbot.wait(100)
    assert sb.msg.text() == "x"                       # plus d'effacement automatique
    sb.set_busy(True)
    assert sb.busy.text() in ("Calcul…", "⟳") and sb.busy.toolTip() == "Calcul…"       # « ⟳ » seul quand la place manque
    sb.set_busy(False)
    assert sb.busy.text() == ""


def test_count_and_dimensions(two):
    p, a, b = two
    p.select([])
    p.select([a])
    stats = p.statusbar.stats.text()
    assert " × " in stats and "mm" in stats.split(" · ")[0]
    assert p.statusbar._count == stitch_count(a) and "points" in p.statusbar.stats.toolTip()


def test_taskbar_visible_with_selection_only(two):
    p, a, _b = two
    p.select([])
    assert p.taskbar.isHidden()
    p.select([a])
    assert not p.taskbar.isHidden() and p.taskbar.isVisible()
    assert not p.taskbar.kind.isEnabled()               # fichier de points : type non modifiable
    p.view.gesture.emit(True)
    assert p.taskbar.isHidden()
    p.view.gesture.emit(False)
    assert not p.taskbar.isHidden()
    sel_box = p.view.mapFromScene(p.view.item_for(a).sceneBoundingRect()).boundingRect()
    assert p.taskbar.y() >= sel_box.bottom() or p.taskbar.y() + p.taskbar.height() >= p.view.viewport().height()


def test_taskbar_hide_and_show_from_menu_persisted(two, ctx):
    p, a, _b = two
    p.select([a])
    p.taskbar.more.menu().actions()[0].trigger()        # « Masquer la barre des tâches »
    assert p.taskbar.isHidden() and not p.cmd["taskbar"].isChecked() and p.prefs["taskbar"]["hidden"] is True
    p.cmd["taskbar"].setChecked(True)
    assert not p.taskbar.isHidden() and p.prefs["taskbar"]["hidden"] is False


def test_taskbar_pin_keeps_position_and_reset_follows(two):
    p, a, _b = two
    p.select([a])
    p.taskbar.pin.setChecked(True)
    pos = p.taskbar.pos()
    p.view.item_for(a).setPos(0, 0)
    a.dx, a.dy = a.dx + 600, a.dy + 400
    p.touch(a)
    assert p.taskbar.pos() == pos and p.prefs["taskbar"]["pinned"] and p.prefs["taskbar"]["pos"] == [pos.x(), pos.y()]
    p.taskbar.reset_position()
    assert not p.taskbar.pin.isChecked() and p.taskbar.st["pos"] is None
    a.dx += 600
    p.touch(a)
    assert p.taskbar.pos() != pos


def test_taskbar_handle_drag_stops_following(two):
    p, a, _b = two
    p.select([a])
    tb = p.taskbar
    c = tb.handle.geometry().center()
    QTest.mousePress(tb, Qt.MouseButton.LeftButton, pos=c)
    QTest.mouseMove(tb, c + QPoint(30, -20))
    QTest.mouseRelease(tb, Qt.MouseButton.LeftButton, pos=c + QPoint(30, -20))
    assert tb.st["pos"] == [tb.x(), tb.y()]


@needs_zigzag
def test_taskbar_applies_point_kind(two):
    p, _a, b = two
    p.select([b])
    tb = p.taskbar
    assert tb.kind.isEnabled() and "Remplissage" in tb.kind.text()
    act = next(x for x in tb.kind.menu().actions() if x.text() == tr(KIND_NAMES["satin"]))
    act.trigger()
    assert kind_of(b) == "satin" and "Satin" in tb.kind.text()
    assert "satin" in KINDS


def test_taskbar_chip_changes_thread(two, monkeypatch):
    p, a, _b = two
    monkeypatch.setattr("ui.atelier.panels.choose_color", lambda _p, _c: 0x123456)
    p.select([a])
    p.taskbar.chip.click()
    assert int(a.pattern.threadlist[0].color) == 0x123456


def test_hint_fades_after_delay_and_returns_on_change(two):
    p, a, _b = two
    h = p.hint
    p.select([a])
    assert not h.isHidden() and h._timer.isActive()
    h._timer.timeout.emit()                             # quelques secondes plus tard
    assert h.isHidden()
    p.view.modifiers_changed.emit()                     # même texte : reste masqué
    assert h.isHidden()
    p.select([])
    assert not h.isHidden() and h._timer.isActive()


def test_closing_tabs_reuses_untitled_numbers(atelier):
    p = atelier
    p.new_model()
    assert [d.title for d in p.docs] == ["Sans titre 1", "Sans titre 2"]
    p.close_tab(1)
    p.close_tab(0)                                      # le dernier onglet fermé est remplacé par un modèle vierge
    assert [d.title for d in p.docs] == ["Sans titre 1"]
    p.new_model()
    assert p.docs[-1].title == "Sans titre 2"


def test_selecteur_de_fil_reste_dans_la_fenetre(qtbot):
    """Le popover s'ouvre à gauche de l'ancre quand la droite déborde, et ne sort jamais de la fenêtre."""
    from PySide6.QtWidgets import QPushButton, QWidget
    from ui.atelier.thread_picker import ThreadPicker
    win = QWidget()
    qtbot.addWidget(win)
    win.setGeometry(100, 100, 900, 700)
    btn = QPushButton("x", win)
    btn.setGeometry(860, 600, 30, 30)                       # au bord droit et en bas : la place manque
    win.show()
    pk = ThreadPicker(win, 0xFF0000)
    pk.popup_at(btn)
    g, w = pk.frameGeometry(), win.frameGeometry()
    assert w.contains(g.topLeft()) and g.right() <= w.right() and g.bottom() <= w.bottom()
    pk.close()


def test_selecteur_de_fil_ouvre_la_marque_par_defaut(qtbot, monkeypatch):
    """Le nuancier affiché d'office est la marque par défaut des réglages (lue sur le contexte de la fenêtre)."""
    from types import SimpleNamespace
    from PySide6.QtWidgets import QWidget
    from core import nuancier
    from ui.atelier.thread_picker import ThreadPicker
    brands = [b for b, _ in nuancier.available_brands() if b in nuancier.brand_table() and b != nuancier.BROTHER]
    if not brands:
        return                                              # aucun nuancier installé : rien à vérifier
    win = QWidget()
    qtbot.addWidget(win)
    win._ctx = SimpleNamespace(settings=SimpleNamespace(get=lambda k: brands[0] if k == nuancier.KEY_DEFAULT_BRAND else None))
    pk = ThreadPicker(win, 0xFF0000)
    assert pk.combo.currentText() == brands[0]
    pk.close()
