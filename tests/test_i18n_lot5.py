"""Lot 5 : anglais construit à l'usage sur le flux de broderie (aucune constante de module)."""
from __future__ import annotations

from ui.widgets import send_dialog, shopping_dialog, size_widgets, spool_picker


def test_machine_steps_en(lang_en):
    steps = send_dialog.machine_steps([("PETITE_F.EXP", "Cadre A")], True)
    assert steps[0] == "Insert the USB key into the port of the B 570 QE."
    assert steps[1].startswith("Tap Embroidery, then USB memory. Select PETITE_F.EXP.")
    assert "Attach the Cadre A hoop" in steps[2]
    assert send_dialog.human_size(2048) == "2.0 KB"


def test_machine_steps_fr_unchanged():
    assert send_dialog.machine_steps([("A.EXP", None)], False)[3] == "Lancez la broderie."
    assert send_dialog.human_size(2048) == "2,0 Ko"


def test_shopping_summary_and_delta_en(lang_en):
    rows = [{"to_choose": False, "missing_m": 3.0, "spools_to_buy": 2}, {"to_choose": True, "missing_m": 0, "spools_to_buy": 0}]
    assert shopping_dialog.summary(rows, 1) == "1 thread to buy (2 spools) and 1 thread to choose for 1 design"
    assert shopping_dialog._m(1.5) == "1.5 m"
    assert spool_picker.delta_text(2.5) == "very close (ΔE 2.5)"


def test_shopping_fr_unchanged():
    assert shopping_dialog._m(1.5) == "1,5 m"
    assert spool_picker.delta_text(2.5) == "très proche (ΔE 2,5)"


def test_size_texts_en(lang_en):
    class S:
        size_label, w_mm, h_mm, fits_hoop = "", 10.0, 20.0, False
    assert size_widgets.size_name(S) == "Single size"
    assert size_widgets.hoop_text(S) == "does not fit in any hoop"
