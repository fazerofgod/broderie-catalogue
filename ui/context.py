"""Contexte applicatif partagé : base, dépôts, services d'arrière-plan, arrêt propre."""
from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QUndoStack

from core import cache, discovery, explore_lists, explore_nas, explore_saved, hoops, libraries, paths, source_guard
from core.db import Database, DbError
from core.i18n import tr
from core.logging_setup import get_logger
from core.repos import HistoryRepo
from core.preview.store import ThumbStore
from core.repositories import (RepoError, SettingsRepo, SourceFolderRepo, is_within,
                               normalize_path, same_folder)
from core.settings import GlobalSettings, RoutedSettings
from core.shortcuts import Shortcuts
from ui.autotag_service import AutoTagService
from ui.deps_service import DepsService
from ui.dongle_service import DongleService, MODE_NETWORK, MODE_SIMULATION
from ui.indexing_service import IndexingService
from ui.link import KEY_FAKE, MachineLink
from ui.key_update import KeyUpdateService
from ui.notify import NotifyBridge
from ui.send_queue import SendQueue
from ui.send_service import SendService
from ui.simulator_controller import SimulatorController
from ui.watch_service import WatchService
from ui.workers import TaskRunner

log = get_logger("context")

KEY_ONBOARDING = "onboarding_done"
KEY_MODE = "dongle_mode"
KEY_URL = "dongle_url"
KEY_SIM = "simulator"
KEY_HOSTNAME = "key_hostname"
DB_NAME = "catalogue.sqlite3"


def _within(child: str, parent: str) -> bool:
    return is_within(child, parent)


class AppContext(QObject):
    database_changed = Signal()
    library_changed = Signal(str)       # id de la bibliothèque devenue active (après database_changed)
    thumbs_reset = Signal()             # cache de vignettes vidé : les vues doivent redemander leurs rendus
    shortcuts_changed = Signal()        # raccourcis personnalisés modifiés (core.shortcuts) : réappliquer aux actions
    assignments_changed = Signal(list)  # ids de motifs dont les bobines attribuées ont changé (cascade, annulation)
    explore_lists_changed = Signal()    # listes de sources relues : sites, comptes et réglages à rafraîchir
    orientation_changed = Signal(list)  # ids de cartes dont l'orientation mémorisée a changé (vignettes à pivoter)

    def __init__(self, parent: QObject | None = None, poll_ms: int = 5000) -> None:
        super().__init__(parent)
        if not paths.demo_active():
            libraries.ensure_registry()          # crée ou migre le registre (ancien format)
        paths.ensure_dirs()
        self.db = Database(paths.db_path())
        self.settings: RoutedSettings | None = None
        self.library: libraries.Library | None = self._current_library()
        self._unguard = source_guard.add_provider(self._protected_sources)
        self.library_changed.connect(lambda _id: libraries.invalidate_sources_cache())
        try:
            cache.migrate_legacy_thumbs()      # anciennes vignettes (dans les données) : abandonnées
        except OSError:
            pass
        self._make_repos()
        self.runner = TaskRunner(max_threads=4)
        self.simulator = SimulatorController(self.settings.get(KEY_SIM, {}), parent=self)
        self.dongle = DongleService(self.runner, poll_ms=poll_ms, parent=self)
        self.indexing = IndexingService(self.runner, lambda: self.db.path,
                                        lambda: sum(1 for f in self.folders.list() if f.enabled),
                                        parent=self)
        self.autotag = AutoTagService(self.runner, lambda: self.db.path, self.settings, self.indexing,
                                      parent=self)
        self.deps = DepsService(self.runner, self.settings, parent=self)
        self.undo = QUndoStack(self)                  # Annuler/Rétablir du catalogue (favori, tags, retrait)
        self.undo.setUndoLimit(50)
        self.database_changed.connect(self.undo.clear)           # changement de base ou de bibliothèque
        self.indexing.finished.connect(self.undo.clear)          # réanalyse : les id et les lignes ont pu changer
        self.sender = SendService(self)
        self.dongle.can_discover = lambda: not self.sending and not self.key_busy
        self.dongle.relocator = self.use_network
        self.key_busy = False                # dépôt libre en cours (page Relais Wi-Fi USB) : refuse tout envoi
        self._busy_checks: list[Callable[[], str | None]] = []
        self.link = MachineLink(self, parent=self)
        self.queue = SendQueue(self, parent=self)
        self.shortcuts = Shortcuts(self.settings)
        self.shortcuts.add_listener(self.shortcuts_changed.emit)
        hoops.bind(self.settings)               # « Mes cerceaux » : cadres actifs (machine.set_active)
        self.watch = WatchService(self, parent=self)      # démarré par la fenêtre principale (`watch.start()`)
        self.notifier = NotifyBridge(self, parent=self)
        self.key_update = KeyUpdateService(self, parent=self)     # mise à jour du logiciel de la clé (par le Wi-Fi)
        self.thumb_store = None                 # renseigné par ThumbLoader (Paramètres › Stockage)
        self.discover = discovery.discover      # injectable (tests : aucun accès réseau)
        self.simulator.started.connect(self._sim_started)
        self._closed = False
        self._lists_timer = QTimer(self)                       # listes de sources : relecture toutes les 24 h
        self._lists_timer.timeout.connect(self.refresh_explore_lists)
        self._lists_timer.start(explore_lists.REFRESH_S * 1000)
        self._history_timer = QTimer(self)                     # historique d'Explorer : purge au démarrage puis toutes les heures
        self._history_timer.timeout.connect(self.purge_explore_history)
        self._history_timer.start(3600 * 1000)
        self.purge_explore_history()
        QTimer.singleShot(3000, self.refresh_explore_lists)    # et peu après le démarrage (en tâche de fond)

    def purge_explore_history(self) -> None:
        days = self.settings.get(explore_saved.KEY_DAYS, explore_saved.DEFAULT_DAYS)
        explore_saved.purge(days if isinstance(days, int) and 1 <= days <= 90 else explore_saved.DEFAULT_DAYS)

    def refresh_explore_lists(self, force: bool = False) -> None:
        """Relit les listes de sources dues (toutes si `force`) hors du thread d'interface ; `explore_lists_changed` à la fin."""
        if self._closed or self.settings is None:
            return
        s = self.settings
        self.runner.submit(lambda tc: explore_lists.refresh_all(s, force=force), key="explore-lists",
                           on_result=lambda changed: changed and self.explore_lists_changed.emit(),
                           on_error=lambda e: log.warning("listes de sources : %r", e))

    _last_active: list[str] = []

    def _protected_sources(self) -> list[str]:
        """Sources protégées en écriture : celles de la bibliothèque ACTIVE (lues en direct) et de toutes les
        autres bibliothèques du registre (lecture seule, cache validé par la base ; indisponible : ignorée)."""
        out: list[str] = []
        try:
            self._last_active = [f.path for f in self.folders.list()]
        except Exception as exc:  # noqa: BLE001 - base fermée/verrouillée : on garde les derniers dossiers lus (jamais d'échec ouvert)
            log.warning("dossiers sources protégés : lecture impossible (%r), derniers connus conservés", exc)
        out.extend(self._last_active)
        if not paths.demo_active():
            out.extend(libraries.all_source_folders())
        return out

    @staticmethod
    def _current_library() -> libraries.Library | None:
        """Bibliothèque correspondant à l'emplacement effectif ; None en repli de session
        (« aucune bibliothèque » : emplacement par défaut provisoire)."""
        if paths.demo_active():
            return libraries.demo_library()
        if paths.session_override_active():
            return None
        return libraries.get_active()

    @property
    def has_library(self) -> bool:
        return self.library is not None

    def _make_repos(self) -> None:
        repo = SettingsRepo(self.db)
        if self.settings is None:
            # Réglages globaux hors base (JSON) + réglages de la bibliothèque, derrière une façade
            # unique : ThemeController, Sidebar… peuvent la garder entre deux bibliothèques.
            self.settings = RoutedSettings(GlobalSettings(paths.global_settings_path()), repo)
            self.settings.migrate_from_repo(repo)
            self.settings.migrate_from_repo(repo, ("explore_sites", "explore_favorites", "explore_download_dir"),
                                            "_migrated_explore")   # clés Explorer ajoutées après le 1er marqueur
        else:
            self.settings.rebind(repo)
        explore_nas.apply_setting(self.settings.get(explore_nas.KEY_URL))
        explore_lists.register(self.settings)   # registre des sites perso et de liste dès le démarrage
        self.folders = SourceFolderRepo(self.db)
        self.history = HistoryRepo(self.db)
        try:
            self.history.mark_orphans_unknown()   # envois « running » d'une session interrompue
        except Exception:  # noqa: BLE001 - base en lecture seule : sans gravité
            pass

    # --- connexion à la clé ---------------------------------------------------
    def _sim_started(self, url: str) -> None:
        if not self.link.fake:
            return                           # démarrage tardif : le mode simulation a été quitté entre-temps
        self.dongle.set_simulation(url)      # la connexion réelle enregistrée n'est pas modifiée

    @property
    def sending(self) -> bool:
        return self.sender.running

    def use_simulation(self) -> None:
        """Mode `fake` : FakeKey démarre, la connexion est établie au signal `started`."""
        self.link.set_fake(True)        # refusé pendant un envoi

    def use_network(self, url: str) -> None:
        if self.sending:
            return
        self.link.set_fake(False, reopen=False)
        self.settings.set(KEY_MODE, MODE_NETWORK)
        self.settings.set(KEY_URL, url)
        self.dongle.set_network(url)

    def use_later(self) -> None:
        if self.sending:
            return
        self.link.set_fake(False, reopen=False)
        self.dongle.clear()
        self.settings.set(KEY_MODE, None)

    def forget_key(self) -> bool:
        """Oublie la clé enregistrée (adresse, nom, mode). Refusé (False) pendant un envoi."""
        if self.sending:
            return False
        self.link.set_fake(False, reopen=False)         # comme `use_later` : sortie du mode simulation
        for k in (KEY_URL, KEY_HOSTNAME, KEY_MODE):
            self.settings.set(k, None)
        self.dongle.clear()
        return True

    def save_simulator_config(self) -> None:
        self.settings.set(KEY_SIM, self.simulator.config)

    @property
    def simulator_configured(self) -> bool:
        """L'utilisateur a déjà réglé le simulateur : ses valeurs priment sur celles du mode `fake`."""
        return self.settings.get(KEY_SIM) is not None

    def restore_network(self) -> None:
        """Connexion réelle enregistrée, si elle existe."""
        if self.settings.get(KEY_MODE) == MODE_NETWORK and self.settings.get(KEY_URL):
            self.dongle.set_network(self.settings.get(KEY_URL))
        else:
            self.dongle.clear()

    def restore_connection(self, force_fake: bool = False) -> None:
        if self.settings.get(KEY_MODE) == MODE_SIMULATION:      # ancien réglage : devient le mode `fake`
            self.settings.set(KEY_MODE, None)
            self.settings.set(KEY_FAKE, True)
        self.link.restore(force_fake)

    # --- dossiers -------------------------------------------------------------
    def validate_source(self, path: str) -> str | None:
        """Message d'erreur si le dossier ne peut pas être une source, sinon None."""
        norm = normalize_path(path)
        data = normalize_path(paths.data_dir())
        if _within(norm, data) or _within(data, norm):
            return tr("Ce dossier chevauche l'emplacement des données de l'application.")
        if not paths.demo_active():
            try:
                libs = libraries.list_libraries()
            except Exception:  # noqa: BLE001
                libs = []
            for lib in libs:                      # données de TOUTES les bibliothèques, pas seulement l'active
                d = normalize_path(lib.data_dir)
                if _within(norm, d) or _within(d, norm):
                    return tr("Ce dossier chevauche l'emplacement des données de la bibliothèque « {name} ».", name=lib.name)
        cache_dir = normalize_path(paths.cache_dir())
        if _within(norm, cache_dir) or _within(cache_dir, norm):
            return tr("Ce dossier chevauche l'emplacement du cache de l'application.")
        return None

    def add_source(self, path: str) -> str | None:
        err = self.validate_source(path)
        if err:
            return err
        try:
            self.folders.add(path)
        except RepoError as exc:
            return str(exc)
        libraries.invalidate_sources_cache()
        return None

    def validate_data_dir(self, path: str) -> str | None:
        norm = normalize_path(path)
        for f in self.folders.list():
            if _within(norm, f.path):
                return tr("Cet emplacement est dans le dossier source « {path} ».", path=f.path)
            if _within(f.path, norm):
                return tr("Cet emplacement contient le dossier source « {path} ».", path=f.path)
        try:
            libraries.check_data_dir_location(norm)     # sources des autres bibliothèques
        except libraries.LibraryError as exc:
            return str(exc)
        p = Path(norm)
        if not p.is_dir():
            return tr("Ce dossier est introuvable.")
        if not os.access(norm, os.W_OK | os.X_OK):
            return tr("Ce dossier n'est pas accessible en écriture.")
        return None

    def change_data_dir(self, path: str | None,
                        confirm_existing: Callable[[Path], bool] | None = None) -> str | None:
        """Déplace base et carte SD simulée vers un nouvel emplacement (le cache de vignettes n'est
        plus copié : il vit dans le dossier de cache de l'application et se reconstruit seul).

        - emplacement vide : la base est copiée via `sqlite3.Connection.backup`, thumbs et
          simulator_sd sont copiés ;
        - base valide déjà présente : utilisée telle quelle si `confirm_existing(dossier)` accepte ;
        - l'ancien emplacement n'est jamais supprimé ;
        - bootstrap.json n'est écrit qu'après ouverture réussie de la nouvelle base ; en cas
          d'échec, tout ce qui a été créé est retiré et l'ancienne base reste active.
        `path=None` rétablit l'emplacement par défaut. Retourne un message d'erreur ou None.
        """
        if path is not None:
            err = self.validate_data_dir(path)
            if err:
                return err
        busy = self._busy_message()
        if busy:
            return busy
        self._stop_autotag()
        target = Path(normalize_path(path)) if path is not None else paths.base_dir()
        current = paths.data_dir()
        if same_folder(str(target), str(current)):
            if path is None and paths.custom_data_dir() is not None:
                paths.set_custom_data_dir(None)      # réglage devenu inutile (repli de session)
            return None
        if is_within(str(target), str(paths.simulator_sd_dir())):
            return tr("Cet emplacement est dans la carte SD simulée actuelle.")
        new_db_file = target / DB_NAME
        reuse = new_db_file.exists()
        if reuse:
            if confirm_existing is None or not confirm_existing(target):
                return tr("Une base existe déjà à cet emplacement : changement annulé.")
        else:
            for sub in ("simulator_sd",):
                d = target / sub
                if d.exists() and (not d.is_dir() or any(d.iterdir())):
                    return tr("L'emplacement n'est pas vide (« {sub} » existe déjà) : changement annulé.", sub=sub)
        was_sim = self.simulator.running
        if was_sim:
            self.simulator.stop_sync()
        prev_bootstrap = paths.read_bootstrap()
        was_override = paths.session_override_active()
        created: list[Path] = []
        new_db: Database | None = None
        try:
            target.mkdir(parents=True, exist_ok=True)
            if not reuse:
                tmp = target / (DB_NAME + ".migrating")
                created.append(tmp)
                dest = sqlite3.connect(str(tmp))
                try:
                    self.db.connection().backup(dest)
                finally:
                    dest.close()
                created += [new_db_file, *(target / (DB_NAME + e) for e in ("-wal", "-shm"))]
                os.replace(tmp, new_db_file)
                for sub, src in (("simulator_sd", paths.simulator_sd_dir()),):
                    if src.is_dir():
                        created.append(target / sub)
                        shutil.copytree(src, target / sub, dirs_exist_ok=True)
            new_db = Database(new_db_file)
            verdict = new_db.connection().execute("PRAGMA quick_check").fetchone()[0]
            if verdict != "ok":
                raise DbError(tr("base endommagée ({verdict})", verdict=verdict))
            paths.set_custom_data_dir(path)
            paths.ensure_dirs()
        except Exception as exc:  # noqa: BLE001 - rollback complet quelle que soit la cause
            log.error("Changement d'emplacement échoué (%s)", type(exc).__name__)
            if new_db is not None:
                new_db.close_all()
            if paths.read_bootstrap() != prev_bootstrap:
                try:
                    paths.write_bootstrap(prev_bootstrap)
                except OSError:
                    pass
            if was_override:
                paths.use_default_for_session()
            for p in reversed(created):
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
            if was_sim:
                self.simulator.start(self.simulator.config)
            return tr("Impossible de changer l'emplacement : {err}", err=getattr(exc, 'message', None) or exc)
        old, self.db = self.db, new_db
        self._make_repos()
        old.close_all()                      # l'ancienne base reste intacte sur le disque
        self.library = self._current_library()
        if was_sim:
            self.simulator.start(self.simulator.config)
        self.database_changed.emit()
        return None

    # --- bibliothèques (catalogues séparés) ------------------------------------
    def _stop_autotag(self) -> None:
        """L'analyse des tags (reprenable, connexion propre à l'ancienne base) est interrompue avant un
        changement de base ; pas d'attente : une boucle d'événements ici détruirait la vue qui déclenche.
        Le job est déclaré périmé : son résultat ne touche ni la nouvelle bibliothèque ni les réglages."""
        self.autotag.abandon()

    def add_busy_check(self, fn: Callable[[], str | None]) -> None:
        """Enregistre un prédicat « activité incompatible avec un changement de base » : retourne le message
        de refus (français) ou None. Ex. la conversion en EXP, propriété de la fenêtre."""
        self._busy_checks.append(fn)

    def remove_busy_check(self, fn: Callable[[], str | None]) -> None:
        if fn in self._busy_checks:
            self._busy_checks.remove(fn)

    def _busy_message(self) -> str | None:
        if self.indexing.running:
            return tr("Une analyse est en cours : annulez-la ou attendez sa fin.")
        if self.sending:
            return tr("Un envoi vers la clé est en cours : attendez sa fin.")
        if self.key_busy:
            return tr("Un dépôt de fichiers sur la clé est en cours : attendez sa fin.")
        for check in self._busy_checks:
            msg = check()
            if msg:
                return msg
        return None

    def switch_library(self, library_id: str) -> str | None:
        """Ouvre une autre bibliothèque, SANS copie. Retourne un message d'erreur ou None.
        Refus pendant une indexation ou un envoi. En cas d'échec d'ouverture, l'ancienne reste active
        et le registre inchangé. Émet `database_changed` puis `library_changed(id)`."""
        if paths.demo_active():
            return tr("Le mode démonstration n'a qu'une seule bibliothèque.")
        lib = libraries.get(library_id)
        if lib is None:
            return tr("Bibliothèque introuvable.")
        if self.library is not None and lib.id == self.library.id:
            return None
        busy = self._busy_message()
        if busy:
            return busy
        self._stop_autotag()
        if not lib.available or not lib.db_path.is_file():
            return tr("Le dossier de la bibliothèque « {name} » est introuvable ou sans catalogue.", name=lib.name)
        was_sim = self.simulator.running
        if was_sim:
            self.simulator.stop_sync()
        new_db: Database | None = None
        prev_boot = paths.read_bootstrap()
        prev_override = paths.session_override_active()
        try:
            new_db = Database(lib.db_path)
            verdict = new_db.connection().execute("PRAGMA quick_check").fetchone()[0]
            if verdict != "ok":
                raise DbError(tr("base endommagée ({verdict})", verdict=verdict))
            libraries.set_active(lib.id)
            paths.clear_session_override()
            paths.ensure_dirs()
        except Exception as exc:  # noqa: BLE001 - rollback complet quelle que soit la cause
            log.error("Changement de bibliothèque échoué (%s)", type(exc).__name__)
            if new_db is not None:
                new_db.close_all()
            if paths.read_bootstrap() != prev_boot:
                try:
                    paths.write_bootstrap(prev_boot)
                except OSError:
                    pass
            if prev_override:
                paths.use_default_for_session()
            if was_sim:
                self.simulator.start(self.simulator.config)
            return tr("Impossible d'ouvrir la bibliothèque : {err}", err=getattr(exc, 'message', None) or exc)
        old, self.db = self.db, new_db
        self._make_repos()
        self.library = lib
        if self.thumb_store is not None:        # cache de vignettes de CETTE bibliothèque
            self.thumb_store = ThumbStore(max_bytes=self.thumb_store.max_bytes)
        old.close_all()                         # l'ancienne base reste intacte sur le disque
        if was_sim:
            self.simulator.start(self.simulator.config)
        self.database_changed.emit()
        self.library_changed.emit(lib.id)
        return None

    def create_library(self, name: str, parent_dir=None, icon: str | None = None,
                       activate: bool = False) -> libraries.Library:
        """Crée une bibliothèque vide (LibraryError si impossible) ; l'ouvre si `activate`."""
        lib = libraries.create(name, parent_dir, icon)
        if activate:
            err = self.switch_library(lib.id)
            if err:
                raise libraries.LibraryError(err)
        return lib

    def remove_library(self, library_id: str, switch_to: str | None = None) -> str | None:
        """Retire une bibliothèque du registre (fichiers conservés). Si elle est ouverte, `switch_to`
        est ouverte d'abord. Retourne un message d'erreur ou None (refus pendant indexation, envoi, conversion)."""
        busy = self._busy_message()
        if busy:
            return busy
        try:
            if self.library is not None and self.library.id == library_id:
                if switch_to is None:
                    libraries.remove(library_id)          # lève l'erreur explicite
                err = self.switch_library(switch_to)
                if err:
                    return err
            libraries.remove(library_id, switch_to=None)
        except libraries.LibraryError as exc:
            return str(exc)
        return None

    def empty_cache_and_reload(self, background: bool = False) -> tuple[int, int] | None:
        """Vide le cache de vignettes de la bibliothèque ACTIVE, puis `thumbs_reset` : les caches
        mémoire sont vidés et les vues redemandent leurs rendus. Synchrone (retourne
        (fichiers, octets)) ou, avec `background`, sur le TaskRunner (retourne None)."""
        store = self.thumb_store
        root = store.root if store is not None else paths.thumbs_dir()

        def job(_c=None):
            return store.clear() if store is not None else cache.clear_thumbs(root)

        if background:
            self.runner.submit(job, on_finished=self.thumbs_reset.emit)
            return None
        res = job()
        self.thumbs_reset.emit()
        return res

    # --- cache de vignettes ---------------------------------------------------
    def cache_limit_bytes(self) -> int:
        return cache.limit_bytes(self.settings)

    def set_cache_limit_mb(self, mb: int, store=None) -> int:
        mb = cache.normalize_limit(mb)
        self.settings.set(cache.KEY_LIMIT, mb)
        if store is not None:
            store.set_max_bytes(mb * cache.MB)
        return mb

    def known_shas(self, db: Database | None = None) -> set[str]:
        return {r[0] for r in (db or self.db).connection().execute("SELECT sha256 FROM pattern")}

    # --- arrêt ----------------------------------------------------------------
    def shutdown(self) -> None:
        """Annule les tâches, stoppe le simulateur, ferme la base. Idempotent."""
        if self._closed:
            return
        self._closed = True
        self.undo.clear()
        self._unguard()
        self.watch.stop()
        hoops.bind(None)
        self.queue.cancel_all()
        self.dongle.stop()
        self.indexing.cancel()
        self.autotag.cancel()
        self.simulator.shutdown()          # d'abord : interrompt les sondages en cours vers le simulateur
        if not self.runner.shutdown(4000):
            log.warning("Arrêt : des tâches tournent encore, base laissée ouverte (le processus se termine)")
            return                          # fermer la base sous un envoi en cours ferait écrire dans une connexion morte
        self.db.close_all()
        log.info("Arrêt propre terminé")
