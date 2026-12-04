"""État de la clé Bernina : mode simulation ou réseau, sondage périodique de /status."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from core import contract as c
from core.key_client import DongleError, KeyClient
from core.logging_setup import get_logger
from ui.workers import TaskRunner

log = get_logger("dongle")

MODE_SIMULATION = "simulation"
MODE_NETWORK = "reseau"
POLL_MS = 5000


@dataclass(frozen=True)
class DongleState:
    kind: str                       # unconfigured | unknown | online | busy | offline
    label: str
    detail: str = ""
    mode: str | None = None
    simulated: bool = False
    status: c.KeyStatus | None = None


UNCONFIGURED = DongleState("unconfigured", "Non configurée")


def default_factory(url: str) -> KeyClient:
    return KeyClient(url, timeout=(2.0, 8.0))


class DongleService(QObject):
    state_changed = Signal(object)

    def __init__(self, runner: TaskRunner, factory: Callable[[str], KeyClient] = default_factory,
                 poll_ms: int = POLL_MS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self.factory = factory
        self._mode: str | None = None
        self._url: str | None = None
        self._state = UNCONFIGURED
        self._in_flight = False
        self._dirty = False
        self._suspended = 0
        self._token = 0                   # change à chaque reconfiguration (résultats périmés ignorés)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.check_now)

    # --- configuration -----------------------------------------------------
    @property
    def mode(self) -> str | None:
        return self._mode

    @property
    def url(self) -> str | None:
        return self._url

    @property
    def state(self) -> DongleState:
        return self._state

    @property
    def simulated(self) -> bool:
        return self._mode == MODE_SIMULATION

    def set_simulation(self, url: str) -> None:
        self._configure(MODE_SIMULATION, url)

    def set_network(self, url: str) -> None:
        self._configure(MODE_NETWORK, url)

    def clear(self) -> None:
        self._token += 1
        self._mode = self._url = None
        self._timer.stop()
        self._set_state(UNCONFIGURED)

    def make_client(self) -> KeyClient:
        if not self._url:
            raise RuntimeError("Aucune clé configurée.")
        return self.factory(self._url)

    def _configure(self, mode: str, url: str) -> None:
        self._token += 1
        self._mode, self._url = mode, url.rstrip("/")
        self._set_state(DongleState("unknown", "Vérification…", mode=mode,
                                    simulated=mode == MODE_SIMULATION))
        if not self._suspended:
            self._timer.start()
        self._dirty = True
        self.check_now()

    # --- sondage ------------------------------------------------------------
    def suspend(self) -> None:
        """Suspend le sondage (envoi en cours : la clé est occupée, aucun /status en parallèle)."""
        self._suspended += 1
        self._timer.stop()

    def resume(self) -> None:
        self._suspended = max(0, self._suspended - 1)
        if self._suspended == 0 and self._url:
            self._timer.start()
            self.check_now()

    @property
    def in_flight(self) -> bool:
        return self._in_flight

    @property
    def suspended(self) -> bool:
        return self._suspended > 0

    def check_now(self) -> None:
        """Lance un sondage /status, sans jamais en chevaucher deux."""
        if not self._url or self._suspended:
            return
        if self._in_flight:
            return
        self._in_flight, self._dirty = True, False
        url, token = self._url, self._token
        factory = self.factory

        def job(_ctx):
            client = factory(url)
            try:
                return client.status()
            finally:
                client.close()

        self._runner.submit(
            job,
            on_result=lambda st: self._on_status(token, st),
            on_error=lambda msg: self._on_failure(token, msg),
            on_finished=self._on_finished)

    def _on_finished(self) -> None:
        self._in_flight = False
        if self._dirty and self._url:
            self.check_now()

    def _on_status(self, token: int, st: c.KeyStatus) -> None:
        if token != self._token:
            return
        sim = self.simulated
        if not st.online:
            self._set_state(DongleState("offline", "Hors ligne", mode=self._mode, simulated=sim, status=st))
        elif st.mode == c.MODE_UPLOADING:
            self._set_state(DongleState("busy", "Occupée (transfert en cours)", mode=self._mode,
                                        simulated=sim, status=st))
        else:
            self._set_state(DongleState("online", "Connectée", mode=self._mode, simulated=sim, status=st))

    def _on_failure(self, token: int, message: str) -> None:
        if token != self._token:
            return
        self._set_state(DongleState("offline", "Hors ligne", detail=message, mode=self._mode,
                                    simulated=self.simulated))

    def _set_state(self, state: DongleState) -> None:
        if state == self._state:
            return
        self._state = state
        self.state_changed.emit(state)

    def stop(self) -> None:
        self._timer.stop()
        self._token += 1
