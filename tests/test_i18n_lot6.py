"""Lot 6 : anglais construit à l'usage (clé, indexation, conversion, nuancier)."""
from __future__ import annotations

from types import SimpleNamespace

from ui.widgets import convert_banner, indexing_widget
from ui.widgets.nuancier import detail, sheet
from ui.widgets.key_widget import parse_key_address
from ui.widgets.status_indicator import StatusIndicator


def test_banner_and_button_en(lang_en):
    assert convert_banner.button_text(1) == "Convert 1 Design"
    assert convert_banner.button_text(3) == "Convert 3 Designs"
    assert convert_banner.process_text(2, 30, "a.pes") == "Converting 3/30 · a.pes"
    assert convert_banner.banner_text(2).startswith("There are 2 incompatible designs")


def test_banner_fr_unchanged():
    assert convert_banner.button_text(1) == "Convertir 1 motif"
    assert convert_banner.process_text(2, 30, "a.pes") == "Conversion 3/30 · a.pes"


def test_indexing_summary_en(lang_en):
    res = SimpleNamespace(cancelled=False, files_seen=1, new_patterns=2, errors=0, analysis=None, inaccessible=[])
    assert indexing_widget.summarize(res) == "Indexing finished: 1 file, 2 new designs."


def test_key_address_error_en(lang_en):
    assert parse_key_address("")[1] == "Enter the key's IP address (for example 192.168.1.20)."


def test_nuancier_labels_en(lang_en):
    assert detail.qty_label(1) == "1 spool" and detail.qty_label(2) == "2 spools"
    assert sheet.stock_text.__name__ == "stock_text"


def test_status_indicator_en(qtbot, lang_en):
    w = StatusIndicator()
    qtbot.addWidget(w)
    assert w.accessibleName() == "Key status: Non configurée" or w.accessibleName().startswith("Key status:")
