"""Moteur ZigZag de l'Atelier : mappage des réglages, repli sur le moteur interne, intégration avec le vrai binaire."""
import stat
import sys

import pyembroidery as pe
import pytest

from core import zigzag_bin
from core.atelier import zigzag
from core.atelier.digitize import DigitizeParams, stitch_polygons
from core.atelier.digitize import assemble
from core.atelier.digitize.params import KIND_PARAMS, KINDS

SQUARE = [(0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)]
P = DigitizeParams(density_mm=0.5, stitch_mm=2.5, pull_comp_mm=0.1, underlay=False, fill_angle=30)


def _fake(tmp_path, monkeypatch, body):
    exe = tmp_path / "zz"
    exe.write_text(f"#!{sys.executable}\n{body}")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(zigzag_bin, "binary", lambda: exe)
    return exe


FAKE_OK = """import sys
a = sys.argv
open(a[a.index('-o') + 1], 'wb').write(bytes([10, 20, 5, 5, 5, 5]))
open(a[a.index('-o') + 1] + '.args', 'w').write(' '.join(a))
sys.stderr.write('  color 1: #102030, 2 stitches\\n')
"""


def test_settings_mapping():
    assert zigzag.settings(P) == "s=0.5 l=2.5 pc=0.1 ul=none a=30"
    assert "ul=center" in zigzag.settings(DigitizeParams())


def test_convert_with_fake_binary(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, FAKE_OK)
    pat = zigzag.convert(tmp_path / "x.svg", P)
    assert [t.color for t in pat.threadlist] == [0x102030]
    assert any(s[2] & pe.COMMAND_MASK == pe.STITCH for s in pat.stitches)


def test_error_and_missing_fall_back(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, "import sys; sys.stderr.write('boom'); sys.exit(2)")
    with pytest.raises(zigzag.ZigzagError, match="boom"):
        zigzag.convert(tmp_path / "x.svg", P)
    internal = assemble._assemble_internal([(0xFF0000, [SQUARE])], P)
    told = []
    monkeypatch.setattr(assemble, "on_fallback", told.append)
    assert len(stitch_polygons([SQUARE], P, 0xFF0000).stitches) == len(internal.stitches)   # repli sur erreur
    assert len(told) == 1 and "boom" in told[0]                                             # ... signalé à l'interface
    monkeypatch.setattr(zigzag_bin, "binary", lambda: None)
    assert not zigzag.available()
    assert len(stitch_polygons([SQUARE], P, 0xFF0000).stitches) == len(internal.stitches)   # binaire absent


@pytest.mark.skipif(zigzag_bin.binary() is None, reason="binaire zigzag absent")
def test_real_binary_fills_polygon():
    hole = [(5.0, 3.0), (15.0, 3.0), (15.0, 7.0), (5.0, 7.0)]
    pat = zigzag.shapes_to_pattern([(0x00AA33, [SQUARE, hole])], P)
    assert [t.color for t in pat.threadlist] == [0x00AA33]
    x0, y0, x1, y1 = pat.bounds()
    assert 190 <= x1 - x0 <= 215 and 90 <= y1 - y0 <= 115            # 20 x 10 mm, 0,1 mm/unité


def test_tokens_and_svg_ids():
    assert zigzag.tokens(DigitizeParams()) == ""
    p = DigitizeParams(kind="satin", stitch={"s": 0.3, "ul": "zigzag"})
    assert zigzag.tokens(p) == "satin s=0.3 ul=zigzag"
    assert zigzag.tokens(DigitizeParams(stitch={"a": 45})) == "fill a=45"
    svg = zigzag.shapes_svg([(0xFF0000, [SQUARE])], True, zigzag.tokens(p), 2.5)
    assert 'id="satin s=0.3 ul=zigzag"' in svg and 'data-zigzag="connect=2.5"' in svg and "stroke=" not in svg
    plain = zigzag.shapes_svg([(0xFF0000, [SQUARE])], True)
    assert "id=" not in plain and "data-zigzag" not in plain and "stroke=" in plain


def test_doc_options_become_flags(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, FAKE_OK)
    import subprocess
    seen = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: (seen.append(cmd), real(cmd, **kw))[1])
    zigzag.shapes_to_pattern([(0xFF0000, [SQUARE])], P, opts={"fabric": "knit", "hat": True, "overlaps": False})
    cmd = seen[-1]
    assert cmd[cmd.index("--fabric") + 1] == "knit" and "--hat" in cmd and "--keep-overlaps" in cmd
    zigzag.shapes_to_pattern([(0xFF0000, [SQUARE])], P)
    assert not {"--fabric", "--hat", "--keep-overlaps"} & set(seen[-1])


@pytest.mark.skipif(zigzag_bin.binary() is None, reason="binaire zigzag absent")
@pytest.mark.parametrize("kind", KINDS)
def test_real_binary_every_kind_stitches(kind):
    big = [(0.0, 0.0), (30.0, 0.0), (30.0, 20.0), (0.0, 20.0)]
    pat = zigzag.shapes_to_pattern([(0x2266CC, [big])], DigitizeParams(kind=kind))
    assert sum(1 for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH) > 20


@pytest.mark.skipif(zigzag_bin.binary() is None, reason="binaire zigzag absent")
def test_real_binary_stitch_tokens_and_connect():
    def n(**kw):
        return zigzag.shapes_to_pattern([(0x2266CC, [SQUARE])], DigitizeParams(**kw)).count_stitch_commands(pe.STITCH)
    assert n(stitch={"s": 0.8}) < n(stitch={"s": 0.15})
    two = [(0xFF0000, [[(0.0, 0.0), (10.0, 0.0), (10.0, 20.0), (0.0, 20.0)]]),
           (0xFF0000, [[(13.0, 0.0), (23.0, 0.0), (23.0, 20.0), (13.0, 20.0)]])]
    trims = lambda o: zigzag.shapes_to_pattern(two, DigitizeParams(), opts=o).count_stitch_commands(pe.TRIM)
    assert trims({"connect_mm": 30}) < trims({})


def test_kind_params_cover_kinds():
    assert set(KIND_PARAMS) == set(KINDS)
    assert all(p.default is not None for ps in KIND_PARAMS.values() for p in ps)


def test_only_fill_receives_global_settings_and_defaults_follow():
    from core.atelier.digitize.params import default_of
    assert zigzag.settings(DigitizeParams(kind="satin")) == "" and zigzag.settings(DigitizeParams())
    fill = DigitizeParams(density_mm=0.5, stitch_mm=2.0)
    by = {p.token: p for p in KIND_PARAMS["fill"]}
    assert default_of(fill, by["s"]) == 0.5 and default_of(fill, by["l"]) == 2.0
    assert default_of(DigitizeParams(kind="run"), KIND_PARAMS["run"][0]) == 2.5


@pytest.mark.skipif(not zigzag.available(), reason="binaire ZigZag absent")
@pytest.mark.parametrize("kind", KINDS)
def test_displayed_defaults_match_real_engine_output(kind):
    from dataclasses import replace
    from core.atelier.digitize.params import default_of
    ring = [[(0, 0), (30, 0), (30, 4), (0, 4)]]          # étroit : un satin reste un satin
    base = DigitizeParams(kind=kind)
    explicit = replace(base, stitch={p.token: default_of(base, p) for p in KIND_PARAMS[kind]})
    st = lambda p: zigzag.shapes_to_pattern([(0xFF0000, ring)], p).stitches   # noqa: E731
    assert st(base) == st(explicit)


def test_params_never_below_ui_minimums():
    p = DigitizeParams(width_mm=0, density_mm=0, stitch_mm=-1)     # projet abîmé : pas de division par zéro
    assert (p.width_mm, p.density_mm, p.stitch_mm) == (1.0, 0.1, 0.5)
    assert len(stitch_polygons([SQUARE], DigitizeParams(density_mm=0, stitch_mm=0), 0xFF0000).stitches) > 0
