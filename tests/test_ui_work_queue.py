"""File « À broder » de l'onglet Activité : ajout, ordre, ordre conseillé, « Tout envoyer… »."""
import pytest

from ui import dialogs, workflow_actions as wf
from ui.widgets.activity_panel import ActivityPanel
from tests.test_ui_send import exp_ids


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture
def panel(qtbot, ctx, dwin):
    p = ActivityPanel(ctx)
    qtbot.addWidget(p)
    p.show()
    return p


def test_empty_state_add_remove_clear(panel, ctx, dwin):
    assert panel.queue_empty.isVisibleTo(panel) and panel.queue_title.text() == "À broder (0)"
    ids = [m.id for m in dwin.grid.motifs.rows][:3]
    assert wf.add_to_queue(ctx, ids) == 3 and wf.add_to_queue(ctx, ids) == 0
    assert panel.queue_title.text() == "À broder (3)" and [r.pid for r in panel.queue_rows] == ids
    panel.queue_rows[0].remove_btn.click()
    assert [r.pid for r in panel.queue_rows] == ids[1:]
    panel.clear_queue_btn.click()
    assert not panel.queue_rows and panel.queue_empty.isVisibleTo(panel)


def test_reorder_and_send_all_emits_ids_in_order(panel, ctx, dwin):
    a, b, c = [m.id for m in dwin.grid.motifs.rows][:3]
    wf.add_to_queue(ctx, [a, b, c])
    panel.queue_rows[2].up_btn.click()
    panel.queue_rows[0].down_btn.click()
    assert [r.pid for r in panel.queue_rows] == [c, a, b]
    expected = [r.pid for r in panel.queue_rows]
    got = []
    panel.send_queue_requested.connect(got.append)
    panel.send_all_btn.click()
    assert got == [expected]


def test_suggested_order_applied_with_summary(qtbot, panel, ctx, dwin, monkeypatch):
    ids = [m.id for m in dwin.grid.motifs.rows][:3]
    wf.add_to_queue(ctx, ids)
    from core import work_order
    monkeypatch.setattr(work_order, "suggested_order", lambda db, store, i, sigs=None: list(reversed(i)))
    panel.order_btn.click()
    qtbot.waitUntil(ok(lambda: "changements de fil" in panel.order_note.text()), timeout=5000)
    assert [r.pid for r in panel.queue_rows] == list(reversed(ids))
    assert "→" in panel.order_note.text()
