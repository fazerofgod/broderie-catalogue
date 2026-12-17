"""Atelier lot 4A : barre d'outils, molette, réglages persistés, simulation de couture, sauts et points d'aiguille."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent

from tests.test_ui_atelier import make_pes
from ui.atelier.page import AtelierPage
from ui.atelier.scene import measure
from ui.state import ZOOM_STEP


def _page(qtbot, ctx, path):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.resize(1100, 700)
    p.show()
    p.open_path(path)
    return p


@pytest.fixture
def atelier(qtbot, ctx, tmp_path):
    return _page(qtbot, ctx, make_pes(tmp_path / "a.pes"))


@pytest.fixture
def atelier2(qtbot, ctx, tmp_path):
    """Deux blocs de couleur, donc deux calques (arrêts de couleur de la simulation)."""
    return _page(qtbot, ctx, make_pes(tmp_path / "a.pes", blocks=2))


def wheel(view, angle=0, pixel=0, mods=Qt.KeyboardModifier.NoModifier):
    pos = QPointF(view.viewport().rect().center())
    ev = QWheelEvent(pos, view.viewport().mapToGlobal(pos), QPoint(0, pixel), QPoint(0, angle), Qt.MouseButton.NoButton,
                     mods, Qt.ScrollPhase.NoScrollPhase, False)
    view.wheelEvent(ev)


def key(view, k, press=True):
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier)) if press else \
        view.keyReleaseEvent(QKeyEvent(QEvent.Type.KeyRelease, k, Qt.KeyboardModifier.NoModifier))


def click(view, pos, mods=Qt.KeyboardModifier.NoModifier):
    ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(pos), QPointF(pos), Qt.MouseButton.LeftButton,
                     Qt.MouseButton.LeftButton, mods)
    view.mousePressEvent(ev)
    view.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(pos), QPointF(pos), Qt.MouseButton.LeftButton,
                                       Qt.MouseButton.NoButton, mods))


def test_tool_buttons_and_shortcuts_switch_tool(atelier):
    v, tb = atelier.view, atelier.toolbar
    assert v.tool == "select" and tb.buttons["select"].isChecked()
    for name in ("hand", "zoom", "pipette", "nodes"):      # Mesure partage le bouton de la Pipette (groupe « pick »)
        tb.buttons[name].click()
        assert v.tool == name and tb.buttons[name].isChecked()
    assert sum(b.isChecked() for b in tb.buttons.values()) == 1
    atelier.tool_shortcuts["hand"].activated.emit()           # H
    assert v.tool == "hand" and tb.buttons["hand"].isChecked()
    atelier.tool_shortcuts["select"].activated.emit()
    assert v.tool == "select"
    assert all(it.flags() & it.GraphicsItemFlag.ItemIsMovable for it in v.stitch_items())
    atelier.choose_tool("hand")
    assert not any(it.flags() & it.GraphicsItemFlag.ItemIsMovable for it in v.stitch_items())
    with pytest.raises(ValueError):
        v.set_tool("nope")


def test_shortcut_ignored_in_text_field(atelier, qtbot):
    from PySide6.QtWidgets import QLineEdit
    e = QLineEdit()
    qtbot.addWidget(e)
    e.show()
    e.setFocus()
    qtbot.waitUntil(e.hasFocus)
    atelier.tool_shortcuts["hand"].activated.emit()
    assert atelier.view.tool == "select"


def test_lettering_tool_opens_dialog(atelier):
    dlg = []
    atelier.lettering_dialog = lambda: dlg.append(1)
    atelier.toolbar.lettering_requested.disconnect()
    atelier.toolbar.lettering_requested.connect(atelier.lettering_dialog)
    atelier.toolbar.buttons["lettering"].click()
    assert dlg == [1] and atelier.view.tool == "select"


def test_nodes_tool_hook(atelier):
    atelier.toolbar.buttons["nodes"].click()
    assert atelier.view.tool == "nodes" and atelier.view.node_editor is atelier.point_editor
    calls = []

    class Editor:
        def press(self, view, e):
            calls.append("press")
            return True

        def move(self, view, e):
            pass

        def release(self, view, e):
            pass
    atelier.view.node_editor = Editor()
    click(atelier.view, QPoint(10, 10))
    assert calls == ["press"]


def test_zoom_tool_click_in_and_option_click_out(atelier):
    v = atelier.view
    v.set_scale(1.0)
    atelier.choose_tool("zoom")
    click(v, QPoint(50, 50))
    assert v.scale_px == pytest.approx(ZOOM_STEP)
    click(v, QPoint(50, 50), Qt.KeyboardModifier.AltModifier)
    assert v.scale_px == pytest.approx(1.0)


def test_measure_tool(atelier):
    v = atelier.view
    atelier.choose_tool("measure")
    a, b = v.mapFromScene(0, 0), v.mapFromScene(300, -300)            # 30 mm à droite, 30 mm vers le haut
    v.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(a), QPointF(a), Qt.MouseButton.LeftButton,
                                  Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    v.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(b), QPointF(b), Qt.MouseButton.NoButton,
                                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert v.measure_text().endswith("45.0°"), v.measure_text()
    v.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(b), QPointF(b), Qt.MouseButton.LeftButton,
                                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert v.measure_text().endswith("45.0°")                     # la mesure reste affichée
    v.grab()
    v.set_unit("cm")
    assert "cm" in v.measure_text()
    assert measure(QPointF(0, 0), QPointF(100, 0)) == "D 10.0 mm · L 10.0 mm · H 0.0 mm · 0.0°"
    atelier.choose_tool("select")
    assert v.measure_text() == ""


def test_space_pans_temporarily_and_tap_toggles_play(atelier):
    v = atelier.view
    key(v, Qt.Key.Key_Space)
    assert not v.select_mode                                   # main temporaire
    key(v, Qt.Key.Key_Space, press=False)
    assert v.select_mode and atelier.timeline.playing          # simple pression : lecture
    atelier.timeline.stop()
    key(v, Qt.Key.Key_Space)
    click(v, QPoint(20, 20))                                   # glisser/cliquer avec Espace : pas de lecture
    key(v, Qt.Key.Key_Space, press=False)
    assert not atelier.timeline.playing and v.select_mode


def test_wheel_zoom_vs_pan_per_setting(atelier):
    v = atelier.view
    v.set_scale(1.0)
    wheel(v, angle=120)                                        # molette de souris, réglage par défaut : zoom
    assert v.scale_px == pytest.approx(ZOOM_STEP)
    s = v.scale_px
    h, vv = v.horizontalScrollBar().value(), v.verticalScrollBar().value()
    wheel(v, angle=120, pixel=40)                              # pavé tactile : défilement
    assert v.scale_px == s and (v.verticalScrollBar().value(), v.horizontalScrollBar().value()) != (vv, h)
    wheel(v, angle=120, mods=Qt.KeyboardModifier.ControlModifier)   # Cmd : zoom
    assert v.scale_px == pytest.approx(s * ZOOM_STEP)
    atelier.set_pref("wheel", "scroll")
    s = v.scale_px
    wheel(v, angle=120)
    assert v.scale_px == s


def test_settings_tab_persists(atelier, ctx):
    st = atelier.panels.settings
    assert atelier.panels.strip.titles == ["Calques", "Séquence"]
    st.wheel_box.setCurrentIndex(1)
    st.wheel_box.activated.emit(1)
    st.checks["grid"].setChecked(False)
    st.checks["jumps"].setChecked(True)
    st.checks["needles"].setChecked(True)
    st.unit_box.setCurrentIndex(1)
    st.unit_box.activated.emit(1)
    assert [ctx.settings.get(k) for k in ("atelier_wheel", "atelier_show_grid", "atelier_show_jumps",
                                          "atelier_show_needles", "atelier_unit")] == ["scroll", False, True, True, "cm"]
    v = atelier.view
    assert not v.wheel_zoom and not v.show_grid and v.show_jumps and v.show_needles and v.unit == "cm"
    assert all(it.show_jumps and it.show_needles for it in v.stitch_items())
    again = AtelierPage(ctx=ctx)                               # nouvelle session : valeurs relues
    assert again.prefs == atelier.prefs and again.unit == "cm" and not again.view.wheel_zoom and again.view.show_jumps
    again.deleteLater()


def test_jumps_and_needles_render(atelier):
    import pyembroidery as pe
    from pyembroidery import EmbPattern
    from core.atelier.document import StitchObject
    pat = EmbPattern()
    pat.add_thread({"color": 0x00AA00})
    for x in (0, 20, 40):
        pat.add_stitch_absolute(pe.STITCH, x, 0)
    pat.add_stitch_absolute(pe.JUMP, 300, 0)
    for x in (300, 320):
        pat.add_stitch_absolute(pe.STITCH, x, 10)
    pat.add_command(pe.END)
    atelier.doc.page.objects[:] = [StitchObject(pat, "j")]
    atelier.set_pref("jumps", True)
    atelier.set_pref("needles", True)
    atelier._reload()
    atelier.view.set_scale(2.0)
    it = atelier.view.stitch_items()[0]
    assert len(it._jumps) == 1 and it.show_jumps and it.show_needles
    img = atelier.view.grab().toImage()                        # le rendu complet ne lève pas
    assert not img.isNull() and it._dots and it._dots[0][1].size() == 6      # 5 points cousus + l'arrivée du saut
    atelier.set_pref("grid", False)
    assert not atelier.view.show_grid


def test_timeline_play_advances_and_stop_restores(atelier2):
    tl, v = atelier2.timeline, atelier2.view
    assert tl.sim.total == 60 and not tl.active and tl.stop_btn.isEnabled() is False
    tl.play_btn.click()
    assert tl.active and tl.playing and v.sim_item is not None and tl.index == 0
    assert all(it.opacity() < 1 for it in v.stitch_items())
    tl.advance(1.0)                                            # x1 : 10 points par seconde
    assert tl.index == 10
    tl.speed.setCurrentIndex(1)                                # x2
    tl.advance(1.0)
    assert tl.index == 30 and "/ 60" in tl.label.text()
    tl.advance(10)                                             # fin : pause automatique
    assert tl.index == 60 and not tl.playing and not tl.timer.isActive()
    v.grab()
    tl.play_btn.click()                                        # relance depuis le début
    assert tl.index == 0 and tl.playing
    tl.stop_btn.click()
    assert not tl.active and v.sim_item is None and all(it.opacity() == 1 for it in v.stitch_items())


def test_timeline_color_stops_and_slider(atelier2):
    tl = atelier2.timeline
    tl.next_btn.click()
    assert tl.index == 30 and tl.active and not tl.playing
    tl.next_btn.click()
    assert tl.index == 60
    tl.prev_btn.click()
    assert tl.index == 30
    tl.prev_btn.click()
    assert tl.index == 0
    tl.slider.resize(200, 22)
    tl.slider.moved.emit(15)
    assert tl.index == 15 and "15 / 60" in tl.label.text()
    tl.slider.grab()
    atelier2.view.grab()
    assert tl.slider._x(60) > tl.slider._x(30) > tl.slider._x(0)


def test_document_change_stops_simulation(atelier):
    tl = atelier.timeline
    tl.play_btn.click()
    atelier.delete_selected()                                  # rien de sélectionné : pas de changement
    assert tl.active
    atelier.select(atelier.doc.page.objects)
    atelier.delete_selected()
    assert not tl.active and atelier.view.sim_item is None and tl.sim.total == 0 and not tl.play_btn.isEnabled()


def test_hide_pauses_playback(atelier):
    atelier.timeline.play_btn.click()
    assert atelier.timeline.timer.isActive()
    atelier.hide()
    assert not atelier.timeline.playing and not atelier.timeline.timer.isActive()


def test_inactive_timeline_does_not_build_simulation(atelier2, monkeypatch):
    tl = atelier2.timeline
    import ui.atelier.timeline as tm
    calls = []
    real = tm.build
    monkeypatch.setattr(tm, "build", lambda pat: calls.append(1) or real(pat))
    atelier2.select(atelier2.doc.page.objects)
    atelier2.mirror("h")                                        # changement de contenu : aucun calcul de simulation
    assert calls == [] and tl._sim is None and tl.label.text().startswith("60 / 60")
    tl.next_btn.click()                                        # construite à la demande
    assert calls == [1] and tl.index == 30


def test_export_does_not_interrupt_simulation(atelier, tmp_path):
    tl = atelier.timeline
    tl.play_btn.click()
    tl.advance(1.0)
    assert atelier.export_to(str(tmp_path / "out.pes"), "PES (*.pes)")
    assert tl.active and tl.playing and tl.index == 10


def test_restart_resets_fraction_and_bool_prefs(atelier, ctx):
    tl = atelier.timeline
    tl.play_btn.click()
    tl.advance(0.05)                                           # 0,5 point : reste fractionnaire
    assert tl._acc > 0
    tl.advance(100)
    tl.play_btn.click()
    assert tl._acc == 0.0 and tl.index == 0
    ctx.settings.set("atelier_show_grid", 0)
    ctx.settings.set("atelier_show_jumps", 1)
    p = AtelierPage(ctx=ctx)
    assert p.prefs["grid"] is False and p.prefs["jumps"] is True
    p.deleteLater()


def test_sim_item_dirty_rect_only(atelier2):
    tl, v = atelier2.timeline, atelier2.view
    tl.next_btn.click()
    v.grab()
    rects = []
    item = v.sim_item
    item.update = lambda *a: rects.append(a)
    item.set_index(item.n + 1)
    assert rects and rects[0] and rects[0][0].width() < v.sceneRect().width() / 4
