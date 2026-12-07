"""Sauvegarde / restauration côté interface : tâches de fond, planification, rotation.

Propriété du contexte : `BackupService(ctx.runner, ctx.settings, busy=…)` où `busy()` retourne un message si
une indexation, une conversion ou un envoi est en cours (ctx._busy_message). Réglages globaux :
`backup_auto` (« off » | « daily » | « weekly » (défaut) | « monthly »), `backup_dir` (défaut
~/Documents/Broderie Catalogue/Sauvegardes), `backup_keep` (défaut 8), `backup_last` (horodatage).

À la fermeture : appeler `check_if_due("close")` AVANT `ctx.shutdown()` ; la tâche ignore alors l'annulation
du runner et `runner.shutdown(4000)` attend sa fin.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal

from core import backup
from core.logging_setup import get_logger
from ui.workers import TaskRunner
from core.i18n import tr

log = get_logger("backup")

KEY_AUTO = "backup_auto"
KEY_DIR = "backup_dir"
KEY_KEEP = "backup_keep"
KEY_LAST = "backup_last"


class BackupService(QObject):
    started = Signal(str)             # « create » | « restore » | « auto »
    message = Signal(str)             # étape en cours (texte)
    created = Signal(object)          # Path de l'archive
    restored = Signal(object)         # core.backup.RestoreReport
    failed = Signal(str)
    state_changed = Signal(bool)      # occupé ?

    def __init__(self, runner: TaskRunner, settings, parent: QObject | None = None, *,
                 busy: Callable[[], str | None] | None = None, clock: Callable[[], float] = time.time) -> None:
        super().__init__(parent)
        self._runner, self._settings, self._busy, self._clock = runner, settings, busy, clock
        self._worker = None
        self.running = False

    # --- réglages ---------------------------------------------------------------------------------
    @property
    def frequency(self) -> str:
        v = self._settings.get(KEY_AUTO, backup.DEFAULT_FREQUENCY)
        return v if v in backup.FREQUENCIES else backup.DEFAULT_FREQUENCY

    def set_frequency(self, value: str) -> None:
        if value not in backup.FREQUENCIES:
            raise ValueError(tr("fréquence inconnue"))
        self._settings.set(KEY_AUTO, value)

    @property
    def directory(self) -> Path:
        v = self._settings.get(KEY_DIR)
        return Path(v).expanduser() if v else backup.default_backup_dir()

    def set_directory(self, path: str | None) -> None:
        self._settings.set(KEY_DIR, str(path) if path else None)

    @property
    def keep(self) -> int:
        try:
            return max(1, int(self._settings.get(KEY_KEEP, backup.DEFAULT_KEEP)))
        except (TypeError, ValueError):
            return backup.DEFAULT_KEEP

    def set_keep(self, n: int) -> None:
        self._settings.set(KEY_KEEP, max(1, int(n)))

    @property
    def last_backup(self) -> float:
        try:
            return float(self._settings.get(KEY_LAST, 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def is_due(self) -> bool:
        return backup.is_due(self.frequency, self.last_backup, self._clock())

    def _set_running(self, on: bool) -> None:
        self.running = on
        self.state_changed.emit(on)

    # --- sauvegarde ---------------------------------------------------------------------------------
    def check_if_due(self, reason: str = "startup") -> bool:
        """Sauvegarde planifiée (démarrage ou fermeture) : seulement si due, hors indexation/conversion/envoi,
        en tâche de fond. Silencieux (journalisé) en cas d'échec. Retourne True si lancée."""
        if self.running or not self.is_due():
            return False
        if self._busy is not None and self._busy():
            return False
        directory, keep, on_close = self.directory, self.keep, reason == "close"

        def job(ctx):
            return backup.auto_backup(directory, keep, cancel=None if on_close else ctx.cancel)

        return self._submit("auto", job, silent=True)

    def create_now(self, dest: str | None = None) -> bool:
        """Sauvegarde manuelle vers `dest` (fichier ou dossier ; défaut : dossier de sauvegarde)."""
        if self.running:
            return False
        target = dest if dest else self.directory

        def job(ctx):
            return backup.create_backup(target, cancel=ctx.cancel, progress=ctx.message)

        return self._submit("create", job, silent=False)

    def _submit(self, kind: str, job, silent: bool) -> bool:
        def done(path) -> None:
            self._set_running(False)
            self._settings.set(KEY_LAST, self._clock())
            self.created.emit(path)

        def error(text: str) -> None:
            self._set_running(False)
            log.warning("Sauvegarde %s échouée", kind)
            if not silent:
                self.failed.emit(text)

        self._worker = self._runner.submit(job, key="backup", on_result=done, on_error=error,
                                           on_message=self.message.emit)
        if self._worker is None:
            return False
        self._set_running(True)
        self.started.emit(kind)
        return True

    # --- restauration -------------------------------------------------------------------------------
    @staticmethod
    def inspect(path: str):
        """Lecture + vérification des empreintes (synchrone : à appeler hors thread UI pour de grosses
        archives). Lève `backup.BackupError`."""
        return backup.inspect_backup(path)

    def restore(self, path: str, mode: str = "replace", libraries=None, *, settings: bool = True,
                spools: bool = True, confirm: Callable[[str, str], bool] | None = None) -> bool:
        """Restaure en tâche de fond ; `restored(RestoreReport)` ou `failed(texte)`. Refusée pendant une
        indexation/conversion/envoi. `confirm` est appelé dans le thread de travail : il doit être
        pré-calculé côté UI (ex. `lambda kind, name: True` après une confirmation déjà obtenue)."""
        if self.running:
            return False
        msg = self._busy() if self._busy else None
        if msg:
            self.failed.emit(msg)
            return False
        safety = self.directory

        def job(ctx):
            return backup.restore_backup(path, mode, libraries, settings=settings, spools=spools,
                                         safety_dir=safety, confirm=confirm, progress=ctx.message)

        def done(report) -> None:
            self._set_running(False)
            self.restored.emit(report)

        def error(text: str) -> None:
            self._set_running(False)
            self.failed.emit(text)

        self._worker = self._runner.submit(job, key="backup", on_result=done, on_error=error,
                                           on_message=self.message.emit)
        if self._worker is None:
            return False
        self._set_running(True)
        self.started.emit("restore")
        return True
