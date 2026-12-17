"""Atelier L5a : outils de forme, barre flottante « Formes » et Objet › Pathfinder."""
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent

from core.atelier.digitize import PathSource
from ui.atelier.page import AtelierPage
from ui.atelier.shapebar import SizeDialog

NONE, ALT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.AltModifier


@pytest.fixture
def atelier(qtbot, ctx):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.resize(1100, 700)
    p.show()
    p.view.set_scale(1.5)               # 15 px par mm
    return p


def paths(p):
    return [o for o in p.doc.page.objects if isinstance(o.source, PathSource)]


def mouse(p, kind, mm, mods=NONE):
    pos = p.view.mapFromScene(QPointF(mm[0] * 10, mm[1] * 10))
    btn = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    ev = QMouseEvent(kind, QPointF(pos), QPointF(pos), btn, Qt.MouseButton.LeftButton, mods)
    {QEvent.Type.MouseButtonPress: p.view.mousePressEvent, QEvent.Type.MouseMove: p.view.mouseMoveEvent,
     QEvent.Type.MouseButtonRelease: p.view.mouseReleaseEvent}[kind](ev)


def drag(p, a, b, mods=NONE):
    mouse(p, QEvent.Type.MouseButtonPress, a, mods)
    mouse(p, QEvent.Type.MouseMove, b, mods)
    mouse(p, QEvent.Type.MouseButtonRelease, b, mods)


def n_hist(p):
    return len(p.history()._undo)


def wait_paths(qtbot, p, n):
    qtbot.waitUntil(lambda: len(paths(p)) == n and not p._computing, timeout=10000)


def test_drag_rectangle_adds_one_object_and_undo_removes_it(qtbot, atelier):
    p, h0 = atelier, n_hist(atelier)
    p.choose_tool("rect")
    drag(p, (0, 0), (20, 10))
    wait_paths(qtbot, p, 1)
    o = paths(p)[0]
    w, h = p.source_size(o)
    assert abs(w - 20) < 0.5 and abs(h - 10) < 0.5
    assert (o.dx, o.dy) == pytest.approx((100, 50), abs=1)
    assert o.source.params.kind == "fill" and o.source.closed == [True]
    assert o.name == "Rectangle 1" and p.selected() == [o]
    assert n_hist(p) == h0 + 1
    p.undo()
    assert not paths(p)


def test_alt_draws_from_centre(qtbot, atelier):
    p = atelier
    p.choose_tool("ellipse")
    drag(p, (0, 0), (10, 5), ALT)
    wait_paths(qtbot, p, 1)
    o = paths(p)[0]
    w, h = p.source_size(o)
    assert abs(w - 20) < 0.5 and abs(h - 10) < 0.5
    assert (o.dx, o.dy) == pytest.approx((0, 0), abs=1)


def test_line_is_open_running_stitch(qtbot, atelier):
    p = atelier
    p.choose_tool("line")
    drag(p, (0, 0), (20, 0))
    wait_paths(qtbot, p, 1)
    src = paths(p)[0].source
    assert src.params.kind == "run" and src.closed == [False]


def test_up_arrow_adds_a_side_while_dragging(qtbot, atelier):
    p = atelier
    p.choose_tool("polygon")
    mouse(p, QEvent.Type.MouseButtonPress, (0, 0))
    mouse(p, QEvent.Type.MouseMove, (20, 20))
    p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, NONE))
    mouse(p, QEvent.Type.MouseButtonRelease, (20, 20))
    wait_paths(qtbot, p, 1)
    assert len(paths(p)[0].source.subpaths[0]) == 6
    assert p.prefs["shape_count"] == 6 and p.shapebar.count.value() == 6


def test_escape_cancels_the_drag(qtbot, atelier):
    p = atelier
    p.choose_tool("rect")
    mouse(p, QEvent.Type.MouseButtonPress, (0, 0))
    mouse(p, QEvent.Type.MouseMove, (20, 10))
    p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, NONE))
    mouse(p, QEvent.Type.MouseButtonRelease, (20, 10))
    assert not paths(p) and not p._computing


def test_click_opens_exact_size_dialog(qtbot, atelier, monkeypatch):
    p, seen = atelier, []

    def fake_exec(self):
        seen.append(self.kind)
        self.w.setValue(30)
        self.h.setValue(15)
        return 1
    monkeypatch.setattr(SizeDialog, "exec", fake_exec)
    p.choose_tool("rect")
    mouse(p, QEvent.Type.MouseButtonPress, (5, 5))
    mouse(p, QEvent.Type.MouseButtonRelease, (5, 5))
    wait_paths(qtbot, p, 1)
    w, h = p.source_size(paths(p)[0])
    assert seen == ["rect"] and abs(w - 30) < 0.5 and abs(h - 15) < 0.5


def test_shape_bar_only_with_a_shape_tool(qtbot, atelier):
    p = atelier
    assert not p.shapebar.isVisible()
    p.choose_tool("star")
    qtbot.waitUntil(p.shapebar.isVisible)
    assert p.shapebar.inner.isVisibleTo(p.shapebar) and p.shapebar.count.isVisibleTo(p.shapebar)
    p.choose_tool("rect")
    assert not p.shapebar.inner.isVisibleTo(p.shapebar) and not p.shapebar.count.isVisibleTo(p.shapebar)
    p.choose_tool("select")
    qtbot.waitUntil(lambda: not p.shapebar.isVisible())


def test_shape_bar_sets_exact_size(qtbot, atelier):
    p = atelier
    p.choose_tool("rect")
    drag(p, (0, 0), (20, 10))
    wait_paths(qtbot, p, 1)
    assert p.shapebar.w.isVisibleTo(p.shapebar) and p.shapebar.w.value() == pytest.approx(20, abs=0.5)
    h0 = n_hist(p)
    p.shapebar.w.setValue(40)
    p.shapebar.w.editingFinished.emit()
    qtbot.waitUntil(lambda: abs(p.source_size(paths(p)[0])[0] - 40) < 0.5 and not p._computing, timeout=10000)
    assert abs(p.source_size(paths(p)[0])[1] - 10) < 0.5 and n_hist(p) == h0 + 1


def test_tool_shortcuts(atelier):
    p = atelier
    for name in ("rect", "ellipse", "line"):
        p.tool_shortcuts[name].activated.emit()
        assert p.view.tool == name


def two_rects(qtbot, p):
    p.add_shape("rect", 0, 0, 20, 20)
    wait_paths(qtbot, p, 1)
    p.add_shape("rect", 10, 10, 30, 30)
    wait_paths(qtbot, p, 2)
    p.select(paths(p))


def test_pathfinder_unite_and_command_state(qtbot, atelier):
    p = atelier
    two_rects(qtbot, p)
    h0 = n_hist(p)
    p.cmd.sync()
    assert p.cmd["pf_unite"].isEnabled() and p.cmd["pf_subtract"].isEnabled()
    p.cmd["pf_unite"].trigger()
    qtbot.waitUntil(lambda: len(paths(p)) == 1 and not p._computing, timeout=10000)
    o = paths(p)[0]
    w, h = p.source_size(o)
    assert abs(w - 30) < 0.5 and abs(h - 30) < 0.5 and n_hist(p) == h0 + 1
    p.undo()
    assert len(paths(p)) == 2
    p.select(paths(p)[:1])
    p.cmd.sync()
    assert not p.cmd["pf_unite"].isEnabled()


def test_pathfinder_subtract_keeps_first_sewn_and_empty_result_changes_nothing(qtbot, atelier):
    p = atelier
    two_rects(qtbot, p)
    p.pathfinder_subtract()
    qtbot.waitUntil(lambda: len(paths(p)) == 1 and not p._computing, timeout=10000)
    # carré 20 × 20 moins le carré qui le recouvre en partie : la boîte reste celle du premier
    assert p.source_size(paths(p)[0]) == pytest.approx((20, 20), abs=0.5)
    p.undo()
    msgs = []
    p.message.connect(msgs.append)
    p.add_shape("rect", 100, 100, 101, 101)
    wait_paths(qtbot, p, 3)
    p.select([paths(p)[0], paths(p)[2]])        # deux formes disjointes : intersection vide
    p.pathfinder_intersect()
    assert msgs and len(paths(p)) == 3
