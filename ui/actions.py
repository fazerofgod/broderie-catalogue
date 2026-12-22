"""Actions réelles : copie vers un volume, PDF, impression (hors thread UI ou progressif annulable)."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtPrintSupport import QPrintDialog, QPrinter

from core.i18n import tr, trn
from core.exporter import ExportItem, ExportReport, ExportResult, export_files
from core.models import Motif
from core.repos import MotifRepo
import time

from ui import dialogs, printing, thumbs
from ui.workshop_sheet import save_workshop_sheet  # noqa: F401 - point d'entrée : save_workshop_sheet(ctx, parent, motifs, path=None, on_done=None)
from ui.state import CatalogueState, RECENT_LIMIT, SCOPE_RECENT


def describe_report(rep: ExportReport) -> str:
    parts = [trn(rep.ok, "{n} fichier copié", "{n} fichiers copiés")]
    if rep.failed:
        parts.append(trn(rep.failed, "{n} échec", "{n} échecs"))
    renamed = sum(1 for r in rep.results if r.renamed and r.status == "ok")
    if renamed:
        parts.append(trn(renamed, "{n} renommé pour ne rien écraser", "{n} renommés pour ne rien écraser"))
    if rep.cancelled:
        parts.append(tr("copie annulée"))
    return ", ".join(parts) + "."


class Actions(QObject):
    progress = Signal(int, int, str)        # fait, total, texte (barre d'état)
    busy_changed = Signal(bool)
    message = Signal(str)

    def __init__(self, ctx, state: CatalogueState, store, parent_widget=None, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state, self._store, self._w = ctx, state, store, parent_widget
        self._worker = None
        self._job: printing.CatalogueJob | None = None
        self.busy = False
        self.last_report: ExportReport | None = None
        self._pdf_final: tuple[str, str] | None = None
        self._cancel_requested = False

    # --- cibles -------------------------------------------------------------------------------------
    def scope_text(self) -> str:
        n = len(self._state.real_selection)
        return trn(n, "{n} motif sélectionné", "{n} motifs sélectionnés") if n else tr("tout le résultat filtré")

    def _collector(self, selection_only_ids: list[int] | None):
        f, scope = self._state.build_filtres(), self._state.scope
        tri, desc = self._state._order()
        db = self._ctx.db

        def collect(ctx) -> list[Motif]:
            repo = MotifRepo(db)
            if selection_only_ids:
                ms = [repo.get(i) for i in selection_only_ids]
                return [m for m in ms if m is not None]
            limit = RECENT_LIMIT if scope == SCOPE_RECENT else 1_000_000
            return repo.query(f, tri, 0, limit, desc)
        return collect

    def _set_busy(self, on: bool) -> None:
        if on:
            self._cancel_requested = False
        self.busy = on
        self.busy_changed.emit(on)

    def cancel(self) -> None:
        self._cancel_requested = True
        if self._worker is not None:
            self._worker.cancel()
        if self._job is not None:
            self._job.cancel()

    # --- copie ------------------------------------------------------------------------------------------
    def copy_to_volume(self, dest: str | None = None) -> bool:
        if self.busy:
            return False
        ids = self._state.real_selection
        if dest is None:
            dest = dialogs.pick_dir(self._w, tr("Choisir la clé USB ou le dossier de destination"))
        if not dest:
            return False
        self._set_busy(True)
        collect = self._collector(ids)

        def job(ctx):
            motifs = collect(ctx)
            items, absent = [], []
            for m in motifs:
                p = next((c.abs_path for c in m.paths if not c.missing and os.path.isfile(c.abs_path)), None)
                if p:
                    items.append(ExportItem(p))
                else:
                    absent.append(m)
            rep = export_files(items, dest, ctx.cancel,
                               lambda d, t, s: ctx.progress(d, t, os.path.basename(s)))
            for m in absent:                      # motifs sans fichier : comptés dans le rapport
                rep.results.append(ExportResult(f"{m.title}.{m.format}", None, "failed",
                                                error=tr("Fichier introuvable (aucun emplacement disponible).")))
            return rep

        self._worker = self._ctx.runner.submit(job, on_result=self._copied, on_error=self._copy_error,
                                               on_progress=self.progress.emit)
        return True

    def _copied(self, rep: ExportReport) -> None:
        self._worker = None
        self.last_report = rep
        self._set_busy(False)
        text = describe_report(rep)
        self.message.emit(text)
        failures = [f"{os.path.basename(r.source)} : {r.error}" for r in rep.results if r.status == "failed"]
        dialogs.notify(self._w, tr("Copie terminée") if not rep.cancelled else tr("Copie annulée"), text,
                       "\n".join(failures[:10]))

    def _copy_error(self, msg: str) -> None:
        self._worker = None
        self._set_busy(False)
        self.message.emit(tr("Copie impossible : {msg}", msg=msg))
        dialogs.notify(self._w, tr("Copie impossible"), msg)

    # --- PDF / impression -------------------------------------------------------------------------------
    def save_pdf(self, path: str | None = None) -> bool:
        if self.busy:
            return False
        if path is None:
            path = dialogs.pick_save_file(self._w, tr("Enregistrer le catalogue en PDF"), "catalogue.pdf",
                                          tr("Documents PDF (*.pdf)"))
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        from core import source_guard
        try:
            source_guard.assert_writable(path)
        except source_guard.SourceWriteRefused as exc:
            self.message.emit(tr("Impossible d'enregistrer le PDF dans ce dossier de motifs. Choisissez un autre dossier."))
            dialogs.notify(self._w, tr("PDF refusé"), str(exc))
            return False
        tmp = os.path.join(os.path.dirname(path) or ".", f".{os.path.basename(path)}.{os.getpid()}.part")
        self._pdf_final = (tmp, path)
        return self._collect_then(lambda motifs: printing.make_pdf_writer(tmp), path)

    def print_catalogue(self, printer: QPrinter | None = None) -> bool:
        if self.busy:
            return False
        if printer is None:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printing.apply_printer_defaults(printer)
            dlg = QPrintDialog(printer, self._w)
            dlg.setWindowTitle(tr("Imprimer le catalogue"))
            if dlg.exec() != QPrintDialog.DialogCode.Accepted:
                return False
        return self._collect_then(lambda motifs: printer, tr("l'imprimante"))

    def _collect_then(self, make_device, target: str) -> bool:
        self._set_busy(True)
        self.message.emit(tr("Préparation du catalogue…"))
        self._worker = self._ctx.runner.submit(
            self._collector(self._state.real_selection),
            on_result=lambda motifs: self._start_job(motifs, make_device, target),
            on_error=lambda m: self._job_done(False, m))
        return True

    def _start_job(self, motifs: list[Motif], make_device, target: str) -> None:
        self._worker = None
        if self._cancel_requested:
            self._job_done(False, tr("Opération annulée."))
            return
        if not motifs:
            self._job_done(False, tr("Aucun motif à inclure."))
            return
        if len(motifs) > printing.WARN_THRESHOLD and not dialogs.confirm(
                self._w, tr("Catalogue volumineux"),
                tr("Le catalogue contient {n} motifs ({pages} pages).",
                   n=len(motifs), pages=-(-len(motifs) // printing.PER_PAGE)),
                tr("La préparation peut être longue ; vous pourrez l'annuler."), tr("Continuer")):
            self._job_done(False, tr("Opération annulée."))
            return
        self._prepare_then_draw(motifs, make_device, target)

    def _prepare_then_draw(self, motifs: list[Motif], make_device, target: str) -> None:
        """Aperçus rendus dans un thread de travail (cache disque), puis dessin page par page."""
        db, store = self._ctx.db, self._store

        def prepare(ctx):
            extras, last = {}, 0.0
            for i, m in enumerate(motifs, 1):
                if ctx.cancelled:
                    return None
                img, cached = thumbs.render_image_ex(db, store, m, printing.THUMB_PX)
                if img is not None and not cached:
                    extras[m.id] = img            # contenu modifié : affiché mais jamais mis en cache
                now = time.monotonic()
                if now - last > 0.05 or i == len(motifs):
                    last = now
                    ctx.progress(i, len(motifs), tr("Préparation des aperçus"))
            return extras

        self._worker = self._ctx.runner.submit(
            prepare, on_result=lambda extras: self._draw(extras, motifs, make_device, target),
            on_error=lambda m: self._job_done(False, m), on_progress=self.progress.emit)

    def _draw(self, extras, motifs, make_device, target: str) -> None:
        self._worker = None
        if extras is None or self._cancel_requested:
            self._job_done(False, tr("Opération annulée."))
            return
        device = make_device(motifs)
        self._device = device                      # garde la cible vivante pendant le dessin
        self._job = printing.CatalogueJob(device, motifs, self._ctx.db, self._store, extras=extras, parent=self)
        self._job.progress.connect(lambda d, t: self.progress.emit(d, t, tr("Page {d} / {t}", d=d, t=t)))
        self._job.finished.connect(lambda ok, msg: self._job_done(ok, msg, target))
        self._job.start()

    def _job_done(self, ok: bool, msg: str, target: str = "") -> None:
        self._job = None
        self._worker = None
        self._device = None
        pdf, self._pdf_final = self._pdf_final, None
        if pdf is not None:                        # écriture atomique : l'ancien fichier reste intact sauf succès
            tmp, final = pdf
            try:
                if ok:
                    os.replace(tmp, final)
            except OSError as exc:
                ok, msg = False, tr("Écriture impossible : {err}", err=exc.strerror or exc)
            if not ok:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        self._set_busy(False)
        self.message.emit((tr("Terminé : {msg}", msg=msg) + (f" ({target})" if target else "")) if ok else msg)


def open_shopping_list(parent, ctx, ids) -> None:
    """Ouvre la liste de courses de fils (dialogue modal) pour les motifs `ids`."""
    from ui.widgets.shopping_dialog import ShoppingDialog
    ShoppingDialog(ctx, ids, parent).exec()
