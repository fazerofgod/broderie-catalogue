"""File d'envoi de la session : les envois directs s'enchaînent, l'onglet Activité les suit."""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import count

from PySide6.QtCore import QObject, QTimer, Signal

from core import transfer as t
from core.i18n import tr

WAITING, SENDING, DONE, FAILED, CANCELLED = "waiting", "sending", "done", "failed", "cancelled"
_ids = count(1)


@dataclass
class Job:
    title: str
    plan: list = field(default_factory=list)
    policies: dict = field(default_factory=dict)
    long_names: bool = False
    simulated: bool = False
    id: int = field(default_factory=lambda: next(_ids))
    status: str = WAITING
    detail: str = ""
    warnings: list = field(default_factory=list)     # avertissements non bloquants (ex. compagnon refusé)
    done: int = 0
    total: int = 0

    @property
    def active(self) -> bool:
        return self.status in (WAITING, SENDING)


class SendQueue(QObject):
    """Suit tout envoi (file ou dialogue) ; n'en lance qu'un à la fois."""
    changed = Signal()
    progressed = Signal()
    job_finished = Signal(object)            # Job

    def __init__(self, ctx, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.jobs: list[Job] = []
        self._current: Job | None = None
        s = ctx.sender
        s.started.connect(self._started)
        s.progress.connect(self._progress)
        s.finished.connect(self._finished)
        s.failed.connect(self._failed)
        s.running_changed.connect(self._running)

    @property
    def pending(self) -> int:
        return sum(j.active for j in self.jobs)

    def enqueue(self, title: str, plan: list, policies: dict | None = None, long_names: bool = False) -> Job:
        job = Job(title, plan, policies or {}, long_names, self._ctx.dongle.simulated)
        self.jobs.append(job)
        self.changed.emit()
        self._pump()
        return job

    def cancel(self, job: Job) -> None:
        if job.status == SENDING:
            self._ctx.sender.cancel()
        elif job.status == WAITING:
            job.status, job.detail = CANCELLED, tr("Annulé")
            self.changed.emit()

    def cancel_all(self) -> None:
        for j in self.jobs:
            if j.status == WAITING:
                j.status, j.detail = CANCELLED, tr("Annulé")
        self.changed.emit()
        self._ctx.sender.cancel()

    def clear_finished(self) -> None:
        self.jobs = [j for j in self.jobs if j.active]
        self.changed.emit()

    # --- interne -------------------------------------------------------------------------
    def _pump(self) -> None:
        if self._ctx.sender.running or self._current is not None:
            return
        job = next((j for j in self.jobs if j.status == WAITING), None)
        if job is None:
            return
        if job.simulated != self._ctx.dongle.simulated:      # jamais vers une autre cible que celle choisie
            job.status, job.detail = CANCELLED, tr("La connexion a changé avant l'envoi")
            self.changed.emit()
            self._pump()
            return
        self._current = job
        if not self._ctx.sender.start(job.plan, job.policies, job.long_names):
            self._current = None
            job.status, job.detail = FAILED, tr("La machine n'est pas joignable")
            self.changed.emit()
            self.job_finished.emit(job)
            self._pump()

    def _started(self, simulated: bool) -> None:
        if self._current is None:                  # envoi lancé depuis le dialogue : suivi lui aussi
            self._current = Job(tr("Envoi vers la machine"), simulated=simulated)
            self.jobs.append(self._current)
        self._current.status = SENDING
        self.changed.emit()

    def _progress(self, n: int, total: int, name: str, _sent: int, _size: int, done: int, all_: int) -> None:
        j = self._current
        if j is None:
            return
        j.done, j.total = done, all_
        j.detail = name if total <= 1 else f"{name} ({n}/{total})"
        self.progressed.emit()

    def _finished(self, rep: t.TransferReport) -> None:
        j = self._current
        if j is None:
            return
        statuses = {r.status for r in rep.results}
        bad = statuses - {"ok", "skipped"}
        if rep.problems:
            j.status = FAILED
        elif not statuses or bad == {"cancelled"}:
            j.status = CANCELLED
        else:
            j.status = FAILED if bad else DONE
        j.detail = rep.summary()
        j.warnings = rep.warnings
        j.done = j.total
        self._end(j)

    def _failed(self, text: str) -> None:
        if self._current is not None:
            self._current.status, self._current.detail = FAILED, text
            self._end(self._current)

    def _running(self, on: bool) -> None:
        if on:
            return
        # fin sans résultat (tâche abandonnée) : le signal finished/failed suit d'ordinaire
        QTimer.singleShot(0, self, self._settle)

    def _settle(self) -> None:
        if self._current is not None and not self._ctx.sender.running:
            self._current.status, self._current.detail = CANCELLED, tr("Interrompu")
            self._end(self._current)

    def _end(self, job: Job) -> None:
        self._current = None
        self.changed.emit()
        self.job_finished.emit(job)
        self._pump()
