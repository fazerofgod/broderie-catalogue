"""Vue de l'Atelier : scène en 0,1 mm, échelle isotrope, origine au centre du cadre, fond (cadre + grille) peint ici."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QTransform
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from core.atelier.document import AtelierDoc, Page, StitchObject, fits
from ui.atelier.items import StitchItem
from ui.state import ZOOM_STEP
from ui.theme import tokens as tk

SCALE_MIN, SCALE_MAX = 0.02, 40.0           # pixels par 0,1 mm
MIN_GRID_PX = 6                             # en dessous, les traits de la grille sont omis
MARGIN = 1.0                                # marge de défilement autour du cadre, en largeurs de cadre


class AtelierView(QGraphicsView):
    zoom_changed = Signal(float)
    view_changed = Signal()                 # défilement ou zoom : les règles se redessinent
    selection_changed = Signal()
    doc_changed = Signal()                  # un objet a bougé : document modifié
    delete_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.doc: AtelierDoc | None = None
        self.unit = "mm"
        self.select_mode = True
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
        sc.clear()
        if self.doc is not None:
            for z, obj in enumerate(self.doc.page.objects):
                it = StitchItem(obj, self.tokens())
                it.select_mode = self.select_mode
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

    def set_select_mode(self, on: bool) -> None:
        self.select_mode = on
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag if on else QGraphicsView.DragMode.ScrollHandDrag)
        for it in self.stitch_items():
            it.select_mode = on
            it.sync_flags()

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
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:      # Cmd sur macOS
            d = e.pixelDelta().y() / 60 if not e.pixelDelta().isNull() else e.angleDelta().y() / 120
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
    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        moved = [i for i in self.stitch_items() if i.commit_move()]
        if moved and self.doc is not None:
            self.doc.dirty = True
            self.update_fit_flags()
            self.doc_changed.emit()

    def keyPressEvent(self, e) -> None:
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
            if not on or inner.isEmpty():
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
