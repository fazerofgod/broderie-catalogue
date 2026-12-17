"""Fiche des fils : fil le plus proche d'une marque (core), lignes du PDF, export, entrée de menu."""
from PySide6.QtWidgets import QFileDialog

from core import nuancier
from tests.test_ui_atelier import atelier, make_pes, pes  # noqa: F401 - fixtures
from ui.atelier import thread_sheet
from ui.atelier.sections import ThreadsSection


def test_nearest_in_brand_exact_and_unknown():
    brand = "Madeira"
    code, name, rgb, _lab = nuancier.brand_table()[brand][3]
    assert nuancier.nearest_in_brand(rgb, brand) == (code, name, f"#{rgb:06X}", 0.0)
    assert nuancier.nearest_in_brand(rgb, "Marque inconnue") is None


def test_prepare_rows_merges_unique_colors_in_sewing_order():
    brand = "Madeira"
    rows = thread_sheet.prepare_rows([(0xFF0000, 10, "Rouge"), (0x0000FF, 5, "Bleu"), (0xFF0000, 7, "Rouge")], brand)
    assert [(r.rgb, r.stitches) for r in rows] == [(0xFF0000, 17), (0x0000FF, 5)]
    cells = thread_sheet.table_rows(rows)[0][1]
    assert cells[0] == "Rouge" and cells[1] != "—" and cells[2].startswith("#") and cells[4] == "17"


def test_threads_section_shows_default_brand_line(atelier, pes, monkeypatch):  # noqa: F811
    monkeypatch.setattr(nuancier, "default_brand", lambda saved=None: "Madeira")     # collection utilisateur vide en test
    atelier.open_path(pes)
    sec = ThreadsSection(atelier)
    assert "Madeira" in sec.list.item(0).text().split("\n")[1]


def test_export_thread_sheet_writes_pdf(atelier, pes, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(nuancier, "default_brand", lambda saved=None: "Madeira")
    atelier.open_path(pes)
    out = tmp_path / "fiche.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    assert atelier.export_thread_sheet()
    assert out.read_bytes()[:4] == b"%PDF" and out.stat().st_size > 1000


def test_menu_entry_enabled_with_document(qtbot, ctx, tmp_path):
    from ui.main_window import MainWindow
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    act = w.atelier.cmd["export_thread_sheet"]
    w.atelier.open_path(make_pes(tmp_path / "a.pes"))
    assert act.isEnabled()
