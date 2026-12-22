"""Atelier lot 6 : onglet « Outils » (sections Objets, Points, Transformation, Fils, Document)."""
import pyembroidery as pe
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QAbstractScrollArea
from pyembroidery import EmbPattern, EmbThread

from core.atelier import transform, zigzag
from core.atelier.digitize import LetteringSource
from core.atelier.digitize.assemble import stitch_polygons
from core.atelier.digitize.params import KIND_PARAMS, UNAVAILABLE, DigitizeParams
from core.atelier.document import StitchObject
from tests.test_ui_atelier import make_pes
from ui.atelier import page as page_mod
from ui.atelier import rows, sections
from ui.atelier.page import AtelierPage

needs_zigzag = pytest.mark.skipif(not zigzag.available(), reason="moteur ZigZag absent")
RINGS = [[(0.0, 0.0), (24.0, 0.0), (24.0, 14.0), (0.0, 14.0)]]


def make_vector(rgb=0xFF0000, name="vec", **kw) -> StitchObject:
    params = DigitizeParams()
    src = LetteringSource("A", "Sans", 10.0, "left", 0.0, rgb, params, RINGS)
    return StitchObject(stitch_polygons(RINGS, params, rgb), name, source=src, **kw)


def make_plain(rgb=0x00FF00, name="plain", x=0.0, n=20, **kw) -> StitchObject:
    pat = EmbPattern()
    t = EmbThread()
    t.color = rgb
    pat.add_thread(t)
    for i in range(n):
        pat.add_stitch_absolute(pe.STITCH, x + (i % 2) * 200, i * 5)
    pat.add_command(pe.END)
    return StitchObject(pat, name, **kw)


def n_hist(p):
    return len(p.history()._undo)


def commit(spin, value):
    spin.setValue(value)
    spin.editingFinished.emit()


@pytest.fixture
def atelier(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(1000, 800)
    p.show()
    page_mod.clipboard.clear()
    return p


@pytest.fixture
def two_ctx(qtbot, ctx, tmp_path):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.open_path(make_pes(tmp_path / "a.pes"))
    return p


@pytest.fixture
def two(atelier, tmp_path):
    """Un fichier de points rouge/bleu puis un objet vectoriel vert, historique vide."""
    p = atelier
    p.open_path(make_pes(tmp_path / "a.pes"))
    p.doc.page.objects.append(make_vector(0x00AA00))
    p._reload()
    p.doc.dirty = False
    p.history().clear()
    return p


def open_all(p):
    for s in p.panels.inspector.sections.values():
        s.set_open(True, animate=False)


# --- structure et sections -------------------------------------------------------------------------------
def test_tab_titles(atelier):
    assert atelier.panels.strip.titles == ["Calques", "Séquence"]
    assert list(atelier.panels.inspector.sections) == ["points", "transform", "threads", "pages", "document", "display"]
    assert atelier.panels.stack.count() == 2 and atelier.panels.stack.widget(0) is atelier.panels.objects


def test_section_toggle_click_keyboard_and_accessible_name(qtbot, atelier):
    sec = atelier.panels.inspector.sections["transform"]
    assert sec.is_open and sec.header.accessibleName() == "Transformation, ouvert"
    sec.header.click()
    assert not sec.is_open and not sec.body.isVisibleTo(sec) and sec.header.accessibleName() == "Transformation, replié"
    assert sec.header.focusPolicy() == Qt.FocusPolicy.TabFocus
    qtbot.keyClick(sec.header, Qt.Key.Key_Space)
    assert sec.is_open and sec.body.isVisibleTo(sec)
    assert not sec.more.isVisibleTo(sec)


def test_sections_state_persisted(qtbot, ctx):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.panels.inspector.sections["transform"].header.click()
    p.panels.inspector.sections["pages"].header.click()
    assert ctx.settings.get("atelier_sections") == {"transform": False, "pages": True}
    q = AtelierPage(ctx=ctx)
    qtbot.addWidget(q)
    s = q.panels.inspector.sections
    assert not s["transform"].is_open and s["points"].is_open and s["document"].is_open
    assert s["pages"].is_open


def test_narrow_panel_has_no_horizontal_scroll(qtbot, two):
    p = two
    open_all(p)
    p.select([p.doc.page.objects[0]])
    tools = p.panels.inspector
    tools.resize(260, 700)
    p.panels.resize(260, 760)
    qtbot.wait(20)
    assert tools.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert tools.widget().minimumSizeHint().width() <= tools.viewport().width()
    assert not tools.horizontalScrollBar().isVisible() or tools.horizontalScrollBar().maximum() == 0
    assert isinstance(tools, QAbstractScrollArea)


def test_focus_transform_opens_section(qtbot, atelier):
    panels = atelier.panels
    panels.show()                                         # hébergé par la fenêtre principale ; ici fenêtre propre
    atelier.panels.inspector.sections["transform"].set_open(False, animate=False)
    atelier.focus_transform()
    assert atelier.panels.inspector.sections["transform"].is_open
    assert panels.focusWidget() is atelier.panels.inspector.sections["transform"].header     # rien de sélectionné
    atelier.doc.page.objects.append(make_plain())
    atelier._reload()
    atelier.select(atelier.doc.page.objects)
    atelier.focus_transform()
    spin = atelier.panels.props.angle_spin                                               # objet seul : angle absolu
    assert panels.focusWidget() in (spin, spin.lineEdit())


# --- Objets ----------------------------------------------------------------------------------------------
def test_objects_rows_counts_and_move_with_undo(two):
    p = two
    ob = p.panels.objects
    a, b = p.doc.page.objects
    assert ob.list.count() == 2 and ob.count_label.text() == "2 calques" and not ob.empty.isVisibleTo(ob)
    assert [ob.list.item(i).data(sections.COUNT_ROLE) for i in range(2)] == [sections.stitch_count(b), sections.stitch_count(a)]
    assert not ob.list.item(0).icon().isNull()
    p.select([b])
    assert ob.down_btn.isEnabled() and not ob.up_btn.isEnabled()        # b est le dernier cousu : en haut de la liste
    assert "plus tôt" in ob.down_btn.toolTip() and "plus tard" in ob.up_btn.toolTip()
    ob.down_btn.click()
    assert p.doc.page.objects == [b, a] and ob.objects() == [b, a] and n_hist(p) == 1
    assert ob.list.item(0).data(Qt.ItemDataRole.UserRole) is a            # a est maintenant le dernier cousu : en haut
    p.select([b])
    ob.up_btn.click()
    assert p.doc.page.objects == [a, b]
    ob.move("first")
    assert p.doc.page.objects == [b, a]
    ob.move("last")
    assert p.doc.page.objects == [a, b]
    p.undo()                                              # l'annulation remplace les objets par des copies
    assert [o.name for o in p.doc.page.objects] == [o.name for o in (b, a)] and [o.name for o in ob.objects()] == ["vec", "a"]


def test_objects_shortcut_function_and_hat_disables_reorder(two):
    a, b, c = make_plain(name="a"), make_plain(name="b"), make_plain(name="c")
    assert sections.moved([a, b, c], [c], "earlier") == [a, c, b]
    assert sections.moved([a, b, c], [a, b], "later") == [c, a, b]
    assert sections.moved([a, b, c], [b], "first") == [b, a, c]
    p = two
    ob = p.panels.objects
    p.select([p.doc.page.objects[1]])
    p.set_doc_setting("hat", True)
    assert not ob.up_btn.isEnabled() and not ob.down_btn.isEnabled() and "casquette" in ob.up_btn.toolTip() and "calculé" in ob.caption.text()
    assert ob.list.dragDropMode() == ob.list.DragDropMode.NoDragDrop
    before = list(p.doc.page.objects)
    ob.move("first")
    assert p.doc.page.objects == before


def test_objects_empty_and_add_menu(atelier):
    ob = atelier.panels.objects
    assert ob.empty.isVisibleTo(ob) and ob.empty.text() == "Aucun objet" and ob.count_label.text() == "0 calque"
    assert [a.text() for a in ob.add_btn.menu().actions()] == ["Importer…", "Lettrage…"]


# --- Points ----------------------------------------------------------------------------------------------
def test_points_disabled_states(two):
    p, pt = two, two.panels.points
    p.select([])
    assert pt.note.text() == "Sélectionnez un objet" and not any(b.isEnabled() for b in pt.tiles.values())
    p.select([p.doc.page.objects[0]])
    assert "type non modifiable" in pt.note.text() and not any(b.isEnabled() for b in pt.tiles.values())
    assert not pt.form_host.isVisibleTo(pt)


def test_points_without_engine_only_fill(two, monkeypatch):
    monkeypatch.setattr(zigzag, "available", lambda: False)
    p, pt = two, two.panels.points
    p.select([p.doc.page.objects[1]])
    assert pt.tiles["fill"].isEnabled() and pt.tiles["fill"].isChecked()
    assert not pt.tiles["satin"].isEnabled() and "ZigZag" in pt.tiles["satin"].toolTip()


@needs_zigzag
def test_points_kind_changes_stitches_one_history_entry(two):
    p, pt = two, two.panels.points
    vec = p.doc.page.objects[1]
    p.select([vec])
    assert all(pt.tiles[k].isEnabled() for k in pt.tiles if k not in UNAVAILABLE) and pt.tiles["fill"].isChecked()
    n0 = len(vec.pattern.stitches)
    pt.tiles["satin"].click()
    assert vec.source.params.kind == "satin" and len(vec.pattern.stitches) != n0 and n_hist(p) == 1
    assert pt.tiles["satin"].isChecked() and not pt.tiles["fill"].isChecked()
    assert p.selected() == [vec]
    p.undo()
    vec = p.doc.page.objects[1]
    assert vec.source.params.kind == "fill" and len(vec.pattern.stitches) == n0


@needs_zigzag
def test_points_params_commit_and_reset(two):
    p, pt = two, two.panels.points
    vec = p.doc.page.objects[1]
    p.select([vec])
    pt.tiles["satin"].click()
    p.history().clear()
    sp = pt.fields["s"]
    assert sp.value() == pytest.approx(0.4) and set(pt.fields) == {q.token for q in KIND_PARAMS["satin"]}
    n0 = len(vec.pattern.stitches)
    sp.setValue(0.8)                                      # pas encore validé
    assert n_hist(p) == 0 and "s" not in vec.source.params.stitch
    sp.editingFinished.emit()
    assert vec.source.params.stitch == {"s": 0.8} and n_hist(p) == 1 and len(vec.pattern.stitches) != n0
    assert pt.reset_btn.isEnabled()
    pt.reset_btn.click()
    assert vec.source.params.stitch == {} and n_hist(p) == 2


@needs_zigzag
def test_points_mixed_kinds_and_mixed_values(two):
    p, pt = two, two.panels.points
    v2 = make_vector(0x0000FF, "v2")
    p.doc.page.objects.append(v2)
    p._reload()
    v1 = p.doc.page.objects[1]
    p.select([v1])
    pt.tiles["satin"].click()
    p.select([v1, v2])
    assert pt.note.text() == "Types différents" and not any(b.isChecked() for b in pt.tiles.values())
    pt.tiles["satin"].click()
    assert v1.source.params.kind == v2.source.params.kind == "satin"
    commit(pt.fields["s"], 0.6)
    assert v1.source.params.stitch == v2.source.params.stitch == {"s": 0.6}
    p.select([v2])
    commit(pt.fields["s"], 0.5)
    p.select([v1, v2])
    assert pt.fields["s"].value() == pt.fields["s"].minimum() and pt.fields["s"].text() == "—"


# --- Transformation --------------------------------------------------------------------------------------
def test_transform_states(two):
    p, pr = two, two.panels.props
    a, b = p.doc.page.objects
    p.select([])
    assert pr.empty.text() == "Rien de sélectionné" and not pr.form.isVisibleTo(pr)
    p.select([a])
    assert pr.form.isVisibleTo(pr) and pr.name_edit.isVisibleTo(pr) and pr.width_spin.isEnabled()
    assert not pr.ratio_box.isEnabled() and pr.ratio_box.isChecked()
    p.select([a, b])
    assert not pr.name_edit.isVisibleTo(pr) and not pr.angle_spin.isEnabled()
    assert pr.width_spin.isEnabled() and pr.height_spin.isEnabled() and not pr.scale_spin.isEnabled()      # échelle de groupe : L et H
    assert "Faire pivoter" in pr.angle_spin.toolTip()
    cx, cy = transform.center([a, b])
    assert pr.x_spin.value() == pytest.approx(cx / 10, abs=0.06) and pr.y_spin.value() == pytest.approx(cy / 10, abs=0.06)


def test_transform_spin_one_history_entry_per_commit(two):
    p, pr = two, two.panels.props
    a = p.doc.page.objects[0]
    p.select([a])
    pr.x_spin.setValue(1.0)
    pr.x_spin.setValue(2.0)
    pr.x_spin.setValue(3.0)
    assert n_hist(p) == 0
    pr.x_spin.editingFinished.emit()
    assert a.dx == 30 and n_hist(p) == 1
    pr.x_spin.editingFinished.emit()                      # focus perdu sans changement : rien
    assert n_hist(p) == 1


def test_transform_rename_goes_through_history(two):
    p, pr = two, two.panels.props
    a = p.doc.page.objects[0]
    p.select([a])
    pr.name_edit.setText("Nouveau")
    pr.name_edit.editingFinished.emit()
    assert a.name == "Nouveau" and n_hist(p) == 1
    p.undo()
    assert p.doc.page.objects[0].name == "a"


def test_transform_group_move_and_rotate_keep_union_centre(two):
    p, pr = two, two.panels.props
    a, b = p.doc.page.objects
    p.select([a, b])
    c0 = transform.center([a, b])
    commit(pr.rotate_spin, 30)
    assert pr.rotate_spin.value() == 0 and n_hist(p) == 1
    c1 = transform.center([a, b])
    assert c1[0] == pytest.approx(c0[0], abs=3) and c1[1] == pytest.approx(c0[1], abs=3)
    assert a.angle == pytest.approx(30) and b.angle == pytest.approx(30)
    pr.angle_spin.setValue(pr.angle_spin.value())
    assert pr.angle_spin.text() != "—"                    # angle commun
    a.angle = 10
    p.touch(a)
    assert pr.angle_spin.text() == "—"                    # angles différents
    p.history().clear()
    commit(pr.x_spin, pr.x_spin.value() + 5)
    assert n_hist(p) == 1
    cx, _ = transform.center([a, b])
    assert cx == pytest.approx(c1[0] + 50, abs=8)


def test_transform_quarter_turn_and_flip_buttons(two):
    p, pr = two, two.panels.props
    a = p.doc.page.objects[0]
    p.select([a])
    pr.rot_right.click()
    assert a.angle == 90
    pr.rot_left.click()
    pr.rot_left.click()
    assert a.angle == -90
    pr.flip_h.trigger()
    assert a.mirror_x
    pr.flip_v.trigger()
    assert a.mirror_y and n_hist(p) == 5


# --- Fils ------------------------------------------------------------------------------------------------
def test_sequence_groups_objects_by_color_block(qtbot, atelier):
    p = atelier
    p.doc.page.objects[:] = [make_plain(0xFF0000, "a"), make_plain(0x00AA00, "b", x=900), make_plain(0xFF0000, "c", x=1800)]
    p._reload()
    tree = p.panels.sequence.tree
    want = [n for o in p.doc.page.objects for _c, n in sections.block_counts(o)]
    assert tree.topLevelItemCount() == 3 and [tree.topLevelItem(i).data(0, sections.COUNT_ROLE) for i in range(3)] == want
    first = tree.topLevelItem(0)
    assert first.text(0).startswith("1 ") and tree.topLevelItem(2).text(0).startswith("3 ")
    assert first.childCount() == 1 and first.child(0).text(0) == "a" and not first.child(0).icon(0).isNull()
    assert first.child(0).data(0, sections.COUNT_ROLE) == want[0]
    assert p.panels.sequence.foot.label.text() == "3 blocs de couleur · 2 coupes"
    p.select([p.doc.page.objects[1]])                                       # sélection : enfant et bloc surlignés
    assert [tree.topLevelItem(i).isSelected() for i in range(3)] == [False, True, False] and tree.topLevelItem(1).child(0).isSelected()
    tree.setCurrentItem(tree.topLevelItem(2).child(0))
    assert p.selected() == [p.doc.page.objects[2]]


def test_sequence_tab_alone_hides_inspector(qtbot, two):
    pn = two.panels
    pn.show_index(0)
    assert pn.inspector.isVisibleTo(pn) and pn.stack.currentWidget() is pn.objects
    pn.show_index(1)
    assert not pn.inspector.isVisibleTo(pn) and pn.stack.currentWidget() is pn.sequence
    assert pn.sequence.height() >= pn.height() - pn.strip.height() - 30         # l'arbre prend la hauteur
    pn.show_index(0)
    assert pn.inspector.isVisibleTo(pn)


def test_sequence_eye_toggles_block_and_footer_moves(two):
    p, seq = two, two.panels.sequence
    n = len(p.doc.page.objects)
    last = seq.tree.topLevelItem(seq.tree.topLevelItemCount() - 1)
    seq._hit(last.data(0, Qt.ItemDataRole.UserRole), "eye", Qt.KeyboardModifier.NoModifier)      # œil du bloc : masque ses objets
    assert not p.doc.page.objects[-1].visible and seq.tree.topLevelItemCount() >= n                # le bloc reste listé
    p.select([p.doc.page.objects[0]])
    assert not seq.foot.up.isEnabled() and seq.foot.down.isEnabled()            # déjà cousu en premier : ↑ inactif


def test_threads_tab_lists_each_thread_once(atelier):
    p = atelier
    p.doc.page.objects[:] = [make_plain(0xFF0000, "a"), make_plain(0x00AA00, "b", x=900), make_plain(0xFF0000, "c", x=1800)]
    p._reload()
    th = p.panels.threads
    want = [n for o in p.doc.page.objects for _c, n in sections.block_counts(o)]
    assert th.list.count() == 2 and th.list.item(0).data(sections.COUNT_ROLE) == want[0] + want[2]
    assert "2 objets" in th.list.item(0).text()
    assert th.regroup_btn.isVisibleTo(th) and p.panels.inspector.sections["threads"].body is th


def test_pages_list_lives_in_inspector(atelier):
    p = atelier
    assert p.panels.pages.section is p.panels.inspector.sections["pages"]
    p.add_page()
    assert p.panels.pages.list.count() == 2


def test_stitch_tiles_have_labels_and_fit_260px(qtbot, two):
    p = two
    open_all(p)
    p.select([p.doc.page.objects[1]])
    tools = p.panels.inspector
    p.panels.show()
    tools.resize(260, 700)
    p.panels.resize(260, 760)
    qtbot.wait(20)
    pt = p.panels.points
    host = pt.tiles["fill"].parentWidget()
    for k, b in pt.tiles.items():
        assert b.text().replace("\n", " ") == sections.tr(sections.KIND_NAMES[k]) and b.iconSize().width() == sections.TILE_ICON >= 22
        assert b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        assert max(b.fontMetrics().horizontalAdvance(t) for t in b.text().split("\n")) + 16 <= b.width()                # libellé entier visible, marges QSS comprises
        assert b.geometry().right() <= host.width() and b.geometry().left() >= 0           # dans la zone des tuiles
    assert host.cols >= 2 and len({b.y() for b in pt.tiles.values()}) > 1               # retour à la ligne
    assert not tools.horizontalScrollBar().isVisible() or tools.horizontalScrollBar().maximum() == 0
    tools.resize(560, 700)
    qtbot.wait(20)
    assert host.cols > 3
    tools.resize(260, 700)
    qtbot.wait(20)
    assert 2 <= host.cols < 5 and pt.minimumSizeHint().width() <= tools.viewport().width()


def test_calques_rows_icons_larger(two):
    ob = two.panels.objects
    assert ob.list.iconSize() == rows.ICON_SIZE
    assert ob.list.count() == 2 and ob.list.item(0).text() == two.doc.page.objects[-1].name


def test_threads_swatch_changes_all_matching_blocks_one_entry(two, monkeypatch):
    p, th = two, two.panels.threads
    p.doc.page.objects[:] = [make_plain(0xFF0000, "a"), make_plain(0x00AA00, "b", x=900), make_plain(0xFF0000, "c", x=1800)]
    p._reload()
    p.history().clear()
    monkeypatch.setattr("ui.atelier.panels.choose_color", lambda _p, _c: 0x123456)
    th._clicked(th.list.item(0), True)
    reds = [t.color for o in p.doc.page.objects for t in o.pattern.threadlist]
    assert reds == [0x123456, 0x00AA00, 0x123456] and n_hist(p) == 1


def test_threads_regroup_reorders_but_respects_overlap(two):
    p, th, seq = two, two.panels.threads, two.panels.sequence
    # A rouge, B bleu loin, C rouge loin : regrouper met C après A ; D bleu recouvre C : l'ordre C < D reste
    p.doc.page.objects[:] = [make_plain(0xFF0000, "A", x=0), make_plain(0x0000FF, "B", x=5000),
                             make_plain(0xFF0000, "C", x=10000), make_plain(0x0000FF, "D", x=10000)]
    p._reload()
    p.history().clear()
    assert seq.foot.label.text().startswith("4 blocs de couleur")
    th.regroup_btn.click()
    assert [o.name for o in p.doc.page.objects] == ["A", "C", "B", "D"] and n_hist(p) == 1
    assert seq.foot.label.text().startswith("2 blocs de couleur")
    p.undo()
    assert [o.name for o in p.doc.page.objects] == ["A", "B", "C", "D"]
    p.doc.page.objects[:] = [make_plain(0xFF0000, "C", x=0), make_plain(0x0000FF, "D", x=0), make_plain(0xFF0000, "E", x=0)]
    p._reload()
    th.regroup_btn.click()
    assert [o.name for o in p.doc.page.objects] == ["C", "D", "E"]       # D recouvre C et E : rien ne peut passer devant


def test_threads_regroup_disabled_with_hat(two):
    p, th = two, two.panels.threads
    p.set_doc_setting("hat", True)
    assert not th.regroup_btn.isEnabled() and "casquette" in th.regroup_btn.toolTip()


def test_threads_name_from_spool_collection(two, monkeypatch):
    class S:
        name, brand, ref = "Rouge vif", "Madeira", "1147"
    monkeypatch.setattr("core.spools.nearest", lambda rgb, k=1: [(S, 1.0)])
    assert sections.ThreadsSection.thread_name(0xFF0000)[0] == "Rouge vif 1147"
    monkeypatch.setattr("core.spools.nearest", lambda rgb, k=1: [(S, 30.0)])
    assert sections.ThreadsSection.thread_name(0xFF0000)[0] == "#FF0000"


# --- Document --------------------------------------------------------------------------------------------
@needs_zigzag
def test_document_settings_use_set_doc_setting(two, monkeypatch):
    p, dc = two, two.panels.document
    calls = []
    real = p.set_doc_setting
    monkeypatch.setattr(p, "set_doc_setting", lambda n, v: (calls.append((n, v)), real(n, v))[1])
    assert dc.fabric_box.count() == 8 and dc.fabric_box.itemData(0) == "standard"
    dc.fabric_box.setCurrentIndex(dc.fabric_box.findData("knit"))
    dc.fabric_box.activated.emit(dc.fabric_box.currentIndex())
    dc.overlaps.setChecked(False)
    dc.hat.setChecked(True)
    dc.connect_check.setChecked(True)
    commit(dc.connect_spin, 4.0)
    assert calls == [("fabric", "knit"), ("overlaps", False), ("hat", True), ("connect_mm", 2.0), ("connect_mm", 4.0)]
    s = p.doc.settings
    assert (s.fabric, s.overlaps, s.hat, s.connect_mm) == ("knit", False, True, 4.0) and n_hist(p) == 5
    dc.connect_check.setChecked(False)
    assert p.doc.settings.connect_mm == 0 and not dc.connect_spin.isEnabled()


def test_document_cloth_changes_background_and_reset(two, monkeypatch):
    p, dc = two, two.panels.document
    monkeypatch.setattr(sections, "choose_cloth", lambda _w, _c: 0x203040)
    n_before = [o.pattern.stitches[:] for o in p.doc.page.objects]
    dc.cloth_btn.click()
    assert p.doc.settings.cloth == 0x203040 and "203040" in dc.cloth_btn.text().upper() and n_hist(p) == 1
    assert [o.pattern.stitches for o in p.doc.page.objects] == n_before          # affichage seulement
    dc.cloth_reset.click()
    assert p.doc.settings.cloth is None and dc.cloth_btn.text() == "Par défaut"


def test_document_hoop_moved_here(two):
    p, dc = two, two.panels.document
    assert not hasattr(p.panels.props, "hoop_box")
    i = dc.hoop_box.findData(p.doc.hoop_mm)
    assert i >= 0 and dc.hoop_box.currentIndex() == i


# --- barre d'actions, export, barre d'outils -------------------------------------------------------------
@pytest.mark.parametrize("setting, want", [("dst", "dst"), (None, "exp"), ("zzz", "exp")])
def test_export_dialog_defaults_to_machine_format(qtbot, ctx, monkeypatch, setting, want):
    from PySide6.QtWidgets import QFileDialog
    if setting is not None:
        ctx.settings.set("machine_format", setting)
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    seen = {}

    def fake(_parent, _title, default, filters, selected):
        seen.update(default=default, selected=selected)
        return "", ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", fake)
    assert not p.export_current()
    assert seen["default"].endswith(f".{want}") and seen["selected"] == f"{want.upper()} (*.{want})"


def test_export_without_extension_uses_machine_format(qtbot, ctx, two_ctx, tmp_path):
    ctx.settings.set("machine_format", "dst")
    p = two_ctx
    assert p.export_to(str(tmp_path / "sortie"), "")
    assert (tmp_path / "sortie.dst").exists()


def test_toolbar_stitch_count_follows_selection(two):
    p = two
    tb = p.toolbar
    total = p.last_metrics["stitches"]
    digits = lambda t: int("".join(c for c in t if c.isdigit()))
    assert digits(tb.count_label.text()) == total and tb.count_label.toolTip() == "Points du motif / de la sélection"
    first = p.doc.page.objects[0]
    p.select([first])
    assert digits(tb.count_label.text()) == sections.stitch_count(first)
    p.select([])
    assert digits(tb.count_label.text()) == total
    p.doc.page.objects.append(make_plain(0x123456, "z", n=50))
    p._reload()
    assert digits(tb.count_label.text()) == p.last_metrics["stitches"] > total
    assert sections.fmt_count(8899) == "8\u202f899"


# --- lot A : onglet Document, valeurs par défaut, alerte de densité -------------------------------------
def test_document_tab_has_machine_preview_and_display(two_ctx):
    atelier = two_ctx
    pn = atelier.panels
    assert pn.inspector.sections["document"].body is pn.document and pn.inspector.sections["display"].body is pn.settings
    assert pn.stack.count() == 2
    d = pn.document
    assert d.machine_label.text() == "EXP"
    assert d.cloth_btn.accessibleName() == "Aperçu sur"
    seen = []
    atelier.settings_requested.connect(lambda: seen.append(1))
    d.settings_btn.click()
    assert seen == [1]


def test_points_default_values_button_and_pileup_banner(two, monkeypatch):
    p, pt = two, two.panels.points
    vec = p.doc.page.objects[1]
    p.select([vec])
    assert pt.reset_btn.text() == "Valeurs par défaut"
    assert pt.density_label.isHidden()
    monkeypatch.setattr(sections, "thread_pileup", lambda o: 1.5)
    pt.refresh()
    assert not pt.density_label.isHidden() and pt.density_label.text() == "ⓘ Le fil s'accumule sur 1.50 mm²"


# --- lot 2 : Calques (ordre inversé, renommage, œil, badge de fin, pied) ---------------------------------
def test_objects_rename_inline_undoable(two):
    p = two
    ob = p.panels.objects
    it = ob.list.item(1)                                   # a : le premier cousu, en bas
    assert it.flags() & Qt.ItemFlag.ItemIsEditable
    it.setText("  Fleur ")
    assert p.doc.page.objects[0].name == "Fleur" and n_hist(p) == 1 and ob.list.item(1).text() == "Fleur"
    p.undo()
    assert p.doc.page.objects[0].name == "a" and ob.list.item(1).text() == "a"
    ob.list.item(1).setText("   ")                         # vide : refusé, le nom revient
    assert ob.list.item(1).text() == "a" and n_hist(p) == 0


def test_objects_eye_click_and_alt_click_hide_others(two):
    p = two
    ob = p.panels.objects
    a, b = p.doc.page.objects
    ob._hit(a, "eye", Qt.KeyboardModifier.NoModifier)
    assert not p.doc.page.objects[0].visible and n_hist(p) == 1
    p.undo()
    a, b = p.doc.page.objects
    assert a.visible
    ob._hit(a, "eye", Qt.KeyboardModifier.AltModifier)     # Option : isole a
    assert a.visible is True and not b.visible and ob.list.item(1).data(ob_row()) [0] and not ob.list.item(0).data(ob_row())[0]
    ob._hit(a, "eye", Qt.KeyboardModifier.AltModifier)     # déjà isolé : tout montrer
    assert a.visible and b.visible
    ob._hit(a, "lock", Qt.KeyboardModifier.AltModifier)
    assert a.locked and b.locked


def ob_row():
    from ui.atelier.panels import ROW_ROLE
    return ROW_ROLE


def test_objects_end_badge_menu_toggles_with_undo(two):
    p = two
    ob = p.panels.objects
    a, b = p.doc.page.objects
    p.select([a])
    assert ob.list.item(1).data(ob_row())[3] == (True, False) and ob.list.item(0).data(ob_row())[3] is None
    acts = ob.end_menu(a).actions()
    assert [x.text() for x in acts] == ["Couper après", "Arrêt après"] and acts[0].isChecked() and not acts[1].isChecked()
    acts[0].toggle()
    assert p.doc.page.objects[0].trim_after is False and n_hist(p) == 1
    assert ob.list.item(1).data(ob_row())[3] == (False, False)
    p.undo()
    assert p.doc.page.objects[0].trim_after is True


def test_objects_move_buttons_at_edges_and_counter(two):
    p = two
    ob = p.panels.objects
    a, b = p.doc.page.objects
    p.select([b])                                          # dernier cousu : ↑ (plus tard) inactif
    assert not ob.up_btn.isEnabled() and ob.down_btn.isEnabled() and ob.del_btn.isEnabled()
    p.select([a])                                          # premier cousu : ↓ (plus tôt) inactif
    assert ob.up_btn.isEnabled() and not ob.down_btn.isEnabled()
    p.select([])
    assert not any(x.isEnabled() for x in (ob.up_btn, ob.down_btn, ob.del_btn))
    assert ob.count_label.text() == "2 calques"
    p.delete_selected()
    p.select([p.doc.page.objects[0]])
    p.delete_selected()
    p.select([b])
    p.doc.page.objects[:] = [b]
    p._reload()
    assert ob.count_label.text() == "1 calque"


def _drag_handle(v, handle, dx, dy, mods=Qt.KeyboardModifier.NoModifier):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    pos = v._handle_points(v._sel_rect())[handle]
    vp = v.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, mods, pos)
    QTest.mouseMove(vp, pos + QPoint(dx // 2, dy // 2))
    QTest.mouseMove(vp, pos + QPoint(dx, dy))
    assert v._hs is not None
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, mods, pos + QPoint(dx, dy))


def test_resize_handles(atelier, tmp_path):
    p, v = atelier, atelier.view
    p.open_path(make_pes(tmp_path / "a.pes"))
    p.select_all()
    p.history().clear()
    x0, y0, x1, y1 = transform.union_bounds(p.doc.page.objects)
    w, h = x1 - x0, y1 - y0
    # coin bas-droit : proportionnel, ancre = coin haut-gauche
    _drag_handle(v, (1, 1), 30, 5)
    a = transform.union_bounds(p.doc.page.objects)
    assert a[:2] == pytest.approx((x0, y0), abs=1e-6) and (a[2] - a[0]) / w == pytest.approx((a[3] - a[1]) / h) and a[2] - a[0] > w
    assert n_hist(p) == 1
    p.undo()
    assert transform.union_bounds(p.doc.page.objects) == pytest.approx((x0, y0, x1, y1))
    # milieu droit : un seul axe ; Maj sur un coin : libre
    _drag_handle(v, (1, 0.5), 30, 0)
    b = transform.union_bounds(p.doc.page.objects)
    assert b[3] - b[1] == pytest.approx(h) and b[2] - b[0] > w
    p.undo()
    v._start_resize(v._handle_points(v._sel_rect())[(1, 1)])      # QTest.mouseMove n'envoie pas Maj : facteurs appelés directement
    r = v._hs["box"]
    far = QPointF(r.right() + 100, r.bottom())
    sx, sy = v._resize_factors(far, True)
    assert sx > 1 and sy == pytest.approx(1.0)
    sx, sy = v._resize_factors(far, False)
    assert sx == sy > 1
    v._cancel_rotation()
    # objets verrouillés : pas de poignées
    for o in p.doc.page.objects:
        o.locked = True
    assert v._sel_rect() is None
