"""Champ de saisie de tags avec suggestions (utilisés, dictionnaire, création) dans une popup sans focus.

La popup est une fenêtre flottante à fond OPAQUE (jetons du thème via le QSS central), lignes de hauteur fixe,
bordure arrondie et ombre légère, 8 lignes visibles au plus (défilement au-delà) ; elle s'ouvre toujours vers le
BAS, sous le champ, et se ferme dès que le champ perd le focus, est masqué ou que la fenêtre bouge."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QLineEdit, QListWidget, QListWidgetItem,
                               QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from core.i18n import tr
from core.tag_names import display_name, label, vocab_forms
from core.textutil import term_key
from ui.theme import tokens as tk

MAX_ROWS = 12                    # suggestions calculées
VISIBLE_ROWS = 8                 # lignes visibles sans défilement
ROW_H = 28                       # hauteur FIXE d'une ligne (px)
SHADOW_M = 10                    # marge transparente qui porte l'ombre
MIN_W = 220


class _RingDelegate(QStyledItemDelegate):
    """Ligne courante de la popup (le focus reste dans le champ) : anneau de 2 px couleur `focus` du thème."""

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        color = QApplication.instance().property("focusColor")
        if color and option.state & QStyle.StateFlag.State_Selected:
            painter.save()
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(QPen(tk.qcolor(color), 2))
            painter.drawRoundedRect(QRectF(option.rect).adjusted(1, 1, -1, -1), 6, 6)
            painter.restore()


class TagPopup(QFrame):
    """Liste de suggestions : fenêtre sans bordure, fond opaque (`TagPopupPanel`), lignes de hauteur fixe."""
    itemClicked = Signal(QListWidgetItem)

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setObjectName("TagPopup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_M, SHADOW_M - 4, SHADOW_M, SHADOW_M + 4)
        self.panel = QFrame()
        self.panel.setObjectName("TagPopupPanel")
        t = tk.for_palette(QGuiApplication.palette())
        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 3)
        shadow.setColor(tk.alpha(t.shadow, 0.45 if t.dark else 0.12))
        self.panel.setGraphicsEffect(shadow)
        outer.addWidget(self.panel)
        inner = QVBoxLayout(self.panel)
        inner.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget()
        self.list.setObjectName("TagPopupList")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setMouseTracking(True)
        self.list.setItemDelegate(_RingDelegate(self.list))
        self.list.itemClicked.connect(lambda it: self.itemClicked.emit(it))
        inner.addWidget(self.list)

    # --- API de liste (déléguée) -----------------------------------------------------------------
    def clear(self) -> None:
        self.list.clear()

    def addItem(self, item: QListWidgetItem) -> None:
        item.setSizeHint(QSize(0, ROW_H))
        self.list.addItem(item)

    def count(self) -> int:
        return self.list.count()

    def currentRow(self) -> int:
        return self.list.currentRow()

    def setCurrentRow(self, row: int) -> None:
        self.list.setCurrentRow(row)

    def currentItem(self) -> QListWidgetItem | None:
        return self.list.currentItem()

    def item(self, row: int) -> QListWidgetItem | None:
        return self.list.item(row)

    # --- placement : toujours SOUS le champ ---------------------------------------------------------
    def show_below(self, field: QWidget) -> None:
        """Ouvre la popup sous `field` (même largeur au moins), vers le bas ; la hauteur est réduite si l'écran
        manque de place plutôt que de remonter par-dessus le champ."""
        n = self.list.count()
        origin = field.mapToGlobal(field.rect().bottomLeft())
        screen = field.screen()
        room = (screen.availableGeometry().bottom() - origin.y() - 2 * SHADOW_M) if screen else VISIBLE_ROWS * ROW_H
        rows = max(1, min(n, VISIBLE_ROWS, (room - 8) // ROW_H))
        w = max(field.width(), MIN_W)
        self.list.setFixedSize(w - 8, rows * ROW_H + 2 * self.list.frameWidth())
        self.panel.setFixedWidth(w)
        self.adjustSize()
        self.move(origin.x() - SHADOW_M, origin.y() - (SHADOW_M - 4) + 2)
        self.show()
        self.raise_()


class _WindowWatch(QObject):
    """Ferme la popup quand la fenêtre du champ bouge, change de taille ou perd l'activation (pas de trace)."""

    def __init__(self, popup: TagPopup) -> None:
        super().__init__(popup)
        self._popup = popup

    def eventFilter(self, obj, ev) -> bool:
        if ev.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self._popup.hide()
        return False


class TagInput(QLineEdit):
    chosen = Signal(str, object)         # (nom, famille du dictionnaire ou None)
    remove_last = Signal()               # Retour arrière sur champ vide

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tags: list = []            # Tag avec .count
        self._dico: list[tuple[str, str]] = []
        self._fams: dict = {}            # family_id -> nom
        self._exclude: set[int] = set()
        self._terms: dict[int, list[str]] = {}
        self.popup = TagPopup()
        self._watch = _WindowWatch(self.popup)
        self._watched: QWidget | None = None
        self.popup.itemClicked.connect(self._pick)
        self.textEdited.connect(self._refresh)

    def set_data(self, tags, dico, fams, exclude=(), terms=None) -> None:
        """`terms` : {id du tag: tous ses termes (libellés FR/EN, alias)} ; absent, seul le nom compte."""
        self._tags, self._dico, self._fams, self._exclude = list(tags), list(dico), dict(fams), set(exclude)
        self._terms = dict(terms or {})

    def suggestions(self, text: str) -> list[tuple[str, str, str | None, str]]:
        """Lignes `(libellé, nom, famille, type)` ; type : used | known | create."""
        key = term_key(text)
        if not key:
            return []
        terms_of = lambda t: self._terms.get(t.id) or [t.name]
        taken = {term_key(x) for t in self._tags for x in terms_of(t)}      # tout ce qui désigne déjà un tag
        free, via = [], {}                  # via : terme qui a fait trouver le tag, s'il n'est pas dans son libellé
        for t in self._tags:
            if t.id in self._exclude:
                continue
            hit = next((x for x in terms_of(t) if key in term_key(x)), None)
            if hit is not None:
                free.append(t)
                if key not in term_key(label(t)):
                    via[t.id] = hit
        alias = lambda t: "  — " + tr("alias : {term}", term=via[t.id]) if t.id in via else ""
        used = sorted((t for t in free if t.count > 0), key=lambda t: (-t.count, term_key(label(t))))
        rows = [(f"{label(t)}  ({t.count}){alias(t)}", t.name, None, "used") for t in used]
        for t in free:
            if t.count == 0:
                fam = self._fams.get(t.family_id)
                rows.append((label(t) + (f"  {fam}" if fam else "") + alias(t), t.name, fam, "known"))
        listed: set[str] = set()
        for fr, fam in self._dico:
            k = term_key(fr)
            if k not in taken and k not in listed and (key in k or key in term_key(display_name(fr))):
                listed.add(k)
                rows.append((f"{display_name(fr)}  {display_name(fam)}", fr, fam, "known"))
        rows = rows[:MAX_ROWS]
        # « rabbit » retrouve « Lapin » : pas de « Créer » si la saisie (ou son équivalent du vocabulaire) existe déjà
        forms = {term_key(f) for f in (text, *vocab_forms(text))}
        if not forms & (taken | listed):
            name = text.strip()
            create = (tr("+ Créer le tag « {name} »", name=name), name, None, "create")
            rows = [create] if not rows else [*rows, create]
        return rows

    def _refresh(self, text: str) -> None:
        rows = self.suggestions(text)
        self.popup.clear()
        for label, name, fam, kind in rows:
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, (name, fam))
            self.popup.addItem(it)
        if not rows:
            self.popup.hide()
            return
        self.popup.setCurrentRow(0)
        win = self.window()
        if win is not self._watched:                 # une seule fois par fenêtre
            if self._watched is not None:
                self._watched.removeEventFilter(self._watch)
            win.installEventFilter(self._watch)
            self._watched = win
        self.popup.show_below(self)

    def _pick(self, item: QListWidgetItem) -> None:
        name, fam = item.data(Qt.ItemDataRole.UserRole)
        self.popup.hide()
        self.chosen.emit(name, fam)

    def keyPressEvent(self, e) -> None:
        k, vis = e.key(), self.popup.isVisible()
        if k in (Qt.Key.Key_Down, Qt.Key.Key_Up) and vis:
            step = 1 if k == Qt.Key.Key_Down else -1
            self.popup.setCurrentRow((self.popup.currentRow() + step) % self.popup.count())
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if vis and self.popup.currentItem():
                self._pick(self.popup.currentItem())
            elif self.text().strip():
                self.chosen.emit(self.text().strip(), None)
        elif k == Qt.Key.Key_Escape and vis:
            self.popup.hide()
        elif k == Qt.Key.Key_Backspace and not self.text():
            self.remove_last.emit()
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:
        self.popup.hide()
        super().focusOutEvent(e)

    def hideEvent(self, e) -> None:
        self.popup.hide()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:
        self.popup.hide()
        super().closeEvent(e)
