"""Relance de l'application (changement de langue) et popin explicative."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QLibraryInfo, QLocale, QProcess, QTimer, QTranslator
from PySide6.QtWidgets import QApplication, QWidget

from core import i18n, version
from core.i18n import tr
from core.logging_setup import get_logger
from ui import dialogs

log = get_logger("restart")

RAW_ARGV: list[str] = []          # sys.argv brut mémorisé par main.py (avant le retrait de --fake/--demo)
_armed = False


def remember_argv(argv: list[str]) -> None:
    RAW_ARGV[:] = list(argv)


_translator: QTranslator | None = None       # traducteur Qt installé (français seulement), à retirer au changement


def apply_locale(app: QApplication) -> None:
    """Locale par défaut et traductions Qt (boutons standard, menus) selon `i18n.language()` ; rejouable."""
    global _translator
    french = i18n.language() == "fr"
    QLocale.setDefault(QLocale(QLocale.Language.French, QLocale.Country.France) if french
                       else QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
    if _translator is not None:
        app.removeTranslator(_translator)
        _translator = None
    tr_ = QTranslator()
    if french and tr_.load(QLocale(), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(tr_)
        _translator = tr_


def switch_language(window, code: str):
    """Change la langue SANS relancer : reconstruit la fenêtre principale sur le même `AppContext`. Retourne la
    nouvelle fenêtre, ou None si une activité en cours l'interdit (l'appelant propose alors la relance).
    Perdu au passage : dialogues ouverts, sélection/filtres/scroll du catalogue, onglets de panneaux non enregistrés."""
    ctx = window._ctx
    if (ctx._busy_message() or window.actions_io.busy          # copie USB en cours : ses rappels visent cette fenêtre
            or window.update_service.busy or window.backup_service.running):
        return None
    window.properties.flush()
    window.save_geometry()
    i18n.set_language(code)
    app = QApplication.instance()
    apply_locale(app)
    from ui.main_window import MainWindow
    new = MainWindow(ctx)
    new._background_started = window._background_started
    if getattr(window, "_bg_pending", False) and not window._background_started:   # bascule avant le lancement différé
        new._bg_pending = True
        QTimer.singleShot(1500, new, new.start_background_services)
    new.show()
    window._replacing = True                    # closeEvent : ni demande d'envoi ni sauvegarde « à la fermeture »
    window.close()
    window.deleteLater()                        # ses connexions sur ctx disparaissent avec lui
    return new


def _command() -> tuple[str, list[str]]:
    args = RAW_ARGV[1:]
    if version.is_frozen():
        bundle = version.app_bundle_path()
        if bundle is not None:
            return "/usr/bin/open", ["-n", str(bundle), "--args", *args]
        return sys.executable, args          # exécutable figé hors .app : il se relance lui-même (pas de script)
    script = [os.path.abspath(RAW_ARGV[0])] if RAW_ARGV else []
    return sys.executable, [*script, *args]


def _spawn() -> None:
    program, args = _command()
    if QProcess.startDetached(program, args):
        return
    log.error("Relance impossible (%s)", program)
    try:
        dialogs.notify(None, tr("Changer de langue"), tr("Relancez l'application manuellement."))
    except Exception:  # noqa: BLE001 - l'application se ferme : le journal suffit
        pass


def relaunch() -> None:
    """Quitte l'application ; le nouveau processus démarre APRÈS `ctx.shutdown` (aboutToQuit, connecté en dernier)."""
    global _armed
    app = QApplication.instance()
    if app is None:
        return
    if not _armed:
        _armed = True
        app.aboutToQuit.connect(_spawn)
    QApplication.quit()


def ask_restart(parent: QWidget | None) -> bool:
    """Popin « Changer de langue » ; « Redémarrer maintenant » relance. Retourne True si relance demandée."""
    if dialogs.question(parent, tr("Changer de langue"),
                        tr("La nouvelle langue s'applique au redémarrage de l'application. Redémarrer maintenant ?"),
                        tr("Redémarrer maintenant"), tr("Plus tard")):
        relaunch()
        return True
    return False
