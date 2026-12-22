"""Temps de broderie par motif : points équivalents, réglages, tri/filtre, affichage."""
import pytest

from core import design_check as dc
from core.design_check import Timing, estimate_seconds, set_timing, timing_from, weighted_stitches
from tests.test_design_check import line, mk


@pytest.fixture(autouse=True)
def _default_timing():
    set_timing(Timing())
    yield
    set_timing(Timing())


class _S(dict):
    """Réglages minimaux : seule `get` est utilisée."""


def test_short_stitches_weight_one():
    d = mk(line(0, 0, 10, 0, step=1.0))
    assert weighted_stitches(d) == pytest.approx(d.stitch_count + dc.JUMP_WEIGHT * d.jump_count)


def test_long_stitches_weigh_more():
    d = mk([(0, 0), (5, 0), (10, 0)], [(0, 20), (10, 20), (20, 20)])
    expected = (1 + 2 * 1.3) + (1 + 2 * 1.6) + dc.JUMP_WEIGHT * d.jump_count
    assert weighted_stitches(d) == pytest.approx(expected)


def test_estimate_defaults_unchanged():
    assert estimate_seconds(12000, 0, 0) == 1200
    assert estimate_seconds(600, 2, 1) == 60 + 14 + 30


def test_estimate_custom_timing():
    assert estimate_seconds(1000, 1, 1, Timing(1000, 60, 10)) == 60 + 10 + 60


def test_set_timing_is_default():
    set_timing(Timing(300))
    assert estimate_seconds(300, 0, 0) == 60
    assert dc.current_timing().spm == 300


def test_timing_from_clamps():
    t = timing_from(_S(embroidery_speed_spm=0, embroidery_color_change_s=-5, embroidery_trim_s="x"))
    assert t == Timing(100, 0, 7)
    assert timing_from(_S(embroidery_speed_spm=9999)).spm == 1500
    assert timing_from(_S()) == Timing()
    assert timing_from(_S(embroidery_speed_spm=None, embroidery_trim_s=float("nan"))) == Timing()


def test_duration_sql_params_follow_timing():
    set_timing(Timing(1200, 20, 5))
    sql, args = dc.duration_sql("q")
    assert "q.weighted_stitches" in sql and "q.stitch_count" in sql
    assert args == [1200, 5, 20]


# --- catalogue -------------------------------------------------------------------------------------------------
from core.analyzer import ANALYZER_VERSION, Analyzer   # noqa: E402
from core.db import list_migrations, user_version      # noqa: E402
from core.repos import MotifRepo                       # noqa: E402
from tests.test_engine import index_all, write_design  # noqa: E402


def test_migration_020(db):
    c = db.connection()
    assert user_version(c) == len(list_migrations())
    assert "weighted_stitches" in [r[1] for r in c.execute("PRAGMA table_info(pattern)")]


def test_analyzer_stores_weighted(db, tmp_path):
    write_design(tmp_path / "s" / "a.pes", n=60)
    index_all(db, tmp_path / "s")
    r = db.connection().execute("SELECT id, stitch_count, weighted_stitches FROM pattern").fetchone()
    assert r["weighted_stitches"] is not None and r["weighted_stitches"] >= r["stitch_count"]
    assert MotifRepo(db).get(r["id"]).weighted_stitches == r["weighted_stitches"]


def test_analyzer_version_triggers_reanalysis(db, tmp_path):
    write_design(tmp_path / "s" / "a.pes", n=60)
    index_all(db, tmp_path / "s")
    assert ANALYZER_VERSION >= 2 and Analyzer(db).pending_count() == 0
    db.connection().execute("UPDATE pattern SET analyzed_version=1, weighted_stitches=NULL")
    assert Analyzer(db).pending_count() == 1
    Analyzer(db).run()
    assert db.connection().execute("SELECT weighted_stitches FROM pattern").fetchone()[0] is not None


# --- tri et filtre ---------------------------------------------------------------------------------------------
from core.models import Filtres   # noqa: E402


@pytest.fixture
def three(db, tmp_path):
    """a : 10 min, b : 30 min (équivalents), c : durée inconnue."""
    for n, name in enumerate("abc"):
        write_design(tmp_path / "s" / f"{name}.pes", n=60 + n)      # contenus distincts : pas de fusion
    index_all(db, tmp_path / "s")
    c = db.connection()
    c.execute("UPDATE pattern SET trim_count=0, color_changes=0")
    c.execute("UPDATE pattern SET stitch_count=6000, weighted_stitches=6000 WHERE title='a'")
    c.execute("UPDATE pattern SET stitch_count=6000, weighted_stitches=18000 WHERE title='b'")
    c.execute("UPDATE pattern SET stitch_count=NULL, weighted_stitches=NULL WHERE title='c'")
    return MotifRepo(db)


def titles(repo, tri="titre", desc=False, **kw):
    return [m.title for m in repo.query(Filtres(**kw), tri=tri, desc=desc)]


def test_sort_by_duration(three):
    assert titles(three, "duree") == ["a", "b", "c"]
    assert titles(three, "duree", desc=True) == ["b", "a", "c"]


def test_null_weighted_falls_back(three, db):
    db.connection().execute("UPDATE pattern SET weighted_stitches=NULL WHERE title='b'")
    db.connection().execute("UPDATE pattern SET stitch_count=3000, weighted_stitches=NULL WHERE title='a'")
    assert titles(three, "duree") == ["a", "b", "c"]      # a : 5 min, b : 10 min (stitch_count)


def test_filter_duration_rounded_edge(three, db):
    db.connection().execute("UPDATE pattern SET weighted_stitches=9050 WHERE title='a'")    # 905 s ≈ 15 min
    db.connection().execute("UPDATE pattern SET weighted_stitches=9400 WHERE title='b'")    # 940 s ≈ 16 min
    assert titles(three, duree_max_min=15) == ["a"]
    assert three.count(Filtres(duree_max_min=15)) == 1


def test_filter_over(three):
    assert titles(three, duree_min_min=20) == ["b"]
    assert titles(three, duree_min_min=60) == []
    assert "c" not in titles(three, duree_max_min=600)


def test_filter_follows_timing(three):
    assert titles(three, duree_max_min=15) == ["a"]
    set_timing(Timing(1200))
    assert titles(three, duree_max_min=15) == ["a", "b"]


# --- réglages ----------------------------------------------------------------------------------------------------
from core.settings import GLOBAL_KEYS                     # noqa: E402


def test_timing_keys_are_global():
    assert {"embroidery_speed_spm", "embroidery_color_change_s", "embroidery_trim_s"} <= GLOBAL_KEYS


def test_timing_options_writes_and_applies(qtbot, ctx):
    from ui.widgets.settings.machine import TimingOptions
    w = TimingOptions(ctx)
    qtbot.addWidget(w)
    assert (w.speed_spin.value(), w.change_spin.value(), w.trim_spin.value()) == (600, 30, 7)
    with qtbot.waitSignal(w.changed, timeout=1000):
        w.speed_spin.setValue(800)
    assert ctx.settings.get("embroidery_speed_spm") == 800
    assert dc.current_timing().spm == 800
    assert (w.speed_spin.minimum(), w.speed_spin.maximum()) == (100, 1500)
    assert (w.trim_spin.minimum(), w.trim_spin.maximum()) == (0, 600)


def test_timing_options_reset(qtbot, ctx):
    from ui.widgets.settings.machine import TimingOptions
    ctx.settings.set("embroidery_trim_s", 20)
    w = TimingOptions(ctx)
    qtbot.addWidget(w)
    assert w.trim_spin.value() == 20
    w.speed_spin.setValue(900)
    w.reset()
    assert (w.speed_spin.value(), w.change_spin.value(), w.trim_spin.value()) == (600, 30, 7)
    assert dc.current_timing() == Timing()
