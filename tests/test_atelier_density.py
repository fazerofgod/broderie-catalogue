"""Carte de densité de l'Atelier : grille de fil (core) et calque jaune/rouge du menu Présentation."""
import pyembroidery as pe
from pyembroidery import EmbPattern

from core.atelier import document as D
from tests.test_atelier_pileup import _pattern
from tests.test_ui_atelier_lot4 import atelier  # noqa: F401  (fixture)
from ui.atelier import density


def dense(passes: int = 40) -> EmbPattern:
    """`passes` allers-retours sur 5 mm à y = 0,5 mm, plus une ligne simple 10 mm plus bas (0,1 mm par unité)."""
    pat = EmbPattern()
    pat.add_thread({"color": 0xAA0000})
    for i in range(passes + 1):
        pat.add_stitch_absolute(pe.STITCH, 50 * (i % 2), 5)
    pat.add_stitch_absolute(pe.JUMP, 0, 105)
    pat.add_stitch_absolute(pe.STITCH, 0, 105)
    pat.add_stitch_absolute(pe.STITCH, 50, 105)
    pat.add_command(pe.END)
    return pat


def test_grid_sums_thread_per_cell():
    grid, x0, y0 = D.thread_density([dense()])
    assert (x0, y0) == (0, 0) and grid.shape == (11, 5)
    assert abs(grid.sum() - (40 * 5 + 5)) < 1e-6           # 40 passes de 5 mm + la ligne simple
    assert grid[0].min() > D.PILE_MM * 1.5 and grid[10].max() < D.PILE_MM


def test_pileup_matches_density_grid():
    for seed in range(3):
        pat = _pattern(seed)
        grid, *_ = D.thread_density([pat])
        assert D.thread_pileup(pat) == float((grid > D.PILE_MM).sum())


def test_no_stitch_no_map():
    assert D.thread_density([EmbPattern()]) is None


def test_menu_toggles_overlay_and_persists(atelier):  # noqa: F811
    obj = D.StitchObject(dense(120), "d")              # rangée de 1 mm : le lissage la divise par 2
    atelier.doc.page.objects[:] = [obj]
    atelier._reload()
    atelier.set_pref("density", True)
    assert atelier.view.show_density
    assert atelier.ctx.settings.get("atelier_show_density") is True
    img, rect = atelier.view.density_overlay()
    assert (rect.left(), rect.top(), rect.width(), rect.height()) == (0, 0, 50, 110)
    assert img.pixelColor(2, 0).red() > 200 and img.pixelColor(2, 0).green() < 100      # rangée épaisse : rouge
    assert img.pixelColor(2, 10).alpha() == 0                                            # ligne simple : rien
    assert atelier.view.density_overlay() is atelier.view._density[1]                    # mémorisée tant que rien ne bouge
    obj.dx += 100
    assert atelier.view.density_overlay()[1].left() == 100                               # déplacé : recalculée
    assert not atelier.view.grab().toImage().isNull()
    obj.visible = False
    assert atelier.view.density_overlay() is None
    atelier.set_pref("density", False)
    assert not atelier.view.show_density


def test_thresholds_follow_pileup_limit():
    assert density.RED_MM > D.PILE_MM


def test_smoothing_removes_row_aliasing():
    import numpy as np
    rows = np.tile(np.array([[3.0], [2.0]]), (5, 6))           # rangs à 0,4 mm : 3 puis 2 par cellule de 1 mm
    inner = density.smooth(rows)[2:-2, 2:-2]
    assert np.allclose(inner, 2.5)
