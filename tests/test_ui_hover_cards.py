"""Vignettes de couleurs : ombre portée et survol animé (delegates du nuancier et du gestionnaire de bobines)."""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage, QPainter, QColor

from ui import anim
from ui.theme import tokens as tk
from ui.widgets.hover_fx import paint_shadow


def test_shadow_paints_outside_card_only(qtbot):
    from PySide6.QtCore import QRectF
    img = QImage(80, 80, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    card = QRectF(20, 20, 40, 40)
    paint_shadow(p, card, 10, tk.JOUR, 1.0)
    p.end()
    assert img.pixelColor(40, 40) == QColor("white")            # intérieur de la carte intact
    assert img.pixelColor(40, 63) != QColor("white")            # ombre sous la carte


def test_grid_delegate_hover_states(qtbot, ctx):
    from ui.main_window import MainWindow
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    d = w.nuancier
    d.set_open(True)
    d.empty.button.click()
    g = d.grid
    row = next(i for i in range(g.model().rowCount()) if g.model().index(i, 0).data(
        __import__("ui.widgets.nuancier.grid", fromlist=["ROW"]).ROW)[0] == "c")
    idx = g.model().index(row, 0)
    g.scrollTo(idx)
    dg = g.itemDelegate()
    assert dg.hover.p(row) == 0
    g.entered.emit(idx)                                         # animations coupées (offscreen) : valeur finale
    assert dg.hover.p(row) == 1 and not anim.enabled()
    assert not g.grab().toImage().isNull()
    g.setCurrentIndex(idx)                                      # sélection + survol
    assert not g.grab().toImage().isNull()
    g.viewportEntered.emit()
    assert dg.hover.p(row) == 0


def test_card_delegate_hover(qtbot, ctx):
    from core import spools
    from ui.widgets.spool_manager import SpoolManager
    spools.get_store().add(rgb=0xAA3322, brand="X", ref="1")
    m = SpoolManager(ctx)
    qtbot.addWidget(m)
    m.resize(800, 500)
    m.show()
    dl = m.list.itemDelegate()
    assert m.list.model().rowCount() == 1
    m.list.entered.emit(m.list.model().index(0, 0))
    assert dl.hover.p(0) == 1
    assert not m.list.grab().toImage().isNull()
    m.list.setCurrentRow(0)
    assert not m.list.grab().toImage().isNull()
    m.list.viewportEntered.emit()
    assert dl.hover.p(0) == 0
