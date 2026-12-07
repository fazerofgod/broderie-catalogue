"""similar_in_library : empreintes visuelles (cosinus) puis repli heuristique."""
import numpy as np

from core import similar, vision
from core.repos import MergeRepo


def _lib(db, rows):
    c = db.connection()
    c.execute("INSERT INTO source_folder(path) VALUES('/a')")
    ids = []
    for n, (rel, w, h, colors) in enumerate(rows):
        cur = c.execute("INSERT INTO pattern(sha256,title,format,stitch_count,color_count,width_mm,height_mm,"
                        "analyzed_version) VALUES(?,?,?,5000,?,?,?,1)", (f"{n:064x}", rel, "exp", colors, w, h))
        c.execute("INSERT INTO pattern_file(pattern_id,folder_id,rel_path,size,mtime_ns) VALUES(?,1,?,1,0)",
                  (cur.lastrowid, rel))
        ids.append(cur.lastrowid)
    return ids


def _emb(db, pid, vec):
    v = np.zeros(vision.EMBED_DIM, np.float32)
    v[:len(vec)] = vec
    db.connection().execute("INSERT INTO pattern_vision(pattern_id, version, embedding) VALUES(?,?,?)",
                            (pid, vision.EMBED_VERSION, v.astype(np.float16).tobytes()))


def test_heuristic_fallback(db):
    me, same_name, same_dims, other, merged = _lib(db, [
        ("x/Rose 1.exp", 100, 100, 3), ("y/Rose 2.exp", 30, 30, 5), ("z/Autre.exp", 105, 95, 3),
        ("z/Tulipe.exp", 10, 10, 1), ("w/Rose 3.exp", 100, 100, 3)])
    MergeRepo(db).merge(me, [merged])
    assert similar.similar_in_library(db, me) == [same_name, same_dims]
    assert similar.similar_in_library(db, me, limit=1) == [same_name]
    assert similar.similar_in_library(db, 9999) == []


def test_vision_ranking_excludes_self_merged(db):
    me, near, far, merged, empty = _lib(db, [("a1.exp", 10, 10, 2), ("a2.exp", 10, 10, 2), ("a3.exp", 10, 10, 2),
                                              ("a4.exp", 10, 10, 2), ("a5.exp", 10, 10, 2)])
    db.connection().execute("UPDATE pattern SET stitch_count=3 WHERE id=?", (empty,))
    for pid, v in ((me, [1, 0]), (near, [0.9, 0.1]), (far, [0, 1]), (merged, [1, 0.01]), (empty, [1, 0])):
        _emb(db, pid, v)
    MergeRepo(db).merge(me, [merged])
    assert similar.similar_in_library(db, me) == [near, far]
