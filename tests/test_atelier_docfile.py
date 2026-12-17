"""Projet .atelier : aller-retour exact, validation, extension non confondue avec un motif."""
import json

import pyembroidery as pe
import pytest

from core.atelier import docfile
from core.atelier.digitize.params import DigitizeParams, LetteringSource, Region, VectorSource
from core.atelier.docfile import DocFileError
from core.atelier.document import DocSettings, Page, StitchObject, new_doc
from core.formats import is_pattern_name


def _pat(color=0x123456):
    p = pe.EmbPattern()
    t = pe.EmbThread()
    t.color = color
    p.add_thread(t)
    for x, y in ((0.1, 0), (100.7, 3), (50, -25.3)):
        p.add_stitch_absolute(pe.STITCH, x, y)
    p.add_command(pe.TRIM)
    p.add_command(pe.END)
    return p


def _doc():
    params = DigitizeParams(kind="satin", stitch={"s": 0.3, "ul": "zigzag"})
    region = Region(0xFF0000, [[(0.0, 0.0), (5.5, 0.0), (5.5, 4.0)]], [[((0.0, 0.0), (1.0, 1.0), (2.0, 2.0), (5.5, 0.0))]])
    vec = StitchObject(_pat(), "v", False, True, 12.5, -3.25, 33.3, True, False, VectorSource("/x.png", params, [region]), 1.5, _pat())
    let = StitchObject(_pat(0xABCDEF), "l", dx=7, angle=-120, source=LetteringSource(
        "Hé", "Sans", 10.0, "center", 0.0, 0x00FF00, params, [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]]))
    doc = new_doc("Projet")
    doc.pages = [Page("A", [vec, let]), Page("B", [StitchObject(_pat(), "plain")])]
    doc.current, doc.hoop_mm = 1, (100.0, 180.0)
    doc.settings = DocSettings("knit", True, False, 2.5, 0x112233)
    return doc


def test_roundtrip_is_exact(tmp_path):
    doc = _doc()
    path = tmp_path / ("p" + docfile.SUFFIX)
    docfile.save(doc, path)
    back = docfile.load(path)
    assert (back.title, back.hoop_mm, back.current, back.settings) == (doc.title, doc.hoop_mm, 1, doc.settings)
    assert not list(tmp_path.glob("*.tmp"))
    for pa, pb in zip(doc.pages, back.pages):
        assert pa.name == pb.name and len(pa.objects) == len(pb.objects)
        for a, b in zip(pa.objects, pb.objects):
            assert a.transformed().stitches == b.transformed().stitches
            assert [t.color for t in a.pattern.threadlist] == [t.color for t in b.pattern.threadlist]
            assert (a.name, a.visible, a.locked, a.scale, a.source) == (b.name, b.visible, b.locked, b.scale, b.source)
            assert (a.base is None) == (b.base is None)


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(format="autre"), lambda d: d.update(version=2), lambda d: d.update(pages=[]),
    lambda d: d["pages"][0]["objects"][0].pop("pattern"), lambda d: d.update(hoop_mm="x"),
    lambda d: d["pages"][0]["objects"][0].update(source={"type": "?"})])
def test_invalid_files_raise_docfileerror(tmp_path, mutate):
    path = tmp_path / "p.atelier"
    docfile.save(_doc(), path)
    d = json.loads(path.read_text())
    mutate(d)
    path.write_text(json.dumps(d))
    with pytest.raises(DocFileError):
        docfile.load(path)


def test_unreadable_and_failed_save(tmp_path):
    with pytest.raises(DocFileError):
        docfile.load(tmp_path / "absent.atelier")
    bad = tmp_path / "bad.atelier"
    bad.write_text("pas du json")
    with pytest.raises(DocFileError):
        docfile.load(bad)
    ok = tmp_path / "ok.atelier"
    docfile.save(_doc(), ok)
    with pytest.raises(DocFileError):
        docfile.save(_doc(), tmp_path / "dossier" / "x.atelier")
    assert docfile.load(ok).title == "Projet"            # l'ancien fichier est intact


def test_suffix_is_not_a_machine_pattern():
    assert not is_pattern_name("projet" + docfile.SUFFIX)


def _mutated(tmp_path, fn):
    path = tmp_path / "m.atelier"
    docfile.save(_doc(), path)
    d = json.loads(path.read_text())
    fn(d)
    path.write_text(json.dumps(d))
    return path


@pytest.mark.parametrize("fn", [
    lambda d: d["settings"].update(fabric="inconnu"),
    lambda d: d["settings"].update(connect_mm=99),
    lambda d: d["settings"].update(hat="oui"),
    lambda d: d["settings"].update(cloth=0x1000000),
    lambda d: d.update(hoop_mm=[0, 100]),
    lambda d: d["pages"][0]["objects"][0].update(dx=float("nan")),
    lambda d: d["pages"][0]["objects"][0]["pattern"]["stitches"].__setitem__(0, [1, 2, 1.5]),
    lambda d: d["pages"][0]["objects"][0]["pattern"]["stitches"].__setitem__(0, [float("inf"), 2, 1]),
    lambda d: d["pages"][0]["objects"][0]["source"]["params"].update(kind="bidon"),
    lambda d: d["pages"][0]["objects"][0]["source"]["params"]["stitch"].update(zz=1),
    lambda d: d["pages"][0]["objects"][0]["source"]["params"]["stitch"].update(ul="autre"),
    lambda d: d["pages"][0]["objects"][0]["source"]["params"]["stitch"].update(s="x"),
    lambda d: d["pages"][0]["objects"][0]["source"]["params"].update(density_mm=float("nan")),
    lambda d: d["pages"][0]["objects"][0]["source"]["params"].update(colors="beaucoup"),
])
def test_load_rejects_invalid_values(tmp_path, fn):
    with pytest.raises(DocFileError):
        docfile.load(_mutated(tmp_path, fn))


def test_load_rejects_huge_and_deeply_nested_files(tmp_path, monkeypatch):
    path = tmp_path / "big.atelier"
    docfile.save(_doc(), path)
    monkeypatch.setattr(docfile, "MAX_BYTES", 10)
    with pytest.raises(DocFileError, match="volumineux"):
        docfile.load(path)
    deep = tmp_path / "deep.atelier"
    deep.write_text("[" * 200_000)
    monkeypatch.setattr(docfile, "MAX_BYTES", 10**9)
    with pytest.raises(DocFileError):
        docfile.load(deep)


def test_save_failure_keeps_old_file_and_leaves_no_temp(tmp_path):
    ok = tmp_path / "ok.atelier"
    docfile.save(_doc(), ok)
    bad = _doc()
    bad.pages[0].objects[0].dx = float("nan")            # JSON invalide : refusé, pas écrit
    with pytest.raises(DocFileError):
        docfile.save(bad, ok)
    assert docfile.load(ok).title == "Projet" and [p.name for p in tmp_path.iterdir()] == ["ok.atelier"]
