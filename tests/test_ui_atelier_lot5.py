"""Atelier lot 5 : annuler/rétablir, outil Rotation, menu Rotation, duplication, .atelier, ajuster à la vue, réglages du modèle."""
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent

from core.atelier import docfile
from core.atelier.document import StitchObject
from core.atelier.digitize import LetteringSource, VectorSource
from core.atelier.digitize.params import DigitizeParams
from core.formats.registry import is_pattern_name
from tests.test_ui_atelier import make_pes
from tests.test_ui_atelier_lot6 import needs_zigzag
from ui import dialogs
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage

SHIFT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier


@pytest.fixture
def atelier(qtbot, tmp_path):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(1000, 700)
    p.show()
    page_mod.clipboard.clear()
    p.open_path(make_pes(tmp_path / "a.pes"))
    p.doc.page.objects.append(StitchObject(p.doc.page.objects[0].clone().pattern, "b", dx=1200.0, dy=300.0))
    p._reload()
    p.doc.dirty = False
    return p


def n_hist(p):
    return len(p.history()._undo)


def mouse(view, kind, scene_pt, mods=NONE):
    pos = QPointF(view.mapFromScene(scene_pt))
    btn = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    ev = QMouseEvent(kind, pos, pos, btn, Qt.MouseButton.LeftButton, mods)
    {QEvent.Type.MouseButtonPress: view.mousePressEvent, QEvent.Type.MouseMove: view.mouseMoveEvent,
     QEvent.Type.MouseButtonRelease: view.mouseReleaseEvent}[kind](ev)


def rot_drag(p, deg, mods=NONE, release=True):
    """Presse à droite du pivot puis glisse jusqu'à `deg` degrés (sens horaire) autour du centre de la sélection."""
    import math
    from core.atelier import transform
    cx, cy = transform.center(p.selected())
    r = 400.0
    p.choose_tool("rotate")
    mouse(p.view, QEvent.Type.MouseButtonPress, QPointF(cx + r, cy))
    a = math.radians(deg)
    end = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
    mouse(p.view, QEvent.Type.MouseMove, end, mods)
    if release:
        mouse(p.view, QEvent.Type.MouseButtonRelease, end, mods)
    return end


# --- historique ------------------------------------------------------------------------------------------
def test_undo_redo_move_rotate_mirror_delete_paste_color(atelier):
    p, (a, b) = atelier, atelier.doc.page.objects
    red = a.pattern.threadlist[0].color
    p.select([a])
    p.rotate_selection(30)
    p.flip_selection("h")
    p.copy()
    p.paste()
    assert len(p.doc.page.objects) == 3 and n_hist(p) == 3
    p.delete_selected()
    assert len(p.doc.page.objects) == 2
    p.select([p.doc.page.objects[0]])
    p.change_color(p.doc.page.objects[0], 0, 0x00FF00)
    assert p.doc.page.objects[0].pattern.threadlist[0].color == 0x00FF00
    p.undo()
    assert p.doc.page.objects[0].pattern.threadlist[0].color == red
    p.undo()
    assert len(p.doc.page.objects) == 3
    p.undo()
    assert len(p.doc.page.objects) == 2
    p.undo()
    o = p.doc.page.objects[0]
    assert o.angle == 30 and not o.mirror_x
    p.undo()
    assert p.doc.page.objects[0].angle == 0
    assert not p.undo()                                         # historique épuisé
    p.redo()
    assert p.doc.page.objects[0].angle == 30
    for _ in range(5):
        p.redo()
    assert p.doc.page.objects[0].pattern.threadlist[0].color == 0x00FF00 and not p.redo()


def test_undo_restores_selection_by_index_and_new_action_clears_redo(atelier):
    p = atelier
    p.select([p.doc.page.objects[1]])
    p.rotate_selection(10)
    p.undo()
    assert p.selected() == [p.doc.page.objects[1]] and p.history().can_redo()
    p.flip_selection("v")
    assert not p.history().can_redo()


def test_item_drag_is_one_undoable_move(atelier):
    p, v = atelier, atelier.view
    obj = p.doc.page.objects[0]
    x0 = obj.dx
    it = v.item_for(obj)
    it.setSelected(True)
    it.setPos(100, 40)                                          # glisser terminé : le relâchement reporte la position
    mouse(v, QEvent.Type.MouseButtonRelease, QPointF(0, 0))
    assert obj.dx == pytest.approx(x0 + 100) and n_hist(p) == 1
    p.undo()
    assert p.doc.page.objects[0].dx == pytest.approx(x0)


def test_point_edit_goes_to_page_history(atelier):
    p = atelier
    p.select([p.doc.page.objects[0]])
    p.choose_tool("nodes")
    p.point_editor.sel = {0}
    p.point_editor.nudge(p.view, p.doc.page.objects[0], 5, 0)
    assert n_hist(p) == 1 and p.history().undo_label()
    assert not hasattr(p.point_editor, "_stacks")


def test_apply_edit_and_new_doc_has_empty_history(atelier):
    p = atelier
    p.apply_edit("test", lambda: setattr(p.doc.page.objects[0], "name", "zz"))
    assert n_hist(p) == 1
    p.undo()
    assert p.doc.page.objects[0].name != "zz"
    p.new_model()
    assert not p.history().can_undo()


def test_unchanged_edit_pushes_nothing(atelier):
    p = atelier
    with p.edit("rien"):
        pass
    p.center_selection()
    assert n_hist(p) == 0


# --- outil Rotation --------------------------------------------------------------------------------------
def test_rotate_tool_drag_one_entry_and_preview_matches_final(atelier):
    from core.atelier import edit
    p = atelier
    obj = p.doc.page.objects[0]
    obj.dx, obj.dy, obj.angle = 150.0, -80.0, 20.0              # rotation + translation (convention de transformed())
    p.touch(obj)
    p.select([obj])
    before_pts = edit.global_points(obj)
    rot_drag(p, 37, release=False)
    it = p.view.item_for(obj)
    assert obj.angle == 20.0 and n_hist(p) == 0                  # aperçu seul
    prev = [it.sceneTransform().map(QPointF(x, y) - it.pos()) for x, y in before_pts]       # item posé en (dx, dy)
    mouse(p.view, QEvent.Type.MouseButtonRelease, QPointF(0, 0))
    assert n_hist(p) == 1 and p.view.item_for(obj).transform().isIdentity()
    assert obj.angle == pytest.approx(57.0)
    final = edit.global_points(obj)
    for q, (x, y) in zip(prev, final):
        assert (q.x(), q.y()) == pytest.approx((x, y), abs=1.0)
    x0, y0, x1, y1 = obj.bounds()
    sbr = p.view.item_for(obj).sceneBoundingRect()
    assert sbr.contains(QPointF(x0, y0)) and sbr.contains(QPointF(x1, y1))


def test_rotated_translated_item_matches_bounds(atelier):
    p = atelier
    obj = p.doc.page.objects[0]
    obj.angle, obj.dx, obj.dy = 33.0, 400.0, 250.0
    p.touch(obj)
    x0, y0, x1, y1 = obj.bounds()
    r = p.view.item_for(obj).sceneBoundingRect()
    assert (r.left(), r.top(), r.right(), r.bottom()) == pytest.approx((x0 - 6, y0 - 6, x1 + 6, y1 + 6), abs=0.01)


def test_rotate_tool_escape_cancels_and_empty_selection_warns(atelier):
    p = atelier
    seen = []
    p.message.connect(seen.append)
    p.select([])
    rot_drag(p, 30)
    assert seen and n_hist(p) == 0
    p.select([p.doc.page.objects[0]])
    rot_drag(p, 30, release=False)
    assert not p.view.item_for(p.doc.page.objects[0]).transform().isIdentity()
    p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NONE))
    assert p.view.item_for(p.doc.page.objects[0]).transform().isIdentity() and p.view._rot is None
    mouse(p.view, QEvent.Type.MouseButtonRelease, QPointF(0, 0))
    assert n_hist(p) == 0 and p.doc.page.objects[0].angle == 0


def test_rotate_tool_shift_snaps_to_45(atelier):
    p = atelier
    p.select([p.doc.page.objects[0]])
    rot_drag(p, 52, SHIFT)
    assert p.doc.page.objects[0].angle == 45
    p.undo()
    rot_drag(p, 52)
    assert p.doc.page.objects[0].angle == 52


def test_rotate_tool_registered_with_shortcuts(atelier):
    assert "rotate" in atelier.toolbar.buttons and "rotate" in atelier.tool_shortcuts
    atelier.toolbar.buttons["rotate"].click()
    assert atelier.view.tool == "rotate"


# --- menu Rotation, actions ---------------------------------------------------------------------------------
def test_menu_90_keeps_union_center_on_multi_selection(atelier):
    from core.atelier import transform
    p = atelier
    p.select(p.doc.page.objects)
    c0 = transform.center(p.selected())
    acts = {"Rotation de 90° à droite": p.cmd["rotate_right"], "Rotation de 90° à gauche": p.cmd["rotate_left"],
            "Outil Rotation (R)": p.cmd["rotate_tool"]}
    acts["Rotation de 90° à droite"].trigger()
    assert transform.center(p.selected()) == pytest.approx(c0, abs=0.01) and n_hist(p) == 1
    acts["Rotation de 90° à gauche"].trigger()
    assert transform.center(p.selected()) == pytest.approx(c0, abs=0.01)
    acts["Outil Rotation (R)"].trigger()
    assert p.view.tool == "rotate"


def test_actions_disabled_without_selection_and_enabled_with(atelier):
    p = atelier
    ids = ("rotate_angle", "mirror_h", "mirror_v", "center", "copy", "duplicate")
    p.select([])
    for c in ids:
        assert not p.cmd[c].isEnabled()
    p.select([p.doc.page.objects[0]])
    for c in ids:
        assert p.cmd[c].isEnabled()


def test_mirror_global_about_center_is_one_entry(atelier):
    from core.atelier import transform
    p = atelier
    p.select(p.doc.page.objects)
    c0 = transform.center(p.selected())
    xs0 = [o.bounds()[0] for o in p.doc.page.objects]
    p.cmd["mirror_h"].trigger()
    assert n_hist(p) == 1 and transform.center(p.selected()) == pytest.approx(c0, abs=0.01)
    assert p.doc.page.objects[0].bounds()[0] != pytest.approx(xs0[0])


def test_duplicate_offsets_selects_copies_one_entry(atelier):
    p = atelier
    a = p.doc.page.objects[0]
    p.select([a])
    p.cmd["duplicate"].trigger()
    assert len(p.doc.page.objects) == 3 and n_hist(p) == 1
    copy = p.selected()[0]
    assert copy is p.doc.page.objects[2] and (copy.dx - a.dx, copy.dy - a.dy) == (30.0, 30.0)
    p.undo()
    assert len(p.doc.page.objects) == 2


def test_focus_transform_shows_transform_section(atelier):
    atelier.panels.inspector.sections["transform"].set_open(False, animate=False)
    atelier.focus_transform()
    assert atelier.panels.inspector.sections["transform"].is_open


# --- .atelier --------------------------------------------------------------------------------------------
def test_save_open_atelier_roundtrip(atelier, tmp_path):
    p = atelier
    o = p.doc.page.objects[0]
    o.angle, o.dx, o.dy, o.mirror_x = 25.0, 111.0, -42.0, True
    p.touch(o)
    path = str(tmp_path / "projet.atelier")
    o_hoop = p.doc.hoop_mm
    assert p.save_project(path) and not p.doc.dirty and p.doc.path == path and p.doc.title == "projet"
    assert p.save_project()                                     # deuxième enregistrement : même fichier, sans dialogue
    p.new_model()
    assert p.open_path(path)
    d = p.doc
    assert d.path == path and not d.dirty and d.hoop_mm == o_hoop
    r = d.page.objects[0]
    assert (r.angle, r.dx, r.dy, r.mirror_x) == (25.0, 111.0, -42.0, True)
    assert r.bounds() == pytest.approx(o.bounds())
    assert not p.history().can_undo()


def test_open_bad_atelier_notifies_without_crash(atelier, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a[2]))
    bad = tmp_path / "x.atelier"
    bad.write_text("pas du json")
    n = len(atelier.docs)
    assert not atelier.open_path(str(bad)) and seen and len(atelier.docs) == n


def test_atelier_suffix_is_not_a_library_pattern():
    assert not is_pattern_name("modele" + docfile.SUFFIX) and is_pattern_name("modele.pes")


# --- vue, réglages du modèle ----------------------------------------------------------------------------------
def test_fit_button_fits_view(atelier):
    atelier.view.set_scale(5.0)
    atelier.toolbar.fit_btn.click()
    assert atelier.view.scale_px < 5.0 and not atelier.toolbar.fit_btn.isCheckable()


def test_cloth_setting_is_undoable_and_display_only(atelier):
    p = atelier
    before = [list(s) for s in p.doc.page.objects[0].pattern.stitches]
    p.set_doc_setting("cloth", 0x123456)
    assert p.doc.settings.cloth == 0x123456 and n_hist(p) == 1
    assert [list(s) for s in p.doc.page.objects[0].pattern.stitches] == before
    p.view.grab()
    p.undo()
    assert p.doc.settings.cloth is None


@needs_zigzag
def test_stitch_opts_and_hat_setting_restitches_sources(atelier, monkeypatch):
    p = atelier
    assert p.stitch_opts() == {"fabric": "standard", "hat": False, "overlaps": True, "connect_mm": 0.0,
                              "min_stitch_mm": None, "over_sewn": False}
    calls = []
    from core.atelier import scale
    monkeypatch.setattr(scale, "restitch", lambda o, opts: calls.append(opts))
    for o in p.doc.page.objects:                       # seuls les objets à source sont régénérés
        o.source = VectorSource("", DigitizeParams(), [])
    p.set_doc_setting("fabric", "stretch")
    assert len(calls) == 2 and calls[0]["fabric"] == "stretch"
    p.set_doc_setting("cloth", 0xFFFFFF)
    assert len(calls) == 2


def _with_sources(p):
    from core.atelier.digitize import VectorSource
    from core.atelier.digitize.params import DigitizeParams
    for o in p.doc.page.objects:
        o.source = VectorSource("", DigitizeParams(), [])
    return p.doc.page.objects


def test_failed_restitch_rolls_back_without_history_and_hat_does_not_restitch(atelier, monkeypatch):
    from core.atelier import scale, zigzag
    p = atelier
    a, b = _with_sources(p)
    pat_a, calls, msgs = a.pattern, [], []
    p.message.connect(msgs.append)

    def fake(o, opts):
        calls.append(o)
        if o.name == b.name:
            raise RuntimeError("boum")
        o.pattern = o.pattern.copy()
    monkeypatch.setattr(scale, "restitch", fake)
    monkeypatch.setattr(zigzag, "available", lambda: True)
    p.set_doc_setting("fabric", "knit")
    assert p.doc.settings.fabric == "standard" and a.pattern is pat_a and n_hist(p) == 0 and not p.doc.dirty
    assert len(msgs) == 1 and "« b »" in msgs[0] and "boum" in msgs[0]
    calls.clear()
    p.set_doc_setting("hat", True)
    assert calls == [] and p.doc.settings.hat and n_hist(p) == 1
    monkeypatch.setattr(zigzag, "available", lambda: False)
    p.set_doc_setting("overlaps", False)
    assert p.doc.settings.overlaps and calls == [] and "pas disponible" in msgs[-1]


def test_undo_cancels_rotation_in_progress(atelier):
    p = atelier
    p.select([p.doc.page.objects[0]])
    p.rotate_selection(30)
    rot_drag(p, 20, release=False)
    assert p.view._rot is not None
    assert p.undo() and p.view._rot is None


def test_undo_to_saved_state_clears_dirty(atelier, tmp_path):
    p = atelier
    p.select([p.doc.page.objects[0]])
    p.rotate_selection(30)
    assert p.doc.dirty and p.save_project(str(tmp_path / "s.atelier")) and not p.doc.dirty
    p.rotate_selection(10)
    assert p.doc.dirty
    p.undo()
    assert not p.doc.dirty


def test_stitch_object_equality_is_identity(atelier):
    a, b = atelier.doc.page.objects
    assert a.clone() != a and a in [a] and b not in [a]


def test_section_header_toggles_with_enter(qtbot):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QLabel
    from ui.widgets.sidebar import SidebarSection
    sec = SidebarSection("x", "Fils", QLabel("corps"))
    qtbot.addWidget(sec)
    sec.set_open(True, animate=False)
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        was = sec.is_open
        sec.eventFilter(sec.header, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        assert sec.is_open != was


def test_zigzag_only_controls_are_disabled_without_the_engine(atelier, monkeypatch):
    from core.atelier import zigzag
    monkeypatch.setattr(zigzag, "available", lambda: False)
    atelier.set_doc_setting("connect_mm", 0.0)
    d = atelier.panels.document
    d.refresh()
    assert not any(w.isEnabled() for w in (d.fabric_box, d.overlaps, d.connect_check, d.connect_spin))
    assert "ZigZag" in d.fabric_box.toolTip()
    monkeypatch.setattr(zigzag, "available", lambda: True)
    d.refresh()
    assert d.fabric_box.isEnabled() and d.overlaps.isEnabled() and d.connect_check.isEnabled()
