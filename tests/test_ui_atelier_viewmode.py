"""Affichage exclusif Formes | Fil | Lignes de points : une seule source (`prefs["view_mode"]`), la scène change, jamais le modèle."""
import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.atelier.digitize import PathSource
from tests.test_ui_atelier_lot6 import make_plain, make_vector, n_hist
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage


@pytest.fixture
def atelier(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(1000, 800)
    p.show()
    page_mod.clipboard.clear()
    p.doc.page.objects += [make_vector(), make_plain()]
    p._reload()
    return p


def items(p):
    return p.view.stitch_items()


def test_segments_drive_prefs_menu_and_view(atelier):
    p, sb = atelier, atelier.statusbar
    assert p.prefs["view_mode"] == "lines" and sb.view_mode.buttons["lines"].isChecked()
    for mode in ("shapes", "thread", "lines"):
        sb.view_mode.buttons[mode].click()
        assert p.prefs["view_mode"] == p.view.view_mode == mode
        assert [p.cmd[f"view_{m}"].isChecked() for m in ("shapes", "thread", "lines")] == [m == mode for m in ("shapes", "thread", "lines")]
        assert all((it.mode3d, it.show_shapes) == (mode == "thread", mode == "shapes") for it in items(p))
    p.cmd["view_shapes"].setChecked(True)                           # depuis le menu : le segment suit
    assert sb.view_mode.buttons["shapes"].isChecked() and not sb.view_mode.buttons["lines"].isChecked()
    p.cmd["view_shapes"].trigger()                                  # re-cliquer le coché ne le décoche pas
    assert p.cmd["view_shapes"].isChecked()


def test_ctrl_y_cycles(atelier):
    p = atelier
    p.setFocus()
    seen = []
    for _ in range(4):
        p.cmd["view_cycle"].trigger()
        seen.append(p.prefs["view_mode"])
    assert seen == ["shapes", "thread", "lines", "shapes"]
    assert p.cmd["view_cycle"].shortcut() == QKeySequence("Ctrl+Y")


def test_shapes_path_for_sourced_object_and_fallback(atelier):
    p = atelier
    p.set_view_mode("shapes")
    sourced, plain = items(p)[0], items(p)[1]
    assert sourced.obj.source is not None and plain.obj.source is None
    shapes = sourced._shape_paths()
    assert shapes and not shapes[0][1].isEmpty()
    r, rect = shapes[0][1].boundingRect(), sourced.boundingRect()
    assert rect.adjusted(-8, -8, 8, 8).contains(r)                  # placé comme les points (mêmes miroir, rotation, translation)
    assert plain._shape_paths() == []                                # fichier de points : retombe sur les traits
    p.grab()
    sourced.obj.angle += 50
    sourced.refresh()
    assert sourced._shapes is None                                   # cache reconstruit au changement


def test_shapes_follow_transform(atelier):
    p = atelier
    o = items(p)[0].obj
    o.angle, o.mirror_x, o.dx, o.dy = 30, True, 120, -40
    it = items(p)[0]
    it.refresh()
    p.set_view_mode("shapes")
    assert it.boundingRect().adjusted(-8, -8, 8, 8).contains(it._shape_paths()[0][1].boundingRect())


def test_switching_never_changes_data(atelier):
    p = atelier
    sig, n = [bytes(repr(o.pattern.stitches), "utf8") for o in p.doc.page.objects], n_hist(p)
    for mode in ("shapes", "thread", "lines"):
        p.set_view_mode(mode)
        p.grab()
    assert [bytes(repr(o.pattern.stitches), "utf8") for o in p.doc.page.objects] == sig and n_hist(p) == n


def test_keyboard_left_right(atelier):
    p, sw = atelier, atelier.statusbar.view_mode
    assert sw.focusPolicy() == Qt.FocusPolicy.TabFocus and sw.accessibleName()
    assert all(b.accessibleName() for b in sw.buttons.values())
    QTest.keyClick(sw, Qt.Key.Key_Left)
    assert p.prefs["view_mode"] == "thread"
    QTest.keyClick(sw, Qt.Key.Key_Left)
    QTest.keyClick(sw, Qt.Key.Key_Left)                              # bout de course : reste sur Formes
    assert p.prefs["view_mode"] == "shapes"
    QTest.keyClick(sw, Qt.Key.Key_Right)
    assert p.prefs["view_mode"] == "thread"


def test_persistence_and_migration(qtbot, ctx):
    ctx.settings.set("atelier_show_shapes", True)
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    assert p.prefs["view_mode"] == "shapes"                         # ancienne bascule migrée
    p.set_view_mode("thread")
    q = AtelierPage(ctx=ctx)
    qtbot.addWidget(q)
    assert ctx.settings.get("atelier_view_mode", None) == "thread" and q.prefs["view_mode"] == "thread"
    ctx.settings.set("atelier_view_mode", "n'importe quoi")
    r = AtelierPage(ctx=ctx)
    qtbot.addWidget(r)
    assert r.prefs["view_mode"] == "lines"


@pytest.mark.parametrize("w", [640, 900, 1400])
def test_switch_never_elided(atelier, w):
    p = atelier
    p.statusbar.say("x" * 300)
    p.resize(w, 700)
    QApplication.processEvents()
    sb, sw = p.statusbar, p.statusbar.view_mode
    assert sw.isVisibleTo(sb) and QRect(0, 0, sb.width(), sb.height()).contains(sw.geometry())
    for b in sw.buttons.values():
        assert b.width() >= b.sizeHint().width() and b.fontMetrics().horizontalAdvance(b.text()) <= b.width()
