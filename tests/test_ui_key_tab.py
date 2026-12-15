"""Page « Relais Wi-Fi USB » en vignettes (regroupement, renommage, verrous) et onglet « Clé USB » du panneau droit."""
import pytest

from core import contract as c, key_files as kf
from core.key_client import DongleOutdated, KeyClient
from ui import dialogs
from ui.widgets.key_files_view import GroupRole, KeyFilesView, PAGE_LIST
from ui.widgets.key_tab import KeyTab


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture
def cl(key):
    client = KeyClient(key.url)
    yield client
    client.close()


def _online(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)


def _view(qtbot, ctx, key):
    _online(qtbot, ctx, key)
    v = KeyFilesView(ctx)
    qtbot.addWidget(v)
    qtbot.waitUntil(ok(lambda: v.views.currentIndex() == PAGE_LIST and "Lecture" not in v.status.text()
                       and v.refresh_btn.isEnabled()), timeout=8000)
    return v


def _tab(qtbot, ctx, key):
    _online(qtbot, ctx, key)
    t = KeyTab(ctx)
    qtbot.addWidget(t)
    qtbot.waitUntil(ok(lambda: t.wipe_btn.isEnabled()), timeout=8000)
    return t


def _select(v, *stems):
    v.grid.clearSelection()
    for r in range(v.grid.count()):
        if v.grid.item(r).data(GroupRole).stem in stems:
            v.grid.item(r).setSelected(True)


def test_group_files_by_stem():
    f = [c.RemoteFile(n, 1, "") for n in ("A.BMP", "a.inf", "A.EXP", "B.EXP", "C.INF")]
    g = kf.group_files(f)
    assert [x.stem for x in g] == ["A", "B", "C"]
    assert g[0].names == ["A.EXP", "a.inf", "A.BMP"] and g[0].size == 3 and g[0].has(".INF") and g[0].has(".BMP")
    assert g[2].main.name == "C.INF"


def test_view_one_tile_per_stem_and_delete_group(qtbot, ctx, key, cl, monkeypatch):
    for n in ("FLEUR.EXP", "FLEUR.INF", "FLEUR.BMP", "ROSE.EXP"):
        cl.upload(n, b"x" * 10)
    v = _view(qtbot, ctx, key)
    assert v.grid.count() == 2 and v.grid.item(0).data(GroupRole).size == 30
    _select(v, "FLEUR")
    seen = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: seen.append(a) or True)
    assert v.delete_selected()
    assert "FLEUR.INF" in seen[0][3] and "FLEUR.BMP" in seen[0][3]
    qtbot.waitUntil(ok(lambda: v.grid.count() == 1), timeout=8000)
    assert sorted(f.name for f in cl.files()) == ["ROSE.EXP"]


def test_view_rename_group_and_menu(qtbot, ctx, key, cl, monkeypatch):
    for n in ("FLEUR.EXP", "FLEUR.INF", "FLEUR.BMP"):
        cl.upload(n, b"x" * 10)
    v = _view(qtbot, ctx, key)
    _select(v, "FLEUR")
    assert [a.text() for a in v.build_menu().actions()] == ["Renommer…", "Supprimer…"]
    monkeypatch.setattr(dialogs, "ask_text", lambda *a: "ROSE")
    assert v.rename_selected()
    qtbot.waitUntil(ok(lambda: "renommé" in v.status.text()), timeout=8000)
    assert sorted(f.name for f in cl.files()) == ["ROSE.BMP", "ROSE.EXP", "ROSE.INF"] and v.grid.count() == 1


def test_view_actions_locked_while_sending(qtbot, ctx, key, cl):
    cl.upload("A.EXP", b"x" * 10)
    v = _view(qtbot, ctx, key)
    _select(v, "A")
    v._sync_buttons()
    assert v.delete_btn.isEnabled() and v.rename_btn.isEnabled() and v.refresh_btn.isEnabled()
    ctx.sender._running = True
    ctx.sender.running_changed.emit(True)
    assert not any(b.isEnabled() for b in (v.refresh_btn, v.delete_btn, v.rename_btn, v.reboot_btn))
    assert not v.delete_selected()
    ctx.sender._running = False
    ctx.sender.running_changed.emit(False)
    ctx.key_busy = True
    v._sync_buttons()
    assert not v.delete_btn.isEnabled() and not v.refresh_btn.isEnabled()
    ctx.key_busy = False


def test_tab_state_and_wipe_confirmed(qtbot, ctx, key, cl, monkeypatch):
    for n in ("A.EXP", "A.INF", "B.EXP"):
        cl.upload(n, b"x" * 10)
    t = _tab(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: "2 motifs" in t.storage_label.text()), timeout=8000)
    assert "Logiciel" in t.fw_label.text()
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a) or False)
    assert not t.wipe() and "2 motifs" in asked[0][2] and len(cl.files()) == 3     # refus : rien n'est effacé
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert t.wipe()
    qtbot.waitUntil(ok(lambda: not cl.files() and "supprimé" in t.status.text()), timeout=8000)
    assert not t.wipe_btn.isEnabled() or t._ops.busy is False


def test_tab_storage_internal(qtbot, ctx, key, cl):
    key.reconfigure(storage="flash", capacity=9 * 1024 * 1024)
    t = _tab(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: "mémoire interne" in t.storage_label.text() and "sur 9 Mo" in t.storage_label.text()),
                    timeout=8000)


def test_tab_sleep_after_and_outdated(qtbot, ctx, key, monkeypatch):
    t = _tab(qtbot, ctx, key)
    calls = []
    monkeypatch.setattr(KeyClient, "sleep", lambda self, after_s=None: calls.append(after_s))
    t.delay_box.setCurrentIndex(t.delay_box.findData(300))
    t.usage._delay_chosen(t.delay_box.currentIndex())
    qtbot.waitUntil(ok(lambda: calls == [300]), timeout=8000)
    qtbot.waitUntil(ok(lambda: not t._ops.busy), timeout=8000)

    def old(self):
        raise DongleOutdated("x")
    monkeypatch.setattr(KeyClient, "wipe", old)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert t.wipe()
    qtbot.waitUntil(ok(lambda: "firmware" in t.status.text()), timeout=8000)
    assert t.status.property("tone") == "error"


def test_tab_locked_while_sending_or_without_key(qtbot, ctx, key):
    t = _tab(qtbot, ctx, key)
    ctx.sender._running = True
    ctx.sender.running_changed.emit(True)
    assert not t.wipe_btn.isEnabled() and not t.reboot_btn.isEnabled() and not t.wipe()
    ctx.sender._running = False
    ctx.sender.running_changed.emit(False)
    ctx.forget_key()
    qtbot.waitUntil(ok(lambda: not t.wipe_btn.isEnabled()), timeout=8000)
    assert not t.open_btn.isEnabled() and "Aucune clé" in t.link_label.text()


def test_main_window_has_key_tab(dwin):
    assert [x.id for x in dwin.right.tabs][2] == "key" and dwin.key_tab.parent() is not None
