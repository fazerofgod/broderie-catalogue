"""Étiquettes automatiques : assign manuel prioritaire, rejet définitif, confirmation, familles, fusion."""
import pytest

from core.autotags import AutoTag
from core.repos import TagRepo
from core.repos.tag_families import FamilyError, TagFamilyRepo


@pytest.fixture
def env(db):
    c = db.connection()
    c.execute("INSERT INTO pattern(id, sha256, title, format) VALUES(1,'a','Lapin','exp'),(2,'b','Autre','exp')")
    c.execute("INSERT INTO pattern(id, sha256, title, format, lead_id) VALUES(3,'c','Lapin','pes',1)")
    return TagRepo(db), TagFamilyRepo(db), c


def auto(name="Lapin", fam="Animaux", src="auto_vision", conf=0.6):
    return AutoTag(name, fam, src, conf)


def row(c, pid, tag_id):
    r = c.execute("SELECT source, confidence, rejected FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                  (pid, tag_id)).fetchone()
    return None if r is None else tuple(r)


def test_builtin_families_are_seeded_with_pieces(env):
    _, fams, _ = env
    names = [f.name for f in fams.list()]
    assert len(names) == 13 and "Pièces" in names and "Animaux" in names
    assert all(f.builtin for f in fams.list())


def test_apply_auto_creates_tag_and_family_and_updates_confidence(env):
    tags, fams, c = env
    assert tags.apply_auto(1, [auto(), auto("Fée", "Personnages", "auto_name", 0.9)]) == 2
    lapin = next(t for t in tags.list() if t.name == "Lapin")
    assert lapin.family_id == fams.by_name("Animaux").id and lapin.count == 1
    assert [(a.tag.name, a.source, a.confidence) for a in tags.auto_tags(1)] == [
        ("Fée", "auto_name", 0.9), ("Lapin", "auto_vision", 0.6)]
    assert tags.apply_auto(1, [auto(conf=0.8, src="auto_name")]) == 0            # mise à jour, pas d'ajout
    assert row(c, 1, lapin.id) == ("auto_name", 0.8, 0)
    assert c.execute("SELECT count(*) FROM tag WHERE name='Lapin'").fetchone()[0] == 1


def test_apply_auto_creates_unknown_family_after_the_others(env):
    tags, fams, _ = env
    tags.apply_auto(1, [auto("Truc", "Famille neuve")])
    f = fams.by_name("Famille neuve")
    assert f is not None and not f.builtin and f.sort == max(x.sort for x in fams.list())


def test_manual_assign_wins_over_auto_and_over_rejected(env):
    tags, _, c = env
    tags.apply_auto(1, [auto()])
    tid = tags.list()[0].id
    assert tags.assign(tid, [1]) == 0                          # déjà visible : rien d'ajouté, mais devient manuel
    assert row(c, 1, tid) == ("manual", None, 0)
    tags.apply_auto(1, [auto(conf=0.99)])                      # ne touche pas une ligne manuelle
    assert row(c, 1, tid) == ("manual", None, 0)
    tags.apply_auto(2, [auto()])
    tags.unassign(tid, [2])
    assert row(c, 2, tid) == ("auto_vision", 0.6, 1)
    assert tags.assign(tid, [2]) == 1                          # rejeté -> repose à la main
    assert row(c, 2, tid) == ("manual", None, 0)


def test_unassign_auto_is_rejected_and_never_reapplied(env):
    tags, _, c = env
    tags.apply_auto(1, [auto()])
    tid = tags.list()[0].id
    assert tags.unassign(tid, [1]) == 1
    assert row(c, 1, tid) == ("auto_vision", 0.6, 1)
    assert tags.list()[0].count == 0 and tags.auto_tags(1) == []
    assert tags.apply_auto(1, [auto(conf=0.99, src="auto_name")]) == 0
    assert row(c, 1, tid) == ("auto_vision", 0.6, 1)           # inchangé
    assert tags.unassign(tid, [1]) == 0                        # idempotent


def test_unassign_manual_deletes_row_and_covers_variants(env):
    tags, _, c = env
    t = tags.create("Fleur")
    tags.assign(t.id, [3])                                     # variante
    assert tags.unassign(t.id, [1]) == 1                       # via la carte (lead_id)
    assert row(c, 3, t.id) is None


def test_confirm_turns_auto_into_manual_but_not_rejected(env):
    tags, _, c = env
    tags.apply_auto(1, [auto()])
    tid = tags.list()[0].id
    assert tags.confirm(1, tid) == 1 and row(c, 1, tid) == ("manual", None, 0)
    assert tags.auto_tags(1) == [] and tags.confirm(1, tid) == 0
    tags.apply_auto(2, [auto()])
    tags.unassign(tid, [2])
    assert tags.confirm(2, tid) == 0 and row(c, 2, tid)[2] == 1


def test_set_family_rename_order_and_delete(env):
    tags, fams, _ = env
    t = tags.create("Fleur")
    f = fams.create("Perso")
    fams.set_family(t.id, f.id)
    assert tags.get(t.id).family_id == f.id and fams.list()[-1].tag_count == 1
    assert fams.rename(f.id, "Mes motifs").name == "Mes motifs"
    with pytest.raises(FamilyError):
        fams.rename(f.id, "animaux")                           # doublon (casse/accents)
    with pytest.raises(FamilyError):
        fams.delete(fams.by_name("Animaux").id)                # famille d'origine
    fams.move(f.id, -len(fams.list()))
    assert fams.list()[0].id == f.id
    fams.reorder([fams.by_name("Maison").id])
    assert fams.list()[0].name == "Maison"
    fams.delete(f.id)
    assert tags.get(t.id).family_id is None                    # ON DELETE SET NULL
    fams.set_family(t.id, None)


def test_merge_tags_precedence_family_and_counts(env):
    tags, fams, c = env
    src, dst = tags.create("Lièvre"), tags.create("Lapin")
    fams.set_family(src.id, fams.by_name("Animaux").id)
    tags.assign(src.id, [1])                                   # manuel sur 1
    tags.apply_auto(2, [auto("Lièvre")])                        # auto sur 2
    tags.apply_auto(1, [auto("Lapin", "")])                      # auto sur 1 (dst, sans famille)
    tags.apply_auto(2, [auto("Lapin", "")])
    tags.unassign(dst.id, [2])                                 # rejeté sur 2 (dst)
    assert tags.get(dst.id).family_id is None
    assert fams.merge_tags(src.id, dst.id) == 2
    assert tags.get(src.id) is None
    assert row(c, 1, dst.id) == ("manual", None, 0)            # manuel > auto
    assert row(c, 2, dst.id)[0] == "auto_vision" and row(c, 2, dst.id)[2] == 0   # auto > rejeté
    assert tags.get(dst.id).family_id == fams.by_name("Animaux").id
    with pytest.raises(Exception):
        fams.merge_tags(dst.id, dst.id)


def test_rejection_survives_merge(env):
    tags, fams, c = env
    a, b = tags.create("A1"), tags.create("B1")
    tags.apply_auto(1, [auto("A1")])
    tags.unassign(a.id, [1])
    fams.merge_tags(a.id, b.id)
    assert row(c, 1, b.id)[2] == 1 and tags.apply_auto(1, [auto("B1")]) == 0


def test_rejected_auto_tag_is_invisible_everywhere(env):
    """Un tag auto rejeté disparaît de la carte, des filtres et de la recherche ; apply_auto ne le remet pas."""
    from core.models import Filtres
    from core.repos import MotifRepo
    tags, _, c = env
    motifs = MotifRepo(tags._db)
    c.execute("INSERT INTO source_folder(id, path) VALUES(1,'/x')")
    c.execute("INSERT INTO pattern_file(pattern_id, folder_id, rel_path, size, mtime_ns) "
              "VALUES(1,1,'a.exp',1,1),(2,1,'b.exp',1,1)")
    tags.apply_auto(1, [auto("Lapinou")])
    tid = next(t for t in tags.list() if t.name == "Lapinou").id

    def card():
        return next(m for m in motifs.query(Filtres(inclure_illisibles=True), limit=50) if m.id == 1)

    assert [t.name for t in card().tags] == ["Lapinou"] and card().tags[0].family_id is not None
    assert motifs.count(Filtres(tags_tous=(tid,), inclure_illisibles=True)) == 1
    assert motifs.count(Filtres(texte="lapinou", inclure_illisibles=True)) == 1
    sans_avant = motifs.count(Filtres(sans_tag=True, inclure_illisibles=True))
    tags.unassign(tid, [1])
    assert card().tags == ()
    assert motifs.count(Filtres(tags_tous=(tid,), inclure_illisibles=True)) == 0
    assert motifs.count(Filtres(tags_un=(tid,), inclure_illisibles=True)) == 0
    assert motifs.count(Filtres(texte="lapinou", inclure_illisibles=True)) == 0
    assert motifs.count(Filtres(sans_tag=True, inclure_illisibles=True)) == sans_avant + 1
    assert tags.apply_auto(1, [auto("Lapinou")]) == 0 and card().tags == ()


def test_confirm_and_unconfirm_reach_every_size_of_the_family(env):
    tags, _, c = env
    c.execute("INSERT INTO pattern(id, sha256, title, format, family_id) VALUES(4,'d','Rose S','exp',4),"
              "(5,'e','Rose L','exp',4)")
    tags.apply_auto(4, [auto()])
    tags.apply_auto(5, [auto()])
    tid = tags.list()[0].id
    assert tags.confirm(4, tid) == 2 and row(c, 4, tid) == row(c, 5, tid) == ("manual", None, 0)
    assert tags.unconfirm(5, tid, "auto_vision", 0.6) == 2
    assert row(c, 4, tid) == row(c, 5, tid) == ("auto_vision", 0.6, 0)
    assert tags.unconfirm(5, tid, "auto_vision", 0.6) == 0               # déjà proposé
    with pytest.raises(ValueError):
        tags.unconfirm(5, tid, "manual", None)


def test_unconfirm_only_touches_rows_confirmed_this_session(env):
    tags, _, c = env
    c.execute("INSERT INTO pattern(id, sha256, title, format, family_id) VALUES(4,'d','Rose S','exp',4),"
              "(5,'e','Rose L','exp',4)")
    tags.apply_auto(4, [auto()])
    tid = tags.list()[0].id
    c.execute("INSERT INTO pattern_tag(pattern_id, tag_id, source, rejected) VALUES(5, ?, 'manual', 0)", (tid,))
    ids = tags.confirmable_ids(4, tid)
    assert ids == [4] and tags.confirm(4, tid) == 1
    assert tags.unconfirm(4, tid, "auto_vision", 0.6, ids) == 1
    assert row(c, 4, tid)[0] == "auto_vision" and row(c, 5, tid)[0] == "manual"


def test_counters_ignore_empty_units(env):
    tags, _, c = env
    c.execute("UPDATE pattern SET stitch_count=5 WHERE id IN (1,3)")             # vignette « vide » (< EMPTY_MAX points)
    t = tags.create("Fleur")
    tags.assign(t.id, [1, 2])
    tags.apply_auto(1, [auto()])
    assert next(x for x in tags.list() if x.id == t.id).count == 1       # 1 compte, 2 ne compte pas : 1 (vide exclue)
    assert tags.pending_units() == 0
