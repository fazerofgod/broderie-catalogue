"""Popin « Exporter en plusieurs formats » : formats cochés (mémorisés) et dossier de destination."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from core.atelier.io import MULTI_FORMATS
from core.i18n import tr
from ui import dialogs, popin, style

KEY_FORMATS = "atelier_multi_formats"


class MultiExportDialog(QDialog):
    def __init__(self, settings, folder: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.setWindowTitle(tr("Exporter en plusieurs formats"))
        saved = str(settings.get(KEY_FORMATS, "") or "").split(",")
        chosen = [f for f in saved if f in MULTI_FORMATS] or ["exp"]
        self.boxes = {f: QCheckBox(f.upper() + (" (+ INF + BMP)" if f == "exp" else "")) for f in MULTI_FORMATS}
        for f, b in self.boxes.items():
            b.setChecked(f in chosen)
            style.name(b, b.text())
            b.toggled.connect(self._sync)
        self.folder_edit = QLineEdit(folder)
        style.name(self.folder_edit, tr("Dossier de destination"))
        browse = QPushButton(tr("Parcourir…"))
        style.name(browse, browse.text())
        browse.clicked.connect(self._browse)
        note = QLabel(tr("HUS, PCS, VIP, EMB et ART ne peuvent pas être générés."))
        note.setWordWrap(True)
        cancel, self.ok_btn = QPushButton(tr("Annuler")), QPushButton(tr("Exporter"))
        self.ok_btn.setProperty("role", "primary")
        for b in (cancel, self.ok_btn):
            b.setAutoDefault(False)
            style.name(b, b.text())
        cancel.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)
        row, buttons = QHBoxLayout(), QHBoxLayout()
        row.addWidget(self.folder_edit, 1)
        row.addWidget(browse)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok_btn)
        lay = QVBoxLayout(self)
        for b in self.boxes.values():
            lay.addWidget(b)
        lay.addWidget(QLabel(tr("Dossier de destination")))
        lay.addLayout(row)
        lay.addWidget(note)
        lay.addLayout(buttons)
        self.setMinimumWidth(420)
        self._sync()
        popin.embed(self)

    def _sync(self) -> None:
        self.ok_btn.setEnabled(bool(self.formats()))

    def _browse(self) -> None:
        d = dialogs.pick_dir(self, tr("Dossier de destination"), self.folder())
        if d:
            self.folder_edit.setText(d)

    def formats(self) -> list[str]:
        return [f for f, b in self.boxes.items() if b.isChecked()]

    def folder(self) -> str:
        return self.folder_edit.text().strip()

    def accept(self) -> None:
        self._settings.set(KEY_FORMATS, ",".join(self.formats()))
        super().accept()
