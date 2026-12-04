import threading
import time

import pytest
import requests
from PySide6.QtCore import QTimer

from core import contract as c
from core import paths
from core.key_client import DongleUnreachable
from ui.dongle_service import MODE_NETWORK, MODE_SIMULATION, DongleService
from ui.simulator_controller import SimulatorController
from ui.workers import TaskRunner

STATUS = c.KeyStatus(api=1, online=True, mode=c.MODE_USB, network="sta", ip=None,
                     sd=c.SdInfo(True, 10, 5), max_upload=1000)


class StubClient:
    calls = 0
    active = 0
    peak = 0
    delay = 0.0
    fail = False
    lock = threading.Lock()

    def __init__(self, url):
        self.url = url

    def status(self):
        cls = StubClient
        with cls.lock:
            cls.calls += 1
            cls.active += 1
            cls.peak = max(cls.peak, cls.active)
        try:
            time.sleep(cls.delay)
            if cls.fail:
                raise DongleUnreachable("Impossible de joindre la clé.")
            return STATUS
        finally:
            with cls.lock:
                cls.active -= 1

    def close(self):
        pass


@pytest.fixture
def stub():
    StubClient.calls = StubClient.active = StubClient.peak = 0
    StubClient.delay, StubClient.fail = 0.0, False
    return StubClient


@pytest.fixture
def svc(qapp, stub):
    r = TaskRunner()
    s = DongleService(r, factory=StubClient, poll_ms=20)
    yield s
    s.stop()
    r.shutdown(3000)


def test_simulator_start_stop_and_sd_dir(qtbot, qapp, data_dir):
    ctl = SimulatorController()
    with qtbot.waitSignal(ctl.started, timeout=5000) as sig:
        ctl.start()
    url = sig.args[0]
    assert ctl.running and url.startswith("http://127.0.0.1:")
    assert requests.get(url + "/status", timeout=3).json()["api"] == 1
    assert ctl._key.root == paths.simulator_sd_dir()
    with qtbot.waitSignal(ctl.stopped, timeout=5000):
        ctl.stop()
    assert not ctl.running
    with pytest.raises(requests.RequestException):
        requests.get(url + "/status", timeout=1)
    ctl.shutdown()


def test_simulator_error_signal(qtbot, qapp, data_dir):
    ctl = SimulatorController()
    with qtbot.waitSignal(ctl.error, timeout=5000) as sig:
        ctl.start({"fault": "inconnue"})
    assert "inconnue" in sig.args[0]
    ctl.shutdown()


def test_simulator_reconfigure_offline_online(qtbot, qapp, data_dir):
    ctl = SimulatorController()
    with qtbot.waitSignal(ctl.started, timeout=5000) as sig:
        ctl.start()
    url = sig.args[0]
    ctl.reconfigure(offline=True)
    def down():
        try:
            requests.get(url + "/status", timeout=0.5)
            return False
        except requests.RequestException:
            return True
    qtbot.waitUntil(down, timeout=5000)
    ctl.reconfigure(offline=False)
    qtbot.waitUntil(lambda: not down(), timeout=5000)
    ctl.shutdown()


def test_dongle_online_then_offline(qtbot, svc, stub):
    states = []
    svc.state_changed.connect(lambda s: states.append(s.kind))
    assert svc.state.kind == "unconfigured"
    svc.set_network("http://192.168.1.20")
    qtbot.waitUntil(lambda: svc.state.kind == "online", timeout=3000)
    assert svc.mode == MODE_NETWORK and not svc.state.simulated
    stub.fail = True
    qtbot.waitUntil(lambda: svc.state.kind == "offline", timeout=3000)
    assert "joindre" in svc.state.detail
    svc.clear()
    assert svc.state.kind == "unconfigured" and svc.mode is None


def test_dongle_polls_never_overlap(qtbot, svc, stub):
    stub.delay = 0.12
    svc.set_simulation("http://127.0.0.1:9")
    qtbot.wait(800)
    assert stub.calls >= 3
    assert stub.peak == 1
    assert svc.mode == MODE_SIMULATION and svc.state.simulated


def test_dongle_ignores_stale_result_after_reconfiguration(qtbot, svc, stub):
    stub.delay = 0.2
    svc.set_network("http://192.168.1.20")
    svc.clear()
    qtbot.wait(500)
    assert svc.state.kind == "unconfigured"


def test_ui_stays_responsive_with_5s_latency(qtbot, ctx, data_dir):
    ctx.simulator.config.update(latency_s=5.0)
    ctx.save_simulator_config()                  # réglage de l'utilisateur : prime sur les valeurs du mode simulation
    with qtbot.waitSignal(ctx.simulator.started, timeout=5000):
        ctx.use_simulation()
    ticks = []
    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start()
    t0 = time.monotonic()
    ctx.dongle.check_now()                       # ne doit pas bloquer
    assert time.monotonic() - t0 < 0.2
    qtbot.wait(1500)
    timer.stop()
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    assert len(ticks) > 30 and max(gaps) < 0.3
    assert ctx.dongle.state.kind == "unknown"    # la réponse (5 s) n'est pas encore arrivée
    t0 = time.monotonic()
    ctx.shutdown()                               # le sommeil de 5 s est interrompu
    assert time.monotonic() - t0 < 3.5


def test_restore_connection_in_simulation(qtbot, ctx):
    ctx.settings.set("dongle_mode", "simulation")
    ctx.restore_connection()
    qtbot.waitUntil(lambda: ctx.dongle.state.kind == "online", timeout=5000)
    assert ctx.dongle.simulated
