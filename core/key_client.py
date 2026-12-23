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
from core.i18n import tr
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
class DongleOutdated(DongleError): pass     # route absente : firmware de la clé à mettre à jour
class DongleConflict(DongleError): pass
class DongleInvalid(DongleError): pass
class DongleStorageError(DongleError): pass
class DongleServerError(DongleError): pass


_STATUS_CLASS = {
    400: DongleInvalid, 401: DongleAuthError, 403: DongleForbidden, 404: DongleNotFound,
    408: DongleTimeout, 409: DongleConflict, 411: DongleInvalid, 413: DongleInvalid,
    415: DongleInvalid, 422: DongleInvalid, 503: DongleStorageError, 507: DongleStorageError,
}


def _messages() -> dict:
    return {
        c.E_UNAUTHORIZED: tr("Accès refusé : jeton d'authentification invalide."),
        c.E_FORBIDDEN: tr("Requête refusée par la clé."),
        c.E_NOT_FOUND: tr("Fichier introuvable sur la clé."),
        c.E_EXISTS: tr("Un fichier de ce nom existe déjà sur la clé."),
        c.E_USB_BUSY: tr("La clé est actuellement utilisée par la machine à broder."),
        c.E_IN_PROGRESS: tr("Une autre opération est déjà en cours sur la clé."),
        c.E_INVALID_NAME: tr("Nom de fichier invalide pour la clé."),
        c.E_BAD_REQUEST: tr("Requête refusée par la clé (HTTP 400)."),
        c.E_CHECKSUM: tr("Le fichier a été corrompu pendant le transfert."),
        c.E_INVALID_WIFI: tr("Paramètres Wi-Fi invalides."),
        c.E_SD_UNAVAILABLE: tr("La carte SD de la clé est indisponible."),
        c.E_INSUFFICIENT: tr("Espace insuffisant sur la carte SD."),
        c.E_TOO_LARGE: tr("Fichier trop volumineux pour la clé."),
        c.E_INVALID_CONFIG: tr("La clé a refusé ce réglage : valeur hors limites."),
        c.E_INVALID_IMAGE: tr("La clé a refusé le logiciel : fichier incompatible ou incomplet."),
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

    def tell(self) -> int:
        # Sans tell(), requests croit le corps vide et ajoute « Transfer-Encoding: chunked » à côté de
        # Content-Length : le serveur HTTP de la clé (ESP32) refuse alors l'envoi en HTTP 400.
        return self._sent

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
                 upload_timeout: tuple[float, float] = (3.0, 60.0),
                 ota_timeout: tuple[float, float] = (30.0, 90.0)) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.upload_timeout = upload_timeout
        # urllib3 applique le 1er délai (connexion) aussi à l'envoi du corps : la clé efface sa partition (plusieurs
        # secondes) avant de lire l'image, donc 3 s coupaient l'envoi (« Impossible de joindre la clé »).
        self.ota_timeout = ota_timeout       # lecture longue : la clé écrit l'image en flash avant de répondre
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
            raise DongleTimeout(tr("La clé ne répond pas (délai dépassé).")) from exc
        except requests.RequestException as exc:
            raise DongleUnreachable(tr("Impossible de joindre la clé. Vérifiez qu'elle est allumée "
                                    "et sur le même réseau.")) from exc
        if 300 <= resp.status_code < 400:
            resp.close()
            raise DongleProtocolError(tr("Redirection refusée : réponse inattendue de la clé."),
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
        code = code or f"http_{status}"          # réponse sans corps JSON (serveur HTTP de la clé) : statut gardé
        cls = _STATUS_CLASS.get(status, DongleServerError if status >= 500 else DongleError)
        text = _messages().get(code or "") or tr("Erreur renvoyée par la clé (HTTP {status}).", status=status)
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
            raise DongleProtocolError(tr("Réponse illisible de la clé.")) from exc
        if not isinstance(data, dict):
            raise DongleProtocolError(tr("Réponse inattendue de la clé."))
        return data

    # --- API -------------------------------------------------------------
    def status(self) -> c.KeyStatus:
        data = self._json(self._request("GET", "/status"))
        try:
            st = c.KeyStatus.from_json(data)
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse /status invalide.")) from exc
        if st.api != c.API_VERSION:
            raise DongleProtocolError(tr("Version d'API de la clé non prise en charge."))
        return st

    def files(self) -> list[c.RemoteFile]:
        data = self._json(self._request("GET", "/files"))
        try:
            return [c.RemoteFile(f["name"], int(f["size"]), f.get("sha256", ""))
                    for f in data.get("files", [])]
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse /files invalide.")) from exc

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
                raise DongleCancelled(tr("Envoi annulé.")) from exc
            if isinstance(exc, DongleError):
                raise
            raise DongleUnreachable(tr("Connexion interrompue pendant l'envoi.")) from exc
        if resp.status_code not in (200, 201):
            raise DongleProtocolError(tr("Réponse d'envoi inattendue."), status=resp.status_code)
        d = self._json(resp)
        try:
            return c.UploadResult(d["name"], int(d["size"]), d["sha256"],
                                  bool(d.get("unchanged", False)), bool(d.get("usb_remounted", False)))
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse d'envoi invalide.")) from exc

    def ota(self, data: bytes, sha256: str, progress: ProgressCb | None = None,
            cancel: threading.Event | None = None) -> None:
        """Envoie l'image applicative ; la clé répond 200 puis redémarre (indisponible quelques secondes)."""
        body = _Body(data, progress, cancel)
        try:
            resp = self._request("POST", "/ota", params={"sha256": sha256}, data=body,
                                 timeout=self.ota_timeout,
                                 headers={"Content-Type": "application/octet-stream",
                                          "Content-Length": str(len(data))})
        except Exception as exc:
            if body.cancelled:
                raise DongleCancelled(tr("Envoi annulé.")) from exc
            if isinstance(exc, DongleError):
                raise
            raise DongleUnreachable(tr("Connexion interrompue pendant l'envoi.")) from exc
        if resp.status_code != 200:
            raise DongleProtocolError(tr("Réponse inattendue à la mise à jour."), status=resp.status_code)

    def delete(self, name: str) -> None:
        msg = c.validate_file_name(name)
        if msg:
            raise DongleInvalid(msg, code=c.E_INVALID_NAME)
        self._request("DELETE", "/file", params={"name": name})

    def download(self, name: str, max_bytes: int = 4 * 1024 * 1024) -> bytes:
        """Contenu brut d'un fichier de la clé. Fichier absent : DongleNotFound (404 `not_found`) ; firmware ancien :
        DongleOutdated (GET /file y est refusé en 405, la route n'existant que pour DELETE)."""
        if (msg := c.validate_file_name(name)):
            raise DongleInvalid(msg, code=c.E_INVALID_NAME)
        try:
            resp = self._request("GET", "/file", params={"name": name}, stream=True)
        except DongleError as exc:
            if exc.status == 405:
                raise DongleOutdated(tr("Le firmware de la clé est trop ancien : mettez-le à jour pour utiliser "
                                     "cette fonction."), code=exc.code, status=405) from exc
            raise
        try:
            data = resp.raw.read(max_bytes + 1, decode_content=True)
        except (requests.RequestException, OSError) as exc:
            raise DongleUnreachable(tr("Connexion interrompue pendant la lecture.")) from exc
        finally:
            resp.close()
        if len(data) > max_bytes:
            raise DongleInvalid(tr("Fichier trop volumineux."), code=c.E_TOO_LARGE)
        return data

    def rename(self, old: str, new: str, overwrite: bool = False) -> c.RemoteFile:
        for n in (old, new):
            if (msg := c.validate_file_name(n)):
                raise DongleInvalid(msg, code=c.E_INVALID_NAME)
        params = {"from": old, "to": new, **({"overwrite": "1"} if overwrite else {})}
        d = self._json(self._request("POST", "/rename", params=params))
        try:
            return c.RemoteFile(d["name"], int(d["size"]), d.get("sha256", ""))
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse de renommage invalide.")) from exc

    def reboot(self) -> None:
        resp = self._request("POST", "/reboot")
        if resp.status_code != 202:
            raise DongleProtocolError(tr("Réponse inattendue au redémarrage."), status=resp.status_code)

    def _post_new(self, path: str, **kw) -> requests.Response:
        """POST vers une route récente : un 404 (hors fichier) signifie un firmware ancien."""
        try:
            return self._request("POST", path, **kw)
        except DongleNotFound as exc:
            raise DongleOutdated(tr("Le firmware de la clé est trop ancien : mettez-le à jour pour utiliser "
                                 "cette fonction."), code=exc.code, status=404) from exc

    def wipe(self) -> int:
        """Vide la carte (fichiers motif uniquement) ; renvoie le nombre de fichiers supprimés."""
        try:
            return int(self._json(self._post_new("/format"))["deleted"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse de vidage invalide.")) from exc

    def reset(self) -> None:
        """Oublie le Wi-Fi et redémarre la clé (les fichiers restent)."""
        self._post_new("/reset")

    def sleep(self, after_s: int | None = None) -> None:
        """Met la clé en veille maintenant ; after_s (15..3600) règle aussi le délai de veille auto."""
        if after_s is not None and not 15 <= after_s <= 3600:
            raise DongleInvalid(tr("Le délai de veille doit être compris entre 15 et 3600 s."), code=c.E_BAD_REQUEST)
        self._post_new("/sleep", **({} if after_s is None else {"json": {"after_s": after_s}}))

    def wake(self) -> c.KeyStatus:
        """Réveille la clé (/status ne le fait pas) et renvoie son état."""
        try:
            return c.KeyStatus.from_json(self._json(self._post_new("/wake")))
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse /wake invalide.")) from exc

    def get_config(self) -> c.KeyConfig:
        """Réglages d'énergie et d'écran de la clé (firmware ancien : DongleOutdated)."""
        try:
            resp = self._request("GET", "/config")
        except DongleNotFound as exc:
            raise DongleOutdated(tr("Le firmware de la clé est trop ancien : mettez-le à jour pour utiliser "
                                 "cette fonction."), code=exc.code, status=404) from exc
        data = self._json(resp)
        if not isinstance(data.get("config"), dict):
            raise DongleProtocolError(tr("Réponse /config invalide."))
        return c.KeyConfig.from_json(data)

    def set_config(self, **partial) -> c.KeyConfig:
        """Modifie les réglages (`preset` appliqué d'abord, puis les champs explicites) ; renvoie la config complète."""
        if (msg := c.validate_config_fields(partial)):
            raise DongleInvalid(msg, code=c.E_INVALID_CONFIG)
        data = self._json(self._post_new("/config", json=partial))
        if not isinstance(data.get("config"), dict):
            raise DongleProtocolError(tr("Réponse /config invalide."))
        return c.KeyConfig.from_json(data)

    def screen(self, on: bool | None = None, brightness: int | None = None, identify: bool | None = None) -> dict:
        """Écran : allumer/éteindre, luminosité temporaire (0..100) ou « identifier » (clignotement)."""
        body = {k: v for k, v in (("on", on), ("brightness", brightness), ("identify", identify)) if v is not None}
        if not body:
            raise DongleInvalid(tr("Aucune commande d'écran."), code=c.E_BAD_REQUEST)
        return self._json(self._post_new("/screen", json=body))

    def screen_info(self, title: str, colors: list[dict]) -> int:
        """Envoie la fiche du motif affichée par la clé ; renvoie le nombre de couleurs acceptées."""
        d = self._json(self._post_new("/screen/info", json={"title": title, "colors": colors}))
        try:
            return int(d["colors"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DongleProtocolError(tr("Réponse /screen/info invalide.")) from exc

    def configure_wifi(self, ssid: str, password: str, hostname: str) -> None:
        msg = c.validate_wifi(ssid, password, hostname)
        if msg:
            raise DongleInvalid(msg, code=c.E_INVALID_WIFI)
        resp = self._request("POST", "/wifi",
                             json={"ssid": ssid, "password": password, "hostname": hostname})
        if resp.status_code != 202:
            raise DongleProtocolError(tr("Réponse inattendue à la configuration Wi-Fi."),
                                      status=resp.status_code)


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""
