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


def test_simulator_stale_start_ignored_after_stop_sync(qtbot, qapp, data_dir):
    ctl = SimulatorController()
    started = []
    ctl.started.connect(started.append)
    ctl.start()
    ctl.stop_sync()
    qtbot.wait(300)
    assert not ctl.running and ctl.url is None and not started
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


# --- surveillance des dossiers sources (ui/watch_service.py, core/folder_watch.py) --------------------------------
def _watch(ctx, monkeypatch, **kw):
    from ui.watch_service import WatchService
    calls = []
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: calls.append(1) or True)
    kw = {"debounce_ms": 80, "stable_ms": 80, "heartbeat_ms": 60, "retry_ms": 80, **kw}
    w = WatchService(ctx, parent=ctx)
    for name, ms in (("_debounce", kw["debounce_ms"]), ("_stable", kw["stable_ms"]), ("_retry", kw["retry_ms"])):
        getattr(w, name).setInterval(ms)
    w._heart.setInterval(kw["heartbeat_ms"])
    if "max_dirs" in kw:
        w.max_dirs = kw["max_dirs"]
    if "poll_ms" in kw:
        w._poll.setInterval(kw["poll_ms"])
    return w, calls


def test_watch_new_file_triggers_indexing_after_debounce(qtbot, ctx, monkeypatch, tmp_path):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    ctx.folders.add(src)
    w, calls = _watch(ctx, monkeypatch)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    qtbot.waitUntil(lambda: w.mode == "watch", timeout=3000)
    (src / "sub" / "Nouveau.exp").write_bytes(b"EXP" * 50)
    (src / ".DS_Store").write_bytes(b"x")                 # non pertinent
    qtbot.waitUntil(lambda: bool(calls), timeout=5000)
    qtbot.wait(300)
    assert len(calls) == 1
    ctx.indexing.finished.emit(None)                      # l'indexation (simulée) se termine
    (src / "sub" / "Nouveau.exp").unlink()                # suppression : réindexe aussi
    qtbot.waitUntil(lambda: len(calls) == 2, timeout=5000)
    w.stop()


def test_watch_ignores_irrelevant_files(qtbot, ctx, monkeypatch, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    ctx.folders.add(src)
    w, calls = _watch(ctx, monkeypatch)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    (src / "notes.txt").write_text("x")
    qtbot.wait(700)
    assert not calls
    (src / "Motif.inf").write_bytes(b"x")                 # compagnon : pertinent
    qtbot.waitUntil(lambda: bool(calls), timeout=5000)
    w.stop()


def test_watch_waits_for_slow_copy(qtbot, ctx, monkeypatch, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    ctx.folders.add(src)
    w, calls = _watch(ctx, monkeypatch)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    f = src / "Gros.exp"
    for _ in range(8):                                    # le fichier grossit sans cesse : jamais stable
        with open(f, "ab") as fh:
            fh.write(b"EXP" * 40)
        qtbot.wait(40)
    assert not calls
    qtbot.waitUntil(lambda: bool(calls), timeout=5000)          # copie terminée : une seule indexation
    qtbot.wait(300)
    assert len(calls) == 1
    w.stop()


def test_watch_rearms_on_folder_added_removed_and_disabled(qtbot, ctx, monkeypatch, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    ctx.folders.add(a)
    w, calls = _watch(ctx, monkeypatch)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    assert str(b) not in w._watcher.directories()
    fb = ctx.folders.add(b)                               # ajout : repéré par le battement, sans appel explicite
    qtbot.waitUntil(lambda: any(d.endswith("/b") for d in w._watcher.directories()), timeout=3000)
    (b / "X.exp").write_bytes(b"EXP" * 30)
    qtbot.waitUntil(lambda: bool(calls), timeout=5000)
    ctx.folders.remove(fb.id)                             # retrait
    qtbot.waitUntil(lambda: not any(d.endswith("/b") for d in w._watcher.directories()), timeout=3000)
    w.set_enabled(False)                                  # désactivation
    assert w.mode == "off" and not w._watcher.directories()
    n = len(calls)
    (a / "Y.exp").write_bytes(b"EXP" * 30)
    qtbot.wait(600)
    assert len(calls) == n
    w.set_enabled(True)
    qtbot.waitUntil(lambda: w.mode == "watch", timeout=3000)
    w.stop()


def test_watch_waits_while_busy_then_indexes(qtbot, ctx, monkeypatch, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    ctx.folders.add(src)
    w, calls = _watch(ctx, monkeypatch)
    busy = {"on": True}
    ctx.indexing.add_blocker(lambda: "conversion en cours" if busy["on"] else None)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    (src / "Z.exp").write_bytes(b"EXP" * 30)
    qtbot.wait(700)
    assert not calls                                      # mise en attente pendant la conversion
    busy["on"] = False
    qtbot.waitUntil(lambda: bool(calls), timeout=5000)
    w.stop()


def test_watch_falls_back_to_polling_over_dir_limit(qtbot, ctx, monkeypatch, tmp_path):
    src = tmp_path / "src"
    for i in range(5):
        (src / f"d{i}").mkdir(parents=True)
    ctx.folders.add(src)
    w, calls = _watch(ctx, monkeypatch, max_dirs=3, poll_ms=100)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    assert w.mode == "poll" and not w._watcher.directories()
    qtbot.waitUntil(lambda: w._mtimes is not None, timeout=3000)
    (src / "d2" / "P.exp").write_bytes(b"EXP" * 30)
    qtbot.waitUntil(lambda: bool(calls), timeout=6000)
    w.stop()


def test_watch_new_patterns_signal_uses_scan_result(qtbot, ctx, monkeypatch, tmp_path):
    from types import SimpleNamespace
    src = tmp_path / "src"
    src.mkdir()
    ctx.folders.add(src)
    w, calls = _watch(ctx, monkeypatch)
    w.start()
    qtbot.waitUntil(lambda: w.mode != "off", timeout=3000)       # armement asynchrone (parcours des dossiers hors thread UI)
    (src / "N.exp").write_bytes(b"EXP" * 30)
    qtbot.waitUntil(lambda: bool(calls), timeout=5000)
    with qtbot.waitSignal(w.new_patterns, timeout=2000) as sig:
        ctx.indexing.finished.emit(SimpleNamespace(new_patterns=3, cancelled=False))
    assert sig.args == [3]
    w.stop()


# --- notifications (ui/notify.py) ---------------------------------------------------------------------------------
def test_notify_background_only_kinds_and_osascript_args(monkeypatch):
    from ui import notify
    sent = []
    monkeypatch.setattr(notify, "_deliver_native", lambda t, b: False)
    monkeypatch.setattr(notify, "_deliver_osascript", lambda t, b: sent.append((t, b)))
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    store = {}

    class S:
        def get(self, k, d=None):
            return store.get(k, d)

    notify.configure(S())
    monkeypatch.setattr(notify, "app_in_foreground", lambda: True)
    assert not notify.notify("t", "b", notify.SEND_DONE) and not sent          # au premier plan : toast suffit
    monkeypatch.setattr(notify, "app_in_foreground", lambda: False)
    assert notify.notify('Titre "x"\\', "Corps\nligne", notify.SEND_DONE)
    assert sent == [('Titre "x"\\', "Corps ligne")]
    store["notify_convert_done"] = False
    assert not notify.notify("t", "b", notify.CONVERT_DONE)
    store["notify_enabled"] = False
    assert not notify.notify("t", "b", notify.NEW_PATTERNS)
    assert not notify.notify("t", "b", "inconnu")
    notify.configure(None)


def test_notify_osascript_uses_argv_not_interpolation(monkeypatch):
    from ui import notify
    seen = {}
    monkeypatch.setattr(notify.subprocess, "run", lambda cmd, **k: seen.update(cmd=cmd))
    notify._deliver_osascript('a" & quit', "b")
    import time
    for _ in range(100):
        if seen:
            break
        time.sleep(0.01)
    assert seen["cmd"][-2:] == ['a" & quit', "b"] and all('quit' not in x for x in seen["cmd"][:-2])


def test_notify_never_raises(monkeypatch):
    from ui import notify

    def boom(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(notify, "app_in_foreground", lambda: False)
    monkeypatch.setattr(notify, "_deliver_native", boom)
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    assert notify.notify("t", "b", notify.SEND_DONE) is False


def test_shutdown_garde_la_base_ouverte_si_une_tache_tourne_encore(ctx, monkeypatch):
    fermee = []
    ferme_vraiment = ctx.db.close_all
    monkeypatch.setattr(ctx.runner, "shutdown", lambda ms: False)          # un envoi lent n'a pas fini
    monkeypatch.setattr(ctx.db, "close_all", lambda: fermee.append(1))
    ctx.shutdown()
    assert fermee == []
    ferme_vraiment()
