"""Vue de l'Atelier : scène en 0,1 mm, échelle isotrope, origine au centre du cadre, fond (cadre + grille) peint ici."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QTransform
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from core.atelier.document import AtelierDoc, Page, StitchObject, fits
from ui.atelier.items import StitchItem
from ui.atelier.timeline import SimItem
from ui.state import ZOOM_STEP
from ui.theme import tokens as tk

SCALE_MIN, SCALE_MAX = 0.02, 40.0           # pixels par 0,1 mm
MIN_GRID_PX = 6                             # en dessous, les traits de la grille sont omis
MARGIN = 1.0                                # marge de défilement autour du cadre, en largeurs de cadre
TOOLS = ("select", "nodes", "hand", "zoom", "measure")
SIM_DIM = 0.12                              # opacité des objets pendant la simulation
CURSORS = {"select": Qt.CursorShape.ArrowCursor, "nodes": Qt.CursorShape.ArrowCursor, "hand": Qt.CursorShape.OpenHandCursor,
           "zoom": Qt.CursorShape.CrossCursor, "measure": Qt.CursorShape.CrossCursor}


def measure(a: QPointF, b: QPointF, unit: str = "mm") -> str:
    """Distance (unité d'affichage) et angle (0° = vers la droite, sens trigonométrique) entre deux points de scène (0,1 mm)."""
    d = math.hypot(b.x() - a.x(), b.y() - a.y()) / 10
    ang = math.degrees(math.atan2(a.y() - b.y(), b.x() - a.x())) % 360
    return (f"{d / 10:.2f} cm" if unit == "cm" else f"{d:.1f} mm") + f" · {ang:.1f}°"


class AtelierView(QGraphicsView):
    zoom_changed = Signal(float)
    view_changed = Signal()                 # défilement ou zoom : les règles se redessinent
    selection_changed = Signal()
    doc_changed = Signal()                  # un objet a bougé : document modifié
    delete_requested = Signal()
    edit_requested = Signal()               # double-clic sur un objet
    tool_changed = Signal(str)
    space_tapped = Signal()                 # Espace pressé sans glisser : lecture/pause de la simulation

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.doc: AtelierDoc | None = None
        self.unit = "mm"
        self.select_mode = True                 # outil effectif = sélection : les objets se déplacent
        self.tool = "select"
        # Point d'extension de l'édition des points : un objet avec press(view, e) -> bool, move(view, e), release(view, e)
        # (et paint(view, painter, rect), key(view, e) -> bool, double_click(view, e) facultatifs), appelé quand l'outil « nodes » est actif.
        self.node_editor = None
        self._space = self._space_used = False  # Espace maintenu : main temporaire
        self._measure: tuple[QPointF, QPointF] | None = None
        self._measuring = False
        self.wheel_zoom = True                  # molette de souris : zoom (sinon défilement)
        self.show_grid, self.show_jumps, self.show_needles = True, False, False
        self.sim_item: SimItem | None = None
        self.mode3d = False
        self.t: tk.Tokens | None = None
        self._pinch: float | None = None
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)     # règles alignées sur la fenêtre de vue
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.scene().selectionChanged.connect(self.selection_changed)
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self.view_changed.emit())
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.view_changed.emit())

    def tokens(self) -> tk.Tokens:
        return self.t or tk.for_palette(self.palette())

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = t
        for it in self.stitch_items():
            it.t = t
        if self.sim_item is not None:
            self.sim_item.t = t
        self.viewport().update()
        self.view_changed.emit()

    # --- document ----------------------------------------------------------------------------------
    def hoop_rect(self) -> QRectF:
        w, h = (self.doc.hoop_mm if self.doc else (200.0, 200.0))
        return QRectF(-w * 5, -h * 5, w * 10, h * 10)

    def set_doc(self, doc: AtelierDoc | None) -> None:
        self.doc = doc
        self.rebuild()
        self.fit()

    def rebuild(self) -> None:
        """Reconstruit les items de la page courante (changement de page, de modèle, d'ordre)."""
        sc = self.scene()
        sc.blockSignals(True)
        self.sim_item = None                    # détruit avec la scène
        sc.clear()
        if self.doc is not None:
            for z, obj in enumerate(self.doc.page.objects):
                it = StitchItem(obj, self.tokens())
                it.select_mode = self.select_mode
                it.mode3d = self.mode3d
                it.show_jumps, it.show_needles = self.show_jumps, self.show_needles
                it.sync_flags()
                it.setZValue(z)
                sc.addItem(it)
        sc.blockSignals(False)
        self._sync_rect()
        self.update_fit_flags()
        self.viewport().update()
        self.selection_changed.emit()

    def _sync_rect(self) -> None:
        r = self.hoop_rect()
        self.setSceneRect(r.adjusted(-r.width() * MARGIN, -r.height() * MARGIN, r.width() * MARGIN, r.height() * MARGIN))

    def set_hoop(self, w_mm: float, h_mm: float) -> None:
        if self.doc is not None:
            self.doc.hoop_mm = (w_mm, h_mm)
        self._sync_rect()
        self.update_fit_flags()
        self.viewport().update()
        self.view_changed.emit()

    def stitch_items(self) -> list[StitchItem]:
        return sorted((i for i in self.scene().items() if isinstance(i, StitchItem)), key=lambda i: i.zValue())

    def item_for(self, obj: StitchObject) -> StitchItem | None:
        return next((i for i in self.stitch_items() if i.obj is obj), None)

    def update_fit_flags(self) -> None:
        """Marque en rouge les objets qui dépassent du cadre."""
        hoop = self.doc.hoop_mm if self.doc else (200.0, 200.0)
        for it in self.stitch_items():
            it.out = not fits(Page("", [it.obj]), hoop)
            it.update()

    def refresh_object(self, obj: StitchObject) -> None:
        it = self.item_for(obj)
        if it is not None:
            it.refresh()
        self.update_fit_flags()

    def selected_objects(self) -> list[StitchObject]:
        return [i.obj for i in self.stitch_items() if i.isSelected()]

    def select_objects(self, objs: list[StitchObject]) -> None:
        sc = self.scene()
        sc.blockSignals(True)
        for it in self.stitch_items():
            it.setSelected(any(it.obj is o for o in objs))
        sc.blockSignals(False)
        self.selection_changed.emit()

    # --- outils -------------------------------------------------------------------------------------
    def set_tool(self, name: str) -> None:
        if name not in TOOLS:
            raise ValueError(name)
        self.tool, self._measure = name, None
        self._apply_tool()
        self.tool_changed.emit(name)

    def _apply_tool(self) -> None:
        """Mode de glisser, curseur et mobilité des objets selon l'outil effectif (Espace = main)."""
        t = "hand" if self._space else self.tool
        self.select_mode = t == "select"
        self.setDragMode({"select": QGraphicsView.DragMode.RubberBandDrag, "nodes": QGraphicsView.DragMode.RubberBandDrag,
                          "hand": QGraphicsView.DragMode.ScrollHandDrag}.get(t, QGraphicsView.DragMode.NoDrag))
        self.viewport().setCursor(CURSORS[t])
        for it in self.stitch_items():
            it.select_mode = self.select_mode
            it.sync_flags()
        self.viewport().update()

    def set_marks(self, jumps: bool, needles: bool) -> None:
        self.show_jumps, self.show_needles = jumps, needles
        for it in self.stitch_items():
            it.set_marks(jumps, needles)

    def set_grid(self, on: bool) -> None:
        self.show_grid = on
        self.viewport().update()

    def set_simulation(self, sim, n: int = 0) -> None:
        """Affiche la couture jusqu'à l'index n (objets atténués) ; sim=None : retour à l'affichage normal."""
        if sim is None:
            if self.sim_item is not None:
                self.scene().removeItem(self.sim_item)
                self.sim_item = None
            for it in self.stitch_items():
                it.setOpacity(1.0)
            return
        if self.sim_item is None:
            self.sim_item = SimItem(sim, self.tokens())
            self.sim_item.setZValue(1e6)
            self.scene().addItem(self.sim_item)
            for it in self.stitch_items():
                it.setOpacity(SIM_DIM)
        self.sim_item.set_index(n)

    def set_3d(self, on: bool) -> None:
        self.mode3d = on
        for it in self.stitch_items():
            it.set_3d(on)

    def set_unit(self, unit: str) -> None:
        self.unit = unit
        self.viewport().update()
        self.view_changed.emit()

    # --- zoom --------------------------------------------------------------------------------------
    @property
    def scale_px(self) -> float:
        return self.transform().m11()

    def set_scale(self, s: float, anchor: QPoint | None = None) -> None:
        s = min(max(s, SCALE_MIN), SCALE_MAX)
        anchor = anchor if anchor is not None else self.viewport().rect().center()
        pt = self.mapToScene(anchor)
        self.setTransform(QTransform.fromScale(s, s))
        d = self.mapFromScene(pt) - anchor                 # le point sous le curseur reste sous le curseur
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())
        self.zoom_changed.emit(s)
        self.view_changed.emit()
        self.viewport().update()

    def zoom_by(self, steps: float, anchor: QPoint | None = None) -> None:
        self.set_scale(self.scale_px * ZOOM_STEP ** steps, anchor)

    def fit(self) -> None:
        """Cadre entier visible (marge de 5 %)."""
        r = self.hoop_rect()
        vp = self.viewport().size()
        s = min(vp.width() / (r.width() * 1.1), vp.height() / (r.height() * 1.1)) if vp.width() > 1 else SCALE_MIN
        self.set_scale(s)
        self.centerOn(r.center())
        self.view_changed.emit()

    def wheelEvent(self, e) -> None:
        trackpad = not e.pixelDelta().isNull()
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier or (self.wheel_zoom and not trackpad):    # Cmd sur macOS
            d = e.pixelDelta().y() / 60 if trackpad else e.angleDelta().y() / 120
            if d:
                self.zoom_by(d, e.position().toPoint())
            e.accept()
            return
        px = e.pixelDelta() if not e.pixelDelta().isNull() else e.angleDelta() / 2
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - px.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - px.y())
        e.accept()

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self._pinch = (self._pinch or self.scale_px) * (1 + e.value())      # pincement du trackpad
            self.set_scale(self._pinch, e.position().toPoint())
            self._pinch = min(max(self._pinch, SCALE_MIN), SCALE_MAX)
            return True
        if e.type() == QEvent.Type.NativeGesture and \
                e.gestureType() in (Qt.NativeGestureType.BeginNativeGesture, Qt.NativeGestureType.EndNativeGesture):
            self._pinch = None
        return super().viewportEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.view_changed.emit()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.view_changed.emit()

    # --- souris / clavier ---------------------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        t = "hand" if self._space else self.tool
        self._space_used |= self._space
        if e.button() == Qt.MouseButton.LeftButton and t in ("zoom", "measure"):
            pos = e.position().toPoint()
            if t == "zoom":
                self.zoom_by(-1 if e.modifiers() & Qt.KeyboardModifier.AltModifier else 1, pos)
            else:
                p = self.mapToScene(pos)
                self._measure, self._measuring = (p, p), True
                self.viewport().update()
            e.accept()
            return
        if t == "nodes" and self.node_editor is not None and self.node_editor.press(self, e):
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._measuring and self._measure:
            self._measure = (self._measure[0], self.mapToScene(e.position().toPoint()))
            self.viewport().update()
            e.accept()
            return
        if self.tool == "nodes" and not self._space and self.node_editor is not None:
            self.node_editor.move(self, e)
        super().mouseMoveEvent(e)

    def measure_text(self) -> str:
        return measure(*self._measure, self.unit) if self._measure else ""

    def mouseReleaseEvent(self, e) -> None:
        if self._measuring:
            self._measuring = False
            e.accept()
            return
        if self.tool == "nodes" and not self._space and self.node_editor is not None:
            self.node_editor.release(self, e)
        super().mouseReleaseEvent(e)
        moved = [i for i in self.stitch_items() if i.commit_move()]
        if moved and self.doc is not None:
            self.doc.dirty = True
            self.update_fit_flags()
            self.doc_changed.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        if self.tool == "nodes" and not self._space:         # outil des points : pas de Convert ; l'éditeur insère un point
            if self.node_editor is not None:
                self.node_editor.double_click(self, e)
            return
        super().mouseDoubleClickEvent(e)
        if self.itemAt(e.position().toPoint()) is not None:
            self.edit_requested.emit()

    def keyReleaseEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat() and self._space:
            self._space = False
            self._apply_tool()
            if not self._space_used:
                self.space_tapped.emit()
            return
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e) -> None:
        if self._space:
            self._space = False
            self._apply_tool()
        super().focusOutEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Space:
            if not e.isAutoRepeat() and not self._space:
                self._space, self._space_used = True, False
                self._apply_tool()
            return
        if self.tool == "nodes" and self.node_editor is not None and hasattr(self.node_editor, "key") \
                and self.node_editor.key(self, e):
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_requested.emit()
            return
        super().keyPressEvent(e)

    # --- fond --------------------------------------------------------------------------------------
    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        t = self.tokens()
        p.fillRect(rect, tk.mix(t.left_b, t.text, 0.12))
        hoop = self.hoop_rect()
        p.fillRect(hoop, tk.mix(t.paper, t.warning_soft, 0.4))         # papier tiède : les fils restent lisibles
        s = self.scale_px
        minor, major = (50, 100) if self.unit == "cm" else (10, 100)
        inner = hoop.intersected(rect)
        for step, a, on in ((minor, 0.10, minor * s >= MIN_GRID_PX), (major, 0.22, major * s >= MIN_GRID_PX)):
            if not on or not self.show_grid or inner.isEmpty():
                continue
            pen = QPen(tk.alpha(t.paper_text, a), 1)
            pen.setCosmetic(True)
            p.setPen(pen)
            x = math.ceil(inner.left() / step) * step
            while x <= inner.right():
                p.drawLine(QPointF(x, inner.top()), QPointF(x, inner.bottom()))
                x += step
            y = math.ceil(inner.top() / step) * step
            while y <= inner.bottom():
                p.drawLine(QPointF(inner.left(), y), QPointF(inner.right(), y))
                y += step
        axes = QPen(tk.alpha(t.paper_text, 0.45), 1, Qt.PenStyle.DashLine)
        axes.setCosmetic(True)
        p.setPen(axes)
        p.drawLine(QPointF(0, hoop.top()), QPointF(0, hoop.bottom()))
        p.drawLine(QPointF(hoop.left(), 0), QPointF(hoop.right(), 0))
        edge = QPen(tk.qcolor(t.control_border), 1.5)
        edge.setCosmetic(True)
        p.setPen(edge)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(hoop)

    def drawForeground(self, p: QPainter, rect: QRectF) -> None:
        if self.tool == "nodes" and self.node_editor is not None and hasattr(self.node_editor, "paint"):
            self.node_editor.paint(self, p, rect)
        if self._measure is None:
            return
        t = self.tokens()
        a, b = self._measure
        pen = QPen(tk.qcolor(t.accent), 1.5)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.drawLine(a, b)
        p.save()
        p.resetTransform()                                  # texte à taille d'écran
        pa, pb = self.mapFromScene(a), self.mapFromScene(b)
        for pt in (pa, pb):
            p.drawEllipse(pt, 3, 3)
        txt = self.measure_text()
        r = p.fontMetrics().boundingRect(txt).adjusted(-6, -3, 6, 3)
        r.moveCenter(QPoint((pa.x() + pb.x()) // 2, (pa.y() + pb.y()) // 2 - r.height()))
        p.fillRect(r, tk.alpha(t.right_b, 0.92))
        p.setPen(tk.qcolor(t.text))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
        p.restore()
