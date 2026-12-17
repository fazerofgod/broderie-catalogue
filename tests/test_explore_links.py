"""core.explore_links : statuts de liens, repli HEAD→GET, hôtes, annulation (réseau simulé)."""
import threading

import pytest
import requests

from core import explore_links as L

H = "https://shop.example"
HTML = {"Content-Type": "text/html"}


class Resp:
    def __init__(self, url, status=200, body=b"", headers=None, history=0):
        self.url, self.status_code, self.body = url, status, body
        self.headers = headers or {}
        self.history = [object()] * history
        self.closed = False

    def iter_content(self, n):
        for i in range(0, len(self.body), n):
            yield self.body[i:i + n]

    def close(self):
        self.closed = True


class Sess:
    """head/get : dict url -> Resp | Exception (défaut : 404)."""

    def __init__(self, head=None, get=None):
        self.h, self.g, self.calls = head or {}, get or {}, []

    def _do(self, kind, table, url):
        self.calls.append((kind, url))
        v = table.get(url, Resp(url, 404))
        if isinstance(v, Exception):
            raise v
        return v

    def head(self, url, **kw):
        return self._do("head", self.h, url)

    def get(self, url, **kw):
        return self._do("get", self.g, url)


def cl(url, **kw):
    return L.classify(url, host="shop.example", **kw)


def test_ok():
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: Resp(u)})) == L.OK


def test_ok_html_reads_body_and_closes():
    u = f"{H}/p/1"
    g = Resp(u, body=b"<title>Super motif</title>", headers=HTML)
    s = Sess({u: Resp(u, headers=HTML)}, {u: g})
    assert cl(u, session=s) == L.OK and g.closed


def test_redirect():
    u = f"{H}/old"
    assert cl(u, session=Sess({u: Resp(f"{H}/new", history=1)})) == L.REDIRECT


def test_login():
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: Resp(f"{H}/connexion?next=1", history=1)})) == L.LOGIN


@pytest.mark.parametrize("body", [b"<title>Page introuvable</title>", b"<h1>Error 404</h1>"])
def test_soft404_body(body):
    u = f"{H}/p/1"
    s = Sess({u: Resp(u, headers=HTML)}, {u: Resp(u, body=body)})
    assert cl(u, session=s) == L.SOFT404


def test_soft404_back_to_root():
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: Resp(f"{H}/", history=1)})) == L.SOFT404


@pytest.mark.parametrize("code", [404, 410, 500])
def test_dead(code):
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: Resp(u, code)})) == L.DEAD


def test_connection_error_dead_timeout():
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: requests.ConnectionError()})) == L.DEAD
    assert cl(u, session=Sess({u: requests.Timeout()})) == L.TIMEOUT


@pytest.mark.parametrize("resp", [
    lambda u: Resp(u, 403), lambda u: Resp(u, 429),
    lambda u: Resp(u, 503, headers={"cf-ray": "x"}),
    lambda u: Resp(u, 200, headers={"cf-mitigated": "challenge"}),
])
def test_blocked(resp):
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: resp(u)})) == L.BLOCKED


def test_blocked_captcha_body():
    u = f"{H}/p/1"
    s = Sess({u: Resp(u, headers=HTML)}, {u: Resp(u, body=b"<script src=/challenge-platform/x>")})
    assert cl(u, session=s) == L.BLOCKED


def test_head_405_falls_back_to_get():
    u = f"{H}/p/1"
    s = Sess({u: Resp(u, 405)}, {u: Resp(u, body=b"<title>ok</title>")})
    assert cl(u, session=s) == L.OK and s.calls == [("head", u), ("get", u)]


def test_head_exception_falls_back_to_get():
    u = f"{H}/p/1"
    s = Sess({u: requests.exceptions.ChunkedEncodingError()}, {u: Resp(u)})
    assert cl(u, session=s) == L.OK and s.calls[-1][0] == "get"


def test_get_body_capped_64k():
    u = f"{H}/p/1"
    big = b"x" * 70_000 + b"captcha"            # au-delà du plafond : ignoré
    s = Sess({u: Resp(u, 405)}, {u: Resp(u, body=big)})
    assert cl(u, session=s) == L.OK


@pytest.mark.parametrize("url", ["http://shop.example/p", "https://other.example/p", "javascript:x"])
def test_refused_not_https_or_other_host(url):
    s = Sess()
    assert cl(url, session=s) == L.REFUSED and not s.calls


def test_subdomain_www_allowed():
    u = "https://www.shop.example/p"
    assert cl(u, session=Sess({u: Resp(u)})) == L.OK


def test_cross_host_redirect_refused():
    u = f"{H}/p/1"
    assert cl(u, session=Sess({u: Resp("https://evil.example/x", history=1)})) == L.REFUSED


def test_redirect_location_hors_site_refusee_sans_suivre():
    u = f"{H}/p/1"
    s = Sess({u: Resp(u, 302, headers={"Location": "https://evil.example/x"})})
    assert cl(u, session=s) == L.REFUSED and s.calls == [("head", u)]
    s = Sess({u: Resp(u, 302, headers={"Location": "https://127.0.0.1/x"})})
    assert cl(u, session=s) == L.REFUSED


def test_redirect_meme_site_suivie_a_la_main():
    u, v = f"{H}/p/1", f"{H}/p/2"
    s = Sess({u: Resp(u, 301, headers={"Location": "/p/2"}), v: Resp(v)})
    assert cl(u, session=s) == L.REDIRECT and [c[1] for c in s.calls] == [u, v]


def test_hote_prive_refuse():
    u = "https://127.0.0.1/p"
    assert L.classify(u, host="127.0.0.1", session=Sess({u: Resp(u)})) == L.REFUSED


def test_absolute():
    b = f"{H}/cat/"
    assert L.absolute(" /p/1#frag ", b) == f"{H}/p/1"
    assert L.absolute("x.html", b) == f"{H}/cat/x.html"
    for bad in ("", "javascript:void(0)", "data:text/html,x", "mailto:a@b.c", "tel:123",
                "ftp://shop.example/f", "http://shop.example/p", "#top"):
        assert L.absolute(bad, b) == "" or bad == "#top"
    assert L.absolute("#top", b) == b             # simple ancre : page elle-même


def test_verify_dedupe_and_limit():
    urls = [f"{H}/p/{i}" for i in range(12)]
    s = Sess({u: Resp(u) for u in urls})
    out = L.verify(urls + urls[:2], host="shop.example", session=s)
    assert set(out) == set(urls[:8]) and set(out.values()) == {L.OK}
    assert len(s.calls) == 8


def test_verify_cancel():
    ev = threading.Event()
    ev.set()
    s = Sess()
    assert L.verify([f"{H}/a", f"{H}/b"], host="shop.example", session=s, cancel=ev) == {}
    assert not s.calls


def test_verify_cancel_midway():
    ev = threading.Event()
    urls = [f"{H}/p/{i}" for i in range(6)]

    class S(Sess):
        def head(self, url, **kw):
            ev.set()
            return super().head(url, **kw)

    out = L.verify(urls, host="shop.example", session=S({u: Resp(u) for u in urls}), cancel=ev, workers=1)
    assert len(out) == 1


def test_label_covers_all_statuses():
    for st in (L.OK, L.REDIRECT, L.LOGIN, L.SOFT404, L.DEAD, L.BLOCKED, L.TIMEOUT, L.REFUSED):
        assert L.label(st) and L.label(st) != st
