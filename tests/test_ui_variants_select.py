"""Variantes sélectionnables du panneau Propriétés, rétine des pastilles, carte Machine."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from ui.widgets.variants_list import ColorStrip


def _open(qtbot, dwin):
    m = next(m for m in dwin.grid.motifs.rows if m.title == "poire 103x78")
    dwin.state.set_selection([m.id])
    pp = dwin.properties
    qtbot.waitUntil(lambda: pp._pid == m.id and len(pp.variants.rows) == 3, timeout=3000)
    return m, pp


def test_default_is_chef_and_click_selects_one_variant(qtbot, dwin):
    m, pp = _open(qtbot, dwin)
    assert pp.selected_variant_id is None
    got = []
    pp.variant_selected.connect(got.append)
    pes = next(r for r in pp.variants.rows if r.motif.format == "pes")
    jef = next(r for r in pp.variants.rows if r.motif.format == "jef")
    QTest.mouseClick(pes, Qt.MouseButton.LeftButton)
    assert pp.selected_variant_id == pes.motif.id and got == [pes.motif.id]
    assert pes.selected and pes.toggle.isChecked()                       # dépliée et mise en évidence
    assert pp.f_file.toolTip().endswith(".pes") and pp.current_path.endswith(".pes")
    QTest.mouseClick(jef, Qt.MouseButton.LeftButton)
    assert [r.selected for r in pp.variants.rows].count(True) == 1 and jef.selected and not pes.selected
    assert pp.current_path.endswith(".jef")


def test_keyboard_navigation(qtbot, dwin):
    m, pp = _open(qtbot, dwin)
    vl = pp.variants
    QTest.keyClick(vl, Qt.Key.Key_Down)
    assert pp.selected_variant_id == vl.rows[0].motif.id
    QTest.keyClick(vl, Qt.Key.Key_Down)
    assert pp.selected_variant_id == vl.rows[1].motif.id
    QTest.keyClick(vl, Qt.Key.Key_Up)
    assert pp.selected_variant_id == vl.rows[0].motif.id


def test_variant_shows_its_own_properties_and_resets_on_other_motif(qtbot, dwin):
    m, pp = _open(qtbot, dwin)
    row = pp.variants.rows[1]
    pp.variants.select(row.motif.id, emit=True)
    assert pp.f_points.text() == f"{row.motif.stitch_count:,}".replace(",", " ")
    assert len(pp.colors) == len(dwin.state.motifs.colors(row.motif.id))
    pp._load_one()                                                       # rechargement : la variante reste
    assert pp.selected_variant_id == row.motif.id and pp.current_path.endswith("." + row.motif.format)
    other = next(x for x in dwin.grid.motifs.rows if x.title != m.title)
    dwin.state.set_selection([other.id])
    assert pp.selected_variant_id is None


def test_variant_colors_are_swatches(qtbot, dwin):
    m, pp = _open(qtbot, dwin)
    row = pp.variants.rows[0]
    strips = row.findChildren(ColorStrip)
    assert len(strips) == 1 and "couleur" in strips[0].toolTip()


def test_pixmap_dpr_never_below_two(qapp):
    from ui.widgets.properties import dot
    from ui.widgets.tags_panel import swatch
    for ic in (dot(0xFF0000), swatch("#00ff00")):
        assert ic.availableSizes()[0].width() >= 28          # au moins 2x (14 px logiques)
    assert QGuiApplication.primaryScreen() is not None


def test_machine_card_keeps_full_name_and_states(qtbot, dwin):
    card = dwin.machine_card
    assert card.name_label.text() == "BERNINA B 570 QE" and card.state_label.text() == "Non reliée"
    assert "BERNINA B 570 QE" in card.accessibleName()
    assert card.name_label.width() >= card.name_label.fontMetrics().horizontalAdvance(card.name_label.text())


def test_click_on_variant_head_opens_and_stays_open(qtbot, dwin):
    """Régression : la sélection dépliait la ligne puis le même clic la repliait aussitôt."""
    from PySide6.QtCore import QPoint
    _m, pp = _open(qtbot, dwin)
    pes = next(r for r in pp.variants.rows if r.motif.format == "pes")
    head = QPoint(pes.width() // 2, pes.toggle.geometry().center().y())
    QTest.mouseClick(pes, Qt.MouseButton.LeftButton, pos=head)
    assert pes.selected and pes.toggle.isChecked()
    qtbot.wait(300)                                                      # fin de l'animation : toujours dépliée
    assert pes.details.isVisible()
    QTest.mouseClick(pes, Qt.MouseButton.LeftButton, pos=head)           # 2e clic sur l'en-tête : replie
    assert not pes.toggle.isChecked()
