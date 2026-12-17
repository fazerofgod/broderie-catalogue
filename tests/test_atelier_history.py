"""Annuler / rétablir par instantanés."""
import pyembroidery as pe

from core.atelier.document import DocSettings, Page, StitchObject, new_doc
from core.atelier.history import History, restore, snapshot


def _obj(name="a"):
    p = pe.EmbPattern()
    p.add_stitch_absolute(pe.STITCH, 0, 0)
    p.add_stitch_absolute(pe.STITCH, 10, 0)
    return StitchObject(p, name)


def test_snapshot_shares_points_and_restore_roundtrips():
    doc = new_doc("t")
    doc.page.objects.append(_obj("a"))
    doc.add_page().objects.append(_obj("b"))
    doc.settings.hat = True
    st = snapshot(doc)
    doc.pages[0].objects[0].dx = 99
    pat = doc.pages[0].objects[0].pattern
    assert st.pages[0][1][0].pattern.stitches is pat.stitches      # points partagés : jamais modifiés sur place
    pat.stitches = [list(s) for s in pat.stitches]                 # copier-sur-écriture, comme l'éditeur de points
    pat.stitches[0][0] = 42
    doc.settings.hat, doc.hoop_mm, doc.current = False, (1.0, 1.0), 0
    restore(doc, st)
    assert [p.name for p in doc.pages] == ["Page 1", "Page 2"] and doc.current == 1
    o = doc.pages[0].objects[0]
    assert o.dx == 0 and o.pattern.stitches[0][0] == 0
    assert doc.settings == DocSettings(hat=True) and doc.hoop_mm == (200.0, 200.0) and doc.dirty
    assert st.pages[1][1][0].pattern.threadlist is not doc.pages[1].objects[0].pattern.threadlist
    doc.pages[0].objects[0].dx = 5                       # l'instantané reste intact après restauration
    assert st.pages[0][1][0].dx == 0


def test_history_undo_redo_labels_and_limit():
    doc = new_doc("t")
    h = History(limit=2)
    assert not h.can_undo() and h.undo(snapshot(doc)) is None and h.redo(snapshot(doc)) is None
    for i in range(3):
        h.push(f"action {i}", snapshot(doc))
        doc.page.objects.append(_obj(str(i)))
    assert h.undo_label() == "action 2"
    st = h.undo(snapshot(doc))
    restore(doc, st)
    assert len(doc.page.objects) == 2 and h.redo_label() == "action 2" and h.can_redo()
    restore(doc, h.redo(snapshot(doc)))
    assert len(doc.page.objects) == 3 and not h.can_redo()
    h.undo(snapshot(doc))
    h.undo(snapshot(doc))
    assert not h.can_undo()                              # limite 2 : "action 0" oublié
    h.push("x", snapshot(doc))
    assert not h.can_redo()                              # push vide le rétablissement
    h.clear()
    assert not h.can_undo() and h.undo_label() == "" and isinstance(doc.page, Page)


def test_history_caps_total_stitches_and_tracks_saved_state(monkeypatch):
    from core.atelier import history
    doc = new_doc("t")
    doc.page.objects.append(_obj())                      # 2 points
    monkeypatch.setattr(history, "MAX_STITCHES", 5)
    h = History(clean=True)
    for _ in range(6):
        h.push("a", snapshot(doc))
    assert len(h._undo) == 2                             # 2 × 2 points ≤ 5 < 3 × 2
    h = History()
    assert h.is_saved()
    h.push("x", snapshot(doc))
    assert not h.is_saved()
    h.mark_saved()
    h.push("y", snapshot(doc))
    assert not h.is_saved()
    h.undo(snapshot(doc))
    assert h.is_saved()                                  # retour à l'état enregistré
    h.redo(snapshot(doc))
    assert not h.is_saved() and not History(clean=False).is_saved()


def test_restore_keeps_identity_of_unchanged_objects():
    doc = new_doc("t")
    doc.page.objects += [_obj("a"), _obj("b")]
    a, b = doc.page.objects
    st = snapshot(doc)
    b.dx = 7
    restore(doc, st)
    assert doc.page.objects[0] is a and doc.page.objects[1] is not b and doc.page.objects[1].dx == 0
