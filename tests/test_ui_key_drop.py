"""Explorateur de la clé : dépôt libre de fichiers (alerte « Transfert libre », envoi, refus)."""
from core import key_setup
from ui.widgets.key_files_view import KeyFilesView, PAGE_ALERT, PAGE_LIST


def ok(cond):
    return lambda: bool(cond())


def _open(qtbot, ctx, key, parent=None):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    dlg = KeyFilesView(ctx, parent)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(ok(lambda: not dlg._sending and dlg.views.currentIndex() == PAGE_LIST and "Lecture" not in dlg.status.text()),
                    timeout=8000)
    return dlg


def _exp(tmp_path, name="DROP.EXP"):
    p = tmp_path / name
    p.write_bytes(b"\x00" * 64)
    return str(p)


def _no_eject(monkeypatch):
    monkeypatch.setattr(key_setup, "eject_if_mounted", lambda *a, **k: False)


def test_drop_shows_alert_with_secure_disabled_for_unknown_file(qtbot, ctx, key, tmp_path):
    dlg = _open(qtbot, ctx, key)
    dlg.handle_paths([_exp(tmp_path)])
    assert dlg.views.currentIndex() == PAGE_ALERT
    assert dlg.alert_title.text() == "Transfert libre"
    assert not dlg.secure_btn.isEnabled() and "pas dans votre catalogue" in dlg.secure_btn.toolTip()
    dlg.cancel_btn.click()
    assert dlg.views.currentIndex() == PAGE_LIST and dlg._pending == []


def test_secure_button_enabled_for_catalogue_file_and_emits(qtbot, dwin, ctx, key, demo_corpus):
    dlg = _open(qtbot, ctx, key)
    exp = next(p for p in demo_corpus.rglob("*") if p.suffix.lower() == ".exp")
    dlg.handle_paths([str(exp)])
    assert dlg.secure_btn.isEnabled()
    with qtbot.waitSignal(dlg.secure_send_requested) as sig:
        dlg.secure_btn.click()
    assert sig.args[0] and all(isinstance(i, int) for i in sig.args[0])
    assert dlg.views.currentIndex() == PAGE_LIST and dlg._pending == []


def test_warning_off_skips_alert_and_uploads(qtbot, ctx, key, tmp_path, monkeypatch):
    _no_eject(monkeypatch)
    ctx.settings.set("key_drop_warning_off", True)
    dlg = _open(qtbot, ctx, key)
    dlg.handle_paths([_exp(tmp_path, "DIRECT.EXP")])
    assert dlg.views.currentIndex() != PAGE_ALERT
    qtbot.waitUntil(ok(lambda: (key.root / "DIRECT.EXP").exists() and not dlg._sending), timeout=8000)


def test_continue_uploads_and_persists_checkbox(qtbot, ctx, key, tmp_path, monkeypatch):
    _no_eject(monkeypatch)
    dlg = _open(qtbot, ctx, key)
    dlg.handle_paths([_exp(tmp_path, "GO.EXP")])
    dlg.never_box.setChecked(True)
    dlg.go_btn.click()
    assert dlg.bar.isVisible() or dlg._sending
    assert ctx.settings.get("key_drop_warning_off") is True
    qtbot.waitUntil(ok(lambda: (key.root / "GO.EXP").exists() and not dlg._sending), timeout=8000)
    qtbot.waitUntil(ok(lambda: any(dlg.grid.item(r).text() == "GO.EXP" for r in range(dlg.grid.count()))))
    assert "1 fichier envoyé" in dlg.status.text()


def test_continue_without_checkbox_keeps_warning(qtbot, ctx, key, tmp_path, monkeypatch):
    _no_eject(monkeypatch)
    dlg = _open(qtbot, ctx, key)
    dlg.handle_paths([_exp(tmp_path, "KEEP.EXP")])
    dlg.go_btn.click()
    assert not ctx.settings.get("key_drop_warning_off")
    qtbot.waitUntil(ok(lambda: (key.root / "KEEP.EXP").exists() and not dlg._sending), timeout=8000)


def test_refused_extension_is_listed(qtbot, ctx, key, tmp_path, monkeypatch):
    _no_eject(monkeypatch)
    ctx.settings.set("key_drop_warning_off", True)
    dlg = _open(qtbot, ctx, key)
    bad = tmp_path / "note.txt"
    bad.write_text("x")
    dlg.handle_paths([str(bad), _exp(tmp_path, "OK1.EXP")])
    qtbot.waitUntil(ok(lambda: "note.txt" in dlg.status.text()), timeout=8000)
    assert (key.root / "OK1.EXP").exists() and not (key.root / "note.txt").exists()
    assert "✗ note.txt" in dlg.status.text()


def test_conflict_asks_overwrite(qtbot, ctx, key, tmp_path, monkeypatch):
    from ui import dialogs
    _no_eject(monkeypatch)
    ctx.settings.set("key_drop_warning_off", True)
    dlg = _open(qtbot, ctx, key)
    p = _exp(tmp_path, "TWICE.EXP")
    dlg.handle_paths([p])
    qtbot.waitUntil(ok(lambda: (key.root / "TWICE.EXP").exists() and not dlg._sending), timeout=8000)
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(1) or True)
    (tmp_path / "TWICE.EXP").write_bytes(b"\x01" * 80)
    dlg.handle_paths([p])
    qtbot.waitUntil(ok(lambda: asked and (key.root / "TWICE.EXP").stat().st_size == 80), timeout=8000)


# --- loader, annulation, exclusion mutuelle -----------------------------------------------------------------
def _big(tmp_path, name="BIG.EXP", size=300 * 1024):
    p = tmp_path / name
    p.write_bytes(b"\x01" * size)
    return str(p)


def test_upload_progress_is_determinate_and_increasing(qtbot, ctx, key, tmp_path, monkeypatch):
    _no_eject(monkeypatch)
    ctx.settings.set("key_drop_warning_off", True)
    dlg = _open(qtbot, ctx, key)
    seen = []
    orig = dlg._on_progress
    monkeypatch.setattr(dlg, "_on_progress", lambda d, t, x: (seen.append((d, t, dlg.bar.maximum(), x)), orig(d, t, x)))
    dlg.handle_paths([_big(tmp_path)])
    assert dlg.stop_btn.isVisible() or dlg._sending
    qtbot.waitUntil(ok(lambda: (key.root / "BIG.EXP").exists() and not dlg._sending), timeout=15000)
    assert len(seen) >= 2 and seen[-1][0] == seen[-1][1] == 300 * 1024
    assert [d for d, *_ in seen] == sorted(d for d, *_ in seen)
    assert all(t == 300 * 1024 for _d, t, _m, _x in seen) and "BIG.EXP" in seen[0][3]
    assert not dlg.bar.isVisible() and not dlg.stop_btn.isVisible()
    assert not ctx.key_busy and not ctx.dongle.suspended


def test_upload_cancel_is_clean_and_resumes_polling(qtbot, ctx, key, tmp_path, monkeypatch):
    _no_eject(monkeypatch)
    key.config.rate_bps = 64 * 1024
    ctx.settings.set("key_drop_warning_off", True)
    dlg = _open(qtbot, ctx, key)
    dlg.handle_paths([_big(tmp_path, "SLOW.EXP", 600 * 1024)])
    assert ctx.key_busy and ctx.dongle.suspended
    qtbot.waitUntil(ok(lambda: dlg.bar.value() > 0), timeout=8000)
    dlg.stop_btn.click()
    qtbot.waitUntil(ok(lambda: not dlg._sending), timeout=15000)
    assert "annulé" in dlg.status.text() and "avant l'arrêt" in dlg.status.text()
    assert dlg.views.currentIndex() == PAGE_LIST
    assert not ctx.key_busy and not ctx.dongle.suspended


def test_sender_refused_while_key_busy(ctx, key):
    from core import transfer as t
    ctx.use_network(key.url)
    ctx.key_busy = True
    src = t.SendSource(title="X", path="/tmp/X.exp", sha256="0" * 64, format="exp")
    assert ctx.sender.start([t.PlanItem(source=src)]) is False
    assert not ctx.sender.running and not ctx.dongle.suspended


def test_send_dialog_explains_free_upload_in_progress(qtbot, dwin, ctx, key):
    from tests.test_ui_send import exp_ids, open_dialog
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    dlg = open_dialog(qtbot, dwin, exp_ids(dwin, 1))
    dlg.warn_box.setChecked(True)
    dlg.confirm_box.setChecked(True)
    ctx.key_busy = True
    try:
        assert dlg.start_send() is False and "Relais Wi-Fi USB" in dlg.block_label.text()
    finally:
        ctx.key_busy = False
    dlg.reject()
