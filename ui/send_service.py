"""Envoi d'un lot vers la clé hors thread UI : client figé au départ, sondage suspendu, annulable."""
from __future__ import annotations

import threading
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal

from core import spools
from core import transfer as t
from core.key_client import KeyClient
from core.logging_setup import get_logger

log = get_logger("send")


class SendService(QObject):
    started = Signal(bool)                    # simulé ?
    progress = Signal(int, int, str, int, int, int, int)   # n, N, nom, octets fichier, taille, total, total max
    finished = Signal(object)                 # TransferReport
    failed = Signal(str)
    thread_deducted = Signal(str)             # « Fil déduit : Madeira 1000 −3,4 m, … » (avant `finished`)
    running_changed = Signal(bool)

    def __init__(self, ctx, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._cancel = threading.Event()
        self._running = False
        self._batch = 0                          # lot en cours : un rappel tardif ne clôt jamais le suivant
        self._done = threading.Event()
        self._done.set()
        self.simulated: bool | None = None       # mode figé pendant l'envoi
        self.last_report: t.TransferReport | None = None
        self.last_deduction = ""                 # dernier résumé de fil déduit (vide : rien déduit)
        self._plan: list[t.PlanItem] = []
        self._refused_kinds: dict[str, set[str]] = {}   # par cible : types de compagnon refusés (session)

    @property
    def running(self) -> bool:
        return self._running

    def start(self, plan: list[t.PlanItem], policies: dict | None = None, long_names: bool = False,
              profile: t.machine.MachineProfile | None = None) -> bool:
        """`policies` : {id(item): REPLACE|RENAME|SKIP} pour les noms déjà présents sur la clé."""
        ctx = self._ctx
        if self._running or not plan or ctx.dongle.url is None:
            return False
        client: KeyClient = ctx.dongle.make_client()       # client de départ, jamais remplacé
        simulated = ctx.dongle.simulated
        target = "simulation" if simulated else (urlsplit(ctx.dongle.url).hostname or "clé")
        history = ctx.history
        refused = self._refused_kinds.setdefault(target, set())   # la clé a refusé .INF/.BMP : on n'insiste pas
        policies = dict(policies or {})
        self._plan = list(plan)
        self._cancel.clear()
        self._done.clear()
        self._running, self.simulated = True, simulated
        self._batch += 1
        batch = self._batch
        ctx.dongle.suspend()
        self.running_changed.emit(True)
        self.started.emit(simulated)
        cancel = self._cancel

        def job(_c):
            deadline = time.monotonic() + 3.0
            while ctx.dongle.in_flight and time.monotonic() < deadline:   # pas de chevauchement
                time.sleep(0.02)
            try:
                return t.send_batch(
                    client, plan, history=history, target=target, simulated=simulated, cancel=cancel,
                    progress=lambda *a: self.progress.emit(*a), long_names=long_names,
                    on_conflict=lambda item, name: policies.get(id(item), t.SKIP), refused_kinds=refused,
                    spool_store=spools.get_store(), profile=profile)     # rotation / bobines choisies : EXP + INF + BMP générés
            finally:
                client.close()

        self._worker = ctx.runner.submit(job, on_result=self._on_result, on_error=self._on_error,
                                         on_finished=lambda: self._on_finished(batch))
        if self._worker is None:
            self._end()
            return False
        return True

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout_ms: int = 8000) -> bool:
        """Attend la fin de l'envoi (traite les événements pour livrer les rappels)."""
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + timeout_ms / 1000
        while self._running and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
        return not self._running

    # --- rappels (thread UI) ---------------------------------------------------------------------
    def _on_result(self, rep: t.TransferReport) -> None:
        self.last_report = rep
        self.last_deduction = ""
        if not rep.simulated and self.simulated is not True:
            try:
                self.last_deduction = self._deduct(rep)
            except Exception:                    # la déduction ne doit jamais faire échouer l'envoi
                log.exception("Déduction du fil impossible")
        if self.last_deduction:
            self.thread_deducted.emit(self.last_deduction)
        self._end()
        self.finished.emit(rep)

    def _deduct(self, rep: t.TransferReport, store=None) -> str:
        """Déduit le fil des bobines pour chaque envoi ST_OK (résultats alignés sur le plan) ; renvoie le résumé."""
        from core.repos.spool_map import SpoolMapRepo
        store = store or spools.get_store()
        total: dict[str, float] = {}
        for item, res in zip(self._plan, rep.results):
            if res.status != t.ST_OK:
                continue
            try:
                data, _ = t._load(item)
                assign = item.spool_assignments or SpoolMapRepo(self._ctx.db).get_assignments(
                    item.source.pattern_id, store)
                for sid, m in spools.consumption_m(data, assign).items() if data else ():
                    total[sid] = total.get(sid, 0.0) + m
            except Exception:
                log.exception("Consommation illisible pour %s", res.machine_name)
        parts = []
        for sid, m in total.items():
            sp = store.consume(sid, m)
            if sp is not None:
                parts.append(f"{sp.label} −{m:.1f} m".replace(".", ","))
        return "Fil déduit : " + ", ".join(parts) if parts else ""

    def _on_error(self, text: str) -> None:
        self._end()
        self.failed.emit(text)

    def _on_finished(self, batch: int) -> None:
        if self._running and batch == self._batch:
            self._end()

    def _end(self) -> None:
        if not self._running:
            return
        self._running = False
        self._done.set()
        self._ctx.dongle.resume()
        self.running_changed.emit(False)
