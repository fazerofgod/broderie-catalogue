"""« Relais Wi-Fi USB » : entrée de la barre gauche, roue crantée et sélection de la page, Réglages › Clé,
état « occupé » partagé avec l'onglet, messages de mise à jour."""
from types import SimpleNamespace

from PySide6.QtWidgets import QListWidgetItem

from ui.settings import SettingsDialog
from ui.widgets.key_files_view import KeyFilesView, MotifRole, title_text
from ui.widgets.key_tab import KeyTab
from ui.widgets.key_update_dialog import KeyUpdateDialog

OLD, MID, NEW = "tdongle-1.2.0", "tdongle-1.3.0", "tdongle-1.9.0"


def ok(cond):
    return lambda: bool(cond())


def _online(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)


def test_label_and_state_follow_link(qtbot, dwin, ctx, key):
    lib = dwin.library
    _online(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: lib.keyfiles_item.treeWidget() is lib))
    it = lib.keyfiles_item
    assert it.text(0) == "Relais Wi-Fi USB" and title_text() == "Relais Wi-Fi USB" and it.text(1) == "Connecté"
    key.stop()
    ctx.dongle.check_now()
    qtbot.waitUntil(ok(lambda: it.text(1) == "Non connecté"), timeout=8000)


def test_gear_and_pattern_selection(qtbot, ctx):
    v = KeyFilesView(ctx)
    qtbot.addWidget(v)
    assert v.settings_btn.accessibleName() == "Réglages de la clé" and v.settings_btn.toolTip() == "Réglages de la clé"
    with qtbot.waitSignal(v.settings_tab_requested, timeout=1000):
        v.settings_btn.click()
    for name, m in (("A.EXP", SimpleNamespace(id=42)), ("B.EXP", None)):
        it = QListWidgetItem(name)
        it.setData(MotifRole, m)
        v.grid.addItem(it)
    got = []
    v.pattern_selected.connect(got.append)
    v.grid.item(1).setSelected(True)               # hors catalogue : rien
    assert got == []
    v.grid.clearSelection()
    v.grid.item(0).setSelected(True)
    assert got == [42]


def test_settings_key_has_every_action_and_shared_busy(qtbot, ctx, key):
    _online(qtbot, ctx, key)
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    tab = KeyTab(ctx)
    qtbot.addWidget(tab)
    page = d.pages["key"]
    names = (("usage", "wake_btn", "sleep_btn", "screen_btn", "identify_btn", "open_btn"),
             ("maintenance", "reboot_btn", "wipe_btn", "reset_btn"))
    for section, *attrs in names:
        assert all(hasattr(getattr(page, section), a) for a in attrs)
    assert page.usage.delay_box is None and tab.delay_box is not None     # un seul réglage de veille par écran
    assert page.update_row.check_btn.text() == "Vérifier la connexion" and page.update_row.update_btn.isHidden()
    qtbot.waitUntil(ok(lambda: page.usage.screen_btn.isEnabled() and tab.screen_btn.isEnabled()), timeout=8000)
    page.usage.screen_btn.click()
    assert not tab.screen_btn.isEnabled() and not tab.wipe_btn.isEnabled() and not page.maintenance.wipe_btn.isEnabled()
    qtbot.waitUntil(ok(lambda: not tab._ops.busy and tab.screen_btn.isEnabled()), timeout=8000)
    assert "écran" in tab.status.text().lower()


def test_update_row_and_service_messages(qtbot, ctx, key):
    key.reconfigure(firmware=OLD)
    ku = ctx.key_update
    ku.expected = NEW
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    row = d.pages["key"].update_row
    seen = []
    ku.changed.connect(lambda: seen.append(ku.installed))
    _online(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: ku.pending), timeout=8000)
    assert not row.update_btn.isHidden()
    assert "1.2.0 → 1.9.0" in row.label.text() and "mise à jour disponible (1.9.0)" in ku.version_line
    with qtbot.waitSignal(ku.changed, timeout=8000):           # nouvelle version installée, mise à jour toujours due
        key.reconfigure(firmware=MID)
        ctx.dongle.check_now()
    assert ku.pending and ku.installed == "1.3.0" and seen[-1] == "1.3.0"
    with qtbot.waitSignal(ku.changed, timeout=8000):           # clé oubliée : remise à zéro
        ctx.forget_key()
    assert not ku.pending and ku.status is None and ku.version_line == ""


def test_dialog_title_after_success(qtbot, ctx):
    dlg = KeyUpdateDialog(ctx)
    qtbot.addWidget(dlg)
    dlg._done(NEW)
    assert dlg.title.text() == "Logiciel de la clé à jour (1.9.0)"
