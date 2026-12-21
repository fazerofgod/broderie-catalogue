"""Import de motifs externes dans `_external/` de la collection principale (core/external_import.py)."""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime

import pytest

from core import external_import as ei, source_guard
from core.db import list_migrations
from core.hashing import sha256_file
from core.indexer import Indexer
from core.repositories import SourceFolderRepo

NOW = datetime(2026, 12, 21, 10, 0)


@pytest.fixture
def lib(db, tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    SourceFolderRepo(db).add(root)
    return root


def mk(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (1_000_000, 1_000_000))
    return path


def test_import_with_companions_leaves_source_untouched(db, lib, tmp_path):
    src = mk(tmp_path / "dl" / "Rose Ancienne.EXP", b"rose-1")
    inf, bmp = mk(tmp_path / "dl" / "Rose Ancienne.INF", b"inf"), mk(tmp_path / "dl" / "Rose Ancienne.BMP", b"bmp")
    before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (src, inf, bmp)]
    r = ei.import_file(str(src), db, NOW)
    assert r.status == ei.IMPORTED and r.version == 1 and r.parent_sha256 is None
    folder = lib / "_external" / f"rose-ancienne-{sha256_file(str(src))[:4]}"
    assert sorted(os.listdir(folder)) == ["rose-ancienne_2026-12-21.BMP", "rose-ancienne_2026-12-21.EXP",
                                          "rose-ancienne_2026-12-21.INF"]
    assert [(p.read_bytes(), p.stat().st_mtime_ns) for p in (src, inf, bmp)] == before
    assert not [n for n in os.listdir(folder) if n.endswith(".part")]


def test_new_version_same_folder_with_parent(db, lib, tmp_path):
    a = ei.import_file(str(mk(tmp_path / "x" / "rose.exp", b"v1")), db, NOW)
    b = ei.import_file(str(mk(tmp_path / "y" / "Rose_2026-12-01.exp", b"v2")), db, NOW)
    assert b.status == ei.NEW_VERSION and b.version == 2 and b.parent_sha256 == a.sha256
    assert os.path.dirname(a.files[0]) == os.path.dirname(b.files[0])
    assert os.path.basename(b.files[0]) == "rose_2026-12-21-2.exp"
    c = ei.import_file(str(mk(tmp_path / "z" / "rose.exp", b"v3")), db, NOW)
    assert (c.version, c.parent_sha256) == (3, b.sha256) and os.path.basename(c.files[0]) == "rose_2026-12-21-3.exp"
    assert ei.origin_of(c).site == "external" and ei.origin_of(c).source_version == "3"


def test_exact_duplicate_copies_nothing(db, lib, tmp_path):
    ei.import_file(str(mk(tmp_path / "x" / "rose.exp", b"same")), db, NOW)
    other = mk(tmp_path / "y" / "rose.exp", b"same")
    r = ei.import_file(str(other), db, NOW)                      # même contenu, autre nom, dossier déjà là
    assert r.status == ei.DUPLICATE and r.files == []
    assert len(os.listdir(lib / "_external")) == 1
    Indexer(db).scan()
    r = ei.import_file(str(mk(tmp_path / "w" / "encore.exp", b"same")), db, NOW)   # sha déjà au catalogue
    assert r.status == ei.DUPLICATE and len(os.listdir(lib / "_external")) == 1


def test_file_already_in_collection_not_imported(db, lib):
    p = mk(lib / "deja.exp", b"x")
    assert ei.import_file(str(p), db, NOW).status == ei.DUPLICATE and not (lib / "_external").exists()


def test_no_primary_collection_refused_and_logged(db, tmp_path, caplog):
    src = mk(tmp_path / "x.exp", b"x")
    with caplog.at_level(logging.WARNING, logger="broderie.external"):
        r = ei.import_file(str(src), db, NOW)
    assert r.status == ei.REFUSED and r.files == [] and "broderie.external" in caplog.text


def test_primary_root_missing_refused(db, lib, tmp_path):
    os.rmdir(lib)
    assert ei.import_file(str(mk(tmp_path / "x.exp", b"x")), db, NOW).status == ei.REFUSED


def test_migration_018_primary_is_smallest_non_synthetic_id(tmp_path):
    import shutil
    from core.db import migrate
    mdir = tmp_path / "mig"
    mdir.mkdir()
    for v, p in list_migrations():
        if v < 18:
            shutil.copy(p, mdir / p.name)
    c = sqlite3.connect(tmp_path / "m.sqlite3")
    c.row_factory = sqlite3.Row
    migrate(c, None, mdir)
    c.execute("INSERT INTO source_folder(id, path, synthetic) VALUES(1, '/demo', 1)")
    c.execute("INSERT INTO source_folder(id, path) VALUES(5, '/b')")
    c.execute("INSERT INTO source_folder(id, path) VALUES(3, '/z')")
    c.commit()
    shutil.copy(dict(list_migrations())[18], mdir)
    assert migrate(c, None, mdir) == 18
    assert [r[0] for r in c.execute("SELECT id FROM source_folder WHERE is_primary=1")] == [3]
    c.close()


def test_primary_follows_add_and_remove(db, tmp_path):
    repo = SourceFolderRepo(db)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    fa, fb = repo.add(a), repo.add(b)
    assert fa.is_primary and not fb.is_primary
    repo.remove(fa.id)
    assert repo.get(fb.id).is_primary


def test_title_strips_date_suffix(db, lib, tmp_path):
    assert ei.strip_date("rose_2026-12-21") == "rose" and ei.strip_date("rose_2026-12-21-3") == "rose"
    assert ei.strip_date("rose_2026") == "rose_2026" and ei.strip_date("_2026-12-21") == "_2026-12-21"
    ei.import_file(str(mk(tmp_path / "x" / "Rose.exp", b"t")), db, NOW)
    mk(lib / "x_2024-01-02.exp", b"u")                    # hors _external : la date reste dans le titre
    Indexer(db).scan()
    assert sorted(r[0] for r in db.connection().execute("SELECT title FROM pattern")) == ["rose", "x_2024-01-02"]


def test_destination_and_guard(lib):
    folder, stem = ei.destination(str(lib), "Rose Ancienne", "abcdef", NOW.date())
    assert folder == str(lib / "_external" / "rose-ancienne-abcd") and stem == "rose-ancienne_2026-12-21"
    assert len(ei.slugify("x" * 60)) + len("_2026-12-21-99") <= 32
    with pytest.raises(source_guard.ExternalWriteRefused):
        source_guard.allow_external_write(lib / "autre.exp", lib)
    source_guard.allow_external_write(lib / "_external" / "a" / "b.exp", lib)


def test_explorer_add_goes_under_external(ctx, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from core import explore
    from ui import explore_actions as ea
    root = tmp_path / "col"
    (root / "sub").mkdir(parents=True)
    ctx.folders.add(root)
    src = mk(tmp_path / "cache" / "dl.zip.exp", b"e")
    monkeypatch.setattr(explore, "fetch", lambda r, **k: [src])
    base = ea.external_root(ctx)
    assert base == ctx.folders.list()[0].path
    folder, stem = ea._place(base, True, "Rose Ancienne", "site:123")
    (out,) = explore.add_to_folder(None, folder, stem=stem)
    assert os.path.dirname(out).startswith(os.path.join(base, "_external", "rose-ancienne-"))
    assert os.path.basename(out) == f"rose-ancienne_{datetime.now():%Y-%m-%d}.exp"
    ctx.settings.set(ea.KEY_DL_DIR, str(root / "sub"))               # dossier réglé par l'utilisateur : respecté
    assert ea.external_root(ctx) is None


def test_atelier_default_save_dir_is_parent_folder(ctx, tmp_path):
    from types import SimpleNamespace
    from ui.atelier import library
    root = tmp_path / "col"
    (root / "fleurs").mkdir(parents=True)
    ctx.folders.add(root)
    doc = SimpleNamespace(origin=None, path=str(root / "fleurs" / "rose.exp"))
    assert library.default_target(ctx, doc, "rose") == (str(root / "fleurs"), None)
    doc = SimpleNamespace(origin=None, path=str(tmp_path / "ailleurs" / "x.exp"))      # hors collection : réglage
    assert library.default_target(ctx, doc, "x") == (str(root), None)
