"""Atelier : pot de peinture (zone fermée sous le clic, en nouvelle forme remplie)."""
from PySide6.QtGui import QPainterPath

from core.atelier.pathfinder import fill_region
from tests.test_atelier_motif_fill import square
from tests.test_ui_atelier_lot6 import atelier  # noqa: F401  (fixture)


def rect(x, y, w, h) -> QPainterPath:
    q = QPainterPath()
    q.addRect(x, y, w, h)
    return q


def area(src) -> float:
    """Aire (mm²) : contour extérieur moins les trous (sommets = débuts des segments)."""
    def ring(b):
        pts = [cu[0] for cu in b]
        return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))) / 2
    return ring(src.subpaths[0]) - sum(ring(b) for b in src.subpaths[1:])


def test_overlap_of_two_squares():
    src, (cx, cy) = fill_region([rect(0, 0, 20, 20), rect(10, 10, 20, 20)], 15, 15, 0xFF0000)
    assert (round(cx), round(cy)) == (15, 15) and abs(area(src) - 100) < 1      # seul le carré commun de 10 × 10
    assert src.rgb == 0xFF0000 and src.params.kind == "fill" and all(src.closed)


def test_part_of_one_square_outside_the_other():
    src, _c = fill_region([rect(0, 0, 20, 20), rect(10, 10, 20, 20)], 5, 5, 0)
    assert abs(area(src) - 300) < 1                                             # le carré moins le recouvrement


def test_hole_of_a_ring_and_its_island():
    ring = rect(0, 0, 40, 40)
    ring.addRect(10, 10, 20, 20)                                                # anneau (pair-impair)
    src, (cx, cy) = fill_region([ring, rect(18, 18, 4, 4)], 12, 12, 0)
    assert (round(cx), round(cy)) == (20, 20) and len(src.subpaths) == 2        # le trou, percé de l'îlot
    assert abs(area(src) - (400 - 16)) < 1


def test_open_space_or_border_gives_nothing():
    assert fill_region([rect(0, 0, 20, 20)], 50, 50, 0) is None                 # dehors : zone non fermée
    assert fill_region([], 0, 0, 0) is None


def test_bucket_tool_click_adds_a_fill_shape(atelier, qtbot):  # noqa: F811
    from PySide6.QtCore import QPoint, QPointF, Qt

    from core.atelier import scale
    a, b = square("fill"), square("fill")
    for o, (dx, dy) in ((a, (0, 0)), (b, (150, 150))):           # deux carrés de 30 mm décalés de 15 mm
        scale.restitch(o, {"strict": False})
        o.dx, o.dy = dx, dy
    atelier.doc.page.objects[:] = [a, b]
    atelier._reload()
    atelier.resize(1000, 700)
    atelier.show()
    atelier.choose_tool("bucket")
    pos = atelier.view.mapFromScene(QPointF(75, 75))              # carrés de -15 à 15 et de 0 à 30 mm : recouvrement centré sur 7,5 mm
    qtbot.mouseClick(atelier.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(pos))
    qtbot.waitUntil(lambda: len(atelier.doc.page.objects) == 3, timeout=15000)
    new = atelier.doc.page.objects[-1]
    assert new.name == "Remplissage" and new.source.params.kind == "fill" and new.pattern.stitches
    assert (round(new.dx), round(new.dy)) == (75, 75)              # posé sur le recouvrement de 15 × 15 mm
    assert atelier.undo()
    assert len(atelier.doc.page.objects) == 2
    atelier.paint_bucket(400, 400)                                 # dans le vide : rien, un message
    assert len(atelier.doc.page.objects) == 2
    atelier.doc.dirty = False
