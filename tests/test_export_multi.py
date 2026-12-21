"""Trio EXP + INF + BMP de l'Atelier, compagnons générés à l'envoi, export en plusieurs formats."""
from __future__ import annotations

import os

import pyembroidery as pe
import pytest

from core import transfer as t
from core.atelier import io
from core.atelier.document import color_runs, flatten
from core.bernina_export import _parse_inf_strict
from core.key_client import KeyClient
from tests.helpers_send import make_pattern, source_for
from tests.test_link_fake import ok, select, send_action, sd_files, swin, lib  # noqa: F401 - fixtures
from tests.test_transfer_companions import NOWAIT, on_key
from tests.test_ui_atelier import atelier, make_pes  # noqa: F401 - fixtures


def _open2(atelier, tmp_path):  # noqa: F811
    assert atelier.open_path(make_pes(tmp_path / "m.pes", blocks=2))
    return atelier.doc


def test_atelier_exp_export_writes_trio_with_atelier_colours(atelier, tmp_path, monkeypatch):  # noqa: F811
    doc = _open2(atelier, tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    assert atelier.export_to(str(out / "m.exp"))
    assert sorted(os.listdir(out)) == ["m.BMP", "m.INF", "m.exp"]
    ents, _warn = _parse_inf_strict((out / "m.INF").read_bytes())
    want = [rgb for rgb, _r in color_runs(flatten(doc.page, False, None))]      # PES : couleurs de la table PEC, pas le RGB écrit
    assert [e.rgb for e in ents] == want and len(set(want)) == 2
    assert (out / "m.BMP").read_bytes()[:2] == b"BM"


def test_atelier_exp_export_asks_before_replacing_companions(atelier, tmp_path, monkeypatch):  # noqa: F811
    _open2(atelier, tmp_path)
    (tmp_path / "x.inf").write_bytes(b"keep")
    monkeypatch.setattr("ui.atelier.page.dialogs.confirm", lambda *a, **k: False)
    assert not atelier.export_to(str(tmp_path / "x.exp"))
    assert (tmp_path / "x.inf").read_bytes() == b"keep" and not (tmp_path / "x.exp").exists()


def test_missing_companions_generated_in_memory_and_uploaded(key, tmp_path):
    src = tmp_path / "src"
    make_pattern(src / "Rose.exp", 1)
    before = sorted(os.listdir(src))
    cl = KeyClient(key.url)
    try:
        plan = t.build_plan([source_for(src / "Rose.exp")], [f.name for f in cl.files()])
        plan[0].confirmed = True
        t.send_batch(cl, plan, wait=NOWAIT)
    finally:
        cl.close()
    assert sorted(on_key(key)) == ["ROSE.BMP", "ROSE.EXP", "ROSE.INF"]
    assert sorted(os.listdir(src)) == before                      # le dossier source n'est jamais touché


def test_export_many_writes_each_format(atelier, tmp_path):  # noqa: F811
    doc = _open2(atelier, tmp_path)
    out = tmp_path / "multi"
    out.mkdir()
    pat = flatten(doc.page, False, None)
    fmts = ["pes", "dst", "exp", "jef", "vp3", "xxx", "svg"]
    written, errors = io.export_many(pat, str(out), "m", fmts)
    assert not errors
    assert sorted(os.path.basename(p) for p in written) == sorted(
        [f"m.{f}" for f in fmts] + ["m.INF", "m.BMP"])
    for f in ("pes", "dst", "exp", "jef", "vp3", "xxx"):
        assert pe.read(str(out / f"m.{f}")) is not None
    assert (out / "m.svg").stat().st_size > 0
    again, _e = io.export_many(pat, str(out), "m", ["pes"])      # jamais d'écrasement : autre radical
    assert os.path.basename(again[0]) == "m (2).pes"


def test_generated_inf_uses_known_threads(tmp_path):
    from core.palettes import PaletteEntry
    make_pattern(tmp_path / "Rose.exp", 1)
    src = source_for(tmp_path / "Rose.exp")
    src.threads = {0: PaletteEntry(0x123456, "Mon fil", "Marque", "12")}      # bobine attribuée au bloc 0
    item = t.plan_item(src)
    t.add_missing_companions(item)
    ents, probs = _parse_inf_strict(next(c.data for c in item.companions if c.kind == "inf"))
    assert not probs and ents[0] == PaletteEntry(0x123456, "Mon fil", "Marque", "12")
