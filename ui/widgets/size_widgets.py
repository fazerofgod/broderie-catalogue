"""Familles de tailles côté interface : liste (Propriétés), sélecteur segmenté (aperçu), bouton d'envoi scindé."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from core.i18n import tr
from core.repos.families import SizeVariant
from ui import style
from ui.widgets.flow import FlowLayout


# --- textes communs ------------------------------------------------------------------------------
def size_name(s: SizeVariant) -> str:
    return s.size_label or tr("Taille unique")


def size_dims(s: SizeVariant) -> str:
    return f"{round(s.w_mm)} × {round(s.h_mm)} mm" if s.w_mm is not None and s.h_mm is not None else ""


def size_formats(s: SizeVariant) -> str:
    return ", ".join(s.formats)


def size_block_reason(s: SizeVariant) -> str | None:
    """Pourquoi cette taille ne peut pas être envoyée telle quelle ; None si elle peut l'être."""
    if not s.has_exp:
        return tr("Pas de fichier EXP pour cette taille")
    if s.w_mm is None or s.h_mm is None:
        return tr("Dimensions inconnues")
    if not s.fits_hoop:
        return tr("Ne tient dans aucun cerceau")
    return None


def size_menu_text(s: SizeVariant) -> str:
    """« 8X12 · 200 × 300 mm · EXP » (+ raison si non envoyable)."""
    text = " · ".join(x for x in (size_name(s), size_dims(s), size_formats(s)) if x)
    reason = size_block_reason(s)
    return f"{text} — {reason[0].lower() + reason[1:]}" if reason else text


def largest_size(sizes: list[SizeVariant]) -> SizeVariant | None:
    """Taille de plus grande dimension (celle qui remplit le cadre de l'aperçu) ; None si dimensions inconnues."""
    known = [s for s in sizes if s.w_mm is not None and s.h_mm is not None]
    return max(known, key=lambda s: (max(s.w_mm, s.h_mm), s.w_mm * s.h_mm), default=None)


def relative_scale(s: SizeVariant | None, biggest: SizeVariant | None) -> float:
    """Échelle linéaire de `s` par rapport à la plus grande taille (plus grande dimension en mm), dans ]0, 1].
    La rotation ne change pas ce rapport : elle échange seulement largeur et hauteur."""
    if s is None or biggest is None or s.w_mm is None or s.h_mm is None:
        return 1.0
    ref = max(biggest.w_mm, biggest.h_mm)
    return min(1.0, max(0.02, max(s.w_mm, s.h_mm) / ref)) if ref > 0 else 1.0


def ratio_text(s: SizeVariant | None, biggest: SizeVariant | None) -> str:
    """« 63 % de 10X16 » ; vide pour la plus grande taille ou sans dimensions."""
    if s is None or biggest is None or s.card_id == biggest.card_id:
        return ""
    k = relative_scale(s, biggest)
    return tr("{pct} % de {size}", pct=round(k * 100), size=size_name(biggest)) if k < 0.995 else ""


def hoop_text(s: SizeVariant) -> str:
    return tr("tient dans un cerceau") if s.fits_hoop else tr("ne tient dans aucun cerceau")


# --- Propriétés : liste « Tailles (n) » ---------------------------------------------------------
class SizeRow(QFrame):
    clicked = Signal(int)

    def __init__(self, s: SizeVariant) -> None:
        super().__init__()
        self.size = s
        self.setProperty("role", "card")
        name = QLabel(size_name(s))
        name.setProperty("role", "section")
        info = " · ".join(x for x in (size_dims(s), size_formats(s)) if x)
        self.info = QLabel(info)
        self.info.setProperty("role", "secondary")
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hoop = QLabel(hoop_text(s))
        self.hoop.setProperty("role", "secondary" if s.fits_hoop else "warning")
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(name)
        head.addWidget(self.info, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 6, 5)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.hoop)
        self.info.setToolTip(info)
        style.name(self, tr("Taille {size}", size=size_name(s)), tr("{info} ; {hoop}", info=info, hoop=hoop_text(s)))

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.size.card_id)
            e.accept()
            return
        super().mousePressEvent(e)


class SizesList(QWidget):
    """Tailles de la famille, une ligne chacune ; clic ou ↑/↓ pour choisir (comme « Variantes »)."""
    size_selected = Signal(int)             # id de la carte (taille) choisie

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self.rows: list[SizeRow] = []
        self.selected_id: int | None = None
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        style.name(self, tr("Tailles du motif"), tr("Clic ou flèches haut/bas pour choisir une taille"))

    def show_sizes(self, sizes: list[SizeVariant], current: int | None) -> None:
        for r in self.rows:
            self._lay.removeWidget(r)
            r.hide()
            r.deleteLater()
        self.rows = []
        for s in sizes:
            row = SizeRow(s)
            row.clicked.connect(lambda cid: (self.setFocus(Qt.FocusReason.MouseFocusReason),
                                             self.select(cid, emit=True)))
            self._lay.addWidget(row)
            self.rows.append(row)
        self.select(current)

    def select(self, card_id: int | None, emit: bool = False) -> None:
        if card_id is not None and not any(r.size.card_id == card_id for r in self.rows):
            card_id = None
        self.selected_id = card_id
        for r in self.rows:
            r.set_selected(r.size.card_id == card_id)
        if emit and card_id is not None:
            self.size_selected.emit(card_id)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.rows:
            ids = [r.size.card_id for r in self.rows]
            down = e.key() == Qt.Key.Key_Down
            cur = ids.index(self.selected_id) if self.selected_id in ids else (-1 if down else 0)
            self.select(ids[max(0, min(len(ids) - 1, cur + (1 if down else -1)))], emit=True)
            return
        super().keyPressEvent(e)


# --- aperçu : sélecteur segmenté ----------------------------------------------------------------
class SizePicker(QWidget):
    """« Taille : [5X7] [6X10] [8X12] » : un bouton exclusif par taille, retour à la ligne si l'espace manque."""
    size_selected = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._flow = FlowLayout(self, spacing=4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: dict[int, QPushButton] = {}
        self._sizes: list[SizeVariant] = []
        self.setVisible(False)
        style.name(self, tr("Choix de la taille"), tr("Page précédente / suivante pour changer de taille"))

    @property
    def sizes(self) -> list[SizeVariant]:
        return list(self._sizes)

    def set_sizes(self, sizes: list[SizeVariant], current: int | None) -> None:
        """Remplace les boutons si la liste a changé ; sélectionne `current`. Masqué sous 2 tailles."""
        if [s.card_id for s in sizes] != [s.card_id for s in self._sizes]:
            while self._flow.count():
                it = self._flow.takeAt(0)
                if it.widget():
                    if isinstance(it.widget(), QPushButton):
                        self._group.removeButton(it.widget())
                    it.widget().deleteLater()
            self.buttons = {}
            if len(sizes) > 1:
                self._cap = QLabel(tr("Taille"))
                self._cap.setProperty("role", "secondary")
                self._cap.setMinimumHeight(26)                  # même hauteur que les segments : alignement vertical
                self._cap.setAlignment(Qt.AlignmentFlag.AlignVCenter)
                self._flow.addWidget(self._cap)
            for s in sizes if len(sizes) > 1 else []:
                b = QPushButton(size_name(s))
                b.setCheckable(True)
                b.setAutoDefault(False)
                b.setToolTip(" · ".join(x for x in (size_dims(s), size_formats(s), hoop_text(s)) if x))
                style.name(b, tr("Taille {size}", size=size_name(s)), b.toolTip())
                b.clicked.connect(lambda _c=False, cid=s.card_id: self.size_selected.emit(cid))
                self._group.addButton(b)
                self._flow.addWidget(b)
                self.buttons[s.card_id] = b
            self._sizes = list(sizes)
        for cid, b in self.buttons.items():
            b.setChecked(cid == current)
        self.setVisible(len(self._sizes) > 1)
        self.updateGeometry()


def convert_send() -> str:
    return tr("Convertir puis envoyer")


# --- bouton d'envoi scindé -----------------------------------------------------------------------
class SizeSendButton(QWidget):
    """Envoyer · 6X10 [▾] : le clic principal envoie la taille affichée, le menu liste chaque taille.

    `main` est le vrai bouton d'envoi (même API qu'avant : clicked, setEnabled, setToolTip, text).
    Sous 2 tailles, la flèche disparaît et le bouton garde son libellé d'origine.
    """
    size_send_requested = Signal(int)       # id de la carte (taille) choisie dans le menu

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self._base = text
        self.main = QPushButton(text)
        self.main.setProperty("role", "primary")
        self.main.setAutoDefault(False)
        self.arrow = QPushButton("▾")
        self.arrow.setProperty("role", "primary")
        self.arrow.setAutoDefault(False)
        self.arrow.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.arrow.setVisible(False)
        self.arrow.setFixedWidth(30)
        self.main.setProperty("split", "main")
        self.arrow.setProperty("split", "arrow")
        self.menu = QMenu(self)
        self.menu.setToolTipsVisible(True)
        self.arrow.clicked.connect(self.open_menu)
        self.sizes: list[SizeVariant] = []
        self.current: int | None = None
        self._blocked: str | None = None
        self._convert = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.main, 1)
        lay.addWidget(self.arrow)
        style.name(self.main, text)
        style.name(self.arrow, tr("Choisir la taille à envoyer"), tr("Menu des tailles du motif"))

    def set_sizes(self, sizes: list[SizeVariant], current: int | None) -> None:
        self.sizes, self.current = list(sizes), current
        multi = len(self.sizes) > 1
        cur = next((s for s in self.sizes if s.card_id == current), None)
        self.arrow.setVisible(multi)
        self._rebuild_menu()
        self._apply_state()

    def set_state(self, reason: str | None, convert: bool = False) -> None:
        """`reason` : envoi indisponible (bouton et menu désactivés, raison en infobulle) ; None : disponible.
        `convert` : un motif n'a pas d'EXP, l'envoi passera d'abord par une conversion."""
        self._blocked = reason
        self._convert = convert
        self._apply_state()

    def _apply_state(self) -> None:
        multi = len(self.sizes) > 1
        cur = next((s for s in self.sizes if s.card_id == self.current), None)
        text = convert_send() if self._convert else \
            tr("Envoyer · {size}", size=size_name(cur)) if multi and cur is not None else self._base
        self.main.setText(text)
        style.name(self.main, text)

        self.arrow.setEnabled(self._blocked is None)
        self.arrow.setToolTip(self._blocked or tr("Choisir la taille à envoyer"))

    def _rebuild_menu(self) -> None:
        self.menu.clear()
        for s in self.sizes:
            reason = size_block_reason(s)
            a = self.menu.addAction(size_menu_text(s))
            a.setCheckable(True)
            a.setChecked(s.card_id == self.current)
            a.setEnabled(reason is None)
            a.setToolTip(reason or tr("Envoyer la taille {size}", size=size_name(s)))
            a.triggered.connect(lambda _c=False, cid=s.card_id: self.size_send_requested.emit(cid))

    def open_menu(self) -> None:
        if self.sizes and self.arrow.isEnabled():
            self.menu.popup(self.arrow.mapToGlobal(QPoint(self.arrow.width() - self.menu.sizeHint().width(),
                                                          self.arrow.height())))
