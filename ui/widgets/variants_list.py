"""Variantes d'extension d'un motif : une ligne par fichier, dépliable sur ses paramètres."""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFormLayout, QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from core import i18n
from core.i18n import tr, trn
from core.models import Motif
from ui import anim, style
from ui.theme import icons, tokens as tk
from ui.widgets.cards import dims_text


def size_text(n: int | None) -> str:
    if n is None:
        return "—"
    return (tr("{n} o", n=n) if n < 1024 else tr("{n} Ko", n=f"{n / 1024:.0f}") if n < 1024 * 1024
            else tr("{n} Mo", n=f"{n / 1048576:.1f}"))


def number(n: int | None) -> str:
    return "—" if n is None else f"{n:,}".replace(",", "\u202f" if i18n.language() == "fr" else ",")


def first_path(m: Motif) -> str:
    p = next((p for p in m.paths if not p.missing), None)
    return p.abs_path if p else ""


def parameters(m: Motif) -> list[tuple[str, str]]:
    """Paramètres propres à une variante, dans l'ordre d'affichage."""
    rows = [("Dimensions", dims_text(m) or "—"), ("Points", number(m.stitch_count)),
            ("Couleurs", number(m.color_count)), ("Changements", number(m.color_changes)),
            ("Sauts", number(m.jump_count)), ("Coupes", number(m.trim_count)), ("Poids", size_text(m.file_size)),
            ("Fichier", os.path.basename(first_path(m)) or tr("introuvable"))]
    note = m.parse_error or m.parse_warning
    if note:
        rows.append(("Remarque", tr(note)))
    return rows


class ColorStrip(QWidget):
    """Rangée compacte de pastilles de couleurs (lecture seule), « +n » au-delà de MAX."""
    MAX, D, GAP = 16, 10, 3

    def __init__(self, colors, t: tk.Tokens) -> None:
        super().__init__()
        self._rgb = [c.rgb & 0xFFFFFF for c in colors]
        self._t = t
        n = min(len(self._rgb), self.MAX)
        self.setFixedHeight(self.D + 4)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setToolTip(trn(len(self._rgb), "{n} couleur : ", "{n} couleurs : ") + ", ".join(f"#{r:06x}" for r in self._rgb[:self.MAX])
                        + (" …" if len(self._rgb) > n else ""))
        style.name(self, tr("{n} couleurs de la variante", n=len(self._rgb)))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(tk.qcolor(self._t.text2))
        y, x = 2, 1
        for rgb in self._rgb[:self.MAX]:
            p.setBrush(tk.qcolor(f"#{rgb:06x}"))
            p.drawEllipse(QRectF(x + .5, y + .5, self.D - 1, self.D - 1))
            x += self.D + self.GAP
        if len(self._rgb) > self.MAX:
            p.drawText(int(x), 0, 40, self.height(), Qt.AlignmentFlag.AlignVCenter, f"+{len(self._rgb) - self.MAX}")
        p.end()


class VariantRow(QFrame):
    reveal_requested = Signal(str)
    clicked = Signal(int)

    def __init__(self, m: Motif, t: tk.Tokens, colors=None) -> None:
        super().__init__()
        self.motif = m
        self.selected = False
        self.setProperty("role", "card")
        badge = QLabel(m.format.upper())
        badge.setProperty("role", "formatExp" if m.format == "exp" else "format")
        info = " · ".join(x for x in (dims_text(m), tr("{n} pts", n=number(m.stitch_count))
                                      if m.stitch_count is not None else "") if x)
        if not m.previewable:
            info = tr("Non lisible · {size}", size=size_text(m.file_size))
        self.summary = QLabel(info)
        self.summary.setProperty("role", "secondary")
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary.setToolTip(info)
        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setIconSize(QSize(12, 12))
        self.toggle.setFixedSize(style.HIT, style.HIT)
        self._t = t
        style.name(self.toggle, tr("Paramètres de la variante {fmt}", fmt=m.format.upper()))
        self.toggle.toggled.connect(self.set_open)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        head.addWidget(badge)
        head.addWidget(self.summary, 1)
        head.addWidget(self.toggle)
        self.details = QWidget()
        form = QFormLayout(self.details)
        form.setContentsMargins(0, 4, 0, 2)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(2)
        form.setHorizontalSpacing(10)
        for cap, val in parameters(m):
            c = QLabel(tr(cap))
            c.setProperty("role", "secondary")
            if cap == "Couleurs" and colors:
                form.addRow(c, ColorStrip(colors, t))
                continue
            v = QLabel(val)
            v.setProperty("role", "small")
            v.setWordWrap(True)
            v.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(c, v)
        path = first_path(m)
        if path:
            b = QToolButton()
            b.setText(tr("Voir la source"))
            b.setIcon(icons.icon("reveal", t, 14))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            style.name(b, tr("Voir la source de la variante {fmt}", fmt=m.format.upper()))
            b.clicked.connect(lambda: self.reveal_requested.emit(path))
            form.addRow(b)
        self.details.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 5, 5)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.details)
        self._collapser = anim.Collapser(self.details)
        self._sync()

    def _sync(self) -> None:
        on = self.toggle.isChecked()
        self.toggle.setIcon(icons.icon("chevron-down" if on else "chevron-right", self._t, 12))
        self.toggle.setToolTip(tr("Masquer les paramètres") if on else tr("Afficher les paramètres"))

    def set_open(self, on: bool) -> None:
        self._collapser.set_open(on)
        self._sync()

    def set_selected(self, on: bool) -> None:
        self.selected = on
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            was_open = self.toggle.isChecked()
            self.clicked.emit(self.motif.id)              # la sélection ouvre déjà la ligne (Properties._on_variant_selected)
            head = e.position().y() <= self.toggle.geometry().bottom() + 4
            if head and self.toggle.isChecked() == was_open:   # sinon on refermerait aussitôt ce qui vient de s'ouvrir
                self.toggle.toggle()
            e.accept()
            return
        super().mousePressEvent(e)


class VariantsList(QWidget):
    reveal_requested = Signal(str)
    variant_selected = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self.rows: list[VariantRow] = []
        self._t: tk.Tokens = tk.JOUR
        self._variants: list[Motif] = []
        self._colors: dict = {}
        self.selected_id: int | None = None
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        style.name(self, tr("Variantes du motif"), tr("Clic ou flèches haut/bas pour choisir une variante"))

    def set_tokens(self, t) -> None:
        self._t = t
        self.show_variants(self._variants, self._colors)

    def select(self, vid: int | None, emit: bool = False) -> None:
        if vid is not None and not any(r.motif.id == vid for r in self.rows):
            vid = None
        self.selected_id = vid
        for r in self.rows:
            r.set_selected(r.motif.id == vid)
        if emit and vid is not None:
            self.variant_selected.emit(vid)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.rows:
            ids = [r.motif.id for r in self.rows]
            cur = ids.index(self.selected_id) if self.selected_id in ids else (-1 if e.key() == Qt.Key.Key_Down else 0)
            self.select(ids[max(0, min(len(ids) - 1, cur + (1 if e.key() == Qt.Key.Key_Down else -1)))], emit=True)
            return
        super().keyPressEvent(e)

    def show_variants(self, variants: list[Motif], colors: dict | None = None) -> None:
        opened = {r.motif.id for r in self.rows if r.toggle.isChecked()}
        for r in self.rows:
            self._lay.removeWidget(r)
            r.hide()
            r.deleteLater()
        self._variants = list(variants)
        self._colors = colors or {}
        self.rows = []
        for m in self._variants:
            row = VariantRow(m, self._t, self._colors.get(m.id))
            row.reveal_requested.connect(self.reveal_requested)
            row.clicked.connect(lambda vid: (self.setFocus(Qt.FocusReason.MouseFocusReason),
                                             self.select(vid, emit=True)))
            self._lay.addWidget(row)
            self.rows.append(row)
            if m.id in opened:
                row.toggle.setChecked(True)
        self.select(self.selected_id)
