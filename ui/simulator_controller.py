"""Pilote la clé simulée (FakeKey) hors du thread UI."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core import paths, source_guard
from core.logging_setup import get_logger
from emulation_key.config import SimConfig
from emulation_key.fake_key import FakeKey
from ui.workers import TaskRunner
from core.i18n import tr

log = get_logger("simulator")

DEFAULT_SIM = {"offline": False, "capacity": 64 * 1024 * 1024, "latency_s": 0.0,
               "rate_bps": 0, "fault": "none", "rssi": -52}


class SimulatorController(QObject):
    started = Signal(str)       # URL de base
    stopped = Signal()
    error = Signal(str)

    def __init__(self, config: dict | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = TaskRunner(max_threads=1)   # opérations sérialisées
        self.config: dict = {**DEFAULT_SIM, **(config or {})}
        self._key: FakeKey | None = None
        self._running = False
        self._url: str | None = None
        self._gen = 0       # incrémenté par stop_sync : un démarrage antérieur n'est plus pris en compte

    @property
    def running(self) -> bool:
        return self._running

    @property
    def url(self) -> str | None:
        return self._url

    # --- opérations asynchrones -------------------------------------------
    def start(self, config: dict | None = None) -> None:
        if config:
            self.config.update(config)
        cfg = dict(self.config)
        gen = self._gen

        def job(_ctx):
            if self._key is not None and self._key.running:
                return self._key.url
            source_guard.assert_writable(paths.simulator_sd_dir())
            key = FakeKey(paths.simulator_sd_dir(), SimConfig(**cfg))
            key.start()
            self._key = key
            return key.url

        self._runner.submit(job, on_result=lambda url: gen == self._gen and self._on_started(url),
                            on_error=self._on_error)

    def stop(self) -> None:
        def job(_ctx):
            key, self._key = self._key, None
            if key is not None:
                key.stop()

        self._runner.submit(job, on_result=lambda _r: self._on_stopped(), on_error=self._on_error)

    def stop_sync(self, timeout_ms: int = 5000) -> None:
        """Arrêt synchrone (le contrôleur reste réutilisable), p. ex. avant de déplacer la carte SD."""
        self._gen += 1
        self._runner.pool.waitForDone(timeout_ms)     # opérations asynchrones en cours
        key, self._key = self._key, None
        if key is not None:
            key.stop()
        was, self._running, self._url = self._running, False, None
        if was:
            self.stopped.emit()

    def reconfigure(self, **changes) -> None:
        """Applique des réglages (en ligne, capacité, latence, débit, panne) à chaud."""
        self.config.update(changes)

        def job(_ctx):
            if self._key is not None:
                self._key.reconfigure(**changes)

        self._runner.submit(job, on_error=self._on_error)

    # --- rappels (thread UI) ----------------------------------------------
    def _on_started(self, url: str) -> None:
        self._running, self._url = True, url
        log.info("Simulateur démarré")
        self.started.emit(url)

    def _on_stopped(self) -> None:
        was = self._running
        self._running, self._url = False, None
        if was:
            self.stopped.emit()

    def _on_error(self, text: str) -> None:
        self.error.emit(tr("Simulateur : {err}", err=text))

    def last_wifi(self) -> dict | None:
        """Dernière configuration Wi-Fi reçue (SSID et nom d'hôte, jamais le mot de passe)."""
        return self._key.wifi if self._key else None

    def shutdown(self) -> None:
        """Arrêt synchrone (fermeture de l'application)."""
        self._runner.shutdown(5000)
        key, self._key = self._key, None
        if key is not None:
            key.stop()
        self._running, self._url = False, None
