"""Aperçu cliquable d'un motif par parties colorées (survol = surbrillance + infobulle, clic = sélection).

La fenêtre ne connaît que `core.color_parts` : le rendu (`render_parts`) et le repérage (`part_at`) y sont
déjà faits ; ici on ne fait que passer des pixels du widget aux millimètres du dessin AFFICHÉ (tourné).
"""
from __future__ import annotations

from typing import Callable

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from core.i18n import tr
from core import color_parts as cp
from core.formats.design import Design
from core.rotate import normalize_turns, rotate_design
from ui import style
from ui.theme import tokens as tk
from ui.widgets import tooltip

RENDER_PX = 640                    # côté du rendu (le widget le met à l'échelle)
PADDING_PX = 6                     # marge de core.preview.renderer.render_design (padding par défaut)
HIT_PX = 5.0                       # tolérance de clic, en pixels du widget


def tokens_for(_widget: QWidget | None = None) -> tk.Tokens:
    """Jetons du thème actif, déduits de la palette de l'application (les dialogues n'ont pas de contrôleur ;
    la palette d'un widget stylé par QSS n'est pas fiable)."""
    return tk.for_palette(QApplication.palette())


def hex_rgb(rgb: int) -> str:
    return f"#{rgb & 0xFFFFFF:06X}"


def to_qimage(img: Image.Image) -> QImage:
    img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qi = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888)
    return qi.copy()               # détaché du tampon Python


class ModelView(QWidget):
    """Motif tourné, dans ses couleurs courantes, sur « papier » clair (fils lisibles en jour comme en nuit)."""

    hovered = Signal(object)       # index de bloc survolé ou None
    clicked = Signal(object)       # index de bloc cliqué ou None (clic dans le vide)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(300, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.design: Design | None = None
        self.rotation = 0
        self.image: QImage | None = None
        self.tip: Callable[[int], str] | None = None
        self.hover: int | None = None
        self._origin = (0.0, 0.0)          # coin haut-gauche des bornes du dessin tourné (0,1 mm)
        self._scale = 1.0                  # pixels de l'image par 0,1 mm
        self._cache: dict[tuple, tuple[QImage, tuple[float, float], float]] = {}
        style.name(self, tr("Aperçu du motif par parties colorées"),
                   tr("Survolez une partie pour la repérer, cliquez pour la sélectionner"))

    # --- contenu ---------------------------------------------------------------------------------
    def set_design(self, design: Design | None) -> None:
        self.design = design
        self._cache.clear()
        self.hover = None
        self.image = None
        self.update()

    def show_scene(self, colors: dict[int, int], rotation: int, highlight: int | None) -> None:
        """Rend (ou reprend du cache) le motif ; `highlight` : bloc mis en avant."""
        d = self.design
        self.rotation = normalize_turns(rotation)
        if d is None or d.bounds is None:
            self.image = None
            self.update()
            return
        key = (id(d), self.rotation, tuple(sorted(colors.items())), highlight)
        hit = self._cache.get(key)
        if hit is None:
            img = cp.render_parts(d, colors, RENDER_PX, self.rotation, highlight)
            if img is None:
                self.image = None
                self.update()
                return
            rb = rotate_design(d, self.rotation).bounds if self.rotation else d.bounds
            hit = (to_qimage(img), (rb[0], rb[1]), self._px_per_unit(rb, img))
            if len(self._cache) >= 24:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = hit
        self.image, self._origin, self._scale = hit
        self.update()

    @staticmethod
    def _px_per_unit(bounds, img: Image.Image) -> float:
        w = max(bounds[2] - bounds[0], 1.0)
        h = max(bounds[3] - bounds[1], 1.0)
        inner_w, inner_h = img.width - 2 * PADDING_PX, img.height - 2 * PADDING_PX
        return min(inner_w / w, inner_h / h) if inner_w > 0 and inner_h > 0 else 1.0

    def sizeHint(self) -> QSize:
        return QSize(460, 380)

    # --- géométrie ---------------------------------------------------------------------------------
    def target_rect(self) -> QRectF:
        """Rectangle où l'image est dessinée (centrée, proportions conservées)."""
        if self.image is None:
            return QRectF()
        avail = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        k = min(avail.width() / self.image.width(), avail.height() / self.image.height())
        w, h = self.image.width() * k, self.image.height() * k
        return QRectF(avail.center().x() - w / 2, avail.center().y() - h / 2, w, h)

    def part_at_pos(self, pos: QPointF) -> int | None:
        d, tgt = self.design, self.target_rect()
        if d is None or self.image is None or tgt.isEmpty() or not tgt.contains(pos):
            return None
        k = self.image.width() / tgt.width()                  # pixels de l'image par pixel du widget
        ix, iy = (pos.x() - tgt.x()) * k, (pos.y() - tgt.y()) * k
        ux = self._origin[0] + (ix - PADDING_PX) / self._scale        # 0,1 mm, repère du dessin tourné
        uy = self._origin[1] + (iy - PADDING_PX) / self._scale
        tol_mm = max(0.8, HIT_PX * k / self._scale / 10.0)
        return cp.part_at(d, ux / 10.0, uy / 10.0, tol_mm, self.rotation)

    def pos_of_part(self, index: int) -> QPointF | None:
        """Un point cousu du bloc (au milieu de sa suite de points), en coordonnées du widget : sert aux tests et
        à l'accessibilité (un centre de boîte peut tomber dans un vide) ; None si indéterminé."""
        d, tgt = self.design, self.target_rect()
        if d is None or self.image is None or tgt.isEmpty() or not 0 <= index < len(d.blocks):
            return None
        pts = [pt for run in d.blocks[index].runs for pt in run]
        if not pts:
            return None
        cx, cy = pts[len(pts) // 2]
        q = self.rotation
        if q and d.bounds:
            from core.rotate import rotate_point
            b = d.bounds
            cx, cy = rotate_point(cx, cy, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, q)
        k = tgt.width() / self.image.width()
        return QPointF(tgt.x() + (PADDING_PX + (cx - self._origin[0]) * self._scale) * k,
                       tgt.y() + (PADDING_PX + (cy - self._origin[1]) * self._scale) * k)

    # --- souris ------------------------------------------------------------------------------------
    def mouseMoveEvent(self, e) -> None:
        idx = self.part_at_pos(e.position())
        if idx != self.hover:
            self.hover = idx
            self.setCursor(Qt.CursorShape.PointingHandCursor if idx is not None else Qt.CursorShape.ArrowCursor)
            self.hovered.emit(idx)
        if idx is not None and self.tip is not None:
            tooltip.show_text(e.globalPosition().toPoint(), self.tip(idx), self)
        else:
            tooltip.hide_text()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:
        if self.hover is not None:
            self.hover = None
            self.hovered.emit(None)
        tooltip.hide_text()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.part_at_pos(e.position()))
        super().mouseReleaseEvent(e)

    # --- dessin ------------------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:
        t = tokens_for(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.paper))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        if self.image is None:
            p.setPen(tk.qcolor(t.paper_text))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       tr("Aperçu indisponible") if self.design is not None else "")
        else:
            p.drawImage(self.target_rect(), self.image)
        p.end()


def paint_row_state(p: QPainter, r: QRectF, t_, selected: bool, hovered: bool) -> None:
    """Fond de ligne : survol discret ; sélection = fond accentué, contour et liseré d'accent (bien visible)."""
    if not (selected or hovered):
        return
    box = r.adjusted(2, 2, -2, -2)
    p.setPen(tk.qcolor(t_.accent) if selected else Qt.PenStyle.NoPen)
    p.setBrush(tk.qcolor(t_.soft if selected else t_.hover))
    p.drawRoundedRect(box, 8, 8)
    if selected:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t_.accent))
        p.drawRoundedRect(QRectF(box.x() + 3, box.y() + 7, 3, box.height() - 14), 1.5, 1.5)


def paint_swatch(p: QPainter, rect: QRectF, rgb: int | None, t_) -> None:
    """Pastille de couleur : bord net (contraste sur fond clair ou foncé) ; vide = cercle pointillé."""
    if rgb is None:
        p.setPen(QPen(tk.qcolor(t_.control_border), 1, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)
        return
    p.setPen(tk.qcolor(t_.control_border))
    p.setBrush(tk.qcolor(hex_rgb(rgb)))
    p.drawEllipse(rect)
