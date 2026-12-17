"""Un objet de broderie dans la scène. L'item est posé en (obj.dx, obj.dy) et peint le motif transformé SANS translation
(miroir, rotation ; scène en 0,1 mm) : un déplacement ne change que la position de l'item (cache de rendu conservé) ;
à la fin d'un déplacement, `commit_move` reporte la position de l'item dans obj.dx/dy."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPicture, QPolygonF, QTransform
from PySide6.QtWidgets import QGraphicsItem

from core.atelier.document import StitchObject, color_runs
from core.atelier.simulate import jump_lines
from core.atelier.zigzag import display_shapes
from ui.atelier import perf
from ui.theme import tokens as tk

PAD = 6.0                    # marge du cadre englobant, 0,1 mm
THREAD_W = 3.8               # épaisseur du fil en rendu 3D, 0,1 mm
SHEEN_W = 1.4                # largeur du reflet au centre du fil
SHADOW = 2.0                 # décalage de l'ombre portée, 0,1 mm
LEVELS = 6                   # niveaux de lumière selon la direction du point
LIGHT = math.radians(-135)   # lumière venant du haut à gauche (Y vers le bas)
NEEDLE_MIN_LOD = 0.5         # points d'aiguille omis en dessous de cette échelle (px par 0,1 mm)
CHUNK = 20                   # segments par drawPath : l'antialiasing de Qt est ~12× plus rapide sur des tracés courts (18 000 points : 950 → 70 ms)
NEEDLE_PX = 3.0              # diamètre d'un point d'aiguille, en pixels


def _pen(color: QColor, width: float, cosmetic: bool = False, line: Qt.PenStyle = Qt.PenStyle.SolidLine) -> QPen:
    pen = QPen(color, width, line)
    pen.setCosmetic(cosmetic)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def chunked(runs: list[list[tuple[float, float]]]) -> list[QPainterPath]:
    """Polylignes découpées en tracés de CHUNK segments (jonction aux mêmes points : le capuchon rond la masque, trait opaque)."""
    out, path, n = [], QPainterPath(), 0
    for run in runs:
        path.moveTo(*run[0])
        for x, y in run[1:]:
            path.lineTo(x, y)
            n += 1
            if n == CHUNK:
                out.append(path)
                path, n = QPainterPath(), 0
                path.moveTo(x, y)
    if n:
        out.append(path)
    return out


def render_thread(blocks: list[tuple[int, list[list[tuple[float, float]]]]]) -> QPicture:
    """Rendu « fil » : ombre portée, corps du fil assombri et reflet éclairci, tous deux selon la direction de chaque point.
    Les segments sont regroupés par niveau de lumière : une seule passe de dessin par couleur et par niveau."""
    pic = QPicture()
    p = QPainter(pic)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for rgb, runs in blocks:
        base = QColor.fromRgb(rgb)
        shadow, levels, counts = QPainterPath(), [[QPainterPath()] for _ in range(LEVELS)], [0] * LEVELS      # ombre translucide : un seul tracé (union)
        for run in runs:
            for (x0, y0), (x1, y1) in zip(run, run[1:]):
                if x0 == x1 and y0 == y1:
                    continue
                k = round((math.cos(math.atan2(y1 - y0, x1 - x0) - LIGHT) + 1) / 2 * (LEVELS - 1))
                if counts[k] == CHUNK:
                    levels[k].append(QPainterPath())
                    counts[k] = 0
                levels[k][-1].moveTo(x0, y0)
                levels[k][-1].lineTo(x1, y1)
                counts[k] += 1
                shadow.moveTo(x0 + SHADOW, y0 + SHADOW)
                shadow.lineTo(x1 + SHADOW, y1 + SHADOW)
        sh = base.darker(400)
        sh.setAlpha(80)
        p.setPen(_pen(sh, THREAD_W))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)    # ombre translucide d'un seul tenant : sans antialiasing, ~10× plus rapide
        p.drawPath(shadow)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for k, paths in enumerate(levels):
            t = k / (LEVELS - 1)
            p.setPen(_pen(base.darker(round(165 - 65 * t)), THREAD_W))
            for path in paths:
                p.drawPath(path)
        for k, paths in enumerate(levels):
            t = k / (LEVELS - 1)
            p.setPen(_pen(base.lighter(round(105 + 55 * t)), SHEEN_W))
            for path in paths:
                p.drawPath(path)
    p.end()
    return pic


class _Layer(QGraphicsItem):
    """Calque enfant d'un StitchItem, invisible pour la souris (forme vide). `body` : fils, sauts, aiguilles, mis en cache de rendu ;
    sinon repères (zone hors cadre exceptée, voir StitchItem.paint) : sélection, survol, boîte, repeints à chaque changement d'état
    sans invalider le cache des fils."""
    def __init__(self, owner: "StitchItem", body: bool) -> None:
        super().__init__(owner)
        self.owner, self.body = owner, body
        self._seen: tuple | None = None                  # état vu à la dernière rastérisation (diagnostic ATELIER_PERF)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.set_cached(True)

    def set_cached(self, on: bool) -> None:
        if self.body:
            self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache if on else QGraphicsItem.CacheMode.NoCache)

    def geometry_changed(self) -> None:
        self.prepareGeometryChange()

    def boundingRect(self) -> QRectF:
        return self.owner._rect

    def shape(self) -> QPainterPath:
        return QPainterPath()

    def _perf_fields(self, p, option) -> dict:
        """Champs de la ligne `paint_body` (ATELIER_PERF=1) : cible, échelle, mode, et première différence avec la rastérisation précédente."""
        o, w = self.owner, p.worldTransform()
        state = (round(w.m11(), 4), o.mode3d, o.show_shapes, o.show_jumps, o.show_needles, o.rev, o.opacity(), o.effectiveOpacity())
        reason = "first" if self._seen is None else next((n for n, a, b in zip(
            ("scale", "mode3d", "shapes", "jumps", "needles", "rev", "opacity", "eff_opacity"), self._seen, state) if a != b), "evicted_or_resize")
        self._seen = state
        dev, r = p.device(), w.mapRect(self.owner._rect)
        return {"item": str(o.obj.name).replace(" ", "_"), "dev_px": f"{r.width():.0f}x{r.height():.0f}",
                "dpr": f"{dev.devicePixelRatioF():g}", "scale": f"{w.m11():.3f}", "view_mode": "thread" if o.mode3d else "shapes" if o.show_shapes else "lines",
                "cache": "device" if self.cacheMode() == QGraphicsItem.CacheMode.DeviceCoordinateCache else "none",
                "dev_type": type(dev).__name__, "miss": reason}

    def paint(self, p, option, _widget=None) -> None:
        if self.body:
            with perf.action("paint_body", fields=self._perf_fields(p, option) if perf.ENABLED else None):     # une ligne par rastérisation
                self.owner.paint_body(p, option)
        else:
            self.owner.paint_marks(p, option)


class StitchItem(QGraphicsItem):
    def __init__(self, obj: StitchObject, t: tk.Tokens = tk.JOUR) -> None:
        super().__init__()
        self.obj, self.t, self.out = obj, t, False      # out : l'objet dépasse du cadre
        self.hot = False                                 # survolé dans une liste (Calques, Séquence) : contour
        self.mode3d = False                              # rendu « fil » (QPicture en cache) au lieu des traits plats
        self._blocks: list[tuple[int, list[list[tuple[float, float]]]]] = []
        self._pic: QPicture | None = None
        self.select_mode = True                          # sinon : ni déplacement ni rectangle de sélection (mode main)
        self.show_jumps = self.show_needles = self.show_shapes = False      # réglages d'affichage de l'Atelier
        self._jumps: list[tuple[int, QPainterPath]] = []
        self._dots: list[tuple[int, QPolygonF]] | None = None   # points d'aiguille, calculés à la demande
        self._paths: list[tuple[int, QPainterPath]] = []
        self._shapes: list[tuple[int, QPainterPath, QPainterPath]] | None = None   # contours de la source (mode « Formes »), calculés à la demande
        self._rect = QRectF()
        self._stamp: tuple = ()
        self.rev = 0                                     # incrémenté à chaque recalcul : invalide les caches de boîtes
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        # les milliers de segments (calque « body », en cache) ne sont repeints que si l'objet change, pas à chaque sélection
        self._body, self._marks = _Layer(self, True), _Layer(self, False)
        self.refresh()

    def _stamp_of(self) -> tuple:
        o = self.obj
        return (o.pattern.stitches, len(o.pattern.stitches), o.dx, o.dy, o.angle, o.mirror_x, o.mirror_y, o.visible, o.locked,
                tuple(int(t.color) for t in o.pattern.threadlist))

    def stale(self) -> bool:
        """L'objet a changé depuis le dernier `refresh` ? (points comparés par identité de liste, jamais valeur par valeur)"""
        a, b = self._stamp, self._stamp_of()
        return a[0] is not b[0] or a[1:] != b[1:]

    def _only_moved(self, new: tuple) -> bool:
        """Seuls dx/dy ont changé depuis le dernier calcul de la géométrie ?"""
        a = self._stamp
        return bool(a) and a[0] is new[0] and a[1] == new[1] and a[4:] == new[4:]

    def set_preview(self, tf: QTransform) -> None:
        """Aperçu d'une transformation exprimée en coordonnées SCÈNE (l'item est posé en (dx, dy), pas en 0,0)."""
        p = self.pos()
        self.setTransform(QTransform.fromTranslate(p.x(), p.y()) * tf * QTransform.fromTranslate(-p.x(), -p.y()))

    def set_cached(self, on: bool) -> None:
        """Cache de rendu coupé pendant un aperçu (la transformation de l'item change à chaque image), remis ensuite."""
        self._body.set_cached(on)

    def update(self, *args) -> None:
        super().update(*args)
        self._marks.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._marks.update()                         # la sélection ne repeint que les repères
        return super().itemChange(change, value)

    def refresh(self) -> None:
        """Recalcule tracés et cadre après un changement de l'objet (position, angle, miroir, couleur)."""
        st = self._stamp_of()
        if self._only_moved(st):                         # translation seule : ni tracé ni cache refaits, l'item se déplace
            self.setPos(self.obj.dx, self.obj.dy)
            self._stamp = st
            self.rev += 1
            return
        self.prepareGeometryChange()
        self._body.geometry_changed()
        self._marks.geometry_changed()
        self._paths, xs, ys = [], [], []
        pat = self.obj.transformed(False)
        self._blocks, self._pic, self._dots, self._shapes = color_runs(pat), None, None, None         # caches 3D et formes périmés
        by_color: dict[int, QPainterPath] = {}
        for rgb, a, b in jump_lines(pat):
            path = by_color.setdefault(rgb, QPainterPath())
            path.moveTo(*a)
            path.lineTo(*b)
        self._jumps = list(by_color.items())
        for rgb, runs in self._blocks:
            for run in runs:
                xs += [x for x, _ in run]
                ys += [y for _, y in run]
            self._paths += [(rgb, path) for path in chunked(runs)]
        self._rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-PAD, -PAD, PAD, PAD) \
            if xs else QRectF()
        self._stamp = st
        self.setPos(self.obj.dx, self.obj.dy)
        self.rev += 1
        self.setVisible(self.obj.visible)
        self.sync_flags()
        self.update()
        self._body.update()

    def set_marks(self, jumps: bool, needles: bool) -> None:
        if (jumps, needles) != (self.show_jumps, self.show_needles):
            self.show_jumps, self.show_needles = jumps, needles
            self._body.update()

    def set_view_mode(self, mode: str) -> None:
        """Affichage seul (« shapes », « thread », « lines ») : le modèle ne bouge pas."""
        if (mode == "thread", mode == "shapes") != (self.mode3d, self.show_shapes):
            self.mode3d, self.show_shapes = mode == "thread", mode == "shapes"
            self._body.update()                          # le calque en cache est repeint

    def _shape_paths(self) -> list[tuple[int, QPainterPath, QPainterPath]]:
        if self._shapes is None:
            self._shapes = []
            for rgb, closed, opened in display_shapes(self.obj, False):
                fill, line = QPainterPath(), QPainterPath()
                fill.setFillRule(Qt.FillRule.OddEvenFill)
                for ring in closed:
                    fill.addPolygon(QPolygonF([QPointF(*q) for q in ring]))
                    fill.closeSubpath()
                for ring in opened:
                    line.addPolygon(QPolygonF([QPointF(*q) for q in ring]))
                self._shapes.append((rgb, fill, line))
        return self._shapes

    def paint_shapes(self, p) -> bool:
        """Dessine la source remplie au fil de l'objet ; False sans source (l'appelant retombe sur les points)."""
        shapes = self._shape_paths()
        for rgb, fill, line in shapes:
            c = QColor.fromRgb(rgb)
            p.setPen(_pen(c.darker(150), 1.0, True))
            p.setBrush(c)
            p.drawPath(fill)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(line)
        return bool(shapes)

    def sync_flags(self) -> None:
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, self.select_mode and not self.obj.locked)

    def boundingRect(self) -> QRectF:
        return self._rect

    def paint(self, p, option, _widget=None) -> None:
        if self.out:                                     # sous les fils : le calque « body » est un enfant, donc peint par-dessus
            p.fillRect(self._rect, tk.alpha(self.t.danger, 0.12))

    def paint_body(self, p, option) -> None:
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.mode3d:
            if self._pic is None:
                self._pic = render_thread(self._blocks)
            p.drawPicture(0, 0, self._pic)
        elif not (self.show_shapes and self.paint_shapes(p)):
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

    def paint_marks(self, p, option) -> None:
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.hot:
            pen = QPen(tk.qcolor(self.t.accent), 2.0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawRect(self._rect)
        if self.out or self.isSelected():
            pen = QPen(tk.qcolor(self.t.danger if self.out else self.t.accent), 1.0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawRect(self._rect)

    def commit_move(self) -> bool:
        """Reporte la position de l'item dans l'objet ; True si l'objet a bougé."""
        d = self.pos() - QPointF(self.obj.dx, self.obj.dy)
        if d.isNull():
            return False
        self.obj.dx += d.x()
        self.obj.dy += d.y()
        self.refresh()
        return True
