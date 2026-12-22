"""Barre flottante « Formes » (visible avec un outil de forme) et fenêtre de saisie d'une taille exacte."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QToolButton, QVBoxLayout)

from core.atelier.digitize import PathSource
from core.i18n import tr
from ui import popin, style
from ui.atelier.hint import MARGIN, Floating
from ui.atelier.scene import SHAPE_TOOLS, SIDES
from ui.atelier.toolbar import TIP_DELAY_MS, tool_specs
from ui.theme import icons
from ui.theme import tokens as tk

SIZE_RANGE = (0.5, 1000.0)          # mm : un côté plus petit ne se brode pas
INNER_RANGE = (10, 95)              # % du rayon de l'étoile (core.atelier.shapes borne à 0,10..0,95)


def _spin(rng: tuple[float, float], value: float, name: str, suffix: str = " mm") -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setRange(*rng)
    w.setDecimals(1)
    w.setSuffix(suffix)
    w.setValue(value)
    style.name(w, name)
    return w


class SizeDialog(QDialog):
    """Taille exacte d'une forme (clic sans glisser) : largeur × hauteur, côtés du polygone ou de l'étoile, creux de l'étoile."""

    def __init__(self, kind: str, count: int, inner: float, parent=None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(next(s.label for s in tool_specs() if s.name == kind))
        self.w = _spin(SIZE_RANGE, 20.0, tr("Largeur"))
        self.h = _spin((0.0, SIZE_RANGE[1]) if kind == "line" else SIZE_RANGE, 0.0 if kind == "line" else 20.0, tr("Hauteur"))
        self.count = QSpinBox()
        self.count.setRange(*SIDES)
        self.count.setValue(count)
        style.name(self.count, tr("Côtés ou branches"))
        self.inner = _spin(INNER_RANGE, round(inner * 100), tr("Creux de l'étoile"), " %")
        form = QFormLayout()
        form.addRow(tr("Largeur"), self.w)
        form.addRow(tr("Hauteur"), self.h)
        if kind in ("polygon", "star"):
            form.addRow(tr("Côtés ou branches"), self.count)
        if kind == "star":
            form.addRow(tr("Creux de l'étoile"), self.inner)
        cancel, ok = QPushButton(tr("Annuler")), QPushButton(tr("Créer"))
        ok.setProperty("role", "primary")
        for b in (cancel, ok):
            b.setAutoDefault(False)
            style.name(b, b.text())
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(row)
        popin.embed(self)


class ShapeBar(Floating):
    def __init__(self, page) -> None:
        super().__init__(page.view.viewport())
        self.page, self._busy, self.t = page, False, None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(4)
        self.group = QButtonGroup(self)
        self.btns: dict[str, QToolButton] = {}
        for s in (s for s in tool_specs() if s.name in SHAPE_TOOLS):
            b = QToolButton()
            b.setCheckable(True)
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setToolTip(s.label)
            b.setProperty("tooltip_delay_ms", TIP_DELAY_MS)
            style.name(b, s.label)
            b.clicked.connect(lambda _c=False, n=s.name: page.choose_tool(n))
            self.group.addButton(b)
            self.btns[s.name] = b
            lay.addWidget(b)
        self.count_lbl, self.count = QLabel(tr("Côtés")), QSpinBox()
        self.count.setRange(*SIDES)
        style.name(self.count, tr("Côtés ou branches"))
        self.inner_lbl, self.inner = QLabel(tr("Creux")), QSpinBox()
        self.inner.setRange(*INNER_RANGE)
        self.inner.setSuffix(" %")
        style.name(self.inner, tr("Creux de l'étoile"))
        self.w, self.h = _spin(SIZE_RANGE, 20.0, tr("Largeur")), _spin(SIZE_RANGE, 20.0, tr("Hauteur"))
        self.x_lbl = QLabel("×")
        for w in (self.count_lbl, self.count, self.inner_lbl, self.inner, self.w, self.x_lbl, self.h):
            lay.addWidget(w)
        self.count.valueChanged.connect(lambda v: page.set_shape_pref("shape_count", v))
        self.inner.valueChanged.connect(lambda v: page.set_shape_pref("shape_inner", v / 100))
        self.w.editingFinished.connect(self._apply_size)
        self.h.editingFinished.connect(self._apply_size)

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = t
        for n, b in self.btns.items():
            b.setIcon(icons.icon(next(s.icon for s in tool_specs() if s.name == n), t, 18))

    def _target(self):
        """L'objet dont la taille se règle ici : un seul objet tracé, sans rotation."""
        sel = self.page.selected()
        return sel[0] if len(sel) == 1 and isinstance(sel[0].source, PathSource) and not sel[0].locked and not sel[0].angle else None

    def _apply_size(self) -> None:
        if (o := self._target()) is not None:
            self.page.set_shape_size(o, self.w.value(), self.h.value())

    def set_gesture(self, on: bool) -> None:
        self._busy = on
        self.sync()

    def sync(self) -> None:
        tool = self.page.view.tool
        show = tool in SHAPE_TOOLS and not self._busy
        if show:
            self.btns[tool].setChecked(True)
            o = self._target()
            for w, on in ((self.count_lbl, tool in ("polygon", "star")), (self.count, tool in ("polygon", "star")),
                          (self.inner_lbl, tool == "star"), (self.inner, tool == "star"),
                          (self.w, o is not None), (self.x_lbl, o is not None), (self.h, o is not None)):
                w.setVisible(on)
            for w, v in ((self.count, self.page.view.shape_count), (self.inner, round(self.page.view.shape_inner * 100))):
                if w.value() != v:
                    w.blockSignals(True)
                    w.setValue(v)
                    w.blockSignals(False)
            if o is not None and not (self.w.hasFocus() or self.h.hasFocus()):
                cw, ch = self.page.source_size(o)
                for w, v in ((self.w, cw), (self.h, ch)):
                    w.blockSignals(True)
                    w.setValue(v)
                    w.blockSignals(False)
                self.h.setEnabled(ch > 1e-6)             # un trait horizontal n'a pas de hauteur
            self.adjustSize()
        self.fade(show)
        if show:
            self.place()

    def place(self) -> None:
        if not self.isHidden():
            vp = self.page.view.viewport()
            self.move(max((vp.width() - self.width()) // 2, 0), MARGIN)
