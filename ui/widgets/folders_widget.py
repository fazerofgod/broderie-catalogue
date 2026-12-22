"""Dossiers sources + emplacement des données (assistant et réglages)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from core import paths
from core.i18n import tr
from ui import popin, style
from ui.widgets.fit_list import FitList
from ui.context import AppContext


class FoldersWidget(QWidget):
    changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.confirm_existing = self._ask_existing      # remplaçable (tests hors écran)
        self.list = FitList()
        style.name(self.list, tr("Dossiers sources"))
        self.add_btn = QPushButton(tr("Ajouter…"))
        self.remove_btn = QPushButton(tr("Retirer"))
        self.remove_btn.setEnabled(False)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setAccessibleName(tr("Message sur les dossiers"))

        self.data_label = QLabel()
        self.data_label.setWordWrap(True)
        self.data_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style.name(self.data_label, tr("Emplacement des données"))
        self.data_btn = QPushButton(tr("Choisir…"))
        style.name(self.data_btn, tr("Choisir l'emplacement des données"))
        self.data_reset = QPushButton(tr("Emplacement par défaut"))

        row = QHBoxLayout()
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        data_box = QWidget()                     # sous-bloc sans cadre : la carte du groupe suffit
        dl = QVBoxLayout(data_box)
        dl.setContentsMargins(0, 8, 0, 0)
        cap = QLabel(tr("Emplacement des données"))
        cap.setProperty("role", "strong")
        dl.addWidget(cap)
        dl.addWidget(self.data_label)
        dl.addWidget(style.secondary_label(tr(
            "Base du catalogue, aperçus et carte SD simulée. Changer d'emplacement crée un "
            "nouveau catalogue, reconstruit par une nouvelle analyse de vos motifs.")))
        drow = QHBoxLayout()
        drow.addWidget(self.data_btn)
        drow.addWidget(self.data_reset)
        drow.addStretch(1)
        dl.addLayout(drow)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(tr("Dossiers contenant vos motifs de broderie :")))
        lay.addWidget(self.list)
        lay.addLayout(row)
        lay.addWidget(self.feedback)
        lay.addWidget(data_box)

        self.add_btn.clicked.connect(self.choose_folder)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.list.itemSelectionChanged.connect(self._sel)
        self.data_btn.clicked.connect(self.choose_data_dir)
        self.data_reset.clicked.connect(lambda: self.set_data_dir(None))
        ctx.database_changed.connect(self.refresh)
        ctx.indexing.started.connect(self._busy_changed)
        ctx.indexing.finished.connect(self._busy_changed)
        ctx.indexing.failed.connect(self._busy_changed)
        self.refresh()

    # --- affichage -----------------------------------------------------------
    def refresh(self) -> None:
        self.list.clear()
        for f in self._ctx.folders.list():
            it = QListWidgetItem(Path(f.path).name or f.path)
            it.setToolTip(f.path)
            it.setData(Qt.ItemDataRole.UserRole, f.path)
            self.list.addItem(it)
        d = paths.data_dir()
        self.data_label.setText(d.name or str(d))
        self.data_label.setToolTip(str(d))
        self._sel()

    def _sel(self) -> None:
        self.remove_btn.setEnabled(bool(self.list.selectedItems()) and not self._ctx.indexing.running)

    def _busy_changed(self, *_a) -> None:
        busy = self._ctx.indexing.running
        for b in (self.data_btn, self.data_reset):
            b.setEnabled(not busy)
        self._sel()

    def _say(self, text: str) -> None:
        self.feedback.setText(text)

    # --- actions -------------------------------------------------------------
    def choose_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Ajouter un dossier source"))
        if d:
            self.add_folder(d)

    def add_folder(self, path: str) -> bool:
        err = self._ctx.add_source(path)
        self._say(err or "")
        self.refresh()
        if not err:
            self.changed.emit()
        return err is None

    def remove_selected(self) -> None:
        if self._ctx.indexing.running:
            self._say(tr("Une analyse est en cours : annulez-la avant de retirer un dossier."))
            return
        items = {i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()}
        for f in self._ctx.folders.list():
            if f.path in items:
                self._ctx.folders.remove(f.id)
        self._say("")
        self.refresh()
        self.changed.emit()

    def choose_data_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Emplacement des données"))
        if d:
            self.set_data_dir(d)

    def _ask_existing(self, target) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, tr("Base existante"),
                          tr("Une base du catalogue existe déjà dans « {target} ». "
                             "Voulez-vous l'utiliser telle quelle (la base actuelle ne sera pas "
                             "supprimée) ?", target=target), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                          self)
        box.button(QMessageBox.StandardButton.Yes).setText(tr("Utiliser cette base"))
        box.button(QMessageBox.StandardButton.No).setText(tr("Annuler"))
        popin.embed(box)
        return box.exec() == QMessageBox.StandardButton.Yes

    def set_data_dir(self, path: str | None) -> bool:
        err = self._ctx.change_data_dir(path, self.confirm_existing)
        self._say(err or tr("Emplacement des données mis à jour."))
        self.refresh()
        if not err:
            self.changed.emit()
        return err is None
