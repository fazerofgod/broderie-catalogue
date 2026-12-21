"""Portail HTTP en lecture seule pour la collection du NAS (stdlib seule, Python 3.9+).

Sert uniquement embroidery_files/** et, dans embroidery_files/settings/embroidery_index/, manifest.json,
collection_index.sqlite et thumbs/<sha256>.png (le reste de settings/ : 404),
derrière un jeton Bearer (fichier de condensats SHA-256) et une limite de débit par IP.
N'ouvre jamais rien en écriture.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import re
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

_HEX64_PNG = re.compile(r"^[0-9a-f]{64}\.png$")
_INDEX_FILES = {"manifest.json": "application/json", "collection_index.sqlite": "application/octet-stream"}
_DENIED_METHODS = ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT")


def _log(msg: str) -> None:
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


class Tokens:
    """Condensats SHA-256 autorisés ; relus quand la date du fichier change (révocation sans redémarrage)."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._mtime = None
        self._digests: list = []

    def _reload(self) -> None:
        try:
            st = os.stat(self.path)
            key = (st.st_mtime_ns, st.st_size)
            if key == self._mtime:
                return
            with open(self.path, "r", encoding="utf-8") as f:
                digests = []
                for line in f:
                    line = line.split("#", 1)[0].strip().lower()
                    if re.fullmatch(r"[0-9a-f]{64}", line):
                        digests.append(line)
            self._digests, self._mtime = digests, key
        except (OSError, UnicodeDecodeError) as e:
            if self._mtime != "error":
                _log(f"nas_gateway: fichier de jetons illisible ({e}) : tout est refusé")
            self._digests, self._mtime = [], "error"  # fail closed

    def check(self, token: str) -> bool:
        with self._lock:
            self._reload()
            digests = list(self._digests)
        presented = hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()
        ok = False
        for d in digests:  # pas de sortie anticipée
            ok |= hmac.compare_digest(presented, d)
        return ok


class RateLimiter:
    """Seau à jetons par IP, en mémoire."""

    def __init__(self, rate: float, burst: float):
        self.rate, self.burst = rate, burst
        self._lock = threading.Lock()
        self._b: dict = {}

    def allow(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._b) > 10000:  # borne la mémoire : oublie les seaux pleins
                self._b = {k: v for k, v in self._b.items() if v[0] + (now - v[1]) * self.rate < self.burst}
            tokens, last = self._b.get(ip, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens < 1:
                self._b[ip] = (tokens, now)
                return False
            self._b[ip] = (tokens - 1, now)
            return True


def _bad_segment(s: str) -> bool:
    return s in ("", ".", "..") or s.startswith(".") or s == "@eaDir" or "\x00" in s


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def version_string(self) -> str:
        return "gw"

    # --- journal : jamais d'en-tête Authorization ---
    def log_request(self, code="-", size="-"):
        pass

    def log_message(self, format, *args):
        _log(f"{self.client_address[0]} - {format % args}")

    def _access_log(self) -> None:
        path = ascii(getattr(self, "path", "-"))[1:-1]
        _log(f"{self._ip} {getattr(self, 'command', '-')} {path} {self._status} {self._sent}")

    # --- réponses ---
    def _reply(self, code: int, body: bytes = b"", headers=(), head: bool = False) -> None:
        self._status = code
        self.send_response(code)
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers:
            self.send_header(k, v)
        if code != 304:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and not head:
            self.wfile.write(body)
            self._sent = len(body)

    def _client_ip(self) -> str:
        peer = self.client_address[0]
        xff = self.headers.get("X-Forwarded-For")
        if self.server.trust_proxy and peer == "127.0.0.1" and xff:
            return xff.split(",")[-1].strip() or peer
        return peer

    def _resolve(self):
        """(chemin réel, type MIME, manifest ?) du fichier autorisé, ou None."""
        raw = self.path
        if "?" in raw or "#" in raw or "\x00" in raw or not raw.startswith("/") or "%00" in raw:
            return None
        parts = unquote(raw)[1:].split("/")
        if any(_bad_segment(p) for p in parts) or len(parts) < 2:
            return None
        top, rest = parts[0], parts[1:]
        if top != "embroidery_files":
            return None
        if rest[0] == "settings":  # réglages du NAS : seul l'index est servi (jetons, journaux, .work, rapport : 404)
            idx = rest[2:] if rest[1:2] == ["embroidery_index"] else None
            if idx is not None and len(idx) == 1 and idx[0] in _INDEX_FILES:
                ctype = _INDEX_FILES[idx[0]]
            elif idx is not None and len(idx) == 2 and idx[0] == "thumbs" and _HEX64_PNG.match(idx[1]):
                ctype = "image/png"
            else:
                return None
            base, rest = self.server.index_dir, idx
        else:
            base, ctype = self.server.files_dir, "application/octet-stream"
        real = os.path.realpath(os.path.join(base, *rest))
        if not real.startswith(base + os.sep) or not os.path.isfile(real):
            return None
        return real, ctype, ctype == "application/json"

    def _serve(self, head: bool) -> None:
        self._status, self._sent = 0, 0
        self._ip = self._client_ip()
        try:
            if not self.server.limiter.allow(self._ip):  # avant l'authentification
                return self._reply(429, b"too many requests\n", [("Retry-After", "1")], head)
            auth = self.headers.get("Authorization", "")
            if not (auth[:7].lower() == "bearer " and self.server.tokens.check(auth[7:].strip())):
                return self._reply(401, b"unauthorized\n", head=head)
            found = self._resolve()
            if found is None:
                return self._reply(404, b"not found\n", head=head)
            real, ctype, is_manifest = found
            try:
                f = open(real, "rb")  # noqa: SIM115
            except OSError:
                return self._reply(404, b"not found\n", head=head)
            with f:
                st = os.fstat(f.fileno())
                etag = f'"{st.st_size}-{st.st_mtime_ns}"'
                hdrs = [("ETag", etag), ("Content-Type", ctype)]
                if is_manifest:
                    hdrs.append(("Cache-Control", "no-cache"))
                inm = [t.strip() for t in self.headers.get("If-None-Match", "").split(",")]
                if etag in inm or "W/" + etag in inm or "*" in inm:
                    return self._reply(304, headers=hdrs)
                self._status = 200
                self.send_response(200)
                self.send_header("X-Content-Type-Options", "nosniff")
                for k, v in hdrs:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(st.st_size))
                self.end_headers()
                if not head:
                    shutil.copyfileobj(f, self.wfile)
                    self._sent = st.st_size
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        finally:
            self._access_log()

    def do_GET(self):
        self._serve(False)

    def do_HEAD(self):
        self._serve(True)

    def _deny(self):
        self._status, self._sent, self._ip = 0, 0, self._client_ip()
        self.close_connection = True  # le corps éventuel n'est pas lu
        self._reply(405, b"method not allowed\n", [("Allow", "GET, HEAD"), ("Connection", "close")])
        self._access_log()


for _m in _DENIED_METHODS:
    setattr(Handler, "do_" + _m, Handler._deny)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # un client qui coupe (réponse 401/404 non lue) n'est pas une erreur du portail
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_server(base: str, tokens: str, bind: str = "127.0.0.1", port: int = 8088,
                trust_proxy: bool = False, rate: float = 20, burst: float = 40) -> ThreadingHTTPServer:
    srv = _Server((bind, port), Handler)
    base = os.path.realpath(base)
    # realpath de chaque dossier : le contrôle d'évasion compare des chemins réels (dossier éventuellement lié)
    srv.index_dir = os.path.realpath(os.path.join(base, "embroidery_files", "settings", "embroidery_index"))
    srv.files_dir = os.path.realpath(os.path.join(base, "embroidery_files"))
    srv.tokens = Tokens(tokens)
    srv.limiter = RateLimiter(rate, burst)
    srv.trust_proxy = trust_proxy
    return srv


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Portail HTTP lecture seule de la collection NAS")
    ap.add_argument("--base", default="/volume1/Random", help="contient embroidery_files/ (et son sous-dossier settings/)")
    ap.add_argument("--tokens", required=True, help="fichier : un SHA-256 hex par ligne (# commentaire)")
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8088)
    ap.add_argument("--trust-proxy", action="store_true",
                    help="derrière le proxy inversé local : dernière entrée de X-Forwarded-For (pair 127.0.0.1 seulement)")
    ap.add_argument("--rate", type=float, default=20, help="requêtes/s par IP")
    ap.add_argument("--burst", type=float, default=40)
    a = ap.parse_args(argv)
    srv = make_server(a.base, a.tokens, a.bind, a.port, a.trust_proxy, a.rate, a.burst)
    _log(f"nas_gateway: écoute sur {srv.server_address[0]}:{srv.server_address[1]}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


# shortcut: pas de gzip du SQLite à la volée (fichier entier transféré à chaque changement), à ajouter si la bande passante compte.
if __name__ == "__main__":
    sys.exit(main())
