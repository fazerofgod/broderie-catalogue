"""Lot 7 : anglais construit à l'usage sur les widgets du catalogue (aucune constante de module)."""
from __future__ import annotations

from types import SimpleNamespace

from core.inf import OK, InfInfo
from ui.widgets import filter_bar, inf_section, library_switcher, properties, variants_list
from ui.widgets.tag_chip import ClassifyChip, source_tip


def test_pure_texts_en(lang_en):
    assert filter_bar.plural(1) == "1 design" and filter_bar.plural(3) == "3 designs"
    assert filter_bar.spaced(12345) == "12,345"
    assert variants_list.size_text(2048) == "2 KB"
    assert variants_list.number(1234) == "1,234"
    assert properties.thread_text(0.05) == "< 0.1 m" and properties.thread_text(3.24) == "3.2 m"
    assert library_switcher.validate_name("") == "The library name cannot be empty."
    assert source_tip("auto_vision", 0.5) == "Added automatically (vision, 50%)"


def test_pure_texts_fr_unchanged():
    assert filter_bar.plural(1) == "1 motif" and filter_bar.plural(0) == "0 motif" and filter_bar.plural(3) == "3 motifs"
    assert variants_list.size_text(2048) == "2 Ko"
    assert properties.thread_text(3.24) == "3,2 m"
    assert source_tip("auto_vision", None) == "Ajouté automatiquement (vision)"


def test_inf_status_en(lang_en):
    assert inf_section.status_text(InfInfo(OK, [], "text", [], None), "x")[0] == ".INF present"


def test_chip_en(qtbot, lang_en):
    chip = ClassifyChip(SimpleNamespace(id=1, name="Rose"), "proposed", tip="")
    qtbot.addWidget(chip)
    assert chip.toolTip() == "Click to confirm"
    assert chip.x_btn.toolTip() == "Reject: this tag will not come back on this design"
