"""core.art_import : contrôle des dessins (octets magiques, SVG sûr), vectorisation automatique, trio, dédoublonnage ;
core.explore_art.license_type ; core.repos.origins. Aucun accès réseau."""
from __future__ import annotations

import io
import threading

import pytest
from PIL import Image

from core import art_import, explore, explore_art
from core.art_import import ArtError
from core.formats import read_design

RING = (b'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
        b'<path fill="currentColor" d="M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20zm0 4a6 6 0 1 1 0 12a6 6 0 1 1 0-12z"/></svg>')


@pytest.fixture
def raster(qapp):
    from ui.atelier.import_dialog import rasterize_svg
    return rasterize_svg


def png(img: Image.Image, fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


def disc(size: int = 200) -> Image.Image:
    from PIL import ImageDraw
    img = Image.new("RGB", (size, size), "white")
    ImageDraw.Draw(img).ellipse((size // 5, size // 5, size * 4 // 5, size * 4 // 5), fill="black")
    return img


@pytest.mark.parametrize("data,kind", [
    (b"\x89PNG\r\n\x1a\n....", "png"), (b"\xff\xd8\xff\xe0....", "jpg"), (b"RIFF\0\0\0\0WEBPVP8 ", "webp"),
    (b"GIF89a....", "gif"), (b"%!PS-Adobe-3.0 EPSF-3.0\n", "eps"), (RING, "svg"),
    (b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"/>', "svg"),
    (b"<html><body>404</body></html>", ""), (b"PK\x03\x04zip", ""), (b"", ""),
])
def test_sniff_uses_magic_bytes(data, kind):
    assert art_import.sniff(data) == kind


@pytest.mark.parametrize("bad", [
    b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>',
    b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa">]><svg/>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"></svg>',          # malformé
    b'<html xmlns="http://www.w3.org/1999/xhtml"/>',                            # pas un SVG
])
def test_safe_svg_rejects_entities_malformed_and_non_svg(bad):
    with pytest.raises(ArtError):
        art_import.safe_svg(bad)


def test_safe_svg_strips_active_content_and_fixes_viewbox():
    src = (b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="40" height="20">'
           b'<script>alert(1)</script><foreignObject><div/></foreignObject>'
           b'<style>path { fill: currentColor }</style>'
           b'<image xlink:href="https://evil.example/x.png"/><use xlink:href="#a"/>'
           b'<path id="a" onload="x()" fill="currentColor" d="M0 0h10v10z"/><text>Hi</text></svg>')
    out, warnings = art_import.safe_svg(src)
    low = out.lower()
    for gone in (b"<script", b"foreignobject", b"onload", b"evil.example", b"currentcolor"):
        assert gone not in low
    assert b'href="#a"' in out and b'viewBox="0 0 40 20"' in out
    assert len(warnings) == 1                                   # texte non converti signalé


def test_to_image_rejects_unknown_and_oversized():
    with pytest.raises(ArtError):
        art_import.to_image(b"<html>nope</html>", None)
    with pytest.raises(ArtError):
        art_import.to_image(b"\x89PNG\r\n\x1a\n" + b"0" * art_import.MAX_BYTES, None)
    with pytest.raises(ArtError):                               # en-tête PNG, contenu illisible
        art_import.to_image(b"\x89PNG\r\n\x1a\nbroken", None)


def test_eps_without_ghostscript_gives_clear_message(monkeypatch):
    monkeypatch.setattr(art_import, "find_tool", lambda name: None)
    with pytest.raises(ArtError, match="Ghostscript"):
        art_import.to_image(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n", None)


def test_import_svg_end_to_end(tmp_path, raster):
    res = art_import.import_art(RING, tmp_path / "lib", "Anneau", originals=tmp_path / "orig", rasterize_svg=raster)
    assert res.kind == "svg" and set(res.files) == {".EXP", ".INF", ".BMP"}
    d = read_design(res.files[".EXP"])
    assert d.ok and d.stitch_count > 100 and max(d.width_mm, d.height_mm) <= art_import.SIDE_MM
    assert all(f.is_file() and f.parent == tmp_path / "lib" for f in res.files.values())
    assert res.original.read_bytes().startswith(b"<?xml") and b"currentColor" not in res.original.read_bytes()
    again = art_import.import_art(RING, tmp_path / "lib", "Anneau", originals=tmp_path / "orig",
                                  known=frozenset({res.sha256}), rasterize_svg=raster)
    assert again.files == {} and again.sha256 == res.sha256    # déjà dans la collection : rien n'est refait


def test_import_png(tmp_path):
    res = art_import.import_art(png(disc()), tmp_path, "Disque", originals=tmp_path / "o")
    assert res.kind == "png" and read_design(res.files[".EXP"]).ok


def test_blank_image_and_too_many_points_write_nothing(tmp_path, monkeypatch):
    with pytest.raises(ArtError):
        art_import.import_art(png(Image.new("RGB", (64, 64), "white")), tmp_path / "a", "Vide", originals=tmp_path / "o")
    assert not (tmp_path / "a").exists() or not any((tmp_path / "a").iterdir())
    monkeypatch.setattr(art_import, "MAX_POINTS", 10)
    with pytest.raises(ArtError, match="détaillé"):
        art_import.import_art(png(disc()), tmp_path / "b", "Disque", originals=tmp_path / "o")
    assert not (tmp_path / "b").exists() or not any((tmp_path / "b").iterdir())


def test_cancel_before_vectorizing(tmp_path):
    ev = threading.Event()
    ev.set()
    with pytest.raises(ArtError):
        art_import.import_art(png(disc()), tmp_path, "Disque", originals=tmp_path / "o", cancel=ev)


@pytest.mark.parametrize("text,kind", [
    ("CC0 1.0", "cc0"), ("Public domain", "public_domain"), ("Unlicense", "public_domain"),
    ("CC BY-SA 3.0", "attribution"), ("CC BY-NC-ND 4.0", "attribution"), ("MIT", "attribution"),
    ("Apache 2.0", "attribution"), ("All rights reserved", "restricted"), ("", "unknown"), ("Licence : voir la page", "unknown"),
])
def test_license_type(text, kind):
    assert explore_art.license_type(text) == kind


def test_image_results_are_downloadable_from_builtin_sources_only():
    r = explore.Result("iconify", "iconify:mdi:rose", "rose", "https://icon-sets.iconify.design/mdi/rose/",
                       "https://api.iconify.design/mdi/rose.svg", "https://api.iconify.design/mdi/rose.svg", kind="image")
    assert explore.can_download(r)
    assert not explore.can_download(explore.Result("custom:x", "k", "t", "https://x.example/", "", "https://x.example/a.svg",
                                                   kind="image"))


def test_fetch_keeps_real_image_extension(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path)
    monkeypatch.setattr(explore, "_get", lambda *a, **k: png(disc(32)))
    r = explore.Result("iconify", "iconify:x:y", "Rose rouge", "https://icon-sets.iconify.design/x/y/",
                       "https://api.iconify.design/x/y.svg", "https://api.iconify.design/x/y.svg", kind="image")
    files = explore.fetch(r, session=object())
    assert [f.suffix for f in files] == [".png"] and explore.fetch(r, session=object()) == files     # 2e appel : cache


# --- lecteurs des sources de dessins (fixtures : réponses réelles du 2026-12-19) ------------------------------
import json
from pathlib import Path

FIX = Path(__file__).parent / "fixtures" / "explore"


def fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_parse_commons_keeps_license_author_and_svg_url():
    res = explore_art.parse_commons(fixture("commons.json"))
    assert [r.title for r in res][:2] == ["Rose curve 3by2", "Compass rose Cantino"]       # rang de recherche (index)
    r = res[1]
    assert r.kind == "image" and r.license == "CC BY-SA 3.0" and r.author == "Alvesgaspar" and r.download_url.endswith(".svg")
    assert "?" not in r.download_url and r.thumb_url.startswith("https://") and r.page_url.startswith("https://commons.")
    assert {explore_art.license_type(x.license) for x in res} == {"attribution", "cc0"}


def test_parse_commons_busy_in_http_200_and_restricted_dropped():
    with pytest.raises(explore_art.Busy):
        explore_art.parse_commons(fixture("commons_busy.json"))
    data = fixture("commons.json")
    data["query"]["pages"][0]["imageinfo"][0]["extmetadata"]["LicenseShortName"]["value"] = "All rights reserved"
    assert "Heraldique Rose" not in [r.title for r in explore_art.parse_commons(data)]


def test_parse_openclipart_feed():
    res = explore_art.parse_openclipart(fixture("openclipart_feed.json"))
    assert len(res) == 3 and res[0].title == "Rose Hip Fruit" and res[0].key == "openclipart:220023"
    assert res[0].download_url == "https://openclipart.org/download/220023" and explore_art.license_type(res[0].license) == "cc0"
    assert explore_art.parse_openclipart({"success": False}) == [] and explore_art.parse_openclipart([]) == []


def test_parse_met_keeps_public_domain_prints_only():
    ids = explore_art.parse_met_ids(fixture("met_search.json"))
    assert len(ids) == 8
    kept = [r for r in map(explore_art.parse_met_object, fixture("met_objects.json")) if r]
    assert len(kept) == 7 and all(r.source == "met" and r.license.startswith("Public domain") for r in kept)
    assert explore_art.parse_met_object({**fixture("met_objects.json")[0], "isPublicDomain": False}) is None
    assert explore_art.parse_met_object({**fixture("met_objects.json")[0], "primaryImageSmall": ""}) is None


def test_is_line_art_separates_drawing_from_photo():
    import numpy as np
    assert explore_art.is_line_art(png(disc()))                  # disque noir sur blanc
    noise = Image.fromarray(np.random.default_rng(1).integers(0, 255, (96, 96, 3), dtype=np.uint8))
    assert not explore_art.is_line_art(png(noise))               # photo : pas de fond, mille couleurs
    assert not explore_art.is_line_art(b"not an image")


def test_parse_smithsonian_cc0_design_objects():
    res = explore_art.parse_smithsonian(fixture("smithsonian.json"))
    assert [r.title for r in res][:2] == ["Flowers: Rose Panachée, Rose of the Wood", "Edge"]
    assert all(r.license == "CC0" and r.page_url.startswith("https://") and "&max=400" in r.thumb_url for r in res)
    bad = fixture("smithsonian.json")
    bad["response"]["rows"][0]["content"]["descriptiveNonRepeating"]["online_media"]["media"][0]["usage"]["access"] = "Usage conditions apply"
    assert "Flowers: Rose Panachée, Rose of the Wood" not in [r.title for r in explore_art.parse_smithsonian(bad)]
    assert "api_key=K" in explore_art.smithsonian_url("rose", "K")


# --- recherche : nouvelle tentative, coupe-circuit, clé ---------------------------------------------------------
import requests

from core.explore_sources import art as art_registry
from tests.test_explore import FakeSession


@pytest.fixture
def net(monkeypatch):
    slept = []
    monkeypatch.setattr(explore, "_sleep", slept.append)
    monkeypatch.setattr(explore, "_clock", lambda: 1000.0)
    monkeypatch.setattr(explore_art, "_fails", {})
    explore._last_request.clear()
    return slept


class Seq(FakeSession):
    """Réponses successives pour une même adresse (corps, ou code HTTP en entier)."""

    def __init__(self, frag, answers):
        super().__init__({})
        self.frag, self.answers = frag, list(answers)

    def get(self, url, **kw):
        from tests.test_explore import FakeResp
        self.calls.append(url)
        a = self.answers.pop(0) if self.answers else b""
        if isinstance(a, Exception):
            raise a
        return FakeResp(b"", url, a) if isinstance(a, int) else FakeResp(a, url)


def raw(name):
    return (FIX / name).read_bytes()


def test_commons_busy_then_ok_retries_once(net):
    sess = Seq("commons", [raw("commons_busy.json"), raw("commons.json")])
    res = explore_art.search("commons", "rose", sess, None, 10)
    assert len(res) == 4 and len(sess.calls) == 2 and net == [explore_art.RETRY_DELAY_S]
    assert "filemime%3Aimage%2Fsvg%2Bxml" in sess.calls[0]


def test_503_twice_is_a_source_error_and_trips_after_three(net):
    for _ in range(explore_art.TRIP_AFTER):
        with pytest.raises(explore.ExploreError):
            explore_art.search("openclipart", "rose", Seq("oc", [503, 503]), None, 10)
    sess = Seq("oc", [raw("openclipart_feed.json")])
    with pytest.raises(explore.ExploreError, match="momentanément"):
        explore_art.search("openclipart", "rose", sess, None, 10)
    assert sess.calls == []                                     # coupe-circuit : aucune requête


def test_timeout_is_a_source_error(net):
    with pytest.raises(explore.ExploreError):
        explore_art.search("openclipart", "rose", Seq("oc", [requests.Timeout(), requests.Timeout()]), None, 10)


def test_success_resets_failures(net):
    with pytest.raises(explore.ExploreError):
        explore_art.search("openclipart", "rose", Seq("oc", [503, 503]), None, 10)
    assert len(explore_art.search("openclipart", "rose", Seq("oc", [raw("openclipart_feed.json")]), None, 10)) == 3
    assert "openclipart" not in explore_art._fails


def test_met_reads_objects_and_keeps_prints(net, monkeypatch):
    objs = {str(o["objectID"]): json.dumps(o).encode() for o in fixture("met_objects.json")}
    routes = {"v1.1/search": raw("met_search.json"), **{f"objects/{k}": v for k, v in objs.items()}}
    monkeypatch.setattr(explore, "_new_session", lambda: FakeSession(routes))
    res = explore_art.search("met", "rose", FakeSession(routes), None, 60)
    assert len(res) == 7 and all(r.source == "met" for r in res)


def test_smithsonian_without_key_makes_no_request(net, monkeypatch):
    monkeypatch.setattr(art_registry, "API_KEYS", {})
    monkeypatch.setattr(explore_art, "API_KEYS", art_registry.API_KEYS)
    sess = Seq("si", [raw("smithsonian.json")])
    assert explore_art.search("smithsonian", "rose", sess, None, 10) == [] and sess.calls == []
    only = [{"id": k, "enabled": k == "smithsonian"} for k in explore.SOURCES]
    res, _errs = explore.search("rose", sites=only, session=sess)
    assert res == [] and sess.calls == []
    art_registry.set_keys({"smithsonian": " K ", "bogus": "x"})
    assert art_registry.API_KEYS == {"smithsonian": "K"}
    assert len(explore_art.search("smithsonian", "rose", sess, None, 10)) == 4 and "api_key=K" in sess.calls[0]


def test_tabs():
    assert [art_registry.tab_of(s) for s in ("bunnycup", "custom:x", "iconify", "commons", "pixabay", "met")] == \
        ["motifs", "motifs", "art", "art", "art", "ref"]


def test_parse_pixabay_and_key_required(net, monkeypatch):
    res = explore_art.parse_pixabay(fixture("pixabay.json"))
    assert len(res) == 1 and res[0].title == "Rose" and res[0].author == "OpenClipart-Vectors"   # http:// écarté
    assert res[0].download_url.endswith("_1280.png") and "SVG" not in res[0].formats              # raster : filtre trait
    assert explore_art.license_type(res[0].license) == "attribution"
    monkeypatch.setattr(art_registry, "API_KEYS", {})
    monkeypatch.setattr(explore_art, "API_KEYS", art_registry.API_KEYS)
    sess = Seq("px", [raw("pixabay.json")])
    assert explore_art.search("pixabay", "rose", sess, None, 10) == [] and sess.calls == []
    art_registry.set_keys({"pixabay": "PK"})
    assert len(explore_art.search("pixabay", "rose", sess, None, 10)) == 1
    assert "key=PK" in sess.calls[0] and "image_type=vector" in sess.calls[0]
