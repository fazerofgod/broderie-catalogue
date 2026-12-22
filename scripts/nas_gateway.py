"""Portail HTTP en lecture seule pour la collection du NAS (stdlib seule, Python 3.9+).

Sert uniquement embroidery_files/** et, dans embroidery_files/settings/embroidery_index/, manifest.json,
collection_index.sqlite et thumbs/<sha256>.png (le reste de settings/ : 404),
derrière un jeton Bearer (fichier de condensats SHA-256) et une limite de débit par IP.
Accès public (sans jeton, désactivable par --no-public) : GET /api/search (50 résultats max), vignettes,
et les motifs eux-mêmes avec un quota quotidien par IP. L'index et le manifeste restent réservés aux jetons.
N'ouvre jamais rien en écriture.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote

_HEX64_PNG = re.compile(r"^[0-9a-f]{64}\.png$")
_INDEX_FILES = {"manifest.json": "application/json", "collection_index.sqlite": "application/octet-stream"}
_SEARCH_MAX = 50
_SEARCH_KEYS = ("rel_path", "sha256", "format", "width_mm", "height_mm", "stitches", "colors",
                "title", "tags_text", "thumb", "exp_convertible", "exp_error")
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


class DailyQuota:
    """Motifs servis par IP sur 24 h glissantes (fenêtre ouverte au premier motif), persistés en SQLite si `db`.

    Sans `db`, ou si le fichier est inutilisable (journalisé une fois par panne) : compteurs en mémoire, jamais illimité ;
    la base est retentée après `RETRY_S`. La mémoire garde une copie de chaque compteur lu en base : une panne repart du
    dernier compte connu, et la reprise reverse en base le plus grand des deux (rien n'est offert pendant la panne)."""

    RETRY_S = 30

    def __init__(self, limit: int, db: str = None, clock=time.time):
        self.limit, self._clock = limit, clock
        self._lock = threading.Lock()
        self._d: dict = {}
        self._con = None
        self._n = 0
        self._db, self._retry_at, self._down = db, 0.0, False
        if db:
            self._connect()

    def _connect(self) -> None:
        try:
            self._con = sqlite3.connect(self._db, timeout=1, check_same_thread=False, isolation_level=None)
            self._con.execute("PRAGMA journal_mode=WAL")
            self._con.execute("PRAGMA busy_timeout=1000")  # court : le verrou `_lock` bloque les autres fils
            self._con.execute("CREATE TABLE IF NOT EXISTS quota (ip_key TEXT PRIMARY KEY, window_start REAL, count INTEGER)")
            self._merge()
            self._down = False
        except sqlite3.Error as e:
            self._fallback(e)

    def _fallback(self, e) -> None:
        if not self._down:  # un seul message par panne
            _log(f"nas_gateway: base de quotas inutilisable ({type(e).__name__}), quotas en mémoire, nouvel essai plus tard")
        self._down = True
        self._retry_at = self._clock() + self.RETRY_S
        try:
            self._con and self._con.close()
        except sqlite3.Error:
            pass
        self._con = None

    def _merge(self) -> None:
        """Reverse en base les compteurs mémoire encore valides (servis pendant une panne) : on garde le plus grand."""
        now = self._clock()
        live = [(k, v) for k, v in self._d.items() if now - v[0] < 86400]
        if not live:
            return
        c = self._con
        c.execute("BEGIN IMMEDIATE")
        try:
            for ip, (start, n) in live:
                row = c.execute("SELECT window_start, count FROM quota WHERE ip_key=?", (ip,)).fetchone()
                if row and now - row[0] < 86400:
                    start, n = row[0], max(row[1], n)
                c.execute("INSERT INTO quota VALUES (?,?,?) ON CONFLICT(ip_key) DO UPDATE SET "
                          "window_start=excluded.window_start, count=excluded.count", (ip, start, n))
            c.execute("COMMIT")
        except BaseException:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def _take_db(self, ip: str, now: float):
        c = self._con
        c.execute("BEGIN IMMEDIATE")  # verrou d'écriture : incrément atomique, même entre processus
        try:
            self._n += 1
            if self._n % 200 == 0:  # purge périodique des fenêtres expirées
                c.execute("DELETE FROM quota WHERE window_start <= ?", (now - 86400,))
            row = c.execute("SELECT window_start, count FROM quota WHERE ip_key=?", (ip,)).fetchone()
            start, n = row if row and now - row[0] < 86400 else (now, 0)
            wait = max(1, int(start + 86400 - now))
            if n >= self.limit:
                c.execute("COMMIT")
                self._d[ip] = (start, n)
                return False, wait
            c.execute("INSERT INTO quota VALUES (?,?,?) ON CONFLICT(ip_key) DO UPDATE SET "
                      "window_start=excluded.window_start, count=excluded.count", (ip, start, n + 1))
            c.execute("COMMIT")
            self._d[ip] = (start, n + 1)        # copie mémoire : sert de point de départ si la base tombe
            return True, wait
        except BaseException:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def take(self, ip: str):
        """(autorisé, secondes avant remise à zéro)."""
        now = self._clock()
        with self._lock:
            if self._con is None and self._db and now >= self._retry_at:
                self._connect()
            if len(self._d) > 10000:  # borne la mémoire : oublie les fenêtres expirées
                self._d = {k: v for k, v in self._d.items() if now - v[0] < 86400}
            if self._con is not None:
                try:
                    return self._take_db(ip, now)
                except sqlite3.Error as e:
                    self._fallback(e)
            start, n = self._d.get(ip, (now, 0))
            if now - start >= 86400:
                start, n = now, 0
            wait = max(1, int(start + 86400 - now))
            if n >= self.limit:
                return False, wait
            self._d[ip] = (start, n + 1)
            return True, wait


def _ip_key(ip: str) -> str:
    """IPv6 regroupée par /64 (un abonné reçoit un /64 entier), IPv4 telle quelle."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if a.version == 6:
        return str(ipaddress.ip_network((a, 64), strict=False).network_address)
    return ip


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def _like(t: str) -> str:
    return "%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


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
            return _ip_key(xff.split(",")[-1].strip() or peer)
        return _ip_key(peer)

    def _search(self, query: str, authed: bool, head: bool) -> None:
        if not authed:
            if not self.server.public:
                return self._reply(401, b"unauthorized\n", head=head)
            if not self.server.search_limiter.allow(self._ip):
                return self._reply(429, b"too many requests\n", [("Retry-After", "6")], head)
        qs = parse_qs(query)
        toks = [t for t in re.findall(r"\w+", _fold(qs.get("q", [""])[0]))]
        try:
            limit = max(1, min(_SEARCH_MAX, int(qs.get("limit", ["50"])[0])))
        except ValueError:
            limit = _SEARCH_MAX
        rows = []
        if any(len(t) >= 2 for t in toks):
            path = os.path.join(self.server.index_dir, "collection_index.sqlite")
            try:
                if not os.path.isfile(path):
                    raise sqlite3.Error("index absent")
                con = sqlite3.connect("file:" + quote(path, safe="/") + "?mode=ro", uri=True)
                try:
                    con.row_factory = sqlite3.Row
                    try:
                        rows = con.execute(
                            "SELECT p.* FROM pattern_fts f JOIN pattern p ON p.rel_path = f.rel_path "
                            "WHERE pattern_fts MATCH ? ORDER BY rank LIMIT ?",
                            (" AND ".join(f'"{t}"*' for t in toks), limit)).fetchall()
                    except sqlite3.OperationalError:
                        cond = " AND ".join("(tags_text LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')" for _ in toks)
                        args = [_like(t) for t in toks for _ in (0, 1)]
                        rows = con.execute(f"SELECT * FROM pattern WHERE {cond} LIMIT ?", (*args, limit)).fetchall()
                finally:
                    con.close()
            except sqlite3.Error:
                return self._reply(503, b'{"results": []}', [("Content-Type", "application/json; charset=utf-8"),
                                                              ("Cache-Control", "no-store")], head)
        out = [{k: r[k] for k in _SEARCH_KEYS if k in r.keys()} for r in rows]
        body = json.dumps({"results": out}, ensure_ascii=False).encode("utf-8")
        self._reply(200, body, [("Content-Type", "application/json; charset=utf-8"),
                                ("Cache-Control", "no-store")], head)

    def _resolve(self):
        """(chemin réel, type MIME, manifest ?, genre index|thumb|file) du fichier autorisé, ou None."""
        raw = self.path
        if "?" in raw or "#" in raw or "\x00" in raw or not raw.startswith("/") or "%00" in raw:
            return None
        parts = unquote(raw)[1:].split("/")
        if any(_bad_segment(p) for p in parts) or len(parts) < 2:
            return None
        top, rest = parts[0], parts[1:]
        if top != "embroidery_files":
            return None
        if rest[0].casefold() == "settings":  # réglages du NAS : seul l'index est servi (jetons, journaux, .work, rapport : 404)
            idx = rest[2:] if rest[1:2] == ["embroidery_index"] else None
            kind = "index"
            if idx is not None and len(idx) == 1 and idx[0] in _INDEX_FILES:
                ctype = _INDEX_FILES[idx[0]]
            elif idx is not None and len(idx) == 2 and idx[0] == "thumbs" and _HEX64_PNG.match(idx[1]):
                ctype, kind = "image/png", "thumb"
            else:
                return None
            base, rest = self.server.index_dir, idx
        else:
            base, ctype, kind = self.server.files_dir, "application/octet-stream", "file"
        real = os.path.realpath(os.path.join(base, *rest))
        if kind == "file" and real.startswith(os.path.realpath(os.path.join(base, "settings")) + os.sep):
            return None  # lien symbolique vers les réglages
        if not real.startswith(base + os.sep) or not os.path.isfile(real):
            return None
        return real, ctype, ctype == "application/json", kind

    def _serve(self, head: bool) -> None:
        self._status, self._sent = 0, 0
        self._ip = self._client_ip()
        try:
            if not self.server.limiter.allow(self._ip):  # avant l'authentification
                return self._reply(429, b"too many requests\n", [("Retry-After", "1")], head)
            auth = self.headers.get("Authorization", "")
            authed = auth[:7].lower() == "bearer " and self.server.tokens.check(auth[7:].strip())
            route, _, query = self.path.partition("?")
            if route == "/api/search":
                return self._search(query, authed, head)
            if not authed and not self.server.public:
                return self._reply(401, b"unauthorized\n", head=head)
            found = self._resolve()
            if found is None:
                return self._reply(404, b"not found\n", head=head)
            real, ctype, is_manifest, kind = found
            if not authed and (kind == "index" or (kind == "file" and self.server.quota.limit <= 0)):
                return self._reply(401, b"unauthorized\n", head=head)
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
                elif kind == "thumb":
                    hdrs.append(("Cache-Control", "public, max-age=86400"))
                inm = [t.strip() for t in self.headers.get("If-None-Match", "").split(",")]
                if etag in inm or "W/" + etag in inm or "*" in inm:
                    return self._reply(304, headers=hdrs)
                if kind == "file" and not authed and not head:  # ni HEAD ni 304 ne comptent
                    ok, wait = self.server.quota.take(self._ip)
                    if not ok:
                        return self._reply(429, b"daily limit\n", [("Retry-After", str(wait))])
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
    request_queue_size = 128  # backlog 5 par défaut : rafales refusées

    def handle_error(self, request, client_address):
        # un client qui coupe (réponse 401/404 non lue) n'est pas une erreur du portail
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_server(base: str, tokens: str, bind: str = "127.0.0.1", port: int = 8088,
                trust_proxy: bool = False, rate: float = 20, burst: float = 40,
                public: bool = True, public_quota: int = 20,
                quota_db: str = None) -> ThreadingHTTPServer:
    srv = _Server((bind, port), Handler)
    base = os.path.realpath(base)
    # realpath de chaque dossier : le contrôle d'évasion compare des chemins réels (dossier éventuellement lié)
    srv.index_dir = os.path.realpath(os.path.join(base, "embroidery_files", "settings", "embroidery_index"))
    srv.files_dir = os.path.realpath(os.path.join(base, "embroidery_files"))
    srv.tokens = Tokens(tokens)
    srv.limiter = RateLimiter(rate, burst)
    srv.trust_proxy = trust_proxy
    srv.public = public
    srv.quota = DailyQuota(public_quota, quota_db)  # quotas quotidiens persistés (survivent au redémarrage)
    srv.search_limiter = RateLimiter(1 / 6, 20)  # ≈ 10 recherches/min par IP : en mémoire, seau de courte durée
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
    ap.add_argument("--public-quota", type=int, default=20,
                    help="motifs par IP et par 24 h sans jeton (0 = téléchargements publics désactivés)")
    ap.add_argument("--quota-db", default=None,
                    help="SQLite des quotas (défaut : <base>/embroidery_files/settings/gateway_quotas.sqlite)")
    ap.add_argument("--no-public", action="store_true", help="aucun accès sans jeton (recherche, vignettes, motifs)")
    a = ap.parse_args(argv)
    qdb = a.quota_db or os.path.join(a.base, "embroidery_files", "settings", "gateway_quotas.sqlite")
    srv = make_server(a.base, a.tokens, a.bind, a.port, a.trust_proxy, a.rate, a.burst, not a.no_public, a.public_quota, qdb)
    _log(f"nas_gateway: écoute sur {srv.server_address[0]}:{srv.server_address[1]}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


# shortcut: pas de gzip du SQLite à la volée (fichier entier transféré à chaque changement), à ajouter si la bande passante compte.
if __name__ == "__main__":
    sys.exit(main())
