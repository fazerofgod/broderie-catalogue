"""Onglet Activité : file d'envoi de la session et derniers envois enregistrés."""
from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QToolButton, QVBoxLayout, QWidget

from ui import send_queue as sq, style
from ui.theme import icons, tokens as tk

HISTORY = 30
STATUS = {sq.WAITING: "En attente", sq.SENDING: "Envoi en cours", sq.DONE: "Envoyé", sq.FAILED: "Échec",
          sq.CANCELLED: "Annulé"}
PAST = {"ok": "Envoyé", "failed": "Échec", "cancelled": "Annulé", "unknown": "Résultat incertain", "running": "En cours"}


def when(iso: str) -> str:
    try:
        d = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return iso
    return d.strftime("%H:%M") if d.date() == datetime.now().date() else d.strftime("%d/%m à %H:%M")


class JobRow(QFrame):
    def __init__(self, job: sq.Job, queue: sq.SendQueue, t: tk.Tokens) -> None:
        super().__init__()
        self.job = job
        self.setProperty("role", "card")
        self.title = QLabel(job.title + ("  · simulation" if job.simulated else ""))
        self.title.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        style.name(self.bar, f"Progression : {job.title}")
        self.cancel = QToolButton()
        self.cancel.setIcon(icons.icon("x", t, 12))
        self.cancel.setIconSize(QSize(12, 12))
        self.cancel.setFixedSize(style.HIT, style.HIT)
        style.name(self.cancel, f"Annuler : {job.title}")
        self.cancel.setToolTip("Annuler")
        self.cancel.clicked.connect(lambda: queue.cancel(job))
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.title, 1)
        head.addWidget(self.cancel, 0, Qt.AlignmentFlag.AlignTop)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 6, 8)
        lay.setSpacing(3)
        lay.addLayout(head)
        lay.addWidget(self.status)
        lay.addWidget(self.bar)
        self.refresh()

    def refresh(self) -> None:
        j = self.job
        self.status.setText(STATUS[j.status] + (f" · {j.detail}" if j.detail else ""))
        self.status.setProperty("role", {sq.DONE: "success", sq.FAILED: "danger"}.get(j.status, "secondary"))
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.bar.setVisible(j.status == sq.SENDING)
        self.bar.setRange(0, max(j.total, 0))
        self.bar.setValue(j.done)
        self.cancel.setVisible(j.active)


class ActivityPanel(QWidget):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._t: tk.Tokens = tk.JOUR
        self.rows: list[JobRow] = []
        inner = QWidget()
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(14, 10, 14, 12)
        self._lay.setSpacing(6)
        head = QHBoxLayout()
        cap = QLabel("File d'attente")
        cap.setProperty("role", "caption")
        self.clear_btn = QToolButton()
        self.clear_btn.setText("Retirer")
        self.clear_btn.setToolTip("Retirer les envois terminés de la liste")
        style.name(self.clear_btn, "Retirer les envois terminés de la liste")
        self.clear_btn.clicked.connect(ctx.queue.clear_finished)
        head.addWidget(cap, 1)
        head.addWidget(self.clear_btn)
        self._lay.addLayout(head)
        self.jobs_box = QVBoxLayout()
        self.jobs_box.setSpacing(6)
        self._lay.addLayout(self.jobs_box)
        self.empty = QLabel("Aucun envoi dans cette session.")
        self.empty.setProperty("role", "secondary")
        self._lay.addWidget(self.empty)
        past = QLabel("Derniers envois")
        past.setProperty("role", "caption")
        past.setContentsMargins(0, 12, 0, 0)
        self._lay.addWidget(past)
        self.history = QLabel()
        self.history.setProperty("role", "secondary")
        self.history.setWordWrap(True)
        self.history.setTextFormat(Qt.TextFormat.PlainText)
        style.name(self.history, "Derniers envois enregistrés")
        self._lay.addWidget(self.history)
        self._lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        ctx.queue.changed.connect(self.refresh)
        ctx.queue.progressed.connect(self._progress)
        self._later = QTimer(self)                  # l'historique est écrit par le thread d'envoi
        self._later.setSingleShot(True)
        self._later.setInterval(80)
        self._later.timeout.connect(self.refresh_history)
        self.refresh()

    def set_tokens(self, t) -> None:
        self._t = t
        self._rebuild()

    def _progress(self) -> None:
        for r in self.rows:
            if r.job.status == sq.SENDING:
                r.refresh()

    def refresh(self) -> None:
        if [r.job for r in self.rows] != list(reversed(self._ctx.queue.jobs)):
            self._rebuild()
        else:
            for r in self.rows:
                r.refresh()
        self._later.start()

    def _rebuild(self) -> None:
        for r in self.rows:
            self.jobs_box.removeWidget(r)
            r.hide()
            r.deleteLater()
        self.rows = [JobRow(j, self._ctx.queue, self._t) for j in reversed(self._ctx.queue.jobs)]
        for r in self.rows:
            self.jobs_box.addWidget(r)
        self.empty.setVisible(not self.rows)
        self.clear_btn.setVisible(any(not j.active for j in self._ctx.queue.jobs))

    def refresh_history(self) -> None:
        try:
            recs = self._ctx.history.recent(HISTORY)
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            return
        lines = [f"{when(r.started_at)}  {r.remote_name}\n{PAST.get(r.status, r.status)}"
                 + (" · simulation" if r.simulated else "") for r in recs]
        self.history.setText("\n\n".join(lines) if lines else "Aucun envoi enregistré.")
