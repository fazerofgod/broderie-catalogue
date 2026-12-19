"""core.art_import : contrôle des dessins (octets magiques, SVG sûr), vectorisation automatique, trio, dédoublonnage ;
core.explore_art.license_type ; core.repos.origins. Aucun accès réseau."""
from __future__ import annotations

import io
import threading

import pytest
from PIL import Image

from core import art_import, explore, explore_art
from core.art_import import ArtError
from core.db import Database
from core.formats import read_design
from core.repos.origins import Origin, OriginRepo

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


def test_origin_repo_roundtrip_and_cascade(tmp_path):
    db = Database(tmp_path / "c.db")
    c = db.connection()
    c.execute("INSERT INTO pattern(id, sha256, title) VALUES(7, 'abc', 'Rose')")
    repo = OriginRepo(db)
    repo.record(Origin(7, "commons", "commons:1", "https://commons.wikimedia.org/wiki/File:R.svg", "", "CC BY-SA 3.0",
                       "attribution", "Alice", "f" * 64, 100, 80, "/tmp/x.svg"))
    got = repo.for_pattern(7)
    assert got.license == "CC BY-SA 3.0" and got.author == "Alice" and got.imported_at
    assert repo.known_hashes() == frozenset({"f" * 64})
    c.execute("DELETE FROM pattern WHERE id=7")
    assert repo.for_pattern(7) is None and repo.known_hashes() == frozenset()
