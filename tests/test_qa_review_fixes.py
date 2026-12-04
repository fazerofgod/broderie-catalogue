"""Corrections de la revue QA finale : exclusion conversion / indexation / bibliothèque, garde des sources de
toutes les bibliothèques, emplacements, connexions DB après bascule, autotag périmé, convert_job, cache."""
import os
import shutil
import threading
from types import SimpleNamespace

import pytest

from core import cache, libraries, paths, source_guard
from core import convert_job as cj
from core.db import Database
from core.exporter import ExportError, export_files
from core.libraries import LibraryError
from core.repositories import SourceFolderRepo
from tests.test_convert_job import corpus, make_design, pid, scan  # noqa: F401 - fixture `corpus`
from ui import autotag_service as at
from ui.convert_service import ConvertService


def ok(cond):
    return lambda: bool(cond())


def lib_with_source(tmp_path, name, parent="libs"):
    """Bibliothèque (non activée) dont la base déclare un dossier source."""
    lib = libraries.create(name, tmp_path / parent)
    src = tmp_path / f"src_{name}"
    src.mkdir()
    db = Database(lib.db_path)
    SourceFolderRepo(db).add(src)
    db.close_all()
    return lib, src


# --- 1. exclusion conversion <-> indexation <-> bibliothèque ------------------------------------------------------
def test_conversion_running_refuses_switch_merge_remove_datadir_and_indexing(ctx, tmp_path, corpus):
    svc = ConvertService(ctx)
    b = ctx.create_library("B", tmp_path / "libs")
    ctx.folders.add(corpus)
    newdir = tmp_path / "ailleurs"
    newdir.mkdir()
    svc._worker = object()                                  # conversion « en cours »
    try:
        for res in (ctx.switch_library(b.id), ctx.merge_libraries(b.id, ctx.library.id),
                    ctx.remove_library(b.id), ctx.change_data_dir(str(newdir))):
            assert isinstance(res, str) and "conversion" in res.lower()
        assert ctx.library.id != b.id and libraries.get(b.id) is not None
        refusals = []
        ctx.indexing.failed.connect(refusals.append)
        assert ctx.indexing.start() is False and not ctx.indexing.running
        assert refusals and "conversion" in refusals[-1].lower()
    finally:
        svc._worker = None
    assert ctx.switch_library(b.id) is None                  # la conversion finie, tout redevient possible


# --- 2. garde des sources : toutes les bibliothèques --------------------------------------------------------------
def test_guard_protects_sources_of_non_active_library(ctx, tmp_path):
    lib, src = lib_with_source(tmp_path, "Autre")
    assert ctx.library.id != lib.id
    with pytest.raises(source_guard.SourceWriteRefused):
        source_guard.assert_writable(src / "export.zip")
    f = tmp_path / "a.exp"
    f.write_bytes(b"EXP" * 30)
    with pytest.raises(ExportError) as e:
        export_files([str(f)], str(src))                      # export USB vers une source non active
    assert "dossier source" in str(e.value)
    source_guard.assert_writable(tmp_path / "libre" / "x.zip")


def test_guard_ignores_unavailable_or_unreadable_library_and_follows_changes(ctx, tmp_path):
    lib, src = lib_with_source(tmp_path, "Autre")
    assert str(src) in ctx._protected_sources()
    db = Database(lib.db_path)                                 # ajout d'un dossier : cache invalidé (signature)
    extra = tmp_path / "extra"
    extra.mkdir()
    SourceFolderRepo(db).add(extra)
    db.close_all()
    assert str(extra) in ctx._protected_sources()
    bad, bsrc = lib_with_source(tmp_path, "Cassee")
    bad.db_path.write_bytes(b"pas une base sqlite" * 50)       # base illisible
    libraries.invalidate_sources_cache()
    got = ctx._protected_sources()                             # aucune exception
    assert str(bsrc) not in got and str(src) in got
    shutil.rmtree(lib.data_dir)                                # bibliothèque indisponible
    assert str(src) not in ctx._protected_sources()


# --- 3. emplacement des bibliothèques -----------------------------------------------------------------------------
def test_create_refuses_location_inside_any_source(ctx, tmp_path):
    lib, src = lib_with_source(tmp_path, "Autre")              # source d'une bibliothèque NON active
    with pytest.raises(LibraryError) as e:
        libraries.create("Dedans", src / "sous")
    assert "dossier source" in str(e.value) and not (src / "sous").exists()
    mine = tmp_path / "mes_motifs"
    mine.mkdir()
    ctx.folders.add(mine)                                      # source de la bibliothèque active
    with pytest.raises(LibraryError):
        libraries.create("Dedans2", mine)
    assert libraries.create("Ailleurs", tmp_path / "libs").name == "Ailleurs"


def test_add_existing_refuses_inside_or_containing_source(ctx, tmp_path):
    lib, src = lib_with_source(tmp_path, "Autre")
    donor = libraries.create("Donneur", tmp_path / "libs")
    libraries.remove(donor.id)
    inside = src / "copie.broderielib"
    shutil.copytree(donor.data_dir, inside)
    with pytest.raises(LibraryError) as e:
        libraries.add_existing(inside)
    assert "dans le dossier source" in str(e.value)
    own = libraries.create("Englobante", tmp_path / "libs")     # sa propre source est dans son dossier
    db = Database(own.db_path)
    (own.data_dir / "motifs").mkdir()
    SourceFolderRepo(db).add(own.data_dir / "motifs")
    db.close_all()
    libraries.remove(own.id)
    with pytest.raises(LibraryError) as e:
        libraries.add_existing(own.data_dir)
    assert "contient le dossier source" in str(e.value)


def test_validate_source_refuses_overlap_with_any_library_data_dir(ctx, tmp_path):
    other = libraries.create("Autre", tmp_path / "libs")
    assert ctx.library.id != other.id
    assert "bibliothèque" in ctx.validate_source(str(other.data_dir / "dedans"))
    assert "bibliothèque" in ctx.validate_source(str(tmp_path / "libs"))        # contient le data_dir
    ok_dir = tmp_path / "motifs"
    ok_dir.mkdir()
    assert ctx.validate_source(str(ok_dir)) is None
    assert ctx.add_source(str(other.data_dir / "x")) is not None


# --- 4. connexions DB après bascule -------------------------------------------------------------------------------
def test_database_close_thread_closes_without_reopening(tmp_path):
    d = Database(tmp_path / "t.sqlite3")
    d.connection()
    assert len(d._all) == 1
    d.close_thread()
    assert d._all == [] and getattr(d._local, "conn", None) is None
    d.close_thread()                                             # idempotent
    d.close_all()


def test_thumb_job_on_old_database_leaves_no_open_connection(ctx, tmp_path, qapp, monkeypatch, qtbot):
    from ui import thumbs
    gate, entered = threading.Event(), threading.Event()
    old_db = ctx.db

    def slow_render(d, store, motif, size):
        d.connection().execute("SELECT 1")
        entered.set()
        gate.wait(10)
        d.connection().execute("SELECT 1")                       # rouvre une connexion après close_all()
        return None

    monkeypatch.setattr(thumbs, "render_image", slow_render)
    loader = thumbs.ThumbLoader(ctx)
    loader.request(SimpleNamespace(id=1, preview_id=None, preview_image=None), 64)
    assert entered.wait(5)
    b = ctx.create_library("B", tmp_path / "libs")
    assert ctx.switch_library(b.id) is None
    gate.set()
    qtbot.waitUntil(ok(lambda: ctx.runner.active_count == 0), timeout=5000)
    assert old_db._all == []                                     # aucune connexion rouverte et jamais fermée


# --- 5. autotag : job périmé --------------------------------------------------------------------------------------
class FakeWorker:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class FakeRunner:
    def __init__(self):
        self.jobs = []

    def submit(self, job, on_result=None, on_error=None, on_progress=None, on_message=None, on_finished=None,
               on_event=None):
        w = FakeWorker()
        self.jobs.append(SimpleNamespace(worker=w, result=on_result, error=on_error, finished=on_finished))
        return w


class MemSettings(dict):
    def set(self, k, v):
        self[k] = v


RES = SimpleNamespace(vision_available=False, processed=3, tags_added=2)


def test_stale_autotag_result_is_ignored_and_restart_is_queued(qapp):
    runner, settings = FakeRunner(), MemSettings()
    svc = at.AutoTagService(runner, lambda: "db", settings)
    events = []
    svc.finished.connect(lambda r: events.append("finished"))
    svc.changed.connect(lambda: events.append("changed"))
    svc.notice.connect(lambda m: events.append("notice"))
    assert svc.start() is True and len(runner.jobs) == 1
    svc.abandon()                                               # changement de bibliothèque
    assert runner.jobs[0].worker.cancelled and svc.running
    assert svc.start() is True and len(runner.jobs) == 1        # mis en file : l'ancien worker n'a pas fini
    runner.jobs[0].result(RES)                                   # résultat de l'ancienne bibliothèque
    assert events == [] and at.KEY_MODEL_NOTICE not in settings
    assert len(runner.jobs) == 2 and svc.running                 # relancé à la fin du job périmé
    runner.jobs[0].finished()                                    # fin tardive du premier : sans effet
    assert len(runner.jobs) == 2
    runner.jobs[1].result(RES)
    runner.jobs[1].finished()
    assert events == ["notice", "finished", "changed"] and settings[at.KEY_MODEL_NOTICE] is True
    assert not svc.running


def test_stale_autotag_error_frees_service_without_failed_signal(qapp):
    runner = FakeRunner()
    svc = at.AutoTagService(runner, lambda: "db", MemSettings())
    failed = []
    svc.failed.connect(failed.append)
    svc.start()
    svc.abandon()
    runner.jobs[0].error("base fermée")
    assert failed == [] and not svc.running
    assert svc.start() is True and len(runner.jobs) == 2


def test_model_notice_is_a_global_setting():
    from core.settings import GLOBAL_KEYS
    assert at.KEY_MODEL_NOTICE in GLOBAL_KEYS


# --- 6. troncature en octets --------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["é" * 150, "日本語" * 60, "a" * 400, "😀" * 80 + "x"])
def test_clean_stem_truncates_in_utf8_bytes(raw):
    s = cj._clean_stem(raw)
    assert 0 < len(s.encode("utf-8")) <= 200
    assert raw.startswith(s) and "�" not in s
    assert len((s + "-EXP99.EXP").encode("utf-8")) < 255


def test_clean_stem_cjk_cuts_on_character_boundary():
    assert cj._clean_stem("日" * 100) == "日" * 66               # 66 x 3 = 198 octets


# --- 7. temporaire unique -----------------------------------------------------------------------------------------
def test_part_names_are_unique_and_conversion_never_deletes_user_file(db, corpus):
    a, b = cj._part("/x/a.EXP"), cj._part("/x/a.EXP")
    assert a != b and str(os.getpid()) in a and a.endswith(".a.EXP.part")
    source_guard.allow_conversion_write(str(corpus / os.path.basename(a)), make_design(corpus / "s.pes"), temp=True)
    src = make_design(corpus / "fleur.pes")
    mine = corpus / ".fleur.EXP.part"                          # ancien nom de temporaire : fichier à l'utilisateur
    mine.write_bytes(b"A MOI")
    mine2 = corpus / ".fleur-EXP.EXP.part"
    mine2.write_bytes(b"A MOI AUSSI")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "fleur.pes")])[0]
    rep = cj.run_conversions([t])
    assert rep.results[0].ok and src.exists()
    assert mine.read_bytes() == b"A MOI" and mine2.read_bytes() == b"A MOI AUSSI"
    assert sorted(n for n in os.listdir(corpus) if n.endswith(".part")) == sorted([mine.name, mine2.name])


# --- 8. échec de création : ne supprime que ce qu'on a créé -------------------------------------------------------
def test_create_failure_removes_only_what_it_created(ctx, tmp_path, monkeypatch):
    parent = tmp_path / "libs"

    def boom(*_a, **_k):
        raise RuntimeError("base impossible")
    with monkeypatch.context() as m:
        m.setattr(libraries, "Database", boom)
        with pytest.raises(LibraryError):
            libraries.create("Echec", parent)
    assert not (parent / "Echec.broderielib").exists() and not parent.exists()
    # course : le dossier cible apparaît (créé par un tiers) entre le choix du nom et mkdir -> intact
    parent.mkdir()
    target = parent / "Course.broderielib"
    real_check = libraries.check_data_dir_location

    def racing(path, extra=None):
        real_check(path, extra)
        target.mkdir()
        (target / "precieux.txt").write_text("à garder")
    monkeypatch.setattr(libraries, "check_data_dir_location", racing)
    with pytest.raises(LibraryError):
        libraries.create("Course", parent)
    assert (target / "precieux.txt").read_text() == "à garder"


# --- 9. identifiant de cache validé -------------------------------------------------------------------------------
def test_remove_library_cache_validates_identifier(tmp_path):
    marker = paths.cache_dir() / "important.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("x")
    for bad in ("..", "../..", "", "libXYZ", "lib0123456789/..", "autre", None):
        cache.remove_library_cache(bad)
    assert marker.exists() and paths.cache_dir().is_dir()
    d = paths.library_thumbs_dir("lib0123456789")
    (d / "ab").mkdir(parents=True)
    (d / "ab" / "x.png").write_bytes(b"p")
    cache.remove_library_cache("lib0123456789")
    assert not d.exists() and marker.exists()


def test_new_library_ids_match_cache_pattern(ctx, tmp_path):
    lib = libraries.create("X", tmp_path / "libs")
    assert cache._LIB_ID.fullmatch(lib.id)


# --- 11. accessibilité --------------------------------------------------------------------------------------------
def test_accessible_names_machine_overlay_and_tag_tree(qapp):
    from PySide6.QtWidgets import QWidget
    from ui.widgets.machine_dock import MachineOverlay
    from ui.widgets.tag_tree import TagTree
    host = QWidget()
    assert MachineOverlay(host).accessibleName() == "Machine"
    assert TagTree().accessibleName() == "Familles de mots-clés"
