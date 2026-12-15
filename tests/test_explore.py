"""core.explore : analyse des sources (fixtures), filtrage, entrelacement, téléchargement sûr. Aucun accès réseau."""
from __future__ import annotations

import io
import json
import math
import threading
import zipfile
from pathlib import Path

import pyembroidery
import pytest
import requests

from core import explore
from core.explore import ExploreError, Result

FIX = Path(__file__).parent / "fixtures" / "explore"


class FakeResp:
    def __init__(self, body: bytes, url: str, status: int = 200):
        self.content, self.url, self.status_code = body, url, status
        self.headers = {"Content-Length": str(len(body))}

    def iter_content(self, n):
        for i in range(0, len(self.content), n):
            yield self.content[i:i + n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSession:
    """routes : sous-chaîne d'URL -> octets | (octets, url finale) | Exception."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers=None, stream=False, timeout=None):
        self.calls.append(url)
        for frag, val in self.routes.items():
            if frag in url:
                if isinstance(val, Exception):
                    raise val
                body, final = val if isinstance(val, tuple) else (val, url)
                return FakeResp(body, final)
        return FakeResp(b"", url, 404)


def fx(name: str) -> bytes:
    return (FIX / name).read_bytes()


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def make_exp(path: Path) -> Path:
    pat = pyembroidery.EmbPattern()
    for c in (0xFF0000, 0x0000FF):
        pat.add_thread({"color": c})
    for b in range(2):
        if b:
            pat.add_command(pyembroidery.COLOR_CHANGE)
        for i in range(40):
            pat.add_stitch_absolute(pyembroidery.STITCH, 150 * math.cos(i / 5 + b), 150 * math.sin(i * 0.7 + b))
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))
    return path


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    explore._last_request.clear()


def test_parse_bunnycup():
    res = explore.parse_bunnycup(fx("bunnycup.html").decode())
    assert [r.title for r in res][:2] == ["Daisy Swirls", "Little Bunny"]
    r = res[1]
    assert r.key == "bunnycup:LittleBunny1" and r.download_url == "https://www.bunnycup.com/designs/free/LittleBunny1.zip"
    assert "&amp;" not in r.thumb_url and r.thumb_url.startswith("https://www.bunnycup.com/")


def test_parse_alice():
    res = explore.parse_alice(fx("alice.html").decode())
    assert len(res) == 2 and all(r.download_url == "" and r.thumb_url.startswith("https://") for r in res)
    assert res[0].key == "alice:7047" and res[0].title.startswith("Femme lys")


def test_parse_kara_keeps_free_only_and_unescapes():
    res = explore.parse_kara(json.loads(fx("kara.json")))
    assert [r.title for r in res] == ["Free Pumpkin & Ghost Design"] and res[0].download_url == ""


def test_parse_archive_and_iconify():
    a = explore.parse_archive(json.loads(fx("archive.json")))
    assert a[0].license == "CC BY 4.0" and a[1].license == "Licence : voir la page"
    assert a[0].thumb_url == "https://archive.org/services/img/thingiverse-rabbit-1"
    i = explore.parse_iconify(json.loads(fx("iconify.json")))
    assert i[0].kind == "image" and i[0].license == "Apache 2.0" and i[1].license == "Licence : voir la page"
    assert i[0].download_url == "https://api.iconify.design/mdi/rabbit.svg?height=256"


def test_query_filtering_and_empty_query():
    sess = FakeSession({"bunnycup.com/free-embroidery": fx("bunnycup.html")})
    allr, _ = explore.search("", sources=("bunnycup",), session=sess)
    assert len(allr) == 4
    hit, _ = explore.search("LITTLE bunny", sources=("bunnycup",), session=sess)
    assert [r.key for r in hit] == ["bunnycup:LittleBunny1"]
    assert explore.search("zzz", sources=("bunnycup",), session=sess)[0] == []
    assert sess.calls.count(explore.BUNNY_PAGE) == 1          # page en cache disque 24 h
    assert explore.search("", sources=("iconify",), session=sess)[0] == []


def test_interleave_limit_and_failing_source():
    sess = FakeSession({
        "bunnycup.com": fx("bunnycup.html"), "archive.org/advancedsearch": fx("archive.json"),
        "kreationsbykara": requests.ConnectionError("boom"), "api.iconify.design": fx("iconify.json")})
    res, errs = explore.search("rabbit", sources=("archive", "kara", "iconify", "bunnycup"), session=sess)
    assert [r.source for r in res] == ["archive", "iconify", "archive", "iconify"]
    assert len(errs) == 1 and "Kreations by Kara" in errs[0]
    assert len(explore.search("rabbit", sources=("archive", "iconify"), session=sess, limit=3)[0]) == 3


def test_kara_crawl_delay(monkeypatch):
    now, slept = [100.0], []
    monkeypatch.setattr(explore, "_clock", lambda: now[0])
    monkeypatch.setattr(explore, "_sleep", lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    sess = FakeSession({"kreationsbykara": fx("kara.json")})
    explore.search("a", sources=("kara",), session=sess)
    explore.search("b", sources=("kara",), session=sess)
    assert len(sess.calls) == 2 and slept == [pytest.approx(5.0)]


def _bunny(url="https://www.bunnycup.com/designs/free/x.zip") -> Result:
    return Result("bunnycup", "bunnycup:x", "X", explore.BUNNY_PAGE, "", url)


def test_fetch_extracts_safely_sorted_and_cached(tmp_path):
    z = make_zip({"a/b/x.pes": b"P", "x.exp": b"E", "../evil.exp": b"bad", "pic.jpg": b"J", "terms.doc": b"D"})
    sess = FakeSession({"x.zip": z})
    out = explore.fetch(_bunny(), tmp_path / "dl", session=sess)
    assert [p.name for p in out] == ["x.exp", "x.pes"]
    assert all(p.parent.parent == tmp_path / "dl" for p in out)
    assert not (tmp_path / "evil.exp").exists() and not (tmp_path / "dl" / "evil.exp").exists()
    assert explore.fetch(_bunny(), tmp_path / "dl", session=sess) == out and len(sess.calls) == 1


def test_fetch_refuses_untrusted_redirect_and_download_url_missing(tmp_path):
    sess = FakeSession({"x.zip": (b"zip", "https://evil.example.com/x.zip")})
    with pytest.raises(ExploreError):
        explore.fetch(_bunny(), tmp_path, session=sess)
    with pytest.raises(ExploreError):
        explore.fetch(_bunny("http://www.bunnycup.com/x.zip"), tmp_path, session=sess)
    with pytest.raises(ExploreError):
        explore.fetch(Result("kara", "kara:1", "t", "https://kreationsbykara.com/p/", ""), tmp_path, session=sess)


def test_fetch_size_cap_cancel_and_network_error(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "MAX_ZIP_BYTES", 100)
    with pytest.raises(ExploreError, match="volumineux"):
        explore.fetch(_bunny(), tmp_path, session=FakeSession({"x.zip": b"0" * 500}))
    monkeypatch.setattr(explore, "MAX_ZIP_BYTES", 10**6)
    ev = threading.Event(); ev.set()
    with pytest.raises(ExploreError):
        explore.fetch(_bunny(), tmp_path, session=FakeSession({"x.zip": b"0" * 500}), cancel=ev)
    with pytest.raises(ExploreError, match="Bunnycup"):
        explore.fetch(_bunny(), tmp_path, session=FakeSession({"x.zip": requests.Timeout()}))


def test_fetch_zip_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "MAX_ZIP_MEMBERS", 2)
    z = make_zip({"a.exp": b"1", "b.exp": b"2", "c.exp": b"3"})
    with pytest.raises(ExploreError):
        explore.fetch(_bunny(), tmp_path, session=FakeSession({"x.zip": z}))
    assert not any((tmp_path).rglob("*.exp"))


def test_fetch_archive_lazy_resolution_and_iconify(tmp_path):
    r = explore.parse_archive(json.loads(fx("archive.json")))[0]
    meta = json.dumps({"result": [{"name": "readme.txt"}, {"name": "sub/rabbit.zip"}]}).encode()
    sess = FakeSession({"/metadata/": meta,
                        "/download/thingiverse-rabbit-1/sub/rabbit.zip":
                            (make_zip({"r.dst": b"D"}), "https://ia800000.us.archive.org/1/rabbit.zip")})
    out = explore.fetch(r, tmp_path, session=sess)
    assert [p.name for p in out] == ["r.dst"] and sess.calls[0].endswith("/metadata/thingiverse-rabbit-1/files")
    svg = explore.parse_iconify(json.loads(fx("iconify.json")))[0]
    out = explore.fetch(svg, tmp_path, session=FakeSession({"mdi/rabbit.svg": b"<svg/>"}))
    assert out[0].suffix == ".svg" and out[0].read_bytes() == b"<svg/>"


def test_details(tmp_path):
    a, b = make_exp(tmp_path / "x_5x7.exp"), make_exp(tmp_path / "x_4x4.exp")
    (tmp_path / "x.pes").write_bytes(b"junk")
    d = explore.details([tmp_path / "x.pes", a, b])
    assert d["formats"] == ["EXP", "PES"] and d["sizes"] == [explore.tr("Taille d'origine"), "4x4", "5x7"]
    assert d["stitch_count"] > 0 and d["color_count"] == 2 and d["width_mm"] > 0


def test_details_sizes_with_original_and_suffixed(tmp_path):
    a, b = make_exp(tmp_path / "LittleBunny1.exp"), make_exp(tmp_path / "LittleBunny1_5x7.exp")
    assert explore.details([a, b])["sizes"] == [explore.tr("Taille d'origine"), "5x7"]
    assert explore.details([a])["sizes"] == []                       # une seule taille : rien à lister
    assert explore.details([b])["sizes"] == []


def test_big_image_url_strips_bunnycup_width():
    r = explore.Result("bunnycup", "bunnycup:a", "A", "p", "https://www.bunnycup.com/i/a.jpg?width=200")
    assert explore.big_image_url(r) == "https://www.bunnycup.com/i/a.jpg"
    k = explore.Result("kara", "kara:1", "K", "p", "https://x/y.jpg?w=3")
    assert explore.big_image_url(k) == "https://x/y.jpg?w=3"


def test_sites_normalize_defaults_and_custom():
    d = explore.normalize_sites([])
    assert [s["id"] for s in d] == list(explore.SOURCES) and all(s["enabled"] for s in d)
    cid = explore.custom_id("Mon site", "https://x.test/?q={q}")
    raw = [{"id": "kara", "enabled": False}, {"id": cid, "name": "Mon site", "url": "https://x.test/?q={q}"},
           {"id": "custom:bad", "name": "Mauvais", "url": "http://x.test/?q={q}"}, {"id": "custom:nq", "name": "A", "url": "https://x"}]
    out = explore.normalize_sites(raw)
    assert [s["id"] for s in out][:2] == ["kara", cid] and not out[0]["enabled"] and len(out) == len(explore.SOURCES) + 1


def test_search_with_sites_disabled_builtin_and_custom_link():
    cid = explore.custom_id("Mon site", "https://x.test/?q={q}")
    sites = [{"id": s, "enabled": s == "bunnycup"} for s in explore.SOURCES] + [
        {"id": cid, "name": "Mon site", "url": "https://x.test/?q={q}", "enabled": True}]
    sess = FakeSession({"bunnycup.com/free-embroidery": fx("bunnycup.html")})
    res, errs = explore.search("little bunny", sites=sites, session=sess)
    assert errs == [] and [r.source for r in res] == ["bunnycup", cid]
    assert res[1].page_url == "https://x.test/?q=little%20bunny" and res[1].kind == "link" and res[1].download_url == ""
    assert [c for c in sess.calls if "bunnycup" not in c] == []
