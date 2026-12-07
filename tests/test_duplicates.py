"""Doublons de contenu, fusion non destructive et annulation."""
from core import duplicates
from core.repos import CollectionRepo, EmbroideryLogRepo, HistoryRepo, SpoolMapRepo, WorkQueueRepo
from tests.test_embroidery import add_pattern, write
from tests.test_work_queue import _ids


def _lib(db, tmp_path):
    a, b, c = (tmp_path / "s" / n for n in ("a.exp", "copie_de_a.exp", "autre.exp"))
    write(a)
    write(b, dx=500.0)                                    # mêmes points décalés : autre sha256, même tracé
    write(c, seed=4, n=60)
    return [add_pattern(db, p) for p in (a, b, c)]


def test_find_duplicates_exp_and_pes(db, tmp_path):
    a, b, c = _lib(db, tmp_path)
    d = tmp_path / "s" / "a.pes"
    write(d)
    p = add_pattern(db, d)
    seen = []
    groups = duplicates.find_duplicates(db, progress=lambda i, n: seen.append((i, n)))
    assert set(groups[0]) >= {a, b}
    assert all(c not in g for g in groups) and seen
    assert p in groups[0]                                   # même contenu en .pes


def test_cancel_returns_early(db, tmp_path):
    _lib(db, tmp_path)

    class Stop:
        def is_set(self):
            return True
    assert duplicates.find_duplicates(db, cancel=Stop()) == []


def test_merge_transfers_and_hides_then_unmerge(db, tmp_path):
    a, b, _c = _lib(db, tmp_path)
    c = db.connection()
    c.execute("INSERT INTO tag(name, name_key) VALUES('fleur','fleur')")
    tid = c.execute("SELECT id FROM tag").fetchone()[0]
    c.execute("INSERT INTO pattern_tag(pattern_id, tag_id) VALUES(?,?)", (b, tid))
    c.execute("UPDATE pattern SET favorite=1, notes='note B' WHERE id=?", (b,))
    c.execute("UPDATE pattern SET notes='note A' WHERE id=?", (a,))
    c.execute("INSERT INTO pattern_spool(pattern_id, block_index, spool_id) VALUES(?,0,'s1'),(?,0,'s2'),(?,1,'s3')",
              (a, b, b))
    c.execute("INSERT INTO pattern_orientation(pattern_id, quarter_turns, source) VALUES(?,1,'manual')", (b,))
    h = HistoryRepo(db).start(b, "x", "n.exp", "sim", True)
    e = EmbroideryLogRepo(db).add(b, "x", "B", "2026-01-01")
    col = CollectionRepo(db).create("X")
    CollectionRepo(db).add(col.id, [b])
    WorkQueueRepo(db).add([b])
    shas = duplicates.merge(db, a, [b])
    assert len(shas) == 1 and _ids(db) == [a, _c]
    row = c.execute("SELECT favorite, notes FROM pattern WHERE id=?", (a,)).fetchone()
    assert row["favorite"] == 1 and row["notes"] == "note A\nnote B"
    assert c.execute("SELECT 1 FROM pattern_tag WHERE pattern_id=? AND tag_id=?", (a, tid)).fetchone()
    assert SpoolMapRepo(db).get_assignments(a) == {0: "s1", 1: "s3"}              # pas d'écrasement
    assert SpoolMapRepo(db).get_orientation(a).quarter_turns == 1
    assert HistoryRepo(db).get(h).pattern_id == a and EmbroideryLogRepo(db).get(e.id).pattern_id == a
    assert CollectionRepo(db).collections_of(a)[0].name == "X" and WorkQueueRepo(db).ids() == [a]
    assert c.execute("SELECT COUNT(*) FROM pattern").fetchone()[0] == 3             # aucune ligne supprimée
    assert (tmp_path / "s" / "copie_de_a.exp").exists()
    assert duplicates.find_duplicates(db) == []                                    # déjà fusionné
    assert duplicates.unmerge(db, shas[0]) and _ids(db) == sorted([a, b, _c])
