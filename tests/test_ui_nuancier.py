"""Nuancier (volet en surimpression sur la colonne centrale) : ouverture, voile, état vide, liste,
recherche, filtre stock, ancres, fiche, import de marque."""
import json

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

from core import nuancier, spools
from ui import anim
from ui.theme import tokens as tk
from ui.main_window import MainWindow
from ui.widgets.nuancier.drawer import ADD_BRAND, KEY_TEXTURE, KEY_VIEW
from ui.widgets.nuancier.grid import ROW


@pytest.fixture
def drawer(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    w.show_spools()                                    # le tiroir n'existe que sur la page « Bobines »
    w.nuancier.set_open(True)
    return w.nuancier


@pytest.fixture
def ready(drawer):
    drawer.empty.button.click()
    return drawer


def visible(d):
    return list(d.tiles)                 # codes affichés (après filtres)


def test_empty_then_create(drawer):
    assert drawer.stack.currentWidget() is drawer.empty and drawer.empty.button.text() == "Créer"
    drawer.empty.button.click()
    assert drawer.stack.currentWidget() is drawer.split_page
    assert len(drawer.tiles) == len(nuancier.load_brand(nuancier.bundled_default())["colors"])


def test_search_code_and_name(ready):
    ready.search.setText("0101")
    assert visible(ready) == ["0101"]
    ready.search.setText("")
    name = ready._colors["0101"]["name"]
    ready.search.setText(name.upper()[2:8])
    assert "0101" in visible(ready)
    ready.search.setText("zzzzzz")
    assert not visible(ready) and ready.model.rowCount() == 0 and all(g[2].isHidden() for g in ready._groups)


def test_stock_add_qty_remove(ready):
    ready.select("0101")
    d = ready.detail
    assert not d.add_btn.isHidden() and d.qty_box.isHidden()
    changed = []
    ready.changed.connect(lambda: changed.append(1))
    d.add_btn.click()
    sp = spools.get_store().find_duplicate("Madeira", "0101")
    assert sp and sp.qty == 1 and not d.qty_box.isHidden() and d.qty_box.currentData() == 1
    assert changed
    d.qty_box.setCurrentIndex(d.qty_box.findData(3))
    assert spools.get_store().get(sp.id).qty == 3
    d.qty_box.setCurrentIndex(d.qty_box.findData("remove"))
    assert spools.get_store().find_duplicate("Madeira", "0101") is None
    assert not d.add_btn.isHidden() and d.qty_box.isHidden()


def test_anchor_scrolls(ready):
    for seg in (ready._seg_grid, ready._seg_list):              # grille (défaut) puis liste
        seg.click()
        v = ready.lists.currentWidget()
        bar = v.verticalScrollBar()
        ready.resize(1200, 700)
        bar.setValue(0)
        last = ready._groups[-1]
        last[2].click()
        row = v.model().index(last[1], 0)
        assert bar.maximum() > 0 and (bar.value() == bar.maximum() or v.visualRect(row).y() == 0)


def test_texture_persists(ready, ctx):
    ready.texture_btn.setChecked(False)
    assert ctx.settings.get(KEY_TEXTURE) is False and not ready.delegate.textured


def test_overlay_over_center_column(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    assert d.parent() is w and not d.is_open and w.centralWidget() is w.split
    assert d.tab.isVisible() and not d.isVisible() and d.tab.accessibleName() == "Nuancier"
    d.set_open(True)
    assert d.is_open and d.isVisible() and d.tab.isHidden()
    assert d.panel.width() > w.center_host.width()
    top = d.panel.mapTo(w, QPoint(0, 0)).y()
    assert top >= w.filter_bar.mapTo(w, QPoint(0, w.filter_bar.height())).y()
    assert d.title.text() == "Nuancier"
    assert w.center.geometry().height() > 0 and w.center.width() == w.center_host.width()   # contenu non poussé


def test_drawer_covers_right_panel(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    d.set_open(True)
    assert w.right.isVisible()

    def rects():
        return (QRect(d.mapTo(w, QPoint(0, 0)), d.size()), QRect(w.right.mapTo(w, QPoint(0, 0)), w.right.size()))

    dr, rr = rects()
    assert dr.left() <= rr.left() and dr.right() >= rr.right() and dr.bottom() >= rr.bottom()
    assert dr.top() > rr.top()                                                  # sous l'en-tête : le haut du panneau reste visible
    kids = w.children()
    assert d.parent() is w and kids.index(d) > kids.index(w.split)              # au-dessus du splitter (donc du panneau droit)
    w.resize(1200, 800)
    qtbot.waitUntil(lambda: w.width() == 1200 and rects()[0].right() == 1199)
    dr, rr = rects()
    assert dr.right() == w.width() - 1 and dr.left() <= rr.left() and dr.bottom() >= rr.bottom()
    d.set_open(False)
    assert d.isHidden() and w.right.isVisible()


def test_close_by_veil_escape_button(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    d.set_open(True)
    app = QApplication.instance()
    btn = QPushButton("x", w)                                                  # cible hors drawer
    btn.move(5, 5)
    btn.show()
    hits = []
    btn.clicked.connect(lambda: hits.append(1))
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert not d.is_open and hits == []                                        # fermé, clic NON transmis
    assert d.isHidden() and d.tab.isVisible()
    app.sendEvent(w, QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                                 Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert not d._open                                                         # filtre retiré : rien ne se passe
    d.set_open(True)
    QTest.mouseClick(d.panel, Qt.MouseButton.LeftButton, pos=QPoint(40, 40))   # clic dans le volet : reste ouvert
    assert d.is_open
    QTest.keyClick(d, Qt.Key.Key_Escape)
    assert not d.is_open
    d.set_open(True)
    d.close_btn.click()
    assert not d.is_open
    d.tab.click()
    assert d.is_open


def test_stock_filter(ready):
    ready.select("0101")
    ready.detail.add_btn.click()
    ready.stock_btn.setChecked(True)
    assert visible(ready) == ["0101"] and ready.model.qty == {"0101": 1}
    ready.stock_btn.setChecked(False)
    assert len(visible(ready)) > 1


def test_sheet(ready):
    ready.select("0101")
    dlg = ready.open_sheet()
    dlg.open()
    assert "0101" in dlg.windowTitle() and len(dlg.similar_swatches) == 6
    dlg.similar_swatches[0].clicked.emit()
    assert dlg.color["code"] != "0101"
    dlg.close()


def test_import_brand(ready, tmp_path, monkeypatch):
    data = nuancier.load_brand(nuancier.bundled_default())
    data["brand"] = "Autre"
    data["colors"] = data["colors"][:3]
    f = tmp_path / "autre.json"
    f.write_text(json.dumps({"format": "broderie-nuancier", "version": 1, **{k: v for k, v in data.items()
                                                                                if k not in ("format", "version")}}))
    last = ready.brand_box.count() - 1
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    ready.brand_box.setCurrentIndex(last)
    assert ready.brand_box.currentText() == "Autre" and len(ready.tiles) == 3


def test_import_invalid_restores(ready, tmp_path, monkeypatch):
    bad = tmp_path / "bad.json"
    bad.write_text("{pas du json")
    msgs = []
    ready.message.connect(msgs.append)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    ready.brand_box.setCurrentIndex(ready.brand_box.count() - 1)
    assert msgs and ready.brand_box.currentText() == "Madeira"


def test_spool_manager_refreshes(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    w.nuancier.empty.button.click()
    w.nuancier.select("0101")
    w.nuancier.detail.add_btn.click()
    assert len(w.spool_manager.store) == 1 and w.spool_manager.list.count() == 1


@pytest.fixture
def motion(qtbot):
    """Animations réelles (désactivées hors écran par défaut) ; la séquence est pilotée pas à pas."""
    anim.set_enabled(True)
    yield
    anim.set_enabled(None)


def test_view_toggle_persists_and_filters(qtbot, ctx, ready):
    ready._seg_grid.click()
    assert ready.lists.currentWidget() is ready.grid and ctx.settings.get(KEY_VIEW) == "grid"
    ready.search.setText("0101")
    assert visible(ready) == ["0101"] and ready.grid.model().rowCount() == ready.view.model().rowCount() == 2
    ready.search.setText("")
    ready.stock_btn.setChecked(True)
    assert not visible(ready)                                   # aucun stock : vide, message de stock
    ready.stock_btn.setChecked(False)
    ready._seg_list.click()
    assert ready.lists.currentWidget() is ready.view and ctx.settings.get(KEY_VIEW) == "list"
    w = MainWindow(ctx)                                         # relancement : la grille reste choisie
    qtbot.addWidget(w)
    ready._seg_grid.click()
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    assert w2.nuancier.lists.currentWidget() is w2.nuancier.grid


def test_empty_results_links(ready):
    ready.search.setText("zzzzzz")
    assert ready.none.isVisible() is False or ready.none.isVisibleTo(ready)
    assert "zzzzzz" in ready.none_msg.text() and ready.none_btn.text() == "Effacer la recherche"
    ready.none_btn.click()
    assert ready.search.text() == "" and visible(ready)
    ready.stock_btn.setChecked(True)
    assert "pas encore" in ready.none_msg.text() and ready.none_btn.text() == "Voir tout le nuancier"
    ready.none_btn.click()
    assert not ready.stock_btn.isChecked()


def test_splitter_sizes_persist(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    d.empty.button.click()                                    # collection créée : les colonnes sont visibles
    d.set_open(True)
    d.resize(900, 600)
    assert d.cols.handleWidth() == 12 and not d.cols.childrenCollapsible()
    d.cols.moveSplitter(420, 1)
    saved = ctx.settings.get("nuancier_split")
    assert saved and saved[0] >= 340 and saved[1] >= 300
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    w2.resize(1400, 900)
    w2.show()
    w2.show_spools()
    w2.nuancier.set_open(True)
    w2.nuancier.resize(900, 600)
    assert w2.nuancier.cols.isVisible() and w2.nuancier.cols.sizes()[0] > 0
    assert w2.nuancier.cols.sizes()[0] == pytest.approx(saved[0], abs=2)


def test_copy_ref_puts_code_on_clipboard(ready):
    ready.select("0101")
    msgs = []
    ready.message.connect(msgs.append)
    ready.detail.ref_btn.click()
    assert QGuiApplication.clipboard().text() == "0101"
    assert ready.detail.ref_btn.toolTip() == "Copié" and msgs == ["Référence 0101 copiée"]
    ready.detail._reset_copy_icon()
    assert ready.detail.ref_btn.toolTip() == "Copier la référence"


def test_tab_spans_center_width(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    x = w.center_host.mapTo(w, QPoint(0, 0)).x()
    bottom = w.center_host.mapTo(w, QPoint(0, w.center_host.height())).y()
    assert d.tab.parentWidget() is w and d.tab.x() == x
    assert d.tab.width() == w.width() - x == d.width()                    # fermé = même largeur qu'ouvert
    assert d.tab.geometry().top() == bottom - 40 and d.tab.height() == 40
    assert d._tab_count.text() == ""
    assert d.tab.isVisible() and not d.isVisible()


def test_add_animation_steps_and_interrupts(drawer, motion):
    drawer.empty.button.click()
    d = drawer
    d.select("0101")
    d.detail.add_btn.click()                                    # séquence réelle lancée (animations forcées)
    assert d._motion is not None and d.detail.in_btn.isVisible()
    d._add_tick("0101", 100)
    assert d._flight is not None and d.detail.in_btn.label < 1.0 and d._fx.flash == {}
    d._add_tick("0101", 600)
    assert d._flight is None and "0101" in d._fx.flash and d._fx.badge["0101"][1] > 0.95   # pastille presque posée
    d.detail.add_btn.isHidden()
    d.detail.qty_box.setCurrentIndex(d.detail.qty_box.findData(4))   # changement de quantité : interrompt
    assert d._motion is None and not d._fx.badge and not d._fx.flash
    d.detail.set_morph(0.0, 1.0, 1.0)
    d.detail.qty_box.setCurrentIndex(d.detail.qty_box.findData(1))
    d.detail.qty_box.setCurrentIndex(d.detail.qty_box.findData("remove"))   # retrait : fondu sans vol
    assert spools.get_store().find_duplicate("Madeira", "0101") is None
    assert d._flight is None and d._motion is not None
    d._finish_motion()
    assert not d._fx.badge and d._motion is None
    d.detail.add_btn.click()                                    # deux ajouts successifs : pas de double vol
    first = d._motion
    d.detail.qty_box.setCurrentIndex(d.detail.qty_box.findData(2))
    assert d._motion is None and first is not None


def test_add_offscreen_jumps_to_end(drawer):
    assert not anim.enabled()
    drawer.empty.button.click()
    drawer.select("0101")
    drawer.detail.add_btn.click()
    assert drawer._motion is None and drawer._flight is None and not drawer._fx.badge
    assert drawer.detail.in_btn.check == 1.0 and drawer.detail.in_btn.fill == 1.0


def test_theme_switch_repaints_tokens(ready):
    ready.set_tokens(tk.NUIT)
    assert ready.delegate.t is tk.NUIT and ready.grid_delegate.t is tk.NUIT and ready.cols.handle(1).t is tk.NUIT
    ready.set_tokens(tk.JOUR)
    assert ready.panel.t is tk.JOUR and ready.detail.in_btn.t is tk.JOUR


def test_grid_is_default_view(ready, ctx):
    assert ctx.settings.get(KEY_VIEW) is None and ready.lists.currentWidget() is ready.grid


def test_every_bundled_brand_loads_in_drawer_and_sheet(ready):
    """Régression : une marque sans métrage (length_m null) faisait planter le choix de marque."""
    for i in range(ready.brand_box.count()):
        if ready.brand_box.itemData(i) in (None, ADD_BRAND):
            continue                                            # séparateur / « Ajouter une marque » (ouvrirait un dialogue)
        ready.brand_box.setCurrentIndex(i)
        assert ready.brand["brand"] == ready.brand_box.itemText(i)
        assert ready.detail.spool_vals["Conditionnement"].text()
        dlg = ready.open_sheet()
        dlg.close()


def test_veil_covers_side_panels(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    sides = [v for v in d._side_veils]
    assert [v.parentWidget() for v in sides] == [w.left_panel, w.split.handle(1), w.split.handle(2), w.right]
    assert all(v.isHidden() for v in sides)
    d.set_open(True)
    for v in sides:
        assert v.isVisible() and v.geometry() == v.parentWidget().rect()
    assert d._veil.geometry() == w.center_host.rect()                           # barre de recherche comprise
    assert d._veil.geometry().contains(w.filter_bar.geometry())
    w.resize(1300, 800)
    QApplication.processEvents()
    assert all(v.geometry() == v.parentWidget().rect() for v in sides)        # suit le redimensionnement
    d.set_open(False)
    qtbot.waitUntil(lambda: all(v.isHidden() for v in sides), timeout=2000)


def test_list_always_two_aligned_columns(ready, qtbot):
    ready.show()
    ready._seg_list.click()
    qtbot.waitUntil(lambda: ready.view.viewport().width() > 0)
    ready.cols.moveSplitter(560, 1)                              # liste large
    qtbot.wait(50)
    m = ready.view.model()
    rects = [ready.view.visualRect(m.index(r)) for r in range(m.rowCount()) if m.index(r).data(ROW)[0] == "c"][:2]
    assert rects[0].y() == rects[1].y() and rects[0].x() != rects[1].x()
    ready.cols.moveSplitter(340, 1)                              # étroite : toujours 2 colonnes
    qtbot.wait(50)
    rects = [ready.view.visualRect(m.index(r)) for r in range(m.rowCount()) if m.index(r).data(ROW)[0] == "c"][:2]
    assert rects[0].y() == rects[1].y() and rects[0].x() != rects[1].x()



def test_veil_blocks_buttons_underneath(qtbot, ctx):
    """Clic sur le grisé : ferme le tiroir sans déclencher le bouton recouvert (ex. bouton du panneau gauche)."""
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    btn = QPushButton("dessous", w.left_panel)
    btn.move(10, 200)
    btn.show()
    hits = []
    btn.clicked.connect(lambda: hits.append(1))
    d.set_open(True)
    side = next(v for v in d._side_veils if v.parentWidget() is w.left_panel)
    side.raise_()
    assert QApplication.widgetAt(btn.mapToGlobal(btn.rect().center())) in (side, None)
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert not d.is_open and hits == []


def test_layout_survives_detached_host(qtbot, ctx):
    """Régression SIGSEGV dans QWidget.mapTo : colonne détachée de la fenêtre (fermeture en cours) puis survol /
    rafraîchissement du stock -> plus aucun calcul de coordonnées, pas de plantage."""
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.show_spools()
    d = w.nuancier
    host = w.center_host
    host.setParent(None)                         # la fenêtre n'est plus un ancêtre de la colonne
    assert not d._mappable()
    d._set_lift(4)                               # animation de survol
    d._refresh_tab()                             # stock modifié
    d._layout()
    host.setParent(w.split)
    w.split.insertWidget(1, host)
    assert d._mappable()
