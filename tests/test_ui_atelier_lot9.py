"""Atelier lot 9 : recalcul en arrière-plan (runner, annulation, résultat périmé, erreur) et page brodée en un seul appel ZigZag."""
import threading

import pyembroidery as pe
import pytest

from core.atelier import scale, zigzag
from core.atelier.digitize import LetteringSource, VectorSource
from core.atelier.digitize.assemble import stitch_polygons
from core.atelier.digitize.params import DigitizeParams, Region
from core.atelier.document import Page, StitchObject, flatten
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage

needs_zigzag = pytest.mark.skipif(not zigzag.available(), reason="moteur ZigZag absent")
RING = [(0.0, 0.0), (14.0, 0.0), (14.0, 14.0), (0.0, 14.0)]


def vec(rgb=0xFF0000, name="v", dx=0.0, dy=0.0, ring=RING, **kw) -> StitchObject:
    params = DigitizeParams(**kw)
    src = LetteringSource("A", "Sans", 10.0, "left", 0.0, rgb, params, [ring])
    return StitchObject(stitch_polygons([ring], params, rgb), name, source=src, dx=dx, dy=dy)


@pytest.fixture
def atelier(qtbot, ctx):
    page_mod.clipboard.clear()
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.show()
    p.doc.page.objects.append(vec())
    p._reload()
    p.doc.dirty = False
    return p


def n_hist(p):
    return len(p.history()._undo)


def busy_log(p, monkeypatch):
    log = []
    real = p.statusbar.set_busy
    monkeypatch.setattr(p.statusbar, "set_busy", lambda on: (log.append(on), real(on)))
    return log


@needs_zigzag
def test_setting_is_applied_asynchronously_with_one_history_entry(qtbot, atelier, monkeypatch):
    p, o = atelier, atelier.doc.page.objects[0]
    gate, log, old = threading.Event(), busy_log(atelier, monkeypatch), o.pattern
    real = scale.restitch
    monkeypatch.setattr(scale, "restitch", lambda c, opts: (gate.wait(10), real(c, opts)))
    monkeypatch.setattr(zigzag, "available", lambda: True)
    p.set_doc_setting("connect_mm", 2.0)
    assert o.pattern is old and p.doc.settings.connect_mm == 0 and log == [True]      # rien d'appliqué, l'interface répond
    gate.set()
    qtbot.waitUntil(lambda: p.doc.settings.connect_mm == 2.0, timeout=15000)
    assert o.pattern is not old and log == [True, False] and n_hist(p) == 1
    assert p.undo() and p.doc.settings.connect_mm == 0 and o.pattern is not None and n_hist(p) == 0


def test_error_leaves_document_intact(qtbot, atelier, monkeypatch):
    p, o = atelier, atelier.doc.page.objects[0]
    msgs, log, old = [], busy_log(atelier, monkeypatch), o.pattern
    p.message.connect(msgs.append)

    def boom(c, opts):
        raise RuntimeError("boum")
    monkeypatch.setattr(scale, "restitch", boom)
    monkeypatch.setattr(zigzag, "available", lambda: True)
    p.set_doc_setting("fabric", "knit")
    qtbot.waitUntil(lambda: log == [True, False], timeout=15000)
    assert msgs and "boum" in msgs[0] and "« v »" in msgs[0]
    assert p.doc.settings.fabric == "standard" and o.pattern is old and n_hist(p) == 0 and not p.doc.dirty


def test_deleted_object_is_ignored(qtbot, atelier, monkeypatch):
    p, o = atelier, atelier.doc.page.objects[0]
    gate = threading.Event()
    real = scale.restitch
    monkeypatch.setattr(scale, "restitch", lambda c, opts: (gate.wait(10), real(c, opts)))
    assert p.set_scale(o, 2.0) is False
    p.select([o])
    p.delete_selected()
    gate.set()
    qtbot.wait(300)
    assert not p.doc.page.objects and o.scale == 1.0 and n_hist(p) == 1             # seule la suppression


def test_scale_and_group_scale_async(qtbot, atelier):
    p, o = atelier, atelier.doc.page.objects[0]
    p.set_scale(o, 2.0)
    qtbot.waitUntil(lambda: o.scale == 2.0, timeout=15000)
    assert o.source.height_mm == 20 and n_hist(p) == 1
    p.select([o])
    assert p.scale_group(0.5) is False
    qtbot.waitUntil(lambda: o.scale == 1.0, timeout=15000)
    assert n_hist(p) == 2 and p.undo() and p.doc.page.objects[0].scale == 2.0       # l'annulation recopie les objets


def test_without_runner_runs_synchronously(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    o = vec()
    p.doc.page.objects.append(o)
    p._reload()
    p.set_scale(o, 2.0)
    assert o.scale == 2.0 and n_hist(p) == 1


# --- convert_page ---------------------------------------------------------------------------------------
def _blocks(pat):
    out, cur = [], []
    for x, _y, c in pat.stitches:
        c &= pe.COMMAND_MASK
        if c == pe.COLOR_CHANGE:
            out.append(cur)
            cur = []
        elif c == pe.STITCH:
            cur.append(x)
    return out + [cur]


def test_convert_page_falls_back_on_unsupported_objects(monkeypatch):
    monkeypatch.setattr(zigzag, "available", lambda: True)
    plain = StitchObject(vec().pattern, "plain")
    assert zigzag.convert_page([vec(), plain]) is None                          # fichier de points : appel par objet
    assert zigzag.convert_page([_rotated()]) is None
    assert zigzag.convert_page([]) is None


def _rotated():
    o = vec()
    o.angle = 30.0
    return o


@needs_zigzag
def test_convert_page_respects_sewing_order_and_position():
    a, b = vec(0xFF0000, "a", dx=-150.0), vec(0x0000FF, "b", dx=150.0)
    for objs, order in (([a, b], [0xFF0000, 0x0000FF]), ([b, a], [0x0000FF, 0xFF0000])):
        pat = zigzag.convert_page(objs)
        assert [t.color for t in pat.threadlist] == order
        first, second = _blocks(pat)
        assert (max(first) < min(second)) == (objs[0] is a)                      # blocs dans l'ordre du SVG, à leur place
    assert -250 < min(_blocks(zigzag.convert_page([a, b]))[0]) < -150 and flatten(Page("p", [a, b])).threadlist[0].color == 0xFF0000


@needs_zigzag
def test_convert_page_overlaps_and_user_colors_and_flatten_opts():
    a, b = vec(0xFF0000, "a"), vec(0x0000FF, "b", dx=60.0, dy=40.0)
    n = lambda pat: pat.count_stitch_commands(pe.STITCH)  # noqa: E731
    cut = zigzag.convert_page([a, b], {"overlaps": True})
    kept = zigzag.convert_page([a, b], {"overlaps": False})
    assert n(cut) < n(kept)                                                       # le chevauchement est supprimé entre objets
    a.pattern.threadlist[0].color = 0x00FF00                                      # fil choisi par l'utilisateur
    assert zigzag.convert_page([a, b], {})
    assert [t.color for t in zigzag.convert_page([a, b], {}).threadlist] == [0x00FF00, 0x0000FF]
    page = Page("p", [a, b])
    assert n(flatten(page, opts={"overlaps": True})) < n(flatten(page))           # l'export (opts) passe par convert_page
    c = StitchObject(vec().pattern, "plain")
    assert n(flatten(Page("p", [a, c]), opts={})) == n(flatten(Page("p", [a, c])))   # page mixte : appel par objet


# --- pipette et couleurs modifiées pendant le calcul ----------------------------------------------------
@needs_zigzag
def test_pipette_is_one_history_entry_with_runner(qtbot, atelier):
    p = atelier
    src = vec(0x00FF00, "src", dx=400.0, kind="satin")
    p.doc.page.objects.append(src)
    p._reload()
    dst = p.doc.page.objects[0]
    p.select([dst])
    p.pick_attributes(src)
    qtbot.waitUntil(lambda: p.doc.page.objects[0].source.params.kind == "satin", timeout=15000)
    qtbot.wait(100)
    assert n_hist(p) == 1 and p.doc.page.objects[0].pattern.threadlist[0].color == 0x00FF00
    assert p.undo()
    o = p.doc.page.objects[0]
    assert o.source.params.kind == "fill" and o.pattern.threadlist[0].color == 0xFF0000 and n_hist(p) == 0


def test_color_changed_during_compute_is_kept(qtbot, atelier, monkeypatch):
    p, o = atelier, atelier.doc.page.objects[0]
    gate = threading.Event()
    real = scale.restitch
    monkeypatch.setattr(scale, "restitch", lambda c, opts: (gate.wait(10), real(c, opts)))
    p.set_scale(o, 2.0)
    p.change_color(o, 0, 0x123456)                    # pendant le calcul
    gate.set()
    qtbot.waitUntil(lambda: o.scale == 2.0, timeout=15000)
    assert o.pattern.threadlist[0].color == 0x123456 and o.source.rgb == 0x123456


@needs_zigzag
def test_second_recompute_is_refused_while_one_runs_and_nothing_is_lost(qtbot, atelier, monkeypatch):
    p, o = atelier, atelier.doc.page.objects[0]
    gate, msgs = threading.Event(), []
    p.message.connect(msgs.append)
    real = scale.restitch
    monkeypatch.setattr(scale, "restitch", lambda c, opts: (gate.wait(10), real(c, opts)))
    monkeypatch.setattr(zigzag, "available", lambda: True)
    p.set_doc_setting("connect_mm", 2.0)
    p.set_scale(o, 2.0)                                # refusé avec un message
    assert any("Calcul en cours" in m for m in msgs)
    gate.set()
    qtbot.waitUntil(lambda: p.doc.settings.connect_mm == 2.0, timeout=15000)
    assert o.scale == 1.0 and n_hist(p) == 1
    p.set_scale(o, 2.0)                                # le calcul est fini : accepté
    qtbot.waitUntil(lambda: o.scale == 2.0, timeout=15000)


def test_result_is_reported_when_document_changed(qtbot, atelier, monkeypatch):
    p, o = atelier, atelier.doc.page.objects[0]
    gate, msgs, log = threading.Event(), [], busy_log(atelier, monkeypatch)
    p.message.connect(msgs.append)
    real = scale.restitch
    monkeypatch.setattr(scale, "restitch", lambda c, opts: (gate.wait(10), real(c, opts)))
    p.set_scale(o, 2.0)
    p.select([o])
    p.delete_selected()
    gate.set()
    qtbot.waitUntil(lambda: log == [True, False], timeout=15000)
    assert any("a changé pendant le calcul" in m for m in msgs)


def test_empty_vector_object_is_ignored_by_convert_page(monkeypatch):
    monkeypatch.setattr(zigzag, "available", lambda: True)
    empty = vec(name="vide")
    empty.source.rings = []
    assert zigzag.convert_page([empty]) is None
    if zigzag.available() and zigzag._binary():
        pat = zigzag.convert_page([empty, vec(0x0000FF, "b")])
        assert [t.color for t in pat.threadlist] == [0x0000FF]
