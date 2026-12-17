"""core.explore_detail : URL, cache, fetch, fusion, âge. Aucun accès réseau."""
from __future__ import annotations

import threading

import pytest

from core import explore, explore_detail as d
from tests.test_explore import FakeSession

URL = "https://shop.example/p/fleur"
PAGE = """<html><head><meta name="description" content="meta desc">
<script type="application/ld+json">{"@type":"Product","name":"Fleur","description":"  Jolie\\n fleur ",
"offers":{"price":"4.50","priceCurrency":"EUR"},"image":["/a.jpg","https://shop.example/b.jpg"],
"brand":{"name":"Atelier"},"category":"Fleurs",
"additionalProperty":[{"name":"Formats","value":"PES, DST"},{"name":"Taille","value":"10 x 8 cm"}]}</script></head>
<body><a href="/f/a.PES">a</a><a href="http://shop.example/f/b.dst">b</a><a href="https://evil.example/c.zip">c</a>
<a href="https://cdn.shop.example/d.zip#x">d</a><a href="/page.html">e</a></body></html>"""
R = explore.Result("custom:x", "k", "", URL, "")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    now = [1000.0]
    monkeypatch.setattr(d, "_clock", lambda: now[0])
    monkeypatch.setitem(explore._CUSTOM, "custom:x", ("x", "shop.example", "free"))       # hôte du site, jamais déduit de l'URL
    return now


def test_normalize_url():
    assert d.normalize_url("HTTPS://Shop.Example/p/x/?utm_source=a&id=2&fbclid=z&gclid=1#frag") == "https://shop.example/p/x?id=2"
    assert d.normalize_url("https://a.example/") == "https://a.example/"
    assert d.cache_path(URL + "/") == d.cache_path(URL + "?utm_x=1")


def test_fetch_parse_et_cache_frais(env):
    s = FakeSession({"/p/fleur": PAGE.encode()})
    r = d.fetch_detail(R, session=s)
    assert (r["ok"], r["title"], r["price"], r["formats"], r["dims"]) == (True, "Fleur", "4,50 €", ["pes", "dst"], "100x80")
    assert (r["description"], r["author"], r["category"]) == ("Jolie fleur", "Atelier", "Fleurs")
    assert r["images"] == ["https://shop.example/a.jpg", "https://shop.example/b.jpg"]
    assert r["files"] == ["https://shop.example/f/a.PES", "https://cdn.shop.example/d.zip"]   # ni http, ni autre hôte
    env[0] += 3600
    assert d.fetch_detail(R, session=FakeSession({})) == r and d.cached(URL) == (r, False)


def test_stale_refetch_et_force(env):
    s = FakeSession({"/p/fleur": PAGE.encode()})
    d.fetch_detail(R, session=s)
    env[0] += 25 * 3600
    assert d.cached(URL)[1] is True
    d.fetch_detail(R, session=s)
    d.fetch_detail(R, session=s)                    # frais : pas de requête
    assert len(s.calls) == 2
    d.fetch_detail(R, session=s, force=True)
    assert len(s.calls) == 3


def test_fallback_og_et_texte():
    page = ('<meta property="og:title" content="Rose"><meta property="og:image" content="https://shop.example/r.jpg">'
            '<meta name="description" content="Desc"><p>Taille 5 x 5 cm, PES</p>')
    r = d.fetch_detail(R, session=FakeSession({"/p/fleur": page.encode()}))
    assert (r["title"], r["description"], r["dims"], r["formats"], r["images"]) == \
        ("Rose", "Desc", "50x50", ["pes"], ["https://shop.example/r.jpg"])


def test_erreur_ttl_court(env):
    s = FakeSession({"/p/fleur": ConnectionError()})
    r = d.fetch_detail(R, session=s)
    assert r["ok"] is False and r["error"] and d.cached(URL)[1] is False
    env[0] += d.ERROR_TTL_S + 1
    assert d.cached(URL)[1] is True


def test_ok_precedent_conserve_sur_erreur(env):
    d.fetch_detail(R, session=FakeSession({"/p/fleur": PAGE.encode()}))
    env[0] += 25 * 3600
    r = d.fetch_detail(R, session=FakeSession({}))       # HTTP 404 -> erreur
    assert r["ok"] and r["title"] == "Fleur" and r["error"]
    old, stale = d.cached(URL)
    assert old["fetched_at"] == 1000.0 and old["error"] and stale is False        # pas de nouvel essai avant ERROR_TTL_S
    s = FakeSession({})
    assert d.fetch_detail(R, session=s)["title"] == "Fleur" and s.calls == []
    env[0] += d.ERROR_TTL_S + 1
    assert d.cached(URL)[1] is True


def test_hote_jamais_deduit_de_l_url():
    s = FakeSession({"evil.example": PAGE.encode()})
    r = d.fetch_detail(explore.Result("inconnu", "k", "", "https://evil.example/p", ""), session=s)
    assert r["ok"] is False and s.calls == []
    ok = d.fetch_detail(explore.Result("inconnu", "k", "", "https://evil.example/p", ""), session=s, host="evil.example", force=True)
    assert ok["ok"] and s.calls == ["https://evil.example/p"]


def test_cancel_sans_ecriture():
    ev = threading.Event()
    ev.set()
    assert d.fetch_detail(R, session=FakeSession({"/p/fleur": PAGE.encode()}), cancel=ev) == {}
    assert d.cached(URL) == (None, True)


def test_cache_corrompu():
    p = d.cache_path(URL)
    p.parent.mkdir(parents=True)
    p.write_text("{pas du json")
    assert d.cached(URL) == (None, True)


def test_merge():
    det = {"ok": True, "title": "X", "price": "4,50 €", "formats": ["pes"], "dims": "100x80", "description": "D",
           "images": ["u1", "u2"], "files": ["https://shop.example/f.pes"]}
    base = explore.Result("custom:x", "k", "Titre", URL, "t", images=("u1",), price="1 €")
    m = d.merge(base, det)
    assert (m.title, m.price, m.formats, m.dims, m.description) == ("Titre", "1 €", ("pes",), "100x80", "D")
    assert m.images == ("u1", "u2") and m.download_url == "https://shop.example/f.pes"
    assert d.merge(base, det, site_type="paid").download_url == ""
    assert d.merge(replace_dl(base), det).download_url == "https://old/x.pes"
    assert d.merge(base, {"ok": False, "error": "x"}) is base


def replace_dl(r):
    import dataclasses
    return dataclasses.replace(r, download_url="https://old/x.pes")


def test_age_text():
    assert d.age_text(1000, now=1030) == "à l'instant"
    assert d.age_text(1000, now=1000 + 5 * 60) == "il y a 5 min"
    assert d.age_text(1000, now=1000 + 3 * 3600) == "il y a 3 h"
    assert d.age_text(1000, now=1000 + 2 * 86400) == "il y a 2 j"


def test_merge_remplit_vignette_et_image_produit():
    base = explore.Result("custom:x", "k", "T", URL, "")
    assert d.merge(base, {"ok": True, "images": ["https://shop.example/i.jpg"]}).thumb_url == "https://shop.example/i.jpg"
    keep = explore.Result("custom:x", "k", "T", URL, "https://shop.example/t.jpg")
    assert d.merge(keep, {"ok": True, "images": ["https://shop.example/i.jpg"]}).thumb_url == "https://shop.example/t.jpg"
    page = '<body><img class="wp-post-image product-main" data-src="/img/p.jpg" src="data:x"></body>'
    assert d._parse(page, URL, "shop.example")["images"] == ["https://shop.example/img/p.jpg"]
    assert d._parse('<meta name="twitter:image" content="https://cdn.example/t.jpg">', URL, "shop.example")["images"] == ["https://cdn.example/t.jpg"]


PAGE_RICH = """<html><head><script type="application/ld+json">{"@type":"Product","name":"Rose","color":"Rouge, Vert",
"additionalProperty":[{"name":"Points","value":"5 200"},{"name":"Couleurs","value":"Bleu / Rouge"}]}</script></head><body>
<table><tr><th>Nombre de couleurs</th><td>4</td></tr><tr><td>Fils</td><td>Polyneon 40</td></tr></table>
<dl><dt>Cerceau</dt><dd>10 x 10</dd></dl>
<section class="related products"><a href="/p/fleur"><img src="/self.jpg"></a>
<a href="/p/tulipe"><img data-src="https://cdn.shop.example/t.jpg" alt="Tulipe"></a>
<a href="https://evil.example/p/x"><img src="https://evil.example/x.jpg"></a><a href="/p/texte">sans image</a>
<a href="/p/lys"><img src="/lys.jpg" title="Lys"></a></section></body></html>"""


def test_parse_couleurs_details_techniques_et_designs_similaires():
    r = d.fetch_detail(R, session=FakeSession({"/p/fleur": PAGE_RICH.encode()}))
    assert r["colors"] == ["Rouge", "Vert", "Bleu"]
    assert ["Points", "5 200"] in r["specs"] and ["Fils", "Polyneon 40"] in r["specs"] and ["Cerceau", "10 x 10"] in r["specs"]
    assert not any(k.lower().startswith("couleurs") for k, _v in r["specs"])
    assert r["related"] == [{"url": "https://shop.example/p/tulipe", "image": "https://cdn.shop.example/t.jpg", "title": "Tulipe"},
                            {"url": "https://shop.example/p/lys", "image": "https://shop.example/lys.jpg", "title": "Lys"}]
    r2 = d.fetch_detail(R, session=FakeSession({"/p/fleur": b"<p>rien</p>"}), force=True)
    assert r2["colors"] == [] and r2["specs"] == [] and r2["related"] == []
