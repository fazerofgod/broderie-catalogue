"""Arbres des panneaux (style « NavRow ») : survol, sélection et anneau de focus clavier peints ICI sur un même
rectangle arrondi (le QSS laisse item/branche transparents et fixe la couleur du texte : `QTreeWidget[bar="true"]`),
ligne active = fond `soft`, compteur de la 2e colonne en pilule (CountBadge), chevron de branche peint à la main."""
from __future__ import annotations

from PySide6.QtCore import QPersistentModelIndex, QPoint, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPen
from PySide6.QtWidgets import QTreeWidget

from ui.theme import icons, tokens as tk

ROW_RADIUS = 8
ROW_MARGIN = 8                  # marge latérale de la ligne arrondie
ROW_GAP = 1                     # demi-espace vertical entre deux lignes (ligne de 28 px = pilule de 26)
BADGE_H, BADGE_PAD = 18, 6      # CountBadge : hauteur, padding horizontal
CHEVRON = 10
_NAV_KEYS = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End,
             Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter,
             Qt.Key.Key_Tab, Qt.Key.Key_Backtab)


class ActiveBarTree(QTreeWidget):
    tokens: tk.Tokens | None = None

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("bar", True)           # cible des règles QSS « transparent » (apply.py)
        self.setMouseTracking(True)
        self._hover = None                       # ligne survolée (QPersistentModelIndex)
        self._kbd = False                        # anneau de focus : navigation clavier seulement

    # --- état de survol / focus --------------------------------------------------------------------
    def _set_hover(self, index) -> None:
        new = QPersistentModelIndex(index) if index.isValid() else None
        if new != self._hover:
            self._hover = new
            self.viewport().update()

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        self._set_hover(self.indexAt(e.position().toPoint()))

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self._set_hover(self.model().index(-1, -1))

    def mousePressEvent(self, e) -> None:
        self._kbd = False
        super().mousePressEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in _NAV_KEYS:
            self._kbd = True
            self.viewport().update()
        super().keyPressEvent(e)

    def focusInEvent(self, e) -> None:
        if e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self._kbd = True
        elif e.reason() == Qt.FocusReason.MouseFocusReason:
            self._kbd = False
        super().focusInEvent(e)

    # --- peinture ------------------------------------------------------------------------------------
    @staticmethod
    def _shape(rect) -> QRectF:
        return QRectF(rect).adjusted(ROW_MARGIN, ROW_GAP, -ROW_MARGIN, -ROW_GAP)

    def drawRow(self, painter, option, index) -> None:
        t = self.tokens
        shape = self._shape(option.rect)
        selected = self.selectionModel().isSelected(index)
        if t is not None and (selected or (self._hover is not None and index == self._hover)):
            painter.save()
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tk.qcolor(t.soft if selected else t.hover))
            painter.drawRoundedRect(shape, ROW_RADIUS, ROW_RADIUS)
            painter.restore()
        super().drawRow(painter, option, index)
        if t is None:
            return
        if self._has_branch(index):
            self._draw_chevron(painter, option, index, t)
        self._draw_count(painter, index, shape, selected, t)
        if self._kbd and self.hasFocus() and index == self.currentIndex():     # anneau : même forme que le fond
            painter.save()
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(QPen(tk.qcolor(t.focus), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(shape.adjusted(1, 1, -1, -1), ROW_RADIUS, ROW_RADIUS)
            painter.restore()

    def _draw_count(self, painter, index, shape, selected, t) -> None:
        """Pilule du compteur (colonne 2) peinte par-dessus le texte brut : badge, ou accent sur la ligne active."""
        if self.columnCount() < 2:
            return
        sib = index.siblingAtColumn(1)
        text = sib.data(Qt.ItemDataRole.DisplayRole)
        if not text:
            return
        font = sib.data(Qt.ItemDataRole.FontRole) or QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        w = max(BADGE_H, QFontMetrics(font).horizontalAdvance(text) + 2 * BADGE_PAD)
        box = QRectF(shape.right() - ROW_MARGIN - w, shape.center().y() - BADGE_H / 2, w, BADGE_H)
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tk.qcolor(t.accent if selected else t.badge))
        painter.drawRoundedRect(box, BADGE_H / 2, BADGE_H / 2)
        painter.setFont(font)
        painter.setPen(tk.qcolor(t.selection_text if selected else t.badge_text))
        painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.restore()

    def _has_branch(self, index) -> bool:
        it = self.itemFromIndex(index)
        return it is not None and any(not it.child(i).isHidden() for i in range(it.childCount()))

    def _draw_chevron(self, painter, option, index, t) -> None:
        depth, p = 0, index.parent()
        while p.isValid():
            depth, p = depth + 1, p.parent()
        ind = self.indentation()
        cx = depth * ind + ind // 2 + 4                 # centre de la zone de branche (décalée du bord arrondi)
        cy = option.rect.center().y()
        pm = icons.pixmap("chevron-down" if self.isExpanded(index) else "chevron-right", t.text2, CHEVRON)
        painter.drawPixmap(QPoint(cx - CHEVRON // 2, cy - CHEVRON // 2 + 0), pm)
