"""Atelier lot 3 (sans Qt) : remplissage de contours, mise à l'échelle, regroupement des couleurs."""
import numpy as np
import pyembroidery as pe
from pyembroidery import EmbPattern, EmbThread

from core.atelier.colors import color_changes, merge_blocks, regroup
from core.atelier.digitize import DigitizeParams, LetteringSource, stitch_polygons
from core.atelier.document import Page, StitchObject, metrics
from core.atelier.scale import apply_scale, scale_pattern, size

P = DigitizeParams(fill_angle=0, underlay=False, outline=False, density_mm=0.4, pull_comp_mm=0.2)


def _pts(pat):
    return np.array([(s[0] / 10, s[1] / 10) for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH])


def _square(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_stitch_polygons_bounds_and_hole():
    pat = stitch_polygons([_square(0, 0, 20, 20), _square(7, 7, 13, 13)], P, 0xFF0000)
    pts = _pts(pat)
    assert abs((pts[:, 0].max() - pts[:, 0].min()) - 20) < 0.6           # centré, dans le contour (+ compensation)
    assert not ((np.abs(pts[:, 0]) < 2.5) & (np.abs(pts[:, 1]) < 2.5)).any()     # aucun point dans le trou
    assert pat.threadlist[0].color == 0xFF0000


def test_stitch_polygons_empty():
    import pytest
    with pytest.raises(ValueError):
        stitch_polygons([], P, 0)


def _lettering(k=1.0):
    ring = _square(-10 * k, -5 * k, 10 * k, 5 * k)
    src = LetteringSource("A", "x", 10 * k, "center", 0.0, 0xFF0000, P, [ring])
    return StitchObject(stitch_polygons(src.rings, P, 0xFF0000), "A", source=src)


def _rows(pat):
    """Écart médian entre rangées de points (mm) : la densité."""
    ys = np.unique(np.round(_pts(pat)[:, 1], 3))
    return float(np.median(np.diff(ys)))


def test_scale_source_regenerates_with_same_density():
    obj = _lettering()
    w0, h0 = size(obj)
    assert apply_scale(obj, 2.0) is False
    w1, h1 = size(obj)
    assert abs(w1 / w0 - 2) < 0.1 and abs(h1 / h0 - 2) < 0.1
    assert obj.source.height_mm == 20 and obj.scale == 2.0
    assert abs(_rows(obj.pattern) - 0.4) < 0.02                        # densité exacte, pas étirée


def test_scale_plain_splits_drops_and_clamps():
    pat = EmbPattern()
    for x in (0, 100, 200, 1000):                       # 0, 10, 20, 100 mm
        pat.add_stitch_absolute(pe.STITCH, x, 0)
    pat.add_stitch_absolute(pe.STITCH, 1001, 0)          # point de 0,1 mm : supprimé
    pat.add_stitch_absolute(pe.STITCH, 1200, 0)
    t = EmbThread()
    t.color = 0x00FF00
    pat.add_thread(t)
    out = scale_pattern(pat, 1.2)
    xs = [s[0] for s in out.stitches]
    assert all(b - a <= 121.0001 for a, b in zip(xs, xs[1:]))           # aucun point > 12,1 mm
    assert all(b - a >= 3 for a, b in zip(xs, xs[1:]))                  # aucun point < 0,3 mm
    assert xs[-1] == 1200 * 1.2 and xs[0] == 0
    obj = StitchObject(pat, "p")
    assert apply_scale(obj, 1.5) is True and obj.scale == 1.2          # bornée à +20 %
    assert abs(size(obj)[0] - 1200 * 1.2) < 1e-6
    assert apply_scale(obj, 1.0) is False                              # retour à l'original (depuis `base`)
    assert obj.scale == 1.0 and size(obj)[0] == 1200            # recalculé depuis l'original, sans dérive
    assert apply_scale(obj, 0.5) is True and obj.scale == 0.8


def _obj(*cols):
    """Objet à un bloc de 2 points par couleur."""
    pat = EmbPattern()
    for i, c in enumerate(cols):
        if i:
            pat.add_command(pe.COLOR_CHANGE)
        t = EmbThread()
        t.color = c
        pat.add_thread(t)
        pat.add_stitch_absolute(pe.STITCH, i * 10, 0)
        pat.add_stitch_absolute(pe.STITCH, i * 10 + 5, 0)
    pat.add_command(pe.END)
    return StitchObject(pat, "o")


def test_merge_blocks_only_adjacent():
    o = _obj(1, 1, 2, 1)
    assert merge_blocks(o) == 1
    assert [t.color for t in o.pattern.threadlist] == [1, 2, 1]          # le 1 non adjacent reste séparé
    assert sum(1 for s in o.pattern.stitches if s[2] & pe.COMMAND_MASK == pe.COLOR_CHANGE) == 2


def test_regroup_counts_and_order_untouched():
    a, b, c = _obj(1, 1), _obj(1, 2), _obj(1)
    page = Page("p", [a, b, c])
    before, after = regroup(page)
    assert (before, after) == (3, 2)                    # seul 1|1 de `a` est fusionné ; a, b, c gardent leur ordre
    assert page.objects == [a, b, c] and color_changes(page) == 2
    assert metrics(page)["color_changes"] == 2


# --- corrections QA ---------------------------------------------------------------------------------
from core.atelier.digitize import VectorSource, Region, vectorize
from core.atelier.document import set_thread
from core.atelier.scale import MIN_STITCH_MM


def _colors(obj):
    return [t.color for t in obj.pattern.threadlist]


def _vector():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (120, 120), "white")
    ImageDraw.Draw(im).rectangle([20, 20, 99, 99], fill="black")
    from core.atelier.digitize import stitch
    src = vectorize(im, DigitizeParams(width_mm=40, min_area_mm2=0.5))
    return StitchObject(stitch(src), "v", source=src)


def test_color_change_survives_scale_plain_vector_lettering():
    for obj, k in ((_plain_multi(), 1.1), (_vector(), 1.5), (_lettering(), 2.0)):
        set_thread(obj, 0, 0x123456)
        apply_scale(obj, k)
        assert _colors(obj)[0] == 0x123456, type(obj.source)
    assert obj.source.rgb == 0x123456                     # la source de lettrage suit


def _plain_multi():
    pat = EmbPattern()
    for j, c in enumerate((1, 1, 2)):
        if j:
            pat.add_command(pe.COLOR_CHANGE)
        t = EmbThread()
        t.color = c
        pat.add_thread(t)
        for i in range(5):
            pat.add_stitch_absolute(pe.STITCH, j * 100 + i * 20, 0)
    pat.add_command(pe.END)
    return StitchObject(pat, "m")


def test_regroup_then_scale_plain():
    obj = _plain_multi()
    apply_scale(obj, 1.1)                                  # base créée avec 3 blocs
    page = Page("p", [obj])
    regroup(page)
    assert _colors(obj) == [1, 2] and len(obj.base.threadlist) == 2
    apply_scale(obj, 1.2)
    assert _colors(obj) == [1, 2]


def test_scale_back_to_one_restores_base_and_colors():
    obj = _plain_multi()
    orig = [list(s) for s in obj.pattern.stitches]
    apply_scale(obj, 1.1)
    set_thread(obj, 1, 0xABCDEF)
    apply_scale(obj, 1.0)
    assert [list(s) for s in obj.pattern.stitches] == orig
    assert _colors(obj)[1] == 0xABCDEF


def test_short_last_stitch_kept_before_command():
    pat = EmbPattern()
    pat.add_stitch_absolute(pe.STITCH, 0, 0)
    pat.add_stitch_absolute(pe.STITCH, 100, 0)
    pat.add_stitch_absolute(pe.STITCH, 101, 0)          # court, suivi d'un changement de couleur
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_stitch_absolute(pe.STITCH, 200, 0)
    pat.add_stitch_absolute(pe.STITCH, 201, 0)          # court, suivi d'une fin
    pat.add_command(pe.END)
    out = scale_pattern(pat, 1.0)
    assert [s[0] for s in out.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH] == [0, 100, 101, 200, 201]
    assert MIN_STITCH_MM > 0.1


def test_regroup_skips_locked():
    a, b = _obj(1, 1), _obj(1, 1)
    a.locked = True
    page = Page("p", [a, b])
    regroup(page)
    assert len(a.pattern.threadlist) == 2 and len(b.pattern.threadlist) == 1
