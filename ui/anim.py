"""Micro-animations : courtes, interruptibles, coupées si macOS demande de réduire les animations."""
from __future__ import annotations

import os
import subprocess
import sys
import threading

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QObject, QPoint, QPropertyAnimation,
                            QVariantAnimation)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

QUICK, FAST, NORMAL, POPUP = 90, 120, 180, 150          # ms : tap, survol / fondu, panneaux, menus déroulants
MAX_H = 16777215                 # QWIDGETSIZE_MAX
_enabled: bool | None = None


def _headless() -> bool:
    return os.environ.get("QT_QPA_PLATFORM") in ("offscreen", "minimal")


def _system_allows() -> bool:
    if _headless():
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


def refresh_async() -> None:
    """Relit « Réduire les animations » dans un fil (le sous-processus ne bloque pas l'interface)."""
    if _headless():
        return

    def work() -> None:
        global _enabled
        _enabled = _system_allows()           # affectation atomique ; lue seulement par le fil principal

    threading.Thread(target=work, daemon=True).start()


def set_enabled(on: bool | None) -> None:
    """Force (True/False) ou relit le réglage système (None)."""
    global _enabled
    _enabled = on


def follow(settings) -> None:
    """Réglage « Animations » (Réglages › Interface) : réduites d'office, ou suivre macOS (défaut)."""
    set_enabled(False if settings.get("reduce_animations") else None)


def value(owner: QObject, start: float, end: float, on_value, on_done=None, ms: int = FAST,
          easing: QEasingCurve.Type = QEasingCurve.Type.OutQuint) -> QVariantAnimation | None:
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


def geometry(w: QWidget, target, on_done=None, ms: int = 260) -> QPropertyAnimation | None:
    """Déplace et redimensionne `w` (fenêtre comprise) vers `target` ; sans animation, saut direct."""
    if not enabled():
        w.setGeometry(target)
        if on_done:
            on_done()
        return None
    a = QPropertyAnimation(w, b"geometry", w)
    a.setDuration(ms)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)          # départ franc, arrivée douce, comme le zoom de macOS
    a.setStartValue(w.geometry())
    a.setEndValue(target)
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
    a.setEasingCurve(QEasingCurve.Type.OutQuint)
    a.finished.connect(lambda: w.setGraphicsEffect(None) if w.graphicsEffect() is eff else None)
    a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def fade_out(w: QWidget, ms: int = FAST, on_done=None) -> QPropertyAnimation | None:
    """Fondu de sortie ; `on_done` (ex. `w.hide`) est appelé à la fin, ou tout de suite sans animation."""
    if not enabled() or not w.isVisible():
        if on_done:
            on_done()
        return None
    eff = QGraphicsOpacityEffect(w)
    eff.setOpacity(1.0)
    w.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"opacity", w)
    a.setDuration(ms)
    a.setStartValue(1.0)
    a.setEndValue(0.0)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)

    def done() -> None:
        if w.graphicsEffect() is eff:
            w.setGraphicsEffect(None)
        if on_done:
            on_done()

    a.finished.connect(done)
    a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return a


def pulse(w: QWidget, ms: int = 2 * FAST, depth: float = 0.45) -> None:
    """Petite pulsation (creux d'opacité puis retour) : signale qu'une valeur affichée vient de changer.

    Pour compteurs et titres : `anim.pulse(label)` après `label.setText(...)` quand la valeur diffère.
    Sans effet si les animations sont coupées, si le widget est masqué ou porte déjà un effet graphique."""
    if not enabled() or not w.isVisible() or w.graphicsEffect() is not None:
        return
    eff = QGraphicsOpacityEffect(w)
    eff.setOpacity(1.0)
    w.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"opacity", w)
    a.setDuration(ms)
    a.setKeyValueAt(0.0, 1.0)
    a.setKeyValueAt(0.35, depth)
    a.setKeyValueAt(1.0, 1.0)
    a.setEasingCurve(QEasingCurve.Type.OutQuint)
    a.finished.connect(lambda: w.setGraphicsEffect(None) if w.graphicsEffect() is eff else None)
    a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def press(owner: QObject, on_value, down: bool, ms: int = QUICK) -> QVariantAnimation | None:
    """Progression 0 -> 1 (appui) ou 1 -> 0 (relâchement) pour un retour de clic ; `on_value(v)` la reçoit."""
    return value(owner, 0.0 if down else 1.0, 1.0 if down else 0.0, on_value, None, ms if down else FAST)


def popup_reveal(win: QWidget, dy: int = 8, ms: int = POPUP) -> None:
    """Déroulé d'un popup top-level déjà affiché : fondu + glissement de `dy` px (signe = sens d'arrivée).

    N'agit jamais sur la position finale : elle est rétablie à la fin (ou si on interrompt)."""
    if not enabled() or not win.isVisible():
        return
    end = win.pos()
    win.setWindowOpacity(0.0)
    win.move(end - QPoint(0, dy))

    def step(v: float) -> None:
        win.setWindowOpacity(v)
        win.move(end - QPoint(0, round(dy * (1 - v))))

    def done() -> None:
        win.setWindowOpacity(1.0)
        win.move(end)

    value(win, 0.0, 1.0, step, done, ms)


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
