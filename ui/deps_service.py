"""Installation des composants en arrière-plan (mode source) : une seule à la fois, annulable.

Propriété du contexte (`ctx.deps`). Partagée par la page « Composants » de l'assistant et la fenêtre
d'installation automatique du lancement. Jamais active en application figée."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QObject, Signal

from core import deps
from core.i18n import tr
from core.logging_setup import get_logger
from ui.workers import TaskRunner, Worker

log = get_logger("deps")

IDLE, RUNNING, DONE, FAILED, CANCELLED = "idle", "running", "done", "failed", "cancelled"


class DepsService(QObject):
    message = Signal(str)             # ligne de journal (pip ou état)
    state_changed = Signal(str)
    finished = Signal(int)            # code pip (-1 annulé)

    def __init__(self, runner: TaskRunner, settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._settings = settings
        self._worker: Worker | None = None
        self.state = IDLE
        self.lines: list[str] = []
        self.code: int | None = None
        self._pending = FAILED

    # --- réglage ---------------------------------------------------------------
    @property
    def auto_enabled(self) -> bool:
        return bool(self._settings.get(deps.KEY_AUTO_INSTALL, True)) and not deps.is_frozen()

    @property
    def running(self) -> bool:
        return self.state == RUNNING

    @property
    def restart_needed(self) -> bool:
        return self.state == DONE

    @staticmethod
    def already_tried() -> bool:
        return bool(os.environ.get(deps.ENV_GUARD))

    # --- installation ----------------------------------------------------------
    def _emit(self, text: str) -> None:
        self.lines.append(text)
        self.message.emit(text)

    def _set(self, state: str) -> None:
        self.state = state
        self.state_changed.emit(state)

    def start(self, packages: list[str] | None = None) -> bool:
        """`packages=None` : `pip install -r requirements.txt`. Refusé en mode figé ou si déjà en cours."""
        if deps.is_frozen() or self.running:
            return False
        self.lines.clear()
        self.code = None
        self._emit(tr("Installation de : {names}", names=", ".join(packages)) if packages
                   else tr("Installation des composants (requirements.txt)…"))

        def job(ctx):
            return deps.install(packages, callback=ctx.message, cancel=ctx.cancel)

        worker = self._runner.submit(job, on_result=self._done, on_error=self._failed,
                                     on_message=self._emit, on_finished=self._end)
        if worker is None:                     # arrêt en cours
            return False
        self._worker = worker
        self._set(RUNNING)
        return True

    def cancel(self) -> None:
        if self._worker is not None and self.running:
            self._worker.cancel()
            self._emit(tr("Annulation demandée…"))

    def _done(self, code: int) -> None:
        self.code = code
        if code == -1:
            self._emit(tr("Installation annulée."))
            self._pending = CANCELLED
        elif code == 0:
            self._emit(tr("Installation terminée."))
            self._pending = DONE
        else:
            self._emit(tr("L'installation a échoué (code {code}).", code=code))
            self._pending = FAILED

    def _failed(self, text: str) -> None:
        self._emit(tr("L'installation a échoué. Vérifiez votre connexion internet, puis réessayez. ({err})", err=text))
        self.code = 1
        self._pending = FAILED

    def _end(self) -> None:
        self._worker = None
        self._set(self._pending)
        self.finished.emit(self.code if self.code is not None else 1)

    # --- relance ---------------------------------------------------------------
    def restart_app(self, ctx) -> None:
        """Fermeture propre du contexte puis relance du processus (variable de garde conservée)."""
        os.environ[deps.ENV_GUARD] = "1"
        log.info("Redémarrage après installation des composants")
        ctx.shutdown()
        deps.restart(list(sys.argv))
