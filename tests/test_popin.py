"""Popins : dialogues intégrés dans la fenêtre hôte (ui/popin.py)."""
import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QLabel, QMainWindow, QMessageBox, QToolButton, QVBoxLayout

from ui import popin


@pytest.fixture
def host(qtbot):
    w = QMainWindow()
    qtbot.addWidget(w)
    w.resize(800, 600)
    w.show()
    qtbot.waitExposed(w)
    popin.install(w)
    yield w
    popin._open.clear()
    popin._host = None


def _dlg(parent):
    d = QDialog(parent)
    QVBoxLayout(d).addWidget(QLabel("contenu"))
    popin.embed(d)
    return d


def _visible(host, cls):
    return next(c for c in host.findChildren(cls) if c.isVisible())


def _layer(d):
    return d.parentWidget()


def test_without_host_stays_a_window(qtbot):
    popin._host = None
    d = _dlg(None)
    qtbot.addWidget(d)
    assert d.isWindow() and d.property("popin") is None


def test_with_host_is_embedded_and_layer_follows_visibility(host, qtbot):
    d = _dlg(host)
    layer = _layer(d)
    assert not d.isWindow() and layer.parentWidget() is host and not layer.isVisible()
    d.show()
    assert layer.isVisible() and d.isVisible() and layer.geometry() == host.rect()
    assert abs(d.geometry().center().x() - host.width() // 2) <= 1
    host.resize(500, 400)
    assert layer.geometry() == host.rect() and d.width() <= 500
    d.hide()
    assert not layer.isVisible()


def test_dismiss_by_escape_outside_and_close_button(host, qtbot):
    for how in ("esc", "outside", "x"):
        d = _dlg(host)
        d.show()
        if how == "esc":
            QTest.keyClick(d.focusWidget() or d, Qt.Key.Key_Escape)
            QApplication.processEvents()
        elif how == "outside":
            QTest.mouseClick(_layer(d), Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        else:
            btn = d.findChild(QToolButton)
            assert btn.accessibleName() == "Fermer"
            btn.click()
        assert d.result() == QDialog.DialogCode.Rejected and not d.isVisible(), how


@pytest.mark.parametrize("flag", ["_sending", "running", "_busy"])
def test_sending_blocks_dismissal(host, qtbot, flag):
    d = _dlg(host)
    setattr(d, flag, True)                                          # envoi, mise à jour de clé, job en cours
    d.show()
    QTest.mouseClick(_layer(d), Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    d.findChild(QToolButton).click()
    assert d.isVisible()


def test_exec_works_on_embedded_dialog(host, qtbot):
    d = _dlg(host)
    QTimer.singleShot(0, d.accept)
    assert d.exec() == QDialog.DialogCode.Accepted
    assert not _layer(d).isVisible()


def test_nested_popin_stacks_above(host, qtbot):
    a = _dlg(host)
    a.show()
    b = _dlg(a)
    b.show()
    assert _layer(b) is not _layer(a) and _layer(b).parentWidget() is host
    kids = host.children()
    assert kids.index(_layer(b)) > kids.index(_layer(a))
    assert popin._top_dialog() is b
    b.hide()
    assert popin._top_dialog() is a and _layer(a).isVisible()


def test_host_shortcuts_blocked_while_open(host, qtbot):
    hit = []
    QShortcut(QKeySequence("Ctrl+K"), host, activated=lambda: hit.append(1))
    inner = []
    d = _dlg(host)
    QShortcut(QKeySequence("Ctrl+J"), d, activated=lambda: inner.append(1))
    QTest.keyClick(host, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert hit == [1]
    d.show()
    QTest.keyClick(d, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(d, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert hit == [1] and inner == [1]
    d.hide()
    QTest.keyClick(host, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert hit == [1, 1]


def test_dialogs_helpers_embed(host, qtbot):
    from ui import dialogs
    seen = []

    def probe():
        box = _visible(host, QMessageBox)
        seen.append((not box.isWindow(), box.property("popin")))
        box.accept()

    QTimer.singleShot(0, probe)
    dialogs.notify(host, "t", "x")
    assert seen == [(True, True)]

    def type_text():
        dlg = _visible(host, QInputDialog)
        assert not dlg.isWindow()
        dlg.setTextValue("abc")
        dlg.accept()

    QTimer.singleShot(0, type_text)
    assert dialogs.ask_text(host, "t", "l", "x") == "abc"
    QTimer.singleShot(0, lambda: _visible(host, QInputDialog).reject())
    assert dialogs.pick_item(host, "t", "l", ["a", "b"]) is None


def test_unshown_host_leaves_dialog_a_window(qtbot):
    w = QMainWindow()
    qtbot.addWidget(w)
    popin.install(w)
    d = _dlg(w)
    qtbot.addWidget(d)
    assert d.isWindow() and d.property("popin") is None
    d.show()
    qtbot.waitExposed(d)
    QTest.keyClick(d, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not d.isVisible()


def test_destroyed_visible_dialog_is_purged_and_layers_stay_on_top(host, qtbot):
    from PySide6.QtWidgets import QPushButton
    d = _dlg(host)
    d.show()
    other = QPushButton("x", host)
    other.show()
    other.raise_()
    popin.raise_layers()
    kids = host.children()
    assert kids.index(_layer(d)) > kids.index(other)
    import shiboken6
    shiboken6.delete(d)
    assert popin.active() is None                                   # plus de raccourcis bloqués à vie


# --- popins adaptatives : la hauteur suit le contenu ----------------------------------------------------
def _list_dlg(parent, n):
    from PySide6.QtWidgets import QDialogButtonBox
    from ui.widgets.fit_list import FitList
    d = QDialog(parent)
    lay = QVBoxLayout(d)
    d.lst = FitList()
    d.lst.addItems([f"ligne {i}" for i in range(n)])
    lay.addWidget(d.lst)
    d.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    lay.addWidget(d.box)
    popin.embed(d)
    d.show()
    return d


def test_popin_height_follows_content_and_is_capped(host, qtbot):
    short, tall, huge = (_list_dlg(host, n) for n in (3, 20, 200))
    for d in (short, tall, huge):
        qtbot.addWidget(d)
    assert short.height() < tall.height()                             # 3 lignes : plus courte que 20
    assert tall.lst.verticalScrollBar().maximum() == 0                # 20 lignes tiennent : tout est montré
    assert huge.height() <= host.height() - popin.MARGIN             # plafonnée à la fenêtre
    assert huge.lst.verticalScrollBar().maximum() > 0                # seule la liste défile
    assert huge.box.isVisible() and huge.rect().contains(huge.box.geometry())   # boutons toujours visibles


def test_popin_refits_when_content_changes(host, qtbot):
    d = _list_dlg(host, 3)
    qtbot.addWidget(d)
    h = d.height()
    d.lst.addItems([f"plus {i}" for i in range(6)])
    qtbot.waitUntil(lambda: d.height() > h)
