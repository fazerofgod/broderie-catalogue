"""core.explore : analyse des sources (fixtures), filtrage, entrelacement, téléchargement sûr. Aucun accès réseau."""
from __future__ import annotations

import io
import json
import math
import threading
import time
import zipfile
from pathlib import Path

import pyembroidery
import pytest
import requests

from core import explore, explore_titles
from core.explore import ExploreError, Result

FIX = Path(__file__).parent / "fixtures" / "explore"


class FakeResp:
    def __init__(self, body: bytes, url: str, status: int = 200):
        self.content, self.url, self.status_code = body, url, status
        self.headers = {"Content-Length": str(len(body))}

    def close(self):
        pass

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

    def get(self, url, headers=None, stream=False, timeout=None, allow_redirects=True):
        assert allow_redirects is False                 # les redirections se suivent à la main (hôte validé à chaque saut)
        self.calls.append(url)
        for frag, val in self.routes.items():
            if frag in url:
                if isinstance(val, Exception):
                    raise val
                body, final = val if isinstance(val, tuple) else (val, url)
                if final != url:                        # (octets, url finale) : redirection 302 vers `final`
                    resp = FakeResp(b"", url, 302)
                    resp.headers["Location"] = final
                    self.routes = {**self.routes, final: body}
                    return resp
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
    assert [r.title for r in res] == ["Pumpkin & Ghost"] and res[0].download_url == ""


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


def test_arrival_order_limit_per_site_and_failing_source():
    sess = FakeSession({
        "bunnycup.com": fx("bunnycup.html"), "archive.org/advancedsearch": fx("archive.json"),
        "kreationsbykara": requests.ConnectionError("boom"), "api.iconify.design": fx("iconify.json")})
    res, errs = explore.search("rabbit", sources=("archive", "kara", "iconify", "bunnycup"), session=sess)
    order = [r.source for r in res]
    assert sorted(set(order)) == ["archive", "iconify"] and order == sorted(order, key=order.index)   # par site, sans entrelacement
    assert len(errs) == 1 and "Kreations by Kara" in errs[0]
    lim = explore.search("rabbit", sources=("archive", "iconify"), session=sess, limit=1)[0]
    assert len(lim) == 2 and {r.source for r in lim} == {"archive", "iconify"}      # limit : par site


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


def test_fetch_zip_same_name_variants_all_kept(tmp_path):
    z = make_zip({"4x4/rose.pes": b"A", "5x7/rose.pes": b"B", "rose.exp": b"E", "x/rose.exp": b"F"})
    out = explore.fetch(_bunny(), tmp_path / "dl", session=FakeSession({"x.zip": z}))
    got = {p.name: p.read_bytes() for p in out}
    assert got == {"rose.pes": b"A", "5x7_rose.pes": b"B", "rose.exp": b"E", "x_rose.exp": b"F"}


def test_fetch_interrupted_extraction_leaves_no_partial_cache(tmp_path, monkeypatch):
    class Crash(BaseException):                     # arrêt brutal : ni OSError ni ExploreError
        pass
    real, calls = explore._write_atomic, []

    def crash_second(dest, data):
        calls.append(dest)
        if len(calls) == 2:
            raise Crash
        real(dest, data)
    z = make_zip({"a.exp": b"1", "b.exp": b"2"})
    sess = FakeSession({"x.zip": z})
    monkeypatch.setattr(explore, "_write_atomic", crash_second)
    with pytest.raises(Crash):
        explore.fetch(_bunny(), tmp_path / "dl", session=sess)
    assert list((tmp_path / "dl").iterdir()) == []            # ni cache partiel ni dossier de travail
    monkeypatch.setattr(explore, "_write_atomic", real)
    assert [p.name for p in explore.fetch(_bunny(), tmp_path / "dl", session=sess)] == ["a.exp", "b.exp"]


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


CUSTOM_PAGE = (b'<a href="/motif/lapin"><img src="/img/lapin.jpg" alt="Lapin brod\xc3\xa9"></a>'
               b'<a href="/motif/lapin"><img src="/img/lapin.jpg" alt="doublon"></a>'
               b'<a href="https://autre.test/x"><img src="/img/x.jpg" alt="hors site"></a>'
               b'<a href="/"><img src="/img/logo.png" alt="logo"></a>')


def _sites(cid):
    return [{"id": s, "enabled": s == "bunnycup"} for s in explore.SOURCES] + [
        {"id": cid, "name": "Mon site", "url": "https://x.test/?q={q}", "enabled": True}]


def test_search_custom_site_is_fetched_and_parsed():
    cid = explore.custom_id("Mon site", "https://x.test/?q={q}")
    sess = FakeSession({"bunnycup.com/free-embroidery": fx("bunnycup.html"), "x.test/?q=little%20bunny": CUSTOM_PAGE})
    res, errs = explore.search("little bunny", sites=_sites(cid), session=sess)
    assert errs == [] and {r.source for r in res} == {"bunnycup", cid}
    assert any(c.startswith("https://x.test/?q=little%20bunny") for c in sess.calls)      # le site perso est bien interrogé
    r = next(x for x in res if x.source == cid)
    assert (r.title, r.page_url, r.thumb_url, r.kind) == ("Lapin brod\u00e9", "https://x.test/motif/lapin",
                                                         "https://x.test/img/lapin.jpg", "design")
    assert explore.source_names()[cid] == "Mon site" and not explore.can_download(r)


def test_search_custom_site_unreadable_falls_back_to_link():
    cid = explore.custom_id("Mon site", "https://x.test/?q={q}")
    sess = FakeSession({"bunnycup.com/free-embroidery": fx("bunnycup.html"), "x.test/": b"<html>JS only</html>"})
    res, errs, links = explore.search("little bunny", sites=_sites(cid), session=sess, with_links=True)
    assert errs == [] and {r.source for r in res} == {"bunnycup"} and all(r.kind != "link" for r in res)
    assert [(e.site_id, e.link_url) for e in links] == [(cid, "https://x.test/?q=little%20bunny")]


# --- chaîne méthode -> JSON-LD -> générique -> lien, téléchargement des sites perso ----------------
def _fake_extract(monkeypatch, applied, jsonld):
    import sys
    import types
    m = types.ModuleType("core.explore_extract")
    m.apply = lambda rule, page, base, source, **kw: applied
    m.parse_jsonld = lambda page, base, source: jsonld
    m.MIN_AUTO = 3
    m.detect = lambda page, base: [{"kind": "jsonld"}] if jsonld else []
    m.first_match = lambda rules, page, base, source, **kw: (rules[0], jsonld) if rules else (None, [])
    monkeypatch.setitem(sys.modules, "core.explore_extract", m)
    monkeypatch.setattr("core.explore_extract", m, raising=False)


def _chain_site(mid="m:1"):
    return {"id": explore.custom_id("Mon site", "https://x.test/?q={q}"), "name": "Mon site",
            "url": "https://x.test/?q={q}", "enabled": True, "type": "free", "method_id": mid}


def _chain(methods, sess=None):
    s = _chain_site()
    sites = [{"id": x, "enabled": False} for x in explore.SOURCES] + [s]
    return explore.search("lapin", sites=sites, methods=methods,
                          session=sess or FakeSession({"x.test/": CUSTOM_PAGE}))[0]


def _res(tag):
    return Result(_chain_site()["id"], f"k:{tag}", tag, "https://x.test/p", "")


def test_chain_method_then_jsonld_then_generic_then_link(monkeypatch):
    methods = {"m:1": {"fingerprint": "1", "rule": {"kind": "jsonld"}, "created_at": ""}}
    _fake_extract(monkeypatch, [_res("methode")], [_res("jsonld")])
    assert [r.title for r in _chain(methods)] == ["methode"]
    _fake_extract(monkeypatch, [], [_res("jsonld")])
    assert [r.title for r in _chain(methods)] == ["jsonld"]
    assert [r.title for r in _chain({})] == ["jsonld"]                      # méthode inconnue : JSON-LD
    _fake_extract(monkeypatch, [], [])
    assert [r.title for r in _chain(methods)] == ["Lapin brodé"]       # générique
    assert _chain(methods, FakeSession({"x.test/": b"<html>JS</html>"})) == []          # pas de carte lien


def test_chain_skips_extract_when_module_missing(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "core.explore_extract", None)           # import -> ImportError
    assert [r.title for r in _chain({"m:1": {"rule": {"kind": "jsonld"}}})] == ["Lapin brodé"]


def test_custom_download_free_only_same_host(monkeypatch):
    s = _chain_site()
    explore.register_sites([s])
    def r(url="https://x.test/f/a.zip"):
        return Result(s["id"], "k:1", "A", "https://x.test/p", "", url)
    assert explore.can_download(r()) and explore.can_download(r("https://cdn.x.test/a.pes"))
    assert not explore.can_download(r("https://autre.test/a.zip")) and not explore.can_download(r("https://x.test/a.html"))
    assert not explore.can_download(r("http://x.test/a.zip"))
    explore.register_sites([{**s, "type": "paid"}])
    assert not explore.can_download(r())
    explore.register_sites([s])
    out = explore.fetch(r(), session=FakeSession({"a.zip": make_zip({"m.exp": b"EXP"})}))
    assert [p.name for p in out] == ["m.exp"]
    with pytest.raises(ExploreError):
        explore.fetch(r("https://autre.test/a.zip"), session=FakeSession({"a.zip": b"x"}))


def test_trusted_host_override_and_result_roundtrip():
    assert explore._trusted("https://new.test/x", "custom:zz", "new.test") and not explore._trusted("https://new.test/x", "custom:zz")
    r = Result("kara", "k", "T", "https://x/", "", price="4 €", formats=("PES", "DST"), dims="100x50", description="d")
    assert explore.result_from_dict(explore.result_to_dict(r)) == r


# --- garde-fous réseau (SSRF, redirections) --------------------------------------------------------------
@pytest.mark.parametrize("h", ["localhost", "a.localhost", "nas.local", "db.internal", "127.0.0.1", "10.0.0.1", "192.168.1.5",
                               "169.254.169.254", "::1", "224.0.0.1", "0.0.0.0", "127.1", "2130706433", "", None,
                               "64:ff9b::7f00:1", "::ffff:127.0.0.1", "fec0::1"])
def test_public_host_refuse(h):
    assert not explore._public_host(h)


def test_public_host_accepte():
    assert explore._public_host("shop.example") and explore._public_host("8.8.8.8")


def test_sites_perso_prives_ignores_et_trusted_exige_public():
    raw = [{"id": "custom:a", "name": "A", "url": "https://192.168.0.2/?q={q}"},
           {"id": "custom:b", "name": "B", "url": "https://localhost/?q={q}"}]
    assert len(explore.normalize_sites(raw)) == len(explore.SOURCES)
    assert not explore._trusted("https://127.0.0.1/x", "probe", host="127.0.0.1")
    assert explore._trusted("https://x.test/x", "probe", host="x.test")


def test_redirection_suivie_a_la_main_hote_valide_a_chaque_saut():
    sess = FakeSession({"/a": (b"zip", "https://www.bunnycup.com/b")})
    assert explore._get(sess, "https://www.bunnycup.com/a", "bunnycup", max_bytes=100) == b"zip"
    assert sess.calls == ["https://www.bunnycup.com/a", "https://www.bunnycup.com/b"]
    bad = FakeSession({"/a": (b"zip", "https://127.0.0.1/b")})
    with pytest.raises(ExploreError):
        explore._get(bad, "https://www.bunnycup.com/a", "bunnycup", max_bytes=100)
    assert bad.calls == ["https://www.bunnycup.com/a"]          # jamais suivie


def test_redirections_trop_nombreuses():
    class Loop:
        def get(self, url, **kw):
            r = FakeResp(b"", url, 302)
            r.headers["Location"] = "https://www.bunnycup.com/n"
            return r
    with pytest.raises(ExploreError):
        explore._get(Loop(), "https://www.bunnycup.com/a", "bunnycup", max_bytes=100)


def test_site_host_et_save_sites():
    class S(dict):
        def set(self, k, v):
            self[k] = v
    cid = explore.custom_id("Mon site", "https://x.test/?q={q}")
    st = S()
    out = explore.save_sites(st, [{"id": cid, "name": "Mon site", "url": "https://x.test/?q={q}"}])
    assert st[explore.KEY_SITES] == out and explore.site_host(cid) == "x.test" and explore.site_host("kara") == "kreationsbykara.com"
    explore.save_sites(st, [])
    assert explore.site_host(cid) == ""


@pytest.mark.parametrize("raw, want", [
    ("Free Rose Embroidery Design File | MonSite", "Rose"),
    ("Recherche : Fleur de lys - Motif de broderie machine PES", "Fleur de lys"),
    ("Motif de broderie machine Femme lys gratuit", "Femme lys"),
    ("Instant Download Chat DST – Site", "Chat"),
    ("Téléchargement Éléphant brodé", "Éléphant brodé"),
    ("Freedom Filet Designer", "Freedom Filet Designer"),          # limites de mots
    ("Free Design File", "Free Design File"),                       # tout est parasite : original
    ("Cute Cat Embroidery Design #12345 - 4x4 5x7\" (3 sizes) | Shop", "Cute Cat"),
    ("ROSE BLEUE MACHINE EMBROIDERY DESIGN ABC-1234", "Rose Bleue"),
    ("Item 55 Lapin Digital Download 10x10 cm 🌸 $4.99", "Lapin"),
    ("Mon Chat — Broderie machine 100 x 150 mm | Boutique", "Mon Chat"),
    ("Rose [PES DST JEF] Instant Download!!", "Rose"),
    ("Papillon (Rouge) – Atelier :: Shop", "Papillon (Rouge)"),       # parenthèse utile conservée
    ("Fleur   de   lys  ,,  3 Sizes", "Fleur de lys"),
    ("Embroidery Design | Licorne Magique | Site", "Licorne Magique"),    # premier segment non parasite
    ("Un titre vraiment très long qui n'en finit plus de s'étirer sans aucune raison valable ici", "Un titre vraiment très long qui n'en finit plus de s'étirer"),
    ("Results for lapin", "lapin"),                                  # « results » : parasite, « for » : mot-outil orphelin
    ("Résultats de recherche pour : lapin", "lapin"),
    ("Fichier de broderie gratuit - Lapin", "Lapin"),               # premier segment réduit à « de » : on passe au suivant
    ("Dessin de Lapin", "Lapin"),
    ("Dessins de broderie de Lapin", "Lapin"),
    ("Free Standing Lace Snowflake", "Free Standing Lace Snowflake"),     # technique de broderie : protégée
    ("FSL Free Standing Lace Angel - Free Design", "FSL Free Standing Lace Angel"),
    ("Le Petit Prince", "Le Petit Prince"),                         # mot-outil légitime sans parasite : intact
    ("Free Design - Snowman for free", "Snowman"),
])
def test_clean_title(raw, want):
    assert explore_titles.clean_title(raw) == want


def test_builtin_info_copie_dans_formats():
    assert explore.parse_iconify({"icons": ["mdi:rose"], "collections": {}})[0].formats == ("SVG",)
    page = '<a href="/designs/free/Lapin.zip"><img src="/a.jpg"><h3>Lapin</h3></a>'
    assert explore.parse_bunnycup(page)[0].formats == ("ZIP",)


def test_search_site_bloque_donne_lien_navigateur(monkeypatch):
    s = _chain_site()
    def boom(*a, **k):
        raise explore.Blocked("x")
    monkeypatch.setattr(explore, "_search_custom", boom)
    monkeypatch.setattr(explore, "_search_source", lambda *a, **k: [])
    out, errors, links = explore.search("lapin", sites=[s], session=object(), with_links=True)
    assert errors == [] and out == [] and [e.link_url for e in links] == [s["url"].replace("{q}", "lapin")]


def test_thumbnail_accepte_un_cdn_public_mais_pas_une_adresse_privee():
    sess = FakeSession({"img.jpg": b"JPG"})
    assert explore.thumbnail("https://cdn.shopify.com/img.jpg", "bunnycup", session=sess) == b"JPG"
    for bad in ("http://cdn.shopify.com/img.jpg", "https://127.0.0.1/img.jpg", "https://intra.local/img.jpg"):
        with pytest.raises(ExploreError):
            explore.thumbnail(bad, "bunnycup", session=sess)


# --- recherche en flux, curl_cffi ----------------------------------------------------------------------


def _fake_sources(monkeypatch, fn):
    monkeypatch.setattr(explore, "_search_source", lambda src, q, sess, cancel, limit: fn(src, cancel))


def _rs(src, n=1):
    return [Result(src, f"{src}:{i}", f"{src} {i}", f"https://x.test/{src}/{i}", "") for i in range(n)]


def test_stream_fast_site_delivered_before_slow_site_finishes(monkeypatch):
    release, order = threading.Event(), []

    def fn(src, cancel):
        if src == "archive":
            assert release.wait(5)
        return _rs(src)
    _fake_sources(monkeypatch, fn)

    def on_source(ev):
        order.append(ev.site_id)
        if ev.site_id == "iconify":
            release.set()                       # le lent n'est libéré qu'après l'arrivée du rapide
    res, errs = explore.search("a", sources=("archive", "iconify"), on_source=on_source)
    assert order == ["iconify", "archive"] and [r.source for r in res] == ["iconify", "archive"] and errs == []


def test_stream_site_timeout_becomes_error_event(monkeypatch):
    def fn(src, cancel):
        raise ExploreError("Iconify : site injoignable (Timeout).") if src == "iconify" else requests.Timeout()
    _fake_sources(monkeypatch, fn)
    evs = []
    res, errs = explore.search("a", sources=("archive", "iconify"), on_source=evs.append)
    assert res == [] and len(errs) == 2 and all(e.error and not e.results for e in evs)


def test_stream_browser_pending_event_and_via_browser(monkeypatch):
    cid = explore.custom_id("Mon site", "https://x.test/?q={q}")
    monkeypatch.setattr(explore, "browser_fetch", lambda url, cancel=None, render=False: "<html>vide</html>")
    monkeypatch.setattr(explore, "_BROWSER_HOSTS", {"x.test"})
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    evs = []
    res, errs, links = explore.search("lapin", sites=[{**s, "enabled": s["id"] == cid} for s in _sites(cid)], session=FakeSession({}),
                                      on_source=evs.append, with_links=True)
    assert [(e.site_id, e.pending) for e in evs][0] == (cid, True) and evs[0].via_browser and evs[0].results == []
    assert evs[-1].pending is False and evs[-1].via_browser and evs[-1].link_url == "https://x.test/?q=lapin"
    assert [e.site_id for e in links] == [cid]


def test_stream_cancel_stops_waiting_for_slow_site(monkeypatch):
    cancel, started, release = threading.Event(), threading.Event(), threading.Event()

    def fn(src, c):
        if src == "archive":
            started.set()
            release.wait(10)
        return _rs(src)
    _fake_sources(monkeypatch, fn)
    threading.Timer(0.2, cancel.set).start()
    t0 = time.monotonic()
    try:
        res, _ = explore.search("a", sources=("archive", "iconify"), cancel=cancel)
    finally:
        release.set()
    assert time.monotonic() - t0 < 3 and started.is_set() and [r.source for r in res] == ["iconify"]


def test_new_session_prefers_curl_cffi_then_falls_back(monkeypatch):
    pytest.importorskip("curl_cffi")
    s = explore._new_session()
    assert explore.is_cffi(s) and explore._headers(s, {"Referer": "r"}) == {
        "Accept-Language": explore.BROWSER_HEADERS["Accept-Language"], "Referer": "r"}
    monkeypatch.setattr(explore, "_cffi", None)
    s = explore._new_session()
    assert isinstance(s, requests.Session) and not explore.is_cffi(s) and explore._headers(s)["User-Agent"] == explore.USER_AGENT


def test_get_works_with_curl_cffi_like_session(monkeypatch):
    pytest.importorskip("curl_cffi")
    monkeypatch.setattr(explore, "_resolve", lambda h: ["93.184.216.34"])    # IP publique : pas de DNS réel en test
    sent = []

    class Headers(dict):                        # insensible à la casse comme curl_cffi.Headers
        def get(self, k, d=None):
            return next((v for kk, v in self.items() if kk.lower() == k.lower()), d)

    class CResp(FakeResp):
        def __init__(self, body, url, status=200, **h):
            super().__init__(body, url, status)
            self.headers = Headers({"content-length": str(len(body)), **h})

        __enter__ = None                        # curl_cffi.Response n'est pas un gestionnaire de contexte

    class CSession(explore._cffi.Session):
        def __init__(self):
            self.curl_options = {}              # lu par l'épinglage d'IP (`_pinned`)

        def get(self, url, headers=None, stream=False, timeout=None, allow_redirects=True):
            sent.append((url, headers, timeout))
            if url.endswith("/a"):
                return CResp(b"", url, 302, Location="https://www.bunnycup.com/b")
            return CResp(b"<html>ok</html>", url)
    out = explore._get(CSession(), "https://www.bunnycup.com/a", "bunnycup", max_bytes=1000)
    assert out == b"<html>ok</html>" and len(sent) == 2
    assert "User-Agent" not in sent[0][1] and sent[0][1]["Accept-Language"] and sent[0][2] == explore.TIMEOUT == 5

    class Boom(CSession):
        def get(self, *a, **k):
            raise explore._cffi.exceptions.Timeout("t")
    with pytest.raises(ExploreError, match="injoignable"):
        explore._get(Boom(), "https://www.bunnycup.com/a", "bunnycup", max_bytes=10)


def test_thumbnail_sans_politesse_cache_disque_et_session_par_fil(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    waits = []
    monkeypatch.setattr(explore, "_sleep", waits.append)
    monkeypatch.setitem(explore._CUSTOM, "custom:x", ("x", "shop.example", "free"))     # hôte à politesse (1 s)
    sess = FakeSession({"img.jpg": b"JPG"})
    url = "https://shop.example/img.jpg"
    for i in range(3):
        explore.thumbnail(url + f"?{i}", "custom:x", session=sess)
    assert waits == [] and len(sess.calls) == 3                        # images : jamais de délai
    explore._throttle("https://shop.example/page")
    explore._throttle("https://shop.example/page2")
    assert len(waits) == 1 and waits[0] == pytest.approx(explore.CUSTOM_DELAY, abs=0.1)     # les pages, elles, restent espacées
    sess2 = FakeSession({})
    assert explore.thumbnail(url + "?1", "custom:x", session=sess2) == b"JPG" and sess2.calls == []     # servie par le disque
    made = []
    monkeypatch.setattr(explore, "_new_session", lambda: made.append(1) or FakeSession({"z.jpg": b"Z"}))
    explore.thumbnail("https://shop.example/z.jpg", "custom:x")
    explore.thumbnail("https://shop.example/y.jpg?z.jpg", "custom:x")
    assert len(made) == 1                                               # une session gardée pour le fil (connexions persistantes)


def test_thumbnail_cache_disque_plafonne_lru(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(explore, "THUMB_CACHE_MAX", 1000)
    d = explore._thumb_dir()
    d.mkdir(parents=True)
    import os
    for i in range(6):
        f = d / f"f{i}"
        f.write_bytes(b"x" * 400)
        os.utime(f, (1000 + i, 1000 + i))
    explore._thumb_evict()
    assert sorted(p.name for p in d.iterdir()) == ["f4", "f5"]          # les plus anciens partent d'abord, jusqu'à 80 % du plafond


def test_thumbnail_https_public_verifie_meme_avec_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    f = explore._thumb_file("http://cdn.shopify.com/a.jpg")
    f.parent.mkdir(parents=True)
    f.write_bytes(b"CACHE")
    with pytest.raises(ExploreError):
        explore.thumbnail("http://cdn.shopify.com/a.jpg", "bunnycup", session=FakeSession({}))


def test_get_refuse_un_nom_resolu_vers_une_ip_privee(monkeypatch):
    monkeypatch.setattr(explore, "_resolve", lambda h: ["127.0.0.1"])      # ex. 127.0.0.1.nip.io
    class S:
        def get(self, *a, **k): raise AssertionError("aucune requête ne doit partir")
    with pytest.raises(ExploreError):
        explore._get(S(), "https://127.0.0.1.nip.io/a.png", "x", max_bytes=10, any_public=True, throttle=False)


def test_get_content_length_illisible_et_fetch_sans_chemin_absolu(tmp_path, monkeypatch):
    class R:
        status_code = 200; headers = {"Content-Length": "abc"}
        def close(self): pass
        def iter_content(self, n): yield b"x"
    class S:
        def get(self, *a, **k): return R()
    assert explore._get(S(), "https://example.com/a.png", "x", max_bytes=1000, any_public=True, throttle=False) == b"x"
    cible = tmp_path / "pwn" / "evil.dst"
    cible.parent.mkdir()
    monkeypatch.setattr(explore, "_get", lambda *a, **k: b"PAYLOAD")
    r = explore.Result("bunnycup", "bunnycup:x", "t", "https://bunnycup.com/p", "", "https://bunnycup.com/dl/" + str(cible).replace("/", "%2F"))
    try:
        explore.fetch(r, tmp_path / "cache")
    except Exception:
        pass
    assert not cible.exists()


# --- DNS rebinding : contrôle à la connexion ------------------------------------------------------------
def _rebinding_session(monkeypatch, answers):
    """Vraie session `requests` (adaptateur de l'Explorer) ; `_resolve` renvoie `answers` appel après appel."""
    monkeypatch.setattr(explore, "_cffi", None)
    seq = iter(answers)
    monkeypatch.setattr(explore, "_resolve", lambda h: next(seq))
    return explore._new_session()


def test_rebinding_refuse_a_la_connexion(monkeypatch):
    s = _rebinding_session(monkeypatch, [["127.0.0.1"]])          # le pré-contrôle (public) a déjà eu lieu ailleurs
    with pytest.raises(ExploreError):
        s.get("http://rebind.example.com:9/", timeout=2)


def test_connexion_epinglee_sur_l_ip_verifiee(monkeypatch):
    import http.server, threading
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        s = _rebinding_session(monkeypatch, [["127.0.0.1"]])
        monkeypatch.setattr(explore, "_public_host", lambda h: True)   # boucle locale tenue pour publique, ce test seul
        assert s.get(f"http://rebind.example.com:{srv.server_port}/", timeout=2).content == b"ok"
    finally:
        srv.shutdown()


# --- DNS rebinding : chemin curl_cffi (production) -----------------------------------------------------
def _cffi_get(monkeypatch, answers, port):
    pytest.importorskip("curl_cffi")
    seq = iter(answers)
    monkeypatch.setattr(explore, "_resolve", lambda h: next(seq))
    monkeypatch.setattr(explore, "_trusted", lambda *a: True)               # http local : seul le contrôle d'IP est testé
    sess = explore._new_session()
    assert explore.is_cffi(sess)
    return sess, lambda: explore._get(sess, f"http://pin.invalid:{port}/", "x", max_bytes=100, throttle=False)


def _loopback_server():
    import http.server, threading
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_cffi_connexion_epinglee_sans_nouvelle_resolution(monkeypatch):
    srv = _loopback_server()
    try:                                    # « pin.invalid » n'existe pas en DNS : seule l'IP épinglée peut aboutir
        sess, get = _cffi_get(monkeypatch, [["127.0.0.1"]] * 2, srv.server_port)
        monkeypatch.setattr(explore, "_public_host", lambda h: True)        # boucle locale tenue pour publique, ce test seul
        assert get() == b"ok"
        assert not sess.curl_options                                        # l'épinglage ne fuit pas vers les requêtes suivantes
    finally:
        srv.shutdown()


def test_cffi_rebinding_refuse_au_second_controle(monkeypatch):
    sess, get = _cffi_get(monkeypatch, [["93.184.216.34"], ["127.0.0.1"]], 9)
    with pytest.raises(ExploreError):
        get()



def test_cffi_dns_en_panne_donne_site_injoignable(monkeypatch):
    pytest.importorskip("curl_cffi")
    from curl_cffi import requests as cr
    monkeypatch.setattr(explore, "_resolve", lambda host: [])
    with pytest.raises(explore.NET_ERRORS) as exc:       # erreur réseau : `_get` la traduit en « site injoignable »
        with explore._pinned(cr.Session(), "https://exemple.fr/x"):
            pass
    assert not isinstance(exc.value, explore.ExploreError)


def test_resolve_dedoublonne(monkeypatch):
    monkeypatch.setattr(explore.socket, "getaddrinfo", lambda h, p, **kw: [(2, 1, 6, "", ("1.2.3.4", 0)), (2, 2, 17, "", ("1.2.3.4", 0)), (2, 1, 6, "", ("5.6.7.8", 0))])
    assert explore._resolve("x.fr") == ["1.2.3.4", "5.6.7.8"]


def test_requests_resolution_vide_est_une_erreur_reseau(monkeypatch):
    s = _rebinding_session(monkeypatch, [[]])
    with pytest.raises(requests.ConnectionError):
        s.get("http://rebind.example.com:9/", timeout=2)


def test_liens_et_listes_passent_par_pinned(monkeypatch):
    """Comportemental : toute requête réseau des liens/listes doit partir sous `_pinned`, quel que soit son nom d'appel."""
    import contextlib
    from core import explore_links, explore_lists
    state = {"in": False, "calls": []}

    @contextlib.contextmanager
    def pinned(sess, u):
        state["in"] = True
        try:
            yield
        finally:
            state["in"] = False

    class Resp:
        def __init__(self, u, code): self.url, self.status_code = u, code
        headers = {"Content-Type": "text/html"}; history = []
        def close(self): pass
        def iter_content(self, n): return iter([b"<html>ok</html>"])

    class Sess:                              # n'importe quelle méthode (get, head, request, post…) passe par ici
        def __init__(self, head_code): self.head_code = head_code
        def __getattr__(self, name):
            def call(u, *a, **kw):
                assert state["in"], f"sess.{name}({u}) hors épinglage"
                state["calls"].append(name)
                return Resp(u, self.head_code if name == "head" else 200)
            return call

    monkeypatch.setattr(explore, "_pinned", pinned)
    monkeypatch.setattr(explore, "_throttle", lambda u: None)
    explore_links.classify("https://a.fr/1", host="a.fr", session=Sess(200))      # HEAD puis corps (soft-404)
    explore_links.classify("https://a.fr/2", host="a.fr", session=Sess(405))      # repli GET
    explore_lists.fetch("https://a.fr/liste.json", session=Sess(200))
    assert state["calls"] and "head" in state["calls"] and "get" in state["calls"]
