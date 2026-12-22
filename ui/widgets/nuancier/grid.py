"""Vue « grille » du nuancier : vignettes carrées sur le modèle de la liste, en-têtes de teinte pleine largeur.
Les helpers de peinture (pastille, pilule « ×n », état d'animation) sont partagés avec la liste du tiroir."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from ui.theme.tokens import RADIUS_L
from ui.theme import tokens as tk
from ui.widgets.hover_fx import LIFT, HoverFx, paint_shadow
from ui.widgets.nuancier.swatch import texture

ROW = Qt.ItemDataRole.UserRole + 1          # ("h", clé, libellé, nombre) ou ("c", code)
TILE = QSize(112, 132)                      # cellule 120 × 140 (espacement 8)
TILE_SW = 104
GAP = 8
HEAD_H, HEAD_TOP = 40, 16                   # en-tête de groupe : 16 px au-dessus sauf le premier
RADIUS = RADIUS_L
TEXTURE_OPACITY = 0.35


class Fx:
    """Retouches transitoires lues par les délégués : badge (quantité affichée, échelle), fond flash (0 → 1)."""

    def __init__(self) -> None:
        self.badge: dict[str, tuple[int, float]] = {}
        self.flash: dict[str, float] = {}


def header_size(index, width: int) -> QSize:
    return QSize(max(0, width), HEAD_H + (HEAD_TOP if index.row() else 0))


def paint_header(p: QPainter, option, index, t: tk.Tokens, label: str) -> None:
    r = QRectF(option.rect).adjusted(0, HEAD_TOP if index.row() else 0, 0, 0)
    f = QFont(option.font)
    f.setPointSizeF(11)
    f.setWeight(QFont.Weight.DemiBold)
    p.setFont(f)
    p.setPen(tk.qcolor(t.text2))
    p.drawText(r.adjusted(8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)


def paint_swatch(p: QPainter, rect: QRectF, hex_: str, textured: bool, t: tk.Tokens, radius: float) -> None:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, tk.qcolor(hex_))
    tex = texture()
    if textured and not tex.isNull():
        p.save()
        p.setClipPath(path)
        p.setOpacity(TEXTURE_OPACITY)
        p.drawTiledPixmap(rect.toRect(), tex)
        p.restore()
    p.setPen(QPen(tk.alpha(t.text2, 0.45), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


def paint_pill(p: QPainter, box: QRectF, txt: str, t: tk.Tokens, scale: float = 1.0) -> None:
    """Pilule accent « ×n » ; `scale` autour de son centre (apparition, disparition)."""
    if scale <= 0:
        return
    p.save()
    c = box.center()
    p.translate(c)
    p.scale(scale, scale)
    p.translate(-c)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tk.qcolor(t.accent))
    p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
    p.setPen(tk.qcolor(t.right_b))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, txt)
    p.restore()


def badge_state(fx: Fx, model, code: str) -> tuple[int, float]:
    """(quantité, échelle) du badge : l'état transitoire prime sur le stock réel."""
    return fx.badge.get(code, (model.qty.get(code, 0), 1.0))


class GridView(QListView):
    """Même modèle que la liste ; mise en page par flux (en-têtes pleine largeur, vignettes 112 × 132)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("NuancierGrid")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setSpacing(GAP)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QListView.SelectionMode.SingleSelection)


class GridDelegate(QStyledItemDelegate):
    def __init__(self, view: QListView, fx: Fx) -> None:
        super().__init__(view)
        self.view, self.fx = view, fx
        self.t = tk.JOUR
        self.textured = True
        self.hover = HoverFx(view)

    def sizeHint(self, option, index) -> QSize:
        if index.data(ROW)[0] == "h":
            return header_size(index, self.view.viewport().width())
        return TILE

    def swatch_rect(self, r: QRectF) -> QRectF:
        return QRectF(r.left() + 4, r.top() + 4, TILE_SW, TILE_SW)

    def paint(self, p: QPainter, option, index) -> None:
        row, t = index.data(ROW), self.t
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if row[0] == "h":
            paint_header(p, option, index, t, f"{row[2]} · {row[3]}")
            p.restore()
            return
        model, code = index.model(), row[1]
        c = model.colors[code]
        r = QRectF(option.rect)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        hp = self.hover.p(index.row())
        paint_shadow(p, r.translated(0, -LIFT * hp), RADIUS, t, hp)
        p.translate(0, -LIFT * hp)
        fl = self.fx.flash.get(code)
        if fl is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.mix(t.success_soft, t.left_a, fl))
            p.drawRoundedRect(r, RADIUS, RADIUS)
        if sel or hp > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(t.soft) if sel else tk.mix(t.left_a, t.hover, hp))
            p.drawRoundedRect(r, RADIUS, RADIUS)
        sw = self.swatch_rect(r)
        paint_swatch(p, sw, c["hex"], self.textured, t, 12)
        if sel:
            p.setPen(QPen(tk.qcolor(t.accent), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(sw.adjusted(-4, -4, 4, 4), 16, 16)
        qty, scale = badge_state(self.fx, model, code)
        if qty:
            f = QFont(option.font)
            f.setBold(True)
            f.setPointSizeF(max(8.0, f.pointSizeF() - 1))
            p.setFont(f)
            txt = f"×{qty}"
            w = p.fontMetrics().horizontalAdvance(txt) + 12
            paint_pill(p, QRectF(sw.right() - 6 - w, sw.top() + 6, w, 18), txt, t, scale)
        f = QFont(option.font)
        f.setBold(True)
        f.setPointSizeF(12)
        p.setFont(f)
        p.setPen(tk.qcolor(t.accent if sel else t.text))
        p.drawText(QRectF(r.left(), sw.bottom() + 4, r.width(), r.bottom() - sw.bottom() - 4),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, code)
        p.restore()
