import socket
import threading
from urllib.parse import unquote

import pytest

from core import source_guard
from core.nas.transport import (
    HttpTransport,
    MountTransport,
    NasAddressRefused,
    NasDenied,
    NasUnavailable,
    transport_for,
    validate_url,
)


@pytest.fixture(autouse=True)
def _guard_reset():
    yield
    source_guard.unprotect_all()


def _dns(monkeypatch, *ips):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (ip, 0)) for ip in ips])


@pytest.mark.parametrize("url", ["http://192.168.1.10:5000/broderie", "https://nas.local/x", "http://100.101.102.103/",
                                 "https://nas.tailnet-abc.ts.net/", "http://[fd00::1]/a"])
def test_validate_ok(url):
    assert validate_url(url) == url.rstrip("/")


def test_validate_dossier_et_dns_prive(tmp_path, monkeypatch):
    assert validate_url(str(tmp_path)) == str(tmp_path)
    _dns(monkeypatch, "192.168.0.5")
    assert validate_url("http://mynas/x/") == "http://mynas/x"


@pytest.mark.parametrize("url", ["http://192.168.1.10/webapi/entry.cgi?api=SYNO.FileStation.Download",
                                 "http://192.168.1.10/a?SynoToken=x", "ftp://192.168.1.10/", "http://u:p@192.168.1.10/",
                                 "", "/nope/inexistant"])
def test_validate_refus(url):
    with pytest.raises(NasAddressRefused):
        validate_url(url)


def test_validate_dns_public_ou_mixte(monkeypatch):
    for ips in (("93.184.216.34",), ("93.184.216.34", "192.168.0.5")):
        _dns(monkeypatch, *ips)
        assert validate_url("https://example.com") == "https://example.com"      # https public : accepté sans jeton
        with pytest.raises(NasAddressRefused):
            validate_url("http://example.com")


class Resp:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code, self.body, self.headers = status, body, headers or {}

    def iter_content(self, n):
        for i in range(0, len(self.body), n):
            yield self.body[i:i + n]

    def close(self):
        pass


class Session:
    def __init__(self, files):
        self.files, self.calls = files, []

    def _r(self, m, url):
        self.calls.append((m, url))
        path = unquote(url.split("//", 1)[1].split("/", 1)[1])
        return Resp(200, self.files[path], {"ETag": '"x"'}) if path in self.files else Resp(404)

    def get(self, url, **k):
        return self._r("GET", url)

    def head(self, url, **k):
        return self._r("HEAD", url)


def test_http_get_atomique(tmp_path):
    s = Session({"b/embroidery_files/a b.pes": b"abc" * 10})
    t = HttpTransport("http://192.168.1.10/b", s)
    t.get("embroidery_files/a b.pes", tmp_path / "o" / "x.pes")
    assert (tmp_path / "o" / "x.pes").read_bytes() == b"abc" * 10
    assert not list((tmp_path / "o").glob("*.part"))
    assert s.calls[0][1].endswith("/a%20b.pes")
    assert t.etag("embroidery_files/a b.pes") == '"x"'
    assert {m for m, _ in s.calls} <= {"GET", "HEAD"}


def test_http_404_et_refus(tmp_path):
    t = HttpTransport("http://192.168.1.10/b", Session({}))
    with pytest.raises(NasUnavailable):
        t.get("nope", tmp_path / "x")
    assert not list(tmp_path.glob("x*"))
    for rel in ("../etc/passwd", "/abs", "a/../b"):
        with pytest.raises(NasAddressRefused):
            t.get(rel, tmp_path / "x")


class Rec(Session):
    def __init__(self, status=200):
        super().__init__({"b/x": b"abc"})
        self.status, self.kw = status, []

    def _r(self, m, url):
        r = super()._r(m, url)
        self.kw.append(url)
        return Resp(self.status, b"abc") if self.status != 200 else r


class Rec2(Rec):
    def get(self, url, **k):
        self.last = k
        return super().get(url, **k)


def test_bearer_et_trust_env(tmp_path):
    s = Rec2()
    HttpTransport("http://192.168.1.10/b", s, token="tok").get("x", tmp_path / "o")
    assert s.last["headers"] == {"Authorization": "Bearer tok"} and s.last["allow_redirects"] is False
    assert s.trust_env is False
    s2 = Rec2()
    HttpTransport("http://192.168.1.10/b", s2).get("x", tmp_path / "o2")
    assert s2.last["headers"] == {}


@pytest.mark.parametrize("status,exc,msg", [(401, NasDenied, "jeton"), (403, NasDenied, "jeton"),
                                            (429, NasUnavailable, "Limite atteinte"), (302, NasUnavailable, "Redirection refusée")])
def test_statuts_http(tmp_path, status, exc, msg):
    t = HttpTransport("http://192.168.1.10/b", Rec(status))
    for call in (lambda: t.get("x", tmp_path / "o"), lambda: t.etag("x")):
        with pytest.raises(exc, match=msg) as ei:
            call()
        assert isinstance(ei.value, NasUnavailable) and (type(ei.value) is NasDenied) == (exc is NasDenied)


@pytest.mark.parametrize("url", ["http://192.168.1.10/%53ynoToken", "http://192.168.1.10/%2577ebapi",
                                 "http://192.168.1.10/fbsharing/x", "http://192.168.1.10/a?b=c&_sid=1",
                                 "https://x.quickconnect.to/", "http://192.168.1.10/webman/index.cgi"])
def test_validate_motifs_encodes(url):
    with pytest.raises(NasAddressRefused):
        validate_url(url, has_token=True)


def test_validate_hote_public(monkeypatch):
    _dns(monkeypatch, "93.184.216.34")
    u = "https://broderie.example.synology.me/"
    assert validate_url(u, has_token=True) == u.rstrip("/")
    assert validate_url(u) == u.rstrip("/")                  # https public sans jeton : recherche publique
    for tok in (False, True):
        with pytest.raises(NasAddressRefused):               # http public toujours refusé
            validate_url("http://broderie.example.synology.me", has_token=tok)
    assert validate_url("http://100.64.0.10:8088", has_token=True) == "http://100.64.0.10:8088"
    assert validate_url("http://100.64.0.10:8088") == "http://100.64.0.10:8088"


def test_get_json(tmp_path):
    class S(Session):
        def get(self, url, **k):
            self.last = k
            return Resp(200, self.files["body"])
    s = S({"body": b'{"results": [1]}'})
    t = HttpTransport("https://x.ts.net", s)
    assert t.get_json("api/search", {"q": "a b"}) == {"results": [1]} and s.last["params"] == {"q": "a b"}
    with pytest.raises(NasUnavailable):
        t.get_json("api/search", {}, limit=3)                 # plafond de taille
    with pytest.raises(NasUnavailable, match="Limite atteinte"):
        HttpTransport("https://x.ts.net", Rec(429)).get_json("api/search", {})
    with pytest.raises(NasUnavailable):
        HttpTransport("https://x.ts.net", S({"body": b"pas du json"})).get_json("api/search", {})


def test_transport_for_jeton(monkeypatch):
    t = transport_for("http://100.64.0.10:8088", token="tok")
    assert t._headers == {"Authorization": "Bearer tok"}
    _dns(monkeypatch, "93.184.216.34")
    assert transport_for("https://pub.example.com")._headers == {}
    with pytest.raises(NasAddressRefused):
        transport_for("http://pub.example.com")


def test_mount_erreur_d_ecriture_locale(tmp_path):
    base = tmp_path / "vol"
    base.mkdir()
    (base / "f").write_bytes(b"x")
    (tmp_path / "o").write_bytes(b"fichier : mkdir impossible dessous")
    with pytest.raises(OSError) as ei:
        transport_for(str(base)).get("f", tmp_path / "o" / "d")
    assert not isinstance(ei.value, NasUnavailable)


def test_aucune_methode_d_ecriture():
    for cls in (HttpTransport, MountTransport):
        assert not [n for n in dir(cls) if any(w in n.lower() for w in ("put", "post", "delete", "write", "rename", "upload"))]


def test_mount(tmp_path):
    base = tmp_path / "vol"
    (base / "d").mkdir(parents=True)
    (base / "d" / "f.bin").write_bytes(b"hello")
    t = transport_for(str(base))
    assert isinstance(t, MountTransport)
    assert t.read_bytes("d/f.bin") == b"hello" and t.etag("d/f.bin").startswith("5-")
    with pytest.raises(NasUnavailable):
        t.get("d/absent", tmp_path / "o")
    with pytest.raises(source_guard.SourceWriteRefused):
        source_guard.assert_writable(base / "d" / "new.txt")


def test_write_atomic_concurrent_meme_dest(tmp_path):
    from core.nas.transport import _write_atomic
    errs = []
    def go():
        try:
            _write_atomic(iter([b"a" * 10] * 200), tmp_path / "x.pes", 2000, None, None, 0)
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errs and (tmp_path / "x.pes").stat().st_size == 2000 and not list(tmp_path.glob("*.part"))
