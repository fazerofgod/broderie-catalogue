"""Grille des motifs : QListView virtualisé + modèle paginé (fetchMore) + delegate dessiné."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace

from PySide6.QtCore import (QAbstractListModel, QEasingCurve, QEvent, QMimeData, QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QFont, QFontMetrics, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from core.i18n import tr, trn
from core.models import Motif
from core.repos import MotifRepo
from ui import anim, style
from ui.state import CatalogueState, QueryResult, ZOOM_MAX, ZOOM_MIN
from ui.theme import icons, tokens as tk
from ui.theme.apply import FS_SMALL
from ui.thumbs import ThumbLoader
from ui.widgets.alert_bubble import AlertBubble
from ui.widgets.hover_fx import LIFT, paint_shadow
from ui.widgets import motif_drag, tooltip
from ui.widgets.cards import inf_text, no_exp_text, dims_text, paint_badges, sizes_text, unit_formats

MotifRole = Qt.ItemDataRole.UserRole + 1
TEXT_H = 54                             # corps de la carte : padding haut 8 + titre 18 + 4 + ligne 16 + padding bas 8
CARD_PAD, MARGIN = 8, 8                 # padding de la carte ; marge de la cellule (gap 16 entre cartes, ombre dedans)
PAD = CARD_PAD + MARGIN                 # cellule = vignette + 2 × PAD
CARD_R = 14                             # rayon de la carte
RADIUS = 10                             # rayon de la vignette (papier)
BTN, HEART, GLYPH, CORNER = 24, 30, 16, 8   # pastille d'alerte, bouton cœur rond, pictogramme, retrait du coin
POP_MS = 180                            # animation « pop » du cœur (échelle 1 → 1,28 → 1)
STAMP_MS = 250                          # tampon (check / erreur) à la fin d'une conversion
FADE_MS = 120                           # fondu d'apparition d'une vignette fraîchement rendue
SETTLE_MS = 100                         # silence de défilement / zoom avant de demander les rendus
PREFETCH_MS = 160                       # puis préchargement de la zone voisine
SLOW_PX_S = 900.0                       # en dessous, le défilement est « lent » : on charge sans attendre l'arrêt
SLOW_EVERY_MS = 300
CONVERT_QUEUED, CONVERT_RUNNING, CONVERT_DONE, CONVERT_ERROR = "queued", "converting", "done", "error"


def tip_add() -> str:
    return tr("Ajouter aux favoris")


def tip_remove() -> str:
    return tr("Retirer des favoris")


def heart_tip(m: Motif) -> str:
    return tip_remove() if m.favorite else tip_add()


@dataclass
class TileConvert:
    """État d'affichage TEMPORAIRE d'une vignette pendant « Convertir en EXP » (jamais persisté)."""
    kind: str                    # CONVERT_QUEUED | CONVERT_RUNNING | CONVERT_DONE | CONVERT_ERROR
    fraction: float = 0.0        # avancement de CE modèle (0 à 1)
    tip: str = ""                # raison d'un échec / d'un modèle ignoré (infobulle)
    stamp: float = 1.0           # progression du tampon (0 à 1, avec dépassement) ; 1 = posé


class MotifModel(QAbstractListModel):
    def __init__(self, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._state = state
        self.rows: list[Motif] = []
        self.keep = False
        state.reset.connect(self._reset)
        state.appended.connect(self._append)
        sig = getattr(state, "orientation_changed", None)
        if sig is not None:
            sig.connect(self.refresh_turns)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        m = self.rows[index.row()]
        if role == MotifRole:
            return m
        if role == Qt.ItemDataRole.DisplayRole:
            return m.title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            extra = tr(", favori") if m.favorite else ""
            exp = "" if m.unit_has_exp else tr(", à convertir")
            alert = trn(len(m.alerts), ", {n} alerte", ", {n} alertes") if m.alerts else ""
            fmts = " ".join(f.upper() for f in unit_formats(m))
            inf = f", {inf_text()[m.inf_status].lower()}" if m.inf_status in inf_text() else ""
            sz = f", {sizes_text(m).replace(' · ', ', ')}" if m.n_sizes > 1 else ""
            note = tr(", avec une note") if m.notes.strip() else ""
            return f"{m.title}, {fmts}, {dims_text(m)}{sz}{exp}{inf}{alert}{note}{extra}".replace(", ,", ",")
        if role == Qt.ItemDataRole.ToolTipRole:
            lines = [m.title, " · ".join(x for x in (dims_text(m), ", ".join(
                f.upper() for f in unit_formats(m))) if x)]
            if m.n_sizes > 1:
                lines.append(sizes_text(m))
            if not m.unit_has_exp:
                lines.append(tr("{label} : non envoyable vers la clé", label=no_exp_text()))
            if m.inf_status in inf_text():
                lines.append(inf_text()[m.inf_status])
            if m.notes.strip():
                n = " ".join(m.notes.split())
                lines.append(tr("Note : {text}", text=n if len(n) <= 120 else n[:119] + "…"))
            return "\n".join(lines)
        return None

    def flags(self, index):
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled \
            if index.isValid() else Qt.ItemFlag.NoItemFlags

    def canFetchMore(self, parent=QModelIndex()) -> bool:
        return not parent.isValid() and self._state.can_fetch_more

    def fetchMore(self, parent=QModelIndex()) -> None:
        self._state.fetch_more()

    def patch_notes(self, motif_id: int, notes: str) -> None:
        """Note enregistrée depuis Propriétés : la carte (bulle, info-bulle) suit sans recharger la grille."""
        for i, m in enumerate(self.rows):
            if m.id == motif_id and m.notes != notes:
                self.rows[i] = replace(m, notes=notes)
                ix = self.index(i)
                self.dataChanged.emit(ix, ix)

    def _reset(self, res: QueryResult) -> None:
        self.keep = res.keep
        self.beginResetModel()
        self.rows = list(res.motifs)
        self.endResetModel()

    def _append(self, res: QueryResult) -> None:
        if not res.motifs:
            return
        first = len(self.rows)
        self.beginInsertRows(QModelIndex(), first, first + len(res.motifs) - 1)
        self.rows.extend(res.motifs)
        self.endInsertRows()

    def motif_at(self, row: int) -> Motif | None:
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def refresh_turns(self, ids) -> list[int]:
        """Orientation changée pour ces cartes : relit les quarts de tour des lignes concernées (une requête) et
        émet dataChanged pour elles seules ; sélection et défilement ne bougent pas. Renvoie les lignes mises à jour."""
        only = {int(i) for i in ids}
        db = getattr(getattr(self._state, "_ctx", None), "db", None)
        if not only or not self.rows or db is None:
            return []
        try:
            new = MotifRepo(db).with_turns(self.rows, only)
        except Exception:  # noqa: BLE001 - base fermée : l'affichage reste tel quel
            return []
        rows = [i for i, (a, b) in enumerate(zip(self.rows, new)) if a is not b]
        for i in rows:
            self.rows[i] = new[i]
            idx = self.index(i)
            self.dataChanged.emit(idx, idx)
        return rows

    def row_of(self, motif_id: int) -> int:
        for i, m in enumerate(self.rows):
            if m.id == motif_id:
                return i
        return -1


class MotifDelegate(QStyledItemDelegate):
    def __init__(self, loader: ThumbLoader, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._loader = loader
        self._state = state
        self._icons: dict[tuple, object] = {}
        self.tokens: tk.Tokens = tk.JOUR
        self.cell_w = 0
        self.hover: dict[int, float] = {}        # id -> intensité du survol (0 à 1)
        self.pop: dict[int, float] = {}          # id -> progression de l'animation « pop » du cœur (0 à 1)
        self.heart_hot: int | None = None        # motif dont la souris est sur le cœur (contour rouge)
        self.convert: dict[int, TileConvert] = {}    # id d'unité -> état de conversion (affichage seulement)
        self.autotag_unit: int | None = None     # unité en cours d'analyse (tags automatiques)
        self.spin = 0.0                          # angle du spinner (degrés), commun à toutes les vignettes
        self.fade: dict[int, float] = {}         # id -> opacité de la vignette qui apparaît (0 à 1)
        self.placeholders: set[int] = set()      # ids peints en placeholder (le fondu ne vaut que pour eux)
        self.on_miss = None                      # rappel : une vignette manquante vient d'être peinte

    def set_tokens(self, t: tk.Tokens) -> None:
        self.tokens = t
        self._icons.clear()

    def tile(self) -> int:
        return self._state.tile_size

    def sizeHint(self, option, index) -> QSize:
        t = self.tile()
        w = self.cell_w or t + 2 * PAD
        return QSize(w, round((w - 2 * PAD) * 3 / 4) + TEXT_H + 2 * PAD)

    # --- géométrie des pastilles (partagée avec la grille pour les clics et les infobulles) -----------------
    def card_rect(self, cell: QRect) -> QRect:
        """Carte : toute la cellule moins la marge (gap 16 entre cartes)."""
        return cell.adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)

    def paper_rect(self, cell: QRect) -> QRect:
        """Vignette 4:3 dans le padding de la carte."""
        w = cell.width() - 2 * PAD
        return QRect(cell.left() + PAD, cell.top() + PAD, w, round(w * 3 / 4))

    def heart_rect(self, cell: QRect) -> QRect:
        """Coin haut droit de la vignette."""
        paper = self.paper_rect(cell)
        return QRect(paper.right() - HEART - CORNER + 1, paper.top() + CORNER, HEART, HEART)

    def note_rect(self, cell: QRect) -> QRect:
        """Coin bas gauche de la vignette (haut : alerte et cœur ; bas droit : fichier illisible)."""
        paper = self.paper_rect(cell)
        return QRect(paper.left() + CORNER, paper.bottom() - CORNER - HEART + 1, HEART, HEART)

    def badge_rect(self, cell: QRect) -> QRect:
        """Pastille de résultat (check / erreur) au centre de la vignette."""
        c = self.paper_rect(cell).center()
        r = self.badge_radius()
        return QRect(c.x() - r, c.y() - r, 2 * r, 2 * r)

    def badge_radius(self) -> int:
        return max(14, min(26, self.tile() // 6))

    def thumb_px(self) -> int:
        """Côté (px logiques) de la zone d'image : base du choix de la taille de vignette."""
        side = (self.cell_w or self.tile() + 2 * PAD) - 2 * PAD
        return side - 2 * max(6, side // 18)

    def alert_rect(self, cell: QRect) -> QRect:
        """Coin haut gauche de la vignette."""
        paper = self.paper_rect(cell)
        return QRect(paper.left() + CORNER, paper.top() + CORNER, BTN, BTN)

    def _icon(self, name: str, color: str, size: int):
        key = (name, color, size)
        if key not in self._icons:
            self._icons[key] = icons.pixmap(name, color, size)
        return self._icons[key]

    _dark = False            # papier foncé pour le motif en cours de peinture (fils clairs)

    def _bg(self) -> str:
        return self.tokens.paper_dark if self._dark else self.tokens.paper

    def _ink(self) -> str:
        return tk.ON_COLOR if self._dark else self.tokens.paper_text

    def _sig(self):
        """Teintes des pastilles : « jour » sur papier clair, « nuit » (plus claires) sur papier foncé."""
        return tk.NUIT if self._dark else tk.JOUR

    def paint(self, p: QPainter, option, index) -> None:
        m: Motif | None = index.data(MotifRole)
        if m is None:
            return
        self._dark = bool(getattr(self._loader, "is_light", lambda _i: False)(m.id))
        t = self.tokens
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        focus = bool(option.state & QStyle.StateFlag.State_HasFocus)
        glow = self.hover.get(m.id, 0.0)
        cv = self.convert.get(m.id)
        green = cv is not None and cv.kind in (CONVERT_RUNNING, CONVERT_DONE)
        if green:
            glow = max(glow, 1.0 if cv.kind == CONVERT_RUNNING else 0.0)       # même rapprochement que le survol
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(0, -LIFT * glow)                       # survol : la carte monte de 2 px
        self._paint_card(p, option.rect, selected, focus, glow, t.success_soft if green else None)
        paper = self.paper_rect(option.rect)
        self._paint_paper(p, paper)
        inset = max(6, paper.width() // 18) - round(3 * glow)       # léger rapprochement au survol
        self._paint_thumb(p, m, paper.adjusted(inset, inset, -inset, -inset))
        if cv is not None:
            self._paint_convert(p, cv, paper)
        elif m.id == self.autotag_unit:
            self._paint_autotag(p, paper)
        # titre
        f = QFont(p.font())
        f.setPointSizeF(13.0)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        fm = QFontMetrics(f)
        tx = QRect(paper.left() + 4, paper.bottom() + CARD_PAD, paper.width() - 8, fm.height())   # corps : padding 8 4 0
        p.setPen(tk.qcolor(t.text))
        p.drawText(tx, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(m.title, Qt.TextElideMode.ElideMiddle, tx.width()))
        f.setWeight(QFont.Weight.Normal)
        # formats (et dimensions si la place le permet)
        line = QRect(tx.left(), tx.bottom() + 4, tx.width(), 16)
        used = paint_badges(p, line, m, t)
        f.setPointSizeF(max(11.0, float(FS_SMALL)))
        p.setFont(f)
        fm = QFontMetrics(f)
        dims = dims_text(m)
        if dims and used + 8 + fm.horizontalAdvance(dims) <= line.width():
            p.setPen(tk.qcolor(t.text2))
            p.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, dims)
        # pastilles : cœur (favori plein et rouge en permanence ; contour au survol), alerte, illisible
        self._paint_heart(p, m, self.heart_rect(option.rect), glow)
        if m.alerts:
            self._paint_alert(p, self.alert_rect(option.rect))
        if m.notes.strip():                               # bulle : une note est laissée sur ce motif
            self._paint_note(p, self.note_rect(option.rect))
        if m.parse_error and not m.showable:
            p.drawPixmap(paper.right() - 24, paper.bottom() - 22, self._icon("warning", self._sig().warning, 16))
        p.restore()

    def _paint_round(self, p: QPainter, box: QRect, fill: str, alpha: float = 1.0) -> None:
        """Pastille ronde (fond + ombre légère « card ») posée sur la vignette."""
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.alpha(self.tokens.shadow, 0.14))
        p.drawEllipse(QRectF(box).translated(0, 1))
        p.setBrush(tk.alpha(fill, alpha))
        p.drawEllipse(QRectF(box))

    def _paint_heart(self, p: QPainter, m: Motif, box: QRect, glow: float) -> None:
        if not m.favorite and glow <= 0.01:
            return
        t = self.tokens
        hot = self.heart_hot == m.id
        k = 1 + 0.28 * math.sin(math.pi * self.pop.get(m.id, 0.0))        # « pop » : 1 → 1,28 → 1
        p.save()
        p.translate(box.center())
        p.scale(k, k)
        p.translate(-box.center())
        self._paint_round(p, box, t.surface_raised, 0.85)
        c = box.center()
        r = QRect(c.x() - GLYPH // 2, c.y() - GLYPH // 2, GLYPH, GLYPH)
        full = m.favorite or hot
        p.setOpacity(1.0 if m.favorite else min(1.0, 0.5 + glow))
        p.drawPixmap(r, self._icon("heart-fill" if m.favorite else "heart", t.heart if full else t.text2, GLYPH))
        p.restore()

    def _paint_alert(self, p: QPainter, box: QRect) -> None:
        t = self.tokens
        self._paint_round(p, box, t.surface_raised, 0.85)
        c = box.center()
        p.drawPixmap(c.x() - GLYPH // 2, c.y() - GLYPH // 2, self._icon("alert", t.warning, GLYPH))

    def _paint_note(self, p: QPainter, box: QRect) -> None:
        t = self.tokens
        self._paint_round(p, box, t.surface_raised, 0.85)
        c = box.center()
        p.drawPixmap(c.x() - GLYPH // 2, c.y() - GLYPH // 2, self._icon("note", t.text2, GLYPH))

    def _paint_card(self, p: QPainter, cell: QRect, selected: bool, focus: bool, glow: float,
                    fill: str | None = None) -> None:
        """Carte : ombre card → pop au survol, fond surface_raised, bordure ; sélection = bordure + anneau 2 px à 25 %."""
        t = self.tokens
        card = QRectF(self.card_rect(cell))
        paint_shadow(p, card, CARD_R, t, glow)
        p.setBrush(tk.qcolor(fill or t.surface_raised))
        if selected:
            p.setPen(QPen(tk.alpha(t.selection, 0.25), 2))
            p.drawRoundedRect(card.adjusted(-1, -1, 1, 1), CARD_R + 1, CARD_R + 1)
        p.setPen(QPen(tk.qcolor(t.selection if selected else t.border), 1))
        p.drawRoundedRect(card.adjusted(.5, .5, -.5, -.5), CARD_R, CARD_R)
        if focus:                                   # anneau plein à l'extérieur, décalé de 2 px
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tk.qcolor(t.focus), 2))
            p.drawRoundedRect(card.adjusted(-3, -3, 3, 3), CARD_R + 3, CARD_R + 3)

    def _paint_paper(self, p: QPainter, paper: QRect) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(self._bg()))
        p.drawRoundedRect(QRectF(paper), RADIUS, RADIUS)

    def _paint_thumb(self, p: QPainter, m: Motif, img: QRect) -> None:
        dpr = p.device().devicePixelRatioF() if p.device() else 1.0
        size = self.request_bucket(dpr)
        if not m.showable:
            self._paint_unavailable(p, img, tr("Aperçu indisponible"))
            return
        found, pm = self._loader.peek(m.id, size)
        if not found:
            # les rendus sont demandés par la grille (zone visible, après le défilement) ; ici on ne fait que
            # montrer ce qu'on a : la vignette d'une autre taille (mise à l'échelle) ou le placeholder
            pm = self._loader.best(m.id, size)
            if self.on_miss is not None and not self._loader.is_wanted(m.id, size):
                self.on_miss()
            if pm is None:
                self.placeholders.add(m.id)
                self._paint_placeholder(p, img)
                return
        if pm is None:
            self._paint_unavailable(p, img, tr("Aperçu indisponible"))
            return
        self.placeholders.discard(m.id)                  # une vignette (même d'une autre taille) est déjà visible
        if m.quarter_turns % 4:                          # orientation mémorisée : pivotée à l'affichage seulement
            pm = self._loader.rotated(m.id, pm, m.quarter_turns)
        w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
        k = min(img.width() / w, img.height() / h)
        tw, th = w * k, h * k
        fade = self.fade.get(m.id)
        p.save()
        if fade is not None and fade < 1.0:
            self._paint_placeholder(p, img)               # le placeholder s'efface sous la vignette qui apparaît
            p.setOpacity(max(0.0, fade))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(QRectF(img.left() + (img.width() - tw) / 2, img.top() + (img.height() - th) / 2, tw, th),
                     pm, QRectF(0, 0, pm.width(), pm.height()))
        p.restore()

    def request_bucket(self, dpr: float) -> int:
        """Taille de vignette à demander : stable (indépendante du survol)."""
        return self._loader.bucket_for(self.thumb_px(), dpr)

    def _paint_placeholder(self, p: QPainter, img: QRect) -> None:
        """Forme discrète sur le papier, mêmes dimensions que la vignette attendue."""
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.alpha(self._ink(), 0.09))
        k = img.width() // 4
        p.drawRoundedRect(img.adjusted(k, k, -k, -k), 8, 8)
        p.setBrush(tk.alpha(self._ink(), 0.06))
        d = max(6, img.width() // 12)
        p.drawEllipse(img.center(), d, d)
        p.restore()

    def _paint_ring(self, p: QPainter, paper: QRect, col, dy: int) -> tuple[QPointF, int]:
        """Anneau qui tourne (angle `self.spin`) ; retourne (centre, rayon)."""
        r = max(12, min(26, paper.width() // 6))
        c = QPointF(paper.center().x(), paper.center().y() - dy)
        box = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tk.alpha(col, 0.28), 4))
        p.drawEllipse(box)
        pen = QPen(tk.qcolor(col), 4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(box, int(-self.spin * 16), -110 * 16)
        return c, r

    def _paint_autotag(self, p: QPainter, paper: QRect) -> None:
        """Tuile en cours d'analyse (tags automatiques) : voile léger + anneau, sans pourcentage."""
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.alpha(self._bg(), 0.55))
        p.drawRoundedRect(QRectF(paper).adjusted(1, 1, -1, -1), RADIUS - 2, RADIUS - 2)
        self._paint_ring(p, paper, self.tokens.accent, 0)
        p.restore()

    # --- conversion en EXP : overlay vert, spinner, pourcentage, tampon -------------------------------------
    def _paint_convert(self, p: QPainter, cv: TileConvert, paper: QRect) -> None:
        if cv.kind == CONVERT_QUEUED:
            p.drawPixmap(paper.left() + 6, paper.bottom() - 22, self._icon("clock", self._ink(), 16))
            return
        ok = self._sig().success                           # le papier est clair dans les deux thèmes : teinte « jour »
        if cv.kind == CONVERT_RUNNING:
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            veil = QRectF(paper).adjusted(1, 1, -1, -1)
            p.setBrush(tk.alpha(self._bg(), 0.66))        # atténue les fils : spinner et % restent lisibles
            p.drawRoundedRect(veil, RADIUS - 2, RADIUS - 2)
            p.setBrush(tk.alpha(ok, 0.16))
            p.drawRoundedRect(veil, RADIUS - 2, RADIUS - 2)
            c, r = self._paint_ring(p, paper, ok, 9)
            f = QFont(p.font())
            f.setPointSizeF(12.0)
            f.setBold(True)
            p.setFont(f)
            fm = QFontMetrics(f)
            text = f"{round(max(0.0, min(1.0, cv.fraction)) * 100)} %"
            tw, th = fm.horizontalAdvance(text) + 14, fm.height() + 2
            pill = QRectF(c.x() - tw / 2, c.y() + r + 6, tw, th)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.alpha(self._bg(), 0.92))
            p.drawRoundedRect(pill, th / 2, th / 2)
            p.setPen(tk.qcolor(ok))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
            p.restore()
            return
        # tampon : check vert (réussi) ou pastille rouge (échec / ignoré) ; échelle 1,6 -> 1 + légère rotation
        done = cv.kind == CONVERT_DONE
        k = max(0.0, cv.stamp)
        r = self.badge_radius()
        p.save()
        p.setOpacity(min(1.0, k * 3))
        p.translate(QPointF(paper.center()))
        p.rotate(-14.0 * (1.0 - k))
        sc = 1.6 - 0.6 * k
        p.scale(sc, sc)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(QPen(tk.alpha(tk.ON_COLOR, 0.9), 2))
        p.setBrush(tk.qcolor(ok if done else self._sig().danger))
        p.drawEllipse(QPointF(0, 0), r, r)
        g = round(r * 1.15)
        p.drawPixmap(-g // 2, -g // 2, self._icon("check" if done else "x", tk.ON_COLOR, g))
        p.restore()

    def _paint_unavailable(self, p: QPainter, img: QRect, text: str) -> None:
        ink = self._ink()
        sz = min(32, img.width() // 3)
        p.drawPixmap(img.center().x() - sz // 2, img.center().y() - sz // 2 - 6, self._icon("image-off", ink, sz))
        f = QFont(p.font())
        f.setPointSizeF(11.0)
        p.save()
        p.setFont(f)
        p.setPen(tk.qcolor(ink))
        p.drawText(QRect(img.left(), img.center().y() + sz // 2 - 2, img.width(), 18),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                   QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, img.width()))
        p.restore()


class MotifGrid(QListView):
    preview_requested = Signal(int)          # id du motif
    context_requested = Signal(object)       # QPoint global
    favorite_requested = Signal(int)         # clic sur le cœur d'une vignette (id d'unité) ; la sélection ne change pas
    fix_requested = Signal(int)              # lien « Corriger… » de la bulle d'alertes (id d'unité)
    convert_requested = Signal(list)         # lien « Convertir en EXP » de la bulle d'alertes (ids d'unités)

    def __init__(self, state: CatalogueState, loader: ThumbLoader, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("GridView")
        self.state = state
        self.motifs = MotifModel(state, self)
        self.setModel(self.motifs)
        self.delegate = MotifDelegate(loader, state, self)
        self.setItemDelegate(self.delegate)
        self.loader = loader
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setWrapping(True)
        self.setSpacing(0)
        self.setViewportMargins(MARGIN, MARGIN, MARGIN, 0)   # + marge de cellule = gap entre cartes (2 × MARGIN) sur les bords
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)               # glisser vers le bloc Machine ; le seuil est celui de Qt (startDragDistance)
        self.setSelectionRectVisible(True)      # lasso natif : glisser depuis le vide (marge entre cartes comprise)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setMouseTracking(True)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context)
        style.name(self, tr("Grille des motifs"), tr("Motifs du catalogue ; Espace ouvre le grand aperçu"))
        self._syncing = False
        self._init_lazy(loader)
        self.selectionModel().selectionChanged.connect(self._sel_changed)
        self.motifs.modelAboutToBeReset.connect(self._remember)
        self.motifs.modelReset.connect(self._restore)
        self.doubleClicked.connect(self._double)
        self._hover_id: int | None = None
        self._hover_anims: dict[int, object] = {}
        self._pop_anims: dict[int, object] = {}
        self._heart_press: int | None = None
        self.bubble = AlertBubble(self)
        self.bubble.convert_requested.connect(self.convert_requested)
        self.bubble.fix_requested.connect(self.fix_requested)
        self.motifs.modelAboutToBeReset.connect(self.bubble.close_now)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.bubble.close_now())
        state.zoom_changed.connect(self._zoom)
        state.selection_changed.connect(self._state_selection)
        loader.loaded.connect(self._loaded)
        loader.arrived.connect(self._arrived)
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(33)
        self._spin_timer.timeout.connect(self._spin_step)
        self._stamp_anims: dict[int, object] = {}
        self._fade_anims: dict[int, object] = {}
        self._kept: list[int] = []
        self._scroll = 0

    # --- utilitaires ----------------------------------------------------------------------
    def visible_ids(self) -> set[int]:
        return {self.motifs.rows[r].id for r, _d in self._region()[0]}

    # --- chargement différé des vignettes --------------------------------------------------------------------
    def _init_lazy(self, loader: ThumbLoader) -> None:
        """Rendus demandés pour la zone visible + 1 écran de marge, après un silence de défilement/zoom ;
        demandes hors zone abandonnées ; zone voisine préchargée à l'arrêt."""
        self.clock = time.monotonic                       # remplaçable (tests)
        self._holding = False                            # défilement / zoom en cours : aucune demande
        self._speed = 0.0
        self._last_t = -1e9
        self._last_v = 0
        self._burst_t = 0.0
        self._last_load = -1e9
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._settled)
        self._prefetch = QTimer(self)
        self._prefetch.setSingleShot(True)
        self._prefetch.setInterval(PREFETCH_MS)
        self._prefetch.timeout.connect(self._load_ring)
        self.delegate.on_miss = self._miss
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        m = self.motifs
        m.modelReset.connect(self._request_now)
        m.rowsInserted.connect(lambda *_a: None if self._holding else self._request_now())
        m.layoutChanged.connect(lambda *_a: None if self._holding else self._request_now())

    def _region(self) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
        """(visibles, marge) : [(ligne, priorité)] ; priorité = distance au centre de la zone visible, la marge
        passant après. Marge = un écran au-dessus et au-dessous."""
        n = self.motifs.rowCount()
        vp = self.viewport().rect()
        if n == 0 or vp.height() <= 0:
            return [], []
        vh = vp.height()
        lo, hi = 0, n
        while lo < hi:                                   # première ligne dont le bas atteint la marge haute
            mid = (lo + hi) // 2
            if self.visualRect(self.motifs.index(mid)).bottom() >= -vh:
                hi = mid
            else:
                lo = mid + 1
        vis: list[tuple[int, float]] = []
        ring: list[tuple[int, float]] = []
        c = vp.center()
        for r in range(lo, min(n, lo + 800)):
            rect = self.visualRect(self.motifs.index(r))
            if rect.top() > vp.bottom() + vh:
                break
            d = math.hypot(rect.center().x() - c.x(), rect.center().y() - c.y())
            (vis if rect.intersects(vp) else ring).append((r, d if rect.intersects(vp) else 1e5 + d))
        return vis, ring

    def _scrolled(self, v: int) -> None:
        now = self.clock()
        dt = now - self._last_t
        if dt > 0.25:                                    # nouvelle salve de défilement
            self._burst_t, self._speed = now, 0.0
        else:
            inst = abs(v - self._last_v) / dt if dt > 0 else 1e9
            self._speed = inst if self._speed == 0.0 else 0.5 * (self._speed + inst)
        self._last_t, self._last_v = now, v
        self._holding = True
        self._prefetch.stop()
        if self._speed > SLOW_PX_S:                      # défilement rapide : lignes traversées, rien à rendre
            self.loader.cancel_pending()
        slow = self._speed <= SLOW_PX_S and now - self._burst_t >= SLOW_EVERY_MS / 1000 \
            and now - self._last_load >= SLOW_EVERY_MS / 1000
        if slow:                                         # défilement lent : on charge sans attendre l'arrêt
            self._settled()
        else:
            self._settle.start(SETTLE_MS)

    def _request_now(self) -> None:
        """Nouvelle page, redimensionnement, cache vidé : zone visible demandée en bloc, sans attente."""
        self._holding = False
        self._settle.start(0)

    def _hold_for_zoom(self) -> None:
        self._holding = True
        self._prefetch.stop()
        self.loader.cancel_pending()
        self._settle.start(SETTLE_MS)

    def _miss(self) -> None:
        """Une vignette manquante vient d'être peinte : si rien n'est en attente de défilement, on la demande."""
        if self._holding or self._settle.isActive():
            return
        wait = max(0.0, SETTLE_MS / 1000 - (self.clock() - self._last_load))
        self._settle.start(int(wait * 1000))

    def _settled(self) -> None:
        self._holding = False
        if not self.isVisible():                          # page masquée (vue Dossiers…) : aucun rendu inutile
            self.loader.cancel_pending()
            return
        self._last_load = self.clock()
        vis, ring = self._region()
        size = self.delegate.request_bucket(self.viewport().devicePixelRatioF())
        keys = {(self.motifs.rows[r].id, size) for r, _d in vis + ring}
        self.loader.retain(keys)                          # abandonne les demandes devenues hors zone
        self._queue(vis, size)
        self._prefetch.start()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._request_now()                               # la page redevient visible : zone visible demandée

    def _load_ring(self) -> None:
        if not self._holding and self.isVisible():
            self._queue(self._region()[1], self.delegate.request_bucket(self.viewport().devicePixelRatioF()))

    def _queue(self, rows: list[tuple[int, float]], size: int) -> None:
        for r, prio in sorted(rows, key=lambda x: x[1]):          # les plus centrales d'abord (elles partent en premier)
            m = self.motifs.rows[r]
            if m.showable and not self.loader.peek(m.id, size)[0]:
                self.loader.request(m, size, prio)

    def _loaded(self, motif_id: int) -> None:
        if motif_id == -1:                                # cache vidé / autre bibliothèque : tout redemander
            self.delegate.placeholders.clear()
            self._request_now()
        self.viewport().update()

    def _arrived(self, motif_id: int, fresh: bool) -> None:
        """Vignette prête : fondu court si elle remplace un placeholder et vient d'être rendue ; sinon (cache)
        elle s'affiche d'un coup."""
        placeholder = motif_id in self.delegate.placeholders
        self.delegate.placeholders.discard(motif_id)
        if not (fresh and placeholder):
            return
        anim.stop(self._fade_anims.pop(motif_id, None))
        self.delegate.fade[motif_id] = 0.0
        a = anim.value(self, 0.0, 1.0, lambda v, i=motif_id: self._fade_step(i, v), ms=FADE_MS)
        if a is None:
            self.delegate.fade.pop(motif_id, None)
        else:
            self._fade_anims[motif_id] = a

    def _fade_step(self, motif_id: int, v: float) -> None:
        if v >= 0.999:
            self.delegate.fade.pop(motif_id, None)
            self._fade_anims.pop(motif_id, None)
        else:
            self.delegate.fade[motif_id] = v
        self._repaint_motif(motif_id)

    # --- états de conversion (affichage temporaire) ------------------------------------------------------------
    def convert_state(self, motif_id: int) -> TileConvert | None:
        return self.delegate.convert.get(motif_id)

    def set_convert_state(self, motif_id: int, kind: str, fraction: float = 0.0, tip: str = "") -> None:
        """Pose l'état d'une vignette ; passer à « réussi » / « échec » déclenche l'effet tampon."""
        old = self.delegate.convert.get(motif_id)
        cv = TileConvert(kind, float(fraction), tip)
        self.delegate.convert[motif_id] = cv
        if kind in (CONVERT_DONE, CONVERT_ERROR) and (old is None or old.kind != kind):
            self._stamp(motif_id, cv)
        self._sync_spin()
        self._repaint_motif(motif_id)

    def drop_convert_state(self, motif_id: int) -> None:
        anim.stop(self._stamp_anims.pop(motif_id, None))
        if self.delegate.convert.pop(motif_id, None) is not None:
            self._sync_spin()
            self._repaint_motif(motif_id)

    def clear_convert_states(self) -> None:
        for a in list(self._stamp_anims.values()):
            anim.stop(a)
        self._stamp_anims.clear()
        ids = list(self.delegate.convert)
        self.delegate.convert.clear()
        self._sync_spin()
        for i in ids:
            self._repaint_motif(i)

    def _stamp(self, motif_id: int, cv: TileConvert) -> None:
        anim.stop(self._stamp_anims.pop(motif_id, None))
        cv.stamp = 1.0
        if not anim.enabled():
            return
        cv.stamp = 0.0
        a = anim.value(self, 0.0, 1.0, lambda v, c=cv, i=motif_id: self._stamp_step(i, c, v), ms=STAMP_MS,
                       easing=QEasingCurve.Type.OutQuint)
        if a is None:
            cv.stamp = 1.0
        else:
            self._stamp_anims[motif_id] = a

    def _stamp_step(self, motif_id: int, cv: TileConvert, v: float) -> None:
        cv.stamp = 1.0 if v >= 0.999 else v
        if v >= 0.999:
            self._stamp_anims.pop(motif_id, None)
        self._repaint_motif(motif_id)

    def set_autotag_tile(self, unit_id: int | None) -> None:
        """Tuile en cours d'analyse (une seule à la fois) ; None l'efface. Sans effet si non chargée."""
        old = self.delegate.autotag_unit
        if old == unit_id:
            return
        self.delegate.autotag_unit = unit_id
        self._sync_spin()
        for i in {old, unit_id} - {None}:
            self._repaint_motif(i)

    def _sync_spin(self) -> None:
        running = (any(c.kind == CONVERT_RUNNING for c in self.delegate.convert.values())
                   or self.delegate.autotag_unit is not None)
        if running and anim.enabled():
            if not self._spin_timer.isActive():
                self._spin_timer.start()
        else:
            self._spin_timer.stop()

    def _spin_step(self) -> None:
        self.delegate.spin = (self.delegate.spin + 13.0) % 360.0
        for i, c in self.delegate.convert.items():
            if c.kind == CONVERT_RUNNING:
                self._repaint_motif(i)
        if self.delegate.autotag_unit is not None:
            self._repaint_motif(self.delegate.autotag_unit)

    def selected_ids(self) -> list[int]:
        rows = sorted(i.row() for i in self.selectionModel().selectedIndexes())
        return [self.motifs.rows[r].id for r in rows]

    def relayout_cells(self) -> None:
        """Répartit les tuiles sur toute la largeur (plus de demi-colonne vide à droite)."""
        base = self.state.tile_size + 2 * PAD
        sb = self.verticalScrollBar()
        # largeur comptée barre de défilement TOUJOURS réservée : sinon son apparition réduit le viewport, les
        # colonnes diminuent, la barre disparaît, les colonnes remontent… (oscillation). Barre « overlay » : 0.
        bar = 0 if sb.isVisible() or self.style().styleHint(QStyle.StyleHint.SH_ScrollBar_Transient) else sb.sizeHint().width()
        vw = max(base, self.viewport().width() - bar - 1)
        cw = vw // max(1, vw // base)
        if cw != self.delegate.cell_w:
            self.delegate.cell_w = cw
            self.scheduleDelayedItemsLayout()

    def _zoom(self, _z: int) -> None:
        """Le motif au centre de la vue y reste pendant le zoom."""
        anchor = self.indexAt(self.viewport().rect().center())
        if not anchor.isValid():
            anchor = self.currentIndex()
        self.relayout_cells()
        self.doItemsLayout()
        self._hold_for_zoom()                 # vignettes de la taille voisine mises à l'échelle, rendus après le zoom
        if anchor.isValid():
            self.scrollTo(anchor, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.viewport().update()

    # --- survol animé ----------------------------------------------------------------------
    def _set_hover(self, motif_id: int | None) -> None:
        if motif_id == self._hover_id:
            return
        old, self._hover_id = self._hover_id, motif_id
        for mid, target in ((old, 0.0), (motif_id, 1.0)):
            if mid is None:
                continue
            anim.stop(self._hover_anims.pop(mid, None))
            a = anim.value(self, self.delegate.hover.get(mid, 0.0), target,
                           lambda v, i=mid: self._hover_step(i, v))
            if a is not None:
                self._hover_anims[mid] = a

    def _hover_step(self, motif_id: int, v: float) -> None:
        if v <= 0.001:
            self.delegate.hover.pop(motif_id, None)
            self._hover_anims.pop(motif_id, None)
        else:
            self.delegate.hover[motif_id] = v
        r = self.motifs.row_of(motif_id)
        if r >= 0:
            self.viewport().update(self.visualRect(self.motifs.index(r)))

    def hit_test(self, pos: QPoint) -> tuple[Motif | None, str]:
        """(motif, zone) sous `pos` (coordonnées du viewport) : « heart », « alert » ou « tile » ; (None, « »)."""
        idx = self.indexAt(pos)
        m: Motif | None = idx.data(MotifRole)
        if m is None:
            return None, ""
        cell = self.visualRect(idx)
        if self.delegate.heart_rect(cell).contains(pos):
            return m, "heart"
        if m.alerts and self.delegate.alert_rect(cell).contains(pos):
            return m, "alert"
        return m, "tile"

    def _set_hot(self, motif_id: int | None) -> None:
        """Cœur survolé (contour rouge) et curseur main."""
        old, self.delegate.heart_hot = self.delegate.heart_hot, motif_id
        if motif_id is None:
            self.viewport().unsetCursor()
        else:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        for mid in {old, motif_id} - {None}:
            self._repaint_motif(mid)

    def _repaint_motif(self, motif_id: int) -> None:
        r = self.motifs.row_of(motif_id)
        if r >= 0:
            self.viewport().update(self.visualRect(self.motifs.index(r)))

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        pos = e.position().toPoint()
        m, zone = self.hit_test(pos)
        self._set_hover(m.id if m is not None else None)
        self._set_hot(m.id if zone == "heart" else None)
        if zone == "alert":
            cell = self.visualRect(self.indexAt(pos))
            r = self.delegate.alert_rect(cell)
            anchor = QRect(self.viewport().mapToGlobal(r.topLeft()), r.size())
            self.bubble.show_for(m.id, m.alerts, anchor, self.delegate.tokens)
        else:
            self.bubble.schedule_close()

    def leaveEvent(self, e) -> None:
        self._set_hover(None)
        self._set_hot(None)
        self.bubble.schedule_close()
        super().leaveEvent(e)

    def indexAt(self, pos: QPoint):
        """La marge entre deux cartes est du vide : un appui dessus lance le lasso, pas un glisser de tuile."""
        idx = super().indexAt(pos)
        if idx.isValid() and not self.delegate.card_rect(self.visualRect(idx)).contains(pos):
            return QModelIndex()
        return idx

    # --- glisser vers la machine -----------------------------------------------------------------------------
    def mimeData(self, indexes) -> QMimeData:
        """Ids des motifs des index (dans l'ordre de la grille) au format `motif_drag.MIME`."""
        rows = sorted({i.row() for i in indexes if i.isValid()})
        return motif_drag.encode(self.motifs.rows[r].id for r in rows if 0 <= r < len(self.motifs.rows))

    def startDrag(self, supported_actions) -> None:
        idx = sorted(self.selectionModel().selectedIndexes(), key=lambda i: i.row())
        self.bubble.close_now()
        self._set_hot(None)
        motif_drag.start_drag(self, self.mimeData(idx), idx, len(idx))

    # --- cœur favori : clic sans changer la sélection ----------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        self._heart_press = None
        if e.button() == Qt.MouseButton.LeftButton:
            m, zone = self.hit_test(e.position().toPoint())
            if zone == "heart":
                self._heart_press = m.id
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.hit_test(e.position().toPoint())[1] == "heart":
            self.mousePressEvent(e)             # deux clics rapides = deux bascules, jamais l'aperçu
            return
        super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._heart_press is not None:
            mid, self._heart_press = self._heart_press, None
            m, zone = self.hit_test(e.position().toPoint())
            if m is not None and m.id == mid and zone == "heart":
                self._pop(mid)
                self.favorite_requested.emit(mid)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def _pop(self, motif_id: int) -> None:
        anim.stop(self._pop_anims.pop(motif_id, None))
        a = anim.value(self, 0.0, 1.0, lambda v, i=motif_id: self._pop_step(i, v), ms=POP_MS)
        if a is not None:
            self._pop_anims[motif_id] = a

    def _pop_step(self, motif_id: int, v: float) -> None:
        if v >= 0.999:
            self.delegate.pop.pop(motif_id, None)
            self._pop_anims.pop(motif_id, None)
        else:
            self.delegate.pop[motif_id] = v
        self._repaint_motif(motif_id)

    # --- sélection <-> état ----------------------------------------------------------------
    def _sel_changed(self, selected=None, _deselected=None) -> None:
        if not self._syncing:
            self.state.set_selection(self.selected_ids())

    def _state_selection(self, ids: list[int]) -> None:
        if self._syncing or ids == self.selected_ids():
            return
        self._syncing = True
        try:
            sel = self.selectionModel()
            sel.clearSelection()
            for i in ids:
                r = self.motifs.row_of(i)
                if r >= 0:
                    sel.select(self.motifs.index(r), sel.SelectionFlag.Select)
        finally:
            self._syncing = False

    def _remember(self) -> None:
        self._kept = self.state.selection
        self._scroll = self.verticalScrollBar().value()

    def _restore(self) -> None:
        self._syncing = True
        try:
            sel = self.selectionModel()
            kept = []
            for i in self._kept:
                r = self.motifs.row_of(i)
                if r >= 0:
                    sel.select(self.motifs.index(r), sel.SelectionFlag.Select)
                    kept.append(i)
        finally:
            self._syncing = False
        if kept != self._kept:
            self.state.set_selection(kept)
        if self.motifs.keep and self._scroll:
            for delay in (0, 60):
                QTimer.singleShot(delay, lambda v=self._scroll: self.verticalScrollBar().setValue(v))

    def _context(self, pt: QPoint) -> None:
        """Clic droit : la carte visée devient la sélection si elle n'en fait pas déjà partie."""
        idx = self.indexAt(pt)
        if idx.isValid() and not self.selectionModel().isSelected(idx):
            self.selectionModel().setCurrentIndex(idx, self.selectionModel().SelectionFlag.ClearAndSelect)
        self.context_requested.emit(self.viewport().mapToGlobal(pt))

    # --- interactions -------------------------------------------------------------------------
    def _double(self, index) -> None:
        m = index.data(MotifRole)
        if m is not None:
            self.preview_requested.emit(m.id)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Space and not e.modifiers():
            ids = self.selected_ids()
            cur = self.currentIndex().data(MotifRole)
            target = cur.id if cur is not None else (ids[0] if ids else None)
            if target is not None:
                self.preview_requested.emit(target)
            return
        super().keyPressEvent(e)

    def select_all(self) -> None:
        """Tout sélectionner : charge d'abord les pages restantes."""
        if self.state.can_fetch_more or self.state._more_pending:
            self.state.load_all(self.selectAll)
        else:
            self.selectAll()

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.Resize and not self._holding:
            self._request_now()
        return super().event(e)

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:      # Cmd sur macOS
            d = e.pixelDelta().y() / 60 if not e.pixelDelta().isNull() else e.angleDelta().y() / 120
            if d:
                self.state.zoom_by(d)
            e.accept()
            return
        super().wheelEvent(e)

    def tip_at(self, pos):
        """Infobulle personnalisée sous `pos` pour le filtre global : (texte, rectangle) ; None = infobulle de
        l'item par défaut ; texte vide = aucune (la bulle riche d'alerte la remplace)."""
        m, zone = self.hit_test(pos)
        cell = self.visualRect(self.indexAt(pos))
        cv = self.delegate.convert.get(m.id) if m is not None else None
        if cv is not None and cv.kind == CONVERT_ERROR and cv.tip and zone == "tile" and \
                self.delegate.badge_rect(cell).contains(pos):
            return cv.tip, self.delegate.badge_rect(cell)
        if zone == "heart":
            return heart_tip(m), self.delegate.heart_rect(cell)
        if zone == "alert":
            return "", cell
        return None

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            m, zone = self.hit_test(e.pos())
            cv = self.delegate.convert.get(m.id) if m is not None else None
            if cv is not None and cv.kind == CONVERT_ERROR and cv.tip and zone == "tile" and \
                    self.delegate.badge_rect(self.visualRect(self.indexAt(e.pos()))).contains(e.pos()):
                tooltip.show_text(e.globalPos(), cv.tip, self.viewport(),          # raison de l'échec
                                  self.delegate.badge_rect(self.visualRect(self.indexAt(e.pos()))))
                return True
            if zone == "heart":
                tooltip.show_text(e.globalPos(), heart_tip(m), self.viewport(),
                                  self.delegate.heart_rect(self.visualRect(self.indexAt(e.pos()))))
                return True
            if zone == "alert":                 # la bulle riche remplace l'infobulle texte
                tooltip.hide_text()
                return True
        if e.type() == QEvent.Type.NativeGesture and \
                e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:      # pincement du trackpad
            self._pinch = getattr(self, "_pinch", None) or float(self.state.zoom)
            self._pinch *= 1 + e.value()
            self.state.set_zoom(self._pinch)
            self._pinch = min(max(self._pinch, ZOOM_MIN), ZOOM_MAX)
            return True
        if e.type() == QEvent.Type.NativeGesture and \
                e.gestureType() in (Qt.NativeGestureType.BeginNativeGesture, Qt.NativeGestureType.EndNativeGesture):
            self._pinch = None
        r = super().viewportEvent(e)
        if e.type() == QEvent.Type.Resize:         # largeur finale du viewport (barre de défilement comprise)
            self.relayout_cells()
        return r
