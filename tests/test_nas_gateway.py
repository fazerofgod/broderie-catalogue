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


def test_settings_casse_symlink_et_backlog(gw, tmp_path):
    srv, _ = gw
    assert srv.request_queue_size >= 128
    base = tmp_path / "Random" / "embroidery_files"
    os.symlink(base / "settings" / "tokens.txt", base / "sub" / "tok.txt")
    for p in ("/embroidery_files/Settings/tokens.txt", "/embroidery_files/sub/tok.txt"):
        assert req(srv, "GET", p, H)[0].status == 404


def _get3(srv):
    return req(srv, "GET", "/embroidery_files/sub/a.pes")[0].status


def test_quota_survives_restart(tmp_path):
    db = str(tmp_path / "q.sqlite")
    srv, _ = _start(tmp_path, public_quota=2, quota_db=db)
    try:
        assert [_get3(srv), _get3(srv)] == [200, 200]
    finally:
        _stop(srv)
    srv, _ = _start(tmp_path / "bis", public_quota=2, quota_db=db)
    try:
        assert _get3(srv) == 429
    finally:
        _stop(srv)


def test_quota_concurrent_exact(tmp_path):
    srv, _ = _start(tmp_path, public_quota=5, quota_db=str(tmp_path / "q.sqlite"))
    try:
        out = []
        ts = [threading.Thread(target=lambda: out.append(_get3(srv))) for _ in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert sorted(out) == [200] * 5 + [429] * 15
    finally:
        _stop(srv)


@pytest.mark.parametrize("persist", [True, False])
def test_quota_window_expiry(tmp_path, persist):
    t = [1000.0]
    q = nas_gateway.DailyQuota(1, str(tmp_path / "q.sqlite") if persist else None, clock=lambda: t[0])
    assert q.take("1.1.1.1")[0] and not q.take("1.1.1.1")[0]
    t[0] += 86399
    assert not q.take("1.1.1.1")[0]
    t[0] += 2
    assert q.take("1.1.1.1")[0]


def test_quota_unwritable_db_falls_back_to_memory(tmp_path, capfd):
    srv, _ = _start(tmp_path, public_quota=1, quota_db=str(tmp_path / "absent" / "q.sqlite"))
    try:
        assert [_get3(srv), _get3(srv)] == [200, 429]
        assert capfd.readouterr().err.count("quotas en mémoire") == 1
    finally:
        _stop(srv)


def test_quota_db_never_served(tmp_path):
    srv, _ = _start(tmp_path, public_quota=2)
    base = tmp_path / "Random" / "embroidery_files" / "settings"
    (base / "gateway_quotas.sqlite").write_bytes(b"x")
    os.symlink(base / "gateway_quotas.sqlite", tmp_path / "Random" / "embroidery_files" / "sub" / "q.sqlite")
    try:
        for p in ("/embroidery_files/settings/gateway_quotas.sqlite", "/embroidery_files/Settings/gateway_quotas.sqlite",
                  "/embroidery_files/SETTINGS/GATEWAY_QUOTAS.SQLITE", "/embroidery_files/sub/q.sqlite"):
            assert req(srv, "GET", p, H)[0].status == 404
            assert req(srv, "GET", p)[0].status in (401, 404)
    finally:
        _stop(srv)


def test_quota_ipv6_64_persists(tmp_path):
    db = str(tmp_path / "q.sqlite")
    k = nas_gateway._ip_key
    assert nas_gateway.DailyQuota(1, db).take(k("2001:db8:1:2::1"))[0]
    assert not nas_gateway.DailyQuota(1, db).take(k("2001:db8:1:2:aaaa::9"))[0]


def test_quota_db_error_is_not_permanent(tmp_path, capfd):
    import sqlite3
    t = [1000.0]
    q = nas_gateway.DailyQuota(2, str(tmp_path / "q.sqlite"), clock=lambda: t[0])
    real, calls = q._take_db, []

    def flaky(ip, now):
        calls.append(ip)
        if len(calls) == 1:
            raise sqlite3.OperationalError("disk I/O error")
        return real(ip, now)
    q._take_db = flaky
    assert q.take("1.1.1.1")[0]                       # erreur : servi depuis la mémoire
    assert q._con is None and len(calls) == 1
    assert q.take("1.1.1.1")[0] and len(calls) == 1   # backoff : toujours la mémoire, quota appliqué (2 max)
    assert not q.take("1.1.1.1")[0]
    t[0] += q.RETRY_S + 1
    assert q.take("2.2.2.2")[0] and q._con is not None and len(calls) == 2   # base retentée
    assert capfd.readouterr().err.count("quotas en mémoire") == 1


def test_quota_never_exceeded_across_db_outage(tmp_path):
    """Avant, pendant et après une panne de la base : jamais plus de `limit` motifs par IP sur la fenêtre."""
    import sqlite3
    t = [1000.0]
    db = str(tmp_path / "q.sqlite")
    q = nas_gateway.DailyQuota(3, db, clock=lambda: t[0])
    assert q.take("1.1.1.1")[0] and q.take("1.1.1.1")[0]          # 2 servis, en base
    real, down = q._take_db, [True]

    def flaky(ip, now):
        if down[0]:
            raise sqlite3.OperationalError("disk I/O error")
        return real(ip, now)
    q._take_db = flaky
    assert q.take("1.1.1.1")[0]                                   # panne : repart de 2 (copie mémoire), 3e servi
    assert not q.take("1.1.1.1")[0]                               # plafond atteint pendant la panne
    down[0] = False
    t[0] += q.RETRY_S + 1
    assert not q.take("1.1.1.1")[0]                               # reprise : la base connaît les 3, rien de plus
    q2 = nas_gateway.DailyQuota(3, db, clock=lambda: t[0])        # et un redémarrage aussi
    assert not q2.take("1.1.1.1")[0]
