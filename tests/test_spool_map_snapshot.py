"""SpoolMapRepo.snapshot / restore / apply_to."""
import pytest

from core.repos.spool_map import SpoolMapRepo


@pytest.fixture
def repo(db):
    c = db.connection()
    for i in (1, 2, 3):
        c.execute("INSERT INTO pattern(sha256,title,color_count) VALUES(?,?,?)", (str(i), f"p{i}", 2 if i < 3 else 1))
    return SpoolMapRepo(db)


def test_snapshot_apply_restore(repo):
    repo.set_assignments(1, {0: "a", 1: "b"})
    repo.set_assignments(2, {0: "z"})
    snap = repo.snapshot([1, 2, 3])
    assert snap == {1: {0: "a", 1: "b"}, 2: {0: "z"}, 3: {}}
    assert repo.apply_to({0: "x", 1: "y"}, [2, 3]) == ([2, 3], 0)
    assert repo.get_assignments(2) == {0: "x", 1: "y"} and repo.get_assignments(3) == {0: "x"}   # bloc 1 absent de 3
    repo.restore(snap)
    assert [repo.get_assignments(i) for i in (1, 2, 3)] == [{0: "a", 1: "b"}, {0: "z"}, {}]


def test_apply_to_skips_incompatible_targets(repo):
    repo.db_unknown = repo._c.execute("INSERT INTO pattern(sha256,title) VALUES('9','inconnu')").lastrowid
    done, skipped = repo.apply_to({0: "x"}, [1, 3, repo.db_unknown], color_count=2)
    assert (done, skipped) == ([1], 2) and repo.get_assignments(3) == {}
