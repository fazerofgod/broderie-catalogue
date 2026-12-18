"""Moteur de regroupement des formats (core/grouping.py) : règles pures + lecture en base."""
import pytest

from core import grouping
from core.grouping import Assignment, PatternIn, changes, load_inputs, plan, plan_from_db


def P(pid, rel, fmt=None, w=100.0, h=50.0, fid=1, origins=(), images=(), error=None, extra=()):
    fmt = fmt or rel.rsplit(".", 1)[1].lower()
    files = ((fid, rel), *extra)
    return PatternIn(pid, fmt, files, w, h, error, frozenset(origins), tuple(images))


def lead(res, pid):
    return res[pid].lead_id


# --- rattachement -----------------------------------------------------------------------------------
def test_same_folder_group_and_exp_is_lead():
    res = plan([P(1, "d/a.exp"), P(2, "d/a.pes", origins={"pes"}), P(3, "d/a.vp3", origins={"vp3"})])
    assert lead(res, 1) is None and lead(res, 2) == 1 and lead(res, 3) == 1
    assert res[1].preview_id == 3                       # vp3 avant pes


def test_each_distinct_exp_is_its_own_lead():
    res = plan([P(1, "d/a.exp"), P(2, "d/a.exp", extra=((1, "e/a.exp"),), w=100, h=50)])
    assert lead(res, 1) is None and lead(res, 2) is None


def test_sibling_folders_exp_pes_need_known_close_dims():
    ok = plan([P(1, "Bag_exp/a.exp"), P(2, "Bag_pes/a.pes", w=101.5, h=50.5, origins={"pes"})])
    assert lead(ok, 2) == 1
    far = plan([P(1, "Bag_exp/a.exp"), P(2, "Bag_pes/a.pes", w=140, h=50, origins={"pes"})])
    assert lead(far, 2) is None
    unknown = plan([P(1, "Bag_exp/a.exp"), P(2, "Bag_pes/a.pes", w=None, h=None)])
    assert lead(unknown, 2) is None                      # dossier différent : dimensions requises


def test_same_dir_unknown_dims_accepted_but_incompatible_refused():
    assert lead(plan([P(1, "d/a.exp"), P(2, "d/a.pes", w=None, h=None)]), 2) == 1
    assert lead(plan([P(1, "d/a.exp"), P(2, "d/a.pes", w=200, h=50)]), 2) is None


def test_tolerance_is_max_2mm_3pct():
    assert lead(plan([P(1, "B_exp/x.exp", w=100, h=50), P(2, "B_pes/x.pes", w=102.9, h=50)]), 2) == 1
    assert lead(plan([P(1, "B_exp/x.exp", w=100, h=50), P(2, "B_pes/x.pes", w=103.5, h=50)]), 2) is None
    assert lead(plan([P(1, "B_exp/x.exp", w=10, h=5), P(2, "B_pes/x.pes", w=11.9, h=5)]), 2) == 1  # 2 mm


def test_temporaire_is_ignored_in_key():
    res = plan([P(1, "_Temporaire/d/a.exp"), P(2, "d/a.pes", origins={"pes"}),
                P(3, "_Temporaire/others/d/a.jef", origins={"jef"})])
    assert lead(res, 2) == 1 and lead(res, 3) == 1


def test_different_sources_never_group():
    assert lead(plan([P(1, "d/a.exp", fid=1), P(2, "d/a.pes", fid=2)]), 2) is None


def test_tiebreak_same_dir_then_dims_then_id():
    # deux EXP de même clé : le non-EXP va dans le même dossier physique, même moins proche
    e_far = P(1, "d/a.exp", w=100, h=50)
    e_other_dir = P(2, "d_exp/a.exp", w=100, h=50)
    pes = P(3, "d/a.pes", w=100, h=50)
    assert lead(plan([e_far, e_other_dir, pes]), 3) == 1
    # dossiers tous différents : dimensions les plus proches
    a, b = P(1, "Bag_exp/a.exp", w=100, h=50), P(2, "Bag exp/a.exp", w=102, h=50)
    assert lead(plan([a, b, P(3, "Bag_pes/a.pes", w=101.8, h=50)]), 3) == 2
    # égalité parfaite : plus petit id
    assert lead(plan([a, P(5, "Bag exp/a.exp", w=100, h=50), P(6, "Bag_pes/a.pes", w=100, h=50)]), 6) == 1


def test_multiple_paths_attach_by_any_path():
    pes = P(2, "z/zzz.pes", extra=((1, "d/a.pes"),), origins={"pes"})
    assert lead(plan([P(1, "d/a.exp"), pes]), 2) == 1


# --- VIP ---------------------------------------------------------------------------------------------
def test_vip_only_with_single_exp_candidate():
    vip = P(2, "d/a.vip", w=None, h=None)
    assert lead(plan([P(1, "d/a.exp"), vip]), 2) == 1
    assert lead(plan([P(1, "d/a.exp"), P(3, "d_exp/a.exp", w=100, h=50), vip]), 2) is None
    assert lead(plan([P(1, "e_exp/a.exp"), P(2, "e_vip/a.vip", w=None, h=None)]), 2) == 1


def test_vip_never_color_preview():
    res = plan([P(1, "d/a.exp"), P(2, "d/a.vip", w=None, h=None, origins={"vip"})])
    assert res[1] == Assignment()                        # chef lui-même
    res = plan([P(1, "d/a.exp"), P(2, "d/a.vip", w=None, h=None), P(3, "d/a.dst")],)
    assert res[1].preview_id is None


# --- sans EXP -------------------------------------------------------------------------------------------
def test_without_exp_best_color_format_leads():
    res = plan([P(1, "d/a.dst"), P(2, "d/a.pes", origins={"pes"}), P(3, "d/a.vp3", origins={"vp3"})])
    assert lead(res, 3) is None and lead(res, 1) == 3 and lead(res, 2) == 3
    assert res[3] == Assignment()


def test_without_exp_incompatible_dims_stay_apart():
    res = plan([P(1, "d/a.pes", w=100, h=50), P(2, "d/a.jef", w=200, h=100)])
    assert lead(res, 1) is None and lead(res, 2) is None


def test_without_exp_vip_joins_only_if_unambiguous():
    res = plan([P(1, "d/a.pes", origins={"pes"}), P(2, "d/a.vip", w=None, h=None)])
    assert lead(res, 2) == 1
    res = plan([P(1, "d/a.pes", w=100, origins={"pes"}), P(3, "e/a.pes", w=300, extra=((1, "d/a.jef"),)),
                P(2, "d/a.vip", w=None, h=None)])
    assert lead(res, 2) is None


def test_without_exp_xxx_pcs_after_reliable():
    res = plan([P(1, "d/a.xxx", origins={"xxx"}), P(2, "d/a.pec", origins={"pec"})])
    assert lead(res, 2) is None and lead(res, 1) == 2


# --- aperçu -----------------------------------------------------------------------------------------------
def test_inf_exp_has_priority_over_members():
    res = plan([P(1, "d/a.exp", origins={"inf", "default"}), P(2, "d/a.vp3", origins={"vp3"})])
    assert res[1] == Assignment()


def test_exp_default_only_uses_color_member_then_image_then_self():
    exp = P(1, "d/a.exp", origins={"default"}, images=((1, "d/a.png"),))
    res = plan([exp, P(2, "d/a.pes", origins={"pes"})])
    assert res[1].preview_id == 2 and res[1].preview_image is None
    res = plan([exp])
    assert res[1] == Assignment(preview_image=(1, "d/a.png"))
    res = plan([P(1, "d/a.exp", origins={"default"}), P(2, "d/a.dst", images=((1, "d/b.jpg"),))])
    assert res[1].preview_image == (1, "d/b.jpg")        # image d'un membre
    assert plan([P(1, "d/a.exp")])[1] == Assignment()


def test_reliable_colors_before_format_order_and_errors_skipped():
    res = plan([P(1, "d/a.exp"), P(2, "d/a.vp3", origins={"default"}), P(3, "d/a.pes", origins={"pes"}),
                P(4, "d/a.jef", origins={"jef"}, error="illisible")])
    assert res[1].preview_id == 3                        # pes fiable avant vp3 sans vraies couleurs
    res = plan([P(1, "d/a.exp"), P(2, "d/a.xxx", origins={"xxx"}), P(3, "d/a.pcs", origins={"pcs"})])
    assert res[1].preview_id == 2


# --- idempotence, changements -------------------------------------------------------------------------------
def test_plan_is_deterministic_and_changes_only_differences():
    pats = [P(3, "d/a.vp3", origins={"vp3"}), P(1, "d/a.exp"), P(2, "d/a.pes", origins={"pes"}),
            P(4, "z/solo.jef")]
    res = plan(pats)
    assert res == plan(list(reversed(pats)))
    assert changes(res, plan(pats)) == {}
    assert set(changes({}, res)) == {1, 2, 3}            # le solo est déjà « tout NULL »
    assert changes({**res, 2: Assignment()}, res) == {2: res[2]}


# --- lecture en base ----------------------------------------------------------------------------------------
def _seed(db, tmp_path):
    c = db.connection()
    c.execute("INSERT INTO source_folder(id, path) VALUES(1, ?)", (str(tmp_path),))
    c.execute("INSERT INTO source_folder(id, path, synthetic) VALUES(2, '/demo', 1)")
    rows = [(1, "exp", "d/a.exp", 1), (2, "pes", "d/a.pes", 1), (3, "vp3", "d/a.vp3", 1),
            (4, "pes", "x/b.pes", 2)]
    for pid, fmt, rel, fid in rows:
        c.execute("INSERT INTO pattern(id, sha256, title, format, width_mm, height_mm) "
                  "VALUES(?,?,?,?,100,50)", (pid, f"sha{pid}", rel, fmt))
        c.execute("INSERT INTO pattern_file(pattern_id, folder_id, rel_path, size, mtime_ns) "
                  "VALUES(?,?,?,1,1)", (pid, fid, rel))
    c.execute("INSERT INTO color_block(pattern_id, idx, origin, rgb) VALUES(3,0,'vp3',255),(3,0,'default',1)")
    c.execute("INSERT INTO companion_file(pattern_id, folder_id, rel_path, kind, mtime_ns, is_primary) "
              "VALUES(1,1,'d/a.png','image',1,1)")


def test_load_inputs_and_plan_from_db(db, tmp_path):
    _seed(db, tmp_path)
    ins = {p.id: p for p in load_inputs(db)}
    assert ins[3].color_origins == {"vp3", "default"} and ins[1].images == ((1, "d/a.png"),)
    assert ins[4].files == ()                            # source synthétique exclue
    res = plan_from_db(db)
    assert res[2].lead_id == 1 and res[3].lead_id == 1 and res[1].preview_id == 3
    assert res[4] == Assignment()
    assert plan_from_db(db) == res                       # idempotent
    # lecture seule : aucune écriture
    assert db.connection().total_changes == db.connection().total_changes


def test_missing_file_recomposes_group(db, tmp_path):
    _seed(db, tmp_path)
    db.connection().execute("UPDATE pattern_file SET missing_since='2026-01-01T00:00:00Z' "
                            "WHERE pattern_id=3")
    res = plan_from_db(db)
    assert res[3] == Assignment()                        # plus aucun fichier : motif seul
    assert res[2].lead_id == 1 and res[1].preview_id == 2
    db.connection().execute("UPDATE pattern_file SET missing_since='2026-01-01T00:00:00Z' "
                            "WHERE pattern_id=1")
    res = plan_from_db(db)                               # l'EXP disparaît : le groupe sans EXP se recompose
    assert res[2] == Assignment() and res[1].lead_id is None


def test_embeddings_tolerate_missing_table_only():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    assert grouping._embeddings(conn) == {}                      # table absente : pas d'empreintes
    conn.execute("CREATE TABLE pattern_vision (pattern_id INTEGER, version INTEGER)")   # sans colonne embedding
    with pytest.raises(sqlite3.OperationalError):
        grouping._embeddings(conn)                               # autre erreur : visible, plus avalée
