"""Préparation de la clé (core/key_setup.py + fenêtre « Préparer la clé »), sans matériel."""
import json
import plistlib
import subprocess
import sys

import pytest

from core import key_setup as ks
from core import mac_wifi as mw

FLASH_ID = """Connected to ESP32-S3 on /dev/cu.usbmodem2101:
Chip type:          ESP32-S3 (QFN56) (revision v0.2)
MAC:                44:1b:f6:ed:38:3c
Detected flash size: 16MB
"""


def done(stdout="", rc=0):
    return subprocess.CompletedProcess([], rc, stdout, "")


def fake_diskutil(table):
    def run(args, timeout=30):
        info = table.get(args[-1])
        return done(plistlib.dumps(info).decode()) if info is not None else done(rc=1)
    return run


def test_find_key_volumes_only_matches_the_key(tmp_path):
    for name in ("SD_MASQUE", "AUTRE", "Macintosh HD"):
        (tmp_path / name).mkdir()
    run = fake_diskutil({
        str(tmp_path / "SD_MASQUE"): {"BusProtocol": "USB", "ParentWholeDisk": "disk5"},
        str(tmp_path / "AUTRE"): {"BusProtocol": "USB", "ParentWholeDisk": "disk6"},
        str(tmp_path / "Macintosh HD"): {"BusProtocol": "Apple Fabric", "ParentWholeDisk": "disk3"},
        "disk5": {"MediaName": "CLE BERNINA"},
        "disk6": {"MediaName": "Cruzer Blade"},
    })
    assert ks.find_key_volumes(tmp_path, run) == [tmp_path / "SD_MASQUE"]


def test_write_wifi_config(tmp_path):
    path = ks.write_wifi_config(tmp_path, "Maison", "motdepasse1", "bernina.local")
    assert path.name == "BERNINA.CFG"
    assert json.loads(path.read_text()) == {"ssid": "Maison", "password": "motdepasse1",
                                            "hostname": "bernina.local"}
    assert (tmp_path / ".metadata_never_index").exists()
    with pytest.raises(ks.SetupError):
        ks.write_wifi_config(tmp_path, "Maison", "court", "bernina")


def test_eject_failure_is_explained(tmp_path):
    with pytest.raises(ks.SetupError, match="éjecter"):
        ks.eject(tmp_path, lambda *a, **k: done(rc=1))


def test_identify_parses_esptool(monkeypatch):
    monkeypatch.setattr(ks, "tool", lambda name: "/bin/esptool")
    info = ks.identify("/dev/cu.usbmodem2101", lambda *a, **k: done(FLASH_ID))
    assert info == {"port": "/dev/cu.usbmodem2101", "chip": "ESP32-S3", "mac": "44:1b:f6:ed:38:3c",
                    "flash": "16MB"}
    with pytest.raises(ks.SetupError, match="BOOT"):
        ks.identify("/dev/cu.usbmodem2101", lambda *a, **k: done("No serial data received.", 2))
    with pytest.raises(ks.SetupError, match="déjà utilisé"):
        ks.identify("/dev/cu.usbmodem2101",
                    lambda *a, **k: done("could not open port: [Errno 16] Resource busy", 2))


def make_build(tmp_path):
    (tmp_path / "flash_args").write_text(
        "--flash-mode dio --flash-size 16MB\n0x0 boot.bin\n0x10000 app.bin\n")
    for n in ("boot.bin", "app.bin"):
        (tmp_path / n).write_bytes(b"x")
    return tmp_path


def test_firmware_files(tmp_path):
    with pytest.raises(ks.SetupError, match="compilé"):
        ks.firmware_files(tmp_path)
    b = make_build(tmp_path)
    assert ks.firmware_files(b) == ["--flash-mode", "dio", "--flash-size", "16MB",
                                    "0x0", str(b / "boot.bin"), "0x10000", str(b / "app.bin")]


def test_flash_reports_progress(tmp_path, monkeypatch):
    # Faux esptool : progression sur une seule ligne réécrite par \r, comme le vrai.
    fake = tmp_path / "esptool"
    fake.write_text(f"#!{sys.executable}\nimport sys\n"
                    "sys.stdout.write('Writing at 0x00010000 [==   ]  25.0% 1/4 bytes...\\r'"
                    "'Writing at 0x00020000 [=====] 100.0% 4/4 bytes...\\nHard resetting\\n')\n")
    fake.chmod(0o755)
    monkeypatch.setattr(ks, "tool", lambda name: str(fake))
    (tmp_path / "b").mkdir()
    seen = []
    ks.flash("/dev/cu.x", seen.append, build=make_build(tmp_path / "b"))
    assert seen == [25, 100]


@pytest.mark.parametrize("out, expected", [
    ("A fatal error occurred: Failed to connect to ESP32-S3: No serial data received.", "mode installation"),
    ("[Errno 6] Device not configured", "disparu"),
    ("This chip is ESP32 not ESP32-S3. Wrong --chip argument?", "ESP32-S3"),
    ("Timed out waiting for packet header", "câble"),
    ("quelque chose d'inconnu", "Rien"),
])
def test_explain_esptool(out, expected):
    assert expected in ks.explain_esptool(out, "Rien")


def test_flash_failure(tmp_path, monkeypatch):
    fake = tmp_path / "esptool"
    fake.write_text("#!/bin/sh\nexit 2\n")
    fake.chmod(0o755)
    monkeypatch.setattr(ks, "tool", lambda name: str(fake))
    with pytest.raises(ks.SetupError, match="BOOT"):
        ks.flash("/dev/cu.x", lambda p: None, build=make_build(tmp_path))


def test_not_found_hint_reads_usb_state(monkeypatch, tmp_path):
    monkeypatch.setattr(ks, "serial_ports", lambda: ["/dev/cu.usbmodem1"])
    assert "mode installation" in ks.not_found_hint()
    monkeypatch.setattr(ks, "serial_ports", lambda: [])
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    assert "étape 2" in ks.not_found_hint()
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [])
    assert "Aucune clé trouvée" in ks.not_found_hint() and "2,4 GHz" in ks.not_found_hint()


def test_saved_networks_and_keychain():
    def run(args, timeout=30):
        if args[1] == "-listallhardwareports":
            return done("Hardware Port: Ethernet\nDevice: en1\n\nHardware Port: Wi-Fi\nDevice: en0\n")
        if args[1] == "-listpreferredwirelessnetworks":
            assert args[2] == "en0"
            return done("Preferred networks on en0:\n\tLivebox-8F30\n\tMon Wi-Fi\n")
        raise AssertionError(args)
    assert mw.saved_networks(run) == ["Livebox-8F30", "Mon Wi-Fi"]
    assert mw.saved_networks(lambda *a, **k: done(rc=10)) == []
    assert mw.keychain_password("Maison", lambda args, timeout=0: done("motdepasse1\n")) == "motdepasse1"
    assert mw.keychain_password("Maison", lambda args, timeout=0: done("", 44)) is None     # absent ou refusé
    assert mw.keychain_password("Maison", lambda args, timeout=0: done("", 128)) is None    # demande annulée


def test_current_network_never_raises(monkeypatch):
    def boom(*a):
        raise RuntimeError("pas de CoreWLAN")
    monkeypatch.setattr(mw, "_cls", boom)
    assert mw.current_network() == mw.MacNetwork() and mw.location_status() is None
    assert mw.request_location() is False


@pytest.mark.skipif(sys.platform != "darwin", reason="CoreWLAN : macOS seulement")
def test_current_network_reads_band_on_this_mac():
    net = mw.current_network()                                  # nom masqué sans localisation : seule la bande
    assert net.band in (None, mw.BAND_24, mw.BAND_5, mw.BAND_6)


# --- assistant ----------------------------------------------------------------------------------
class FakeClient:
    def __init__(self, sd=True, firmware=None):
        from core import contract as c
        self.st = c.KeyStatus(api=1, online=True, mode="usb_msc", network="sta", ip="192.168.1.50",
                              sd=c.SdInfo(sd, 16_000_000_000, 15_000_000_000), max_upload=4194304,
                              firmware=firmware or ks.expected_firmware())

    def status(self):
        return self.st

    def close(self):
        pass


@pytest.fixture
def wiz(qtbot, ctx, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    from ui.onboarding.key_setup_wizard import KeySetupWizard
    monkeypatch.setattr(kw, "local_private_ip", lambda: "192.168.1.10")
    ctx.dongle.factory = lambda url: FakeClient()
    monkeypatch.setattr(ks, "serial_ports", lambda: [])
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [])
    monkeypatch.setattr(mw, "saved_networks", lambda: ["Livebox-8F30", "Livebox-FB60_5GHz"])
    monkeypatch.setattr(mw, "current_network", lambda: mw.MacNetwork())      # nom masqué, bande inconnue
    monkeypatch.setattr(mw, "request_location", lambda: False)
    monkeypatch.setattr(mw, "location_status", lambda: 2)
    # État USB déduit des faux ports et volumes de chaque test (pas d'ioreg réel).
    monkeypatch.setattr(ks, "usb_state", lambda: ks.BOOT if ks.serial_ports() else
                        ks.APP if ks.find_key_volumes() else ks.NONE)
    w = KeySetupWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def test_wizard_flash_detects_installs_then_asks_to_replug(qtbot, wiz, monkeypatch, tmp_path):
    from ui.onboarding import key_setup_wizard as kw
    usb = {"ports": ["/dev/cu.usbmodem1"], "vols": []}
    monkeypatch.setattr(ks, "serial_ports", lambda: usb["ports"])
    monkeypatch.setattr(ks, "find_key_volumes", lambda: usb["vols"])
    monkeypatch.setattr(ks, "identify", lambda p: {"port": p, "chip": "ESP32-S3", "mac": "aa", "flash": "16MB"})
    monkeypatch.setattr(ks, "firmware_stale", lambda: False)
    flashed = []

    def fake_flash(port, progress, on_line=lambda _l: None, cancel=None):
        for pct in (5, 8, 50, 100):
            on_line(f"Writing at 0x00010000 [==] {pct}.0% 1/2 bytes...")
            progress(pct)
        on_line("Hash of data verified.")
        flashed.append(port)
    monkeypatch.setattr(ks, "flash", fake_flash)
    assert "mode installation" in (qtbot.waitUntil(lambda: "mode installation" in wiz.intro.state_label.text(),
                                                   timeout=5000) or wiz.intro.state_label.text())
    assert wiz.intro.fresh.isChecked()
    wiz.next()                                                   # accueil → logiciel
    page = wiz.flash
    assert wiz.currentPage() is page and not page.isComplete()
    qtbot.waitUntil(lambda: page.ready, timeout=5000)
    assert "ESP32-S3" in page.status.text()
    wiz.next()                                                   # bouton principal « Installer le logiciel »
    assert wiz.currentPage() is page
    qtbot.waitUntil(lambda: page.installed, timeout=5000)
    assert flashed == ["/dev/cu.usbmodem1"]
    details = page.details.toPlainText()
    assert page.details.isVisibleTo(page) and "Hash of data verified." in details
    assert "8.0%" not in details and "50.0%" in details               # progression : tous les 10 % seulement
    assert "Redémarrage de la clé" in details and "MAC aa" in details
    assert "SANS appuyer sur BOOT" in page.todo.text() and page.isComplete()     # écrit et vérifié : déjà actif
    monkeypatch.setattr(kw, "REBOOT_S", 0)
    qtbot.waitUntil(lambda: "restée en mode installation" in page.status.text(), timeout=5000)
    usb["ports"] = []
    qtbot.waitUntil(lambda: "En attente de la clé" in page.status.text(), timeout=5000)
    assert "Rebranchez la clé sans appuyer" in page.todo.text()
    usb["vols"] = [tmp_path]
    qtbot.waitUntil(lambda: "démarré" in page.status.text(), timeout=5000)
    assert "C'est fait" in page.todo.text() and page.isComplete()


def test_flash_page_reoffers_install_when_key_comes_back_in_boot(qtbot, wiz, monkeypatch):
    """Logiciel qui ne démarre pas : après le redémarrage, la clé revient en mode installation."""
    from ui.onboarding import key_setup_wizard as kw
    usb = {"ports": ["/dev/cu.usbmodem1"]}
    monkeypatch.setattr(ks, "serial_ports", lambda dev="/dev": usb["ports"])
    monkeypatch.setattr(ks, "identify", lambda p: {"port": p, "chip": "ESP32-S3", "mac": "aa", "flash": "16MB"})
    monkeypatch.setattr(ks, "firmware_stale", lambda: False)
    monkeypatch.setattr(ks, "flash", lambda *a, **k: None)
    wiz.intro.fresh.click()
    wiz.next()
    page = wiz.flash
    qtbot.waitUntil(lambda: page.ready, timeout=5000)
    wiz.next()
    qtbot.waitUntil(lambda: page.installed, timeout=5000)
    usb["ports"] = []                                            # redémarrage : le port disparaît…
    qtbot.waitUntil(lambda: page._unplugged, timeout=5000)
    usb["ports"] = ["/dev/cu.usbmodem1"]                         # … et revient en mode installation
    qtbot.waitUntil(lambda: "revenue en mode installation" in page.status.text(), timeout=5000)
    assert page.installed and page.ready and page.isComplete()   # pas de retour en arrière


def test_intro_preselects_wifi_when_software_present(qtbot, wiz, monkeypatch, tmp_path):
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    qtbot.waitUntil(lambda: "✓ Clé branchée" in wiz.intro.state_label.text(), timeout=5000)
    assert wiz.intro.wifi_only.isChecked()


def test_intro_keeps_user_choice(qtbot, wiz, monkeypatch, tmp_path):
    wiz.intro.fresh.click()                                      # clic sur l'option déjà cochée : choix retenu
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    qtbot.waitUntil(lambda: "✓ Clé branchée" in wiz.intro.state_label.text(), timeout=5000)
    assert wiz.intro.fresh.isChecked()


def test_wizard_wifi_then_link(qtbot, wiz, ctx, monkeypatch, tmp_path):
    from ui.context import KEY_HOSTNAME
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    ejected = []
    monkeypatch.setattr(ks, "eject", ejected.append)
    asked = []
    ctx.discover = lambda **kw: asked.append(kw["hostname"]) or "http://192.168.1.50"
    linked = []
    monkeypatch.setattr(ctx, "use_network", linked.append)

    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    assert wiz.currentPage() is page
    qtbot.waitUntil(lambda: "Clé branchée" in page.disk.text(), timeout=5000)
    assert not page.isComplete()                                         # champs vides : « Continuer » grisé
    assert page.band() == mw.BAND_24                                     # 2,4 GHz par défaut
    assert [page.ssid.itemText(i) for i in range(page.ssid.count())] == ["Livebox-8F30"]   # 5 GHz filtré
    page.band_btns[mw.BAND_5].click()
    assert [page.ssid.itemText(i) for i in range(page.ssid.count())] == ["Livebox-8F30", "Livebox-FB60_5GHz"]
    assert "ne capte que le 2,4 GHz" in page.band_hint.text()
    page.band_btns[mw.BAND_24].click()
    assert page.ssid.currentText() == ""                                 # rien d'imposé
    page.ssid.setEditText("Maison")                                      # saisie libre possible
    page.hostname.setText("atelier")
    assert not page.isComplete() and "mot de passe" in page.status.text()   # mot de passe obligatoire
    page.password.setText("motdepasse1")
    assert page.isComplete()                                             # « Continuer » écrit sur la clé
    wiz.next()
    qtbot.waitUntil(page.isComplete, timeout=5000)
    assert json.loads((tmp_path / "BERNINA.CFG").read_text())["ssid"] == "Maison"
    assert ejected == [tmp_path] and page.password.text() == ""          # jamais conservé
    assert ctx.settings.get(KEY_HOSTNAME) == "atelier"
    qtbot.waitUntil(lambda: wiz.currentPage() is wiz.link, timeout=5000)     # avance seul après l'écriture
    qtbot.waitUntil(wiz.link.isComplete, timeout=5000)
    assert linked == ["http://192.168.1.50"] and asked == ["atelier.local"]
    wiz.next()
    assert "reliée" in wiz.currentPage().summary.text()


def test_wizard_from_mac_fills_and_continues(qtbot, wiz, monkeypatch, tmp_path):
    """Un clic : réseau du Mac présélectionné, mot de passe du trousseau, écriture puis étape suivante."""
    monkeypatch.setattr(mw, "current_network", lambda: mw.MacNetwork("Maison", mw.BAND_6))
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    monkeypatch.setattr(ks, "eject", lambda vol: None)
    asked = []
    monkeypatch.setattr(mw, "keychain_password", lambda ssid: asked.append(ssid) or "motdepasse1")
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    assert page.ssid.currentText() == "Maison" and page.ssid.itemText(0) == "Maison"   # présélectionné
    assert "Réseau actuel de ce Mac" in page.ssid_hint.text()
    assert page.band() == mw.BAND_24 and "6 GHz" in page.band_hint.text()            # avis, pas de blocage
    qtbot.waitUntil(lambda: "Clé branchée" in page.disk.text(), timeout=5000)
    page.from_mac_btn.click()
    qtbot.waitUntil(lambda: wiz.currentPage() is wiz.link, timeout=5000)
    assert asked == ["Maison"] and json.loads((tmp_path / "BERNINA.CFG").read_text())["ssid"] == "Maison"


def test_wizard_from_mac_keychain_refused(qtbot, wiz, monkeypatch, tmp_path):
    """Trousseau refusé ou annulé : message sous le champ, focus sur le mot de passe, pas d'avance."""
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    monkeypatch.setattr(mw, "keychain_password", lambda ssid: None)
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    qtbot.waitUntil(lambda: "Clé branchée" in page.disk.text(), timeout=5000)
    page.from_mac_btn.click()                                            # nom masqué, aucun choix
    assert "masqué par macOS" in page.ssid_hint.text() and page.password.text() == ""
    page.ssid.setCurrentIndex(0)                                         # choisi dans la liste : on continue
    page.from_mac_btn.click()
    assert not page.from_mac_btn.isEnabled() and "Lecture" in page.from_mac_btn.text()     # chargement
    qtbot.waitUntil(lambda: "saisissez-le manuellement" in page.pw_hint.text(), timeout=5000)
    assert page.from_mac_btn.isEnabled() and page.password.hasFocus() and wiz.currentPage() is page
    page.password.setText("motdepasse1")
    assert page.isComplete()                                             # saisie manuelle : « Continuer »


def test_wizard_from_mac_asks_location_first(qtbot, wiz, monkeypatch):
    """Nom du réseau masqué : demande de localisation, puis reprise automatique une fois autorisée."""
    from ui.onboarding import key_setup_wizard as kw
    st = {"loc": 0, "net": mw.MacNetwork()}
    monkeypatch.setattr(mw, "location_status", lambda: st["loc"])
    monkeypatch.setattr(mw, "request_location", lambda: st["loc"] == 0)
    monkeypatch.setattr(mw, "current_network", lambda: st["net"])
    monkeypatch.setattr(mw, "keychain_password", lambda ssid: "motdepasse1")
    monkeypatch.setattr(kw, "LOCATION_WAIT_S", 30)
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    assert "Autorisez la localisation" in page.ssid_hint.text() and not page.from_mac_btn.isEnabled()
    st["loc"], st["net"] = 3, mw.MacNetwork("Maison", mw.BAND_24)       # l'utilisateur accepte
    qtbot.waitUntil(lambda: page.ssid.currentText() == "Maison", timeout=5000)
    assert page.from_mac_btn.isEnabled() and page.band_hint.text() == ""        # Mac en 2,4 GHz : rien à dire
    page.from_mac_btn.click()
    qtbot.waitUntil(lambda: page.password.text() == "motdepasse1", timeout=5000)
    assert "Branchez la clé" in page.pw_hint.text()                     # pas de clé : on n'avance pas


def test_wizard_wifi_explains_download_mode(qtbot, wiz, monkeypatch):
    """Clé restée en mode BOOT : pas de disque, la page le dit au lieu d'attendre en silence."""
    monkeypatch.setattr(ks, "serial_ports", lambda: ["/dev/cu.usbmodem1"])
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    qtbot.waitUntil(lambda: "mode installation" in page.disk.text(), timeout=5000)
    page.ssid.setEditText("Maison")
    page.password.setText("motdepasse1")
    assert not page.isComplete()


def test_wizard_link_warns_sd_and_old_firmware(qtbot, wiz, ctx, monkeypatch):
    ctx.discover = lambda **kw: "http://192.168.1.50"
    monkeypatch.setattr(ctx, "use_network", lambda url: None)
    ctx.dongle.factory = lambda url: FakeClient(sd=False, firmware="tdongle-1.0.0")
    wiz.link.find()
    qtbot.waitUntil(wiz.link.isComplete, timeout=5000)
    text = wiz.link.status.text()
    assert "Clé reliée" in text and "carte SD" in text and "tdongle-1.0.0" in text


def test_wizard_link_says_up_to_date(qtbot, wiz, ctx, monkeypatch):
    ctx.discover = lambda **kw: "http://192.168.1.50"
    monkeypatch.setattr(ctx, "use_network", lambda url: None)
    wiz.link.find()
    qtbot.waitUntil(wiz.link.isComplete, timeout=5000)
    assert "✓ Logiciel de la clé à jour" in wiz.link.status.text()


def test_wizard_wifi_keep_option_only_for_known_key(qtbot, wiz, ctx, monkeypatch, tmp_path):
    from ui.context import KEY_URL
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    monkeypatch.setattr(ctx, "use_network", lambda url: None)
    ctx.discover = lambda **kw: "http://192.168.1.50"
    wiz.flash.installed = True
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()                                                           # clé neuve : option absente
    assert wiz.currentPage() is wiz.wifi and not wiz.wifi.keep.isVisible()
    assert not wiz.wifi.isComplete()
    wiz.back()
    ctx.settings.set(KEY_URL, "http://192.168.1.50")                     # clé déjà reliée
    wiz.next()
    page = wiz.wifi
    assert page.keep.isVisible() and page.keep.isChecked() and page.isComplete()
    wiz.next()
    assert wiz.currentPage() is wiz.link and not (tmp_path / "BERNINA.CFG").exists()
    wiz.back()                                                           # Retour : saisie des identifiants possible
    page.keep.setChecked(False)
    assert not page.isComplete() and page.ssid.isEnabled()


def test_wizard_link_without_network(qtbot, wiz, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    monkeypatch.setattr(kw, "local_private_ip", lambda: None)
    wiz.link.find()
    qtbot.waitUntil(lambda: "aucun réseau local" in wiz.link.status.text(), timeout=5000)
    assert not wiz.link.isComplete()


def test_wizard_wifi_eject_failure_stays(qtbot, wiz, monkeypatch, tmp_path):
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])

    def refuse(vol):
        raise ks.SetupError("refus")
    monkeypatch.setattr(ks, "eject", refuse)
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    qtbot.waitUntil(lambda: "Clé branchée" in page.disk.text(), timeout=5000)
    page.ssid.setEditText("Maison")
    page.password.setText("motdepasse1")
    wiz.next()
    qtbot.waitUntil(lambda: "pas pu éjecter" in page.disk.text(), timeout=5000)
    assert wiz.currentPage() is page and page.isComplete()            # message lu, puis « Continuer »


def test_wizard_wifi_write_error_and_band_warning(qtbot, wiz, monkeypatch, tmp_path):
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])

    def readonly(*a):
        raise ks.SetupError("Impossible d'écrire sur la carte de la clé : la carte est en lecture seule.")
    monkeypatch.setattr(ks, "write_wifi_config", readonly)
    wiz.intro.wifi_only.setChecked(True)
    wiz.next()
    page = wiz.wifi
    qtbot.waitUntil(lambda: "Clé branchée" in page.disk.text(), timeout=5000)
    page.ssid.setEditText("Livebox-FB60_5GHz")
    page.password.setText("motdepasse1")
    assert "5 ou 6 GHz" in page.band_hint.text() and page.isComplete()   # avertissement, pas un blocage
    wiz.next()
    qtbot.waitUntil(lambda: "lecture seule" in page.status.text(), timeout=5000)
    assert page.status.text().startswith("⚠") and not page.done


def test_write_wifi_config_explains_os_errors(tmp_path, monkeypatch):
    import builtins, errno as en
    real_open = builtins.open

    def ro(path, *a, **k):
        if str(path).endswith("BERNINA.CFG"):
            raise OSError(en.EROFS, "Read-only file system")
        return real_open(path, *a, **k)
    monkeypatch.setattr(builtins, "open", ro)
    with pytest.raises(ks.SetupError, match="lecture seule"):
        ks.write_wifi_config(tmp_path, "Maison", "motdepasse1", "bernina")


def test_flash_page_identify_failure_is_not_retried_in_loop(qtbot, wiz, monkeypatch):
    calls = []

    def fail(port):
        calls.append(port)
        raise ks.SetupError("Le port de la clé est déjà utilisé par un autre programme.")
    monkeypatch.setattr(ks, "serial_ports", lambda: ["/dev/cu.usbmodem1"])
    monkeypatch.setattr(ks, "identify", fail)
    wiz.next()
    page = wiz.flash
    qtbot.waitUntil(lambda: "déjà utilisé" in page.status.text(), timeout=5000)
    qtbot.wait(2500)                                                      # plusieurs tours de surveillance
    assert calls == ["/dev/cu.usbmodem1"] and "déjà utilisé" in page.status.text()
    assert not page.ready


def test_flash_page_slow_hint_when_key_is_in_disk_mode(qtbot, wiz, monkeypatch, tmp_path):
    from ui.onboarding import key_setup_wizard as kw
    monkeypatch.setattr(kw, "SLOW_S", 1)
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    wiz.next()
    qtbot.waitUntil(lambda: "branchée normalement" in wiz.flash.status.text(), timeout=5000)


def test_wizard_link_not_found_explains(qtbot, wiz, monkeypatch):
    from ui.onboarding import key_setup_wizard as kw
    monkeypatch.setattr(kw, "FIND_TIMEOUT_S", 0)
    monkeypatch.setattr(ks, "serial_ports", lambda: ["/dev/cu.usbmodem1"])
    wiz.link.find()
    qtbot.waitUntil(lambda: "mode installation" in wiz.link.status.text(), timeout=5000)
    qtbot.waitUntil(lambda: not wiz.link.retry_btn.isHidden(), timeout=5000)     # page non affichée : isHidden
    assert not wiz.link.isComplete()


def test_open_key_setup_is_single_instance(qtbot, ctx):
    from ui.onboarding.key_setup_wizard import open_key_setup
    a = open_key_setup(ctx)
    qtbot.addWidget(a)
    assert open_key_setup(ctx) is a
    a.close()


def test_library_and_machine_entries_follow_key_link(qtbot, dwin):
    from ui.context import KEY_URL
    from ui.widgets.folders_tree import SCOPE_KEY
    opened = []
    dwin.open_key_setup = lambda: opened.append(1)               # remplace l'assistant réel
    dwin.library.setup_requested.disconnect()
    dwin.library.setup_requested.connect(dwin.open_key_setup)
    lib = dwin.library
    assert lib.key_item is not None and lib.indexOfTopLevelItem(lib.key_item) >= 0
    assert SCOPE_KEY not in lib.row_order()
    scope = dwin.state.scope
    lib.setCurrentItem(lib.key_item)
    assert opened == [1] and dwin.state.scope == scope            # action, pas un filtre
    assert not dwin.key_setup_btn.isHidden()
    dwin._ctx.use_network("http://192.168.1.50")
    qtbot.waitUntil(lambda: lib.indexOfTopLevelItem(lib.key_item) < 0, timeout=3000)
    assert dwin.key_setup_btn.isHidden()
    assert dwin._ctx.settings.get(KEY_URL)



@pytest.fixture
def fx(qapp):
    from ui.widgets import micro_fx
    micro_fx.install(qapp)
    yield
    micro_fx.uninstall()


@pytest.mark.parametrize("text, expected", [("Installer", True), ("Annuler", False)])
def test_confirm_with_micro_fx(qtbot, fx, text, expected):
    """Avec le filtre global de l'app, confirm() renvoyait toujours « Annuler » (et levait RuntimeError)."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QWidget
    from ui.dialogs import confirm
    w = QWidget()
    qtbot.addWidget(w)

    def click():
        box = QApplication.activeModalWidget()
        next(b for b in box.buttons() if b.text() == text).click()

    QTimer.singleShot(50, click)
    assert confirm(w, "Installer le logiciel", "Continuer ?", ok_text="Installer") is expected


def test_wizard_builds_with_micro_fx(qtbot, ctx, fx):
    from ui.onboarding.key_setup_wizard import KeySetupWizard
    w = KeySetupWizard(ctx)                     # boutons internes du QWizard : plus de RuntimeError
    qtbot.addWidget(w)
    w.show()
    qtbot.wait(20)


def test_global_filters_survive_wizard(qtbot, ctx, fx):
    """Infobulle demandée sur chaque widget de l'assistant (cadres internes du QWizard compris)."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication, QWidget
    from ui.onboarding.key_setup_wizard import KeySetupWizard
    from ui.widgets import tooltip
    tooltip.install(QApplication.instance())
    try:
        w = KeySetupWizard(ctx)
        qtbot.addWidget(w)
        w.show()
        qtbot.wait(20)
        for child in w.findChildren(QWidget):
            QApplication.sendEvent(child, QHelpEvent(QHelpEvent.Type.ToolTip, QPoint(2, 2), child.mapToGlobal(QPoint(2, 2))))
    finally:
        tooltip.uninstall()


@pytest.fixture
def flash_env(wiz, monkeypatch):
    usb = {"ports": ["/dev/cu.usbmodem1"], "vols": []}
    monkeypatch.setattr(ks, "serial_ports", lambda dev="/dev": usb["ports"])
    monkeypatch.setattr(ks, "find_key_volumes", lambda: usb["vols"])
    monkeypatch.setattr(ks, "identify", lambda p: {"port": p, "chip": "ESP32-S3", "mac": "aa", "flash": "16MB"})
    monkeypatch.setattr(ks, "firmware_stale", lambda: False)
    return usb


def test_flash_app_before_install_is_complete(qtbot, wiz, flash_env, tmp_path):
    flash_env.update(ports=[], vols=[tmp_path])
    wiz.intro.fresh.click()
    wiz.next()
    qtbot.waitUntil(wiz.flash.isComplete, timeout=5000)
    assert "déjà sur la clé" in wiz.flash.todo.text()


def test_flash_error_then_app_is_complete(qtbot, wiz, flash_env, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise ks.SetupError("esptool a échoué (reset du watchdog)")
    monkeypatch.setattr(ks, "flash", boom)
    wiz.intro.fresh.click()
    wiz.next()
    page = wiz.flash
    qtbot.waitUntil(lambda: page.ready, timeout=5000)
    wiz.next()
    qtbot.waitUntil(lambda: "réapparaît normalement" in page.status.text(), timeout=5000)
    assert not page.done and "esptool a échoué" in page.details.toPlainText()
    flash_env.update(ports=[], vols=[tmp_path])                  # la clé redémarre normalement
    qtbot.waitUntil(page.isComplete, timeout=5000)


def test_flash_main_button_installs_when_key_ready(qtbot, wiz, flash_env, monkeypatch):
    from PySide6.QtWidgets import QWizard
    monkeypatch.setattr(ks, "flash", lambda *a, **k: None)
    wiz.intro.fresh.click()
    wiz.next()
    page = wiz.flash
    btn = wiz.button(QWizard.WizardButton.NextButton)
    assert btn.text() == "Continuer" and not btn.isEnabled()
    qtbot.waitUntil(lambda: page.ready, timeout=5000)
    assert "Installer le logiciel" in page.todo.text()
    assert btn.text() == "Installer le logiciel" and btn.isEnabled()
    btn.click()
    qtbot.waitUntil(lambda: page.installed, timeout=5000)
    assert wiz.currentPage() is page and btn.text() == "Continuer" and btn.isEnabled()


def test_step_list_states(qtbot, wiz):
    s = wiz.steps
    assert s.states == ["todo"] * 4
    s.set_current(1)
    assert s.states == ["done", "current", "todo", "todo"]
    wiz.intro.wifi_only.click()
    wiz.next()                                                   # accueil → Wi-Fi : Logiciel passe en « fait »
    assert s.states == ["done", "current", "todo", "todo"] and s.parent() is wiz.currentPage()
    wiz.back()
    assert s.states == ["todo"] * 4


def test_copy_details(qtbot, wiz):
    from PySide6.QtWidgets import QApplication
    page = wiz.flash
    page.details.setPlainText("ligne 1\nligne 2")
    page.copy_btn.click()
    assert QApplication.clipboard().text() == "ligne 1\nligne 2" and page.copy_btn.text() == "Copié"


def test_close_refused_while_flashing(qtbot, wiz):
    wiz.flash._busy = wiz.flash._flashing = True
    wiz.close()
    assert wiz.isVisible() and "ne débranchez pas la clé" in wiz.flash.status.text()
    wiz.flash._busy = wiz.flash._flashing = False
    wiz.close()
    assert not wiz.isVisible()


def test_key_glyph_modes(qtbot):
    from ui.onboarding.key_setup_wizard import KeyGlyph
    g = KeyGlyph()
    qtbot.addWidget(g)
    g.show()
    for m in KeyGlyph.MODES:
        g.set_mode(m)
        g.grab()


def test_eject_if_mounted(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ks, "find_key_volumes", lambda *a, **k: [tmp_path / "A", tmp_path / "B"])
    monkeypatch.setattr(ks, "eject", lambda v, run=None: calls.append(v))
    assert ks.eject_if_mounted() is True and len(calls) == 2
    monkeypatch.setattr(ks, "find_key_volumes", lambda *a, **k: [])
    assert ks.eject_if_mounted() is False


def test_eject_if_mounted_swallows_errors(tmp_path, monkeypatch):
    def boom(v, run=None):
        raise ks.SetupError("occupé")
    monkeypatch.setattr(ks, "find_key_volumes", lambda *a, **k: [tmp_path])
    monkeypatch.setattr(ks, "eject", boom)
    assert ks.eject_if_mounted() is False
    monkeypatch.setattr(ks, "find_key_volumes", lambda *a, **k: 1 / 0)
    assert ks.eject_if_mounted() is False


IOREG = """
+-o Hub@1  <class IOUSBHostDevice>
  | {
  |   "idVendor" = 1452
  |   "idProduct" = 4097
  |   "bcdDevice" = 336
  |   "USB Product Name" = "Autre"
  | }
+-o Cle Broderie@1  <class IOUSBHostDevice>
  | {
  |   "idVendor" = 12346
  |   "idProduct" = 4097
  |   "bcdDevice" = %d
  |   "USB Product Name" = "Cle Broderie"
  | }
"""


def test_bcd_firmware_decoding():
    assert ks.bcd_firmware(0x0150) == "tdongle-1.5.0" and ks.bcd_firmware(0x0213) == "tdongle-2.1.3"
    assert ks.bcd_firmware(0x0100) is None and ks.bcd_firmware(0) is None


def test_usb_firmware_parses_ioreg():
    assert ks.usb_firmware(lambda *a, **k: done(IOREG % 336)) == "tdongle-1.5.0"
    assert ks.usb_firmware(lambda *a, **k: done(IOREG % 256)) is None          # anciennes versions : inconnue
    assert ks.usb_firmware(lambda *a, **k: done("")) is None                   # pas de clé

    def boom(*a, **k):
        raise OSError("ioreg")
    assert ks.usb_firmware(boom) is None


@pytest.fixture
def guided(qtbot, wiz, monkeypatch):
    """Assistant en mode mise à jour, sondage USB coupé : chaque test pilote l'état à la main (aucun vrai flash)."""
    usb = {"ports": [], "flashed": [], "fail": False}
    monkeypatch.setattr(ks, "serial_ports", lambda: usb["ports"])
    monkeypatch.setattr(ks, "identify", lambda p: {"port": p, "chip": "ESP32-S3", "mac": "aa", "flash": "16MB"})
    monkeypatch.setattr(ks, "firmware_stale", lambda *a, **k: False)
    monkeypatch.setattr(ks, "expected_firmware", lambda *a, **k: "tdongle-1.5.0")

    def fake_flash(port, progress, **k):
        usb["flashed"].append(port)
        if usb["fail"]:
            raise ks.SetupError("Écriture impossible")
        progress(100)
    monkeypatch.setattr(ks, "flash", fake_flash)
    qtbot.waitUntil(lambda: wiz.watch.state is not None, timeout=5000)
    wiz.watch.timer.stop()
    qtbot.wait(100)
    wiz.enter_update_mode()

    def drive(state, fw=""):
        wiz.watch.state, wiz.watch.firmware = state, fw
        wiz.flash._guided(state)
    return wiz, usb, drive


def test_guided_update_nominal(qtbot, guided):
    from ui.onboarding import key_setup_wizard as kw
    wiz, usb, drive = guided
    page = wiz.flash
    assert wiz.currentId() == kw.PAGE_FLASH and page.ustep == 2 and not wiz.intro.wifi_only.isChecked()
    wiz.intro.on_state(ks.APP)
    assert not wiz.intro.wifi_only.isChecked()
    drive(ks.APP)                                                          # clé branchée (rien d'autre n'est validé)
    drive(ks.APP)
    assert page.ustep == 1 and "débranchez-la" in page.status.text() and not page.isComplete()
    drive(ks.NONE)
    assert page.ustep == 2 and "BOOT" in page.todo.text()
    usb["ports"] = ["/dev/cu.usbmodem1"]
    drive(ks.BOOT)
    assert page.ustep == 3
    qtbot.waitUntil(lambda: page.ustep == 4, timeout=8000)                 # identifie puis installe tout seul
    assert usb["flashed"] == ["/dev/cu.usbmodem1"] and not page.isComplete()
    usb["ports"] = []
    drive(ks.NONE)
    assert page.ustep == 4
    drive(ks.APP)
    assert page.ustep == 5 and wiz.watch.want_fw
    drive(ks.APP, "")                                                      # version pas encore lue
    assert page.ustep == 5 and not page.isComplete()
    drive(ks.APP, "tdongle-1.5.0")
    assert page.ustep == 6 and page.isComplete() and "à jour (1.5.0)" in page.status.text()


def test_guided_update_replug_without_boot_goes_back(qtbot, guided):
    wiz, usb, drive = guided
    drive(ks.NONE)
    assert wiz.flash.ustep == 2
    drive(ks.APP)
    assert wiz.flash.ustep == 1 and "BOOT n'était pas maintenu" in wiz.flash.status.text()


def test_guided_update_flash_failure_offers_retry(qtbot, guided):
    wiz, usb, drive = guided
    page = wiz.flash
    usb["fail"], usb["ports"] = True, ["/dev/cu.usbmodem1"]
    drive(ks.BOOT)
    qtbot.waitUntil(lambda: page.retry_btn.isVisibleTo(page), timeout=8000)
    assert "Écriture impossible" in page.status.text() and page.ustep == 3 and not page.isComplete()
    usb["ports"], usb["fail"] = [], False                                   # le port a disparu : retour à ①
    wiz.watch.state = ks.NONE
    page.retry_btn.click()
    assert page.ustep == 2 and not page.retry_btn.isVisibleTo(page)


def test_guided_update_version_checks(qtbot, guided):
    wiz, usb, drive = guided
    page = wiz.flash
    page.ustep, page._ut = 5, 0.0
    drive(ks.APP, "tdongle-1.6.0")                                         # version inattendue
    assert page.ustep == 5 and not page.isComplete() and "1.6.0 au lieu de 1.5.0" in page.status.text()
    assert page.retry_btn.isVisibleTo(page)
    drive(ks.APP, None)                                                    # rien d'annoncé, pas de Wi-Fi : on attend…
    assert not page.isComplete()
    page._ut = 100
    drive(ks.APP, None)                                                    # … puis ⚠ explicite
    assert "non vérifiable" in page.status.text() and page.isComplete()


def test_update_mode_from_already_open_wizard_jumps_to_install(qtbot, wiz):
    from ui.onboarding import key_setup_wizard as kw
    assert wiz.currentId() == kw.PAGE_INTRO
    wiz.enter_update_mode()
    assert wiz.currentId() == kw.PAGE_FLASH


def test_normal_wizard_app_state_unchanged(qtbot, wiz, monkeypatch, tmp_path):
    monkeypatch.setattr(ks, "find_key_volumes", lambda: [tmp_path])
    wiz.intro.fresh.click()
    wiz.next()
    qtbot.waitUntil(lambda: wiz.flash.isComplete(), timeout=5000)
    assert "déjà dessus" in wiz.flash.status.text()
