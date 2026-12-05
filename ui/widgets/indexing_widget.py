"""Lancement, progression et annulation de l'indexation."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout,
                               QWidget)

from core.textutil import plural
from core.indexer import ScanResult
from ui import style
from ui.context import AppContext


def summarize(res: ScanResult) -> str:
    if res.cancelled:
        return f"Indexation annulée ({plural(res.files_seen, 'fichier traité', 'fichiers traités')})."
    text = f"Indexation terminée : {plural(res.files_seen, 'fichier', 'fichiers')}, {plural(res.new_patterns, 'nouveau motif', 'nouveaux motifs')}."
    if res.errors:
        text += f" {plural(res.errors, 'fichier', 'fichiers')} en erreur."
    ana = res.analysis
    if ana is not None:
        text += f" Analyse : {plural(ana.analyzed, 'motif', 'motifs')}"
        text += f", {plural(ana.errors, 'illisible', 'illisibles')}" if ana.errors else ""
        text += f", {plural(ana.unsupported, 'non prévisualisable', 'non prévisualisables')}." if ana.unsupported else "."
    if res.inaccessible:
        text += f" {plural(len(res.inaccessible), 'dossier inaccessible', 'dossiers inaccessibles')}."
    return text


class IndexingWidget(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.start_btn = QPushButton("Lancer l'indexation")
        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setVisible(False)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        style.name(self.bar, "Progression de l'indexation")
        self.status = QLabel()
        self.status.setWordWrap(True)
        style.name(self.status, "État de l'indexation")

        row = QHBoxLayout()
        row.addWidget(self.start_btn)
        row.addWidget(self.cancel_btn)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row)
        lay.addWidget(self.bar)
        lay.addWidget(self.status)

        self.start_btn.clicked.connect(self._start)
        self.cancel_btn.clicked.connect(ctx.indexing.cancel)
        ctx.indexing.started.connect(self._on_started)
        ctx.indexing.progress.connect(self._on_progress)
        ctx.indexing.phase_changed.connect(self._on_phase)
        ctx.indexing.finished.connect(self._on_finished)
        ctx.indexing.failed.connect(self._on_failed)
        if ctx.indexing.running:
            self._on_started()

    def _start(self) -> None:
        self._ctx.indexing.start()

    def _on_started(self) -> None:
        self.start_btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)
        self.status.setText("Indexation en cours…")

    def _on_phase(self, phase: str) -> None:
        self.bar.setRange(0, 0)
        self.status.setText(f"{phase} en cours…")

    def _on_progress(self, done: int, total: int, path: str) -> None:
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)
        phase = self._ctx.indexing.phase
        prefix = f"{phase} : " if phase == "Analyse" else ""
        self.status.setText(f"{prefix}{done} / {total} — {os.path.basename(path)}")

    def _idle(self) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setVisible(False)
        self.bar.setVisible(False)

    def _on_finished(self, res: ScanResult) -> None:
        self._idle()
        self.status.setText(summarize(res))

    def _on_failed(self, text: str) -> None:
        self._idle()
        self.status.setText(text)
