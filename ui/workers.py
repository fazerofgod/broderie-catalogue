"""Exécution de tâches hors du thread UI (QRunnable + signaux, annulation, générations).

Aucune tâche longue (réseau, scan, pip, hachage) ne doit tourner dans le thread UI :
elle passe par `TaskRunner.submit`.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from core.logging_setup import get_logger

log = get_logger("workers")
RETIRE_SECONDS = 5.0


class TaskContext:
    """Passé à la fonction de la tâche : annulation et remontée de progression."""

    def __init__(self, cancel: threading.Event, signals: "WorkerSignals") -> None:
        self.cancel = cancel
        self._signals = signals

    @property
    def cancelled(self) -> bool:
        return self.cancel.is_set()

    def progress(self, done: int, total: int, text: str = "") -> None:
        self._signals.progress.emit(int(done), int(total), str(text))

    def message(self, text: str) -> None:
        self._signals.message.emit(str(text))

    def event(self, obj: Any) -> None:
        """Objet quelconque remonté tel quel au thread UI (retour en direct)."""
        self._signals.event.emit(obj)


class WorkerSignals(QObject):
    progress = Signal(int, int, str)
    message = Signal(str)
    event = Signal(object)
    result = Signal(object)
    error = Signal(str)
    finished = Signal()


class Worker(QRunnable):
    """Tâche exécutée dans un QThreadPool. Conservée par le TaskRunner jusqu'à la fin."""

    def __init__(self, fn: Callable[[TaskContext], Any], generation: int = 0) -> None:
        super().__init__()
        self.setAutoDelete(False)          # la référence Python est gardée par le runner
        self.fn = fn
        self.generation = generation
        self.cancel_event = threading.Event()
        self.signals = WorkerSignals()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        ctx = TaskContext(self.cancel_event, self.signals)
        try:
            self.signals.result.emit(self.fn(ctx))
        except BaseException as exc:  # noqa: BLE001 - toute erreur (même SystemExit/KeyboardInterrupt) est remontée à l'UI
            # Journalise le type seulement : le message pourrait contenir des données sensibles.
            log.error("Échec d'une tâche d'arrière-plan (%s)", type(exc).__name__)
            self.signals.error.emit(str(getattr(exc, "message", None) or exc) or type(exc).__name__)
        finally:
            self.signals.finished.emit()


class _Relay(QObject):
    """Vit dans le thread UI : reçoit les signaux (file d'événements) et appelle les rappels."""

    def __init__(self, runner: "TaskRunner", worker: Worker, key: str | None,
                 on_result, on_error, on_progress, on_message, on_finished, on_event=None) -> None:
        super().__init__(runner)
        self._runner, self._worker, self._key = runner, worker, key
        self._cb = (on_result, on_error, on_progress, on_message, on_finished, on_event)
        s = worker.signals
        s.result.connect(self._result)
        s.error.connect(self._error)
        s.progress.connect(self._progress)
        s.message.connect(self._message)
        s.finished.connect(self._finished)
        s.event.connect(self._event)

    @staticmethod
    def _call(cb, *args) -> None:
        try:
            cb(*args)
        except RuntimeError as exc:         # widget détruit entre-temps (fenêtre fermée) : on ignore
            if "already deleted" not in str(exc):
                raise

    def _fresh(self) -> bool:
        return self._key is None or self._runner.generation(self._key) == self._worker.generation

    @Slot(object)
    def _result(self, value) -> None:
        if self._cb[0] and self._fresh():
            self._call(self._cb[0], value)

    @Slot(str)
    def _error(self, text: str) -> None:
        if self._cb[1] and self._fresh():
            self._call(self._cb[1], text)

    @Slot(int, int, str)
    def _progress(self, done: int, total: int, text: str) -> None:
        if self._cb[2] and self._fresh():
            self._call(self._cb[2], done, total, text)

    @Slot(str)
    def _message(self, text: str) -> None:
        if self._cb[3] and self._fresh():
            self._call(self._cb[3], text)

    @Slot(object)
    def _event(self, obj) -> None:
        if self._cb[5] and self._fresh():
            self._call(self._cb[5], obj)

    @Slot()
    def _finished(self) -> None:
        self._runner._release(self._worker, self)
        if self._cb[4]:                     # nettoyage (busy, spinner) dû même si la tâche a été remplacée
            self._call(self._cb[4])


# Les runners ne sont jamais détruits avant la fin du processus : détruire un QThreadPool depuis
# Python peut bloquer (le destructeur attend des threads qui réclament le GIL).
_KEEP_ALIVE: list["TaskRunner"] = []


class TaskRunner(QObject):
    def __init__(self, max_threads: int = 4, parent: QObject | None = None) -> None:
        super().__init__(parent)
        _KEEP_ALIVE.append(self)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max_threads)
        self._active: dict[Worker, _Relay] = {}
        self._generations: dict[str, int] = {}
        self._closed = False
        # Workers terminés : gardés quelques secondes pour que Qt ait fini de manipuler le
        # QRunnable côté thread avant sa destruction (sinon accès à un objet libéré).
        self._retired: list[tuple[float, Worker]] = []

    def generation(self, key: str) -> int:
        return self._generations.get(key, 0)

    def submit(self, fn: Callable[[TaskContext], Any], *, key: str | None = None,
               on_result=None, on_error=None, on_progress=None, on_message=None,
               on_finished=None, on_event=None) -> Worker | None:
        """Lance `fn(ctx)`. Avec `key`, une nouvelle tâche annule la précédente de même clé
        et les résultats périmés (autre génération) sont ignorés."""
        if self._closed:
            return None
        gen = 0
        if key is not None:
            gen = self._generations.get(key, 0) + 1
            self._generations[key] = gen
            for w in list(self._active):
                if self._active[w]._key == key and w.generation < gen:
                    w.cancel()
        worker = Worker(fn, gen)
        relay = _Relay(self, worker, key, on_result, on_error, on_progress, on_message, on_finished, on_event)
        self._active[worker] = relay           # référence gardée jusqu'à `finished`
        self.pool.start(worker)
        return worker

    def _release(self, worker: Worker, relay: _Relay) -> None:
        self._active.pop(worker, None)
        now = time.monotonic()
        self._retired = [(t, w) for t, w in self._retired if now - t < RETIRE_SECONDS]
        self._retired.append((now, worker))
        relay.deleteLater()

    def is_running(self, key: str) -> bool:
        return any(r._key == key for r in self._active.values())

    @property
    def active_count(self) -> int:
        return len(self._active)

    def cancel_all(self) -> None:
        for w in list(self._active):
            w.cancel()

    def shutdown(self, timeout_ms: int = 5000) -> bool:
        """Annule tout et attend la fin des threads (appel à l'arrêt de l'application)."""
        self._closed = True
        self.cancel_all()
        self.pool.clear()
        return self.pool.waitForDone(timeout_ms)
