"""Liste de courses de fils : dialogue, export CSV/PDF, copie."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from core import spools
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.repos import MotifRepo
from core.repos.spool_map import SpoolMapRepo
from ui.widgets import shopping_dialog as sd


@pytest.fixture
def ids(ctx, demo_corpus):
    ctx.folders.add(demo_corpus)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    ms = MotifRepo(ctx.db).query(Filtres(inclure_illisibles=False), "titre", 0, 50)
    return [m.id for m in ms if m.format == "exp"][:2]


def test_summary_and_text_pure():
    row = dict(brand="Madeira", ref="1147", name="Rouge", rgb=0xFF0000, needed_m=12.34, available_m=4.0,
               missing_m=8.34, spools_to_buy=1, to_choose=False, patterns=["A"])
    ch = {**row, "to_choose": True, "available_m": None, "spools_to_buy": 0}
    assert sd.summary([row, ch], 4) == "1 fil à acheter (1 bobine) et 1 fil à choisir pour 4 motifs"
    assert sd.summary([], 2).startswith("Tout est en stock")
    assert "Madeira 1147 — Rouge : besoin 12,3 m" in sd.to_text([row], 1)


def test_dialog_exports_and_copy(qtbot, ctx, ids, tmp_path):
    store = spools.get_store()
    sp = store.add(rgb=0x112233, brand="Madeira", ref="1147", name="Rouge", length_m=0.1)   # stock très court
    SpoolMapRepo(ctx.db).set_assignment(ids[0], 0, sp.id)
    dlg = sd.ShoppingDialog(ctx, ids)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg.csv_btn.isEnabled(), timeout=15000)
    assert dlg.rows[0]["brand"] == "Madeira" and dlg.rows[0]["spools_to_buy"] >= 1   # manquants en tête
    assert "à acheter" in dlg.summary_lbl.text() and "2 motifs" in dlg.summary_lbl.text()
    assert dlg.table.rowCount() == 1 and dlg.table.item(0, 0).text() == "Madeira 1147 — Rouge"
    assert not dlg.choose_table.isHidden() or dlg.choose_table.rowCount() == 0
    out = tmp_path / "courses.csv"
    assert dlg.export_csv(str(out))
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"Madeira;1147;Rouge" in raw and raw.count(b"\xef\xbb\xbf") == 1
    pdf = tmp_path / "courses.pdf"
    assert dlg.export_pdf(str(pdf)) and pdf.read_bytes().startswith(b"%PDF")
    assert not list(tmp_path.glob("*.part"))
    dlg.copy_text()
    assert "Madeira 1147 — Rouge" in QApplication.clipboard().text()
