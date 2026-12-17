"""Rotation / miroir globaux et ordres de couture (casquette, moins de changements)."""
import math

import pyembroidery as pe
import pytest

from core.atelier.document import Page, StitchObject, flatten
from core.atelier.transform import cap_order, center, fewest_changes, flip, rotate, scale_about, union_bounds


def _obj(name="a", x=0, y=0, w=100, h=50, color=0xFF0000, **kw):
    """Rectangle w x h (asymétrique : un point en plus) centré en (0,0), placé en (x, y)."""
    p = pe.EmbPattern()
    t = pe.EmbThread()
    t.color = color
    p.add_thread(t)
    for px, py in ((0, 0), (w, 0), (w, h), (0, h), (0, 0), (w / 3, h)):
        p.add_stitch_absolute(pe.STITCH, px - w / 2, py - h / 2)
    p.add_command(pe.END)
    return StitchObject(p, name, dx=x, dy=y, **kw)


def _pts(o):
    return [(s[0], s[1]) for s in o.transformed().stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]


def _same(a, b):
    assert len(a) == len(b)
    for (x, y), (u, v) in zip(a, b):
        assert x == pytest.approx(u, abs=1e-6) and y == pytest.approx(v, abs=1e-6)


def _scene():
    return [_obj("a", 100, 40, angle=30), _obj("b", -200, 70, mirror_x=True, angle=-50), _obj("c", 30, -90, mirror_y=True)]


def test_rotate_matches_points_rotated_about_pivot():
    objs = _scene()
    pivot = (12.0, -7.0)
    before = [_pts(o) for o in objs]
    rotate(objs, 37, pivot)
    a = math.radians(37)       # Y vers le bas : angle positif = sens horaire à l'écran
    for o, pts in zip(objs, before):
        exp = [(pivot[0] + (x - pivot[0]) * math.cos(a) - (y - pivot[1]) * math.sin(a),
                pivot[1] + (x - pivot[0]) * math.sin(a) + (y - pivot[1]) * math.cos(a)) for x, y in pts]
        _same(_pts(o), exp)


def test_rotate_default_pivot_normalises_and_skips_locked():
    objs = _scene()
    objs[2].locked = True
    c, locked_before = center(objs), (objs[2].dx, objs[2].dy, objs[2].angle)
    rotate(objs, 170)
    rotate(objs, 170)
    assert all(-180 < o.angle <= 180 for o in objs)
    assert (objs[2].dx, objs[2].dy, objs[2].angle) == locked_before
    rotate([_obj(angle=0)], 360)
    o = _obj(angle=170)
    rotate([o], 20, (0, 0))
    assert o.angle == pytest.approx(-170)


@pytest.mark.parametrize("axis", ["h", "v"])
def test_flip_matches_reflected_points(axis):
    objs = _scene()
    pivot = (25.0, 10.0)
    before = [_pts(o) for o in objs]
    flip(objs, axis, pivot)
    for o, pts in zip(objs, before):
        exp = [(2 * pivot[0] - x, y) if axis == "h" else (x, 2 * pivot[1] - y) for x, y in pts]
        _same(_pts(o), exp)
    flip(objs, axis, pivot)                      # deux miroirs = identité
    for o, pts in zip(objs, before):
        _same(_pts(o), pts)


def test_union_bounds_and_center():
    assert union_bounds([]) == (0, 0, 0, 0)
    objs = [_obj(x=0), _obj(x=300)]
    assert union_bounds(objs) == (-50, -25, 350, 25)
    assert center(objs) == (150, 0)


def test_cap_order_center_out_bottom_up_and_overlap_precedence():
    # trois objets séparés : le plus central et le plus bas d'abord
    a, b, c = _obj("a", -400, -300, 50, 50), _obj("b", 0, 0, 50, 50), _obj("c", 400, 300, 50, 50)
    assert [o.name for o in cap_order([a, b, c])][0] == "b"
    # un objet recouvert par un précédent reste après lui
    under, over = _obj("under", 0, 0), _obj("over", 10, 10)
    far = _obj("far", 0, 500)
    names = [o.name for o in cap_order([under, over, far])]
    assert names.index("under") < names.index("over")
    assert cap_order([]) == []


def test_cap_order_prefers_same_colour():
    # séparés, même distance au centre : le fil courant est gardé avant de changer
    r1, b1, r2 = (_obj("r1", -300, 0, 40, 40, 0xFF0000), _obj("b1", 0, 0, 40, 40, 0x0000FF),
                  _obj("r2", 300, 0, 40, 40, 0xFF0000))
    assert [o.name for o in cap_order([r1, b1, r2])] == ["b1", "r1", "r2"]


def test_fewest_changes_groups_free_colours_and_keeps_layering():
    far = lambda n, x, c: _obj(n, x, 0, 40, 40, c)
    r1, b1, r2, b2 = far("r1", 0, 0xFF0000), far("b1", 200, 0x0000FF), far("r2", 400, 0xFF0000), far("b2", 600, 0x0000FF)
    assert [o.name for o in fewest_changes([r1, b1, r2, b2])] == ["r1", "r2", "b1", "b2"]
    # r2 recouvre b1 : r2 reste après b1 ; le fil bleu en cours est fini (b2) avant de changer
    r2.dx = 200
    assert [o.name for o in fewest_changes([r1, b1, r2, b2])] == ["r1", "b1", "b2", "r2"]
    assert fewest_changes([r1, b1]) == [r1, b1]


def test_fewest_changes_is_a_permutation_and_new_list():
    objs = [_obj(str(i), i * 30, 0, 40, 40, (0xFF0000, 0x00FF00, 0x0000FF)[i % 3]) for i in range(7)]
    out = fewest_changes(objs)
    assert out is not objs and sorted(o.name for o in out) == sorted(o.name for o in objs)


def test_flatten_hat_uses_cap_order():
    a, b, c = (_obj("a", -400, 0, 40, 40, 0xFF0000), _obj("b", 0, 0, 40, 40, 0x0000FF),
               _obj("c", 400, 0, 40, 40, 0xFF0000))
    page = Page("p", [a, b, c])
    assert flatten(page).threadlist[0].color == 0xFF0000
    assert flatten(page, hat=True).threadlist[0].color == 0x0000FF     # b plus proche du centre
    assert [o.name for o in page.objects] == ["a", "b", "c"]                # liste inchangée


def test_scale_about_non_uniform_rotated_anchor_fixed():
    o = _obj(x=30, y=-20, angle=30, mirror_x=True)
    a, b = _obj("b", x=-100), _obj("c", x=5, locked=True)
    before, frozen = _pts(o), _pts(b)
    anchor = (10.0, 7.0)
    scale_about([o, a, b], 2.0, 0.5, anchor)
    _same(_pts(o), [(anchor[0] + (x - anchor[0]) * 2, anchor[1] + (y - anchor[1]) * 0.5) for x, y in before])
    _same(_pts(b), frozen)                              # verrouillé : intact
    assert o.source is None and o.scale == 1.0
    with pytest.raises(ValueError):
        scale_about([o], 0, 1, anchor)
