"""Lot 8 : anglais construit à l'usage sur la fenêtre principale et les Réglages (aucune constante de module)."""
from __future__ import annotations

import pytest

from core import embroidery
from ui.main_window import MainWindow
# Imports au chargement (langue fr) : un premier import sous lang_en figerait les constantes de module en anglais.
from ui.theme import tokens as tk
from core import cache


@pytest.fixture
def win(qtbot, ctx, lang_en):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    return w


def test_menus_en(win):
    titles = [a.text() for a in win.menuBar().actions() if a.isVisible()]       # Objet et Texte : Atelier seulement
    assert titles == ["File", "Design", "Edit", "View", "Window", "Help"]
    assert win.act_settings.menuRole() == win.act_settings.MenuRole.PreferencesRole
    assert win.act_quit.menuRole() == win.act_quit.MenuRole.QuitRole


def test_counts_and_banner_en(win):
    win.fix_banner.set_count(1)
    assert win.fix_banner.label.text().startswith("1 design does not fit any hoop")
    win.fix_banner.set_count(3)
    assert win.fix_banner.label.text().startswith("3 designs do not fit any hoop")
    assert win.right.tabs[0].title == "Details"


def test_queue_toggle_uses_state_not_text(win):
    win._queue_remove = True              # l'action ne dépend plus du libellé affiché
    win.act_queue.setText("anything")
    assert win._queue_remove


def test_settings_title_en(win):
    win.open_settings()
    assert win.settings_dialog.windowTitle() == "Settings"
    assert win.settings_dialog.search.placeholderText() == "Search settings"


def test_num_follows_language(lang_en):
    assert embroidery._num(3.2) == "3.2"


def test_num_fr():
    assert embroidery._num(3.2) == "3,2"


@pytest.mark.parametrize("name", ["art_body", "art_top", "art_line"])
def test_art_tokens(name):
    import re
    for t in (tk.JOUR, tk.NUIT):
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", getattr(t, name))


def test_cache_human_size_follows_language(lang_en):
    assert cache.human_size(3 << 20) == "3.0 MB"


def test_cache_human_size_fr():
    assert cache.human_size(3 << 20) == "3,0 Mo"
