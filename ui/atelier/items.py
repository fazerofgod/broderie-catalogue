"""Un objet de broderie dans la scène. L'item reste en (0, 0) et peint le motif DÉJÀ transformé (scène en 0,1 mm) ;
à la fin d'un déplacement, `commit_move` reporte la position de l'item dans obj.dx/dy puis le remet en (0, 0)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPicture, QPolygonF
from PySide6.QtWidgets import QGraphicsItem

from core.atelier.document import StitchObject, color_runs
from core.atelier.simulate import jump_lines
from ui.theme import tokens as tk

PAD = 6.0                    # marge du cadre englobant, 0,1 mm
THREAD_W = 3.8               # épaisseur du fil en rendu 3D, 0,1 mm
SHEEN_W = 1.4                # largeur du reflet au centre du fil
SHADOW = 2.0                 # décalage de l'ombre portée, 0,1 mm
LEVELS = 6                   # niveaux de lumière selon la direction du point
LIGHT = math.radians(-135)   # lumière venant du haut à gauche (Y vers le bas)
NEEDLE_MIN_LOD = 0.5         # points d'aiguille omis en dessous de cette échelle (px par 0,1 mm)
NEEDLE_PX = 3.0              # diamètre d'un point d'aiguille, en pixels


def _pen(color: QColor, width: float, cosmetic: bool = False, line: Qt.PenStyle = Qt.PenStyle.SolidLine) -> QPen:
    pen = QPen(color, width, line)
    pen.setCosmetic(cosmetic)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def render_thread(blocks: list[tuple[int, list[list[tuple[float, float]]]]]) -> QPicture:
    """Rendu « fil » : ombre portée, corps du fil assombri et reflet éclairci, tous deux selon la direction de chaque point.
    Les segments sont regroupés par niveau de lumière : une seule passe de dessin par couleur et par niveau."""
    pic = QPicture()
    p = QPainter(pic)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for rgb, runs in blocks:
        base = QColor.fromRgb(rgb)
        shadow, levels = QPainterPath(), [QPainterPath() for _ in range(LEVELS)]
        for run in runs:
            for (x0, y0), (x1, y1) in zip(run, run[1:]):
                if x0 == x1 and y0 == y1:
                    continue
                k = round((math.cos(math.atan2(y1 - y0, x1 - x0) - LIGHT) + 1) / 2 * (LEVELS - 1))
                levels[k].moveTo(x0, y0)
                levels[k].lineTo(x1, y1)
                shadow.moveTo(x0 + SHADOW, y0 + SHADOW)
                shadow.lineTo(x1 + SHADOW, y1 + SHADOW)
        sh = base.darker(400)
        sh.setAlpha(80)
        p.setPen(_pen(sh, THREAD_W))
        p.drawPath(shadow)
        for k, path in enumerate(levels):
            t = k / (LEVELS - 1)
            p.setPen(_pen(base.darker(round(165 - 65 * t)), THREAD_W))
            p.drawPath(path)
        for k, path in enumerate(levels):
            t = k / (LEVELS - 1)
            p.setPen(_pen(base.lighter(round(105 + 55 * t)), SHEEN_W))
            p.drawPath(path)
    p.end()
    return pic


class StitchItem(QGraphicsItem):
    def __init__(self, obj: StitchObject, t: tk.Tokens = tk.JOUR) -> None:
        super().__init__()
        self.obj, self.t, self.out = obj, t, False      # out : l'objet dépasse du cadre
        self.mode3d = False                              # rendu « fil » (QPicture en cache) au lieu des traits plats
        self._blocks: list[tuple[int, list[list[tuple[float, float]]]]] = []
        self._pic: QPicture | None = None
        self.select_mode = True                          # sinon : ni déplacement ni rectangle de sélection (mode main)
        self.show_jumps = self.show_needles = False      # réglages d'affichage de l'Atelier
        self._jumps: list[tuple[int, QPainterPath]] = []
        self._dots: list[tuple[int, QPolygonF]] | None = None   # points d'aiguille, calculés à la demande
        self._paths: list[tuple[int, QPainterPath]] = []
        self._rect = QRectF()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.refresh()

    def refresh(self) -> None:
        """Recalcule tracés et cadre après un changement de l'objet (position, angle, miroir, couleur)."""
        self.prepareGeometryChange()
        self._paths, xs, ys = [], [], []
        pat = self.obj.transformed()
        self._blocks, self._pic, self._dots = color_runs(pat), None, None         # le cache 3D est périmé
        by_color: dict[int, QPainterPath] = {}
        for rgb, a, b in jump_lines(pat):
            path = by_color.setdefault(rgb, QPainterPath())
            path.moveTo(*a)
            path.lineTo(*b)
        self._jumps = list(by_color.items())
        for rgb, runs in self._blocks:
            path = QPainterPath()
            for run in runs:
                path.moveTo(*run[0])
                for x, y in run[1:]:
                    path.lineTo(x, y)
                xs += [x for x, _ in run]
                ys += [y for _, y in run]
            self._paths.append((rgb, path))
        self._rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-PAD, -PAD, PAD, PAD) \
            if xs else QRectF()
        self.setVisible(self.obj.visible)
        self.sync_flags()
        self.update()

    def set_marks(self, jumps: bool, needles: bool) -> None:
        if (jumps, needles) != (self.show_jumps, self.show_needles):
            self.show_jumps, self.show_needles = jumps, needles
            self.update()

    def set_3d(self, on: bool) -> None:
        if on != self.mode3d:
            self.mode3d = on
            self.update()

    def sync_flags(self) -> None:
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, self.select_mode and not self.obj.locked)

    def boundingRect(self) -> QRectF:
        return self._rect

    def paint(self, p, option, _widget=None) -> None:
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.out:
            p.fillRect(self._rect, tk.alpha(self.t.danger, 0.12))
        if self.mode3d:
            if self._pic is None:
                self._pic = render_thread(self._blocks)
            p.drawPicture(0, 0, self._pic)
        else:
            for rgb, path in self._paths:
                p.setPen(_pen(QColor.fromRgb(rgb), 1.2, True))
                p.drawPath(path)
        if self.show_jumps:
            for rgb, path in self._jumps:
                p.setPen(_pen(tk.alpha(QColor.fromRgb(rgb).name(), 0.8), 0.8, True, Qt.PenStyle.DashLine))
                p.drawPath(path)
        if self.show_needles and option.levelOfDetailFromTransform(p.worldTransform()) >= NEEDLE_MIN_LOD:
            if self._dots is None:
                self._dots = [(rgb, QPolygonF([QPointF(*pt) for run in runs for pt in run])) for rgb, runs in self._blocks]
            for rgb, dots in self._dots:
                p.setPen(_pen(QColor.fromRgb(rgb).darker(160), NEEDLE_PX, True))
                p.drawPoints(dots)
        if self.out or self.isSelected():
            pen = QPen(tk.qcolor(self.t.danger if self.out else self.t.accent), 1.0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawRect(self._rect)

    def commit_move(self) -> bool:
        """Reporte la position de l'item dans l'objet ; True si l'objet a bougé."""
        d = self.pos()
        if d.isNull():
            return False
        self.obj.dx += d.x()
        self.obj.dy += d.y()
        self.setPos(0, 0)
        self.refresh()
        return True
