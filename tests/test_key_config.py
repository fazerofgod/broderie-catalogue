"""Réglages d'énergie et d'écran de la clé : contrat, client <-> simulateur, UI (Réglages et onglet Clé)."""
import pytest
import requests

from core import contract as c
from core.key_client import DongleInvalid, DongleOutdated, KeyClient
from ui.settings import SettingsDialog
from ui.widgets.key_tab import KeyTab

BALANCED = c.PRESETS["balanced"]


@pytest.fixture
def cl(key):
    client = KeyClient(key.url)
    yield client
    client.close()


def post(key, path, **kw):
    return requests.post(key.url + path, timeout=5, **kw)


# --- contrat -------------------------------------------------------------------------------------------
def test_presets_and_defaults():
    assert list(c.PRESETS) == ["reactive", "balanced", "cool"]
    assert c.PRESETS["reactive"]["sleep_after_s"] == 300 and c.PRESETS["cool"]["led_mode"] == "off"
    assert c.PRESETS["cool"]["tx_power_dbm"] == 15 and c.KeyConfig().fields() == BALANCED
    assert c.KeyConfig().validate() is None
    assert c.HTTP_STATUS_BY_CODE[c.E_INVALID_CONFIG] == 422


def test_config_from_json_tolerant():
    cfg = c.KeyConfig.from_json({"config": {"preset": "cool", "brightness": 999, "led_mode": "x",
                                            "tx_power_dbm": 15, "sleep_after_s": 120, "zzz": 1}})
    assert cfg.preset == "cool" and cfg.brightness == 40 and cfg.led_mode == "status"
    assert cfg.tx_power_dbm == 15.0 and cfg.sleep_after_s == 120
    assert c.KeyConfig.from_json({"config": "?"}) == c.KeyConfig() and c.KeyConfig.from_json(None) == c.KeyConfig()
    assert c.KeyConfig.from_json({"preset": "nope"}).preset == "balanced"


def test_validate_ranges():
    bad = [{"sleep_after_s": 14}, {"sleep_after_s": 3601}, {"brightness": 4}, {"dim_after_s": 601},
           {"dim_brightness": 51}, {"screen_mode": "x"}, {"cpu_active_mhz": 80}, {"cpu_sleep_mhz": 240},
           {"wifi_ps_active": "x"}, {"tx_power_dbm": 14}, {"led_mode": "x"}, {"preset": "x"}, {"brightness": True}]
    assert all(c.validate_config_fields(b) for b in bad)
    assert c.validate_config_fields({"sleep_after_s": 15, "brightness": 100, "tx_power_dbm": 8.5}) is None
    assert c.KeyConfig(brightness=1).validate()


def test_status_screen_on_optional():
    base = {"api": 1, "sd": {"present": True}}
    assert c.KeyStatus.from_json(base).screen_on is None
    assert c.KeyStatus.from_json({**base, "screen_on": False}).screen_on is False
    assert c.KeyStatus.from_json({**base, "screen_on": "oui"}).screen_on is None


# --- client <-> simulateur -----------------------------------------------------------------------------
def test_status_announces_features_and_screen(cl):
    st = cl.status()
    assert {c.FEATURE_CONFIG, c.FEATURE_SCREEN} <= set(st.features) and st.screen_on is True


def test_get_set_config_preset_then_override(cl, key):
    assert cl.get_config() == c.KeyConfig()
    cfg = cl.set_config(preset="cool")
    assert cfg.preset == "cool" and cfg.fields() == c.PRESETS["cool"] and key.dev_config["led_mode"] == "off"
    assert cl.get_config() == cfg                                      # persistant
    cfg = cl.set_config(preset="reactive", brightness=70)             # préréglage d'abord, puis surcharge
    assert cfg.preset == "custom" and cfg.brightness == 70 and cfg.sleep_after_s == 300
    assert cl.set_config(preset="balanced").preset == "balanced"
    assert cl.set_config(tx_power_dbm=11).tx_power_dbm == 11.0 and key.dev_config["preset"] == "custom"


def test_client_refuses_invalid_before_sending(cl):
    with pytest.raises(DongleInvalid) as e:
        cl.set_config(brightness=2)
    assert e.value.code == c.E_INVALID_CONFIG
    with pytest.raises(DongleInvalid):
        cl.screen()


def test_config_http_errors(key):
    js = {"Content-Type": "application/json"}
    assert post(key, "/config", data=b"{}", headers={"Content-Type": "text/plain"}).status_code == 415
    assert post(key, "/config", data=b"x" * 2000, headers=js).status_code == 413
    for body in (b"{", b"[]", b'{"foo": 1}', b'{"brightness": "50"}', b'{"brightness": true}',
                 b'{"tx_power_dbm": "15"}', b'{"preset": 3}', b'{"led_mode": 1}'):
        assert post(key, "/config", data=body, headers=js).status_code == 400, body
    for body in (b'{"brightness": 4}', b'{"sleep_after_s": 3601}', b'{"tx_power_dbm": 14}', b'{"preset": "x"}',
                 b'{"cpu_active_mhz": 80}', b'{"screen_mode": "x"}'):
        r = post(key, "/config", data=body, headers=js)
        assert r.status_code == 422 and r.json()["error"]["code"] == c.E_INVALID_CONFIG, body
    assert key.dev_config["brightness"] == 40                          # rien n'a été appliqué


def test_firmware_parity_integral_floats_and_tolerance(key):
    """Parité avec `intIn` / hScreen du firmware : 50.0 accepté, 50.5 -> 422, identify:false -> 200, tx à 0,001."""
    js = {"Content-Type": "application/json"}
    r = post(key, "/config", data=b'{"brightness": 50.0, "sleep_after_s": 120.0}', headers=js)
    assert r.status_code == 200 and r.json()["config"]["brightness"] == 50
    assert key.dev_config["brightness"] == 50 and isinstance(key.dev_config["sleep_after_s"], int)
    r = post(key, "/config", data=b'{"brightness": 50.5}', headers=js)
    assert r.status_code == 422 and r.json()["error"]["code"] == c.E_INVALID_CONFIG
    assert post(key, "/config", data=b'{"brightness": "50"}', headers=js).status_code == 400
    r = post(key, "/config", data=b'{"tx_power_dbm": 15.0004}', headers=js)
    assert r.status_code == 200 and key.dev_config["tx_power_dbm"] == 15.0
    assert post(key, "/config", data=b'{"tx_power_dbm": 15.01}', headers=js).status_code == 422
    assert post(key, "/screen", data=b'{"brightness": 60.0}', headers=js).json()["brightness"] == 60
    assert post(key, "/screen", data=b'{"brightness": 60.5}', headers=js).status_code == 422
    n = key.identify_count
    assert post(key, "/screen", data=b'{"identify": false}', headers=js).status_code == 200
    assert key.identify_count == n
    assert c.validate_config_fields({"brightness": 50.0, "tx_power_dbm": 15.0004}) is None   # client aligné


def test_missing_content_length_is_411(key):
    import socket
    h = key.url.split("//")[1]
    s = socket.create_connection((h.split(":")[0], int(h.split(":")[1])), timeout=5)
    s.sendall(b"POST /config HTTP/1.0\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n\r\n")
    assert s.recv(64).startswith(b"HTTP/1.0 411")
    s.close()


def test_screen_route(cl, key):
    assert cl.screen(on=False) == {"on": False, "brightness": 40}
    assert key.screen_on is False and cl.status().screen_on is False
    assert cl.screen(on=True, brightness=80) == {"on": True, "brightness": 80}
    cl.screen(identify=True)
    assert key.identify_count == 1
    js = {"Content-Type": "application/json"}
    for body in (b"{}", b'{"on": 1}', b'{"identify": 1}', b'{"brightness": "1"}', b'{"zz": 1}', b"["):
        assert post(key, "/screen", data=body, headers=js).status_code == 400, body
    assert post(key, "/screen", data=b'{"brightness": 101}', headers=js).status_code == 422
    assert post(key, "/screen", data=b"{}", headers={"Content-Type": "text/plain"}).status_code == 415


def test_screen_does_not_count_as_activity(cl, key):
    key.last_activity = 12.0
    cl.screen(on=True)
    assert key.last_activity == 12.0
    cl.get_config()
    assert key.last_activity != 12.0


COLOR = {"rgb": "#112233", "brand": "Madeira", "ref": "1000", "name": "Rouge", "length_m": 3.4}


def test_screen_info_route(cl, key):
    assert cl.screen_info("Rose", [COLOR, {"rgb": "#FFFFFF"}]) == 2
    assert key.screen_info["title"] == "Rose" and len(key.screen_info["colors"]) == 2
    js = {"Content-Type": "application/json"}
    import json
    def send(obj):
        return post(key, "/screen/info", data=json.dumps(obj), headers=js).status_code
    assert send({"title": "x", "colors": [COLOR] * 8}) == 200
    for bad in ({"colors": []}, {"title": 1, "colors": []}, {"title": "x", "colors": "?"},
                {"title": "x", "colors": ["?"]}, {"title": "x", "colors": [{"brand": "a"}]},
                {"title": "x", "colors": [{**COLOR, "name": 3}]}, {"title": "x", "colors": [], "z": 1}):
        assert send(bad) == 400, bad
    for bad in ({"title": "x" * 25, "colors": []}, {"title": "x", "colors": [COLOR] * 9},
                {"title": "x", "colors": [{**COLOR, "rgb": "112233"}]},
                {"title": "x", "colors": [{**COLOR, "brand": "x" * 13}]},
                {"title": "x", "colors": [{**COLOR, "ref": "x" * 11}]},
                {"title": "x", "colors": [{**COLOR, "name": "x" * 21}]},
                {"title": "x", "colors": [{**COLOR, "length_m": 10000}]},
                {"title": "x", "colors": [{**COLOR, "length_m": -1}]}):
        assert send(bad) == 422, bad
    assert post(key, "/screen/info", data=b"x" * 2000, headers=js).status_code == 413


def test_old_firmware_is_outdated(cl, key, monkeypatch):
    from emulation_key import handlers
    monkeypatch.setattr(handlers, "ROUTES", {k: v for k, v in handlers.ROUTES.items()
                                              if k not in ("/config", "/screen", "/screen/info")})
    for call in (cl.get_config, lambda: cl.set_config(brightness=50), lambda: cl.screen(on=True),
                 lambda: cl.screen_info("x", [])):
        with pytest.raises(DongleOutdated):
            call()


# --- UI : Réglages › Clé › Énergie et écran -------------------------------------------------------------
def _online(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(lambda: ctx.dongle.state.kind == "online", timeout=8000)


@pytest.fixture
def energy(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    yield d.pages["key"].energy          # le dialogue reste référencé tant que le test tourne


def test_energy_no_key(energy):
    e = energy
    assert "Aucune clé" in e.state_label.text() and not e.preset_btns["cool"].isEnabled()


def test_energy_reads_then_preset_changes_fake_key(qtbot, ctx, key, energy):
    e = energy
    _online(qtbot, ctx, key)
    qtbot.waitUntil(lambda: e.preset_btns["cool"].isEnabled(), timeout=5000)
    assert e.preset_btns["balanced"].isChecked() and "Équilibré" in e.help_label.text()
    e.preset_btns["cool"].click()
    qtbot.waitUntil(lambda: key.dev_config["preset"] == "cool", timeout=5000)
    qtbot.waitUntil(lambda: e.preset_btns["cool"].isChecked() and "Fraîcheur max" in e.help_label.text())
    assert e.fields["brightness"].value() == 25 and key.dev_config["wifi_ps_sleep"] == "max"


def test_energy_detail_edit_is_debounced_and_becomes_custom(qtbot, ctx, key, energy):
    e = energy
    _online(qtbot, ctx, key)
    qtbot.waitUntil(lambda: e.fields["brightness"].isEnabled(), timeout=5000)
    e.fields["brightness"].setValue(55)
    e.fields["tx_power_dbm"].setCurrentIndex(e.fields["tx_power_dbm"].findData(13.0))
    e.fields["tx_power_dbm"].activated.emit(e.fields["tx_power_dbm"].currentIndex())
    assert key.dev_config["brightness"] == 40                          # pas encore envoyé (délai)
    qtbot.waitUntil(lambda: key.dev_config["brightness"] == 55, timeout=5000)
    assert key.dev_config["tx_power_dbm"] == 13.0 and key.dev_config["preset"] == "custom"
    qtbot.waitUntil(lambda: not e.preset_btns["custom"].isHidden() and e.preset_btns["custom"].isChecked())


def test_energy_key_without_config_feature_is_disabled(qtbot, ctx, key, energy):
    key.reconfigure(features_off=(c.FEATURE_CONFIG,))
    _online(qtbot, ctx, key)
    qtbot.waitUntil(lambda: "Mettez à jour le logiciel de la clé" in energy.state_label.text(), timeout=5000)
    assert not energy.preset_btns["cool"].isEnabled() and not energy.fields["brightness"].isEnabled()


# --- UI : onglet Clé ------------------------------------------------------------------------------------
def test_key_tab_screen_buttons(qtbot, ctx, key):
    _online(qtbot, ctx, key)
    tab = KeyTab(ctx)
    qtbot.addWidget(tab)
    qtbot.waitUntil(lambda: tab.screen_btn.isEnabled(), timeout=5000)
    assert tab.screen_btn.text() == "Éteindre l'écran" and tab.identify_btn.isEnabled()
    assert tab.toggle_screen()
    qtbot.waitUntil(lambda: key.screen_on is False, timeout=5000)
    qtbot.waitUntil(lambda: tab.screen_btn.text() == "Allumer l'écran" and tab.screen_btn.isEnabled(), timeout=5000)
    assert tab.identify() and (qtbot.waitUntil(lambda: key.identify_count == 1, timeout=5000) or True)


def test_key_tab_screen_buttons_disabled_without_feature(qtbot, ctx, key):
    key.reconfigure(features_off=(c.FEATURE_SCREEN,))
    _online(qtbot, ctx, key)
    tab = KeyTab(ctx)
    qtbot.addWidget(tab)
    qtbot.waitUntil(lambda: tab.refresh_btn.isEnabled(), timeout=5000)
    assert not tab.screen_btn.isEnabled() and not tab.identify_btn.isEnabled()
