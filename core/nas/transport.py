"""Transport en LECTURE SEULE vers la collection NAS : HTTP (LAN/Tailscale) ou volume monté. Sans Qt.

Aucune méthode d'écriture n'existe ici ; seuls GET/HEAD et l'ouverture en 'rb' sont utilisés.
Tout est bloquant : à appeler depuis un thread de travail.
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import tempfile
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, unquote, urlparse

import requests

from core import source_guard
from core.i18n import tr

CHUNK = 1 << 18
_FORBIDDEN = ("synotoken", "webapi", "entry.cgi", "fbdownload", "fbsharing", "/sharing", "quickconnect", "webman", "_sid=")
_PRIVATE_NETS = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "100.64.0.0/10",
    "fc00::/7", "::1/128", "fe80::/10")]


class NasUnavailable(Exception):
    """NAS injoignable, fichier absent ou délai dépassé."""


class NasDenied(NasUnavailable):
    """Jeton absent, invalide ou révoqué (401/403)."""


class NasAddressRefused(ValueError):
    """Adresse refusée (message en français, affichable)."""


def _private(ip: str) -> bool:
    a = ipaddress.ip_address(ip.split("%")[0])
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a in n for n in _PRIVATE_NETS if n.version == a.version)


def _host_is_local(host: str) -> bool:
    try:
        return _private(host)
    except ValueError:
        pass
    if host.endswith((".local", ".ts.net")):
        return True
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(host, None)}
    except OSError as exc:
        raise NasAddressRefused(tr("Adresse du NAS introuvable : « {host} ».", host=host)) from exc
    return bool(ips) and all(_private(ip) for ip in ips)


def _decoded(url: str) -> str:
    """URL décodée jusqu'à stabilité (%2577ebapi → webapi), pour que les motifs interdits ne se cachent pas."""
    for _ in range(5):
        d = unquote(url)
        if d == url:
            break
        url = d
    return url.lower()


def validate_url(url: str, has_token: bool = False) -> str:
    """Retourne la base normalisée (sans « / » final) ; lève NasAddressRefused si l'adresse n'est pas sûre.
    Un hôte public n'est accepté qu'en https (le jeton est facultatif : recherche publique)."""
    url = (url or "").strip()
    low = _decoded(url)
    if not url:
        raise NasAddressRefused(tr("Adresse du NAS vide."))
    if any(f in low for f in _FORBIDDEN):
        raise NasAddressRefused(tr("Adresse refusée : utilisez l'adresse du serveur web du NAS, pas un lien de partage ou d'API."))
    if "://" not in url:
        p = Path(url).expanduser()
        if not (p.is_absolute() and p.is_dir()):
            raise NasAddressRefused(tr("Dossier du NAS introuvable : « {path} ».", path=url))
        return str(p).rstrip("/") or "/"
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise NasAddressRefused(tr("Adresse refusée : seules les adresses http:// ou https:// sont acceptées."))
    if u.username or u.password:
        raise NasAddressRefused(tr("Adresse refusée : n'y mettez ni identifiant ni mot de passe."))
    if not _host_is_local(u.hostname.lower()):
        if u.scheme != "https":
            raise NasAddressRefused(tr("Adresse refusée : « {host} » est hors de votre réseau, utilisez https://.", host=u.hostname))
    return url.split("?")[0].split("#")[0].rstrip("/")


def _check_rel(rel: str) -> list[str]:
    parts = rel.split("/")
    if not rel or rel.startswith("/") or ".." in parts or "\\" in rel:
        raise NasAddressRefused(tr("Chemin refusé : « {rel} ».", rel=rel))
    return parts


class NasTransport(Protocol):
    def etag(self, rel: str) -> str | None: ...
    def get(self, rel: str, dest: Path, cancel: threading.Event | None = None,
            progress: Callable[[int, int], None] | None = None, limit: int = 0) -> None: ...
    def read_bytes(self, rel: str, limit: int = 1 << 20) -> bytes: ...


def _write_atomic(chunks: Iterable[bytes], dest: Path, total: int, cancel, progress, limit: int) -> None:
    """Écrit dans `<dest>.part` puis remplace ; le .part disparaît en cas d'échec ou d'annulation."""
    dest = Path(dest)
    part = dest.with_name(f"{dest.name}.{os.getpid()}.{threading.get_ident()}.part")  # un .part par appel
    dest.parent.mkdir(parents=True, exist_ok=True)
    done = 0
    try:
        with open(part, "wb") as f:
            for c in chunks:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError
                done += len(c)
                if limit and done > limit:
                    raise NasUnavailable(tr("Fichier trop volumineux pour sa catégorie."))
                f.write(c)
                if progress:
                    progress(done, total)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


class _Reader:
    def get(self, rel, dest, cancel=None, progress=None, limit=0):  # pragma: no cover - surchargé
        raise NotImplementedError

    def read_bytes(self, rel: str, limit: int = 1 << 20) -> bytes:
        with tempfile.TemporaryDirectory() as d:
            self.get(rel, Path(d) / "f", limit=limit)
            return (Path(d) / "f").read_bytes()


def _check_status(r) -> None:
    code = r.status_code
    if code == 200:
        return
    if code in (401, 403):
        raise NasDenied(tr("Accès refusé par le NAS : jeton absent, invalide ou révoqué."))
    if code == 429:
        raise NasUnavailable(tr("Limite atteinte sur le catalogue distant, réessayez plus tard."))
    if 300 <= code < 400:
        raise NasUnavailable(tr("Redirection refusée"))
    raise NasUnavailable(f"HTTP {code}")


class HttpTransport(_Reader):
    def __init__(self, base: str, session=None, timeout=(5, 30), token: str | None = None) -> None:
        self.base, self.timeout = base.rstrip("/"), timeout
        self.session = session or requests.Session()
        self.session.trust_env = False                    # ni proxy ni .netrc d'environnement
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}

    def _url(self, rel: str) -> str:
        return self.base + "/" + "/".join(quote(p) for p in _check_rel(rel))

    def etag(self, rel: str) -> str | None:
        try:
            r = self.session.head(self._url(rel), timeout=self.timeout, allow_redirects=False,
                                  headers=self._headers)
        except requests.RequestException as exc:
            raise NasUnavailable(str(exc)) from exc
        _check_status(r)
        return r.headers.get("ETag") or r.headers.get("Last-Modified")

    def get_json(self, rel: str, params: dict, limit: int = 2 << 20):
        """GET d'une réponse JSON (recherche du catalogue distant), taille plafonnée."""
        try:
            r = self.session.get(self._url(rel), params=params, stream=True, timeout=self.timeout, allow_redirects=False,
                                 headers=self._headers)
        except requests.RequestException as exc:
            raise NasUnavailable(str(exc)) from exc
        try:
            _check_status(r)
            body = b""
            for c in r.iter_content(CHUNK):
                body += c
                if len(body) > limit:
                    raise NasUnavailable(tr("Fichier trop volumineux pour sa catégorie."))
            return json.loads(body)
        except (requests.RequestException, ValueError) as exc:
            raise NasUnavailable(str(exc)) from exc
        finally:
            close = getattr(r, "close", None)
            if close:
                close()

    def get(self, rel, dest, cancel=None, progress=None, limit=0):
        # Pas de redirection : un NAS ne doit pas nous envoyer hors du réseau local.
        try:
            r = self.session.get(self._url(rel), stream=True, timeout=self.timeout, allow_redirects=False,
                                  headers=self._headers)
        except requests.RequestException as exc:
            raise NasUnavailable(str(exc)) from exc
        try:
            _check_status(r)
            total = int(v) if (v := r.headers.get("Content-Length") or "").isdigit() else 0  # illisible = inconnu
            if limit and total > limit:
                raise NasUnavailable(tr("Fichier trop volumineux pour sa catégorie."))
            try:
                _write_atomic(r.iter_content(CHUNK), dest, total, cancel, progress, limit)
            except requests.RequestException as exc:
                raise NasUnavailable(str(exc)) from exc
        finally:
            close = getattr(r, "close", None)
            if close:
                close()


class MountTransport(_Reader):
    def __init__(self, base: str) -> None:
        self.base = Path(base)
        if not self.base.is_dir():
            raise NasUnavailable(tr("Volume du NAS non monté : « {path} ».", path=str(base)))
        source_guard.protect(self.base)  # toute écriture de l'application sous le volume lèvera

    def _path(self, rel: str) -> Path:
        return self.base.joinpath(*_check_rel(rel))

    def etag(self, rel: str) -> str | None:
        try:
            st = self._path(rel).stat()
        except OSError as exc:
            raise NasUnavailable(str(exc)) from exc
        return f"{st.st_size}-{st.st_mtime_ns}"

    def get(self, rel, dest, cancel=None, progress=None, limit=0):
        try:
            f = open(self._path(rel), "rb")  # noqa: SIM115 - fermé par le `with` ci-dessous
        except OSError as exc:
            raise NasUnavailable(str(exc)) from exc
        with f:            # une erreur d'écriture locale (disque plein) reste une OSError, pas « NAS indisponible »
            total = os.fstat(f.fileno()).st_size
            _write_atomic(self._chunks(f), dest, total, cancel, progress, limit)

    @staticmethod
    def _chunks(f):
        try:
            yield from iter(lambda: f.read(CHUNK), b"")
        except OSError as exc:                            # lecture côté NAS (volume démonté en cours de route)
            raise NasUnavailable(str(exc)) from exc


def transport_for(url: str, session=None, token: str | None = None) -> NasTransport:
    base = validate_url(url, bool(token))
    return HttpTransport(base, session, token=token) if base.startswith(("http://", "https://")) else MountTransport(base)
