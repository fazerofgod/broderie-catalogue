"""Collections / projets et fusionnés exclus de la grille."""
import pytest

from core.models import Filtres
from core.repos import CollectionRepo, MergeRepo, MotifRepo
from core.repositories import RepoError
from tests.helpers_send import make_pattern
from tests.test_embroidery import add_pattern
from tests.test_work_queue import _ids


def _two(db, tmp_path):
    out = []
    for i in range(2):
        f = tmp_path / "s" / f"c{i}.exp"
        make_pattern(f, seed=i + 1)
        out.append(add_pattern(db, f))
    return out


def test_merge_chain_repoints_previous_merges(db, tmp_path):
    a, b = _two(db, tmp_path)
    f = tmp_path / "s" / "c2.exp"
    make_pattern(f, seed=3)
    k = add_pattern(db, f)
    m = MergeRepo(db)
    m.merge(b, [a])                                       # a -> b
    m.merge(k, [b])                                       # b -> k : a suit vers k
    kept = {r.merged_id: r.kept_id for r in m.list()}
    assert kept == {a: k, b: k} and _ids(db) == [k]


def test_collection_crud_filter_counts(db, tmp_path):
    a, b = _two(db, tmp_path)
    r = CollectionRepo(db)
    col = r.create("Noël")
    proj = r.create("Nappe", "project")
    with pytest.raises(RepoError):
        r.create("noël")
    assert r.add(col.id, [a, b, a]) == 2 and r.add(proj.id, [a]) == 1
    assert _ids(db, collection_id=col.id) == sorted([a, b]) and _ids(db, collection_id=proj.id) == [a]
    assert {x.name: x.count for x in r.list()} == {"Nappe": 1, "Noël": 2}
    assert [x.name for x in r.list("project")] == ["Nappe"]
    assert [x.name for x in r.collections_of(a)] == ["Nappe", "Noël"]
    r.rename(col.id, "Fêtes")
    assert r.remove(col.id, [b]) == 1 and r.list()[0].count == 1
    MergeRepo(db).merge(b, [a])
    assert all(x.count == 0 for x in r.list())           # fusionné : plus compté
    r.delete(col.id)
    assert [x.name for x in r.list()] == ["Nappe"]


def test_merged_excluded_and_restored(db, tmp_path):
    a, b = _two(db, tmp_path)
    m = MergeRepo(db)
    sha = m.merge(a, [b])
    assert len(sha) == 1 and _ids(db) == [a] and MotifRepo(db).count() == 1
    assert [x.merged_id for x in m.list()] == [b]
    with pytest.raises(RepoError):
        m.merge(b, [a])                                   # le conservé ne peut pas être un fusionné
    assert m.unmerge(sha[0]) and _ids(db) == sorted([a, b]) and not m.unmerge(sha[0])
