"""Cumul de fil, coupe/arrêt par objet, options --min-stitch / --over-sewn."""
import json
import subprocess

import pyembroidery as pe

from core.atelier import docfile, zigzag
from core.atelier.document import DocSettings, Page, StitchObject, flatten, new_doc, thread_pileup
from tests.test_atelier_zigzag import FAKE_OK, P, SQUARE, _fake


def _obj(pts, name="o", **kw):
    p = pe.EmbPattern()
    t = pe.EmbThread()
    t.color = 0x112233
    p.add_thread(t)
    for x, y in pts:
        p.add_stitch_absolute(pe.STITCH, x, y)
    return StitchObject(p, name, **kw)


def _cmds(pat):
    return [s[2] & pe.COMMAND_MASK for s in pat.stitches]


def test_pileup_dense_vs_sparse():
    dense = _obj([p for y in range(0, 100, 2) for p in ((0, y), (100, y))] * 4)   # 4 passes sur 10 x 10 mm
    assert thread_pileup(dense) > 0
    assert thread_pileup(_obj([(0, 0), (30, 0), (60, 0)])) == 0


def test_flatten_trim_and_stop():
    def page(**kw):
        return Page("p", [_obj([(0, 0), (10, 0)], "a", **kw), _obj([(50, 0), (60, 0)], "b")])
    assert pe.TRIM in _cmds(flatten(page()))
    assert pe.TRIM not in _cmds(flatten(page(trim_after=False)))
    assert pe.STOP in _cmds(flatten(page(stop_after=True)))
    assert pe.STOP not in _cmds(flatten(page()))


def test_docfile_roundtrip_and_old_doc(tmp_path):
    d = new_doc("t")
    d.pages[0].objects += [_obj([(0, 0), (10, 0)], trim_after=False, stop_after=True)]
    d.settings = DocSettings(min_stitch_mm=0.4, over_sewn=True)
    f = tmp_path / "a.atelier"
    docfile.save(d, f)
    o = docfile.load(f).pages[0].objects[0]
    assert (o.trim_after, o.stop_after) == (False, True)
    assert docfile.load(f).settings.min_stitch_mm == 0.4 and docfile.load(f).settings.over_sewn
    raw = json.loads(f.read_text())
    for ob in raw["pages"][0]["objects"]:
        ob.pop("trim_after"), ob.pop("stop_after")
    raw["settings"].pop("min_stitch_mm"), raw["settings"].pop("over_sewn")
    f.write_text(json.dumps(raw))
    d2 = docfile.load(f)
    assert (d2.pages[0].objects[0].trim_after, d2.pages[0].objects[0].stop_after) == (True, False)
    assert d2.settings.min_stitch_mm is None and not d2.settings.over_sewn


def test_convert_flags(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, FAKE_OK)
    seen = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: (seen.append(cmd), real(cmd, **kw))[1])
    zigzag.shapes_to_pattern([(0xFF0000, [SQUARE])], P, opts={"min_stitch_mm": 0.4, "over_sewn": True})
    c = seen[-1]
    assert c[c.index("--min-stitch") + 1] == "0.4" and "--over-sewn" in c
    zigzag.shapes_to_pattern([(0xFF0000, [SQUARE])], P)
    assert not {"--min-stitch", "--over-sewn"} & set(seen[-1])


def test_convert_page_falls_back_on_trim_stop(monkeypatch):
    from core.atelier.digitize.params import VectorSource
    monkeypatch.setattr(zigzag, "available", lambda: True)
    o = StitchObject(pe.EmbPattern(), "v", source=VectorSource("/x", P, []), stop_after=True)
    assert zigzag.convert_page([o]) is None
