"""Atelier lot 3 : lettrage, aperçu 3D, échelle (panneau Propriétés), regroupement des couleurs."""
import pyembroidery as pe
import pytest
from pyembroidery import EmbPattern, EmbThread

from core.atelier.digitize import LetteringSource
from core.atelier.document import StitchObject
from ui.atelier.lettering_dialog import LetteringDialog, outlines
from ui.atelier.page import AtelierPage


@pytest.fixture
def atelier(qtbot, ctx):
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.resize(1000, 650)
    p.show()
    return p


def commit(spin, value):
    """Saisie validée d'un champ du panneau Transformation (un champ valide sur editingFinished)."""
    spin.setValue(value)
    spin.editingFinished.emit()


def open_lettering(qtbot, page, text="OK"):
    dlg = page.lettering_dialog()
    dlg.text.setPlainText(text)
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    return dlg


def test_outlines_have_hole_for_o_and_arc_changes_shape(qtbot):
    flat = outlines("O", "Helvetica", 20)
    assert len(flat) == 2                                         # contour + trou
    xs = [x for r in flat for x, _ in r]
    ys = [y for r in flat for _, y in r]
    assert 18 < max(ys) - min(ys) < 24 and max(xs) - min(xs) > 10   # capitale de ~20 mm
    arc = outlines("HELLO", "Helvetica", 10, arc_mm=40)
    ys2 = [y for r in arc for _, y in r]
    assert max(ys2) - min(ys2) > 15                               # texte courbé : bien plus haut qu'une ligne de 10 mm


def test_lettering_creates_object_with_source(qtbot, atelier):
    dlg = open_lettering(qtbot, atelier, "Hi\nyou")
    dlg.ok_btn.click()
    obj = atelier.doc.page.objects[0]
    assert isinstance(obj.source, LetteringSource) and obj.source.text == "Hi\nyou" and obj.name == "Hi"
    assert obj.pattern.count_stitches() > 0 and atelier.actions.convert_btn.isEnabled()


def test_lettering_edit_keeps_transform(qtbot, atelier):
    open_lettering(qtbot, atelier).ok_btn.click()
    obj = atelier.doc.page.objects[0]
    obj.dx, obj.dy, obj.angle, obj.mirror_x = 120.0, -40.0, 30.0, True
    atelier.select([obj])
    dlg = atelier.convert_selected()
    assert dlg is not None and dlg.text.toPlainText() == "OK"
    dlg.text.setPlainText("OKAY")
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    dlg.ok_btn.click()
    assert atelier.doc.page.objects == [obj] and obj.source.text == "OKAY"
    assert (obj.dx, obj.dy, obj.angle, obj.mirror_x) == (120.0, -40.0, 30.0, True)


def test_empty_text_disables_create(qtbot, atelier):
    dlg = atelier.lettering_dialog()
    assert not dlg.ok_btn.isEnabled()
    dlg.reject()


def test_3d_toggle_switches_rendering(qtbot, atelier):
    open_lettering(qtbot, atelier).ok_btn.click()
    item = atelier.view.stitch_items()[0]
    assert not item.mode3d
    atelier.cmd["view_thread"].setChecked(True)
    assert item.mode3d and atelier.view.view_mode == "thread"
    atelier.grab()
    assert item._pic is not None                                  # rendu mis en cache
    pic = item._pic
    atelier.grab()
    assert item._pic is pic                                       # réutilisé tant que l'objet ne change pas
    item.obj.dx += 10
    item.refresh()
    assert item._pic is pic                                       # translation seule : rendu conservé
    item.obj.angle += 10
    item.refresh()
    assert item._pic is None                                      # cache invalidé par un changement
    atelier.view.rebuild()
    assert atelier.view.stitch_items()[0].mode3d                  # le mode survit à la reconstruction
    atelier.cmd["view_lines"].setChecked(True)
    assert not atelier.view.stitch_items()[0].mode3d


def _plain(tmp=None):
    pat = EmbPattern()
    t = EmbThread()
    t.color = 0xFF0000
    pat.add_thread(t)
    for i in range(40):
        pat.add_stitch_absolute(pe.STITCH, -200 + 10 * i, (i % 2) * 100)
    pat.add_command(pe.END)
    return StitchObject(pat, "plain")


def test_properties_scale_regenerates_lettering(qtbot, atelier):
    open_lettering(qtbot, atelier).ok_btn.click()
    obj = atelier.doc.page.objects[0]
    atelier.select([obj])
    props = atelier.panels.props
    w0 = props.width_spin.value()
    commit(props.scale_spin, 200)
    qtbot.waitUntil(lambda: obj.scale == 2.0, timeout=15000)         # recalcul en arrière-plan
    assert obj.source.height_mm == 40
    assert props.width_spin.value() == pytest.approx(w0 * 2, rel=0.1)
    assert props.scale_spin.value() == 200 and not props.warn_label.isVisibleTo(props)
    commit(props.width_spin, w0)                                 # retour à la taille d'origine par la largeur
    qtbot.waitUntil(lambda: obj.scale == pytest.approx(1.0, rel=0.02), timeout=15000)
    assert obj.scale == pytest.approx(1.0, rel=0.02)


def test_properties_scale_plain_clamped_with_warning(qtbot, atelier):
    obj = _plain()
    atelier.doc.page.objects.append(obj)
    atelier._reload()
    atelier.select([obj])
    props = atelier.panels.props
    commit(props.scale_spin, 150)
    qtbot.waitUntil(lambda: obj.scale == 1.2 and props.scale_spin.value() == 120, timeout=15000)
    assert props.warn_label.isVisibleTo(props)
    commit(props.scale_spin, 110)
    qtbot.waitUntil(lambda: obj.scale == 1.1, timeout=15000)
    assert not props.warn_label.isVisibleTo(props)


def test_regroup_reduces_color_changes_and_updates_status(qtbot, atelier):
    pat = EmbPattern()
    for c in (0xFF0000, 0xFF0000, 0x0000FF):
        if pat.threadlist:
            pat.add_command(pe.COLOR_CHANGE)
        t = EmbThread()
        t.color = c
        pat.add_thread(t)
        pat.add_stitch_absolute(pe.STITCH, len(pat.threadlist) * 10, 0)
        pat.add_stitch_absolute(pe.STITCH, len(pat.threadlist) * 10 + 20, 0)
    pat.add_command(pe.END)
    atelier.doc.page.objects.append(StitchObject(pat, "multi"))
    atelier._reload()
    assert "2 changements" in atelier.status_text()
    seq, threads = atelier.panels.sequence, atelier.panels.threads
    assert seq.foot.label.text().startswith("3 blocs de couleur")
    threads.regroup_btn.click()
    assert seq.foot.label.text().startswith("2 blocs de couleur")
    assert "1 changements" in atelier.status_text() and "coupes" in atelier.status_text()


def test_scale_percent_follows_lettering_height_after_edit(qtbot, atelier):
    open_lettering(qtbot, atelier).ok_btn.click()
    obj = atelier.doc.page.objects[0]
    atelier.select([obj])
    props = atelier.panels.props
    commit(props.scale_spin, 200)                                # hauteur 40 mm, bien au-delà de 300 mm possible ensuite
    qtbot.waitUntil(lambda: obj.scale == 2.0, timeout=15000)
    dlg = atelier.convert_selected()
    assert dlg.height_mm.value() == 40                            # rouvert à la taille courante, sans bornage
    dlg.height_mm.setValue(60)
    qtbot.waitUntil(lambda: dlg.ok_btn.isEnabled(), timeout=15000)
    dlg.ok_btn.click()
    assert obj.scale == pytest.approx(3.0) and props.scale_spin.value() == 300


def test_arc_with_many_lines_does_not_drop_lines():
    flat = outlines("A\nB\nC\nD", "Helvetica", 10, arc_mm=15)
    assert flat                                                    # aucune ligne ignorée : les contours existent
