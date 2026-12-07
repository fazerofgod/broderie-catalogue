"""Fiche atelier PDF : préparation pure des données, puis PDF multi-pages."""
from __future__ import annotations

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
