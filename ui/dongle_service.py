"""État de la clé Bernina : mode simulation ou réseau, sondage périodique de /status."""
from __future__ import annotations

import ipaddress
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from core import contract as c
from core import discovery
from core.key_client import DongleError, KeyClient
from core.logging_setup import get_logger
from ui.workers import TaskRunner
from core.i18n import tr

log = get_logger("dongle")

MODE_SIMULATION = "simulation"
MODE_NETWORK = "reseau"
POLL_MS = 5000                  # application au premier plan
POLL_IDLE_MS = 30000            # application inactive ou cachée
POLL_OFFLINE_MAX_MS = 30000     # plafond du backoff quand la clé ne répond pas
STATUS_TIMEOUT = (2.0, 4.0)     # sondage /status seulement : « Hors ligne » plus vite
REDISCOVER_AFTER = 3            # sondages ratés consécutifs avant de chercher la clé ailleurs
REDISCOVER_EVERY_S = 300.0      # au plus une redécouverte toutes les 5 minutes


@dataclass(frozen=True)
class DongleState:
    kind: str                       # unconfigured | unknown | online | busy | offline
    label: str
    detail: str = ""
    mode: str | None = None
    simulated: bool = False
    status: c.KeyStatus | None = None


def unconfigured() -> DongleState:
    return DongleState("unconfigured", tr("Non configurée"))


def default_factory(url: str) -> KeyClient:
    return KeyClient(url, timeout=(2.0, 8.0))


class DongleService(QObject):
    state_changed = Signal(object)
    relocated = Signal(str)             # nouvelle adresse (hôte) après redécouverte : toast côté UI

    def __init__(self, runner: TaskRunner, factory: Callable[[str], KeyClient] = default_factory,
                 poll_ms: int = POLL_MS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self.factory = factory
        self._mode: str | None = None
        self._url: str | None = None
        self._state = unconfigured()
        self._in_flight = False
        self._dirty = False
        self._suspended = 0
        self._token = 0                   # change à chaque reconfiguration (résultats périmés ignorés)
        self._poll_ms = poll_ms
        self._idle = False                # app inactive : seule une transition reçue le met à True
        self._fails = 0                   # sondages hors ligne consécutifs (backoff)
        self._misses = 0                  # idem, mais non remis à zéro par check_now (redécouverte)
        self._discovering = False
        self._last_discovery: float | None = None
        self._clock = time.monotonic      # injectable (tests)
        self.can_discover: Callable[[], bool] = lambda: True   # ctx : ni envoi ni dépôt en cours
        self.relocator: Callable[[str], None] | None = None    # ctx : enregistre la nouvelle URL
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self._tick)
        app = QGuiApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self.on_app_state)

    # --- cadence ------------------------------------------------------------
    def _interval(self) -> int:
        base = max(self._poll_ms, POLL_IDLE_MS) if self._idle else self._poll_ms
        return min(base * 2 ** self._fails, max(base, POLL_OFFLINE_MAX_MS))

    def _apply_interval(self) -> None:
        if self._timer.interval() != self._interval():
            self._timer.setInterval(self._interval())

    def on_app_state(self, state) -> None:
        """Premier plan : 5 s ; inactif/caché : 30 s. Retour au premier plan (ou réveil du Mac) : sondage immédiat."""
        idle = state != Qt.ApplicationState.ApplicationActive
        if idle == self._idle:
            return
        self._idle = idle
        self._apply_interval()
        if not idle:
            self.check_now()

    def _tick(self) -> None:
        self._poll()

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
        self._set_state(unconfigured())

    def make_client(self) -> KeyClient:
        if not self._url:
            raise RuntimeError(tr("Aucune clé configurée."))
        return self.factory(self._url)

    def _configure(self, mode: str, url: str) -> None:
        self._token += 1
        self._misses = 0
        self._mode, self._url = mode, url.rstrip("/")
        self._set_state(DongleState("unknown", tr("Vérification…"), mode=mode,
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
        """Sondage /status explicite (ex. « Réessayer ») : remet la cadence normale."""
        self._fails = 0
        self._apply_interval()
        self._poll()

    def _poll(self) -> None:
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
            client.timeout = STATUS_TIMEOUT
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
            self._poll()

    def _on_status(self, token: int, st: c.KeyStatus) -> None:
        if token != self._token:
            return
        sim = self.simulated
        self._backoff(not st.online)
        if not st.online:
            self._set_state(DongleState("offline", tr("Hors ligne"), mode=self._mode, simulated=sim, status=st))
        elif st.mode == c.MODE_UPLOADING:
            self._set_state(DongleState("busy", tr("Occupée (transfert en cours)"), mode=self._mode,
                                        simulated=sim, status=st))
        else:
            self._set_state(DongleState("online", tr("Connectée"), mode=self._mode, simulated=sim, status=st))

    def _on_failure(self, token: int, message: str) -> None:
        if token != self._token:
            return
        self._backoff(True)
        self._set_state(DongleState("offline", tr("Hors ligne"), detail=message, mode=self._mode,
                                    simulated=self.simulated))

    def _backoff(self, offline: bool) -> None:
        self._fails = min(self._fails + 1, 5) if offline else 0
        self._misses = self._misses + 1 if offline else 0
        self._apply_interval()
        if offline:
            self._maybe_rediscover()

    # --- redécouverte (adresse changée par la box) ------------------------------
    def _maybe_rediscover(self) -> None:
        if (self._misses < REDISCOVER_AFTER or self._discovering or self._mode != MODE_NETWORK
                or not self._url or self._suspended or self._idle or not self.can_discover()):
            return
        now = self._clock()
        if self._last_discovery is not None and now - self._last_discovery < REDISCOVER_EVERY_S:
            return
        self._last_discovery = now
        self._discovering = True
        url, token = self._url, self._token
        host = urlsplit(url).hostname or ""
        try:
            ipaddress.ip_address(host)
            kw = {"known_ip": host}                    # IP littérale : bernina.local puis cette IP puis /24
        except ValueError:
            kw = {"hostname": host}                    # nom : on le garde s'il répond, sinon /24

        def job(task):
            return discovery.discover_all(cancel=task.cancel, **kw)

        self._runner.submit(
            job, key="key-rediscover",
            on_result=lambda found: self._on_discovered(found) if token == self._token else None,
            on_finished=lambda: setattr(self, "_discovering", False))

    def _on_discovered(self, found: list[str]) -> None:
        if len(found) != 1 or self._mode != MODE_NETWORK or self._suspended or not self.can_discover():
            return                                      # rien, ou ambigu (plusieurs clés)
        new = found[0].rstrip("/")
        if new == self._url or self.relocator is None:
            return
        log.info("Clé retrouvée : %s -> %s", self._url, new)
        self.relocator(new)
        self.relocated.emit(urlsplit(new).hostname or new)

    def _set_state(self, state: DongleState) -> None:
        if state == self._state:
            return
        self._state = state
        self.state_changed.emit(state)

    def stop(self) -> None:
        self._timer.stop()
        self._token += 1
