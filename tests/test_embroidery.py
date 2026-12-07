"""Journal de broderie : migration, mark_embroidered / undo (stock exact), alerte de stock cumulée."""
import math
import pyembroidery
import pytest

from core import embroidery, spools
from core.formats.reader import read_design
from core.hashing import sha256_file
from core.repos import EmbroideryLogRepo, SpoolMapRepo
from tests.helpers_send import make_pattern


def write(path, n=60, radius=150.0, seed=1, dx=0.0, colors=2):
    """Motif synthétique ; `dx` décale sans changer le tracé relatif."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    for i in range(n):
        if colors == 2 and i == n // 2:
            pat.add_command(pyembroidery.COLOR_CHANGE)
        pat.add_stitch_absolute(pyembroidery.STITCH, dx + radius * math.cos(i / 5 + seed),
                                radius * math.sin(i * 0.7 + seed))
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


def add_pattern(db, path, title=None, folder=1):
    """Enregistre un fichier réel comme motif (unité) ; crée le dossier source au besoin."""
    c = db.connection()
    c.execute("INSERT OR IGNORE INTO source_folder(id, path) VALUES(?, ?)", (folder, str(path.parent)))
    root = c.execute("SELECT path FROM source_folder WHERE id=?", (folder,)).fetchone()[0]
    d = read_design(str(path))
    cur = c.execute("INSERT INTO pattern(sha256,title,format,stitch_count,color_count,width_mm,height_mm,"
                    "analyzed_version) VALUES(?,?,?,?,?,?,?,1)",
                    (sha256_file(str(path)), title or path.stem, path.suffix.lstrip("."), d.stitch_count,
                     d.color_count, d.width_mm, d.height_mm))
    c.execute("INSERT INTO pattern_file(pattern_id,folder_id,rel_path,size,mtime_ns) VALUES(?,?,?,1,0)",
              (cur.lastrowid, folder, str(path.relative_to(root)).replace("\\", "/")))
    return cur.lastrowid


@pytest.fixture
def store(tmp_path):
    return spools.SpoolStore(tmp_path / "spools.json")


def test_migration_tables(db):
    names = {r[0] for r in db.connection().execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"embroidery_log", "work_queue", "collection", "collection_item", "pattern_merge"} <= names
    assert db.connection().execute("PRAGMA user_version").fetchone()[0] >= 13


def _setup(db, tmp_path, store, length=0.5, qty=3):
    f = tmp_path / "src" / "a.exp"
    make_pattern(f, seed=2, n=200)
    pid = add_pattern(db, f)
    a = store.add(rgb="#112233", brand="Madeira", ref="1147", qty=qty, length_m=length)
    b = store.add(rgb="#445566", brand="Madeira", ref="1001", qty=1, length_m=100)
    SpoolMapRepo(db).set_assignments(pid, {0: a.id, 1: b.id})
    return f, pid, a, b


def test_mark_and_undo_exact_across_spool_change(db, store, tmp_path):
    f, pid, a, b = _setup(db, tmp_path, store)
    before_file = f.read_bytes()
    photo = tmp_path / "ph.jpg"
    photo.write_bytes(b"jpg")
    a0, b0 = store.get(a.id), store.get(b.id)
    entry, ded, warns = embroidery.mark_embroidered(db, store, pid, "2026-01-02", "lin", "10 cm", str(photo),
                                                    "ok", str(tmp_path / "photos"))
    need_a = embroidery.spool_needs(db, store, pid)[a.id]
    assert ded[a.id] == pytest.approx(need_a) and need_a > 0.5            # dépasse une bobine neuve
    assert store.get(a.id).qty < a0.qty                                   # passage à la bobine suivante
    assert entry.fabric == "lin" and entry.metres[a.id]["m"] == pytest.approx(need_a)
    assert photo.exists() and f.read_bytes() == before_file
    assert open(entry.photo_path, "rb").read() == b"jpg" and entry.photo_path != str(photo)
    assert EmbroideryLogRepo(db).for_pattern(pid)[0].id == entry.id
    assert embroidery.undo(db, store, entry.id).id == entry.id
    assert (store.get(a.id).qty, store.get(a.id).used_m) == (a0.qty, a0.used_m)
    assert (store.get(b.id).qty, store.get(b.id).used_m) == (b0.qty, b0.used_m)
    assert EmbroideryLogRepo(db).for_pattern(pid) == []
    assert embroidery.undo(db, store, entry.id) is None


def test_undo_after_other_consumption_uses_arithmetic_inverse(db, store, tmp_path):
    _f, pid, a, _b = _setup(db, tmp_path, store)
    entry, ded, _ = embroidery.mark_embroidered(db, store, pid)
    store.consume(a.id, 0.1)                                             # le stock a bougé depuis
    embroidery.undo(db, store, entry.id)
    s = store.get(a.id)
    assert (s.qty, s.used_m) == (3, pytest.approx(0.1))


def test_mark_without_assignment_warns(db, store, tmp_path):
    f = tmp_path / "x" / "b.exp"
    make_pattern(f)
    pid = add_pattern(db, f)
    entry, ded, warns = embroidery.mark_embroidered(db, store, pid)
    assert ded == {} and warns and entry.id


def test_log_recent_text_and_delete(db):
    r = EmbroideryLogRepo(db)
    e = r.add(None, "x", "Rose éclatante", "2026-01-01", fabric="Coton")
    r.add(None, "y", "Tulipe", "2026-02-01")
    assert [x.title for x in r.recent()] == ["Tulipe", "Rose éclatante"]
    assert [x.title for x in r.recent(text="eclat")] == ["Rose éclatante"]
    assert r.delete(e.id).title == "Rose éclatante" and r.delete(e.id) is None


def test_low_stock_alerts_cumulative(db, store, tmp_path):
    f1, p1, a, _b = _setup(db, tmp_path, store, length=100, qty=1)
    f2 = tmp_path / "src" / "c.exp"
    make_pattern(f2, seed=3, n=200)
    p2 = add_pattern(db, f2)
    SpoolMapRepo(db).set_assignments(p2, {0: a.id})
    need1 = embroidery.spool_needs(db, store, p1)[a.id]
    store.update(a.id, used_m=100 - need1 * 1.4)      # un seul motif ~70 % (presque vide), deux > 100 %
    one = embroidery.low_stock_alerts(db, store, [p1])
    assert len(one) == 1 and one[0].startswith("Bobine presque vide : Madeira 1147")
    msgs = embroidery.low_stock_alerts(db, store, [p1, p2])
    assert len(msgs) == 1 and msgs[0].startswith("Bobine insuffisante : Madeira 1147 (reste ")
    store.update(a.id, used_m=0)
    assert embroidery.low_stock_alerts(db, store, [p1, p2]) == []
