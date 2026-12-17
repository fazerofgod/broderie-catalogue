"""L5a : objets tracés (PathSource), formes, SVG, fichier, historique, Pathfinder, recouture. Sans widgets."""
import copy
import json
import math

import pyembroidery as pe
import pytest

from core.atelier import docfile, pathfinder, shapes, zigzag
from core.atelier.digitize import DigitizeParams, PathSource
from core.atelier.digitize.params import OpenRing
from core.atelier.document import Page, StitchObject, new_doc
from core.atelier.history import snapshot
from core.atelier.scale import restitch, scale_source

needs_zigzag = pytest.mark.skipif(not zigzag.available(), reason="moteur ZigZag absent")


def _src(subs, closed=None, kind="fill"):
    return PathSource(subs, closed or [True] * len(subs), 0xFF0000, DigitizeParams(kind=kind))


def _bbox(subs):
    pts = [p for b in subs for cu in b for p in cu]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return max(xs) - min(xs), max(ys) - min(ys)


def _area(rings):
    """Aire pair-impair de contours disjoints ou imbriqués (somme signée par |aire|, trous en soustraction)."""
    tot = 0.0
    for i, r in enumerate(rings):
        a = abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(r, r[1:] + r[:1]))) / 2
        depth = sum(1 for j, o in enumerate(rings) if j != i and _inside(r[0], o))
        tot += -a if depth % 2 else a
    return tot


def _inside(p, ring):
    x, y, c = p[0], p[1], False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            c = not c
    return c


def test_shapes_geometry():
    assert _bbox(shapes.rect(20, 10)) == pytest.approx((20, 10))
    assert _bbox(shapes.ellipse(20, 10)) == pytest.approx((20, 10))
    assert len(shapes.polygon(20, 20, 6)[0]) == 6
    assert len(shapes.polygon(20, 20, 99)[0]) == 24 and len(shapes.polygon(20, 20, 1)[0]) == 3
    assert len(shapes.star(20, 20, 5)[0]) == 10
    lo, hi = shapes.star(20, 20, 5, inner=0.0)[0][1][0], shapes.star(20, 20, 5, inner=5.0)[0][1][0]
    assert math.hypot(*lo) == pytest.approx(10 * 0.10) and math.hypot(*hi) == pytest.approx(10 * 0.95)
    assert shapes.line(0, 0, 10, 0)[0][0][0] == (-5, 0)


def test_from_drag_alt_shift():
    subs, closed, c = shapes.from_drag("rect", 0, 0, 10, 4, False, False, 5, 0.5)
    assert _bbox(subs) == pytest.approx((10, 4)) and c == (5, 2) and closed == [True]
    subs, _, c = shapes.from_drag("rect", 0, 0, 10, 4, True, False, 5, 0.5)
    assert _bbox(subs) == pytest.approx((20, 8)) and c == (0, 0)
    subs, _, c = shapes.from_drag("ellipse", 0, 0, -10, 4, False, True, 5, 0.5)
    assert _bbox(subs) == pytest.approx((10, 10)) and c == pytest.approx((-5, 5))
    subs, closed, c = shapes.from_drag("line", 0, 0, 10, 3, False, True, 5, 0.5)
    (p0, _, _, p1), = subs[0]
    assert closed == [False] and p1[1] - p0[1] == pytest.approx(0, abs=1e-9)    # 45° le plus proche : horizontal


def test_svg_open_ring_has_no_z():
    line = _src(shapes.line(0, 0, 10, 0), [False], "run")
    assert isinstance(line.rings()[0], OpenRing) and len(line.rings()[0]) >= 2
    svg = zigzag.page_svg([([(0xFF0000, line.rings())], False, "run")])
    assert "Z" not in svg.split(' d="')[1].split('"')[0]
    box = _src(shapes.rect(10, 10))
    assert " Z" in zigzag.page_svg([([(0xFF0000, box.rings())], False, "")])


def test_object_group_places_path():
    o = StitchObject(pe.EmbPattern(), "p", dx=100, dy=0, source=_src(shapes.line(0, 0, 10, 0), [False], "run"))
    shp, _, tok = zigzag._object_group(o)
    xs = [x for _, rr in shp for r in rr for x, _ in r]
    assert isinstance(shp[0][1][0], OpenRing) and min(xs) == pytest.approx(5) and max(xs) == pytest.approx(15) and tok == "run"


def _doc_with_path():
    src = _src(shapes.ellipse(10, 6) + shapes.line(0, 0, 4, 4), [True, False], "satin")
    doc = new_doc("P")
    doc.pages = [Page("A", [StitchObject(pe.EmbPattern(), "p", source=src)])]
    return doc, src


def test_docfile_roundtrip_and_validation(tmp_path):
    doc, src = _doc_with_path()
    path = tmp_path / "p.atelier"
    docfile.save(doc, path)
    back = docfile.load(path).pages[0].objects[0].source
    assert back == src and isinstance(back.subpaths[0][0], tuple)
    d = json.loads(path.read_text())
    for fn in (lambda s: s["closed"].pop(), lambda s: s["subpaths"][0][0].pop(), lambda s: s["closed"].__setitem__(0, 1),
               lambda s: s["subpaths"][0][0][0].__setitem__(0, float("inf")), lambda s: s.update(rgb="x")):
        e = copy.deepcopy(d)
        fn(e["pages"][0]["objects"][0]["source"])
        bad = tmp_path / "bad.atelier"
        bad.write_text(json.dumps(e))
        with pytest.raises(docfile.DocFileError):
            docfile.load(bad)


def test_history_snapshot_equality():
    doc, _ = _doc_with_path()
    a, b = snapshot(doc), snapshot(doc)
    assert a.pages[0][1][0].source == b.pages[0][1][0].source


def _sq(x, y, s=10):
    return (_src(shapes.rect(s, s)), x, y)


def _res_area(r):
    return _area(r[0].rings(0.1))


def test_pathfinder_areas():
    a, b = _sq(0, 0), _sq(5, 5)
    assert _res_area(pathfinder.unite([a, b])) == pytest.approx(175, rel=1e-3)     # 100 + 100 - 25 (recouvrement 5×5)
    assert _res_area(pathfinder.intersect([a, b])) == pytest.approx(25, rel=1e-3)
    assert _res_area(pathfinder.subtract(a, [b])) == pytest.approx(75, rel=1e-3)
    assert _res_area(pathfinder.exclude([a, b])) == pytest.approx(150, rel=1e-3)
    assert pathfinder.intersect([a, _sq(50, 0)]) is None


def test_pathfinder_overlap_by_half():
    a, b = _sq(0, 0), _sq(5, 0)                       # deux carrés 10×10 décalés de 5 : recouvrement 5×10
    assert _res_area(pathfinder.unite([a, b])) == pytest.approx(150, rel=1e-3)
    assert _res_area(pathfinder.intersect([a, b])) == pytest.approx(50, rel=1e-3)
    assert _res_area(pathfinder.subtract(a, [b])) == pytest.approx(50, rel=1e-3)
    assert _res_area(pathfinder.exclude([a, b])) == pytest.approx(100, rel=1e-3)
    res, c = pathfinder.unite([a, b])
    assert c == pytest.approx((2.5, 0)) and res.rgb == 0xFF0000 and _bbox(res.subpaths) == pytest.approx((15, 10))


def test_scale_source_scales_control_points():
    s = scale_source(_src(shapes.rect(10, 10)), 2)
    assert _bbox(s.subpaths) == pytest.approx((20, 20))


def test_restitch_makes_stitches():
    o = StitchObject(pe.EmbPattern(), "p", source=_src(shapes.rect(10, 10)))
    restitch(o)
    assert any(s[2] & pe.COMMAND_MASK == pe.STITCH for s in o.pattern.stitches)
    o.source = _src(shapes.line(0, 0, 20, 0), [False], "run")
    restitch(o)
    assert any(s[2] & pe.COMMAND_MASK == pe.STITCH for s in o.pattern.stitches)


def test_restitch_internal_engine(monkeypatch):
    monkeypatch.setattr(zigzag, "available", lambda: False)
    o = StitchObject(pe.EmbPattern(), "p", source=_src(shapes.line(0, 0, 20, 0), [False], "run"))
    restitch(o)
    xs = [s[0] for s in o.pattern.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]
    assert xs and max(xs) - min(xs) == pytest.approx(200, abs=1)


@needs_zigzag
def test_convert_page_accepts_path():
    o = StitchObject(pe.EmbPattern(), "p", source=_src(shapes.rect(10, 10)))
    assert zigzag.convert_page([o]) is not None
