"""Atelier lot 4B : édition des points (outil « nodes ») et « Envoyer vers la machine » (sans réseau)."""
import os

import pyembroidery as pe
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent

from core.atelier import edit
from core.atelier.digitize import LetteringSource
from tests.test_ui_atelier import make_pes
from ui import dialogs
from ui.atelier import library
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage

SHIFT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier


@pytest.fixture
def atelier(qtbot, ctx, tmp_path):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.resize(1100, 700)
    p.show()
    p.open_path(make_pes(tmp_path / "a.pes"))
    p.select(p.doc.page.objects)
    p.choose_tool("nodes")
    p.view.set_scale(1.5)
    return p


def mouse(view, kind, pos, mods=NONE, buttons=Qt.MouseButton.LeftButton):
    btn = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    ev = QMouseEvent(kind, QPointF(pos), QPointF(pos), btn, buttons, mods)
    {QEvent.Type.MouseButtonPress: view.mousePressEvent, QEvent.Type.MouseMove: view.mouseMoveEvent,
     QEvent.Type.MouseButtonRelease: view.mouseReleaseEvent, QEvent.Type.MouseButtonDblClick: view.mouseDoubleClickEvent}[kind](ev)


def drag(view, a, b, mods=NONE):
    mouse(view, QEvent.Type.MouseButtonPress, a, mods)
    mouse(view, QEvent.Type.MouseMove, b, mods)
    mouse(view, QEvent.Type.MouseButtonRelease, b, mods)


def key(view, k, mods=NONE):
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mods))


def handle(atelier, rank):
    """Position viewport du point cousu n° rang, et son indice dans obj.pattern.stitches."""
    obj = atelier.doc.page.objects[0]
    i = edit.stitch_indices(obj.pattern)[rank]
    return atelier.view.mapFromScene(QPointF(*edit.global_points(obj, [i])[0])), i


def n_cmds(obj):
    return sum(1 for s in obj.pattern.stitches if s[2] & pe.COMMAND_MASK != pe.STITCH)


def test_drag_point_moves_it_marks_dirty_and_undo(atelier):
    v, obj, ed = atelier.view, atelier.doc.page.objects[0], atelier.point_editor
    pos, i = handle(atelier, 3)
    atelier.doc.dirty = False
    before = list(obj.pattern.stitches[i][:2])
    drag(v, pos, pos + type(pos)(30, 0))
    assert ed.sel == {i} and atelier.doc.dirty
    assert obj.pattern.stitches[i][0] == pytest.approx(before[0] + 30 / 1.5, abs=0.5) and obj.pattern.stitches[i][1] == before[1]
    atelier.view.grab()                                          # rendu des poignées
    atelier.undo()                                               # objets recréés par la restauration
    assert atelier.doc.page.objects[0].pattern.stitches[i][:2] == before and ed.sel == set()


def test_click_without_moving_changes_nothing(atelier):
    obj = atelier.doc.page.objects[0]
    pos, i = handle(atelier, 2)
    atelier.doc.dirty = False
    drag(atelier.view, pos, pos)
    assert not atelier.doc.dirty and atelier.point_editor.sel == {i} and not atelier.history().can_undo()


def test_drag_follows_rotation_and_mirror(atelier):
    obj = atelier.doc.page.objects[0]
    obj.angle, obj.mirror_x = 40.0, True
    atelier.touch(obj)
    pos, i = handle(atelier, 5)
    g0 = edit.global_points(obj, [i])[0]
    drag(atelier.view, pos, pos + type(pos)(24, 15))
    g1 = edit.global_points(obj, [i])[0]
    assert (g1[0] - g0[0], g1[1] - g0[1]) == pytest.approx((16.0, 10.0), abs=1.0)


def test_shift_click_and_lasso_select_points(atelier):
    v, ed = atelier.view, atelier.point_editor
    (p1, i1), (p2, i2) = handle(atelier, 1), handle(atelier, 2)
    mouse(v, QEvent.Type.MouseButtonPress, p1)
    mouse(v, QEvent.Type.MouseButtonRelease, p1)
    mouse(v, QEvent.Type.MouseButtonPress, p2, SHIFT)
    mouse(v, QEvent.Type.MouseButtonRelease, p2, SHIFT)
    assert ed.sel == {i1, i2}
    mouse(v, QEvent.Type.MouseButtonPress, p2, SHIFT)           # Maj sur un point sélectionné : le retire
    mouse(v, QEvent.Type.MouseButtonRelease, p2, SHIFT)
    assert ed.sel == {i1}
    a, b = v.mapFromScene(-400, -400), v.mapFromScene(400, 1000)    # lasso sur tout l'objet (ni poignée au départ)
    drag(v, a, b)
    obj = atelier.doc.page.objects[0]
    assert ed.sel == set(edit.stitch_indices(obj.pattern))
    v.grab()


def test_arrows_nudge_01_and_1mm_and_delete_and_escape(atelier):
    v, obj, ed = atelier.view, atelier.doc.page.objects[0], atelier.point_editor
    pos, i = handle(atelier, 4)
    drag(v, pos, pos)
    g = edit.global_points(obj, [i])[0]
    key(v, Qt.Key.Key_Right)
    assert edit.global_points(obj, [i])[0] == pytest.approx((g[0] + 1, g[1]))      # 0,1 mm
    key(v, Qt.Key.Key_Down, SHIFT)
    assert edit.global_points(obj, [i])[0] == pytest.approx((g[0] + 1, g[1] + 10))  # 1 mm
    total, cmds = len(edit.stitch_indices(obj.pattern)), n_cmds(obj)
    key(v, Qt.Key.Key_Delete)
    assert len(edit.stitch_indices(obj.pattern)) == total - 1 and n_cmds(obj) == cmds and ed.sel == set()
    key(v, Qt.Key.Key_Backspace)                                 # rien de sélectionné : l'objet reste
    assert atelier.doc.page.objects == [obj]
    atelier.undo()
    assert len(edit.stitch_indices(atelier.doc.page.objects[0].pattern)) == total
    key(v, Qt.Key.Key_Escape)
    assert v.tool == "select" and atelier.toolbar.buttons["select"].isChecked()


def test_double_click_inserts_point_on_segment(atelier):
    v, obj = atelier.view, atelier.doc.page.objects[0]
    n = len(edit.stitch_indices(obj.pattern))
    (p0, _), (p1, _) = handle(atelier, 0), handle(atelier, 1)
    mid = (p0 + p1) / 2
    mouse(v, QEvent.Type.MouseButtonDblClick, mid)
    assert len(edit.stitch_indices(obj.pattern)) == n + 1
    assert len(atelier.point_editor.sel) == 1
    far = v.mapFromScene(-3000, 3000)
    mouse(v, QEvent.Type.MouseButtonDblClick, far)               # loin de tout segment : rien
    assert len(edit.stitch_indices(obj.pattern)) == n + 1


def test_source_confirmation_detaches_and_undo_restores(atelier, monkeypatch):
    obj = atelier.doc.page.objects[0]
    src = LetteringSource.__new__(LetteringSource)
    obj.source, obj.scale = src, 1.3
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a) or False)
    pos, i = handle(atelier, 2)
    before = list(obj.pattern.stitches[i][:2])
    drag(atelier.view, pos, pos + type(pos)(20, 0))
    assert len(asked) == 1 and obj.source is src and obj.pattern.stitches[i][:2] == before   # refusé : rien ne change
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a) or True)
    pos, i = handle(atelier, 2)
    drag(atelier.view, pos, pos + type(pos)(20, 0))
    assert obj.source is None and obj.scale == 1.0 and obj.pattern.stitches[i][:2] != before
    atelier.undo()
    obj = atelier.doc.page.objects[0]
    assert isinstance(obj.source, LetteringSource) and obj.scale == 1.3 and obj.pattern.stitches[i][:2] == before


def test_edit_resets_3d_cache_and_stops_simulation(atelier):
    atelier.set_view_mode("thread")
    v, obj = atelier.view, atelier.doc.page.objects[0]
    v.grab()
    it = v.item_for(obj)
    assert it._pic is not None
    atelier.timeline.next_btn.click()
    assert atelier.timeline.active
    pos, i = handle(atelier, 3)
    drag(v, pos, pos + type(pos)(30, 0))
    assert it._pic is None and not atelier.timeline.active


def test_other_object_click_switches_selection_and_locked_has_no_handles(atelier):
    from core.atelier.document import StitchObject, _copy
    obj = atelier.doc.page.objects[0]
    atelier.doc.page.objects.append(StitchObject(_copy(obj.pattern), "b", dx=1500))
    atelier._reload()
    atelier.select([obj])
    obj.locked = True
    assert atelier.point_editor.target() is None
    obj.locked = False
    assert atelier.point_editor.target() is obj


# --- envoyer à la machine -----------------------------------------------------------------------------------
@pytest.fixture
def lib(ctx, tmp_path, monkeypatch):
    folder = tmp_path / "bib"
    folder.mkdir()
    ctx.folders.add(str(folder))
    ctx.settings.set(library.KEY_SAVE_DIR, str(folder))
    monkeypatch.setattr(library, "_index_then_tag", lambda ctx, path, tags, say, retry, on_done=None: on_done([4242]))
    return folder


def test_send_button_disabled_when_empty(qtbot, ctx, tmp_path):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.show()
    assert not p.cmd["send"].isEnabled()
    p.open_path(make_pes(tmp_path / "a.pes"))
    assert p.cmd["send"].isEnabled() and p.cmd["send"].shortcut().toString() == "Ctrl+Return"


def test_bernina_send_saves_exp_and_requests_send(atelier, lib):
    got = []
    atelier.send_requested.connect(got.append)
    atelier.doc.dirty = True
    atelier.cmd["send"].trigger()
    assert got == [[4242]]
    files = os.listdir(lib)
    # l'envoi Bernina écrit le trio EXP + INF + BMP (couleurs pour la machine)
    assert sorted(f.rsplit(".", 1)[1].lower() for f in files) == ["bmp", "exp", "inf"] and not atelier.doc.dirty
    atelier.cmd["send"].trigger()                               # jamais d'écrasement : second fichier
    assert len(os.listdir(lib)) == 6                     # deux trios


def test_bernina_send_outside_source_folder_says_so(atelier, lib, tmp_path, ctx, monkeypatch):
    other = tmp_path / "ailleurs"
    ctx.settings.set(library.KEY_SAVE_DIR, str(other))
    seen, got = [], []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a))
    atelier.send_requested.connect(got.append)
    atelier.send_to_machine()
    assert got == [] and seen and "dossiers sources" in seen[0][2] and os.listdir(other)


def test_unindexed_file_gives_clear_message(atelier, lib, monkeypatch):
    monkeypatch.setattr(library, "_index_then_tag", lambda ctx, path, tags, say, retry, on_done=None: on_done([]))
    msgs, got = [], []
    atelier.message.connect(msgs.append)
    atelier.send_requested.connect(got.append)
    atelier.send_to_machine()
    assert got == [] and msgs and "pas encore dans la bibliothèque" in msgs[-1]


def test_other_machine_exports_to_chosen_folder(atelier, ctx, tmp_path, monkeypatch):
    ctx.settings.set("machine_format", "pes")
    usb = tmp_path / "usb"
    usb.mkdir()
    monkeypatch.setattr(dialogs, "pick_dir", lambda *a, **k: str(usb))
    monkeypatch.setattr(page_mod.AtelierPage, "_is_bernina", lambda self: False)
    msgs = []
    atelier.message.connect(msgs.append)
    atelier.send_to_machine()
    atelier.send_to_machine()
    names = sorted(os.listdir(usb))
    assert len(names) == 2 and all(n.endswith(".pes") for n in names) and "Exporté" in msgs[-1]
    monkeypatch.setattr(dialogs, "pick_dir", lambda *a, **k: None)      # annulé : rien de plus
    atelier.send_to_machine()
    assert len(os.listdir(usb)) == 2


def test_main_window_routes_send_and_shortcut(qtbot, ctx, tmp_path, monkeypatch):
    from ui.main_window import MainWindow
    from ui.state import SCOPE_ATELIER
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    w.atelier.open_path(make_pes(tmp_path / "a.pes"))
    w.state.set_scope(SCOPE_ATELIER)
    send = w.atelier.cmd["send"]                                  # menu Fichier de l'Atelier : « Envoyer vers la machine… », ⌘↩
    assert send.isEnabled() and send.shortcut().toString() == "Ctrl+Return"      # actif sur une page non vide
    calls, opened = [], []
    monkeypatch.setattr(w.atelier, "send_to_machine", lambda: calls.append(1))
    send.trigger()
    assert calls == [1]
    monkeypatch.setattr(w, "open_send", lambda ids=None: opened.append(ids))
    w.atelier.send_requested.disconnect()
    w.atelier.send_requested.connect(lambda ids: w.open_send(ids))
    w.atelier.send_requested.emit([7])
    assert opened == [[7]]


def test_translation_only_keeps_paths_and_follows_in_scene(atelier):
    obj = atelier.doc.page.objects[0]
    it = atelier.view.item_for(obj)
    paths, r0 = it._paths, it.sceneBoundingRect()
    obj.dx += 200
    obj.dy -= 50
    atelier.touch(obj)
    assert it._paths is paths                                    # tracé non reconstruit : seule la position de l'item change
    assert it.pos() == QPointF(obj.dx, obj.dy)
    assert it.sceneBoundingRect().left() == pytest.approx(r0.left() + 200) and it.sceneBoundingRect().top() == pytest.approx(r0.top() - 50)


def test_point_editor_edits_right_stitch_after_move(atelier):
    obj = atelier.doc.page.objects[0]
    obj.dx += 120
    atelier.touch(obj)
    pos, i = handle(atelier, 3)
    g0 = edit.global_points(obj, [i])[0]
    drag(atelier.view, pos, pos + type(pos)(24, 15))
    g1 = edit.global_points(obj, [i])[0]
    assert (g1[0] - g0[0], g1[1] - g0[1]) == pytest.approx((16.0, 10.0), abs=1.0)


def test_refresh_mid_drag_does_not_hide_final_points(atelier):
    """Un rafraîchissement pendant le glissé (modification en place) ne doit pas faire croire à l'item ni au cache de densité que rien n'a changé."""
    from core.atelier.document import cached_pileup
    v, obj = atelier.view, atelier.doc.page.objects[0]
    item = v.item_for(obj) if hasattr(v, "item_for") else next(it for it in v.scene().items() if getattr(it, "obj", None) is obj)
    pos, i = handle(atelier, 3)
    mouse(v, QEvent.Type.MouseButtonPress, pos)
    mouse(v, QEvent.Type.MouseMove, pos + type(pos)(24, 15))
    item.refresh()
    fn = lambda o: object()                                    # noqa: E731 — valeur neuve à chaque vrai calcul
    stale_paths, stale_pile = item._paths, cached_pileup(obj, fn)
    mouse(v, QEvent.Type.MouseButtonRelease, pos + type(pos)(24, 15))
    assert item._paths is not stale_paths                      # tracé reconstruit au relâchement
    assert cached_pileup(obj, fn) is not stale_pile            # densité recalculée, pas lue dans le cache périmé
