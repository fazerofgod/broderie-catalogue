"""Veille de la clé : contrat, simulateur, cadence du sondage et affichage."""
import time

import pytest
from PySide6.QtCore import Qt

from core import contract as c
from core.key_client import DongleUnreachable, KeyClient
from tests.test_ui_services import STATUS, StubClient
from ui import link as lk
from ui.dongle_service import DongleService
from ui.widgets.machine_card import MachineCard
from ui.workers import TaskRunner

BASE = {"api": 1, "online": True, "mode": "usb_msc", "network": "sta", "ip": "1.2.3.4",
        "sd": {"present": True, "total": 8, "free": 4}}


def test_contract_sleep_fields_optional_and_tolerant():
    st = c.KeyStatus.from_json(BASE)
    assert st.sleeping is None and st.sleep_after_s is None
    st = c.KeyStatus.from_json({**BASE, "sleeping": True, "sleep_after_s": 120})
    assert st.sleeping is True and st.sleep_after_s == 120
    for bad in ("oui", 1, None, 2.5, [True]):
        assert c.KeyStatus.from_json({**BASE, "sleeping": bad, "sleep_after_s": bad}).sleeping is None
    for bad in ("x", -3, True, 1.5):
        assert c.KeyStatus.from_json({**BASE, "sleep_after_s": bad}).sleep_after_s is None


def test_simulator_sleeps_after_inactivity_and_wakes_on_files(key):
    cl = KeyClient(key.url)
    try:
        assert cl.status().sleeping is None          # défaut : pas de veille
        key.reconfigure(sleep_after_s=0.3)
        key.last_activity = time.monotonic()
        assert cl.status().sleeping is False and cl.status().sleep_after_s == 0
        time.sleep(0.4)
        assert cl.status().sleeping is True          # /status ne réveille pas
        assert cl.status().sleeping is True
        cl.files()
        assert cl.status().sleeping is False
    finally:
        cl.close()


# --- cadence du sondage -----------------------------------------------------------------------------------------
@pytest.fixture
def svc(qapp):
    StubClient.fail = False
    r = TaskRunner()
    s = DongleService(r, factory=StubClient)
    s._url = "http://x"
    yield s
    s.stop()
    r.shutdown(3000)


def test_backoff_offline_then_reset(svc):
    seen = []
    for _ in range(5):
        svc._on_failure(svc._token, "boum")
        seen.append(svc._timer.interval())
    assert seen == [10000, 20000, 30000, 30000, 30000]
    svc._on_status(svc._token, STATUS)
    assert svc._timer.interval() == 5000
    svc._on_failure(svc._token, "boum")
    svc._suspended = 1                                # check_now ne lance rien, mais remet la cadence
    svc.check_now()
    assert svc._timer.interval() == 5000


def test_inactive_slows_and_active_checks_now(svc, monkeypatch):
    calls = []
    monkeypatch.setattr(svc, "_poll", lambda: calls.append(1))
    svc.on_app_state(Qt.ApplicationState.ApplicationInactive)
    assert svc._timer.interval() == 30000 and not calls
    svc._on_failure(svc._token, "x")
    assert svc._timer.interval() == 30000             # plafond commun
    svc.on_app_state(Qt.ApplicationState.ApplicationActive)
    assert svc._timer.interval() == 5000 and calls == [1]


def test_status_probe_uses_short_read_timeout(qtbot, svc):
    svc._runner = svc._runner
    seen = []
    class C(StubClient):
        def status(self):
            seen.append(self.timeout)
            return STATUS
    svc.factory = C
    svc.check_now()
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen == [(2.0, 4.0)]


# --- affichage --------------------------------------------------------------------------------------------------
def _st(sleeping):
    return c.KeyStatus(api=1, online=True, mode=c.MODE_USB, network="sta", ip=None,
                       sd=c.SdInfo(True, 64 * lk._MO, 64 * lk._MO), max_upload=1, sleeping=sleeping)


def _dongle(status):
    from ui.dongle_service import DongleState
    return DongleState("online", "Connectée", status=status)


def test_link_state_sleeping_summary():
    ls = lk.from_dongle(_dongle(_st(True)))
    assert ls.sleeping and ls.can_send and ls.summary == "Connectée · en veille · 64 Mo libres"
    for s in (False, None):
        ls = lk.from_dongle(_dongle(_st(s)))
        assert not ls.sleeping and ls.summary == "Connectée · 64 Mo libres"
    off = lk.from_dongle(type(_dongle(None))("offline", "Hors ligne", status=_st(True)))
    assert not off.sleeping


def test_machine_card_tooltip_mentions_sleep(qtbot, ctx):
    card = MachineCard(ctx)
    qtbot.addWidget(card)
    card.show_state(lk.from_dongle(_dongle(_st(True))))
    assert "économise l'énergie" in card.toolTip() and "en veille" in card.toolTip()
    card.show_state(lk.from_dongle(_dongle(_st(False))))
    assert "économise" not in card.toolTip()
