"""Section « Corrections » : ligne de bibliothèque, portée, dialogue, application, gabarit de cadre."""
from __future__ import annotations

import pytest

from core import corrections, grouping, machine
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.repos import MotifRepo
from tests.helpers_send import make_pattern
from tests.test_ui_alerts import ok, pick, row_motif
from tests.test_ui_sizes import write_exp
from ui import dialogs, state as st
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow
from ui.widgets.correction_dialog import CorrectionDialog
from ui.widgets.send_dialog import KEY_HOOPS

FILT = dict(inclure_illisibles=False)


@pytest.fixture(autouse=True)
def _reset_machine():
    yield
    machine.set_active(None)


@pytest.fixture
def fwin(qtbot, ctx, tmp_path):
    root = tmp_path / "fix"
    make_pattern(root / "ok.exp", seed=1, n=60)
    write_exp(root / "large.exp", 300, 180)
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    ctx.settings.set(KEY_GROUPING, GROUPING_VERSION)
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: w.state.total == 2 and not w.state.query_pending), timeout=8000)
    return w


def goto_fix(qtbot, w, total=1):
    pick(w, w.library.fix_item)
    qtbot.waitUntil(ok(lambda: w.state.scope == st.SCOPE_FIX and w.state.total == total
                       and not w.state.query_pending), timeout=8000)


def test_grouping_version():
    assert GROUPING_VERSION == 4


def test_row_counts_and_scope(qtbot, fwin):
    assert fwin.library.fix_item.text(1) == "1"
    goto_fix(qtbot, fwin)
    assert [m.title for m in fwin.grid.motifs.rows] == ["large"]
    assert fwin.fix_banner.isVisible() and "1 motif" in fwin.fix_banner.label.text()


def test_dialog_lists_proposals_and_applies(qtbot, fwin, ctx):
    goto_fix(qtbot, fwin)
    m = row_motif(fwin, "large")
    dlg = CorrectionDialog(ctx, m, fwin)
    qtbot.addWidget(dlg)
    assert {f.kind for f in dlg.fixes} >= {"scale", "hoop"}
    dlg.radios[[f.kind for f in dlg.fixes].index("scale")].setChecked(True)
    assert dlg.before.pixmap() is not None and not dlg.after.pixmap().isNull()
    got = []
    dlg.applied.connect(got.append)
    dlg.apply_btn.click()
    assert corrections.get(ctx.db.connection(), m.id) is not None and got
    repo = MotifRepo(ctx.db)
    assert repo.count(Filtres(alerts_only=True, **FILT)) == 0
    assert repo.count(Filtres(fix_only=True, **FILT)) == 1
    dlg2 = CorrectionDialog(ctx, m, fwin)
    qtbot.addWidget(dlg2)
    assert dlg2.remove_btn.isVisibleTo(dlg2) is True
    dlg2.remove_btn.click()
    assert corrections.get(ctx.db.connection(), m.id) is None


def test_hoop_adds_template(qtbot, fwin, ctx, monkeypatch):
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    m = row_motif(fwin, "large")
    dlg = CorrectionDialog(ctx, m, fwin)
    qtbot.addWidget(dlg)
    dlg.radios[[f.kind for f in dlg.fixes].index("hoop")].setChecked(True)
    dlg.apply_btn.click()
    hoops = ctx.settings.get(KEY_HOOPS)
    assert len(hoops) == len(machine.PROFILE.hoops) + 1 and hoops[-1]["width"] >= 300
    assert MotifRepo(ctx.db).count(Filtres(fix_only=True, **FILT)) == 0


def test_thread_toast_connected(qtbot, fwin, ctx):
    ctx.sender.thread_deducted.emit("Fil déduit : test")
    assert fwin.toast.label.text().replace("\u00a0", " ").replace("\u202f", " ") == "Fil déduit : test"
