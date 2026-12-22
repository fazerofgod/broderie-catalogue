"""Indexation en arrière-plan, propriété du contexte : survit à la fermeture de l'assistant."""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal

from core import grouping
from core.analyzer import Analyzer
from core.db import Database
from core.indexer import Indexer, ScanResult
from core.logging_setup import get_logger
from ui.workers import TaskRunner, Worker
from core.i18n import tr

log = get_logger("indexing")


class IndexingService(QObject):
    started = Signal()
    progress = Signal(int, int, str)
    finished = Signal(object)            # ScanResult
    failed = Signal(str)
    phase_changed = Signal(str)          # « Indexation » puis « Analyse »

    def __init__(self, runner: TaskRunner, get_db_path, count_folders,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._db_path = get_db_path
        self._count_folders = count_folders
        self._worker: Worker | None = None
        self._blockers: list = []           # prédicats -> message de refus (str) ou None
        self.last: tuple[int, int, str] = (0, 0, "")
        self.phase = ""
        self.last_result: ScanResult | None = None

    @property
    def running(self) -> bool:
        return self._worker is not None

    def add_blocker(self, fn) -> None:
        """Enregistre un prédicat « activité incompatible » (ex. conversion) : retourne le message de refus
        ou None."""
        self._blockers.append(fn)

    def remove_blocker(self, fn) -> None:
        if fn in self._blockers:
            self._blockers.remove(fn)

    def blocked_reason(self) -> str | None:
        for fn in self._blockers:
            msg = fn()
            if msg:
                return msg
        return None

    def start(self, force: bool = False) -> bool:
        """Rescan puis analyse des motifs concernés ; `force` : tout réanalyser. Refus (False, signal
        `failed` avec la raison) pendant une activité incompatible (conversion)."""
        if self._worker is not None:
            return False
        reason = self.blocked_reason()
        if reason:
            self.failed.emit(reason)
            return False
        if self._count_folders() == 0:
            self.failed.emit(tr("Aucun dossier source à analyser."))
            return False
        db_path = self._db_path()
        self.last = (0, 0, "")
        self.phase = tr("Analyse de vos motifs")

        def job(ctx):
            db = Database(db_path)          # connexion propre au thread, fermée à la fin
            try:
                t0 = [0.0]

                def cb(done: int, total: int, path: str) -> None:
                    now = time.monotonic()
                    if now - t0[0] >= 0.08 or done == total:
                        t0[0] = now
                        ctx.progress(done, total, path)

                ctx.message(tr("Analyse de vos motifs"))
                res = Indexer(db).scan(cb, ctx.cancel)
                if ctx.cancelled:               # annulation pendant l'énumération des fichiers
                    res.cancelled = True
                if not res.cancelled:           # phase distincte : lecture des points et couleurs
                    ctx.message(tr("Analyse"))
                    t0[0] = 0.0
                    res.analysis = Analyzer(db).run(cb, ctx.cancel, force=force)
                    if res.analysis.cancelled:
                        res.cancelled = True
                    else:                       # une carte par design, tous formats confondus
                        ctx.message(tr("Regroupement"))
                        grouping.apply(db, ctx.cancel)
                return res
            finally:
                db.close_all()

        self._worker = self._runner.submit(job, on_result=self._on_result, on_error=self._on_error,
                                           on_progress=self._on_progress, on_message=self._on_phase,
                                           on_finished=self._on_finished)
        self.started.emit()
        return True

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    def wait_idle(self, timeout_ms: int = 5000) -> bool:
        """Attend la fin du scan (changement d'emplacement des données, arrêt)."""
        from PySide6.QtCore import QCoreApplication
        end = time.monotonic() + timeout_ms / 1000
        while self._worker is not None and time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        return self._worker is None

    def _on_phase(self, phase: str) -> None:
        self.phase = phase
        self.last = (0, 0, "")
        self.phase_changed.emit(phase)

    def _on_progress(self, done: int, total: int, path: str) -> None:
        self.last = (done, total, path)
        self.progress.emit(done, total, path)

    def _on_result(self, res: ScanResult) -> None:
        self._worker = None
        self.last_result = res
        self.finished.emit(res)

    def _on_error(self, text: str) -> None:
        self._worker = None
        self.failed.emit(tr("Analyse interrompue : {err}", err=text))

    def _on_finished(self) -> None:
        self._worker = None
