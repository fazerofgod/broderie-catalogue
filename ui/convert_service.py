"""« Convertir en EXP » en arrière-plan : plan, exécution annulable, avancement par vignette (propriété de la fenêtre).

Une seule conversion à la fois, jamais pendant une indexation. Le moteur (core.convert_job) écrit EXP/INF/BMP à
côté des originaux ; ce service ne fait que le planifier, le suivre et résumer. Les états par vignette sont des
états d'AFFICHAGE temporaires, jamais persistés : le rescan (lancé par l'appelant) les remplace par la réalité."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from core.convert_job import ConversionReport, ConversionTask, plan_conversions, run_conversions, unit_cards
from core.i18n import tr, trn
from core.logging_setup import get_logger

log = get_logger("convert")

QUEUED, RUNNING, DONE, ERROR, CLEAR = "queued", "converting", "done", "error", ""
MAX_DETAIL_LINES = 30


@dataclass
class ConvertSummary:
    converted: int = 0
    skipped: int = 0                 # ignorés au plan (déjà EXP, fichier absent, VIP, illisible, dossier protégé…)
    failed: int = 0
    cancelled: bool = False
    not_done: int = 0                # non traités à cause de l'annulation
    text: str = ""
    details: str = ""
    report: ConversionReport | None = field(default=None, repr=False)


def summarize(report: ConversionReport, names: dict[int, str]) -> ConvertSummary:
    s = ConvertSummary(cancelled=report.cancelled, report=report)
    lines: list[str] = []
    for r in report.results:
        name = names.get(r.card_id) or os.path.basename(r.source_path) or "?"
        if r.ok:
            s.converted += 1
        elif r.skipped and (r.error or "").startswith(tr("Annulé")):
            s.not_done += 1
        elif r.skipped:
            s.skipped += 1
            lines.append(tr("{name} : ignoré - {err}", name=name, err=r.error))
        else:
            s.failed += 1
            lines.append(tr("{name} : échec - {err}", name=name, err=r.error))
    parts = [trn(s.converted, "{n} motif converti", "{n} motifs convertis")]
    if s.skipped:
        parts.append(trn(s.skipped, "{n} ignoré", "{n} ignorés"))
    if s.failed:
        parts.append(trn(s.failed, "{n} échec", "{n} échecs"))
    if s.cancelled:
        parts.append(trn(s.not_done, "annulé ({n} non traité)", "annulé ({n} non traités)") if s.not_done else tr("annulé"))
    s.text = " · ".join(parts)
    if len(lines) > MAX_DETAIL_LINES:
        lines = lines[:MAX_DETAIL_LINES] + [tr("… et {n} autres", n=len(lines) - MAX_DETAIL_LINES)]
    s.details = "\n".join(lines)
    return s


class ConvertService(QObject):
    started = Signal(int)                       # nombre de tâches
    tile = Signal(int, str, float, str)         # id d'unité, état (QUEUED/RUNNING/DONE/ERROR/CLEAR), fraction, raison
    progress = Signal(int, int, float, str)     # rang de la tâche (0..), total, avancée globale (0..1), nom du fichier
    finished = Signal(object)                   # ConvertSummary
    failed = Signal(str)                        # exception inattendue du worker
    _tick = Signal(int, float, float, str)      # worker -> thread UI (file d'événements : ordre conservé)

    def __init__(self, ctx, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._worker = None
        self._tasks: list[ConversionTask] = []
        self._units: dict[int, list[int]] = {}          # unité affichée -> cartes (tâches)
        self._cards: dict[int, tuple[str, float, str]] = {}      # carte -> (état, fraction, raison)
        self._names: dict[int, str] = {}
        self.db = None                                  # base au lancement (la bibliothèque a pu changer depuis)
        self.last: ConvertSummary | None = None
        self._tick.connect(self._on_tick)
        auto = getattr(ctx, "autotag", None)
        busy = lambda: self.running  # noqa: E731
        if auto is not None:                            # tags automatiques : jamais pendant une conversion
            auto.add_blocker(busy)
        # exclusion mutuelle : ni indexation, ni changement de bibliothèque / d'emplacement pendant la conversion
        def msg() -> str | None:
            return tr("Une conversion est en cours : attendez sa fin ou annulez-la.") if self.running else None

        ctx.indexing.add_blocker(msg)
        if hasattr(ctx, "add_busy_check"):
            ctx.add_busy_check(msg)
        # le service meurt avec la fenêtre (changement de langue à chaud) : ses prédicats quittent les registres de ctx
        def unregister() -> None:
            if auto is not None:
                auto.remove_blocker(busy)
            ctx.indexing.remove_blocker(msg)
            if hasattr(ctx, "remove_busy_check"):
                ctx.remove_busy_check(msg)

        self.destroyed.connect(unregister)

    @property
    def running(self) -> bool:
        return self._worker is not None

    def busy_reason(self) -> str | None:
        if self._worker is not None:
            return tr("Une conversion est déjà en cours : attendez sa fin ou annulez-la")
        if self._ctx.indexing.running:
            return tr("Une indexation est en cours : attendez sa fin avant de convertir")
        return None

    def start(self, ids: list[int]) -> str | None:
        """Lance la conversion des unités `ids` ; renvoie la raison du refus, ou None si elle démarre."""
        reason = self.busy_reason()
        if reason:
            return reason
        auto = getattr(self._ctx, "autotag", None)
        if auto is not None:
            auto.cancel()                                # l'analyse des tags reprendra après le rescan
        db = self._ctx.db
        tasks = plan_conversions(db, list(ids))
        if not tasks:
            return tr("Aucun motif à convertir")
        card_ids = {t.card_id for t in tasks}
        units: dict[int, list[int]] = {}
        for uid in dict.fromkeys(ids):
            cards = [c for c in unit_cards(db, uid) if c in card_ids]
            if cards and not any(c in v for v in units.values() for c in cards):
                units[uid] = cards
        self._units, self._tasks, self.db = units, tasks, db
        self._cards = {t.card_id: (QUEUED, 0.0, "") for t in tasks}
        conn = db.connection()
        self._names = {}
        for t in tasks:                                  # nom du fichier source, sinon titre de la carte
            row = None if t.source_path else conn.execute("SELECT title FROM pattern WHERE id=?",
                                                          (t.card_id,)).fetchone()
            self._names[t.card_id] = os.path.basename(t.source_path) or (row["title"] if row else "") or "?"

        def job(ctx):
            def cb(i: int, tf: float, ov: float, status: str) -> None:
                self._tick.emit(i, float(tf), float(ov), status)
            return run_conversions(tasks, cancel=ctx.cancel, progress=cb)

        self._worker = self._ctx.runner.submit(job, on_result=self._on_result, on_error=self._on_error,
                                               on_finished=self._on_finished)
        if self._worker is None:                         # runner fermé (arrêt de l'application)
            return tr("Conversion indisponible : l'application se ferme")
        self.started.emit(len(tasks))
        for uid in self._units:
            self._emit_unit(uid)
        return None

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    # --- suivi -------------------------------------------------------------------------------------------------
    def unit_view(self, uid: int) -> tuple[str, float, str]:
        """État affiché d'une unité (agrège les cartes d'une famille de tailles)."""
        cards = [self._cards[c] for c in self._units.get(uid, []) if c in self._cards]
        if not cards:
            return CLEAR, 0.0, ""
        kinds = [c[0] for c in cards]
        frac = sum(1.0 if k in (DONE, ERROR) else f for k, f, _t in cards) / len(cards)
        if RUNNING in kinds or (QUEUED in kinds and any(k != QUEUED for k in kinds)):
            return RUNNING, frac, ""
        if all(k == QUEUED for k in kinds):
            return QUEUED, 0.0, ""
        if ERROR in kinds:
            return ERROR, 1.0, "\n".join(t for k, _f, t in cards if k == ERROR and t)
        return DONE, 1.0, ""

    def _emit_unit(self, uid: int) -> None:
        kind, frac, tip = self.unit_view(uid)
        self.tile.emit(uid, kind, frac, tip)

    def _on_tick(self, i: int, tf: float, ov: float, status: str) -> None:
        if self._worker is None or not 0 <= i < len(self._tasks):
            return
        task = self._tasks[i]
        if status == "Ignoré":
            st = (ERROR, 1.0, task.skip_reason or tr("Ignoré"))
        elif status == "Échec":
            st = (ERROR, 1.0, tr("La conversion a échoué."))
        elif status == "Terminé" and tf >= 1.0:
            st = (DONE, 1.0, "")
        else:
            st = (RUNNING, tf, "")
        self._cards[task.card_id] = st
        for uid, cards in self._units.items():
            if task.card_id in cards:
                self._emit_unit(uid)
        self.progress.emit(i, len(self._tasks), ov, os.path.basename(task.source_path))

    def _on_result(self, report: ConversionReport) -> None:
        # les événements de progression émis avant le résultat sont déjà traités (même file, même ordre)
        for r in report.results:
            if r.ok:
                self._cards[r.card_id] = (DONE, 1.0, "")
            elif (r.error or "").startswith(tr("Annulé")):
                self._cards.pop(r.card_id, None)         # jamais traitée : plus d'état « en file »
            else:
                self._cards[r.card_id] = (ERROR, 1.0, r.error or tr("Échec"))
        for uid in self._units:
            self._emit_unit(uid)
        self.last = summarize(report, self._names)
        self._worker = None
        self.finished.emit(self.last)

    def _on_error(self, text: str) -> None:
        log.error("Conversion interrompue")
        self._worker = None
        for uid in self._units:
            self.tile.emit(uid, CLEAR, 0.0, "")
        self.failed.emit(tr("Conversion interrompue : {err}", err=text))

    def _on_finished(self) -> None:
        self._worker = None
