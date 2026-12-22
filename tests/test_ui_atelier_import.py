"""Atelier lot 2 : import d'image/SVG, numérisation en direct, « Convert », enregistrement dans la bibliothèque."""
import os

import pytest
from PIL import Image, ImageDraw

from core.atelier.digitize import VectorSource
from core.repos.motifs import MotifRepo
from core.repos.tags import TagRepo
from ui import dialogs
from ui.atelier import library
from ui.atelier.import_dialog import ImportDialog, load_image
from ui.atelier.page import AtelierPage

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="red"/></svg>'


def synthetic() -> Image.Image:
    im = Image.new("RGB", (120, 120), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 99, 99], fill="black")
    d.ellipse([45, 45, 75, 75], fill="red")
    return im


@pytest.fixture
def img_path(tmp_path):
    p = tmp_path / "logo.png"
    synthetic().save(p)
    return str(p)


@pytest.fixture
def atelier(qtbot, ctx):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.resize(900, 600)
    p.show()
    return p


def open_import(qtbot, page, path):
    dlg = page.import_path(path)
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    return dlg


def test_dialog_produces_pattern(qtbot, ctx, img_path):
    dlg = ImportDialog(ctx.runner, img_path)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    dlg.ok_btn.click()
    src, pat = dlg.result_pair
    assert isinstance(src, VectorSource) and src.image_path == img_path
    assert pat.count_stitches() > 0
    assert "mm" in dlg.height_label.text()


def test_param_change_recomputes(qtbot, ctx, img_path):
    dlg = ImportDialog(ctx.runner, img_path)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    dlg.width_mm.setValue(60)
    assert not dlg.ok_btn.isEnabled()                       # résultat périmé : Créer attend le nouveau calcul
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    assert dlg._latest[0].params.width_mm == 60


def test_stale_result_during_debounce_ignored(qtbot, ctx, img_path):
    dlg = ImportDialog(ctx.runner, img_path)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    old = dlg._latest
    dlg.width_mm.setValue(60)
    dlg._done(old)                                           # résultat d'un ancien calcul, pendant le debounce
    assert not dlg.ok_btn.isEnabled() and dlg._latest is None


def test_create_adds_object_with_source(qtbot, atelier, img_path):
    dlg = open_import(qtbot, atelier, img_path)
    dlg.ok_btn.click()
    obj = atelier.doc.page.objects[-1]
    assert obj.name == "logo" and isinstance(obj.source, VectorSource)
    assert atelier.doc.dirty and atelier.selected() == [obj]


def test_convert_visible_only_with_source(qtbot, atelier, img_path):
    dlg = open_import(qtbot, atelier, img_path)
    dlg.ok_btn.click()
    obj = atelier.doc.page.objects[0]
    assert not atelier.actions.convert_btn.isHidden() and atelier.actions.convert_btn.isEnabled()
    plain = obj.clone()
    plain.source = None
    atelier.doc.page.objects.append(plain)
    atelier._reload()
    atelier.select([plain])
    assert atelier.actions.convert_btn.isHidden()
    atelier.select([obj])
    obj.dx, obj.dy = 120.0, -40.0
    old = obj.pattern
    dlg = atelier.convert_selected()
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    assert dlg.colors.value() == obj.source.params.colors and dlg.ok_btn.text() == "Appliquer"
    dlg.width_mm.setValue(70)
    qtbot.waitUntil(lambda: not dlg.ok_btn.isEnabled())
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    dlg.ok_btn.click()
    assert obj.pattern is not old and obj.source.params.width_mm == 70
    assert (obj.dx, obj.dy) == (120.0, -40.0)


def test_convert_missing_image_notifies(qtbot, atelier, img_path, monkeypatch):
    open_import(qtbot, atelier, img_path).ok_btn.click()
    os.unlink(img_path)
    seen = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a[2]))
    assert atelier.convert_selected() is None and seen


def test_svg_rasterization(tmp_path):
    p = tmp_path / "r.svg"
    p.write_text(SVG)
    img = load_image(str(p))
    assert max(img.size) == 1000 and img.size == (1000, 500) and img.mode == "RGBA"
    assert img.getpixel((500, 250))[3] == 255
    bad = tmp_path / "bad.svg"
    bad.write_text("pas un svg")
    with pytest.raises(ValueError):
        load_image(str(bad))


def test_save_dir_defaults_to_first_source_folder(ctx, tmp_path):
    assert library.save_dir(ctx) == ""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    fa = ctx.folders.add(a)
    ctx.folders.add(b)
    assert library.save_dir(ctx) == fa.path
    ctx.settings.set(library.KEY_SAVE_DIR, str(b))
    assert library.save_dir(ctx) == str(b)


def test_save_to_library_unique_name_and_tags(qtbot, atelier, ctx, img_path, tmp_path, monkeypatch):
    open_import(qtbot, atelier, img_path).ok_btn.click()
    folder = tmp_path / "lib"
    folder.mkdir()
    ctx.folders.add(folder)
    ctx.settings.set(library.KEY_SAVE_DIR, str(folder))
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.finished.emit(None) or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [42])
    assigned = []
    monkeypatch.setattr(TagRepo, "assign", lambda self, tag_id, ids: assigned.append((tag_id, list(ids))) or 1)
    said = []
    p1 = library.save_to_library(ctx, atelier.doc, "Mon logo", ["fleur", "enfant"], atelier, said.append)
    p2 = library.save_to_library(ctx, atelier.doc, "Mon logo", [], atelier, said.append)
    assert os.path.dirname(p1) == str(folder) and os.path.basename(p1) == "Mon logo.exp"
    assert os.path.basename(p2) == "Mon logo (2).exp" and os.path.getsize(p1) > 0
    assert len(assigned) == 2 and all(ids == [42] for _t, ids in assigned) and len(said) == 2
    assert not atelier.doc.dirty


def test_save_not_indexed_skips_tags(qtbot, atelier, ctx, img_path, tmp_path, monkeypatch):
    open_import(qtbot, atelier, img_path).ok_btn.click()
    folder = tmp_path / "lib"
    folder.mkdir()
    ctx.folders.add(folder)
    ctx.settings.set(library.KEY_SAVE_DIR, str(folder))
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.finished.emit(None) or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [])
    monkeypatch.setattr(TagRepo, "assign", lambda *a: pytest.fail("tag posé"))
    said = []
    library.save_to_library(ctx, atelier.doc, "x", ["fleur"], atelier, said.append)
    assert len(said) == 1 and "pas encore dans la bibliothèque" in said[0]


def test_save_outside_sources_warns_without_indexing(qtbot, atelier, ctx, img_path, tmp_path, monkeypatch):
    open_import(qtbot, atelier, img_path).ok_btn.click()
    out = tmp_path / "ailleurs"
    ctx.settings.set(library.KEY_SAVE_DIR, str(out))
    seen = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a[2]))
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: pytest.fail("indexation inattendue"))
    path = library.save_to_library(ctx, atelier.doc, "x", [], atelier)
    assert os.path.exists(path) and seen


def test_save_without_folder_notifies(qtbot, atelier, ctx, img_path, monkeypatch):
    open_import(qtbot, atelier, img_path).ok_btn.click()
    seen = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a[2]))
    assert library.save_to_library(ctx, atelier.doc, "x", [], atelier) is None and seen
