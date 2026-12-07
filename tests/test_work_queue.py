"""File de travail, filtres only_ids / work_queue_only, ordre conseillé."""
from core import spools, work_order
from core.models import Filtres
from core.repos import MotifRepo, SpoolMapRepo, WorkQueueRepo
from tests.helpers_send import make_pattern
from tests.test_embroidery import add_pattern, write


def _ids(db, **kw):
    where, args = MotifRepo._where(Filtres(**kw))
    return sorted(r[0] for r in db.connection().execute(f"SELECT p.id FROM pattern p{where}", args))


def _three(db, tmp_path):
    out = []
    for i in range(3):
        f = tmp_path / "s" / f"m{i}.exp"
        make_pattern(f, seed=i + 1, n=80 + 20 * i)
        out.append(add_pattern(db, f))
    return out


def test_queue_order_and_filters(db, tmp_path):
    a, b, c = _three(db, tmp_path)
    q = WorkQueueRepo(db)
    assert q.add([c, a, c, 999]) == 2 and q.ids() == [c, a] and q.contains(a) and not q.contains(b)
    assert q.add([b, a]) == 1 and q.ids() == [c, a, b]
    q.reorder([b, c])
    assert q.ids() == [b, c, a]
    assert _ids(db, work_queue_only=True) == sorted([a, b, c])
    q.remove([b, c])
    assert q.ids() == [a] and _ids(db, work_queue_only=True) == [a]
    assert _ids(db, only_ids=(c, a)) == sorted([a, c])
    q.clear()
    assert q.ids() == [] and _ids(db, work_queue_only=True) == []


def test_suggested_order_reduces_changes(db, tmp_path):
    store = spools.SpoolStore(tmp_path / "sp.json")
    sp = [store.add(rgb=c, brand="X", ref=str(i)) for i, c in enumerate(("#ff0000", "#00ff00", "#0000ff", "#ffff00"))]
    ids = []
    for i, (s0, s1) in enumerate([(0, 1), (2, 3), (0, 1), (2, 3)]):          # A B A' B' : alterne
        f = tmp_path / "s" / f"o{i}.exp"
        make_pattern(f, seed=i + 1)
        pid = add_pattern(db, f)
        SpoolMapRepo(db).set_assignments(pid, {0: sp[s0].id, 1: sp[s1].id})
        ids.append(pid)
    base = sum(work_order.thread_changes(db, store, ids))
    order = work_order.suggested_order(db, store, ids)
    assert sorted(order) == sorted(ids) and order == work_order.suggested_order(db, store, ids)
    assert sum(work_order.thread_changes(db, store, order)) < base
    assert work_order.suggested_order(db, store, []) == []
