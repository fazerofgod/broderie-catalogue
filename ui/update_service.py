"""Mises à jour de l'application (GitHub Releases) côté interface : vérification, téléchargement, installation.

Propriété du contexte (à instancier avec `UpdateService(ctx.runner, ctx.settings, busy=ctx._busy_message)`).
Toute opération réseau ou disque tourne dans `ctx.runner` ; les signaux arrivent dans le thread UI.
Réglages globaux : `update_auto_check` (vrai), `update_channel` (« stable »), `update_last_check`
(horodatage), `update_skipped_version`. Voir `core/updater.py` pour le flux et la sécurité.
"""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QObject, Signal

from core import updater, version as appversion
from core.logging_setup import get_logger
from core.updater import UpdateInfo, UpdateNotWritable
from ui.workers import TaskRunner
from core.i18n import tr

log = get_logger("update")

KEY_AUTO = "update_auto_check"
KEY_CHANNEL = "update_channel"
KEY_LAST = "update_last_check"
KEY_SKIPPED = "update_skipped_version"
KEY_TEST = "update_test_version"         # version simulée (test de la mise à jour)
CHANNELS = ("stable", "beta")

IDLE, CHECKING, DOWNLOADING, READY, INSTALLING = "idle", "checking", "downloading", "ready", "installing"


class UpdateService(QObject):
    available = Signal(object)        # UpdateInfo : nouvelle version proposée
    up_to_date = Signal()             # vérification manuelle : rien de nouveau
    progress = Signal(int, int)       # octets reçus, octets attendus (0 : inconnu)
    ready = Signal(object)            # UpdateInfo : .dmg téléchargé et vérifié (`downloaded_path`)
    failed = Signal(str)              # message français (jamais émis pour une vérification automatique)
    not_writable = Signal(str)        # dossier de l'app non inscriptible : message ; `open_installer_image()` possible
    restart_required = Signal()       # installation préparée : l'UI doit QUITTER l'application maintenant
    state_changed = Signal(str)

    def __init__(self, runner: TaskRunner, settings, parent: QObject | None = None, *,
                 busy: Callable[[], str | None] | None = None, current: str | None = None,
                 app_path=None, clock: Callable[[], float] = time.time) -> None:
        super().__init__(parent)
        self._runner = runner
        self._settings = settings
        self._busy = busy
        self._current = current
        self._app_path = app_path
        self._clock = clock
        self._worker = None
        self.state = IDLE
        self.info: UpdateInfo | None = None
        self.downloaded_path = None

    # --- réglages ---------------------------------------------------------------------------------
    @property
    def current_version(self) -> str:
        return self._current or self.test_version or appversion.current_version()

    @property
    def test_version(self) -> str | None:
        v = appversion.parse(self._settings.get(KEY_TEST) or "")
        return str(v) if v else None

    def set_test_version(self, text: str | None) -> None:
        """Version simulée pour tester la mise à jour (vide = version réelle) ; effacée après une installation."""
        text = (text or "").strip()
        if text and appversion.parse(text) is None:
            raise ValueError(text)
        self._settings.set(KEY_TEST, text or None)
        self.info = None

    @property
    def auto_check(self) -> bool:
        return bool(self._settings.get(KEY_AUTO, True))

    def set_auto_check(self, on: bool) -> None:
        self._settings.set(KEY_AUTO, bool(on))

    @property
    def channel(self) -> str:
        c = self._settings.get(KEY_CHANNEL, "stable")
        return c if c in CHANNELS else "stable"

    def set_channel(self, channel: str) -> None:
        if channel not in CHANNELS:
            raise ValueError("canal inconnu")
        self._settings.set(KEY_CHANNEL, channel)
        self.info = None

    @property
    def last_check(self) -> float:
        try:
            return float(self._settings.get(KEY_LAST, 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    @property
    def skipped_version(self) -> str | None:
        return self._settings.get(KEY_SKIPPED) or None

    def skip_version(self, version: str | None = None) -> None:
        """« Ignorer cette version » : plus de proposition automatique pour elle (la vérification manuelle
        la propose toujours)."""
        v = version or (self.info.version if self.info else None)
        if v:
            self._settings.set(KEY_SKIPPED, v)

    @property
    def busy(self) -> bool:
        return self.state in (CHECKING, DOWNLOADING, INSTALLING)

    @property
    def frozen(self) -> bool:
        """Application figée (.app) ; sinon mode sources (`mode`)."""
        return appversion.is_frozen()

    @property
    def mode(self) -> str:
        """« app » (.app figée), « git » (checkout) ou « archive » (sources extraites d'une release)."""
        return "app" if self.frozen else updater.source_mode()

    def can_auto(self, info: UpdateInfo | None = None) -> bool:
        """« Mettre à jour » en un clic possible pour `info` (par défaut `self.info`)."""
        info = info or self.info
        if info is None:
            return False
        mode = self.mode
        if mode == "app":
            return bool(info.downloadable and info.sha256)
        return mode == updater.GIT or bool(info.source_url and info.source_sha256)

    def pop_install_failure(self) -> str | None:
        """Échec d'une installation terminée après la fermeture (l'ancienne version a été relancée)."""
        return updater.pop_failure()

    def _set(self, state: str) -> None:
        self.state = state
        self.state_changed.emit(state)

    # --- vérification -----------------------------------------------------------------------------
    def check_if_due(self, interval: float = updater.CHECK_INTERVAL_S) -> bool:
        """Vérifie si le réglage est actif et si la dernière vérification date de plus de `interval` s
        (0 : à chaque lancement). Échec (hors-ligne…) silencieux, journalisé. True si une vérification est lancée."""
        if not self.auto_check or self.busy or not updater.is_due(self.last_check, self._clock(), interval):
            return False
        return self._start_check(manual=False)

    def check_now(self) -> bool:
        """Vérification demandée par l'utilisateur : signale aussi `up_to_date` et les échecs."""
        return self._start_check(manual=True)

    def _start_check(self, manual: bool) -> bool:
        if self.busy:
            return False
        current, channel = self.current_version, self.channel

        def job(_ctx):
            return updater.check(current, channel, 5.0 if not manual else 10.0)

        def done(info) -> None:
            self._settings.set(KEY_LAST, self._clock())
            self._set(IDLE)
            self.info = info
            if info is None:
                if manual:
                    self.up_to_date.emit()
                return
            if not manual and info.version == self.skipped_version:
                return
            self.available.emit(info)

        def error(text: str) -> None:
            self._set(IDLE)
            log.info("Vérification des mises à jour impossible (%s)", "manuelle" if manual else "automatique")
            if manual:
                self.failed.emit(text)

        self._worker = self._runner.submit(job, key="update-check", on_result=done, on_error=error)
        if self._worker is None:
            return False
        self._set(CHECKING)
        return True

    def update_now(self, info: UpdateInfo | None = None) -> bool:
        """Un clic : télécharge (si besoin) puis installe et relance ; `state_changed` suit chaque étape."""
        if info is not None:
            self.info = info
        if self.state == READY and self.downloaded_path is not None or self.mode == updater.GIT:
            return self.install_and_restart()
        return self.download(then_install=True)

    # --- téléchargement ---------------------------------------------------------------------------
    def download(self, then_install: bool = False) -> bool:
        """Télécharge le .dmg (ou l'archive des sources) de `self.info`, SHA-256 obligatoire ; `progress` puis
        `ready`, ou directement l'installation si `then_install`."""
        info = self.info
        if info is None or self.busy:
            return False
        if not self.can_auto(info):
            self.failed.emit(tr("Cette version n'est pas téléchargeable automatiquement (fichier ou empreinte "
                                "absents de la release)."))
            return False

        fetch = updater.download if self.mode == "app" else updater.download_source

        def job(ctx):
            return fetch(info, updater.updates_dir(), lambda d, t: ctx.progress(d, t), ctx.cancel)

        def done(path) -> None:
            self.downloaded_path = path
            self._set(READY)
            if then_install and self.install_and_restart():
                return
            self.ready.emit(info)

        def error(text: str) -> None:
            self._set(IDLE)
            self.failed.emit(text)

        self._worker = self._runner.submit(job, key="update-download", on_result=done, on_error=error,
                                           on_progress=lambda d, t, _x: self.progress.emit(d, t))
        if self._worker is None:
            return False
        self._set(DOWNLOADING)
        return True

    def cancel(self) -> None:
        if self._worker is not None and self.state == DOWNLOADING:
            self._worker.cancel()

    # --- installation -----------------------------------------------------------------------------
    def install_and_restart(self) -> bool:
        """« Installer et relancer » : prépare la nouvelle app (hors thread UI) puis émet `restart_required`
        (l'UI ferme alors l'application ; un script détaché termine le remplacement et relance).
        Refus (échec ou `not_writable`) : l'app n'est pas touchée."""
        mode, info = self.mode, self.info
        if self.busy or info is None:
            return False
        if mode != updater.GIT and (self.state != READY or self.downloaded_path is None):
            return False
        msg = self._busy() if self._busy else None
        if msg:
            self.failed.emit(msg)
            return False
        dmg, app = self.downloaded_path, self._app_path
        back = READY if dmg is not None else IDLE
        relaunch = [] if mode == "app" else self._relaunch_command()

        def job(_ctx):
            if mode != "app":
                updater.install_source(info, dmg, relaunch=relaunch)
                return None
            try:
                updater.install(dmg, app)
            except UpdateNotWritable as exc:        # cas typé : retourné (le runner ne transmet que du texte)
                return str(exc)
            return None

        def done(not_writable) -> None:
            self._set(back)
            if not_writable:
                self.not_writable.emit(not_writable)
            else:
                self._settings.set(KEY_TEST, None)      # l'app relancée affiche sa vraie version
                self.restart_required.emit()

        def error(text: str) -> None:
            self._set(back)
            self.failed.emit(text)

        self._worker = self._runner.submit(job, key="update-install", on_result=done, on_error=error)
        if self._worker is None:
            return False
        self._set(INSTALLING)
        return True

    @staticmethod
    def _relaunch_command() -> list[str]:
        """Mode sources : relance via run.sh (réinstalle les dépendances si requirements.txt a changé)."""
        from ui import restart
        run_sh = updater.source_root() / "run.sh"
        if run_sh.is_file():
            return ["/bin/bash", str(run_sh), *restart.RAW_ARGV[1:]]
        prog, args = restart._command()
        return [prog, *args]

    def open_installer_image(self) -> bool:
        """Ouvre le .dmg téléchargé dans le Finder (installation manuelle)."""
        if self.downloaded_path is None:
            return False
        updater.open_dmg(self.downloaded_path)
        return True
