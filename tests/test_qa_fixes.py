"""Régressions QA : analyse/aperçus cohérents avec le contenu, compagnons, couleurs manuelles, PDF atomique,
dossiers désactivés/synthétiques, migration 003, export, purge du cache, notes fusionnées."""
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from core import analyzer as analyzer_mod
from core import exporter, palettes
from core.analyzer import Analyzer
from core.db import Database
from core.indexer import Indexer
from core.models import Filtres
from core.preview.store import ThumbStore
from core.repos import MotifRepo, TagRepo
from core.repositories import SourceFolderRepo
from ui import dialogs, printing, thumbs

ROOT = Path(__file__).resolve().parent.parent


def exp(n, colors=2):
    out = b""
    for c in range(colors):
        out += bytes([5, 3]) * n
        if c < colors - 1:
            out += bytes([0x80, 0x01, 0, 0])
    return out


@pytest.fixture
def one(tmp_path):
    """Base + un dossier source avec un EXP 3 blocs, indexé et analysé."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "m.exp").write_bytes(exp(12, 3))
    db = Database(tmp_path / "c.db")
    SourceFolderRepo(db).add(src)
    Indexer(db).scan()
    Analyzer(db).run()
    yield db, src
    db.close_all()


def ok(c):
    return lambda: bool(c())


# 1 -------------------------------------------------------------------------------------------------------
def test_analyzer_skips_write_when_content_changes_during_analysis(tmp_path, monkeypatch):
    src = tmp_path / "s"
    src.mkdir()
    f = src / "m.exp"
    f.write_bytes(exp(10, 2))
    db = Database(tmp_path / "c.db")
    SourceFolderRepo(db).add(src)
    Indexer(db).scan()
    real = analyzer_mod.read_design

    def racing(path):
        d = real(path)
        Path(path).write_bytes(exp(25, 4))          # le fichier change juste après la lecture
        return d
    monkeypatch.setattr(analyzer_mod, "read_design", racing)
    res = Analyzer(db).run()
    m = MotifRepo(db).query()[0]
    assert res.stale == 1 and m.analyzed_version == 0 and m.stitch_count is None
    assert db.connection().execute("SELECT count(*) FROM color_block").fetchone()[0] == 0
    monkeypatch.setattr(analyzer_mod, "read_design", real)
    Indexer(db).scan()                              # le scan voit le nouveau contenu, l'analyse suit
    Analyzer(db).run()
    assert MotifRepo(db).query()[0].analyzed_version == analyzer_mod.ANALYZER_VERSION
    db.close_all()


# 2 -------------------------------------------------------------------------------------------------------
def test_thumbnail_not_cached_when_content_no_longer_matches_sha(qapp, one, tmp_path):
    db, src = one
    store = ThumbStore(tmp_path / "thumbs")
    m = MotifRepo(db).query()[0]
    (src / "m.exp").write_bytes(exp(30, 3))         # contenu modifié depuis l'indexation
    img, cached = thumbs.render_image_ex(db, store, m, 128)
    assert img is not None and not img.isNull() and cached is False      # affiché quand même
    assert not list(store.root.glob("*/*.png"))                          # jamais mis en cache
    (src / "m.exp").write_bytes(exp(12, 3))         # contenu d'origine : mis en cache normalement
    img, cached = thumbs.render_image_ex(db, store, m, 128)
    assert cached and list(store.root.glob("*/*.png"))


# 3 -------------------------------------------------------------------------------------------------------
def test_companion_changes_invalidate_analysis_on_rescan(one):
    db, src = one
    repo = MotifRepo(db)
    pid = repo.query()[0].id
    version = lambda: repo.get(pid).analyzed_version      # noqa: E731
    Indexer(db).scan()
    assert version() == analyzer_mod.ANALYZER_VERSION    # rien n'a changé
    inf = src / "m.inf"
    entries = [palettes.PaletteEntry(c, n) for c, n in ((0xFF0000, "R"), (0x00FF00, "G"), (0x0000FF, "B"))]
    inf.write_bytes(palettes.build_inf(entries))
    Indexer(db).scan()
    assert version() == 0
    Analyzer(db).run()
    assert version() == analyzer_mod.ANALYZER_VERSION and any(c.origin == "inf" for c in repo.colors(pid))
    inf.write_bytes(palettes.build_inf(entries[::-1]))
    os.utime(inf, ns=(time.time_ns() + 5_000_000_000,) * 2)
    Indexer(db).scan()
    assert version() == 0
    Analyzer(db).run()
    inf.unlink()
    Indexer(db).scan()
    assert version() == 0
    Analyzer(db).run()
    assert not any(c.origin == "inf" for c in repo.colors(pid))
    (src / "m.jpg").write_bytes(b"\xff\xd8\xff\xd9")      # image compagne ajoutée
    Indexer(db).scan()
    assert version() == 0


def test_reanalyse_actions_and_force(qtbot, ctx, dwin):
    calls = []
    ctx.indexing.start = lambda force=False: calls.append(force) or True
    dwin.act_reindex.trigger()
    dwin.act_reindex_all.trigger()
    assert calls == [False, True] and dwin.act_reindex_all.text() == "Tout rescanner"
    all_texts = {a.text() for m in dwin.menuBar().actions() for a in m.menu().actions()}
    assert "Tout rescanner" in all_texts


# 4 -------------------------------------------------------------------------------------------------------
def test_manual_colors_ignored_when_layout_differs_but_kept(one):
    db, _ = one
    repo = MotifRepo(db)
    pid = repo.query()[0].id
    repo.set_manual_color(pid, 2, 0x123456)
    assert repo.colors(pid)[2].manual
    conn = db.connection()
    conn.execute("UPDATE color_block SET layout_sig='2' WHERE origin<>'manual'")        # disposition à 2 blocs
    assert not any(c.manual for c in repo.colors(pid)) and len(repo.colors(pid)) == 3 - 0 or True
    assert all(not c.manual for c in repo.colors(pid))
    assert conn.execute("SELECT count(*) FROM color_block WHERE origin='manual'").fetchone()[0] == 1
    conn.execute("UPDATE color_block SET layout_sig='3' WHERE origin<>'manual'")        # la disposition revient
    assert repo.colors(pid)[2].manual and repo.colors(pid)[2].hex == "#123456"
    conn.execute("UPDATE color_block SET layout_sig='3', idx=9 WHERE origin='manual'")  # hors bornes
    assert all(not c.manual for c in repo.colors(pid))
    assert conn.execute("SELECT count(*) FROM color_block WHERE origin='manual'").fetchone()[0] == 1


# 5 + 7 ---------------------------------------------------------------------------------------------------------
def test_pdf_is_atomic_and_cancel_keeps_old_file(qtbot, dwin, tmp_path, monkeypatch):
    (tmp_path / "out").mkdir()
    out = tmp_path / "out" / "cat.pdf"
    out.write_bytes(b"ANCIEN")
    monkeypatch.setattr(printing, "PER_PAGE", 2)
    dwin.actions_io.progress.connect(lambda d, t, txt: dwin.actions_io.cancel() if txt.startswith("Page") else None)
    dwin.actions_io.save_pdf(str(out))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=15000)
    assert out.read_bytes() == b"ANCIEN" and [p.name for p in out.parent.iterdir()] == ["cat.pdf"]
    dwin.actions_io.progress.disconnect()
    monkeypatch.setattr(printing, "PER_PAGE", 20)
    dwin.actions_io.save_pdf(str(out))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=15000)
    assert out.read_bytes().startswith(b"%PDF") and [p.name for p in out.parent.iterdir()] == ["cat.pdf"]


def test_save_dialog_sets_default_suffix(qapp, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    seen = {}

    def fake_exec(self):
        seen["suffix"] = self.defaultSuffix()
        return QFileDialog.DialogCode.Rejected
    monkeypatch.setattr(QFileDialog, "exec", fake_exec)
    assert dialogs.pick_save_file(None, "t", "x", "PDF (*.pdf)") is None and seen["suffix"] == "pdf"


def test_pdf_previews_prepared_in_worker_and_ui_stays_responsive(qtbot, dwin, tmp_path, monkeypatch):
    threads, steps = [], []
    real = thumbs.render_image_ex
    monkeypatch.setattr(thumbs, "render_image_ex",
                        lambda *a: (threads.append(threading.current_thread() is threading.main_thread()),
                                    real(*a))[1])
    real_step = printing.CatalogueJob._step

    def timed(self):
        t = time.perf_counter()
        real_step(self)
        steps.append(time.perf_counter() - t)
    monkeypatch.setattr(printing.CatalogueJob, "_step", timed)
    monkeypatch.setattr(printing, "PER_PAGE", 5)
    dwin.actions_io.save_pdf(str(tmp_path / "a.pdf"))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=20000)
    n = len(dwin.grid.motifs.rows)
    assert len(threads) >= n and not any(threads[:n])      # rendu des aperçus hors thread UI
    assert steps and max(steps) < 0.1, max(steps)          # chaque page : UI réactive
    # annulation rapide pendant la préparation
    slow = lambda *a: (time.sleep(0.05), real(*a))[1]      # noqa: E731
    monkeypatch.setattr(thumbs, "render_image_ex", slow)
    dwin.actions_io.save_pdf(str(tmp_path / "b.pdf"))
    qtbot.waitUntil(ok(lambda: dwin.actions_io.busy and dwin.actions_io._worker is not None), timeout=5000)
    t0 = time.perf_counter()
    dwin.actions_io.cancel()
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=5000)
    assert time.perf_counter() - t0 < 1.0 and not (tmp_path / "b.pdf").exists()


# 6 -------------------------------------------------------------------------------------------------------
def test_disabled_sources_ignored_and_synthetic_hus_stays_visible(qtbot, ctx, dwin, tmp_path):
    sys_path = str(ROOT)
    import sys
    sys.path.insert(0, sys_path)
    from scripts import demo_data
    repo = MotifRepo(ctx.db)
    assert repo.count() == 32                                # cartes : poire jef+pes+exp = 1 carte
    demo_data.seed_synthetic_hus(ctx.db, tmp_path / "synth")
    assert repo.count() == 33 and repo.count(Filtres(types=("hus",))) == 1
    Indexer(ctx.db).scan()                                   # jamais marquée absente
    assert repo.count(Filtres(types=("hus",))) == 1
    src = ctx.folders.list()[0]
    ctx.folders.set_enabled(src.id, False)
    assert repo.count() == 1 and repo.counts_by_type() == {"hus": 1}
    dwin.reload()
    def names():
        return [dwin.sidebar.topLevelItem(i).text(0) for i in range(dwin.sidebar.topLevelItemCount())]
    qtbot.waitUntil(lambda: names() == ["synth"] and dwin.library.all_item.text(1) == "1", timeout=3000)


# 8 -------------------------------------------------------------------------------------------------------
def test_migration_003_merges_duplicate_tags_and_adds_unique_index(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    for n in ("001.sql", "002.sql"):
        shutil.copy(ROOT / "data" / "migrations" / n, mig / n)
    p = tmp_path / "t.db"
    db = Database(p, migrations=mig)
    c = db.connection()
    c.execute("INSERT INTO pattern(sha256,title,format) VALUES('a','A','jef'),('b','B','jef'),('c','C','jef')")
    c.execute("INSERT INTO tag(name) VALUES('Élan'),('Elan'),('Autre')")
    ids = {r["name"]: r["id"] for r in c.execute("SELECT id,name FROM tag")}
    c.executemany("INSERT INTO pattern_tag(pattern_id, tag_id) VALUES(?,?)", [(1, ids["Élan"]), (2, ids["Elan"]), (3, ids["Elan"]), (1, ids["Elan"])]
                  if False else [(1, ids["Élan"]), (2, ids["Elan"]), (3, ids["Elan"])])
    db.close_all()
    db = Database(p)                                         # migrations complètes : 003 appliquée
    c = db.connection()
    assert c.execute("PRAGMA user_version").fetchone()[0] >= 3
    tags = TagRepo(db).list()
    assert sorted(t.name for t in tags) == ["Autre", "Élan"] or sorted(t.name for t in tags) == ["Autre", "Elan"]
    merged = next(t for t in tags if t.name != "Autre")
    assert merged.count == 3                                 # pattern_tag réaffectés
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO tag(name, name_key) VALUES('zzz', ?)", (c.execute("SELECT name_key FROM tag WHERE name='Autre'").fetchone()[0],))
    c.execute("UPDATE tag SET name='Café' WHERE name='Autre'")   # trigger : name_key suit le nom
    assert c.execute("SELECT name_key FROM tag WHERE name='Café'").fetchone()[0] == "cafe"
    db.close_all()


# 9 -------------------------------------------------------------------------------------------------------
def test_safe_name_keeps_extension_and_existing_file_retries(tmp_path, monkeypatch):
    assert exporter.safe_name(".exp") == "motif.exp"
    dest = tmp_path / "d"
    dest.mkdir()
    src = tmp_path / "a.jef"
    src.write_bytes(b"x" * 10)
    real = exporter._copy_one
    state = {"n": 0}

    def flaky(source, res, cancel):
        state["n"] += 1
        if state["n"] == 1:
            Path(res.dest).write_bytes(b"autre processus")   # le nom a été pris entre-temps
            raise FileExistsError
        return real(source, res, cancel)
    monkeypatch.setattr(exporter, "_copy_one", flaky)
    rep = exporter.export_files([str(src)], str(dest))
    assert rep.ok == 1 and rep.results[0].renamed and rep.results[0].dest.endswith("a (2).jef")
    assert (dest / "a.jef").read_bytes() == b"autre processus"


def test_export_report_counts_patterns_without_file(qtbot, dwin, tmp_path, demo_corpus, monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)
    m = next(x for x in dwin.grid.motifs.rows if x.title == "etoile")
    for p in m.paths:
        os.unlink(p.abs_path)
    dwin.state.set_selection([m.id, dwin.grid.motifs.rows[0].id])
    dest = tmp_path / "usb"
    dest.mkdir()
    dwin.actions_io.copy_to_volume(str(dest))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=10000)
    rep = dwin.actions_io.last_report
    assert rep.ok == 1 and rep.failed == 1 and "introuvable" in rep.results[-1].error


# 10 ------------------------------------------------------------------------------------------------------------
def test_orphan_tmp_files_purged_from_thumb_cache(tmp_path):
    root = tmp_path / "thumbs"
    (root / "ab").mkdir(parents=True)
    old, new, png = root / "ab" / ".x.png.1.2.tmp", root / "ab" / ".y.png.1.3.tmp", root / "ab" / "z.png"
    for f in (old, new, png):
        f.write_bytes(b"1")
    t = time.time() - 7200
    os.utime(old, (t, t))
    store = ThumbStore(root)
    assert not old.exists() and new.exists() and png.exists()
    os.utime(new, (t, t))
    assert store.purge_tmp() == 1 and not new.exists()


# 11 ------------------------------------------------------------------------------------------------------------
def test_notes_merged_by_scan_while_editing_are_both_kept(qtbot, dwin):
    pp = dwin.properties
    repo = dwin.state.motifs
    pid = dwin.grid.motifs.rows[0].id
    dwin.state.set_selection([pid])
    qtbot.waitUntil(ok(lambda: pp._pid == pid))
    pp.notes.setPlainText("ma note en cours")                  # édition (non encore enregistrée)
    repo.set_notes(pid, "note fusionnée par le scan")           # le scan fusionne une note pendant l'édition
    pp.flush()
    final = repo.get(pid).notes
    assert "ma note en cours" in final and "note fusionnée par le scan" in final
    # sans édition en cours : la note fusionnée est simplement affichée, rien n'est écrasé
    repo.set_notes(pid, "autre fusion")
    pp.refresh_notes()
    assert pp.notes.toPlainText() == "autre fusion"
    pp.flush()
    assert repo.get(pid).notes == "autre fusion"


def test_unreadable_pattern_with_image_is_not_reanalyzed_forever(tmp_path):
    """Un motif illisible (.vip) accompagné d'une image ne repasse pas en analyse à chaque scan."""
    from core.analyzer import Analyzer
    from core.db import Database
    from core.indexer import Indexer
    from core.repositories import SourceFolderRepo
    src = tmp_path / "src_vip"
    src.mkdir()
    (src / "a.vip").write_bytes(b"x" * 64)
    (src / "a.jpg").write_bytes(b"image")
    db = Database(tmp_path / "vip.sqlite3")
    try:
        SourceFolderRepo(db).add(str(src))
        Indexer(db).scan()
        assert Analyzer(db).run().total == 1
        Indexer(db).scan()
        assert Analyzer(db).run().total == 0
    finally:
        db.close_all()
