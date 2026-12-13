"""Lot 2b : messages de core/ traduits à l'usage (fixture lang_en)."""
from __future__ import annotations

import pytest

from core import changelog, hoops, shortcuts, spools


def test_hoop_error_en(lang_en):
    assert hoops.validate_custom("", 100, 100) == "Give the hoop a name."


def test_import_summary_en(lang_en):
    rep = spools.ImportReport()
    rep.added, rep.updated, rep.skipped = 2, 1, 0
    assert rep.summary() == "2 added, 1 updated, 0 skipped"


def test_changelog_display_en(lang_en):
    assert changelog.display_type("Mise à jour") == "Update"
    assert changelog.display_component("Clé") == "Key"


def test_changelog_display_fr_default():
    assert changelog.display_type("Ajout") == "Ajout"


def test_shortcut_labels_use_catalog():
    from core.locales.en import EN
    assert all(b.label in EN for b in shortcuts._base())
