"""Page finale : résumé de la configuration."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWizardPage

from ui import style
from ui.context import AppContext
from ui.dongle_service import MODE_NETWORK, MODE_SIMULATION
from ui.widgets.indexing_widget import summarize


class SummaryPage(QWizardPage):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self.setTitle("Tout est prêt")
        self.setSubTitle("Voici ce qui a été configuré. Tout reste modifiable dans Réglages.")
        self.text = QLabel()
        self.text.setWordWrap(True)
        style.name(self.text, "Résumé de la configuration")
        lay = QVBoxLayout(self)
        lay.addWidget(self.text)
        lay.addStretch(1)
        ctx.indexing.started.connect(self.refresh)
        ctx.indexing.finished.connect(self.refresh)
        ctx.dongle.state_changed.connect(self.refresh)

    def initializePage(self) -> None:
        self.refresh()

    def refresh(self, *_a) -> None:
        ctx, wiz = self._ctx, self.wizard()
        lines = []
        missing = getattr(wiz.page(0), "_missing", []) if wiz else []
        lines.append("Composants : " + ("tous installés." if not missing
                                         else "manquants : " + ", ".join(missing) + "."))
        n = len(ctx.folders.list())
        lines.append(f"Dossiers sources : {n}.")
        if ctx.indexing.running:
            lines.append("Indexation : en cours, elle se poursuit en arrière-plan.")
        elif ctx.indexing.last_result is not None:
            lines.append(summarize(ctx.indexing.last_result))
        else:
            lines.append("Indexation : non lancée.")
        mode = ctx.dongle.mode
        if mode == MODE_SIMULATION:
            lines.append("Clé : simulation (aucune vraie clé utilisée).")
        elif mode == MODE_NETWORK:
            lines.append(f"Clé : {ctx.dongle.url} — {ctx.dongle.state.label.lower()}.")
        else:
            lines.append("Clé : non configurée pour le moment.")
        wifi_sent = getattr(wiz.page(3), "sent", False) if wiz else False
        lines.append("Wi-Fi de la clé : " + ("demande envoyée" + (" (simulée)." if mode == MODE_SIMULATION else ".")
                                              if wifi_sent else "non configuré."))
        self.text.setText("\n\n".join(lines))
