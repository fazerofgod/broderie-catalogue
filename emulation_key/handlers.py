"""Gestionnaire HTTP du simulateur (contrat API v1)."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import socket
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from core import contract as c
from emulation_key.fake_key import (S_ATTACH, S_DETACH, S_RECV, S_USB, S_VERIFY,
                                    S_WRITE, Stopping)
from emulation_key.sd_store import IoFailure, SimulatedCrash

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "bernina.local", "bernina"}
ROUTES = {"/status": {"GET"}, "/files": {"GET"}, "/upload": {"POST"},
          "/file": {"DELETE"}, "/wifi": {"POST"}}
_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}\Z")
CHUNK = 16384
DRAIN_MAX = 16 * 1024 * 1024


def host_from_header(value: str) -> str:
    """Nom d'hôte de l'en-tête Host, sans port ni crochets IPv6, en minuscules."""
    v = value.strip().lower()
    if v.startswith("["):
        return v[1:].split("]", 1)[0]
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class ConnectionDropped(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "SimKey/1.0"

    def setup(self) -> None:
        self.timeout = self.server.key.config.read_timeout
        super().setup()
        self.server.key.track(self.connection)

    def finish(self) -> None:
        try:
            super().finish()
        finally:
            self.server.key.untrack(self.connection)

    def log_message(self, format, *args) -> None:  # silencieux
        pass

    @property
    def key(self):
        return self.server.key

    # --- réponses --------------------------------------------------------
    def _send(self, status: int, payload: dict, headers: dict | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass
        self.close_connection = True

    def _error(self, e: ApiError, headers: dict | None = None) -> None:
        if e.code in (c.E_USB_BUSY, c.E_IN_PROGRESS):
            headers = {**(headers or {}), "Retry-After": "1"}
        self._send(e.status, {"error": {"code": e.code, "message": e.message}}, headers)

    # --- dispatch --------------------------------------------------------
    def do_GET(self) -> None: self._dispatch("GET")
    def do_POST(self) -> None: self._dispatch("POST")
    def do_DELETE(self) -> None: self._dispatch("DELETE")
    def do_PUT(self) -> None: self._dispatch("PUT")
    def do_PATCH(self) -> None: self._dispatch("PATCH")
    def do_HEAD(self) -> None: self._dispatch("HEAD")

    def _dispatch(self, method: str) -> None:
        try:
            self._handle(method)
        except ApiError as e:
            self._error(e, {"Allow": ", ".join(sorted(ROUTES[urlsplit(self.path).path]))}
                        if e.status == 405 and urlsplit(self.path).path in ROUTES else None)
        except (ConnectionDropped, Stopping, SimulatedCrash, ConnectionError):
            self.close_connection = True
        except socket.timeout:
            self._error(ApiError(408, c.E_TIMEOUT, "Délai de réception dépassé."))
        except Exception:
            self._error(ApiError(500, c.E_INTERNAL, "Erreur interne."))

    def _handle(self, method: str) -> None:
        cfg = self.key.config
        # 403 : Host inattendu ou Origin présent (protection contre le DNS rebinding / CSRF).
        host = host_from_header(self.headers.get("Host") or "")
        if self.headers.get("Origin") is not None or host not in ALLOWED_HOSTS | self._extra_hosts():
            self._drain_body()
            raise ApiError(403, c.E_FORBIDDEN, "Requête refusée.")
        parts = urlsplit(self.path)
        path = parts.path
        if path not in ROUTES:
            self._drain_body()
            raise ApiError(404, c.E_NOT_FOUND, "Ressource inconnue.")
        if method not in ROUTES[path]:
            self._drain_body()
            raise ApiError(405, c.E_METHOD, "Méthode non autorisée.")
        if path != "/status" and cfg.token:
            given = self.headers.get("Authorization", "").encode("utf-8", "replace")
            expected = f"Bearer {cfg.token}".encode("utf-8", "replace")
            if not hmac.compare_digest(given, expected):
                self._drain_body()
                raise ApiError(401, c.E_UNAUTHORIZED, "Jeton invalide.")
        self.key.sleep(cfg.latency_s)
        query = parse_qs(parts.query, keep_blank_values=True)
        if path == "/status":
            return self._status()
        if path == "/files":
            self._require_sd()
            return self._send(200, {"files": self.key.store.list()})
        if path == "/upload":
            return self._upload(query)
        if path == "/file":
            return self._delete(query)
        return self._wifi()

    def _extra_hosts(self) -> set[str]:
        w = self.key.wifi
        if not w:
            return set()
        host = w["hostname"].lower()
        base = host[:-6] if host.endswith(".local") else host
        return {base, f"{base}.local"}          # « h » et « h.local » désignent la même clé

    def _require_sd(self) -> None:
        if self.key.config.fault == "sd_missing":
            raise ApiError(503, c.E_SD_UNAVAILABLE, "Carte SD absente.")

    # --- corps -----------------------------------------------------------
    def _content_length(self, required: bool = True) -> int:
        raw = self.headers.get("Content-Length")
        if raw is None:
            if required:
                raise ApiError(411, c.E_LENGTH_REQUIRED, "Content-Length obligatoire.")
            return 0
        if not raw.isdigit():
            raise ApiError(400, c.E_BAD_REQUEST, "Content-Length invalide.")
        return int(raw)

    def _drain_body(self) -> None:
        raw = self.headers.get("Content-Length") or ""
        if not raw.isdigit():
            return
        left = min(int(raw), DRAIN_MAX)
        try:
            while left > 0:
                chunk = self.rfile.read(min(left, 65536))
                if not chunk:
                    break
                left -= len(chunk)
        except OSError:
            pass

    # --- endpoints -------------------------------------------------------
    def _status(self) -> None:
        cfg, k = self.key.config, self.key
        present = cfg.fault != "sd_missing"
        self._send(200, {
            "api": c.API_VERSION, "online": True, "mode": k.mode, "network": "sta",
            "ip": "127.0.0.1",
            "sd": {"present": present, "total": cfg.capacity if present else 0,
                   "free": k.store.free() if present else 0},
            "max_upload": cfg.max_upload, "firmware": "sim-1.0",
            **({} if cfg.rssi is None else {"rssi": cfg.rssi})})

    def _name(self, query: dict) -> str:
        vals = query.get("name")
        if not vals or len(vals) != 1:
            raise ApiError(422, c.E_INVALID_NAME, "Paramètre name manquant.")
        msg = c.validate_file_name(vals[0])
        if msg:
            raise ApiError(422, c.E_INVALID_NAME, msg)
        if c.is_companion_name(vals[0]) and not self.key.config.accept_companions:
            raise ApiError(422, c.E_INVALID_NAME, "Seuls les fichiers .EXP sont acceptés.")
        return vals[0]

    def _delete(self, query: dict) -> None:
        name = self._name(query)
        self._require_sd()
        if self.key.config.fault == "usb_busy":
            raise ApiError(409, c.E_USB_BUSY, "Clé utilisée par la machine.")
        if not self.key.tx_lock.acquire(blocking=False):
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            if not self.key.store.delete(name):
                raise ApiError(404, c.E_NOT_FOUND, "Fichier introuvable.")
        finally:
            self.key.tx_lock.release()
        self._send(200, {"name": name, "deleted": True})

    def _wifi(self) -> None:
        if "json" not in (self.headers.get("Content-Type") or "").lower():
            self._drain_body()
            raise ApiError(415, c.E_UNSUPPORTED, "JSON attendu.")
        length = self._content_length()
        if length > 4096:
            self._drain_body()
            raise ApiError(413, c.E_TOO_LARGE, "Corps trop volumineux.")
        raw = self.rfile.read(length) if length else b""
        try:
            data = json.loads(raw.decode("utf-8"))
            ssid, pwd, host = data["ssid"], data.get("password", ""), data["hostname"]
            if not all(isinstance(v, str) for v in (ssid, pwd, host)):
                raise TypeError
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApiError(400, c.E_BAD_REQUEST, "JSON invalide.")
        msg = c.validate_wifi(ssid, pwd, host)
        if msg:
            raise ApiError(422, c.E_INVALID_WIFI, msg)
        if not self.key.tx_lock.acquire(blocking=False):
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            self.key.wifi = {"ssid": ssid, "hostname": host}   # jamais le mot de passe
        finally:
            self.key.tx_lock.release()
        self._send(202, {"accepted": True, "reboot": True})

    def _upload(self, query: dict) -> None:
        key, cfg, store = self.key, self.key.config, self.key.store
        name = self._name(query)
        ow = query.get("overwrite", ["0"])
        if len(ow) != 1 or ow[0] not in ("0", "1"):
            raise ApiError(400, c.E_BAD_REQUEST, "overwrite doit valoir 0 ou 1.")
        overwrite = ow[0] == "1"
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/octet-stream":
            self._drain_body()
            raise ApiError(415, c.E_UNSUPPORTED, "application/octet-stream attendu.")
        length = self._content_length()
        sha = self.headers.get("X-Content-SHA256") or ""
        if not _SHA_RE.match(sha):
            self._drain_body()
            raise ApiError(400, c.E_BAD_REQUEST, "X-Content-SHA256 obligatoire (hex 64).")
        sha = sha.lower()
        if length > cfg.max_upload:
            self._drain_body()
            raise ApiError(413, c.E_TOO_LARGE, "Fichier trop volumineux.")
        if not key.tx_lock.acquire(blocking=False):
            self._drain_body()
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            self._upload_locked(name, overwrite, length, sha)
        finally:
            if key.state != S_USB:
                key.set_state(S_USB)
            key.tx_lock.release()

    def _upload_locked(self, name: str, overwrite: bool, length: int, sha: str) -> None:
        key, cfg, store = self.key, self.key.config, self.key.store
        try:
            self._require_sd()
            if cfg.fault == "usb_busy":
                raise ApiError(409, c.E_USB_BUSY, "Clé utilisée par la machine.")
            existing = store.find(name)
            if existing is not None and not overwrite:
                raise ApiError(409, c.E_EXISTS, "Un fichier de ce nom existe déjà.")
            freed = existing.stat().st_size if existing is not None else 0
            if length > store.free() + freed:
                raise ApiError(507, c.E_INSUFFICIENT, "Espace insuffisant.")
        except ApiError:
            self._drain_body()
            raise
        key.set_state(S_RECV)
        data = self._receive(length)
        unchanged = (existing is not None and hashlib.sha256(data).hexdigest() == sha
                     and existing.read_bytes() == data)
        if unchanged:
            key.set_state(S_USB)
            return self._send(200, {"name": existing.name, "size": length, "sha256": sha,
                                    "unchanged": True, "usb_remounted": True})
        key.set_state(S_DETACH)
        key.sleep(cfg.remount_s / 2)
        key.set_state(S_WRITE)
        try:
            tmp = store.write_tmp(name, data, fail_io=cfg.fault == "io_error")
        except IoFailure:
            store.recover()
            raise ApiError(500, c.E_INTERNAL, "Erreur d'écriture sur la carte SD.")
        if cfg.fault == "crash_before_rename":
            key.crashed = True
            raise SimulatedCrash()
        key.set_state(S_VERIFY)
        actual = hashlib.sha256(store.read_back(tmp)).hexdigest()
        if cfg.fault == "checksum":
            actual = "0" * 64
        if actual != sha:
            store.discard(tmp)
            raise ApiError(422, c.E_CHECKSUM, "Somme de contrôle incorrecte.")
        store.commit(tmp, name)
        key.set_state(S_ATTACH)
        key.sleep(cfg.remount_s)
        if cfg.fault == "remount_fail":
            raise ApiError(500, c.E_INTERNAL, "Échec du remontage USB.")
        key.set_state(S_USB)
        self._send(200 if existing is not None else 201,
                   {"name": name, "size": length, "sha256": sha,
                    "unchanged": False, "usb_remounted": True})

    def _receive(self, length: int) -> bytes:
        key, cfg = self.key, self.key.config
        buf = bytearray()
        while len(buf) < length:
            chunk = self.rfile.read(min(CHUNK, length - len(buf)))
            if not chunk:
                raise ConnectionDropped()
            buf += chunk
            if cfg.rate_bps > 0:
                key.sleep(len(chunk) / cfg.rate_bps)
            elif key.stop_event.is_set():
                raise Stopping()
            if cfg.fault == "drop_mid_upload" and len(buf) >= length // 2:
                raise ConnectionDropped()
        return bytes(buf)
