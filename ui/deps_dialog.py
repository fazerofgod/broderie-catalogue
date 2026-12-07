"""Fenêtre d'installation automatique des composants au lancement (mode source, non bloquante).

Le journal pip défile pendant l'installation (tâche de fond, `ctx.deps`) ; à la fin : « Redémarrer
maintenant ». Un composant REQUIS manquant ou à la mauvaise version rend la fenêtre modale (usage
normal impossible tant que ce n'est pas fait) ; les optionnels n'empêchent rien."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QProgressBar, QPushButton, QVBoxLayout, QWidget)

from core import deps
from core.i18n import tr
from ui import style
from ui.deps_service import CANCELLED, DONE, FAILED, RUNNING

_open: set = set()


def describe(p: deps.Plan) -> str:
    parts = []
    if p.required_missing:
        parts.append(tr("requis manquants : {names}", names=", ".join(p.required_missing)))
    if p.optional_missing:
        parts.append(tr("optionnels manquants : {names}", names=", ".join(p.optional_missing)))
    if p.outdated:
        parts.append(tr("à mettre à jour : {names}", names=", ".join(f"{n} {a} → {b}" for n, a, b in p.outdated)))
    return " ; ".join(parts)


class DepsDialog(QDialog):
    def __init__(self, ctx, plan: deps.Plan, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.plan = plan
        self.service = ctx.deps
        self.setWindowTitle(tr("Installation des composants"))
        self.setMinimumWidth(480)
        self.title = QLabel(tr("Installation des composants manquants…"))
        self.title.setProperty("role", "title")
        self.detail = QLabel(describe(plan))
        self.detail.setWordWrap(True)
        self.detail.setProperty("role", "secondary")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        style.name(self.bar, tr("Progression de l'installation"))
        self.journal = QPlainTextEdit()
        self.journal.setReadOnly(True)
        self.journal.setMaximumBlockCount(500)
        self.journal.setMinimumHeight(140)
        style.name(self.journal, tr("Journal d'installation"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.retry_btn = QPushButton(tr("Relancer l'installation"))
        self.restart_btn = QPushButton(tr("Redémarrer maintenant"))
        self.close_btn = QPushButton(tr("Fermer"))
        for b, name in ((self.cancel_btn, tr("Annuler l'installation")),
                        (self.retry_btn, tr("Relancer l'installation")),
                        (self.restart_btn, tr("Redémarrer maintenant")), (self.close_btn, tr("Fermer"))):
            b.setAutoDefault(False)
            style.name(b, name)
        self.cancel_btn.clicked.connect(self.service.cancel)
        self.retry_btn.clicked.connect(lambda: self.service.start())
        self.restart_btn.clicked.connect(lambda: self.service.restart_app(self._ctx))
        self.close_btn.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch(1)
        for b in (self.cancel_btn, self.retry_btn, self.close_btn, self.restart_btn):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        for w in (self.title, self.detail, self.bar, self.journal):
            lay.addWidget(w)
        lay.addLayout(row)
        if plan.blocks:
            self.setWindowModality(Qt.WindowModality.ApplicationModal)
        for line in self.service.lines:
            self.journal.appendPlainText(line)
        self.service.message.connect(self.journal.appendPlainText)
        self.service.state_changed.connect(self._refresh)
        self._refresh(self.service.state)

    def _refresh(self, state: str) -> None:
        running, done = state == RUNNING, state == DONE
        failed = state in (FAILED, CANCELLED)
        self.bar.setVisible(running)
        self.cancel_btn.setVisible(running)
        self.retry_btn.setVisible(failed)
        self.restart_btn.setVisible(done)
        self.close_btn.setVisible(not running)
        if done:
            self.title.setText(tr("Composants installés — redémarrez l'application"))
            self.restart_btn.setDefault(True)
        elif failed:
            self.title.setText(tr("L'installation des composants a échoué") if state == FAILED
                               else tr("Installation annulée"))
            self.detail.setText(describe(self.plan) + tr("\nUn accès réseau est nécessaire. Commande manuelle : ")
                                + deps.manual_command())
        else:
            self.title.setText(tr("Installation des composants manquants…"))

    def closeEvent(self, event) -> None:
        if self.service.running:           # pas de fermeture pendant pip : Annuler d'abord
            event.ignore()
            return
        super().closeEvent(event)

    def reject(self) -> None:
        if not self.service.running:
            super().reject()


def begin(ctx, parent: QWidget | None = None, on_dialog=None) -> None:
    """Mode source, réglage actif : si quelque chose manque ou diffère, ouvre la fenêtre et installe.

    Sans effet en application figée, réglage désactivé, ou installation déjà tentée avant un redémarrage."""
    if deps.is_frozen() or not ctx.deps.auto_enabled or ctx.deps.already_tried():
        return

    def show(p: deps.Plan) -> None:
        if not p.needs_install or ctx.deps.running:
            return
        dlg = DepsDialog(ctx, p, parent)
        _open.add(dlg)
        dlg.finished.connect(lambda *_a: _open.discard(dlg))
        if on_dialog is not None:
            on_dialog(dlg)
        ctx.deps.start()
        dlg.show()

    ctx.runner.submit(lambda _tc: deps.plan(), on_result=show, on_error=lambda *_a: None)
