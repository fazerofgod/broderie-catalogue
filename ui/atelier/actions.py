"""Barre d'actions de l'Atelier, montée dans l'en-tête de la fenêtre (FilterBar.set_page_tools)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QToolButton, QWidget

from core.i18n import tr
from ui import style
from ui.atelier.rulers import fmt_size


def _row() -> tuple[QWidget, QHBoxLayout]:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    return w, h


class ActionBar:
    """Deux conteneurs (`left`, `right`) à poser de part et d'autre de la recherche."""

    def __init__(self, page) -> None:
        self.page = page
        self.left, lh = _row()
        self.right, rh = _row()
        self.new_btn = self._btn(lh, tr("Nouveau"), tr("Nouvelle page dans le modèle courant"), page.add_page)
        self.open_btn = self._btn(lh, tr("Ouvrir"), tr("Ouvrir un fichier de broderie"), page.open_dialog)
        self.export_btn = self._btn(lh, tr("Exporter"), tr("Exporter la page (broderie, PNG ou JPG)"), page.export_current)
        self.copy_btn = self._btn(lh, tr("Copier"), tr("Copier l'objet sélectionné"), page.copy, QKeySequence.StandardKey.Copy)
        self.paste_btn = self._btn(lh, tr("Coller"), tr("Coller l'objet copié"), page.paste, QKeySequence.StandardKey.Paste)
        self.select_btn = self._btn(rh, tr("Sélection"), tr("Sélectionner et déplacer les objets ; sinon, déplacer la vue"),
                                    page.view.set_select_mode, checkable=True)
        self.select_btn.setChecked(True)
        self.center_btn = self._btn(rh, tr("Centrer"), tr("Centrer l'objet sélectionné dans le cadre"), page.center_selection)
        self.mirror_h_btn = self._btn(rh, tr("Miroir H"), tr("Miroir horizontal"), lambda: page.mirror("h"))
        self.mirror_v_btn = self._btn(rh, tr("Miroir V"), tr("Miroir vertical"), lambda: page.mirror("v"))
        self.angle = QDoubleSpinBox()
        self.angle.setRange(-360, 360)
        self.angle.setDecimals(1)
        self.angle.setSuffix("°")
        self.angle.setKeyboardTracking(False)
        self.angle.setToolTip(tr("Rotation de l'objet sélectionné, en degrés"))
        style.name(self.angle, tr("Rotation"))
        rh.addWidget(self.angle)
        self.unit_btn = self._btn(rh, "mm", tr("Basculer entre millimètres et centimètres"), page.toggle_unit)
        self.size_label = QLabel()
        style.name(self.size_label, tr("Taille de la sélection"))
        rh.addWidget(self.size_label)
        self.angle.valueChanged.connect(page.set_angle)

    @staticmethod
    def _btn(layout: QHBoxLayout, text: str, tip: str, slot, key=None, checkable: bool = False) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip + (f" ({QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)})" if key else ""))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        b.setCheckable(checkable)
        b.setAutoRaise(True)
        style.name(b, text, tip)
        if checkable:
            b.toggled.connect(slot)
        else:
            b.clicked.connect(lambda _c=False: slot())
        layout.addWidget(b)
        return b

    def sync(self) -> None:
        """Reflète sélection et unité : angle, taille W×H, libellé du bouton d'unité."""
        sel = self.page.selected()
        self.unit_btn.setText(self.page.unit)
        self.angle.blockSignals(True)
        self.angle.setValue(sel[0].angle if len(sel) == 1 else 0)
        self.angle.blockSignals(False)
        self.angle.setEnabled(len(sel) == 1)
        if sel:
            bs = [o.bounds() for o in sel]
            x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
            x1, y1 = max(b[2] for b in bs), max(b[3] for b in bs)
            self.size_label.setText(fmt_size((x1 - x0) / 10, (y1 - y0) / 10, self.page.unit))
        else:
            self.size_label.setText("")
