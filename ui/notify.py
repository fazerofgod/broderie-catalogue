"""Notifications macOS : types activables, uniquement quand l'application n'est PAS au premier plan.

Backends (jamais bloquants, jamais d'exception vers l'appelant) :
1. pyobjc `UNUserNotificationCenter` si disponible, app « empaquetée » (bundle id) et autorisée
   (demande d'autorisation au premier usage ; le message du premier usage est envoyé dès l'autorisation) ;
2. repli `osascript` (titre et texte passés en ARGUMENTS d'un script fixe : aucun échappement à gérer) ;
3. sinon rien.

Réglages globaux : `notify_enabled` (interrupteur général), `notify_send_done`, `notify_convert_done`,
`notify_new_patterns` (tous vrais par défaut)."""
from __future__ import annotations

import subprocess
import sys
import threading

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QGuiApplication

from core.i18n import tr, trn
from core.logging_setup import get_logger

log = get_logger("notify")

KEY_ENABLED = "notify_enabled"
SEND_DONE, CONVERT_DONE, NEW_PATTERNS, KEY_UPDATE = "send_done", "convert_done", "new_patterns", "key_update"
KINDS = {SEND_DONE: "notify_send_done", CONVERT_DONE: "notify_convert_done", NEW_PATTERNS: "notify_new_patterns",
         KEY_UPDATE: "notify_key_update"}


def kind_labels() -> dict:
    return {SEND_DONE: tr("Envoi terminé"), CONVERT_DONE: tr("Conversion terminée"),
                   NEW_PATTERNS: tr("Nouveaux motifs trouvés"), KEY_UPDATE: tr("Mise à jour de la clé disponible")}


_MAX_TITLE, _MAX_BODY = 120, 400
_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")

_settings = None
_auth = {"state": "unknown", "queue": []}      # unknown | pending | granted | denied | unavailable
_lock = threading.Lock()


def configure(settings) -> None:
    """Réglages (façade `get/set`) lus à chaque notification."""
    global _settings
    _settings = settings


def is_enabled(kind: str, settings=None) -> bool:
    st = settings if settings is not None else _settings
    if st is None:
        return True
    try:
        return bool(st.get(KEY_ENABLED, True)) and bool(st.get(KINDS.get(kind, ""), True))
    except Exception:  # noqa: BLE001
        return True


def app_in_foreground() -> bool:
    app = QGuiApplication.instance()
    return app is not None and app.applicationState() == Qt.ApplicationState.ApplicationActive


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1] + "…"


def notify(title: str, body: str, kind: str, settings=None, force: bool = False) -> bool:
    """Affiche une notification système. Retourne True si une livraison a été TENTÉE (type activé, app en
    arrière-plan, sauf `force`). Ne bloque jamais."""
    try:
        if kind not in KINDS or not is_enabled(kind, settings):
            return False
        if not force and app_in_foreground():
            return False                       # le toast suffit
        title, body = _clip(title, _MAX_TITLE), _clip(body, _MAX_BODY)
        if sys.platform != "darwin":
            return False
        if not _deliver_native(title, body):
            _deliver_osascript(title, body)
        return True
    except Exception as exc:  # noqa: BLE001 - une notification ne doit jamais casser l'application
        log.warning("Notification ignorée (%s)", type(exc).__name__)
        return False


# --- backend 1 : UNUserNotificationCenter ---------------------------------------------------------------
def _native_center():
    """Centre de notifications si utilisable (pyobjc présent ET bundle d'application), sinon None."""
    try:
        import objc  # noqa: F401
        from Foundation import NSBundle
        from UserNotifications import UNUserNotificationCenter
    except Exception:  # noqa: BLE001 - pyobjc absent
        return None
    try:
        bid = NSBundle.mainBundle().bundleIdentifier()
        if not bid or str(bid).startswith("org.python"):
            return None                        # lancé via python : `currentNotificationCenter` planterait
        return UNUserNotificationCenter.currentNotificationCenter()
    except Exception:  # noqa: BLE001
        return None


def _deliver_native(title: str, body: str) -> bool:
    """True si la notification est prise en charge (envoyée, ou en attente de l'autorisation)."""
    with _lock:
        state = _auth["state"]
        if state in ("denied", "unavailable"):
            return state == "denied"           # refusée par l'utilisateur : respecter, ne pas replier
        if state == "pending":
            _auth["queue"].append((title, body))
            return True
    center = _native_center()
    if center is None:
        with _lock:
            _auth["state"] = "unavailable"
        return False
    if state == "granted":
        _post(center, title, body)
        return True
    with _lock:
        _auth["state"] = "pending"
        _auth["queue"].append((title, body))

    def done(granted, _error) -> None:
        with _lock:
            _auth["state"] = "granted" if granted else "denied"
            queued, _auth["queue"] = list(_auth["queue"]), []
        if granted:
            for t, b in queued:
                _post(center, t, b)

    try:
        center.requestAuthorizationWithOptions_completionHandler_(0b111, done)     # alerte | son | badge
    except Exception:  # noqa: BLE001
        with _lock:
            _auth["state"], _auth["queue"] = "unavailable", []
        return False
    return True


def _post(center, title: str, body: str) -> None:
    try:
        from UserNotifications import UNMutableNotificationContent, UNNotificationRequest
        content = UNMutableNotificationContent.alloc().init()
        content.setTitle_(title)
        content.setBody_(body)
        req = UNNotificationRequest.requestWithIdentifier_content_trigger_(
            f"broderie-{abs(hash((title, body)))}", content, None)
        center.addNotificationRequest_withCompletionHandler_(req, None)
    except Exception as exc:  # noqa: BLE001
        log.warning("Notification native échouée (%s)", type(exc).__name__)


# --- backend 2 : osascript ------------------------------------------------------------------------------
def _deliver_osascript(title: str, body: str) -> None:
    cmd = ["osascript"]
    for line in _SCRIPT:
        cmd += ["-e", line]
    cmd += [title, body]

    def run() -> None:
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8, check=False)
        except (OSError, subprocess.SubprocessError):
            pass

    threading.Thread(target=run, name="notify-osascript", daemon=True).start()


# --- points d'appel -------------------------------------------------------------------------------------
class NotifyBridge(QObject):
    """Branche les signaux de l'application sur `notify` : fin d'envoi (`ctx.sender.finished`), nouveaux motifs
    (`ctx.watch.new_patterns`) ; `attach_convert(service)` pour la fin de conversion."""

    def __init__(self, ctx, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        configure(ctx.settings)
        ctx.sender.finished.connect(self._send_done)
        ctx.sender.failed.connect(lambda text: notify(tr("Envoi échoué"), text, SEND_DONE))
        watch = getattr(ctx, "watch", None)
        if watch is not None:
            watch.new_patterns.connect(self._new_patterns)

    def attach_convert(self, service) -> None:
        service.finished.connect(self._convert_done)

    def _send_done(self, rep) -> None:
        try:
            notify(tr("Envoi terminé") if not rep.problems else tr("Envoi terminé avec des problèmes"), rep.summary(), SEND_DONE)
        except Exception:  # noqa: BLE001
            notify(tr("Envoi terminé"), "", SEND_DONE)

    def _convert_done(self, summary) -> None:
        if getattr(summary, "cancelled", False):
            return
        text = getattr(summary, "text", None) or ""
        notify(tr("Conversion terminée"), str(text), CONVERT_DONE)

    def _new_patterns(self, n: int) -> None:
        notify(tr("Nouveaux motifs"), trn(n, "{n} nouveau motif ajouté au catalogue.",
                                         "{n} nouveaux motifs ajoutés au catalogue."), NEW_PATTERNS)
