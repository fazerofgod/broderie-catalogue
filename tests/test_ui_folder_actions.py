"""Vue Dossiers : sélection, aperçu (double-clic, Espace) et menu contextuel comme la grille."""
from PySide6.QtCore import Qt

from tests.test_ui_folders import (dclick, fonds, fwin, index_fonds, labels, row_of,  # noqa: F401
                                   tile_center)
from ui import folder_query as fq


def _go_noel(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    qtbot.waitUntil(lambda: not view.is_empty, timeout=5000)
    dclick(qtbot, view, row_of(view, "Noel"))
    qtbot.waitUntil(lambda: view.location.name == "Noel", timeout=3000)
    return view


def _click(qtbot, view, label, mod=Qt.KeyboardModifier.NoModifier):
    qtbot.mouseClick(view.list.viewport(), Qt.MouseButton.LeftButton, mod,
                     tile_center(view, row_of(view, label)))


def test_card_ids_maps_to_card(qtbot, ctx, fonds):
    index_fonds(qtbot, ctx, fonds)
    pids = [e.pattern_id for e in fq.load_tree(ctx.db).root.patterns]
    assert fq.card_ids(ctx.db, pids + pids) == fq.card_ids(ctx.db, pids)
    assert fq.card_ids(ctx.db, []) == []


def test_selection_updates_state_and_actions(qtbot, ctx, fonds, fwin):
    view = _go_noel(qtbot, ctx, fonds, fwin)
    _click(qtbot, view, "Motif 2")
    assert len(fwin.state.selection) == 1
    assert fwin.act_reveal.isEnabled() and fwin.act_fav.isEnabled()
    _click(qtbot, view, "Motif 10", Qt.KeyboardModifier.ControlModifier)
    assert len(fwin.state.selection) == 2
    assert fwin.state.selection == view.selected_card_ids()
    assert not fwin.act_reveal.isEnabled()          # une seule source à révéler


def test_double_click_pattern_opens_preview(qtbot, ctx, fonds, fwin):
    view = _go_noel(qtbot, ctx, fonds, fwin)
    dclick(qtbot, view, row_of(view, "Motif 1"))
    qtbot.waitUntil(lambda: fwin.preview_dialog is not None and fwin.preview_dialog.isVisible(),
                    timeout=3000)
    assert fwin.preview_dialog.motif.id == view.selected_card_ids()[0]


def test_space_opens_preview(qtbot, ctx, fonds, fwin):
    view = _go_noel(qtbot, ctx, fonds, fwin)
    _click(qtbot, view, "Motif 2")
    qtbot.keyClick(view.list, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: fwin.preview_dialog is not None and fwin.preview_dialog.isVisible(),
                    timeout=3000)
    assert fwin.preview_dialog.motif.id == view.selected_card_ids()[0]


def _spy_menu(monkeypatch, fwin):
    """Remplace l'exécution modale du menu de la grille ; renvoie (menus construits, positions)."""
    built, shown = [], []
    real = type(fwin).build_grid_menu

    class Spy:
        def __init__(self, menu):
            self.menu = menu

        def exec(self, pos):
            shown.append(pos)

    def build(self, pos=None):
        menu = real(self, pos)
        built.append(menu)
        return Spy(menu)

    monkeypatch.setattr(type(fwin), "build_grid_menu", build)
    return built, shown


def test_context_menu_reuses_grid_menu(qtbot, ctx, fonds, fwin, monkeypatch):
    view = _go_noel(qtbot, ctx, fonds, fwin)
    built, shown = _spy_menu(monkeypatch, fwin)
    view._context(tile_center(view, row_of(view, "Motif 10")))
    assert len(shown) == 1 and len(built) == 1
    texts = [a.text() for a in built[0].actions()]
    assert fwin.act_preview.text() in texts and fwin.act_reveal.text() in texts
    assert len(fwin.state.selection) == 1           # la tuile visée est devenue la sélection


def test_context_menu_ignored_on_folder(qtbot, ctx, fonds, fwin, monkeypatch):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    qtbot.waitUntil(lambda: not view.is_empty, timeout=5000)
    built, shown = _spy_menu(monkeypatch, fwin)
    view._context(tile_center(view, row_of(view, "Noel")))
    assert shown == []
