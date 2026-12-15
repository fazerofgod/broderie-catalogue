"""Brique 3 : contrôle d'un motif avant envoi (données fabriquées, aucun accès au vrai corpus)."""
import json
import math
import time

import numpy as np
import pytest

from core import design_check as dc
from core.design_check import (BERNINA_HOOPS, CheckLimits, DesignMetrics, check_design, compute_metrics,
                               density_grid)
from core.formats.design import Block, Design, DesignBuilder
from core.machine import Hoop
from core.palettes import PaletteEntry, build_inf


def mk(*runs_mm, per_block=None):
    """Design à partir de runs en mm (un seul bloc, jump entre deux runs)."""
    b = DesignBuilder("exp")
    for r in runs_mm:
        for x, y in r:
            b.stitch(x * 10, y * 10)
        b.jump()
    return b.finish()


def line(x0, y0, x1, y1, step=1.0):
    n = max(1, round(math.hypot(x1 - x0, y1 - y0) / step))
    return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]


def codes(rep):
    return [i.code for i in rep.issues]


def box(w, h):
    return mk(line(0, 0, w, 0, 4), line(0, h, w, h, 4), line(0, 0, 0, h, 4), line(w, 0, w, h, 4))


# --- métriques de base ---------------------------------------------------------------------------------------
def test_straight_line_by_hand():
    d = mk(line(0, 0, 10, 0))
    m = compute_metrics(d)
    assert (m.width_mm, m.height_mm) == (10.0, 0.0)
    assert m.points == 11 and m.segments == 10 and m.colors == 1 and m.jumps == 1
    assert m.longest_mm == pytest.approx(1.0)
    grid, origin = density_grid(d)
    assert origin == (0.0, 0.0) and grid.shape == (1, 11)
    assert grid.sum() == pytest.approx(10.0)
    assert m.density_median == pytest.approx(1.0)
    assert m.density_peak == pytest.approx(3.0 / 9.0)
    assert m.short_pct == 0 and m.long_pct == 0


def test_two_layers_double_density():
    one = compute_metrics(mk(line(0, 0, 10, 0)))
    two = compute_metrics(mk(line(0, 0, 10, 0), line(0, 0, 10, 0)))
    assert two.density_median == pytest.approx(2 * one.density_median)
    assert two.density_peak == pytest.approx(2 * one.density_peak)
    assert two.penetration_max == 2 * one.penetration_max


def test_regular_fill_square():
    rows = [line(0, i * 0.4, 20, i * 0.4) for i in range(51)]
    d = mk(*rows)
    m = compute_metrics(d)
    assert 2.3 <= m.density_peak <= 2.7
    assert 2.0 - 1e-9 <= m.density_median <= 3.0      # somme flottante : 1.9999999999999998 possible
    grid, _ = density_grid(d)
    assert grid[3:-3, 3:-3].mean() == pytest.approx(2.5, abs=0.1)
    assert grid.sum() == pytest.approx(51 * 20)


def test_localized_peak_and_position():
    cluster = [[(20, 10), (23, 10)] for _ in range(10)]
    d = mk(line(0, 0, 40, 0), *cluster)
    m = compute_metrics(d)
    assert m.density_peak == pytest.approx(30.0 / 9.0)
    assert m.density_peak_pos == pytest.approx((1.5, 4.5))     # fenêtre x 20-22, y 8-10 ; centre dessin (20, 5)
    assert m.penetration_max == 10
    assert m.penetration_pos == pytest.approx((0.5, 5.5))


def test_no_segment_between_runs():
    d = mk([(0, 0), (1, 0)], [(50, 50), (51, 50)])
    m = compute_metrics(d)
    assert m.segments == 2 and m.longest_mm == pytest.approx(1.0)
    # entre deux blocs de couleur aussi
    b = DesignBuilder("exp")
    b.stitch(0, 0); b.stitch(10, 0)
    b.color_change()
    b.stitch(900, 900); b.stitch(910, 900)
    m = compute_metrics(b.finish())
    assert m.segments == 2 and m.colors == 2 and m.longest_mm == pytest.approx(1.0)


def test_counts_from_design():
    b = DesignBuilder("exp")
    b.stitch(0, 0); b.stitch(10, 0)
    b.trim(); b.jump()
    b.stitch(20, 0); b.stitch(30, 0)
    b.color_change()
    b.color_change()          # bloc vide : non compté
    b.stitch(40, 0); b.stitch(50, 0)
    m = compute_metrics(b.finish())
    assert (m.trims, m.jumps, m.colors, m.points) == (1, 1, 2, 6)


def test_length_shares():
    pts = [(0, 0), (0.2, 0), (0.5, 0), (8.5, 0), (8.5, 1)]          # 0,2 ; 0,3 ; 8 ; 1 mm
    m = compute_metrics(mk(pts))
    assert m.segments == 4
    assert m.short_pct == pytest.approx(25.0)           # 0,3 mm n'est pas < 0,3
    assert m.long_pct == pytest.approx(25.0)
    assert m.longest_mm == pytest.approx(8.0)


def test_translation_invariance():
    base = [line(0, 0, 13, 0), line(1, 1, 1.2, 1), [(2, 2), (2, 9.5)]]
    sh = [[(x + 123.45, y - 67.89) for x, y in r] for r in base]
    a, b = compute_metrics(mk(*base)), compute_metrics(mk(*sh))
    for f in ("short_pct", "long_pct", "longest_mm", "width_mm", "height_mm", "segments"):
        assert getattr(b, f) == pytest.approx(getattr(a, f), abs=1e-6)
    assert density_grid(mk(*sh))[0].sum() == pytest.approx(density_grid(mk(*base))[0].sum())


def test_chunking_gives_same_grid(monkeypatch):
    rng = np.random.default_rng(1)
    pts = np.cumsum(rng.integers(-40, 41, size=(3000, 2)), axis=0) / 10.0
    d = mk([tuple(p) for p in pts])
    ref, _ = density_grid(d)
    monkeypatch.setattr(dc, "_PIECE_BUDGET", 50)
    small, _ = density_grid(d)
    assert np.allclose(ref, small)


def test_small_grids_padded():
    m = compute_metrics(mk([(0, 0), (0.5, 0)]))        # une seule cellule
    assert m.density_peak == pytest.approx(0.5 / 9.0)
    one = compute_metrics(mk([(5, 5)]))
    assert one.points == 1 and one.segments == 0 and one.density_peak == 0 and one.penetration_max == 1


# --- règles : juste sous / juste au-dessus -------------------------------------------------------------------
LIM = CheckLimits()


def rules(**kw):
    return [(i.code, i.level) for i in dc._rules(DesignMetrics(**kw), LIM)]


@pytest.mark.parametrize("field,warn,strong,codes_", [
    ("density_peak", 20.0, 26.0, ("density_high", "density_strong")),
    ("penetration_max", 31, 38, ("penetrations_high", "penetrations_strong")),
    ("short_pct", 2.0, 5.0, ("short_high", "short_strong")),
])
def test_tiered_thresholds(field, warn, strong, codes_):
    eps = 0.01 if isinstance(warn, float) else 1
    assert rules(**{field: warn}) == []
    assert rules(**{field: warn + eps}) == [(codes_[0], "warning")]
    assert rules(**{field: strong}) == [(codes_[0], "warning")]
    assert rules(**{field: strong + eps}) == [(codes_[1], "strong")]


def test_other_thresholds():
    assert rules(longest_mm=12.0) == [] and rules(longest_mm=12.01) == [("long_stitch", "warning")]
    assert rules(long_pct=2.0) == [] and rules(long_pct=2.01) == [("long_share", "warning")]
    assert rules(colors=34) == [] and rules(colors=35) == [("many_colors", "info")]
    assert rules(points=72938) == [] and rules(points=72939) == [("many_points", "info")]


def test_default_limits_values():
    assert (LIM.density_warn, LIM.density_strong, LIM.penetrations_warn, LIM.penetrations_strong) == (20, 26, 31, 38)
    assert (LIM.short_warn_pct, LIM.short_strong_pct, LIM.longest_warn_mm, LIM.long_warn_pct) == (2, 5, 12, 2)
    assert (LIM.colors_info, LIM.points_info) == (34, 72938)


def test_rule_through_check_design():
    short = mk(line(0, 0, 10, 0, 0.1))                      # points de 0,1 mm : 100 % courts
    rep = check_design(short)
    assert "short_strong" in codes(rep) and rep.level == "strong" and rep.ok_to_send
    assert "long_stitch" in codes(check_design(mk([(0, 0), (13, 0)])))


def test_levels_order_and_info_not_blocking():
    assert dc.LEVELS == ("info", "warning", "strong", "error")
    b = DesignBuilder("exp")
    for i in range(35):
        b.stitch(0, i * 50); b.stitch(0, i * 50 + 20)
        b.color_change()
    rep = check_design(b.finish())
    assert codes(rep) == ["many_colors"] and rep.level == "info" and rep.ok_to_send


def test_issues_sorted_most_severe_first():
    d = mk(line(0, 0, 500, 0, 13), line(0, 300, 1, 300, 0.1))        # trop grand + long + courts
    rep = check_design(d, inf_colors=5)
    ranks = [dc.LEVELS.index(i.level) for i in rep.issues]
    assert ranks == sorted(ranks, reverse=True) and rep.level == "error" and not rep.ok_to_send
    assert {"hoop_too_big", "inf_mismatch", "long_stitch"} <= set(codes(rep))


def test_issue_content():
    rep = check_design(mk([(0, 0), (13, 0)]))
    i = next(i for i in rep.issues if i.code == "long_stitch")
    assert i.value == pytest.approx(13.0) and i.limit == 12.0
    assert "13.0" in i.message and "12" in i.message and "mm" in i.message


def test_custom_limits():
    d = mk(line(0, 0, 10, 0))
    assert check_design(d).level == "ok"
    rep = check_design(d, limits=CheckLimits(longest_warn_mm=0.5))
    assert codes(rep) == ["long_stitch"]
    # seuil égal à la valeur : strict
    assert check_design(d, limits=CheckLimits(longest_warn_mm=1.0)).level == "ok"


# --- cadres --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("w,h,label", [
    (50, 72, "Small 50×72"), (100, 130, "Medium 100×130"), (145, 255, "Large Oval 145×255"),
    (165, 265, "Midi 165×265"), (150, 400, "Mega 150×400")])
def test_each_default_hoop(w, h, label):
    rep = check_design(box(w, h))
    assert rep.hoop == label
    assert "hoop_too_big" not in codes(rep) and "hoop_rotated" not in codes(rep) and rep.ok_to_send
    assert [(x.name, x.width_mm, x.height_mm) for x in BERNINA_HOOPS][0] == ("Small", 50, 72)
    assert all(x.height_mm > x.width_mm for x in BERNINA_HOOPS)        # grand côté vertical


def test_hoop_rotation_is_info():
    rep = check_design(box(130, 100))
    assert rep.hoop == "Medium 100×130"
    r = [i for i in rep.issues if i.code == "hoop_rotated"]
    assert len(r) == 1 and r[0].level == "info" and rep.ok_to_send


def test_hoop_too_big_is_error():
    rep = check_design(box(500, 300))
    assert rep.hoop is None and not rep.ok_to_send
    assert [i for i in rep.issues if i.code == "hoop_too_big"][0].level == "error"


def test_custom_hoops():
    d = box(90, 90)
    assert check_design(d, hoops=[Hoop("Perso", 100, 100)]).hoop == "Perso 100×100"
    assert check_design(d, hoops=[(100, 100)]).hoop == "100x100 100×100"
    assert not check_design(box(120, 50), hoops=[(100, 100)]).ok_to_send
    assert check_design(d, hoops=[]).hoop == "Medium 100×130"        # vide : cadres par défaut


# --- INF -----------------------------------------------------------------------------------------------------
def test_inf_consistency():
    d = mk(line(0, 0, 10, 0))
    assert "inf_mismatch" not in codes(check_design(d, inf_colors=len(d.blocks)))
    rep = check_design(d, inf_colors=3)
    assert "inf_mismatch" in codes(rep) and not rep.ok_to_send
    assert check_design(d, inf_colors=None).ok_to_send


# --- cas dégradés ---------------------------------------------------------------------------------------------
def test_design_error():
    rep = check_design(Design(error="Fichier corrompu"))
    assert codes(rep) == ["design_error"] and not rep.ok_to_send and "corrompu" in rep.issues[0].message


def test_empty_design():
    rep = check_design(Design())
    assert codes(rep) == ["no_points"] and not rep.ok_to_send
    assert rep.metrics == DesignMetrics()
    assert density_grid(Design())[0].shape == (0, 0)


def test_single_point():
    rep = check_design(mk([(3, 4)]))
    assert rep.ok_to_send and rep.metrics.points == 1


def test_gigantic_design():
    b = DesignBuilder("exp")
    b.stitch(0, 0); b.stitch(5_000_000, 5_000_000)         # 500 m
    d = b.finish()
    t = time.perf_counter()
    rep = check_design(d)
    assert time.perf_counter() - t < 2
    assert not rep.ok_to_send and {"grid_too_large", "hoop_too_big"} <= set(codes(rep))
    assert rep.metrics.grid_too_large and rep.metrics.longest_mm > 1000
    with pytest.raises(dc.DesignTooLargeError):
        compute_metrics(d)
    with pytest.raises(dc.DesignTooLargeError):
        density_grid(d)


def test_nan_and_inf_points():
    d = Design(blocks=[Block(runs=[[(0, 0), (math.nan, 1), (10, 10), (20, 20), (math.inf, 0)]], stitches=5)],
               stitch_count=5)
    rep = check_design(d)
    assert rep.metrics.invalid_points == 2 and rep.metrics.segments == 1
    assert "invalid_coords" in codes(rep) and not rep.ok_to_send
    allbad = Design(blocks=[Block(runs=[[(math.nan, 0), (math.nan, 1)]], stitches=2)], stitch_count=2)
    assert "invalid_coords" in codes(check_design(allbad))
    json.dumps(rep.to_dict(), allow_nan=False)


def test_never_raises_on_garbage():
    rep = check_design(object())
    assert not rep.ok_to_send


def test_deterministic():
    rng = np.random.default_rng(7)
    pts = np.cumsum(rng.integers(-30, 31, size=(5000, 2)), axis=0).astype(float)
    d = mk([tuple(p / 10) for p in pts])
    a, b = check_design(d), check_design(d)
    assert a == b
    assert np.array_equal(density_grid(d)[0], density_grid(d)[0])


def test_performance_100k_points():
    rng = np.random.default_rng(3)
    walk = np.cumsum(rng.integers(-30, 31, size=(100_000, 2)), axis=0)
    walk = np.abs((walk % 4000) - 2000)                    # onde triangulaire : reste continu, dans 200 mm
    b = DesignBuilder("exp")
    for i, (x, y) in enumerate(walk.tolist()):
        b.stitch(x, y)
        if i % 20 == 19:
            b.jump()
    d = b.finish()
    t = time.perf_counter()
    rep = check_design(d)
    assert time.perf_counter() - t < 3
    assert rep.metrics.points == 100_000 and "many_points" in codes(rep)


# --- CLI / JSON -----------------------------------------------------------------------------------------------
def write_exp(path, n=20, inf_entries=None):
    path.write_bytes(bytes([10, 0]) * n)
    if inf_entries is not None:
        path.with_suffix(".inf").write_bytes(build_inf([PaletteEntry(0xFF0000, "Rouge", "Marque", "1")] * inf_entries))


def test_cli_ok_and_json(tmp_path, capsys):
    f = tmp_path / "a.exp"
    write_exp(f, inf_entries=1)
    assert dc.main([str(f), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["file"] == str(f) and data[0]["ok_to_send"] is True and data[0]["level"] == "ok"
    assert data[0]["metrics"]["points"] == 20 and data[0]["hoop"]
    assert dc.main([str(f)]) == 0
    assert "OK" in capsys.readouterr().out


def test_cli_inf_mismatch_returns_1(tmp_path, capsys):
    f = tmp_path / "b.exp"
    write_exp(f, inf_entries=3)
    assert dc.main([str(f), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data[0]["issues"][0]["code"] == "inf_mismatch" and data[0]["issues"][0]["level"] == "error"


def test_cli_missing_file_returns_2(tmp_path, capsys):
    f = tmp_path / "a.exp"
    write_exp(f)
    assert dc.main([str(f), str(tmp_path / "absent.exp")]) == 2
    assert "introuvable" in capsys.readouterr().err
    assert dc.main([str(tmp_path / "absent.exp"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)[0]["error"] == "introuvable"


def test_cli_custom_hoop(tmp_path, capsys):
    f = tmp_path / "a.exp"
    write_exp(f, n=100)                                  # 100 mm de large
    assert dc.main([str(f), "--hoop", "150x100", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["hoop"] == "150x100 150×100"
    assert dc.main([str(f), "--hoop", "50x50", "--hoop", "60x60", "--json"]) == 1
    capsys.readouterr()
    with pytest.raises(SystemExit):
        dc.main([str(f), "--hoop", "abc"])


def test_cli_unreadable_exp(tmp_path, capsys):
    f = tmp_path / "vide.exp"
    f.write_bytes(b"")
    assert dc.main([str(f)]) == 1


def test_cell_edges_are_exact_and_translation_invariant():
    """Des points pile sur les bords de cellule ne changent pas de case selon la position du dessin."""
    units = [(x, y) for y in range(0, 60, 5) for x in range(0, 60, 5)]       # 0,1 mm
    ref = compute_metrics(mk([(x / 10, y / 10) for x, y in units]))
    for dx, dy in ((3, 7), (-331, 1234), (777, -913)):
        m = compute_metrics(mk([((x + dx) / 10, (y + dy) / 10) for x, y in units]))
        assert (m.penetration_max, m.penetration_pos) == (ref.penetration_max, pytest.approx(ref.penetration_pos))
        assert m.density_peak == pytest.approx(ref.density_peak, abs=1e-9)
    assert ref.penetration_max == 4                     # 2 × 2 points par mm², jamais 6 ou 9


def test_estimate_seconds_and_format_duration():
    from core.design_check import estimate_seconds, format_duration
    assert estimate_seconds(6000, 2, 1) == 600 + 14 + 30
    assert estimate_seconds(0, 0, 0) == 0
    assert format_duration(12 * 60) == "12 min" and format_duration(3900) == "1 h 05 min"
    assert format_duration(10) == "1 min"
