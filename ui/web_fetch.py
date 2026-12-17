"""Lecture d'une page par un vrai navigateur (Chromium via QtWebEngine), repli d'Explorer face aux défis anti-robot.

`WebFetcher` vit dans le thread de l'interface ; `fetch_html` s'appelle depuis un thread d'arrière-plan (file d'attente
Qt + `threading.Event`, une page à la fois). Profil nommé et persistant (cookies conservés : un défi résolu est retenu),
User-Agent par défaut du moteur. Mode `render=True` : la page est rendue puis attendue jusqu'à ce que son DOM se stabilise
(nombre de `a[href] img` constant ~1 s, 15 s au plus) avant de rendre `document.documentElement.outerHTML`. Si un défi interactif persiste, une petite fenêtre visible laisse l'UTILISATEUR le
valider ; rien n'est résolu automatiquement. QtWebEngine n'est importé qu'à la première utilisation.
"""
from __future__ import annotations

import threading
import time
from urllib.parse import urlparse

from PySide6.QtCore import QObject, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout

from core import explore, paths
from core.i18n import tr

POLL_MS = 500
HIDDEN_GRACE_S = 8.0            # avant d'afficher la fenêtre de vérification
USER_SOLVE_S = 180.0            # temps laissé à l'utilisateur une fois la fenêtre affichée
STABLE_S = 3.0                  # mode rendu : durée sans changement du nombre d'images-liens (les requêtes XHR de résultats sont lentes)
RENDER_MAX_S = 15.0             # mode rendu : attente maximale après le chargement
_COUNT_JS = ("window.scrollBy(0, window.innerHeight * 2);"        # défile : déclenche le chargement différé des images
             "document.querySelectorAll('a[href] img').length")
_HTML_JS = "document.documentElement.outerHTML"
_instance: "WebFetcher | None" = None


def url_allowed(url: str) -> bool:
    """https et hôte public uniquement (même garde-fou SSRF que `explore`)."""
    u = urlparse(url or "")
    return u.scheme == "https" and explore._public_host(u.hostname)


class _Job:
    def __init__(self, url: str, timeout: float, cancel, render: bool = False) -> None:
        self.url, self.timeout, self.cancel, self.render = url, timeout, cancel, render
        self.done = threading.Event()
        self.html, self.error = "", None
        self.cancelled = False


class WebFetcher(QObject):
    _submit = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()               # une page à la fois
        self._submit.connect(self._start, Qt.ConnectionType.QueuedConnection)
        self._page = self._dialog = self._view = self._interceptor = self._profile = None
        self._job: _Job | None = None
        self._loaded = self._pending = self._ready = False
        self._count, self._since, self._loaded_at = -1, 0.0, 0.0
        self._t0 = self._deadline = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._tick)

    # --- thread d'arrière-plan ---------------------------------------------------------------------
    def fetch_html(self, url: str, timeout: float = 25, cancel=None, render: bool = False) -> str:
        if not url_allowed(url):
            raise explore.ExploreError(tr("Adresse non autorisée."))
        if QThread.currentThread() is self.thread():
            raise RuntimeError("fetch_html ne doit pas être appelé depuis le thread de l'interface")
        with self._lock:
            job = _Job(url, timeout, cancel, render)
            self._submit.emit(job)
            while not job.done.wait(0.2):
                if cancel is not None and cancel.is_set():
                    job.cancelled = True
        if job.error:
            raise job.error
        return job.html

    # --- thread de l'interface ---------------------------------------------------------------------
    def _ensure(self) -> None:
        if self._page is not None:
            return
        from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
                                             QWebEngineUrlRequestInterceptor)

        class Interceptor(QWebEngineUrlRequestInterceptor):
            def interceptRequest(self, info):       # noqa: N802 - appelé hors thread GUI : fonction pure seulement
                if not url_allowed(info.requestUrl().toString()):
                    info.block(True)

        class Page(QWebEnginePage):
            def acceptNavigationRequest(self, url, nav_type, is_main_frame):    # noqa: N802
                return url.toString() == "about:blank" or url_allowed(url.toString())

        root = paths.cache_dir() / "webengine"
        root.mkdir(parents=True, exist_ok=True)
        self._profile = QWebEngineProfile("explore", self)          # nommé : stockage sur disque
        self._profile.setPersistentStoragePath(str(root / "storage"))
        self._profile.setCachePath(str(root / "cache"))
        self._profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
        self._interceptor = Interceptor(self)
        self._profile.setUrlRequestInterceptor(self._interceptor)
        self._page = Page(self._profile, self)
        self._page.settings().setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
        self._page.loadFinished.connect(self._on_loaded)

    def _on_loaded(self, _ok: bool) -> None:
        if self._job is not None and self._page.url().toString() != "about:blank":      # ignore la page vide de la tâche précédente
            self._loaded, self._loaded_at = True, time.monotonic()

    def _start(self, job: _Job) -> None:
        try:
            self._ensure()
        except Exception as exc:                    # noqa: BLE001 - QtWebEngine absent ou inutilisable
            job.error, self._job = explore.ExploreError(f"{type(exc).__name__}: {exc}"), None
            job.done.set()
            return
        self._job, self._loaded, self._pending = job, False, False
        self._ready, self._count = not job.render, -1
        self._t0 = time.monotonic()
        self._deadline = self._t0 + job.timeout
        self._page.load(QUrl(job.url))
        self._timer.start()

    def _tick(self) -> None:
        job = self._job
        if job is None:
            self._timer.stop()
            return
        now = time.monotonic()
        if job.cancelled or (job.cancel is not None and job.cancel.is_set()):
            return self._finish(error=explore.ExploreError(tr("Téléchargement annulé.")))
        if now > self._deadline:
            return self._finish(error=explore.Blocked(
                tr("Site protégé par un anti-robot : ses résultats s'ouvriront dans le navigateur.")) if self._loaded
                else explore.ExploreError(tr("Page illisible via le navigateur intégré.")))
        if self._loaded and not self._pending:
            self._pending = True
            if not job.render:
                self._page.toHtml(self._on_html)
            elif self._ready:
                self._page.runJavaScript(_HTML_JS, 0, self._on_html)
            else:
                self._page.runJavaScript(_COUNT_JS, 0, self._on_count)

    def _on_count(self, n) -> None:
        """Mode rendu : prêt quand le nombre d'images-liens est stable et non nul, ou après `RENDER_MAX_S`."""
        self._pending = False
        now = time.monotonic()
        n = n if isinstance(n, int) else 0
        if n != self._count:
            self._count, self._since = n, now
        if (n > 0 and now - self._since >= STABLE_S) or now - self._loaded_at >= RENDER_MAX_S:
            self._ready = True

    def _on_html(self, html) -> None:
        self._pending = False
        html = html if isinstance(html, str) else ""
        job = self._job
        if job is None:
            return
        if not explore.looks_challenge_page(html):
            return self._finish(html=html)
        if self._dialog is None and time.monotonic() - self._t0 > HIDDEN_GRACE_S:
            self._show_dialog(job)

    def _show_dialog(self, job: _Job) -> None:
        from PySide6.QtWebEngineWidgets import QWebEngineView
        host = urlparse(job.url).hostname or ""
        dlg = QDialog()
        dlg.setWindowTitle(tr("Vérification du site : {host}", host=host))
        dlg.resize(520, 640)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(tr("Validez la vérification, la fenêtre se fermera seule.")))
        view = QWebEngineView(dlg)
        view.setPage(self._page)
        lay.addWidget(view, 1)
        dlg.rejected.connect(lambda: self._finish(error=explore.Blocked(
            tr("Site protégé par un anti-robot : ses résultats s'ouvriront dans le navigateur."))))
        self._dialog, self._view = dlg, view
        self._deadline = time.monotonic() + USER_SOLVE_S
        dlg.show()
        dlg.raise_()

    def _finish(self, html: str = "", error=None) -> None:
        job, self._job = self._job, None
        self._timer.stop()
        dlg, self._dialog = self._dialog, None
        if dlg is not None:
            dlg.rejected.disconnect()
            if self._view is not None:
                self._view.setPage(None)            # la page reste vivante (propriété du fetcher)
            dlg.close()
            dlg.deleteLater()
            self._view = None
        if job is None:
            return
        job.html, job.error = html, error
        self._page.load(QUrl("about:blank"))      # arrête un défi encore actif
        job.done.set()


def install() -> WebFetcher:
    """À appeler depuis le thread de l'interface (après la QApplication) : branche `explore.browser_fetch`."""
    global _instance
    if _instance is None:
        _instance = WebFetcher()
    explore.browser_fetch = _instance.fetch_html
    return _instance
