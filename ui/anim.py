"""Micro-animations : courtes, interruptibles, coupées si macOS demande de réduire les animations."""
from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QObject, QPropertyAnimation, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

FAST, NORMAL = 120, 180          # ms
MAX_H = 16777215                 # QWIDGETSIZE_MAX
_enabled: bool | None = None


def _system_allows() -> bool:
    if os.environ.get("QT_QPA_PLATFORM") in ("offscreen", "minimal"):
        return False
    if sys.platform != "darwin":
        return True
    try:
        out = subprocess.run(["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
                             capture_output=True, text=True, timeout=1).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True
    return out != "1"


def enabled() -> bool:
    global _enabled
    if _enabled is None:
        _enabled = _system_allows()
    return _enabled


def set_enabled(on: bool | None) -> None:
    """Force (True/False) ou relit le réglage système (None)."""
    global _enabled
    _enabled = on


def value(owner: QObject, start: float, end: float, on_value, on_done=None, ms: int = FAST,
          easing: QEasingCurve.Type = QEasingCurve.Type.OutCubic) -> QVariantAnimation | None:
    """Anime un nombre ; sans animation, applique directement la valeur finale."""
    if not enabled():
        on_value(end)
        if on_done:
            on_done()
        return None
    a = QVariantAnimation(owner)
    a.setDuration(ms)
    a.setEasingCurve(easing)
    a.setStartValue(float(start))
    a.setEndValue(float(end))
    a.valueChanged.connect(on_value)
    if on_done:
        a.finished.connect(on_done)
    a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return a


def stop(anim) -> None:
    """Arrête une animation ; elle a pu être détruite à sa fin (DeleteWhenStopped)."""
    if anim is None:
        return
    try:
        anim.stop()
    except RuntimeError:
        pass


def fade_in(w: QWidget, ms: int = NORMAL) -> None:
    """Fondu d'apparition ; l'effet est retiré à la fin (aucun coût de rendu ensuite)."""
    if not enabled() or not w.isVisible():
        return
    eff = QGraphicsOpacityEffect(w)
    eff.setOpacity(0.0)
    w.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"opacity", w)
    a.setDuration(ms)
    a.setStartValue(0.0)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)
    a.finished.connect(lambda: w.setGraphicsEffect(None) if w.graphicsEffect() is eff else None)
    a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


class Collapser(QObject):
    """Ouvre/ferme un widget en animant sa hauteur ; un nouvel appel interrompt l'animation en cours."""

    def __init__(self, target: QWidget) -> None:
        super().__init__(target)
        self._w = target
        self._anim = None
        self._gen = 0

    def set_open(self, on: bool, animate: bool = True) -> None:
        stop(self._anim)
        self._anim = None
        self._gen += 1
        gen, w = self._gen, self._w
        if not (animate and enabled() and w.parentWidget() and w.parentWidget().isVisible()):
            w.setMaximumHeight(MAX_H)
            w.setVisible(on)
            return
        start = w.height() if w.isVisible() else 0
        end = max(1, w.sizeHint().height()) if on else 0
        w.setVisible(True)

        def done() -> None:
            if gen == self._gen:
                w.setMaximumHeight(MAX_H)
                w.setVisible(on)

        self._anim = value(self, start, end, lambda v: w.setMaximumHeight(int(v)), done, NORMAL)
