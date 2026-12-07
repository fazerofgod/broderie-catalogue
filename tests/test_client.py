import http.server
import logging
import threading

import pytest

from core import contract as c
from core import discovery
from core.key_client import (DongleAuthError, DongleCancelled, DongleConflict, DongleError,
                             DongleForbidden, DongleInvalid, DongleNotFound, DongleProtocolError,
                             DongleStorageError, DongleUnreachable, KeyClient)
from core.logging_setup import get_logger, setup_logging
from core.repositories import SettingsRepo

DATA = b"E" * 50_000


@pytest.fixture
def cl(key):
    c_ = KeyClient(key.url)
    yield c_
    c_.close()


def test_status_files_upload_delete(cl, key, tmp_path):
    st = cl.status()
    assert st.mode == "usb_msc" and st.sd.present and st.max_upload == 4194304
    f = tmp_path / "x.exp"
    f.write_bytes(DATA)
    prog = []
    r = cl.upload("Rose.EXP", f, progress=lambda d, t: prog.append((d, t)))
    assert r.size == len(DATA) and not r.unchanged and r.usb_remounted
    assert prog[-1] == (len(DATA), len(DATA))
    assert [x.name for x in cl.files()] == ["Rose.EXP"]
    with pytest.raises(DongleConflict) as e:
        cl.upload("rose.exp", DATA)
    assert e.value.code == "exists"
    assert cl.upload("rose.exp", DATA, overwrite=True).unchanged
    cl.delete("Rose.EXP")
    with pytest.raises(DongleNotFound):
        cl.delete("Rose.EXP")


def test_upload_sends_plain_content_length(cl, key):
    """Régression : « Transfer-Encoding: chunked » en plus de Content-Length = HTTP 400 sur la vraie clé (ESP32)."""
    import requests
    from core.key_client import _Body
    req = requests.Request("POST", key.url + "/upload", data=_Body(DATA, None, None),
                           headers={"Content-Length": str(len(DATA))})
    headers = requests.Session().prepare_request(req).headers
    assert headers["Content-Length"] == str(len(DATA)) and "Transfer-Encoding" not in headers
    assert cl.upload("PLAIN.EXP", DATA).size == len(DATA)          # le simulateur refuse aussi le mélange


def test_errors_mapping(cl, key):
    with pytest.raises(DongleInvalid):
        cl.upload("bad name.exp", b"x")
    key.reconfigure(max_upload=10)
    with pytest.raises(DongleInvalid):
        cl.upload("A.EXP", DATA)
    key.reconfigure(max_upload=10_000, fault="sd_missing")
    with pytest.raises(DongleStorageError):
        cl.upload("A.EXP", b"x")
    key.reconfigure(fault="checksum")
    with pytest.raises(DongleInvalid) as e:
        cl.upload("A.EXP", b"x")
    assert e.value.code == "checksum_mismatch"
    key.reconfigure(fault="none", token="tok")
    with pytest.raises(DongleAuthError):
        cl.files()
    assert KeyClient(key.url, token="tok").files() == []
    assert issubclass(DongleAuthError, DongleError) and not issubclass(DongleError, KeyError)


def test_cancel_upload(cl, key):
    ev = threading.Event()
    ev.set()
    with pytest.raises(DongleCancelled):
        cl.upload("A.EXP", DATA, cancel=ev)
    assert cl.files() == []


def test_unreachable_and_offline(key):
    c_ = KeyClient(key.url, timeout=(0.5, 0.5))
    key.reconfigure(offline=True)
    with pytest.raises(DongleUnreachable):
        c_.status()


def test_forbidden_via_origin_session(cl):
    cl._session.headers["Origin"] = "http://x"
    with pytest.raises(DongleForbidden):
        cl.status()


def test_wifi(cl, key):
    cl.configure_wifi("Maison", "motdepasse1", "bernina.local")
    assert key.wifi["ssid"] == "Maison"
    with pytest.raises(DongleInvalid):
        cl.configure_wifi("Maison", "x", "bernina")


def test_no_redirect_and_no_proxy_env(monkeypatch):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/status")
            self.end_headers()
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    try:
        cl = KeyClient(f"http://127.0.0.1:{srv.server_address[1]}")
        assert cl._session.trust_env is False
        with pytest.raises(DongleProtocolError, match="Redirection"):
            cl.status()
    finally:
        srv.shutdown(); srv.server_close()


def test_discovery(key):
    port = key.port
    assert discovery.discover(known_ip="127.0.0.1", port=port, hostname="", scan_subnet=False) \
        == f"http://127.0.0.1:{port}"
    assert discovery.discover(known_ip=None, port=port, hostname="", scan_subnet=False) is None
    ev = threading.Event(); ev.set()
    assert discovery.discover(known_ip="127.0.0.1", port=port, cancel=ev, scan_subnet=False) is None
    assert discovery.subnet_hosts("8.8.8.8") == []
    assert discovery.subnet_hosts("127.0.0.1") == []
    assert len(discovery.subnet_hosts("192.168.1.20")) == 253


def test_discovery_rejects_non_api1(tmp_path):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            b = b'{"api":2}'
            self.send_response(200); self.send_header("Content-Length", str(len(b)))
            self.end_headers(); self.wfile.write(b)
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert not discovery.probe("127.0.0.1", srv.server_address[1])
    finally:
        srv.shutdown(); srv.server_close()


def test_discovery_subnet_scan_localhost_is_noop_for_public():
    assert discovery.discover(known_ip=None, hostname="", scan_subnet=True, local_ip="8.8.8.8") is None


def test_password_sentinel_absent_everywhere(key, db, data_dir, caplog):
    S = "SENTINELLE-MDP-42"
    setup_logging(logging.DEBUG, console=False)
    log = get_logger("test")
    log.info("password=%s token: %s", S, S)
    c_ = KeyClient(key.url, token="TOKSENTINEL")
    c_.configure_wifi("Maison", S, "bernina")
    SettingsRepo(db).set("wifi_ssid", "Maison")
    with pytest.raises(Exception):
        SettingsRepo(db).set("wifi_password", S)
    for h in logging.getLogger("broderie").handlers:
        h.flush()
    blobs = [p.read_bytes() for p in (data_dir / "logs").rglob("*") if p.is_file()]
    blobs += [p.read_bytes() for p in key.root.rglob("*") if p.is_file()]
    db.connection().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    blobs.append(db.path.read_bytes())
    assert blobs
    for b in blobs:
        assert S.encode() not in b and b"TOKSENTINEL" not in b
    assert b"***" in (data_dir / "logs" / "app.log").read_bytes()
