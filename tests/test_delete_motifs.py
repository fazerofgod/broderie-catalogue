"""Suppression de motifs : retrait du catalogue (exclusion respectée par l'indexation), corbeille, échec partiel."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QFile

from core import grouping
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.repos import MotifRepo
from core.repositories import SourceFolderRepo
from tests.helpers_send import make_pattern
from ui import delete_motifs, dialogs


@pytest.fixture
def lib(db, tmp_path):
    root = tmp_path / "lib"
    for name, seed in (("rose", 1), ("tulipe", 2), ("lilas", 3)):
        make_pattern(root / f"{name}.exp", seed=seed, n=60)
    make_pattern(root / "rose.pes", seed=1, n=60)          # variante de « rose »
    SourceFolderRepo(db).add(str(root))
    Indexer(db).scan()
    Analyzer(db).run()
    grouping.apply(db)
    return root, MotifRepo(db), db


def titles(repo):
    return sorted(m.title for m in repo.query())


def unit(repo, title):
    return next(m.id for m in repo.query() if m.title == title)


def test_remove_units_deletes_rows_and_exclusion_survives_rescan(lib):
    root, repo, db = lib
    assert titles(repo) == ["lilas", "rose", "tulipe"]
    n_pat = db.connection().execute("SELECT count(*) FROM pattern").fetchone()[0]
    assert repo.remove_units([unit(repo, "rose")], exclude=True) >= 1
    assert db.connection().execute("SELECT count(*) FROM pattern").fetchone()[0] < n_pat
    assert db.connection().execute("SELECT count(*) FROM excluded_path").fetchone()[0] == 2     # .exp et .pes
    assert db.connection().execute("SELECT count(*) FROM pattern_file").fetchone()[0] == 2   # cascade FK
    Indexer(db).scan()
    assert titles(repo) == ["lilas", "tulipe"]                  # pas revenu ; les fichiers sont intacts
    assert (root / "rose.exp").exists() and (root / "rose.pes").exists()


def test_include_paths_brings_removed_pattern_back(lib):
    root, repo, db = lib
    repo.remove_units([unit(repo, "rose")], exclude=True)
    assert repo.excluded_paths() == sorted([str(root / "rose.exp"), str(root / "rose.pes")])
    assert repo.include_paths(repo.excluded_paths()) == 2 and repo.excluded_paths() == []
    Indexer(db).scan()                                  # comme IndexingService : scan, analyse, regroupement
    Analyzer(db).run()
    grouping.apply(db)
    assert titles(repo) == ["lilas", "rose", "tulipe"]


def test_excluded_widget_reincludes_checked_files(lib, qtbot, monkeypatch):
    from types import SimpleNamespace
    from ui.widgets.settings import libraries as page
    root, repo, db = lib
    repo.remove_units([unit(repo, "rose"), unit(repo, "lilas")], exclude=True)
    started = []
    ctx = SimpleNamespace(db=db, indexing=SimpleNamespace(start=lambda: started.append(1) or True))
    w = page.ExcludedWidget(ctx)
    qtbot.addWidget(w)
    assert w.manage_btn.isEnabled() and "3" in w.label.text()

    def pick(dlg):                                      # décoche tout sauf « lilas »
        for i in range(dlg.list.count()):
            it = dlg.list.item(i)
            if "lilas" not in it.text():
                it.setCheckState(page.Qt.CheckState.Unchecked)
        return page.QDialog.DialogCode.Accepted
    monkeypatch.setattr(page.ExcludedDialog, "exec", pick)
    assert w.manage() and started == [1]
    assert repo.excluded_paths() == sorted([str(root / "rose.exp"), str(root / "rose.pes")])
    assert "2" in w.label.text()


def test_without_exclusion_the_pattern_comes_back(lib):
    root, repo, db = lib
    repo.remove_units([unit(repo, "tulipe")])
    assert titles(repo) == ["lilas", "rose"]
    Indexer(db).scan()
    assert titles(repo) == ["lilas", "rose", "tulipe"]


def test_trash_moves_all_variants_and_removes(lib, monkeypatch):
    root, repo, db = lib
    moved = []
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: moved.append(p) or True))
    rose = unit(repo, "rose")
    assert len(repo.unit_files([rose])[rose]) == 2
    removed, failed = delete_motifs.trash_units(repo, [rose])
    assert removed >= 1 and failed == []
    assert sorted(p.rsplit(".", 1)[1] for p in moved) == ["exp", "pes"]
    assert titles(repo) == ["lilas", "tulipe"]


def test_partial_trash_failure_keeps_the_failed_pattern(lib, monkeypatch):
    root, repo, db = lib
    bad = str(root / "tulipe.exp")
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: p != bad))
    removed, failed = delete_motifs.trash_units(repo, [unit(repo, "rose"), unit(repo, "tulipe")])
    assert failed == [bad]
    assert titles(repo) == ["lilas", "tulipe"]                  # tulipe conservé, rose retiré


def test_trash_selection_confirms_and_is_never_stacked(lib, monkeypatch, qapp):
    root, repo, db = lib
    said, moved = [], []
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: moved.append(p) or True))
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    assert not delete_motifs.trash_selection(None, repo, [unit(repo, "rose")], said.append)
    assert titles(repo) == ["lilas", "rose", "tulipe"] and not moved
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert delete_motifs.trash_selection(None, repo, [unit(repo, "rose")], said.append)
    assert titles(repo) == ["lilas", "tulipe"] and said


def test_trash_not_undoable(lib, monkeypatch, qapp):
    from PySide6.QtGui import QUndoStack
    root, repo, db = lib
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: True))
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    stack = QUndoStack()
    assert delete_motifs.trash_selection(None, repo, [unit(repo, "rose")], lambda *a: None)
    assert stack.count() == 0 and not stack.canUndo()          # la corbeille n'a pas de commande Annuler


def _rich(db, repo, title):
    """Motif garni dans toutes les tables dépendantes ; retourne son unité."""
    from core.repos import TagRepo
    c = db.connection()
    u = unit(repo, title)
    pid = c.execute("SELECT id FROM pattern WHERE unit_id=? ORDER BY id LIMIT 1", (u,)).fetchone()[0]
    sha = c.execute("SELECT sha256 FROM pattern WHERE id=?", (pid,)).fetchone()[0]
    tags = TagRepo(db)
    tags.assign(tags.ensure("fleur").id, [pid])
    repo.set_notes(pid, "ma note")
    repo.set_favorite([pid], True)
    c.execute("INSERT INTO collection(name) VALUES('Mariage')")
    c.execute("INSERT INTO collection_item(collection_id, pattern_id) SELECT id, ? FROM collection", (pid,))
    c.execute("INSERT INTO work_queue(pattern_id, position) VALUES(?, 1)", (pid,))
    c.execute("INSERT INTO pattern_orientation(pattern_id, quarter_turns, source) VALUES(?, 1, 'manual')", (pid,))
    c.execute("INSERT INTO pattern_spool(pattern_id, block_index, spool_id) VALUES(?, 0, 'x')", (pid,))
    c.execute("INSERT INTO pattern_fix(pattern_id, scale) VALUES(?, 1.5)", (pid,))
    c.execute("INSERT INTO pattern_vision(pattern_id, version, embedding) VALUES(?, 'v', x'0102')", (pid,))
    c.execute("INSERT INTO color_block(pattern_id, idx, origin, rgb) VALUES(?, 0, 'manual', 255)", (pid,))
    c.execute("INSERT INTO pattern_origin(sha256, site, item_key) VALUES(?, 'site', 'k')", (sha,))
    c.execute("INSERT INTO send_history(pattern_id, pattern_sha256, remote_name, target, started_at, status) "
              "VALUES(?, ?, 'r', 't', '2026-01-01', 'ok')", (pid, sha))
    c.execute("INSERT INTO embroidery_log(pattern_id, sha256, title) VALUES(?, ?, 'x')", (pid, sha))
    return u


TABLES = ("pattern", "pattern_file", "pattern_tag", "collection_item", "work_queue", "pattern_orientation",
          "pattern_spool", "pattern_fix", "pattern_vision", "color_block", "pattern_origin", "companion_file")


def _dump(db):
    c = db.connection()
    out = {t: sorted(tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY 1, 2")) for t in TABLES}
    for t in ("send_history", "embroidery_log"):
        out[t] = sorted(tuple(r) for r in c.execute(f"SELECT * FROM {t}"))
    out["excluded"] = [r[0] for r in c.execute("SELECT path FROM excluded_path")]
    return out


def test_remove_undo_restores_all_tables(lib):
    root, repo, db = lib
    u = _rich(db, repo, "rose")
    before = _dump(db)
    snap = repo.remove_units_undoable([u], exclude=True)
    gone = _dump(db)
    assert gone["pattern_tag"] == [] and gone["excluded"] and gone["pattern_origin"] == []
    assert all(r[1] is None for r in gone["send_history"])                 # SET NULL
    assert repo.restore_units(snap) == (len(snap.patterns), 0)
    after = _dump(db)
    assert after["excluded"] == [] and after == {**before, "excluded": []}  # lignes identiques, même id
    assert db.connection().execute("PRAGMA foreign_key_check").fetchall() == []


def test_remove_undo_after_reindex_same_sha(lib):
    root, repo, db = lib
    u = unit(repo, "tulipe")
    snap = repo.remove_units_undoable([u])                                  # sans exclusion : la réindexation le ramène
    Indexer(db).scan()
    Analyzer(db).run()
    n = db.connection().execute("SELECT count(*) FROM pattern").fetchone()[0]
    assert repo.restore_units(snap) == (0, len(snap.patterns))              # sha déjà présent : sauté, pas de doublon
    assert db.connection().execute("SELECT count(*) FROM pattern").fetchone()[0] == n


def test_remove_undo_id_conflict(lib):
    root, repo, db = lib
    c = db.connection()
    u = _rich(db, repo, "rose")
    old = [r[0] for r in c.execute("SELECT id FROM pattern WHERE unit_id=?", (u,))]
    snap = repo.remove_units_undoable([u], exclude=True)
    c.execute("INSERT INTO pattern(id, sha256, title) VALUES(?, 'intrus', 'intrus')", (old[0],))   # id réutilisé
    assert repo.restore_units(snap) == (len(old), 0)
    new = c.execute("SELECT id FROM pattern WHERE sha256=?", (snap.patterns[0]["sha256"],)).fetchone()[0]
    assert new != old[0]
    assert c.execute("SELECT count(*) FROM pattern_tag WHERE pattern_id=?", (new,)).fetchone()[0] == 1
    assert c.execute("SELECT count(*) FROM pattern_file WHERE pattern_id=?", (new,)).fetchone()[0] >= 1
    assert c.execute("SELECT pattern_id FROM send_history").fetchone()[0] == new
    assert c.execute("SELECT count(*) FROM pattern_file WHERE pattern_id=?", (old[0],)).fetchone()[0] == 0


def test_remove_undo_redo_cycle(lib, qapp):
    from PySide6.QtGui import QUndoStack
    from ui.undo_commands import RemoveUnitsCmd
    root, repo, db = lib
    u = _rich(db, repo, "rose")
    seen, stack = [], QUndoStack()
    stack.push(RemoveUnitsCmd(repo, [u], lambda: seen.append(1)))
    assert titles(repo) == ["lilas", "tulipe"] and len(seen) == 1           # un seul rafraîchissement au push
    assert "Retirer" in stack.undoText()
    stack.undo()
    assert titles(repo) == ["lilas", "rose", "tulipe"] and repo.excluded_paths() == []
    stack.redo()
    assert titles(repo) == ["lilas", "tulipe"] and len(repo.excluded_paths()) == 2
    stack.undo()
    assert titles(repo) == ["lilas", "rose", "tulipe"]
    assert db.connection().execute("SELECT count(*) FROM pattern_tag").fetchone()[0] == 1
