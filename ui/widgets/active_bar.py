"""Arbres des panneaux (style « NavRow ») : survol, sélection et anneau de focus clavier peints ICI sur un même
rectangle arrondi (le QSS laisse item/branche transparents et fixe la couleur du texte : `QTreeWidget[bar="true"]`),
ligne active = fond `soft`, compteur de la 2e colonne en pilule (CountBadge), chevron de branche peint à la main."""
from __future__ import annotations

from PySide6.QtCore import QPersistentModelIndex, QPoint, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPen
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem, QTreeWidget

from ui import style
from ui.theme import icons, tokens as tk

ROW_RADIUS = 8
ROW_MARGIN = 8                  # marge latérale de la ligne arrondie
ROW_PAD = style.SP_L            # respiration entre le bord de la pilule et le compteur (l'icône : padding QSS, apply.py)
ROW_GAP = 1                     # demi-espace vertical entre deux lignes (ligne de 28 px = pilule de 26)
BADGE_H, BADGE_PAD = 18, 6      # CountBadge : hauteur, padding horizontal
CHEVRON = 10
DIM_OPACITY = 0.4               # ligne incompatible avec le dépôt en cours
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
        self._drop_item = None                   # cible de dépôt survolée pendant un glissement
        self._dimmed: set = set()                # lignes atténuées pendant un glissement (ni survol ni dépôt)

    def rowsInserted(self, parent, start, end) -> None:                     # noqa: N802
        """Le libellé couvre toute la ligne (jamais rogné par la colonne du compteur) ; la pilule s'efface s'il la touche."""
        super().rowsInserted(parent, start, end)
        if self.columnCount() > 1:
            for r in range(start, end + 1):
                self.setFirstColumnSpanned(r, parent, True)

    def _text_end(self, index) -> float:
        """Abscisse de fin du libellé (colonne 0) tel qu'il serait peint en entier."""
        opt = QStyleOptionViewItem()
        self.initViewItemOption(opt)
        opt.rect = self.visualRect(index)
        self.itemDelegateForIndex(index).initStyleOption(opt, index)
        r = self.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, self)
        return r.left() + opt.fontMetrics.horizontalAdvance(opt.text)

    # --- état de survol / focus --------------------------------------------------------------------
    def _set_hover(self, index) -> None:
        new = QPersistentModelIndex(index.siblingAtColumn(0)) if index.isValid() else None   # par ligne, pas par cellule
        if new != self._hover:
            self._hover = new
            self.viewport().update()

    def set_drop_hover(self, item) -> None:
        """Cible de dépôt survolée : même apparence que la carte Machine (fond `soft`, filet `accent`) ; None efface."""
        if item is not self._drop_item:
            self._drop_item = item
            self.viewport().update()

    def set_dimmed(self, items) -> None:
        """Atténue ces lignes (texte, icône, compteur) ; vide pour tout restaurer."""
        self._dimmed = set(items)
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
        item = self.itemFromIndex(index)
        dim, drop = item in self._dimmed, item is not None and item is self._drop_item
        selected = self.selectionModel().isSelected(index)
        hovered = self._hover is not None and index == self._hover and not dim
        painter.save()
        if dim:
            painter.setOpacity(DIM_OPACITY)
        if t is not None and (selected or hovered or drop):
            painter.save()
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(QPen(tk.qcolor(t.accent), 2) if drop else Qt.PenStyle.NoPen)
            painter.setBrush(tk.qcolor(t.soft if selected or drop else t.hover))
            painter.drawRoundedRect(shape.adjusted(1, 1, -1, -1) if drop else shape, ROW_RADIUS, ROW_RADIUS)
            painter.restore()
        try:
            self._paint_row(painter, option, index, shape, selected, t)
        finally:
            painter.restore()

    def _paint_row(self, painter, option, index, shape, selected, t) -> None:
        super().drawRow(painter, option, index)              # ligne couverte par la colonne 0 : le compteur brut n'est pas peint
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
        box = QRectF(shape.right() - ROW_PAD - w, shape.center().y() - BADGE_H / 2, w, BADGE_H)
        if self._text_end(index) + BADGE_PAD > box.left():       # panneau étroit : le libellé passe avant le compteur
            return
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
