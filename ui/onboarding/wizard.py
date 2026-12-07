"""Assistant de première utilisation."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QWidget, QWizard

from core.i18n import tr
from ui.context import KEY_ONBOARDING, AppContext
from ui.onboarding.page_deps import DepsPage
from ui.onboarding.page_folders import FoldersPage
from ui.onboarding.page_key import KeyPage
from ui.onboarding.page_summary import SummaryPage
from ui.onboarding.page_wifi import WifiPage

PAGE_DEPS, PAGE_FOLDERS, PAGE_KEY, PAGE_WIFI, PAGE_SUMMARY = range(5)


class OnboardingWizard(QWizard):
    # Émis une seule fois à la fermeture (terminé ou non) si les dossiers sources ont changé
    # sans qu'une indexation aboutie ne les couvre : la fenêtre principale lance alors le scan.
    scan_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx = ctx
        self._indexed = self._snapshot()        # dossiers couverts par la dernière indexation aboutie
        self._launched = self._indexed
        self._scan_emitted = False
        self.setWindowTitle(tr("Bienvenue dans Broderie Catalogue"))
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoCancelButtonOnLastPage, True)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setButtonText(QWizard.WizardButton.BackButton, tr("Retour"))
        self.setButtonText(QWizard.WizardButton.CancelButton, tr("Fermer"))
        self.setButtonText(QWizard.WizardButton.FinishButton, tr("Terminer"))
        self.setButtonLayout([QWizard.WizardButton.CancelButton, QWizard.WizardButton.Stretch,
                              QWizard.WizardButton.BackButton, QWizard.WizardButton.NextButton,
                              QWizard.WizardButton.CommitButton, QWizard.WizardButton.FinishButton])
        self.setPage(PAGE_DEPS, DepsPage(ctx))
        self.setPage(PAGE_FOLDERS, FoldersPage(ctx))
        self.setPage(PAGE_KEY, KeyPage(ctx))
        self.setPage(PAGE_WIFI, WifiPage(ctx))
        self.setPage(PAGE_SUMMARY, SummaryPage(ctx))
        self.resize(780, 640)
        self.currentIdChanged.connect(self._buttons)
        for sig in (ctx.indexing.started, ctx.indexing.finished, ctx.indexing.failed):
            sig.connect(self._buttons)
        self._buttons()
        ctx.indexing.started.connect(self._on_index_started)
        ctx.indexing.finished.connect(self._on_index_finished)
        self.finished.connect(self._on_closed)

    def _snapshot(self) -> tuple:
        return tuple(sorted(repr(f) for f in self._ctx.folders.list()))

    def _on_index_started(self) -> None:
        self._launched = self._snapshot()

    def _on_index_finished(self, *a) -> None:
        if a and getattr(a[0], "cancelled", False):
            return                              # scan annulé : les dossiers ne sont pas couverts
        self._indexed = self._launched

    def _on_closed(self, *_a) -> None:
        for sig, slot in ((self._ctx.indexing.started, self._on_index_started),
                          (self._ctx.indexing.finished, self._on_index_finished)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if not self._scan_emitted and self._snapshot() != self._indexed:
            self._scan_emitted = True
            self.scan_requested.emit()

    def event(self, e) -> bool:
        # QWizard se re-style en réponse à StyleChange, ce qui le redéclenche sans fin sous une feuille
        # de style globale (application figée au changement de thème) : traité comme un simple dialogue.
        if e.type() == QEvent.Type.StyleChange:
            return QDialog.event(self, e)
        return super().event(e)

    def _buttons(self, *_a) -> None:
        """« Continuer en arrière-plan » tant que l'indexation tourne sur la page des dossiers."""
        bg = self.currentId() == PAGE_FOLDERS and self._ctx.indexing.running
        self.setButtonText(QWizard.WizardButton.NextButton,
                           tr("Continuer en arrière-plan") if bg else tr("Continuer"))

    def accept(self) -> None:
        self._ctx.settings.set(KEY_ONBOARDING, True)
        super().accept()
