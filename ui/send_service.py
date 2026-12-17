"""Envoi d'un lot vers la clé hors thread UI : client figé au départ, sondage suspendu, annulable."""
from __future__ import annotations

import sys
import threading
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal

from core import key_setup, spools
from core import transfer as t
from core import contract as c, key_screen
from core.formats.exp import parse_exp
from core.key_client import DongleError, KeyClient
from core.repos.spool_map import SpoolMapRepo
from core.logging_setup import get_logger

log = get_logger("send")


class SendService(QObject):
    started = Signal(bool)                    # simulé ?
    progress = Signal(int, int, str, int, int, int, int)   # n, N, nom, octets fichier, taille, total, total max
    finished = Signal(object)                 # TransferReport
    failed = Signal(str)
    thread_deducted = Signal(str)             # « Fil déduit : … » ; émis au marquage « brodé » (plus à l'envoi)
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
        self._plan: list[t.PlanItem] = []
        self._refused_kinds: dict[str, set[str]] = {}   # par cible : types de compagnon refusés (session)

    @property
    def running(self) -> bool:
        return self._running

    def start(self, plan: list[t.PlanItem], policies: dict | None = None, long_names: bool = False,
              profile: t.machine.MachineProfile | None = None) -> bool:
        """`policies` : {id(item): REPLACE|RENAME|SKIP} pour les noms déjà présents sur la clé."""
        ctx = self._ctx
        if self._running or getattr(ctx, "key_busy", False) or not plan or ctx.dongle.url is None:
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
            if not simulated and sys.platform == "darwin":
                try:     # carte montée sur le Mac : l'éjecter pour libérer l'USB (jamais bloquant)
                    if key_setup.eject_if_mounted():
                        time.sleep(0.5)
                except Exception:     # noqa: BLE001
                    log.warning("éjection de la carte avant l'envoi impossible", exc_info=True)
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

    def pending(self) -> list[tuple[int, str, int]]:
        """(rang, nom machine, taille) des éléments envoyables du lot ; le rang est le `n` du signal `progress`."""
        return [(n, i.machine_name, i.total_size) for n, i in enumerate(self._plan, 1) if i.sendable]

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
        try:
            self._push_screen_info(rep)
        except Exception:                        # la fiche d'écran est un bonus : jamais d'échec de l'envoi
            log.debug("fiche d'écran non envoyée", exc_info=True)
        self._end()
        self.finished.emit(rep)

    def _push_screen_info(self, rep: t.TransferReport) -> None:
        """Affiche sur l'écran de la clé le dernier motif envoyé (clé annonçant « screen » ; erreurs ignorées)."""
        ctx = self._ctx
        last = [it for it, res in zip(self._plan, rep.results) if res.status == t.ST_OK]
        if not last or ctx.dongle.url is None:
            return
        item = last[-1]
        store = spools.get_store()
        assign = item.spool_assignments or (
            SpoolMapRepo(ctx.db).get_assignments(item.source.pattern_id, store) if item.source.pattern_id else {})
        title = item.source.title or item.machine_name

        def job(_c):
            client = ctx.dongle.make_client()
            try:
                if c.FEATURE_SCREEN not in client.status().features:
                    return
                data, _err = t._load(item)
                if data:
                    client.screen_info(**key_screen.info_payload(title, parse_exp(data), assign, store,
                                                                 fallback_colors=_inf_entries(item)))
            except DongleError:                 # dont DongleOutdated
                pass
            finally:
                client.close()

        ctx.runner.submit(job)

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


def _inf_entries(item: t.PlanItem) -> list | None:
    """Couleurs de l'INF envoyé avec le motif (généré en mémoire ou lu sur disque) ; None si absent ou illisible."""
    from core.inf import read_inf
    inf = next((cp for cp in item.companions if cp.kind == t.KIND_INF), None)
    if inf is None:
        return None
    try:
        entries = read_inf(inf.data if inf.data is not None else inf.source_path).entries()
    except Exception:                            # INF illisible : couleurs du dessin
        return None
    return entries or None
