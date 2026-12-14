"""Tags et familles multilingues : term_key, migration 014, création sans doublon, recherche, fusion, libellés."""
import shutil
import sqlite3

import pytest

from core import db as dbmod, paths
from core.db import Database
from core.models import Tag
from core.repos import TagExists, TagRepo
from core.repos.tag_families import FamilyError, TagFamilyRepo
from core.repos.terms import TAG_TERMS
from core.tag_names import label, vocab
from core.textutil import term_key


def test_term_key():
    assert term_key("  Été   Fleuri ") == "ete fleuri"


def _v13_db(path, tmp_path):
    """Base au schéma 013 : « Rabbit » (manuel, 2 motifs), « Lapin » (auto, 1 motif), famille « Animals »."""
    mig = tmp_path / "mig13"
    mig.mkdir()
    for v, p in dbmod.list_migrations(paths.migrations_dir()):
        if v <= 13:
            shutil.copy(p, mig / p.name)
    conn = dbmod._connect(path)
    assert dbmod.migrate(conn, path, mig) == 13
    for i in (1, 2, 3):
        conn.execute("INSERT INTO pattern(id, sha256, title, format) VALUES(?,?,?, 'exp')", (i, f"s{i}", f"m{i}"))
    fam = conn.execute("INSERT INTO tag_family(name, name_key, sort, builtin) VALUES('Animals', fold('Animals'), 500, 0)").lastrowid
    conn.execute("INSERT INTO tag(id, name, name_key, family_id) VALUES(1,'Rabbit',fold('Rabbit'),?)", (fam,))
    conn.execute("INSERT INTO tag(id, name, name_key) VALUES(2,'Lapin',fold('Lapin'))")
    conn.execute("INSERT INTO pattern_tag(pattern_id, tag_id) VALUES(1,1),(2,1)")
    conn.execute("INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence) VALUES(2,2,'auto_name',0.9),(3,2,'auto_name',0.9)")
    conn.close()


def test_migration_014_merges_duplicates(tmp_path):
    path = tmp_path / "t.sqlite3"
    _v13_db(path, tmp_path)
    d = Database(path)
    try:
        assert (tmp_path / "t.sqlite3.bak-v13").exists()
        tags, fams = TagRepo(d), TagFamilyRepo(d)
        lst = tags.list()
        assert [(t.name, t.label_fr, t.label_en) for t in lst] == [("Lapin", "Lapin", "Rabbit")]
        assert lst[0].count == 3
        c = d.connection()
        rows = {r["pattern_id"]: r["source"] for r in c.execute("SELECT * FROM pattern_tag WHERE tag_id=?", (lst[0].id,))}
        assert rows == {1: "manual", 2: "manual", 3: "auto_name"}          # poses manuelles conservées
        assert tags.get(lst[0].id).family_id == fams.by_name("Animaux").id   # famille fusionnée, tag rattaché
        assert fams.by_name("Animals").id == fams.by_name("Animaux").id
        assert [f.name for f in fams.list()].count("Animals") == 0
        assert all(f.label_fr for f in fams.list())
        assert set(tags.aliases(lst[0].id)) == set()                         # name/libellés : pas des alias
        assert TAG_TERMS.resolve(c, "rabbit") == TAG_TERMS.resolve(c, "LAPIN")
    finally:
        d.close_all()


@pytest.fixture
def env(db):
    return TagRepo(db), TagFamilyRepo(db), db.connection()


def test_create_and_ensure_without_duplicates(env):
    tags, _, _ = env
    lapin = tags.create("Lapin")
    assert (lapin.label_fr, lapin.label_en) == ("Lapin", "Rabbit")
    for text in ("bunny", "LAPIN ", "rabbit"):
        with pytest.raises(TagExists) as e:
            tags.create(text)
        assert e.value.existing.id == lapin.id
    assert tags.ensure("bunny").id == lapin.id
    assert tags.aliases(lapin.id) == ["bunny"]
    assert tags.ensure("Mon tag").label_fr == "Mon tag"
    assert len(tags.list()) == 2


def test_apply_auto_reuses_renamed_tag(env):
    from core.autotags import AutoTag
    tags, _, c = env
    c.execute("INSERT INTO pattern(id, sha256, title, format) VALUES(1,'a','x','exp')")
    lapin = tags.create("Lapin")
    tags.rename(lapin.id, "Lièvre")
    tags.apply_auto(1, [AutoTag("Lapin", "Animaux", "auto_name", 0.9)])
    assert [t.id for t in tags.list()] == [lapin.id]
    tags.apply_auto(1, [AutoTag("Fée", "Personnages", "auto_name", 0.9)])
    assert next(t for t in tags.list() if t.name == "Fée").label_en == "Fairy"


def test_rename_keeps_old_name_as_alias(env):
    tags, _, _ = env
    t = tags.create("Mon tag")
    other = tags.create("Autre")
    r = tags.rename(t.id, "Nouveau")
    assert (r.name, r.label_fr) == ("Nouveau", "Nouveau") and tags.aliases(t.id) == ["Mon tag"]
    with pytest.raises(TagExists):
        tags.create("mon TAG")
    with pytest.raises(TagExists):
        tags.rename(other.id, "mon tag")


def test_aliases_and_labels(env):
    tags, _, _ = env
    a, b = tags.create("Lapin"), tags.create("Renard")
    tags.set_aliases(a.id, ["bunny", "Pan Pan"])
    assert sorted(tags.aliases(a.id)) == ["Pan Pan", "bunny"]
    tags.set_aliases(a.id, ["Pan Pan"])
    assert tags.aliases(a.id) == ["Pan Pan"]
    tags.set_aliases(a.id, [])
    assert TAG_TERMS.resolve(tags._c, "rabbit") == a.id                    # libellés jamais supprimés
    with pytest.raises(TagExists):
        tags.set_aliases(a.id, ["renard"])
    t = tags.set_labels(b.id, "Goupil", "Fox2")
    assert (t.label_fr, t.label_en) == ("Goupil", "Fox2") and tags.aliases(b.id) == ["Fox"]


def test_merge_tags_moves_terms_and_labels(env):
    tags, fams, c = env
    c.execute("INSERT INTO pattern(id, sha256, title, format) VALUES(1,'a','x','exp'),(2,'b','y','exp')")
    src, dst = tags.create("Hibou"), tags.create("Mon chat")
    tags.set_labels(src.id, "Hibou", "Owl")
    tags.assign(src.id, [1, 2])
    tags.assign(dst.id, [1])
    assert fams.merge_tags(src.id, dst.id) == 2
    assert tags.get(src.id) is None
    d = tags.get(dst.id)
    assert (d.label_fr, d.label_en) == ("Mon chat", "Owl") or d.label_en == "Owl"
    assert TAG_TERMS.resolve(c, "hibou") == dst.id and TAG_TERMS.resolve(c, "owl") == dst.id
    assert "Hibou" in tags.aliases(dst.id)


def test_merge_families(env):
    tags, fams, c = env
    a, b = fams.create("Insectes"), fams.create("Bestioles")
    t = tags.create("Mouche", family_id=a.id)
    assert fams.merge_families(a.id, b.id) == 1
    assert fams.get(a.id) is None and tags.get(t.id).family_id == b.id
    assert fams.by_name("insectes").id == b.id and "Insectes" in fams.aliases(b.id)
    builtin = fams.by_name("Animaux")
    with pytest.raises(FamilyError):
        fams.merge_families(builtin.id, b.id)
    with pytest.raises(FamilyError):
        fams.create("Animals")
    assert fams.ensure("animals").id == builtin.id


def test_label_fallback(lang_en):
    t = Tag(1, "brut", label_fr="Lapin", label_en="Rabbit")
    assert label(t) == "Rabbit"
    assert label(Tag(1, "brut", label_fr="Lapin")) == "Lapin"
    assert label(Tag(1, "brut")) == "brut"
    from core import i18n
    i18n.set_language("fr")
    assert label(t) == "Lapin" and label(Tag(1, "brut", label_en="Rabbit")) == "Rabbit"


def test_vocab():
    assert vocab("lapin") == ("Lapin", "Rabbit") and vocab("RABBIT") == ("Lapin", "Rabbit")
    assert vocab("bunny") == ("Lapin", "Rabbit") and vocab("zzz inconnu") is None
