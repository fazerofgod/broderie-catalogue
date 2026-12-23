"""Mise à jour du logiciel de la clé par le Wi-Fi : versions, client /ota, simulateur, run_update, annonce, UI."""
import hashlib
import sys

import pytest
import requests

from core import contract as c, firmware_update as fu, key_setup as ks
from core.key_client import DongleInvalid, KeyClient
from ui import dialogs, notify
from ui.widgets.key_files_view import KeyFilesView

OLD, NEW = "tdongle-1.2.0", "tdongle-1.3.0"
IMAGE = b"\x00ESP" * 64 + NEW.encode() + b"\x00" * 64


def ok(cond):
    return lambda: bool(cond())


def _status(fw, features=()):
    return c.KeyStatus.from_json({"api": 1, "firmware": fw, "features": list(features)})


@pytest.fixture
def cl(key):
    client = KeyClient(key.url)
    yield client
    client.close()


@pytest.fixture
def fast(monkeypatch, key, tmp_path):
    """Image factice, aucune compilation, redémarrage simulé court."""
    img = tmp_path / "BerninaKey.ino.bin"
    img.write_bytes(IMAGE)
    monkeypatch.setattr(fu, "app_image", lambda: img)
    monkeypatch.setattr(ks, "firmware_stale", lambda *a, **k: False)
    monkeypatch.setattr(fu, "PROBE_EVERY_S", 0.1)
    monkeypatch.setattr(fu, "FIRST_PROBE_S", 0.1)
    monkeypatch.setattr(fu, "STABLE_S", 0.3)
    key.reconfigure(firmware=OLD, reboot_s=0.4)
    return img


def _run(key, **kw):
    stages, msgs = [], []
    v = fu.run_update(lambda: KeyClient(key.url), lambda d, t: None, None, msgs.append, NEW,
                      stage=stages.append, **kw)
    return v, stages, msgs


# --- versions ---------------------------------------------------------------------------------------------
def test_parse_version():
    assert fu.parse_version("tdongle-1.2.0") == (1, 2, 0)
    assert fu.parse_version("tdongle-1.10.3") > fu.parse_version("tdongle-1.9.9")
    assert fu.parse_version("sim-1.0") is None and fu.parse_version("") is None and fu.parse_version(None) is None
    assert fu.parse_version("tdongle-1.2") is None


@pytest.mark.parametrize("have, want, res", [
    ("tdongle-1.1.1", NEW, True), (NEW, NEW, False), ("tdongle-1.4.0", NEW, False),
    ("sim-1.0", NEW, False), ("", NEW, False), ("inconnu", NEW, False), (OLD, None, False), (OLD, "x", False)])
def test_update_available(have, want, res):
    assert fu.update_available(_status(have), want) is res
    assert not fu.update_available(None, NEW)


def test_can_ota_and_tolerant_rollback_field():
    assert fu.can_ota(_status(OLD, [c.FEATURE_OTA])) and not fu.can_ota(_status(OLD, ["rename"]))
    assert _status(OLD).ota_rollback is None
    assert c.KeyStatus.from_json({"api": 1, "ota_rollback": True}).ota_rollback is True
    assert c.KeyStatus.from_json({"api": 1, "ota_rollback": "oui"}).ota_rollback is None


# --- client /ota --------------------------------------------------------------------------------------------
def test_ota_sends_plain_content_length(cl, key):
    from core.key_client import _Body
    req = requests.Request("POST", key.url + "/ota", data=_Body(IMAGE, None, None),
                           headers={"Content-Length": str(len(IMAGE))})
    headers = requests.Session().prepare_request(req).headers
    assert headers["Content-Length"] == str(len(IMAGE)) and "Transfer-Encoding" not in headers
    got = []
    cl.ota(IMAGE, hashlib.sha256(IMAGE).hexdigest(), lambda d, t: got.append((d, t)))   # le simulateur refuse chunked
    assert got[-1] == (len(IMAGE), len(IMAGE))


def test_ota_errors(cl, key):
    with pytest.raises(DongleInvalid) as e:
        cl.ota(IMAGE, "0" * 64)
    assert e.value.code == c.E_CHECKSUM and e.value.status == 422
    key.reconfigure(ota_max=10)
    with pytest.raises(DongleInvalid) as e:
        cl.ota(IMAGE, hashlib.sha256(IMAGE).hexdigest())
    assert e.value.code == c.E_TOO_LARGE and e.value.status == 413
    key.reconfigure(ota_max=1 << 20)
    bad = b"pas une image"
    with pytest.raises(DongleInvalid) as e:
        cl.ota(bad, hashlib.sha256(bad).hexdigest())
    assert e.value.code == c.E_INVALID_IMAGE and "refusé" in e.value.message
    with pytest.raises(DongleInvalid) as e:
        cl.ota(IMAGE, "zz")
    assert e.value.code == c.E_BAD_REQUEST
    assert cl.status().firmware == OLD or cl.status().firmware.startswith("sim-")   # rien n'a été adopté


def test_simulator_default_firmware_never_announces(cl):
    st = cl.status()
    assert st.firmware.startswith("sim-") and c.FEATURE_OTA in st.features and st.ota_rollback is False
    assert not fu.update_available(st, NEW)


# --- run_update -------------------------------------------------------------------------------------------
def test_run_update_success(key, fast):
    v, stages, msgs = _run(key)
    assert v == NEW and stages[0] == fu.PREPARE and fu.SEND in stages and fu.REBOOT in stages
    assert stages[-1] == fu.VERIFY
    st = KeyClient(key.url).status()
    assert st.firmware == NEW and st.ota_rollback is False


def test_run_update_builds_first_when_stale(key, fast, monkeypatch):
    built = []
    monkeypatch.setattr(ks, "firmware_stale", lambda *a, **k: True)
    monkeypatch.setattr(ks, "build_firmware", lambda on_line, cancel=None: built.append(1))
    v, _s, msgs = _run(key)
    assert v == NEW and built == [1] and "Préparation du logiciel…" in msgs


def test_run_update_rollback(key, fast):
    key.reconfigure(fault="ota_rollback")
    with pytest.raises(fu.UpdateError, match="revenue à l'ancienne"):
        _run(key)
    st = KeyClient(key.url).status()
    assert st.firmware == OLD and st.ota_rollback is True


def test_run_update_never_comes_back(key, fast):
    key.reconfigure(reboot_s=30)
    with pytest.raises(fu.UpdateError, match="débranchez-la"):
        _run(key, timeout_s=1)


def test_run_update_cancel_before_send(key, fast):
    import threading
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(fu.UpdateCancelled):
        fu.run_update(lambda: KeyClient(key.url), lambda d, t: None, cancel, lambda m: None, NEW)
    assert KeyClient(key.url).status().firmware == OLD


def test_run_update_without_image(key, fast, monkeypatch):
    monkeypatch.setattr(fu, "app_image", lambda: None)
    with pytest.raises(fu.UpdateError, match="pas disponible"):
        _run(key)


# --- chemins dans le .app ---------------------------------------------------------------------------------
def test_bundle_paths_never_compile(monkeypatch, tmp_path):
    fw = tmp_path / ks.FIRMWARE_REL
    build = fw / "build" / "esp32.esp32.esp32s3"
    build.mkdir(parents=True)
    (fw / "app.h").write_text('#define FIRMWARE_VERSION "tdongle-1.3.0"\n')
    (build / "BerninaKey.ino.bin").write_bytes(IMAGE)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert ks.app_root() == tmp_path and ks.sketch_dir() == fw and ks.build_dir() == build
    assert ks.expected_firmware(ks.sketch_dir()) == "tdongle-1.3.0"
    assert ks.firmware_stale(ks.sketch_dir(), ks.build_dir()) is False        # pas de .ino/.cpp : rien à compiler
    assert fu.app_image() == build / "BerninaKey.ino.bin"
    monkeypatch.setattr(ks, "SKETCH", fw)
    with pytest.raises(ks.SetupError, match="sources"):
        ks.build_firmware(lambda line: None)


def test_dev_paths_see_sources():
    assert ks.firmware_stale() in (True, False) and ks.sketch_dir() == ks.SKETCH


# --- UI -------------------------------------------------------------------------------------------------
@pytest.fixture
def old_key(qtbot, ctx, key, fast, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "notify", lambda *a, **k: sent.append(a) or True)
    ctx.key_update.expected = NEW
    ctx.key_update.sent = sent
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.key_update.pending), timeout=8000)
    return key


def test_announcement_once_per_version(qtbot, ctx, key, fast, monkeypatch):
    sent, toasts = [], []
    monkeypatch.setattr(notify, "notify", lambda *a, **k: sent.append(a) or True)
    ctx.key_update.expected = NEW
    ctx.key_update.announced.connect(toasts.append)
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.key_update.pending), timeout=8000)
    assert toasts == ["Mise à jour du logiciel de la clé disponible (1.2.0 → 1.3.0)"] and len(sent) == 1
    assert ctx.settings.get("key_update_announced") == NEW
    ctx.key_update._on_state(ctx.dongle.state)            # nouvel état « en ligne » : pas de seconde annonce
    ctx.dongle.check_now()
    qtbot.wait(300)
    assert len(toasts) == 1 and len(sent) == 1 and ctx.key_update.pending


def test_no_announcement_for_simulator_default(qtbot, ctx, key):
    ctx.key_update.expected = NEW
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    assert not ctx.key_update.pending and ctx.settings.get("key_update_announced") is None


def test_banner_and_menu_on_key_page(qtbot, ctx, old_key):
    from ui.widgets.machine_card import MachineCard
    page = KeyFilesView(ctx)
    qtbot.addWidget(page)
    assert not page.update_banner.isHidden()
    assert page.update_label.text() == "Logiciel de la clé 1.2.0 → 1.3.0 disponible"
    assert page.update_btn.text() == "Mettre à jour la clé…"
    card = MachineCard(ctx)
    qtbot.addWidget(card)
    assert not card.update_label.isHidden()
    assert "Mettre à jour la clé…" in [a.text() for a in card.build_menu().actions()]


def test_banner_hidden_when_up_to_date(qtbot, ctx, key):
    page = KeyFilesView(ctx)
    qtbot.addWidget(page)
    assert page.update_banner.isHidden()


def test_click_update_runs_over_wifi(qtbot, dwin, ctx, old_key):
    dwin.key_view.update_btn.click()
    dlg = dwin._key_update_dlg
    qtbot.addWidget(dlg)
    assert ctx.key_busy and ctx.dongle.suspended and dlg.running
    qtbot.waitUntil(ok(lambda: dlg.ok), timeout=15000)
    qtbot.waitUntil(ok(lambda: not dlg.running), timeout=5000)
    assert "✓ Logiciel de la clé à jour (1.3.0)" in dlg.status.text() and not dlg.retry_btn.isVisible()
    assert not ctx.key_busy and not ctx.dongle.suspended
    qtbot.waitUntil(ok(lambda: not ctx.key_update.pending), timeout=8000)         # l'annonce disparaît
    assert dwin.key_view.update_banner.isHidden()
    dlg.close()


def test_failed_update_offers_retry(qtbot, dwin, ctx, old_key):
    old_key.reconfigure(fault="ota_rollback")
    dwin.key_view.update_btn.click()
    dlg = dwin._key_update_dlg
    qtbot.addWidget(dlg)
    qtbot.waitUntil(ok(lambda: not dlg.running and "revenue à l'ancienne" in dlg.status.text()), timeout=15000)
    assert not dlg.ok and not dlg.retry_btn.isHidden() and not ctx.key_busy and not ctx.dongle.suspended
    dlg.close()


def test_click_without_ota_opens_usb_wizard(qtbot, dwin, ctx, old_key, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    monkeypatch.setattr(type(ctx.key_update), "can_ota", property(lambda s: False))
    said, opened = [], []
    monkeypatch.setattr(dialogs, "notify", lambda parent, title, text, detail="": said.append(text))
    monkeypatch.setattr(kw, "open_key_setup", lambda ctx_, install=False: opened.append(install))
    dwin.key_view.update_btn.click()
    assert opened == [True] and "maintenez le bouton BOOT" in said[0]
    assert not hasattr(dwin, "_key_update_dlg")


def test_wizard_opens_at_install_step(qtbot, ctx, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    monkeypatch.setattr(kw, "local_private_ip", lambda: "192.168.1.10")
    monkeypatch.setattr(ks, "serial_ports", lambda: [])
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [])
    monkeypatch.setattr(ks, "usb_state", lambda: ks.NONE)
    w = kw.open_key_setup(ctx, install=True)
    qtbot.addWidget(w)
    assert w.currentId() == kw.PAGE_FLASH
    w.close()


def test_new_version_that_crashes_after_boot_is_not_reported_as_success(fast, monkeypatch):
    """La nouvelle version répond, plante avant sa validation (10 s), la clé revient à l'ancienne : échec explicite."""
    class _Client:
        def ota(self, *a, **k):
            return None

        def close(self):
            pass

    def st(fw, rollback=False):
        return c.KeyStatus.from_json({"api": 1, "mode": "usb_msc", "network": "sta", "ip": "1.2.3.4",
                                      "sd": {"present": True, "total": 1, "free": 1}, "max_upload": 1,
                                      "firmware": fw, "ota_rollback": rollback})
    seq = iter([None, st(NEW), None, None, st(OLD, rollback=True)])
    monkeypatch.setattr(fu, "_probe", lambda _f: next(seq, st(OLD, rollback=True)))
    monkeypatch.setattr(fu, "STABLE_S", 5.0)                   # la rechute arrive avant la validation
    with pytest.raises(fu.UpdateError, match="revenue à l'ancienne"):
        fu.run_update(_Client, lambda d, t: None, None, lambda m: None, NEW, timeout_s=10)


# --- clé injoignable : la mise à jour reste proposée (par USB) ----------------------------------------------
def _entries(qtbot, ctx):
    from ui.widgets.machine_card import MachineCard
    from ui.settings import SettingsDialog
    page, card, d = KeyFilesView(ctx), MachineCard(ctx), SettingsDialog(ctx)
    for w in (page, card, d):
        qtbot.addWidget(w)
    row = d.pages["key"].update_row
    menu = {a.text() for a in card.build_menu().actions()}
    return page, row, menu


def test_unreachable_never_seen_offers_usb_update(qtbot, ctx, key):
    url = key.url
    key.stop()
    ctx.key_update.expected = NEW
    ctx.use_network(url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "offline"), timeout=8000)
    ku = ctx.key_update
    assert ku.unknown and ku.offer and ku.needs_usb and not ku.can_ota
    page, row, menu = _entries(qtbot, ctx)
    assert not page.update_banner.isHidden() and page.update_btn.text() == "Mettre à jour la clé (USB)…"
    assert not row.update_btn.isHidden() and "Version inconnue (clé jamais jointe)" in row.label.text()
    assert "Mettre à jour la clé (USB)…" in menu


def test_unreachable_click_opens_wizard_in_update_mode(qtbot, ctx, key, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    url = key.url
    key.stop()
    ctx.key_update.expected = NEW
    ctx.use_network(url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "offline"), timeout=8000)
    monkeypatch.setattr(ks, "serial_ports", lambda: [])
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [])
    monkeypatch.setattr(ks, "usb_state", lambda: ks.NONE)
    said = []
    monkeypatch.setattr(dialogs, "notify", lambda parent, title, text, detail="": said.append(text))
    from ui.main_window import MainWindow
    MainWindow.open_key_update(type("W", (), {"_ctx": ctx})())
    w = kw._open
    qtbot.addWidget(w)
    assert w.currentId() == kw.PAGE_FLASH and w.flash.update_mode and "BOOT" in said[0]
    w.close()


def test_remembered_version_survives_restart_and_offline(qtbot, ctx, key):
    from ui.key_update import KeyUpdateService
    key.reconfigure(firmware="tdongle-1.1.1")
    ctx.key_update.expected = NEW
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.key_update.pending), timeout=8000)
    assert ctx.settings.get("key_last_firmware") == "tdongle-1.1.1"
    key.stop()
    ctx.dongle.check_now()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "offline"), timeout=8000)
    ku = KeyUpdateService(ctx)                                 # « redémarrage » : service neuf, clé injoignable
    ku.expected = NEW
    ku._on_state(ctx.dongle.state)
    assert ku.pending and ku.offer and ku.needs_usb and not ku.unknown and ku.installed == "1.1.1"
    assert "Dernière version vue : 1.1.1 · mise à jour disponible" in ku.state_line
    assert ku.button_label == "Mettre à jour la clé (USB)…"


def test_online_without_ota_goes_usb_and_with_ota_wifi(qtbot, dwin, ctx, key, fast, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    ctx.key_update.expected = NEW
    key.reconfigure(firmware="tdongle-1.1.1", features_off=(c.FEATURE_OTA,))
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.key_update.pending), timeout=8000)
    ku = ctx.key_update
    assert ku.needs_usb and ku.button_label == "Mettre à jour la clé (USB)…"
    opened = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)
    monkeypatch.setattr(kw, "open_key_setup", lambda ctx_, install=False: opened.append(install))
    dwin.open_key_update()
    assert opened == [True]
    key.reconfigure(firmware="tdongle-1.3.0", features_off=())
    ctx.dongle.check_now()
    qtbot.waitUntil(ok(lambda: ku.can_ota), timeout=8000)
    assert ku.button_label == "Mettre à jour la clé…"
    dwin.open_key_update()
    qtbot.addWidget(dwin._key_update_dlg)
    assert opened == [True]
    dwin._key_update_dlg.close()


def test_forget_key_clears_remembered_version(qtbot, ctx, key):
    key.reconfigure(firmware="tdongle-1.1.1")
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.settings.get("key_last_firmware")), timeout=8000)
    ctx.forget_key()
    assert ctx.settings.get("key_last_firmware") is None and not ctx.key_update.offer


def test_launch_popup_once_then_same_dialog_as_settings(qtbot, dwin, ctx, key, fast, monkeypatch):
    """Clé en retard au lancement : popin (en plus du toast) ; « Mettre à jour » ouvre le dialogue des Réglages."""
    from ui import key_update
    asked = []
    monkeypatch.setattr(key_update, "ask_update", lambda parent, ku: asked.append(ku.text) or True)
    monkeypatch.setattr(notify, "notify", lambda *a, **k: True)
    ctx.key_update.expected = NEW
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: asked and getattr(dwin, "_key_update_dlg", None)), timeout=8000)
    dlg = dwin._key_update_dlg
    qtbot.addWidget(dlg)
    assert asked == ["Logiciel de la clé 1.2.0 → 1.3.0 disponible"] and dlg.running
    qtbot.waitUntil(ok(lambda: not dlg.running), timeout=15000)
    ctx.key_update.pending = True
    ctx.key_update._on_state(ctx.dongle.state)            # nouveau constat : pas de seconde popin
    qtbot.wait(100)
    assert len(asked) == 1
    dlg.close()


def test_launch_popup_later_does_nothing(qtbot, dwin, ctx, key, fast, monkeypatch):
    from ui import key_update
    asked = []
    monkeypatch.setattr(key_update, "ask_update", lambda parent, ku: asked.append(1) or False)
    monkeypatch.setattr(notify, "notify", lambda *a, **k: True)
    ctx.key_update.expected = NEW
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: asked), timeout=8000)
    qtbot.wait(100)
    assert getattr(dwin, "_key_update_dlg", None) is None and ctx.key_update.pending


def test_ota_survives_long_flash_erase_before_reading():
    """La clé efface sa partition (plusieurs secondes) avant de lire l'image : l'envoi ne doit pas couper à 3 s."""
    import socket
    import threading
    import time

    def serve(srv):
        conn, _ = srv.accept()
        data = b""
        while b"\r\n\r\n" not in data:
            data += conn.recv(1024)
        time.sleep(4.5)
        head, got = data.split(b"\r\n\r\n", 1)
        n = int(next(x for x in head.split(b"\r\n") if x.lower().startswith(b"content-length")).split(b":")[1])
        size = len(got)
        while size < n:
            size += len(conn.recv(65536))
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
        conn.close()

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    threading.Thread(target=serve, args=(srv,), daemon=True).start()
    client = KeyClient(f"http://127.0.0.1:{srv.getsockname()[1]}")
    try:
        client.ota(b"x" * 1_200_000, "0" * 64)               # ne lève pas « Impossible de joindre la clé »
    finally:
        client.close()
        srv.close()
