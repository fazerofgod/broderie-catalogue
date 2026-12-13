"""Choix d'une bobine de la collection pour une partie colorée : suggestions les plus proches, recherche, favoris."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr
from core import spools
from core.i18n import language, tr
from ui import style
from ui.theme import tokens as tk
from ui.widgets.color_model import hex_rgb, paint_row_state, tokens_for

ROLE_ID = Qt.ItemDataRole.UserRole            # id de bobine ; "" = « Aucune » ; None = en-tête
ROLE_DELTA = Qt.ItemDataRole.UserRole + 1     # ΔE (suggestions) ou None
ROLE_RGB = Qt.ItemDataRole.UserRole + 2
ROLE_SUB = Qt.ItemDataRole.UserRole + 3       # deuxième ligne
ROW_H = 40


def none_text() -> str:
    return tr("Aucune (garder la couleur du fichier)")


def empty_text() -> str:
    return tr("Aucune bobine dans votre collection. Ajoutez vos bobines pour les attribuer aux parties du motif.")


def delta_text(delta: float) -> str:
    """ΔE en mots simples : l'utilisateur veut savoir si la bobine « ressemble », pas lire une norme."""
    d = f"{delta:.1f}"
    if language() == "fr":
        d = d.replace(".", ",")
    if delta < 1:
        return tr("identique (ΔE {d})", d=d)
    if delta < 3:
        return tr("très proche (ΔE {d})", d=d)
    if delta < 8:
        return tr("proche (ΔE {d})", d=d)
    if delta < 15:
        return tr("assez éloignée (ΔE {d})", d=d)
    return tr("éloignée (ΔE {d})", d=d)


class SpoolRowDelegate(QStyledItemDelegate):
    """Pastille couleur + libellé + hex ; les en-têtes de section sont de simples titres."""

    def sizeHint(self, option, index) -> QSize:
        if index.data(ROLE_ID) is None:
            return QSize(0, 24)
        return QSize(0, ROW_H)

    def paint(self, p: QPainter, option, index) -> None:
        t = tokens_for(option.widget)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect)
        sid = index.data(ROLE_ID)
        if sid is None:                                          # en-tête de section
            f = QFont(option.font)
            f.setPointSizeF(11.0)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.setPen(tk.qcolor(t.text2))
            p.drawText(r.adjusted(8, 4, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       index.data(Qt.ItemDataRole.DisplayRole))
            p.restore()
            return
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        paint_row_state(p, r, t, selected, hovered)       # même état actif que la liste des parties
        rgb = index.data(ROLE_RGB)
        sw = QRectF(r.x() + 12, r.y() + (r.height() - 24) / 2, 24, 24)
        if rgb is None:                                          # « Aucune » : pastille barrée
            p.setPen(tk.qcolor(t.control_border))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(sw)
            p.drawLine(sw.bottomLeft(), sw.topRight())
        else:
            p.setPen(tk.qcolor(t.control_border))
            p.setBrush(tk.qcolor(hex_rgb(rgb)))
            p.drawEllipse(sw)
        x = sw.right() + 10
        text_rect = QRectF(x, r.y(), r.right() - x - 6, r.height())
        main, sub = index.data(Qt.ItemDataRole.DisplayRole), index.data(ROLE_SUB)
        fm = option.fontMetrics
        p.setPen(tk.qcolor(t.text))
        if sub:
            top = QRectF(text_rect.x(), r.y() + 3, text_rect.width(), r.height() / 2 - 2)
            p.drawText(top, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(main, Qt.TextElideMode.ElideRight, int(top.width())))
            f = QFont(option.font)
            f.setPointSizeF(11.0)
            p.setFont(f)
            p.setPen(tk.qcolor(t.text2))
            bot = QRectF(text_rect.x(), r.y() + r.height() / 2 - 1, text_rect.width(), r.height() / 2 - 3)
            p.drawText(bot, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       option.fontMetrics.elidedText(sub, Qt.TextElideMode.ElideRight, int(bot.width())))
        else:
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(main, Qt.TextElideMode.ElideRight, int(text_rect.width())))
        p.restore()


class SpoolPicker(QWidget):
    """Liste filtrable : « Aucune », les 3 plus proches de la couleur visée (avec ΔE), puis toute la collection
    (favoris en tête)."""

    chosen = Signal(object)                 # id de bobine, ou None pour « Aucune »
    manage_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._target: int | None = None
        self._current: str | None = None
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher (marque, réf., nom, #hex)"))      # court : jamais rogné
        self.search.setToolTip(tr("Rechercher une bobine par marque, référence, nom ou couleur (#hex)"))
        self.search.setClearButtonEnabled(True)
        style.name(self.search, tr("Rechercher une bobine"))
        for b in self.search.findChildren(QToolButton):
            style.name(b, tr("Effacer le champ"))
        self.list = QListWidget()
        self.list.setItemDelegate(SpoolRowDelegate(self.list))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        style.name(self.list, tr("Liste des bobines"))
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(0, 8, 0, 0)
        self.empty_label = QLabel(empty_text())
        self.empty_label.setWordWrap(True)
        self.empty_label.setProperty("role", "secondary")
        self.manage_btn = QPushButton(tr("Gérer mes bobines…"))
        self.manage_btn.clicked.connect(self.manage_requested)
        style.name(self.manage_btn, tr("Gérer mes bobines"))
        el.addWidget(self.empty_label)
        el.addWidget(self.manage_btn, 0, Qt.AlignmentFlag.AlignLeft)
        el.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)
        self.search.textChanged.connect(lambda _t: self.refresh())
        self.list.itemClicked.connect(self._clicked)
        self.list.itemActivated.connect(self._clicked)

    # --- contenu ---------------------------------------------------------------------------------
    def set_target(self, target_rgb: int | None, current_id: str | None) -> None:
        """Couleur à approcher (suggestions) et bobine déjà attribuée (sélectionnée dans la liste)."""
        self._target, self._current = target_rgb, current_id
        self.refresh()

    def refresh(self) -> None:
        store = spools.get_store()
        everything = store.list()
        self.empty.setVisible(not everything)
        self.list.setVisible(bool(everything))
        self.search.setVisible(bool(everything))
        self.list.blockSignals(True)
        self.list.clear()
        if everything:
            self._add(none_text(), "", None, None, None)
            query = self.search.text().strip()
            if not query and self._target is not None:
                near = store.nearest(self._target, 3)
                if near:
                    self._header(tr("Les plus proches de cette couleur"))
                    for sp, d in near:
                        self._add_spool(sp, d)
            found = store.list(query or None)
            self._header(tr("Toutes les bobines") if not query else tr("Résultats ({n})", n=len(found)))
            for sp in found:
                self._add_spool(sp, None)
            if query and not found:
                self._header(tr("Aucune bobine ne correspond à cette recherche."))
            self._select_current()
        self.list.blockSignals(False)

    def _header(self, text: str) -> None:
        it = QListWidgetItem(text)
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        it.setData(ROLE_ID, None)
        self.list.addItem(it)

    def _add(self, text: str, sid: str, rgb: int | None, sub: str | None, delta: float | None) -> QListWidgetItem:
        it = QListWidgetItem(text)
        it.setData(ROLE_ID, sid)
        it.setData(ROLE_RGB, rgb)
        it.setData(ROLE_SUB, sub)
        it.setData(ROLE_DELTA, delta)
        it.setToolTip(text if not sub else f"{text}\n{sub}")
        self.list.addItem(it)
        return it

    def _add_spool(self, sp: spools.Spool, delta: float | None) -> None:
        sub = " · ".join(x for x in ((delta_text(delta) if delta is not None else ""), sp.hex) if x)
        head = " ".join(x for x in (sp.brand, sp.ref) if x)
        main = sp.name or head or sp.hex
        if sp.name and head:
            main = f"{head} — {sp.name}"
        if sp.favorite:
            main = "♥ " + main
        self._add(main, sp.id, sp.rgb, sub, delta)

    def _select_current(self) -> None:
        want = self._current or ""
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(ROLE_ID) == want:
                self.list.setCurrentItem(it)
                return
        self.list.clearSelection()

    # --- interaction -------------------------------------------------------------------------------
    def _clicked(self, it: QListWidgetItem) -> None:
        sid = it.data(ROLE_ID)
        if sid is None:
            return
        self._current = sid or None
        self._select_current()
        self.chosen.emit(sid or None)

    def rows(self) -> list[tuple[str | None, str, float | None]]:
        """(id, libellé, ΔE) de chaque ligne, en-têtes compris (id None) : lecture pour les tests."""
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            out.append((it.data(ROLE_ID), it.text(), it.data(ROLE_DELTA)))
        return out

    def click_spool(self, sid: str | None, suggested: bool = False) -> bool:
        """Équivaut à un clic sur la ligne de la bobine (ou « Aucune » si None) ; False si absente."""
        want = sid or ""
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(ROLE_ID) == want and (not want or (it.data(ROLE_DELTA) is not None) == suggested):
                self._clicked(it)
                return True
        return False
