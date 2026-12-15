"""Gestionnaire HTTP du simulateur (contrat API v1)."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import socket
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from core import contract as c
from emulation_key.fake_key import (S_ATTACH, S_DETACH, S_RECV, S_USB, S_VERIFY,
                                    S_WRITE, Stopping)
from emulation_key.sd_store import IoFailure, SimulatedCrash

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "bernina.local", "bernina"}
ROUTES = {"/status": {"GET"}, "/files": {"GET"}, "/upload": {"POST"},
          "/file": {"DELETE", "GET"}, "/wifi": {"POST"}, "/rename": {"POST"}, "/reboot": {"POST"},
          "/format": {"POST"}, "/reset": {"POST"}, "/sleep": {"POST"}, "/wake": {"POST"}, "/ota": {"POST"},
          "/config": {"GET", "POST"}, "/screen": {"POST"}, "/screen/info": {"POST"}}
_VERSION_RE = re.compile(rb"tdongle-\d+\.\d+\.\d+")     # le vrai binaire contient FIRMWARE_VERSION
_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}\Z")
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}\Z")
_INT_FIELDS = {"sleep_after_s", "brightness", "dim_after_s", "dim_brightness", "cpu_active_mhz", "cpu_sleep_mhz"}
_STR_FIELDS = {"screen_mode", "wifi_ps_active", "wifi_ps_sleep", "led_mode"}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _type_ok(k: str, v) -> bool | None:
    """Type attendu pour le réglage `k` de /config ; None : réglage inconnu."""
    if k == "preset" or k in _STR_FIELDS:
        return isinstance(v, str)
    if k == "tx_power_dbm":
        return _num(v)
    if k in _INT_FIELDS:
        return _num(v)      # 50.5 : 422 (validate_config_fields), comme le firmware
    return None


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
        if time.monotonic() < self.key.down_until:     # clé qui redémarre : connexion coupée sans réponse
            raise ConnectionDropped()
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
        if path not in ("/status", "/sleep", "/screen"):   # ne comptent pas comme activité (veille / écran)
            self.key.last_activity = time.monotonic()
        self.key.sleep(cfg.latency_s)
        query = parse_qs(parts.query, keep_blank_values=True)
        if path == "/status":
            return self._status()
        if path == "/files":
            self._require_sd()
            return self._send(200, {"files": self.key.store.list()})
        if path == "/upload":
            return self._upload(query)
        if path == "/ota":
            return self._ota(query)
        if path == "/file":
            return self._download(query) if method == "GET" else self._delete(query)
        if path == "/rename":
            return self._rename(query)
        if path == "/reboot":
            return self._reboot()
        if path == "/format":
            return self._format()
        if path == "/reset":
            return self._reset()
        if path == "/sleep":
            return self._sleep()
        if path == "/wake":
            return self._status()
        if path == "/config":
            return self._config(method)
        if path == "/screen":
            return self._screen()
        if path == "/screen/info":
            return self._screen_info()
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
        if self.headers.get("Transfer-Encoding"):
            # Comme le serveur HTTP de l'ESP32 : Content-Length + Transfer-Encoding = requête refusée (400).
            raise ApiError(400, c.E_BAD_REQUEST, "Transfer-Encoding non pris en charge.")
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
            "storage": cfg.storage if present else "none",
            "max_upload": cfg.max_upload, "firmware": cfg.firmware, "ota_rollback": k.ota_rollback,
            "features": [f for f in (c.FEATURE_RENAME, c.FEATURE_REBOOT, "sleep", "wake", "format", "reset",
                                     c.FEATURE_OTA, c.FEATURE_DOWNLOAD, c.FEATURE_CONFIG, c.FEATURE_SCREEN)
                         if f not in cfg.features_off],
            "screen_on": k.screen_on,
            **({} if cfg.rssi is None else {"rssi": cfg.rssi}),
            **({} if cfg.sleep_after_s is None else
               {"sleeping": k.sleeping, "sleep_after_s": int(cfg.sleep_after_s)})})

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

    def _download(self, query: dict) -> None:
        """GET /file?name= : contenu brut ; lecture seule, sans garde USB (comme /files)."""
        name = self._name(query)
        self._require_sd()
        p = self.key.store.find(name)
        try:
            data = p.read_bytes() if p is not None else None
        except OSError:
            data = None
        if data is None:
            raise ApiError(404, c.E_NOT_FOUND, "Fichier introuvable.")
        if len(data) > self.key.config.max_upload:
            raise ApiError(413, c.E_TOO_LARGE, "Fichier trop volumineux.")
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _one_name(self, query: dict, param: str) -> str:
        vals = query.get(param)
        if not vals or len(vals) != 1:
            raise ApiError(422, c.E_INVALID_NAME, f"Paramètre {param} manquant.")
        msg = c.validate_file_name(vals[0])
        if msg:
            raise ApiError(422, c.E_INVALID_NAME, msg)
        return vals[0]

    def _rename(self, query: dict) -> None:
        old, new = self._one_name(query, "from"), self._one_name(query, "to")
        ow = query.get("overwrite", ["0"])
        if len(ow) != 1 or ow[0] not in ("0", "1"):
            raise ApiError(400, c.E_BAD_REQUEST, "overwrite doit valoir 0 ou 1.")
        self._require_sd()
        if self.key.config.fault == "usb_busy":
            raise ApiError(409, c.E_USB_BUSY, "Clé utilisée par la machine.")
        if not self.key.tx_lock.acquire(blocking=False):
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            store = self.key.store
            src = store.find(old)
            if src is None:
                raise ApiError(404, c.E_NOT_FOUND, "Fichier introuvable.")
            dst = store.find(new)
            if dst is not None and dst.name.lower() != src.name.lower() and ow[0] != "1":
                raise ApiError(409, c.E_EXISTS, "Un fichier de ce nom existe déjà.")
            store.rename(src, new)
            data = (store.root / new).read_bytes()
        finally:
            self.key.tx_lock.release()
        self._send(200, {"name": new, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})

    def _reboot(self) -> None:
        self._drain_body()
        if not self.key.tx_lock.acquire(blocking=False):
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        self.key.tx_lock.release()
        self._send(202, {"accepted": True, "reboot": True})

    def _format(self) -> None:
        self._drain_body()
        self._require_sd()
        if self.key.config.fault == "usb_busy":
            raise ApiError(409, c.E_USB_BUSY, "Clé utilisée par la machine.")
        if not self.key.tx_lock.acquire(blocking=False):
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            n = self.key.store.wipe()
        finally:
            self.key.tx_lock.release()
        self._send(200, {"deleted": n})

    def _reset(self) -> None:
        self._drain_body()
        if not self.key.tx_lock.acquire(blocking=False):
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            self.key.wifi = None               # Wi-Fi oublié ; les fichiers restent
        finally:
            self.key.tx_lock.release()
        self._send(202, {"accepted": True, "reboot": True})

    def _sleep(self) -> None:
        length = self._content_length(required=False)
        if length > 256:
            self._drain_body()
            raise ApiError(413, c.E_TOO_LARGE, "Corps trop volumineux.")
        raw = self.rfile.read(length) if length else b""
        cfg = self.key.config
        if raw:
            try:
                after = json.loads(raw.decode("utf-8"))["after_s"]
                if type(after) is not int or not 15 <= after <= 3600:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise ApiError(400, c.E_BAD_REQUEST, "after_s doit être un entier entre 15 et 3600.")
            cfg.sleep_after_s = after
        elif cfg.sleep_after_s is None:
            cfg.sleep_after_s = 60             # comme SLEEP_AFTER_S du firmware : la veille devient observable
        self.key.last_activity = time.monotonic() - cfg.sleep_after_s
        self._send(202, {"accepted": True, "sleeping": True, "sleep_after_s": int(cfg.sleep_after_s)})

    def _json_body(self, limit: int = 1536) -> dict:
        """Corps JSON d'un POST récent : 415, 411, 413 puis 400 (illisible ou pas un objet)."""
        if "json" not in (self.headers.get("Content-Type") or "").lower():
            self._drain_body()
            raise ApiError(415, c.E_UNSUPPORTED, "JSON attendu.")
        length = self._content_length()
        if length > limit:
            self._drain_body()
            raise ApiError(413, c.E_TOO_LARGE, "Corps trop volumineux.")
        try:
            data = json.loads((self.rfile.read(length) if length else b"").decode("utf-8"))
        except ValueError:
            raise ApiError(400, c.E_BAD_REQUEST, "JSON illisible.")
        if not isinstance(data, dict):
            raise ApiError(400, c.E_BAD_REQUEST, "Objet JSON attendu.")
        return data

    def _config(self, method: str) -> None:
        key = self.key
        if method == "POST":
            body = self._json_body()
            for k, v in body.items():
                ok = _type_ok(k, v)
                if ok is None:
                    raise ApiError(400, c.E_BAD_REQUEST, f"Réglage inconnu : {k}.")
                if not ok:
                    raise ApiError(400, c.E_BAD_REQUEST, f"Type invalide pour {k}.")
            if (msg := c.validate_config_fields(body)):
                raise ApiError(422, c.E_INVALID_CONFIG, msg)
            cur = key.dev_config
            base = body.get("preset", cur["preset"])
            new = {**cur, **(c.PRESETS[base] if base in c.PRESETS else {}),
                   **{k: int(v) if k in _INT_FIELDS else v for k, v in body.items() if k != "preset"}}
            new["tx_power_dbm"] = c.tx_power(new["tx_power_dbm"])
            new["preset"] = base if base in c.PRESETS and all(new[k] == v for k, v in c.PRESETS[base].items()) \
                else "custom"
            key.dev_config = new
        self._send(200, {"config": dict(key.dev_config)})

    def _screen(self) -> None:
        key, body = self.key, self._json_body()
        if not set(body) <= {"on", "brightness", "identify"} or not body:
            raise ApiError(400, c.E_BAD_REQUEST, "on, brightness ou identify attendu.")
        if "on" in body and not isinstance(body["on"], bool):
            raise ApiError(400, c.E_BAD_REQUEST, "on doit être booléen.")
        if "identify" in body and not isinstance(body["identify"], bool):
            raise ApiError(400, c.E_BAD_REQUEST, "identify doit être booléen.")
        b = body.get("brightness")
        if "brightness" in body and not _num(b):
            raise ApiError(400, c.E_BAD_REQUEST, "brightness doit être un nombre.")
        if b is not None and not (float(b).is_integer() and 0 <= b <= 100):
            raise ApiError(422, c.E_INVALID_CONFIG, "brightness doit être un entier entre 0 et 100.")
        b = None if b is None else int(b)
        if "on" in body:
            key.screen_on = body["on"]
        if b is not None:
            key.screen_brightness = b
        if body.get("identify"):
            key.identify_count += 1
        self._send(200, {"on": key.screen_on, "brightness": key.screen_brightness})

    def _screen_info(self) -> None:
        body = self._json_body()
        title, colors = body.get("title"), body.get("colors")
        if (set(body) != {"title", "colors"} or not isinstance(title, str) or not isinstance(colors, list)
                or not all(isinstance(x, dict) and isinstance(x.get("rgb"), str) for x in colors)):
            raise ApiError(400, c.E_BAD_REQUEST, "title et colors (liste d'objets avec rgb) attendus.")
        for x in colors:
            if (not set(x) <= {"rgb", "brand", "ref", "name", "length_m"}
                    or not all(isinstance(x.get(k, ""), str) for k in ("brand", "ref", "name"))
                    or not _num(x.get("length_m", 0))):
                raise ApiError(400, c.E_BAD_REQUEST, "Couleur invalide.")
        if (len(title) > 24 or len(colors) > 8 or any(
                not _HEX_RE.match(x["rgb"]) or len(x.get("brand", "")) > 12 or len(x.get("ref", "")) > 10
                or len(x.get("name", "")) > 20 or not 0 <= x.get("length_m", 0) <= 9999 for x in colors)):
            raise ApiError(422, c.E_INVALID_CONFIG, "Fiche motif hors limites.")
        self.key.screen_info = {"title": title, "colors": colors}
        self._send(200, {"accepted": True, "colors": len(colors)})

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

    def _ota(self, query: dict) -> None:
        key, cfg = self.key, self.key.config
        sha = (query.get("sha256") or [""])[0]
        length = self._content_length()               # même ordre que hOta : 411, puis 400 (sha), puis 413
        if not _SHA_RE.match(sha):
            self._drain_body()
            raise ApiError(400, c.E_BAD_REQUEST, "sha256 obligatoire (hex 64).")
        if length == 0 or length > cfg.ota_max:
            self._drain_body()
            raise ApiError(413, c.E_TOO_LARGE, "Image trop volumineuse.")
        if not key.tx_lock.acquire(blocking=False):
            self._drain_body()
            raise ApiError(409, c.E_IN_PROGRESS, "Opération en cours.")
        try:
            data = self._receive(length)
            if hashlib.sha256(data).hexdigest() != sha.lower():
                raise ApiError(422, c.E_CHECKSUM, "Somme de contrôle incorrecte.")
            m = _VERSION_RE.search(data)
            if not m:
                raise ApiError(422, c.E_INVALID_IMAGE, "Image invalide.")
            if cfg.fault == "ota_rollback":
                key.ota_rollback = True            # la nouvelle image « ne démarre pas » : l'ancienne version reste
            else:
                cfg.firmware, key.ota_rollback = m.group().decode(), False
            key.down_until = time.monotonic() + cfg.reboot_s
        finally:
            key.tx_lock.release()
        self._send(200, {"accepted": True, "reboot": True})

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
