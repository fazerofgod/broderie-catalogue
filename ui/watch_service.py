"""Surveillance des dossiers sources : les motifs copiés, modifiés ou supprimés sont indexés sans « Rescanner ».

Principe
- Mode « watch » : QFileSystemWatcher sur les dossiers sources activés et leurs sous-dossiers. Au-delà de `max_dirs`
  dossiers (descripteurs de fichiers limités), mode « poll » : balayage léger périodique des mtimes de dossiers.
- Les événements sont regroupés (`debounce_ms`), puis on attend la FIN DE COPIE : les tailles des fichiers pertinents
  (motifs + compagnons .inf/images) doivent être identiques à deux relevés espacés de `stable_ms`.
- Seuls les changements de fichiers pertinents déclenchent `ctx.indexing.start()` (indexation incrémentale) ; jamais
  pendant un envoi, une conversion (blocage de l'indexation) ou une autre indexation : mise en attente puis réessai.
- Réarmement automatique : changement de bibliothèque/base (`database_changed`) et, par un battement léger
  (`heartbeat_ms`), ajout/retrait/activation d'un dossier source ou changement du réglage `watch_folders`.
- Réglage GLOBAL `watch_folders` (défaut vrai).

Le service ne démarre pas seul : appeler `start()` (la fenêtre principale le fait). Aucune animation."""
from __future__ import annotations

import os

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from core import folder_watch as fw
from core.logging_setup import get_logger

log = get_logger("watch")

KEY_WATCH = "watch_folders"
MODE_OFF, MODE_WATCH, MODE_POLL = "off", "watch", "poll"


class WatchService(QObject):
    new_patterns = Signal(int)          # nombre de nouveaux motifs indexés suite à une détection
    mode_changed = Signal(str)          # « off » | « watch » | « poll »
    detected = Signal()                 # changement pertinent confirmé (copie terminée), avant l'indexation

    def __init__(self, ctx, debounce_ms: int = 3000, stable_ms: int = 1000, poll_ms: int = 60_000,
                 heartbeat_ms: int = 3000, retry_ms: int = 5000, max_dirs: int | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.max_dirs = max_dirs if max_dirs is not None else fw.default_cap()
        self.mode = MODE_OFF
        self._arm_gen = 0           # jeton : seul le dernier armement asynchrone est appliqué
        self._started = False
        self._sig: tuple | None = None
        self._dirs: list[str] = []
        self._roots: list[str] = []
        self._known: dict[str, dict] = {}
        self._pending: set[str] = set()
        self._prev: dict[str, dict] | None = None
        self._mtimes: dict[str, int] | None = None
        self._polling = False
        self._want_index = False
        self._awaiting = False
        self._added = 0
        self._run_added = 0
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_dir_changed)
        self._debounce = self._timer(debounce_ms, self._on_debounce)
        self._stable = self._timer(stable_ms, self._on_debounce)
        self._poll = QTimer(self)
        self._poll.setInterval(poll_ms)
        self._poll.timeout.connect(self._poll_tick)
        self._heart = QTimer(self)
        self._heart.setInterval(heartbeat_ms)
        self._heart.timeout.connect(self._heartbeat)
        self._retry = self._timer(retry_ms, self._try_index)
        ctx.database_changed.connect(self.refresh)
        ctx.indexing.finished.connect(self._indexing_finished)
        ctx.indexing.failed.connect(self._indexing_failed)

    def _timer(self, ms: int, slot) -> QTimer:
        t = QTimer(self)
        t.setSingleShot(True)
        t.setInterval(ms)
        t.timeout.connect(slot)
        return t

    # --- cycle de vie ----------------------------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        try:
            return bool(self._ctx.settings.get(KEY_WATCH, True))
        except Exception:  # noqa: BLE001 - base fermée pendant un changement
            return False

    def set_enabled(self, on: bool) -> None:
        """Active/désactive (réglage global `watch_folders`) et réarme tout de suite."""
        self._ctx.settings.set(KEY_WATCH, bool(on))
        self.refresh()

    def start(self) -> None:
        self._started = True
        self._heart.start()
        self.refresh()

    def stop(self) -> None:
        self._started = False
        self._heart.stop()
        self._disarm()
        self._set_mode(MODE_OFF)

    def _set_mode(self, mode: str) -> None:
        if mode != self.mode:
            self.mode = mode
            self.mode_changed.emit(mode)

    def _disarm(self) -> None:
        self._arm_gen += 1                   # périme tout armement asynchrone en cours
        for t in (self._debounce, self._stable, self._poll, self._retry):
            t.stop()
        paths = self._watcher.directories()
        if paths:
            self._watcher.removePaths(paths)
        self._pending.clear()
        self._prev = None
        self._known = {}
        self._mtimes = None
        self._dirs = []
        self._want_index = False
        self._added = 0

    def _signature(self) -> tuple:
        try:
            folders = tuple((f.path, f.enabled) for f in self._ctx.folders.list())
        except Exception:  # noqa: BLE001
            folders = ()
        return (self.enabled, folders, str(getattr(self._ctx.db, "path", "")))

    def _heartbeat(self) -> None:
        if self._started and self._signature() != self._sig:
            self.refresh()

    def refresh(self) -> None:
        """(Ré)arme la surveillance d'après les dossiers sources actuels et le réglage."""
        if not self._started or getattr(self._ctx, "_closed", False):
            return
        self._disarm()
        self._sig = self._signature()
        if not self._sig[0]:
            self._set_mode(MODE_OFF)
            return
        gen = self._arm_gen
        cand = [p for p, on in self._sig[1] if on]
        max_dirs = self.max_dirs

        def job(_c):
            # parcours et relevés du disque (parfois réseau) hors thread UI
            roots = [p for p in cand if os.path.isdir(p)]
            if not roots:
                return roots, [], False, {}
            dirs, truncated = fw.list_dirs(roots, max_dirs)
            return roots, dirs, truncated, ({} if truncated else {d: fw.snapshot_dir(d) for d in dirs})

        def done(res) -> None:
            if gen != self._arm_gen or not self._started:       # refresh/stop plus récent : résultat périmé
                return
            roots, dirs, truncated, known = res
            self._roots = roots
            if not roots:
                self._set_mode(MODE_OFF)
                return
            if truncated:
                self._to_poll()
                return
            self._dirs = dirs
            self._known = known
            failed = self._watcher.addPaths(dirs)
            if failed:                                   # descripteurs épuisés : repli sur le balayage
                self._to_poll()
                return
            self._set_mode(MODE_WATCH)

        w = self._ctx.runner.submit(job, key="folder-watch-arm", on_result=done, on_error=lambda _t: None)
        if w is None:
            self._set_mode(MODE_OFF)

    def _to_poll(self) -> None:
        """Repli sur le balayage périodique des mtimes (relevé de référence immédiat ; `_pending` conservé)."""
        paths = self._watcher.directories()
        if paths:
            self._watcher.removePaths(paths)
        self._dirs = []
        self._mtimes = None
        self._set_mode(MODE_POLL)
        self._poll.start()
        self._poll_tick()

    # --- événements ------------------------------------------------------------------------------------------
    def _on_dir_changed(self, path: str) -> None:
        self._note_change(path)

    def _note_change(self, path: str) -> None:
        if not self._started:
            return
        self._pending.add(path)
        self._stable.stop()
        self._debounce.start()                       # regroupement : redémarré à chaque événement

    def _poll_tick(self) -> None:
        if self.mode != MODE_POLL or self._polling or not self._started:
            return
        self._polling = True
        roots = list(self._roots)
        runner = self._ctx.runner

        def job(c):
            return fw.dir_mtimes(roots, c.cancel)

        def done(cur) -> None:
            if self.mode != MODE_POLL:
                return
            old, self._mtimes = self._mtimes, cur
            if old is not None:
                for d in sorted(set(cur) | set(old)):
                    if cur.get(d) != old.get(d):
                        self._note_change(d)

        w = runner.submit(job, key="folder-watch", on_result=done,
                          on_error=lambda _t: None, on_finished=lambda: setattr(self, "_polling", False))
        if w is None:
            self._polling = False

    def _on_debounce(self) -> None:
        """Relevé des fichiers pertinents des dossiers touchés ; fin de copie = relevé identique au précédent."""
        if not self._started or not self._pending:
            return
        if self.mode == MODE_WATCH:
            self._discover_subdirs()
            if self.mode != MODE_WATCH:              # repli sur le balayage : on reprend au prochain tour
                self._debounce.start()
                return
        cur = {d: fw.snapshot_dir(d) for d in sorted(self._pending)}
        if self._prev != cur:
            self._prev = cur
            self._stable.start()                     # encore en mouvement (ou premier relevé) : revérifier
            return
        self._prev = None
        pending, self._pending = self._pending, set()
        added = 0
        changed = False
        for d in pending:
            old, new = self._known.get(d, {}), cur.get(d, {})
            a, r, m = fw.diff(old, new)
            if a or r or m:
                changed = True
                added += sum(1 for n in a if fw.is_pattern(n))
            if new or d in self._known:
                self._known[d] = new
            if not os.path.isdir(d):
                self._known.pop(d, None)
        if changed:
            self._added += added
            self._want_index = True
            self.detected.emit()
            self._try_index()

    def _discover_subdirs(self) -> None:
        """Nouveaux sous-dossiers des dossiers touchés : surveillés eux aussi (ou repli sur le balayage)."""
        known = set(self._dirs)
        fresh, truncated = fw.list_dirs([d for d in sorted(self._pending) if os.path.isdir(d)], self.max_dirs)
        new = [d for d in fresh if d not in known]
        if not new:
            return
        if len(known) + len(new) > self.max_dirs or truncated:
            self._pending |= set(new)
            self._to_poll()
            return
        self._dirs += new
        self._watcher.addPaths(new)
        self._pending |= set(new)
        self._known.update({d: {} for d in new})

    # --- indexation ------------------------------------------------------------------------------------------
    def _try_index(self) -> None:
        if not self._want_index or not self._started or getattr(self._ctx, "_closed", False):
            return
        ctx = self._ctx
        busy = (ctx.indexing.running or ctx.sending or ctx.queue.pending > 0 or ctx.indexing.blocked_reason())
        if busy or self._awaiting:
            self._retry.start()                      # envoi / conversion / indexation en cours : on réessaie
            return
        self._want_index = False
        self._awaiting = True
        self._run_added, self._added = self._added, 0
        if not ctx.indexing.start():
            self._awaiting = False

    def _indexing_finished(self, result=None) -> None:
        if self._awaiting:
            self._awaiting = False
            n = getattr(result, "new_patterns", None)
            n = self._run_added if n is None else n
            if n and not getattr(result, "cancelled", False):
                self.new_patterns.emit(int(n))
        if self._want_index:
            self._retry.start()

    def _indexing_failed(self, _reason: str = "") -> None:
        if self._awaiting and not self._ctx.indexing.running:
            self._awaiting = False
