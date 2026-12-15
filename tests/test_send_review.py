from types import SimpleNamespace

from PySide6.QtWidgets import QDialog

from core import transfer as t
from core.send_review import build_review
from ui.widgets.send_review import SendReviewDialog

REAL_CONFIRM = SendReviewDialog.confirm      # avant le patch autouse de conftest
STITCH = bytes([10, 0])
TRIM = bytes([0x80, 0x80, 0, 0])
JUMP = bytes([0x80, 0x04, 5, 5])
COLOR = bytes([0x80, 0x01, 0, 0])


def item(data: bytes, title="a") -> t.PlanItem:
    return t.PlanItem(source=SimpleNamespace(title=title, sha256=""), data=data)


def test_build_review_counts():
    rd = build_review(item(STITCH * 20 + JUMP + STITCH * 5 + TRIM + COLOR + STITCH * 5))
    assert rd is not None
    assert (rd.stitches, rd.jumps, rd.trims) == (30, 1, 1)
    assert rd.design.color_changes == 1 and rd.seconds > 0 and rd.report.ok_to_send


def test_build_review_invalid_returns_none():
    assert build_review(item(b"")) is None
    assert build_review(t.PlanItem(source=SimpleNamespace(title="x", sha256=""), send_path="/nonexistent.exp")) is None


def test_dialog_buttons(qtbot, monkeypatch):
    dlg = SendReviewDialog([item(STITCH * 20), item(STITCH * 8, "b")], ())
    qtbot.addWidget(dlg)
    assert dlg.send_btn.isEnabled() and dlg.names.count() == 2
    dlg.names.setCurrentRow(1)
    assert "8" in dlg.summary.text()
    for answer in (QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted):
        monkeypatch.setattr(SendReviewDialog, "exec", lambda self, a=answer: a)
        assert REAL_CONFIRM([item(STITCH * 20)], ()) is (answer == QDialog.DialogCode.Accepted)


def test_dialog_unavailable_still_sendable(qtbot):
    dlg = SendReviewDialog([item(b"")], ())
    qtbot.addWidget(dlg)
    assert dlg.send_btn.isEnabled() and dlg.reviews == [None]


def test_dialog_embeds_player_showing_whole_design(qtbot):
    from ui.widgets.stitch_player import StitchPlayer
    dlg = SendReviewDialog([item(STITCH * 20 + JUMP + STITCH * 5)], ())
    qtbot.addWidget(dlg)
    player = dlg.findChild(StitchPlayer)
    assert player is not None and player.pos == len(player.pb.steps)
