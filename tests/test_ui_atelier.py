"""Atelier : page, onglets, vue (zoom), règles, panneaux, presse-papiers, export, intégration à la fenêtre."""
import os

import pyembroidery as pe
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QFileDialog

from ui import dialogs
from ui.atelier import page as page_mod
from ui.atelier.page import AtelierPage
from ui.atelier.rulers import fmt_label, label_step
from ui.state import SCOPE_ATELIER, ZOOM_STEP
from ui.main_window import PAGE_ATELIER


def make_pes(path, w=300, blocks=1):
    """PES de `blocks` blocs de couleur (30 points chacun) ; un bloc = un seul calque à l'ouverture."""
    pat = pe.EmbPattern()
    for k, rgb in enumerate((0xFF0000, 0x0000FF)[:blocks]):
        if k:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({"color": rgb})
        for i in range(30):
            pat.add_stitch_absolute(pe.STITCH, (i % 2) * w, k * 150 + i * 5)
    pat.add_command(pe.END)
    pe.write_pes(pat, str(path))
    return str(path)


@pytest.fixture
def pes(tmp_path):
    return make_pes(tmp_path / "fleur.pes")


@pytest.fixture
def atelier(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(900, 600)
    p.show()
    page_mod.clipboard.clear()
    return p


def test_open_path_adds_tab_once(atelier, pes):
    assert len(atelier.docs) == 1 and atelier.current_doc().is_empty()
    assert atelier.open_path(pes)
    assert len(atelier.docs) == 1 and atelier.tabs.count() == 1          # le modèle vierge intact est remplacé
    assert atelier.open_path(pes)
    assert atelier.tabs.count() == 1
    atelier.new_model()
    assert atelier.tabs.count() == 2
    atelier.open_path(pes)                                               # déjà ouvert : l'onglet est activé
    assert atelier.tabs.count() == 2 and atelier.tabs.currentIndex() == 0


def test_open_bad_file_notifies(atelier, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a[2]))
    bad = tmp_path / "x.pes"
    bad.write_bytes(b"nope")
    assert not atelier.open_path(str(bad))
    assert seen and atelier.tabs.count() == 1


def test_close_clean_or_empty_is_immediate(atelier, pes, monkeypatch):
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: pytest.fail("question inattendue"))
    atelier.open_path(pes)
    atelier.new_model()
    assert atelier.close_tab(1)                      # vide
    assert atelier.close_tab(0)                      # propre : reste un modèle vierge
    assert atelier.tabs.count() == 1 and atelier.current_doc().is_empty()


def test_close_dirty_asks_and_cancel_keeps(atelier, pes, monkeypatch):
    atelier.open_path(pes)
    atelier.touch(atelier.doc.page.objects[0])
    asked = []
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: asked.append(a[2]))
    assert not atelier.close_tab(0)
    assert asked and atelier.tabs.count() == 1
    assert atelier.tabs.tabText(0).startswith("•")
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: "discard")
    assert atelier.close_tab(0)


def test_close_dirty_save_cancelled_keeps(atelier, pes, monkeypatch):
    atelier.open_path(pes)
    atelier.touch(atelier.doc.page.objects[0])
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: "save")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    assert not atelier.close_tab(0)
    assert atelier.docs and atelier.doc.dirty


def test_close_button_only_on_hovered_tab(atelier):
    atelier.new_model()
    bar = atelier.tabs
    bar.set_hover(1)
    assert bar.close_visible(1) and not bar.close_visible(0)
    b0, b1 = (bar.tabButton(i, bar.ButtonPosition.RightSide) for i in (0, 1))
    assert b1.isVisibleTo(bar) and not b0.isVisibleTo(bar)
    bar.set_hover(-1)
    assert not any(bar.close_visible(i) for i in range(2))


def test_zoom_steps_and_fit(atelier):
    v = atelier.view
    v.set_scale(1.0)
    v.zoom_by(1)
    assert v.scale_px == pytest.approx(ZOOM_STEP)
    v.zoom_by(-1)
    assert v.scale_px == pytest.approx(1.0)
    atelier.fit()
    hoop = v.mapFromScene(v.hoop_rect()).boundingRect()
    assert v.viewport().rect().contains(hoop)
    assert atelier.statusbar.zoom.currentText() == atelier.statusbar.zoom_label(v.scale_px)


def test_ruler_unit_labels():
    assert fmt_label(20, "mm") == "20" and fmt_label(20, "cm") == "2"
    assert fmt_label(-5, "cm") == "-0.5" and fmt_label(-0.0, "mm") == "0"
    assert label_step(10, "mm") == 10 and label_step(10, "cm") == 10 and label_step(30, "cm") == 5 \
        and label_step(30, "mm") == 2


def test_unit_toggle_updates_view_and_bar(atelier, pes):
    atelier.open_path(pes)
    atelier.toggle_unit()
    assert atelier.view.unit == "cm" and atelier.panels.settings.unit_box.currentData() == "cm"
    whole = atelier.actions.size_label.text()
    assert whole.endswith("cm")                                    # sans sélection : taille du motif ouvert
    atelier.select([atelier.doc.page.objects[0]])
    assert atelier.actions.size_label.text().endswith("cm")


def test_properties_empty_then_object(atelier, pes):
    props = atelier.panels.props
    assert props.empty.text() == "Rien de sélectionné" and not props.form.isVisibleTo(props)
    atelier.open_path(pes)
    obj = atelier.doc.page.objects[0]
    atelier.select([obj])
    assert props.form.isVisibleTo(props) and props.name_edit.text() == "fleur"
    props.x_spin.setValue(3.0)
    props.x_spin.editingFinished.emit()
    assert obj.dx == 30 and atelier.doc.dirty
    atelier.select([])
    assert props.empty.isVisibleTo(props)


def test_selection_syncs_with_objects_list(atelier, pes):
    atelier.open_path(pes)
    obj = atelier.doc.page.objects[0]
    lst = atelier.panels.objects.list
    lst.item(0).setSelected(True)
    assert atelier.selected() == [obj]
    atelier.select([])
    assert not lst.selectedItems()


def test_pages_add_delete_keeps_one(atelier):
    pages = atelier.panels.pages
    atelier.add_page()
    assert len(atelier.doc.pages) == 2 and pages.list.count() == 2 and atelier.doc.current == 1
    pages.list.setCurrentRow(0)
    assert atelier.doc.current == 0
    atelier.remove_page(0)
    atelier.remove_page(0)
    assert len(atelier.doc.pages) == 1 and not pages.del_btn.isEnabled()


def test_copy_paste_adds_object(atelier, pes):
    atelier.open_path(pes)
    obj = atelier.doc.page.objects[0]
    atelier.select([obj])
    atelier.copy()
    atelier.paste()
    objs = atelier.doc.page.objects
    assert len(objs) == 2 and objs[1] is not obj and objs[1].dx == obj.dx + 50 and objs[1].dy == obj.dy + 50
    assert atelier.selected() == [objs[1]] and len(atelier.view.stitch_items()) == 2


def test_mirror_center_angle_delete_color(atelier, pes, monkeypatch):
    atelier.open_path(pes)
    obj = atelier.doc.page.objects[0]
    atelier.select([obj])
    atelier.mirror("h")
    atelier.mirror("v")
    obj.dx = 100
    atelier.center_selection()
    atelier.set_angle(30)
    assert obj.mirror_x and obj.mirror_y and obj.dx == 0 and obj.angle == 30
    monkeypatch.setattr("ui.atelier.panels.choose_color", lambda _p, _c: 0x00FF00)
    th = atelier.panels.threads
    th._clicked(th.list.item(0), True)
    assert obj.pattern.threadlist[0].color == 0x00FF00
    atelier.delete_selected()
    assert not atelier.doc.page.objects


def test_item_move_commits_to_object(atelier, pes):
    atelier.open_path(pes)
    obj = atelier.doc.page.objects[0]
    it = atelier.view.item_for(obj)
    it.setPos(120, 40)
    assert it.commit_move() and (obj.dx, obj.dy) == (120, 40) and it.pos() == QPointF(120, 40)


def test_out_of_hoop_flag(atelier, pes):
    atelier.open_path(pes)
    atelier.set_hoop(200, 200)
    obj = atelier.doc.page.objects[0]
    assert not atelier.view.item_for(obj).out
    obj.dx = 5000
    atelier.touch(obj)
    assert atelier.view.item_for(obj).out


def test_export_pes_and_png(atelier, pes, tmp_path):
    atelier.open_path(pes)
    atelier.touch(atelier.doc.page.objects[0])
    out = tmp_path / "sortie.pes"
    assert atelier.export_to(str(out)) and out.stat().st_size > 0 and not atelier.doc.dirty
    png = tmp_path / "sortie.png"
    assert atelier.export_to(str(png)) and png.read_bytes()[:4] == b"\x89PNG"
    um = os.umask(0); os.umask(um)
    assert png.stat().st_mode & 0o777 == 0o666 & ~um                  # pas 0600 (mkstemp)
    jpg = tmp_path / "sortie.jpg"
    assert atelier.export_to(str(jpg)) and jpg.stat().st_size > 0
    noext = tmp_path / "autre"
    assert atelier.export_to(str(noext), "DST (*.dst)") and (tmp_path / "autre.dst").exists()


def test_export_onto_source_refused(atelier, pes, monkeypatch):
    atelier.open_path(pes)
    before = os.path.getsize(pes)
    seen = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: seen.append(a[2]))
    assert not atelier.export_to(pes) and seen and os.path.getsize(pes) == before


def test_export_empty_page_refused(atelier, tmp_path, monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)
    assert not atelier.export_to(str(tmp_path / "vide.pes"))
    assert not (tmp_path / "vide.pes").exists()


def test_status_text(atelier, tmp_path):
    atelier.open_path(make_pes(tmp_path / "deux.pes", blocks=2))
    s = atelier.status_text()
    assert s.startswith("Cadre : ") and "60 points" in s and "2 couleurs" in s


# --- fenêtre principale -------------------------------------------------------------------------
def test_sidebar_row_shows_atelier_page(dwin):
    lib = dwin.library
    assert lib.atelier_item.treeWidget() is lib
    lib.setCurrentItem(lib.atelier_item)
    assert dwin.state.scope == SCOPE_ATELIER
    assert dwin.center.currentIndex() == PAGE_ATELIER and dwin.right.alt_on
    assert dwin.filter_bar._ctx == "atelier" and not dwin.right.strip.isVisibleTo(dwin.right)
    assert dwin.count_label.text() == ""
    dwin.state.set_scope("all")
    assert dwin.center.currentIndex() != PAGE_ATELIER and not dwin.right.alt_on


def test_grid_menu_open_in_atelier(dwin, tmp_path, monkeypatch):
    m = dwin.grid.motifs.rows[0]
    dwin.state.set_selection([m.id])
    assert dwin.act_open_atelier in dwin.build_grid_menu().actions()
    seen = []
    monkeypatch.setattr(dwin.atelier, "open_path", lambda p: seen.append(p))
    dwin.act_open_atelier.trigger()
    assert dwin.state.scope == SCOPE_ATELIER and len(seen) == 1 and os.path.isfile(seen[0])
    dwin.state.set_scope("all")
    dwin.state.set_selection([])
    assert dwin.act_open_atelier not in dwin.build_grid_menu().actions()


# --- fermeture, multi-pages, export sûr -------------------------------------------------------
def test_confirm_close_all(atelier, pes, monkeypatch):
    atelier.open_path(pes)
    atelier.touch(atelier.doc.page.objects[0])
    atelier.new_model()
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: None)
    assert not atelier.confirm_close_all() and atelier.tabs.currentIndex() == 0      # onglet du modèle modifié activé
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: "discard")
    assert atelier.confirm_close_all()


def test_main_window_close_cancelled_by_atelier(dwin, pes, monkeypatch):
    from PySide6.QtGui import QCloseEvent
    dwin.atelier.open_path(pes)
    dwin.atelier.touch(dwin.atelier.doc.page.objects[0])
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: None)
    ev = QCloseEvent()
    dwin.closeEvent(ev)
    assert not ev.isAccepted()


def test_save_on_close_exports_every_nonempty_page(atelier, pes, tmp_path, monkeypatch):
    atelier.open_path(pes)
    atelier.doc.page.objects.append(atelier.doc.page.objects[0].clone())
    atelier.doc.add_page()
    atelier.doc.page.objects.append(atelier.doc.pages[0].objects[0].clone())
    atelier.doc.add_page()                                   # page 3 vide : ignorée
    atelier.touch()
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: "save")
    out = tmp_path / "bilan.pes"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), "PES (*.pes)"))
    assert atelier.close_tab(0)
    assert sorted(f.name for f in tmp_path.glob("bilan*")) == ["bilan - Page 1.pes", "bilan - Page 2.pes"]


def test_export_typed_name_existing_file_confirms(atelier, pes, tmp_path, monkeypatch):
    atelier.open_path(pes)
    (tmp_path / "x.pes").write_bytes(b"ancien")
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a[2]) or False)
    assert not atelier.export_to(str(tmp_path / "x"), "PES (*.pes)")
    assert asked and (tmp_path / "x.pes").read_bytes() == b"ancien"
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert atelier.export_to(str(tmp_path / "x"), "PES (*.pes)") and (tmp_path / "x.pes").read_bytes() != b"ancien"


def test_failed_write_leaves_no_partial_file(atelier, pes, tmp_path, monkeypatch):
    atelier.open_path(pes)
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)

    def boom(page, path, ext):
        open(path, "wb").write(b"partiel")
        raise OSError("disque plein")
    monkeypatch.setattr(page_mod.export, "write", boom)
    assert not atelier.export_to(str(tmp_path / "y.pes"))
    assert list(tmp_path.glob("y*")) == [] and not list(tmp_path.glob(".atelier-*"))
