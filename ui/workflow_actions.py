"""Actions « file de travail » et « brodé » appelées par MainWindow (menus, panneau Propriétés, raccourcis).

Hooks : `bus.queue_changed` (file modifiée) et `bus.journal_changed` (marquage ou annulation d'un « brodé ») ;
`ctx.sender.thread_deducted(str)` est émis après marquage/annulation (la fenêtre l'affiche en toast)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core.repos import WorkQueueRepo
from ui.widgets.embroidered_dialog import EmbroideredDialog


class _Bus(QObject):
    queue_changed = Signal()
    journal_changed = Signal()


bus = _Bus()


def add_to_queue(ctx, ids) -> int:
    """Ajoute à la fin de la file « À broder » ; retourne le nombre réellement ajouté."""
    n = WorkQueueRepo(ctx.db).add(list(ids))
    if n:
        bus.queue_changed.emit()
    return n


def remove_from_queue(ctx, ids) -> int:
    n = WorkQueueRepo(ctx.db).remove(list(ids))
    if n:
        bus.queue_changed.emit()
    return n


def in_queue(ctx, pattern_id: int) -> bool:
    return WorkQueueRepo(ctx.db).contains(pattern_id)


def open_mark_embroidered(parent, ctx, ids) -> EmbroideredDialog | None:
    """Ouvre le dialogue (modal) ; au succès : motifs retirés de la file, toast du fil déduit, journal à jour."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return None
    dlg = EmbroideredDialog(ctx, ids, parent)

    def done(entries) -> None:
        remove_from_queue(ctx, [e.pattern_id for e in entries if e.pattern_id is not None])
        if dlg.result_text:
            ctx.sender.thread_deducted.emit(dlg.result_text)
        bus.journal_changed.emit()

    dlg.marked.connect(done)
    dlg.open()
    return dlg
