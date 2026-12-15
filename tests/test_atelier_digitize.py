"""Numériseur de l'Atelier (sans Qt) : quantification, tracé, Bézier, tatami, assemblage, export."""
import math

import numpy as np
import pyembroidery as pe
from PIL import Image, ImageDraw

from core.atelier.digitize import DigitizeParams, digitize, stitch, vectorize
from core.atelier.digitize.bezier import fit_cubic, flatten
from core.atelier.digitize.fill import tatami
from core.atelier.document import Page, StitchObject
from core.atelier.io import export


def _img(draw) -> Image.Image:
    im = Image.new("RGB", (200, 200), "white")
    draw(ImageDraw.Draw(im))
    return im


def _stitches(pat):
    return [(s[0] / 10, s[1] / 10) for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]


def _cmds(pat, c):
    return sum(1 for s in pat.stitches if s[2] & pe.COMMAND_MASK == c)


P = DigitizeParams(width_mm=100, underlay=False, outline=False, min_area_mm2=0.5)


def test_square_single_region():
    src, pat = digitize(_img(lambda d: d.rectangle([50, 50, 149, 149], fill="black")), P)
    assert len(src.regions) == 1
    pts = np.array(_stitches(pat))
    w = pts[:, 0].max() - pts[:, 0].min()
    assert abs(w - 50) < 1.0
    assert (np.abs(pts) <= 25 + P.pull_comp_mm + 0.6).all()      # centré, dans le carré (± tolérance de tracé)


def test_hole_has_no_stitch():
    def draw(d):
        d.rectangle([20, 20, 179, 179], fill="black")
        d.rectangle([70, 70, 129, 129], fill="white")
    src, pat = digitize(_img(draw), P)
    assert len(src.regions[0].contours) == 2
    pts = np.array(_stitches(pat))
    hole = 30 * 0.5 - P.pull_comp_mm - 0.6                       # demi-trou (mm) moins marge
    inside = (np.abs(pts[:, 0]) < hole) & (np.abs(pts[:, 1]) < hole)
    assert not inside.any()


def test_two_disks_two_colors():
    def draw(d):
        d.ellipse([10, 60, 90, 140], fill=(200, 0, 0))
        d.ellipse([110, 60, 190, 140], fill=(0, 0, 200))
    _, pat = digitize(_img(draw), P)
    assert len(pat.threadlist) == 2
    assert _cmds(pat, pe.COLOR_CHANGE) == 1


def test_bezier_fit_error():
    t = np.linspace(0, 2 * math.pi, 120, endpoint=False)
    poly = [(10 * math.cos(a), 6 * math.sin(a)) for a in t]
    segs = fit_cubic(poly, 0.05)
    assert 2 <= len(segs) < 60
    flat = np.array(flatten(segs, 0.05))
    dense = np.array([(10 * math.cos(a), 6 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 6000)])
    d = np.hypot(flat[:, None, 0] - dense[None, :, 0], flat[:, None, 1] - dense[None, :, 1]).min(1)
    assert d.max() <= 0.05
    d2 = np.hypot(np.array(poly)[:, None, 0] - flat[None, :, 0], np.array(poly)[:, None, 1] - flat[None, :, 1]).min(1)
    assert d2.max() <= 0.05 + 0.01


def test_tatami_spacing_and_length():
    rect = [(0, 0), (30, 0), (30, 10), (0, 10)]
    lines = tatami([rect], 0, 0.4, 3.0, 0.0)
    assert len(lines) == 1
    pts = np.array(lines[0])
    ys = np.unique(np.round(pts[:, 1], 6))
    assert abs(np.diff(ys).mean() - 0.4) < 1e-6
    steps = np.hypot(*np.diff(pts, axis=0).T)
    assert steps.max() <= 3.0 + 1e-6


def test_stitch_deterministic():
    src = vectorize(_img(lambda d: d.ellipse([30, 30, 170, 170], fill="black")), DigitizeParams())
    assert stitch(src).stitches == stitch(src).stitches


def test_export_pes_roundtrip(tmp_path):
    _, pat = digitize(_img(lambda d: d.rectangle([50, 50, 149, 149], fill="black")), DigitizeParams())
    page = Page("p", [StitchObject(pat, "n")])
    out = tmp_path / "x.pes"
    export(page, str(out), "pes")
    assert pe.read(str(out)).count_stitch_commands(pe.STITCH) > 100


def test_min_area_removes_speckles():
    def draw(d):
        d.rectangle([50, 50, 149, 149], fill="black")
        for x in (10, 30, 170):
            d.rectangle([x, 10, x + 1, 11], fill="black")      # 1 mm² chacune
    src, _ = digitize(_img(draw), DigitizeParams(width_mm=100, min_area_mm2=2.0))
    assert len(src.regions) == 1
