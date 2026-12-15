"""Fiche de mise à jour du logiciel de la clé par le Wi-Fi : Préparation › Envoi › Redémarrage › Vérification."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from core import firmware_update as fu
from core.i18n import tr
from ui import popin
from ui import style
from ui.widgets.send_dialog import _repolish

def _steps() -> tuple:
    return ((fu.PREPARE, tr("Préparation")), (fu.SEND, tr("Envoi")), (fu.REBOOT, tr("Redémarrage")), (fu.VERIFY, tr("Vérification")))


TIMEOUT_S = 180                  # un retour arrière automatique de la clé prend ~90 s avant de redémarrer


class KeyUpdateDialog(QDialog):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.running = False
        self.cancellable = False
        self.ok = False
        self.setWindowTitle(tr("Mettre à jour la clé"))
        self.setModal(True)
        self.setMinimumWidth(460)
        ku = ctx.key_update
        self.title = QLabel(tr("Logiciel de la clé : {installed} → {available}", installed=ku.installed, available=ku.available))
        self.title.setProperty("role", "section")
        self.steps = QLabel()
        style.name(self.steps, tr("Étapes de la mise à jour"))
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        style.name(self.bar, tr("Envoi du logiciel"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setProperty("role", "tone")
        style.name(self.status, tr("État de la mise à jour"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.retry_btn = QPushButton(tr("Réessayer"))
        self.close_btn = QPushButton(tr("Fermer"))
        for b in (self.cancel_btn, self.retry_btn, self.close_btn):
            b.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self._cancel)
        self.retry_btn.clicked.connect(self.start)
        self.close_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        for b in (self.cancel_btn, self.retry_btn, self.close_btn):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.steps)
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addLayout(row)
        self._show_stage(None)
        popin.embed(self)

    def _set(self, text: str, tone: str = "neutral") -> None:
        self.status.setText(text)
        self.status.setProperty("tone", tone)
        _repolish(self.status)

    def _show_stage(self, stage: str | None) -> None:
        self.steps.setText(" › ".join(f"<b>{label}</b>" if key == stage else label for key, label in _steps()))
        self.cancellable = self.running and stage in (fu.PREPARE, fu.SEND)
        self.cancel_btn.setVisible(self.running)
        self.cancel_btn.setEnabled(self.cancellable)
        self.retry_btn.setVisible(False)
        self.close_btn.setVisible(not self.running)
        if stage in (fu.REBOOT, fu.VERIFY):
            self.bar.setRange(0, 0)

    def start(self) -> None:
        ctx = self._ctx
        if ctx.key_busy or ctx.sending:
            self._set(tr("La clé est occupée par un envoi : réessayez à sa fin."), "warn")
            self._show_stage(None)
            self.retry_btn.setVisible(True)
            return
        self.running, self.ok = True, False
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self._set(tr("Préparation du logiciel…"))
        self._show_stage(fu.PREPARE)
        ctx.key_busy = True
        ctx.dongle.suspend()
        expected = ctx.key_update.expected

        def work(tc):
            return fu.run_update(ctx.dongle.make_client, lambda d, t: tc.progress(d, t, ""), tc.cancel,
                                 tc.message, expected, timeout_s=TIMEOUT_S, stage=tc.event)

        def finished():                         # avant tout accès au widget (peut être détruit)
            ctx.key_busy = False
            ctx.dongle.resume()
            self._finished()

        worker = ctx.runner.submit(work, key="key-update", on_result=self._done, on_error=self._failed,
                                   on_progress=self._progress, on_message=lambda t: self._set(t),
                                   on_event=self._show_stage, on_finished=finished)
        self._worker = worker
        if worker is None:                      # exécuteur fermé
            finished()

    def _progress(self, done: int, total: int, _text: str) -> None:
        pct = done * 100 // total if total else 0
        self.bar.setValue(pct)
        self._set(tr("Envoi du logiciel à la clé… {pct} %", pct=pct))
        if done >= total:                       # image envoyée : plus d'annulation possible
            self.cancellable = False
            self.cancel_btn.setEnabled(False)

    def _done(self, version: str) -> None:
        self.ok = True
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        text = tr("Logiciel de la clé à jour ({version})", version=fu.short_version(version))
        self.title.setText(text)
        self._set(f"✓ {text}", "ok")

    def _failed(self, message: str) -> None:
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self._set(message, "error")

    def _finished(self) -> None:
        self.running = self.cancellable = False
        self._show_stage(None)
        self.retry_btn.setVisible(not self.ok)

    def _cancel(self) -> None:
        w = getattr(self, "_worker", None)
        if self.cancellable and w is not None:
            w.cancel()
            self._set(tr("Annulation…"))

    def reject(self) -> None:
        if self.running:
            self._cancel()                      # Échap : annule si c'est encore possible, sinon la mise à jour continue
            return
        super().reject()
