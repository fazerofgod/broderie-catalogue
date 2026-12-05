"""Bibliothèques = catalogues séparés : registre, bascule, cache par bibliothèque, fusion, réglages globaux."""
import json
import os
import shutil
import time

import pytest

from core import cache, libraries, library_merge, paths
from core.db import Database
from core.indexer import Indexer
from core.libraries import LibraryError
from core.preview.store import ThumbStore
from core.repositories import SettingsRepo
from core.settings import GLOBAL_KEYS, GlobalSettings, RoutedSettings
from ui.context import AppContext
from PIL import Image


def img():
    return Image.effect_noise((32, 32), 80).convert("RGB")


def make_corpus(root, n=4, tag="A"):
    root.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        (root / f"M{i}.exp").write_bytes(f"EXP-{i}".encode() * 20)
    return root


def scan(db):
    Indexer(db).scan()


def sha_of(db, title_like="M0"):
    return db.connection().execute(
        "SELECT sha256 FROM pattern WHERE title LIKE ?", (title_like + "%",)).fetchone()[0]


# --- registre : migration -------------------------------------------------------------------
def test_legacy_bootstrap_migrated_to_one_library(tmp_path):
    custom = tmp_path / "donnees"
    custom.mkdir()
    paths.write_bootstrap({"data_dir": str(custom), "autre": 1})
    libs = libraries.ensure_registry()
    assert len(libs) == 1 and libs[0].name == "Ma bibliothèque" and libs[0].data_dir == custom
    boot = paths.read_bootstrap()
    assert boot["active"] == libs[0].id and boot["data_dir"] == str(custom) and boot["autre"] == 1
    assert boot["libraries"][0] == {"id": libs[0].id, "name": "Ma bibliothèque", "icon": None,
                                    "data_dir": str(custom)}
    assert libraries.ensure_registry() == libs                       # idempotent
    assert paths.data_dir() == custom and paths.active_library_id() == libs[0].id


def test_fresh_profile_gets_default_library_in_base_dir(data_dir):
    lib = libraries.get_active()
    assert lib.data_dir == data_dir and "data_dir" not in paths.read_bootstrap()


def test_legacy_flat_thumbs_adopted_by_migrated_library(data_dir):
    flat = paths.cache_dir() / "thumbs" / "ab"
    flat.mkdir(parents=True)
    (flat / "x.png").write_bytes(b"png")
    lib = libraries.get_active()
    assert (paths.library_thumbs_dir(lib.id) / "ab" / "x.png").read_bytes() == b"png"
    assert not flat.exists() and paths.thumbs_dir() == paths.library_thumbs_dir(lib.id)


# --- registre : opérations --------------------------------------------------------------------
def test_create_rename_icon_remove(tmp_path):
    first = libraries.get_active()
    parent = tmp_path / "libs"
    b = libraries.create("Broderies / été", parent)
    assert b.data_dir == parent / "Broderies - été.broderielib" and b.db_path.is_file()
    assert b.available and [l.name for l in libraries.list_libraries()] == ["Ma bibliothèque", "Broderies / été"]
    with pytest.raises(LibraryError):
        libraries.create("broderies / ÉTÉ".replace("É", "é"), parent)       # nom déjà pris (casse ignorée)
    with pytest.raises(LibraryError):
        libraries.create("   ", parent)
    assert libraries.rename(b.id, "Hiver").name == "Hiver" and libraries.get(b.id).name == "Hiver"
    with pytest.raises(LibraryError):
        libraries.rename(b.id, "Ma bibliothèque")
    assert libraries.set_icon(b.id, "star").icon == "star"
    assert libraries.set_icon(b.id, None).icon is None
    with pytest.raises(LibraryError):
        libraries.remove(first.id)                                  # active, sans bascule
    libraries.remove(first.id, switch_to=b.id)
    assert libraries.active_id() == b.id and first.data_dir.is_dir()   # fichiers conservés
    with pytest.raises(LibraryError):
        libraries.remove(b.id)                                      # dernière
    with pytest.raises(LibraryError):
        libraries.remove("inconnue")


def test_unavailable_library_never_raises(tmp_path):
    (tmp_path / "d1").mkdir()
    paths.write_bootstrap({"data_dir": str(tmp_path / "d1")})        # la 1re bibliothèque n'est pas dans base_dir
    b = libraries.create("B", tmp_path / "libs")
    shutil.rmtree(b.data_dir)
    assert libraries.validate() == {libraries.get_active().id: True, b.id: False}
    assert not libraries.get(b.id).available
    libraries.set_active(b.id)
    start = libraries.startup_library()                              # bascule sur une disponible
    assert start.available and start.id != b.id and libraries.active_id() == start.id
    shutil.rmtree(start.data_dir)
    assert libraries.startup_library().available is False            # aucune : pas d'exception


def test_add_existing(tmp_path):
    b = libraries.create("B", tmp_path / "libs")
    other = tmp_path / "ext"
    other.mkdir()
    with pytest.raises(LibraryError):
        libraries.add_existing(other)                               # pas de base
    Database(other / "catalogue.sqlite3").close_all()
    assert libraries.add_existing(other, "Externe").name == "Externe"
    with pytest.raises(LibraryError):
        libraries.add_existing(other, "Autre")                      # déjà enregistrée


def test_startup_falls_back_to_available_library_in_main(tmp_path):
    import main
    b = libraries.create("B", tmp_path / "libs")
    gone = libraries.get_active()
    libraries.set_active(b.id)
    shutil.rmtree(b.data_dir)
    assert main.prepare_data_location(ask=lambda m: "quit") is True
    assert libraries.active_id() == gone.id and paths.data_dir() == gone.data_dir


# --- réglages globaux ---------------------------------------------------------------------------
def test_global_settings_roundtrip_atomic_and_corrupt(tmp_path):
    p = tmp_path / "g" / "settings.json"
    g = GlobalSettings(p)
    assert g.get("x", 5) == 5
    g.set("x", {"a": [1, 2]})
    v = g.get("x")
    v["a"].append(3)
    assert g.get("x") == {"a": [1, 2]} and json.loads(p.read_text())["x"] == {"a": [1, 2]}
    assert GlobalSettings(p).get("x") == {"a": [1, 2]} and not list(p.parent.glob("*.tmp"))
    with pytest.raises(Exception):
        g.set("api_token", "x")
    p.write_text("pas du json")
    assert GlobalSettings(p).get("x") is None


def test_routing_table_and_library_default(db, tmp_path):
    g = GlobalSettings(tmp_path / "s.json")
    r = RoutedSettings(g, SettingsRepo(db))
    r.set("theme_mode", "nuit")
    r.set("marque", 1)
    assert g.get("theme_mode") == "nuit" and SettingsRepo(db).get("theme_mode") is None
    assert SettingsRepo(db).get("marque") == 1 and g.get("marque") is None
    assert {"theme_mode", "window_geometry", "dongle_url", "dongle_mode", "fake_mode", "simulator",
            "onboarding_done", "thumb_cache_limit_mb"} <= GLOBAL_KEYS


def test_global_settings_migrated_from_db_once(qapp, data_dir):
    db = Database(paths.db_path())
    repo = SettingsRepo(db)
    repo.set("theme_mode", "nuit")
    repo.set("dongle_url", "http://k")
    repo.set("marque", "bib")
    db.close_all()
    c = AppContext(poll_ms=100)
    try:
        assert c.settings.get("theme_mode") == "nuit" and c.settings.get("dongle_url") == "http://k"
        assert json.loads(paths.global_settings_path().read_text())["theme_mode"] == "nuit"
        assert SettingsRepo(c.db).get("theme_mode") == "nuit"        # pas effacé de la base
        assert paths.global_settings_path().parent == data_dir
        c.settings.set("theme_mode", "jour")
    finally:
        c.shutdown()
    SettingsRepo(Database(paths.db_path())).set("theme_mode", "ancien")
    c2 = AppContext(poll_ms=100)
    try:
        assert c2.settings.get("theme_mode") == "jour"               # le JSON global prime, migration unique
        assert c2.settings.get("marque") == "bib"
    finally:
        c2.shutdown()


# --- bascule ---------------------------------------------------------------------------------
def test_switch_isolates_data_but_keeps_global_settings(ctx, tmp_path):
    a = ctx.library
    make_corpus(tmp_path / "ma")
    ctx.folders.add(tmp_path / "ma")
    scan(ctx.db)
    ctx.db.connection().execute("UPDATE pattern SET favorite=1 WHERE title LIKE 'M0%'")
    ctx.settings.set("theme_mode", "nuit")
    ctx.settings.set("window_geometry", "GEO")
    ctx.settings.set("dongle_url", "http://cle")
    ctx.settings.set("marque", "de A")
    b = ctx.create_library("B", tmp_path / "libs")
    seen = []
    ctx.database_changed.connect(lambda: seen.append("db"))
    ctx.library_changed.connect(lambda i: seen.append(i))
    assert ctx.switch_library(b.id) is None
    assert seen == ["db", b.id] and ctx.library.id == b.id and ctx.db.path == b.db_path
    assert ctx.folders.list() == []
    assert ctx.db.connection().execute("SELECT COUNT(*) FROM pattern WHERE favorite=1").fetchone()[0] == 0
    assert ctx.settings.get("marque") is None                        # propre à la bibliothèque
    assert (ctx.settings.get("theme_mode"), ctx.settings.get("window_geometry"),
            ctx.settings.get("dongle_url")) == ("nuit", "GEO", "http://cle")
    assert paths.data_dir() == b.data_dir and paths.read_bootstrap()["active"] == b.id
    ctx.settings.set("theme_mode", "jour")
    assert ctx.switch_library(a.id) is None
    assert ctx.settings.get("marque") == "de A" and ctx.settings.get("theme_mode") == "jour"
    assert ctx.db.connection().execute("SELECT COUNT(*) FROM pattern WHERE favorite=1").fetchone()[0] == 1
    assert ctx.switch_library(a.id) is None and len(seen) == 4        # déjà active : rien
    assert "introuvable" in ctx.switch_library("nope")


def test_switch_keeps_captured_settings_facade(ctx, tmp_path):
    captured = ctx.settings
    b = ctx.create_library("B", tmp_path / "libs")
    ctx.switch_library(b.id)
    assert ctx.settings is captured
    captured.set("marque", "dans B")
    assert SettingsRepo(ctx.db).get("marque") == "dans B"


def test_switch_refused_while_indexing_or_sending(ctx, tmp_path, monkeypatch):
    b = ctx.create_library("B", tmp_path / "libs")
    with monkeypatch.context() as m:
        m.setattr(type(ctx.indexing), "running", property(lambda s: True))
        assert "indexation" in ctx.switch_library(b.id) and ctx.library.id != b.id
    with monkeypatch.context() as m:
        m.setattr(type(ctx), "sending", property(lambda s: True))
        assert "envoi" in ctx.switch_library(b.id) and ctx.library.id != b.id
        assert "envoi" in ctx.merge_libraries(b.id, ctx.library.id)


def test_switch_rollback_on_corrupt_db(ctx, tmp_path):
    a = ctx.library
    b = ctx.create_library("B", tmp_path / "libs")
    b.db_path.write_bytes(b"pas une base sqlite" * 200)
    before = paths.read_bootstrap()
    old_db = ctx.db
    err = ctx.switch_library(b.id)
    assert err and "ouvrir" in err
    assert ctx.library.id == a.id and ctx.db is old_db and paths.read_bootstrap() == before
    ctx.settings.set("apres", 1)
    assert ctx.settings.get("apres") == 1 and paths.data_dir() == a.data_dir
    assert b.db_path.read_bytes().startswith(b"pas une base")        # non touchée
    shutil.rmtree(b.data_dir)
    assert "introuvable" in ctx.switch_library(b.id) and ctx.library.id == a.id


def test_remove_library_via_context(ctx, tmp_path):
    a = ctx.library
    b = ctx.create_library("B", tmp_path / "libs")
    assert ctx.remove_library(a.id)                                  # ouverte, sans bascule : refus
    assert ctx.remove_library(a.id, switch_to=b.id) is None
    assert ctx.library.id == b.id and [l.id for l in libraries.list_libraries()] == [b.id]
    assert ctx.remove_library(b.id)                                  # dernière


# --- cache de vignettes par bibliothèque -----------------------------------------------------
def test_thumb_cache_isolated_per_library(ctx, tmp_path):
    ctx.thumb_store = ThumbStore()
    a_root = ctx.thumb_store.root
    keep = "ab" * 32
    ctx.thumb_store.put(keep, [1], 64, img())
    b = ctx.create_library("B", tmp_path / "libs")
    ctx.switch_library(b.id)
    store_b = ctx.thumb_store
    assert store_b.root != a_root and store_b.root == paths.library_thumbs_dir(b.id)
    store_b.put("cd" * 32, [1], 64, img())
    n, _ = store_b.purge_unknown(ctx.known_shas())                   # B ne connaît aucun motif
    assert n == 1 and ThumbStore(a_root).get(keep, [1], 64) is not None
    ctx.switch_library(libraries.list_libraries()[0].id)
    assert ctx.thumb_store.root == a_root and ctx.thumb_store.get(keep, [1], 64) is not None


def test_thumb_loader_follows_library(ctx, tmp_path, qapp):
    from ui.thumbs import ThumbLoader
    loader = ThumbLoader(ctx)
    first = loader.store.root
    loader._cache[(1, 64)] = None
    b = ctx.create_library("B", tmp_path / "libs")
    ctx.switch_library(b.id)
    assert loader.store is ctx.thumb_store and loader.store.root != first and not loader._cache


def test_empty_cache_and_reload(ctx, tmp_path, qapp):
    from ui.thumbs import ThumbLoader
    loader = ThumbLoader(ctx)
    sha = "ef" * 32
    loader.store.put(sha, [1], 64, img())
    other = ThumbStore(paths.library_thumbs_dir("autre"))
    other.put(sha, [1], 64, img())
    loader._cache[(1, 64)] = None
    resets = []
    ctx.thumbs_reset.connect(lambda: resets.append(1))
    n, size = ctx.empty_cache_and_reload()
    assert n == 1 and size > 0 and resets == [1] and loader.store.get(sha, [1], 64) is None
    assert not loader._cache and other.get(sha, [1], 64) is not None   # autre bibliothèque intacte
    loader.store.put(sha, [1], 64, img())
    assert ctx.empty_cache_and_reload(background=True) is None
    for _ in range(100):
        qapp.processEvents()
        time.sleep(0.02)
        if len(resets) == 2:
            break
    assert len(resets) == 2 and loader.store.get(sha, [1], 64) is None
    assert cache.clear_thumbs(paths.library_thumbs_dir("autre"))[0] == 1


# --- fusion -------------------------------------------------------------------------------------
def test_merge_folders_and_user_data_by_sha(ctx, tmp_path):
    a = ctx.library
    dir_a = make_corpus(tmp_path / "a", 3)
    ctx.folders.add(dir_a)
    scan(ctx.db)
    b = ctx.create_library("B", tmp_path / "libs")
    ctx.switch_library(b.id)
    dir_b = make_corpus(tmp_path / "b", 3)                           # mêmes contenus => mêmes sha
    (dir_b / "Unique.exp").write_bytes(b"UNIQUE" * 40)               # absent d'A avant indexation
    ctx.folders.add(dir_b)
    (dir_a / "sous").mkdir()
    (dir_a / "sous" / "x.exp").write_bytes(b"x")
    ctx.folders.add(dir_a / "sous")                                  # chevauche le dossier d'A
    scan(ctx.db)
    c = ctx.db.connection()
    sha0, shau = sha_of(ctx.db, "M0"), sha_of(ctx.db, "Unique")
    for sha in (sha0, shau):
        c.execute("UPDATE pattern SET favorite=1, notes='note B' WHERE sha256=?", (sha,))
    fam = c.execute("INSERT INTO tag_family(name, name_key, color, sort) VALUES('Ma famille', fold('Ma famille'),"
                    " '#112233', 500)").lastrowid
    tid = c.execute("INSERT INTO tag(name, color, family_id) VALUES('Chat','#abcdef',?)", (fam,)).lastrowid
    for sha, src, conf, rej in ((sha0, "manual", None, 0), (shau, "auto_name", 0.7, 1)):
        c.execute("INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
                  "SELECT id, ?, ?, ?, ? FROM pattern WHERE sha256=?", (tid, src, conf, rej, sha))
    c.execute("INSERT INTO color_block(pattern_id, idx, origin, rgb) SELECT id, 0, 'manual', 255 "
              "FROM pattern WHERE sha256=?", (sha0,))
    assert ctx.switch_library(a.id) is None
    c = ctx.db.connection()
    c.execute("UPDATE pattern SET notes='note A' WHERE sha256=?", (sha0,))
    starts = []
    ctx.indexing.start = lambda force=False: starts.append(1) or True
    report = ctx.merge_libraries(b.id, a.id)
    assert isinstance(report, library_merge.MergeReport)
    assert [p for p, _ in report.skipped_folders] == [str(dir_a / "sous")]
    assert "déjà inclus" in report.skipped_folders[0][1]
    assert report.added_folders == [str(dir_b)] and starts == [1] and report.source_removed
    assert report.matched_patterns == 1 and report.pending_patterns == 1
    assert report.families_added == 1 and report.tags_added == 1
    assert [l.id for l in libraries.list_libraries()] == [a.id] and b.data_dir.is_dir()
    row = c.execute("SELECT favorite, notes FROM pattern WHERE sha256=?", (sha0,)).fetchone()
    assert row["favorite"] == 1 and row["notes"] == "note A\n\nnote B"
    t = c.execute("SELECT t.color, f.name, f.color AS fc FROM tag t JOIN tag_family f ON f.id=t.family_id "
                  "WHERE t.name='Chat'").fetchone()
    assert tuple(t) == ("#abcdef", "Ma famille", "#112233")
    assert c.execute("SELECT source, rejected FROM pattern_tag pt JOIN pattern p ON p.id=pt.pattern_id "
                     "WHERE p.sha256=?", (sha0,)).fetchone()[:] == ("manual", 0)
    assert c.execute("SELECT rgb FROM color_block cb JOIN pattern p ON p.id=cb.pattern_id "
                     "WHERE p.sha256=? AND origin='manual'", (sha0,)).fetchone()[0] == 255
    assert c.execute("SELECT COUNT(*) FROM pattern WHERE sha256=?", (shau,)).fetchone()[0] == 0
    scan(ctx.db)                                                    # la fin de l'indexation applique l'attente
    ctx._after_indexing()
    row = c.execute("SELECT p.favorite, p.notes, pt.source, pt.confidence, pt.rejected FROM pattern p "
                    "JOIN pattern_tag pt ON pt.pattern_id=p.id WHERE p.sha256=?", (shau,)).fetchone()
    assert tuple(row) == (1, "note B", "auto_name", 0.7, 1)
    assert library_merge.pending_count(ctx.db) == 0
    assert report.applied["favorites"] == 1                         # M0 (les autres favoris sont à 0)


def test_merge_from_active_source_switches_to_target(ctx, tmp_path):
    a = ctx.library
    b = ctx.create_library("B", tmp_path / "libs")
    ctx.indexing.start = lambda force=False: True
    report = ctx.merge_libraries(a.id, b.id)                         # source = bibliothèque ouverte
    assert isinstance(report, library_merge.MergeReport)
    assert ctx.library.id == b.id and [l.id for l in libraries.list_libraries()] == [b.id]
    assert isinstance(ctx.merge_libraries(b.id, b.id), str)
    assert isinstance(ctx.merge_libraries("x", b.id), str)


# --- démonstration ------------------------------------------------------------------------------
def test_demo_library_is_isolated_and_not_persisted(qapp, data_dir):
    paths.enable_demo()
    try:
        c = AppContext(poll_ms=100)
        try:
            assert c.library.id == libraries.DEMO_ID and c.has_library
            assert c.library.data_dir == data_dir / "demo" and c.db.path.parent == data_dir / "demo"
            assert not paths.bootstrap_path().exists()
            assert paths.global_settings_path() == data_dir / "demo" / "settings.json"
            c.settings.set("theme_mode", "nuit")
            assert not (data_dir / "settings.json").exists()
            assert paths.thumbs_dir() == paths.cache_base_dir() / "demo" / "thumbs"
            assert "démonstration" in c.switch_library("x").lower()
            assert [l.id for l in libraries.list_libraries()] == ["demo"]
            with pytest.raises(LibraryError):
                libraries.create("X")
        finally:
            c.shutdown()
    finally:
        paths._demo = False
    assert not paths.bootstrap_path().exists()


def test_no_library_state_in_session_fallback(qapp, data_dir, tmp_path):
    paths.set_custom_data_dir(tmp_path / "ailleurs")
    paths.use_default_for_session()
    c = AppContext(poll_ms=100)
    try:
        assert c.library is None and not c.has_library
        b = libraries.create("B", tmp_path / "libs")
        assert paths.data_dir() == paths.base_dir()
        assert "introuvable" in c.switch_library(libraries.get_active().id)     # dossier absent
        assert c.library is None and paths.session_override_active()
        assert c.switch_library(b.id) is None and c.library.id == b.id and not paths.session_override_active()
        assert c.db.path == b.db_path
    finally:
        c.shutdown()


# --- sauvegarde / restauration (core/backup.py, ui/backup_service.py) ----------------------------
def _seed_backup_data(tmp_path):
    """Profil isolé : réglages globaux, 2 bobines, bibliothèque active + une seconde avec données."""
    import zipfile  # noqa: F401
    from core import spools
    libraries.ensure_registry()
    GlobalSettings(paths.global_settings_path()).set("theme_mode", "nuit")
    store = spools.SpoolStore(paths.spools_path())
    store.add(rgb="#112233", brand="Madeira", ref="1000", name="Blanc")
    store.add(rgb="#445566", brand="Isacord", ref="20")
    a = libraries.get_active()
    b = libraries.create("Seconde", tmp_path / "libs")
    for lib, val in ((a, "A"), (b, "B")):
        d = Database(lib.db_path)
        SettingsRepo(d).set("marque", val)
        d.close_all()
    (paths.thumbs_dir() / "x").mkdir(parents=True, exist_ok=True)
    (paths.thumbs_dir() / "x" / "t.png").write_bytes(b"png")
    return a, b


def _lib_value(lib):
    d = Database(lib.db_path)
    try:
        return SettingsRepo(d).get("marque")
    finally:
        d.close_all()


def test_backup_roundtrip_content_and_exclusions(tmp_path):
    import zipfile
    from core import backup, spools
    a, b = _seed_backup_data(tmp_path)
    held = Database(a.db_path)                      # base OUVERTE pendant la sauvegarde
    SettingsRepo(held).set("pendant", 1)
    out = backup.create_backup(tmp_path / "bk")
    assert out.name.startswith("Broderie Catalogue – sauvegarde ") and out.suffix == ".broderiebackup"
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
    assert {"manifest.json", "settings.json", "spools.json", "bootstrap.json",
            f"libraries/{a.id}/catalogue.sqlite3", f"libraries/{b.id}/catalogue.sqlite3"} <= names
    assert not any("thumbs" in n or n.endswith(".png") for n in names)
    boot = json.loads(zipfile.ZipFile(out).read("bootstrap.json"))
    assert all(not os.path.isabs(e["data_dir"]) for e in boot["libraries"])
    info = backup.inspect_backup(out)
    assert info.verified and info.has_settings and info.has_spools and {l.id for l in info.libraries} == {a.id, b.id}
    held.close_all()
    # modifications puis restauration : réglages/bobines remplacés, base de B remplacée (confirmée), A = nouvelle
    GlobalSettings(paths.global_settings_path()).set("theme_mode", "jour")
    store = spools.SpoolStore(paths.spools_path())
    for s in store.list():
        store.delete(s.id)
    d = Database(b.db_path)
    SettingsRepo(d).set("marque", "CHANGÉ")
    d.close_all()
    asked = []
    rep = backup.restore_backup(out, "replace", {a.id: "replace", b.id: "replace"},
                                safety_dir=tmp_path / "secu",
                                confirm=lambda kind, name: asked.append((kind, name)) or True)
    assert rep.safety_backup and rep.safety_backup.is_file() and rep.restart_required
    assert backup.list_backups(tmp_path / "secu") == []                  # nom « avant restauration » : hors rotation
    assert json.loads(paths.global_settings_path().read_text("utf-8"))["theme_mode"] == "nuit"
    assert len(spools.SpoolStore(paths.spools_path()).list()) == 2
    assert _lib_value(b) == "B" and asked == [("replace", "Seconde")]
    assert any("ouverte" in e for e in rep.errors)                       # A est active : jamais remplacée
    # restauration de A comme nouvelle bibliothèque : base cohérente, nom unique
    rep2 = backup.restore_backup(out, "merge", [a.id], settings=False, spools=False,
                                 parent_dir=tmp_path / "restaurees")
    (name, action, new_id), = rep2.libraries
    assert action == "new" and name != a.name and rep2.safety_backup is None
    assert _lib_value(libraries.get(new_id)) == "A" and libraries.get(new_id).data_dir.parent == tmp_path / "restaurees"


def test_backup_merge_spools_by_brand_ref_and_settings(tmp_path):
    from core import backup, spools
    _seed_backup_data(tmp_path)
    out = backup.create_backup(tmp_path / "bk")
    store = spools.get_store()
    mad = store.find_duplicate("Madeira", "1000")
    store.update(mad.id, name="Renommé")
    store.add(rgb="#ABCDEF", brand="Gütermann", ref="9")
    store.delete(store.find_duplicate("Isacord", "20").id)
    GlobalSettings(paths.global_settings_path()).set("grid_zoom", 5)
    rep = backup.restore_backup(out, "merge", [])
    assert (rep.spools_added, rep.spools_existing) == (1, 1) and rep.safety_backup is None
    s2 = spools.SpoolStore(paths.spools_path())
    assert {(s.brand, s.ref) for s in s2.list()} == {("Madeira", "1000"), ("Isacord", "20"), ("Gütermann", "9")}
    assert s2.find_duplicate("Madeira", "1000").name == "Renommé"        # l'existant prime
    data = json.loads(paths.global_settings_path().read_text("utf-8"))
    assert data["grid_zoom"] == 5 and data["theme_mode"] == "nuit"       # ajoute le manquant, garde l'existant


def test_backup_replace_requires_confirmation(tmp_path):
    from core import backup
    a, b = _seed_backup_data(tmp_path)
    out = backup.create_backup(tmp_path / "bk")
    d = Database(b.db_path)
    SettingsRepo(d).set("marque", "CHANGÉ")
    d.close_all()
    rep = backup.restore_backup(out, "merge", {b.id: "replace"}, settings=False, spools=False,
                                confirm=lambda *_: False)
    assert _lib_value(b) == "CHANGÉ" and any("non confirmé" in e for e in rep.errors) and rep.safety_backup is None


def test_backup_rotation_only_touches_automatic_archives(tmp_path):
    from core import backup
    d = tmp_path / "bk"
    d.mkdir()
    made = []
    for i in range(1, 12):
        p = d / f"Broderie Catalogue – sauvegarde 2026-01-{i:02d}.broderiebackup"
        p.write_bytes(b"x")
        os.utime(p, (1_700_000_000 + i * 100, 1_700_000_000 + i * 100))
        made.append(p)
    (d / "perso.zip").write_bytes(b"x")
    keep_safe = d / "Broderie Catalogue – sauvegarde avant restauration 2026-01-01.broderiebackup"
    keep_safe.write_bytes(b"x")
    removed = backup.rotate(d, keep=8)
    assert len(removed) == 3 and set(removed) == set(made[:3])
    assert (d / "perso.zip").exists() and keep_safe.exists() and len(backup.list_backups(d)) == 8


def test_backup_corrupt_archives_refused(tmp_path):
    import zipfile
    from core import backup
    _seed_backup_data(tmp_path)
    out = backup.create_backup(tmp_path / "bk")
    junk = tmp_path / "junk.broderiebackup"
    junk.write_bytes(b"pas un zip")
    other = tmp_path / "autre.broderiebackup"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("hello.txt", "x")
    tampered = tmp_path / "tampered.broderiebackup"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(tampered, "w") as dst:
        for n in src.namelist():
            data = src.read(n)
            dst.writestr(n, b"{}" if n == "spools.json" else data)
    traversal = tmp_path / "trav.broderiebackup"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(traversal, "w") as dst:
        m = json.loads(src.read("manifest.json"))
        m["files"]["../../evil"] = {"sha256": "0" * 64, "size": 1}
        for n in src.namelist():
            dst.writestr(n, json.dumps(m) if n == "manifest.json" else src.read(n))
        dst.writestr("../../evil", b"x")
    before = paths.global_settings_path().read_bytes()
    for bad in (junk, other, tampered, traversal, tmp_path / "absent.broderiebackup"):
        with pytest.raises(backup.BackupError):
            backup.inspect_backup(bad)
        with pytest.raises(backup.BackupError):
            backup.restore_backup(bad, "replace", safety_dir=tmp_path / "secu")
    assert paths.global_settings_path().read_bytes() == before and not (tmp_path / "secu").exists()
    assert not (tmp_path.parent / "evil").exists()


def test_backup_service_auto_schedule_rotation_and_busy(ctx, qtbot, tmp_path):
    from core import backup
    from ui.backup_service import BackupService
    now = [1_800_000_000.0]
    busy = [None]
    svc = BackupService(ctx.runner, ctx.settings, busy=lambda: busy[0], clock=lambda: now[0])
    ctx.settings.set("backup_dir", str(tmp_path / "auto"))
    ctx.settings.set("backup_keep", 2)
    assert svc.frequency == "weekly" and svc.keep == 2 and svc.is_due()
    busy[0] = "Indexation en cours"
    assert svc.check_if_due() is False                                    # jamais pendant une indexation
    busy[0] = None
    with qtbot.waitSignal(svc.created, timeout=15000) as sig:
        assert svc.check_if_due() is True
    assert sig.args[0].is_file() and ctx.settings.get("backup_last") == now[0] and not svc.is_due()
    assert svc.check_if_due() is False                                    # pas encore due
    for _ in range(3):                                                    # 3 de plus (jours distincts) : rotation à 2
        now[0] += 8 * 86400
        for p in backup.list_backups(tmp_path / "auto"):
            os.utime(p, (now[0] - 1000, now[0] - 1000))
        with qtbot.waitSignal(svc.created, timeout=15000):
            assert svc.check_if_due("close") is True
    assert len(backup.list_backups(tmp_path / "auto")) == 2
    ctx.settings.set("backup_auto", "off")
    now[0] += 99 * 86400
    assert svc.check_if_due() is False
    with qtbot.waitSignal(svc.failed, timeout=5000):                     # restauration refusée si occupé
        busy[0] = "Envoi en cours"
        svc.restore(str(sig.args[0]))


# --- diagnostic (core/diagnostics.py) -----------------------------------------------------------------------------
def test_diagnostics_report_content_anonymized_and_bounded(tmp_path, monkeypatch):
    import os
    import zipfile
    from core import diagnostics

    home = os.path.expanduser("~")
    paths.ensure_dirs()
    logd = diagnostics.logs_dir()
    (logd / "app.log").write_text(
        "2026-01-01 10:00:01,000 INFO broderie.x: ligne\n" * 40000
        + f"2026-01-01 10:00:00,000 ERROR broderie.x: échec {home}/Documents/Broderie/rose.exp password=hunter2\n",
        encoding="utf-8")
    (logd / "app.log.1").write_text("ancien\n" * 10, encoding="utf-8")
    gs = GlobalSettings(paths.global_settings_path())
    gs.set("theme_mode", "dark")
    gs.set("dongle_url", "http://192.168.1.50:8080")
    gs.set("dongle_mode", "network")
    lib = libraries.create("Ma base", tmp_path)
    db = Database(lib.db_path)
    Indexer(db).scan()
    db.close_all()
    out = diagnostics.export_report(tmp_path / "rapport", gs)
    assert out.suffix == ".zip" and out.parent == tmp_path
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        report = z.read("rapport.txt").decode()
        logs = {n: z.read(n).decode() for n in names if n.startswith("journaux/")}
    assert "rapport.txt" in names and set(logs) == {"journaux/app.log", "journaux/app.log.1"}
    for text in (report, *logs.values()):
        assert home not in text and "hunter2" not in text and "192.168" not in text
    assert "~/Documents/Broderie/rose.exp" in report                 # dossier personnel remplacé par ~
    assert "Ma base" in report and "theme_mode = dark" in report and "dongle_url" not in report
    assert "macOS" in report and "Architecture" in report and "PySide6" in report and "onnxruntime" in report
    assert "mode de connexion : network" in report and "adresse enregistrée : oui" in report
    assert len(logs["journaux/app.log"].encode()) <= diagnostics.MAX_LOG_BYTES
    assert sum(len(v.encode()) for v in logs.values()) <= diagnostics.MAX_TOTAL_LOG_BYTES


def test_diagnostics_export_into_directory_and_open_logs(tmp_path, monkeypatch):
    import subprocess
    from core import diagnostics
    out = diagnostics.export_report(tmp_path)
    assert out.parent == tmp_path and out.name.startswith("Diagnostic-") and out.is_file()
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: calls.append(cmd))
    assert diagnostics.open_logs() and calls[0][-1] == str(diagnostics.logs_dir())


def test_auto_backup_drops_orphan_tmp_of_dead_process(tmp_path):
    import os
    from core import backup
    dead = tmp_path / ".x.zip.999999.tmp"
    live = tmp_path / f".x.zip.{os.getpid()}.tmp"
    dead.write_text("x")
    live.write_text("x")
    backup._drop_orphan_tmp(tmp_path)
    assert not dead.exists() and live.exists()
