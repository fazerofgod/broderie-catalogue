"""Client HTTP de la clé Wi-Fi (aucune journalisation de corps de requête/réponse)."""
from __future__ import annotations

import hashlib
import io
import threading
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import requests

from core import contract as c
from core.logging_setup import get_logger

log = get_logger("key_client")
ProgressCb = Callable[[int, int], None]


class DongleError(Exception):
    """Erreur de communication avec la clé (message en français)."""

    def __init__(self, message: str, code: str | None = None, status: int | None = None,
                 retry_after: float | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.retry_after = retry_after      # secondes (en-tête Retry-After), si fourni


class DongleUnreachable(DongleError): pass
class DongleTimeout(DongleError): pass
class DongleProtocolError(DongleError): pass
class DongleCancelled(DongleError): pass
class DongleAuthError(DongleError): pass
class DongleForbidden(DongleError): pass
class DongleNotFound(DongleError): pass
class DongleConflict(DongleError): pass
class DongleInvalid(DongleError): pass
class DongleStorageError(DongleError): pass
class DongleServerError(DongleError): pass


_STATUS_CLASS = {
    400: DongleInvalid, 401: DongleAuthError, 403: DongleForbidden, 404: DongleNotFound,
    408: DongleTimeout, 409: DongleConflict, 411: DongleInvalid, 413: DongleInvalid,
    415: DongleInvalid, 422: DongleInvalid, 503: DongleStorageError, 507: DongleStorageError,
}
_MESSAGES = {
    c.E_UNAUTHORIZED: "Accès refusé : jeton d'authentification invalide.",
    c.E_FORBIDDEN: "Requête refusée par la clé.",
    c.E_NOT_FOUND: "Fichier introuvable sur la clé.",
    c.E_EXISTS: "Un fichier de ce nom existe déjà sur la clé.",
    c.E_USB_BUSY: "La clé est actuellement utilisée par la machine à broder.",
    c.E_IN_PROGRESS: "Une autre opération est déjà en cours sur la clé.",
    c.E_INVALID_NAME: "Nom de fichier invalide pour la clé.",
    c.E_CHECKSUM: "Le fichier a été corrompu pendant le transfert.",
    c.E_INVALID_WIFI: "Paramètres Wi-Fi invalides.",
    c.E_SD_UNAVAILABLE: "La carte SD de la clé est indisponible.",
    c.E_INSUFFICIENT: "Espace insuffisant sur la carte SD.",
    c.E_TOO_LARGE: "Fichier trop volumineux pour la clé.",
}


class _Body(io.RawIOBase):
    """Corps de requête avec longueur connue, progression et annulation."""

    def __init__(self, data: bytes, progress: ProgressCb | None, cancel: threading.Event | None):
        self._buf = io.BytesIO(data)
        self._len = len(data)
        self._sent = 0
        self._progress = progress
        self._cancel = cancel
        self.cancelled = False

    def __len__(self) -> int:
        return self._len

    def readable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:  # type: ignore[override]
        if self._cancel is not None and self._cancel.is_set():
            self.cancelled = True
            raise ConnectionAbortedError("annulé")
        chunk = self._buf.read(min(n, 16384) if n and n > 0 else 16384)
        self._sent += len(chunk)
        if self._progress and chunk:
            self._progress(self._sent, self._len)
        return chunk


class KeyClient:
    def __init__(self, base_url: str, token: str | None = None,
                 timeout: tuple[float, float] = (3.0, 15.0),
                 upload_timeout: tuple[float, float] = (3.0, 60.0)) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.upload_timeout = upload_timeout
        self._session = requests.Session()
        self._session.trust_env = False

    def close(self) -> None:
        self._session.close()

    # --- interne ---------------------------------------------------------
    def _headers(self, extra: dict | None = None) -> dict:
        h = dict(extra or {})
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _request(self, method: str, path: str, *, timeout=None, **kw) -> requests.Response:
        url = self.base_url + path
        kw["headers"] = self._headers(kw.get("headers"))
        try:
            resp = self._session.request(method, url, timeout=timeout or self.timeout,
                                         allow_redirects=False, **kw)
        except requests.Timeout as exc:
            raise DongleTimeout("La clé ne répond pas (délai dépassé).") from exc
        except requests.RequestException as exc:
            raise DongleUnreachable("Impossible de joindre la clé. Vérifiez qu'elle est allumée "
                                    "et sur le même réseau.") from exc
        if 300 <= resp.status_code < 400:
            resp.close()
            raise DongleProtocolError("Redirection refusée : réponse inattendue de la clé.",
                                      status=resp.status_code)
        if resp.status_code >= 400:
            raise self._error(resp)
        return resp

    @staticmethod
    def _error(resp: requests.Response) -> DongleError:
        code = message = None
        try:
            err = resp.json().get("error", {})
            code, message = err.get("code"), err.get("message")
        except (ValueError, AttributeError):
            pass
        status = resp.status_code
        cls = _STATUS_CLASS.get(status, DongleServerError if status >= 500 else DongleError)
        text = _MESSAGES.get(code or "") or f"Erreur renvoyée par la clé (HTTP {status})."
        retry = None
        try:
            retry = max(0.0, float(resp.headers.get("Retry-After")))
        except (TypeError, ValueError):
            pass
        return cls(text, code=code, status=status, retry_after=retry)

    @staticmethod
    def _json(resp: requests.Response) -> dict:
        try:
            data = resp.json()
        except ValueError as exc:
            raise DongleProtocolError("Réponse illisible de la clé.") from exc
        if not isinstance(data, dict):
            raise DongleProtocolError("Réponse inattendue de la clé.")
        return data

    # --- API -------------------------------------------------------------
    def status(self) -> c.KeyStatus:
        data = self._json(self._request("GET", "/status"))
        try:
            st = c.KeyStatus.from_json(data)
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError("Réponse /status invalide.") from exc
        if st.api != c.API_VERSION:
            raise DongleProtocolError("Version d'API de la clé non prise en charge.")
        return st

    def files(self) -> list[c.RemoteFile]:
        data = self._json(self._request("GET", "/files"))
        try:
            return [c.RemoteFile(f["name"], int(f["size"]), f.get("sha256", ""))
                    for f in data.get("files", [])]
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError("Réponse /files invalide.") from exc

    def upload(self, name: str, source: str | Path | bytes, overwrite: bool = False,
               progress: ProgressCb | None = None,
               cancel: threading.Event | None = None) -> c.UploadResult:
        msg = c.validate_file_name(name)
        if msg:
            raise DongleInvalid(msg, code=c.E_INVALID_NAME)
        data = source if isinstance(source, bytes) else Path(source).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        body = _Body(data, progress, cancel)
        try:
            resp = self._request(
                "POST", "/upload", params={"name": name, "overwrite": "1" if overwrite else "0"},
                data=body, timeout=self.upload_timeout,
                headers={"Content-Type": "application/octet-stream",
                         "Content-Length": str(len(data)), "X-Content-SHA256": digest})
        except Exception as exc:
            if body.cancelled:
                raise DongleCancelled("Envoi annulé.") from exc
            if isinstance(exc, DongleError):
                raise
            raise DongleUnreachable("Connexion interrompue pendant l'envoi.") from exc
        if resp.status_code not in (200, 201):
            raise DongleProtocolError("Réponse d'envoi inattendue.", status=resp.status_code)
        d = self._json(resp)
        try:
            return c.UploadResult(d["name"], int(d["size"]), d["sha256"],
                                  bool(d.get("unchanged", False)), bool(d.get("usb_remounted", False)))
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError("Réponse d'envoi invalide.") from exc

    def delete(self, name: str) -> None:
        msg = c.validate_file_name(name)
        if msg:
            raise DongleInvalid(msg, code=c.E_INVALID_NAME)
        self._request("DELETE", "/file", params={"name": name})

    def configure_wifi(self, ssid: str, password: str, hostname: str) -> None:
        msg = c.validate_wifi(ssid, password, hostname)
        if msg:
            raise DongleInvalid(msg, code=c.E_INVALID_WIFI)
        resp = self._request("POST", "/wifi",
                             json={"ssid": ssid, "password": password, "hostname": hostname})
        if resp.status_code != 202:
            raise DongleProtocolError("Réponse inattendue à la configuration Wi-Fi.",
                                      status=resp.status_code)


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""
