"""Atelier lot 10 : tuiles de point non disponibles, bandeau d'accumulation du fil, Transformation (référence, Appliquer, cadre), Document."""
import pytest

from core.atelier import scale, transform
from core.atelier.digitize import VectorSource
from core.atelier.digitize.params import DISPLAY_ONLY, DigitizeParams
from tests.test_ui_atelier_lot6 import atelier, commit, make_plain, make_vector, n_hist, needs_zigzag, two  # noqa: F401
from ui.atelier import commands, sections


def test_unavailable_tiles_disabled_with_reason_and_never_applied(two):
    p, pt = two, two.panels.points
    vec = p.doc.page.objects[1]
    p.select([vec])
    assert list(pt.tiles)[-len(DISPLAY_ONLY):] == list(DISPLAY_ONLY) and len(pt.tiles) == 13
    for k in DISPLAY_ONLY:
        assert not pt.tiles[k].isEnabled() and "Pas encore disponible" in pt.tiles[k].toolTip()
        p.set_point_kind(k)
        pt.tiles[k].click()
    assert vec.source.params.kind == "fill" and n_hist(p) == 0
    assert not set(DISPLAY_ONLY) & set(commands.KIND_ORDER) and not set(DISPLAY_ONLY) & set(commands.KIND_KEYS)


def test_pileup_banner_on_dense_object(two):
    p, pt = two, two.panels.points
    vec = p.doc.page.objects[1]
    p.select([vec])
    dense = make_plain(n=400)
    dense.pattern.stitches[:] = [(100 * (i % 2), 0, 0) for i in range(400)]      # 400 allers-retours de 10 mm sur la même ligne
    vec.pattern = dense.pattern
    pt.refresh()
    assert not pt.density_label.isHidden() and pt.density_label.text().startswith("ⓘ Le fil s'accumule sur ")
    assert pt.density_label.text().endswith(" mm²")


def test_origin_top_left_x_moves_bbox_left_edge(two):
    p, pr = two, two.panels.props
    obj = p.doc.page.objects[0]
    p.select([obj])
    pr.origin_btns[0].click()
    assert p.prefs["origin"] == 0
    assert pr.x_spin.value() == pytest.approx(transform.union_bounds([obj])[0] / 10, abs=0.06)
    commit(pr.x_spin, 7.0)
    x0, y0, _x1, _y1 = transform.union_bounds([obj])
    assert x0 / 10 == pytest.approx(7.0, abs=0.06)
    commit(pr.y_spin, -4.0)
    assert transform.union_bounds([obj])[1] / 10 == pytest.approx(-4.0, abs=0.06)


def test_resize_keeps_reference_point(two):
    p, pr = two, two.panels.props
    obj = p.doc.page.objects[0]
    p.select([obj])
    pr.origin_btns[0].click()
    x0, y0, x1, _y1 = transform.union_bounds([obj])
    commit(pr.width_spin, (x1 - x0) / 10 * 1.1)
    nx0, ny0, nx1, _ = transform.union_bounds([obj])
    assert nx1 - nx0 > x1 - x0 and nx0 == pytest.approx(x0, abs=1.0) and ny0 == pytest.approx(y0, abs=1.0)


def test_origin_is_persisted(qtbot, ctx):
    from ui.atelier.page import AtelierPage
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.panels.props.origin_btns[8].click()
    assert ctx.settings.get("atelier_origin") == 8
    q = AtelierPage(ctx=ctx)
    qtbot.addWidget(q)
    assert q.panels.props.origin_btns[8].isChecked()


def test_apply_button_rotates(two):
    p, pr = two, two.panels.props
    obj = p.doc.page.objects[0]
    p.select([obj])
    pr.rotate_spin.setValue(90)
    pr.apply_btn.click()
    assert obj.angle == pytest.approx(90) and pr.rotate_spin.value() == 0 and n_hist(p) == 1


def test_fit_to_frame_fits_and_centers(two):
    p, pr = two, two.panels.props
    p.set_hoop(40.0, 40.0)
    vec = p.doc.page.objects[1]
    p.select([vec])
    pr.fit_act.trigger()
    x0, y0, x1, y1 = transform.union_bounds([vec])
    assert -200 <= x0 and x1 <= 200 and -200 <= y0 and y1 <= 200
    assert (x1 - x0 == pytest.approx(360, abs=8)) and (x0 + x1) / 2 == pytest.approx(0, abs=2) and (y0 + y1) / 2 == pytest.approx(0, abs=2)
    pr.center_act.trigger()                                  # le menu propose aussi « Centrer dans le cadre »
    p.select([])
    pr.refresh()


@needs_zigzag
def test_min_stitch_and_over_sewn_settings_undo_and_opts(two, monkeypatch):
    p, d = two, two.panels.document
    calls = []
    monkeypatch.setattr(scale, "restitch", lambda o, opts: calls.append(opts))
    for o in p.doc.page.objects:
        o.source = VectorSource("", DigitizeParams(), [])
    assert d.min_spin.value() == 0.1 and not d.over_sewn.isChecked()
    d.min_spin.setValue(0.4)
    d.min_spin.editingFinished.emit()
    assert p.doc.settings.min_stitch_mm == 0.4 and calls[-1]["min_stitch_mm"] == 0.4
    d.over_sewn.setChecked(True)
    assert p.doc.settings.over_sewn is True and calls[-1]["over_sewn"] is True
    assert p.stitch_opts()["min_stitch_mm"] == 0.4 and p.stitch_opts()["over_sewn"] is True
    p.undo()
    assert p.doc.settings.over_sewn is False
    p.undo()
    assert p.doc.settings.min_stitch_mm is None
    assert "Aucun point plus court" in d.min_spin.toolTip() and "Sew over fill" in d.over_sewn.toolTip()
