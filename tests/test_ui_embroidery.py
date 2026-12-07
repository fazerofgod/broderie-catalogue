"""Marquer comme brodé (dialogue), annulation depuis l'Activité, alerte de stock dans le dialogue d'envoi."""
import pytest

from core import spools
from core.repos import EmbroideryLogRepo, SpoolMapRepo
from ui import dialogs, workflow_actions as wf
from ui.widgets.activity_panel import ActivityPanel
from ui.widgets.embroidered_dialog import EmbroideredDialog
from tests.test_ui_send import exp_ids, open_dialog, sim  # noqa: F401 - fixture `sim`


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)


@pytest.fixture
def assigned(ctx, dwin):
    """Un motif EXP dont le bloc 0 a une bobine neuve de 100 m."""
    pid = exp_ids(dwin, 1)[0]
    store = spools.get_store()
    sp = store.add(rgb="#112233", brand="Madeira", ref="1147", qty=1, length_m=100)
    SpoolMapRepo(ctx.db).set_assignments(pid, {0: sp.id})
    return pid, sp


def test_dialog_preview_then_mark_deducts_and_logs(qtbot, ctx, assigned, tmp_path):
    pid, sp = assigned
    photo = tmp_path / "p.png"
    from PySide6.QtGui import QImage
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    img.save(str(photo))
    dlg = EmbroideredDialog(ctx, [pid])
    qtbot.addWidget(dlg)
    qtbot.waitUntil(ok(lambda: "Madeira 1147 : −" in dlg.preview.text()), timeout=5000)
    assert "(reste" in dlg.preview.text()
    dlg.fabric.setText("lin")
    dlg.set_photo(str(photo))
    assert dlg.thumb.isVisibleTo(dlg)
    got = []
    ctx.sender.thread_deducted.connect(got.append)
    dlg.mark_btn.click()
    qtbot.waitUntil(ok(lambda: dlg.entries), timeout=5000)
    e = EmbroideryLogRepo(ctx.db).for_pattern(pid)[0]
    assert e.fabric == "lin" and e.photo_path and e.photo_path != str(photo) and photo.exists()
    assert spools.get_store().get(sp.id).used_m > 0
    assert dlg.result_text.startswith("Fil déduit : Madeira 1147")


def test_preview_warns_when_spool_runs_out(qtbot, ctx, assigned):
    pid, sp = assigned
    spools.get_store().update(sp.id, used_m=99.99)
    dlg = EmbroideredDialog(ctx, [pid])
    qtbot.addWidget(dlg)
    qtbot.waitUntil(ok(lambda: "épuisée" in dlg.preview.text()), timeout=5000)
    assert dlg.preview.property("tone") == "warn"


def test_open_mark_embroidered_removes_from_queue_and_undo_from_activity(qtbot, ctx, assigned):
    pid, sp = assigned
    panel = ActivityPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()
    wf.add_to_queue(ctx, [pid])
    assert len(panel.queue_rows) == 1
    dlg = wf.open_mark_embroidered(panel, ctx, [pid])
    qtbot.waitUntil(ok(lambda: "−" in dlg.preview.text()), timeout=5000)
    used0 = spools.get_store().get(sp.id).used_m
    dlg.mark_btn.click()
    qtbot.waitUntil(ok(lambda: dlg.entries), timeout=5000)
    assert not panel.queue_rows and spools.get_store().get(sp.id).used_m > used0
    rows = [r for r in panel.history_rows if hasattr(r, "undo_btn")]
    assert len(rows) == 1
    rows[0].undo_btn.click()
    qtbot.waitUntil(ok(lambda: not EmbroideryLogRepo(ctx.db).for_pattern(pid)), timeout=5000)
    assert spools.get_store().get(sp.id).used_m == pytest.approx(used0)
    qtbot.waitUntil(ok(lambda: not [r for r in panel.history_rows if hasattr(r, "undo_btn")]))


def test_history_filter_applies_to_journal(qtbot, ctx, assigned):
    pid, _sp = assigned
    EmbroideryLogRepo(ctx.db).add(pid, "x", "Rose éclatante", "2026-01-01", fabric="coton", hoop="13×18")
    panel = ActivityPanel(ctx)
    qtbot.addWidget(panel)
    panel.refresh_history()
    assert len(panel.history_rows) == 1
    panel.search.setText("zzz")
    assert not panel.history_rows
    panel.search.setText("eclat")
    assert len(panel.history_rows) == 1


def _shared_spool(ctx, ids, factor):
    from core import embroidery
    store = spools.get_store()
    sp = store.add(rgb="#112233", brand="Madeira", ref="1147", qty=1, length_m=100)
    for pid in ids:
        SpoolMapRepo(ctx.db).set_assignments(pid, {0: sp.id})
    need = sum(embroidery.spool_needs(ctx.db, store, pid)[sp.id] for pid in ids)
    store.update(sp.id, used_m=100 - need * factor)
    return sp


def test_send_dialog_shows_cumulative_low_stock_alert(qtbot, sim, ctx):  # noqa: F811
    ids = exp_ids(sim, 2)
    _shared_spool(ctx, ids, 1.9)               # le cumul des deux dépasse 50 %, pas chaque notice par motif (estimation de transfer plus large)
    dlg = open_dialog(qtbot, sim, ids)
    qtbot.waitUntil(ok(lambda: dlg._stock_alerts), timeout=5000)
    assert dlg.stock_label.isVisibleTo(dlg) and "Madeira 1147" in dlg.stock_label.text()
    assert dlg.block_reason() is None                                 # non bloquant


def test_send_dialog_alert_not_duplicated_with_transfer_notice(qtbot, sim, ctx):  # noqa: F811
    ids = exp_ids(sim, 1)
    _shared_spool(ctx, ids, 1.4)
    dlg = open_dialog(qtbot, sim, ids)
    qtbot.waitUntil(ok(lambda: dlg._stock_alerts), timeout=5000)
    assert any("Madeira 1147" in n for it in dlg.plan for n in it.notices)
    assert not dlg.stock_label.isVisibleTo(dlg)
