"""Page 2 : dossiers sources, emplacement des données et indexation."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWizardPage

from core import paths
from core.i18n import tr
from ui.context import AppContext
from ui.widgets.folders_widget import FoldersWidget
from ui.widgets.indexing_widget import IndexingWidget


class FoldersPage(QWizardPage):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self._prefilled = False
        self.setTitle(tr("Vos motifs"))
        self.setSubTitle(tr("Choisissez les dossiers à indexer, puis lancez l'indexation."))
        self.folders = FoldersWidget(ctx)
        self.indexing = IndexingWidget(ctx)
        self.note = QLabel(tr("L'indexation continue en arrière-plan si vous poursuivez l'assistant "
                              "ou si vous le fermez."))
        self.note.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addWidget(self.folders, 1)
        lay.addWidget(self.indexing)
        lay.addWidget(self.note)
        self.folders.changed.connect(self.completeChanged)

    def initializePage(self) -> None:
        # DEFAULT_SOURCE lu à l'exécution : prérempli seulement s'il existe et si la liste est vide.
        if not self._prefilled and not self._ctx.folders.list():
            self._prefilled = True
            if os.path.isdir(paths.DEFAULT_SOURCE):
                self.folders.add_folder(paths.DEFAULT_SOURCE)
