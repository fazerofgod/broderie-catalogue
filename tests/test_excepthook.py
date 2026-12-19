"""Hook d'exception : jamais de boucle modale dans le hook (crash SIGSEGV de QBackingStore::flush, macOS 11 Intel)."""
from __future__ import annotations

import sys
import threading

from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

import main


class _Splash:
    closed = 0

    def close(self) -> None:
        _Splash.closed += 1


def _boxes() -> list[QMessageBox]:
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]


def _raise_into_hook() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        sys.excepthook(*sys.exc_info())


def test_error_in_paint_event_is_reported_later_without_modal_loop(qtbot, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)          # rétabli après le test
    monkeypatch.setattr(QMessageBox, "exec", lambda self: (_ for _ in ()).throw(AssertionError("exec() interdit")))
    main._install_excepthook(_Splash())
    seen = []

    class Bad(QWidget):
        def paintEvent(self, _e) -> None:
            _raise_into_hook()
            seen.append(len(_boxes()))                              # rien d'ouvert pendant le dessin

    w = Bad()
    qtbot.addWidget(w)
    w.show()
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen[0] == 0
    qtbot.waitUntil(lambda: len(_boxes()) == 1, timeout=3000)
    box = _boxes()[0]
    assert "boom" in box.detailedText() and _Splash.closed >= 1
    _raise_into_hook()                                              # erreur répétée : pas de deuxième boîte
    qtbot.wait(50)
    assert len(_boxes()) == 1
    box.done(0)
    qtbot.waitUntil(lambda: not _boxes(), timeout=3000)


def test_error_in_worker_thread_opens_box_in_ui_thread(qtbot, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    main._install_excepthook(_Splash())
    t = threading.Thread(target=_raise_into_hook)
    t.start()
    t.join()
    qtbot.waitUntil(lambda: len(_boxes()) == 1, timeout=3000)
    box = _boxes()[0]
    assert box.thread() is QApplication.instance().thread()
    box.done(0)
    qtbot.waitUntil(lambda: not _boxes(), timeout=3000)
