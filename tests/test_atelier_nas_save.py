"""Motif du NAS ouvert dans l'Atelier : enregistré seulement dans la collection perso, avec sa provenance."""
from __future__ import annotations

import os

import pytest
from PySide6.QtWidgets import QFileDialog

from core import explore_nas
from core.db import list_migrations, user_version
from core.hashing import sha256_file
from core.nas import MANIFEST, SITE
from core.nas.sync import cache_root
from core.repos.origins import OriginRepo
from tests.test_explore_nas import _chat, col  # noqa: F401  (fixture)
from tests.test_ui_atelier import atelier, make_pes  # noqa: F401  (fixture)
from ui.atelier import library
from ui.explore_actions import ExploreActions


@pytest.fixture
def mine(ctx, tmp_path):
    d = tmp_path / "perso"
    d.mkdir()
    ctx.folders.add(d)
    return d


def _open(col, atelier, ctx):  # noqa: F811
    (cache_root() / MANIFEST).write_text('{"version": 7}')
    sha = _chat().key.rpartition(":")[2]
    cached = explore_nas.fetch(sha)
    before = (cached.read_bytes(), cached.stat().st_mtime_ns)
    atelier.ctx = ctx
    assert atelier.open_path(str(cached), explore_nas.entry(sha))
    return sha, cached, before


def test_migration_017(db):
    c = db.connection()
    assert user_version(c) == len(list_migrations())
    assert "source_version" in [r[1] for r in c.execute("PRAGMA table_info(pattern_origin)")]


def test_save_goes_to_library_with_origin(col, atelier, ctx, mine, qtbot):  # noqa: F811
    sha, cached, before = _open(col, atelier, ctx)
    doc = atelier.doc
    path = library.save_to_library(ctx, doc, "chat", [], atelier)
    assert path and os.path.dirname(os.path.dirname(path)) == str(mine / "_external") and doc.origin is None and doc.path == path
    assert (cached.read_bytes(), cached.stat().st_mtime_ns) == before
    new = sha256_file(path)
    repo = OriginRepo(ctx.db)
    qtbot.waitUntil(lambda: repo.get(new) is not None, timeout=5000)
    o, e = repo.get(new), explore_nas.entry(sha)
    assert (o.site, o.item_key, o.content_sha256, o.parent_sha256) == (SITE, e["rel_path"], sha, sha)
    assert o.source_version == "7" and o.width == e["width_mm"]


def test_project_save_routes_to_library(col, atelier, ctx, mine, monkeypatch):  # noqa: F811
    _sha, cached, before = _open(col, atelier, ctx)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: pytest.fail("pas de choix de fichier"))
    called = []
    monkeypatch.setattr(atelier, "save_library", lambda: called.append(1))
    assert atelier.save_project() is False and atelier.save_project_as() is False
    assert called == [1, 1] and atelier.doc.path == str(cached)
    assert [p.name for p in cached.parent.iterdir()] == [cached.name]
    assert (cached.read_bytes(), cached.stat().st_mtime_ns) == before


def test_refuses_cache_as_save_dir(col, atelier, ctx, monkeypatch):  # noqa: F811
    _open(col, atelier, ctx)
    ctx.settings.set(library.KEY_SAVE_DIR, str(cache_root() / "files"))
    monkeypatch.setattr(library.dialogs, "notify", lambda *a, **k: None)
    assert library.save_to_library(ctx, atelier.doc, "x", [], atelier) is None
    assert atelier.doc.origin


def test_plain_import_records_origin(col, ctx, mine, qtbot):  # noqa: F811
    actions, msgs = ExploreActions(ctx), []
    actions.message.connect(msgs.append)
    r = _chat()
    actions.add_to_collection(r)
    qtbot.waitUntil(lambda: any(m.startswith("Ajouté") for m in msgs), timeout=10000)
    sha = r.key.rpartition(":")[2]
    o = OriginRepo(ctx.db).get(sha)
    assert o and o.parent_sha256 is None and o.content_sha256 == sha and o.site == SITE


def test_plain_save_records_nothing(atelier, ctx, mine, qtbot, tmp_path):  # noqa: F811
    atelier.ctx = ctx
    atelier.open_path(make_pes(tmp_path / "fleur.pes"))
    path = library.save_to_library(ctx, atelier.doc, "plain", [], atelier)
    qtbot.wait(300)
    assert OriginRepo(ctx.db).get(sha256_file(path)) is None


def test_write_file_exp_skips_stem_with_foreign_companions(atelier, ctx, tmp_path):  # noqa: F811
    atelier.ctx = ctx
    atelier.open_path(make_pes(tmp_path / "fleur.pes"))
    (tmp_path / "rose.INF").write_bytes(b"INF-AUTRE")
    path = library.write_file(ctx, atelier.doc, "rose", fmt="exp", folder=str(tmp_path))
    assert os.path.basename(path) == "rose (2).exp" and (tmp_path / "rose.INF").read_bytes() == b"INF-AUTRE"
