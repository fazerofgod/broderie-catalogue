import hashlib
import http.client
import os
import json
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import nas_gateway

TOKEN = "tok-secret-123"
DIGEST = hashlib.sha256(TOKEN.encode()).hexdigest()
H = {"Authorization": "Bearer " + TOKEN}
IDX = Path("embroidery_files") / "settings" / "embroidery_index"
U = "/embroidery_files/settings/embroidery_index"  # URL des fichiers d'index


def _start(tmp_path, **kw):
    base = tmp_path / "Random"
    (base / IDX / "thumbs").mkdir(parents=True)
    (base / "embroidery_files" / "settings" / "logs").mkdir()
    (base / "embroidery_files" / "settings" / "tokens.txt").write_text(DIGEST)
    (base / "embroidery_files" / "settings" / "logs" / "gateway.log").write_text("x")
    (base / "embroidery_files" / "settings" / "indexer.lock").mkdir()
    (base / IDX / ".work").mkdir()
    (base / "embroidery_files" / "sub").mkdir(parents=True)
    (base / "embroidery_files" / "@eaDir").mkdir()
    (base / IDX / "manifest.json").write_text('{"count": 1}')
    (base / IDX / "report_errors.json").write_text("[]")
    (base / IDX / ".work" / "work.sqlite").write_text("x")
    con = sqlite3.connect(base / IDX / "collection_index.sqlite")
    con.execute("CREATE TABLE pattern (rel_path TEXT, sha256 TEXT, title TEXT, tags_text TEXT, secret TEXT)")
    con.execute("CREATE VIRTUAL TABLE pattern_fts USING fts5(rel_path UNINDEXED, title, tags_text)")
    for i in range(60):
        row = (f"sub/rose{i}.pes", "a" * 64, f"Rose {i}", "fleur élégante", "x")
        con.execute("INSERT INTO pattern VALUES (?,?,?,?,?)", row)
        con.execute("INSERT INTO pattern_fts VALUES (?,?,?)", row[:1] + row[2:4])
    con.commit()
    con.close()
    (base / IDX / "thumbs" / ("a" * 64 + ".png")).write_bytes(b"\x89PNG")
    (base / "embroidery_files" / "sub" / "a.pes").write_bytes(b"pes")
    (base / "embroidery_files" / ".hidden").write_text("x")
    (base / "embroidery_files" / "@eaDir" / "x").write_text("x")
    (base / "embroidery_files" / "Épée été.pes").write_bytes(b"accent")
    (tmp_path / "secret.txt").write_text("out")
    os.symlink(tmp_path / "secret.txt", base / "embroidery_files" / "link.txt")
    tokens = tmp_path / "tokens.txt"
    tokens.write_text(f"# commentaire\n\n{DIGEST}  # Mac\n")
    kw.setdefault("rate", 1000)
    kw.setdefault("burst", 1000)
    srv = nas_gateway.make_server(str(base), str(tokens), port=0, **kw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, tokens


@pytest.fixture
def gw(tmp_path):
    srv, tokens = _start(tmp_path)
    yield srv, tokens
    srv.shutdown()
    srv.server_close()


def req(srv, method, path, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    c.request(method, path, headers=headers or {})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r, body


def test_manifest_etag_304_head(gw):
    srv, _ = gw
    r, body = req(srv, "GET", U + "/manifest.json", H)
    assert r.status == 200 and body == b'{"count": 1}'
    assert r.getheader("Content-Type") == "application/json"
    assert r.getheader("Cache-Control") == "no-cache"
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    etag = r.getheader("ETag")
    r, body = req(srv, "GET", U + "/manifest.json", {**H, "If-None-Match": etag})
    assert r.status == 304 and body == b""
    r, body = req(srv, "HEAD", U + "/manifest.json", H)
    assert r.status == 200 and body == b"" and r.getheader("Content-Length") == "12"


def test_other_allowed_files(gw):
    srv, _ = gw
    assert req(srv, "GET", U + "/thumbs/%s.png" % ("a" * 64), H)[0].getheader("Content-Type") == "image/png"
    assert req(srv, "GET", U + "/collection_index.sqlite", H)[1][:6] == b"SQLite"
    assert req(srv, "GET", "/embroidery_files/sub/a.pes", H)[1] == b"pes"


def test_auth_failures_and_reload(gw):
    srv, tokens = gw
    p = U + "/manifest.json"
    r, _ = req(srv, "GET", p)
    assert r.status == 401 and r.getheader("WWW-Authenticate") is None
    assert req(srv, "GET", p, {"Authorization": "Bearer nope"})[0].status == 401
    assert req(srv, "GET", p, H)[0].status == 200
    tokens.write_text("# révoqué\n")
    os.utime(tokens, ns=(1, 1))
    assert req(srv, "GET", p, H)[0].status == 401
    tokens.unlink()
    assert req(srv, "GET", p, H)[0].status == 401


def test_tokens_file_missing(tmp_path):
    srv, tokens = _start(tmp_path)
    tokens.unlink()
    try:
        assert req(srv, "GET", U + "/manifest.json", H)[0].status == 401
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("m", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def test_methods_405(gw, m):
    assert req(gw[0], m, U + "/manifest.json", H)[0].status == 405


@pytest.mark.parametrize("path", [
    "/embroidery_index/", "/embroidery_index", "/embroidery_index/manifest.json",  # ancienne route
    "/embroidery_files/sub/", "/embroidery_files/sub", "/embroidery_files",
    U + "/", U, U + "/thumbs/", U + "/report_errors.json", U + "/.work/work.sqlite",
    "/embroidery_files/settings", "/embroidery_files/settings/", "/embroidery_files/settings/tokens.txt",
    "/embroidery_files/settings/logs/gateway.log", "/embroidery_files/settings/indexer.lock",
    "/embroidery_files/settings/embroidery_index/../tokens.txt",
    "/embroidery_files/settings/embroidery_index/%2e%2e/tokens.txt",
    "/embroidery_files/settings/manifest.json", "/embroidery_files/settings/thumbs/" + "a" * 64 + ".png",
    "/embroidery_files/%73ettings/tokens.txt",
    "/embroidery_files/.hidden", "/embroidery_files/@eaDir/x",
    "/embroidery_files/../embroidery_files/settings/tokens.txt",
    "/embroidery_files/%2e%2e/embroidery_files/settings/tokens.txt",
    "/embroidery_files/..%2fembroidery_files%2fsettings%2ftokens.txt",
    "/embroidery_files/link.txt", "/embroidery_files/a%00.pes",
    U + "/manifest.json?x=1", U + "/thumbs/short.png", "/webapi/entry.cgi", "/",
])
def test_not_served(gw, path):
    r, _ = req(gw[0], "GET", path, H)
    assert r.status in (400, 404) and r.getheader("Location") is None


def test_accented_name(gw):
    r, body = req(gw[0], "GET", "/embroidery_files/%C3%89p%C3%A9e%20%C3%A9t%C3%A9.pes", H)
    assert r.status == 200 and body == b"accent"


def test_rate_limit(tmp_path):
    srv, _ = _start(tmp_path, rate=1, burst=5)
    try:
        codes = [req(srv, "GET", U + "/manifest.json")[0].status for _ in range(15)]
        assert 429 in codes and codes[0] == 401  # limite avant l'authentification
    finally:
        srv.shutdown()
        srv.server_close()


def test_xff_ignored_without_trust_proxy(tmp_path):
    srv, _ = _start(tmp_path, rate=1, burst=5)
    try:
        codes = [req(srv, "GET", "/x", {"X-Forwarded-For": f"10.0.0.{i}"})[0].status for i in range(15)]
        assert 429 in codes
    finally:
        srv.shutdown()
        srv.server_close()


def test_xff_trusted_from_loopback(tmp_path):
    srv, _ = _start(tmp_path, rate=1, burst=5, trust_proxy=True)
    try:
        codes = [req(srv, "GET", "/x", {"X-Forwarded-For": f"6.6.6.6, 10.0.0.{i}"})[0].status for i in range(15)]
        assert 429 not in codes
    finally:
        srv.shutdown()
        srv.server_close()


def _stop(srv):
    srv.shutdown()
    srv.server_close()


def search(srv, qs, headers=None):
    r, body = req(srv, "GET", "/api/search?" + qs, headers)
    return r, json.loads(body)


def test_public_search(gw):
    r, d = search(gw[0], "q=%C3%89l%C3%A9gante+ros&limit=500")
    assert r.status == 200 and r.getheader("Cache-Control") == "no-store"
    assert len(d["results"]) == 50  # plafonné, ni jeton ni pagination
    assert set(d["results"][0]) == {"rel_path", "sha256", "title", "tags_text"}  # "secret" jamais exposé
    assert len(search(gw[0], "q=rose&limit=3")[1]["results"]) == 3
    assert len(search(gw[0], "q=rose&limit=0", H)[1]["results"]) == 1
    assert len(search(gw[0], "q=rose&limit=abc", H)[1]["results"]) == 50


@pytest.mark.parametrize("qs", ["q=", "q=r", "", "q=%25+_"])
def test_search_needs_real_query(gw, qs):
    r, d = search(gw[0], qs)
    assert r.status == 200 and d == {"results": []}


def test_search_like_fallback(gw):
    con = sqlite3.connect(gw[0].index_dir + "/collection_index.sqlite")
    con.execute("DROP TABLE pattern_fts")
    con.commit()
    con.close()
    assert len(search(gw[0], "q=fleur&limit=5")[1]["results"]) == 5


def test_search_index_missing(gw):
    os.remove(gw[0].index_dir + "/collection_index.sqlite")
    r, d = search(gw[0], "q=rose")
    assert r.status == 503 and d == {"results": []}


def test_search_rate_limit_only_without_token(gw):
    codes = [req(gw[0], "GET", "/api/search?q=rose")[0] for _ in range(30)]
    assert codes[-1].status == 429 and codes[-1].getheader("Retry-After")
    assert all(req(gw[0], "GET", "/api/search?q=rose", H)[0].status == 200 for _ in range(30))


def test_public_thumb_and_index_files(gw):
    r, body = req(gw[0], "GET", U + "/thumbs/%s.png" % ("a" * 64))
    assert r.status == 200 and r.getheader("Cache-Control") == "public, max-age=86400"
    for f in ("manifest.json", "collection_index.sqlite"):
        assert req(gw[0], "GET", U + "/" + f)[0].status == 401
    assert req(gw[0], "GET", "/embroidery_files/settings/tokens.txt")[0].status == 404


def test_public_quota(tmp_path):
    srv, _ = _start(tmp_path, public_quota=2)
    try:
        p = "/embroidery_files/sub/a.pes"
        assert req(srv, "HEAD", p)[0].status == 200  # HEAD ne compte pas
        etag = req(srv, "GET", p)[0].getheader("ETag")
        assert req(srv, "GET", p, {"If-None-Match": etag})[0].status == 304  # ni 304
        assert req(srv, "GET", p)[0].status == 200
        r, body = req(srv, "GET", p)
        assert r.status == 429 and body == b"daily limit\n" and int(r.getheader("Retry-After")) > 0
        assert all(req(srv, "GET", p, H)[0].status == 200 for _ in range(5))  # jeton : illimité
    finally:
        _stop(srv)


def test_public_quota_zero_and_no_public(tmp_path):
    srv, _ = _start(tmp_path, public_quota=0)
    try:
        assert req(srv, "GET", "/embroidery_files/sub/a.pes")[0].status == 401
        assert search(srv, "q=rose")[0].status == 200
    finally:
        _stop(srv)
    srv, _ = _start(tmp_path / "np", public=False)
    try:
        for p in ("/embroidery_files/sub/a.pes", U + "/thumbs/%s.png" % ("a" * 64), "/api/search?q=rose", "/nope"):
            assert req(srv, "GET", p)[0].status == 401
        assert req(srv, "GET", "/api/search?q=rose", H)[0].status == 200
    finally:
        _stop(srv)


def test_ip_key_ipv6_64():
    k = nas_gateway._ip_key
    assert k("2001:db8:1:2:aaaa:bbbb:cccc:dddd") == k("2001:db8:1:2::1") != k("2001:db8:1:3::1")
    assert k("203.0.113.7") == "203.0.113.7" and k("pas-une-ip") == "pas-une-ip"


def test_quota_keyed_by_xff_only_with_trust_proxy(tmp_path):
    for trust in (True, False):
        srv, _ = _start(tmp_path / str(trust), public_quota=1, trust_proxy=trust)
        try:
            p = "/embroidery_files/sub/a.pes"
            req(srv, "GET", p, {"X-Forwarded-For": "1.1.1.1"})
            assert (req(srv, "GET", p, {"X-Forwarded-For": "2.2.2.2"})[0].status == 200) is trust
        finally:
            _stop(srv)


def test_token_never_logged(gw, capfd):
    req(gw[0], "GET", U + "/manifest.json", H)
    req(gw[0], "GET", "/embroidery_files/nope", H)
    err = capfd.readouterr().err
    assert "GET" in err and TOKEN not in err and "Bearer" not in err


def test_runs_on_system_python39():
    py = "/usr/bin/python3"
    if not os.path.exists(py):
        pytest.skip("pas de /usr/bin/python3")
    v = subprocess.run([py, "-c", "import sys;print(sys.version_info[:2])"], check=False, capture_output=True, text=True).stdout
    if v.strip() != "(3, 9)":
        pytest.skip("python système != 3.9")
    r = subprocess.run([py, nas_gateway.__file__, "--help"], check=False, capture_output=True, text=True)
    assert r.returncode == 0 and "--trust-proxy" in r.stdout
