"""Modèle de l'Atelier (sans Qt) : transformations, couleurs, aplatissement, pages, export."""
import pyembroidery as pe
import pytest

from core.atelier.document import (AtelierDoc, Page, StitchObject, color_runs, fits, flatten, metrics,
                                   new_doc, set_thread)
from core.atelier.io import EMB_FORMATS, export, open_path
from core.formats.exp import exp_to_pattern


def _pat(w=100, h=50, colors=(0xFF0000,), ox=0, oy=0):
    """Rectangles cousus w x h (0,1 mm) autour de (ox, oy), un par couleur, séparés par un changement de couleur."""
    p = pe.EmbPattern()
    for i, c in enumerate(colors):
        if i:
            p.add_command(pe.COLOR_CHANGE)
        t = pe.EmbThread()
        t.color = c
        p.add_thread(t)
        for x, y in ((0, 0), (w, 0), (w, h), (0, h), (0, 0)):
            p.add_stitch_absolute(pe.STITCH, ox + x - w / 2, oy + y - h / 2)
    p.add_command(pe.END)
    return p


def _obj(name="a", **kw):
    return StitchObject(_pat(**kw), name)


def _size(b):
    return b[2] - b[0], b[3] - b[1]


def test_transformed_rotate_translate_mirror():
    o = _obj()
    before = [list(s) for s in o.pattern.stitches]
    assert _size(o.bounds()) == pytest.approx((100, 50))
    o.angle = 90
    assert _size(o.bounds()) == pytest.approx((50, 100))
    o.angle, o.dx, o.dy = 0, 30, -20
    b = o.bounds()
    assert b[0] == pytest.approx(-20) and b[1] == pytest.approx(-45)
    assert [list(s) for s in o.pattern.stitches] == before      # original intact
    o.dx = o.dy = 0
    o.pattern.stitches[0][0] = 0                                  # asymétrie : le miroir doit changer la boîte
    x0 = o.bounds()[0]
    o.mirror_x = True
    assert o.bounds()[2] == pytest.approx(-x0)


def test_empty_bounds():
    assert StitchObject(pe.EmbPattern(), "v").bounds() == (0, 0, 0, 0)


def test_color_runs_breaks():
    p = pe.EmbPattern()
    p.add_stitch_absolute(pe.STITCH, 0, 0)
    p.add_stitch_absolute(pe.STITCH, 10, 0)
    p.add_stitch_absolute(pe.TRIM, 10, 0)
    p.add_stitch_absolute(pe.JUMP, 50, 0)
    p.add_stitch_absolute(pe.STITCH, 60, 0)
    p.add_stitch_absolute(pe.COLOR_CHANGE, 60, 0)
    p.add_stitch_absolute(pe.STITCH, 0, 5)
    p.add_stitch_absolute(pe.STITCH, 5, 5)
    t = pe.EmbThread()
    t.color = 0x112233
    p.add_thread(t)
    runs = color_runs(p)
    assert [c for c, _ in runs] == [0x112233, 0x808080]
    assert len(runs[0][1]) == 2 and len(runs[1][1]) == 1
    assert runs[0][1][1] == [(50, 0), (60, 0)]


def test_set_thread():
    o = _obj(colors=(1, 2))
    set_thread(o, 1, 0xABCDEF)
    set_thread(o, 3, 0x010203)
    assert [t.color for t in o.pattern.threadlist] == [1, 0xABCDEF, 0x808080, 0x010203]


def test_flatten_visible_order_colors():
    a, b, c = _obj("a", colors=(0xFF0000, 0x00FF00)), _obj("b", colors=(0x0000FF,)), _obj("c")
    b.visible = False
    c.dx = 500
    page = Page("p", [a, b, c])
    pat = flatten(page)
    assert pat.count_stitch_commands(pe.STITCH) == 15
    assert [t.color for t in pat.threadlist] == [0xFF0000, 0x00FF00, 0xFF0000]
    cmds = [s[2] & pe.COMMAND_MASK for s in pat.stitches]
    assert cmds.count(pe.COLOR_CHANGE) == 2 and pe.TRIM in cmds and pe.JUMP in cmds
    assert cmds[-1] == pe.END
    xs = [s[0] for s in pat.stitches if s[2] == pe.STITCH]
    assert max(xs[:10]) < min(xs[10:])                          # ordre = ordre de couture


def test_flatten_same_color_merges():
    pat = flatten(Page("p", [_obj("a"), _obj("b", ox=300)]))
    assert len(pat.threadlist) == 1
    assert pat.count_stitch_commands(pe.STITCH) == 10


def test_metrics_and_fits():
    page = Page("p", [_obj(w=100, h=50, colors=(1, 2))])
    m = metrics(page)
    assert (m["stitches"], m["colors"]) == (10, 2)
    assert m["width_mm"] == pytest.approx(10) and m["height_mm"] == pytest.approx(5)
    assert metrics(Page("v"))["stitches"] == 0
    assert fits(page, (20, 20))
    page.objects[0].dx = 100
    assert not fits(page, (20, 20))
    assert fits(page, (40, 40))


def test_pages():
    d = new_doc("t")
    assert d.is_empty() and d.page.name == "Page 1" and not d.dirty
    d.remove_page(0)
    assert len(d.pages) == 1
    d.add_page()
    d.add_page()
    assert d.current == 2 and d.page.name == "Page 3" and d.dirty
    d.remove_page(0)
    assert d.current == 1 and len(d.pages) == 2
    d.remove_page(1)
    assert d.current == 0 and len(d.pages) == 1
    d.page.objects.append(_obj())
    assert not d.is_empty()


def test_clone_independent():
    o = _obj()
    c = o.clone()
    c.dx = 5
    set_thread(c, 0, 0x123456)
    c.pattern.stitches[0][0] = 999
    assert o.dx == 0 and o.pattern.threadlist[0].color == 0xFF0000 and o.pattern.stitches[0][0] != 999


@pytest.mark.parametrize("fmt", EMB_FORMATS)
def test_export_roundtrip(tmp_path, fmt):
    page = Page("p", [_obj(colors=(0xFF0000, 0x0000FF)), _obj("b", ox=400, colors=(0x00FF00,))])
    out = tmp_path / f"x.{fmt}"
    export(page, str(out), fmt)
    back = exp_to_pattern(out.read_bytes()) if fmt == "exp" else pe.read(str(out))
    assert abs(back.count_stitch_commands(pe.STITCH) - 15) <= 3
    if fmt in ("pes", "jef", "vp3"):
        assert len(back.threadlist) == 3


def test_export_errors(tmp_path):
    with pytest.raises(ValueError):
        export(Page("v"), str(tmp_path / "a.exp"), "exp")
    with pytest.raises(ValueError):
        export(Page("p", [_obj()]), str(tmp_path / "a.xyz"), "xyz")


def test_export_failure_keeps_existing_file(tmp_path, monkeypatch):
    out = tmp_path / "motif.pes"
    out.write_bytes(b"ANCIEN")

    def boom(pattern, stream, *a, **k):
        stream.write(b"partiel")
        raise RuntimeError("encodeur")
    monkeypatch.setattr(pe, "write_pes", boom)
    with pytest.raises(RuntimeError):
        export(Page("p", [_obj()]), str(out), "pes")
    assert out.read_bytes() == b"ANCIEN" and list(tmp_path.iterdir()) == [out]


def test_open_path(tmp_path):
    f = tmp_path / "motif.pes"
    export(Page("p", [_obj(ox=700, oy=300)]), str(f), "pes")
    d = open_path(str(f))
    assert isinstance(d, AtelierDoc) and d.title == "motif" and d.path == str(f) and d.hoop_mm == (200.0, 200.0)
    o = d.pages[0].objects[0]
    assert o.name == "motif"
    b = o.bounds()
    assert abs(b[0] + b[2]) <= 2 and abs(b[1] + b[3]) <= 2      # centré
    bad = tmp_path / "bad.pes"
    bad.write_bytes(b"nope")
    with pytest.raises(ValueError):
        open_path(str(bad))


def _reference_metrics(page, hat=False):
    """Métriques par aplatissement complet (ancienne implémentation) : référence de `metrics`."""
    pat = flatten(page, hat)
    pts = [(s[0], s[1]) for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]
    b = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)) if pts else (0.0,) * 4
    colors = len(pat.threadlist) if pts else 0
    return {"stitches": len(pts), "colors": colors, "color_changes": max(colors - 1, 0),
            "trims": sum(1 for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.TRIM), "bounds": b}


def test_metrics_match_flatten_and_follow_edits():
    import random
    rnd = random.Random(7)
    for _ in range(40):
        objs = []
        for k in range(rnd.randint(1, 5)):
            p = pe.EmbPattern()
            for i in range(rnd.randint(1, 3)):
                if i:
                    p.add_command(pe.COLOR_CHANGE)
                t = pe.EmbThread()
                t.color = rnd.choice((0xFF0000, 0x00FF00, 0x0000FF))
                p.add_thread(t)
                for _j in range(rnd.randint(0, 6)):
                    p.add_stitch_absolute(rnd.choice((pe.STITCH, pe.STITCH, pe.JUMP, pe.TRIM)), rnd.uniform(-90, 90), rnd.uniform(-90, 90))
            if rnd.random() < 0.3:
                p.add_command(pe.END)
                p.add_stitch_absolute(pe.STITCH, 500, 500)
            o = StitchObject(p, f"o{k}", visible=rnd.random() > 0.2, dx=rnd.uniform(-50, 50), dy=rnd.uniform(-50, 50),
                             angle=rnd.choice((0, 33, 90)), mirror_x=rnd.random() > 0.5, trim_after=rnd.random() > 0.5)
            objs.append(o)
        page = Page("p", objs)
        for hat in (False, True):
            got, ref = metrics(page, hat), _reference_metrics(page, hat)
            assert {k: got[k] for k in ref if k != "bounds"} == {k: ref[k] for k in ref if k != "bounds"}
            assert got["bounds"] == pytest.approx(ref["bounds"])
        objs[0].dx += 77                                  # une translation ne change que la boîte ; la contribution mémorisée reste valable
        assert metrics(page)["bounds"] == pytest.approx(_reference_metrics(page)["bounds"])
        objs[0].pattern.threadlist[0].color = 0x123456    # un fil modifié invalide la contribution
        assert metrics(page)["colors"] == _reference_metrics(page)["colors"]
