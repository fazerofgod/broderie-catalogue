"""« Fichiers sur la clé… » : liste, rafraîchir, suppression confirmée (Annuler par défaut)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core.textutil import plural
from ui import dialogs, style
from ui.widgets.send_dialog import human_size


class KeyFilesDialog(QDialog):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx = ctx
        self.setWindowTitle("Fichiers sur la clé")
        self.resize(560, 420)
        self.simulated = ctx.dongle.simulated
        self.badge = QLabel("SIMULATION")
        self.badge.setProperty("role", "simbadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setVisible(self.simulated)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Nom", "Taille", "Empreinte"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        style.name(self.table, "Fichiers présents sur la clé")
        self.refresh_btn = QPushButton("Rafraîchir")
        self.delete_btn = QPushButton("Supprimer…")
        self.close_btn = QPushButton("Fermer")
        self.delete_btn.setEnabled(False)
        self.refresh_btn.clicked.connect(self.refresh)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.close_btn.clicked.connect(self.accept)
        self.table.itemSelectionChanged.connect(
            lambda: self.delete_btn.setEnabled(bool(self.table.selectedItems()) and not self._ctx.sending))
        row = QHBoxLayout()
        row.addWidget(self.refresh_btn)
        row.addWidget(self.delete_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(self.badge)
        lay.addWidget(self.status)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        self.refresh()

    def _run(self, job, done, label: str) -> None:
        self.status.setText(label)
        self.refresh_btn.setEnabled(False)
        ctx = self._ctx

        def work(_c):
            client = ctx.dongle.make_client()
            try:
                return job(client)
            finally:
                client.close()

        ctx.runner.submit(work, key="key-files", on_result=done,
                          on_error=lambda m: self.status.setText(f"Impossible de joindre la clé : {m}"),
                          on_finished=lambda: self.refresh_btn.setEnabled(True))

    def refresh(self) -> None:
        if self._ctx.dongle.url is None:
            self.status.setText("Aucune clé configurée.")
            return
        self._run(lambda cl: cl.files(), self._show, "Lecture de la liste…")

    def _show(self, files) -> None:
        self.table.setRowCount(len(files))
        # .EXP puis ses compagnons .INF/.BMP juste dessous (même radical) ; le reste en ordre alphabétique
        order = {".EXP": 0, ".INF": 1, ".BMP": 2}
        files = sorted(files, key=lambda x: (x.name.rsplit(".", 1)[0].casefold(),
                                             order.get(x.name[-4:].upper(), 3), x.name.casefold()))
        for r, f in enumerate(files):
            for col, text in enumerate((f.name, human_size(f.size), (f.sha256 or "")[:12])):
                it = QTableWidgetItem(text)
                if col == 1:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, col, it)
        self.status.setText(f"{plural(len(files), 'fichier', 'fichiers')} sur la clé.")
        self.delete_btn.setEnabled(False)

    def selected_name(self) -> str | None:
        rows = self.table.selectionModel().selectedRows()
        return self.table.item(rows[0].row(), 0).text() if rows else None

    def delete_selected(self) -> bool:
        name = self.selected_name()
        if not name or self._ctx.sending:
            return False
        if not dialogs.confirm(self, "Supprimer de la clé",
                               f"Supprimer « {name} » de la clé ?",
                               "Le fichier sera effacé de la carte SD de la clé (pas de votre catalogue).",
                               "Supprimer", "Annuler"):
            return False
        self._run(lambda cl: (cl.delete(name), cl.files())[1], self._show, f"Suppression de {name}…")
        return True
