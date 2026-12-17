"""Atelier : Entrée valide l'action en cours puis revient à l'outil Sélection (V) ; elle reste aux champs de saisie."""
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QPushButton

from tests.test_ui_atelier_lot5 import atelier, mouse, n_hist, rot_drag    # noqa: F401  (fixture `atelier` réutilisée)

PRESS, MOVE, RELEASE = QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease


def test_enter_commits_shape_being_drawn_and_returns_to_select(qtbot, atelier):
    p = atelier
    n = len(p.doc.page.objects)
    p.choose_tool("rect")
    mouse(p.view, PRESS, QPointF(-400, -400))
    mouse(p.view, MOVE, QPointF(-200, -300))                      # glissé en cours, bouton tenu
    assert p.view._shape is not None
    QTest.keyClick(p.view, Qt.Key.Key_Return)
    assert p.view._shape is None and p.view.tool == "select"
    qtbot.waitUntil(lambda: len(p.doc.page.objects) == n + 1 and not p._computing, timeout=10000)      # calculée en arrière-plan


def test_enter_commits_rotation_in_progress(atelier):
    p = atelier
    obj = p.doc.page.objects[0]
    p.select([obj])
    rot_drag(p, 40, release=False)
    assert obj.angle == 0 and n_hist(p) == 0
    p.confirm_action()
    assert obj.angle == pytest.approx(40.0) and n_hist(p) == 1 and p.view.tool == "select"


def test_enter_without_pending_action_just_returns_to_select(atelier):
    p = atelier
    h = n_hist(p)
    for tool in ("measure", "nodes", "hand", "rect"):
        p.choose_tool(tool)
        p.confirm_action()
        assert p.view.tool == "select"
    p.confirm_action()                                            # déjà sur V : rien ne change
    assert p.view.tool == "select" and n_hist(p) == h


def test_enter_commits_point_drag_in_node_tool(atelier):
    p = atelier
    obj = p.doc.page.objects[0]
    p.select([obj])
    p.choose_tool("nodes")
    ed = p.point_editor
    _k, idx, pts, _m, _r = ed._points(obj)
    x, y = pts[len(pts) // 2]
    mouse(p.view, PRESS, QPointF(x, y))
    mouse(p.view, MOVE, QPointF(x + 60, y + 60))
    assert ed.mode == "drag" and ed._started and n_hist(p) == 0
    p.confirm_action()
    assert n_hist(p) == 1 and p.view.tool == "select" and ed.mode is None


@pytest.mark.parametrize("make", [QDoubleSpinBox, QPushButton])
def test_enter_is_left_to_inputs_and_buttons(atelier, make, monkeypatch):
    p = atelier
    w = make(p)
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: w))
    p.choose_tool("measure")
    p.confirm_action()
    assert p.view.tool == "measure"


@pytest.mark.parametrize("key,mods", [(Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
                                      (Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)])
def test_enter_key_in_view_returns_to_select(atelier, key, mods):
    p = atelier
    p.choose_tool("measure")
    QTest.keyClick(p.view, key, mods)
    assert p.view.tool == ("measure" if mods == Qt.KeyboardModifier.ControlModifier else "select")      # Cmd+Entrée = envoi, pas validation
