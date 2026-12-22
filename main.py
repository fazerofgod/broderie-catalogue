#!/usr/bin/env python3
"""Point d'entrée de Broderie Catalogue."""
from __future__ import annotations

import logging
import os
import sys
import traceback

from core.i18n import tr          # tr() à l'usage : avant `set_language`, les textes restent français



def _dock_name(name: str) -> None:
    """Lancé par `python main.py`, le Dock afficherait « Python » : renomme le bundle courant avant NSApplication."""
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSBundle
        info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = name
    except Exception:  # noqa: BLE001 — purement cosmétique : jamais bloquant
        pass

def _fatal_console(message: str) -> None:
    """Erreur avant que Qt soit disponible : stderr + boîte de dialogue macOS si possible."""
    print(tr("Erreur : {message}", message=message), file=sys.stderr)
    if sys.platform == "darwin" and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        import subprocess
        safe = message.replace("\\", "\\\\").replace('"', '\\"')
        try:
            subprocess.run(["osascript", "-e",
                            f'display alert "Broderie Catalogue" message "{safe}" as critical'],
                           timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            pass


def _fatal_box(message: str, details: str = ""):
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Icon.Critical, tr("Erreur"), message)
    box.setInformativeText(tr("Le détail technique est enregistré dans le journal de l'application."))
    if details:
        box.setDetailedText(details)
    return box


def _show_fatal(message: str, details: str = "") -> None:
    """Boîte bloquante : réservée au démarrage (pas encore de boucle d'événements), jamais au hook d'exception."""
    from PySide6.QtWidgets import QApplication
    if QApplication.instance() is None:
        _fatal_console(message)
        return
    _fatal_box(message, details).exec()


def _install_excepthook(splash) -> None:
    """Erreur non gérée : journalisée avec sa trace, puis signalée par une boîte NON modale ouverte plus tard, depuis la
    boucle principale. Jamais d'`exec()` dans le hook : appelé en plein `paintEvent`, une boucle modale repeint la
    fenêtre pendant son propre dessin (SIGSEGV dans QBackingStore::flush, Mac Intel sous macOS 11) ; appelé depuis un
    thread de travail, il créerait un widget hors du thread UI."""
    from PySide6.QtCore import QObject, Qt, Signal
    from PySide6.QtWidgets import QApplication

    class _Relay(QObject):
        report = Signal(str)

    relay = _Relay(QApplication.instance())         # vit dans le thread UI : l'émission y est toujours mise en file
    shown: list = []                                # boîte ouverte : une erreur répétée à chaque image n'en empile pas

    def show(text: str) -> None:
        if shown:
            return
        try:
            splash.close()
        except RuntimeError:                        # écran de démarrage déjà détruit
            pass
        box = _fatal_box(tr("Une erreur inattendue est survenue."), text)
        box.finished.connect(lambda _r: (shown.clear(), box.deleteLater()))
        shown.append(box)
        box.open()

    relay.report.connect(show, Qt.ConnectionType.QueuedConnection)

    def excepthook(etype, value, tb) -> None:
        logging.getLogger("broderie.main").error("Exception non gérée : %s", etype.__name__, exc_info=(etype, value, tb))
        relay.report.emit("".join(traceback.format_exception(etype, value, tb)))

    sys.excepthook = excepthook


CHOICE_RETRY, CHOICE_DEFAULT, CHOICE_QUIT = "retry", "default", "quit"


def _ask_unusable_location(message: str) -> str:
    """Dialogue Réessayer / Utiliser l'emplacement par défaut / Quitter."""
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Icon.Warning, tr("Emplacement des données inutilisable"), message)
    box.setInformativeText(tr("Vous pouvez réessayer (par exemple après avoir branché le disque), "
                              "utiliser l'emplacement par défaut pour cette session (le réglage "
                              "n'est pas effacé) ou quitter."))
    retry = box.addButton(tr("Réessayer"), QMessageBox.ButtonRole.AcceptRole)
    default = box.addButton(tr("Utiliser l'emplacement par défaut"), QMessageBox.ButtonRole.ActionRole)
    quit_ = box.addButton(tr("Quitter"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(retry)
    box.exec()
    clicked = box.clickedButton()
    return CHOICE_RETRY if clicked is retry else CHOICE_DEFAULT if clicked is default else CHOICE_QUIT


def prepare_data_location(ask=_ask_unusable_location, fatal=_fatal_console) -> bool:
    """Prépare le dossier de données ; retourne False si l'application doit s'arrêter.

    Emplacement personnalisé inutilisable : `ask(message)` retourne "retry", "default"
    (emplacement par défaut pour cette session, réglage conservé) ou "quit".
    """
    from core import libraries, paths
    from core.db import Database
    while True:
        # Bibliothèque active ; si son dossier est absent, bascule sur une autre disponible
        # (jamais d'exception ici). Aucune disponible : comportement historique (dossier recréé s'il
        # le peut, sinon dialogue puis emplacement par défaut de session = état « aucune
        # bibliothèque » : AppContext.library est None).
        lib = None if paths.demo_active() or paths.session_override_active() \
            else libraries.startup_library()
        custom = None if lib is None or lib.id == "demo" or lib.data_dir == paths.base_dir() else lib.data_dir
        try:
            paths.ensure_dirs()
            if custom is not None:                 # le défaut est vérifié par le démarrage normal
                Database(paths.db_path()).close_all()
            return True
        except Exception as exc:  # noqa: BLE001
            if custom is None:
                fatal(tr("Impossible d'utiliser le dossier de données « {path} » : {error}", path=paths.data_dir(), error=exc))
                return False
            choice = ask(tr("L'emplacement personnalisé « {path} » est inutilisable : {error}", path=custom,
                            error=getattr(exc, "message", None) or exc))
            if choice == CHOICE_RETRY:
                continue
            if choice == CHOICE_DEFAULT:
                paths.use_default_for_session()
                continue
            return False


def _setup_demo(ctx) -> None:
    """Remplit le profil demo (motifs générés, fiche HUS synthétique, tags/notes) ; sans assistant."""
    import sys as _sys
    from pathlib import Path
    from core import paths
    from core.analyzer import Analyzer
    from core.indexer import Indexer
    from core.preview.store import ThumbStore
    from ui.context import KEY_ONBOARDING
    root = Path(__file__).resolve().parent
    if str(root) not in _sys.path:
        _sys.path.insert(0, str(root))
    from scripts import demo_data
    motifs = paths.data_dir() / "motifs"
    if not ctx.folders.list():
        demo_data.generate(motifs)
        ctx.folders.add(motifs)
        Indexer(ctx.db).scan()                    # jeu de démonstration : indexation synchrone, rapide
        Analyzer(ctx.db).run()
        if not demo_data.can_write("hus"):
            demo_data.seed_synthetic_hus(ctx.db, paths.data_dir() / "synthetique", store=ThumbStore())
        demo_data.seed_demo_metadata(ctx.db)
    ctx.settings.set(KEY_ONBOARDING, True)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    raw_argv = list(args)                   # brut, pour la relance (changement de langue)
    fake = "--fake" in args                 # machine et clé simulées pour cette session, vrai catalogue
    if fake:
        args.remove("--fake")
    demo = "--demo" in args
    if demo:
        args.remove("--demo")
        from core import paths as _paths
        _paths.enable_demo()
    argv = args
    from core import deps as _deps
    early = _deps.preflight()           # source : installe un composant requis absent puis relance ; figé : intégrité
    if early is not None:
        return early
    try:
        from PySide6.QtCore import QCoreApplication, QTimer
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        _fatal_console(tr("PySide6 est introuvable. Lancez à la main : {command} ({error})",
                          command=_deps.manual_command(), error=exc))
        return 1

    from core import paths
    from core.logging_setup import setup_logging, get_logger

    _dock_name("Broderie Catalogue")
    try:                                        # requis par QtWebEngine (lecture des sites protégés), AVANT la QApplication
        from PySide6.QtCore import Qt
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    except Exception:  # noqa: BLE001 - sans gravité : seul le repli navigateur d'Explorer en pâtirait
        pass
    app = QApplication(argv if argv is not None else sys.argv)
    if not prepare_data_location():
        return 1
    try:
        setup_logging()
    except OSError as exc:
        _fatal_console(tr("Impossible d'utiliser le dossier de données « {path} » : {error}",
                          path=paths.data_dir(), error=exc))
        return 1
    log = get_logger("main")
    log.info("Démarrage (données : %s)", paths.data_dir())

    from core import i18n
    from core.settings import GlobalSettings
    gsettings = GlobalSettings(paths.global_settings_path())
    i18n.set_language(i18n.resolve(gsettings.get("ui_language", "auto")))
    from core import design_check
    design_check.set_timing(design_check.timing_from(gsettings))
    from ui import restart
    restart.remember_argv(raw_argv)

    try:
        from ui import web_fetch
        web_fetch.install()                     # explore.browser_fetch ; QtWebEngine n'est chargé qu'à la première lecture
    except Exception:  # noqa: BLE001
        log.warning("navigateur intégré indisponible", exc_info=True)
    app.setApplicationName("Broderie Catalogue")
    app.setOrganizationName("BroderieCatalogue")
    restart.apply_locale(app)

    from ui.style import ensure_min_font
    ensure_min_font(app)
    from ui.widgets import micro_fx, tooltip
    tooltip.install(app)                        # infobulle maison à la place des QToolTip natifs
    micro_fx.install(app)                       # popups déroulants, fondu des menus, retour des boutons

    from PySide6.QtGui import QIcon
    from ui import splash as splash_mod
    from ui.theme.controller import ThemeController
    from core.paths import resource_path
    from core.version import is_frozen
    tokens = ThemeController(GlobalSettings(paths.global_settings_path()), app, apply=False).tokens   # mode « auto » compris
    icon_png = resource_path("assets", "icon.png")
    if not is_frozen() and icon_png.is_file():    # le .app prend l'icône de son Info.plist (même dessin)
        app.setWindowIcon(QIcon(str(icon_png)))
    splash = splash_mod.create(tokens)
    splash.show()
    app.processEvents()

    _install_excepthook(splash)

    try:
        from ui.context import KEY_ONBOARDING, AppContext
        from ui.main_window import MainWindow
        ctx = AppContext()
        if demo:
            _setup_demo(ctx)
        window = MainWindow(ctx)
    except Exception as exc:  # noqa: BLE001
        splash.close()                          # ne pas masquer la boîte d'erreur
        log.exception("Échec au démarrage")
        _show_fatal(tr("L'application n'a pas pu démarrer : {error}", error=getattr(exc, "message", None) or exc),
                    traceback.format_exc())
        return 1

    app.aboutToQuit.connect(ctx.shutdown)       # annule les tâches, stoppe le simulateur, ferme la base
    if demo:
        window.setWindowTitle(window.windowTitle() + " — " + tr("démonstration"))
    window.show()
    splash_mod.finish(splash)
    if fake or not demo:
        ctx.restore_connection(force_fake=fake)
    if not ctx.settings.get(KEY_ONBOARDING):
        QTimer.singleShot(0, window.run_onboarding)
    elif not demo:
        QTimer.singleShot(0, window.show_startup)
    if not demo:
        window._bg_pending = True                                        # repris par restart.switch_language
        QTimer.singleShot(1500, window, window.start_background_services)   # surveillance, mise à jour, sauvegarde
        from ui import deps_dialog
        QTimer.singleShot(0, lambda: deps_dialog.begin(ctx, window))    # installation auto (mode source)
    code = app.exec()
    ctx.shutdown()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
