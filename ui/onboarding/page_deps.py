"""Page 1 : dépendances Python."""
from __future__ import annotations

from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit, QProgressBar,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWizardPage)

from core import deps
from core.i18n import tr
from ui import style
from ui.context import AppContext


class DepsPage(QWizardPage):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self._auto_done = False                 # installation automatique déjà proposée pour cet affichage
        self._missing: list[str] = []
        self.setTitle(tr("Composants nécessaires"))
        self.setSubTitle(tr("Vérification des bibliothèques utilisées par l'application."))

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("Composant"), tr("Version"), tr("État"), tr("Niveau")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        style.name(self.table, tr("Composants : version et état"))
        self.install_btn = QPushButton(tr("Installer ce qui manque"))
        self.cancel_btn = QPushButton(tr("Annuler l'installation"))
        self.cancel_btn.setVisible(False)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setVisible(False)
        style.name(self.bar, tr("Progression de l'installation"))
        self.journal = QPlainTextEdit()
        self.journal.setReadOnly(True)
        self.journal.setMaximumBlockCount(500)
        style.name(self.journal, tr("Journal d'installation"))
        self.journal.setVisible(False)

        row = QHBoxLayout()
        row.addWidget(self.install_btn)
        row.addWidget(self.cancel_btn)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addWidget(self.info)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        lay.addWidget(self.bar)
        lay.addWidget(self.journal, 1)

        self.install_btn.clicked.connect(self.install_missing)
        self.cancel_btn.clicked.connect(self.cancel_install)
        svc = ctx.deps
        svc.message.connect(self._on_message)
        svc.state_changed.connect(self._on_state)

    def initializePage(self) -> None:
        self._auto_done = False
        if self._ctx.deps.running:              # installation du lancement en cours : on la suit
            self._sync_running()
        if deps.is_frozen():
            self.info.setText(tr("Les composants sont intégrés à l'application : aucune installation "
                                 "n'est nécessaire."))
        self.refresh()

    # --- vérification -----------------------------------------------------------
    def refresh(self) -> None:
        self.install_btn.setEnabled(False)
        self._ctx.runner.submit(lambda _ctx: (deps.check(), deps.check_model()), key="deps-check",
                                on_result=self._show, on_error=self._show_error)

    def _show_error(self, text: str) -> None:
        self.info.setText(tr("Vérification impossible : {err}", err=text))

    def _show(self, result) -> None:
        statuses, model = result
        self.table.setRowCount(len(statuses))
        self._missing = []
        for r, s in enumerate(statuses):
            if not s.installed:
                state = tr("Manquant")
            elif s.outdated:
                state = tr("À mettre à jour (attendue : {version})", version=s.expected)
            else:
                state = tr("Installé")
            if not s.installed or s.outdated:
                self._missing.append(s.package)
            level = tr("Requis") if s.required else tr("Optionnel")
            for col, text in enumerate((tr(s.package), s.version or "—", state, level)):
                self.table.setItem(r, col, QTableWidgetItem(text))
        frozen = deps.is_frozen()
        if not frozen:
            self.info.setText(tr("Tous les composants sont installés.") if not self._missing else
                              tr("Certains composants manquent ou ne sont pas à la bonne version."))
        if not model.installed:
            self.info.setText(self.info.text() + tr("\nModèle de reconnaissance visuelle absent ou illisible : "
                                                    "seuls les tags issus du nom des fichiers seront proposés."))
        if self._ctx.deps.restart_needed:
            self.info.setText(self.info.text() + tr("\nComposants installés : redémarrez l'application "
                                                    "pour qu'ils soient pris en compte."))
        self.install_btn.setVisible(not frozen)
        self.install_btn.setEnabled(bool(self._missing) and not self._ctx.deps.running)
        self.completeChanged.emit()
        self._maybe_auto()

    def _maybe_auto(self) -> None:
        """Réglage actif : installation lancée dès l'affichage s'il manque quelque chose (le bouton
        reste pour relancer après un échec)."""
        svc = self._ctx.deps
        if self._auto_done or not self._missing or svc.running or not svc.auto_enabled \
                or svc.already_tried():
            return
        self._auto_done = True
        self._start(None)

    # --- installation -----------------------------------------------------------
    def install_missing(self) -> None:
        if deps.is_frozen() or not self._missing or self._ctx.deps.running:
            return
        self._start(list(self._missing))

    def _start(self, packages: list[str] | None) -> None:
        self.journal.clear()
        if self._ctx.deps.start(packages):
            self._sync_running()

    def _sync_running(self) -> None:
        self.install_btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.bar.setVisible(True)
        self.journal.setVisible(True)

    def cancel_install(self) -> None:
        self._ctx.deps.cancel()

    def _on_message(self, text: str) -> None:
        self.journal.setVisible(True)
        self.journal.appendPlainText(text)

    def _on_state(self, state: str) -> None:
        if state == "running":
            self._sync_running()
            return
        self.cancel_btn.setVisible(False)
        self.bar.setVisible(False)
        self.refresh()
