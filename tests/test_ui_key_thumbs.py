"""Page « Relais Wi-Fi USB » : tuiles « envoi… » provisoires et vignettes distantes des .EXP hors catalogue."""
import shutil

from core import key_setup
from core.key_client import DongleOutdated, KeyClient
from ui.widgets import key_files_view as kfv
from ui.widgets.key_files_view import KeyFilesView, PAGE_LIST


def ok(cond):
    return lambda: bool(cond())


def _open(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    dlg = KeyFilesView(ctx)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(ok(lambda: not dlg._sending and dlg.views.currentIndex() == PAGE_LIST
                       and "Lecture" not in dlg.status.text()), timeout=8000)
    return dlg


def _real_exp(demo_corpus, key, name):
    src = next(p for p in sorted(demo_corpus.rglob("*")) if p.suffix.lower() == ".exp")
    shutil.copy(src, key.root / name)


def _pix(dlg, stem):
    return next((dlg.grid.item(r).data(kfv.PixRole) for r in range(dlg.grid.count())
                 if dlg.grid.item(r).data(kfv.GroupRole).stem == stem), None)


def test_provisional_tiles_during_drop_then_replaced(qtbot, ctx, key, tmp_path, monkeypatch):
    monkeypatch.setattr(key_setup, "eject_if_mounted", lambda *a, **k: False)
    ctx.settings.set("key_drop_warning_off", True)
    dlg = _open(qtbot, ctx, key)
    files = []
    for n in ("UN.EXP", "DEUX.EXP"):
        (tmp_path / n).write_bytes(b"\x00" * 64)
        files.append(str(tmp_path / n))
    dlg.handle_paths(files)
    prov = [dlg.grid.item(r) for r in range(dlg.grid.count()) if dlg.grid.item(r).data(kfv.ProvRole) is not None]
    assert [i.text() for i in prov] == ["UN.EXP", "DEUX.EXP"]
    assert all(i.data(kfv.ProvRole) == -1 for i in prov)            # « En attente » tant que rien n'est parti
    qtbot.waitUntil(ok(lambda: not dlg._sending and (key.root / "DEUX.EXP").exists()), timeout=8000)
    items = [dlg.grid.item(r) for r in range(dlg.grid.count())]
    assert sorted(i.text() for i in items) == ["DEUX.EXP", "UN.EXP"]
    assert all(i.data(kfv.ProvRole) is None for i in items)         # vraies tuiles, plus de provisoires


def test_provisional_progress_rules(qtbot, ctx, key):
    dlg = _open(qtbot, ctx, key)
    dlg._prov_begin([(1, "A.EXP", 100), (2, "A.INF", 10), (3, "B.EXP", 100)])
    assert sorted(dlg._prov) == ["a", "b"]                          # un radical = une tuile
    dlg._prov_update(1, 50, 100)
    assert dlg._prov["a"].data(kfv.ProvRole) == 50 and dlg._prov["b"].data(kfv.ProvRole) == -1
    dlg._prov_update(3, 10, 100)
    assert dlg._prov["a"].data(kfv.ProvRole) == 100 and dlg._prov["b"].data(kfv.ProvRole) == 10
    dlg._prov_clear()
    assert dlg.grid.count() == 0


def test_catalog_send_tiles_then_refresh(qtbot, ctx, key, monkeypatch):
    dlg = _open(qtbot, ctx, key)
    monkeypatch.setattr(ctx.sender, "pending", lambda: [(1, "ENVOI.EXP", 64)])
    ctx.sender.started.emit(False)
    assert dlg._prov["envoi"].data(kfv.ProvRole) == -1
    ctx.sender.progress.emit(1, 1, "ENVOI.EXP", 32, 64, 32, 64)
    assert dlg._prov["envoi"].data(kfv.ProvRole) == 50
    ctx.sender.failed.emit("annulé")
    assert not dlg._prov and dlg.grid.count() == 0


def test_remote_thumb_rendered_and_disk_cache_reused(qtbot, ctx, key, demo_corpus, monkeypatch):
    _real_exp(demo_corpus, key, "HORS.EXP")
    calls = []
    real = KeyClient.download
    monkeypatch.setattr(KeyClient, "download", lambda self, n, *a, **k: calls.append(n) or real(self, n, *a, **k))
    dlg = _open(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: _pix(dlg, "HORS") is not None), timeout=8000)
    assert calls == ["HORS.EXP"] and not _pix(dlg, "HORS").isNull()
    dlg2 = _open(qtbot, ctx, key)                                    # nouvelle page : cache disque, pas de 2e téléchargement
    qtbot.waitUntil(ok(lambda: _pix(dlg2, "HORS") is not None), timeout=8000)
    assert calls == ["HORS.EXP"]


def test_old_firmware_keeps_pictogram_and_stops(qtbot, ctx, key, demo_corpus, monkeypatch):
    _real_exp(demo_corpus, key, "HORS.EXP")
    calls = []

    def outdated(self, name, *a, **k):
        calls.append(name)
        raise DongleOutdated("ancien", status=405)
    monkeypatch.setattr(KeyClient, "download", outdated)
    dlg = _open(qtbot, ctx, key)
    qtbot.waitUntil(ok(lambda: dlg._no_download), timeout=8000)
    dlg.refresh()
    qtbot.waitUntil(ok(lambda: "Lecture" not in dlg.status.text()), timeout=8000)
    qtbot.wait(200)
    assert calls == ["HORS.EXP"] and _pix(dlg, "HORS") is None
