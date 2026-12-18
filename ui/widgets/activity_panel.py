"""Onglet Activité : file d'envoi de la session et derniers envois enregistrés."""
from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QScrollArea,
                               QToolButton, QVBoxLayout, QWidget)

from core import embroidery, spools, work_order
from core.i18n import tr, trn
from core.repos import EmbroideryLogRepo, WorkQueueRepo
from ui import dialogs, send_queue as sq, style, workflow_actions as wf
from ui.widgets.embroidered_dialog import deduction_text
from ui.theme import icons, tokens as tk
from ui.widgets.flow import FlowLayout

HISTORY = 30


def _status() -> dict:
    return {sq.WAITING: tr("En attente"), sq.SENDING: tr("Envoi en cours"), sq.DONE: tr("Envoyé"), sq.FAILED: tr("Échec"),
              sq.CANCELLED: tr("Annulé")}


def _past() -> dict:
    return {"ok": tr("Envoyé"), "failed": tr("Échec"), "cancelled": tr("Annulé"), "unknown": tr("Résultat incertain"),
            "running": tr("En cours")}


def when(iso: str) -> str:
    try:
        d = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return iso
    return d.strftime("%H:%M") if d.date() == datetime.now().date() else d.strftime(tr("%d/%m à %H:%M"))


class JobRow(QFrame):
    def __init__(self, job: sq.Job, queue: sq.SendQueue, t: tk.Tokens) -> None:
        super().__init__()
        self.job = job
        self.setProperty("role", "card")
        self.title = QLabel(job.title + (tr("  · simulation") if job.simulated else ""))
        self.title.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        style.name(self.bar, tr("Progression : {title}", title=job.title))
        self.cancel = QToolButton()
        self.cancel.setIcon(icons.icon("x", t, 12))
        self.cancel.setIconSize(QSize(12, 12))
        self.cancel.setFixedSize(style.HIT, style.HIT)
        style.name(self.cancel, tr("Annuler : {title}", title=job.title))
        self.cancel.setToolTip(tr("Annuler"))
        self.cancel.clicked.connect(lambda: queue.cancel(job))
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.title, 1)
        head.addWidget(self.cancel, 0, Qt.AlignmentFlag.AlignTop)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.SP_L, style.SP_S, style.SP_S, style.SP_M)
        lay.setSpacing(style.SP_XXS)
        lay.addLayout(head)
        lay.addWidget(self.status)
        lay.addWidget(self.bar)
        self.refresh()

    def refresh(self) -> None:
        j = self.job
        self.status.setText(_status()[j.status] + (f" · {j.detail}" if j.detail else ""))
        self.status.setProperty("role", {sq.DONE: "success", sq.FAILED: "danger"}.get(j.status, "secondary"))
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.bar.setVisible(j.status == sq.SENDING)
        self.bar.setRange(0, max(j.total, 0))
        self.bar.setValue(j.done)
        self.cancel.setVisible(j.active)


def _local(iso: str) -> datetime | None:
    try:
        return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return None


def _entry_key(e) -> str:
    """Clé de tri « AAAA-MM-JJ HH:MM » d'une entrée du journal (heure de saisie si c'est le même jour)."""
    c = _local(e.created_at)
    return f"{e.embroidered_at} " + (c.strftime("%H:%M") if c and c.strftime("%Y-%m-%d") == e.embroidered_at else "00:00")


def _send_key(r) -> str:
    d = _local(r.started_at)
    return d.strftime("%Y-%m-%d %H:%M") if d else ""


class QueueRow(QFrame):
    def __init__(self, pid: int, title: str, colors: int | None, panel: "ActivityPanel") -> None:
        super().__init__()
        self.pid = pid
        self.setProperty("role", "card")
        self.title = QLabel(title)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        info = style.secondary_label(trn(colors, "{n} couleur", "{n} couleurs") if colors else "")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(style.SP_L, style.SP_XS, style.SP_XS, style.SP_XS)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(self.title)
        col.addWidget(info)
        lay.addLayout(col, 1)
        self.up_btn = self._btn("chevron-up", tr("Monter : {title}", title=title), lambda: panel.move_queued(pid, -1), panel)
        self.down_btn = self._btn("chevron-down", tr("Descendre : {title}", title=title), lambda: panel.move_queued(pid, 1), panel)
        self.remove_btn = self._btn("x", tr("Retirer de la file : {title}", title=title), lambda: panel.unqueue(pid), panel)
        for b in (self.up_btn, self.down_btn, self.remove_btn):
            lay.addWidget(b)

    @staticmethod
    def _btn(icon: str, tip: str, fn, panel) -> QToolButton:
        b = QToolButton()
        b.setIcon(icons.icon(icon, panel._t, 12))
        b.setIconSize(QSize(12, 12))
        b.setFixedSize(style.HIT, style.HIT)
        b.setToolTip(tip)
        style.name(b, tip)
        b.clicked.connect(lambda _c=False: fn())
        return b


class ActivityPanel(QWidget):
    send_queue_requested = Signal(list)     # « Tout envoyer… » : ids de la file « À broder », dans l'ordre

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._t: tk.Tokens = tk.JOUR
        self.rows: list[JobRow] = []
        inner = QWidget()
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(*style.CARD_MARGINS)
        self._lay.setSpacing(style.SP_S)
        self._build_queue_section()
        head = QHBoxLayout()
        cap = QLabel(tr("File d'attente"))
        cap.setProperty("role", "caption")
        self.clear_btn = QToolButton()
        self.clear_btn.setText(tr("Retirer"))
        self.clear_btn.setToolTip(tr("Retirer les envois terminés de la liste"))
        style.name(self.clear_btn, tr("Retirer les envois terminés de la liste"))
        self.clear_btn.clicked.connect(ctx.queue.clear_finished)
        head.addWidget(cap, 1)
        head.addWidget(self.clear_btn)
        self._lay.addLayout(head)
        self.jobs_box = QVBoxLayout()
        self.jobs_box.setSpacing(style.SP_S)
        self._lay.addLayout(self.jobs_box)
        self.empty = QLabel(tr("Aucun envoi dans cette session."))
        self.empty.setProperty("role", "secondary")
        self._lay.addWidget(self.empty)
        past = QLabel(tr("Derniers envois"))
        past.setProperty("role", "caption")
        past.setContentsMargins(0, style.SP_L, 0, 0)
        self.clear_history_btn = QToolButton()
        self.clear_history_btn.setText(tr("Tout vider"))
        self.clear_history_btn.setToolTip(tr("Supprimer tout l'historique des envois"))
        style.name(self.clear_history_btn, tr("Supprimer tout l'historique des envois"))
        self.clear_history_btn.clicked.connect(self._clear_history)
        phead = QHBoxLayout()
        phead.addWidget(past, 1)
        phead.addWidget(self.clear_history_btn, 0, Qt.AlignmentFlag.AlignBottom)
        self._lay.addLayout(phead)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher une activité"))
        self.search.setClearButtonEnabled(True)
        self.search.setProperty("role", "search")
        self._search_act = self.search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        self._search_act.setIcon(QIcon(icons.pixmap("search", self._t.text2, 14)))      # comme la barre de filtre
        style.name(self.search, tr("Rechercher une activité"))
        self.search.textChanged.connect(lambda _t: self.refresh_history())
        self._lay.addWidget(self.search)
        self.history_box = QVBoxLayout()
        self.history_box.setSpacing(style.SP_S)
        self._lay.addLayout(self.history_box)
        self.history_empty = QLabel()
        self.history_empty.setProperty("role", "secondary")
        self._lay.addWidget(self.history_empty)
        self.history_rows: list[QFrame] = []
        self._lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        ctx.queue.changed.connect(self.refresh)
        wf.bus.queue_changed.connect(self.refresh_work_queue)
        wf.bus.journal_changed.connect(self.refresh_history)
        ctx.database_changed.connect(self.refresh_work_queue)
        ctx.queue.progressed.connect(self._progress)
        self._later = QTimer(self)                  # l'historique est écrit par le thread d'envoi
        self._later.setSingleShot(True)
        self._later.setInterval(80)
        self._later.timeout.connect(self.refresh_history)
        self.refresh()
        self.refresh_work_queue()

    def set_tokens(self, t) -> None:
        self._t = t
        self._search_act.setIcon(QIcon(icons.pixmap("search", t.text2, 14)))
        self._rebuild()
        self.refresh_history()
        self.refresh_work_queue()

    # --- file « À broder » -------------------------------------------------------------------------------
    def _build_queue_section(self) -> None:
        self.queue_rows: list[QueueRow] = []
        self.queue_title = QLabel(tr("À broder"))
        self.queue_title.setProperty("role", "caption")
        self.order_btn = QPushButton(tr("Ordre conseillé"))
        self.send_all_btn = QPushButton(tr("Tout envoyer…"))
        self.clear_queue_btn = QToolButton()
        self.clear_queue_btn.setText(tr("Vider"))
        style.name(self.clear_queue_btn, tr("Vider la file À broder"))
        for b in (self.order_btn, self.send_all_btn):
            b.setAutoDefault(False)
        self.order_btn.clicked.connect(self.suggest_order)
        self.send_all_btn.clicked.connect(lambda: self.send_queue_requested.emit(self.queue_ids()))
        self.clear_queue_btn.clicked.connect(self.clear_queue)
        head = QHBoxLayout()
        head.addWidget(self.queue_title, 1)
        head.addWidget(self.clear_queue_btn)
        self._lay.addLayout(head)
        self.queue_box = QVBoxLayout()
        self.queue_box.setSpacing(style.SP_XS)
        self._lay.addLayout(self.queue_box)
        self.queue_empty = style.secondary_label(tr("Rien à broder pour l'instant : ajoutez des motifs depuis le catalogue."))
        self._lay.addWidget(self.queue_empty)
        self.order_note = QLabel()
        self.order_note.setProperty("role", "tone")
        self.order_note.setProperty("tone", "neutral")
        self.order_note.setWordWrap(True)
        self.order_note.setVisible(False)
        self._lay.addWidget(self.order_note)
        self.queue_actions = QWidget()
        acts = FlowLayout(self.queue_actions)          # passe sur 2 rangées quand le panneau est étroit
        acts.addWidget(self.order_btn)
        acts.addWidget(self.send_all_btn)
        self._lay.addWidget(self.queue_actions)
        sep = QLabel("")
        sep.setFixedHeight(6)
        self._lay.addWidget(sep)

    def queue_ids(self) -> list[int]:
        return WorkQueueRepo(self._ctx.db).ids()

    def refresh_work_queue(self) -> None:
        try:
            ids = self.queue_ids()
            rows = {}
            if ids:
                marks = ",".join("?" * len(ids))
                rows = {r["id"]: r for r in self._ctx.db.connection().execute(
                    f"SELECT id, title, color_count FROM pattern WHERE id IN ({marks})", ids)}
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            return
        for r in self.queue_rows:
            self.queue_box.removeWidget(r)
            r.hide()
            r.deleteLater()
        self.queue_rows = [QueueRow(i, rows[i]["title"] or "", rows[i]["color_count"], self) for i in ids if i in rows]
        for r in self.queue_rows:
            self.queue_box.addWidget(r)
        n = len(self.queue_rows)
        self.queue_title.setText(tr("À broder ({n})", n=n))
        self.queue_empty.setVisible(not n)
        self.queue_actions.setVisible(bool(n))
        self.clear_queue_btn.setVisible(bool(n))
        self.order_btn.setEnabled(n > 1)
        if not n:
            self.order_note.setVisible(False)

    def move_queued(self, pid: int, delta: int) -> None:
        ids = self.queue_ids()
        if pid not in ids:
            return
        i, j = ids.index(pid), ids.index(pid) + delta
        if 0 <= j < len(ids):
            ids[i], ids[j] = ids[j], ids[i]
            WorkQueueRepo(self._ctx.db).reorder(ids)
            self.refresh_work_queue()

    def unqueue(self, pid: int) -> None:
        wf.remove_from_queue(self._ctx, [pid])

    def clear_queue(self) -> None:
        WorkQueueRepo(self._ctx.db).clear()
        wf.bus.queue_changed.emit()

    def suggest_order(self) -> None:
        ctx, ids = self._ctx, self.queue_ids()
        if len(ids) < 2:
            return
        self.order_btn.setEnabled(False)
        self.order_note.setText(tr("Calcul de l'ordre conseillé…"))
        self.order_note.setVisible(True)

        def job(_c):
            store = spools.get_store()
            sigs = work_order.signatures(ctx.db, store, ids)
            order = work_order.suggested_order(ctx.db, store, ids, sigs)
            return (order, sum(work_order.thread_changes(ctx.db, store, ids, sigs)),
                    sum(work_order.thread_changes(ctx.db, store, order, sigs)))

        ctx.runner.submit(job, key="work-order", on_result=self._order_done,
                          on_error=lambda m: (self.order_note.setText(tr("Ordre impossible à calculer : {error}", error=m)),
                                              self.order_btn.setEnabled(True)))

    def _order_done(self, res) -> None:
        order, before, after = res
        WorkQueueRepo(self._ctx.db).reorder(order)
        self.refresh_work_queue()
        self.order_note.setText(tr("{before} → {after} changements de fil", before=before, after=after))
        self.order_note.setVisible(True)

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
        text = self.search.text()
        try:
            recs = self._ctx.history.recent(HISTORY, text)
            broderies = EmbroideryLogRepo(self._ctx.db).recent(HISTORY, text)
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            return
        merged = sorted([(_send_key(r), 0, r) for r in recs] + [(_entry_key(e), 1, e) for e in broderies],
                        key=lambda x: (x[0], x[1]), reverse=True)[:HISTORY]
        for r in self.history_rows:
            self.history_box.removeWidget(r)
            r.hide()
            r.deleteLater()
        self.history_rows = [self._embroidered_row(x) if k else self._history_row(x) for _d, k, x in merged]
        for r in self.history_rows:
            self.history_box.addWidget(r)
        self.history_empty.setText("" if merged else (tr("Aucun résultat.") if text.strip() else tr("Aucun envoi enregistré.")))
        self.history_empty.setVisible(not merged)
        self.clear_history_btn.setVisible(bool(recs))

    def _embroidered_row(self, e) -> QFrame:
        row = QFrame()
        row.entry = e
        detail = " · ".join(p for p in (tr("✓ Brodé"), e.fabric, e.hoop) if p)
        lab = QLabel(f"{e.embroidered_at}  {e.title}\n{detail}")
        lab.setProperty("role", "secondary")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        if e.photo_path:
            rd = QImageReader(e.photo_path)
            rd.setAutoTransform(True)
            rd.setScaledSize(QSize(40, 40))
            img = rd.read()
            if not img.isNull():
                thumb = QLabel()
                thumb.setPixmap(QPixmap.fromImage(img))
                style.name(thumb, tr("Photo : {title}", title=e.title))
                lay.addWidget(thumb, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(lab, 1)
        undo = QToolButton()
        undo.setText(tr("Annuler"))
        undo.setToolTip(tr("Annuler (re-créditer le fil)"))
        style.name(undo, tr("Annuler le brodé : {title}", title=e.title))
        undo.clicked.connect(lambda _c=False, eid=e.id: self.undo_embroidered(eid))
        lay.addWidget(undo, 0, Qt.AlignmentFlag.AlignTop)
        row.undo_btn = undo
        row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        row.customContextMenuRequested.connect(
            lambda pos, r=row, eid=e.id: self._row_menu(r, pos, eid))
        return row

    def _row_menu(self, row, pos, eid: int) -> None:
        menu = QMenu(row)
        menu.addAction(tr("Annuler (re-créditer le fil)"), lambda: self.undo_embroidered(eid))
        menu.popup(row.mapToGlobal(pos))

    def undo_embroidered(self, entry_id: int) -> None:
        if not dialogs.confirm(self, tr("Annuler ce brodé"), tr("Annuler cette broderie ?"),
                               tr("Le fil déduit sera re-crédité aux bobines. La photo copiée est conservée."),
                               ok_text=tr("Annuler la broderie"), cancel_text=tr("Garder")):
            return
        ctx = self._ctx

        def job(_c):
            store = spools.get_store()
            e = embroidery.undo(ctx.db, store, entry_id)
            return None if e is None else deduction_text(
                store, {sid: float(d.get("m", 0.0)) for sid, d in e.metres.items()}, tr("Fil re-crédité"))

        def done(text) -> None:
            if text:
                ctx.sender.thread_deducted.emit(text)
            self.refresh_history()

        ctx.runner.submit(job, key=f"unembroider-{entry_id}", on_result=done,
                          on_error=lambda m: dialogs.notify(self, tr("Annuler ce brodé"), tr("Annulation impossible."), str(m)))

    def _history_row(self, r) -> QFrame:
        row = QFrame()
        lab = QLabel(f"{when(r.started_at)}  {r.remote_name}\n{_past().get(r.status, r.status)}"
                     + (tr(" · simulation") if r.simulated else ""))
        lab.setProperty("role", "secondary")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.TextFormat.PlainText)
        x = QToolButton()
        x.setIcon(icons.icon("x", self._t, 12))
        x.setIconSize(QSize(12, 12))
        x.setFixedSize(style.HIT, style.HIT)
        x.setToolTip(tr("Supprimer cette activité"))
        style.name(x, tr("Supprimer cette activité"))
        x.clicked.connect(lambda _c=False, rid=r.id: self._delete_history(rid))
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(lab, 1)
        lay.addWidget(x, 0, Qt.AlignmentFlag.AlignTop)
        row.delete_btn = x
        return row

    def _delete_history(self, record_id: int) -> None:
        self._ctx.history.delete(record_id)
        self.refresh_history()

    def _clear_history(self) -> None:
        if dialogs.confirm(self, tr("Vider l'historique"), tr("Supprimer tout l'historique des envois ?"),
                           tr("Les envois en cours ne sont pas concernés."), ok_text=tr("Tout vider")):
            self._ctx.history.clear()
            self.refresh_history()
