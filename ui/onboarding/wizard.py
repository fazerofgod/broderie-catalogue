"""Assistant de première utilisation."""
from __future__ import annotations

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QDialog, QWidget, QWizard

from ui.context import KEY_ONBOARDING, AppContext
from ui.onboarding.page_deps import DepsPage
from ui.onboarding.page_folders import FoldersPage
from ui.onboarding.page_key import KeyPage
from ui.onboarding.page_summary import SummaryPage
from ui.onboarding.page_wifi import WifiPage

PAGE_DEPS, PAGE_FOLDERS, PAGE_KEY, PAGE_WIFI, PAGE_SUMMARY = range(5)


class OnboardingWizard(QWizard):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.setWindowTitle("Bienvenue dans Broderie Catalogue")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoCancelButtonOnLastPage, True)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setButtonText(QWizard.WizardButton.BackButton, "Retour")
        self.setButtonText(QWizard.WizardButton.CancelButton, "Fermer")
        self.setButtonText(QWizard.WizardButton.FinishButton, "Terminer")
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
                           "Continuer en arrière-plan" if bg else "Continuer")

    def accept(self) -> None:
        self._ctx.settings.set(KEY_ONBOARDING, True)
        super().accept()
