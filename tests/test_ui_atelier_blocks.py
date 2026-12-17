"""Atelier : motif ouvert en un calque par bloc de couleur (couleurs du fichier ou du catalogue), œil, survol et clic de la Séquence, hauteur de Fils."""
import pyembroidery as pe
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from core.atelier import io
from core.atelier.document import color_runs
from core.palettes import default_rgb
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage
from PySide6.QtWidgets import QStyleOptionViewItem
from ui.atelier.panels import MAX_ROWS
from ui.atelier.rows import ROW_H, ROW_ROLE, as_objects
from ui.atelier.sections import ThreadsSection

RED, BLUE = 0xFF0000, 0x0000FF


def exp_file(tmp_path, blocks=3):
    """EXP de `blocks` blocs de couleur (le format n'a pas de couleurs)."""
    pat = pe.EmbPattern()
    for b in range(blocks):
        for i in range(6):
            pat.add_stitch_absolute(pe.STITCH, b * 100 + i * 10, i * 5)
        if b < blocks - 1:
            pat.add_command(pe.COLOR_CHANGE)
    pat.add_command(pe.END)
    p = tmp_path / "m.exp"
    pe.write_exp(pat, str(p))
    return str(p)


def pes_file(tmp_path):
    pat = pe.EmbPattern()
    for rgb in (RED, BLUE):
        pat.add_thread({"color": rgb})
        for i in range(6):
            pat.add_stitch_absolute(pe.STITCH, i * 10 + (rgb == BLUE) * 200, i * 5)
        pat.add_command(pe.COLOR_CHANGE)
    pat.add_command(pe.END)
    p = tmp_path / "m.pes"
    pe.write_pes(pat, str(p))
    return str(p)


def rgbs(doc):
    return [color_runs(o.pattern)[0][0] for o in doc.page.objects]


def test_pes_gives_one_colored_object_per_block(tmp_path):
    doc = io.open_path(pes_file(tmp_path))
    got = rgbs(doc)         # PES ramène les fils à sa palette : couleurs du fichier, distinctes, pas de gris de repli
    assert len(doc.page.objects) == 2 and got[0] != got[1] and 0x808080 not in got


def test_exp_without_colors_uses_catalogue_default_not_gray(tmp_path):
    doc = io.open_path(exp_file(tmp_path))
    assert rgbs(doc) == [default_rgb(i) for i in range(3)]


def test_catalogue_palette_wins_only_when_it_covers_all_blocks(tmp_path):
    path = exp_file(tmp_path)
    assert rgbs(io.open_path(path, {0: RED, 1: BLUE, 2: 0x00FF00})) == [RED, BLUE, 0x00FF00]
    assert rgbs(io.open_path(path, {0: RED})) == [default_rgb(i) for i in range(3)]


@pytest.fixture
def atelier(qtbot, ctx, tmp_path):
    page_mod.clipboard.clear()
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.show()
    assert p.open_path(exp_file(tmp_path, 4))
    return p


def row_pos(view, item):
    return view.visualItemRect(item).center()


def test_sequence_eye_hides_block_objects(atelier):
    seq, doc = atelier.panels.sequence, atelier.doc
    objs = doc.page.objects
    parent = seq.tree.topLevelItem(0)
    seq._hit(parent.data(0, Qt.ItemDataRole.UserRole), "eye", Qt.KeyboardModifier.NoModifier)
    assert [o.visible for o in objs] == [False, True, True, True]
    assert not atelier.view.item_for(objs[0]).isVisible()
    assert seq.tree.topLevelItem(0).data(0, ROW_ROLE)[0] is False
    seq._hit(seq.tree.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole), "eye", Qt.KeyboardModifier.NoModifier)
    assert all(o.visible for o in objs)


def test_sequence_click_selects_block_then_child(atelier):
    seq, objs = atelier.panels.sequence, atelier.doc.page.objects
    seq.tree.topLevelItem(1).setSelected(True)
    assert atelier.selected() == [objs[1]]
    seq.tree.clearSelection()
    seq.tree.topLevelItem(2).child(0).setSelected(True)
    assert atelier.selected() == [objs[2]]
    atelier.select([objs[3]])                                   # vue -> listes
    assert seq.tree.topLevelItem(3).isSelected()
    assert atelier.panels.objects.list.selectedItems()[0].data(Qt.ItemDataRole.UserRole) is objs[3]


def test_hover_highlights_object_in_view(atelier, qtbot):
    objs = atelier.doc.page.objects
    lst = atelier.panels.objects.list
    vp = lst.viewport()
    item = lst.item(0)                                          # dernier cousu en haut
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(row_pos(lst, item)), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    atelier.panels.objects.hover.eventFilter(vp, ev)
    hot = [it.obj for it in atelier.view.stitch_items() if it.hot]
    assert hot == [objs[-1]]
    assert atelier.view.item_for(objs[0]).opacity() < 1 and atelier.view.item_for(objs[-1]).opacity() == 1
    atelier.panels.objects.hover.reset()
    assert not any(it.hot for it in atelier.view.stitch_items())
    assert all(it.opacity() == 1 for it in atelier.view.stitch_items())


def test_hover_on_block_row_highlights_all_its_objects(atelier):
    seq = atelier.panels.sequence
    data = seq.tree.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole)
    atelier.view.set_hover(as_objects(data))
    assert [it.hot for it in atelier.view.stitch_items()] == [True, False, False, False]


def test_calques_list_fits_rows_and_caps_at_12(atelier, tmp_path):
    lst = atelier.panels.objects.list
    assert lst.height() == 4 * ROW_H + 2 * lst.frameWidth()
    assert atelier.open_path(exp_file(tmp_path, 20)) is True         # même fichier : onglet déjà ouvert, on vérifie le plafond autrement
    atelier.doc.page.objects.extend(o.clone() for o in list(atelier.doc.page.objects) * 4)
    atelier.panels.objects.refresh()
    assert lst.height() == MAX_ROWS * ROW_H + 2 * lst.frameWidth()


def test_thread_rows_are_taller_than_one_line(atelier):
    sec = ThreadsSection(atelier)
    sec.list.clear()
    sec.list.addItem("fil")
    sec.list.addItem("fil\nMadeira 1147 · Red\n3\n4")
    d, m = sec.list.itemDelegate(), sec.list.model()
    opt = QStyleOptionViewItem()
    opt.initFrom(sec.list)
    one, many = (d.sizeHint(opt, m.index(i, 0)).height() for i in (0, 1))
    assert many > one                                               # la hauteur suit le nombre de lignes de texte (fil : nom, puis référence)
