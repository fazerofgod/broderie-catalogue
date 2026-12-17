"""Atelier : mises à jour regroupées, points partagés avec l'historique, items réutilisés."""
import pyembroidery as pe
import pytest

from core.atelier import edit
from core.atelier.document import StitchObject
from ui.atelier.page import AtelierPage


def _obj(name, x=0.0):
    p = pe.EmbPattern()
    for pt in ((0, 0), (100, 0), (100, 100)):
        p.add_stitch_absolute(pe.STITCH, pt[0] + x, pt[1])
    return StitchObject(p, name)


@pytest.fixture
def page(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(900, 600)
    p.show()
    p.doc.page.objects += [_obj("a"), _obj("b", 500)]
    p._reload()
    return p


def test_selection_updates_are_coalesced_during_a_drag(page):
    page.view._gesture = True                               # rectangle de sélection en cours
    assert "6" in page.toolbar.count_label.text()           # rien de sélectionné : points de la page
    page.view.stitch_items()[0].setSelected(True)
    assert page._sel_timer.isActive() and "6" in page.toolbar.count_label.text()      # pas encore répercuté
    page.view._gesture = False
    page.flush()
    assert not page._sel_timer.isActive() and "3" in page.toolbar.count_label.text()


def test_point_edit_works_on_its_own_copy_and_undo_restores(page):
    obj = page.doc.page.objects[0]
    before = obj.pattern.stitches
    page.point_editor._begin(page.view, obj)
    assert obj.pattern.stitches is not before and obj.pattern.stitches == before     # copie, pas l'original
    edit.move(obj.pattern, {0}, 5, 5)
    page.point_editor._commit(obj, "Déplacement de points")
    assert before[0][:2] == [0, 0] and obj.pattern.stitches[0][:2] == [5, 5]
    assert page.undo()
    assert page.doc.page.objects[0].pattern.stitches[0][:2] == [0, 0]


def test_rebuild_reuses_items_of_unchanged_objects(page):
    a, b = page.doc.page.objects
    ia, ib = page.view.item_for(a), page.view.item_for(b)
    b.dx = 300.0
    page._reload()
    assert page.view.item_for(a) is ia and page.view.item_for(b) is ib
    assert ib.sceneBoundingRect().left() > 700 and not ia.stale()


def test_out_of_hoop_flag_follows_item_box(page):
    a = page.doc.page.objects[0]
    assert not page.view.item_for(a).out
    a.dx = 5000.0
    page.touch(a)
    assert page.view.item_for(a).out


def test_point_drag_does_not_refresh_item_per_move_but_once_on_release(page, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from ui.atelier.items import StitchItem
    obj = page.doc.page.objects[0]
    page.select([obj])
    page.choose_tool("nodes")
    page.view.set_scale(1.5)
    view, ed = page.view, page.point_editor
    calls = []
    real = StitchItem.refresh
    monkeypatch.setattr(StitchItem, "refresh", lambda self: (calls.append(1), real(self))[1])

    def ev(kind, pos):
        btn = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        return QMouseEvent(kind, QPointF(pos), QPointF(pos), btn, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    start = view.mapFromScene(QPointF(*edit.global_points(obj, [edit.stitch_indices(obj.pattern)[1]])[0]))
    view.mousePressEvent(ev(QEvent.Type.MouseButtonPress, start))
    for k in range(1, 8):
        view.mouseMoveEvent(ev(QEvent.Type.MouseMove, start + type(start)(3 * k, 0)))
        view.viewport().repaint()                           # le rendu de l'aperçu ne recalcule pas l'item
    assert calls == []
    view.mouseReleaseEvent(ev(QEvent.Type.MouseButtonRelease, start + type(start)(21, 0)))
    assert len(calls) == 1 and page.doc.dirty


def test_perf_is_a_noop_when_disabled():
    from contextlib import nullcontext
    from ui.atelier import perf
    assert not perf.ENABLED                                 # ATELIER_PERF non défini dans les tests
    assert isinstance(perf.action("x"), nullcontext) and isinstance(perf.step("y"), nullcontext)

    def f():
        return 1
    assert perf.timed("z")(f) is f


def test_perf_enabled_logs_one_line_per_action(monkeypatch, capsys, tmp_path):
    from core import paths
    from ui.atelier import perf
    monkeypatch.setattr(perf, "ENABLED", True)
    monkeypatch.setattr(paths, "logs_dir", lambda: tmp_path)
    with perf.action("demo"):
        with perf.step("a"):
            pass
        with perf.action("inner"):                          # imbriquée : simple étape
            pass
    line = capsys.readouterr().err.strip()
    assert line.startswith("atelier-perf action=demo total_ms=") and "objects=0 stitches=0 steps=" in line and "a:" in line and "inner:" in line
    assert (tmp_path / "atelier-perf.log").read_text().strip() == line
