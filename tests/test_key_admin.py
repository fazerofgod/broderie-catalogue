"""Routes d'administration de la clé : /format, /reset, /sleep, /wake (client + simulateur) et firmware ancien."""
import time

import pytest

from core.key_client import DongleError, DongleInvalid, DongleOutdated, KeyClient
from emulation_key import handlers


@pytest.fixture
def cl(key):
    client = KeyClient(key.url)
    yield client
    client.close()


def test_wipe_deletes_motifs_and_residues(cl, key):
    for n in ("A.EXP", "A.INF", "A.BMP"):
        cl.upload(n, b"xyz")
    (key.store.root / ".tmp-b.exp").write_bytes(b"1")
    (key.store.root / ".bak-c.exp").write_bytes(b"1")
    assert cl.wipe() == 5
    assert cl.files() == [] and not list(key.store.root.iterdir())
    assert cl.wipe() == 0


def test_wipe_usb_busy(cl, key):
    key.reconfigure(fault="usb_busy")
    with pytest.raises(DongleError) as e:
        cl.wipe()
    assert e.value.code == "usb_busy"


def test_reset_forgets_wifi_keeps_files(cl, key):
    cl.configure_wifi("Maison", "motdepasse1", "bernina")
    cl.upload("A.EXP", b"xyz")
    assert key.wifi is not None
    assert cl.reset() is None
    assert key.wifi is None and [f.name for f in cl.files()] == ["A.EXP"]


def test_sleep_now_and_wake(cl, key):
    assert cl.status().sleeping is None
    cl.sleep()                                     # sans délai : veille immédiate, délai par défaut 60 s
    st = cl.status()
    assert st.sleeping is True and st.sleep_after_s == 60
    assert cl.status().sleeping is True            # /status ne réveille pas
    assert cl.wake().sleeping is False
    assert cl.status().sleeping is False


def test_sleep_after_s_sets_delay_and_validates(cl):
    cl.sleep(after_s=120)
    st = cl.status()
    assert st.sleeping is True and st.sleep_after_s == 120
    for bad in (14, 3601):
        with pytest.raises(DongleInvalid):
            cl.sleep(after_s=bad)
    import requests
    for body in ({"after_s": "x"}, {"after_s": 20.5}, {"after_s": True}, {"autre": 1}):
        assert requests.post(cl.base_url + "/sleep", json=body).status_code == 400


def test_old_firmware_404_is_outdated(cl, monkeypatch):
    monkeypatch.setattr(handlers, "ROUTES", {k: v for k, v in handlers.ROUTES.items()
                                             if k not in ("/format", "/reset", "/sleep", "/wake")})
    for call in (cl.wipe, cl.reset, cl.sleep, cl.wake, lambda: cl.sleep(30)):
        with pytest.raises(DongleOutdated) as e:
            call()
        assert e.value.status == 404 and "firmware" in e.value.message


def test_download_returns_raw_content(cl, key):
    cl.upload("A.EXP", b"\x01\x02xyz")
    assert cl.download("a.exp") == b"\x01\x02xyz"           # sans casse, comme la carte FAT
    import requests
    r = requests.get(cl.base_url + "/file", params={"name": "A.EXP"})
    assert r.status_code == 200 and r.headers["Content-Type"] == "application/octet-stream"
    assert "download" in cl.status().features


def test_download_missing_invalid_and_too_big(cl):
    import requests
    from core.key_client import DongleNotFound
    with pytest.raises(DongleNotFound) as e:
        cl.download("NOPE.EXP")
    assert e.value.code == "not_found"
    with pytest.raises(DongleInvalid):
        cl.download("../x.exp")
    assert requests.get(cl.base_url + "/file", params={"name": "../x.exp"}).status_code == 422
    assert requests.get(cl.base_url + "/file").status_code == 422
    cl.upload("BIG.EXP", b"x" * 100)
    with pytest.raises(DongleInvalid):
        cl.download("BIG.EXP", max_bytes=50)


def test_download_old_firmware_405_is_outdated(cl, monkeypatch):
    monkeypatch.setattr(handlers, "ROUTES", {**handlers.ROUTES, "/file": {"DELETE"}})
    with pytest.raises(DongleOutdated) as e:
        cl.download("A.EXP")
    assert e.value.status == 405 and "firmware" in e.value.message
