"""Moteur ZigZag de l'Atelier : mappage des réglages, repli sur le moteur interne, intégration avec le vrai binaire."""
import stat
import sys

import pyembroidery as pe
import pytest

from core import zigzag_bin
from core.atelier import zigzag
from core.atelier.digitize import DigitizeParams, stitch_polygons
from core.atelier.digitize import assemble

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
    assert len(stitch_polygons([SQUARE], P, 0xFF0000).stitches) == len(internal.stitches)   # repli sur erreur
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
