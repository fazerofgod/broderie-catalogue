import os
import time
from pathlib import Path

import pytest
from PIL import Image

from core import cache, paths
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.preview.store import ThumbStore
from core.repos import MotifRepo, TagRepo
from tests.helpers_send import make_pattern


def img(c=(10, 20, 30), size=64):
    return Image.effect_noise((size, size), 80).convert("RGB")


def test_cache_dir_resolution(monkeypatch, tmp_path, data_dir):
    assert paths.cache_dir() == data_dir / "cache"                 # dérivé de BRODERIE_DATA_DIR (test)
    monkeypatch.setenv("BRODERIE_CACHE_DIR", str(tmp_path / "c"))
    assert paths.thumbs_dir() == tmp_path / "c" / "thumbs"
    paths.enable_demo()
    try:
        assert paths.cache_dir() == tmp_path / "c" / "demo" != paths.cache_base_dir()
        assert paths.data_dir() == data_dir / "demo"
    finally:
        paths._demo = False
    monkeypatch.delenv("BRODERIE_CACHE_DIR")
    monkeypatch.delenv("BRODERIE_DATA_DIR")
    assert paths.cache_dir() == Path.home() / "Library" / "Caches" / "BroderieCatalogue"


def test_cache_is_outside_data_dir(data_dir):
    paths.ensure_dirs()
    assert paths.thumbs_dir().is_dir()
    assert data_dir not in paths.thumbs_dir().parents or paths.cache_dir().parent == data_dir
    # le dossier de cache ne dépend pas de l'emplacement personnalisé des données
    before = paths.thumbs_dir()
    paths.set_custom_data_dir(data_dir.parent / "autre")
    assert paths.thumbs_dir() == before


def test_legacy_migration_removes_only_thumbnails(data_dir):
    old = paths.legacy_thumbs_dir()
    (old / "ab").mkdir(parents=True)
    (old / "ab" / "x-v1-aa-64.png").write_bytes(b"png")
    (old / "ab" / ".y.tmp").write_bytes(b"t")
    (old / "ab" / "precieux.txt").write_text("à garder")
    assert cache.migrate_legacy_thumbs() == 2
    assert (old / "ab" / "precieux.txt").read_text() == "à garder"
    assert not (old / "ab" / "x-v1-aa-64.png").exists()


def test_legacy_migration_skips_protected_and_symlink(data_dir, tmp_path):
    from core import source_guard as sg
    old = paths.legacy_thumbs_dir()
    (old / "ab").mkdir(parents=True)
    (old / "ab" / "x.png").write_bytes(b"png")
    sg.add_provider(lambda: [str(data_dir)])               # « thumbs » dans une source : jamais touché
    try:
        assert cache.migrate_legacy_thumbs() == 0 and (old / "ab" / "x.png").exists()
    finally:
        sg.unprotect_all()


def test_limit_normalization_and_lru_eviction(tmp_path):
    assert cache.normalize_limit(512) == 512 and cache.normalize_limit(3) == cache.DEFAULT_LIMIT_MB
    assert cache.normalize_limit("x") == 256
    store = ThumbStore(tmp_path / "t", max_bytes=10**9)
    shas = [f"{i:02x}" * 32 for i in range(6)]
    for i, s in enumerate(shas):
        p = store.put(s, [1], 64, img())
        os.utime(p, (1000 + i, 1000 + i))
    size = store.total_size()
    one = size // 6
    store.get(shas[0], [1], 64)                            # le plus ancien est « utilisé » : protégé
    removed = store.set_max_bytes(int(one * 3.5))
    assert removed >= 2 and store.total_size() <= one * 3.5
    assert store.get(shas[0], [1], 64) is not None
    assert store.get(shas[1], [1], 64) is None             # LRU : le moins récent a été évincé


def test_clear_and_rebuild_while_running(tmp_path):
    store = ThumbStore(tmp_path / "t")
    sha = "ab" * 32
    store.put(sha, [1], 64, img())
    n, size = store.clear()
    assert n == 1 and size > 0 and store.total_size() == 0
    import shutil
    shutil.rmtree(store.root)                              # dossier supprimé à la main pendant l'exécution
    assert store.get(sha, [1], 64) is None
    assert store.put(sha, [1], 64, img()).is_file()        # reconstruit sans erreur


def test_purge_unknown(tmp_path):
    store = ThumbStore(tmp_path / "t")
    keep, drop = "ab" * 32, "cd" * 32
    store.put(keep, [1], 64, img())
    store.put(keep, [1], 128, img())
    store.put(drop, [1], 64, img())
    n, _ = store.purge_unknown({keep})
    assert n == 1 and store.get(keep, [1], 64) and store.get(drop, [1], 64) is None


def test_clear_leaves_tags_notes_favorites(ctx, tmp_path, qapp):
    src = tmp_path / "s"
    for i in range(3):
        make_pattern(src / f"m{i}.exp", i + 1)
    ctx.folders.add(src)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    repo, tags = MotifRepo(ctx.db), TagRepo(ctx.db)
    ms = repo.query(None, "titre", 0, 10, False)
    tg = tags.create("T")
    tags.assign(tg.id, [ms[0].id])
    repo.set_notes(ms[0].id, "ma note")
    repo.set_favorite([ms[0].id], True)
    from ui import thumbs
    store = ThumbStore(max_bytes=10**7)
    for m in ms:
        assert thumbs.render_image(ctx.db, store, m, 128) is not None
    assert store.total_size() > 0
    store.clear()
    assert store.total_size() == 0
    m0 = repo.get(ms[0].id)
    assert m0.notes == "ma note" and m0.favorite and [t.name for t in m0.tags] == ["T"]
    for m in ms:                                           # reconstruction automatique à la demande
        assert thumbs.render_image(ctx.db, store, m, 128) is not None
    assert store.total_size() > 0


def test_maintain_purges_orphans_in_background(ctx, tmp_path, qapp):
    from ui.thumbs import ThumbLoader
    src = tmp_path / "s"
    make_pattern(src / "m.exp", 1)
    ctx.folders.add(src)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    loader = ThumbLoader(ctx)
    orphan = "ef" * 32
    loader.store.put(orphan, [1], 64, img())
    loader.maintain()
    for _ in range(100):
        qapp.processEvents()
        time.sleep(0.02)
        if loader.store.get(orphan, [1], 64) is None:
            break
    assert loader.store.get(orphan, [1], 64) is None


def test_change_data_dir_does_not_copy_cache(ctx, tmp_path):
    (paths.thumbs_dir() / "zz").mkdir(parents=True, exist_ok=True)
    (paths.thumbs_dir() / "zz" / "a.png").write_bytes(b"png")
    new = tmp_path / "neuf"
    new.mkdir()
    assert ctx.change_data_dir(str(new)) is None
    assert not (new / "thumbs").exists() and not list(new.rglob("*.png"))
    assert (paths.thumbs_dir() / "zz" / "a.png").exists()


def test_limit_setting_roundtrip(ctx):
    assert ctx.cache_limit_bytes() == 256 * cache.MB
    assert ctx.set_cache_limit_mb(1024) == 1024 and ctx.cache_limit_bytes() == 1024 * cache.MB
    assert ctx.set_cache_limit_mb(7) == 256
