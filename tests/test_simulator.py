import hashlib
import http.client
import json
import socket
import threading
import time

import pytest
import requests

from core import contract as c
from emulation_key.config import SimConfig
from emulation_key.fake_key import FakeKey

DATA = b"EXPDATA" * 100
SHA = hashlib.sha256(DATA).hexdigest()


def sess():
    s = requests.Session()
    s.trust_env = False
    return s


def up(key, name="A.EXP", data=DATA, overwrite=0, sha=None, headers=None, **kw):
    h = {"Content-Type": "application/octet-stream",
         "X-Content-SHA256": sha or hashlib.sha256(data).hexdigest()}
    h.update(headers or {})
    return sess().post(f"{key.url}/upload", params={"name": name, "overwrite": overwrite},
                       data=data, headers=h, **kw)


def code(r):
    return r.json()["error"]["code"]


def raw(key, method, path, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", key.port, timeout=5)
    conn.putrequest(method, path, skip_host=True)
    for k, v in (headers or {"Host": "127.0.0.1"}).items():
        conn.putheader(k, v)
    conn.endheaders(body)
    r = conn.getresponse()
    out = (r.status, r.read())
    conn.close()
    return out


def test_status_and_files(key):
    d = sess().get(f"{key.url}/status").json()
    assert d["api"] == 1 and d["mode"] == "usb_msc" and d["sd"]["present"]
    assert d["max_upload"] == 4194304 and d["network"] == "sta"
    assert sess().get(f"{key.url}/files").json() == {"files": []}


def test_upload_flow_and_trace(key):
    r = up(key)
    assert r.status_code == 201
    assert r.json() == {"name": "A.EXP", "size": len(DATA), "sha256": SHA,
                        "unchanged": False, "usb_remounted": True}
    assert key.trace == ["usb_msc", "receiving", "detaching", "sd_write", "verify",
                         "attaching", "usb_msc"]
    assert key.mode == "usb_msc"
    files = sess().get(f"{key.url}/files").json()["files"]
    assert files == [{"name": "A.EXP", "size": len(DATA), "sha256": SHA}]
    assert (key.root / "A.EXP").read_bytes() == DATA
    assert not [p for p in key.root.iterdir() if p.name.startswith(".")]


def test_exists_overwrite_unchanged_case_insensitive(key):
    up(key)
    r = up(key, name="a.exp")
    assert r.status_code == 409 and code(r) == "exists"
    r = up(key, name="a.exp", overwrite=1)
    assert r.status_code == 200 and r.json()["unchanged"] is True
    r = up(key, name="a.exp", data=b"new", overwrite=1)
    assert r.status_code == 200 and r.json()["unchanged"] is False
    names = [f["name"] for f in sess().get(f"{key.url}/files").json()["files"]]
    assert [n.lower() for n in names] == ["a.exp"]


def test_validation_errors(key):
    assert (up(key, name="bad name.exp").status_code, ) == (422,)
    assert code(up(key, name="CON.EXP")) == "invalid_name"
    assert up(key, overwrite=2).status_code == 400
    assert up(key, headers={"Content-Type": "text/plain"}).status_code == 415
    assert up(key, sha="zz").status_code == 400
    r = sess().post(f"{key.url}/upload", params={"name": "A.EXP"}, data=DATA,
                    headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 400  # sha manquant
    assert code(up(key, sha="0" * 64)) == "checksum_mismatch"
    assert up(key, sha="0" * 64).status_code == 422
    assert not list(key.root.iterdir())


def test_length_required_411(key):
    s, b = raw(key, "POST", "/upload?name=A.EXP",
               {"Host": "127.0.0.1", "Content-Type": "application/octet-stream",
                "X-Content-SHA256": SHA})
    assert s == 411 and json.loads(b)["error"]["code"] == "length_required"


def test_413_and_507(key):
    key.reconfigure(max_upload=100)
    r = up(key)
    assert r.status_code == 413
    key.reconfigure(max_upload=10_000, capacity=500)
    assert up(key).status_code == 507


def test_traversal_encoded(key, tmp_path):
    for n in ("..%2F..%2Fevil.exp", "%2e%2e%2fevil.exp", "..\\evil.exp", "a%00.exp"):
        s, b = raw(key, "POST", f"/upload?name={n}&overwrite=0",
                   {"Host": "127.0.0.1", "Content-Type": "application/octet-stream",
                    "Content-Length": "3", "X-Content-SHA256": SHA}, b"abc")
        assert s == 422, n
    assert sess().delete(f"{key.url}/file", params={"name": "../x.exp"}).status_code == 422
    assert not (tmp_path / "evil.exp").exists()


def test_delete_404_405(key):
    assert sess().delete(f"{key.url}/file", params={"name": "Z.EXP"}).status_code == 404
    up(key)
    assert sess().delete(f"{key.url}/file", params={"name": "a.exp"}).status_code == 200
    assert sess().get(f"{key.url}/files").json()["files"] == []
    assert sess().get(f"{key.url}/nope").status_code == 404
    r = sess().post(f"{key.url}/status")
    assert r.status_code == 405 and code(r) == "method_not_allowed"
    assert sess().get(f"{key.url}/upload").status_code == 405


def test_403_origin_and_host(key):
    r = sess().get(f"{key.url}/status", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = sess().get(f"{key.url}/status", headers={"Host": "evil.example"})
    assert r.status_code == 403
    assert sess().get(f"{key.url}/status", headers={"Host": "bernina.local"}).status_code == 200


def test_401_token(key):
    key.reconfigure(token="secret")
    assert sess().get(f"{key.url}/files").status_code == 401
    ok = sess().get(f"{key.url}/files", headers={"Authorization": "Bearer secret"})
    assert ok.status_code == 200
    assert sess().get(f"{key.url}/status").status_code == 200  # /status reste ouvert


def test_wifi(key):
    S = "SENTINELLE-MDP-42"
    r = sess().post(f"{key.url}/wifi", json={"ssid": "Maison", "password": S, "hostname": "bernina"})
    assert r.status_code == 202 and r.json() == {"accepted": True, "reboot": True}
    assert key.wifi == {"ssid": "Maison", "hostname": "bernina"}
    for bad in ({"ssid": "", "password": "", "hostname": "b"},
                {"ssid": "x", "password": "short", "hostname": "b"},
                {"ssid": "x", "password": "", "hostname": "bad_host"}):
        r = sess().post(f"{key.url}/wifi", json=bad)
        assert r.status_code == 422 and code(r) == "invalid_wifi"
    r = sess().post(f"{key.url}/wifi", data="{", headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    r = sess().post(f"{key.url}/wifi", data="x", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415
    assert sess().post(f"{key.url}/wifi", json={"ssid": "x" * 5000, "hostname": "b"}).status_code == 413
    for p in key.root.rglob("*"):
        if p.is_file():
            assert S.encode() not in p.read_bytes()


@pytest.mark.parametrize("fault,status,ecode", [
    ("sd_missing", 503, "sd_unavailable"), ("usb_busy", 409, "usb_busy"),
    ("checksum", 422, "checksum_mismatch"), ("io_error", 500, "internal_error"),
    ("remount_fail", 500, "internal_error")])
def test_faults(key, fault, status, ecode):
    key.reconfigure(fault=fault)
    r = up(key)
    assert r.status_code == status and code(r) == ecode
    assert key.mode == "usb_msc"
    assert not [p for p in key.root.iterdir() if p.name.startswith(".")]
    if fault == "sd_missing":
        assert sess().get(f"{key.url}/files").status_code == 503
        assert sess().get(f"{key.url}/status").json()["sd"]["present"] is False
    if fault == "usb_busy":
        assert sess().delete(f"{key.url}/file", params={"name": "A.EXP"}).status_code == 409


def test_drop_mid_upload(key):
    key.reconfigure(fault="drop_mid_upload")
    with pytest.raises(requests.RequestException):
        up(key, data=b"z" * 100_000)
    time.sleep(0.2)
    assert key.mode == "usb_msc"
    assert sess().get(f"{key.url}/files").json()["files"] == []
    key.reconfigure(fault="none")
    assert up(key).status_code == 201


def test_crash_before_rename_and_recovery(key):
    up(key, data=b"original")
    key.reconfigure(fault="crash_before_rename")
    with pytest.raises(requests.RequestException):
        up(key, data=b"changed!", overwrite=1)
    assert key.crashed
    assert any(p.name.startswith(".tmp-") for p in key.root.iterdir())
    assert (key.root / "A.EXP").read_bytes() == b"original"
    key.stop()
    key.reconfigure(fault="none")
    key.start()
    assert any("tmp supprimé" in a for a in key.recovery)
    assert not [p for p in key.root.iterdir() if p.name.startswith(".")]
    assert (key.root / "A.EXP").read_bytes() == b"original"


def test_recovery_restores_orphan_backup(tmp_path):
    root = tmp_path / "sd"
    root.mkdir()
    (root / ".bak-Old.EXP").write_bytes(b"saved")
    (root / ".tmp-old.exp").write_bytes(b"partial")
    k = FakeKey(root, SimConfig())
    k.start()
    try:
        assert (root / "Old.EXP").read_bytes() == b"saved"
        assert [p.name for p in root.iterdir()] == ["Old.EXP"]
    finally:
        k.stop()


def test_operation_in_progress_and_public_mode(tmp_path):
    k = FakeKey(tmp_path / "sd", SimConfig(remount_s=1.0))
    k.start()
    try:
        res = {}
        t = threading.Thread(target=lambda: res.setdefault("r", up(k)))
        t.start()
        for _ in range(100):
            if k.mode == "uploading":
                break
            time.sleep(0.02)
        assert sess().get(f"{k.url}/status").json()["mode"] == "uploading"
        r = up(k, name="B.EXP")
        assert r.status_code == 409 and code(r) == "operation_in_progress"
        t.join()
        assert res["r"].status_code == 201
    finally:
        k.stop()


def test_408_on_stalled_body(tmp_path):
    k = FakeKey(tmp_path / "sd", SimConfig(read_timeout=0.3))
    k.start()
    try:
        s = socket.create_connection(("127.0.0.1", k.port))
        s.sendall((f"POST /upload?name=A.EXP HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                   f"Content-Type: application/octet-stream\r\nContent-Length: 100\r\n"
                   f"X-Content-SHA256: {SHA}\r\n\r\nabc").encode())
        s.settimeout(3)
        assert b" 408 " in s.recv(4096)
        s.close()
        assert k.mode == "usb_msc"
    finally:
        k.stop()


def test_offline_reconfigure(key):
    url = key.url
    key.reconfigure(offline=True)
    with pytest.raises(requests.ConnectionError):
        sess().get(f"{url}/status", timeout=1)
    key.reconfigure(offline=False)
    assert key.url == url
    assert sess().get(f"{url}/status").status_code == 200


def test_latency_and_rate(key):
    key.reconfigure(latency_s=0.2)
    t = time.monotonic()
    sess().get(f"{key.url}/status")
    assert time.monotonic() - t >= 0.2
    key.reconfigure(latency_s=0, rate_bps=20_000)
    t = time.monotonic()
    assert up(key, data=b"q" * 10_000).status_code == 201
    assert time.monotonic() - t >= 0.4


def test_stop_fast_during_upload(tmp_path):
    k = FakeKey(tmp_path / "sd", SimConfig(remount_s=30))
    k.start()
    t = threading.Thread(target=lambda: _swallow(lambda: up(k)))
    t.start()
    time.sleep(0.3)
    t0 = time.monotonic()
    k.stop()
    assert time.monotonic() - t0 < 3
    t.join(5)
    assert not t.is_alive()
    assert not [x for x in threading.enumerate() if x.name == "fake-key"]


def _swallow(f):
    try:
        f()
    except Exception:
        pass


def test_20_start_stop(tmp_path):
    before = threading.active_count()
    k = FakeKey(tmp_path / "sd", SimConfig())
    for _ in range(20):
        k.start()
        assert sess().get(f"{k.url}/status").status_code == 200
        t0 = time.monotonic()
        k.stop()
        assert time.monotonic() - t0 < 3
    assert threading.active_count() <= before


def test_status_storage_field(key):
    assert sess().get(f"{key.url}/status").json()["storage"] == "sd"
    key.reconfigure(storage="flash", capacity=9 * 1024 * 1024)
    d = sess().get(f"{key.url}/status").json()
    assert d["storage"] == "flash" and d["sd"] == {"present": True, "total": 9 * 1024 * 1024, "free": 9 * 1024 * 1024}
    assert c.KeyStatus.from_json(d).storage == c.STORAGE_FLASH
    key.reconfigure(fault="sd_missing")
    assert sess().get(f"{key.url}/status").json()["storage"] == "none"
    with pytest.raises(ValueError):
        SimConfig(storage="usb").validate()


def test_status_storage_optional():
    base = {"api": 1, "sd": {"present": True, "total": 1, "free": 1}}
    assert c.KeyStatus.from_json(base).storage is None                           # firmware < 1.7 : champ absent
    assert c.KeyStatus.from_json({**base, "storage": "none"}).storage is None    # ni SD ni interne, ou valeur inconnue
    assert c.KeyStatus.from_json({**base, "storage": "sd"}).storage == c.STORAGE_SD
