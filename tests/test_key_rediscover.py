"""Redécouverte de la clé quand la box lui a donné une autre adresse."""
import pytest
from PySide6.QtCore import Qt

from core import discovery
from ui.dongle_service import MODE_NETWORK, MODE_SIMULATION, REDISCOVER_AFTER, REDISCOVER_EVERY_S, DongleService
from ui.workers import TaskRunner
from tests.test_ui_services import StubClient


@pytest.fixture
def env(qapp, qtbot, key, monkeypatch):
    StubClient.fail = False
    r = TaskRunner()
    s = DongleService(r, factory=StubClient)
    s._mode, s._url = MODE_NETWORK, "http://127.0.0.1:9"        # port fermé : clé « partie »
    s.now = 1000.0
    s._clock = lambda: s.now
    s.calls, s.result, s.moved, s.toasts = [], [key.url], [], []
    s.relocator = lambda u: (s.moved.append(u), setattr(s, "_url", u))
    s.relocated.connect(s.toasts.append)

    def fake(**kw):
        s.calls.append(kw)
        return s.result

    monkeypatch.setattr(discovery, "discover_all", fake)
    yield s
    s.stop()
    r.shutdown(3000)


def fail(s, n=1):
    for _ in range(n):
        s._on_failure(s._token, "x")


def test_no_discovery_before_three_failures_then_relocates(env, qtbot):
    fail(env, REDISCOVER_AFTER - 1)
    assert not env.calls and not env._discovering
    fail(env)
    qtbot.waitUntil(lambda: bool(env.moved), timeout=3000)
    assert len(env.calls) == 1 and env.calls[0]["known_ip"] == "127.0.0.1"
    assert env.toasts == [env.moved[0].split("//")[1].split(":")[0]]


def test_hostname_url_keeps_name_lookup(env, qtbot):
    env._url = "http://bernina.local"
    fail(env, 3)
    qtbot.waitUntil(lambda: bool(env.calls), timeout=3000)
    assert env.calls[0]["hostname"] == "bernina.local" and "known_ip" not in env.calls[0]


def test_throttled_five_minutes(env, qtbot):
    env.result = []
    fail(env, 3)
    qtbot.waitUntil(lambda: not env._discovering, timeout=3000)
    assert len(env.calls) == 1
    env.now += REDISCOVER_EVERY_S - 1
    fail(env)
    assert len(env.calls) == 1
    env.now += 2
    fail(env)
    qtbot.waitUntil(lambda: len(env.calls) == 2, timeout=3000)


def test_one_at_a_time(env):
    env._discovering = True
    fail(env, 4)
    assert not env.calls


def test_ambiguous_or_same_url_changes_nothing(env, qtbot):
    env.result = ["http://192.168.0.5", "http://192.168.0.6"]
    fail(env, 3)
    qtbot.waitUntil(lambda: not env._discovering and bool(env.calls), timeout=3000)
    assert not env.moved
    env.now += 1000
    env.result = [env._url]
    fail(env)
    qtbot.waitUntil(lambda: len(env.calls) == 2 and not env._discovering, timeout=3000)
    assert not env.moved and not env.toasts


@pytest.mark.parametrize("case", ["busy", "simulation", "suspended", "idle"])
def test_never_when_busy_simulated_suspended_idle(env, case):
    if case == "busy":
        env.can_discover = lambda: False
    elif case == "simulation":
        env._mode = MODE_SIMULATION
    elif case == "suspended":
        env._suspended = 1
    else:
        env.on_app_state(Qt.ApplicationState.ApplicationInactive)
    fail(env, 5)
    assert not env.calls


def test_success_resets_counter(env):
    fail(env, 2)
    env._on_status(env._token, __import__("tests.test_ui_services", fromlist=["STATUS"]).STATUS)
    fail(env, 2)
    assert not env.calls
