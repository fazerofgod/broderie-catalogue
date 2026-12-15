"""Page Réglages › Clé, entrée « Relais Wi-Fi USB » de la bibliothèque, dialogs.replace_modal."""
from PySide6.QtWidgets import QDialog

from ui import dialogs
from ui.context import KEY_MODE, KEY_URL
from ui.settings import SettingsDialog
from core.key_client import KeyClient
from ui.widgets.folders_tree import ROLE_SCOPE, SCOPE_KEYFILES


def ok(cond):
    return lambda: bool(cond())


def _online(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)


def _dlg(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    return d


def test_key_page_shows_status(qtbot, ctx, key):
    _online(qtbot, ctx, key)
    d = _dlg(qtbot, ctx)
    page = d.pages["key"]
    txt = page.status.details.text()
    assert key.url.split("//", 1)[-1] in txt and "Carte SD" in txt and "Réseau" in txt
    assert page.status.state_label.text()
    d.show_tab("link")
    assert d.current == "key"


def test_key_page_status_follows_state(qtbot, ctx, key):
    d = _dlg(qtbot, ctx)
    assert d.pages["key"].status.details.text() == "Aucune clé reliée."
    _online(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: "Carte SD" in d.pages["key"].status.details.text()))


def test_reset_confirmed_forgets_key(qtbot, ctx, key, monkeypatch):
    _online(qtbot, ctx, key)
    d = _dlg(qtbot, ctx)
    seen = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: seen.append(a[2]) or True)
    assert d.pages["key"].actions.forget()
    assert "BOOT 10 s" in seen[0]
    assert ctx.settings.get(KEY_URL) is None and ctx.settings.get(KEY_MODE) is None
    assert ctx.dongle.url is None


def test_reset_cancelled_changes_nothing(qtbot, ctx, key, monkeypatch):
    _online(qtbot, ctx, key)
    d = _dlg(qtbot, ctx)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    assert not d.pages["key"].actions.forget()
    assert ctx.settings.get(KEY_URL) == key.url and ctx.dongle.url is not None


def test_reset_refused_while_sending(qtbot, ctx, key, monkeypatch):
    _online(qtbot, ctx, key)
    d = _dlg(qtbot, ctx)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(type(ctx), "sending", property(lambda self: True))
    act = d.pages["key"].actions
    assert not act.forget() and act.feedback.text() == "Un envoi est en cours."
    assert ctx.settings.get(KEY_URL) == key.url


def test_drop_warning_switch_is_inverted(qtbot, ctx):
    d = _dlg(qtbot, ctx)
    act = d.pages["key"].actions
    assert act.warn_switch.isChecked() and not ctx.settings.get("key_drop_warning_off")
    act.warn_switch.setChecked(False)
    assert ctx.settings.get("key_drop_warning_off") is True
    act.warn_switch.setChecked(True)
    assert not ctx.settings.get("key_drop_warning_off")


# --- entrée « Relais Wi-Fi USB » ------------------------------------------------------------------------------
def _scopes(lib):
    return [d[0] for d in (lib.topLevelItem(i).data(0, ROLE_SCOPE) for i in range(lib.topLevelItemCount())) if d]


def test_library_key_files_entry(qtbot, dwin, ctx, key):
    lib = dwin.library
    assert SCOPE_KEYFILES not in _scopes(lib)
    _online(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: SCOPE_KEYFILES in _scopes(lib)))
    sc = _scopes(lib)
    assert sc[sc.index("spools") + 1] == SCOPE_KEYFILES
    assert SCOPE_KEYFILES not in lib.row_order()
    lib.setCurrentItem(lib.keyfiles_item)                    # une vraie vue, comme « Bobines »
    assert dwin.state.scope == SCOPE_KEYFILES and lib.currentItem() is lib.keyfiles_item
    assert ctx.forget_key()
    qtbot.waitUntil(ok(lambda: SCOPE_KEYFILES not in _scopes(lib)))


def test_library_click_shows_key_page_in_center(qtbot, dwin, ctx, key):
    _online(qtbot, ctx, key)
    KeyClient(key.url).upload("FLEUR.EXP", b"E" * 100)
    qtbot.waitUntil(ok(lambda: SCOPE_KEYFILES in _scopes(dwin.library)))
    dwin.library.setCurrentItem(dwin.library.keyfiles_item)
    view = dwin.key_view
    assert dwin.center.currentWidget() is view and view.title.text() == "Relais Wi-Fi USB"
    assert not dwin.filter_bar.refresh_btn.isVisibleTo(dwin.filter_bar) and dwin.count_label.text() == ""
    qtbot.waitUntil(ok(lambda: view.grid.count() == 1), timeout=5000)
    assert view.grid.item(0).text() == "FLEUR.EXP" and "100 o" in view.grid.item(0).toolTip()
    assert "127.0.0.1" in view.link_label.text()
    dwin.library.setCurrentItem(dwin.library.all_item)       # retour à la grille
    assert dwin.state.scope == "all" and dwin.center.currentWidget() is not view


# --- replace_modal -------------------------------------------------------------------------------------------
def test_replace_modal_closes_then_opens(qtbot):
    cur, order = QDialog(), []
    qtbot.addWidget(cur)
    cur.show()
    cur.finished.connect(lambda _r: order.append("closed"))
    assert dialogs.replace_modal(cur, lambda: order.append("next"))
    qtbot.waitUntil(ok(lambda: order == ["closed", "next"]))
    assert not cur.isVisible()


def test_replace_modal_noop_while_sending(qtbot, qapp):
    cur, order = QDialog(), []
    qtbot.addWidget(cur)
    cur.show()
    cur._sending = True
    assert not dialogs.replace_modal(cur, lambda: order.append("next"))
    qtbot.wait(50)
    assert cur.isVisible() and order == []
