"""Vue de l'Atelier : scène en 0,1 mm, échelle isotrope, origine au centre du cadre, fond (cadre + grille) peint ici."""
from __future__ import annotations

import math
from contextlib import nullcontext

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from core.atelier import shapes, transform
from core.atelier.document import AtelierDoc, StitchObject
from core.i18n import tr
from ui.atelier.cursors import cursor_for
from ui.atelier import density, perf
from ui.atelier.items import PAD, StitchItem
from ui.atelier.timeline import SimItem
from ui.state import ZOOM_STEP
from ui.theme import tokens as tk

SCALE_MIN, SCALE_MAX = 0.02, 40.0           # pixels par 0,1 mm
MIN_GRID_PX = 6                             # en dessous, les traits de la grille sont omis
MARGIN = 1.0                                # marge de défilement autour du cadre, en largeurs de cadre
SHAPE_TOOLS = ("rect", "ellipse", "polygon", "star", "line")
TOOLS = ("select", "nodes", "hand", "rotate", "zoom", "measure", "pipette", "bucket", *SHAPE_TOOLS)
SIDES = (3, 24)                             # bornes du nombre de côtés ou de branches (polygone, étoile)
HOVER_DIM = 0.35                            # opacité des autres objets quand une ligne de liste est survolée
SIM_DIM = 0.12                              # opacité des objets pendant la simulation
ZOOM_IDLE_MS = 150                          # fin d'un geste de zoom : les objets sont re-rastérisés à la nouvelle échelle
SNAP_PX = 6                                 # aimantation de la mesure, en pixels écran
CLICK_PX = 3                                # en dessous, un appui-relâchement est un clic (pivot de la rotation)
HANDLE_PX, HIT_PX = 8, 6                    # poignées de redimensionnement : côté du carré et rayon de saisie, en pixels écran
SCALE_MIN_FACTOR = 0.02                     # un redimensionnement ne retourne ni n'écrase l'objet
HANDLES = ((0, 0), (0.5, 0), (1, 0), (1, 0.5), (1, 1), (0.5, 1), (0, 1), (0, 0.5))     # coins et milieux de côté (fraction de la boîte)
HANDLE_CURSORS = {(0, 0): Qt.CursorShape.SizeFDiagCursor, (1, 1): Qt.CursorShape.SizeFDiagCursor,
                  (1, 0): Qt.CursorShape.SizeBDiagCursor, (0, 1): Qt.CursorShape.SizeBDiagCursor,
                  (0.5, 0): Qt.CursorShape.SizeVerCursor, (0.5, 1): Qt.CursorShape.SizeVerCursor,
                  (0, 0.5): Qt.CursorShape.SizeHorCursor, (1, 0.5): Qt.CursorShape.SizeHorCursor}
BLUE, PINK = tk.LIBRARY_COLORS["bleu"], tk.LIBRARY_COLORS["rose"]     # mesure et badges : même teinte en jour et en nuit


def measure(a: QPointF, b: QPointF, unit: str = "mm") -> str:
    """« D … · L … · H … · angle » (unité d'affichage ; angle : 0° = vers la droite, sens trigonométrique) entre deux points de scène (0,1 mm)."""
    def f(v: float) -> str:
        return f"{v / 100:.2f} cm" if unit == "cm" else f"{v / 10:.1f} mm"
    ang = math.degrees(math.atan2(a.y() - b.y(), b.x() - a.x())) % 360
    return f"D {f(math.hypot(b.x() - a.x(), b.y() - a.y()))} · L {f(abs(b.x() - a.x()))} · H {f(abs(b.y() - a.y()))} · {ang:.1f}°"


class AtelierView(QGraphicsView):
    zoom_changed = Signal(float)
    view_changed = Signal()                 # défilement ou zoom : les règles se redessinent
    selection_changed = Signal()
    doc_changed = Signal()                  # un objet a bougé : document modifié
    delete_requested = Signal()
    edit_requested = Signal()               # double-clic sur un objet
    tool_changed = Signal(str)
    message = Signal(str)                   # texte bref pour le toast (outil sans effet)
    status_text = Signal(str)               # texte d'état pendant un geste (« Rotation : N° ») ; vide = fin du geste
    rotate_requested = Signal(float, float, float, bool)    # degrés, pivot x, pivot y, copie (Option au relâchement) : à valider dans le document
    pick_requested = Signal(object, bool, bool)         # pipette : objet cliqué, Maj, Option
    bucket_requested = Signal(float, float)             # pot de peinture : point cliqué (mm)
    duplicate_requested = Signal()          # Cmd+D sur la vue
    space_tapped = Signal()                 # Espace pressé sans glisser : lecture/pause de la simulation
    gesture = Signal(bool)                  # glisser avec le bouton gauche commencé / terminé (les barres flottantes s'effacent)
    scale_requested = Signal(float, float, float, float)    # sx, sy, ancre x, ancre y : poignée relâchée, à valider dans le document
    modifiers_changed = Signal()            # Option ou Maj pressé ou relâché
    shape_requested = Signal(str, float, float, float, float, bool, bool, int)   # forme, A et B (mm), depuis le centre, proportions, côtés : glissé relâché
    shape_clicked = Signal(str, float, float)           # clic sans glisser (forme, point en mm) : saisie d'une taille exacte
    confirm_requested = Signal()            # Entrée dans la vue : valider l'action en cours et revenir à l'outil Sélection
    shape_count_changed = Signal(int)       # ↑ / ↓ pendant le tracé : la barre des formes suit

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
        self.mods = Qt.KeyboardModifier.NoModifier      # dernier état de Option / Maj vu au clavier
        self._gesture = False
        self._alt = False                       # Option maintenue : le curseur de certains outils change
        self._space = self._space_used = False  # Espace maintenu : main temporaire
        self._measure: tuple[QPointF, QPointF] | None = None
        self._measuring = False
        self._snap: tuple[str, list] = ("", [])             # aimantation du dernier point de mesure : « anchor » | « align », repères roses
        self._hover: tuple[StitchObject, QPoint] | None = None      # objet sous le curseur (outil Mesure)
        self._pivot: QPointF | None = None      # pivot posé par un clic de l'outil Rotation (remis à zéro au changement de sélection ou d'outil)
        self._mov: dict = {"dirty": QRect()}    # dernier rectangle écran du repère de mesure
        self._hs: dict | None = None            # redimensionnement en cours : poignée, boîte de départ, facteurs, items aperçus
        self._hover_handle: tuple | None = None
        self._shape: dict | None = None         # forme en cours de tracé : type, points A et B (scène), modificateurs, dernier rectangle écran
        self.shape_count, self.shape_inner = 5, 0.5      # côtés / branches et rapport des rayons de l'étoile (posés par la page)
        self._rot: dict | None = None           # rotation en cours : pivot, point d'appui, angle, items aperçus
        self.edit_scope = lambda _label: nullcontext()      # posé par la page : fenêtre d'édition annulable
        self.wheel_zoom = True                  # molette de souris : zoom (sinon défilement)
        self.show_grid, self.show_jumps, self.show_needles = True, False, False
        self.show_density = False
        self._density: tuple = ((), None)          # (signature des objets, overlay) : carte recalculée seulement s'ils changent
        self.sim_item: SimItem | None = None
        self._items: list[StitchItem] = []          # items de la page dans l'ordre de couture (z croissant)
        self._by_obj: dict[int, StitchItem] = {}    # id(objet) -> item
        self._sel_box: tuple | None = None          # cache de _sel_rect (invalidé à la sélection, au changement d'objet, de zoom ou de défilement)
        self.view_mode = "lines"                # « shapes » | « thread » | « lines » (affichage seul)
        self.t: tk.Tokens | None = None
        self._pinch: float | None = None
        self._zoom_snap: tuple | None = None    # pendant un geste de zoom : (image de la vue, sa matrice) mise à l'échelle au lieu de re-rastériser
        self._zoom_timer = QTimer(self)
        self._zoom_timer.setSingleShot(True)
        self._zoom_timer.setInterval(ZOOM_IDLE_MS)
        self._zoom_timer.timeout.connect(self._end_zoom)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)     # règles alignées sur la fenêtre de vue
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.scene().selectionChanged.connect(self.selection_changed)
        self.selection_changed.connect(self._reset_pivot)
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self.view_changed.emit())
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.view_changed.emit())

    @property
    def dragging(self) -> bool:
        """Glissé avec le bouton gauche en cours (déplacement ou rectangle de sélection)."""
        return self._gesture

    def tokens(self) -> tk.Tokens:
        return self.t or tk.for_palette(self.palette())

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = t
        for it in self.stitch_items():
            it.t = t
        if self.sim_item is not None:
            self.sim_item.t = t
        self._apply_tool()                      # curseur recoloré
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
        """Remet les items de la page courante à jour (changement de page, de modèle, d'ordre) : un item dont l'objet est toujours là
        est réutilisé et seulement recalculé si l'objet a changé."""
        sc = self.scene()
        sc.blockSignals(True)
        if self.sim_item is not None:
            sc.removeItem(self.sim_item)        # la simulation repart de zéro, comme avec une scène vidée
            self.sim_item = None
        old = self._by_obj
        objs = self.doc.page.objects if self.doc is not None else []
        keep = {id(o) for o in objs}
        for k, it in old.items():
            if k not in keep:
                sc.removeItem(it)
        self._items, self._by_obj = [], {}
        for z, obj in enumerate(objs):
            it = old.get(id(obj))
            if it is None:
                it = StitchItem(obj, self.tokens())
                sc.addItem(it)
            else:
                it.setSelected(False)           # une reconstruction repart sans sélection
                it.hot = False
                it.setOpacity(1.0)
                it.setPos(obj.dx, obj.dy)
                it.setTransform(QTransform())
                if it.stale():
                    it.refresh()
            it.t = self.tokens()
            it.select_mode = self.select_mode
            it.set_view_mode(self.view_mode)
            it.set_marks(self.show_jumps, self.show_needles)
            it.sync_flags()
            it.setZValue(z)
            self._items.append(it)
            self._by_obj[id(obj)] = it
        sc.blockSignals(False)
        self._sel_box = None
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
        return list(self._items)

    def item_for(self, obj: StitchObject) -> StitchItem | None:
        it = self._by_obj.get(id(obj))
        return it if it is not None and it.obj is obj else None

    def _is_out(self, it: StitchItem) -> bool:
        """L'objet visible dépasse du cadre ? (boîte de l'item sans sa marge, comparée au cadre)"""
        if not it.obj.visible or it._rect.isEmpty():
            return False
        return not self.hoop_rect().contains(it.sceneBoundingRect().adjusted(PAD, PAD, -PAD, -PAD))

    def update_fit_flags(self, items: list[StitchItem] | None = None) -> None:
        """Marque en rouge les objets qui dépassent du cadre (`items` : seulement ceux-là, sinon tous)."""
        for it in self._items if items is None else items:
            out = self._is_out(it)
            if out != it.out:
                it.out = out
                it.update()

    def refresh_object(self, obj: StitchObject) -> None:
        it = self.item_for(obj)
        if it is not None:
            with perf.step("item.refresh"):
                it.refresh()
            self._sel_box = None
            self.update_fit_flags([it])

    def objects_rect(self, objs: list[StitchObject], visible_only: bool = True) -> QRectF:
        """Boîte en scène (0,1 mm, sans marge) des objets donnés (visibles seulement par défaut) ; vide s'ils n'ont aucun point."""
        box = QRectF()
        for o in objs:
            it = self.item_for(o)
            if it is not None and (o.visible or not visible_only) and not it._rect.isEmpty():
                box = box.united(it.sceneBoundingRect().adjusted(PAD, PAD, -PAD, -PAD))
        return box

    def selected_objects(self) -> list[StitchObject]:
        return [i.obj for i in self._items if i.isSelected()]

    def set_hover(self, objs: list[StitchObject]) -> None:
        """Met en évidence les objets survolés dans une liste (contour) et atténue les autres ; [] : retour à l'affichage normal."""
        for it in self.stitch_items():
            it.hot = any(it.obj is o for o in objs)
            if self.sim_item is None:                       # la simulation gère déjà l'opacité
                it.setOpacity(HOVER_DIM if objs and not it.hot else 1.0)
            it.update()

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
        self._cancel_rotation()
        self._cancel_shape()
        self.tool, self._measure, self._hover, self._snap, self._pivot = name, None, None, ("", []), None
        self._apply_tool()
        self.tool_changed.emit(name)

    def _apply_tool(self) -> None:
        """Mode de glisser, curseur et mobilité des objets selon l'outil effectif (Espace = main)."""
        t = "hand" if self._space else self.tool
        self.select_mode = t == "select"
        self.setDragMode({"select": QGraphicsView.DragMode.RubberBandDrag, "nodes": QGraphicsView.DragMode.RubberBandDrag,
                          "hand": QGraphicsView.DragMode.ScrollHandDrag}.get(t, QGraphicsView.DragMode.NoDrag))
        self.viewport().setCursor(cursor_for(t, Qt.KeyboardModifier.AltModifier if self._alt else Qt.KeyboardModifier.NoModifier,
                                             self.tokens()))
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

    def set_density(self, on: bool) -> None:
        self.show_density = on
        self.viewport().update()

    def density_overlay(self):
        """(image, place en scène) de la carte de densité de la page, ou None ; mémorisée tant que les objets visibles ne changent pas.
        shortcut: recalculée à chaque image pendant un glisser (numpy, quelques ms), à déporter en arrière-plan si ça rame."""
        objs = self.doc.page.objects if self.doc is not None else []
        sig = density.signature(objs)
        if sig != self._density[0]:
            self._density = (sig, density.overlay(objs))
        return self._density[1]

    def _paint_density(self, p: QPainter) -> None:
        if (ov := self.density_overlay()) is not None:
            p.drawImage(ov[1], ov[0])           # une cellule de 1 mm = un pixel agrandi, sans lissage : les zones restent nettes
        t = self.tokens()
        p.save()
        p.resetTransform()                      # légende à taille d'écran, en haut à gauche (le bas porte l'aide de l'outil)
        txt = tr("Carte de densité · jaune : fil épais · rouge : trop de fil")
        r = p.fontMetrics().boundingRect(txt)
        self._tag(p, txt, QPoint(12 + r.width() // 2 + 6, 12 + r.height() // 2 + 3),
                  tk.alpha(t.right_b, 0.92), tk.qcolor(t.text))
        p.restore()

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

    def set_view_mode(self, mode: str) -> None:
        self.view_mode = mode
        for it in self.stitch_items():
            it.set_view_mode(mode)

    def set_unit(self, unit: str) -> None:
        self.unit = unit
        self.viewport().update()
        self.view_changed.emit()

    # --- zoom --------------------------------------------------------------------------------------
    @property
    def scale_px(self) -> float:
        return self.transform().m11()

    def set_scale(self, s: float, anchor: QPoint | None = None, gesture: bool = False) -> None:
        """`gesture` (molette, pincement) : la vue n'est re-rastérisée qu'à la fin du geste ; ailleurs, tout de suite."""
        s = min(max(s, SCALE_MIN), SCALE_MAX)
        anchor = anchor if anchor is not None else self.viewport().rect().center()
        pt = self.mapToScene(anchor)
        if gesture and self._items and self.isVisible() and s != self.scale_px:
            if self._zoom_snap is None:         # le cache de rendu des objets dépend de l'échelle : on évite de tout re-rastériser à chaque cran
                self._zoom_snap = (self.viewport().grab(), self.viewportTransform())
            self._zoom_timer.start()
        self.setTransform(QTransform.fromScale(s, s))
        d = self.mapFromScene(pt) - anchor                 # le point sous le curseur reste sous le curseur
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())
        self.zoom_changed.emit(s)
        self.view_changed.emit()
        self.viewport().update()

    def _end_zoom(self) -> None:
        self._zoom_snap = None
        self.viewport().update()

    def paintEvent(self, e) -> None:
        if self._zoom_snap is None:
            return super().paintEvent(e)
        pix, tf = self._zoom_snap
        p = QPainter(self.viewport())
        t = self.tokens()
        p.fillRect(self.viewport().rect(), tk.mix(t.left_b, t.text, 0.12))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setTransform(tf.inverted()[0] * self.viewportTransform())      # vue au moment de l'image -> scène -> vue actuelle
        p.drawPixmap(0, 0, pix)
        p.end()

    def zoom_by(self, steps: float, anchor: QPoint | None = None, gesture: bool = False) -> None:
        self.set_scale(self.scale_px * ZOOM_STEP ** steps, anchor, gesture)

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
                self.zoom_by(d, e.position().toPoint(), True)
            e.accept()
            return
        px = e.pixelDelta() if not e.pixelDelta().isNull() else e.angleDelta() / 2
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - px.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - px.y())
        e.accept()

    def viewportEvent(self, e) -> bool:
        t = e.type()
        if t == QEvent.Type.MouseMove and e.buttons() & Qt.MouseButton.LeftButton and not self._gesture:
            self._gesture = True
            self.gesture.emit(True)
        if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self._pinch = (self._pinch or self.scale_px) * (1 + e.value())      # pincement du trackpad
            self.set_scale(self._pinch, e.position().toPoint(), True)
            self._pinch = min(max(self._pinch, SCALE_MIN), SCALE_MAX)
            return True
        if e.type() == QEvent.Type.NativeGesture and \
                e.gestureType() in (Qt.NativeGestureType.BeginNativeGesture, Qt.NativeGestureType.EndNativeGesture):
            self._pinch = None
        ok = super().viewportEvent(e)
        if t == QEvent.Type.MouseButtonRelease and self._gesture:
            self._gesture = False
            self.gesture.emit(False)
            self.viewport().update()            # les poignées reviennent
        return ok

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
                p = self._snapped(self.mapToScene(pos), False)
                self._measure, self._measuring = (p, p), True
                self.viewport().update()
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton and t == "pipette":
            it = next((i for i in self.items(e.position().toPoint()) if isinstance(i, StitchItem)), None)
            if it is not None:
                m = e.modifiers()
                self.pick_requested.emit(it.obj, bool(m & Qt.KeyboardModifier.ShiftModifier), bool(m & Qt.KeyboardModifier.AltModifier))
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton and t == "bucket":
            p = self.mapToScene(e.position().toPoint())
            self.bucket_requested.emit(p.x() / 10, p.y() / 10)
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton and t in SHAPE_TOOLS:
            p = self.mapToScene(e.position().toPoint())
            self._shape = {"kind": t, "a": p, "b": p, "mods": e.modifiers(), "dirty": QRect()}
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton and t == "rotate":
            self._start_rotation(self.mapToScene(e.position().toPoint()))
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton and t == "select" and self._start_resize(e.position().toPoint()):
            e.accept()
            return
        if t == "nodes" and self.node_editor is not None and self.node_editor.press(self, e):
            e.accept()
            return
        super().mousePressEvent(e)

    # --- poignées de redimensionnement ------------------------------------------------------------
    def _sel_rect(self) -> QRectF | None:
        """Boîte de la sélection (objets non verrouillés), en scène ; None si les poignées ne s'affichent pas."""
        if self.tool != "select" or self._space or self._rot is not None:
            return None
        key = tuple((id(i), i.rev, i.obj.locked) for i in self._items if i.isSelected())
        if self._sel_box is None or self._sel_box[0] != key:        # recalculée seulement si la sélection ou un objet change
            its = [i for i in self._items if i.isSelected() and not i.obj.locked and not i._rect.isEmpty()]
            r = None
            if its:
                r = its[0].mapRectToScene(its[0]._rect)
                for i in its[1:]:
                    r = r.united(i.mapRectToScene(i._rect))
                r = r.adjusted(PAD, PAD, -PAD, -PAD)
            self._sel_box = (key, r)
        return self._sel_box[1]

    def _handle_points(self, r: QRectF) -> dict[tuple, QPoint]:
        a, b = self.mapFromScene(r.topLeft()), self.mapFromScene(r.bottomRight())
        return {h: QPoint(round(a.x() + (b.x() - a.x()) * h[0]), round(a.y() + (b.y() - a.y()) * h[1])) for h in HANDLES}

    def _handle_at(self, pos: QPoint) -> tuple | None:
        r = self._sel_rect()
        if r is None:
            return None
        return next((h for h, c in self._handle_points(r).items() if abs(c.x() - pos.x()) <= HIT_PX and abs(c.y() - pos.y()) <= HIT_PX), None)

    def _start_resize(self, pos: QPoint) -> bool:
        h = self._handle_at(pos)
        if h is None:
            return False
        r = self._sel_rect()
        objs = [o for o in self.selected_objects() if not o.locked]
        self.setFocus()
        self._hs = {"h": h, "box": r, "sx": 1.0, "sy": 1.0, "items": [i for i in (self.item_for(o) for o in objs) if i is not None],
                    "anchor": QPointF(r.left() + r.width() * (1 - h[0]), r.top() + r.height() * (1 - h[1])), "dirty": QRect()}
        for it in self._hs["items"]:
            it.set_cached(False)
        return True

    def _resize_factors(self, p: QPointF, shift: bool) -> tuple[float, float]:
        """Facteurs (sx, sy) pour un curseur en `p` ; coin : proportionnel (Maj : libre) ; milieu : un seul axe."""
        hs = self._hs
        (hx, hy), r, a = hs["h"], hs["box"], hs["anchor"]
        f = lambda cur, anc, grab: max(SCALE_MIN_FACTOR, (cur - anc) / (grab - anc))
        sx = 1.0 if hx == 0.5 else f(p.x(), a.x(), r.left() + r.width() * hx)
        sy = 1.0 if hy == 0.5 else f(p.y(), a.y(), r.top() + r.height() * hy)
        if hx != 0.5 and hy != 0.5 and not shift:
            sx = sy = max(sx, sy)
        return sx, sy

    def _preview_resize(self, sx: float, sy: float) -> None:
        a = self._hs["anchor"]
        tf = QTransform().translate(a.x(), a.y()).scale(sx, sy).translate(-a.x(), -a.y()) if (sx, sy) != (1.0, 1.0) else QTransform()
        for it in self._hs["items"]:
            it.set_preview(tf)              # aperçu seul : le document n'est modifié qu'au relâchement

    def _overlay_update(self, st: dict, now: QRect) -> None:
        """Repeint seulement l'ancien et le nouveau rectangle du repère (écran), pas toute la vue."""
        self.viewport().update(now.united(st["dirty"]) if not st["dirty"].isNull() else now)
        st["dirty"] = now

    def _resize_overlay(self) -> QRect:
        hs = self._hs
        a, b = hs["anchor"], hs["box"]
        r = QRectF(a.x() + (b.left() - a.x()) * hs["sx"], a.y() + (b.top() - a.y()) * hs["sy"], b.width() * hs["sx"], b.height() * hs["sy"])
        pts = self._handle_points(r)
        return QRect(pts[(0, 0)], pts[(1, 1)]).normalized().adjusted(-HANDLE_PX, -HANDLE_PX, HANDLE_PX, HANDLE_PX)

    def _rotation_overlay(self) -> QRect:
        r = self._rot
        c, cur = self.mapFromScene(r["pivot"]), self.mapFromScene(r["cur"])
        return QRect(c, cur).normalized().united(QRect(c.x() - 130, c.y() - 80, 260, 100)).adjusted(-8, -8, 8, 8)

    def _measure_overlay(self) -> QRect:
        """Segment, points, étiquettes de mesure et d'aimantation, et étiquette de survol (marges larges : largeur du texte inconnue)."""
        out = QRect()
        if self._measure is not None:
            a, b = (self.mapFromScene(q) for q in self._measure)
            out = QRect(a, b).normalized().adjusted(-200, -50, 200, 60)
            for s0, s1 in self._snap[1]:
                out = out.united(QRect(self.mapFromScene(s0), self.mapFromScene(s1)).normalized().adjusted(-4, -4, 4, 4))
        if self._hover is not None:
            h = self._hover[1]
            out = out.united(QRect(h.x() - 200, h.y() + 4, 400, 40))
        return out

    def _paint_handles(self, p: QPainter) -> None:
        """Cadre fin (accent) et huit poignées carrées à taille d'écran."""
        hs = self._hs
        if hs is not None:                      # boîte de départ mise à l'échelle autour de l'ancre
            a, b = hs["anchor"], hs["box"]
            r = QRectF(a.x() + (b.left() - a.x()) * hs["sx"], a.y() + (b.top() - a.y()) * hs["sy"], b.width() * hs["sx"], b.height() * hs["sy"])
        else:
            r = None if self._gesture else self._sel_rect()     # pas de poignées pendant un déplacement ou un rectangle de sélection
        if r is None:
            return
        t = self.tokens()
        p.save()
        p.resetTransform()
        pts = self._handle_points(r)
        pen = QPen(tk.qcolor(t.accent), 1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(pts[(0, 0)], pts[(1, 1)]))
        p.setBrush(tk.qcolor(t.right_b))
        for c in pts.values():
            p.drawRect(QRectF(c.x() - HANDLE_PX / 2, c.y() - HANDLE_PX / 2, HANDLE_PX, HANDLE_PX))
        p.restore()

    # --- rotation à la souris ---------------------------------------------------------------------
    def _start_rotation(self, press: QPointF) -> None:
        objs = [o for o in self.selected_objects() if not o.locked]
        if not objs:
            self.message.emit(tr("Sélectionnez un objet à faire pivoter"))
            return
        self.setFocus()
        px, py = transform.center(objs)
        self._rot = {"pivot": self._pivot if self._pivot is not None else QPointF(px, py), "press": press, "cur": press, "angle": 0,
                     "items": [i for i in (self.item_for(o) for o in objs) if i is not None], "dirty": QRect()}
        for it in self._rot["items"]:
            it.set_cached(False)
        self.viewport().update()

    def _rotation_angle(self, shift: bool) -> int:
        """Angle en degrés entiers (Maj : multiple de 45°) entre le point d'appui et le curseur, vu du pivot ; positif = sens horaire."""
        r = self._rot
        pv = r["pivot"]
        a = math.degrees(math.atan2(r["cur"].y() - pv.y(), r["cur"].x() - pv.x()) - math.atan2(r["press"].y() - pv.y(), r["press"].x() - pv.x()))
        a = (a + 180) % 360 - 180
        return round(round(a / 45) * 45 if shift else a)

    def _preview_rotation(self, angle: int) -> None:
        pv = self._rot["pivot"]
        tf = QTransform().translate(pv.x(), pv.y()).rotate(angle).translate(-pv.x(), -pv.y()) if angle else QTransform()
        for it in self._rot["items"]:
            it.set_preview(tf)              # aperçu seul : le document n'est modifié qu'au relâchement

    def _reset_pivot(self) -> None:
        if self._pivot is not None:
            self._pivot = None
            self.viewport().update()

    # --- mesure : aimantation ----------------------------------------------------------------------
    def _snapped(self, p: QPointF, shift: bool, start: QPointF | None = None) -> QPointF:
        """Point de mesure : Maj = pas de 45° depuis `start` ; sinon aimanté (SNAP_PX) aux coins et centres des boîtes des objets
        (« anchor »), ou à leur X / Y (« align », avec repère rose)."""
        self._snap = ("", [])
        if shift and start is not None:
            dx, dy = p.x() - start.x(), p.y() - start.y()
            a = round(math.atan2(dy, dx) / (math.pi / 4)) * math.pi / 4
            d = math.hypot(dx, dy)
            return QPointF(start.x() + d * math.cos(a), start.y() + d * math.sin(a))
        if self.doc is None:
            return p
        pts = []
        for o in self.doc.page.objects:
            r = self.objects_rect([o])              # boîte de l'item déjà calculée, pas de motif retransformé à chaque mouvement
            if not r.isNull():
                b = (r.left(), r.top(), r.right(), r.bottom())
                pts += [QPointF(x, y) for x in b[::2] for y in b[1::2]] + [QPointF((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)]
        tol = SNAP_PX / self.scale_px
        near = min(pts, key=lambda q: math.hypot(q.x() - p.x(), q.y() - p.y()), default=None)
        if near is not None and math.hypot(near.x() - p.x(), near.y() - p.y()) <= tol:
            self._snap = ("anchor", [])
            return near
        ax = next((q for q in pts if abs(q.x() - p.x()) <= tol), None)
        ay = next((q for q in pts if abs(q.y() - p.y()) <= tol), None)
        out = QPointF(p.x() if ax is None else ax.x(), p.y() if ay is None else ay.y())     # « is None » : QPointF(0, 0) est faux
        if ax is not None or ay is not None:
            self._snap = ("align", [(q, out) for q in (ax, ay) if q is not None])
        return out

    @staticmethod
    def _hover_label(obj: StitchObject) -> str:
        from ui.atelier.sections import KIND_NAMES, kind_of      # import tardif : sections dépend de la page
        kind = kind_of(obj)
        return f"{obj.name} · {tr(KIND_NAMES[kind]) if kind else tr('fichier de points')}"

    def _cancel_rotation(self) -> None:
        """Abandonne le geste d'aperçu en cours : rotation ou redimensionnement."""
        if self._hs is not None:
            self._preview_resize(1.0, 1.0)
            for it in self._hs["items"]:
                it.set_cached(True)
            self._hs = None
            self.status_text.emit("")
            self.viewport().update()
        if self._rot is None:
            return
        self._preview_rotation(0)
        for it in self._rot["items"]:
            it.set_cached(True)
        self._rot = None
        self.status_text.emit("")
        self.viewport().update()

    # --- formes -------------------------------------------------------------------------------------
    def _shape_geometry(self):
        """(sous-tracés, fermés, centre) en mm de la forme en cours, d'après les modificateurs courants."""
        sh, m = self._shape, self._shape["mods"]
        a, b = sh["a"] / 10, sh["b"] / 10
        return shapes.from_drag(sh["kind"], a.x(), a.y(), b.x(), b.y(), bool(m & Qt.KeyboardModifier.AltModifier),
                                bool(m & Qt.KeyboardModifier.ShiftModifier), self.shape_count, self.shape_inner)

    def _shape_path(self) -> QPainterPath:
        subs, closed, (cx, cy) = self._shape_geometry()
        path = QPainterPath()
        for b, c in zip(subs, closed):
            path.moveTo(b[0][0][0], b[0][0][1])
            for _, p1, p2, p3 in b:
                path.cubicTo(*p1, *p2, *p3)
            if c:
                path.closeSubpath()
        return QTransform().translate(cx * 10, cy * 10).scale(10, 10).map(path)

    def _shape_update(self) -> None:
        box = self._shape_path().boundingRect()
        self.status_text.emit(tr("Taille : {w} × {h} mm", w=f"{box.width() / 10:.1f}", h=f"{box.height() / 10:.1f}"))
        self._overlay_update(self._shape, self.mapFromScene(box).boundingRect().adjusted(-4, -4, 4, 4))

    def _cancel_shape(self) -> None:
        if self._shape is not None:
            self._shape = None
            self.status_text.emit("")
            self.viewport().update()

    def mouseMoveEvent(self, e) -> None:
        if self._shape is not None:
            self._shape["b"], self._shape["mods"] = self.mapToScene(e.position().toPoint()), e.modifiers()
            self._shape_update()
            e.accept()
            return
        if self._hs is not None:
            hs = self._hs
            hs["sx"], hs["sy"] = self._resize_factors(self.mapToScene(e.position().toPoint()), bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self._preview_resize(hs["sx"], hs["sy"])
            self.status_text.emit(tr("Taille : {w} × {h} mm", w=f"{hs['box'].width() * hs['sx'] / 10:.1f}", h=f"{hs['box'].height() * hs['sy'] / 10:.1f}"))
            self._overlay_update(hs, self._resize_overlay())
            e.accept()
            return
        if self.tool == "select" and not self._gesture and not self._space:
            h = self._handle_at(e.position().toPoint())
            if h != self._hover_handle:
                self._hover_handle = h
                if h is None:
                    self._apply_tool()
                else:
                    self.viewport().setCursor(HANDLE_CURSORS[h])
        if self._rot is not None:
            self._rot["cur"] = self.mapToScene(e.position().toPoint())
            self._rot["angle"] = self._rotation_angle(bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self._preview_rotation(self._rot["angle"])
            self.status_text.emit(tr("Rotation : {n}°", n=self._rot["angle"]))
            self._overlay_update(self._rot, self._rotation_overlay())
            e.accept()
            return
        if self.tool == "measure":
            pos = e.position().toPoint()
            it = next((i for i in self.items(pos) if isinstance(i, StitchItem)), None)
            self._hover = (it.obj, pos) if it is not None else None
            if self._measuring and self._measure:
                a = self._measure[0]
                self._measure = (a, self._snapped(self.mapToScene(pos), bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier), a))
                e.accept()
            self._overlay_update(self._mov, self._measure_overlay())
            if self._measuring:
                return
        if self.tool == "nodes" and not self._space and self.node_editor is not None:
            self.node_editor.move(self, e)
        super().mouseMoveEvent(e)

    def measure_text(self) -> str:
        return measure(*self._measure, self.unit) if self._measure else ""

    def _commit_shape(self, m, allow_click: bool = True) -> None:
        """Valide la forme en cours (relâchement ou Entrée) ; un simple clic ouvre la saisie d'une taille exacte (`allow_click`)."""
        sh = self._shape
        click = (self.mapFromScene(sh["b"]) - self.mapFromScene(sh["a"])).manhattanLength() < CLICK_PX
        self._cancel_shape()
        if click:
            if allow_click:
                self.shape_clicked.emit(sh["kind"], sh["a"].x() / 10, sh["a"].y() / 10)
        else:
            a, b = sh["a"] / 10, sh["b"] / 10
            self.shape_requested.emit(sh["kind"], a.x(), a.y(), b.x(), b.y(), bool(m & Qt.KeyboardModifier.AltModifier),
                                      bool(m & Qt.KeyboardModifier.ShiftModifier), self.shape_count)

    def _commit_resize(self) -> None:
        hs = self._hs
        self._cancel_rotation()
        if (hs["sx"], hs["sy"]) != (1.0, 1.0):
            self.scale_requested.emit(hs["sx"], hs["sy"], hs["anchor"].x(), hs["anchor"].y())

    def _commit_rotation(self, alt: bool, allow_click: bool = True) -> None:
        r = self._rot
        pv, angle = r["pivot"], r["angle"]
        click = (self.mapFromScene(r["cur"]) - self.mapFromScene(r["press"])).manhattanLength() < CLICK_PX
        self._cancel_rotation()
        if click:
            if allow_click:
                self._pivot = r["press"]                    # clic sans glisser : pivot des glissés suivants
                self.viewport().update()
        elif angle:
            self.rotate_requested.emit(angle, pv.x(), pv.y(), alt)

    def confirm(self) -> bool:
        """Entrée : valide le geste en cours (forme, rotation, redimensionnement, points déplacés) ; False s'il n'y en avait pas."""
        if self._shape is not None:
            self._commit_shape(self._shape["mods"], False)
        elif self._hs is not None:
            self._commit_resize()
        elif self._rot is not None:
            self._commit_rotation(self._alt, False)
        else:
            return self.tool == "nodes" and hasattr(self.node_editor, "confirm") and self.node_editor.confirm(self)
        return True

    def mouseReleaseEvent(self, e) -> None:
        if self._shape is not None:
            self._commit_shape(e.modifiers())
            e.accept()
            return
        if self._hs is not None:
            self._commit_resize()
            e.accept()
            return
        if self._rot is not None:
            self._commit_rotation(bool(e.modifiers() & Qt.KeyboardModifier.AltModifier))
            e.accept()
            return
        if self._measuring:
            self._measuring = False
            e.accept()
            return
        if self.tool == "nodes" and not self._space and self.node_editor is not None:
            self.node_editor.release(self, e)
        super().mouseReleaseEvent(e)
        moved = []
        with perf.action("move", self.doc):
            if any(i.pos() != QPointF(i.obj.dx, i.obj.dy) for i in self.stitch_items()):
                with perf.step("commit_move"), self.edit_scope(tr("Déplacement")):
                    moved = [i for i in self.stitch_items() if i.commit_move()]
            if moved and self.doc is not None:
                self.doc.dirty = True
                self._sel_box = None
                self.update_fit_flags(moved)
                self.doc_changed.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        if self.tool == "nodes" and not self._space:         # outil des points : pas de Convert ; l'éditeur insère un point
            if self.node_editor is not None:
                self.node_editor.double_click(self, e)
            return
        super().mouseDoubleClickEvent(e)
        if self.itemAt(e.position().toPoint()) is not None:
            self.edit_requested.emit()

    def _track_alt(self, e) -> None:
        if e.key() in (Qt.Key.Key_Alt, Qt.Key.Key_Shift):
            self.mods = e.modifiers()
            self.modifiers_changed.emit()
        if self._shape is not None and e.key() in (Qt.Key.Key_Alt, Qt.Key.Key_Shift):
            self._shape["mods"] = e.modifiers()             # l'aperçu suit Option et Maj sans bouger la souris
            self._shape_update()
        alt = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
        if e.key() == Qt.Key.Key_Alt and alt != self._alt:
            self._alt = alt
            self._apply_tool()

    def keyReleaseEvent(self, e) -> None:
        self._track_alt(e)
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat() and self._space:
            self._space = False
            self._apply_tool()
            if not self._space_used:
                self.space_tapped.emit()
            return
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e) -> None:
        if self._space or self._alt:
            self._space = self._alt = False
            self._apply_tool()
        super().focusOutEvent(e)

    def event(self, e) -> bool:
        # Cmd+D et Cmd+0 sont aussi des raccourcis globaux de la fenêtre (favoris, taille par défaut) : sur la vue, ils
        # sont pris ici (sinon « raccourci ambigu » et rien ne se passe)
        if e.type() == QEvent.Type.ShortcutOverride and e.modifiers() == Qt.KeyboardModifier.ControlModifier \
                and e.key() in (Qt.Key.Key_D, Qt.Key.Key_0):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        self._track_alt(e)
        if e.modifiers() == Qt.KeyboardModifier.ControlModifier and e.key() in (Qt.Key.Key_D, Qt.Key.Key_0):
            self.duplicate_requested.emit() if e.key() == Qt.Key.Key_D else self.fit()
            return
        if e.key() == Qt.Key.Key_Escape and (self._rot is not None or self._hs is not None or self._shape is not None):
            self._cancel_rotation()
            self._cancel_shape()
            return
        if self._shape is not None and e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            if self._shape["kind"] in ("polygon", "star"):
                self.shape_count = min(SIDES[1], max(SIDES[0], self.shape_count + (1 if e.key() == Qt.Key.Key_Up else -1)))
                self.shape_count_changed.emit(self.shape_count)
                self._shape_update()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.isAutoRepeat() \
                and not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            self.confirm_requested.emit()
            return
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
        cloth = self.doc.settings.cloth if self.doc is not None else None
        # tissu choisi dans les réglages du modèle, sinon papier tiède : les fils restent lisibles
        p.fillRect(hoop, QColor.fromRgb(cloth) if cloth is not None else tk.mix(t.paper, t.warning_soft, 0.4))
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
        if self.show_density:
            self._paint_density(p)
        if self.tool == "nodes" and self.node_editor is not None and hasattr(self.node_editor, "paint"):
            self.node_editor.paint(self, p, rect)
        self._paint_handles(p)
        if self._rot is not None or (self._pivot is not None and self.tool == "rotate"):
            self._paint_rotation(p)
        if self.tool == "measure":
            self._paint_measure(p)
        if self._shape is not None:
            pen = QPen(tk.qcolor(self.tokens().accent), 1.5)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(self._shape_path())

    @staticmethod
    def _tag(p: QPainter, txt: str, at: QPoint, fill: QColor, fg: QColor) -> None:
        """Étiquette à taille d'écran centrée sur `at` (le peintre est déjà en coordonnées écran)."""
        r = p.fontMetrics().boundingRect(txt).adjusted(-6, -3, 6, 3)
        r.moveCenter(at)
        p.fillRect(r, fill)
        p.setPen(fg)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)

    def _paint_measure(self, p: QPainter) -> None:
        t = self.tokens()
        blue, pink, bg = tk.qcolor(BLUE), tk.qcolor(PINK), tk.alpha(t.right_b, 0.92)
        p.save()
        if self._measure is not None:
            a, b = self._measure
            for color, segs in ((blue, [(a, b)]), (pink, self._snap[1])):
                pen = QPen(color, 1.5)
                pen.setCosmetic(True)
                p.setPen(pen)
                for s0, s1 in segs:
                    p.drawLine(s0, s1)
            p.resetTransform()                              # texte à taille d'écran
            pa, pb = self.mapFromScene(a), self.mapFromScene(b)
            p.setPen(QPen(blue, 1.5))
            p.setBrush(blue)
            for pt in (pa, pb):
                p.drawEllipse(pt, 4, 4)
            self._tag(p, self.measure_text(), QPoint((pa.x() + pb.x()) // 2, (pa.y() + pb.y()) // 2 - 14), bg, tk.qcolor(t.text))
            if self._snap[0]:
                self._tag(p, tr("point d'ancrage") if self._snap[0] == "anchor" else tr("alignement"), pb + QPoint(0, 18),
                          pink, tk.qcolor(tk.ON_COLOR))
        else:
            p.resetTransform()
        if self._hover is not None:
            self._tag(p, self._hover_label(self._hover[0]), self._hover[1] + QPoint(0, 22), bg, tk.qcolor(t.text))
        p.restore()

    def _paint_rotation(self, p: QPainter) -> None:
        """Repère du pivot, trait vers le curseur et angle courant, à taille d'écran."""
        t, r = self.tokens(), self._rot
        p.save()
        p.resetTransform()
        c = self.mapFromScene(r["pivot"] if r else self._pivot)
        p.setPen(QPen(tk.qcolor(t.accent), 1.5))
        if r:
            p.drawLine(c, self.mapFromScene(r["cur"]))
        p.drawEllipse(c, 5, 5)
        p.drawLine(c.x() - 8, c.y(), c.x() + 8, c.y())
        p.drawLine(c.x(), c.y() - 8, c.x(), c.y() + 8)
        txt = tr("Rotation : {n}°", n=r["angle"]) if r else tr("Pivot")
        box = p.fontMetrics().boundingRect(txt).adjusted(-6, -3, 6, 3)
        box.moveCenter(QPoint(c.x(), c.y() - 22 - box.height() // 2))
        p.fillRect(box, tk.alpha(t.right_b, 0.92))
        p.setPen(tk.qcolor(t.text))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, txt)
        p.restore()
