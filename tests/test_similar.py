"""core.similar : motifs similaires du même dossier."""
import pytest

from core.similar import similar_in_folder


@pytest.fixture
def lib(db):
    c = db.connection()
    c.execute("INSERT INTO source_folder(path) VALUES('/a')")
    c.execute("INSERT INTO source_folder(path) VALUES('/b')")

    def add(rel, colors=3, folder=1):
        n = c.execute("SELECT COUNT(*) FROM pattern").fetchone()[0]
        cur = c.execute("INSERT INTO pattern(sha256,title,format,stitch_count,color_count,analyzed_version) "
                        "VALUES(?,?,?,5000,?,1)", (f"{n:064x}", rel, "exp", colors))
        c.execute("INSERT INTO pattern_file(pattern_id,folder_id,rel_path,size,mtime_ns) VALUES(?,?,?,1,0)",
                  (cur.lastrowid, folder, rel))
        return cur.lastrowid
    return add


def test_size_family_and_prefix(lib, db):
    me = lib("d/Rose 100x100.exp")
    fam = lib("d/Rose 50x50.exp")
    pre = lib("d/Roseau bleu.exp")
    lib("d/Tulipe.exp")
    assert similar_in_folder(db, me) == sorted([fam, pre])


def test_color_count_filter(lib, db):
    me = lib("d/Rose 1.exp")
    other = lib("d/Rose 2.exp", colors=5)
    assert similar_in_folder(db, me) == []
    assert similar_in_folder(db, me, same_colors=False) == [other]


def test_other_folder_or_dir_excluded(lib, db):
    me = lib("d/Rose 1.exp")
    lib("d/Rose 2.exp", folder=2)
    lib("e/Rose 3.exp")
    assert similar_in_folder(db, me) == []


def test_generic_radical_and_unknown_pattern(lib, db):
    me = lib("d/cis.exp")
    lib("d/cis 2.exp")
    assert similar_in_folder(db, me) == []
    assert similar_in_folder(db, 999) == []


def test_root_folder_and_subfolders_and_like_chars(lib, db):
    me = lib("Rose 1.exp")
    sib = lib("Rose 2.exp")
    lib("sub/Rose 3.exp")
    assert similar_in_folder(db, me) == [sib]                      # racine : pas de sous-dossier
    a = lib("a_b/Rose 1.exp")
    b = lib("a_b/Rose 2.exp")
    lib("axb/Rose 3.exp")
    lib("a_b/deep/Rose 4.exp")
    assert similar_in_folder(db, a) == [b]                         # `_` littéral, sans sous-dossier
