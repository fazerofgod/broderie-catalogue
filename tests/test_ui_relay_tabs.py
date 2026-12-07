"""Onglets du panneau droit : ordre, « Clé USB » selon la détection, page Relais, raccourcis de la page Relais."""
from ui.settings import SettingsDialog
from ui.state import SCOPE_ALL, SCOPE_KEYFILES


def ok(cond):
    return lambda: bool(cond())


def _online(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)


def test_order_and_key_tab_follows_detection(qtbot, dwin, ctx, key):
    r = dwin.right
    assert [t.id for t in r.tabs] == ["properties", "favorites", "key", "activity"]
    assert not r.is_tab_visible("key")
    _online(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: r.is_tab_visible("key")))
    dwin.show_tab("key")
    key.stop()
    ctx.dongle.check_now()
    qtbot.waitUntil(ok(lambda: not r.is_tab_visible("key")), timeout=8000)
    assert r.current_id == "properties"


def test_relay_page_tabs(qtbot, dwin, ctx):
    r = dwin.right
    dwin.open_key_files()
    assert r.is_tab_visible("key") and r.current_id == "key"
    assert not r.is_tab_visible("favorites") and not r.is_tab_visible("activity")
    assert [a.isEnabled() for a in dwin.tab_actions] == [True, False, True, False]
    dwin.state.set_scope(SCOPE_ALL)
    assert r.is_tab_visible("favorites") and r.is_tab_visible("activity") and not r.is_tab_visible("key")


def test_relay_signals(qtbot, dwin):
    dwin.open_key_files()
    dwin.key_view.pattern_selected.emit(7)
    assert dwin.state.selection == [7] and dwin.right.current_id == "properties"
    dwin.key_view.settings_tab_requested.emit()
    assert dwin.right.current_id == "key"


def test_settings_open_content_and_label(qtbot, dwin):
    assert dwin.act_key_files.text() == "Relais Wi-Fi USB"
    dwin.open_settings()
    assert isinstance(dwin.settings_dialog, SettingsDialog)
    dwin.settings_dialog.key_files_requested.emit()
    assert dwin.state.scope == SCOPE_KEYFILES
