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
