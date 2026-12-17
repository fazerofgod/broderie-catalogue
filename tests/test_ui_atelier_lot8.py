"""Atelier lot 8 : pivot cliqué et copie Alt (Rotation), Pipette, Mesure aimantée, échelle de groupe."""
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from core.atelier import transform, zigzag
from tests.test_ui_atelier_lot6 import make_plain, make_vector, n_hist
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage
from ui.atelier.sections import kind_of

needs_zigzag = pytest.mark.skipif(not zigzag.available(), reason="moteur ZigZag absent")
SHIFT, ALT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.NoModifier
PRESS, MOVE, RELEASE = QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease


@pytest.fixture
def atelier(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(1000, 800)
    p.show()
    page_mod.clipboard.clear()
    return p


def mouse(view, kind, pt, mods=NONE):
    pos = QPointF(view.mapFromScene(pt))
    btn = Qt.MouseButton.NoButton if kind == RELEASE else Qt.MouseButton.LeftButton
    ev = QMouseEvent(kind, pos, pos, btn, Qt.MouseButton.LeftButton if kind != PRESS else btn, mods)
    {PRESS: view.mousePressEvent, MOVE: view.mouseMoveEvent, RELEASE: view.mouseReleaseEvent}[kind](ev)


def click(view, pt, mods=NONE):
    mouse(view, PRESS, pt, mods)
    mouse(view, RELEASE, pt, mods)


def load(p, *objs):
    p.doc.page.objects += list(objs)
    p._reload()
    p.doc.dirty = False
    p.history().clear()


def at(obj):
    x0, y0, x1, y1 = obj.bounds()
    return QPointF((x0 + x1) / 2, (y0 + y1) / 2)


# --- Rotation : pivot cliqué, copie Alt ---------------------------------------------------------------
def test_click_sets_pivot_then_drag_rotates_around_it_and_resets(atelier):
    p = atelier
    a = make_plain(0xFF0000, "a")
    load(p, a)
    p.select([a])
    p.choose_tool("rotate")
    pv = QPointF(1000, 1000)
    click(p.view, pv)
    assert abs(p.view._pivot.x() - 1000) < 5 and abs(p.view._pivot.y() - 1000) < 5
    assert n_hist(p) == 0 and a.angle == 0
    p.view.grab()                                           # le badge « Pivot » se peint
    c = p.view._pivot
    mouse(p.view, PRESS, QPointF(c.x() + 400, c.y()))
    mouse(p.view, MOVE, QPointF(c.x(), c.y() + 400), SHIFT)     # Maj : exactement 90°
    mouse(p.view, RELEASE, QPointF(c.x(), c.y() + 400), SHIFT)
    assert n_hist(p) == 1 and a.angle == pytest.approx(90)
    assert (a.dx, a.dy) == pytest.approx((c.x() - (0 - c.y()), c.y() + (0 - c.x())), abs=1e-6)
    p.choose_tool("select")
    assert p.view._pivot is None
    p.choose_tool("rotate")
    click(p.view, pv)
    p.select([])
    assert p.view._pivot is None                            # changement de sélection


def test_alt_on_release_adds_rotated_copy_one_entry(atelier):
    p = atelier
    a = make_plain(0xFF0000, "a", dx=300.0)
    load(p, a)
    p.select([a])
    p.choose_tool("rotate")
    c = QPointF(*transform.center([a]))
    mouse(p.view, PRESS, QPointF(c.x() + 400, c.y()))
    mouse(p.view, MOVE, QPointF(c.x(), c.y() + 400), SHIFT)
    mouse(p.view, RELEASE, QPointF(c.x(), c.y() + 400), ALT)
    objs = p.doc.page.objects
    assert len(objs) == 2 and objs[0] is a and a.angle == 0 and a.dx == 300.0
    assert objs[1].angle == pytest.approx(90) and n_hist(p) == 1
    assert p.selected() == [objs[1]]
    p.undo()
    assert len(p.doc.page.objects) == 1 and p.doc.page.objects[0].angle == 0


# --- Pipette ------------------------------------------------------------------------------------------
def test_pipette_enabled_in_toolbar_with_shortcut(atelier):
    assert "pipette" in atelier.toolbar.buttons and "pipette" in atelier.tool_shortcuts
    atelier.choose_tool("pipette")
    assert atelier.view.tool == "pipette"


def col(o) -> int:
    return int(o.pattern.threadlist[0].color)


def test_pipette_thread_normal_shift_alt_single_undo(atelier):
    p = atelier
    a, b = make_plain(0xFF0000, "a"), make_plain(0x0000FF, "b", dx=1200.0)
    load(p, a, b)
    p.choose_tool("pipette")
    p.select([a])
    click(p.view, at(b))                                    # normal : a reçoit le fil de b
    assert col(a) == 0x0000FF and n_hist(p) == 1 and p.selected() == [a]
    p.undo()                                                # l'annulation recopie les objets : on les relit
    a, b = p.doc.page.objects
    assert col(a) == 0xFF0000
    p.select([a])
    click(p.view, at(b), SHIFT)                             # Maj : fil seul
    assert col(a) == 0x0000FF and n_hist(p) == 1
    p.undo()
    a, b = p.doc.page.objects
    p.select([a])
    click(p.view, at(b), ALT)                               # Option : b reçoit le fil de la sélection
    assert col(b) == 0xFF0000 and col(a) == 0xFF0000 and n_hist(p) == 1 and p.selected() == [a]
    p.undo()
    assert col(p.doc.page.objects[1]) == 0x0000FF


def test_pipette_without_selection_does_nothing_and_banner_explains(atelier):
    p = atelier
    a = make_plain(0xFF0000, "a")
    load(p, a)
    p.choose_tool("pipette")
    p.select([])
    got = []
    p.message.connect(got.append)
    click(p.view, at(a))
    assert n_hist(p) == 0 and got and "Sélectionnez d'abord" in got[0]
    assert "Sélectionnez d'abord" in p.hint.text


@needs_zigzag
def test_pipette_copies_kind_and_settings_unless_shift_one_undo(atelier):
    p = atelier
    a, b = make_vector(0xFF0000, "a"), make_vector(0x00AA00, "b", dx=1500.0)
    b.source.params.kind, b.source.params.stitch = "satin", {"density": 0.5}
    load(p, a, b)
    p.choose_tool("pipette")
    p.select([a])
    click(p.view, at(b), SHIFT)                             # fil seul : le type ne change pas
    assert kind_of(a) == "fill" and col(a) == 0x00AA00
    p.undo()
    a, b = p.doc.page.objects
    p.select([a])
    click(p.view, at(b))
    assert kind_of(a) == "satin" and a.source.params.stitch == {"density": 0.5} and n_hist(p) == 1 and col(a) == 0x00AA00
    p.undo()
    a, b = p.doc.page.objects
    assert kind_of(a) == "fill" and a.source.params.stitch == {} and col(a) == 0xFF0000
    p.select([a])
    click(p.view, at(b), ALT)                               # sens inverse : b reçoit le type de a
    assert kind_of(b) == "fill" and kind_of(a) == "fill" and n_hist(p) == 1 and col(b) == 0xFF0000
    p.undo()
    b = p.doc.page.objects[1]
    assert kind_of(b) == "satin" and b.source.params.stitch == {"density": 0.5}


# --- Mesure -------------------------------------------------------------------------------------------
def test_measure_snaps_to_box_corner_and_shows_dlh(atelier):
    p = atelier
    a = make_plain(0xFF0000, "a")
    load(p, a)
    x0, y0, x1, y1 = a.bounds()
    v = p.view
    p.choose_tool("measure")
    mouse(v, PRESS, QPointF(x1 + 3, y1 + 2))                # à moins de 6 px écran du coin bas droit
    assert v._measure[0] == QPointF(x1, y1) and v._snap[0] == "anchor"
    mouse(v, MOVE, QPointF(x0 - 3, y0 - 2))
    assert v._measure[1] == QPointF(x0, y0)
    d = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 / 10
    assert v.measure_text().startswith(f"D {d:.1f} mm · L {(x1 - x0) / 10:.1f} mm · H {(y1 - y0) / 10:.1f} mm")
    v.grab()                                                # poignées, encadré et badge se peignent
    mouse(v, MOVE, QPointF(x0 - 2, y0 + 40))               # même X que le bord gauche, Y libre : alignement
    assert v._snap[0] == "align" and v._measure[1].x() == x0 and v._snap[1]
    assert v._hover is not None and v._hover_label(a) == "a · fichier de points"
    mouse(v, MOVE, QPointF(x1 + 400, y1 + 400), SHIFT)      # Maj : multiple de 45°
    mouse(v, RELEASE, QPointF(0, 0))
    a_, b_ = v._measure
    assert abs(b_.x() - a_.x()) == pytest.approx(abs(b_.y() - a_.y()), abs=1e-6)


# --- Échelle de groupe --------------------------------------------------------------------------------
def test_group_scale_around_union_center_one_entry_and_undo(atelier):
    p = atelier
    a, b = make_plain(0xFF0000, "a"), make_plain(0x0000FF, "b", dx=1200.0, dy=300.0)
    load(p, a, b)
    p.select([a, b])
    props = p.panels.props
    assert props.width_spin.isEnabled() and props.height_spin.isEnabled()
    c0, (x0, y0, x1, y1) = transform.center([a, b]), transform.union_bounds([a, b])
    pos0 = [(o.dx, o.dy) for o in (a, b)]
    props.width_spin.setValue((x1 - x0) * 1.1 / 10)
    props.width_spin.editingFinished.emit()
    assert n_hist(p) == 1
    assert a.scale == pytest.approx(1.1) and b.scale == pytest.approx(1.1)
    nx0, ny0, nx1, ny1 = transform.union_bounds([a, b])
    assert (nx1 - nx0, ny1 - ny0) == pytest.approx(((x1 - x0) * 1.1, (y1 - y0) * 1.1), abs=4)
    assert transform.center([a, b]) == pytest.approx(c0, abs=3)
    p.undo()
    a, b = p.doc.page.objects
    assert a.scale == 1.0 and b.scale == 1.0 and [(o.dx, o.dy) for o in (a, b)] == pos0


def test_group_scale_refused_beyond_limit_changes_nothing(atelier):
    p = atelier
    a, b = make_plain(0xFF0000, "a"), make_plain(0x0000FF, "b", dx=1200.0)
    load(p, a, b)
    p.select([a, b])
    got = []
    p.message.connect(got.append)
    pos0, pts0 = [(o.dx, o.dy) for o in (a, b)], [o.pattern.stitches[:] for o in (a, b)]
    assert p.scale_group(1.5) is True
    assert n_hist(p) == 0 and a.scale == b.scale == 1.0 and [(o.dx, o.dy) for o in (a, b)] == pos0
    assert [o.pattern.stitches for o in (a, b)] == pts0 and got and "±20 %" in got[0]
    assert p.scale_group(1.1) is False and n_hist(p) == 1
