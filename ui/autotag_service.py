"""Tags automatiques en arrière-plan (100 % local) : nom du fichier + reconnaissance visuelle embarquée.

Propriété du contexte (`ctx.autotag`). Une seule exécution à la fois, annulable, jamais pendant une
indexation ni une conversion (`add_blocker`). Lancée seule à la fin de chaque indexation menée à terme si le
réglage « Analyser les motifs pour proposer des tags » est actif ; une nouvelle indexation l'interrompt.
Le moteur (core.autotag_job) est idempotent : une exécution interrompue reprend où elle s'était arrêtée."""
from __future__ import annotations

import time
from collections import deque
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from core import autotag_job, vision
from core.db import Database
from core.logging_setup import get_logger
from ui.workers import TaskRunner, Worker
from core.i18n import tr

log = get_logger("autotag")

LIVE_MS = 1500                                  # cadence du rafraîchissement des compteurs pendant l'analyse
EVENT_GAP = 0.08                                # bridage des événements de retour en direct (~12/s)
KEY_ENABLED = "autotag_enabled"                 # défaut : activé
KEY_SENSITIVITY = "autotag_sensitivity"         # « prudente » | « normale » (défaut) | « large »
KEY_MODEL_NOTICE = "autotag_model_notice"       # message « modèle absent » déjà montré


def sensitivities() -> tuple:
    return (("prudente", tr("Prudente")), ("normale", tr("Normale")), ("large", tr("Large")))


class AutoTagService(QObject):
    started = Signal()
    progress = Signal(int, int)                 # cartes traitées, total
    finished = Signal(object)                   # core.autotag_job.JobResult
    failed = Signal(str)
    notice = Signal(str)                        # information à montrer UNE fois (modèle absent)
    card_started = Signal(int)                  # id d'unité de la carte en cours d'analyse
    card_done = Signal(object)                  # dict « done » de core.autotag_job (on_event)
    live_changed = Signal()                     # des étiquettes ont été ajoutées depuis le dernier tic (~1,5 s)
    changed = Signal()                          # tags automatiques modifiés (fin d'analyse, effacement) : vues à rafraîchir

    def __init__(self, runner: TaskRunner, get_db_path: Callable[[], object], settings,
                 indexing=None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._db_path = get_db_path
        self._settings = settings
        self._worker: Worker | None = None
        self._blockers: list[Callable[[], bool]] = []
        self._indexing = indexing
        self._gen = 0                           # génération de l'exécution courante (rappels périmés ignorés)
        self._restart = False                   # un déclenchement automatique est arrivé pendant l'arrêt
        self._stale: set[int] = set()           # générations abandonnées (changement de bibliothèque) : résultat ignoré
        self._queued: tuple[bool, bool] | None = None    # (reclassify, auto) demandé pendant qu'un job périmé s'achève
        self._full_pending = False              # passe complète (reclassify) demandée : sera la PROCHAINE exécution lancée
        self.full_reason = ""                   # origine de la dernière passe complète demandée (« refresh »…)
        self.encoder = None                     # tests : faux encodeur (sinon modèle embarqué)
        self.last: tuple[int, int] = (0, 0)
        self.last_result: autotag_job.JobResult | None = None
        self.current: dict | None = None        # dernier événement reçu (affichage en direct)
        self.recent: deque = deque(maxlen=30)   # derniers « done » reçus
        self._live_added = 0
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(LIVE_MS)
        self._live_timer.timeout.connect(self._live_tick)
        if indexing is not None:
            indexing.started.connect(self.cancel)               # jamais pendant une indexation
            indexing.finished.connect(self._after_indexing)

    # --- réglages ----------------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self._settings.get(KEY_ENABLED, True))

    def set_enabled(self, on: bool) -> None:
        self._settings.set(KEY_ENABLED, bool(on))
        if not on:
            self.cancel()

    @property
    def sensitivity(self) -> str:
        v = self._settings.get(KEY_SENSITIVITY, vision.DEFAULT_SENSITIVITY)
        return v if v in vision.SENSITIVITY else vision.DEFAULT_SENSITIVITY

    def set_sensitivity(self, value: str) -> None:
        if value in vision.SENSITIVITY:
            self._settings.set(KEY_SENSITIVITY, value)

    # --- état --------------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._worker is not None

    def add_blocker(self, fn: Callable[[], bool]) -> None:
        """Enregistre un prédicat « activité incompatible en cours » (ex. conversion)."""
        self._blockers.append(fn)

    def remove_blocker(self, fn) -> None:
        if fn in self._blockers:
            self._blockers.remove(fn)

    def blocked(self) -> bool:
        return bool(self._indexing is not None and self._indexing.running) or any(b() for b in self._blockers)

    @property
    def full_pass_pending(self) -> bool:
        return self._full_pending

    # --- exécution ---------------------------------------------------------------------------
    def start_full_pass(self, reason: str = "refresh") -> bool:
        """Passe de RECONNAISSANCE complète du catalogue de la bibliothèque active : auto-tag en mode `reclassify`
        (re-classement depuis les empreintes stockées + calcul des empreintes manquantes ; les tags rejetés ne
        reviennent jamais, les manuels ne sont jamais touchés). Respecte l'interrupteur « Analyser les motifs ».

        - indexation en cours : mise en file, la passe part à sa fin (`_after_indexing`) ;
        - analyse en cours : elle est interrompue et remplacée par la passe complète ;
        - sinon : démarre tout de suite.
        DÉDUPLICATION : le drapeau est consommé par le prochain `start()` effectif, y compris le déclenchement
        automatique post-indexation : une seule passe, en `reclassify`, jamais deux. Retourne True si la passe
        est lancée ou en file, False si refusée (interrupteur coupé, conversion en cours, runner fermé)."""
        if not self.enabled:
            return False
        indexing = self._indexing is not None and self._indexing.running
        if self.blocked() and not indexing:
            return False
        self._full_pending, self.full_reason = True, reason
        if indexing:
            return True                         # `_after_indexing` s'en charge
        if self._worker is not None:
            self._restart = True                # l'analyse courante s'arrête ; la passe complète la remplace
            if self._gen not in self._stale:
                self._worker.cancel()
            return True
        ok = self.start(auto=True)
        if not ok and self._worker is None:
            self._full_pending = False          # refusée : ne pas laisser un drapeau orphelin
        return ok

    def start(self, reclassify: bool = False, *, auto: bool = False) -> bool:
        """Lance l'analyse. `auto` : déclenchement automatique (respecte l'interrupteur) ; sinon manuel.
        `reclassify` : re-classe aussi les cartes déjà analysées (nouvelle sensibilité). Refuse (False) si une
        analyse tourne déjà ou si une indexation / conversion est en cours. Pendant qu'un job ABANDONNÉ (autre
        bibliothèque) s'achève, la demande est mise en file (retour True) et relancée à sa fin, sur la
        bibliothèque alors ouverte."""
        if self._worker is not None and self._gen in self._stale:
            if not (auto and not self.enabled) and not self.blocked():
                self._queued = (reclassify, auto)
                return True
            return False
        if auto and self._worker is not None and self.enabled and not self.blocked():
            self._restart = True                # l'exécution précédente s'achève : relance juste après
            return False
        if self._worker is not None or (auto and not self.enabled) or self.blocked():
            return False
        self._restart = False
        self._queued = None
        if self._full_pending:                  # une passe complète était demandée : ce lancement la réalise
            reclassify, self._full_pending = True, False
            log.info("Passe de reconnaissance complète (%s)", self.full_reason or "demande")
        db_path, encoder, sens = self._db_path(), self.encoder, self.sensitivity
        self.last = (0, 0)

        def job(ctx):
            db = Database(db_path)              # connexion propre au thread, fermée à la fin
            try:
                t0 = [0.0]

                def cb(done: int, total: int) -> None:
                    now = time.monotonic()
                    if now - t0[0] >= 0.1 or done == total:
                        t0[0] = now
                        ctx.progress(done, total, "")

                t_ev = {"start": 0.0, "done": 0.0}    # bridage séparé : un « done » ne masque pas le « start » suivant

                def on_event(ev: dict) -> None:
                    now = time.monotonic()
                    vital = ev["type"] == "done" and (ev["error"] or ev["added"] > 0)
                    if vital or now - t_ev[ev["type"]] >= EVENT_GAP:
                        t_ev[ev["type"]] = now
                        ctx.event(ev)

                return autotag_job.run(db, ctx.cancel, cb, encoder=encoder, reclassify=reclassify,
                                       sensitivity=sens, on_event=on_event)
            finally:
                db.close_all()

        self._gen += 1
        gen = self._gen
        self._worker = self._runner.submit(
            job, on_result=lambda r, g=gen: self._on_result(r, g), on_error=lambda t, g=gen: self._on_error(t, g),
            on_progress=self._on_progress, on_finished=lambda g=gen: self._on_finished(g),
            on_event=lambda ev, g=gen: self._on_event(ev, g))
        if self._worker is None:                # runner fermé (arrêt de l'application)
            return False
        self.current, self._live_added = None, 0
        self.recent.clear()
        self._live_timer.start()
        self.started.emit()
        return True

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    def abandon(self) -> None:
        """Changement de bibliothèque / d'emplacement : interrompt le job courant ET le déclare périmé.
        Son résultat (liée à l'ancienne base) est ignoré : ni `finished`, ni `changed`, ni réglage écrit.
        Pas d'attente (voir AppContext._stop_autotag) : un `start()` ultérieur est mis en file."""
        if self._worker is not None:
            self._stale.add(self._gen)
            self._worker.cancel()
        self._restart = False
        self._queued = None
        self._full_pending = False
        self._live_timer.stop()

    # --- rappels (thread UI) -----------------------------------------------------------------
    def _after_indexing(self, result=None) -> None:
        if result is not None and getattr(result, "cancelled", False):
            self._full_pending = False          # indexation annulée par l'utilisateur : pas de passe différée
            return
        self.start(auto=True)                   # consomme `_full_pending` (reclassify) : une seule passe

    def _on_progress(self, done: int, total: int, _text: str) -> None:
        self.last = (done, total)
        self.progress.emit(done, total)

    def _on_event(self, ev: dict, gen: int) -> None:
        if gen != self._gen or gen in self._stale:
            return
        self.current = ev
        if ev["type"] == "start":
            self.card_started.emit(ev["unit"])
            return
        self._live_added += ev["added"]
        self.recent.appendleft(ev)
        self.card_done.emit(ev)

    def _live_tick(self) -> None:
        if self._live_added:
            self._live_added = 0
            self.live_changed.emit()

    def _drop_stale(self, gen: int | None) -> bool:
        """Job abandonné qui se termine : libère le service (sans rien publier), relance la demande en file."""
        if gen is None or gen not in self._stale:
            return False
        self._stale.discard(gen)
        if gen == self._gen:
            self._worker = None
            self._resume()
        return True

    def _on_result(self, res, gen: int | None = None) -> None:
        if gen is not None and gen != self._gen:
            return
        if self._drop_stale(gen):
            return
        self._worker = None
        self._live_timer.stop()
        self.last_result = res
        if not res.vision_available and not self._settings.get(KEY_MODEL_NOTICE, False):
            self._settings.set(KEY_MODEL_NOTICE, True)
            self.notice.emit(tr("Modèle de reconnaissance visuelle introuvable : seuls les tags tirés du nom "
                               "des fichiers sont proposés."))
        self.finished.emit(res)
        if res.processed or res.tags_added:
            self.changed.emit()
        self._resume()

    def _on_error(self, text: str, gen: int | None = None) -> None:
        if gen is not None and gen != self._gen:
            return
        if self._drop_stale(gen):
            return
        self._worker = None
        self._live_timer.stop()
        log.warning("Tags automatiques interrompus : %s", text)
        self.failed.emit(tr("Tags automatiques interrompus : {err}", err=text))

    def _on_finished(self, gen: int | None = None) -> None:
        if gen is not None and gen != self._gen:
            return                              # rappel d'une exécution déjà remplacée
        if self._drop_stale(gen):
            return
        self._worker = None
        self._live_timer.stop()
        self._resume()

    def _resume(self) -> None:
        if self._queued is not None and self._worker is None:
            (reclassify, auto), self._queued = self._queued, None
            self.start(reclassify, auto=auto)
            return
        if self._restart and self._worker is None:
            self._restart = False
            self.start(auto=True)
