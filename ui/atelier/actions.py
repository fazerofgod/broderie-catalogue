"""Barre d'actions de l'Atelier, montée dans l'en-tête de la fenêtre (FilterBar.set_page_tools)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QToolButton, QWidget

from core.atelier.digitize import LetteringSource, VectorSource
from core.i18n import tr
from ui import style
from ui.theme import icons, tokens as tk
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
        self.import_btn = self._btn(lh, tr("Importer"), tr("Importer une image ou un SVG et le numériser"), page.import_dialog)
        self.export_btn = self._btn(lh, tr("Exporter"), tr("Exporter la page (broderie, PNG ou JPG)"), page.export_current)
        self.library_btn = self._btn(lh, tr("Bibliothèque"), tr("Enregistrer dans la bibliothèque"), page.save_library)
        self.send_btn = self._btn(lh, tr("Envoyer"), tr("Envoyer la page à la machine"), page.send_to_machine, "Ctrl+Return")
        self.send_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.copy_btn = self._btn(lh, tr("Copier"), tr("Copier l'objet sélectionné"), page.copy, QKeySequence.StandardKey.Copy)
        self.paste_btn = self._btn(lh, tr("Coller"), tr("Coller l'objet copié"), page.paste, QKeySequence.StandardKey.Paste)
        self.view3d_btn = self._btn(rh, "3D", tr("Aperçu 3D : rendu du fil en relief"), page.set_3d, checkable=True)
        self.convert_btn = self._btn(rh, tr("Convert"), tr("Modifier la vectorisation ou le lettrage de l'objet"),
                                     page.convert_selected)
        self.convert_btn.setVisible(False)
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
        self.size_label = QLabel()
        style.name(self.size_label, tr("Taille de la sélection"))
        rh.addWidget(self.size_label)
        self.angle.valueChanged.connect(page.set_angle)
        self.set_tokens(tk.for_palette(page.palette()))

    def set_tokens(self, t: tk.Tokens) -> None:
        self.send_btn.setIcon(icons.icon("send", t, 16))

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
        """Reflète sélection et unité : angle, taille W×H."""
        sel = self.page.selected()
        self.send_btn.setEnabled(self.page.can_send())
        self.angle.blockSignals(True)
        self.angle.setValue(sel[0].angle if len(sel) == 1 else 0)
        self.angle.blockSignals(False)
        self.angle.setEnabled(len(sel) == 1)
        vec = len(sel) == 1 and isinstance(sel[0].source, (VectorSource, LetteringSource))
        self.convert_btn.setVisible(vec)
        self.convert_btn.setEnabled(vec)
        if sel:
            bs = [o.bounds() for o in sel]
            x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
            x1, y1 = max(b[2] for b in bs), max(b[3] for b in bs)
            self.size_label.setText(fmt_size((x1 - x0) / 10, (y1 - y0) / 10, self.page.unit))
        else:
            self.size_label.setText("")
