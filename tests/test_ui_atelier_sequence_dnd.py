"""Atelier : Séquence (glisser-déposer d'un bloc ou d'un objet, pastille) et Fils (clic = sélection, pastille = recolorer, note de palette)."""
import pytest
from PySide6.QtCore import Qt

from core.atelier import io
from ui.atelier import panels
from ui.atelier.page import AtelierPage
from ui.atelier.rows import BLOCK_ROLE
from tests.test_ui_atelier_blocks import exp_file, pes_file


@pytest.fixture
def atelier(qtbot, ctx, tmp_path):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.show()
    assert p.open_path(exp_file(tmp_path, 4))
    return p


def test_drop_block_moves_its_objects_and_undo(atelier):
    seq, doc = atelier.panels.sequence, atelier.doc
    objs = list(doc.page.objects)
    seq.tree.topLevelItem(0).setSelected(True)
    seq._drop(seq.tree.topLevelItem(2).data(0, Qt.ItemDataRole.UserRole), True)      # bloc 1 après le bloc 3
    names = [o.name for o in objs]
    assert [o.name for o in doc.page.objects] == [names[1], names[2], names[0], names[3]]
    atelier.undo()
    assert [o.name for o in atelier.doc.page.objects] == names


def test_drop_object_before_block(atelier):
    seq, doc = atelier.panels.sequence, atelier.doc
    objs = list(doc.page.objects)
    atelier.select([objs[3]])
    seq._drop(seq.tree.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole), False)
    assert all(a is b for a, b in zip(doc.page.objects, [objs[3], objs[0], objs[1], objs[2]]))


def test_swatch_hit_recolors_block_in_one_undo(atelier, monkeypatch):
    seq, doc = atelier.panels.sequence, atelier.doc
    monkeypatch.setattr(panels, "choose_color", lambda parent, rgb: 0x123456)
    before = [int(o.pattern.threadlist[0].color) for o in doc.page.objects]
    seq._hit(seq.tree.topLevelItem(1).data(0, BLOCK_ROLE), "swatch", Qt.KeyboardModifier.NoModifier)
    got = [int(o.pattern.threadlist[0].color) for o in doc.page.objects]
    assert got[1] == 0x123456 and got[0] == before[0] and got[2] == before[2]
    atelier.undo()
    assert [int(o.pattern.threadlist[0].color) for o in atelier.doc.page.objects] == before


def test_thread_row_click_selects_swatch_click_recolors(atelier, monkeypatch):
    sec, objs = atelier.panels.threads, atelier.doc.page.objects
    it = sec.list.item(2)
    sec._clicked(it)
    assert atelier.selected() == [objs[2]]
    monkeypatch.setattr(panels, "choose_color", lambda parent, rgb: 0x654321)
    sec._clicked(sec.list.item(0), True)
    assert int(objs[0].pattern.threadlist[0].color) == 0x654321


def test_palette_note_only_for_files_without_palette(atelier, tmp_path):
    sec = atelier.panels.threads
    sec.refresh()
    assert not sec.note.isHidden()                  # EXP : couleurs inventées
    assert io.open_path(pes_file(tmp_path)).substitute_colors is False
    atelier.doc.substitute_colors = False
    sec.refresh()
    assert sec.note.isHidden()
