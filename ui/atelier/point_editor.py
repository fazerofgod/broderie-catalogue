"""Édition des points (outil « nodes ») : poignées sur les points cousus de l'objet sélectionné, déplacement, lasso,
flèches, suppression, insertion, annulation. Branché sur `AtelierView.node_editor` ; logique pure : core/atelier/edit.py."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPen

from core.atelier import edit
from core.atelier.document import StitchObject
from core.i18n import tr
from ui import dialogs
from ui.atelier.items import StitchItem
from ui.theme import tokens as tk

HANDLE_PX = 7                   # côté d'une poignée, en pixels
HIT_PX = 7                      # rayon de capture, en pixels
MIN_SCALE = 0.25                # en dessous (px par 0,1 mm), seules les poignées sélectionnées sont dessinées
MAX_DRAWN = 4000
DRAG_PX = 3                     # déplacement minimal avant de modifier quoi que ce soit
NUDGE, NUDGE_BIG = 1.0, 10.0    # 0,1 mm ; 1 mm avec Maj


class PointEditor:
    def __init__(self, page) -> None:
        self.page = page
        self.sel: set[int] = set()                  # indices dans obj.pattern.stitches
        self.mode: str | None = None                # "drag" | "lasso"
        self._cache: tuple | None = None            # (clé, indices, positions scène, matrice, rang par indice)
        self._owner: tuple | None = None
        self._stacks: dict[int, tuple[StitchObject, list]] = {}
        self._last: StitchObject | None = None
        self._start = self._cur = QPointF()
        self._base: set[int] = set()
        self._orig: dict[int, tuple[float, float]] = {}
        self._snap: tuple | None = None
        self._started = False

    # --- cible et positions ---------------------------------------------------------------------------
    def target(self) -> StitchObject | None:
        sel = self.page.selected()
        o = sel[0] if len(sel) == 1 else None
        return o if o is not None and o.visible and not o.locked else None

    def reset(self) -> None:
        self.sel.clear()
        self.mode, self._cache = None, None

    def _points(self, obj: StitchObject) -> tuple:
        key = (id(obj), id(obj.pattern), len(obj.pattern.stitches), obj.dx, obj.dy, obj.angle, obj.mirror_x, obj.mirror_y)
        if self._owner != key[:2]:
            self.sel.clear()
            self._owner = key[:2]
        if self._cache is None or self._cache[0] != key:
            idx, m = edit.stitch_indices(obj.pattern), edit.affine(obj)
            pts = [edit.apply(m, *obj.pattern.stitches[i][:2]) for i in idx]
            self._cache = (key, idx, pts, m, {i: k for k, i in enumerate(idx)})
        return self._cache

    def _hit(self, obj: StitchObject, pos: QPointF, radius: float) -> int | None:
        _k, idx, pts, _m, _r = self._points(obj)
        best, bd = None, radius * radius
        for i, (x, y) in zip(idx, pts):
            d = (x - pos.x()) ** 2 + (y - pos.y()) ** 2
            if d <= bd:
                best, bd = i, d
        return best

    # --- modifications ----------------------------------------------------------------------------------
    def _begin(self, view, obj: StitchObject, snap: tuple | None = None) -> bool:
        """Prépare une modification : confirmation si l'objet a une source, instantané pour Cmd+Z, objet « détaché »."""
        snap = snap or edit.snapshot(obj)
        if obj.source is not None and not dialogs.confirm(
                view, tr("Modifier les points"),
                tr("« {name} » deviendra un simple fichier de points : Convert ne sera plus disponible et la mise à l'échelle sera limitée à ±20 %.",
                   name=obj.name),
                tr("Annuler la modification (Cmd+Z) rend la source."), tr("Modifier les points")):
            return False
        edit.push(self._stacks.setdefault(id(obj), (obj, []))[1], snap)
        edit.detach(obj)
        self._last = obj
        return True

    def _commit(self, obj: StitchObject) -> None:
        self._cache = None
        self.page.touch(obj)
        self.page.view.viewport().update()

    def undo(self) -> bool:
        obj = self.target() or self._last
        entry = self._stacks.get(id(obj)) if obj is not None else None
        if entry is None or not entry[1] or not any(o is obj for o in self.page.doc.page.objects):
            return False
        edit.restore(obj, entry[1].pop())
        self.sel.clear()
        self._commit(obj)
        return True

    def nudge(self, view, obj: StitchObject, dx: float, dy: float) -> None:
        if self.sel and self._begin(view, obj):
            edit.move_global(obj, self.sel, dx, dy)
            self._commit(obj)

    def delete_selected(self, view, obj: StitchObject) -> None:
        if self.sel and len(self.sel) < len(edit.stitch_indices(obj.pattern)) and self._begin(view, obj):
            edit.delete(obj.pattern, self.sel)
            self.sel.clear()
            self._commit(obj)

    # --- événements (appelés par AtelierView quand l'outil « nodes » est actif) -------------------------------
    def press(self, view, e) -> bool:
        obj = self.target()
        if obj is None or e.button() != Qt.MouseButton.LeftButton:
            return False
        view.setFocus()
        pos, shift = view.mapToScene(e.position().toPoint()), bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        h = self._hit(obj, pos, HIT_PX / view.scale_px)
        if h is not None:
            if shift:
                self.sel ^= {h}
            elif h not in self.sel:
                self.sel = {h}
            if h in self.sel:
                st = obj.pattern.stitches
                self.mode, self._start, self._started = "drag", pos, False
                self._orig, self._snap = {i: (st[i][0], st[i][1]) for i in self.sel}, edit.snapshot(obj)
            view.viewport().update()
            return True
        item = view.itemAt(e.position().toPoint())
        if isinstance(item, StitchItem) and item.obj is not obj:
            return False                                    # clic sur un autre objet : la sélection change
        self.mode, self._start, self._cur = "lasso", pos, pos
        self._base = set(self.sel) if shift else set()
        self.sel = set(self._base)
        view.viewport().update()
        return True

    def move(self, view, e) -> None:
        obj = self.target()
        if obj is None or self.mode is None:
            return
        pos = view.mapToScene(e.position().toPoint())
        if self.mode == "lasso":
            self._cur = pos
            view.viewport().update()
            return
        d = pos - self._start
        if not self._started:
            if (abs(d.x()) + abs(d.y())) * view.scale_px < DRAG_PX:
                return
            if not self._begin(view, obj, self._snap):
                self.mode = None
                return
            self._started = True
        ldx, ldy = edit.local_delta(obj, d.x(), d.y())
        st = obj.pattern.stitches
        for i, (x, y) in self._orig.items():
            st[i][0], st[i][1] = x + ldx, y + ldy
        if self._cache is not None:                         # positions en scène des points déplacés, sans tout recalculer
            _k, _idx, pts, m, rank = self._cache
            for i in self._orig:
                pts[rank[i]] = edit.apply(m, st[i][0], st[i][1])
        it = view.item_for(obj)
        if it is not None:
            it.refresh()
        view.viewport().update()

    def release(self, view, e) -> None:
        obj, mode, self.mode = self.target(), self.mode, None
        if obj is None:
            return
        if mode == "drag" and self._started:
            self._commit(obj)
        elif mode == "lasso":
            r = QRectF(self._start, self._cur).normalized()
            _k, idx, pts, _m, _r = self._points(obj)
            self.sel = self._base | {i for i, (x, y) in zip(idx, pts) if r.contains(x, y)}
            view.viewport().update()

    def double_click(self, view, e) -> bool:
        """Insère un point sur le segment cousu sous le curseur."""
        obj = self.target()
        if obj is None:
            return False
        lx, ly = edit.to_local(obj, *self._scene_xy(view, e))
        seg = edit.nearest_segment(obj.pattern, lx, ly, HIT_PX / view.scale_px)
        if seg is None or not self._begin(view, obj):
            return seg is not None
        self.sel = {edit.insert(obj.pattern, *seg)}
        self._commit(obj)
        return True

    @staticmethod
    def _scene_xy(view, e) -> tuple[float, float]:
        p = view.mapToScene(e.position().toPoint())
        return p.x(), p.y()

    def key(self, view, e) -> bool:
        k = e.key()
        if k == Qt.Key.Key_Escape:
            view.set_tool("select")
            return True
        obj = self.target()
        if obj is None:
            return False
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected(view, obj)         # sans point sélectionné : rien (l'objet n'est jamais supprimé ici)
            return True
        step = NUDGE_BIG if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else NUDGE
        d = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}.get(k)
        if d is None:
            return False
        self.nudge(view, obj, *d)
        return True

    # --- dessin -------------------------------------------------------------------------------------------
    def paint(self, view, p, rect) -> None:
        obj = self.target()
        if obj is None:
            return
        t = view.tokens()
        _k, idx, pts, _m, _r = self._points(obj)
        dense = view.scale_px < MIN_SCALE
        accent = tk.qcolor(t.accent)
        p.save()
        p.resetTransform()                                  # poignées à taille d'écran
        h = HANDLE_PX / 2
        pen = QPen(accent, 1.5)
        p.setPen(pen)
        drawn = 0
        for i, (x, y) in zip(idx, pts):
            chosen = i in self.sel
            if (dense and not chosen) or not rect.contains(x, y):
                continue
            if drawn >= MAX_DRAWN:
                break
            drawn += 1
            c = view.mapFromScene(QPointF(x, y))
            p.setBrush(accent if chosen else tk.qcolor(t.paper))
            p.drawRect(QRectF(c.x() - h, c.y() - h, HANDLE_PX, HANDLE_PX))
        if self.mode == "lasso":
            a, b = view.mapFromScene(self._start), view.mapFromScene(self._cur)
            p.setPen(QPen(accent, 1, Qt.PenStyle.DashLine))
            p.setBrush(tk.alpha(t.accent, 0.12))
            p.drawRect(QRectF(QPointF(a), QPointF(b)).normalized())
        p.restore()
