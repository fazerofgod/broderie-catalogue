"""Jamais deux fenêtres non modales (aperçu, envoi, explorateur, réglages) visibles en même temps."""
from __future__ import annotations


def _visible(w):
    return [n for n in ("preview_dialog", "send_dialog", "settings_dialog")
            if getattr(w, n) is not None and getattr(w, n).isVisible()]


def test_only_one_window_visible_at_a_time(qtbot, dwin):
    first = dwin.grid.motifs.motif_at(0).id
    dwin.open_preview(first)
    assert _visible(dwin) == ["preview_dialog"]
    dwin.state.set_selection([first])
    dwin.open_send()
    assert _visible(dwin) == ["send_dialog"]
    dwin.open_key_files()                       # page de la fenêtre principale, pas une fenêtre : l'envoi préparé reste
    assert _visible(dwin) == ["send_dialog"] and dwin.center.currentWidget() is dwin.key_view
    dwin.open_settings("key")
    assert _visible(dwin) == ["settings_dialog"]
    dwin.open_preview(first)
    assert _visible(dwin) == ["preview_dialog"]


def test_same_kind_is_reused(qtbot, dwin):
    a = dwin.open_key_files()
    assert dwin.open_key_files(["X.EXP"]) is a is dwin.key_view and a.highlight == ["X.EXP"]
    dwin.open_settings("key")
    s = dwin.settings_dialog
    dwin.open_settings("link")
    assert dwin.settings_dialog is s


def test_sending_dialog_is_never_closed(qtbot, dwin):
    dwin.state.set_selection([dwin.grid.motifs.motif_at(0).id])
    sd = dwin.open_send()
    sd._sending = True
    scope = dwin.state.scope
    dwin.open_key_files()
    assert dwin.state.scope == scope                         # envoi en cours : on ne quitte pas la vue
    dwin.open_settings()
    dwin.open_preview(dwin.grid.motifs.motif_at(1).id)
    assert _visible(dwin) == ["send_dialog"]
    sd._sending = False
