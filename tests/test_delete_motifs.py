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


def test_delete_selection_flow(lib, monkeypatch, qapp):
    root, repo, db = lib
    said = []
    monkeypatch.setattr(dialogs, "ask_remove", lambda *a, **k: None)
    assert not delete_motifs.delete_selection(None, repo, [unit(repo, "rose")], said.append)
    assert titles(repo) == ["lilas", "rose", "tulipe"]
    monkeypatch.setattr(dialogs, "ask_remove", lambda *a, **k: "keep")
    assert delete_motifs.delete_selection(None, repo, [unit(repo, "rose")], said.append)
    assert titles(repo) == ["lilas", "tulipe"] and said
