"""Clé Wi-Fi simulée : serveur HTTP local avec machine à états USB/Wi-Fi."""
from __future__ import annotations

import socket
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from core.contract import PRESETS
from emulation_key.config import SimConfig
from emulation_key.sd_store import SdStore

# États internes de la machine de transfert.
S_USB, S_RECV, S_DETACH, S_WRITE, S_VERIFY, S_ATTACH = (
    "usb_msc", "receiving", "detaching", "sd_write", "verify", "attaching")


class Stopping(Exception):
    """Levée par les sommeils interrompus par l'arrêt du serveur."""


class _Server(ThreadingHTTPServer):
    daemon_threads = False
    block_on_close = True
    allow_reuse_address = True

    def __init__(self, addr, handler, key: "FakeKey") -> None:
        self.key = key
        super().__init__(addr, handler)


class FakeKey:
    def __init__(self, root: Path | str, config: SimConfig | None = None) -> None:
        self.config = config or SimConfig()
        self.config.validate()
        self.root = Path(root)
        self.store = SdStore(self.root, self.config.capacity)
        self.tx_lock = threading.Lock()      # verrou de transaction (une opération à la fois)
        self.stop_event = threading.Event()
        self._state = S_USB
        self._state_lock = threading.Lock()
        self._trace: list[str] = [S_USB]
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self._conns: set[socket.socket] = set()
        self._conns_lock = threading.Lock()
        self._port: int | None = None
        self.recovery: list[str] = []
        self.wifi: dict | None = None        # ssid + hostname seulement, jamais le mot de passe
        self.crashed = False
        self.down_until = 0.0                # « redémarrage » après /ota : monotonic() avant lequel rien ne répond
        self.ota_rollback = False            # vrai après une mise à jour annulée (fault="ota_rollback")
        self.last_activity = time.monotonic()   # dernière requête autre que /status (réveille la clé)
        self.dev_config: dict = {"preset": "balanced", **PRESETS["balanced"]}   # réglages /config (persistants)
        self.screen_on = True
        self.screen_brightness = int(self.dev_config["brightness"])   # luminosité temporaire (POST /screen)
        self.identify_count = 0              # nombre de « Identifier la clé » reçus
        self.screen_info: dict | None = None    # dernière fiche motif reçue (POST /screen/info)

    @property
    def sleeping(self) -> bool:
        after = self.config.sleep_after_s
        return after is not None and time.monotonic() - self.last_activity >= after

    # --- état ------------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def mode(self) -> str:
        """Mode public : usb_msc ou uploading."""
        return "usb_msc" if self._state == S_USB else "uploading"

    @property
    def trace(self) -> list[str]:
        with self._state_lock:
            return list(self._trace)

    def clear_trace(self) -> None:
        with self._state_lock:
            self._trace = [self._state]

    def set_state(self, state: str) -> None:
        with self._state_lock:
            self._state = state
            self._trace.append(state)

    def sleep(self, seconds: float) -> None:
        """Sommeil interruptible par stop()."""
        if seconds > 0 and self.stop_event.wait(seconds):
            raise Stopping()
        if self.stop_event.is_set():
            raise Stopping()

    # --- connexions suivies (arrêt rapide) -------------------------------
    def track(self, sock: socket.socket) -> None:
        with self._conns_lock:
            self._conns.add(sock)

    def untrack(self, sock: socket.socket) -> None:
        with self._conns_lock:
            self._conns.discard(sock)

    # --- cycle de vie ----------------------------------------------------
    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int | None:
        return self._port

    @property
    def url(self) -> str:
        if self._port is None:
            raise RuntimeError("Le simulateur n'a pas encore été démarré.")
        return f"http://127.0.0.1:{self._port}"

    def start(self) -> None:
        if self._server is not None:
            return
        self.stop_event.clear()
        self.store.capacity = self.config.capacity
        self.recovery = self.store.recover()
        self._state = S_USB
        self.clear_trace()
        self.crashed = False
        server = _Server(("127.0.0.1", self._port or 0), _make_handler(), self)
        self._port = server.server_address[1]
        if self.config.offline:
            server.server_close()
            return
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                                        name="fake-key", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        server, thread = self._server, self._thread
        if server is None:
            return
        self._server = self._thread = None
        self.stop_event.set()
        server.shutdown()
        with self._conns_lock:
            conns = list(self._conns)
        for s in conns:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        server.server_close()
        if thread is not None:
            thread.join(timeout=3)

    def reconfigure(self, **changes) -> None:
        """Modifie la configuration ; basculer `offline` ferme ou rouvre le serveur."""
        was_offline = self.config.offline
        self.config.update(**changes)
        self.store.capacity = self.config.capacity
        if self.config.offline and not was_offline:
            self.stop()
        elif was_offline and not self.config.offline:
            self.start()

    def __enter__(self) -> "FakeKey":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


def _make_handler():
    from emulation_key.handlers import Handler
    return Handler
