"""Onglet Activité : historique des envois (recherche, suppression d'une ligne, « Tout vider »)."""
import pytest
from PySide6.QtCore import Qt

from ui import dialogs
from ui.widgets.activity_panel import ActivityPanel


@pytest.fixture
def panel(qtbot, ctx):
    h = ctx.history
    for name in ("ALPHA.EXP", "BETA.EXP"):
        h.finish(h.start(None, name, name, "simulation", True), "ok")
    p = ActivityPanel(ctx)
    qtbot.addWidget(p)
    p.show()
    p.refresh_history()
    return p


def test_search_filters_and_shows_empty_states(panel):
    assert len(panel.history_rows) == 2 and panel.clear_history_btn.isVisibleTo(panel)
    panel.search.setText("alp")
    assert len(panel.history_rows) == 1
    panel.search.setText("zzz")
    assert not panel.history_rows and panel.history_empty.text() == "Aucun résultat."
    assert not panel.clear_history_btn.isVisibleTo(panel)


def test_delete_one_row(panel, ctx):
    panel.history_rows[0].delete_btn.click()
    assert len(panel.history_rows) == 1 and len(ctx.history.recent(30)) == 1


def test_clear_all_asks_confirmation(panel, ctx, monkeypatch):
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    panel.clear_history_btn.click()
    assert len(panel.history_rows) == 2
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    panel.clear_history_btn.click()
    assert not panel.history_rows and panel.history_empty.text() == "Aucun envoi enregistré."
    assert not panel.clear_history_btn.isVisibleTo(panel) and ctx.history.recent(30) == []


def test_narrow_right_panel_nothing_overflows(qtbot, dwin, ctx):
    """Panneau droit à 290 px, file « À broder » non vide : rien ne déborde, onglets lisibles ou élidés."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QAbstractButton, QLabel, QLineEdit, QWidget
    from core.repos import WorkQueueRepo
    from ui import workflow_actions as wf
    ids = [r[0] for r in ctx.db.connection().execute("SELECT id FROM pattern LIMIT 4")]
    WorkQueueRepo(ctx.db).add(ids)
    wf.bus.queue_changed.emit()
    dwin.resize(1280, 800)
    for t in dwin.right.tabs:                  # les 4 onglets visibles (cas le plus large : relais + favoris)
        dwin.right.set_tab_visible(t.id, True)
    dwin.show_tab("activity")
    dwin.right.setFixedWidth(290)
    qtbot.wait(300)
    page = dwin.right.stack.currentWidget()
    assert page.isVisible() and len(page.queue_rows) == len(ids) > 1
    view = dwin.right.stack.rect()
    for w in page.findChildren(QWidget):
        if isinstance(w, (QAbstractButton, QLineEdit, QLabel)) and w.isVisibleTo(page):
            r = w.rect().translated(w.mapTo(dwin.right.stack, QPoint(0, 0)))
            assert r.left() >= view.left() and r.right() <= view.right(), (type(w).__name__, w.text() if hasattr(w, "text") else "", r)
    strip = dwin.right.strip
    widths = strip._widths()
    assert abs(sum(widths) - (strip.width() - 16)) < 1
    from PySide6.QtGui import QFontMetricsF
    for i, w in enumerate(widths):       # chaque libellé tient dans son onglet, sinon il est élidé (« … »)
        if w:
            fm = QFontMetricsF(strip._font(True))
            el = fm.elidedText(strip._label(i), Qt.TextElideMode.ElideRight, w - 4)
            assert el == strip._label(i) or el.endswith("…")
    assert all(strip._rect(i).left() >= 8 and strip._rect(i).right() <= strip.width() - 8 + 1 for i in range(len(widths)) if widths[i])
