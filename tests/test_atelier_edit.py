"""Édition des points : repères local/scène, déplacer, supprimer, insérer, annuler ; la structure des commandes est préservée."""
import pyembroidery as pe
import pytest
from pyembroidery import EmbPattern

from core.atelier import edit
from core.atelier.document import StitchObject


def make():
    p = EmbPattern()
    p.add_thread({"color": 0xFF0000})
    p.add_thread({"color": 0x0000FF})
    for x in (0, 100, 200):
        p.add_stitch_absolute(pe.STITCH, x, 0)
    p.add_stitch_absolute(pe.JUMP, 500, 0)
    p.add_stitch_absolute(pe.STITCH, 500, 50)
    p.add_stitch_absolute(pe.STITCH, 600, 50)
    p.add_command(pe.COLOR_CHANGE)
    p.add_stitch_absolute(pe.STITCH, 0, 300)
    p.add_stitch_absolute(pe.STITCH, 100, 300)
    p.add_command(pe.TRIM)
    p.add_command(pe.END)
    return p


def cmds(pat):
    return [s[2] & pe.COMMAND_MASK for s in pat.stitches]


def test_affine_matches_transformed_and_inverts():
    obj = StitchObject(make(), "o", dx=40, dy=-25, angle=33, mirror_x=True)
    idx = edit.stitch_indices(obj.pattern)
    glob = edit.global_points(obj)
    ref = [(s[0], s[1]) for s in obj.transformed().stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]
    assert [tuple(g) for g in glob] == [pytest.approx(r, abs=1e-6) for r in ref]
    x, y = edit.to_local(obj, *glob[3])
    assert (x, y) == pytest.approx(tuple(obj.pattern.stitches[idx[3]][:2]), abs=1e-6)


def test_move_global_follows_rotation_and_mirror():
    obj = StitchObject(make(), "o", angle=90, mirror_y=True, dx=10)
    idx = edit.stitch_indices(obj.pattern)
    before = edit.global_points(obj, idx[:1])[0]
    edit.move_global(obj, idx[:1], 7.0, -3.0)
    after = edit.global_points(obj, idx[:1])[0]
    assert (after[0] - before[0], after[1] - before[1]) == pytest.approx((7.0, -3.0), abs=1e-6)
    other = StitchObject(make(), "o", angle=90, mirror_y=True, dx=10)
    assert edit.global_points(obj, idx[1:2])[0] == pytest.approx(edit.global_points(other, idx[1:2])[0])   # les autres points ne bougent pas


def test_delete_keeps_commands_and_refuses_everything():
    pat = make()
    idx = edit.stitch_indices(pat)
    n_before = [c for c in cmds(pat) if c != pe.STITCH]
    assert edit.delete(pat, [idx[0], idx[4], 3]) == 2                 # l'entrée 3 est un saut : ignorée
    assert [c for c in cmds(pat) if c != pe.STITCH] == n_before
    assert len(edit.stitch_indices(pat)) == len(idx) - 2
    assert edit.delete(pat, edit.stitch_indices(pat)) == 0 and edit.stitch_indices(pat)


def test_insert_only_between_two_stitches():
    pat = make()
    idx = edit.stitch_indices(pat)
    assert edit.segments(pat) == [0, 1, 4, 7]
    seg = edit.nearest_segment(pat, 50, 4, 10)
    assert seg == (0, 50.0, 0.0)
    new = edit.insert(pat, seg[0], seg[1], seg[2])
    assert new == 1 and pat.stitches[1][:2] == [50.0, 0.0] and cmds(pat)[:4] == [pe.STITCH] * 4
    with pytest.raises(ValueError):
        edit.insert(pat, 3, 1, 1)                                     # segment 3 -> 4 traverse un saut
    assert edit.nearest_segment(pat, 350, 0, 10) is None              # le saut n'est pas un segment cousu
    assert len(edit.stitch_indices(pat)) == len(idx) + 1


def test_snapshot_restore_and_stack_limit():
    obj = StitchObject(make(), "o", scale=1.2, source="src")
    snap = edit.snapshot(obj)
    edit.detach(obj)
    edit.move(obj.pattern, [0], 5, 5)
    assert obj.source is None and obj.scale == 1.0
    edit.restore(obj, snap)
    assert obj.source == "src" and obj.scale == 1.2 and obj.pattern.stitches[0][:2] == [0, 0]
    stack = []
    for i in range(30):
        edit.push(stack, i)
    assert len(stack) == edit.UNDO_LIMIT and stack[-1] == 29
