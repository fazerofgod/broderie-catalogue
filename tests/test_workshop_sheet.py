"""Fiche atelier PDF : préparation pure des données, puis PDF multi-pages."""
from __future__ import annotations

import os

import pytest

from core import spools
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.repos import MotifRepo
from core.repos.spool_map import SpoolMapRepo
from ui import workshop_sheet as ws


@pytest.fixture
def ids(ctx, demo_corpus):
    ctx.folders.add(demo_corpus)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    ms = MotifRepo(ctx.db).query(Filtres(inclure_illisibles=False), "titre", 0, 50)
    return [m.id for m in ms if m.format == "exp"][:2]


def test_prepare_sheet_data(ctx, ids):
    store = spools.get_store()
    sp = store.add(rgb=0x112233, brand="Madeira", ref="1147", name="Rouge", length_m=100.0)
    SpoolMapRepo(ctx.db).set_assignment(ids[0], 0, sp.id)
    d = ws.prepare_sheet(ctx.db, store, ids[0])
    assert d is not None and d.rows and [r.n for r in d.rows] == list(range(1, len(d.rows) + 1))
    assert d.rows[0].assigned and d.rows[0].thread == "Madeira 1147 — Rouge" and d.rows[0].stock_m == 100.0
    assert not d.rows[-1].assigned or len(d.rows) == 1
    lines = ws.info_lines(d)
    assert lines[0].startswith("Dimensions : ") and "mm" in lines[0] and "cm" in lines[0]
    assert lines[3].startswith("Cerceau conseillé : ") and d.hoop
    assert ws.table_rows(d)[0][1][1] == "Madeira 1147 — Rouge"


def test_sheet_stats_and_change_markers(ctx, ids):
    d = ws.prepare_sheet(ctx.db, spools.get_store(), ids[0])
    line = ws.info_lines(d)[4]
    assert line.startswith("Sauts : ") and "Coupes : " in line and "Temps estimé : " in line
    if d.seconds is not None:
        assert "≈ " in line
    rows = [c for _rgb, c in ws.table_rows(d)]
    assert len(ws._headers()) == len(ws.WEIGHTS) == len(rows[0]) == 7
    assert sum(r.stitches for r in d.rows) > 0 and rows[0][2] and rows[0][3]
    assert rows[0][6] == "" and all(r[6] == "Coupe / Arrêt" for r in rows[1:])


def test_info_line_missing_stats():
    d = ws.SheetData("t", None, None, None, 0, 0, "", None, (), "", 0)
    assert ws.info_lines(d)[4] == "Sauts : — · Coupes : — · Temps estimé : —"


def test_hoop_text_none():
    assert ws.hoop_text(5000, 5000) == ("Ne tient dans aucun cerceau", None)


def test_save_two_motifs_pdf(qtbot, ctx, ids, tmp_path):
    out = tmp_path / "fiche.pdf"
    res = []
    assert ws.save_workshop_sheet(ctx, None, ids, str(out), on_done=lambda ok, m: res.append((ok, m)))
    qtbot.waitUntil(lambda: bool(res), timeout=15000)
    assert res[0][0], res
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") >= 2 \
        or data.count(b"/Type /Page") - data.count(b"/Type /Pages") >= 2
    assert not list(tmp_path.glob("*.part"))


def test_destination_asked_after_generation_defaults_to_exp_folder(qtbot, ctx, ids, tmp_path, monkeypatch):
    m = MotifRepo(ctx.db).get(ids[0])
    exp = next(p.abs_path for p in m.paths if p.abs_path.lower().endswith(".exp"))
    asked = []

    def fake_ask(parent, default):
        asked.append(default)
        return str(tmp_path / "choisie")              # extension ajoutée automatiquement

    monkeypatch.setattr(ws, "ask_destination", fake_ask)
    res = []
    assert ws.save_workshop_sheet(ctx, None, ids[:1], on_done=lambda ok, msg: res.append((ok, msg)))
    qtbot.waitUntil(lambda: bool(res), timeout=15000)
    assert asked and asked[0].startswith(os.path.dirname(exp) + os.sep) and asked[0].endswith(".pdf")
    assert m.title in os.path.basename(asked[0])
    out = tmp_path / "choisie.pdf"
    assert res[0][0] and out.read_bytes().startswith(b"%PDF")
    assert ws.sheet_for(ctx.settings, ids[0]) == str(out) and ws.sheet_for(ctx.settings, ids[1]) is None


def test_destination_cancelled_writes_nothing(qtbot, ctx, ids, monkeypatch):
    monkeypatch.setattr(ws, "ask_destination", lambda parent, default: None)
    monkeypatch.setattr(ws.dialogs, "notify", lambda *a, **k: pytest.fail("aucun message d'erreur à l'annulation"))
    res = []
    assert ws.save_workshop_sheet(ctx, None, ids[:1], on_done=lambda ok, msg: res.append((ok, msg)))
    qtbot.waitUntil(lambda: bool(res), timeout=15000)
    assert res == [(False, "")] and ws.sheet_for(ctx.settings, ids[0]) is None


def test_remember_sheet_keeps_latest_and_drops_missing(ctx, tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(b"%PDF"), b.write_bytes(b"%PDF")
    ws.remember_sheet(ctx.settings, [1, 2], str(a))
    ws.remember_sheet(ctx.settings, [2], str(b))
    assert ws.sheet_for(ctx.settings, 1) == str(a) and ws.sheet_for(ctx.settings, 2) == str(b)
    a.unlink()
    assert ws.sheet_for(ctx.settings, 1) is None
