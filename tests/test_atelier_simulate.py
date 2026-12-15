"""Simulation de couture : découpe en tracés, blocs de couleur, arrêts, durée, sauts."""
import pyembroidery as pe
from pyembroidery import EmbPattern, EmbThread

from core.atelier.document import Page, StitchObject, flatten
from core.atelier.simulate import build, jump_lines


def pattern(rgbs=(0xFF0000, 0x0000FF)):
    p = EmbPattern()
    for c in rgbs:
        t = EmbThread()
        t.color = c
        p.add_thread(t)
    for x in range(4):                       # 4 points rouges
        p.add_stitch_absolute(pe.STITCH, x * 10, 0)
    p.add_stitch_absolute(pe.JUMP, 100, 0)
    p.add_stitch_absolute(pe.STITCH, 100, 10)    # tracé = arrivée du saut + 2 points
    p.add_stitch_absolute(pe.STITCH, 100, 20)
    p.add_command(pe.COLOR_CHANGE)
    p.add_stitch_absolute(pe.STITCH, 0, 50)
    p.add_stitch_absolute(pe.STITCH, 10, 50)
    p.add_command(pe.TRIM)
    p.add_command(pe.END)
    return p


def test_blocks_stops_and_totals():
    s = build(pattern())
    assert s.total == 8
    assert [(b.rgb, b.start, b.end) for b in s.blocks] == [(0xFF0000, 0, 6), (0x0000FF, 6, 8)]
    assert s.next_stop(0) == 6 and s.next_stop(6) == 8 and s.next_stop(8) == 8
    assert s.prev_stop(8) == 6 and s.prev_stop(6) == 0 and s.prev_stop(0) == 0
    assert s.needle(0) == (0, 0) and s.needle(3) == (20, 0) and s.needle(99) == (10, 50)


def test_partial_runs():
    s = build(pattern())
    r0, r1, r2 = s.runs
    assert [len(r.pts) for r in s.runs] == [4, 3, 2]
    assert r1.pts[0] == (100, 0) and r1.cum == [4, 5, 6]      # l'arrivée du saut n'est pas un point cousu
    assert r0.visible(0) == 0 and r0.visible(1) == 1 and r0.visible(2) == 2 and r0.visible(99) == 4
    assert r1.visible(4) == 1 and r1.visible(5) == 2           # segment visible dès le premier point après le saut
    assert r2.visible(6) == 0 and r2.visible(7) == 1 and r2.visible(8) == 2


def test_seconds_grow_with_index_and_count_changes():
    s = build(pattern())
    assert s.seconds(0) == 0 and s.seconds(5) < s.seconds(6) < s.seconds(8)
    assert s.trims == [8] and s.changes == [6]


def test_empty_pattern():
    s = build(EmbPattern())
    assert s.total == 0 and s.runs == [] and s.needle(0) is None and s.next_stop(0) == 0 and s.bounds() == (0, 0, 0, 0)


def test_flattened_page_matches_stitch_count():
    obj = StitchObject(pattern(), "a")
    s = build(flatten(Page("p", [obj, StitchObject(pattern((0x00FF00, 0xFFFF00)), "b", dx=500)])))
    assert s.total == 16 and len(s.blocks) == 4 and s.blocks[0].start == 0 and s.blocks[-1].end == 16


def test_jump_lines():
    assert jump_lines(pattern()) == [(0xFF0000, (30, 0), (100, 0))]
